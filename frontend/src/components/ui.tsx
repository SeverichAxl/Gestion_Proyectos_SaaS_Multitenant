import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import { ApiError, errorMessage, toApiError } from '../api/client';
import { PRIORITY_LABEL } from '../lib/format';
import { Icon, type IconName } from './Icon';

// ---------------------------------------------------------------------------
// Hooks utilitarios
// ---------------------------------------------------------------------------

export function useDocumentTitle(title: string): void {
  useEffect(() => {
    document.title = `${title} · Plano`;
  }, [title]);
}

export function useDebounced<T>(value: T, delay = 300): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(value), delay);
    return () => window.clearTimeout(timer);
  }, [value, delay]);
  return debounced;
}

/** Cuenta atras para respetar Retry-After (429 / 503) sin reintentos automaticos. */
export function useCooldown() {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    if (seconds <= 0) return;
    const timer = window.setTimeout(() => setSeconds((s) => Math.max(0, s - 1)), 1000);
    return () => window.clearTimeout(timer);
  }, [seconds]);
  const start = useCallback((value: number) => {
    setSeconds(Math.max(1, Math.ceil(value)));
  }, []);
  const clear = useCallback(() => setSeconds(0), []);
  return { seconds, start, clear };
}

/**
 * Carga un recurso asincrono y descarta respuestas obsoletas (carreras entre filtros).
 * `deps` dispara recargas; `reload()` fuerza una recarga manual.
 */
export function useResource<T>(load: () => Promise<T>, deps: unknown[]) {
  const [data, setData] = useState<T | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<ApiError | null>(null);
  const [tick, setTick] = useState(0);
  const seq = useRef(0);
  const loadRef = useRef(load);
  loadRef.current = load;

  useEffect(() => {
    const id = ++seq.current;
    setLoading(true);
    loadRef.current()
      .then((result) => {
        if (seq.current !== id) return;
        setData(result);
        setError(null);
      })
      .catch((err: unknown) => {
        if (seq.current !== id) return;
        setError(toApiError(err));
      })
      .finally(() => {
        if (seq.current === id) setLoading(false);
      });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick]);

  const reload = useCallback(() => setTick((t) => t + 1), []);
  return { data, loading, error, reload, setData };
}

// ---------------------------------------------------------------------------
// Toasts
// ---------------------------------------------------------------------------

interface ToastItem {
  id: number;
  message: string;
  tone: 'ok' | 'error' | 'info';
}

