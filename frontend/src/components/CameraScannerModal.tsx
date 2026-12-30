import type { IScannerControls } from "@zxing/browser";
import { useCallback, useEffect, useRef, useState } from "react";
import { playScanSuccess } from "../utils/sound";

interface CameraScannerModalProps {
  open: boolean;
  onClose: () => void;
  onDetected: (barcode: string) => void;
}

type ScanState = "initializing" | "searching" | "detected" | "error";

interface FocusPoint {
  xPct: number;
  yPct: number;
  key: number;
}

interface ZoomRange {
  min: number;
  max: number;
}

interface ExtendedConstraintSet extends MediaTrackConstraintSet {
  focusMode?: string | { ideal?: string; exact?: string };
  pointsOfInterest?: Array<{ x: number; y: number }>;
  zoom?: number;
}

interface ExtendedMediaTrackCapabilities extends MediaTrackCapabilities {
  zoom?: { min: number; max: number; step?: number };
  focusMode?: string[];
}

const ZOOM_LEVELS = [1, 1.5, 2] as const;
const SCAN_ATTEMPT_DELAY_MS = 150;
const DETECTED_FEEDBACK_MS = 220;

async function createConfiguredReader() {
  const [{ BrowserMultiFormatReader }, { BarcodeFormat, DecodeHintType }] =
    await Promise.all([import("@zxing/browser"), import("@zxing/library")]);

  const hints = new Map<number, unknown>();
  hints.set(DecodeHintType.TRY_HARDER, true);
  hints.set(DecodeHintType.POSSIBLE_FORMATS, [
    BarcodeFormat.EAN_13,
    BarcodeFormat.EAN_8,
    BarcodeFormat.UPC_A,
    BarcodeFormat.UPC_E,
    BarcodeFormat.UPC_EAN_EXTENSION,
    BarcodeFormat.CODE_128,
    BarcodeFormat.CODE_39,
    BarcodeFormat.CODE_93,
    BarcodeFormat.CODABAR,
    BarcodeFormat.ITF,
    BarcodeFormat.RSS_14,
    BarcodeFormat.RSS_EXPANDED,
    BarcodeFormat.QR_CODE,
    BarcodeFormat.DATA_MATRIX,
    BarcodeFormat.AZTEC,
    BarcodeFormat.PDF_417,
  ]);

  return new BrowserMultiFormatReader(hints, {
    delayBetweenScanAttempts: SCAN_ATTEMPT_DELAY_MS,
    delayBetweenScanSuccess: 500,
  });
}

function triggerHapticFeedback(): void {
  try {
    navigator.vibrate?.(60);
  } catch {
    // Vibration is optional and unsupported on iOS Safari.
  }
}

