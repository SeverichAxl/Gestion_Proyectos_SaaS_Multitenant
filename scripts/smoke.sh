#!/usr/bin/env bash
set -euo pipefail
# Smoke test para Plano SaaS multi-tenant
# Uso: scripts/smoke.sh <url-base>
# Ejemplo: scripts/smoke.sh http://localhost:8000

BASE="${1:?uso: smoke.sh https://host}"
API="$BASE/api/v1"
H='Content-Type: application/json'

echo "=== Smoke test para Plano ==="

# 1. Health check
echo -n "Checking /health/ready ... "
if curl -fsS "$BASE/health/ready" >/dev/null 2>&1; then
    echo "ready OK"
else
    echo "FAIL: /health/ready no responde"
    exit 1
fi

# 2. Registro de nuevo tenant (datos reales)
S=$(date +%s)
echo -n "Registering test tenant... "
T=$(curl -fsS -X POST "$API/auth/register" -H "$H" \
  -d "{\"email\":\"smoke+$S@example.com\",\"password\":\"Smoke-pass-$S-xyz\",\"full_name\":\"Smoke\",\"tenant_name\":\"Smoke $S\"}" | jq -r .access_token)

if [ -z "$T" ] || [ "$T" = "null" ]; then
    echo "FAIL: no se obtuvo access_token"
    exit 1
fi
echo "obtained token"

# 3. Crear proyecto
A="Authorization: Bearer $T"
echo -n "Creating project... "
P=$(curl -fsS -X POST "$API/projects" -H "$H" -H "$A" -d '{"name":"P1"}' | jq -r .id)

if [ -z "$P" ] || [ "$P" = "null" ]; then
    echo "FAIL: no se creó proyecto"
    exit 1
fi
echo "project=$P"

# 4. Crear tarea
echo -n "Creating task... "
if curl -fsS -X POST "$API/projects/$P/tasks" -H "$H" -H "$A" -d '{"title":"T1"}' >/dev/null 2>&1; then
    echo "tarea OK"
else
    echo "FAIL: no se creó tarea"
    exit 1
fi

# 5. Sin token → 401
echo -n "Checking /api/v1/projects without auth... "
if [ "$(curl -s -o /dev/null -w '%{http_code}' "$API/projects")" = "401" ]; then
    echo "401 sin token OK"
else
    echo "FAIL: esperábamos 401, got $(curl -s -o /dev/null -w '%{http_code}' "$API/projects")"
    exit 1
fi

# 6. Docs cerrados (openapi.json 404)
echo -n "Checking /openapi.json is 404... "
if [ "$(curl -s -o /dev/null -w '%{http_code}' "$BASE/openapi.json")" = "404" ]; then
    echo "docs cerrados OK"
else
    echo "FAIL: esperábamos 404, got $(curl -s -o /dev/null -w '%{http_code}' "$BASE/openapi.json")"
    exit 1
fi

echo "SMOKE PASSED"