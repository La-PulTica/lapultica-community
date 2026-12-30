import { useCallback, useEffect, useState } from "react";
import { ApiError, fetchSalesSummary } from "../api/client";
import type { SalesSummaryResponse } from "../types";
import { formatCrc } from "../utils/currency";

type DatePreset = "today" | "yesterday" | "last7" | "custom";

const COSTA_RICA_TIME_ZONE = "America/Costa_Rica";

function costaRicaDate(date = new Date()): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: COSTA_RICA_TIME_ZONE,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(date);
  const part = (type: Intl.DateTimeFormatPartTypes) =>
    parts.find((value) => value.type === type)?.value ?? "";
  return `${part("year")}-${part("month")}-${part("day")}`;
}

function shiftCalendarDate(date: string, days: number): string {
  const [year, month, day] = date.split("-").map(Number);
  const shifted = new Date(Date.UTC(year, month - 1, day + days));
  return [
    shifted.getUTCFullYear(),
    String(shifted.getUTCMonth() + 1).padStart(2, "0"),
    String(shifted.getUTCDate()).padStart(2, "0"),
  ].join("-");
}

function formatPaymentMethods(methods: string): string {
  const labels: Record<string, string> = {
    cash: "Efectivo",
    sinpe: "SINPE",
    credit: "Fiado",
    card: "Tarjeta",
  };
  return methods
    .split(" + ")
    .map((method) => labels[method] ?? method)
    .join(" + ");
}

