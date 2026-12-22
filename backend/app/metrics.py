"""Metricas Prometheus (Dia 4 sec. 7.3). Etiquetas de baja cardinalidad."""
from __future__ import annotations

from prometheus_client import Counter, Gauge, Histogram

http_requests_total = Counter(
    "http_requests_total",
    "Total de requests HTTP",
    ["method", "route", "status"],
)

http_request_duration_seconds = Histogram(
    "http_request_duration_seconds",
    "Duracion de requests HTTP en segundos",
    ["method", "route"],
    buckets=(0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 5.0),
)

auth_login_total = Counter(
    "auth_login_total",
    "Intentos de login",
    ["result"],
)

auth_refresh_reuse_total = Counter(
    "auth_refresh_reuse_total",
    "Reutilizaciones de refresh token detectadas",
)

ratelimit_hits_total = Counter(
    "ratelimit_hits_total",
    "Requests limitados por rate limit",
    ["scope"],
)

authz_denied_total = Counter(
    "authz_denied_total",
    "Denegaciones de autorizacion (RBAC/ABAC)",
    ["permission"],
)

tenant_isolation_violation_total = Counter(
    "tenant_isolation_violation_total",
    "Errores SQLSTATE 42501 (posible violacion de aislamiento RLS)",
)

db_pool_in_use = Gauge(
    "db_pool_in_use",
    "Conexiones actualmente en uso en el pool de base de datos",
)
