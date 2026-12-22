-- NO importar en Vertabelo. Ejecutar con el rol dueño de las tablas (migrador), tras 0002.
-- Si tu hosting no permite roles con BYPASSRLS: quita los FORCE ROW LEVEL SECURITY
-- y deja las funciones a nombre del dueño de las tablas.

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_runtime') THEN
        CREATE ROLE app_runtime NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'auth_fn_owner') THEN
        CREATE ROLE auth_fn_owner NOLOGIN BYPASSRLS;
    END IF;
END $$;
-- Fuera de la migracion:  ALTER ROLE app_runtime LOGIN PASSWORD '...';

GRANT USAGE ON SCHEMA public TO app_runtime, auth_fn_owner;
GRANT SELECT, INSERT, UPDATE, DELETE ON
    tenants, users, memberships, invitations, refresh_tokens, projects, tasks
    TO app_runtime;
GRANT SELECT, INSERT ON audit_log TO app_runtime;
GRANT USAGE ON SEQUENCE audit_log_id_seq TO app_runtime;
GRANT SELECT, INSERT, UPDATE ON
    users, tenants, memberships, invitations, refresh_tokens TO auth_fn_owner;

DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['memberships','invitations','refresh_tokens','projects','tasks'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format($f$
            CREATE POLICY tenant_isolation ON %I
            USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
            WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
        $f$, t);
    END LOOP;
END $$;

ALTER TABLE audit_log ENABLE ROW LEVEL SECURITY;
ALTER TABLE audit_log FORCE ROW LEVEL SECURITY;
CREATE POLICY audit_select ON audit_log FOR SELECT
    USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid);
CREATE POLICY audit_insert ON audit_log FOR INSERT
    WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid);

CREATE FUNCTION auth_list_memberships(p_user_id uuid)
RETURNS TABLE (tenant_id uuid, tenant_name varchar, tenant_slug varchar, role varchar)
LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
    SELECT m.tenant_id, t.name, t.slug, m.role
    FROM memberships m JOIN tenants t ON t.id = m.tenant_id
    WHERE m.user_id = p_user_id AND m.status = 'active'
      AND t.status = 'active' AND t.deleted_at IS NULL;
$$;

CREATE FUNCTION auth_rotate_refresh_token(
    p_old_hash varchar, p_new_hash varchar, p_new_expires timestamptz)
RETURNS TABLE (user_id uuid, tenant_id uuid, role varchar)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    v_old  refresh_tokens%ROWTYPE;
    v_new  uuid;
BEGIN
    UPDATE refresh_tokens SET revoked_at = now()
    WHERE token_hash = p_old_hash AND revoked_at IS NULL AND expires_at > now()
    RETURNING * INTO v_old;

    IF NOT FOUND THEN
        SELECT * INTO v_old FROM refresh_tokens WHERE token_hash = p_old_hash;
        IF FOUND THEN
            UPDATE refresh_tokens SET revoked_at = now()
            WHERE family_id = v_old.family_id AND revoked_at IS NULL;
        END IF;
        RETURN;
    END IF;

    INSERT INTO refresh_tokens (user_id, tenant_id, family_id, token_hash, expires_at)
    VALUES (v_old.user_id, v_old.tenant_id, v_old.family_id, p_new_hash, p_new_expires)
    RETURNING id INTO v_new;

    UPDATE refresh_tokens SET replaced_by = v_new WHERE id = v_old.id;

    RETURN QUERY
    SELECT m.user_id, m.tenant_id, m.role FROM memberships m
    WHERE m.tenant_id = v_old.tenant_id AND m.user_id = v_old.user_id AND m.status = 'active';
END $$;

CREATE FUNCTION auth_accept_invitation(p_token_hash varchar, p_user_id uuid)
RETURNS TABLE (tenant_id uuid, role varchar)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    v_inv invitations%ROWTYPE;
BEGIN
    UPDATE invitations i SET accepted_at = now()
    FROM users u
    WHERE i.token_hash = p_token_hash AND i.accepted_at IS NULL AND i.expires_at > now()
      AND u.id = p_user_id AND lower(u.email) = lower(i.email)
    RETURNING i.* INTO v_inv;

    IF NOT FOUND THEN RETURN; END IF;

    INSERT INTO memberships (tenant_id, user_id, role, invited_by)
    VALUES (v_inv.tenant_id, p_user_id, v_inv.role, v_inv.invited_by)
    ON CONFLICT ON CONSTRAINT memberships_tenant_user_uq
    DO UPDATE SET status = 'active', role = EXCLUDED.role;

    RETURN QUERY SELECT v_inv.tenant_id, v_inv.role;
END $$;

ALTER FUNCTION auth_list_memberships(uuid) OWNER TO auth_fn_owner;
ALTER FUNCTION auth_rotate_refresh_token(varchar, varchar, timestamptz) OWNER TO auth_fn_owner;
ALTER FUNCTION auth_accept_invitation(varchar, uuid) OWNER TO auth_fn_owner;
REVOKE ALL ON FUNCTION auth_list_memberships(uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION auth_rotate_refresh_token(varchar, varchar, timestamptz) FROM PUBLIC;
REVOKE ALL ON FUNCTION auth_accept_invitation(varchar, uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION auth_list_memberships(uuid) TO app_runtime;
GRANT EXECUTE ON FUNCTION auth_rotate_refresh_token(varchar, varchar, timestamptz) TO app_runtime;
GRANT EXECUTE ON FUNCTION auth_accept_invitation(varchar, uuid) TO app_runtime;
