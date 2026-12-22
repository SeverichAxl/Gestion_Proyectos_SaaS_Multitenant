import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { api } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { Icon } from '../components/Icon';
import {
  EmptyState,
  Field,
  Loading,
  Pagination,
  ProblemBanner,
  Stamp,
  useDocumentTitle,
  useResource,
} from '../components/ui';
import {
  ACTION_LABEL,
  ENTITY_LABEL,
  formatAuditValue,
  formatDateTime,
  isUuidLike,
  shortId,
} from '../lib/format';
import type { AuditEntry, Page } from '../api/types';

const PAGE_SIZE = 25;

const ENTITY_OPTIONS = ['tenant', 'member', 'invitation', 'project', 'task', 'session'];
const ACTION_OPTIONS = ['create', 'update', 'delete', 'login', 'role_change', 'invite'];

const ACTION_TONE: Record<string, string> = {
  create: 'active',
  update: 'info',
  delete: 'danger',
  login: 'neutral',
  role_change: 'warn',
  invite: 'info',
};

/** datetime-local ("2026-12-21T10:30") -> ISO UTC; vacio o invalido -> undefined. */
function localInputToIso(value: string): string | undefined {
  if (!value) return undefined;
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return undefined;
  return d.toISOString();
}

interface ChangeRow {
  field: string;
  before?: unknown;
  after?: unknown;
  hasOld: boolean;
  hasNew: boolean;
}

function readChanges(changes: AuditEntry['changes']): ChangeRow[] {
  if (!changes) return [];
  const rows: ChangeRow[] = [];
  for (const [field, raw] of Object.entries(changes)) {
    if (raw !== null && typeof raw === 'object' && !Array.isArray(raw) && ('old' in raw || 'new' in raw)) {
      const pair = raw as { old?: unknown; new?: unknown };
      rows.push({ field, before: pair.old, after: pair.new, hasOld: 'old' in pair, hasNew: 'new' in pair });
    } else {
      rows.push({ field, after: raw, hasOld: false, hasNew: true });
    }
  }
  return rows;
}

