import { useState, type FormEvent } from 'react';
import { ApiError, api, toApiError } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { Icon } from '../components/Icon';
import {
  ConfirmDialog,
  EmptyState,
  Field,
  Loading,
  Modal,
  Pagination,
  ProblemBanner,
  Stamp,
  useCooldown,
  useDocumentTitle,
  useResource,
  useToast,
} from '../components/ui';
import { ROLE_HELP, ROLE_LABEL, formatDateTime, formatWait, roleLabel } from '../lib/format';
import type { Invitation, Page, Role } from '../api/types';

const PAGE_SIZE = 20;

export function InvitationsPage() {
  useDocumentTitle('Invitaciones');
  const { session, has } = useAuth();
  const toast = useToast();
  const [offset, setOffset] = useState(0);
  const [createOpen, setCreateOpen] = useState(false);
  const [devLinks, setDevLinks] = useState<Record<string, string>>({});
  const [resendingId, setResendingId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<ApiError | null>(null);
  const actionCooldown = useCooldown();
  const [revoking, setRevoking] = useState<Invitation | null>(null);
  const [revokeBusy, setRevokeBusy] = useState(false);
  const [revokeError, setRevokeError] = useState<ApiError | null>(null);
  const revokeCooldown = useCooldown();

  const invitations = useResource<Page<Invitation>>(
    () => api.get<Page<Invitation>>('/invitations', { query: { limit: PAGE_SIZE, offset } }),
    [offset],
  );

  const canInvite = has('member:invite');
  const myRole: Role = session?.role ?? 'viewer';
  const items = invitations.data?.items ?? [];
  const total = invitations.data?.total ?? 0;

  const handleResend = async (invitation: Invitation) => {
    setResendingId(invitation.id);
    setActionError(null);
    try {
      const updated = await api.post<Invitation>(`/invitations/${invitation.id}/resend`);
      if (updated.dev_accept_url) {
        setDevLinks((prev) => ({ ...prev, [invitation.id]: updated.dev_accept_url as string }));
      }
      toast.push(`Invitación reenviada a ${invitation.email}.`);
      invitations.reload();
    } catch (err) {
      const apiErr = toApiError(err);
      if (apiErr.code === 'NOT_FOUND') {
        toast.push('Esa invitación ya no existe; actualizando la lista.', 'error');
        invitations.reload();
      } else {
        setActionError(apiErr);
        if (apiErr.status === 429) actionCooldown.start(apiErr.retryAfter ?? 60);
      }
    } finally {
      setResendingId(null);
    }
  };

  const confirmRevoke = async () => {
    if (!revoking) return;
    setRevokeBusy(true);
    setRevokeError(null);
    try {
      await api.delete(`/invitations/${revoking.id}`);
      const email = revoking.email;
      setDevLinks((prev) => {
        const next = { ...prev };
        delete next[revoking.id];
        return next;
      });
      setRevoking(null);
      toast.push(`Invitación de ${email} revocada.`);
      invitations.reload();
    } catch (err) {
      const apiErr = toApiError(err);
      if (apiErr.code === 'NOT_FOUND') {
        setRevoking(null);
        toast.push('Esa invitación ya no existía; actualizando la lista.', 'error');
        invitations.reload();
      } else {
        setRevokeError(apiErr);
        if (apiErr.status === 429) revokeCooldown.start(apiErr.retryAfter ?? 60);
      }
    } finally {
      setRevokeBusy(false);
    }
  };

  const handleCreated = (invitation: Invitation) => {
    setCreateOpen(false);
    if (invitation.dev_accept_url) {
      setDevLinks((prev) => ({ ...prev, [invitation.id]: invitation.dev_accept_url as string }));
    }
    toast.push(`Invitación enviada a ${invitation.email}.`);
    setOffset(0);
    invitations.reload();
  };

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <span className="kicker">Equipo</span>
          <h1 className="display">Invitaciones</h1>
          <p className="page-sub">
            Invita a nuevas personas a <strong>{session?.tenant.name}</strong>. Cada invitación tiene un enlace de un solo
            uso con vencimiento; aquí ves las pendientes y puedes reenviarlas o revocarlas.
          </p>
        </div>
        {canInvite ? (
          <button type="button" className="btn btn-primary btn-lg" onClick={() => setCreateOpen(true)}>
            <Icon name="plus" size={16} /> Invitar persona
          </button>
        ) : null}
      </header>

      {!canInvite ? (
        <div className="section-gap-sm">
          <div className="banner banner-info">
            <span className="banner-icon">
              <Icon name="info" size={18} />
            </span>
            <div className="banner-text">
              <span>Solo owners y admins pueden invitar o ver las invitaciones pendientes.</span>
            </div>
          </div>
        </div>
      ) : null}

      {actionError ? (
        <div className="section-gap-sm">
          <ProblemBanner error={actionError} cooldownSeconds={actionCooldown.seconds} onDismiss={() => setActionError(null)} />
        </div>
      ) : null}

      {invitations.error ? <ProblemBanner error={invitations.error} onDismiss={invitations.reload} /> : null}

      {!canInvite ? (
        <EmptyState icon="invitations" title="No tienes acceso a las invitaciones">
          Pide a un owner o admin del espacio que te comparta el enlace si necesitas unirte a otro espacio.
        </EmptyState>
      ) : invitations.loading && !invitations.data ? (
        <Loading label="Cargando invitaciones" />
      ) : items.length === 0 && !invitations.loading ? (
        invitations.error ? null : (
          <EmptyState
            icon="invitations"
            title="No hay invitaciones pendientes"
            action={
              <button type="button" className="btn btn-primary" onClick={() => setCreateOpen(true)}>
                <Icon name="plus" size={16} /> Invitar a alguien
              </button>
            }
          >
            Cuando invites a una persona, su invitación aparecerá aquí hasta que la acepte, venza o la revoques.
          </EmptyState>
        )
      ) : (
        <>
          <ul className={`invite-list${invitations.loading ? ' is-refreshing' : ''}`}>
            {items.map((invitation) => {
              const role = invitation.role as Role;
              const devUrl = devLinks[invitation.id];
              const resending = resendingId === invitation.id;
              return (
                <li key={invitation.id} className="invite-item">
                  <div className="invite-item-main">
                    <div className="invite-item-head">
                      <span className="invite-email">
                        <Icon name="invitations" size={17} /> {invitation.email}
                      </span>
                      <Stamp tone={role} title={ROLE_HELP[role]}>
                        {ROLE_LABEL[role] ?? roleLabel(invitation.role)}
                      </Stamp>
                    </div>
                    <div className="invite-item-meta">
                      <span>
                        <Icon name="clock" size={13} /> Enviada {formatDateTime(invitation.created_at)}
                      </span>
                      <span>Vence {formatDateTime(invitation.expires_at)}</span>
                      <span className="mono-id">INV-{invitation.id.replace(/-/g, '').slice(0, 8).toUpperCase()}</span>
                    </div>
                  </div>
                  <div className="invite-item-actions">
                    <button
                      type="button"
                      className="btn btn-sm btn-outline"
                      onClick={() => handleResend(invitation)}
                      disabled={resendingId !== null || actionCooldown.seconds > 0}
                    >
                      <Icon name="refresh" size={14} /> {resending ? 'Reenviando…' : 'Reenviar'}
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm btn-outline-danger"
                      onClick={() => {
                        setRevokeError(null);
                        setRevoking(invitation);
                      }}
                    >
                      <Icon name="trash" size={14} /> Revocar
                    </button>
                  </div>

                  {devUrl ? (
                    <div className="dev-link">
                      <span className="dev-link-label">Enlace de desarrollo · solo visible en ENV=dev</span>
                      <a href={devUrl} target="_blank" rel="noreferrer" className="dev-link-url">
                        {devUrl} <Icon name="external" size={13} />
                      </a>
                    </div>
                  ) : null}
                </li>
              );
            })}
          </ul>
          <Pagination total={total} limit={PAGE_SIZE} offset={offset} onChange={setOffset} />
        </>
      )}

      {createOpen && canInvite ? (
        <CreateInvitationModal
          actorRole={myRole}
          onClose={() => setCreateOpen(false)}
          onCreated={handleCreated}
        />
      ) : null}

      {revoking ? (
        <ConfirmDialog
          title="Revocar invitación"
          kicker="Invitación pendiente"
          confirmLabel="Sí, revocar invitación"
          busy={revokeBusy}
          error={revokeError}
          cooldownSeconds={revokeCooldown.seconds}
          onConfirm={confirmRevoke}
          onClose={() => {
            if (!revokeBusy) setRevoking(null);
          }}
        >
          <p>
            El enlace enviado a <strong>{revoking.email}</strong> dejará de funcionar de inmediato. Podrás enviar una
            invitación nueva más adelante.
          </p>
        </ConfirmDialog>
      ) : null}
    </div>
  );
}

