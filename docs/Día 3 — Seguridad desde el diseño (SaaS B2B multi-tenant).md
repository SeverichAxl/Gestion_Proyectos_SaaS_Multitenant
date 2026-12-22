# Día 3 — Seguridad desde el diseño

**SaaS B2B multi-tenant (gestión de proyectos/equipos)** · Semana 1 · Stack: FastAPI + React + PostgreSQL (RLS) + Redis · Base: ER del Día 2 (v2, migraciones 0001–0004)

## 0. Cómo usar este documento (para el agente de IA)

- Es **normativo**: DEBE / NO DEBE / PUEDE. Cada requisito tiene un ID (`SEC-xx-nn`) para trazarlo en tests.
- Si algo no está definido, aplica el default **más restrictivo** y deja un comentario `TODO(security)`. No inventes permisos, endpoints ni tablas.
- Los endpoints y esquemas JSON están en el documento del Día 4. Aquí se define *qué* se protege y *cómo*.
- Las funciones SQL `auth_*` ya existen (migraciones 0003 y 0004). La app NO accede a `refresh_tokens` ni a invitaciones ajenas por otro camino que no sea esas funciones.

## 1. Alcance y modelo de amenazas

**Activos:** datos de cada tenant (proyectos, tareas, miembros), credenciales, refresh tokens, audit\_log.\
**Actores:** visitante anónimo · usuario del tenant A con mala intención · admin que abusa de su rol · atacante con un token robado.\
**Fronteras de confianza:** navegador ↔ API · API ↔ PostgreSQL · API ↔ Redis.

| Amenaza | Control principal | Req. |
| --- | --- | --- |
| Un tenant lee/escribe datos de otro (IDOR) | `tenant_id` solo del token, RLS + FORCE, FK compuestas, 404 cross-tenant | SEC-AZ-01..04 |
| Fuerza bruta / credential stuffing | Argon2id, rate limit, lockout, respuesta genérica | SEC-AU-01..06, SEC-RL-\* |
| Robo del access token | TTL 15 min, solo en memoria JS, CSP estricta | SEC-AU-10..13, SEC-HD-04 |
| Robo del refresh token | Cookie httpOnly, rotación, detección de reutilización | SEC-AU-20..25 |
| Escalada de privilegios (member→admin→owner) | Matriz RBAC + reglas ABAC + invariante de último owner | SEC-AZ-10..16 |
| Mass assignment / datos inesperados | Schemas con `extra="forbid"`, schemas separados In/Out | SEC-IN-01..03 |
| Inyección SQL / XSS | Consultas parametrizadas, escape de React, CSP | SEC-IN-04..09 |
| Vecino ruidoso / DoS | Rate limit por IP, usuario y tenant; límites de payload y paginación; timeouts de BD | SEC-RL-\*, SEC-IN-10 |
| Fuga de secretos | Variables de entorno, validación al arrancar, gitleaks | SEC-SE-\* |
| Sin trazabilidad | Logs estructurados de seguridad + audit\_log | SEC-LG-\* |

## 2. Principios de diseño seguro aplicados

| Principio | Decisión concreta en este proyecto |
| --- | --- |
| **Menor privilegio** | Rol de BD `app_runtime` (sin DDL, `audit_log` solo INSERT/SELECT) distinto del migrador y del dueño de las funciones; 4 roles de usuario con permisos mínimos; access token de 15 min. |
| **Seguridad por defecto** | Deny-by-default: una ruta sin permiso declarado falla en CI; RLS sin tenant devuelve 0 filas; sin CORS; `/docs` apagado en prod; el rol por defecto de una invitación es `member`. |
| **Economía del mecanismo** | Un único módulo de autorización (`authz.py`) y un único mapa rol→permisos. Se descartan MFA, OAuth social, verificación de email y reset de password en el MVP (ver §4.6). Un solo origen (SPA servida por la API): no hay CORS. |
| **Mediación completa** | Cada request: autenticar → cargar membership desde BD → `require(permiso)` → regla ABAC → RLS en BD. El `role` **no** viaja en el JWT. |
| **Segregación de privilegios** | Acciones críticas (promover a owner, borrar tenant) solo `owner`. Tres roles de BD separados: migrador, runtime, dueño de funciones `SECURITY DEFINER`. |
| **Mecanismo menos común** | Rate limits independientes por IP, usuario y tenant (aísla vecinos ruidosos). Claves Redis con prefijo de alcance. Refresh tokens atados a un membership, no a un usuario global. |
| **Tolerancia a fallos (fail securely)** | Si Redis cae: login y registro responden 503 (fail-closed); el resto sigue (fail-open con alerta). Errores genéricos al cliente, detalle solo en logs. |
| **Menos asombro** | Login con mensaje único; recurso de otro tenant → 404 (no 403); errores con formato único (Día 4). |
| **Pruebas continuas** | Suite de seguridad en CI (§12), `pip-audit`, `npm audit`, gitleaks. |

