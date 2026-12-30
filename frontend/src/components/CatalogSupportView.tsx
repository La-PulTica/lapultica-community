import { useCallback, useEffect, useState } from "react";
import {
  applyCatalogImport,
  createProduct,
  deleteProductImage,
  fetchInventoryProducts,
  previewCatalogImport,
  updateProduct,
  uploadProductImage,
} from "../api/client";
import type {
  CatalogImportPreview,
  CatalogImportRow,
  Product,
  ProductInput,
} from "../types";
import { formatCrc } from "../utils/currency";
import { ProductForm } from "./ProductForm";

interface CatalogSupportViewProps {
  onCatalogChanged: () => void;
}

function ImportPreviewTable({
  title,
  rows,
}: {
  title: string;
  rows: CatalogImportRow[];
}) {
  if (rows.length === 0) return null;
  return (
    <section className="import-preview-group">
      <h4>{title} ({rows.length})</h4>
      <div className="table-scroll">
        <table className="data-table">
          <thead>
            <tr><th>Fila</th><th>Código</th><th>Producto</th><th>Precio</th></tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={`${row.action}-${row.row_number}-${row.barcode}`}>
                <td>{row.row_number}</td>
                <td>{row.barcode}</td>
                <td>{row.name}</td>
                <td>{formatCrc(row.price_crc)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

export function CatalogSupportView({ onCatalogChanged }: CatalogSupportViewProps) {
  const [products, setProducts] = useState<Product[]>([]);
  const [loadingProducts, setLoadingProducts] = useState(true);
  const [productsError, setProductsError] = useState<string | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<CatalogImportPreview | null>(null);
  const [importBusy, setImportBusy] = useState(false);
  const [formProduct, setFormProduct] = useState<Product | null | undefined>(undefined);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadProducts = useCallback(async () => {
    setLoadingProducts(true);
    setProductsError(null);
    try {
      setProducts(await fetchInventoryProducts());
    } catch (caught) {
      setProductsError(
        caught instanceof Error ? caught.message : "No se pudo cargar el catálogo."
      );
    } finally {
      setLoadingProducts(false);
    }
  }, []);

  useEffect(() => {
    void loadProducts();
  }, [loadProducts]);

  async function inspectFile() {
    if (!file) return;
    setImportBusy(true);
    setPreview(null);
    setMessage(null);
    setError(null);
    try {
      setPreview(await previewCatalogImport(file));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "No se pudo revisar el archivo.");
    } finally {
      setImportBusy(false);
    }
  }

  async function applyImport() {
    if (!file || !preview?.summary.can_apply) return;
    setImportBusy(true);
    setMessage(null);
    setError(null);
    try {
      const result = await applyCatalogImport(file);
      setMessage(
        `Importación aplicada: ${result.created_count} altas, ${result.updated_count} actualizaciones y ${result.unchanged_count} sin cambios.`
      );
      setPreview(null);
      setFile(null);
      await loadProducts();
      onCatalogChanged();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "No se pudo aplicar la importación.");
    } finally {
      setImportBusy(false);
    }
  }

  async function saveProduct(productId: number | null, input: ProductInput) {
    return productId === null
      ? createProduct(input)
      : updateProduct(productId, input);
  }

  return (
    <section className="support-area" aria-labelledby="catalog-title">
      <div className="support-heading">
        <div>
          <h2 id="catalog-title">Productos / Inventario</h2>
          <p>Administre productos, existencias, costos, favoritos y fotos.</p>
        </div>
        <button type="button" className="btn btn--outline" onClick={() => void loadProducts()}>
          Actualizar catálogo
        </button>
      </div>

      <section className="support-panel" aria-labelledby="import-title">
        <h3 id="import-title">Importar Excel o CSV</h3>
        <p className="muted-note">
          Columnas requeridas: <code>barcode</code>, <code>name</code> y <code>price_crc</code>.
          La columna <code>cost_crc</code> es opcional; las fotos se agregan después.
        </p>
        <div className="import-controls">
          <label className="file-picker">
            <span>Seleccionar archivo .xlsx o .csv</span>
            <input
              type="file"
              accept=".xlsx,.csv"
              onChange={(event) => {
                setFile(event.target.files?.[0] ?? null);
                setPreview(null);
                setMessage(null);
                setError(null);
              }}
            />
          </label>
          <button
            type="button"
            className="btn btn--outline"
            disabled={!file || importBusy}
            onClick={() => void inspectFile()}
          >
            {importBusy && !preview ? "Revisando…" : "Vista previa"}
          </button>
          <button
            type="button"
            className="btn btn--primary"
            disabled={!file || importBusy || !preview?.summary.can_apply}
            onClick={() => void applyImport()}
          >
            {importBusy && preview ? "Importando…" : "Aplicar importación"}
          </button>
        </div>
        {file && <p className="muted-note">Archivo: {file.name}</p>}
        {preview && (
          <div className="import-preview">
            <p className="import-summary">
              {preview.summary.total_rows} filas · {preview.summary.create_count} altas ·{" "}
              {preview.summary.update_count} cambios · {preview.summary.unchanged_count} sin cambios ·{" "}
              {preview.summary.error_count} errores
            </p>
            {!preview.summary.can_apply && (
              <p className="alert alert--danger" role="alert">
                Corrija los errores del archivo antes de aplicar la importación.
              </p>
            )}
            {preview.errors.length > 0 && (
              <ul className="import-errors">
                {preview.errors.map((item, index) => (
                  <li key={`${item.row_number}-${item.field}-${index}`}>
                    Fila {item.row_number}, {item.field}: {item.message}
                  </li>
                ))}
              </ul>
            )}
            <ImportPreviewTable title="Nuevos productos" rows={preview.creates} />
            <ImportPreviewTable title="Cambios" rows={preview.updates} />
            <ImportPreviewTable title="Sin cambios" rows={preview.unchanged} />
          </div>
        )}
      </section>

      {message && <p className="alert alert--success" role="status">{message}</p>}
      {error && <p className="alert alert--danger" role="alert">{error}</p>}

      <section className="support-panel" aria-labelledby="products-title">
        <div className="catalog-products-heading">
          <h3 id="products-title">Productos / Inventario</h3>
          <button
            type="button"
            className="btn btn--primary"
            onClick={() => setFormProduct(null)}
          >
            + Nuevo producto
          </button>
        </div>
        {loadingProducts ? (
          <p className="muted-note">Cargando catálogo…</p>
        ) : productsError ? (
          <div className="state-card state-card--error">
            <p>{productsError}</p>
            <button type="button" className="btn btn--primary" onClick={() => void loadProducts()}>
              Reintentar
            </button>
          </div>
        ) : products.length === 0 ? (
          <p className="muted-note">Aún no hay productos. Importe un archivo para comenzar.</p>
        ) : (
          <div className="catalog-product-list">
            {products.map((product) => {
              return (
                <article className="catalog-product" key={product.id}>
                  {product.image_url ? (
                    <img
                      className="catalog-product__thumbnail"
                      src={product.image_url}
                      alt=""
                      loading="lazy"
                    />
                  ) : (
                    <div className="catalog-product__thumbnail catalog-product__thumbnail--empty" aria-hidden="true">
                      Sin foto
                    </div>
                  )}
                  <div className="catalog-product__details">
                    <strong>{product.name}</strong>
                    <span>
                      {product.barcode} · {product.active ? "Activo" : "Inactivo"}
                      {product.is_favorite ? " · Favorito" : ""}
                    </span>
                    <span>
                      Precio {formatCrc(product.price_crc)} · Costo{" "}
                      {formatCrc(product.cost_crc ?? 0)} · Existencia {product.stock_qty}
                    </span>
                  </div>
                  <button
                    type="button"
                    className="btn btn--outline"
                    onClick={() => setFormProduct(product)}
                  >
                    Editar
                  </button>
                </article>
              );
            })}
          </div>
        )}
      </section>
      {formProduct !== undefined && (
        <div className="modal-backdrop" role="presentation">
          <section
            className="modal-card product-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="product-form-title"
          >
            <header className="modal-header">
              <h2 id="product-form-title">
                {formProduct ? "Editar producto" : "Nuevo producto"}
              </h2>
              <button
                type="button"
                className="btn btn--outline btn--sm"
                onClick={() => setFormProduct(undefined)}
              >
                Cerrar
              </button>
            </header>
            <ProductForm
              key={formProduct?.id ?? "new"}
              product={formProduct ?? undefined}
              onSave={saveProduct}
              onUploadImage={uploadProductImage}
              onDeleteImage={deleteProductImage}
              onCancel={() => setFormProduct(undefined)}
              onSaved={(saved) => {
                setFormProduct(undefined);
                setMessage(`Producto guardado: ${saved.name}.`);
                onCatalogChanged();
              }}
            />
          </section>
        </div>
      )}
    </section>
  );
}