const ToastContext = createContext<{ push: (message: string, tone?: ToastItem['tone']) => void } | null>(null);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const nextId = useRef(0);

  const dismiss = useCallback((id: number) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const push = useCallback((message: string, tone: ToastItem['tone'] = 'ok') => {
    const id = ++nextId.current;
    setToasts((prev) => [...prev.slice(-3), { id, message, tone }]);
    window.setTimeout(() => dismiss(id), tone === 'error' ? 6500 : 4500);
  }, [dismiss]);

  return (
    <ToastContext.Provider value={{ push }}>
      {children}
      <div className="toasts" aria-live="polite">
        {toasts.map((toast) => (
          <div key={toast.id} className={`toast toast-${toast.tone}`} role={toast.tone === 'error' ? 'alert' : 'status'}>
            <span className="toast-icon">
              <Icon name={toast.tone === 'ok' ? 'check' : toast.tone === 'error' ? 'alert' : 'info'} size={16} />
            </span>
            <span className="toast-msg">{toast.message}</span>
            <button type="button" className="icon-btn toast-close" onClick={() => dismiss(toast.id)} aria-label="Cerrar aviso">
              <Icon name="close" size={14} />
            </button>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast() {
  const ctx = useContext(ToastContext);
  if (!ctx) throw new Error('useToast debe usarse dentro de <ToastProvider>');
  return ctx;
}

// ---------------------------------------------------------------------------
// Piezas visuales
// ---------------------------------------------------------------------------

export function Loading({ label = 'Cargando' }: { label?: string }) {
  return (
    <div className="loading" role="status" aria-live="polite">
      <span className="loader" aria-hidden="true" />
      <span>{label}…</span>
    </div>
  );
}

export function Stamp({ tone = 'neutral', children, title }: { tone?: string; children: ReactNode; title?: string }) {
  return (
    <span className={`stamp stamp-${tone}`} title={title}>
      {children}
    </span>
  );
}

const PRIORITY_TONE = ['', 'prio-1', 'prio-2', 'prio-3', 'prio-4'];

export function PriorityBars({ value }: { value: number }) {
  const label = PRIORITY_LABEL[value] ?? String(value);
  return (
    <span className={`prio ${PRIORITY_TONE[value] ?? ''}`} title={`Prioridad: ${label}`} aria-label={`Prioridad: ${label}`}>
      <i className="p1" />
      <i className="p2" />
      <i className="p3" />
      <i className="p4" />
      <span className="prio-label">{label}</span>
    </span>
  );
}

interface FieldProps {
  label: string;
  htmlFor?: string;
  error?: string;
  hint?: ReactNode;
  className?: string;
  children: ReactNode;
}

export function Field({ label, htmlFor, error, hint, className, children }: FieldProps) {
  return (
    <div className={`field${className ? ` ${className}` : ''}`}>
      <label className="field-label" htmlFor={htmlFor}>
        {label}
      </label>
      {children}
      {error ? (
        <p className="field-error" role="alert">
          {error}
        </p>
      ) : hint ? (
        <p className="field-hint">{hint}</p>
      ) : null}
    </div>
  );
}

function bannerTitle(err: ApiError): string {
  switch (err.code) {
    case 'FORBIDDEN':
      return 'Sin permiso';
    case 'RATE_LIMITED':
      return 'Demasiadas solicitudes';
    case 'SERVICE_UNAVAILABLE':
      return 'Servicio no disponible';
    case 'INTERNAL_ERROR':
      return 'Error interno';
    case 'NETWORK_ERROR':
      return 'Sin conexión';
    case 'VERSION_CONFLICT':
      return 'Conflicto de versión';
    case 'TENANT_INACTIVE':
      return 'Espacio inactivo';
    default:
      return err.problem.title || 'No se pudo completar la acción';
  }
}

export function ProblemBanner({
  error,
  cooldownSeconds = 0,
  onDismiss,
}: {
  error: unknown;
  cooldownSeconds?: number;
  onDismiss?: () => void;
}) {
  if (!error) return null;
  const err = toApiError(error);
  const showRequestId = (err.isServer || err.isNetwork) && err.requestId;
  return (
    <div className="banner banner-error" role="alert">
      <span className="banner-icon">
        <Icon name="alert" size={18} />
      </span>
      <div className="banner-text">
        <strong>{bannerTitle(err)}</strong>
        <span>{errorMessage(err)}</span>
        {err.status === 429 && cooldownSeconds > 0 ? (
          <span className="banner-meta">Podrás reintentar en {cooldownSeconds} s.</span>
        ) : null}
        {showRequestId ? (
          <span className="banner-meta">
            Referencia para soporte: <code>{err.requestId}</code>
          </span>
        ) : null}
      </div>
      {onDismiss ? (
        <button type="button" className="icon-btn banner-close" onClick={onDismiss} aria-label="Descartar aviso">
          <Icon name="close" size={16} />
        </button>
      ) : null}
    </div>
  );
}

export function InfoBanner({ tone = 'info', title, children }: { tone?: 'info' | 'ok' | 'warn'; title?: string; children: ReactNode }) {
  return (
    <div className={`banner banner-${tone}`} role={tone === 'warn' ? 'alert' : undefined}>
      <span className="banner-icon">
        <Icon name={tone === 'ok' ? 'check' : tone === 'warn' ? 'alert' : 'info'} size={18} />
      </span>
      <div className="banner-text">
        {title ? <strong>{title}</strong> : null}
        <span>{children}</span>
      </div>
    </div>
  );
}

export function EmptyState({
  icon = 'projects',
  title,
  children,
  action,
}: {
  icon?: IconName;
  title: string;
  children?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="empty">
      <span className="empty-icon">
        <Icon name={icon} size={26} />
      </span>
      <h3>{title}</h3>
      {children ? <p>{children}</p> : null}
      {action ? <div className="empty-action">{action}</div> : null}
    </div>
  );
}

export function Pagination({
  total,
  limit,
  offset,
  onChange,
}: {
  total: number;
  limit: number;
  offset: number;
  onChange: (offset: number) => void;
}) {
  if (total <= 0) return null;
  const from = Math.min(offset + 1, total);
  const to = Math.min(offset + limit, total);
  const hasPrev = offset > 0;
  const hasNext = offset + limit < total;
  return (
    <nav className="pagination" aria-label="Paginación">
      <span className="pagination-info">
        Mostrando <strong>{from}</strong>–<strong>{to}</strong> de <strong>{total}</strong>
      </span>
      <div className="pagination-actions">
        <button type="button" className="btn btn-sm btn-outline" disabled={!hasPrev} onClick={() => onChange(Math.max(0, offset - limit))}>
          <Icon name="arrowLeft" size={14} /> Anterior
        </button>
        <button type="button" className="btn btn-sm btn-outline" disabled={!hasNext} onClick={() => onChange(offset + limit)}>
          Siguiente <Icon name="arrowRight" size={14} />
        </button>
      </div>
    </nav>
  );
}

// ---------------------------------------------------------------------------
// Modal y confirmacion
// ---------------------------------------------------------------------------

export function Modal({
  title,
  kicker,
  onClose,
  children,
  footer,
  width = 560,
}: {
  title: string;
  kicker?: string;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
  width?: number;
}) {
  const closeRef = useRef(onClose);
  closeRef.current = onClose;

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') closeRef.current();
    };
    document.addEventListener('keydown', onKeyDown);
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => {
      document.removeEventListener('keydown', onKeyDown);
      document.body.style.overflow = previousOverflow;
    };
  }, []);

  return (
    <div
      className="modal-backdrop"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) closeRef.current();
      }}
    >
      {/* El ancho va por atributo (no style inline): la CSP style-src 'self' bloquea estilos en linea. */}
      <section className="modal" role="dialog" aria-modal="true" aria-label={title} data-width={width}>
        <header className="modal-head">
          <div className="modal-titles">
            {kicker ? <span className="kicker">{kicker}</span> : null}
            <h2 className="modal-title">{title}</h2>
          </div>
          <button type="button" className="icon-btn" onClick={() => closeRef.current()} aria-label="Cerrar diálogo">
            <Icon name="close" size={20} />
          </button>
        </header>
        <div className="modal-body">{children}</div>
        {footer ? <footer className="modal-foot">{footer}</footer> : null}
      </section>
    </div>
  );
}

