import { useState, type FormEvent } from 'react';
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom';
import { ApiError, toApiError } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { AuthLayout } from '../components/AuthLayout';
import { BootScreen } from '../components/AppShell';
import { Icon } from '../components/Icon';
import { Field, InfoBanner, ProblemBanner, Stamp, useCooldown, useDocumentTitle } from '../components/ui';
import { ROLE_LABEL } from '../lib/format';

export function LoginPage() {
  useDocumentTitle('Iniciar sesión');
  const { status, login, pendingSelection, selectTenant, cancelSelection, bootNotice } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const fromState = (location.state as { from?: string } | null)?.from;
  const target =
    fromState && fromState.startsWith('/') && !fromState.startsWith('/login') && !fromState.startsWith('/invitations/accept')
      ? fromState
      : '/projects';

  const cooldown = useCooldown();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  // Seleccion de espacio (login multiple)
  const [selectedId, setSelectedId] = useState<string>('');
  const [selectingId, setSelectingId] = useState<string | null>(null);
  const [selectError, setSelectError] = useState<ApiError | null>(null);

  if (status === 'loading' && !pendingSelection) return <BootScreen />;
  if (status === 'authed' && !pendingSelection) return <Navigate to={target} replace />;

  const handleLogin = async (event: FormEvent) => {
    event.preventDefault();
    const local: Record<string, string> = {};
    if (!email.trim()) local.email = 'Escribe tu correo.';
    else if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) local.email = 'El correo no tiene un formato válido.';
    if (!password) local.password = 'Escribe tu contraseña.';
    setFieldErrors(local);
    setError(null);
    if (Object.keys(local).length > 0) return;

    setBusy(true);
    try {
      const result = await login(email.trim(), password);
      if (result === 'select') {
        setPassword('');
        setSelectedId('');
        setSelectError(null);
      } else {
        navigate(target, { replace: true });
      }
    } catch (err) {
      const apiErr = toApiError(err);
      if (apiErr.code === 'VALIDATION_ERROR') {
        const fe = apiErr.fieldErrors;
        const mapped: Record<string, string> = {};
        if (fe.email) mapped.email = fe.email;
        if (fe.password) mapped.password = fe.password;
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

  const handleSelect = async (tenantId: string) => {
    setSelectedId(tenantId);
    setSelectingId(tenantId);
    setSelectError(null);
    try {
      await selectTenant(tenantId);
      // Al quedar autenticado, el guard de esta pantalla redirige a `target`.
    } catch (err) {
      const apiErr = toApiError(err);
      setSelectError(apiErr);
      if (apiErr.status === 429) cooldown.start(apiErr.retryAfter ?? 60);
    } finally {
      setSelectingId(null);
    }
  };

  const backToLogin = () => {
    cancelSelection();
    setEmail('');
    setPassword('');
    setError(null);
    setFieldErrors({});
    setSelectError(null);
    cooldown.clear();
  };

  if (pendingSelection) {
    const expired = selectError?.code === 'TOKEN_EXPIRED' || selectError?.code === 'UNAUTHENTICATED';
    return (
      <AuthLayout sheet="LÁMINA A-02 · SELECCIÓN DE ESPACIO">
        <span className="kicker">Paso 2 de 2</span>
        <h1 className="auth-title">¿En qué espacio trabajas hoy?</h1>
        <p className="auth-sub">
          Tu cuenta pertenece a {pendingSelection.tenants.length} espacios de trabajo. Elige uno para entrar; podrás cambiar
          de espacio más tarde sin cerrar sesión.
        </p>

        {selectError ? (
          <div className="form-stack">
            <ProblemBanner error={selectError} cooldownSeconds={cooldown.seconds} />
          </div>
        ) : null}

        <div className="choice-list choice-list-roomy" role="list">
          {pendingSelection.tenants.map((tenant) => (
            <button
              key={tenant.id}
              type="button"
              className={`choice choice-button${selectedId === tenant.id ? ' selected' : ''}`}
              onClick={() => handleSelect(tenant.id)}
              disabled={selectingId !== null || cooldown.seconds > 0 || expired}
            >
              <span className="choice-main">
                <strong>{tenant.name}</strong>
                <code>/{tenant.slug}</code>
              </span>
              <Stamp tone={tenant.role}>{ROLE_LABEL[tenant.role]}</Stamp>
              <span className="choice-go">
                {selectingId === tenant.id ? 'Entrando…' : <Icon name="arrowRight" size={16} />}
              </span>
            </button>
          ))}
        </div>

        <div className="auth-alt">
          <button type="button" className="link-btn" onClick={backToLogin}>
            <Icon name="arrowLeft" size={14} /> Volver e iniciar sesión con otra cuenta
          </button>
        </div>
      </AuthLayout>
    );
  }

  return (
    <AuthLayout sheet="LÁMINA A-01 · ACCESO">
      <span className="kicker">Acceso</span>
      <h1 className="auth-title">Entra a tu plano</h1>
      <p className="auth-sub">Usa tu correo y contraseña. La sesión se guarda en una cookie segura que no puede leer JavaScript.</p>

      {bootNotice ? (
        <div className="form-stack">
          <InfoBanner tone="warn" title="Sesión no restaurada">
            {bootNotice}
          </InfoBanner>
        </div>
      ) : null}

      <form className="form-stack" onSubmit={handleLogin} noValidate>
        <Field label="Correo" htmlFor="login-email" error={fieldErrors.email}>
          <input
            id="login-email"
            className="input"
            type="email"
            inputMode="email"
            autoComplete="username"
            placeholder="ana@estudio.mx"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            aria-invalid={Boolean(fieldErrors.email)}
            autoFocus
          />
        </Field>

        <Field label="Contraseña" htmlFor="login-password" error={fieldErrors.password}>
          <div className="input-group">
            <input
              id="login-password"
              className="input"
              type={showPassword ? 'text' : 'password'}
              autoComplete="current-password"
              placeholder="Tu contraseña"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              aria-invalid={Boolean(fieldErrors.password)}
            />
            <button
              type="button"
              className="input-addon"
              onClick={() => setShowPassword((v) => !v)}
              aria-label={showPassword ? 'Ocultar contraseña' : 'Mostrar contraseña'}
              aria-pressed={showPassword}
            >
              {showPassword ? 'Ocultar' : 'Ver'}
            </button>
          </div>
        </Field>

        <ProblemBanner error={error} cooldownSeconds={cooldown.seconds} onDismiss={() => setError(null)} />

        <button type="submit" className="btn btn-accent btn-lg btn-block" disabled={busy || cooldown.seconds > 0}>
          {busy ? 'Verificando…' : cooldown.seconds > 0 ? `Espera ${cooldown.seconds} s` : 'Entrar'}
          {busy || cooldown.seconds > 0 ? null : <Icon name="arrowRight" size={16} />}
        </button>
      </form>

      <div className="auth-alt">
        <span>¿Tu equipo aún no está en Plano?</span>
        <Link to="/register" className="link-strong">
          Crear un espacio <Icon name="arrowRight" size={14} />
        </Link>
      </div>
      <p className="auth-fine">Si recibiste una invitación, abre el enlace que llegó a tu correo para unirte al espacio.</p>
    </AuthLayout>
  );
}
