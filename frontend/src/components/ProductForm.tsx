import { useCallback, useEffect, useState } from "react";
import { ApiError } from "../api/client";
import type { Product, ProductInput } from "../types";
import { CameraScannerModal } from "./CameraScannerModal";

interface ProductFormProps {
  product?: Product;
  onSave: (productId: number | null, input: ProductInput) => Promise<Product>;
  onUploadImage: (productId: number, file: File) => Promise<Product>;
  onDeleteImage: (productId: number) => Promise<Product>;
  onCancel: () => void;
  onSaved: (product: Product) => void;
}

const MAX_IMAGE_BYTES = 5 * 1024 * 1024;
const IMAGE_TYPES = ["image/jpeg", "image/png", "image/webp"];

export function ProductForm({
  product,
  onSave,
  onUploadImage,
  onDeleteImage,
  onCancel,
  onSaved,
}: ProductFormProps) {
  const [savedProduct, setSavedProduct] = useState<Product | undefined>(product);
  const [barcode, setBarcode] = useState(product?.barcode ?? "");
  const [name, setName] = useState(product?.name ?? "");
  const [price, setPrice] = useState(String(product?.price_crc ?? ""));
  const [cost, setCost] = useState(String(product?.cost_crc ?? 0));
  const [stock, setStock] = useState(String(product?.stock_qty ?? 0));
  const [isActive, setIsActive] = useState(product?.active ?? true);
  const [isFavorite, setIsFavorite] = useState(product?.is_favorite ?? false);
  const [favoriteOrder, setFavoriteOrder] = useState(
    product?.favorite_order === null || product?.favorite_order === undefined
      ? ""
      : String(product.favorite_order)
  );
  const [imageFile, setImageFile] = useState<File | null>(null);
  const [removeImage, setRemoveImage] = useState(false);
  const [scannerOpen, setScannerOpen] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);

  useEffect(() => {
    if (!imageFile) {
      setPreviewUrl(null);
      return;
    }
    const url = URL.createObjectURL(imageFile);
    setPreviewUrl(url);
    return () => URL.revokeObjectURL(url);
  }, [imageFile]);

  const handleBarcodeDetected = useCallback((value: string) => {
    setBarcode(value.trim());
  }, []);
  const closeScanner = useCallback(() => setScannerOpen(false), []);

  function chooseImage(file: File | undefined) {
    if (!file) return;
    if (!IMAGE_TYPES.includes(file.type)) {
      setError("Seleccione una imagen JPG, PNG o WebP.");
      return;
    }
    if (file.size > MAX_IMAGE_BYTES) {
      setError("La imagen no puede superar 5 MiB.");
      return;
    }
    setError(null);
    setImageFile(file);
    setRemoveImage(false);
  }

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const cleanBarcode = barcode.trim();
    const cleanName = name.trim();
    const numericPrice = Number(price);
    const numericCost = Number(cost);
    const numericStock = Number(stock);
    const parsedOrder = favoriteOrder.trim() === "" ? null : Number(favoriteOrder);

    if (!cleanBarcode || !cleanName) {
      setError("El código de barras y el nombre son obligatorios.");
      return;
    }
    if (!Number.isSafeInteger(numericPrice) || numericPrice <= 0) {
      setError("El precio debe ser un entero mayor que cero en CRC.");
      return;
    }
    if (!Number.isSafeInteger(numericCost) || numericCost < 0) {
      setError("El costo debe ser un entero no negativo en CRC.");
      return;
    }
    if (!Number.isSafeInteger(numericStock) || numericStock < 0) {
      setError("La existencia debe ser un entero no negativo.");
      return;
    }
    if (
      parsedOrder !== null &&
      (!Number.isSafeInteger(parsedOrder) || parsedOrder < 0)
    ) {
      setError("El orden favorito debe ser un entero no negativo.");
      return;
    }

    setSubmitting(true);
    setError(null);
    try {
      const input: ProductInput = {
        barcode: cleanBarcode,
        name: cleanName,
        price_crc: numericPrice,
        cost_crc: numericCost,
        stock_qty: numericStock,
        is_active: isActive,
        is_favorite: isFavorite,
        favorite_order: isFavorite ? parsedOrder : null,
      };
      const saved = await onSave(savedProduct?.id ?? null, input);
      setSavedProduct(saved);
      let result = saved;
      if (imageFile) {
        result = await onUploadImage(saved.id, imageFile);
      } else if (removeImage && saved.image_url) {
        result = await onDeleteImage(saved.id);
      }
      onSaved(result);
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 409) {
        setError(`Código de barras duplicado: ${caught.message}`);
      } else {
        setError(
          caught instanceof Error
            ? caught.message
            : "No se pudo guardar el producto."
        );
      }
    } finally {
      setSubmitting(false);
    }
  }

  const visibleImage = removeImage
    ? null
    : previewUrl ?? savedProduct?.image_url ?? null;

  return (
    <>
      <form className="product-form" onSubmit={(event) => void submit(event)}>
        <div className="product-form__barcode">
          <label>
            Código de barras <span aria-hidden="true">*</span>
            <input
              className="text-input"
              required
              autoComplete="off"
              value={barcode}
              onChange={(event) => setBarcode(event.target.value)}
            />
          </label>
          <button
            type="button"
            className="btn btn--outline"
            onClick={() => setScannerOpen(true)}
          >
            Escanear
          </button>
        </div>
        <label>
          Nombre <span aria-hidden="true">*</span>
          <input
            className="text-input"
            type="text"
            required
            maxLength={200}
            value={name}
            onChange={(event) => setName(event.target.value)}
          />
        </label>
        <div className="product-form__numbers">
          <label>
            Precio (CRC)
            <input
              className="text-input"
              type="number"
              min="1"
              step="1"
              inputMode="numeric"
              required
              value={price}
              onChange={(event) => setPrice(event.target.value)}
            />
          </label>
          <label>
            Costo (CRC) · Inventario
            <input
              className="text-input"
              type="number"
              min="0"
              step="1"
              inputMode="numeric"
              required
              value={cost}
              onChange={(event) => setCost(event.target.value)}
            />
          </label>
          <label>
            Existencia
            <input
              className="text-input"
              type="number"
              min="0"
              step="1"
              inputMode="numeric"
              required
              value={stock}
              onChange={(event) => setStock(event.target.value)}
            />
          </label>
        </div>
        <label className="product-form__check">
          <input
            type="checkbox"
            checked={isActive}
            onChange={(event) => setIsActive(event.target.checked)}
          />
          Producto activo
        </label>
        <label className="product-form__check">
          <input
            type="checkbox"
            checked={isFavorite}
            onChange={(event) => setIsFavorite(event.target.checked)}
          />
          Favorito en Caja
        </label>
        {isFavorite && (
          <label>
            Orden en Favoritos (opcional)
            <input
              className="text-input"
              type="number"
              min="0"
              step="1"
              inputMode="numeric"
              value={favoriteOrder}
              onChange={(event) => setFavoriteOrder(event.target.value)}
            />
          </label>
        )}

        <section className="product-image-editor" aria-label="Imagen del producto">
          <h4>Imagen</h4>
          {visibleImage ? (
            <img className="product-image-preview" src={visibleImage} alt={`Vista previa de ${name || "producto"}`} />
          ) : (
            <p className="muted-note">Sin imagen seleccionada.</p>
          )}
          <div className="product-image-editor__actions">
            <label className="image-upload">
              <span>Tomar foto</span>
              <input
                type="file"
                accept="image/jpeg,image/png,image/webp"
                capture="environment"
                onChange={(event) => {
                  chooseImage(event.target.files?.[0]);
                  event.currentTarget.value = "";
                }}
              />
            </label>
            <label className="image-upload">
              <span>Subir archivo</span>
              <input
                type="file"
                accept="image/jpeg,image/png,image/webp"
                onChange={(event) => {
                  chooseImage(event.target.files?.[0]);
                  event.currentTarget.value = "";
                }}
              />
            </label>
            {(visibleImage || imageFile) && (
              <button
                type="button"
                className="btn btn--soft-danger"
                onClick={() => {
                  setImageFile(null);
                  setRemoveImage(true);
                }}
              >
                Quitar imagen
              </button>
            )}
          </div>
          <p className="muted-note">JPG, PNG o WebP; máximo 5 MiB.</p>
        </section>
        {error && <p className="alert alert--danger" role="alert">{error}</p>}
        <div className="product-form__actions">
          <button
            type="button"
            className="btn btn--outline"
            disabled={submitting}
            onClick={onCancel}
          >
            Cancelar
          </button>
          <button type="submit" className="btn btn--primary" disabled={submitting}>
            {submitting
              ? "Guardando…"
              : savedProduct ? "Guardar cambios" : "Crear producto"}
          </button>
        </div>
      </form>
      <CameraScannerModal
        open={scannerOpen}
        onClose={closeScanner}
        onDetected={handleBarcodeDetected}
      />
    </>
  );
}
