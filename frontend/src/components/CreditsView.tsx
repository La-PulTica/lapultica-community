import { useState } from "react";
import type { Customer, CustomerInput } from "../types";
import { formatCrc } from "../utils/currency";
import { getInitials } from "../utils/monogram";
import { CustomerForm } from "./CustomerForm";

interface CreditsViewProps {
  customers: Customer[];
  loading: boolean;
  error: string | null;
  onRefresh: () => void;
  onRecordPayment: (
    customerId: number,
    amountCrc: number,
    method: "cash" | "sinpe"
  ) => Promise<Customer>;
  onCreateCustomer: (input: CustomerInput) => Promise<Customer>;
  onUpdateCustomer: (
    customerId: number,
    input: CustomerInput
  ) => Promise<Customer>;
}

function CustomerCreditCard({
  customer,
  onRecordPayment,
  onEdit,
}: {
  customer: Customer;
  onRecordPayment: CreditsViewProps["onRecordPayment"];
  onEdit: () => void;
}) {
  const [paymentOpen, setPaymentOpen] = useState(false);
  const [amount, setAmount] = useState("");
  const [method, setMethod] = useState<"cash" | "sinpe">("cash");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const overLimit = customer.balance_crc > customer.credit_limit_crc;

  async function submitPayment(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const parsedAmount = Number(amount);
    if (!Number.isSafeInteger(parsedAmount) || parsedAmount <= 0) {
      setError("Ingrese un monto entero en colones mayor que cero.");
      return;
    }

    setSubmitting(true);
    setError(null);
    try {
      await onRecordPayment(customer.id, parsedAmount, method);
      setAmount("");
      setPaymentOpen(false);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "No se pudo registrar el abono.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <article className={`credit-card${overLimit ? " credit-card--over-limit" : ""}`}>
      <header className="credit-card__header">
        <span className="customer-option__avatar" aria-hidden="true">
          {getInitials(customer.name)}
        </span>
        <div className="credit-card__identity">
          <h3>{customer.name}</h3>
          <span>{customer.phone || "Sin teléfono"}</span>
          {!customer.is_active && <span className="amber-badge">Inactivo</span>}
        </div>
      </header>
      <div className="credit-card__balance">
        <span>Saldo fiado</span>
        <strong>{formatCrc(customer.balance_crc)}</strong>
      </div>
      <div className="credit-card__limit">
        <span>Tope de crédito</span>
        <strong>{formatCrc(customer.credit_limit_crc)}</strong>
      </div>
      {overLimit && (
        <p className="alert alert--amber" role="status">
          Saldo sobre el tope por{" "}
          <strong>{formatCrc(customer.balance_crc - customer.credit_limit_crc)}</strong>
        </p>
      )}
      <button type="button" className="btn btn--outline btn--full" onClick={onEdit}>
        Editar cliente
      </button>
      {!paymentOpen ? (
        <button
          type="button"
          className="btn btn--primary btn--full"
          disabled={customer.balance_crc === 0}
          onClick={() => {
            setError(null);
            setPaymentOpen(true);
          }}
        >
          Abonar
        </button>
      ) : (
        <form className="credit-payment-form" onSubmit={(event) => void submitPayment(event)}>
          <label>
            Monto del abono (CRC)
            <input
              className="text-input"
              type="number"
              min="1"
              max={customer.balance_crc}
              step="1"
              inputMode="numeric"
              required
              value={amount}
              onChange={(event) => setAmount(event.target.value)}
            />
          </label>
          <label>
            Recibido por
            <select
              className="text-input"
              value={method}
              onChange={(event) =>
                setMethod(event.target.value === "sinpe" ? "sinpe" : "cash")
              }
            >
              <option value="cash">Efectivo</option>
              <option value="sinpe">SINPE Móvil</option>
            </select>
          </label>
          {error && <p className="alert alert--danger" role="alert">{error}</p>}
          <div className="credit-payment-form__actions">
            <button
              type="button"
              className="btn btn--outline"
              disabled={submitting}
              onClick={() => setPaymentOpen(false)}
            >
              Cancelar
            </button>
            <button type="submit" className="btn btn--primary" disabled={submitting}>
              {submitting ? "Registrando…" : "Guardar abono"}
            </button>
          </div>
        </form>
      )}
    </article>
  );
}

export function CreditsView({
  customers,
  loading,
  error,
  onRefresh,
  onRecordPayment,
  onCreateCustomer,
  onUpdateCustomer,
}: CreditsViewProps) {
  const [formMode, setFormMode] = useState<
    { type: "create" } | { type: "edit"; customer: Customer } | null
  >(null);

  return (
    <section className="support-area" aria-labelledby="credits-title">
      <div className="support-heading">
        <div>
          <h2 id="credits-title">Fiados</h2>
          <p>Saldo de clientes y registro de abonos.</p>
        </div>
        <div className="credits-heading__actions">
          <button type="button" className="btn btn--outline" onClick={onRefresh}>
            Actualizar
          </button>
          <button
            type="button"
            className="btn btn--primary"
            onClick={() => setFormMode({ type: "create" })}
          >
            + Nuevo cliente
          </button>
        </div>
      </div>
      {loading ? (
        <div className="state-card"><p>Cargando clientes…</p></div>
      ) : error ? (
        <div className="state-card state-card--error">
          <p>{error}</p>
          <button type="button" className="btn btn--primary" onClick={onRefresh}>
            Reintentar
          </button>
        </div>
      ) : customers.length === 0 ? (
        <div className="state-card"><p>No hay clientes registrados.</p></div>
      ) : (
        <div className="credit-grid">
          {customers.map((customer) => (
            <CustomerCreditCard
              key={customer.id}
              customer={customer}
              onRecordPayment={onRecordPayment}
              onEdit={() => setFormMode({ type: "edit", customer })}
            />
          ))}
        </div>
      )}
      {formMode && (
        <div className="modal-backdrop" role="presentation">
          <section
            className="modal-card customer-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="customer-form-title"
          >
            <header className="modal-header">
              <h2 id="customer-form-title">
                {formMode.type === "create" ? "Nuevo cliente" : "Editar cliente"}
              </h2>
              <button
                type="button"
                className="btn btn--outline btn--sm"
                onClick={() => setFormMode(null)}
              >
                Cerrar
              </button>
            </header>
            <CustomerForm
              customer={formMode.type === "edit" ? formMode.customer : undefined}
              onSave={(input) =>
                formMode.type === "create"
                  ? onCreateCustomer(input)
                  : onUpdateCustomer(formMode.customer.id, input)
              }
              onCancel={() => setFormMode(null)}
              onSaved={() => {
                setFormMode(null);
                onRefresh();
              }}
            />
          </section>
        </div>
      )}
    </section>
  );
}
