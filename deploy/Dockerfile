FROM node:22-alpine AS frontend-build

WORKDIR /workspace/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM nginx:1.27-alpine AS frontend
COPY --from=frontend-build /workspace/frontend/dist/ /usr/share/nginx/html/
COPY deploy/nginx.conf /etc/nginx/conf.d/default.conf

FROM python:3.12-slim AS backend

WORKDIR /app
RUN pip install --no-cache-dir "fastapi>=0.110,<1" "uvicorn[standard]>=0.29,<1" "python-multipart>=0.0.9"
COPY backend/app/ /app/app/
COPY deploy/run_api.py /app/run_api.py
COPY deploy/backup.py /app/backup.py

ENV POS_DB_PATH=/data/pos.db \
    POS_MEDIA_DIR=/media \
    PYTHONUNBUFFERED=1
EXPOSE 8000
CMD ["uvicorn", "run_api:app", "--host", "0.0.0.0", "--port", "8000"]
