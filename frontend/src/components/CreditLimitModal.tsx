import type { CreditLimitExceededDetail } from "../types";
import { formatCrc } from "../utils/currency";

interface CreditLimitModalProps {
  detail: CreditLimitExceededDetail | null;
  customerName: string;
  submitting: boolean;
  onCancel: () => void;
  onConfirmOverride: () => void;
}

export function CreditLimitModal({
  detail,
  customerName,
  submitting,
  onCancel,
  onConfirmOverride,
}: CreditLimitModalProps) {
  if (!detail) return null;

  const newBalance = detail.balance_crc + detail.charge_crc;

  return (
    <div
      className="modal-backdrop"
      role="alertdialog"
      aria-modal="true"
      aria-labelledby="credit-limit-title"
    >
      <div className="modal-card modal-card--amber">
        <div className="amber-badge">Alerta de límite de fiado</div>
        <h2 id="credit-limit-title">Excede el límite de {customerName}</h2>
        <p className="modal-copy">
          Esta venta supera el tope de crédito configurado. Confirma explícitamente si deseas
          registrar el fiado de todos modos.
        </p>

        <dl className="credit-summary">
          <div>
            <dt>Saldo actual</dt>
            <dd>{formatCrc(detail.balance_crc)}</dd>
          </div>
          <div>
            <dt>Esta venta</dt>
            <dd>{formatCrc(detail.charge_crc)}</dd>
          </div>
          <div>
            <dt>Nuevo saldo</dt>
            <dd>{formatCrc(newBalance)}</dd>
          </div>
          <div>
            <dt>Límite permitido</dt>
            <dd>{formatCrc(detail.credit_limit_crc)}</dd>
          </div>
          <div className="credit-summary__exceeded">
            <dt>Excedido por</dt>
            <dd>{formatCrc(detail.exceeded_by_crc)}</dd>
          </div>
        </dl>

        <div className="modal-actions">
          <button
            type="button"
            className="btn btn--soft-danger btn--lg"
            onClick={onCancel}
            disabled={submitting}
          >
            Cancelar
          </button>
          <button
            type="button"
            className="btn btn--amber btn--lg"
            onClick={onConfirmOverride}
            disabled={submitting}
          >
            {submitting ? "Registrando…" : "Confirmar fiado"}
          </button>
        </div>
      </div>
    </div>
  );
}
