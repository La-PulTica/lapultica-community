import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ApiError,
  CreditLimitConflictError,
  createCustomer,
  createSale,
  fetchCustomers,
  fetchFavoriteProducts,
  fetchPaymentMethods,
  fetchProductByBarcode,
  fetchProducts,
  recordCustomerPayment,
  updateCustomer,
} from "./api/client";
import { CameraScannerModal } from "./components/CameraScannerModal";
import { CatalogSupportView } from "./components/CatalogSupportView";
import { CheckoutSheet } from "./components/CheckoutSheet";
import { CreditLimitModal } from "./components/CreditLimitModal";
import { CreditsView } from "./components/CreditsView";
import { ProductCard } from "./components/ProductCard";
import { ReceiptView } from "./components/ReceiptView";
import { SalesView } from "./components/SalesView";
import { useHidScanner } from "./hooks/useHidScanner";
import type {
  CartItem,
  CreditLimitExceededDetail,
  Customer,
  CustomerInput,
  PaymentMethod,
  Product,
  SaleReceipt,
} from "./types";
import { calcLineTotalCrc, formatCrc } from "./utils/currency";
import {
  playSaleCompleted,
  playScanSuccess,
  playScanWarning,
} from "./utils/sound";

interface ToastMessage {
  kind: "success" | "warning" | "danger";
  text: string;
}

type AppMode = "caja" | "fiados" | "ventas" | "catalogo";