## 3. OWASP Top 10 (2021) aplicado a este sistema

| Código | Riesgo en este sistema | Control de diseño | Req. | Estado |
| --- | --- | --- | --- | --- |
| A01 Broken Access Control | Acceso cross-tenant, escalada de rol, IDOR | `tid` solo del token; RLS+FORCE; FK compuestas; RBAC+ABAC; 404 cross-tenant; membership verificado en BD por request | SEC-AZ-\* | Diseñado |
| A02 Cryptographic Failures | Passwords y tokens | Argon2id; refresh opaco guardado como SHA-256; JWT firmado; TLS + HSTS; cookies Secure | SEC-AU-*, SEC-HD-* | Diseñado |
| A03 Injection | SQLi, XSS | SQLAlchemy con parámetros; Pydantic; React escapa; CSP sin `unsafe-eval` | SEC-IN-\* | Diseñado |
| A04 Insecure Design | Abuso de flujos, fuerza bruta | Threat model (§1); rate limiting; invariante de último owner; invitación de un solo uso | SEC-RL-\*, SEC-AZ-15 | Diseñado |
| A05 Security Misconfiguration | Cabeceras, docs expuestas, errores verbosos | Cabeceras de seguridad, `/docs` off, sin `Server`, límites de body, errores genéricos, roles de BD separados | SEC-HD-\* | Diseñado |
| A06 Vulnerable Components | Dependencias | Lockfiles con hashes, `pip-audit`, `npm audit`, Dependabot, imagen base fijada | SEC-DP-01..03 | Diseñado |
| A07 Auth Failures | Credenciales débiles, sesiones | Política de password, tiempo constante, lockout, rotación de refresh con detección de robo, revocación en cambio de password | SEC-AU-\* | Diseñado |
| A08 Integrity Failures | CDN externos, pipeline | Assets propios (sin CDN) o SRI; lockfiles; migraciones solo vía CI; imágenes con digest | SEC-DP-04..06 | Diseñado |
| A09 Logging Failures | Falta de trazabilidad | Eventos de seguridad estructurados con `request_id`; audit\_log atómico; nunca secretos en logs | SEC-LG-\* | Diseñado |
| A10 SSRF | Peticiones a URLs del usuario | La API **no** hace requests a URLs enviadas por el usuario; el proveedor de email es fijo por entorno. Si se añaden webhooks (Semana 6): allowlist y bloqueo de IPs privadas | SEC-SS-01 | No aplica en MVP |

> «Diseñado» significa definido en este documento. Pasa a «Verificado» tras los tests del Día 6.

## 4. Autenticación

### 4.1 Contraseñas

- **SEC-AU-01** Hash con **Argon2id** (`argon2-cffi`, `PasswordHasher()` con parámetros por defecto; `check_needs_rehash` en cada login correcto). Si el equipo prefiere bcrypt: costo ≥ 12 y límite de 72 bytes documentado.
- **SEC-AU-02** Longitud 12–128. Sin reglas de composición. Rechazar las \~1000 contraseñas más comunes (lista local). No truncar ni normalizar.
- **SEC-AU-03** Email normalizado (`strip().lower()`) antes de guardar y buscar.
- **SEC-AU-04** Login en **tiempo constante**: si el usuario no existe, verificar contra un hash dummy precalculado.
- **SEC-AU-05** Mensaje y código únicos: `INVALID_CREDENTIALS` (401). Nunca indicar si el email existe.
- **SEC-AU-06** Cambio de password: exige la actual, valida la nueva, llama `auth_revoke_all_user_tokens(user_id)` y emite sesión nueva.

### 4.2 Access token (JWT)

