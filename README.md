# Plano · SaaS multi-tenant Gestión de proyectos

**Plano** es una aplicación de gestión de proyectos multi-tenant construida con FastAPI (Backend) + React + PostgreSQL con RLS + Redis.

## Tabla de contenido

1. [Arquitectura](#arquitectura)
2. [Requisitos previos](#requisitos-previos)
3. [Desarrollo local](#desarrollo-local)
4. [Docker](#docker)
5. [CI/CD](#ci-cd)
6. [Pruebas](#pruebas)
7. [Despliegue](#despliegue)
8. [Comandos útiles](#comandos-útiles)

## Arquitectura

- **Backend**: FastAPI 0.168.4 + SQLAlchemy 2 + psycopg3 + PostgreSQL 16 con Row Level Security (RLS)
- **Frontend**: React 19.3 + react-router-dom 7 + Vite 7 + TypeScript 5.9 + @vitejs/plugin-react 5.2
- **Base de datos**: PostgreSQL con RLS (Row Level Security), roles `app_runtime` (aplicación) y `auth_fn_owner` (funciones de seguridad)
- **Cache/Rate limit**: Redis 7
- **Autenticación**: JWT HS256 con `kid` rotation, Argon2id para passwords, refresh tokens en HttpOnly cookie
- **Seguridad**: Headers de seguridad, rate limiting por IP, RLS, audit logging, CSP, sin cabecera `Server`

## Requisitos previos

- Python 3.12+
- Node.js 22+
- Docker y Docker Compose (opcional, para entorno aislado)
- `py` (Python launcher) o `python` en tu PATH

## Desarrollo local

### 1. Contenedores de prueba (recomendado)

Los contenedores de prueba están preconfigurados y se ejecutan en puertos alternos para no conflictuar con instalaciones locales:

```powershell
# Iniciar contenedores de prueba (Postgres en 55432, Redis en 6379)
docker compose -f docker-test.yaml up -d

# Verificar que están corriendo
docker exec saas-test-db pg_isready -U postgres -d saas_test
docker exec saas-test-redis redis-cli ping

# Ejecutar migraciones y provisionar roles
.\backend\.venv\Scripts\python.exe -m alembic upgrade head
.\backend\.venv\Scripts\python.exe scripts\provision_roles.py

# Configurar variables de entorno y correr la API
$env:DATABASE_URL='postgresql+psycopg://app_runtime:dev_app_pw@localhost:55432/saas_test'
$env:MIGRATION_DATABASE_URL='postgresql+psycopg://postgres:postgres@localhost:55432/saas_test'
$env:REDIS_URL='redis://localhost:6379/0'
$env:APP_ORIGIN='http://localhost:8000'
$env:APP_HOST='localhost,127.0.0.1,testserver'
$env:COOKIE_SECURE='false'
$env:ENV='dev'
$env:DOCS_ENABLED='true'
$env:METRICS_TOKEN='change-me-metrics-token'

.\backend\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### 2. Instalación directa (Windows)

```powershell
# 1. Backend
py -m venv .venv
.\.venv\Scripts\activate.ps1
py -m pip install -r backend\requirements.lock
# Asegúrate de tener libpq instalado y en el PATH para psycopg3

# 2. Frontend
npm install  # o npm ci
npm run build

# 3. Iniciar
py -m uvicorn app.main:app --host 127.0.0.1 --port 8000
# En otro terminal:
npm run dev  # Vite en http://localhost:5173
```

### 3. Scripts útiles

- `scripts\smoke.sh` - Prueba de humo básica
- `scripts\provision_roles.py` - Provisiona roles en PostgreSQL

## Docker

### docker compose (desarrollo local)

Levanta Postgres, Redis y la API:

```yaml
# compose.yaml - ver documentación Día 4 §8.3
services:
  db: postgres:16
  redis: redis:7-alpine
  api: build: .
    ports: ["8000:8000"]
    depends_on: [migrate, redis]
```

### Dockerfile (raíz del repo)

Multi-stage build:
- `node:22-alpine` → build frontend, output a `/web/dist`
- `python:3.12-slim` → FastAPI + uvicorn, non-root uid 10001
- `--require-hashes` en `pip install`
- `uvicorn --workers 2 --proxy-headers --no-server-header`

## CI/CD

### `.github/workflows/ci.yml`

Three jobs: `backend`, `frontend`, `secrets`, `image`.

- **Backend**: postgres + redis servicios, `pip install --require-hashes -r requirements.lock`, `ruff check .`, `alembic upgrade head && python scripts/provision_roles.py`, `pytest -q --maxfail=5`, `pip-audit -r requirements.lock`
- **Frontend**: `npm ci`, `npm audit --audit-level=high`, `npm run build`
- **Secrets**: gitleaks escaneo sobre todo el historial
- **Image**: `docker build -t saas-app:${GITHUB_SHA} .`, Trivy scan

## Pruebas

```powershell
# Desde el directorio backend
$env:DATABASE_URL='postgresql+psycopg://app_runtime:dev_app_pw@localhost:55432/saas_test'
$env:MIGRATION_DATABASE_URL='postgresql+psycopg://postgres:postgres@localhost:55432/saas_test'
$env:REDIS_URL='redis://localhost:6379/0'
pytest -q --tb=short
```

Suite de tests cubierta:
- `test_smoke.py` (3 tests)
- `test_auth.py` (15 tests)
- `test_projects_tasks.py` (7 tests)
- `test_rbac_abac.py` (9 tests)
- `test_isolation.py` (5 tests)
- `test_invitations.py` (8 tests)
- `test_errors_headers.py` (16 tests)
- `test_ratelimit.py` (20 tests)
- `test_tenant_members.py` (7 tests)
- `test_audit.py` (4 tests)
- `test_ops.py` (27 tests: T17 introspección, T18 settings, health/cookie, docs 404)

## Despliegue

### Pasos de producción

1. Crear PostgreSQL 16 y Redis gestionados con backups automáticos
2. Configurar variables en el gestor de secretos: `ENV=prod`, `COOKIE_SECURE=true`, `DOCS_ENABLED=false`
3. Ejecutar `alembic upgrade head && python scripts/provision_roles.py` como comando previo al deploy
4. Desplegar imagen Docker con `APP_ORIGIN` y `APP_HOST` ajustados al dominio con TLS
5. Ejecutar `scripts/smoke.sh https://tudominio.com`
6. Verificar CI en verde (tests, pip-audit, npm audit, gitleaks, Trivy)

### Variables de entorno en producción

| Variable | Valor obligatorio | Notas |
|---|---|---|
| `ENV` | `prod` | |
| `COOKIE_SECURE` | `true` | |
| `DOCS_ENABLED` | `false` | Deshabilita `/docs` y `/openapi.json` (retorna 404 problem+json) |
| `METRICS_TOKEN` | >0 | Protege el endpoint `/metrics` |
| `DATABASE_URL` | Usando rol `app_runtime` | No superuser |
| `REFRESH_COOKIE_NAME` | Empezando con `__Secure-` | Recomendado: `__Secure-rt` |

## Estructura de roles y permisos

- **Roles**: `owner` (dueño), `admin` (administrador), `member` (miembro), `viewer` (lector)
- **Reglas clave**:
  - Último owner → 409 `LAST_OWNER` si se intenta degradar/eliminar
  - No-self-role-status-edit (403 a menos que último owner → 409)
  - Miembro removido => refresh tokens revocados server-side
  - PATCH en removed → 404
  - Admin no puede tocar owners/admins pero puede cambiar role a member/viewer

## API pública (SEC-AZ-21)

Rutas sin requerimiento de permiso (accessible sin autenticar):

| Ruta | Método |
|---|---|
| `/auth/register` | POST |
| `/auth/login` | POST |
| `/auth/refresh` | POST |
| `/auth/logout` | POST |
| `/invitations/preview` | GET |
| `/invitations/accept` | GET/POST |
| `/health/*` | GET |

Cualquier otra ruta requiere dependencia de permiso (`require(...)`).

## Git operations

> **No se inicializa git en este reposo.** El usuario debe ejecutar los siguientes comandos para versionar el proyecto:

```powershell
git init
git add .
git commit -m "feat: initial commit - Plano SaaS multi-tenant"
git remote add origin <URL-del-repo>
git branch -M main
git push -u origin main
```

## Desarrollo

- **Frontend**: `npm run dev` (Vite), `npm run build` (producción)
- **Backend**: `uvicorn app.main:app --host 127.0.0.1 --port 8000`
- **Tests**: `pytest -q`
- **Lint**: `ruff check .`
- **Type check frontend**: `npx tsc --noEmit` (incluido en `npm run build`)

## Seguridad

- Password policy: 12-128 caracteres, ninguna regla de composición, lista negra de contraseñas locales
- Rate limits (por IP): login 20/min + email 5/min, register IP 5/h, invitations preview/accept 10/min, refresh 30/min
- RLS: políticas por defecto SELECT/INSERT sobre `app_runtime`; `set_config('app.tenant_id', :tid, true)` por request
- Headers de seguridad: CSP, HSTS, X-Content-Type-Options, sem Server header
- JWT: Argon2id timing equalization, `kid` rotation actual/previous