import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { ApiError, api, toApiError } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { Icon } from '../components/Icon';
import {
  ConfirmDialog,
  EmptyState,
  Field,
  Loading,
  Pagination,
  ProblemBanner,
  Stamp,
  useCooldown,
  useDocumentTitle,
  useResource,
  useToast,
} from '../components/ui';
import { MEMBER_STATUS_LABEL, ROLE_HELP, ROLE_LABEL, formatDate, initials, roleLabel } from '../lib/format';
import type { Member, Page, Role } from '../api/types';

const PAGE_SIZE = 20;
const ALL_ROLES: Role[] = ['owner', 'admin', 'member', 'viewer'];
const ADMIN_ROLES: Role[] = ['member', 'viewer'];

export function MembersPage() {
  useDocumentTitle('Equipo');
  const { session, has, logout } = useAuth();
  const navigate = useNavigate();
  const toast = useToast();
  const [statusFilter, setStatusFilter] = useState<string>('active');
  const [offset, setOffset] = useState(0);

  useEffect(() => {
    setOffset(0);
  }, [statusFilter]);

  const members = useResource<Page<Member>>(
    () =>
      api.get<Page<Member>>('/members', {
        query: { status: statusFilter || undefined, limit: PAGE_SIZE, offset },
      }),
    [statusFilter, offset],
  );

  const actionCooldown = useCooldown();
  const [actionError, setActionError] = useState<ApiError | null>(null);
  const [busyUser, setBusyUser] = useState<string | null>(null);
  const [confirmLeave, setConfirmLeave] = useState<Member | null>(null);
  const [leaveBusy, setLeaveBusy] = useState(false);
  const [leaveError, setLeaveError] = useState<ApiError | null>(null);
  const leaveCooldown = useCooldown();

  const role = session?.role ?? 'viewer';
  const userId = session?.user.id ?? '';
  const items = members.data?.items ?? [];
  const total = members.data?.total ?? 0;

  const canManageOthers = (target: Member): boolean => {
    if (target.status === 'removed' || target.user_id === userId) return false;
    if (role === 'owner') return true;
    if (role === 'admin') return target.role === 'member' || target.role === 'viewer';
    return false;
  };

  const patchMember = async (target: Member, body: { role?: Role; status?: 'active' | 'suspended' }, message: string) => {
    setBusyUser(target.user_id);
    setActionError(null);
    try {
      await api.patch<Member>(`/members/${target.user_id}`, body);
      toast.push(message);
      members.reload();
    } catch (err) {
      const apiErr = toApiError(err);
      setActionError(apiErr);
      if (apiErr.status === 429) actionCooldown.start(apiErr.retryAfter ?? 60);
    } finally {
      setBusyUser(null);
    }
  };

  const handleRoleChange = (target: Member, nextRole: Role) => {
    if (nextRole === target.role) return;
    void patchMember(target, { role: nextRole }, `Rol de ${target.full_name} actualizado a ${roleLabel(nextRole)}.`);
  };

  const handleStatusToggle = (target: Member) => {
    if (target.status === 'active') {
      void patchMember(target, { status: 'suspended' }, `${target.full_name} quedó suspendido. Sus sesiones se cerraron.`);
    } else if (target.status === 'suspended') {
      void patchMember(target, { status: 'active' }, `${target.full_name} quedó reactivado.`);
    }
  };

  const confirmRemove = async () => {
    if (!confirmLeave) return;
    const self = confirmLeave.user_id === userId;
    setLeaveBusy(true);
    setLeaveError(null);
    try {
      await api.delete(`/members/${confirmLeave.user_id}`);
      const name = confirmLeave.full_name;
      setConfirmLeave(null);
      if (self) {
        toast.push('Has salido del espacio.');
        await logout();
        navigate('/login', { replace: true });
      } else {
        toast.push(`${name} fue retirado del espacio.`);
        members.reload();
      }
    } catch (err) {
      const apiErr = toApiError(err);
      setLeaveError(apiErr);
      if (apiErr.status === 429) leaveCooldown.start(apiErr.retryAfter ?? 60);
    } finally {
      setLeaveBusy(false);
    }
  };

  const openRemove = (member: Member) => {
    setLeaveError(null);
    setConfirmLeave(member);
  };

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <span className="kicker">Equipo</span>
          <h1 className="display">Personas del espacio</h1>
          <p className="page-sub">
            Revisa quién pertenece a <strong>{session?.tenant.name}</strong>, qué rol tiene y si su acceso está activo.
            Los owners y admins pueden cambiar roles, suspender o retirar a otras personas.
          </p>
        </div>
        {has('member:invite') ? (
          <Link to="/invitations" className="btn btn-primary btn-lg">
            <Icon name="invitations" size={16} /> Invitar persona
          </Link>
        ) : null}
      </header>

      <div className="filters" role="search">
        <Field label="Estado" htmlFor="members-status">
          <select
            id="members-status"
            className="select"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
          >
            <option value="active">Activos</option>
            <option value="suspended">Suspendidos</option>
            <option value="removed">Retirados</option>
            <option value="">Todos</option>
          </select>
        </Field>
        <span className="filters-note">
          {role === 'owner' || role === 'admin'
            ? 'Ves los correos porque tu rol tiene member:read_email.'
            : 'Los correos solo son visibles para owners y admins.'}
        </span>
      </div>

      {actionError ? (
        <div className="section-gap-sm">
          <ProblemBanner error={actionError} cooldownSeconds={actionCooldown.seconds} onDismiss={() => setActionError(null)} />
        </div>
      ) : null}

      {members.error ? <ProblemBanner error={members.error} onDismiss={members.reload} /> : null}

      {members.loading && !members.data ? (
        <Loading label="Cargando equipo" />
      ) : items.length === 0 && !members.loading ? (
        members.error ? null : (
          <EmptyState
            icon="members"
            title={statusFilter ? 'No hay personas con ese estado' : 'Aún no hay personas en el espacio'}
            action={
              statusFilter ? (
                <button type="button" className="btn btn-outline" onClick={() => setStatusFilter('')}>
                  Ver todas
                </button>
              ) : undefined
            }
          >
            {statusFilter === 'active'
              ? 'No hay miembros activos con este filtro. Prueba a ver todos los estados.'
              : 'Cambia el filtro de estado para ver a las personas del espacio.'}
          </EmptyState>
        )
      ) : (
        <>
          <div className="table-wrap">
            <table className="data members-table">
              <thead>
                <tr>
                  <th>Persona</th>
                  <th>Rol</th>
                  <th>Estado</th>
                  <th>Se unió</th>
                  <th className="th-actions">Acciones</th>
                </tr>
              </thead>
              <tbody>
                {items.map((member) => {
                  const isSelf = member.user_id === userId;
                  const removed = member.status === 'removed';
                  const manageable = canManageOthers(member);
                  const canRole = manageable && has('member:update');
                  const canStatus = manageable && has('member:update');
                  const canRemoveOther = manageable && has('member:remove');
                  const canLeaveSelf = isSelf && !removed;
                  const rowBusy = busyUser === member.user_id;
                  const roleChoices = role === 'owner' ? ALL_ROLES : ADMIN_ROLES;

                  return (
                    <tr key={member.user_id} className={`${removed ? 'row-removed' : ''}${isSelf ? ' row-self' : ''}`}>
                      <td>
                        <div className="member-cell">
                          <span className={`avatar avatar-role-${member.role}`}>{initials(member.full_name)}</span>
                          <div className="member-id">
                            <strong>
                              {member.full_name}
                              {isSelf ? <span className="you-tag">Tú</span> : null}
                            </strong>
                            {member.email ? (
                              <span className="member-email">{member.email}</span>
                            ) : (
                              <span className="member-email muted" title="Tu rol no puede ver los correos del equipo">
                                Correo oculto
                              </span>
                            )}
                          </div>
                        </div>
                      </td>
                      <td>
                        {canRole ? (
                          <select
                            className="select select-sm"
                            aria-label={`Rol de ${member.full_name}`}
                            value={member.role}
                            disabled={rowBusy}
                            onChange={(e) => handleRoleChange(member, e.target.value as Role)}
                          >
                            {roleChoices.map((r) => (
                              <option key={r} value={r}>
                                {ROLE_LABEL[r]}
                              </option>
                            ))}
                          </select>
                        ) : (
                          <Stamp tone={member.role} title={ROLE_HELP[member.role]}>
                            {ROLE_LABEL[member.role]}
                          </Stamp>
                        )}
                      </td>
                      <td>
                        <Stamp tone={member.status}>{MEMBER_STATUS_LABEL[member.status]}</Stamp>
                      </td>
                      <td className="cell-mono">{formatDate(member.joined_at)}</td>
                      <td>
                        <div className="row-actions">
                          {canStatus && member.status !== 'removed' ? (
                            <button
                              type="button"
                              className="btn btn-sm btn-outline"
                              disabled={rowBusy}
                              onClick={() => handleStatusToggle(member)}
                            >
                              {member.status === 'active' ? 'Suspender' : 'Reactivar'}
                            </button>
                          ) : null}
                          {canRemoveOther ? (
                            <button
                              type="button"
                              className="btn btn-sm btn-outline-danger"
                              disabled={rowBusy}
                              onClick={() => openRemove(member)}
                            >
                              <Icon name="trash" size={13} /> Retirar
                            </button>
                          ) : null}
                          {canLeaveSelf ? (
                            <button type="button" className="btn btn-sm btn-outline-danger" onClick={() => openRemove(member)}>
                              <Icon name="logout" size={13} /> Salir del espacio
                            </button>
                          ) : null}
                          {!canStatus && !canRemoveOther && !canLeaveSelf ? (
                            <span className="muted row-none">{removed ? '—' : 'Sin acciones'}</span>
                          ) : null}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <Pagination total={total} limit={PAGE_SIZE} offset={offset} onChange={setOffset} />

          <div className="role-legend" aria-label="Descripción de roles">
            {ALL_ROLES.map((r) => (
              <div key={r} className="role-legend-item">
                <Stamp tone={r}>{ROLE_LABEL[r]}</Stamp>
                <p>{ROLE_HELP[r]}</p>
              </div>
            ))}
          </div>
        </>
      )}

      {confirmLeave ? (
        <ConfirmDialog
          title={confirmLeave.user_id === userId ? 'Salir del espacio' : 'Retirar del espacio'}
          kicker="Miembro del equipo"
          confirmLabel={confirmLeave.user_id === userId ? 'Sí, salir del espacio' : `Sí, retirar a ${confirmLeave.full_name}`}
          busy={leaveBusy}
          error={leaveError}
          cooldownSeconds={leaveCooldown.seconds}
          onConfirm={confirmRemove}
          onClose={() => {
            if (!leaveBusy) setConfirmLeave(null);
          }}
        >
          {confirmLeave.user_id === userId ? (
            <p>
              Vas a salir de <strong>{session?.tenant.name}</strong>. Se cerrarán tus sesiones en este espacio y dejarás de
              ver sus proyectos. Si eres el último owner activo, el servidor lo impedirá.
            </p>
          ) : (
            <p>
              <strong>{confirmLeave.full_name}</strong> pasará a estado <em>retirado</em> y se cerrarán sus sesiones en este
              espacio de inmediato. Podrá volver si le envían una invitación nueva.
            </p>
          )}
        </ConfirmDialog>
      ) : null}
    </div>
  );
}
