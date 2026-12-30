# Contribuir a La PulTica Community

Las contribuciones son bienvenidas. Mantengan propuestas pequeñas, verificables y separadas de cambios no solicitados.

## Antes de enviar

- Lea `docs/contexto_ia.md` y `docs/plan_implementacion.md`.
- No cambie montos, precios o totales a floats o strings numéricos; los importes CRC deben permanecer como enteros.
- No cambie el esquema SQLite ni el modo WAL fuera de una migración versionada aprobada.
- Mantenga aislados datos, fotos, volúmenes y configuraciones de desarrollo y producción.
- No incluya secretos, datos personales, direcciones internas, rutas privadas ni información de infraestructura.

## Entorno y pruebas

Backend:

```sh
python -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
.venv/bin/python -m pip install pytest httpx
PYTHONPATH=backend .venv/bin/python -m pytest backend/tests -q
```

En Windows, active el entorno con `\.venv\Scripts\Activate.ps1` y utilice `python`/`python -m pytest` según corresponda.

Para auditar las dependencias de `uvicorn[standard]` en Linux:

```sh
python -m pip install --dry-run -r backend/requirements.txt
python -m pip inspect
python -m pip show uvicorn uvloop httptools websockets watchfiles
```

Frontend:

```sh
cd frontend
npm ci
npm run build
npm run typecheck
```

Docker:

```sh
docker compose -f deploy/compose.yaml config
docker compose -f deploy/compose.yaml up --build -d
```

## Pull requests

Incluya:

- Propósito y alcance.
- Archivos y comportamiento afectados.
- Comandos ejecutados y resultados.
- Migraciones, pruebas o configuración nueva, si aplica.
- Separación clara entre cambios comunitarios y opciones futuras o privadas.

No anuncie compatibilidad ni identidad oficial sin cumplir `TRADEMARK.md`.

## Autoría y DCO

Este proyecto utiliza un Developer Certificate of Origin (DCO) sencillo. Al enviar un cambio, firme cada commit con:

```text
git commit -s -m "Breve descripción"
```

El `Signed-off-by` confirma que usted tiene derecho a aportar el contenido bajo AGPL-3.0-only y acepta registrarlo bajo esa licencia.

No existe actualmente una CLA. Si se necesita reutilizar una contribución específica en una versión privada o Pro separada, ambas partes deberán acordar por escrito una cesión o licencia adicional antes de reutilizarla.
