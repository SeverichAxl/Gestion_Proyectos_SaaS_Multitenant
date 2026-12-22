# Plano — Dockerfile multi-stage (raíz del repo)
# Etapa 1: build frontend
FROM node:22-alpine AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci --audit-level=high
COPY frontend/ .
RUN npm run build

# Etapa 2: build api FastAPI
FROM python:3.12-slim AS api
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

# Sistema + usuario no-root (uid 1001, coincide con docs SEC-SE)
RUN adduser --system --uid 1001 app && chown -R app /app

# Instalar dependencias (requirements.lock generado con --generate-hashes)
COPY backend/requirements.lock .
RUN pip install --no-cache-dir --require-hashes -r requirements.lock

# Copiar código backend
COPY backend/ .

# Copiar build frontend desde la etapa web
COPY --from=web /web/dist ./static

# Cambiar a usuario no-root
USER app

EXPOSE 8000

# Healthcheck
HEALTHCHECK --interval=30s --timeout=3s \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://localhost:8000/health/live').status==200 else 1)"

# Uvicorn con 2 workers, proxy headers, sin header de servidor (SEC-HD-05)
CMD ["uvicorn","app.main:app","--host","0.0.0.0","--port","8000","--workers","2","--proxy-headers","--no-server-header"]