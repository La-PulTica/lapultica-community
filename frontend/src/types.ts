/**
 * Public product shape returned by GET /api/products and GET /api/products/barcode/{barcode}.
 * Note: cost_crc is intentionally omitted in Caja v1.
 */
export interface Product {
  id: number;
  barcode: string;
  name: string;
  price_crc: number;
  image_url: string | null;
  active: boolean;
  updated_at: string;
  cost_crc?: number;
  stock_qty: number;
  is_favorite: boolean;
  favorite_order: number | null;
}

export interface ProductInput {
  barcode: string;
  name: string;
  price_crc: number;
  cost_crc: number;
  stock_qty: number;
  is_active: boolean;
  is_favorite: boolean;
  favorite_order: number | null;
}

export interface PaymentMethod {
  code: string;
  label: string;
  requires_customer: boolean;
  enabled: boolean;
}

export interface Customer {
  id: number;
  name: string;
  phone: string;
  credit_limit_crc: number;
  balance_crc: number;
  notes: string;
  is_active: boolean;
  created_at: string;
}

export interface CustomerInput {
  name: string;
  phone: string;
  credit_limit_crc: number;
  notes: string;
  is_active: boolean;
}

export interface SalesSummary {
  sales_count: number;
  total_crc: number;
  avg_ticket_crc: number;
  by_payment_method: {
    cash_crc: number;
    sinpe_crc: number;
    credit_crc: number;
  };
  by_day: {
    date: string;
    sales_count: number;
    total_crc: number;
  }[];
}

export interface SaleSummaryDetail {
  sale_id: number;
  created_at: string;
  payment_method: string;
  customer_name: string | null;
  total_crc: number;
  items: {
    barcode: string;
    name: string;
    qty: number;
    unit_price_crc: number;
    line_total_crc: number;
  }[];
}

export interface SalesSummaryResponse {
  summary: SalesSummary;
  detail?: SaleSummaryDetail[];
}

export interface CreditPaymentResponse {
  entry: {
    id: number;
    customer_id: number;
    sale_id: number | null;
    entry_type: "payment";
    payment_method_code: "cash" | "sinpe";
    amount_crc: number;
    created_at: string;
  };
  customer: Customer;
}

export interface CatalogImportRow {
  row_number: number;
  action: "create" | "update" | "unchanged";
  barcode: string;
  name: string;
  price_crc: number;
  cost_crc: number | null;
  image_url: string | null;
  existing_product_id: number | null;
  previous_name?: string | null;
  previous_price_crc?: number | null;
  previous_cost_crc?: number | null;
}

export interface CatalogImportError {
  row_number: number;
  field: string;
  message: string;
  raw_value: string | null;
}

export interface CatalogImportPreview {
  summary: {
    total_rows: number;
    create_count: number;
    update_count: number;
    unchanged_count: number;
    error_count: number;
    has_cost_column: boolean;
    can_apply: boolean;
  };
  creates: CatalogImportRow[];
  updates: CatalogImportRow[];
  unchanged: CatalogImportRow[];
  errors: CatalogImportError[];
}

export interface CatalogImportResult {
  created_count: number;
  updated_count: number;
  unchanged_count: number;
  error_count: number;
  created_ids: number[];
  updated_ids: number[];
  errors: CatalogImportError[];
}

export interface CartItem {
  product: Product;
  quantity: number;
}

export interface SaleItemPayload {
  quantity: number;
  product_id?: number;
  barcode?: string;
}

export interface SalePaymentPayload {
  payment_method_code: string;
  amount_crc: number;
  reference?: string | null;
}

export interface CreateSaleRequest {
  items: SaleItemPayload[];
  payments: SalePaymentPayload[];
  customer_id?: number | null;
  confirm_credit_override?: boolean;
}

export interface ReceiptItem {
  product_id: number;
  barcode: string;
  name: string;
  unit_price_crc: number;
  quantity: number;
  line_total_crc: number;
}

export interface ReceiptPayment {
  id: number;
  payment_method_code: string;
  label: string;
  amount_crc: number;
  reference: string | null;
}

export interface SaleReceipt {
  sale_id: number;
  store_name: string;
  currency: string;
  created_at: string;
  status: string;
  customer: {
    id: number;
    name: string | null;
  } | null;
  items: ReceiptItem[];
  subtotal_crc: number;
  total_crc: number;
  payments: ReceiptPayment[];
  summary_text: string;
}

export interface SalePaymentResponse {
  id: number;
  sale_id: number;
  payment_method_code: string;
  amount_crc: number;
  reference: string | null;
}

export interface CreateSaleResponse {
  id: number;
  created_at: string;
  subtotal_crc: number;
  total_crc: number;
  customer_id: number | null;
  status: string;
  payments: SalePaymentResponse[];
  receipt: SaleReceipt;
}

export interface CreditLimitExceededDetail {
  message: string;
  customer_id: number;
  balance_crc: number;
  credit_limit_crc: number;
  charge_crc: number;
  exceeded_by_crc: number;
  requires_confirmation: boolean;
}
