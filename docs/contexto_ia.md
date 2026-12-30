# Contexto técnico — La PulTica Community

Este documento describe el propósito, la arquitectura y las invariantes de **La PulTica Community**, un POS sencillo y autoalojable para comercios independientes.

## Objetivo

- Operar Caja, catálogo, fiados, clientes, ventas y reportes básicos.
- Usar código de barras y escaneo por cámara o HID.
- Guardar fotos de productos localmente.
- Permitir favoritos rápidos en Caja.
- Mantener montos y cantidades monetarias como enteros en CRC.
- Ejecutarse con Docker/Compose y SQLite WAL.
- Mantener respaldos locales de base y media.

## Arquitectura

- **Backend:** FastAPI y SQLite.
- **Dominio:** `backend/app/core/` contiene modelos, conexiones, repositorios y servicios de ventas, pagos y fiados.
- **Plugins:** `backend/app/plugins/` contiene extensiones cargables.
- **API:** `backend/app/api/` contiene los routers HTTP.
- **Frontend:** React, Vite, TypeScript y PWA.
- **Despliegue:** Docker, Compose y proxy/Nginx.

`margin_report` y `escpos_printer` son ideas opcionales o futuras. No son módulos obligatorios ni módulos cerrados que falten en la implementación actual.

## SQLite e infraestructura

- La base utiliza `pos.db` en modo WAL.
- `pos.db-wal` y `pos.db-shm` forman parte del estado activo y no deben compartirse entre entornos.
- Los datos y las fotos viven en volúmenes persistentes separados.
- Los respaldos deben usar una instantánea SQLite consistente y archivar media sin copiar WAL/SHM en caliente.
- Desarrollo y producción deben usar bases, volúmenes y configuraciones aislados.

## Contrato monetario

- Todos los montos y totales CRC se representan como enteros.
- No usar floats ni strings numéricas para precios, costos, límites o pagos.
- `price_crc` debe ser mayor que cero.
- `cost_crc` debe ser mayor o igual que cero y solo puede exponerse en Inventario/Productos.
- `stock_qty` debe ser mayor o igual que cero.
- Los promedios monetarios se calculan como enteros CRC y con redondeo definido por el sistema.

## Catálogo

- El código de barras es obligatorio y único.
- Los datos públicos de productos no incluyen `cost_crc`.
- Las fotos son opcionales y se almacenan en el volumen de media.
- Los favoritos pueden tener orden y agregarse desde Caja sin menús anidados.
- La importación `.xlsx`/`.csv` admite productos sin foto.

## Ventas y fiados

- Una venta conserva una instantánea de sus artículos mediante `sale_items`.
- Las líneas de pago se registran en `sale_payments`.
- `cash` y `sinpe` no requieren cliente.
- `credit` requiere cliente.
- Un fiado compara `balance_crc + total_crc` con `credit_limit_crc`.
- Al superar el límite, la API devuelve `exceeded_by_crc` y exige confirmación explícita.
- Los abonos registran el método de pago empleado.
- Los teléfonos se pueden comparar normalizando separadores y dígitos sin crear ni fusionar clientes silenciosamente.

## Reportes

- Las consultas de ventas usan la zona `America/Costa_Rica`.
- Los límites de fecha se convierten a UTC cuando corresponda.
- Los pagos divididos se suman por método y se representan claramente.
- Los detalles de artículo incluyen cantidad, precio unitario y total de línea.
- Los reportes no exponen `cost_crc`.

## Reglas de desarrollo

- No modificar lógica de negocio, esquema, migraciones, archivos ejecutables ni invariantes fuera del alcance solicitado.
- Conservar compatibilidad y aislamiento entre desarrollo y producción.
- Agregar pruebas para cambios reales de comportamiento.
- No incluir secretos, datos personales, dominios privados, direcciones internas ni rutas propias del entorno.
