import { useState } from "react";
import { ApiError } from "../api/client";
import type { Customer, CustomerInput } from "../types";

interface CustomerFormProps {
  customer?: Customer;
  onSave: (input: CustomerInput) => Promise<Customer>;
  onCancel: () => void;
  onSaved: (customer: Customer) => void;
}

const CREDIT_LIMIT_SHORTCUTS = [0, 10000, 25000, 50000];

export function CustomerForm({
  customer,
  onSave,
  onCancel,
  onSaved,
}: CustomerFormProps) {
  const [name, setName] = useState(customer?.name ?? "");
  const [phone, setPhone] = useState(customer?.phone ?? "");
  const [creditLimit, setCreditLimit] = useState(
    String(customer?.credit_limit_crc ?? 0)
  );
  const [notes, setNotes] = useState(customer?.notes ?? "");
  const [isActive, setIsActive] = useState(customer?.is_active ?? true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const cleanName = name.trim();
    const cleanLimit = creditLimit.trim();
    const limit = Number(cleanLimit);
    if (!cleanName) {
      setError("El nombre es obligatorio.");
      return;
    }
    if (!cleanLimit || !Number.isSafeInteger(limit) || limit < 0) {
      setError("El límite debe ser un entero no negativo en CRC.");
      return;
    }

    setSubmitting(true);
    setError(null);
    try {
      const saved = await onSave({
        name: cleanName,
        phone: phone.trim(),
        credit_limit_crc: limit,
        notes: notes.trim(),
        is_active: isActive,
      });
      onSaved(saved);
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 409) {
        setError(`Conflicto de teléfono: ${caught.message}`);
      } else {
        setError(caught instanceof Error ? caught.message : "No se pudo guardar el cliente.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <form className="customer-form" onSubmit={(event) => void submit(event)}>
      <label>
        Nombre <span aria-hidden="true">*</span>
        <input
          className="text-input"
          type="text"
          autoComplete="name"
          required
          maxLength={200}
          value={name}
          onChange={(event) => setName(event.target.value)}
        />
      </label>
      <label>
        Teléfono (opcional)
        <input
          className="text-input"
          type="tel"
          autoComplete="tel"
          value={phone}
          onChange={(event) => setPhone(event.target.value)}
        />
      </label>
      <fieldset className="customer-form__limits">
        <legend>Límite de fiado (CRC)</legend>
        <div className="customer-form__shortcut-row">
          {CREDIT_LIMIT_SHORTCUTS.map((amount) => (
            <button
              key={amount}
              type="button"
              className="btn btn--outline btn--sm"
              aria-pressed={creditLimit === String(amount)}
              onClick={() => setCreditLimit(String(amount))}
            >
              {amount.toLocaleString("es-CR")}
            </button>
          ))}
        </div>
        <input
          className="text-input"
          type="number"
          min="0"
          step="1"
          inputMode="numeric"
          required
          value={creditLimit}
          onChange={(event) => setCreditLimit(event.target.value)}
          aria-label="Límite de fiado en colones"
        />
      </fieldset>
      <label>
        Notas (opcional)
        <textarea
          className="text-input customer-form__notes"
          rows={3}
          value={notes}
          onChange={(event) => setNotes(event.target.value)}
        />
      </label>
      {customer && (
        <label className="customer-form__active">
          <input
            type="checkbox"
            checked={isActive}
            onChange={(event) => setIsActive(event.target.checked)}
          />
          Cliente activo
        </label>
      )}
      {error && <p className="alert alert--danger" role="alert">{error}</p>}
      <div className="customer-form__actions">
        <button
          type="button"
          className="btn btn--outline"
          disabled={submitting}
          onClick={onCancel}
        >
          Cancelar
        </button>
        <button type="submit" className="btn btn--primary" disabled={submitting}>
          {submitting ? "Guardando…" : customer ? "Guardar cambios" : "Crear cliente"}
        </button>
      </div>
    </form>
  );
}
