-- SaaS B2B Multi-tenant | PostgreSQL | v2
-- IMPORTABLE EN VERTABELO (motor PostgreSQL). Los scripts 0002 y 0003 NO se importan.

CREATE TABLE tenants (
    id          uuid NOT NULL DEFAULT gen_random_uuid(),
    name        varchar(150) NOT NULL,
    slug        varchar(60)  NOT NULL,
    plan        varchar(20)  NOT NULL DEFAULT 'free',
    status      varchar(20)  NOT NULL DEFAULT 'active',
    created_at  timestamp with time zone NOT NULL DEFAULT now(),
    updated_at  timestamp with time zone NOT NULL DEFAULT now(),
    deleted_at  timestamp with time zone,
    CONSTRAINT tenants_pk PRIMARY KEY (id),
    CONSTRAINT tenants_slug_uq UNIQUE (slug),
    CONSTRAINT tenants_plan_ck CHECK (plan IN ('free','pro','enterprise')),
    CONSTRAINT tenants_status_ck CHECK (status IN ('active','suspended','closed'))
);

CREATE TABLE users (
    id             uuid NOT NULL DEFAULT gen_random_uuid(),
    email          varchar(255) NOT NULL,
    password_hash  varchar(255) NOT NULL,
    full_name      varchar(150) NOT NULL,
    is_active      boolean NOT NULL DEFAULT true,
    last_login_at  timestamp with time zone,
    created_at     timestamp with time zone NOT NULL DEFAULT now(),
    updated_at     timestamp with time zone NOT NULL DEFAULT now(),
    CONSTRAINT users_pk PRIMARY KEY (id),
    CONSTRAINT users_email_uq UNIQUE (email)
);

CREATE TABLE memberships (
    id          uuid NOT NULL DEFAULT gen_random_uuid(),
    tenant_id   uuid NOT NULL,
    user_id     uuid NOT NULL,
    role        varchar(20) NOT NULL DEFAULT 'member',
    status      varchar(20) NOT NULL DEFAULT 'active',
    invited_by  uuid,
    created_at  timestamp with time zone NOT NULL DEFAULT now(),
    updated_at  timestamp with time zone NOT NULL DEFAULT now(),
    CONSTRAINT memberships_pk PRIMARY KEY (id),
    CONSTRAINT memberships_tenant_user_uq UNIQUE (tenant_id, user_id),
    CONSTRAINT memberships_role_ck CHECK (role IN ('owner','admin','member','viewer')),
    CONSTRAINT memberships_status_ck CHECK (status IN ('active','suspended','removed')),
    CONSTRAINT memberships_tenant_fk FOREIGN KEY (tenant_id)
        REFERENCES tenants (id) ON DELETE CASCADE,
    CONSTRAINT memberships_user_fk FOREIGN KEY (user_id)
        REFERENCES users (id) ON DELETE CASCADE,
    CONSTRAINT memberships_invited_by_fk FOREIGN KEY (invited_by)
        REFERENCES users (id) ON DELETE SET NULL
);

CREATE TABLE invitations (
    id          uuid NOT NULL DEFAULT gen_random_uuid(),
    tenant_id   uuid NOT NULL,
    email       varchar(255) NOT NULL,
    role        varchar(20) NOT NULL DEFAULT 'member',
    token_hash  varchar(255) NOT NULL,
    invited_by  uuid,
    expires_at  timestamp with time zone NOT NULL,
    accepted_at timestamp with time zone,
    created_at  timestamp with time zone NOT NULL DEFAULT now(),
    CONSTRAINT invitations_pk PRIMARY KEY (id),
    CONSTRAINT invitations_token_uq UNIQUE (token_hash),
    CONSTRAINT invitations_role_ck CHECK (role IN ('admin','member','viewer')),
    CONSTRAINT invitations_tenant_fk FOREIGN KEY (tenant_id)
        REFERENCES tenants (id) ON DELETE CASCADE,
    CONSTRAINT invitations_invited_by_fk FOREIGN KEY (invited_by)
        REFERENCES users (id) ON DELETE SET NULL
);

CREATE TABLE refresh_tokens (
    id           uuid NOT NULL DEFAULT gen_random_uuid(),
    user_id      uuid NOT NULL,
    tenant_id    uuid NOT NULL,
    family_id    uuid NOT NULL,
    token_hash   varchar(255) NOT NULL,
    replaced_by  uuid,
    expires_at   timestamp with time zone NOT NULL,
    revoked_at   timestamp with time zone,
    created_at   timestamp with time zone NOT NULL DEFAULT now(),
    CONSTRAINT refresh_tokens_pk PRIMARY KEY (id),
    CONSTRAINT refresh_tokens_hash_uq UNIQUE (token_hash),
    CONSTRAINT refresh_tokens_membership_fk FOREIGN KEY (tenant_id, user_id)
        REFERENCES memberships (tenant_id, user_id) ON DELETE CASCADE,
    CONSTRAINT refresh_tokens_replaced_by_fk FOREIGN KEY (replaced_by)
        REFERENCES refresh_tokens (id) ON DELETE SET NULL
);

