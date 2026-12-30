import { useState } from "react";
import type { SaleReceipt } from "../types";
import { formatCrc } from "../utils/currency";

interface ReceiptViewProps {
  receipt: SaleReceipt | null;
  onNewSale: () => void;
}

export function ReceiptView({ receipt, onNewSale }: ReceiptViewProps) {
  const [showPlainText, setShowPlainText] = useState(false);

  if (!receipt) return null;

  return (
    <div
      className="modal-backdrop receipt-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="receipt-title"
    >
      <div className="modal-card modal-card--receipt">
        <div className="receipt-success-banner">
          <span className="receipt-check" aria-hidden="true">✓</span>
          <div>
            <h2 id="receipt-title">Venta #{receipt.sale_id} completada</h2>
            <p>{receipt.store_name} · {receipt.currency}</p>
          </div>
        </div>

        <div className="receipt-paper" id="printable-receipt">
          <header className="receipt-paper__header">
            <img
              src="/logo-full.svg"
              alt="La PulTica"
              className="receipt-logo"
            />
            <h3 className="sr-only">{receipt.store_name}</h3>
            <p>Tiquete electrónico #{receipt.sale_id}</p>
            <p className="receipt-meta">{new Date(receipt.created_at).toLocaleString("es-CR")}</p>
            {receipt.customer && (
              <p className="receipt-customer">
                Cliente: <strong>{receipt.customer.name ?? `#${receipt.customer.id}`}</strong>
              </p>
            )}
          </header>

          {showPlainText ? (
            <pre className="receipt-plaintext">{receipt.summary_text}</pre>
          ) : (
            <>
              <ul className="receipt-items">
                {receipt.items.map((item) => (
                  <li key={item.product_id}>
                    <div>
                      <strong>{item.name}</strong>
                      <span>
                        {item.quantity} × {formatCrc(item.unit_price_crc)}
                      </span>
                    </div>
                    <span className="receipt-amount">{formatCrc(item.line_total_crc)}</span>
                  </li>
                ))}
              </ul>

              <div className="receipt-totals">
                <div className="receipt-row">
                  <span>Subtotal</span>
                  <span>{formatCrc(receipt.subtotal_crc)}</span>
                </div>
                <div className="receipt-row receipt-row--grand">
                  <span>Total</span>
                  <span>{formatCrc(receipt.total_crc)}</span>
                </div>
              </div>

              <div className="receipt-payments">
                <h4>Pagos</h4>
                <ul>
                  {receipt.payments.map((payment) => (
                    <li key={payment.id}>
                      <span>
                        {payment.label}
                        {payment.reference ? ` (${payment.reference})` : ""}
                      </span>
                      <strong>{formatCrc(payment.amount_crc)}</strong>
                    </li>
                  ))}
                </ul>
              </div>
            </>
          )}
        </div>

        <div className="receipt-secondary-actions no-print">
          <button
            type="button"
            className="btn btn--outline"
            onClick={() => setShowPlainText((prev) => !prev)}
          >
            {showPlainText ? "Ver formato visual" : "Ver texto plano"}
          </button>
          <button
            type="button"
            className="btn btn--outline"
            onClick={() => window.print()}
          >
            Imprimir
          </button>
        </div>

        <button
          type="button"
          className="btn btn--primary btn--lg btn--full no-print"
          onClick={onNewSale}
        >
          Nueva venta
        </button>
      </div>
    </div>
  );
}
