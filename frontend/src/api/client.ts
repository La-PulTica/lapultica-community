import type {
  CreateSaleRequest,
  CreateSaleResponse,
  CatalogImportPreview,
  CatalogImportResult,
  CreditLimitExceededDetail,
  CreditPaymentResponse,
  Customer,
  CustomerInput,
  PaymentMethod,
  Product,
  ProductInput,
  SaleReceipt,
  SalesSummaryResponse,
} from "../types";

export class ApiError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export class CreditLimitConflictError extends Error {
  readonly detail: CreditLimitExceededDetail;

  constructor(detail: CreditLimitExceededDetail) {
    super(detail.message);
    this.name = "CreditLimitConflictError";
    this.detail = detail;
  }
}

const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/$/, "");

function buildUrl(path: string): string {
  return `${API_BASE}${path}`;
}

async function parseErrorMessage(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown };
    if (typeof body.detail === "string") {
      return body.detail;
    }
    if (body.detail && typeof body.detail === "object" && "message" in body.detail) {
      return String((body.detail as { message: unknown }).message);
    }
  } catch {
    // Fall back to status text.
  }
  return response.statusText || `Error HTTP ${response.status}`;
}

function isCreditLimitDetail(detail: unknown): detail is CreditLimitExceededDetail {
  return (
    typeof detail === "object" &&
    detail !== null &&
    "exceeded_by_crc" in detail &&
    "credit_limit_crc" in detail &&
    "balance_crc" in detail
  );
}

export async function fetchProducts(
  query?: string,
  activeOnly = true
): Promise<Product[]> {
  const params = new URLSearchParams({ active_only: String(activeOnly) });
  const trimmed = query?.trim();
  if (trimmed) {
    params.set("q", trimmed);
  }
  const response = await fetch(buildUrl(`/api/products?${params.toString()}`));
  if (!response.ok) {
    throw new ApiError(await parseErrorMessage(response), response.status);
  }
  return (await response.json()) as Product[];
}

export async function fetchInventoryProducts(
  query?: string,
  activeOnly = false
): Promise<Product[]> {
  const params = new URLSearchParams({ active_only: String(activeOnly) });
  const trimmed = query?.trim();
  if (trimmed) params.set("q", trimmed);
  const response = await fetch(
    buildUrl(`/api/products/inventory?${params.toString()}`)
  );
  if (!response.ok) {
    throw new ApiError(await parseErrorMessage(response), response.status);
  }
  return (await response.json()) as Product[];
}

export async function fetchFavoriteProducts(): Promise<Product[]> {
  const response = await fetch(buildUrl("/api/products/favorites"));
  if (!response.ok) {
    throw new ApiError(await parseErrorMessage(response), response.status);
  }
  return (await response.json()) as Product[];
}

