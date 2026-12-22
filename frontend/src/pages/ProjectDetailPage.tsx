import { useCallback, useEffect, useMemo, useState, type FormEvent, type ReactNode } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { ApiError, api, toApiError } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { Icon } from '../components/Icon';
import {
  ConfirmDialog,
  EmptyState,
  Field,
  InfoBanner,
  Loading,
  Modal,
  Pagination,
  PriorityBars,
  ProblemBanner,
  Stamp,
  useCooldown,
  useDebounced,
  useDocumentTitle,
  useResource,
  useToast,
} from '../components/ui';
import {
  PRIORITY_LABEL,
  PROJECT_STATUS_LABEL,
  TASK_STATUS_LABEL,
  formatDate,
  formatDateTime,
  formatDueDate,
  isOverdue,
  shortId,
} from '../lib/format';
import type { Member, Page, Project, Task, TaskStatus } from '../api/types';

const PAGE_SIZE = 10;
const TASK_STATUSES: TaskStatus[] = ['todo', 'in_progress', 'blocked', 'done'];
const PRIORITIES = [1, 2, 3, 4];

const TASK_SORT_OPTIONS = [
  { value: '-created_at', label: 'Más recientes' },
  { value: 'created_at', label: 'Más antiguas' },
  { value: '-updated_at', label: 'Editadas recientemente' },
  { value: 'priority', label: 'Prioridad (menor primero)' },
  { value: '-priority', label: 'Prioridad (urgente primero)' },
  { value: 'due_date', label: 'Vencimiento próximo' },
  { value: 'title', label: 'Título (A–Z)' },
];

