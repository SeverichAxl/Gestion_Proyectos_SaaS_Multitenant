// Contratos de la API (Dia 4 sec. 3 y 4). Todos los campos en snake_case, como los envia el backend.

export type Role = 'owner' | 'admin' | 'member' | 'viewer';
export type MemberStatus = 'active' | 'suspended' | 'removed';
export type ProjectStatus = 'active' | 'archived';
export type TaskStatus = 'todo' | 'in_progress' | 'blocked' | 'done';

export interface User {
  id: string;
  email: string;
  full_name: string;
}

export interface TenantBrief {
  id: string;
  name: string;
  slug: string;
}

export interface TenantOption extends TenantBrief {
  role: Role;
}

export interface Tenant extends TenantBrief {
  plan: string;
  status: string;
  created_at: string;
}

export interface AuthSuccess {
  status: 'authenticated';
  access_token: string;
  token_type: 'Bearer';
  expires_in: number;
  user: User;
  tenant: TenantBrief;
  role: Role;
}

export interface TenantSelection {
  status: 'tenant_selection_required';
  selection_token: string;
  expires_in: number;
  tenants: TenantOption[];
}

export type LoginResponse = AuthSuccess | TenantSelection;

export interface Me {
  user: User;
  tenant: TenantBrief;
  role: Role;
  permissions: string[];
}

export interface Member {
  user_id: string;
  full_name: string;
  email?: string;
  role: Role;
  status: MemberStatus;
  joined_at: string;
}

export interface Invitation {
  id: string;
  email: string;
  role: string;
  invited_by: string | null;
  expires_at: string;
  created_at: string;
  dev_accept_url?: string;
}

export interface InvitationPreview {
  tenant_name: string;
  email: string;
  role: string;
  expires_at: string;
  user_exists: boolean;
}

export interface Project {
  id: string;
  name: string;
  description: string | null;
  status: ProjectStatus;
  created_by: string;
  created_at: string;
  updated_at: string;
}

export interface Task {
  id: string;
  project_id: string;
  title: string;
  description: string | null;
  status: TaskStatus;
  priority: number;
  assignee_id: string | null;
  created_by: string;
  due_date: string | null;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface AuditChange {
  old?: unknown;
  new?: unknown;
}

export interface AuditEntry {
  id: number;
  actor_user_id: string | null;
  entity_type: string;
  entity_id: string;
  action: string;
  changes: Record<string, AuditChange | unknown> | null;
  ip_address: string | null;
  created_at: string;
}

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}
