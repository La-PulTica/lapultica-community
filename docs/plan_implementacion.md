# Plan de implementación — La PulTica Community

La aplicación es un POS PWA autoalojable para pulperías y comercios independientes. El alcance se organiza por módulos sin cambiar su contrato base.

## Objetivo funcional

1. Caja rápida con búsqueda, escáner, favoritos, carrito y cobro.
2. Catálogo con código de barras, fotos locales e inventario.
3. Ventas con efectivo, SINPE Móvil y fiado.
4. Clientes, límites de crédito y abonos.
5. Reportes básicos por fecha y método de pago.
6. Despliegue Docker/Compose con respaldo local.

## Arquitectura prevista

| Capa | Responsabilidad |
| --- | --- |
| `backend/app/core/` | Modelos, SQLite WAL, repositorios, ventas y fiados |
| `backend/app/api/` | Rutas HTTP y validación |
| `backend/app/plugins/` | Importadores y extensiones opcionales |
| `frontend/src/` | PWA Caja, Inventario, Fiados y reportes |
| `deploy/` | Contenedores, volúmenes, proxy y respaldos |

## Invariantes

- Los montos CRC son enteros: ningún float, booleano o string numérico puede utilizarse como importe.
- `price_crc > 0`, `cost_crc >= 0` y `stock_qty >= 0`.
- `cost_crc` solo se expone en el flujo de Inventario/Productos.
- Los totales, promedios y límites se representan en CRC enteros.
- Una venta conserva el código de barras, nombre, cantidad y precio unitario vendidos.
- `sale_payments` registra los pagos asociados a cada venta.
- Fiado requiere cliente y exige confirmación al exceder su límite.
- SQLite permanece en modo WAL y conserva la migración/versionado existente.
- Desarrollo y producción usan bases y media aisladas.

## Flujo de Caja

- Mostrar favoritos y búsqueda sin menús anidados.
- Soportar cámara HID/cámara y lector HID.
- Mantener cantidades y totales enteros.
- Permitir efectivo, SINPE Móvil y fiado.
- Presentar el ticket electrónico sin exponer costo de producto.

## Flujo de catálogo e inventario

- Crear y editar por código de barras, nombre, precio, costo, existencia y estado.
- Detectar códigos duplicados con una respuesta clara.
- Permitir tomar o subir fotos JPG/JPEG, PNG o WebP con validación real y límite de tamaño.
- Guardar fotos en media persistente y conservar la vista previa.
- Mantener compatibilidad con importación `.xlsx`/`.csv`.

## Flujo de clientes y fiados

- Registrar nombre, teléfono, límite, notas y estado.
- Normalizar teléfonos para detectar duplicados sin modificar o fusionar automáticamente.
- Crear un cliente rápidamente desde Caja al seleccionar fiado.
- Registrar cargos y abonos en `credit_ledger`.
- Recalcular el saldo derivado desde cargos y abonos.

## Ventas y reportes

- Filtrar ventas por fechas civiles de `America/Costa_Rica`.
- Convertir rangos a UTC al consultar `created_at`.
- Agregar ventas y totales por método de pago y por día.
- Calcular promedios como enteros CRC.
- Opcionalmente incluir detalle de artículos sin `cost_crc`.
- Mantener pagos divididos en `sale_payments`.

## Despliegue y respaldos

- Ejecutar API y frontend con Compose.
- Usar `/data/pos.db` para SQLite y `/media` para fotos.
- Exponer solo el frontend/proxy; no publicar directamente FastAPI.
- Usar volúmenes aislados y rutas de respaldo dedicadas.
- Crear respaldos con `sqlite3.Connection.backup()` mientras WAL está activo.
- Archivar media, verificar integridad y aplicar retención.
- Usar HTTPS para habilitar cámara en navegadores móviles.

## Ideas opcionales/futuras

`margin_report` y `escpos_printer` son extensiones posibles, no módulos cerrados que deban existir ni requisitos de una fase actual. Cualquier implementación futura debe mantener las APIs, invariantes y aislamiento de datos existentes.
