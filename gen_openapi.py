#!/usr/bin/env python3
"""Generate openapi.json by running the FastAPI app temporarily."""
import json
import subprocess
import sys
import time
import os

env = dict(os.environ)
env["DATABASE_URL"] = "postgresql+psycopg://app_runtime:dev_app_pw@localhost:55432/saas_test"
env["MIGRATION_DATABASE_URL"] = "postgresql+psycopg://postgres:postgres@localhost:55432/saas_test"
env["REDIS_URL"] = "redis://localhost:6379/0"
env["APP_ORIGIN"] = "http://localhost:8000"
env["APP_HOST"] = "localhost,127.0.0.1,testserver"
env["COOKIE_SECURE"] = "false"
env["ENV"] = "dev"
env["DOCS_ENABLED"] = "true"
env["METRICS_TOKEN"] = "change-me-metrics-token"

proc = subprocess.Popen(
    [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000"],
    env=env,
    cwd="C:\\1-27\\12-01\\software\\semana1\\SaaS_multitenant_gestion_proyectos\\backend",
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE,
)

time.sleep(3)

try:
    import requests
    r = requests.get("http://127.0.0.1:8000/openapi.json", timeout=10)
    with open("C:\\1-27\\12-01\\software\\semana1\\SaaS_multitenant_gestion_proyectos\\docs\\openapi.json", "w") as f:
        json.dump(r.json(), f, indent=2)
    print(f"openapi.json generated successfully, size: {len(r.json())} entries")
except Exception as e:
    print(f"Error exporting openapi: {e}")
finally:
    proc.terminate()
    proc.wait()
    print("Server stopped")