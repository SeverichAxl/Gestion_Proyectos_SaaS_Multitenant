import { useEffect, useState, type FormEvent } from 'react';
import { NavLink, Navigate, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { ApiError, toApiError } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { ROLE_LABEL, formatDate, initials } from '../lib/format';
import { Icon, LogoMark, type IconName } from './Icon';
import { Field, Loading, Modal, ProblemBanner, Stamp, useCooldown, useToast } from './ui';

interface NavItem {
  to: string;
  label: string;
  icon: IconName;
  perm: string;
  group: string;
}

const NAV_ITEMS: NavItem[] = [
  { to: '/projects', label: 'Proyectos', icon: 'projects', perm: 'project:read', group: 'Planos' },
  { to: '/tasks', label: 'Mis tareas', icon: 'tasks', perm: 'task:read', group: 'Planos' },
  { to: '/members', label: 'Equipo', icon: 'members', perm: 'member:read', group: 'Equipo' },
  { to: '/invitations', label: 'Invitaciones', icon: 'invitations', perm: 'invitation:read', group: 'Equipo' },
  { to: '/audit', label: 'Auditoría', icon: 'audit', perm: 'audit:read', group: 'Administración' },
  { to: '/workspace', label: 'Espacio', icon: 'workspace', perm: 'tenant:read', group: 'Administración' },
];

const NAV_GROUPS = ['Planos', 'Equipo', 'Administración'];

export function BootScreen() {
  return (
    <div className="boot grid-bg">
      <div className="boot-card">
        <LogoMark size={46} />
        <span className="boot-name">Plano</span>
        <Loading label="Abriendo plano" />
      </div>
    </div>
  );
}

/** Guard de rutas privadas: exige sesion autenticada y monta el shell con <Outlet/>. */
export function RequireAuth() {
  const { status } = useAuth();
  const location = useLocation();
  if (status === 'loading') return <BootScreen />;
  if (status === 'anon') {
    return <Navigate to="/login" replace state={{ from: `${location.pathname}${location.search}` }} />;
  }
  return <AppShell />;
}

function AppShell() {
  const { session, has, logout, tenantOptions } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [passwordOpen, setPasswordOpen] = useState(false);
  const [switchOpen, setSwitchOpen] = useState(false);

  useEffect(() => {
    setDrawerOpen(false);
  }, [location.pathname]);

  if (!session) return null;

  const items = NAV_ITEMS.filter((item) => has(item.perm));
  const active = items.find((item) => location.pathname === item.to || location.pathname.startsWith(`${item.to}/`));
  const canSwitch = (tenantOptions?.length ?? 0) > 1;

  const handleLogout = async () => {
    await logout();
    navigate('/login', { replace: true });
  };

  return (
    <div className="shell">
      <header className="mobile-bar">
        <button type="button" className="icon-btn icon-btn-dark" onClick={() => setDrawerOpen(true)} aria-label="Abrir menú">
          <Icon name="menu" size={22} />
        </button>
        <div className="mobile-brand">
          <LogoMark size={26} />
          <span>Plano</span>
        </div>
        <span className="mobile-ws">/{session.tenant.slug}</span>
      </header>

      {drawerOpen ? <div className="drawer-scrim" onClick={() => setDrawerOpen(false)} aria-hidden="true" /> : null}

      <aside className={`sidebar${drawerOpen ? ' open' : ''}`} aria-label="Barra lateral">
        <div className="side-brand">
          <LogoMark size={36} />
          <div className="side-brand-text">
            <span className="brand-name">Plano</span>
            <span className="brand-sub">gestión de proyectos</span>
          </div>
          <button
            type="button"
            className="icon-btn icon-btn-dark side-close"
            onClick={() => setDrawerOpen(false)}
            aria-label="Cerrar menú"
          >
            <Icon name="close" size={20} />
          </button>
        </div>

        <div className="ws-card">
          <span className="ws-label">Espacio de trabajo</span>
          <span className="ws-name">{session.tenant.name}</span>
          <div className="ws-meta">
            <code>/{session.tenant.slug}</code>
            <Stamp tone={session.role}>{ROLE_LABEL[session.role]}</Stamp>
          </div>
          {canSwitch ? (
            <button type="button" className="ws-switch" onClick={() => setSwitchOpen(true)}>
              <Icon name="refresh" size={14} /> Cambiar de espacio
            </button>
          ) : null}
        </div>

        <nav className="side-nav" aria-label="Navegación principal">
          {NAV_GROUPS.map((group) => {
            const groupItems = items.filter((item) => item.group === group);
            if (groupItems.length === 0) return null;
            return (
              <div className="nav-group" key={group}>
                <span className="nav-group-label">{group}</span>
                <ul>
                  {groupItems.map((item) => (
                    <li key={item.to}>
                      <NavLink
                        to={item.to}
                        className={({ isActive }) => `nav-item${isActive ? ' active' : ''}`}
                      >
                        <Icon name={item.icon} size={18} />
                        <span>{item.label}</span>
                      </NavLink>
                    </li>
                  ))}
                </ul>
              </div>
            );
          })}
        </nav>

        <div className="side-account">
          <div className="account-chip">
            <span className="avatar avatar-md">{initials(session.user.full_name)}</span>
            <div className="account-text">
              <strong title={session.user.full_name}>{session.user.full_name}</strong>
              <span title={session.user.email}>{session.user.email}</span>
            </div>
          </div>
          <div className="account-actions">
            <button type="button" className="side-link" onClick={() => setPasswordOpen(true)}>
              <Icon name="lock" size={14} /> Contraseña
            </button>
            <button type="button" className="side-link" onClick={handleLogout}>
              <Icon name="logout" size={14} /> Salir
            </button>
          </div>
        </div>

        <div className="side-foot">
          <span>PLANO · MVP</span>
          <span>LÁMINA 00 / 06</span>
        </div>
      </aside>

      <div className="main">
        <div className="topline">
          <span className="crumbs">
            Plano <i>/</i> {session.tenant.slug} <i>/</i> <strong>{active?.label ?? 'Espacio'}</strong>
          </span>
          <span className="topline-date">{formatDate(new Date().toISOString())}</span>
        </div>
        <Outlet />
      </div>

      {passwordOpen ? <ChangePasswordModal onClose={() => setPasswordOpen(false)} /> : null}
      {switchOpen ? <SwitchTenantModal onClose={() => setSwitchOpen(false)} /> : null}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Cambiar contraseña
// ---------------------------------------------------------------------------

function ChangePasswordModal({ onClose }: { onClose: () => void }) {
  const { changePassword } = useAuth();
  const toast = useToast();
  const cooldown = useCooldown();
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [confirm, setConfirm] = useState('');
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const local: Record<string, string> = {};
    if (!current) local.current_password = 'Escribe tu contraseña actual.';
    if (next.length < 12 || next.length > 128) local.new_password = 'La contraseña debe tener entre 12 y 128 caracteres.';
    if (confirm !== next) local.confirm = 'Las contraseñas no coinciden.';
    setFieldErrors(local);
    setError(null);
    if (Object.keys(local).length > 0) return;

    setBusy(true);
    try {
      await changePassword(current, next);
      toast.push('Contraseña actualizada. Se cerraron tus otras sesiones.');
      onClose();
    } catch (err) {
      const apiErr = toApiError(err);
      if (apiErr.status === 401 && apiErr.code === 'INVALID_CREDENTIALS') {
        setFieldErrors({ current_password: apiErr.message });
      } else if (apiErr.status === 422 && apiErr.code === 'WEAK_PASSWORD') {
        setFieldErrors({ new_password: apiErr.message });
      } else if (apiErr.status === 422 && apiErr.code === 'VALIDATION_ERROR') {
        const fe = apiErr.fieldErrors;
        const mapped: Record<string, string> = {};
        if (fe.current_password) mapped.current_password = fe.current_password;
        if (fe.new_password) mapped.new_password = fe.new_password;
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
      title="Cambiar contraseña"
      kicker="Cuenta"
      onClose={onClose}
      width={480}
      footer={
        <>
          <button type="button" className="btn btn-ghost" onClick={onClose} disabled={busy}>
            Cancelar
          </button>
          <button type="submit" form="change-password-form" className="btn btn-primary" disabled={busy || cooldown.seconds > 0}>
            {busy ? 'Guardando…' : cooldown.seconds > 0 ? `Espera ${cooldown.seconds} s` : 'Actualizar contraseña'}
          </button>
        </>
      }
    >
      <form id="change-password-form" className="form-stack" onSubmit={submit} noValidate>
        <p className="form-note">Al cambiarla se cerrarán todas tus demás sesiones. Esta sesión continúa activa.</p>
        <Field label="Contraseña actual" htmlFor="cp-current" error={fieldErrors.current_password}>
          <input
            id="cp-current"
            className="input"
            type="password"
            autoComplete="current-password"
            value={current}
            onChange={(e) => setCurrent(e.target.value)}
            aria-invalid={Boolean(fieldErrors.current_password)}
            autoFocus
          />
        </Field>
        <Field
          label="Nueva contraseña"
          htmlFor="cp-next"
          error={fieldErrors.new_password}
          hint="Entre 12 y 128 caracteres. Sin reglas de mayúsculas ni símbolos; evita contraseñas comunes."
        >
          <input
            id="cp-next"
            className="input"
            type="password"
            autoComplete="new-password"
            value={next}
            onChange={(e) => setNext(e.target.value)}
            aria-invalid={Boolean(fieldErrors.new_password)}
          />
        </Field>
        <Field label="Repite la nueva contraseña" htmlFor="cp-confirm" error={fieldErrors.confirm}>
          <input
            id="cp-confirm"
            className="input"
            type="password"
            autoComplete="new-password"
            value={confirm}
            onChange={(e) => setConfirm(e.target.value)}
            aria-invalid={Boolean(fieldErrors.confirm)}
          />
        </Field>
        <ProblemBanner error={error} cooldownSeconds={cooldown.seconds} />
      </form>
    </Modal>
  );
}

// ---------------------------------------------------------------------------
// Cambiar de espacio (solo si el login devolvio varios espacios en esta sesion)
// ---------------------------------------------------------------------------

function SwitchTenantModal({ onClose }: { onClose: () => void }) {
  const { session, tenantOptions, switchTenant } = useAuth();
  const toast = useToast();
  const navigate = useNavigate();
  const cooldown = useCooldown();
  const options = tenantOptions ?? [];
  const [selected, setSelected] = useState<string>(session?.tenant.id ?? '');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!selected || selected === session?.tenant.id) {
      onClose();
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await switchTenant(selected);
      const target = options.find((option) => option.id === selected);
      toast.push(`Ahora estás en ${target?.name ?? 'el nuevo espacio'}.`);
      onClose();
      navigate('/projects');
    } catch (err) {
      const apiErr = toApiError(err);
      setError(apiErr);
      if (apiErr.status === 429) cooldown.start(apiErr.retryAfter ?? 60);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      title="Cambiar de espacio"
      kicker="Espacios disponibles"
      onClose={onClose}
      width={500}
      footer={
        <>
          <button type="button" className="btn btn-ghost" onClick={onClose} disabled={busy}>
            Cancelar
          </button>
          <button type="submit" form="switch-tenant-form" className="btn btn-primary" disabled={busy || cooldown.seconds > 0}>
            {busy ? 'Cambiando…' : cooldown.seconds > 0 ? `Espera ${cooldown.seconds} s` : 'Entrar al espacio'}
          </button>
        </>
      }
    >
      <form id="switch-tenant-form" className="form-stack" onSubmit={submit}>
        <p className="form-note">
          La lista de espacios viene del último inicio de sesión. Si recargas la página, vuelve a iniciar sesión para cambiarla.
        </p>
        <div className="choice-list" role="radiogroup" aria-label="Espacios disponibles">
          {options.map((option) => {
            const isCurrent = option.id === session?.tenant.id;
            return (
              <label key={option.id} className={`choice${selected === option.id ? ' selected' : ''}${isCurrent ? ' current' : ''}`}>
                <input
                  type="radio"
                  name="tenant"
                  value={option.id}
                  checked={selected === option.id}
                  onChange={() => setSelected(option.id)}
                />
                <span className="choice-main">
                  <strong>{option.name}</strong>
                  <code>/{option.slug}</code>
                </span>
                <Stamp tone={option.role}>{ROLE_LABEL[option.role]}</Stamp>
                {isCurrent ? <span className="choice-flag">Actual</span> : null}
              </label>
            );
          })}
        </div>
        <ProblemBanner error={error} cooldownSeconds={cooldown.seconds} />
      </form>
    </Modal>
  );
}
