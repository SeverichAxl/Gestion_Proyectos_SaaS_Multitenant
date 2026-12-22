import type { ReactNode } from 'react';

const PATHS = {
  projects: (
    <>
      <path d="M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4z" />
      <path d="M17 14v6M14 17h6" />
    </>
  ),
  tasks: (
    <>
      <path d="M9.5 6H20M9.5 12H20M9.5 18H20" />
      <path d="M3.5 6l1.6 1.6L7.8 4.8M3.5 12l1.6 1.6 2.7-2.8M3.5 18l1.6 1.6 2.7-2.8" />
    </>
  ),
  members: (
    <>
      <circle cx="9" cy="8" r="3.2" />
      <path d="M3 20c0-3.3 2.7-5.5 6-5.5s6 2.2 6 5.5" />
      <path d="M16 5.2a3.2 3.2 0 0 1 0 5.6M18.5 20c0-2.6-1-4.3-2.7-5.2" />
    </>
  ),
  invitations: (
    <>
      <rect x="3" y="5" width="18" height="14" rx="1.5" />
      <path d="M3.5 6.5L12 13l8.5-6.5" />
    </>
  ),
  audit: (
    <>
      <path d="M6 3h9l4 4v14H6z" />
      <path d="M15 3v4h4M9.5 12h6M9.5 16h6M9.5 8h2" />
    </>
  ),
  workspace: (
    <>
      <path d="M4 21V8l8-5 8 5v13" />
      <path d="M9 21v-6h6v6M9 11h.01M15 11h.01" />
    </>
  ),
  logout: <path d="M10 4H5v16h5M14 8l4 4-4 4M18 12H9" />,
  lock: (
    <>
      <rect x="5" y="11" width="14" height="9" rx="1.5" />
      <path d="M8 11V8a4 4 0 0 1 8 0v3M12 15v2" />
    </>
  ),
  plus: <path d="M12 5v14M5 12h14" />,
  search: (
    <>
      <circle cx="11" cy="11" r="6.5" />
      <path d="M15.8 15.8L20.5 20.5" />
    </>
  ),
  close: <path d="M6 6l12 12M18 6L6 18" />,
  menu: <path d="M4 7h16M4 12h16M4 17h16" />,
  edit: (
    <>
      <path d="M4 20h4L19 9l-4-4L4 16z" />
      <path d="M13.5 6.5l4 4" />
    </>
  ),
  trash: <path d="M4 7h16M9 7V4h6v3M6.5 7l1 13h9l1-13M10 11v5M14 11v5" />,
  refresh: <path d="M20 11a8 8 0 0 0-14.5-4.5L4 8M4 4v4h4M4 13a8 8 0 0 0 14.5 4.5L20 16M20 20v-4h-4" />,
  arrowLeft: <path d="M19 12H5M11 6l-6 6 6 6" />,
  arrowRight: <path d="M5 12h14M13 6l6 6-6 6" />,
  chevronRight: <path d="M9 6l6 6-6 6" />,
  alert: (
    <>
      <path d="M12 4l9 16H3z" />
      <path d="M12 10v4M12 17h.01" />
    </>
  ),
  check: <path d="M4 12.5l5 5L20 6.5" />,
  info: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 11v6M12 7.5h.01" />
    </>
  ),
  user: (
    <>
      <circle cx="12" cy="8" r="4" />
      <path d="M4 21c0-4 3.6-6.5 8-6.5s8 2.5 8 6.5" />
    </>
  ),
  shield: <path d="M12 3l8 3v6c0 4.5-3.4 8-8 9-4.6-1-8-4.5-8-9V6z" />,
  clock: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 7v5l3 2" />
    </>
  ),
  external: <path d="M14 4h6v6M20 4l-9 9M18 14v5H5V6h5" />,
  conflict: (
    <>
      <path d="M5 4v7a4 4 0 0 0 4 4h10" />
      <path d="M15 11l4 4-4 4M19 4v6" />
    </>
  ),
} satisfies Record<string, ReactNode>;

export type IconName = keyof typeof PATHS;

export function Icon({ name, size = 18, strokeWidth = 1.7 }: { name: IconName; size?: number; strokeWidth?: number }) {
  return (
    <svg
      className="icon"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={strokeWidth}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      {PATHS[name]}
    </svg>
  );
}

