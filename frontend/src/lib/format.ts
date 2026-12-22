import type { MemberStatus, ProjectStatus, Role, TaskStatus } from '../api/types';

/** Espejo de PERMISSIONS del backend (app/core/authz.py). Solo se usa como respaldo cuando /auth/me no responde. */
const BASE = ['tenant:read', 'member:read', 'project:read', 'task:read'];
const ROLE_PERMISSIONS: Record<Role, string[]> = {
  owner: [
    ...BASE,
    'tenant:update', 'tenant:delete',
    'member:read_email', 'member:invite', 'member:update', 'member:remove',
    'invitation:read', 'invitation:revoke',
    'project:create', 'project:update', 'project:archive', 'project:delete',
    'task:create', 'task:update', 'task:delete',
    'audit:read',
  ],
  admin: [
    ...BASE,
    'tenant:update',
    'member:read_email', 'member:invite', 'member:update', 'member:remove',
    'invitation:read', 'invitation:revoke',
    'project:create', 'project:update', 'project:archive', 'project:delete',
    'task:create', 'task:update', 'task:delete',
    'audit:read',
  ],
  member: [
    ...BASE,
    'project:create', 'project:update', 'project:archive',
    'task:create', 'task:update', 'task:delete',
  ],
  viewer: [...BASE],
};

export function fallbackPermissions(role: Role): string[] {
  return ROLE_PERMISSIONS[role] ?? [];
}

export const ROLE_LABEL: Record<Role, string> = {
  owner: 'Owner',
  admin: 'Admin',
  member: 'Miembro',
  viewer: 'Lector',
};

export const ROLE_HELP: Record<Role, string> = {
  owner: 'Control total del espacio, incluido cerrarlo y gestionar a otros owners.',
  admin: 'Gestiona personas, invitaciones, proyectos y auditoría. No puede tocar a owners ni a otros admins.',
  member: 'Crea proyectos y tareas. Solo edita los proyectos que creó y las tareas que creó o tiene asignadas.',
  viewer: 'Solo lectura: consulta proyectos, tareas y personas, sin modificar nada.',
};

export const PROJECT_STATUS_LABEL: Record<ProjectStatus, string> = {
  active: 'Activo',
  archived: 'Archivado',
};

export const TASK_STATUS_LABEL: Record<TaskStatus, string> = {
  todo: 'Por hacer',
  in_progress: 'En curso',
  blocked: 'Bloqueada',
  done: 'Hecha',
};

export const MEMBER_STATUS_LABEL: Record<MemberStatus, string> = {
  active: 'Activo',
  suspended: 'Suspendido',
  removed: 'Retirado',
};

export const PRIORITY_LABEL: Record<number, string> = {
  1: 'Baja',
  2: 'Media',
  3: 'Alta',
  4: 'Urgente',
};

export const ENTITY_LABEL: Record<string, string> = {
  tenant: 'Espacio',
  member: 'Miembro',
  invitation: 'Invitación',
  project: 'Proyecto',
  task: 'Tarea',
  session: 'Sesión',
};

export const ACTION_LABEL: Record<string, string> = {
  create: 'Crear',
  update: 'Editar',
  delete: 'Eliminar',
  login: 'Acceso',
  role_change: 'Rol / estado',
  invite: 'Invitación',
};

const MONTHS = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sept', 'oct', 'nov', 'dic'];

/** Fecha ISO UTC -> "21 dic 2026". */
export function formatDate(iso: string | null | undefined): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return `${String(d.getDate()).padStart(2, '0')} ${MONTHS[d.getMonth()]} ${d.getFullYear()}`;
}

/** Fecha ISO UTC -> "21 dic 2026 · 14:03" (hora local del navegador). */
export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const hh = String(d.getHours()).padStart(2, '0');
  const mm = String(d.getMinutes()).padStart(2, '0');
  return `${formatDate(iso)} · ${hh}:${mm}`;
}

/** "YYYY-MM-DD" (fecha sin hora, sin desfase de zona) -> "31 dic 2026". */
export function formatDueDate(value: string | null | undefined): string {
  if (!value) return 'Sin fecha';
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (!match) return value;
  const [, y, m, d] = match;
  return `${d} ${MONTHS[Number(m) - 1]} ${y}`;
}

/** true si la fecha "YYYY-MM-DD" es anterior a hoy (hora local). */
export function isOverdue(value: string | null | undefined): boolean {
  if (!value) return false;
  const now = new Date();
  const today = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
  return value < today;
}

/** Hoy en formato "YYYY-MM-DD" local (para <input type="date">). */
export function todayISO(): string {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
}

/** Identificador corto y legible de un UUID: primeros 8 caracteres en mayusculas. */
export function shortId(id: string | null | undefined): string {
  if (!id) return '—';
  return id.replace(/-/g, '').slice(0, 8).toUpperCase();
}

export function initials(fullName: string): string {
  const parts = fullName.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return '?';
  const first = parts[0][0] ?? '';
  const last = parts.length > 1 ? parts[parts.length - 1][0] ?? '' : '';
  return (first + last).toUpperCase();
}

export function plural(count: number, one: string, many: string): string {
  return `${count} ${count === 1 ? one : many}`;
}

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const ISO_DATETIME_RE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/;

export function isUuidLike(value: string): boolean {
  return UUID_RE.test(value);
}

/** Representacion compacta de un valor de auditoria (nunca muestra objetos crudos gigantes). */
export function formatAuditValue(value: unknown): string {
  if (value === null || value === undefined) return '∅';
  if (typeof value === 'boolean') return value ? 'sí' : 'no';
  if (typeof value === 'number') return String(value);
  if (typeof value === 'string') {
    if (UUID_RE.test(value)) return `${value.slice(0, 8)}…`;
    if (ISO_DATETIME_RE.test(value)) return formatDateTime(value);
    if (value.length > 64) return `${value.slice(0, 61)}…`;
    return value;
  }
  try {
    const json = JSON.stringify(value);
    return json.length > 64 ? `${json.slice(0, 61)}…` : json;
  } catch {
    return String(value);
  }
}

/** "RolLiteral" -> etiqueta legible. */
export function roleLabel(role: string): string {
  return ROLE_LABEL[role as Role] ?? role;
}

/** Segundos -> "45 s" / "3 min 20 s" / "1 h 5 min" para cuentas atras largas (Retry-After). */
export function formatWait(totalSeconds: number): string {
  const s = Math.max(1, Math.ceil(totalSeconds));
  if (s < 60) return `${s} s`;
  const m = Math.floor(s / 60);
  const rest = s % 60;
  if (m < 60) return rest ? `${m} min ${rest} s` : `${m} min`;
  const h = Math.floor(m / 60);
  const rem = m % 60;
  return rem ? `${h} h ${rem} min` : `${h} h`;
}
