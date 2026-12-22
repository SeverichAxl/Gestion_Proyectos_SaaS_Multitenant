import { useEffect, useState, type FormEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { ApiError, api, toApiError } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { Icon } from '../components/Icon';
import {
  EmptyState,
  Field,
  Loading,
  Modal,
  Pagination,
  ProblemBanner,
  Stamp,
  useCooldown,
  useDebounced,
  useDocumentTitle,
  useResource,
  useToast,
} from '../components/ui';
import { PROJECT_STATUS_LABEL, formatDate, shortId } from '../lib/format';
import type { Page, Project } from '../api/types';

const PAGE_SIZE = 12;

const SORT_OPTIONS = [
  { value: '-created_at', label: 'Más recientes' },
  { value: 'created_at', label: 'Más antiguos' },
  { value: '-updated_at', label: 'Editados recientemente' },
  { value: 'name', label: 'Nombre (A–Z)' },
  { value: '-name', label: 'Nombre (Z–A)' },
];

export function ProjectsPage() {
  useDocumentTitle('Proyectos');
  const { has } = useAuth();
  const navigate = useNavigate();
  const toast = useToast();
  const [q, setQ] = useState('');
  const debouncedQ = useDebounced(q, 300);
  const [status, setStatus] = useState('');
  const [sort, setSort] = useState('-created_at');
  const [offset, setOffset] = useState(0);
  const [createOpen, setCreateOpen] = useState(false);

  useEffect(() => {
    setOffset(0);
  }, [debouncedQ, status, sort]);

  const projects = useResource<Page<Project>>(
    () =>
      api.get<Page<Project>>('/projects', {
        query: {
          status: status || undefined,
          q: debouncedQ.trim() || undefined,
          sort,
          limit: PAGE_SIZE,
          offset,
        },
      }),
    [debouncedQ, status, sort, offset],
  );

  const canCreate = has('project:create');
  const items = projects.data?.items ?? [];
  const total = projects.data?.total ?? 0;
  const hasFilters = Boolean(q.trim() || status);

  const clearFilters = () => {
    setQ('');
    setStatus('');
    setSort('-created_at');
  };

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <span className="kicker">Planos del espacio</span>
          <h1 className="display">Proyectos</h1>
          <p className="page-sub">
            Cada proyecto es una lámina de trabajo. Entra para ver y coordinar sus tareas, o crea uno nuevo si tu rol lo
            permite.
          </p>
        </div>
        {canCreate ? (
          <button type="button" className="btn btn-primary btn-lg" onClick={() => setCreateOpen(true)}>
            <Icon name="plus" size={16} /> Nuevo proyecto
          </button>
        ) : null}
      </header>

      <div className="filters" role="search">
        <Field label="Buscar por nombre" htmlFor="proj-q" className="grow">
          <div className="input-group">
            <input
              id="proj-q"
              className="input"
              type="search"
              placeholder="Ej. rediseño, web, campaña…"
              value={q}
              onChange={(e) => setQ(e.target.value)}
              maxLength={200}
            />
            <span className="input-addon input-addon-static">
              <Icon name="search" size={16} />
            </span>
          </div>
        </Field>
        <Field label="Estado" htmlFor="proj-status">
          <select id="proj-status" className="select" value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">Todos</option>
            <option value="active">Activos</option>
            <option value="archived">Archivados</option>
          </select>
        </Field>
        <Field label="Ordenar por" htmlFor="proj-sort">
          <select id="proj-sort" className="select" value={sort} onChange={(e) => setSort(e.target.value)}>
            {SORT_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </Field>
        {hasFilters ? (
          <button type="button" className="btn btn-ghost filter-clear" onClick={clearFilters}>
            Limpiar filtros
          </button>
        ) : null}
      </div>

      {projects.error ? (
        <ProblemBanner error={projects.error} onDismiss={projects.reload} />
      ) : null}

      {projects.loading && !projects.data ? (
        <Loading label="Cargando proyectos" />
      ) : items.length === 0 && !projects.loading ? (
        projects.error ? null : hasFilters ? (
          <EmptyState
            icon="search"
            title="Ningún proyecto coincide"
            action={
              <button type="button" className="btn btn-outline" onClick={clearFilters}>
                Limpiar filtros
              </button>
            }
          >
            Prueba con otro término de búsqueda o cambia el filtro de estado.
          </EmptyState>
        ) : (
          <EmptyState
            icon="projects"
            title="Todavía no hay proyectos"
            action={
              canCreate ? (
                <button type="button" className="btn btn-primary" onClick={() => setCreateOpen(true)}>
                  <Icon name="plus" size={16} /> Crear el primero
                </button>
              ) : (
                <span className="muted">Pide a un miembro con permisos de creación que abra el primer proyecto.</span>
              )
            }
          >
            {canCreate
              ? 'Abre el primer plano del espacio: ponle nombre y una descripción breve para que el equipo sepa de qué trata.'
              : 'Cuando alguien con permisos cree un proyecto, aparecerá aquí.'}
          </EmptyState>
        )
      ) : (
        <>
          <div className={`proj-grid${projects.loading ? ' is-refreshing' : ''}`}>
            {items.map((project, index) => (
              <Link
                key={project.id}
                to={`/projects/${project.id}`}
                className={`proj-card${project.status === 'archived' ? ' archived' : ''}`}
              >
                <div className="sheet-head">
                  <span className="mono-id">PRJ-{shortId(project.id)}</span>
                  <span className="sheet-idx">LÁMINA {String(offset + index + 1).padStart(2, '0')}</span>
                </div>
                <div className="proj-body">
                  <div className="proj-title-row">
                    <h2 className="proj-title">{project.name}</h2>
                    <Stamp tone={project.status}>{PROJECT_STATUS_LABEL[project.status]}</Stamp>
                  </div>
                  {project.description ? (
                    <p className="proj-desc">{project.description}</p>
                  ) : (
                    <p className="proj-desc proj-desc-empty">Sin descripción.</p>
                  )}
                </div>
                <div className="proj-foot">
                  <span>Alta {formatDate(project.created_at)}</span>
                  <span className="proj-foot-go">
                    Abrir <Icon name="arrowRight" size={13} />
                  </span>
                </div>
              </Link>
            ))}
          </div>

          <Pagination total={total} limit={PAGE_SIZE} offset={offset} onChange={setOffset} />
        </>
      )}

      {createOpen ? (
        <CreateProjectModal
          onClose={() => setCreateOpen(false)}
          onCreated={(project) => {
            setCreateOpen(false);
            toast.push(`Proyecto «${project.name}» creado.`);
            navigate(`/projects/${project.id}`);
          }}
        />
      ) : null}
    </div>
  );
}

function CreateProjectModal({ onClose, onCreated }: { onClose: () => void; onCreated: (project: Project) => void }) {
  const cooldown = useCooldown();
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    const local: Record<string, string> = {};
    const cleanName = name.trim();
    if (!cleanName) local.name = 'Ponle un nombre al proyecto.';
    else if (cleanName.length > 150) local.name = 'Máximo 150 caracteres.';
    if (description.length > 10000) local.description = 'Máximo 10000 caracteres.';
    setFieldErrors(local);
    setError(null);
    if (Object.keys(local).length > 0) return;

    setBusy(true);
    try {
      const cleanDescription = description.trim();
      const project = await api.post<Project>('/projects', {
        name: cleanName,
        description: cleanDescription ? cleanDescription : null,
      });
      onCreated(project);
    } catch (err) {
      const apiErr = toApiError(err);
      if (apiErr.code === 'PROJECT_NAME_TAKEN') {
        setFieldErrors({ name: 'Ya existe un proyecto activo con ese nombre. Prueba con otro.' });
      } else if (apiErr.code === 'VALIDATION_ERROR') {
        const fe = apiErr.fieldErrors;
        const mapped: Record<string, string> = {};
        if (fe.name) mapped.name = fe.name;
        if (fe.description) mapped.description = fe.description;
        if (Object.keys(mapped).length > 0) setFieldErrors(mapped);
        else setError(apiErr);
      } else {
        setError(apiErr);
      }
      if (apiErr.status === 429) cooldown.start(apiErr.retryAfter ?? 60);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      title="Nuevo proyecto"
      kicker="Lámina nueva"
      onClose={onClose}
      width={540}
      footer={
        <>
          <button type="button" className="btn btn-ghost" onClick={onClose} disabled={busy}>
            Cancelar
          </button>
          <button type="submit" form="create-project-form" className="btn btn-primary" disabled={busy || cooldown.seconds > 0}>
            {busy ? 'Creando…' : cooldown.seconds > 0 ? `Espera ${cooldown.seconds} s` : 'Crear proyecto'}
          </button>
        </>
      }
    >
      <form id="create-project-form" className="form-stack" onSubmit={handleSubmit} noValidate>
        <Field label="Nombre" htmlFor="np-name" error={fieldErrors.name} hint={`${name.trim().length}/150`}>
          <input
            id="np-name"
            className="input"
            type="text"
            placeholder="Ej. Rediseño del sitio web"
            value={name}
            onChange={(e) => setName(e.target.value)}
            aria-invalid={Boolean(fieldErrors.name)}
            maxLength={150}
            autoFocus
          />
        </Field>
        <Field label="Descripción (opcional)" htmlFor="np-desc" error={fieldErrors.description} hint="Qué incluye, para quién es, fechas clave…">
          <textarea
            id="np-desc"
            className="textarea"
            rows={4}
            placeholder="Objetivo del proyecto, alcance y notas para el equipo."
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            aria-invalid={Boolean(fieldErrors.description)}
            maxLength={10000}
          />
        </Field>
        <ProblemBanner error={error} cooldownSeconds={cooldown.seconds} />
      </form>
    </Modal>
  );
}