| Parámetro | Valor |
| --- | --- |
| Librería | `PyJWT` (no `python-jose`) |
| Algoritmo | **HS256** únicamente. `jwt.decode(..., algorithms=["HS256"])` fijo; rechazar `none` y cualquier otro |
| Secreto | ≥ 32 bytes aleatorios (`openssl rand -base64 48`). Header `kid`; se aceptan 2 claves (`current`, `previous`) para rotar sin cortar sesiones |
| Claims | `iss`, `aud`, `sub` (user\_id), `tid` (tenant\_id), `jti`, `iat`, `exp` (15 min), `typ="access"` |
| **Sin `role`** | El rol se lee de la BD en cada request (ver §5.3). Esto **enmienda ADR-006** |
| Validación | Obligatorios y verificados: `exp`, `iss`, `aud`, `typ`, `sub`, `tid` (UUIDs válidos) |
| Transporte | Header `Authorization: Bearer`. Nunca en URL ni en `localStorage` |

- **SEC-AU-10** El frontend guarda el access token **solo en memoria**. Al recargar la página obtiene uno nuevo con `/auth/refresh`.
- **SEC-AU-11** *Selection token*: JWT con `typ="select_tenant"`, 5 min, sin `tid`. Solo lo acepta `/auth/select-tenant`; cualquier otro endpoint lo rechaza con 401.
- **SEC-AU-12** Se migrará a EdDSA/RS256 cuando existan varios servicios que verifican tokens (hoy HS256 es suficiente: un único emisor/verificador).

### 4.3 Refresh token

- **SEC-AU-20** Opaco: `secrets.token_urlsafe(32)`. En BD solo su **SHA-256 hex**. Nunca se loguea.
- **SEC-AU-21** Cookie: `HttpOnly; Secure; SameSite=Strict; Path=/api/v1/auth`, nombre configurable (`REFRESH_COOKIE_NAME`, prefijo `__Secure-` en prod). TTL 14 días deslizante (sin tope absoluto en MVP: deuda técnica anotada).
- **SEC-AU-22** **Rotación en cada uso** vía `auth_rotate_refresh_token(old_hash, new_hash, new_expires)`. 0 filas = rechazar con 401 y borrar la cookie. La función ya revoca la **familia completa** si se reutiliza un token viejo; la app debe emitir el evento `auth.refresh.reuse_detected`.
- **SEC-AU-23** `family_id` nuevo en cada login/select/switch; se conserva en las rotaciones.
- **SEC-AU-24** **CSRF** en `/auth/refresh` y `/auth/logout` (únicos endpoints que dependen de cookie): exigir header `X-Requested-With: XMLHttpRequest` y, si viene `Origin`, que coincida con `APP_ORIGIN`. El resto usa Bearer y no es vulnerable a CSRF.
- **SEC-AU-25** Logout: `auth_revoke_refresh_family(hash)` + borrar cookie. Remover a un miembro revoca sus refresh tokens de ese tenant.

### 4.4 Flujos

1. **Registro** `POST /auth/register`: en una transacción → INSERT `tenants` (slug único generado desde el nombre; sufijo aleatorio si choca), INSERT `users`, `set_config('app.tenant_id', nuevo_tenant, true)`, INSERT `memberships(role='owner')`, INSERT refresh token, audit `create`. Devuelve sesión.
2. **Login** `POST /auth/login`: valida credenciales → `auth_list_memberships(user_id)`. Si hay 1 tenant → sesión directa. Si hay varios → `status: tenant_selection_required` + selection token + lista. Si 0 → 403 `NO_ACTIVE_MEMBERSHIP`.
3. **Elegir tenant** `POST /auth/select-tenant` (Bearer = selection token): verifica membership activo del `tid` pedido → sesión. Si no es miembro: 403 genérico.
4. **Cambiar de tenant** `POST /auth/switch-tenant` (Bearer = access): igual que 3, y revoca la familia de refresh anterior.
5. **Invitación**: `GET /invitations/preview?token=` (usa `auth_preview_invitation`) → `POST /invitations/accept {token, password, full_name?}`. Si el email ya tiene cuenta, se **verifica la password** (tiempo constante); si no, se crea el usuario. Luego `auth_accept_invitation(hash, user_id)` y se emite sesión. Poseer el token (enviado por email) es la prueba de control del email.
6. **Refresh / Logout / Cambio de password**: según §4.3 y SEC-AU-06.

### 4.5 Reglas de sesión

