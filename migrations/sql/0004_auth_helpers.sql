-- NO importar en Vertabelo. Ejecutar con el rol migrador, tras 0003.
-- Funciones SECURITY DEFINER para flujos que ocurren ANTES de conocer el tenant
-- (o que cruzan tenants): vista previa de invitacion, logout por cookie, cambio de password.

-- 1) Vista previa de invitacion (publica, por token). No expone datos si expiro o ya se uso.
CREATE FUNCTION auth_preview_invitation(p_token_hash varchar)
RETURNS TABLE (tenant_name varchar, invited_email varchar, invited_role varchar,
               expires_at timestamptz, user_exists boolean)
LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT t.name, i.email, i.role, i.expires_at,
           EXISTS (SELECT 1 FROM users u WHERE lower(u.email) = lower(i.email))
    FROM invitations i JOIN tenants t ON t.id = i.tenant_id
    WHERE i.token_hash = p_token_hash AND i.accepted_at IS NULL AND i.expires_at > now()
      AND t.status = 'active' AND t.deleted_at IS NULL;
$$;

-- 2) Logout: revoca la familia completa del refresh token recibido por cookie
CREATE FUNCTION auth_revoke_refresh_family(p_token_hash varchar)
RETURNS integer
LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
    WITH fam AS (SELECT family_id FROM refresh_tokens WHERE token_hash = p_token_hash),
         upd AS (UPDATE refresh_tokens SET revoked_at = now()
                 WHERE family_id IN (SELECT family_id FROM fam) AND revoked_at IS NULL
                 RETURNING 1)
    SELECT count(*)::integer FROM upd;
$$;

-- 3) Cambio de password / "cerrar todas las sesiones": revoca tokens del usuario en TODOS sus tenants
CREATE FUNCTION auth_revoke_all_user_tokens(p_user_id uuid)
RETURNS integer
LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
    WITH upd AS (UPDATE refresh_tokens SET revoked_at = now()
                 WHERE user_id = p_user_id AND revoked_at IS NULL RETURNING 1)
    SELECT count(*)::integer FROM upd;
$$;

ALTER FUNCTION auth_preview_invitation(varchar) OWNER TO auth_fn_owner;
ALTER FUNCTION auth_revoke_refresh_family(varchar) OWNER TO auth_fn_owner;
ALTER FUNCTION auth_revoke_all_user_tokens(uuid) OWNER TO auth_fn_owner;
REVOKE ALL ON FUNCTION auth_preview_invitation(varchar) FROM PUBLIC;
REVOKE ALL ON FUNCTION auth_revoke_refresh_family(varchar) FROM PUBLIC;
REVOKE ALL ON FUNCTION auth_revoke_all_user_tokens(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth_preview_invitation(varchar) TO app_runtime;
GRANT EXECUTE ON FUNCTION auth_revoke_refresh_family(varchar) TO app_runtime;
GRANT EXECUTE ON FUNCTION auth_revoke_all_user_tokens(uuid) TO app_runtime;

-- Limites de tiempo para el rol de la app (evita consultas colgadas y transacciones abandonadas).
-- Si tu hosting no permite ALTER ROLE ... SET, configura lo mismo en la URL de conexion
-- (options=-c statement_timeout=5000 ...).
ALTER ROLE app_runtime SET statement_timeout = '5s';
ALTER ROLE app_runtime SET lock_timeout = '3s';
ALTER ROLE app_runtime SET idle_in_transaction_session_timeout = '15s';
