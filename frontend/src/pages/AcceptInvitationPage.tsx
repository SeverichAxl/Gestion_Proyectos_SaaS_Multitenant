import { useState, type FormEvent } from 'react';
import { Link, Navigate, useSearchParams } from 'react-router-dom';
import { ApiError, api, toApiError } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { AuthLayout } from '../components/AuthLayout';
import { BootScreen } from '../components/AppShell';
import { Icon } from '../components/Icon';
import {
  Field,
  InfoBanner,
  Loading,
  ProblemBanner,
  Stamp,
  useCooldown,
  useDocumentTitle,
  useResource,
  useToast,
} from '../components/ui';
import { ROLE_HELP, ROLE_LABEL, formatDateTime, roleLabel } from '../lib/format';
import type { InvitationPreview, Role } from '../api/types';

export function AcceptInvitationPage() {
  useDocumentTitle('Aceptar invitación');
  const [searchParams] = useSearchParams();
  const token = searchParams.get('token') ?? '';
  const { status, session, acceptInvitation } = useAuth();
  const toast = useToast();

  const preview = useResource<InvitationPreview>(
    () => api.get<InvitationPreview>('/invitations/preview', { query: { token }, auth: false }),
    [token],
  );

  const cooldown = useCooldown();
  const [password, setPassword] = useState('');
  const [fullName, setFullName] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const [accepted, setAccepted] = useState(false);

  if (status === 'loading') return <BootScreen />;
  if (accepted) return <Navigate to="/projects" replace />;

  if (!token) {
    return (
      <AuthLayout sheet="LÁMINA A-04 · INVITACIÓN">
        <span className="kicker">Invitación</span>
        <h1 className="auth-title">Falta el código de invitación</h1>
        <p className="auth-sub">El enlace no incluye el token. Abre de nuevo el enlace completo que recibiste por correo.</p>
        <div className="auth-alt">
          <Link to="/login" className="link-strong">
            <Icon name="arrowLeft" size={14} /> Ir a iniciar sesión
          </Link>
        </div>
      </AuthLayout>
    );
  }

  const data = preview.data;
  const invalid = preview.error?.code === 'INVITATION_INVALID';

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (!data) return;
    const local: Record<string, string> = {};
    if (!password) local.password = data.user_exists ? 'Escribe tu contraseña actual.' : 'Elige una contraseña.';
    else if (!data.user_exists && (password.length < 12 || password.length > 128)) {
      local.password = 'La contraseña debe tener entre 12 y 128 caracteres.';
    }
    if (!data.user_exists && !fullName.trim()) local.full_name = 'Escribe tu nombre.';
    setFieldErrors(local);
    setError(null);
    if (Object.keys(local).length > 0) return;

    setBusy(true);
    try {
      await acceptInvitation({
        token,
        password,
        full_name: data.user_exists ? undefined : fullName.trim(),
      });
      toast.push(`Ya formas parte de ${data.tenant_name}.`);
      setAccepted(true);
    } catch (err) {
      const apiErr = toApiError(err);
      if (apiErr.code === 'INVALID_CREDENTIALS') {
        setFieldErrors({ password: 'Correo o contraseña incorrectos.' });
      } else if (apiErr.code === 'WEAK_PASSWORD') {
        setFieldErrors({ password: apiErr.message });
      } else if (apiErr.code === 'VALIDATION_ERROR') {
        const fe = apiErr.fieldErrors;
        const mapped: Record<string, string> = {};
        if (fe.password) mapped.password = fe.password;
        if (fe.full_name) mapped.full_name = fe.full_name;
        if (Object.keys(mapped).length > 0) setFieldErrors(mapped);
        else setError(apiErr);
      } else if (apiErr.code === 'INVITATION_INVALID') {
        preview.reload();
      } else {
        setError(apiErr);
      }
      if (apiErr.status === 429) cooldown.start(apiErr.retryAfter ?? 60);
    } finally {
      setBusy(false);
    }
  };

  const roleKey = (data?.role ?? 'member') as Role;

  return (
    <AuthLayout sheet="LÁMINA A-04 · INVITACIÓN">
      <span className="kicker">Invitación</span>

      {!data && preview.loading ? (
        <>
          <h1 className="auth-title">Comprobando invitación…</h1>
          <Loading label="Validando enlace" />
        </>
      ) : null}

      {!data && invalid ? (
        <>
          <h1 className="auth-title">Esta invitación ya no es válida</h1>
          <p className="auth-sub">
            El enlace venció, ya fue usado o no existe. Pide a un administrador del espacio que te envíe una invitación
            nueva.
          </p>
          <div className="auth-alt">
            <Link to="/login" className="link-strong">
              <Icon name="arrowLeft" size={14} /> Ir a iniciar sesión
            </Link>
          </div>
        </>
      ) : null}

      {!data && !preview.loading && !invalid ? (
        <>
          <h1 className="auth-title">No pudimos cargar la invitación</h1>
          <div className="form-stack">
            <ProblemBanner error={preview.error} cooldownSeconds={cooldown.seconds} />
          </div>
          <div className="auth-alt">
            <button type="button" className="link-btn" onClick={preview.reload}>
              <Icon name="refresh" size={14} /> Reintentar
            </button>
          </div>
        </>
      ) : null}

      {data ? (
        <>
          <h1 className="auth-title">
            Te invitaron a <em className="title-mark">{data.tenant_name}</em>
          </h1>
          <p className="auth-sub">
            Revisa los datos antes de unirte. La invitación vence el {formatDateTime(data.expires_at)}.
          </p>

          <div className="invite-card">
            <div className="invite-row">
              <span className="invite-key">Espacio</span>
              <span className="invite-val">{data.tenant_name}</span>
            </div>
            <div className="invite-row">
              <span className="invite-key">Correo invitado</span>
              <span className="invite-val">{data.email}</span>
            </div>
            <div className="invite-row">
              <span className="invite-key">Rol</span>
              <span className="invite-val invite-role">
                <Stamp tone={roleKey}>{ROLE_LABEL[roleKey] ?? data.role}</Stamp>
                <small>{ROLE_HELP[roleKey] ?? ''}</small>
              </span>
            </div>
          </div>

          {preview.error ? (
            <div className="form-stack">
              <ProblemBanner error={preview.error} cooldownSeconds={cooldown.seconds} />
            </div>
          ) : null}

          <form className="form-stack" onSubmit={handleSubmit} noValidate>
            {data.user_exists ? (
              <InfoBanner tone="info" title="Ya tienes cuenta">
                Escribe la contraseña actual de <strong>{data.email}</strong> para unirte a este espacio. Tu sesión se
                cambiará a <strong>{data.tenant_name}</strong>.
              </InfoBanner>
            ) : (
              <Field label="Tu nombre" htmlFor="inv-name" error={fieldErrors.full_name}>
                <input
                  id="inv-name"
                  className="input"
                  type="text"
                  autoComplete="name"
                  placeholder="Como quieres que te vea tu equipo"
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  aria-invalid={Boolean(fieldErrors.full_name)}
                  autoFocus
                />
              </Field>
            )}

            <Field
              label={data.user_exists ? 'Contraseña actual' : 'Crea tu contraseña'}
              htmlFor="inv-password"
              error={fieldErrors.password}
              hint={
                data.user_exists
                  ? undefined
                  : 'Entre 12 y 128 caracteres. Sin reglas de mayúsculas ni símbolos; evita contraseñas comunes.'
              }
            >
              <div className="input-group">
                <input
                  id="inv-password"
                  className="input"
                  type={showPassword ? 'text' : 'password'}
                  autoComplete={data.user_exists ? 'current-password' : 'new-password'}
                  placeholder={data.user_exists ? 'Tu contraseña' : 'Una frase fácil de recordar'}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  aria-invalid={Boolean(fieldErrors.password)}
                  autoFocus={data.user_exists}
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

            {session && session.user.email !== data.email ? (
              <InfoBanner tone="warn" title="Sesión abierta">
                Ahora mismo tienes la sesión de <strong>{session.user.email}</strong>. Al aceptar, este navegador pasará a
                usar la cuenta invitada.
              </InfoBanner>
            ) : null}

            <ProblemBanner error={error} cooldownSeconds={cooldown.seconds} onDismiss={() => setError(null)} />

            <button type="submit" className="btn btn-accent btn-lg btn-block" disabled={busy || cooldown.seconds > 0}>
              {busy
                ? 'Aceptando…'
                : cooldown.seconds > 0
                  ? `Espera ${cooldown.seconds} s`
                  : data.user_exists
                    ? 'Unirme al espacio'
                    : 'Crear mi cuenta y unirme'}
              {busy || cooldown.seconds > 0 ? null : <Icon name="arrowRight" size={16} />}
            </button>
          </form>

          <div className="auth-alt">
            <span>¿No es tu invitación?</span>
            <Link to="/login" className="link-strong">
              Ir a iniciar sesión <Icon name="arrowRight" size={14} />
            </Link>
          </div>
          <p className="auth-fine">
            Invitación para el rol <strong>{roleLabel(data.role)}</strong> en {data.tenant_name}.
          </p>
        </>
      ) : null}
    </AuthLayout>
  );
}
