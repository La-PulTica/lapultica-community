import { useMemo, useState } from "react";
import type { CartItem, Customer, CustomerInput, PaymentMethod } from "../types";
import { calcLineTotalCrc, formatCrc } from "../utils/currency";
import { getInitials } from "../utils/monogram";
import { CustomerForm } from "./CustomerForm";

interface CheckoutSheetProps {
  open: boolean;
  items: CartItem[];
  totalCrc: number;
  paymentMethods: PaymentMethod[];
  selectedMethodCode: string;
  onSelectMethod: (code: string) => void;
  sinpeReference: string;
  onSinpeReferenceChange: (value: string) => void;
  customers: Customer[];
  customersLoading: boolean;
  customersError: string | null;
  selectedCustomerId: number | null;
  onSelectCustomer: (customerId: number | null) => void;
  onCreateCustomer: (input: CustomerInput) => Promise<Customer>;
  onAddProduct: (item: CartItem) => void;
  onRemoveProduct: (item: CartItem) => void;
  onClearCart: () => void;
  onClose: () => void;
  onConfirmSale: () => void;
  submitting: boolean;
  errorMessage: string | null;
}

const DEFAULT_METHOD_LABELS: Record<string, string> = {
  cash: "Efectivo",
  sinpe: "SINPE Móvil",
  credit: "Fiado",
  card: "Tarjeta",
};

