// Cliente HTTP unico del SPA.
//
// Reglas (Dia 4 sec. 6.5):
//  - El access token vive SOLO en memoria (nunca localStorage/sessionStorage).
//  - Ante 401 TOKEN_EXPIRED / UNAUTHENTICATED se hace UN refresh en vuelo (single-flight)
//    y se reintenta la peticion original una sola vez.
//  - Si el refresh falla (401/403) se limpia la sesion y se avisa a React.
//  - Los errores del backend son RFC 9457 (application/problem+json) -> ApiError.
//  - El refresh token viaja en cookie HttpOnly; para /auth/refresh y /auth/logout se envia
//    siempre X-Requested-With: XMLHttpRequest (CSRF).

import type { AuthSuccess } from './types';

export interface ProblemDetail {
  field: string;
  code: string;
  message: string;
}

export interface Problem {
  type?: string;
  title?: string;
  status?: number;
  code?: string;
  detail?: string;
  request_id?: string;
  errors?: ProblemDetail[];
  meta?: Record<string, unknown>;
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly problem: Problem;
  readonly retryAfterHeader: string | null;

  constructor(status: number, problem: Problem, retryAfterHeader: string | null = null) {
    super(problem.detail || problem.title || `Error ${status}`);
    this.name = 'ApiError';
    this.status = status;
    this.code = problem.code || fallbackCode(status);
    this.problem = problem;
    this.retryAfterHeader = retryAfterHeader;
  }

  get requestId(): string | undefined {
    return this.problem.request_id;
  }

  /** Segundos que pide esperar el servidor (meta.retry_after o cabecera Retry-After). */
  get retryAfter(): number | undefined {
    const meta = this.problem.meta?.retry_after;
    if (typeof meta === 'number' && Number.isFinite(meta)) return Math.max(1, Math.ceil(meta));
    if (this.retryAfterHeader) {
      const parsed = Number(this.retryAfterHeader);
      if (Number.isFinite(parsed)) return Math.max(1, Math.ceil(parsed));
    }
    return undefined;
  }

  /** Mapa campo -> mensaje a partir de errors[].field (422 VALIDATION_ERROR). */
  get fieldErrors(): Record<string, string> {
    const out: Record<string, string> = {};
    for (const item of this.problem.errors ?? []) {
      if (item && item.field && !(item.field in out)) {
        out[item.field] = item.message || 'Valor inválido';
      }
    }
    return out;
  }

  get isNetwork(): boolean {
    return this.status === 0;
  }

  get isServer(): boolean {
    return this.status >= 500;
  }
}

function fallbackCode(status: number): string {
  if (status === 0) return 'NETWORK_ERROR';
  if (status >= 500) return 'SERVICE_UNAVAILABLE';
  return 'UNKNOWN';
}

export function toApiError(error: unknown): ApiError {
  if (error instanceof ApiError) return error;
  return new ApiError(0, {
    code: 'NETWORK_ERROR',
    detail: 'No se pudo conectar con el servidor. Revisa tu conexión e inténtalo de nuevo.',
  });
}

/** Mensaje legible para cualquier error (usado en banners y toasts). */
export function errorMessage(error: unknown): string {
  const err = toApiError(error);
  switch (err.code) {
    case 'FORBIDDEN':
      return 'No tienes permiso para realizar esta acción.';
    case 'TENANT_INACTIVE':
      return 'El espacio de trabajo no está activo.';
    case 'NO_ACTIVE_MEMBERSHIP':
      return 'No perteneces a ningún espacio de trabajo activo.';
    case 'SERVICE_UNAVAILABLE':
      return err.problem.detail || 'El servicio no está disponible temporalmente. Inténtalo de nuevo en unos segundos.';
    case 'INTERNAL_ERROR':
      return 'Ocurrió un error inesperado. Inténtalo de nuevo.';
    default:
      return err.message || 'Ocurrió un error inesperado.';
  }
}

// ---------------------------------------------------------------------------
// Token en memoria + listeners de sesion
// ---------------------------------------------------------------------------

const API = '/api/v1';
export const CSRF_HEADERS: Record<string, string> = { 'X-Requested-With': 'XMLHttpRequest' };

let accessToken: string | null = null;
let refreshInFlight: Promise<AuthSuccess | null> | null = null;
let onSessionRefreshed: ((data: AuthSuccess) => void) | null = null;
let onSessionLost: (() => void) | null = null;

export function setAccessToken(token: string | null): void {
  accessToken = token;
}

export function getAccessToken(): string | null {
  return accessToken;
}

export function setSessionListeners(listeners: {
  onRefreshed?: ((data: AuthSuccess) => void) | null;
  onLost?: (() => void) | null;
}): void {
  onSessionRefreshed = listeners.onRefreshed ?? null;
  onSessionLost = listeners.onLost ?? null;
}

// ---------------------------------------------------------------------------
// Fetch base
// ---------------------------------------------------------------------------

export type QueryValue = string | number | boolean | null | undefined;

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PATCH' | 'DELETE';
  body?: unknown;
  query?: Record<string, QueryValue>;
  /** Envia Authorization: Bearer <access token> y activa el reintento tras refresh. Por defecto true. */
  auth?: boolean;
  /** Fuerza un Bearer concreto (p. ej. selection token). Desactiva el auto-refresh. */
  bearer?: string;
  headers?: Record<string, string>;
}

