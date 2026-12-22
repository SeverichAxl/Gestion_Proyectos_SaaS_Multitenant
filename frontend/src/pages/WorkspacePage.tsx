import { useEffect, useRef, useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { ApiError, api, toApiError } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { Icon } from '../components/Icon';
import {
  ConfirmDialog,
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
import { formatDate } from '../lib/format';
import type { Tenant } from '../api/types';

export function WorkspacePage() {
  useDocumentTitle('Espacio');
  const { session, has, refreshMe, logout } = useAuth();
  const navigate = useNavigate();
  const toast = useToast();

  const tenant = useResource<Tenant>(() => api.get<Tenant>('/tenant'), []);
  const data = tenant.data;

  const canUpdate = has('tenant:update');
  const canDelete = has('tenant:delete');

  // ---- Renombrar ----
  const [name, setName] = useState('');
  const nameTouched = useRef(false);
  const [nameError, setNameError] = useState<string | undefined>(undefined);
  const [saveError, setSaveError] = useState<ApiError | null>(null);
  const [saveBusy, setSaveBusy] = useState(false);
  const saveCooldown = useCooldown();

  useEffect(() => {
    if (data && !nameTouched.current) setName(data.name);
  }, [data, nameTouched]);

  // ---- Cerrar espacio ----
  const [closeOpen, setCloseOpen] = useState(false);
  const [confirmSlug, setConfirmSlug] = useState('');
  const [closeError, setCloseError] = useState<ApiError | null>(null);
  const [closeBusy, setCloseBusy] = useState(false);
  const closeCooldown = useCooldown();

  const handleRename = async (event: FormEvent) => {
    event.preventDefault();
    if (!data) return;
    const clean = name.trim();
    if (!clean) {
      setNameError('El nombre del espacio no puede quedar vacío.');
      return;
    }
    if (clean.length > 100) {
      setNameError('Máximo 100 caracteres.');
      return;
    }
    setNameError(undefined);
    setSaveError(null);
    if (clean === data.name) {
      toast.push('El nombre no ha cambiado.');
      return;
    }
    setSaveBusy(true);
    try {
      const updated = await api.patch<Tenant>('/tenant', { name: clean });
      tenant.setData(updated);
      try {
        await refreshMe();
      } catch {
        // El cambio ya se guardó; el encabezado se actualizará en la próxima navegación.
      }
      toast.push('Nombre del espacio actualizado.');
    } catch (err) {
      const apiErr = toApiError(err);
      if (apiErr.code === 'VALIDATION_ERROR') {
        const fe = apiErr.fieldErrors;
        if (fe.name) setNameError(fe.name);
        else setSaveError(apiErr);
      } else {
        setSaveError(apiErr);
      }
      if (apiErr.status === 429) saveCooldown.start(apiErr.retryAfter ?? 60);
    } finally {
      setSaveBusy(false);
    }
  };

  const handleCloseWorkspace = async () => {
    if (!data) return;
    setCloseBusy(true);
    setCloseError(null);
    try {
      await api.delete('/tenant', { confirm_slug: confirmSlug });
      toast.push('El espacio se cerró. Todas sus sesiones fueron revocadas.');
      await logout();
      navigate('/login', { replace: true });
    } catch (err) {
      const apiErr = toApiError(err);
      setCloseError(apiErr);
      if (apiErr.status === 429) closeCooldown.start(apiErr.retryAfter ?? 60);
    } finally {
      setCloseBusy(false);
    }
  };

  if (tenant.loading && !data) {
    return (
      <div className="page">
        <Loading label="Cargando espacio" />
      </div>
    );
  }

  if (!data) {
    return (
      <div className="page">
        <ProblemBanner error={tenant.error} onDismiss={tenant.reload} />
        <button type="button" className="btn btn-outline" onClick={tenant.reload}>
          <Icon name="refresh" size={15} /> Reintentar
        </button>
      </div>
    );
  }

  const slugMatches = confirmSlug.trim() === data.slug;
  const closed = data.status === 'closed';

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <span className="kicker">Administración</span>
          <h1 className="display">Espacio de trabajo</h1>
          <p className="page-sub">
            Datos generales de tu espacio en Plano. El identificador corto (<code>slug</code>) se usa en la dirección y
            no cambia; el nombre sí pueden editarlo owners y admins.
          </p>
        </div>
      </header>

      <div className="workspace-grid">
        <section className="sheet ws-card-lg" aria-labelledby="ws-identity">
          <div className="sheet-head">
            <span className="mono-id">WS-{data.slug}</span>
            <span className="sheet-idx">FICHA DEL ESPACIO</span>
          </div>
          <div className="ws-card-body">
            <div className="ws-title-row">
              <h2 className="section-title" id="ws-identity">
                {data.name}
              </h2>
              <Stamp tone={closed ? 'danger' : 'active'}>{closed ? 'Cerrado' : 'Activo'}</Stamp>
            </div>

            <dl className="kv">
              <div>
                <dt>Nombre</dt>
                <dd>{data.name}</dd>
              </div>
              <div>
                <dt>Slug</dt>
                <dd>
                  <code>/{data.slug}</code>
                </dd>
              </div>
              <div>
                <dt>Plan</dt>
                <dd className="kv-cap">{data.plan}</dd>
              </div>
              <div>
                <dt>Estado</dt>
                <dd>{data.status === 'active' ? 'Activo' : data.status === 'closed' ? 'Cerrado' : data.status}</dd>
              </div>
              <div>
                <dt>Creado</dt>
                <dd>{formatDate(data.created_at)}</dd>
              </div>
              <div>
                <dt>Tu rol</dt>
                <dd>
                  <Stamp tone={session?.role}>{session?.role ?? '—'}</Stamp>
                </dd>
              </div>
            </dl>
          </div>
        </section>

        <section className="sheet ws-card-lg" aria-labelledby="ws-name-heading">
          <div className="sheet-head">
            <span className="mono-id">ED-01</span>
            <span className="sheet-idx">NOMBRE VISIBLE</span>
          </div>
          <div className="ws-card-body">
            <h2 className="section-title" id="ws-name-heading">
              Cambiar el nombre
            </h2>
            {canUpdate ? (
              <form className="form-stack" onSubmit={handleRename} noValidate>
                <Field
                  label="Nombre del espacio"
                  htmlFor="ws-name"
                  error={nameError}
                  hint="Se muestra en la barra lateral, en las invitaciones y para todo el equipo."
                >
                  <input
                    id="ws-name"
                    className="input"
                    type="text"
                    value={name}
                    maxLength={100}
                    onChange={(e) => {
                      nameTouched.current = true;
                      setName(e.target.value);
                    }}
                    aria-invalid={Boolean(nameError)}
                  />
                </Field>
                <ProblemBanner error={saveError} cooldownSeconds={saveCooldown.seconds} onDismiss={() => setSaveError(null)} />
                <div className="form-actions-left">
                  <button type="submit" className="btn btn-primary" disabled={saveBusy || saveCooldown.seconds > 0 || name.trim() === data.name}>
                    {saveBusy ? 'Guardando…' : saveCooldown.seconds > 0 ? `Espera ${saveCooldown.seconds} s` : 'Guardar nombre'}
                  </button>
                </div>
              </form>
            ) : (
              <InfoBanner tone="info" title="Solo lectura">
                Tu rol puede consultar los datos del espacio, pero solo owners y admins pueden renombrarlo.
              </InfoBanner>
            )}
          </div>
        </section>
      </div>

      {canDelete ? (
        <section className="sheet danger-zone" aria-labelledby="ws-danger">
          <div className="sheet-head sheet-head-danger">
            <span className="mono-id">ZS-01</span>
            <span className="sheet-idx">ZONA DE CIERRE</span>
          </div>
          <div className="danger-body">
            <div className="danger-text">
              <h2 className="section-title" id="ws-danger">
                Cerrar este espacio
              </h2>
              <p>
                Cerrar <strong>{data.name}</strong> es irreversible desde la aplicación: se revocan todas las sesiones
                del espacio y nadie podrá volver a entrar ni ver sus proyectos, tareas o personas. La operación queda
                registrada en la auditoría.
              </p>
            </div>
            <button
              type="button"
              className="btn btn-danger btn-lg"
              onClick={() => {
                setConfirmSlug('');
                setCloseError(null);
                setCloseOpen(true);
              }}
            >
              <Icon name="trash" size={16} /> Cerrar espacio…
            </button>
          </div>
        </section>
      ) : (
        <div className="section-gap-sm">
          <InfoBanner tone="info" title="Cerrar el espacio">
            Solo un owner puede cerrar el espacio de trabajo. Pide a un owner que lo haga si es necesario.
          </InfoBanner>
        </div>
      )}

      {closeOpen ? (
        <ConfirmDialog
          title="Cerrar espacio de trabajo"
          kicker="Acción irreversible"
          confirmLabel="Sí, cerrar el espacio"
          busy={closeBusy}
          error={closeError}
          cooldownSeconds={closeCooldown.seconds}
          confirmDisabled={!slugMatches}
          onConfirm={handleCloseWorkspace}
          onClose={() => {
            if (!closeBusy) setCloseOpen(false);
          }}
        >
          <p>
            Se cerrará <strong>{data.name}</strong> y se revocarán todas las sesiones del equipo. Para confirmar, escribe
            el identificador del espacio:
          </p>
          <code className="confirm-slug">{data.slug}</code>
          <Field label="Escribe el slug para confirmar" htmlFor="ws-confirm-slug" error={confirmSlug && !slugMatches ? 'El slug no coincide.' : undefined}>
            <input
              id="ws-confirm-slug"
              className="input mono-input"
              type="text"
              autoComplete="off"
              spellCheck={false}
              placeholder={data.slug}
              value={confirmSlug}
              onChange={(e) => setConfirmSlug(e.target.value)}
              aria-invalid={Boolean(confirmSlug) && !slugMatches}
            />
          </Field>
        </ConfirmDialog>
      ) : null}
    </div>
  );
}
