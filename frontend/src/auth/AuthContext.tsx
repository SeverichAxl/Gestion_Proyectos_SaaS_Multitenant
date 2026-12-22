import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import {
  ApiError,
  api,
  logoutRequest,
  refreshSession,
  setAccessToken,
  setSessionListeners,
} from '../api/client';
import { fallbackPermissions } from '../lib/format';
import type { AuthSuccess, Me, Role, TenantBrief, TenantOption, TenantSelection, User } from '../api/types';

export interface Session {
  user: User;
  tenant: TenantBrief;
  role: Role;
  permissions: string[];
}

export type AuthStatus = 'loading' | 'anon' | 'authed';

export interface RegisterInput {
  email: string;
  password: string;
  full_name: string;
  tenant_name: string;
}

export interface AcceptInvitationInput {
  token: string;
  password: string;
  full_name?: string;
}

interface AuthContextValue {
  status: AuthStatus;
  session: Session | null;
  /** Token de seleccion + espacios cuando el login devuelve tenant_selection_required. */
  pendingSelection: TenantSelection | null;
  /** Espacios recordados en memoria tras un login multiple (para "Cambiar espacio"). */
  tenantOptions: TenantOption[] | null;
  /** Aviso si no se pudo restaurar la sesion al arrancar (p. ej. backend caido). */
  bootNotice: string | null;
  login: (email: string, password: string) => Promise<'authed' | 'select'>;
  selectTenant: (tenantId: string) => Promise<void>;
  cancelSelection: () => void;
  switchTenant: (tenantId: string) => Promise<void>;
  register: (input: RegisterInput) => Promise<void>;
  acceptInvitation: (input: AcceptInvitationInput) => Promise<void>;
  logout: () => Promise<void>;
  changePassword: (currentPassword: string, newPassword: string) => Promise<void>;
  refreshMe: () => Promise<void>;
  has: (permission: string) => boolean;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthStatus>('loading');
  const [session, setSession] = useState<Session | null>(null);
  const [pendingSelection, setPendingSelection] = useState<TenantSelection | null>(null);
  const [tenantOptions, setTenantOptions] = useState<TenantOption[] | null>(null);
  const [bootNotice, setBootNotice] = useState<string | null>(null);
  const mountedRef = useRef(true);
  const pendingRef = useRef<TenantSelection | null>(null);
  pendingRef.current = pendingSelection;

  const clearSessionState = useCallback(() => {
    setAccessToken(null);
    setSession(null);
    setPendingSelection(null);
    setTenantOptions(null);
    setStatus('anon');
  }, []);

  // Listeners del cliente HTTP (refresh automatico y perdida de sesion).
  useEffect(() => {
    mountedRef.current = true;
    setSessionListeners({
      onRefreshed: (data: AuthSuccess) => {
        if (!mountedRef.current) return;
        setSession({
          user: data.user,
          tenant: data.tenant,
          role: data.role,
          permissions: fallbackPermissions(data.role),
        });
        setStatus('authed');
      },
      onLost: () => {
        if (!mountedRef.current) return;
        clearSessionState();
      },
    });
    return () => {
      mountedRef.current = false;
      setSessionListeners({ onRefreshed: null, onLost: null });
    };
  }, [clearSessionState]);

  /** Aplica un AuthSuccess: guarda el token en memoria y carga permisos desde /auth/me. */
  const applyAuthSuccess = useCallback(async (data: AuthSuccess) => {
    setAccessToken(data.access_token);
    let next: Session = {
      user: data.user,
      tenant: data.tenant,
      role: data.role,
      permissions: fallbackPermissions(data.role),
    };
    try {
      const me = await api.get<Me>('/auth/me');
      next = { user: me.user, tenant: me.tenant, role: me.role, permissions: me.permissions };
    } catch (err) {
      // Si /auth/me dice 401 la sesion ya se invalido (el listener onLost limpia el estado).
      if (err instanceof ApiError && err.status === 401) throw err;
      // Otro fallo (red): seguimos con los datos de AuthSuccess y permisos derivados del rol.
    }
    if (!mountedRef.current) return;
    setSession(next);
    setPendingSelection(null);
    setBootNotice(null);
    setStatus('authed');
  }, []);