function buildUrl(path: string, query?: Record<string, QueryValue>): string {
  const url = path.startsWith('/api/') ? path : `${API}${path}`;
  if (!query) return url;
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === null || value === '') continue;
    params.set(key, String(value));
  }
  const qs = params.toString();
  return qs ? `${url}?${qs}` : url;
}

async function safeFetch(url: string, init: RequestInit): Promise<Response> {
  try {
    return await fetch(url, { credentials: 'same-origin', ...init });
  } catch {
    throw new ApiError(0, {
      code: 'NETWORK_ERROR',
      detail: 'No se pudo conectar con el servidor. Revisa tu conexión e inténtalo de nuevo.',
    });
  }
}

async function responseToError(res: Response): Promise<ApiError> {
  let problem: Problem = {};
  try {
    const contentType = res.headers.get('content-type') ?? '';
    if (contentType.includes('json')) {
      problem = (await res.json()) as Problem;
    } else {
      const text = await res.text();
      if (text && text.length < 300) problem = { detail: text };
    }
  } catch {
    problem = {};
  }
  if (typeof problem !== 'object' || problem === null) problem = {};
  return new ApiError(res.status, problem, res.headers.get('retry-after'));
}

async function parseOk<T>(res: Response): Promise<T> {
  if (res.status === 204) return undefined as T;
  const contentType = res.headers.get('content-type') ?? '';
  if (contentType.includes('json')) return (await res.json()) as T;
  return (await res.text()) as unknown as T;
}

// ---------------------------------------------------------------------------
// Refresh single-flight
// ---------------------------------------------------------------------------

/**
 * Renueva la sesion con la cookie HttpOnly. Devuelve AuthSuccess o null si la sesion ya no
 * es valida (401/403: REFRESH_INVALID, CSRF_FAILED, TENANT_INACTIVE). Lanza ApiError en
 * fallos transitorios (429/5xx/red) para que la UI muestre el aviso.
 */
export function refreshSession(): Promise<AuthSuccess | null> {
  if (!refreshInFlight) {
    refreshInFlight = (async (): Promise<AuthSuccess | null> => {
      const res = await safeFetch(buildUrl('/auth/refresh'), {
        method: 'POST',
        headers: { Accept: 'application/json', ...CSRF_HEADERS },
      });
      if (res.ok) {
        const data = (await res.json()) as AuthSuccess;
        accessToken = data.access_token;
        return data;
      }
      const err = await responseToError(res);
      if (err.status === 401 || err.status === 403) return null;
      throw err;
    })().finally(() => {
      refreshInFlight = null;
    });
  }
  return refreshInFlight;
}

function notifySessionLost(): void {
  accessToken = null;
  onSessionLost?.();
}

/** POST /auth/logout con CSRF. Nunca lanza: el cliente limpia su estado igualmente. */
export async function logoutRequest(): Promise<void> {
  try {
    await safeFetch(buildUrl('/auth/logout'), {
      method: 'POST',
      headers: { Accept: 'application/json', ...CSRF_HEADERS },
    });
  } catch {
    // La sesion local se limpia aunque el servidor no responda.
  }
}

// ---------------------------------------------------------------------------
// Peticion generica
// ---------------------------------------------------------------------------

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = 'GET', body, query, auth = true, bearer, headers } = options;
  const url = buildUrl(path, query);

  const perform = async (): Promise<Response> => {
    const finalHeaders: Record<string, string> = { Accept: 'application/json', ...headers };
    if (body !== undefined) finalHeaders['Content-Type'] = 'application/json';
    if (bearer !== undefined) finalHeaders.Authorization = `Bearer ${bearer}`;
    else if (auth && accessToken) finalHeaders.Authorization = `Bearer ${accessToken}`;
    return safeFetch(url, {
      method,
      headers: finalHeaders,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  };

  let res = await perform();
  if (res.ok) return parseOk<T>(res);

  let error = await responseToError(res);

  if (auth && bearer === undefined && error.status === 401 && (error.code === 'TOKEN_EXPIRED' || error.code === 'UNAUTHENTICATED')) {
    // Un unico refresh en vuelo para todas las peticiones concurrentes.
    const refreshed = await refreshSession();
    if (!refreshed) {
      notifySessionLost();
      throw error;
    }
    onSessionRefreshed?.(refreshed);
    // Reintento unico de la peticion original con el token nuevo.
    res = await perform();
    if (res.ok) return parseOk<T>(res);
    error = await responseToError(res);
    if (error.status === 401 && (error.code === 'TOKEN_EXPIRED' || error.code === 'UNAUTHENTICATED')) {
      notifySessionLost();
    }
  }

  throw error;
}

export const api = {
  get: <T>(path: string, options: Omit<RequestOptions, 'method' | 'body'> = {}) =>
    apiRequest<T>(path, { ...options, method: 'GET' }),
  post: <T>(path: string, body?: unknown, options: Omit<RequestOptions, 'method' | 'body'> = {}) =>
    apiRequest<T>(path, { ...options, method: 'POST', body }),
  patch: <T>(path: string, body: unknown, options: Omit<RequestOptions, 'method' | 'body'> = {}) =>
    apiRequest<T>(path, { ...options, method: 'PATCH', body }),
  delete: <T = void>(path: string, body?: unknown, options: Omit<RequestOptions, 'method' | 'body'> = {}) =>
    apiRequest<T>(path, { ...options, method: 'DELETE', body }),
};