function CreateInvitationModal({
  actorRole,
  onClose,
  onCreated,
}: {
  actorRole: Role;
  onClose: () => void;
  onCreated: (invitation: Invitation) => void;
}) {
  const cooldown = useCooldown();
  const roles: Role[] = actorRole === 'owner' ? ['admin', 'member', 'viewer'] : ['member', 'viewer'];
  const [email, setEmail] = useState('');
  const [role, setRole] = useState<Role>('member');
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    const local: Record<string, string> = {};
    const cleanEmail = email.trim();
    if (!cleanEmail) local.email = 'Escribe el correo de la persona a invitar.';
    else if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(cleanEmail)) local.email = 'El correo no tiene un formato válido.';
    setFieldErrors(local);
    setError(null);
    if (Object.keys(local).length > 0) return;

    setBusy(true);
    try {
      const invitation = await api.post<Invitation>('/invitations', { email: cleanEmail, role });
      onCreated(invitation);
    } catch (err) {
      const apiErr = toApiError(err);
      if (apiErr.code === 'INVITATION_ALREADY_PENDING') {
        setFieldErrors({ email: 'Ya hay una invitación pendiente para ese correo. Puedes reenviarla desde la lista.' });
      } else if (apiErr.code === 'ALREADY_MEMBER') {
        setFieldErrors({ email: 'Ese correo ya pertenece a una persona del espacio.' });
      } else if (apiErr.code === 'VALIDATION_ERROR') {
        const fe = apiErr.fieldErrors;
        const mapped: Record<string, string> = {};
        if (fe.email) mapped.email = fe.email;
        if (fe.role) mapped.role = fe.role;
        if (Object.keys(mapped).length > 0) setFieldErrors(mapped);
        else setError(apiErr);
      } else {
        setError(apiErr);
      }
      if (apiErr.status === 429) cooldown.start(apiErr.retryAfter ?? 3600);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      title="Invitar persona"
      kicker="Nueva invitación"
      onClose={onClose}
      width={540}
      footer={
        <>
          <button type="button" className="btn btn-ghost" onClick={onClose} disabled={busy}>
            Cancelar
          </button>
          <button type="submit" form="create-invitation-form" className="btn btn-primary" disabled={busy || cooldown.seconds > 0}>
            {busy ? 'Enviando…' : cooldown.seconds > 0 ? `Espera ${formatWait(cooldown.seconds)}` : 'Enviar invitación'}
          </button>
        </>
      }
    >
      <form id="create-invitation-form" className="form-stack" onSubmit={handleSubmit} noValidate>
        <Field
          label="Correo"
          htmlFor="inv-email"
          error={fieldErrors.email}
          hint="La persona recibirá un enlace para aceptar la invitación y crear su acceso."
        >
          <input
            id="inv-email"
            className="input"
            type="email"
            inputMode="email"
            autoComplete="off"
            placeholder="nombre@equipo.mx"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            aria-invalid={Boolean(fieldErrors.email)}
            autoFocus
          />
        </Field>

        <Field label="Rol al unirse" htmlFor="inv-role" error={fieldErrors.role} hint={ROLE_HELP[role]}>
          <select id="inv-role" className="select" value={role} onChange={(e) => setRole(e.target.value as Role)}>
            {roles.map((r) => (
              <option key={r} value={r}>
                {ROLE_LABEL[r]}
              </option>
            ))}
          </select>
        </Field>

        {actorRole !== 'owner' ? (
          <p className="form-note">Como admin puedes invitar con rol Miembro o Lector; solo un owner puede nombrar admins.</p>
        ) : null}

        <ProblemBanner error={error} cooldownSeconds={cooldown.seconds} onDismiss={() => setError(null)} />
      </form>
    </Modal>
  );
}