CREATE TABLE projects (
    id          uuid NOT NULL DEFAULT gen_random_uuid(),
    tenant_id   uuid NOT NULL,
    name        varchar(150) NOT NULL,
    description text,
    status      varchar(20) NOT NULL DEFAULT 'active',
    created_by  uuid NOT NULL,
    created_at  timestamp with time zone NOT NULL DEFAULT now(),
    updated_at  timestamp with time zone NOT NULL DEFAULT now(),
    deleted_at  timestamp with time zone,
    CONSTRAINT projects_pk PRIMARY KEY (id),
    CONSTRAINT projects_tenant_id_uq UNIQUE (tenant_id, id),
    CONSTRAINT projects_status_ck CHECK (status IN ('active','archived')),
    CONSTRAINT projects_tenant_fk FOREIGN KEY (tenant_id)
        REFERENCES tenants (id) ON DELETE CASCADE,
    CONSTRAINT projects_creator_fk FOREIGN KEY (tenant_id, created_by)
        REFERENCES memberships (tenant_id, user_id)
);

CREATE TABLE tasks (
    id          uuid NOT NULL DEFAULT gen_random_uuid(),
    tenant_id   uuid NOT NULL,
    project_id  uuid NOT NULL,
    title       varchar(200) NOT NULL,
    description text,
    status      varchar(20) NOT NULL DEFAULT 'todo',
    priority    smallint NOT NULL DEFAULT 2,
    assignee_id uuid,
    created_by  uuid NOT NULL,
    due_date    date,
    version     integer NOT NULL DEFAULT 1,
    created_at  timestamp with time zone NOT NULL DEFAULT now(),
    updated_at  timestamp with time zone NOT NULL DEFAULT now(),
    deleted_at  timestamp with time zone,
    CONSTRAINT tasks_pk PRIMARY KEY (id),
    CONSTRAINT tasks_tenant_id_uq UNIQUE (tenant_id, id),
    CONSTRAINT tasks_status_ck CHECK (status IN ('todo','in_progress','blocked','done')),
    CONSTRAINT tasks_priority_ck CHECK (priority BETWEEN 1 AND 4),
    CONSTRAINT tasks_project_fk FOREIGN KEY (tenant_id, project_id)
        REFERENCES projects (tenant_id, id) ON DELETE CASCADE,
    CONSTRAINT tasks_assignee_fk FOREIGN KEY (tenant_id, assignee_id)
        REFERENCES memberships (tenant_id, user_id),
    CONSTRAINT tasks_creator_fk FOREIGN KEY (tenant_id, created_by)
        REFERENCES memberships (tenant_id, user_id)
);

CREATE TABLE audit_log (
    id            bigserial NOT NULL,
    tenant_id     uuid NOT NULL,
    actor_user_id uuid,
    entity_type   varchar(50) NOT NULL,
    entity_id     uuid NOT NULL,
    action        varchar(20) NOT NULL,
    changes       jsonb,
    ip_address    varchar(45),
    created_at    timestamp with time zone NOT NULL DEFAULT now(),
    CONSTRAINT audit_log_pk PRIMARY KEY (id),
    CONSTRAINT audit_log_action_ck CHECK (action IN ('create','update','delete','login','role_change','invite')),
    CONSTRAINT audit_log_tenant_fk FOREIGN KEY (tenant_id)
        REFERENCES tenants (id) ON DELETE CASCADE,
    CONSTRAINT audit_log_actor_fk FOREIGN KEY (actor_user_id)
        REFERENCES users (id) ON DELETE SET NULL
);

-- Indices por tenant (empiezan por tenant_id)
CREATE INDEX invitations_tenant_email_idx  ON invitations (tenant_id, email);
CREATE INDEX refresh_tokens_membership_idx ON refresh_tokens (tenant_id, user_id);
CREATE INDEX projects_tenant_status_idx    ON projects (tenant_id, status);
CREATE INDEX projects_creator_idx          ON projects (tenant_id, created_by);
CREATE INDEX tasks_project_status_idx      ON tasks (tenant_id, project_id, status);
CREATE INDEX tasks_assignee_idx            ON tasks (tenant_id, assignee_id);
CREATE INDEX tasks_creator_idx             ON tasks (tenant_id, created_by);
CREATE INDEX tasks_due_date_idx            ON tasks (tenant_id, due_date);
CREATE INDEX audit_tenant_created_idx      ON audit_log (tenant_id, created_at);
CREATE INDEX audit_entity_idx              ON audit_log (tenant_id, entity_type, entity_id);

-- Indices cross-tenant (a proposito NO empiezan por tenant_id: sirven a login/refresh)
CREATE INDEX memberships_user_idx          ON memberships (user_id);
CREATE INDEX refresh_tokens_family_idx     ON refresh_tokens (family_id);
