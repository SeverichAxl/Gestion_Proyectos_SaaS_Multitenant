-- NO importar en Vertabelo. Ejecutar en PostgreSQL tras 0001.

CREATE UNIQUE INDEX users_email_lower_uq ON users (lower(email));

CREATE UNIQUE INDEX projects_tenant_name_active_uq
    ON projects (tenant_id, name) WHERE deleted_at IS NULL;

CREATE UNIQUE INDEX invitations_pending_uq
    ON invitations (tenant_id, lower(email)) WHERE accepted_at IS NULL;

-- updated_at automatico (version NO va aqui: lo incrementa el UPDATE de la app)
CREATE FUNCTION set_updated_at() RETURNS trigger AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER tenants_updated_at     BEFORE UPDATE ON tenants     FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TRIGGER users_updated_at       BEFORE UPDATE ON users       FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TRIGGER memberships_updated_at BEFORE UPDATE ON memberships FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TRIGGER projects_updated_at    BEFORE UPDATE ON projects    FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TRIGGER tasks_updated_at       BEFORE UPDATE ON tasks       FOR EACH ROW EXECUTE FUNCTION set_updated_at();
