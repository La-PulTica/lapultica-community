const crcFormatter = new Intl.NumberFormat("es-CR", {
  maximumFractionDigits: 0,
  minimumFractionDigits: 0,
});

/**
 * Formats an integer colón (CRC) amount without decimals.
 */
export function formatCrc(amount: number): string {
  const safeInt = Math.trunc(Number.isFinite(amount) ? amount : 0);
  return `₡${crcFormatter.format(safeInt)}`;
}

/**
 * Computes integer line total for a product quantity.
 */
export function calcLineTotalCrc(unitPriceCrc: number, quantity: number): number {
  return Math.trunc(unitPriceCrc) * Math.trunc(quantity);
}