export function ConfirmDialog({
  title,
  kicker,
  children,
  confirmLabel = 'Confirmar',
  cancelLabel = 'Cancelar',
  tone = 'danger',
  busy = false,
  error = null,
  cooldownSeconds = 0,
  confirmDisabled = false,
  onConfirm,
  onClose,
}: {
  title: string;
  kicker?: string;
  children: ReactNode;
  confirmLabel?: string;
  cancelLabel?: string;
  tone?: 'danger' | 'primary';
  busy?: boolean;
  error?: unknown;
  cooldownSeconds?: number;
  confirmDisabled?: boolean;
  onConfirm: () => void;
  onClose: () => void;
}) {
  return (
    <Modal
      title={title}
      kicker={kicker}
      onClose={busy ? () => undefined : onClose}
      width={480}
      footer={
        <>
          <button type="button" className="btn btn-ghost" onClick={onClose} disabled={busy}>
            {cancelLabel}
          </button>
          <button
            type="button"
            className={`btn ${tone === 'danger' ? 'btn-danger' : 'btn-primary'}`}
            onClick={onConfirm}
            disabled={busy || confirmDisabled || cooldownSeconds > 0}
          >
            {busy ? 'Procesando…' : cooldownSeconds > 0 ? `Espera ${cooldownSeconds} s` : confirmLabel}
          </button>
        </>
      }
    >
      <div className="confirm-body">{children}</div>
      <ProblemBanner error={error} cooldownSeconds={cooldownSeconds} />
    </Modal>
  );
}