export function CameraScannerModal({
  open,
  onClose,
  onDetected,
}: CameraScannerModalProps) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const photoInputRef = useRef<HTMLInputElement | null>(null);
  const controlsRef = useRef<IScannerControls | null>(null);
  const trackRef = useRef<MediaStreamTrack | null>(null);
  const zoomRangeRef = useRef<ZoomRange | null>(null);
  const focusTimerRef = useRef<number | null>(null);
  const detectedTimerRef = useRef<number | null>(null);
  const handledRef = useRef<boolean>(false);
  const onCloseRef = useRef(onClose);
  const onDetectedRef = useRef(onDetected);

  const [error, setError] = useState<string | null>(null);
  const [scanState, setScanState] = useState<ScanState>("initializing");
  const [status, setStatus] = useState<string>("Iniciando cámara…");
  const [manualCode, setManualCode] = useState<string>("");
  const [zoomLevel, setZoomLevel] = useState<number>(1);
  const [usingHardwareZoom, setUsingHardwareZoom] = useState<boolean>(false);
  const [focusPoint, setFocusPoint] = useState<FocusPoint | null>(null);
  const [decodingPhoto, setDecodingPhoto] = useState<boolean>(false);

  onCloseRef.current = onClose;
  onDetectedRef.current = onDetected;

  const stopActiveStream = useCallback(() => {
    controlsRef.current?.stop();
    controlsRef.current = null;
    if (trackRef.current) {
      try {
        trackRef.current.stop();
      } catch {
        // Ignore errors while tearing down tracks.
      }
      trackRef.current = null;
    }
    zoomRangeRef.current = null;
  }, []);

  const finishWithCode = useCallback(
    (rawCode: string) => {
      if (handledRef.current) return;
      const cleaned = rawCode.trim();
      if (!cleaned) return;
      handledRef.current = true;
      setScanState("detected");
      setStatus("¡Código detectado!");
      triggerHapticFeedback();
      playScanSuccess();
      stopActiveStream();

      detectedTimerRef.current = window.setTimeout(() => {
        detectedTimerRef.current = null;
        onDetectedRef.current(cleaned);
        onCloseRef.current();
      }, DETECTED_FEEDBACK_MS);
    },
    [stopActiveStream]
  );

  useEffect(() => {
    if (!open) return;

    let cancelled = false;
    handledRef.current = false;
    setError(null);
    setScanState("initializing");
    setStatus("Iniciando cámara…");
    setZoomLevel(1);
    setUsingHardwareZoom(false);
    setFocusPoint(null);
    setDecodingPhoto(false);

    const start = async () => {
      if (!navigator.mediaDevices?.getUserMedia) {
        setScanState("error");
        setStatus("Cámara no disponible");
        setError(
          "Este navegador no permite acceso a la cámara. Verifica los permisos y que la página cargue por HTTPS, o usá «Tomar foto del código»."
        );
        return;
      }

      const video = videoRef.current;
      if (!video) return;

      try {
        const reader = await createConfiguredReader();
        if (cancelled) return;

        const advancedConstraints: MediaStreamConstraints = {
          audio: false,
          video: {
            facingMode: { ideal: "environment" },
            width: { ideal: 1920 },
            height: { ideal: 1080 },
            focusMode: { ideal: "continuous" },
          } as ExtendedConstraintSet,
        };

        const basicConstraints: MediaStreamConstraints = {
          audio: false,
          video: {
            facingMode: { ideal: "environment" },
          },
        };

        const onResult = (
          result: { getText(): string } | undefined,
          _decodeError: unknown,
          scannerControls: IScannerControls
        ) => {
          if (!result || cancelled || handledRef.current) return;
          scannerControls.stop();
          finishWithCode(result.getText());
        };

        let controls: IScannerControls;
        try {
          controls = await reader.decodeFromConstraints(
            advancedConstraints,
            video,
            onResult
          );
        } catch (firstErr) {
          if (cancelled) return;
          const errName =
            firstErr instanceof DOMException ? firstErr.name : "";
          if (errName === "NotAllowedError" || errName === "PermissionDeniedError") {
            throw firstErr;
          }
          // Fallback cleanly if Safari/WebKit rejects extended focusMode/resolution hints.
          controls = await reader.decodeFromConstraints(
            basicConstraints,
            video,
            onResult
          );
        }

        if (cancelled) {
          controls.stop();
          return;
        }

        controlsRef.current = controls;

        const stream = video.srcObject as MediaStream | null;
        const activeTrack = stream?.getVideoTracks()?.[0] ?? null;
        trackRef.current = activeTrack;

        if (activeTrack && typeof activeTrack.getCapabilities === "function") {
          try {
            const caps =
              activeTrack.getCapabilities() as ExtendedMediaTrackCapabilities;
            if (
              caps.zoom &&
              typeof caps.zoom.min === "number" &&
              typeof caps.zoom.max === "number" &&
              caps.zoom.max > caps.zoom.min
            ) {
              zoomRangeRef.current = {
                min: caps.zoom.min,
                max: caps.zoom.max,
              };
            }
          } catch {
            zoomRangeRef.current = null;
          }
        }

        setScanState("searching");
        setStatus("Buscando código…");
      } catch {
        if (!cancelled) {
          setScanState("error");
          setStatus("No se pudo abrir la cámara");
          setError(
            "No se pudo abrir la cámara. Verificá el permiso de cámara y que la página cargue por HTTPS, o usá «Tomar foto del código»."
          );
        }
      }
    };

    void start();

    return () => {
      cancelled = true;
      if (focusTimerRef.current !== null) {
        window.clearTimeout(focusTimerRef.current);
        focusTimerRef.current = null;
      }
      if (detectedTimerRef.current !== null) {
        window.clearTimeout(detectedTimerRef.current);
        detectedTimerRef.current = null;
      }
      stopActiveStream();
    };
  }, [open, finishWithCode, stopActiveStream]);

  if (!open) return null;

  const handleSelectZoom = async (target: number) => {
    setZoomLevel(target);
    const track = trackRef.current;
    const range = zoomRangeRef.current;
    if (track && range && typeof track.applyConstraints === "function") {
      const clamped = Math.min(range.max, Math.max(range.min, target));
      try {
        await track.applyConstraints({
          advanced: [{ zoom: clamped } as ExtendedConstraintSet],
        });
        setUsingHardwareZoom(true);
        return;
      } catch {
        // Fall through to controlled CSS zoom fallback.
      }
    }
    setUsingHardwareZoom(false);
  };

  const handleViewportTap = (event: React.MouseEvent<HTMLDivElement>) => {
    const target = event.target as HTMLElement;
    if (target.closest("button")) return;

    const rect = event.currentTarget.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return;

    const x = Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width));
    const y = Math.min(1, Math.max(0, (event.clientY - rect.top) / rect.height));

    if (focusTimerRef.current !== null) {
      window.clearTimeout(focusTimerRef.current);
    }
    setFocusPoint({ xPct: x * 100, yPct: y * 100, key: Date.now() });
    focusTimerRef.current = window.setTimeout(() => {
      setFocusPoint(null);
      focusTimerRef.current = null;
    }, 750);

    const track = trackRef.current;
    if (track && typeof track.applyConstraints === "function") {
      const focusConstraints: ExtendedConstraintSet = {
        pointsOfInterest: [{ x, y }],
        focusMode: "continuous",
      };
      void track
        .applyConstraints({ advanced: [focusConstraints] })
        .catch(() => {
          // Silently ignore unsupported tap-to-focus constraints (e.g. iOS Safari).
        });
    }
  };

  const handlePhotoCapture = async (
    event: React.ChangeEvent<HTMLInputElement>
  ) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;

    setError(null);
    setDecodingPhoto(true);
    setStatus("Analizando foto…");

    const objectUrl = URL.createObjectURL(file);
    try {
      const reader = await createConfiguredReader();
      const result = await reader.decodeFromImageUrl(objectUrl);
      finishWithCode(result.getText());
    } catch {
      setError(
        "No se detectó un código en la foto. Acercate un poco más, evitá reflejos e intentá de nuevo."
      );
      setStatus(
        scanState === "searching"
          ? "Buscando código…"
          : "No se detectó un código en la foto"
      );
    } finally {
      URL.revokeObjectURL(objectUrl);
      setDecodingPhoto(false);
    }
  };

  const handleManualSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    const cleaned = manualCode.trim();
    if (!cleaned) return;
    stopActiveStream();
    onDetectedRef.current(cleaned);
    setManualCode("");
    onCloseRef.current();
  };

  const cssScale = !usingHardwareZoom && zoomLevel > 1 ? zoomLevel : 1;

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="camera-modal-title"
    >
      <div className="modal-card modal-card--scanner">
        <div className="modal-header">
          <h2 id="camera-modal-title">Escanear con cámara</h2>
          <button
            type="button"
            className="btn btn--soft-danger btn--sm"
            onClick={onClose}
          >
            Cerrar
          </button>
        </div>

        <div className="camera-viewport" onClick={handleViewportTap}>
          <video
            ref={videoRef}
            playsInline
            muted
            className="camera-video"
            style={
              cssScale > 1
                ? { transform: `scale(${cssScale})` }
                : undefined
            }
          />
          <div
            className={`camera-reticle camera-reticle--${scanState}`}
            aria-hidden="true"
          />
          {focusPoint && (
            <span
              key={focusPoint.key}
              className="camera-focus-ring"
              style={{
                left: `${focusPoint.xPct}%`,
                top: `${focusPoint.yPct}%`,
              }}
              aria-hidden="true"
            />
          )}
          <div className="camera-zoom-bar" role="group" aria-label="Control de zoom">
            {ZOOM_LEVELS.map((level) => (
              <button
                key={level}
                type="button"
                className={`camera-zoom-btn${zoomLevel === level ? " camera-zoom-btn--active" : ""}`}
                aria-pressed={zoomLevel === level}
                onClick={(event) => {
                  event.stopPropagation();
                  void handleSelectZoom(level);
                }}
              >
                {level}x
              </button>
            ))}
          </div>
        </div>

        <div className="camera-feedback">
          <p className={`camera-status camera-status--${scanState}`} role="status" aria-live="polite">
            <span className={`camera-status__dot camera-status__dot--${scanState}`} aria-hidden="true" />
            {status}
          </p>
          <p className="camera-hint">
            Si se ve borroso en iPhone, alejá el teléfono ~20 cm o probá 1.5x / 2x.
          </p>
        </div>

        {error && <p className="alert alert--amber">{error}</p>}

        <div className="camera-photo-fallback">
          <input
            ref={photoInputRef}
            type="file"
            accept="image/*"
            capture="environment"
            className="sr-only"
            onChange={(event) => void handlePhotoCapture(event)}
          />
          <button
            type="button"
            className="btn btn--outline btn--full"
            disabled={decodingPhoto}
            onClick={() => photoInputRef.current?.click()}
          >
            {decodingPhoto ? "Analizando foto…" : "Tomar foto del código"}
          </button>
        </div>

        <form className="manual-barcode-form" onSubmit={handleManualSubmit}>
          <label htmlFor="manual-barcode-input" className="sr-only">
            Código de barras manual
          </label>
          <input
            id="manual-barcode-input"
            type="text"
            inputMode="numeric"
            placeholder="O digita el código de barras…"
            value={manualCode}
            onChange={(event) => setManualCode(event.target.value)}
            className="text-input"
          />
          <button type="submit" className="btn btn--primary">
            Buscar
          </button>
        </form>
      </div>
    </div>
  );
}
