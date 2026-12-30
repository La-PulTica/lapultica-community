# La PulTica Community

La PulTica Community es un punto de venta (POS) sencillo, ligero y autoalojable para pulperías y comercios independientes de Costa Rica.

Incluye catálogo con código de barras y fotos locales, Caja con productos favoritos, ventas con efectivo, SINPE Móvil y fiado simple, clientes y abonos, inventario, escaneo por cámara o teclado HID y tickets electrónicos/PWA.

## Objetivo

- Dar una operación rápida y usable desde escritorio y móvil.
- Mantener los datos bajo control del propietario mediante Docker/Compose.
- Usar SQLite en modo WAL y montos enteros en colones (CRC).
- Facilitar respaldos locales consistentes de base de datos y fotos.
- Mantener una arquitectura modular y extensible.

## Arquitectura

- `backend/`: API FastAPI, dominio, repositorios y SQLite WAL.
- `frontend/`: React, Vite, TypeScript y PWA.
- `deploy/`: Docker, Compose, proxy web y herramienta de respaldo.
- `docs/`: arquitectura, invariantes e implementación técnica.

La base se mantiene en `POS_DB_PATH` (por defecto `/data/pos.db`) y las fotos locales en `POS_MEDIA_DIR` (por defecto `/media`). Las instalaciones de desarrollo y producción deben usar volúmenes aislados.

## Inicio rápido

```sh
docker compose -f deploy/compose.yaml up --build -d
```

Abra `http://localhost:8085` o configure `WEB_PORT` para otro puerto.

Consulte [despliegue](/deploy/README.md) para variables, volúmenes, HTTPS y respaldos.

## Desarrollo

```sh
PYTHONPATH=backend pytest backend/tests -q
cd frontend
npm run build
docker compose -f deploy/compose.yaml config
```

## Licencia

La PulTica Community se distribuye bajo la licencia GNU Affero General Public License v3 (AGPLv3). Al ofrecer una versión modificada como servicio de red, las modificaciones deben estar disponibles conforme a esa licencia.

Consulte [LICENSE](./LICENSE) para el texto completo de la licencia y [TRADEMARK.md](./TRADEMARK.md) para la política de nombre y activos gráficos.

Las normas para contribuir, el DCO y el reporte responsable están en [CONTRIBUTING.md](./CONTRIBUTING.md) y [SECURITY.md](./SECURITY.md).