- **SEC-AU-30** Cada request autenticado valida que `memberships.status='active'` y `tenants.status='active'` en BD. Remover o suspender a alguien surte efecto **inmediato**, no a los 15 min.
- **SEC-AU-31** El token con `tid` de un tenant jamás sirve para otro. Cambiar de tenant requiere `/auth/switch-tenant`.

### 4.6 Fuera del MVP (decisión explícita)

MFA (TOTP con `pyotp`), login OAuth2 con Google (Authorization Code + PKCE, tabla `identities`), verificación de email y reset de password **no se implementan**: añaden superficie sin ser el núcleo del caso (principio de economía del mecanismo). Riesgo aceptado y documentado: el registro permite enumerar emails (mitigado con rate limit de 5/h por IP). Si se añade reset de password: tabla `password_resets(token_hash, expires 30 min, un uso)` y revocación global de sesiones.

## 5. Autorización (RBAC + ABAC)

### 5.1 Permisos por código y matriz

O = owner · A = admin · M = member · V = viewer · `*` = sujeto a regla ABAC (§5.2).

| Permiso | O | A | M | V |
| --- | --- | --- | --- | --- |
| `tenant:read` | ✔ | ✔ | ✔ | ✔ |
| `tenant:update` (nombre) | ✔ | ✔ | — | — |
| `tenant:delete` | ✔ | — | — | — |
| `member:read` | ✔ | ✔ | ✔ | ✔ |
| `member:read_email` | ✔ | ✔ | — | — |
| `member:invite` | ✔ | ✔\* | — | — |
| `member:update` (rol/estado) | ✔ | ✔\* | — | — |
| `member:remove` | ✔ | ✔\* | — | — |
| `invitation:read` / `invitation:revoke` | ✔ | ✔ | — | — |
| `project:read` | ✔ | ✔ | ✔ | ✔ |
| `project:create` | ✔ | ✔ | ✔ | — |
| `project:update` / `project:archive` | ✔ | ✔ | ✔\* | — |
| `project:delete` | ✔ | ✔ | — | — |
| `task:read` | ✔ | ✔ | ✔ | ✔ |
| `task:create` | ✔ | ✔ | ✔ | — |
| `task:update` (incluye asignar) | ✔ | ✔ | ✔\* | — |
| `task:delete` | ✔ | ✔ | ✔\* | — |
| `audit:read` | ✔ | ✔ | — | — |

**Todo lo que no esté en la tabla está denegado.** `/auth/*` propios (me, cambiar password, logout) solo exigen estar autenticado.

### 5.2 Reglas ABAC

- **SEC-AZ-10** `member` puede editar/archivar un proyecto solo si `created_by == user_id`.
- **SEC-AZ-11** `member` puede actualizar una tarea solo si es creador o asignado; borrarla, solo si es creador.
- **SEC-AZ-12** Gestión de roles: solo `owner` otorga o quita `owner`/`admin`. `admin` solo cambia entre `member` y `viewer`, y solo sobre miembros de rol `member`/`viewer`. Un `admin` no puede invitar con rol `admin`.
- **SEC-AZ-13** Nadie modifica su propio rol/estado. Salir del tenant (DELETE de uno mismo) se permite salvo que sea el último owner.
- **SEC-AZ-14** El tenant debe estar `active`; si no, 403 `TENANT_INACTIVE` en todo.
- **SEC-AZ-15** **Último owner**: toda operación que reduzca owners activos corre en transacción con `SELECT ... FOR UPDATE` sobre los owners del tenant; si dejaría 0 → 409 `LAST_OWNER`.
- **SEC-AZ-16** Asignar una tarea exige que el asignado tenga membership `active` (`SELECT ... FOR SHARE`); si no → 422 `ASSIGNEE_NOT_ACTIVE`. No se crean ni editan tareas de proyectos archivados (409 `PROJECT_ARCHIVED`).
- **SEC-AZ-01** `tenant_id` **nunca** se acepta de body, path, query ni headers: solo del token.
- **SEC-AZ-02** Recurso de otro tenant o inexistente → **404** idéntico. Falta de permiso dentro del propio tenant → **403**. Sin autenticar o token inválido → **401**.
- **SEC-AZ-03** Cada request abre transacción y ejecuta `SELECT set_config('app.tenant_id', :tid, true)` antes de cualquier consulta de negocio.
- **SEC-AZ-04** Ningún query de negocio omite `tenant_id` en el `WHERE` (defensa en profundidad junto con RLS).

