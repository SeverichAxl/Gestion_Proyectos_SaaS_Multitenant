import type { ReactNode } from 'react';
import { BlueprintDrawing, LogoMark } from './Icon';

/**
 * Plantilla de las pantallas publicas (acceso, registro, aceptar invitacion):
 * a la izquierda la "lamina" oscura con el plano; a la derecha el formulario sobre papel.
 */
export function AuthLayout({ sheet, children }: { sheet: string; children: ReactNode }) {
  return (
    <div className="auth-shell">
      <aside className="auth-plate">
        <div className="plate-top">
          <div className="plate-brand">
            <LogoMark size={38} />
            <div>
              <span className="plate-name">Plano</span>
              <span className="plate-tag">gestión de proyectos · multi-tenant</span>
            </div>
          </div>
          <span className="plate-sheet">{sheet}</span>
        </div>

        <div className="plate-mid">
          <h1 className="plate-headline">
            Cada proyecto,
            <br />
            en su <em>plano</em>.
          </h1>
          <p className="plate-copy">
            Proyectos, tareas, permisos y auditoría en un solo espacio de trabajo. Cada equipo ve solo lo suyo;
            cada cambio queda registrado.
          </p>
        </div>

        <div className="plate-art">
          <BlueprintDrawing />
        </div>

        <div className="plate-foot">
          <span>LÁMINA A-01 · REV. 1</span>
          <span>ESCALA 1:1 · PAPEL 120 g</span>
          <span>PLANO · MVP</span>
        </div>
      </aside>

      <main className="auth-main">
        <div className="auth-card">{children}</div>
      </main>
    </div>
  );
}
