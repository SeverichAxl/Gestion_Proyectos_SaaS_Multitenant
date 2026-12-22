import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../api/client';
import { Icon } from '../components/Icon';
import {
  EmptyState,
  Field,
  Loading,
  Pagination,
  PriorityBars,
  ProblemBanner,
  Stamp,
  useDocumentTitle,
  useResource,
} from '../components/ui';
import { TASK_STATUS_LABEL, formatDueDate, isOverdue, shortId } from '../lib/format';
import type { Page, Project, Task, TaskStatus } from '../api/types';

const PAGE_SIZE = 10;
const STATUSES: TaskStatus[] = ['todo', 'in_progress', 'blocked', 'done'];

export function MyTasksPage() {
  useDocumentTitle('Mis tareas');
  const [status, setStatus] = useState('');
  const [offset, setOffset] = useState(0);

  useEffect(() => {
    setOffset(0);
  }, [status]);

  const tasks = useResource<Page<Task>>(
    () =>
      api.get<Page<Task>>('/tasks', {
        query: { assignee: 'me', status: status || undefined, limit: PAGE_SIZE, offset },
      }),
    [status, offset],
  );

  const projects = useResource<Page<Project>>(
    () => api.get<Page<Project>>('/projects', { query: { limit: 100, offset: 0 } }),
    [],
  );

  const projectNames = useMemo(() => {
    const map = new Map<string, { name: string; status: string }>();
    for (const project of projects.data?.items ?? []) {
      map.set(project.id, { name: project.name, status: project.status });
    }
    return map;
  }, [projects.data]);

  const items = tasks.data?.items ?? [];
  const total = tasks.data?.total ?? 0;

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <span className="kicker">Tu trabajo</span>
          <h1 className="display">Mis tareas</h1>
          <p className="page-sub">
            Todas las tareas que tienes asignadas, repartidas entre los proyectos del espacio. Ábrelas para cambiar su
            estado, prioridad o fecha.
          </p>
        </div>
      </header>

      <div className="filters" role="search">
        <Field label="Estado" htmlFor="my-task-status">
          <select id="my-task-status" className="select" value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">Todas</option>
            {STATUSES.map((s) => (
              <option key={s} value={s}>
                {TASK_STATUS_LABEL[s]}
              </option>
            ))}
          </select>
        </Field>
        <span className="filters-note">Solo se muestran tareas de proyectos activos o archivados que no hayan sido eliminados.</span>
      </div>

      {tasks.error ? <ProblemBanner error={tasks.error} onDismiss={tasks.reload} /> : null}

      {tasks.loading && !tasks.data ? (
        <Loading label="Cargando tus tareas" />
      ) : items.length === 0 && !tasks.loading ? (
        tasks.error ? null : status ? (
          <EmptyState
            icon="search"
            title="No tienes tareas en ese estado"
            action={
              <button type="button" className="btn btn-outline" onClick={() => setStatus('')}>
                Ver todas mis tareas
              </button>
            }
          >
            Prueba con otro estado para ver el resto de tu trabajo asignado.
          </EmptyState>
        ) : (
          <EmptyState icon="tasks" title="No tienes tareas asignadas">
            Cuando alguien te asigne una tarea en cualquier proyecto del espacio, aparecerá aquí.
          </EmptyState>
        )
      ) : (
        <>
          <div className={`my-tasks${tasks.loading ? ' is-refreshing' : ''}`}>
            {items.map((task) => {
              const project = projectNames.get(task.project_id);
              const overdue = isOverdue(task.due_date) && task.status !== 'done';
              return (
                <Link
                  key={task.id}
                  to={`/projects/${task.project_id}?task=${task.id}`}
                  className="my-task-row"
                  aria-label={`Abrir tarea ${task.title} en ${project?.name ?? 'su proyecto'}`}
                >
                  <span className="my-task-status">
                    <Stamp tone={task.status}>{TASK_STATUS_LABEL[task.status]}</Stamp>
                    <PriorityBars value={task.priority} />
                  </span>
                  <span className="my-task-main">
                    <span className={`task-title${task.status === 'done' ? ' done' : ''}`}>{task.title}</span>
                    <span className="my-task-project">
                      <Icon name="projects" size={13} /> {project?.name ?? `Proyecto ${shortId(task.project_id)}`}
                      {project?.status === 'archived' ? <em> · archivado</em> : null}
                    </span>
                  </span>
                  <span className={`my-task-due${overdue ? ' overdue' : ''}`}>
                    <Icon name="clock" size={13} /> {task.due_date ? `${overdue ? 'Venció' : 'Vence'} ${formatDueDate(task.due_date)}` : 'Sin fecha'}
                  </span>
                  <span className="task-version" title="Versión de la tarea">
                    v{task.version}
                  </span>
                  <span className="my-task-go" aria-hidden="true">
                    <Icon name="arrowRight" size={16} />
                  </span>
                </Link>
              );
            })}
          </div>
          <Pagination total={total} limit={PAGE_SIZE} offset={offset} onChange={setOffset} />
        </>
      )}
    </div>
  );
}