export async function createProduct(payload: ProductInput): Promise<Product> {
  const response = await fetch(buildUrl("/api/products"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    throw new ApiError(await parseErrorMessage(response), response.status);
  }
  return (await response.json()) as Product;
}

export async function updateProduct(
  productId: number,
  payload: ProductInput
): Promise<Product> {
  const response = await fetch(buildUrl(`/api/products/${productId}`), {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    throw new ApiError(await parseErrorMessage(response), response.status);
  }
  return (await response.json()) as Product;
}

export async function fetchProductByBarcode(barcode: string): Promise<Product> {
  const encoded = encodeURIComponent(barcode.trim());
  const response = await fetch(buildUrl(`/api/products/barcode/${encoded}`));
  if (!response.ok) {
    throw new ApiError(await parseErrorMessage(response), response.status);
  }
  return (await response.json()) as Product;
}

export async function fetchPaymentMethods(): Promise<PaymentMethod[]> {
  const response = await fetch(buildUrl("/api/payment-methods?enabled_only=false"));
  if (!response.ok) {
    throw new ApiError(await parseErrorMessage(response), response.status);
  }
  return (await response.json()) as PaymentMethod[];
}

export async function fetchCustomers(query?: string): Promise<Customer[]> {
  const params = new URLSearchParams();
  const trimmed = query?.trim();
  if (trimmed) {
    params.set("q", trimmed);
  }
  const suffix = params.toString() ? `?${params.toString()}` : "";
  const response = await fetch(buildUrl(`/api/customers${suffix}`));
  if (!response.ok) {
    throw new ApiError(await parseErrorMessage(response), response.status);
  }
  return (await response.json()) as Customer[];
}

export async function createCustomer(payload: CustomerInput): Promise<Customer> {
  const response = await fetch(buildUrl("/api/customers"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    throw new ApiError(await parseErrorMessage(response), response.status);
  }
  return (await response.json()) as Customer;
}

export async function updateCustomer(
  customerId: number,
  payload: CustomerInput
): Promise<Customer> {
  const response = await fetch(buildUrl(`/api/customers/${customerId}`), {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    throw new ApiError(await parseErrorMessage(response), response.status);
  }
  return (await response.json()) as Customer;
}

export async function fetchSalesSummary(
  fromDate: string,
  toDate: string,
  includeItems: boolean
): Promise<SalesSummaryResponse> {
  const params = new URLSearchParams({
    from_date: fromDate,
    to_date: toDate,
    include_items: String(includeItems),
  });
  const response = await fetch(
    buildUrl(`/api/sales/summary?${params.toString()}`)
  );
  if (!response.ok) {
    throw new ApiError(await parseErrorMessage(response), response.status);
  }
  return (await response.json()) as SalesSummaryResponse;
}

export async function recordCustomerPayment(
  customerId: number,
  amountCrc: number,
  paymentMethodCode: "cash" | "sinpe"
): Promise<CreditPaymentResponse> {
  const response = await fetch(buildUrl(`/api/customers/${customerId}/payments`), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      amount_crc: amountCrc,
      payment_method_code: paymentMethodCode,
    }),
  });
  if (!response.ok) {
    throw new ApiError(await parseErrorMessage(response), response.status);
  }
  return (await response.json()) as CreditPaymentResponse;
}

export async function previewCatalogImport(file: File): Promise<CatalogImportPreview> {
  const formData = new FormData();
  formData.append("file", file);
  const response = await fetch(buildUrl("/api/catalog/import/preview"), {
    method: "POST",
    body: formData,
  });
  if (!response.ok) {
    throw new ApiError(await parseErrorMessage(response), response.status);
  }
  return (await response.json()) as CatalogImportPreview;
}

export async function applyCatalogImport(file: File): Promise<CatalogImportResult> {
  const formData = new FormData();
  formData.append("file", file);
  const response = await fetch(buildUrl("/api/catalog/import/apply"), {
    method: "POST",
    body: formData,
  });
  if (!response.ok) {
    throw new ApiError(await parseErrorMessage(response), response.status);
  }
  return (await response.json()) as CatalogImportResult;
}

export async function updateProductPrice(
  productId: number,
  priceCrc: number
): Promise<Product> {
  const response = await fetch(buildUrl(`/api/products/${productId}`), {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ price_crc: priceCrc }),
  });
  if (!response.ok) {
    throw new ApiError(await parseErrorMessage(response), response.status);
  }
  return (await response.json()) as Product;
}

export async function uploadProductImage(
  productId: number,
  file: File
): Promise<Product> {
  const formData = new FormData();
  formData.append("file", file);
  const response = await fetch(buildUrl(`/api/products/${productId}/image`), {
    method: "PUT",
    body: formData,
  });
  if (!response.ok) {
    throw new ApiError(await parseErrorMessage(response), response.status);
  }
  return (await response.json()) as Product;
}

export async function deleteProductImage(productId: number): Promise<Product> {
  const response = await fetch(buildUrl(`/api/products/${productId}/image`), {
    method: "DELETE",
  });
  if (!response.ok) {
    throw new ApiError(await parseErrorMessage(response), response.status);
  }
  return (await response.json()) as Product;
}

export async function createSale(
  payload: CreateSaleRequest
): Promise<CreateSaleResponse> {
  const response = await fetch(buildUrl("/api/sales"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });

  if (response.status === 409) {
    const body = (await response.json()) as { detail?: unknown };
    if (isCreditLimitDetail(body.detail)) {
      throw new CreditLimitConflictError(body.detail);
    }
  }

  if (!response.ok) {
    throw new ApiError(await parseErrorMessage(response), response.status);
  }

  return (await response.json()) as CreateSaleResponse;
}

export async function fetchSaleReceipt(saleId: number): Promise<SaleReceipt> {
  const response = await fetch(buildUrl(`/api/sales/${saleId}/receipt?format=json`));
  if (!response.ok) {
    throw new ApiError(await parseErrorMessage(response), response.status);
  }
  return (await response.json()) as SaleReceipt;
}