### 5.3 Implementación obligatoria

```python
# app/core/authz.py — ÚNICO lugar donde se decide acceso
from enum import StrEnum

class Role(StrEnum):
    owner = "owner"; admin = "admin"; member = "member"; viewer = "viewer"

ALL = {Role.owner, Role.admin, Role.member, Role.viewer}
PERMISSIONS: dict[str, set[Role]] = {
    "tenant:read": ALL,
    "tenant:update": {Role.owner, Role.admin},
    "tenant:delete": {Role.owner},
    "member:read": ALL,
    "member:read_email": {Role.owner, Role.admin},
    "member:invite": {Role.owner, Role.admin},
    "member:update": {Role.owner, Role.admin},
    "member:remove": {Role.owner, Role.admin},
    "invitation:read": {Role.owner, Role.admin},
    "invitation:revoke": {Role.owner, Role.admin},
    "project:read": ALL,
    "project:create": {Role.owner, Role.admin, Role.member},
    "project:update": {Role.owner, Role.admin, Role.member},   # member: ABAC creador
    "project:archive": {Role.owner, Role.admin, Role.member},  # member: ABAC creador
    "project:delete": {Role.owner, Role.admin},
    "task:read": ALL,
    "task:create": {Role.owner, Role.admin, Role.member},
    "task:update": {Role.owner, Role.admin, Role.member},      # member: ABAC creador/asignado
    "task:delete": {Role.owner, Role.admin, Role.member},      # member: ABAC creador
    "audit:read": {Role.owner, Role.admin},
}

# Dependencia FastAPI: cada ruta protegida DEBE declararla
#   @router.get("/projects", dependencies=[Depends(require("project:read"))])
# require() => get_auth_context() [JWT + set_config + membership activo en BD]
#           => 403 si ctx.role no está en PERMISSIONS[perm]
# Las reglas ABAC viven en funciones can_update_task(ctx, task), can_manage_member(ctx, target, new_role)...
```

- **SEC-AZ-20** `get_auth_context()` devuelve `Ctx(user_id, tenant_id, role)`: valida JWT → abre transacción → `set_config` → lee membership + tenant. Sin caché en MVP (1 consulta indexada; garantiza revocación inmediata).
- **SEC-AZ-21** Las rutas públicas son una **lista explícita**: `/auth/register`, `/auth/login`, `/auth/refresh`, `/auth/logout`, `/invitations/preview`, `/invitations/accept`, `/health/*`. Un test recorre `app.routes` y falla si otra ruta carece de dependencia de permiso.
- **SEC-AZ-22** `GET /auth/me` devuelve la lista de permisos del rol para que la UI oculte botones. **Es solo UX**; el servidor siempre decide.

## 6. Validación de entradas y salidas

- **SEC-IN-01** Todo body usa un modelo Pydantic v2 con `ConfigDict(extra="forbid", str_strip_whitespace=True)`. Enviar `tenant_id`, `role` inesperado o `created_by` → 422.
- **SEC-IN-02** Schemas separados `Create` / `Update` / `Out`. `Out` jamás incluye `password_hash`, `token_hash`, `deleted_at`, ni `email` de miembros si el rol no tiene `member:read_email`.
- **SEC-IN-03** Longitudes iguales a las columnas (nombre ≤150, título ≤200, descripción ≤10 000, email ≤255). Enums como `Literal` idénticos a los `CHECK` de BD. IDs en path tipados como `UUID`.
- **SEC-IN-04** SQL solo con SQLAlchemy Core/ORM y parámetros enlazados. **Prohibido** f-strings/concatenación con datos de usuario; `text()` solo con `bindparams`. Regla de lint `ruff S608`.
- **SEC-IN-05** Búsqueda `q`: se escapan `%` y `_` y se usa `ILIKE :pattern` con parámetro.
- **SEC-IN-06** Ordenamiento (`sort`) con **lista blanca** de campos; nunca interpolar el nombre de columna recibido.
- **SEC-IN-07** Paginación: `limit` 1–100 (default 25), `offset` 0–10 000.
- **SEC-IN-08** Frontend: prohibido `dangerouslySetInnerHTML`. Texto libre se muestra como texto. Si luego se acepta Markdown: renderizar con sanitizador (DOMPurify) y CSP activa.
- **SEC-IN-09** Solo JSON. Sin `pickle`, `yaml.load` ni deserialización insegura. Content-Type distinto de `application/json` en endpoints con body → 415.
- **SEC-IN-10** Body máximo **1 MiB** (413). Se aplica en middleware (por `Content-Length` y conteo en streaming) y, si existe, en el proxy.
- **SEC-IN-11** Los links de invitación se construyen siempre con `APP_ORIGIN` de configuración, nunca con `Host`/`Origin` de la petición (evita host header injection).

