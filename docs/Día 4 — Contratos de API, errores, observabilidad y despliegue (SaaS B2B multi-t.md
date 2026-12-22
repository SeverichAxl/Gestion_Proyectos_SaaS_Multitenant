# Día 4 — Contratos de API, errores, observabilidad y despliegue

**SaaS B2B multi-tenant (gestión de proyectos/equipos)** · Semana 1 · Base: ER del Día 2 y seguridad del Día 3 · Contract-first: este documento es la fuente; el agente implementa y exporta `openapi.json` para validarlo.

## 0. Decisiones del día

| Tema | Decisión | Por qué |
| --- | --- | --- |
| Transporte | **REST/JSON** sobre HTTPS, `/api/v1` | Es todo lo que el caso necesita; el agente genera OpenAPI gratis con FastAPI |
| WebSockets | **No en el MVP** (contrato reservado, §1) | Tiempo real es la Semana 3; implementarlo ahora es complejidad sin requisito |
| Colas | **No en el MVP** (§1) | El único trabajo asíncrono es enviar emails: `BackgroundTasks` tras el commit |
| Errores | **RFC 9457** (`application/problem+json`) con `code` estable | Contrato único, verificable y fácil de manejar en el frontend |
| Concurrencia | `version` en el body del `PATCH` de tareas | Detecta ediciones simultáneas sin bloqueos |
| Observabilidad | Logs JSON + `request_id` + métricas Prometheus + health | Conecta con los eventos de seguridad del Día 3 |
| Despliegue | **Una imagen** (API + SPA), mismo origen, migraciones como paso previo | Mínimo de piezas, sin CORS, rollback simple |

Prioridades: **P0** imprescindible para la demo · **P1** deseable · **P2** opcional. Si falta tiempo, implementar en ese orden.

## 1. Transportes

**REST (MVP).** Todo el catálogo del §4.

**WebSockets (reservado, NO implementar).** Si se implementa en la Semana 3: `GET /api/v1/ws` con upgrade; autenticación con un *ticket* de un solo uso (`POST /auth/ws-ticket`, válido 30 s) — nunca el JWT en la URL; mensajes `{"type","id","payload"}`; canal `tenant:{tid}` y verificación de membership al conectar y periódicamente.

**Colas (NO implementar).** Los emails de invitación se envían con `BackgroundTasks` **después** del commit, a través de una interfaz `EmailSender` (`ConsoleEmailSender` en dev imprime el link; `SmtpEmailSender` en prod). Si falla el envío: se registra el error y el admin usa `POST /invitations/{id}/resend`. En la Semana 4 esa interfaz pasa a una cola (arq/Celery) sin cambiar los endpoints.

## 2. Convenciones REST

- Base `/api/v1`. Un cambio incompatible crea `/api/v2`.
- JSON UTF-8, `snake_case`, IDs UUID, timestamps ISO 8601 UTC con `Z` (`2026-12-21T14:03:11Z`), `due_date` como `YYYY-MM-DD`.
- `POST` crea (201 + `Location`). `PATCH` actualiza solo los campos enviados; `null` explícito solo en campos anulables (`description`, `assignee_id`, `due_date`). `DELETE` → 204 (borrado lógico). No hay `PUT`.
- Listados: `limit` (1–100, def. 25) y `offset`; respuesta `Page`. Orden con `sort=-created_at` (prefijo `-` = descendente), solo campos en lista blanca por recurso.
- Prioridad de tarea: 1 baja, 2 media (default), 3 alta, 4 urgente.
- Concurrencia optimista solo en `tasks`: el `PATCH` **exige** `version`; el servidor ejecuta `UPDATE ... WHERE id=:id AND tenant_id=:tid AND version=:v` con `version = version + 1`. 0 filas → 409 `VERSION_CONFLICT`. Proyectos: última escritura gana (documentado).
- Cabeceras de respuesta: `X-Request-Id` siempre; `RateLimit-*` y `Retry-After` en 429.
- Orden de evaluación: 401 → 403 (rol) → 422 (validación) → 404 → 403 (ABAC) → 409/422 (negocio).
- Idempotencia: no en el MVP. Reservado `Idempotency-Key` para la Semana 2.
- Borrado de proyecto: sus tareas dejan de ser accesibles (404) porque el proyecto está borrado.

## 3. Esquemas compartidos

```jsonc
// AuthSuccess (login, register, select/switch-tenant, refresh, accept, change-password)
{ "status": "authenticated", "access_token": "eyJ...", "token_type": "Bearer", "expires_in": 900,
  "user": { "id": "uuid", "email": "ana@x.com", "full_name": "Ana" },
  "tenant": { "id": "uuid", "name": "Acme", "slug": "acme" }, "role": "owner" }

// TenantSelection (solo login con varios tenants; NO setea cookie)
{ "status": "tenant_selection_required", "selection_token": "eyJ...", "expires_in": 300,
  "tenants": [ { "id": "uuid", "name": "Acme", "slug": "acme", "role": "member" } ] }

// Tenant
{ "id": "uuid", "name": "Acme", "slug": "acme", "plan": "free", "status": "active", "created_at": "..." }

// Member  ("email" solo si el rol tiene member:read_email; si no, la clave se omite)
{ "user_id": "uuid", "full_name": "Ana", "email": "ana@x.com", "role": "member", "status": "active", "joined_at": "..." }

// Invitation (NUNCA incluye el token; en ENV=dev se agrega "dev_accept_url")
{ "id": "uuid", "email": "bob@x.com", "role": "member", "invited_by": "uuid|null", "expires_at": "...", "created_at": "..." }

// Project
{ "id": "uuid", "name": "Web", "description": "...|null", "status": "active|archived", "created_by": "uuid", "created_at": "...", "updated_at": "..." }

// Task
{ "id": "uuid", "project_id": "uuid", "title": "...", "description": "...|null", "status": "todo|in_progress|blocked|done",
  "priority": 2, "assignee_id": "uuid|null", "created_by": "uuid", "due_date": "2026-12-31|null", "version": 3,
  "created_at": "...", "updated_at": "..." }

// AuditEntry
{ "id": 101, "actor_user_id": "uuid|null", "entity_type": "task", "entity_id": "uuid", "action": "update",
  "changes": { "status": { "old": "todo", "new": "done" } }, "ip_address": "203.0.113.7", "created_at": "..." }

// Page<T>
{ "items": [ ], "total": 42, "limit": 25, "offset": 0 }
```

## 4. Catálogo de endpoints

Todas las rutas cuelgan de `/api/v1` salvo `/health/*` y `/metrics`. «Acceso» usa los códigos de permiso del Día 3 (§5.1); «+ABAC» indica la regla del Día 3 §5.2.

### Auth

| Ruta | Acceso | Entrada | Éxito | Errores propios | P |
| --- | --- | --- | --- | --- | --- |
| `POST /auth/register` | público | `email, password, full_name, tenant_name` | 201 AuthSuccess + cookie | 409 `EMAIL_TAKEN`, 422 `WEAK_PASSWORD` | P0 |
| `POST /auth/login` | público | `email, password` | 200 AuthSuccess + cookie ó TenantSelection | 401 `INVALID_CREDENTIALS`, 403 `NO_ACTIVE_MEMBERSHIP`, 429 | P0 |
| `POST /auth/select-tenant` | Bearer *selection token* | `tenant_id` | 200 AuthSuccess + cookie | 403 `FORBIDDEN` | P0 |
| `POST /auth/switch-tenant` | autenticado | `tenant_id` | 200 AuthSuccess + cookie | 403 `FORBIDDEN` | P1 |
| `POST /auth/refresh` | cookie + `X-Requested-With` | — | 200 AuthSuccess + cookie rotada | 401 `REFRESH_INVALID`, 403 `CSRF_FAILED` | P0 |
| `POST /auth/logout` | cookie + `X-Requested-With` | — | 204, cookie borrada | 403 `CSRF_FAILED` | P0 |
| `GET /auth/me` | autenticado | — | 200 `{user, tenant, role, permissions[]}` | — | P0 |
| `POST /auth/change-password` | autenticado | `current_password, new_password` | 200 AuthSuccess + cookie (revoca todas las sesiones) | 401 `INVALID_CREDENTIALS`, 422 `WEAK_PASSWORD` | P1 |

### Tenant y miembros

| Ruta | Acceso | Entrada | Éxito | Errores propios | P |
| --- | --- | --- | --- | --- | --- |
| `GET /tenant` | `tenant:read` | — | 200 Tenant | — | P0 |
| `PATCH /tenant` | `tenant:update` | `name` | 200 Tenant | — | P1 |
| `DELETE /tenant` | `tenant:delete` | `confirm_slug` | 204 (cierra el tenant y revoca sesiones) | 422 `CONFIRMATION_MISMATCH` | P2 |
| `GET /members` | `member:read` | `?status&limit&offset` | 200 Page\<Member> | — | P0 |
| `PATCH /members/{user_id}` | `member:update` + ABAC | `role?`, `status?` (`active`\|`suspended`), al menos uno | 200 Member | 403 `FORBIDDEN`, 409 `LAST_OWNER` | P0 |
| `DELETE /members/{user_id}` | `member:remove` + ABAC (o uno mismo) | — | 204: `status='removed'` y revoca sus refresh tokens | 409 `LAST_OWNER` | P0 |

### Invitaciones

| Ruta | Acceso | Entrada | Éxito | Errores propios | P |
| --- | --- | --- | --- | --- | --- |
| `POST /invitations` | `member:invite` + ABAC | `email, role` (`admin`\|`member`\|`viewer`) | 201 Invitation | 409 `INVITATION_ALREADY_PENDING`, 409 `ALREADY_MEMBER`, 403 si el rol no es invitable por el actor | P0 |
| `GET /invitations` | `invitation:read` | `?limit&offset` | 200 Page\<Invitation> (pendientes) | — | P0 |
| `DELETE /invitations/{id}` | `invitation:revoke` | — | 204 | 404 | P0 |
| `POST /invitations/{id}/resend` | `member:invite` | — | 200 Invitation (token y vencimiento nuevos) | 404 | P1 |
| `GET /invitations/preview` | público | `?token=` | 200 `{tenant_name, email, role, expires_at, user_exists}` | 404 `INVITATION_INVALID` | P0 |
| `POST /invitations/accept` | público | `token, password, full_name?` | 200 AuthSuccess + cookie | 404 `INVITATION_INVALID`, 401 `INVALID_CREDENTIALS`, 422 | P0 |

### Proyectos y tareas

| Ruta | Acceso | Entrada | Éxito | Errores propios | P |
| --- | --- | --- | --- | --- | --- |
| `GET /projects` | `project:read` | `?status&q&sort&limit&offset` | 200 Page\<Project> | — | P0 |
| `POST /projects` | `project:create` | `name, description?` | 201 Project | 409 `PROJECT_NAME_TAKEN` | P0 |
| `GET /projects/{id}` | `project:read` | — | 200 Project | 404 | P0 |
| `PATCH /projects/{id}` | `project:update` + ABAC | `name?, description?, status?` (`active`\|`archived`) | 200 Project | 409 `PROJECT_NAME_TAKEN` | P0 |
| `DELETE /projects/{id}` | `project:delete` | — | 204 | 404 | P0 |
| `GET /projects/{project_id}/tasks` | `task:read` | `?status&assignee_id&priority&due_before&q&sort&limit&offset` | 200 Page\<Task> | 404 | P0 |
| `POST /projects/{project_id}/tasks` | `task:create` | `title, description?, status?, priority?, assignee_id?, due_date?` | 201 Task | 409 `PROJECT_ARCHIVED`, 422 `ASSIGNEE_NOT_ACTIVE` | P0 |
| `GET /tasks/{id}` | `task:read` | — | 200 Task | 404 | P0 |
| `PATCH /tasks/{id}` | `task:update` + ABAC | `version` (obligatorio) + campos a cambiar | 200 Task (`version`+1) | 409 `VERSION_CONFLICT`, 409 `PROJECT_ARCHIVED`, 422 `ASSIGNEE_NOT_ACTIVE` | P0 |
| `DELETE /tasks/{id}` | `task:delete` + ABAC | — | 204 | 404 | P0 |
| `GET /tasks` | `task:read` | `?assignee=me&status&limit&offset` | 200 Page\<Task> (mis tareas, todos los proyectos) | — | P1 |

### Auditoría y operación

| Ruta | Acceso | Entrada | Éxito | P |
| --- | --- | --- | --- | --- |
| `GET /audit-log` | `audit:read` | `?entity_type&entity_id&actor_user_id&action&from&to&limit&offset` (más reciente primero) | 200 Page\<AuditEntry> | P1 |
| `GET /health/live` | público, sin rate limit | — | 200 `{"status":"ok"}` si el proceso responde | P0 |
| `GET /health/ready` | público, sin rate limit | — | 200 si PostgreSQL (`SELECT 1` con `app_runtime`) y Redis (`PING`) responden; si no, 503. Sin detalles en el cuerpo | P0 |
| `GET /metrics` | `Authorization: Bearer ${METRICS_TOKEN}` | — | 200 formato Prometheus | P1 |

**Reglas transversales:** las rutas `/api`, `/health`, `/metrics`, `/docs`, `/redoc` y `/openapi.json` **nunca** caen en el fallback de la SPA. Ese fallback (devolver `index.html`) aplica solo a `GET` de rutas sin extensión fuera de esos prefijos.

## 5. Ejemplos de contrato

**Login con varios tenants → elegir uno**

```http
POST /api/v1/auth/login
{ "email": "bob@x.com", "password": "..." }

200 { "status": "tenant_selection_required", "selection_token": "eyJ...", "expires_in": 300,
      "tenants": [ { "id": "aaaa...", "name": "A", "slug": "a", "role": "member" }, { "id": "bbbb...", "name": "B", "slug": "b", "role": "owner" } ] }

POST /api/v1/auth/select-tenant      (Authorization: Bearer <selection_token>)
{ "tenant_id": "bbbb..." }

200 AuthSuccess  +  Set-Cookie: rt=...; HttpOnly; Secure; SameSite=Strict; Path=/api/v1/auth
```

**Conflicto de versión en una tarea**

```http
PATCH /api/v1/tasks/9b2f...
{ "version": 3, "status": "done" }

409 Content-Type: application/problem+json
{ "type": "/problems/VERSION_CONFLICT", "title": "Conflicto de versión", "status": 409,
  "code": "VERSION_CONFLICT", "detail": "La tarea fue modificada por otra persona.",
  "request_id": "7c1e...", "meta": { "current_version": 5 } }
```

## 6. Manejo de errores

### 6.1 Formato único (RFC 9457)

```json
{ "type": "/problems/VALIDATION_ERROR", "title": "Datos inválidos", "status": 422, "code": "VALIDATION_ERROR",
  "detail": "Revisa los campos indicados.", "request_id": "7c1e...",
  "errors": [ { "field": "title", "code": "string_too_long", "message": "Máximo 200 caracteres" } ] }
```

- `code` es **estable** (contrato); `title`/`detail` pueden cambiar. `errors[]` solo en validación. `meta` solo cuando aporta algo (`current_version`, `retry_after`).
- `detail` nunca contiene SQL, nombres de tablas/constraints, rutas de archivo ni trazas.
- El `request_id` siempre coincide con el header `X-Request-Id`.

### 6.2 Catálogo de códigos

| HTTP | `code` | Cuándo |
| --- | --- | --- |
| 400 | `MALFORMED_JSON` | JSON ilegible |
| 401 | `UNAUTHENTICATED` | Sin token o token inválido |
| 401 | `TOKEN_EXPIRED` | Access token vencido (el cliente refresca) |
| 401 | `INVALID_CREDENTIALS` | Login/aceptación con credenciales erróneas (mensaje único) |
| 401 | `REFRESH_INVALID` | Refresh inválido, vencido o reutilizado |
| 403 | `FORBIDDEN` | Falta permiso o falla regla ABAC |
| 403 | `CSRF_FAILED` | Falta `X-Requested-With` o `Origin` no coincide |
| 403 | `NO_ACTIVE_MEMBERSHIP` | Usuario sin tenants activos |
| 403 | `TENANT_INACTIVE` | Tenant suspendido/cerrado |
| 404 | `NOT_FOUND` | No existe **o** es de otro tenant (indistinguible) |
| 404 | `INVITATION_INVALID` | Token inválido, vencido o ya usado (mismo código para los tres) |
| 405 | `METHOD_NOT_ALLOWED` | Método no soportado |
| 409 | `EMAIL_TAKEN`, `PROJECT_NAME_TAKEN`, `INVITATION_ALREADY_PENDING`, `ALREADY_MEMBER` | Violación de unicidad |
| 409 | `LAST_OWNER` | Dejaría el tenant sin owner |
| 409 | `VERSION_CONFLICT` | `version` desactualizada (`meta.current_version`) |
| 409 | `PROJECT_ARCHIVED` | Escritura sobre tareas de un proyecto archivado |
| 413 | `PAYLOAD_TOO_LARGE` | Body > 1 MiB |
| 415 | `UNSUPPORTED_MEDIA_TYPE` | Content-Type no JSON |
| 422 | `VALIDATION_ERROR` | Falla de schema (con `errors[]`) |
| 422 | `WEAK_PASSWORD`, `ASSIGNEE_NOT_ACTIVE`, `REFERENCE_INVALID`, `CONFIRMATION_MISMATCH` | Reglas de negocio |
| 429 | `RATE_LIMITED` | Límite excedido (`Retry-After`) |
| 500 | `INTERNAL_ERROR` | Error no previsto (cuerpo genérico) |
| 503 | `SERVICE_UNAVAILABLE` | BD/Redis caídos, timeout, deadlock reintentado (`Retry-After`) |

### 6.3 Mapeo de errores de PostgreSQL

| SQLSTATE | Significado | Respuesta |
| --- | --- | --- |
| `23505` | unique | 409 con el código según constraint: `users_email_lower_uq`→`EMAIL_TAKEN`, `projects_tenant_name_active_uq`→`PROJECT_NAME_TAKEN`, `invitations_pending_uq`→`INVITATION_ALREADY_PENDING`, `memberships_tenant_user_uq`→`ALREADY_MEMBER` |
| `23503` | foreign key | 422 `REFERENCE_INVALID` (p. ej. asignado de otro tenant) |
| `23514` | check | 422 `VALIDATION_ERROR` (la capa Pydantic debería atraparlo antes) |
| `42501` | privilegio / **RLS** | 500 `INTERNAL_ERROR` + evento `tenant.isolation.violation` (alerta crítica) |
| `40001`, `40P01` | serialización / deadlock | reintentar 1 vez; si persiste, 503 |
| `57014`, `55P03` | `statement_timeout` / `lock_timeout` | 503 `SERVICE_UNAVAILABLE` |
| conexión | pool agotado / BD caída | 503 |

### 6.4 Implementación

- Un módulo `errors.py` define `class AppError(Exception)` con `status`, `code`, `detail`, `meta`, y **handlers globales** para `AppError`, `RequestValidationError`, `StarletteHTTPException` (cubre 404/405 del router) y `Exception` (500 genérico). Ningún endpoint construye JSON de error a mano.
- La capa de datos traduce `IntegrityError`/`DBAPIError` según §6.3 en **un solo lugar**.
- El 5xx registra el stack trace en logs con `request_id`; al cliente solo `INTERNAL_ERROR` + `request_id`.

### 6.5 Frontend: política por código

| Situación | Acción del cliente |
| --- | --- |
| 401 `TOKEN_EXPIRED` | Un solo `refresh` en vuelo (single-flight); reintentar la petición original una vez |
| 401 `REFRESH_INVALID` / `UNAUTHENTICATED` tras refrescar | Limpiar memoria y volver a login |
| 409 `VERSION_CONFLICT` | Diálogo «Alguien editó esta tarea»: recargar o reaplicar cambios |
| 422 `VALIDATION_ERROR` | Pintar `errors[].field` en el formulario |
| 429 | Respetar `Retry-After`; mostrar aviso; sin reintento automático en mutaciones |
| 403 `FORBIDDEN` | Mensaje «no tienes permiso»; no reintentar |
| 5xx / 503 | Mensaje genérico + `request_id` visible para soporte |

## 7. Observabilidad

### 7.1 Orden de middlewares

`RequestId` → `AccessLog` (mide duración) → `SecurityHeaders` → `BodySizeLimit` → `TrustedHost` → `RateLimit(IP)`; después, como dependencias: `authenticate` → `RateLimit(usuario/tenant)` → `require(permiso)`.

### 7.2 Logs

- **JSON a stdout** (`structlog`), una línea por evento. La plataforma recoge stdout.
- Campos: `ts`, `level`, `event`, `request_id`, `method`, `route` (plantilla, p. ej. `/projects/{id}`), `status`, `duration_ms`, `user_id`, `tenant_id`, `ip`.
- `request_id`: si llega `X-Request-Id` y cumple `^[A-Za-z0-9-]{8,64}$` se reutiliza; si no, se genera un UUID. Se devuelve siempre.
- **Prohibido** registrar bodies, `Authorization`, cookies, passwords, tokens o emails completos.
- Niveles: `INFO` requests y eventos de negocio; `WARNING` 4xx de seguridad (`authz.denied`, `ratelimit.hit`); `ERROR` 5xx; `CRITICAL` `tenant.isolation.violation`. Los eventos de seguridad están definidos en el Día 3 §11.

### 7.3 Métricas (Prometheus, `/metrics`)

`http_requests_total{method,route,status}` · `http_request_duration_seconds` (histograma, buckets 0.05–5 s) · `auth_login_total{result}` · `auth_refresh_reuse_total` · `ratelimit_hits_total{scope}` · `authz_denied_total{permission}` · `tenant_isolation_violation_total` · `db_pool_in_use`. Usar `route` (plantilla), **nunca** la ruta cruda ni `tenant_id`/`user_id` como etiqueta (cardinalidad).

### 7.4 Alertas y objetivos

| Señal | Condición | Severidad |
| --- | --- | --- |
| `tenant_isolation_violation_total` | > 0 | Crítica, inmediata |
| `auth_refresh_reuse_total` | > 0 | Alta: posible robo de sesión |
| `/health/ready` | falla 2 min | Crítica |
| Tasa de 5xx | > 2 % durante 5 min | Alta |
| p95 de latencia | > 800 ms durante 10 min | Media |
| Fallos de login | > 100 en 5 min (global) | Media: posible ataque |
| `db_pool_in_use` | ≥ 90 % durante 5 min | Media |
| `ratelimit.backend_down` | cualquiera | Media |

Objetivos (MVP): disponibilidad 99,5 % mensual · p95 CRUD < 300 ms · p99 < 1 s. Monitoreo externo: un ping gratuito (UptimeRobot o similar) a `/health/ready`. Opcional (P1): Sentry para excepciones.

## 8. Despliegue

### 8.1 Arquitectura

```
Navegador ──HTTPS──▶ Plataforma (TLS, balanceador) ──▶ Contenedor único: FastAPI (uvicorn)
                                                      ├─ /api/v1/*  API
                                                      ├─ /health/*, /metrics
                                                      └─ /*  SPA estática (React build)
                                                              ├─▶ PostgreSQL gestionado (rol app_runtime)
                                                              └─▶ Redis gestionado
Paso previo al deploy: alembic upgrade head + provision_roles.py (rol migrador)
```

Plataforma recomendada para la demo: **Render, Fly.io o Railway** (servicio Docker + Postgres + Redis gestionados). Verificar planes y límites vigentes antes de elegir. Requisito técnico: poder crear roles (`CREATE ROLE`, idealmente `BYPASSRLS`); si no, aplicar el plan alternativo documentado en la migración 0003.

### 8.2 `Dockerfile` (raíz del repo)

```dockerfile
FROM node:22-alpine AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim AS api
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY backend/requirements.lock ./
RUN pip install --no-cache-dir --require-hashes -r requirements.lock
COPY backend/ ./
COPY --from=web /web/dist ./static
RUN useradd --system --uid 10001 app && chown -R app /app
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://localhost:8000/health/live').status==200 else 1)"
CMD ["uvicorn","app.main:app","--host","0.0.0.0","--port","8000","--workers","2","--proxy-headers","--no-server-header"]
```

La variable `FORWARDED_ALLOW_IPS` (Día 3 §7) controla en quién se confía para `X-Forwarded-For`.

### 8.3 `compose.yaml` (desarrollo local: `docker compose up --build`)

```yaml
services:
  db:
    image: postgres:16
    environment: { POSTGRES_PASSWORD: postgres, POSTGRES_DB: saas }
    ports: ["5432:5432"]
    volumes: ["pgdata:/var/lib/postgresql/data"]
    healthcheck: { test: ["CMD-SHELL", "pg_isready -U postgres -d saas"], interval: 5s, retries: 10 }
  redis:
    image: redis:7-alpine
    healthcheck: { test: ["CMD", "redis-cli", "ping"], interval: 5s, retries: 10 }
  migrate:
    build: .
    command: sh -c "alembic upgrade head && python scripts/provision_roles.py"
    environment:
      MIGRATION_DATABASE_URL: postgresql+psycopg://postgres:postgres@db:5432/saas
      APP_DB_PASSWORD: dev_app_pw
    depends_on: { db: { condition: service_healthy } }
  api:
    build: .
    ports: ["8000:8000"]
    environment:
      ENV: dev
      DATABASE_URL: postgresql+psycopg://app_runtime:dev_app_pw@db:5432/saas
      REDIS_URL: redis://redis:6379/0
      JWT_SECRET_CURRENT: dev-only-secret-change-me-0123456789abcdef
      APP_ORIGIN: http://localhost:8000
      APP_HOST: localhost
      COOKIE_SECURE: "false"
      REFRESH_COOKIE_NAME: rt
      EMAIL_PROVIDER: console
      DOCS_ENABLED: "true"
    depends_on:
      migrate: { condition: service_completed_successfully }
      redis: { condition: service_healthy }
volumes: { pgdata: {} }
```

`scripts/provision_roles.py` (idempotente): conecta con `MIGRATION_DATABASE_URL` y ejecuta `ALTER ROLE app_runtime WITH LOGIN PASSWORD '<APP_DB_PASSWORD>'` construyendo la sentencia con `psycopg.sql.Literal` (el comando `ALTER ROLE` no admite parámetros enlazados).

### 8.4 CI: `.github/workflows/ci.yml`

```yaml
name: ci
on:
  push: { branches: [main] }
  pull_request:
permissions: { contents: read }
jobs:
  backend:
    runs-on: ubuntu-latest
    services:
      postgres:
        image: postgres:16
        env: { POSTGRES_PASSWORD: postgres, POSTGRES_DB: saas }
        ports: ["5432:5432"]
        options: >-
          --health-cmd "pg_isready -U postgres -d saas" --health-interval 5s --health-retries 10
      redis:
        image: redis:7-alpine
        ports: ["6379:6379"]
        options: >-
          --health-cmd "redis-cli ping" --health-interval 5s --health-retries 10
    env:
      ENV: test
      MIGRATION_DATABASE_URL: postgresql+psycopg://postgres:postgres@localhost:5432/saas
      DATABASE_URL: postgresql+psycopg://app_runtime:ci_app_pw@localhost:5432/saas
      APP_DB_PASSWORD: ci_app_pw
      REDIS_URL: redis://localhost:6379/0
      JWT_SECRET_CURRENT: ci-only-secret-0123456789abcdef0123456789abcdef
      APP_ORIGIN: http://localhost:8000
      APP_HOST: localhost
      COOKIE_SECURE: "false"
    defaults: { run: { working-directory: backend } }
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: { python-version: "3.12", cache: pip }
      - run: pip install --require-hashes -r requirements.lock
      - run: ruff check .
      - run: alembic upgrade head && python scripts/provision_roles.py
      - run: pytest -q --maxfail=5
      - run: pip install pip-audit && pip-audit -r requirements.lock
  frontend:
    runs-on: ubuntu-latest
    defaults: { run: { working-directory: frontend } }
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with: { node-version: 22, cache: npm, cache-dependency-path: frontend/package-lock.json }
      - run: npm ci
      - run: npm audit --audit-level=high
      - run: npm run lint --if-present
      - run: npm test --if-present
      - run: npm run build
  secrets:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with: { fetch-depth: 0 }
      - uses: gitleaks/gitleaks-action@v2
        env: { GITHUB_TOKEN: "${{ secrets.GITHUB_TOKEN }}" }
  image:
    needs: [backend, frontend]
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: docker build -t saas-app:${{ github.sha }} .
      - uses: aquasecurity/trivy-action@0.28.0   # fijar la versión vigente al implementar
        with: { image-ref: "saas-app:${{ github.sha }}", severity: "HIGH,CRITICAL", exit-code: "1", ignore-unfixed: true }
```

En CI las migraciones corren con el superusuario `postgres`; los tests conectan como `app_runtime` (así RLS se prueba de verdad). Fijar versiones/SHAs de las actions al implementar.

### 8.5 Puesta en producción (pasos)

1. Crear PostgreSQL 16 y Redis gestionados. Habilitar backups automáticos del Postgres.
2. Cargar las variables del Día 3 §8 en el gestor de secretos de la plataforma (`ENV=prod`, `COOKIE_SECURE=true`, `DOCS_ENABLED=false`, `FORWARDED_ALLOW_IPS=*` solo si el contenedor no es accesible directo).
3. Crear el servicio Docker desde la imagen; health check en `/health/ready`.
4. Configurar el **comando previo al deploy** (pre-deploy/release command): `alembic upgrade head && python scripts/provision_roles.py`, con `MIGRATION_DATABASE_URL` disponible solo para ese paso.
5. Dominio propio con TLS automático; ajustar `APP_ORIGIN` y `APP_HOST`.
6. Ejecutar `scripts/smoke.sh` contra la URL (§8.7).

### 8.6 Releases y rollback

- Cada merge a `main` con CI en verde genera la imagen; el despliegue a producción es automático (o con aprobación manual si hay tiempo para un entorno `staging`).
- Migraciones **solo hacia adelante** y compatibles con la versión anterior (expand → migrate → contract): añadir columnas anulables, desplegar, y recien después endurecer.
- **Rollback = redeploy de la imagen anterior.** No se ejecutan `downgrade` en producción.
- Los secretos se rotan según Día 3 SEC-SE-04.

### 8.7 Smoke test: `scripts/smoke.sh`

```bash
#!/usr/bin/env bash
set -euo pipefail
BASE="${1:?uso: smoke.sh https://host}"; API="$BASE/api/v1"; H='Content-Type: application/json'
S=$(date +%s)
curl -fsS "$BASE/health/ready" >/dev/null && echo "ready OK"
T=$(curl -fsS -X POST "$API/auth/register" -H "$H" \
  -d "{\"email\":\"smoke+$S@example.com\",\"password\":\"Smoke-pass-$S-xyz\",\"full_name\":\"Smoke\",\"tenant_name\":\"Smoke $S\"}" | jq -r .access_token)
A="Authorization: Bearer $T"
P=$(curl -fsS -X POST "$API/projects" -H "$H" -H "$A" -d '{"name":"P1"}' | jq -r .id)
curl -fsS -X POST "$API/projects/$P/tasks" -H "$H" -H "$A" -d '{"title":"T1"}' >/dev/null && echo "tarea OK"
[ "$(curl -s -o /dev/null -w '%{http_code}' "$API/projects")" = "401" ] && echo "401 sin token OK"
[ "$(curl -s -o /dev/null -w '%{http_code}' "$BASE/openapi.json")" = "404" ] && echo "docs cerrados OK"
echo "SMOKE PASSED"
```

Crea datos reales: usarlo en staging o aceptar un tenant de prueba en producción.

### 8.8 Respaldos

Backups diarios del Postgres gestionado (RPO 24 h, RTO objetivo 2 h). Probar **una** restauración en una base temporal antes de la demo.

## 9. Definición de terminado (Días 3–4) para el agente

- [ ] Todos los endpoints P0 del §4 implementados con los schemas del §3, sin campos extra.
- [ ] Cada ruta no pública declara su permiso (test T17 del Día 3 en verde).
- [ ] Matriz RBAC y reglas ABAC cubiertas por tests parametrizados (T04–T07).
- [ ] Aislamiento entre tenants verificado con `app_runtime` (T01, T02, T19).
- [ ] Todos los errores salen en `problem+json` con `code` del catálogo; test que recorre los casos del §6.2.
- [ ] Rate limits del Día 3 §7 y comportamiento fail-closed/fail-open (T12, T13).
- [ ] Logs JSON con `request_id`, sin secretos; `/metrics` protegido; `/health/*` operativos.
- [ ] `docker compose up --build` levanta todo y `scripts/smoke.sh http://localhost:8000` pasa.
- [ ] CI en verde (tests, `pip-audit`, `npm audit`, gitleaks, Trivy).
- [ ] `openapi.json` exportado y comparado con este catálogo (opcional: Schemathesis).

## 10. Decisiones (ADR) del Día 4

```
ADR-020 API REST/JSON versionada en /api/v1; contract-first (este documento).
ADR-021 Errores RFC 9457 (problem+json) con code estable y request_id.
ADR-022 Concurrencia optimista: campo version en el PATCH de tareas.
ADR-023 Observabilidad: logs JSON, request_id, métricas Prometheus, health live/ready.
ADR-024 Una imagen Docker (API + SPA), mismo origen, contenedor sin root.
ADR-025 Migraciones como paso previo al deploy; solo hacia adelante; rollback = imagen anterior.
ADR-026 WebSockets y colas fuera del MVP; contrato y puntos de extensión reservados.
ADR-027 Paginación limit/offset (simple); migrar a cursores si el volumen lo exige.
```