export function SalesView() {
  const today = costaRicaDate();
  const [preset, setPreset] = useState<DatePreset>("today");
  const [fromDate, setFromDate] = useState(today);
  const [toDate, setToDate] = useState(today);
  const [includeItems, setIncludeItems] = useState(false);
  const [requestVersion, setRequestVersion] = useState(0);
  const [report, setReport] = useState<SalesSummaryResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!fromDate || !toDate) {
      setLoading(false);
      setError("Seleccione las dos fechas del rango.");
      setReport(null);
      return;
    }
    if (fromDate > toDate) {
      setLoading(false);
      setError("La fecha inicial no puede ser posterior a la final.");
      setReport(null);
      return;
    }

    let cancelled = false;
    setLoading(true);
    setError(null);
    void fetchSalesSummary(fromDate, toDate, includeItems)
      .then((result) => {
        if (!cancelled) setReport(result);
      })
      .catch((caught: unknown) => {
        if (cancelled) return;
        setReport(null);
        setError(
          caught instanceof ApiError || caught instanceof Error
            ? caught.message
            : "No se pudo consultar el resumen de ventas."
        );
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [fromDate, toDate, includeItems, requestVersion]);

  const applyPreset = useCallback((nextPreset: DatePreset) => {
    const currentDay = costaRicaDate();
    setPreset(nextPreset);
    if (nextPreset === "today") {
      setFromDate(currentDay);
      setToDate(currentDay);
    } else if (nextPreset === "yesterday") {
      const yesterday = shiftCalendarDate(currentDay, -1);
      setFromDate(yesterday);
      setToDate(yesterday);
    } else if (nextPreset === "last7") {
      setFromDate(shiftCalendarDate(currentDay, -6));
      setToDate(currentDay);
    }
    setRequestVersion((version) => version + 1);
  }, []);

  const summary = report?.summary;
  const detail = includeItems ? report?.detail ?? [] : [];

  return (
    <main className="support-area sales-area" aria-labelledby="sales-title">
      <div className="support-heading">
        <div>
          <h2 id="sales-title">Ventas</h2>
          <p>Resumen por fechas del calendario de Costa Rica.</p>
        </div>
      </div>

      <section className="support-panel sales-filters" aria-label="Filtros de ventas">
        <div className="sales-presets" role="group" aria-label="Rangos rápidos">
          <button
            type="button"
            className={`btn btn--outline${preset === "today" ? " sales-preset--active" : ""}`}
            onClick={() => applyPreset("today")}
          >
            Hoy
          </button>
          <button
            type="button"
            className={`btn btn--outline${preset === "yesterday" ? " sales-preset--active" : ""}`}
            onClick={() => applyPreset("yesterday")}
          >
            Ayer
          </button>
          <button
            type="button"
            className={`btn btn--outline${preset === "last7" ? " sales-preset--active" : ""}`}
            onClick={() => applyPreset("last7")}
          >
            Últimos 7 días
          </button>
          <button
            type="button"
            className={`btn btn--outline${preset === "custom" ? " sales-preset--active" : ""}`}
            onClick={() => setPreset("custom")}
          >
            Rango personalizado
          </button>
        </div>
        <div className="sales-date-fields">
          <label>
            Desde
            <input
              className="text-input"
              type="date"
              value={fromDate}
              onChange={(event) => {
                setPreset("custom");
                setFromDate(event.target.value);
              }}
            />
          </label>
          <label>
            Hasta
            <input
              className="text-input"
              type="date"
              value={toDate}
              onChange={(event) => {
                setPreset("custom");
                setToDate(event.target.value);
              }}
            />
          </label>
          <button
            type="button"
            className="btn btn--primary"
            onClick={() => setRequestVersion((version) => version + 1)}
          >
            Consultar
          </button>
        </div>
        <label className="sales-include-items">
          <input
            type="checkbox"
            checked={includeItems}
            onChange={(event) => setIncludeItems(event.target.checked)}
          />
          Incluir detalle de productos por venta
        </label>
      </section>

      {error && <p className="alert alert--danger" role="alert">{error}</p>}
      {loading && <div className="state-card"><p>Cargando resumen…</p></div>}

      {!loading && summary && (
        <>
          <section className="sales-summary-grid" aria-label="Resumen de ventas">
            <article className="sales-metric">
              <span>Ventas</span>
              <strong>{summary.sales_count}</strong>
            </article>
            <article className="sales-metric">
              <span>Total vendido</span>
              <strong>{formatCrc(summary.total_crc)}</strong>
            </article>
            <article className="sales-metric">
              <span>Promedio por venta</span>
              <strong>{formatCrc(summary.avg_ticket_crc)}</strong>
            </article>
            <article className="sales-metric">
              <span>Efectivo</span>
              <strong>{formatCrc(summary.by_payment_method.cash_crc)}</strong>
            </article>
            <article className="sales-metric">
              <span>SINPE</span>
              <strong>{formatCrc(summary.by_payment_method.sinpe_crc)}</strong>
            </article>
            <article className="sales-metric">
              <span>Fiado</span>
              <strong>{formatCrc(summary.by_payment_method.credit_crc)}</strong>
            </article>
          </section>

          <section className="support-panel" aria-labelledby="sales-by-day-title">
            <h3 id="sales-by-day-title">Desglose por día</h3>
            {summary.by_day.length === 0 ? (
              <p className="muted-note">No hay ventas en este rango.</p>
            ) : (
              <div className="sales-table-wrap">
                <table className="sales-table">
                  <thead>
                    <tr><th>Fecha</th><th>Ventas</th><th>Total</th></tr>
                  </thead>
                  <tbody>
                    {summary.by_day.map((day) => (
                      <tr key={day.date}>
                        <td>{day.date}</td>
                        <td>{day.sales_count}</td>
                        <td>{formatCrc(day.total_crc)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {includeItems && (
            <section className="sales-details" aria-label="Detalle de ventas">
              <h3>Detalle por venta</h3>
              {detail.length === 0 ? (
                <p className="muted-note">No hay ventas con productos en este rango.</p>
              ) : detail.map((sale) => (
                <article className="support-panel sales-detail" key={sale.sale_id}>
                  <header className="sales-detail__header">
                    <div>
                      <h4>Venta #{sale.sale_id}</h4>
                      <time dateTime={sale.created_at}>
                        {new Intl.DateTimeFormat("es-CR", {
                          dateStyle: "medium",
                          timeStyle: "short",
                          timeZone: COSTA_RICA_TIME_ZONE,
                        }).format(new Date(sale.created_at))}
                      </time>
                    </div>
                    <strong>{formatCrc(sale.total_crc)}</strong>
                  </header>
                  <p className="sales-detail__meta">
                    Pago: {formatPaymentMethods(sale.payment_method)}
                    {sale.customer_name ? ` · Cliente: ${sale.customer_name}` : ""}
                  </p>
                  <div className="sales-table-wrap">
                    <table className="sales-table">
                      <thead>
                        <tr>
                          <th>Barcode</th>
                          <th>Producto</th>
                          <th>Cantidad</th>
                          <th>Precio unitario</th>
                          <th>Total línea</th>
                        </tr>
                      </thead>
                      <tbody>
                        {sale.items.map((item, index) => (
                          <tr key={`${item.barcode}-${index}`}>
                            <td>{item.barcode}</td>
                            <td>{item.name}</td>
                            <td>{item.qty}</td>
                            <td>{formatCrc(item.unit_price_crc)}</td>
                            <td>{formatCrc(item.line_total_crc)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </article>
              ))}
            </section>
          )}
        </>
      )}
    </main>
  );
}
