-- NO importar en Vertabelo. Ejecutar con el rol migrador, tras 0004.
-- Soporte para detectar reutilizacion de refresh tokens (SEC-AU-22):
-- expone solo metadatos del token (sin tocar el token crudo, que nunca se guarda).

CREATE FUNCTION auth_inspect_refresh_token(p_token_hash varchar)
RETURNS TABLE (user_id uuid, tenant_id uuid, family_id uuid,
               revoked_at timestamptz, expires_at timestamptz)
LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT r.user_id, r.tenant_id, r.family_id, r.revoked_at, r.expires_at
    FROM refresh_tokens r
    WHERE r.token_hash = p_token_hash;
$$;

ALTER FUNCTION auth_inspect_refresh_token(varchar) OWNER TO auth_fn_owner;
REVOKE ALL ON FUNCTION auth_inspect_refresh_token(varchar) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth_inspect_refresh_token(varchar) TO app_runtime;