export function ProjectDetailPage() {
  const { projectId = '' } = useParams();
  const { session, has } = useAuth();
  const navigate = useNavigate();
  const toast = useToast();
  const [searchParams, setSearchParams] = useSearchParams();

  // ---- Proyecto ----
  const project = useResource<Project>(() => api.get<Project>(`/projects/${projectId}`), [projectId]);
  const [editOpen, setEditOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deleteBusy, setDeleteBusy] = useState(false);
  const [deleteError, setDeleteError] = useState<ApiError | null>(null);
  const deleteCooldown = useCooldown();
  const [archiveBusy, setArchiveBusy] = useState(false);
  const [actionError, setActionError] = useState<ApiError | null>(null);
  const actionCooldown = useCooldown();

  // ---- Equipo (para asignar y resolver nombres) ----
  const membersRes = useResource<Page<Member>>(
    () => api.get<Page<Member>>('/members', { query: { status: 'active', limit: 100 } }),
    [],
  );
  const members = useMemo(() => membersRes.data?.items ?? [], [membersRes.data]);
  const membersMap = useMemo(() => new Map(members.map((m) => [m.user_id, m.full_name])), [members]);

  // ---- Tareas: filtros ----
  const [q, setQ] = useState('');
  const debouncedQ = useDebounced(q, 300);
  const [statusFilter, setStatusFilter] = useState('');
  const [priorityFilter, setPriorityFilter] = useState('');
  const [assigneeFilter, setAssigneeFilter] = useState('');
  const [dueBefore, setDueBefore] = useState('');
  const [sort, setSort] = useState('-created_at');
  const [offset, setOffset] = useState(0);

  useEffect(() => {
    setOffset(0);
  }, [debouncedQ, statusFilter, priorityFilter, assigneeFilter, dueBefore, sort]);

  const tasks = useResource<Page<Task>>(
    () =>
      api.get<Page<Task>>(`/projects/${projectId}/tasks`, {
        query: {
          q: debouncedQ.trim() || undefined,
          status: statusFilter || undefined,
          priority: priorityFilter || undefined,
          assignee_id: assigneeFilter || undefined,
          due_before: dueBefore || undefined,
          sort,
          limit: PAGE_SIZE,
          offset,
        },
      }),
    [projectId, debouncedQ, statusFilter, priorityFilter, assigneeFilter, dueBefore, sort, offset],
  );

  // ---- Modales de tarea ----
  const [createOpen, setCreateOpen] = useState(false);
  const [viewTask, setViewTask] = useState<Task | null>(null);
  const [deletingTask, setDeletingTask] = useState<Task | null>(null);
  const [taskDeleteBusy, setTaskDeleteBusy] = useState(false);
  const [taskDeleteError, setTaskDeleteError] = useState<ApiError | null>(null);
  const taskDeleteCooldown = useCooldown();

  const clearTaskParam = useCallback(() => {
    setSearchParams(
      (prev) => {
        if (!prev.has('task')) return prev;
        const next = new URLSearchParams(prev);
        next.delete('task');
        return next;
      },
      { replace: true },
    );
  }, [setSearchParams]);

  // Enlace profundo /projects/{id}?task={task_id}
  const taskParam = searchParams.get('task');
  useEffect(() => {
    if (!taskParam) return;
    let cancelled = false;
    api
      .get<Task>(`/tasks/${taskParam}`)
      .then((task) => {
        if (cancelled) return;
        if (task.project_id === projectId) setViewTask(task);
        else clearTaskParam();
      })
      .catch(() => {
        if (!cancelled) clearTaskParam();
      });
    return () => {
      cancelled = true;
    };
  }, [taskParam, projectId, clearTaskParam]);

  const closeTaskModal = useCallback(() => {
    setViewTask(null);
    clearTaskParam();
  }, [clearTaskParam]);

  const handleTaskCreated = (task: Task) => {
    setCreateOpen(false);
    toast.push(`Tarea «${task.title}» creada.`);
    tasks.reload();
  };

  const handleTaskUpdated = (updated: Task, opts: { close?: boolean } = {}) => {
    tasks.setData((prev) =>
      prev ? { ...prev, items: prev.items.map((t) => (t.id === updated.id ? updated : t)) } : prev,
    );
    setViewTask(updated);
    if (opts.close) closeTaskModal();
  };

  const confirmDeleteTask = async () => {
    if (!deletingTask) return;
    setTaskDeleteBusy(true);
    setTaskDeleteError(null);
    try {
      await api.delete(`/tasks/${deletingTask.id}`);
      const title = deletingTask.title;
      if (viewTask?.id === deletingTask.id) closeTaskModal();
      setDeletingTask(null);
      toast.push(`Tarea «${title}» eliminada.`);
      tasks.reload();
    } catch (err) {
      const apiErr = toApiError(err);
      setTaskDeleteError(apiErr);
      if (apiErr.status === 429) taskDeleteCooldown.start(apiErr.retryAfter ?? 60);
    } finally {
      setTaskDeleteBusy(false);
    }
  };

  // ---- Permisos derivados (el backend siempre vuelve a comprobar) ----
  const data = project.data;
  const role = session?.role ?? 'viewer';
  const userId = session?.user.id ?? '';
  const canEditProject = Boolean(data) && has('project:update') && (role !== 'member' || data?.created_by === userId);
  const canDeleteProject = has('project:delete');

  const canEditTask = (task: Task) =>
    has('task:update') && (role !== 'member' || task.created_by === userId || task.assignee_id === userId);
  const canDeleteTask = (task: Task) =>
    has('task:delete') && (role !== 'member' || task.created_by === userId);

  const handleToggleArchive = async () => {
    if (!data) return;
    setArchiveBusy(true);
    setActionError(null);
    try {
      const nextStatus = data.status === 'active' ? 'archived' : 'active';
      const updated = await api.patch<Project>(`/projects/${projectId}`, { status: nextStatus });
      project.setData(updated);
      toast.push(updated.status === 'archived' ? 'Proyecto archivado: sus tareas quedan en solo lectura.' : 'Proyecto reactivado.');
      tasks.reload();
    } catch (err) {
      const apiErr = toApiError(err);
      setActionError(apiErr);
      if (apiErr.status === 429) actionCooldown.start(apiErr.retryAfter ?? 60);
    } finally {
      setArchiveBusy(false);
    }
  };

  const confirmDeleteProject = async () => {
    if (!data) return;
    setDeleteBusy(true);
    setDeleteError(null);
    try {
      await api.delete(`/projects/${data.id}`);
      toast.push(`Proyecto «${data.name}» eliminado.`);
      navigate('/projects', { replace: true });
    } catch (err) {
      const apiErr = toApiError(err);
      setDeleteError(apiErr);
      if (apiErr.status === 429) deleteCooldown.start(apiErr.retryAfter ?? 60);
    } finally {
      setDeleteBusy(false);
    }
  };

  useDocumentTitle(data?.name ?? 'Proyecto');

  // ---- Render ----
  if (project.loading && !data) {
    return (
      <div className="page">
        <BackLink />
        <Loading label="Cargando proyecto" />
      </div>
    );
  }

  if (!data) {
    const notFound = project.error?.code === 'NOT_FOUND';
    return (
      <div className="page">
        <BackLink />
        {notFound ? (
          <EmptyState
            icon="search"
            title="Este proyecto no existe"
            action={
              <Link to="/projects" className="btn btn-outline">
                <Icon name="arrowLeft" size={15} /> Volver a proyectos
              </Link>
            }
          >
            Puede que lo hayan eliminado o que pertenezca a otro espacio de trabajo.
          </EmptyState>
        ) : (
          <>
            <ProblemBanner error={project.error} onDismiss={project.reload} />
            <button type="button" className="btn btn-outline" onClick={project.reload}>
              <Icon name="refresh" size={15} /> Reintentar
            </button>
          </>
        )}
      </div>
    );
  }

  const archived = data.status === 'archived';
  const taskItems = tasks.data?.items ?? [];
  const taskTotal = tasks.data?.total ?? 0;
  const hasTaskFilters = Boolean(q.trim() || statusFilter || priorityFilter || assigneeFilter || dueBefore);
  const creatorName =
    data.created_by === userId
      ? 'Tú'
      : membersMap.get(data.created_by) ?? `Usuario ${shortId(data.created_by)}`;

  const clearTaskFilters = () => {
    setQ('');
    setStatusFilter('');
    setPriorityFilter('');
    setAssigneeFilter('');
    setDueBefore('');
    setSort('-created_at');
  };

  return (
    <div className="page">
      <BackLink />

      <header className="sheet project-hero">
        <div className="sheet-head">
          <span className="mono-id">PRJ-{shortId(data.id)}</span>
          <span className="sheet-idx">LÁMINA DE PROYECTO</span>
        </div>

        <div className="project-hero-body">
          <div className="project-hero-main">
            <div className="hero-meta">
              <Stamp tone={data.status}>{PROJECT_STATUS_LABEL[data.status]}</Stamp>
              <span className="mono-meta">Alta {formatDate(data.created_at)}</span>
              <span className="mono-meta">Última edición {formatDate(data.updated_at)}</span>
            </div>
            <h1 className="display project-title">{data.name}</h1>
            {data.description ? (
              <p className="project-desc">{data.description}</p>
            ) : (
              <p className="project-desc muted">Este proyecto no tiene descripción.</p>
            )}
          </div>

          <div className="project-hero-actions">
            {canEditProject ? (
              <button type="button" className="btn btn-outline" onClick={() => setEditOpen(true)}>
                <Icon name="edit" size={15} /> Editar
              </button>
            ) : null}
            {canEditProject ? (
              <button
                type="button"
                className="btn btn-outline"
                onClick={handleToggleArchive}
                disabled={archiveBusy || actionCooldown.seconds > 0}
              >
                <Icon name={archived ? 'refresh' : 'workspace'} size={15} />
                {archiveBusy ? 'Guardando…' : archived ? 'Reactivar' : 'Archivar'}
              </button>
            ) : null}
            {canDeleteProject ? (
              <button
                type="button"
                className="btn btn-outline-danger"
                onClick={() => {
                  setDeleteError(null);
                  setDeleteOpen(true);
                }}
              >
                <Icon name="trash" size={15} /> Eliminar
              </button>
            ) : null}
          </div>
        </div>

        <dl className="title-block">
          <div>
            <dt>Alta</dt>
            <dd>{formatDate(data.created_at)}</dd>
          </div>
          <div>
            <dt>Última edición</dt>
            <dd>{formatDate(data.updated_at)}</dd>
          </div>
          <div>
            <dt>Creado por</dt>
            <dd>{creatorName}</dd>
          </div>
          <div>
            <dt>Id del proyecto</dt>
            <dd className="mono-id">{shortId(data.id)}</dd>
          </div>
        </dl>
      </header>

      {actionError ? (
        <div className="section-gap">
          <ProblemBanner error={actionError} cooldownSeconds={actionCooldown.seconds} onDismiss={() => setActionError(null)} />
        </div>
      ) : null}

      {archived ? (
        <div className="section-gap">
          <InfoBanner tone="warn" title="Proyecto archivado">
            Las tareas son de solo lectura. Reactiva el proyecto para crear, editar o eliminar tareas.
          </InfoBanner>
        </div>
      ) : null}

      <section className="tasks-section" aria-labelledby="tasks-heading">
        <div className="section-head">
          <div>
            <span className="kicker">Lista de trabajo</span>
            <h2 className="section-title" id="tasks-heading">
              Tareas <span className="count-pill">{taskTotal}</span>
            </h2>
          </div>
          {!archived && has('task:create') ? (
            <button type="button" className="btn btn-primary" onClick={() => setCreateOpen(true)}>
              <Icon name="plus" size={16} /> Nueva tarea
            </button>
          ) : null}
        </div>

        <div className="filters" role="search">
          <Field label="Buscar por título" htmlFor="task-q" className="grow">
            <div className="input-group">
              <input
                id="task-q"
                className="input"
                type="search"
                placeholder="Ej. wireframes, propuesta, revisión…"
                value={q}
                onChange={(e) => setQ(e.target.value)}
                maxLength={200}
              />
              <span className="input-addon input-addon-static">
                <Icon name="search" size={16} />
              </span>
            </div>
          </Field>
          <Field label="Estado" htmlFor="task-status">
            <select id="task-status" className="select" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
              <option value="">Todos</option>
              {TASK_STATUSES.map((s) => (
                <option key={s} value={s}>
                  {TASK_STATUS_LABEL[s]}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Prioridad" htmlFor="task-priority">
            <select id="task-priority" className="select" value={priorityFilter} onChange={(e) => setPriorityFilter(e.target.value)}>
              <option value="">Todas</option>
              {[4, 3, 2, 1].map((p) => (
                <option key={p} value={String(p)}>
                  {PRIORITY_LABEL[p]}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Asignada a" htmlFor="task-assignee">
            <select id="task-assignee" className="select" value={assigneeFilter} onChange={(e) => setAssigneeFilter(e.target.value)}>
              <option value="">Cualquiera</option>
              {members.map((m) => (
                <option key={m.user_id} value={m.user_id}>
                  {m.full_name}
                  {m.user_id === userId ? ' (tú)' : ''}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Vence antes de" htmlFor="task-due-before">
            <input
              id="task-due-before"
              className="input"
              type="date"
              value={dueBefore}
              onChange={(e) => setDueBefore(e.target.value)}
            />
          </Field>
          <Field label="Ordenar por" htmlFor="task-sort">
            <select id="task-sort" className="select" value={sort} onChange={(e) => setSort(e.target.value)}>
              {TASK_SORT_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </Field>
          {hasTaskFilters ? (
            <button type="button" className="btn btn-ghost filter-clear" onClick={clearTaskFilters}>
              Limpiar filtros
            </button>
          ) : null}
        </div>

        {membersRes.error ? (
          <p className="inline-note">
            No se pudo cargar el equipo para el filtro y la asignación. Las tareas siguen disponibles.
          </p>
        ) : null}

        {tasks.error ? (
          <div className="section-gap-sm">
            <ProblemBanner error={tasks.error} onDismiss={tasks.reload} />
          </div>
        ) : null}

        {tasks.loading && !tasks.data ? (
          <Loading label="Cargando tareas" />
        ) : taskItems.length === 0 && !tasks.loading ? (
          tasks.error ? null : hasTaskFilters ? (
            <EmptyState
              icon="search"
              title="Ninguna tarea coincide"
              action={
                <button type="button" className="btn btn-outline" onClick={clearTaskFilters}>
                  Limpiar filtros
                </button>
              }
            >
              Ajusta la búsqueda o los filtros para ver más tareas.
            </EmptyState>
          ) : (
            <EmptyState
              icon="tasks"
              title="Este proyecto aún no tiene tareas"
              action={
                !archived && has('task:create') ? (
                  <button type="button" className="btn btn-primary" onClick={() => setCreateOpen(true)}>
                    <Icon name="plus" size={16} /> Crear la primera tarea
                  </button>
                ) : undefined
              }
            >
              {archived
                ? 'El proyecto está archivado; reactívalo para añadir tareas.'
                : has('task:create')
                  ? 'Divide el trabajo en tareas concretas, asígnalas a alguien del equipo y ponles fecha.'
                  : 'Cuando alguien con permisos cree tareas, aparecerán en esta lista.'}
            </EmptyState>
          )
        ) : (
          <>
            <div className={`task-list${tasks.loading ? ' is-refreshing' : ''}`}>
              {taskItems.map((task) => {
                const assignee = task.assignee_id
                  ? task.assignee_id === userId
                    ? 'Tú'
                    : membersMap.get(task.assignee_id) ?? `Usuario ${shortId(task.assignee_id)}`
                  : 'Sin asignar';
                const overdue = isOverdue(task.due_date) && task.status !== 'done';
                return (
                  <div className="task-row" key={task.id}>
                    <button
                      type="button"
                      className="task-open"
                      onClick={() => setViewTask(task)}
                      aria-label={`Abrir tarea: ${task.title}`}
                    >
                      <span className="task-status">
                        <Stamp tone={task.status}>{TASK_STATUS_LABEL[task.status]}</Stamp>
                        <PriorityBars value={task.priority} />
                      </span>
                      <span className="task-main">
                        <span className={`task-title${task.status === 'done' ? ' done' : ''}`}>{task.title}</span>
                        {task.description ? <span className="task-desc">{task.description}</span> : null}
                        <span className="task-meta">
                          <span className="task-meta-item">
                            <Icon name="user" size={13} /> {assignee}
                          </span>
                          <span className={`task-meta-item${overdue ? ' overdue' : ''}`}>
                            <Icon name="clock" size={13} />{' '}
                            {task.due_date ? `${overdue ? 'Venció' : 'Vence'} ${formatDueDate(task.due_date)}` : 'Sin fecha'}
                          </span>
                        </span>
                      </span>
                      <span className="task-version" title="Versión de la tarea">
                        v{task.version}
                      </span>
                    </button>
                    <div className="task-actions">
                      {canDeleteTask(task) ? (
                        <button
                          type="button"
                          className="icon-btn icon-btn-danger"
                          title="Eliminar tarea"
                          aria-label={`Eliminar tarea: ${task.title}`}
                          onClick={() => {
                            setTaskDeleteError(null);
                            setDeletingTask(task);
                          }}
                        >
                          <Icon name="trash" size={16} />
                        </button>
                      ) : null}
                    </div>
                  </div>
                );
              })}
            </div>
            <Pagination total={taskTotal} limit={PAGE_SIZE} offset={offset} onChange={setOffset} />
          </>
        )}
      </section>

      {createOpen ? (
        <TaskModal
          projectId={projectId}
          initialTask={null}
          projectArchived={archived}
          allowEdit
          members={members}
          onClose={() => setCreateOpen(false)}
          onCreated={handleTaskCreated}
          onUpdated={handleTaskUpdated}
        />
      ) : null}

      {viewTask ? (
        <TaskModal
          projectId={projectId}
          initialTask={viewTask}
          projectArchived={archived}
          allowEdit={canEditTask(viewTask)}
          members={members}
          onClose={closeTaskModal}
          onCreated={handleTaskCreated}
          onUpdated={handleTaskUpdated}
        />
      ) : null}

      {editOpen ? (
        <EditProjectModal
          project={data}
          onClose={() => setEditOpen(false)}
          onSaved={(updated) => {
            project.setData(updated);
            setEditOpen(false);
            toast.push('Proyecto actualizado.');
          }}
        />
      ) : null}

      {deleteOpen ? (
        <ConfirmDialog
          title="Eliminar proyecto"
          kicker="Acción irreversible desde la app"
          confirmLabel="Sí, eliminar proyecto"
          busy={deleteBusy}
          error={deleteError}
          cooldownSeconds={deleteCooldown.seconds}
          onConfirm={confirmDeleteProject}
          onClose={() => setDeleteOpen(false)}
        >
          <p>
            Se eliminará <strong>«{data.name}»</strong> junto con sus tareas. Dejarán de ser accesibles para todo el equipo y
            el borrado quedará registrado en la auditoría.
          </p>
        </ConfirmDialog>
      ) : null}

      {deletingTask ? (
        <ConfirmDialog
          title="Eliminar tarea"
          kicker="Acción irreversible desde la app"
          confirmLabel="Sí, eliminar tarea"
          busy={taskDeleteBusy}
          error={taskDeleteError}
          cooldownSeconds={taskDeleteCooldown.seconds}
          onConfirm={confirmDeleteTask}
          onClose={() => setDeletingTask(null)}
        >
          <p>
            Se eliminará la tarea <strong>«{deletingTask.title}»</strong>. El borrado quedará registrado en la auditoría.
          </p>
        </ConfirmDialog>
      ) : null}
    </div>
  );
}

function BackLink() {
  return (
    <Link to="/projects" className="back-link">
      <Icon name="arrowLeft" size={15} /> Proyectos
    </Link>
  );
}

// ---------------------------------------------------------------------------
// Editar proyecto
// ---------------------------------------------------------------------------

function EditProjectModal({
  project,
  onClose,
  onSaved,
}: {
  project: Project;
  onClose: () => void;
  onSaved: (project: Project) => void;
}) {
  const cooldown = useCooldown();
  const [name, setName] = useState(project.name);
  const [description, setDescription] = useState(project.description ?? '');
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    const local: Record<string, string> = {};
    const cleanName = name.trim();
    if (!cleanName) local.name = 'El nombre no puede quedar vacío.';
    else if (cleanName.length > 150) local.name = 'Máximo 150 caracteres.';
    if (description.length > 10000) local.description = 'Máximo 10000 caracteres.';
    setFieldErrors(local);
    setError(null);
    if (Object.keys(local).length > 0) return;

    setBusy(true);
    try {
      const cleanDescription = description.trim();
      const updated = await api.patch<Project>(`/projects/${project.id}`, {
        name: cleanName,
        description: cleanDescription ? cleanDescription : null,
      });
      onSaved(updated);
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
      title="Editar proyecto"
      kicker={`PRJ-${shortId(project.id)}`}
      onClose={onClose}
      width={540}
      footer={
        <>
          <button type="button" className="btn btn-ghost" onClick={onClose} disabled={busy}>
            Cancelar
          </button>
          <button type="submit" form="edit-project-form" className="btn btn-primary" disabled={busy || cooldown.seconds > 0}>
            {busy ? 'Guardando…' : cooldown.seconds > 0 ? `Espera ${cooldown.seconds} s` : 'Guardar cambios'}
          </button>
        </>
      }
    >
      <form id="edit-project-form" className="form-stack" onSubmit={handleSubmit} noValidate>
        <Field label="Nombre" htmlFor="ep-name" error={fieldErrors.name} hint={`${name.trim().length}/150`}>
          <input
            id="ep-name"
            className="input"
            type="text"
            value={name}
            onChange={(e) => setName(e.target.value)}
            aria-invalid={Boolean(fieldErrors.name)}
            maxLength={150}
            autoFocus
          />
        </Field>
        <Field label="Descripción" htmlFor="ep-desc" error={fieldErrors.description}>
          <textarea
            id="ep-desc"
            className="textarea"
            rows={4}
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

// ---------------------------------------------------------------------------
// Crear / ver / editar tarea (con resolucion de VERSION_CONFLICT)
// ---------------------------------------------------------------------------

interface TaskConflict {
  currentVersion: number;
  changes: Record<string, unknown>;
  error: ApiError | null;
}

function TaskModal({
  projectId,
  initialTask,
  projectArchived,
  allowEdit,
  members,
  onClose,
  onCreated,
  onUpdated,
}: {
  projectId: string;
  initialTask: Task | null;
  projectArchived: boolean;
  allowEdit: boolean;
  members: Member[];
  onClose: () => void;
  onCreated: (task: Task) => void;
  onUpdated: (task: Task, opts?: { close?: boolean }) => void;
}) {
  const toast = useToast();
  const cooldown = useCooldown();
  const [base, setBase] = useState<Task | null>(initialTask);
  const [title, setTitle] = useState(initialTask?.title ?? '');
  const [description, setDescription] = useState(initialTask?.description ?? '');
  const [status, setStatus] = useState<TaskStatus>(initialTask?.status ?? 'todo');
  const [priority, setPriority] = useState<number>(initialTask?.priority ?? 2);
  const [assigneeId, setAssigneeId] = useState<string>(initialTask?.assignee_id ?? '');
  const [dueDate, setDueDate] = useState<string>(initialTask?.due_date ?? '');
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const [conflict, setConflict] = useState<TaskConflict | null>(null);
  const [conflictBusy, setConflictBusy] = useState(false);

  const isNew = base === null;
  const readOnly = !isNew && (!allowEdit || projectArchived);
  const working = busy || conflictBusy;

  const applyTask = (task: Task) => {
    setBase(task);
    setTitle(task.title);
    setDescription(task.description ?? '');
    setStatus(task.status);
    setPriority(task.priority);
    setAssigneeId(task.assignee_id ?? '');
    setDueDate(task.due_date ?? '');
  };

  const collectChanges = (): Record<string, unknown> => {
    if (!base) return {};
    const changes: Record<string, unknown> = {};
    const cleanTitle = title.trim();
    if (cleanTitle !== base.title) changes.title = cleanTitle;
    const cleanDesc = description.trim() === '' ? null : description.trim();
    if (cleanDesc !== base.description) changes.description = cleanDesc;
    if (status !== base.status) changes.status = status;
    if (priority !== base.priority) changes.priority = priority;
    const nextAssignee = assigneeId || null;
    if (nextAssignee !== base.assignee_id) changes.assignee_id = nextAssignee;
    const nextDue = dueDate || null;
    if (nextDue !== base.due_date) changes.due_date = nextDue;
    return changes;
  };

  const applyApiError = (apiErr: ApiError) => {
    if (apiErr.code === 'VALIDATION_ERROR') {
      const fe = apiErr.fieldErrors;
      const mapped: Record<string, string> = {};
      for (const field of ['title', 'description', 'status', 'priority', 'assignee_id', 'due_date', 'version']) {
        if (fe[field]) mapped[field] = fe[field];
      }
      if (Object.keys(mapped).length > 0) {
        setFieldErrors(mapped);
        return;
      }
    }
    if (apiErr.code === 'ASSIGNEE_NOT_ACTIVE') {
      setFieldErrors({ assignee_id: 'Esa persona ya no es un miembro activo del espacio. Elige a otra o deja la tarea sin asignar.' });
      return;
    }
    setError(apiErr);
  };

  const validate = (): boolean => {
    const local: Record<string, string> = {};
    const cleanTitle = title.trim();
    if (!cleanTitle) local.title = 'Escribe un título para la tarea.';
    else if (cleanTitle.length > 200) local.title = 'Máximo 200 caracteres.';
    if (description.length > 10000) local.description = 'Máximo 10000 caracteres.';
    if (dueDate && !/^\d{4}-\d{2}-\d{2}$/.test(dueDate)) local.due_date = 'Usa una fecha válida.';
    setFieldErrors(local);
    if (Object.keys(local).length > 0) return false;
    return true;
  };

  const handleSave = async (event: FormEvent) => {
    event.preventDefault();
    if (readOnly || working) return;
    setError(null);
    if (!validate()) return;

    const cleanTitle = title.trim();
    const cleanDesc = description.trim() === '' ? null : description.trim();
    setBusy(true);
    try {
      if (!base) {
        const created = await api.post<Task>(`/projects/${projectId}/tasks`, {
          title: cleanTitle,
          description: cleanDesc,
          status,
          priority,
          assignee_id: assigneeId || null,
          due_date: dueDate || null,
        });
        onCreated(created);
      } else {
        const changes = collectChanges();
        if (Object.keys(changes).length === 0) {
          onClose();
          return;
        }
        const updated = await api.patch<Task>(`/tasks/${base.id}`, { version: base.version, ...changes });
        toast.push('Tarea actualizada.');
        onUpdated(updated, { close: true });
      }
    } catch (err) {
      const apiErr = toApiError(err);
      if (base && apiErr.code === 'VERSION_CONFLICT') {
        const raw = apiErr.problem.meta?.current_version;
        const currentVersion = typeof raw === 'number' ? raw : base.version + 1;
        setConflict({ currentVersion, changes: collectChanges(), error: null });
      } else {
        applyApiError(apiErr);
      }
      if (apiErr.status === 429) cooldown.start(apiErr.retryAfter ?? 60);
    } finally {
      setBusy(false);
    }
  };

  /** Recargar: descarta lo editado y carga la version actual del servidor. */
  const handleReload = async () => {
    if (!base || !conflict) return;
    setConflictBusy(true);
    try {
      const latest = await api.get<Task>(`/tasks/${base.id}`);
      applyTask(latest);
      setConflict(null);
      setError(null);
      setFieldErrors({});
      onUpdated(latest);
      toast.push(`Tarea recargada: ahora está en la versión v${latest.version}.`);
    } catch (err) {
      const apiErr = toApiError(err);
      if (apiErr.code === 'NOT_FOUND') {
        onClose();
        return;
      }
      setConflict((prev) => (prev ? { ...prev, error: apiErr } : prev));
      if (apiErr.status === 429) cooldown.start(apiErr.retryAfter ?? 60);
    } finally {
      setConflictBusy(false);
    }
  };

  /** Reaplicar: reenvia los mismos cambios contra la version mas reciente. */
  const handleReapply = async () => {
    if (!base || !conflict) return;
    setConflictBusy(true);
    try {
      const updated = await api.patch<Task>(`/tasks/${base.id}`, {
        version: conflict.currentVersion,
        ...conflict.changes,
      });
      toast.push('Tus cambios se reaplicaron sobre la versión más reciente.');
      onUpdated(updated, { close: true });
    } catch (err) {
      const apiErr = toApiError(err);
      if (apiErr.code === 'VERSION_CONFLICT') {
        const raw = apiErr.problem.meta?.current_version;
        const currentVersion = typeof raw === 'number' ? raw : conflict.currentVersion + 1;
        setConflict({ ...conflict, currentVersion, error: null });
      } else if (apiErr.code === 'VALIDATION_ERROR' || apiErr.code === 'ASSIGNEE_NOT_ACTIVE') {
        setConflict(null);
        applyApiError(apiErr);
      } else {
        setConflict({ ...conflict, error: apiErr });
      }
      if (apiErr.status === 429) cooldown.start(apiErr.retryAfter ?? 60);
    } finally {
      setConflictBusy(false);
    }
  };

  const titleText = isNew ? 'Nueva tarea' : readOnly ? 'Detalle de la tarea' : 'Editar tarea';
  const kicker = isNew ? 'Alta de tarea' : `Tarea · ${base ? `v${base.version}` : ''}`;

  const assigneeOptions = [...members];
  if (base?.assignee_id && !assigneeOptions.some((m) => m.user_id === base.assignee_id)) {
    assigneeOptions.push({
      user_id: base.assignee_id,
      full_name: 'Asignado actual (ya no activo)',
      role: 'member',
      status: 'suspended',
      joined_at: '',
    });
  }

  let footer: ReactNode;
  if (readOnly) {
    footer = (
      <button type="button" className="btn btn-primary" onClick={onClose}>
        Cerrar
      </button>
    );
  } else if (conflict) {
    footer = (
      <>
        <button type="button" className="btn btn-ghost" onClick={onClose} disabled={working}>
          Descartar y cerrar
        </button>
        <button type="button" className="btn btn-outline" onClick={handleReload} disabled={working || cooldown.seconds > 0}>
          {conflictBusy ? '…' : 'Recargar tarea'}
        </button>
        <button type="button" className="btn btn-primary" onClick={handleReapply} disabled={working || cooldown.seconds > 0}>
          {working ? 'Guardando…' : cooldown.seconds > 0 ? `Espera ${cooldown.seconds} s` : 'Reaplicar mis cambios'}
        </button>
      </>
    );
  } else {
    footer = (
      <>
        <button type="button" className="btn btn-ghost" onClick={onClose} disabled={busy}>
          Cancelar
        </button>
        <button type="submit" form="task-form" className="btn btn-primary" disabled={busy || cooldown.seconds > 0}>
          {busy ? 'Guardando…' : cooldown.seconds > 0 ? `Espera ${cooldown.seconds} s` : isNew ? 'Crear tarea' : 'Guardar cambios'}
        </button>
      </>
    );
  }

  return (
    <Modal title={titleText} kicker={kicker} onClose={onClose} width={640} footer={footer}>
      {readOnly && !projectArchived ? (
        <div className="modal-stack">
          <InfoBanner tone="info" title="Solo lectura">
            Tu rol o tu relación con esta tarea no permiten editarla. Puedes cerrar esta ventana para volver a la lista.
          </InfoBanner>
        </div>
      ) : null}

      {readOnly && projectArchived ? (
        <div className="modal-stack">
          <InfoBanner tone="warn" title="Proyecto archivado">
            Reactiva el proyecto para poder editar esta tarea.
          </InfoBanner>
        </div>
      ) : null}

      {conflict ? (
        <div className="conflict" role="alert">
          <span className="conflict-icon">
            <Icon name="conflict" size={24} />
          </span>
          <div className="conflict-body">
            <strong>Alguien editó esta tarea</strong>
            <p>
              Otra persona guardó cambios antes que tú. La tarea va por la <strong>versión v{conflict.currentVersion}</strong>{' '}
              y tus cambios todavía no se guardaron. Puedes recargar la tarea (descarta lo tuyo y muestra lo último) o
              reaplicar tus cambios sobre la versión nueva.
            </p>
            <p className="conflict-changes">
              Cambios pendientes:{' '}
              {Object.keys(conflict.changes).map((key) => (
                <code key={key}>{key}</code>
              ))}
            </p>
          </div>
        </div>
      ) : null}

      <form id="task-form" className="form-stack" onSubmit={handleSave} noValidate>
        <fieldset className="fieldset-reset form-stack" disabled={readOnly || working || conflict !== null}>
          <Field label="Título" htmlFor="task-title" error={fieldErrors.title} hint={readOnly ? undefined : `${title.trim().length}/200`}>
            <input
              id="task-title"
              className="input"
              type="text"
              placeholder="Ej. Preparar propuesta de portada"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              aria-invalid={Boolean(fieldErrors.title)}
              maxLength={200}
              autoFocus={!readOnly && isNew}
            />
          </Field>

          <Field label="Descripción" htmlFor="task-desc" error={fieldErrors.description}>
            <textarea
              id="task-desc"
              className="textarea"
              rows={4}
              placeholder="Contexto, criterios de aceptación, enlaces…"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              aria-invalid={Boolean(fieldErrors.description)}
              maxLength={10000}
            />
          </Field>

          <div className="form-row form-row-3">
            <Field label="Estado" htmlFor="task-edit-status" error={fieldErrors.status}>
              <select
                id="task-edit-status"
                className="select"
                value={status}
                onChange={(e) => setStatus(e.target.value as TaskStatus)}
              >
                {TASK_STATUSES.map((s) => (
                  <option key={s} value={s}>
                    {TASK_STATUS_LABEL[s]}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Prioridad" htmlFor="task-edit-priority" error={fieldErrors.priority}>
              <select
                id="task-edit-priority"
                className="select"
                value={priority}
                onChange={(e) => setPriority(Number(e.target.value))}
              >
                {PRIORITIES.map((p) => (
                  <option key={p} value={p}>
                    {PRIORITY_LABEL[p]}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Fecha límite" htmlFor="task-edit-due" error={fieldErrors.due_date}>
              <input
                id="task-edit-due"
                className="input"
                type="date"
                value={dueDate}
                onChange={(e) => setDueDate(e.target.value)}
                aria-invalid={Boolean(fieldErrors.due_date)}
              />
            </Field>
          </div>

          <Field
            label="Asignada a"
            htmlFor="task-edit-assignee"
            error={fieldErrors.assignee_id}
            hint={
              members.length === 0
                ? 'No hay miembros activos disponibles para asignar; puedes guardarla sin asignar.'
                : undefined
            }
          >
            <select
              id="task-edit-assignee"
              className="select"
              value={assigneeId}
              onChange={(e) => setAssigneeId(e.target.value)}
            >
              <option value="">Sin asignar</option>
              {assigneeOptions.map((m) => (
                <option key={m.user_id} value={m.user_id}>
                  {m.full_name}
                </option>
              ))}
            </select>
          </Field>

          {dueDate && !readOnly ? (
            <div className="form-inline-actions">
              <button type="button" className="link-btn" onClick={() => setDueDate('')}>
                Quitar fecha límite
              </button>
              {assigneeId ? (
                <button type="button" className="link-btn" onClick={() => setAssigneeId('')}>
                  Quitar asignación
                </button>
              ) : null}
            </div>
          ) : null}
        </fieldset>

        <ProblemBanner error={error} cooldownSeconds={cooldown.seconds} onDismiss={() => setError(null)} />
        {conflict?.error ? <ProblemBanner error={conflict.error} cooldownSeconds={cooldown.seconds} /> : null}

        {!isNew && base ? (
          <p className="task-audit-foot">
            Creada el {formatDateTime(base.created_at)} · Última edición {formatDateTime(base.updated_at)} · versión{' '}
            <strong>v{base.version}</strong>
          </p>
        ) : null}
      </form>
    </Modal>
  );
}