## 7. Rate limiting (SEC-RL)

**Mecanismo:** Redis, ventana fija con `INCR` + `EXPIRE` (pipeline atómico). Clave `rl:{ámbito}:{id}:{ventana}`. Respuesta 429 con `Retry-After` y `RateLimit-Limit/Remaining/Reset`. Las IDs de email en claves se guardan como `sha256(email)`.

| Ámbito | Clave | Límite |
| --- | --- | --- |
| `POST /auth/login` | IP | 20/min |
| `POST /auth/login` | email (hash) | 5/min |
| Lockout de login | email (hash) | 10 fallos en 15 min → bloqueo 15 min (misma respuesta 429, mensaje genérico) |
| `POST /auth/register` | IP | 5/hora |
| `GET /invitations/preview`, `POST /invitations/accept` | IP | 10/min |
| `POST /auth/refresh` | IP | 30/min |
| `select-tenant`, `switch-tenant`, `change-password` | usuario | 10/min |
| `POST /invitations` | usuario / tenant | 20/hora / 100/día |
| Escrituras (POST/PATCH/DELETE) | usuario | 60/min |
| API autenticada en general | usuario / tenant | 120/min / 600/min |
| Rutas sin autenticar (resto) | IP | 60/min |

- **SEC-RL-01** Excluidos: `/health/*`.
- **SEC-RL-02** IP real: solo se confía en `X-Forwarded-For` si el contenedor no es accesible directamente (variable `FORWARDED_ALLOW_IPS`). Si no, se usa la IP del socket.
- **SEC-RL-03** Redis caído: endpoints de **auth → 503** (fail-closed); resto → continúa y registra `ratelimit.backend_down` (fail-open con alerta).
- **SEC-RL-04** Cada 429 emite el evento `ratelimit.hit` con `scope`.

## 8. Secretos y configuración (SEC-SE)

- **SEC-SE-01** Toda configuración vía variables de entorno leídas con `pydantic-settings`. `.env` en `.gitignore`; solo se versiona `.env.example` sin valores reales.
- **SEC-SE-02** **Falla al arrancar** si en `ENV=prod`: `JWT_SECRET_CURRENT` < 32 bytes, `COOKIE_SECURE=false`, `DOCS_ENABLED=true`, o `DATABASE_URL` usa un usuario superuser/dueño de tablas.
- **SEC-SE-03** Secretos distintos por entorno. Se guardan en el gestor de secretos de la plataforma de despliegue, no en la imagen ni en el repo.
- **SEC-SE-04** Rotación del JWT: poner el secreto vigente en `JWT_SECRET_PREVIOUS`, generar uno nuevo en `JWT_SECRET_CURRENT`, y retirar el previo tras 15 min (TTL del access token).
- **SEC-SE-05** Dos cadenas de conexión: `DATABASE_URL` (rol `app_runtime`, solo la API) y `MIGRATION_DATABASE_URL` (migrador, solo el paso de migración en CI/deploy).
- **SEC-SE-06** Ningún secreto, token, cookie, header `Authorization` ni password aparece en logs, errores ni respuestas.

| Variable | Secreta | Notas |
| --- | --- | --- |
| `ENV` | no | `dev` / `test` / `prod` |
| `DATABASE_URL` | sí | rol `app_runtime` |
| `MIGRATION_DATABASE_URL` | sí | solo en el job de migración |
| `APP_DB_PASSWORD` | sí | para `provision_roles.py` (`ALTER ROLE app_runtime ... PASSWORD`) |
| `REDIS_URL` | sí |  |
| `JWT_SECRET_CURRENT` / `JWT_SECRET_PREVIOUS` | sí | ≥ 32 bytes; previous opcional |
| `JWT_ISSUER` / `JWT_AUDIENCE` | no |  |
| `ACCESS_TTL_MIN` / `REFRESH_TTL_DAYS` | no | 15 / 14 |
| `INVITATION_TTL_HOURS` | no | 72 |
| `APP_ORIGIN` / `APP_HOST` | no | para links, `Origin` y `TrustedHost` |
| `COOKIE_SECURE` / `REFRESH_COOKIE_NAME` | no | true / `__Secure-rt` en prod |
| `FORWARDED_ALLOW_IPS` | no | `*` solo si el contenedor no es accesible directo |
| `DOCS_ENABLED` | no | false en prod |
| `EMAIL_PROVIDER` / `EMAIL_FROM` / `SMTP_URL` | `SMTP_URL` sí | `console` en dev (imprime el link) |
| `METRICS_TOKEN` | sí | protege `/metrics` |
| `LOG_LEVEL` | no | `INFO` |

