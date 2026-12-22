import { useState, type FormEvent } from 'react';
import { Link, Navigate, useNavigate } from 'react-router-dom';
import { ApiError, toApiError } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { AuthLayout } from '../components/AuthLayout';
import { BootScreen } from '../components/AppShell';
import { Icon } from '../components/Icon';
import { Field, ProblemBanner, useCooldown, useDocumentTitle } from '../components/ui';

export function RegisterPage() {
  useDocumentTitle('Crear un espacio');
  const { status, register } = useAuth();
  const navigate = useNavigate();
  const cooldown = useCooldown();
  const [fullName, setFullName] = useState('');
  const [email, setEmail] = useState('');
  const [tenantName, setTenantName] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  if (status === 'loading') return <BootScreen />;
  if (status === 'authed') return <Navigate to="/projects" replace />;

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    const local: Record<string, string> = {};
    if (!fullName.trim()) local.full_name = 'Escribe tu nombre.';
    if (!email.trim()) local.email = 'Escribe tu correo.';
    else if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) local.email = 'El correo no tiene un formato válido.';
    if (!tenantName.trim()) local.tenant_name = 'Ponle nombre a tu espacio de trabajo.';
    if (password.length < 12 || password.length > 128) {
      local.password = 'La contraseña debe tener entre 12 y 128 caracteres.';
    }
    setFieldErrors(local);
    setError(null);
    if (Object.keys(local).length > 0) return;

    setBusy(true);
    try {
      await register({
        email: email.trim(),
        password,
        full_name: fullName.trim(),
        tenant_name: tenantName.trim(),
      });
      navigate('/projects', { replace: true });
    } catch (err) {
      const apiErr = toApiError(err);
      if (apiErr.code === 'EMAIL_TAKEN') {
        setFieldErrors({ email: 'Ya existe una cuenta con ese correo. Inicia sesión o usa otro.' });
      } else if (apiErr.code === 'WEAK_PASSWORD') {
        setFieldErrors({ password: apiErr.message });
      } else if (apiErr.code === 'VALIDATION_ERROR') {
        const fe = apiErr.fieldErrors;
        const mapped: Record<string, string> = {};
        for (const field of ['full_name', 'email', 'password', 'tenant_name']) {
          if (fe[field]) mapped[field] = fe[field];
        }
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
    <AuthLayout sheet="LÁMINA A-03 · NUEVO ESPACIO">
      <span className="kicker">Primer acceso</span>
      <h1 className="auth-title">Abre tu primer plano</h1>
      <p className="auth-sub">
        Crea tu espacio de trabajo: tú serás el <strong>owner</strong> y podrás invitar a tu equipo, repartir roles y
        administrar proyectos y tareas.
      </p>

      <form className="form-stack" onSubmit={handleSubmit} noValidate>
        <div className="form-row">
          <Field label="Tu nombre" htmlFor="reg-name" error={fieldErrors.full_name}>
            <input
              id="reg-name"
              className="input"
              type="text"
              autoComplete="name"
              placeholder="Ana Rivera"
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
              aria-invalid={Boolean(fieldErrors.full_name)}
              autoFocus
            />
          </Field>
          <Field label="Nombre del espacio" htmlFor="reg-tenant" error={fieldErrors.tenant_name}>
            <input
              id="reg-tenant"
              className="input"
              type="text"
              autoComplete="organization"
              placeholder="Estudio Norte"
              value={tenantName}
              onChange={(e) => setTenantName(e.target.value)}
              aria-invalid={Boolean(fieldErrors.tenant_name)}
            />
          </Field>
        </div>

        <Field label="Correo" htmlFor="reg-email" error={fieldErrors.email}>
          <input
            id="reg-email"
            className="input"
            type="email"
            inputMode="email"
            autoComplete="email"
            placeholder="ana@estudio.mx"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            aria-invalid={Boolean(fieldErrors.email)}
          />
        </Field>

        <Field
          label="Contraseña"
          htmlFor="reg-password"
          error={fieldErrors.password}
          hint="Entre 12 y 128 caracteres. No exigimos mayúsculas ni símbolos: elige una frase larga que no sea común."
        >
          <div className="input-group">
            <input
              id="reg-password"
              className="input"
              type={showPassword ? 'text' : 'password'}
              autoComplete="new-password"
              placeholder="Una frase fácil de recordar"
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
          {busy ? 'Creando espacio…' : cooldown.seconds > 0 ? `Espera ${cooldown.seconds} s` : 'Crear espacio y entrar'}
          {busy || cooldown.seconds > 0 ? null : <Icon name="arrowRight" size={16} />}
        </button>
      </form>

      <div className="auth-alt">
        <span>¿Ya tienes cuenta?</span>
        <Link to="/login" className="link-strong">
          Iniciar sesión <Icon name="arrowRight" size={14} />
        </Link>
      </div>
    </AuthLayout>
  );
}
