import { useEffect, useRef } from "react";

interface UseHidScannerOptions {
  enabled: boolean;
  onScan: (barcode: string) => void;
  maxGapMs?: number;
  minLength?: number;
}

/**
 * Listens for rapid keystroke bursts emitted by USB/Bluetooth HID barcode scanners.
 * Ignores keystrokes typed inside form fields so manual search/input is never disrupted.
 */
export function useHidScanner({
  enabled,
  onScan,
  maxGapMs = 65,
  minLength = 4,
}: UseHidScannerOptions): void {
  const bufferRef = useRef<string>("");
  const lastKeyTimeRef = useRef<number>(0);
  const onScanRef = useRef(onScan);

  useEffect(() => {
    onScanRef.current = onScan;
  }, [onScan]);

  useEffect(() => {
    if (!enabled) {
      bufferRef.current = "";
      return;
    }

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.ctrlKey || event.altKey || event.metaKey) {
        return;
      }

      const target = event.target as HTMLElement | null;
      const tag = target?.tagName?.toLowerCase();
      if (tag === "input" || tag === "textarea" || tag === "select" || target?.isContentEditable) {
        return;
      }

      const now = Date.now();
      const gap = now - lastKeyTimeRef.current;

      if (event.key === "Enter") {
        const scanned = bufferRef.current.trim();
        bufferRef.current = "";
        lastKeyTimeRef.current = 0;
        if (scanned.length >= minLength && gap <= maxGapMs * 2) {
          event.preventDefault();
          onScanRef.current(scanned);
        }
        return;
      }

      if (event.key.length === 1) {
        if (gap > maxGapMs) {
          bufferRef.current = event.key;
        } else {
          bufferRef.current += event.key;
        }
        lastKeyTimeRef.current = now;
      }
    };

    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [enabled, maxGapMs, minLength]);
}