  // Arranque: intentar restaurar la sesion con la cookie HttpOnly (una sola vez).
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const data = await refreshSession();
        if (cancelled) return;
        if (data) {
          await applyAuthSuccess(data);
        } else if (mountedRef.current) {
          setStatus('anon');
        }
      } catch (err) {
        if (cancelled || !mountedRef.current) return;
        clearSessionState();
        setBootNotice(
          err instanceof ApiError ? `No se pudo comprobar tu sesión: ${err.message}` : 'No se pudo comprobar tu sesión.',
        );
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [applyAuthSuccess, clearSessionState]);

  const login = useCallback(async (email: string, password: string): Promise<'authed' | 'select'> => {
    const data = await api.post<AuthSuccess | TenantSelection>(
      '/auth/login',
      { email, password },
      { auth: false },
    );
    if (data.status === 'tenant_selection_required') {
      setPendingSelection(data);
      setTenantOptions(data.tenants);
      return 'select';
    }
    setTenantOptions(null);
    await applyAuthSuccess(data);
    return 'authed';
  }, [applyAuthSuccess]);

  const selectTenant = useCallback(async (tenantId: string) => {
    const pending = pendingRef.current;
    if (!pending) throw new ApiError(401, { code: 'TOKEN_EXPIRED', detail: 'La selección de espacio expiró. Inicia sesión de nuevo.' });
    const data = await api.post<AuthSuccess>(
      '/auth/select-tenant',
      { tenant_id: tenantId },
      { auth: false, bearer: pending.selection_token },
    );
    await applyAuthSuccess(data);
  }, [applyAuthSuccess]);

  const cancelSelection = useCallback(() => {
    setPendingSelection(null);
    setTenantOptions(null);
  }, []);

  const switchTenant = useCallback(async (tenantId: string) => {
    const data = await api.post<AuthSuccess>('/auth/switch-tenant', { tenant_id: tenantId });
    await applyAuthSuccess(data);
  }, [applyAuthSuccess]);

  const register = useCallback(async (input: RegisterInput) => {
    const data = await api.post<AuthSuccess>('/auth/register', input, { auth: false });
    await applyAuthSuccess(data);
  }, [applyAuthSuccess]);

  const acceptInvitation = useCallback(async (input: AcceptInvitationInput) => {
    const body: Record<string, string> = { token: input.token, password: input.password };
    if (input.full_name !== undefined && input.full_name !== '') body.full_name = input.full_name;
    const data = await api.post<AuthSuccess>('/invitations/accept', body, { auth: false });
    await applyAuthSuccess(data);
  }, [applyAuthSuccess]);

  const logout = useCallback(async () => {
    await logoutRequest();
    clearSessionState();
    setBootNotice(null);
  }, [clearSessionState]);

  const changePassword = useCallback(async (currentPassword: string, newPassword: string) => {
    const data = await api.post<AuthSuccess>('/auth/change-password', {
      current_password: currentPassword,
      new_password: newPassword,
    });
    await applyAuthSuccess(data);
  }, [applyAuthSuccess]);

  const refreshMe = useCallback(async () => {
    const me = await api.get<Me>('/auth/me');
    if (!mountedRef.current) return;
    setSession({ user: me.user, tenant: me.tenant, role: me.role, permissions: me.permissions });
    setTenantOptions((prev) => {
      if (!prev) return prev;
      return prev.map((t) =>
        t.id === me.tenant.id ? { ...t, name: me.tenant.name, slug: me.tenant.slug, role: me.role } : t,
      );
    });
  }, []);

  const has = useCallback((permission: string) => {
    return session?.permissions.includes(permission) ?? false;
  }, [session]);

  const value = useMemo<AuthContextValue>(() => ({
    status,
    session,
    pendingSelection,
    tenantOptions,
    bootNotice,
    login,
    selectTenant,
    cancelSelection,
    switchTenant,
    register,
    acceptInvitation,
    logout,
    changePassword,
    refreshMe,
    has,
  }), [
    status, session, pendingSelection, tenantOptions, bootNotice,
    login, selectTenant, cancelSelection, switchTenant, register, acceptInvitation,
    logout, changePassword, refreshMe, has,
  ]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth debe usarse dentro de <AuthProvider>');
  return ctx;
}