export function AuditPage() {
  useDocumentTitle('Auditoría');
  const { session, has } = useAuth();

  // Borradores de filtros (se aplican al pulsar "Aplicar" o Enter).
  const [entityType, setEntityType] = useState('');
  const [action, setAction] = useState('');
  const [entityId, setEntityId] = useState('');
  const [fromLocal, setFromLocal] = useState('');
  const [toLocal, setToLocal] = useState('');
  const [localError, setLocalError] = useState<string | null>(null);

  // Filtros aplicados.
  const [applied, setApplied] = useState({
    entity_type: '',
    action: '',
    entity_id: '',
    from: '',
    to: '',
  });
  const [offset, setOffset] = useState(0);

  useEffect(() => {
    setOffset(0);
  }, [applied]);

  const canRead = has('audit:read');

  const audit = useResource<Page<AuditEntry>>(
    () =>
      canRead
        ? api.get<Page<AuditEntry>>('/audit-log', {
            query: {
              entity_type: applied.entity_type || undefined,
              action: applied.action || undefined,
              entity_id: applied.entity_id || undefined,
              from: applied.from || undefined,
              to: applied.to || undefined,
              limit: PAGE_SIZE,
              offset,
            },
          })
        : Promise.resolve({ items: [], total: 0, limit: PAGE_SIZE, offset: 0 }),
    [canRead, applied, offset],
  );

  const items = audit.data?.items ?? [];
  const total = audit.data?.total ?? 0;
  const hasFilters = Boolean(applied.entity_type || applied.action || applied.entity_id || applied.from || applied.to);

  const applyFilters = (event?: FormEvent) => {
    event?.preventDefault();
    const cleanId = entityId.trim();
    if (cleanId && !isUuidLike(cleanId)) {
      setLocalError('El id de entidad debe ser un UUID completo (p. ej. 3f2a9c1e-…).');
      return;
    }
    const fromIso = localInputToIso(fromLocal) ?? '';
    const toIso = localInputToIso(toLocal) ?? '';
    if (fromLocal && !fromIso) {
      setLocalError('La fecha «desde» no es válida.');
      return;
    }
    if (toLocal && !toIso) {
      setLocalError('La fecha «hasta» no es válida.');
      return;
    }
    if (fromIso && toIso && fromIso > toIso) {
      setLocalError('La fecha «desde» debe ser anterior o igual a «hasta».');
      return;
    }
    setLocalError(null);
    setApplied({
      entity_type: entityType,
      action,
      entity_id: cleanId,
      from: fromIso,
      to: toIso,
    });
  };

  const clearFilters = () => {
    setEntityType('');
    setAction('');
    setEntityId('');
    setFromLocal('');
    setToLocal('');
    setLocalError(null);
    setApplied({ entity_type: '', action: '', entity_id: '', from: '', to: '' });
  };

  const actorName = useMemo(() => {
    const id = session?.user.id;
    return (actorId: string | null): string => {
      if (!actorId) return 'Sistema';
      if (actorId === id) return 'Tú';
      return `Usuario ${shortId(actorId)}`;
    };
  }, [session]);

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <span className="kicker">Administración</span>
          <h1 className="display">Auditoría</h1>
          <p className="page-sub">
            Registro inmutable de lo que ocurre en <strong>{session?.tenant.name}</strong>: accesos, cambios de rol,
            invitaciones, proyectos, tareas y ajustes del espacio. Solo los roles con permiso pueden consultarlo.
          </p>
        </div>
      </header>

      {!canRead ? (
        <EmptyState icon="audit" title="No tienes permiso para ver la auditoría">
          Solo owners y admins del espacio pueden consultar el registro de actividad.
        </EmptyState>
      ) : (
        <>
          <form className="filters filters-audit" onSubmit={applyFilters} role="search">
            <Field label="Entidad" htmlFor="aud-entity">
              <select id="aud-entity" className="select" value={entityType} onChange={(e) => setEntityType(e.target.value)}>
                <option value="">Todas</option>
                {ENTITY_OPTIONS.map((value) => (
                  <option key={value} value={value}>
                    {ENTITY_LABEL[value] ?? value}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Acción" htmlFor="aud-action">
              <select id="aud-action" className="select" value={action} onChange={(e) => setAction(e.target.value)}>
                <option value="">Todas</option>
                {ACTION_OPTIONS.map((value) => (
                  <option key={value} value={value}>
                    {ACTION_LABEL[value] ?? value}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Desde" htmlFor="aud-from">
              <input
                id="aud-from"
                className="input"
                type="datetime-local"
                value={fromLocal}
                onChange={(e) => setFromLocal(e.target.value)}
              />
            </Field>
            <Field label="Hasta" htmlFor="aud-to">
              <input
                id="aud-to"
                className="input"
                type="datetime-local"
                value={toLocal}
                onChange={(e) => setToLocal(e.target.value)}
              />
            </Field>
            <Field
              label="Id de entidad"
              htmlFor="aud-entity-id"
              className="grow"
              error={localError ?? undefined}
              hint="UUID exacto de un proyecto, tarea, invitación o persona."
            >
              <input
                id="aud-entity-id"
                className="input mono-input"
                type="text"
                placeholder="3f2a9c1e-…"
                value={entityId}
                onChange={(e) => setEntityId(e.target.value)}
                spellCheck={false}
                autoComplete="off"
              />
            </Field>
            <div className="filters-actions">
              <button type="submit" className="btn btn-primary">
                <Icon name="search" size={15} /> Aplicar filtros
              </button>
              {hasFilters || entityId || fromLocal || toLocal || entityType || action ? (
                <button type="button" className="btn btn-ghost" onClick={clearFilters}>
                  Limpiar
                </button>
              ) : null}
            </div>
          </form>

          {audit.error ? (
            <div className="section-gap-sm">
              <ProblemBanner error={audit.error} onDismiss={audit.reload} />
            </div>
          ) : null}

          {audit.loading && !audit.data ? (
            <Loading label="Cargando auditoría" />
          ) : items.length === 0 && !audit.loading ? (
            audit.error ? null : hasFilters ? (
              <EmptyState
                icon="search"
                title="Sin eventos para esos filtros"
                action={
                  <button type="button" className="btn btn-outline" onClick={clearFilters}>
                    Limpiar filtros
                  </button>
                }
              >
                Prueba a ampliar el rango de fechas o a quitar el id de entidad.
              </EmptyState>
            ) : (
              <EmptyState icon="audit" title="Todavía no hay actividad registrada">
                En cuanto el equipo inicie sesión o cree proyectos, las entradas aparecerán aquí.
              </EmptyState>
            )
          ) : (
            <>
              <ol className={`audit-list${audit.loading ? ' is-refreshing' : ''}`}>
                {items.map((entry) => {
                  const changes = readChanges(entry.changes);
                  return (
                    <li key={entry.id} className="audit-item">
                      <div className="audit-rail" aria-hidden="true">
                        <span className={`audit-dot audit-dot-${ACTION_TONE[entry.action] ?? 'neutral'}`} />
                      </div>
                      <div className="audit-body">
                        <div className="audit-head">
                          <div className="audit-tags">
                            <span className="audit-entity">
                              <Icon name="audit" size={14} /> {ENTITY_LABEL[entry.entity_type] ?? entry.entity_type}
                            </span>
                            <Stamp tone={ACTION_TONE[entry.action] ?? 'neutral'}>
                              {ACTION_LABEL[entry.action] ?? entry.action}
                            </Stamp>
                            <code className="mono-id" title={entry.entity_id}>
                              {shortId(entry.entity_id)}
                            </code>
                          </div>
                          <time className="audit-time" dateTime={entry.created_at}>
                            {formatDateTime(entry.created_at)}
                          </time>
                        </div>

                        <div className="audit-meta">
                          <span>
                            <Icon name="user" size={13} /> {actorName(entry.actor_user_id)}
                          </span>
                          {entry.actor_user_id ? (
                            <code title={entry.actor_user_id}>{shortId(entry.actor_user_id)}</code>
                          ) : null}
                          {entry.ip_address ? (
                            <span className="audit-ip">
                              <Icon name="shield" size={13} /> {entry.ip_address}
                            </span>
                          ) : null}
                          <span className="audit-seq">#{entry.id}</span>
                        </div>

                        {changes.length > 0 ? (
                          <div className="audit-changes" aria-label="Campos modificados">
                            {changes.map((change) => (
                              <div className="change-chip" key={change.field}>
                                <span className="change-field">{change.field}</span>
                                {change.hasOld ? (
                                  <>
                                    <span className="change-old" title={String(formatAuditValue(change.before))}>
                                      {formatAuditValue(change.before)}
                                    </span>
                                    <span className="change-arrow" aria-hidden="true">
                                      →
                                    </span>
                                  </>
                                ) : null}
                                {change.hasNew ? (
                                  <span className="change-new" title={String(formatAuditValue(change.after))}>
                                    {formatAuditValue(change.after)}
                                  </span>
                                ) : null}
                              </div>
                            ))}
                          </div>
                        ) : (
                          <p className="audit-nochanges">Sin detalle de campos.</p>
                        )}
                      </div>
                    </li>
                  );
                })}
              </ol>
              <Pagination total={total} limit={PAGE_SIZE} offset={offset} onChange={setOffset} />
            </>
          )}
        </>
      )}
    </div>
  );
}
