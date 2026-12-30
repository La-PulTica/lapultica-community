# Despliegue

La PulTica Community puede ejecutarse con Docker/Compose. El despliegue debe conservar datos y fotos en volúmenes persistentes aislados.

## Desarrollo

Copie el ejemplo de variables si desea personalizar el puerto:

```sh
cp deploy/.env.example .env
docker compose -f deploy/compose.yaml --env-file .env up --build -d
```

Abra `http://localhost:8085` por defecto. Para cambiar el puerto, ajuste `WEB_PORT` en `.env`.

Los volúmenes `pos-data` y `pos-media` contienen respectivamente SQLite y las fotos. SQLite utiliza los archivos `pos.db-wal` y `pos.db-shm` junto con `pos.db` dentro de `/data`.

## Producción

```sh
cp deploy/.env.example .env.production
docker compose -f deploy/compose.prod.yaml --env-file .env.production up --build -d
```

El perfil de producción usa un nombre de proyecto propio, el puerto `PROD_WEB_PORT` (8086 por defecto) y volúmenes separados:

- `lapultica-prod-data`: `/data`
- `lapultica-prod-media`: `/media`
- `PROD_BACKUP_DIR`: directorio persistente del host montado como `/backups`

No comparta los volúmenes de base de datos, WAL/SHM o media entre desarrollo y producción.

## Variables

| Variable | Predeterminado | Uso |
| --- | --- | --- |
| `WEB_PORT` | `8085` | Puerto público de desarrollo |
| `PROD_WEB_PORT` | `8086` | Puerto público de producción |
| `PROD_BACKUP_DIR` | `./backups/prod` | Directorio persistente de respaldos |
| `POS_BACKUP_RETENTION_DAYS` | `14` | Retención de archivos de respaldo |

Las rutas internas `POS_DB_PATH=/data/pos.db`, `POS_MEDIA_DIR=/media` y `POS_BACKUP_DIR=/backups` son administradas por Compose.

## HTTPS

La cámara del navegador requiere un contexto seguro. Publique el puerto de Compose mediante HTTPS con un proxy reverso o túnel de su elección. El origen debe apuntar al host y puerto configurados; no publique directamente el puerto interno de FastAPI.

Ejemplo genérico:

```text
pos.ejemplo.com -> http://127.0.0.1:8086
```

## Respaldos

El respaldo usa la API SQLite `sqlite3.Connection.backup()` para crear una instantánea consistente mientras SQLite mantiene WAL activo. También archiva las fotos locales.

```sh
docker compose -f deploy/compose.prod.yaml --env-file .env.production exec -T api python /app/backup.py
```

Puede programarlo con el planificador del sistema. Ejemplo diario:

```cron
15 2 * * * cd /opt/lapultica-pos && docker compose -f deploy/compose.prod.yaml --env-file .env.production exec -T api python /app/backup.py >> /var/log/lapultica-backup.log 2>&1
```

El archivo generado es `lapultica-backup-<UTC>.tar.gz` y contiene `pos.db` y `media/`. Compruébelo periódicamente y practique restauraciones en volúmenes aislados.

Para restaurar, detenga la aplicación, extraiga el `pos.db` al volumen de datos y `media/` al volumen de fotos, y vuelva a iniciar el servicio. No restaure sobre una base activa ni copie los archivos `-wal`/`-shm` como parte del respaldo.