export function CheckoutSheet({
  open,
  items,
  totalCrc,
  paymentMethods,
  selectedMethodCode,
  onSelectMethod,
  sinpeReference,
  onSinpeReferenceChange,
  customers,
  customersLoading,
  customersError,
  selectedCustomerId,
  onSelectCustomer,
  onCreateCustomer,
  onAddProduct,
  onRemoveProduct,
  onClearCart,
  onClose,
  onConfirmSale,
  submitting,
  errorMessage,
}: CheckoutSheetProps) {
  const [customerSearch, setCustomerSearch] = useState("");
  const [customerFormOpen, setCustomerFormOpen] = useState(false);

  const methods = useMemo<PaymentMethod[]>(() => {
    if (paymentMethods.length > 0) {
      return paymentMethods;
    }
    return [
      { code: "cash", label: "Efectivo", requires_customer: false, enabled: true },
      { code: "sinpe", label: "SINPE Móvil", requires_customer: false, enabled: true },
      { code: "credit", label: "Fiado", requires_customer: true, enabled: true },
      { code: "card", label: "Tarjeta", requires_customer: false, enabled: false },
    ];
  }, [paymentMethods]);

  const activeMethod = methods.find((method) => method.code === selectedMethodCode);
  const requiresCustomer =
    selectedMethodCode === "credit" || activeMethod?.requires_customer === true;

  const filteredCustomers = useMemo(() => {
    const query = customerSearch.trim().toLowerCase();
    if (!query) return customers;
    return customers.filter(
      (customer) =>
        customer.name.toLowerCase().includes(query) ||
        customer.phone.toLowerCase().includes(query)
    );
  }, [customers, customerSearch]);

  const selectedCustomer = customers.find((c) => c.id === selectedCustomerId) ?? null;
  const activeCustomers = filteredCustomers.filter((customer) => customer.is_active);

  const canConfirm =
    items.length > 0 &&
    !submitting &&
    Boolean(activeMethod?.enabled) &&
    selectedMethodCode !== "card" &&
    (!requiresCustomer ||
      (selectedCustomerId !== null && selectedCustomer?.is_active === true));

  if (!open) return null;

  return (
    <div
      className="modal-backdrop modal-backdrop--sheet"
      role="dialog"
      aria-modal="true"
      aria-labelledby="checkout-title"
    >
      <div className="checkout-sheet">
        <div className="checkout-sheet__header">
          <div>
            <h2 id="checkout-title">Cobrar venta</h2>
            <p className="checkout-sheet__subtitle">
              {items.reduce((sum, line) => sum + line.quantity, 0)} artículo(s)
            </p>
          </div>
          <div className="checkout-sheet__header-actions">
            <button
              type="button"
              className="btn btn--soft-danger btn--sm"
              onClick={onClearCart}
              disabled={submitting}
            >
              Vaciar
            </button>
            <button
              type="button"
              className="btn btn--outline btn--sm"
              onClick={onClose}
              disabled={submitting}
            >
              Volver
            </button>
          </div>
        </div>

        <div className="checkout-sheet__scroll">
          <section className="sheet-section" aria-label="Resumen de productos">
            <ul className="cart-list">
              {items.map((item) => (
                <li key={item.product.id} className="cart-row">
                  <div className="cart-row__info">
                    <strong>{item.product.name}</strong>
                    <span>
                      {formatCrc(item.product.price_crc)} c/u
                    </span>
                  </div>
                  <div className="cart-row__right">
                    <div className="mini-controls">
                      <button
                        type="button"
                        className="qty-btn qty-btn--sm qty-btn--minus"
                        onClick={() => onRemoveProduct(item)}
                        aria-label={`Quitar uno de ${item.product.name}`}
                      >
                        −
                      </button>
                      <span className="qty-display qty-display--sm">{item.quantity}</span>
                      <button
                        type="button"
                        className="qty-btn qty-btn--sm qty-btn--plus"
                        onClick={() => onAddProduct(item)}
                        aria-label={`Agregar uno de ${item.product.name}`}
                      >
                        +
                      </button>
                    </div>
                    <strong className="cart-row__total">
                      {formatCrc(calcLineTotalCrc(item.product.price_crc, item.quantity))}
                    </strong>
                  </div>
                </li>
              ))}
            </ul>
          </section>

          <section className="sheet-section">
            <h3 className="sheet-section__title">Método de pago</h3>
            <div className="method-grid">
              {methods.map((method) => {
                const isSelected = method.code === selectedMethodCode;
                const isEnabled = method.enabled && method.code !== "card";
                const label = method.label || DEFAULT_METHOD_LABELS[method.code] || method.code;
                return (
                  <button
                    key={method.code}
                    type="button"
                    disabled={!isEnabled}
                    className={`method-pill${isSelected ? " method-pill--selected" : ""}${
                      !isEnabled ? " method-pill--disabled" : ""
                    }`}
                    onClick={() => onSelectMethod(method.code)}
                  >
                    <span className="method-pill__label">{label}</span>
                    {!isEnabled && (
                      <span className="method-pill__hint">Deshabilitada en v1</span>
                    )}
                    {isEnabled && method.requires_customer && (
                      <span className="method-pill__hint">Requiere cliente</span>
                    )}
                  </button>
                );
              })}
            </div>
          </section>

          {selectedMethodCode === "sinpe" && (
            <section className="sheet-section">
              <label htmlFor="sinpe-ref" className="sheet-section__title">
                Referencia SINPE (opcional)
              </label>
              <input
                id="sinpe-ref"
                type="text"
                className="text-input"
                placeholder="Ej. número de comprobante"
                value={sinpeReference}
                onChange={(event) => onSinpeReferenceChange(event.target.value)}
              />
            </section>
          )}

          {requiresCustomer && (
            <section className="sheet-section">
              <div className="sheet-section__row">
                <h3 className="sheet-section__title">Seleccionar cliente (obligatorio)</h3>
                {selectedCustomer && (
                  <span className="selected-chip">{selectedCustomer.name}</span>
                )}
              </div>
              <button
                type="button"
                className="btn btn--outline"
                onClick={() => setCustomerFormOpen((openState) => !openState)}
              >
                {customerFormOpen ? "Cancelar nuevo cliente" : "+ Nuevo cliente"}
              </button>

              <input
                type="search"
                className="text-input"
                placeholder="Buscar cliente por nombre o teléfono…"
                value={customerSearch}
                onChange={(event) => setCustomerSearch(event.target.value)}
              />

              {customersLoading ? (
                <p className="muted-note">Cargando clientes…</p>
              ) : customersError ? (
                <p className="alert alert--danger" role="alert">
                  No se pudo cargar la lista de clientes: {customersError}
                </p>
              ) : activeCustomers.length === 0 ? (
                <p className="alert alert--amber">
                  No hay clientes activos que coincidan. Cree un cliente o cambie la búsqueda.
                </p>
              ) : (
                <ul className="customer-picker">
                  {activeCustomers.map((customer) => {
                    const selected = customer.id === selectedCustomerId;
                    const projected = customer.balance_crc + totalCrc;
                    const exceeds = projected > customer.credit_limit_crc;
                    return (
                      <li key={customer.id}>
                        <button
                          type="button"
                          className={`customer-option${selected ? " customer-option--selected" : ""}${
                            exceeds ? " customer-option--warning" : ""
                          }`}
                          onClick={() => onSelectCustomer(customer.id)}
                        >
                          <span className="customer-option__avatar" aria-hidden="true">
                            {getInitials(customer.name)}
                          </span>
                          <span className="customer-option__meta">
                            <strong>{customer.name}</strong>
                            <span>
                              Saldo: {formatCrc(customer.balance_crc)} · Límite:{" "}
                              {formatCrc(customer.credit_limit_crc)}
                            </span>
                            {exceeds && (
                              <span className="customer-option__warn-text">
                                Excede por {formatCrc(projected - customer.credit_limit_crc)}
                              </span>
                            )}
                          </span>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              )}
              {customerFormOpen && (
                <div className="customer-form-inline">
                  <h4>Nuevo cliente</h4>
                  <CustomerForm
                    onSave={onCreateCustomer}
                    onCancel={() => setCustomerFormOpen(false)}
                    onSaved={(customer) => {
                      onSelectCustomer(customer.id);
                      setCustomerSearch("");
                      setCustomerFormOpen(false);
                    }}
                  />
                </div>
              )}
            </section>
          )}

          {errorMessage && (
            <div className="alert alert--danger" role="alert">
              {errorMessage}
            </div>
          )}
        </div>

        <div className="checkout-sheet__footer">
          <div className="checkout-total">
            <span>Total a cobrar</span>
            <strong>{formatCrc(totalCrc)}</strong>
          </div>
          <button
            type="button"
            className="btn btn--primary btn--lg btn--full"
            disabled={!canConfirm}
            onClick={onConfirmSale}
          >
            {submitting
              ? "Registrando cobro…"
              : `Confirmar cobro ${formatCrc(totalCrc)}`}
          </button>
        </div>
      </div>
    </div>
  );
}