/** Marca de Plano: una escuadra de dibujo con la esquina en amarillo de señal. */
export function LogoMark({ size = 30 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true" focusable="false">
      <rect x="1.5" y="1.5" width="29" height="29" rx="2" fill="#132019" stroke="currentColor" strokeWidth="1.5" />
      <path d="M8 24V9h10.5L22 12.5V24" fill="none" stroke="#f2efe6" strokeWidth="2" strokeLinejoin="round" />
      <path d="M18.5 9v3.5H22" fill="none" stroke="#f2efe6" strokeWidth="2" strokeLinejoin="round" />
      <rect x="11.5" y="17" width="10" height="4" fill="#f2dd45" />
      <path d="M11.5 12.5h3.5" stroke="#5478ff" strokeWidth="2" strokeLinecap="square" />
    </svg>
  );
}

/** Ilustracion decorativa de plano arquitectonico para las pantallas de acceso. */
export function BlueprintDrawing() {
  return (
    <svg className="blueprint" viewBox="0 0 520 420" fill="none" aria-hidden="true" focusable="false">
      {/* retícula */}
      <g stroke="currentColor" strokeOpacity="0.12" strokeWidth="1">
        {Array.from({ length: 13 }, (_, i) => (
          <line key={`v${i}`} x1={i * 40 + 20} y1="0" x2={i * 40 + 20} y2="420" />
        ))}
        {Array.from({ length: 11 }, (_, i) => (
          <line key={`h${i}`} x1="0" y1={i * 40 + 10} x2="520" y2={i * 40 + 10} />
        ))}
      </g>
      {/* planta */}
      <g stroke="currentColor" strokeWidth="2.2" strokeLinejoin="round">
        <rect x="96" y="96" width="300" height="236" />
        <path d="M246 96v236M96 226h92M318 332V226h78" />
        <path d="M188 226a58 58 0 0 1-58-58" strokeDasharray="4 5" strokeWidth="1.6" />
        <rect x="120" y="122" width="100" height="52" />
        <rect x="346" y="252" width="28" height="24" />
        <path d="M246 276h72M246 288h72" strokeWidth="1.2" strokeOpacity="0.6" />
      </g>
      {/* cota horizontal */}
      <g stroke="currentColor" strokeWidth="1.4">
        <path d="M96 62h300M96 52v20M396 52v20M96 62l10-4M96 62l10 4M396 62l-10-4M396 62l-10 4" />
      </g>
      <text x="246" y="52" fill="currentColor" fontFamily="IBM Plex Mono, monospace" fontSize="11" letterSpacing="2" textAnchor="middle">12 000</text>
      {/* cota vertical */}
      <g stroke="currentColor" strokeWidth="1.4">
        <path d="M446 96v236M436 96h20M436 332h20M446 96l-4 10M446 96l4 10M446 332l-4-10M446 332l4-10" />
      </g>
      <text x="466" y="218" fill="currentColor" fontFamily="IBM Plex Mono, monospace" fontSize="11" letterSpacing="2" textAnchor="middle" transform="rotate(90 466 218)">9 400</text>
      {/* bloque de senal */}
      <rect x="60" y="332" width="36" height="36" fill="#f2dd45" />
      <path d="M60 332l-14 14v-14zM96 368l14-14v14z" fill="#2340d6" />
      {/* norte */}
      <g stroke="currentColor" strokeWidth="1.6">
        <circle cx="440" cy="338" r="24" />
        <path d="M440 322l7 26-7-7-7 7z" fill="#f2dd45" stroke="currentColor" />
      </g>
      <text x="440" y="378" fill="currentColor" fontFamily="IBM Plex Mono, monospace" fontSize="10" letterSpacing="2" textAnchor="middle">NORTE</text>
      {/* etiquetas */}
      <g fill="currentColor" fontFamily="IBM Plex Mono, monospace" fontSize="10.5" letterSpacing="1.6">
        <text x="104" y="88">A · ESTUDIO</text>
        <text x="254" y="120">B · TALLER</text>
        <text x="254" y="252">C · ARCHIVO</text>
        <text x="86" y="398">PLANO 01 · ESCALA 1:100</text>
      </g>
    </svg>
  );
}
