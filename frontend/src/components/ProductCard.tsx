import { useState } from "react";
import type { Product } from "../types";
import { formatCrc } from "../utils/currency";
import { getMonogramStyle } from "../utils/monogram";

interface ProductCardProps {
  product: Product;
  quantity: number;
  onAdd: (product: Product) => void;
  onRemove: (product: Product) => void;
}

export function ProductCard({
  product,
  quantity,
  onAdd,
  onRemove,
}: ProductCardProps) {
  const [imgFailed, setImgFailed] = useState(false);
  const showImage = Boolean(product.image_url) && !imgFailed;
  const monogram = getMonogramStyle(product.name);
  const inCart = quantity > 0;

  return (
    <article className={`product-card${inCart ? " product-card--selected" : ""}`}>
      {inCart && (
        <span className="product-card__qty-badge" aria-label={`${quantity} en carrito`}>
          {quantity}
        </span>
      )}

      <button
        type="button"
        className="product-card__visual"
        onClick={() => onAdd(product)}
        aria-label={`Agregar ${product.name}`}
      >
        {showImage ? (
          <img
            src={product.image_url ?? undefined}
            alt={product.name}
            loading="lazy"
            onError={() => setImgFailed(true)}
          />
        ) : (
          <div
            className="product-card__monogram"
            style={{ backgroundColor: monogram.bg, color: monogram.fg }}
            aria-hidden="true"
          >
            {monogram.initials}
          </div>
        )}
      </button>

      <div className="product-card__body">
        <h3 className="product-card__name" title={product.name}>
          {product.name}
        </h3>
        <p className="product-card__barcode">{product.barcode}</p>
        <p className="product-card__price">{formatCrc(product.price_crc)}</p>
      </div>

      <div className="product-card__controls">
        <button
          type="button"
          className="qty-btn qty-btn--minus"
          onClick={() => onRemove(product)}
          disabled={!inCart}
          aria-label={`Quitar uno de ${product.name}`}
        >
          −
        </button>
        <span className="qty-display" aria-live="polite">
          {quantity}
        </span>
        <button
          type="button"
          className="qty-btn qty-btn--plus"
          onClick={() => onAdd(product)}
          aria-label={`Agregar uno de ${product.name}`}
        >
          +
        </button>
      </div>
    </article>
  );
}