export default function App() {
  const [activeMode, setActiveMode] = useState<AppMode>("caja");
  const [products, setProducts] = useState<Product[]>([]);
  const [favoriteProducts, setFavoriteProducts] = useState<Product[]>([]);
  const [loadingProducts, setLoadingProducts] = useState<boolean>(true);
  const [productsError, setProductsError] = useState<string | null>(null);

  const [paymentMethods, setPaymentMethods] = useState<PaymentMethod[]>([]);
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [customersLoading, setCustomersLoading] = useState<boolean>(false);
  const [customersError, setCustomersError] = useState<string | null>(null);

  const [searchQuery, setSearchQuery] = useState<string>("");
  const [cart, setCart] = useState<Record<number, CartItem>>({});

  const [scannerOpen, setScannerOpen] = useState<boolean>(false);
  const [checkoutOpen, setCheckoutOpen] = useState<boolean>(false);

  const [selectedMethodCode, setSelectedMethodCode] = useState<string>("cash");
  const [sinpeReference, setSinpeReference] = useState<string>("");
  const [selectedCustomerId, setSelectedCustomerId] = useState<number | null>(null);

  const [submittingSale, setSubmittingSale] = useState<boolean>(false);
  const [checkoutError, setCheckoutError] = useState<string | null>(null);
  const [creditLimitDetail, setCreditLimitDetail] =
    useState<CreditLimitExceededDetail | null>(null);
  const [receipt, setReceipt] = useState<SaleReceipt | null>(null);

  const [toast, setToast] = useState<ToastMessage | null>(null);
  const [isOnline, setIsOnline] = useState<boolean>(
    typeof navigator === "undefined" ? true : navigator.onLine
  );

  const toastTimerRef = useRef<number | null>(null);
  const searchInputRef = useRef<HTMLInputElement | null>(null);

  const showToast = useCallback((kind: ToastMessage["kind"], text: string) => {
    if (toastTimerRef.current !== null) {
      window.clearTimeout(toastTimerRef.current);
    }
    setToast({ kind, text });
    toastTimerRef.current = window.setTimeout(() => {
      setToast(null);
      toastTimerRef.current = null;
    }, 2800);
  }, []);

  useEffect(() => {
    const handleOnline = () => setIsOnline(true);
    const handleOffline = () => setIsOnline(false);
    window.addEventListener("online", handleOnline);
    window.addEventListener("offline", handleOffline);
    return () => {
      window.removeEventListener("online", handleOnline);
      window.removeEventListener("offline", handleOffline);
    };
  }, []);

  const loadProducts = useCallback(async (query?: string) => {
    setLoadingProducts(true);
    setProductsError(null);
    try {
      const list = await fetchProducts(query);
      setProducts(list);
    } catch (error) {
      setProductsError(
        error instanceof Error ? error.message : "No se pudieron cargar los productos."
      );
    } finally {
      setLoadingProducts(false);
    }
  }, []);

  const loadCustomers = useCallback(async () => {
    setCustomersLoading(true);
    setCustomersError(null);
    try {
      const list = await fetchCustomers();
      setCustomers(list);
    } catch (error) {
      setCustomersError(
        error instanceof Error ? error.message : "No se pudieron cargar los clientes."
      );
    } finally {
      setCustomersLoading(false);
    }
  }, []);

  const loadFavorites = useCallback(async () => {
    try {
      setFavoriteProducts(await fetchFavoriteProducts());
    } catch (error) {
      showToast(
        "danger",
        error instanceof Error ? error.message : "No se pudieron cargar los favoritos."
      );
    }
  }, [showToast]);

  const handleCreateCustomer = useCallback(async (input: CustomerInput) => {
    const saved = await createCustomer(input);
    setCustomers((current) =>
      [...current.filter((customer) => customer.id !== saved.id), saved].sort(
        (left, right) => left.name.localeCompare(right.name)
      )
    );
    setCustomersError(null);
    return saved;
  }, []);

  const handleUpdateCustomer = useCallback(
    async (customerId: number, input: CustomerInput) => {
      const saved = await updateCustomer(customerId, input);
      setCustomers((current) =>
        [...current.filter((customer) => customer.id !== saved.id), saved].sort(
          (left, right) => left.name.localeCompare(right.name)
        )
      );
      setCustomersError(null);
      return saved;
    },
    []
  );

  const handleRecordPayment = useCallback(
    async (
      customerId: number,
      amountCrc: number,
      method: "cash" | "sinpe"
    ): Promise<Customer> => {
      const response = await recordCustomerPayment(customerId, amountCrc, method);
      setCustomers((current) =>
        current.map((customer) =>
          customer.id === response.customer.id ? response.customer : customer
        )
      );
      showToast("success", `Abono registrado: ${formatCrc(amountCrc)}`);
      return response.customer;
    },
    [showToast]
  );

  useEffect(() => {
    void loadProducts();
    void fetchPaymentMethods()
      .then((methods) => {
        setPaymentMethods(methods);
        const firstEnabled = methods.find((method) => method.enabled);
        if (firstEnabled) {
          setSelectedMethodCode(firstEnabled.code);
        }
      })
      .catch(() => {
        // Fallback labels remain available in CheckoutSheet.
      });
    void loadCustomers();
    void loadFavorites();
  }, [loadProducts, loadCustomers, loadFavorites]);

  const addProduct = useCallback((product: Product) => {
    setCart((prev) => {
      const existing = prev[product.id];
      const nextQty = existing ? existing.quantity + 1 : 1;
      return {
        ...prev,
        [product.id]: { product, quantity: nextQty },
      };
    });
  }, []);

  const removeProduct = useCallback((product: Product) => {
    setCart((prev) => {
      const existing = prev[product.id];
      if (!existing) return prev;
      if (existing.quantity <= 1) {
        const copy = { ...prev };
        delete copy[product.id];
        return copy;
      }
      return {
        ...prev,
        [product.id]: { product, quantity: existing.quantity - 1 },
      };
    });
  }, []);

  const clearCart = useCallback(() => {
    setCart({});
    setSinpeReference("");
    setSelectedCustomerId(null);
    setCheckoutError(null);
    setCheckoutOpen(false);
  }, []);

  const handleBarcodeLookup = useCallback(
    async (rawCode: string) => {
      const barcode = rawCode.trim();
      if (!barcode) return;
      try {
        const product = await fetchProductByBarcode(barcode);
        if (!product.active) {
          playScanWarning();
          showToast("warning", `${product.name} está inactivo.`);
          return;
        }
        addProduct(product);
        playScanSuccess();
        showToast("success", `+1 ${product.name} (${formatCrc(product.price_crc)})`);
        setSearchQuery("");
      } catch (error) {
        playScanWarning();
        if (error instanceof ApiError && error.status === 404) {
          showToast("warning", `Código no encontrado: ${barcode}`);
        } else {
          showToast("danger", "Error al buscar el código de barras.");
        }
      }
    },
    [addProduct, showToast]
  );

  const handleCameraBarcode = useCallback(
    (code: string) => {
      void handleBarcodeLookup(code);
    },
    [handleBarcodeLookup]
  );

  const closeScanner = useCallback(() => setScannerOpen(false), []);

  // HID USB/Bluetooth barcode scanner support whenever modals aren't open.
  useHidScanner({
    enabled:
      activeMode === "caja" &&
      !scannerOpen &&
      !checkoutOpen &&
      !creditLimitDetail &&
      !receipt,
    onScan: (code) => {
      void handleBarcodeLookup(code);
    },
  });

  const handleSearchSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    const cleaned = searchQuery.trim();
    if (!cleaned) {
      void loadProducts();
      return;
    }
    const localExact = products.find((product) => product.barcode === cleaned);
    if (localExact) {
      addProduct(localExact);
      playScanSuccess();
      showToast("success", `+1 ${localExact.name} (${formatCrc(localExact.price_crc)})`);
      setSearchQuery("");
      return;
    }
    // Numeric barcode heuristic: look up via /api/products/barcode/{barcode}.
    if (/^\d{4,}$/.test(cleaned)) {
      void handleBarcodeLookup(cleaned);
      return;
    }
    void loadProducts(cleaned);
  };

  const filteredProducts = useMemo(() => {
    const query = searchQuery.trim().toLowerCase();
    if (!query) return products;
    return products.filter(
      (product) =>
        product.name.toLowerCase().includes(query) ||
        product.barcode.toLowerCase().includes(query)
    );
  }, [products, searchQuery]);

  const cartItems = useMemo(() => Object.values(cart), [cart]);

  const totalItems = useMemo(
    () => cartItems.reduce((sum, item) => sum + item.quantity, 0),
    [cartItems]
  );

  const totalCrc = useMemo(
    () =>
      cartItems.reduce(
        (sum, item) => sum + calcLineTotalCrc(item.product.price_crc, item.quantity),
        0
      ),
    [cartItems]
  );

  const selectedCustomerName = useMemo(() => {
    const found = customers.find((customer) => customer.id === selectedCustomerId);
    return found?.name ?? (selectedCustomerId ? `Cliente #${selectedCustomerId}` : "cliente");
  }, [customers, selectedCustomerId]);

  const submitSale = useCallback(
    async (confirmCreditOverride: boolean) => {
      if (cartItems.length === 0) return;

      const activeMethod = paymentMethods.find((m) => m.code === selectedMethodCode);
      if ((activeMethod && !activeMethod.enabled) || selectedMethodCode === "card") {
        setCheckoutError("Este método de pago no está disponible en la versión 1.");
        return;
      }
      const needsCustomer =
        selectedMethodCode === "credit" || activeMethod?.requires_customer === true;

      const selectedCustomer = customers.find(
        (customer) => customer.id === selectedCustomerId
      );
      if (needsCustomer && !selectedCustomer?.is_active) {
        setCheckoutError("El pago fiado requiere seleccionar un cliente activo.");
        return;
      }

      setSubmittingSale(true);
      setCheckoutError(null);

      try {
        const response = await createSale({
          items: cartItems.map((item) => ({
            product_id: item.product.id,
            quantity: item.quantity,
          })),
          payments: [
            {
              payment_method_code: selectedMethodCode,
              amount_crc: totalCrc,
              reference:
                selectedMethodCode === "sinpe" && sinpeReference.trim()
                  ? sinpeReference.trim()
                  : null,
            },
          ],
          customer_id: needsCustomer ? selectedCustomerId : null,
          confirm_credit_override: confirmCreditOverride,
        });

        playSaleCompleted();
        setCreditLimitDetail(null);
        setCheckoutOpen(false);
        setReceipt(response.receipt);
        setCart({});
        setSinpeReference("");
        setSelectedCustomerId(null);
        void loadCustomers();
      } catch (error) {
        if (error instanceof CreditLimitConflictError) {
          playScanWarning();
          setCreditLimitDetail(error.detail);
          return;
        }
        playScanWarning();
        setCheckoutError(
          error instanceof Error ? error.message : "No se pudo registrar la venta."
        );
      } finally {
        setSubmittingSale(false);
      }
    },
    [
      cartItems,
      paymentMethods,
      selectedMethodCode,
      selectedCustomerId,
      customers,
      totalCrc,
      sinpeReference,
      loadCustomers,
    ]
  );

  const handleOpenCheckout = () => {
    if (cartItems.length === 0) return;
    setCheckoutError(null);
    setCheckoutOpen(true);
    void loadCustomers();
  };

  return (
    <div className="app-shell">
      <header className="top-bar no-print">
        <div className="brand">
          <img
            src="/logo-full.svg"
            alt="La PulTica"
            className="brand__logo brand__logo--full"
          />
          <img
            src="/logo-icon.svg"
            alt="La PulTica"
            className="brand__logo brand__logo--icon"
          />
          <div className="brand__text">
            <h1 className="brand__title">La PulTica</h1>
            <p className="brand__subtitle">
                {activeMode === "caja"
                  ? "Modo Caja"
                  : activeMode === "fiados"
                    ? "Fiados"
                    : activeMode === "ventas"
                      ? "Ventas"
                        : "Productos / Inventario"}
            </p>
          </div>
        </div>
        <div className="top-bar__status">
          <span className={`status-dot${isOnline ? " status-dot--online" : " status-dot--offline"}`}>
            {isOnline ? "En línea" : "Sin conexión"}
          </span>
        </div>
      </header>

      <nav className="mode-nav no-print" aria-label="Modos de trabajo">
        <button
          type="button"
          className={`mode-nav__item${activeMode === "caja" ? " mode-nav__item--active" : ""}`}
          aria-current={activeMode === "caja" ? "page" : undefined}
          onClick={() => setActiveMode("caja")}
        >
          Caja
        </button>
        <button
          type="button"
          className={`mode-nav__item${activeMode === "fiados" ? " mode-nav__item--active" : ""}`}
          aria-current={activeMode === "fiados" ? "page" : undefined}
          onClick={() => {
            setActiveMode("fiados");
            void loadCustomers();
          }}
        >
          Fiados
        </button>
        <button
          type="button"
          className={`mode-nav__item${activeMode === "ventas" ? " mode-nav__item--active" : ""}`}
          aria-current={activeMode === "ventas" ? "page" : undefined}
          onClick={() => setActiveMode("ventas")}
        >
          Ventas
        </button>
        <button
          type="button"
          className={`mode-nav__item${activeMode === "catalogo" ? " mode-nav__item--active" : ""}`}
          aria-current={activeMode === "catalogo" ? "page" : undefined}
          onClick={() => setActiveMode("catalogo")}
        >
          Productos / Inventario
        </button>
      </nav>

      {activeMode === "caja" && <section className="scanner-bar no-print" aria-label="Búsqueda y escáner">
        <form className="scanner-bar__form" onSubmit={handleSearchSubmit}>
          <label htmlFor="caja-search" className="sr-only">
            Buscar producto o escanear código de barras
          </label>
          <input
            ref={searchInputRef}
            id="caja-search"
            type="search"
            className="scanner-input"
            placeholder="Buscar producto o escanear código (USB/BT)…"
            value={searchQuery}
            onChange={(event) => setSearchQuery(event.target.value)}
            autoComplete="off"
          />
          {searchQuery && (
            <button
              type="button"
              className="btn-icon-clear"
              onClick={() => {
                setSearchQuery("");
                void loadProducts();
                searchInputRef.current?.focus();
              }}
              aria-label="Limpiar búsqueda"
            >
              ×
            </button>
          )}
          <button
            type="button"
            className="btn btn--camera"
            onClick={() => setScannerOpen(true)}
            aria-label="Abrir escáner con cámara"
          >
            <svg
              width="22"
              height="22"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2.2"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <path d="M3 7V5a2 2 0 0 1 2-2h2" />
              <path d="M17 3h2a2 2 0 0 1 2 2v2" />
              <path d="M21 17v2a2 2 0 0 1-2 2h-2" />
              <path d="M7 21H5a2 2 0 0 1-2-2v-2" />
              <line x1="7" y1="12" x2="17" y2="12" />
            </svg>
            <span>Cámara</span>
          </button>
        </form>
      </section>}

      {toast && (
        <div className={`toast toast--${toast.kind} no-print`} role="status" aria-live="polite">
          {toast.text}
        </div>
      )}

      {activeMode === "caja" && <main className="catalog-area no-print">
        {favoriteProducts.length > 0 && (
          <section className="favorite-quick-access" aria-labelledby="favorites-title">
            <div className="favorite-quick-access__heading">
              <h2 id="favorites-title">Favoritos</h2>
              <span>Agregar al carrito con un toque</span>
            </div>
            <div className="favorite-quick-access__list">
              {favoriteProducts.map((product) => (
                <button
                  type="button"
                  className="favorite-quick-card"
                  key={product.id}
                  onClick={() => {
                    addProduct(product);
                    playScanSuccess();
                    showToast("success", `+1 ${product.name} (${formatCrc(product.price_crc)})`);
                  }}
                >
                  {product.image_url ? (
                    <img src={product.image_url} alt="" loading="lazy" />
                  ) : (
                    <span className="favorite-quick-card__placeholder" aria-hidden="true">
                      {product.name.slice(0, 1).toUpperCase()}
                    </span>
                  )}
                  <span className="favorite-quick-card__name">{product.name}</span>
                  <strong>{formatCrc(product.price_crc)}</strong>
                </button>
              ))}
            </div>
          </section>
        )}
        {loadingProducts ? (
          <div className="state-card">
            <p>Cargando productos…</p>
          </div>
        ) : productsError ? (
          <div className="state-card state-card--error">
            <p>{productsError}</p>
            <button type="button" className="btn btn--primary" onClick={() => void loadProducts()}>
              Reintentar
            </button>
          </div>
        ) : filteredProducts.length === 0 ? (
          <div className="state-card">
            <p>No se encontraron productos.</p>
            {searchQuery && (
              <button
                type="button"
                className="btn btn--outline"
                onClick={() => {
                  setSearchQuery("");
                  void loadProducts();
                }}
              >
                Ver todo el catálogo
              </button>
            )}
          </div>
        ) : (
          <div className="product-grid" aria-label="Productos">
            {filteredProducts.map((product) => (
              <ProductCard
                key={product.id}
                product={product}
                quantity={cart[product.id]?.quantity ?? 0}
                onAdd={addProduct}
                onRemove={removeProduct}
              />
            ))}
          </div>
        )}
      </main>}

      {activeMode === "fiados" && (
        <CreditsView
          customers={customers}
          loading={customersLoading}
          error={customersError}
          onRefresh={() => void loadCustomers()}
          onRecordPayment={handleRecordPayment}
          onCreateCustomer={handleCreateCustomer}
          onUpdateCustomer={handleUpdateCustomer}
        />
      )}

      {activeMode === "ventas" && <SalesView />}

      {activeMode === "catalogo" && (
        <CatalogSupportView
          onCatalogChanged={() => {
            void loadProducts();
            void loadFavorites();
          }}
        />
      )}

      {activeMode === "caja" && <footer className="checkout-bar no-print" aria-label="Barra de cobro">
        <div className="checkout-bar__summary">
          <span className="checkout-bar__count">
            {totalItems === 0 ? "Carrito vacío" : `${totalItems} artículo${totalItems === 1 ? "" : "s"}`}
          </span>
          <strong className="checkout-bar__total">{formatCrc(totalCrc)}</strong>
        </div>

        <div className="checkout-bar__actions">
          {totalItems > 0 && (
            <button
              type="button"
              className="btn btn--soft-danger checkout-bar__clear"
              onClick={clearCart}
              aria-label="Cancelar venta actual"
            >
              Deshacer
            </button>
          )}
          <button
            type="button"
            className="btn btn--primary checkout-bar__pay"
            disabled={totalItems === 0}
            onClick={handleOpenCheckout}
          >
            Cobrar {totalItems > 0 ? formatCrc(totalCrc) : ""}
          </button>
        </div>
      </footer>}

      <CameraScannerModal
        open={scannerOpen}
        onClose={closeScanner}
        onDetected={handleCameraBarcode}
      />

      <CheckoutSheet
        open={checkoutOpen}
        items={cartItems}
        totalCrc={totalCrc}
        paymentMethods={paymentMethods}
        selectedMethodCode={selectedMethodCode}
        onSelectMethod={(code) => {
          setSelectedMethodCode(code);
          setCheckoutError(null);
        }}
        sinpeReference={sinpeReference}
        onSinpeReferenceChange={setSinpeReference}
        customers={customers}
        customersLoading={customersLoading}
        customersError={customersError}
        selectedCustomerId={selectedCustomerId}
        onSelectCustomer={setSelectedCustomerId}
        onCreateCustomer={handleCreateCustomer}
        onAddProduct={(item) => addProduct(item.product)}
        onRemoveProduct={(item) => removeProduct(item.product)}
        onClearCart={clearCart}
        onClose={() => setCheckoutOpen(false)}
        onConfirmSale={() => void submitSale(false)}
        submitting={submittingSale}
        errorMessage={checkoutError}
      />

      <CreditLimitModal
        detail={creditLimitDetail}
        customerName={selectedCustomerName}
        submitting={submittingSale}
        onCancel={() => setCreditLimitDetail(null)}
        onConfirmOverride={() => void submitSale(true)}
      />

      <ReceiptView
        receipt={receipt}
        onNewSale={() => {
          setReceipt(null);
          searchInputRef.current?.focus();
        }}
      />
    </div>
  );
}