## 9. Cabeceras, cookies y errores (SEC-HD)

- **SEC-HD-01** Middleware de cabeceras en todas las respuestas: `Strict-Transport-Security: max-age=63072000; includeSubDomains`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Permissions-Policy: camera=(), microphone=(), geolocation=()`, `Cross-Origin-Opener-Policy: same-origin`.
- **SEC-HD-02** `Cache-Control: no-store` en `/api/*`.
- **SEC-HD-03** Sin CORS (mismo origen: la API sirve la SPA; en desarrollo, proxy de Vite hacia la API). Si algún día hace falta, lista blanca explícita, nunca `*` con credenciales.
- **SEC-HD-04** CSP de la SPA: `default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'`. Si la librería de UI inyecta estilos en línea, se permite `style-src 'self' 'unsafe-inline'` y se documenta; **nunca** `unsafe-inline`/`unsafe-eval` en `script-src`.
- **SEC-HD-05** Producción: `docs_url=None, redoc_url=None, openapi_url=None`. `uvicorn --no-server-header`. `TrustedHostMiddleware` con `APP_HOST`. Sin rutas de prueba ni de debug.
- **SEC-HD-06** Errores 5xx: cuerpo genérico + `request_id`; el stack trace solo va a logs.

## 10. Dependencias e integridad (SEC-DP)

- **SEC-DP-01** Lockfile con hashes (`uv`/`pip-tools`) y `package-lock.json`; `npm ci` y `pip install --require-hashes` en CI.
- **SEC-DP-02** CI ejecuta `pip-audit` y `npm audit --audit-level=high`; falla con hallazgos altos o críticos.
- **SEC-DP-03** Dependabot (o Renovate) semanal.
- **SEC-DP-04** Sin recursos de CDN externos: fuentes e iconos se instalan por npm y se empaquetan. Si inevitable, `integrity="sha384-…"` + `crossorigin`.
- **SEC-DP-05** Las migraciones corren solo desde CI/deploy con el rol migrador; nunca a mano en producción.
- **SEC-DP-06** Imagen base fijada (`python:3.12-slim` con digest) y escaneada con Trivy; contenedor sin root.

## 11. Eventos de seguridad y trazabilidad (SEC-LG)

**Dos destinos, con propósitos distintos:**

- **Logs de aplicación (JSON, stdout):** todos los eventos de seguridad. Incluyen los que **no tienen tenant** (login fallido, registro), que por eso no caben en `audit_log` (`tenant_id` es NOT NULL).
- **`audit_log` (BD, por tenant, append-only):** acciones de negocio y de membresía. Se inserta **en la misma transacción** que el cambio. `changes` guarda solo campos modificados (`{campo: {old, new}}`), nunca passwords ni tokens.

| Evento (log) | Cuándo | Campos |
| --- | --- | --- |
| `auth.login.success` / `auth.login.failure` | cada intento | `user_id?`, `reason` interno (`unknown_user`, `bad_password`, `locked`), `ip` |
| `auth.refresh.reuse_detected` | reutilización de refresh | `user_id`, `tenant_id`, `family_id` → **alerta** |
| `auth.logout`, `auth.tenant.switch`, `auth.password.changed` |  | `user_id`, `tenant_id` |
| `authz.denied` | 403 | `permission`, `role`, `route` |
| `ratelimit.hit` / `ratelimit.backend_down` | 429 / Redis caído | `scope` |
| `tenant.isolation.violation` | error SQLSTATE 42501 (RLS) | **alerta crítica**: es un bug o un ataque |
| `member.role_changed`, `invitation.accepted` |  | `actor`, `target`, `old`, `new` |

- **SEC-LG-01** En `audit_log` se registran con `action`: `create`/`update`/`delete` de proyectos y tareas, `role_change` en cambios de rol/estado, `invite` al crear/aceptar/revocar invitaciones, `login` al seleccionar o cambiar de tenant.
- **SEC-LG-02** Todo log lleva `request_id`, `user_id`, `tenant_id` (si existen). Prohibido registrar el email completo (usar `user_id`).

## 12. Plan de pruebas de seguridad (criterios de aceptación)

| ID | Prueba | Resultado esperado |
| --- | --- | --- |
| T01 | Token del tenant A pide `GET /projects/{id}`, `/tasks/{id}`, `/members/{id}`, `/invitations`, `/audit-log` con IDs del tenant B | 404 en todos |
| T02 | Crear tarea con `project_id` de B; asignar a usuario de B | 404 / 422 |
| T03 | Body con `tenant_id`, `role` extra o `created_by` | 422 |
| T04 | Matriz RBAC parametrizada: rol × endpoint según §5.1 | 200/201/204 o 403 exactos |
| T05 | `member` edita proyecto/tarea ajenos (ABAC) | 403 |
| T06 | `admin` promueve a owner; `admin` edita a `admin`; auto-cambio de rol | 403 |
| T07 | Degradar/eliminar al último owner; dos admins a la vez | 409 `LAST_OWNER`; sin carrera |
| T08 | JWT expirado, firma alterada, `alg=none`, `aud`/`iss` erróneos, sin `tid`, `typ=select_tenant` en ruta normal | 401 |
| T09 | Miembro removido/suspendido con access token aún vigente | 401/403 inmediato |
| T10 | Refresh: rotación correcta; reutilizar el viejo revoca la familia; sin header CSRF | OK / 401 / 403 |
| T11 | Login con usuario inexistente vs. password mala | mismo status, mismo cuerpo, tiempos comparables |
| T12 | 6.º login en 1 min; 10 fallos en 15 min; registro 6.º en 1 h | 429 con `Retry-After` |
| T13 | Redis caído | login/registro 503; `GET /projects` funciona |
| T14 | Cabeceras §9 presentes; `/docs` y `/openapi.json` 404 en prod; sin `Server`; 500 sin stack | cumple |
| T15 | Payloads SQLi en `q`, nombres y `sort` | tratados como literal / 422 |
| T16 | Texto con `<script>` guardado y mostrado en la UI | se muestra como texto |
| T17 | Introspección de `app.routes`: toda ruta no pública declara permiso | cumple |
| T18 | Arranque en `prod` con secreto corto o `COOKIE_SECURE=false` | no arranca |
| T19 | Con `app_runtime` sin `set_config`: consultas a tablas con RLS | 0 filas |
| T20 | `UPDATE`/`DELETE` sobre `audit_log` con `app_runtime`; cada operación crítica deja fila | denegado / fila presente |
| T21 | `pip-audit`, `npm audit`, gitleaks, Trivy | sin hallazgos altos |

## 13. Decisiones (ADR) nuevas o modificadas

```
ADR-006 (ENMENDADO) JWT: sub, tid, jti, iss, aud, exp. SIN role. El rol se lee de BD en cada request.
ADR-012 Passwords: Argon2id.
ADR-013 JWT HS256 con kid y rotación de 2 claves. Migrar a EdDSA/RS256 al separar servicios.
ADR-014 Refresh en cookie httpOnly (Path=/api/v1/auth, SameSite=Strict); access en memoria.
ADR-015 Mismo origen: la API sirve la SPA. Sin CORS.
ADR-016 Rate limit en Redis (ventana fija). Auth falla cerrado (503); resto falla abierto con alerta.
ADR-017 Fuera del MVP: MFA, OAuth2 social, verificación de email, reset de password. Riesgo documentado.
ADR-018 Permisos por código en un único mapa (authz.py); ABAC en funciones can_*.
ADR-019 Flujos pre-tenant vía funciones SECURITY DEFINER (migraciones 0003 y 0004).
```

**Archivos entregados con este documento:** `migrations/sql/0004_auth_helpers.sql` y `migrations/versions/0004_auth_helpers.py` (preview de invitación, logout por cookie, revocación total y timeouts del rol `app_runtime`). Probados en PostgreSQL 16 junto con 0001–0003.
