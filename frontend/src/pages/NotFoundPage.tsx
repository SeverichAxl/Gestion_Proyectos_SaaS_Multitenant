import { Link, useLocation } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext';
import { Icon, LogoMark } from '../components/Icon';
import { useDocumentTitle } from '../components/ui';

export function NotFoundPage() {
  useDocumentTitle('Página no encontrada');
  const { status } = useAuth();
  const location = useLocation();
  const home = status === 'authed' ? '/projects' : '/login';

  return (
    <div className="notfound grid-bg">
      <div className="notfound-card sheet">
        <div className="sheet-head">
          <span className="mono-id">ERR-404</span>
          <span className="sheet-idx">LÁMINA FUERA DE ÍNDICE</span>
        </div>
        <div className="notfound-body">
          <LogoMark size={44} />
          <span className="kicker">Error 404</span>
          <h1 className="display">Este plano no existe</h1>
          <p className="page-sub">
            La dirección <code className="notfound-path">{location.pathname}</code> no corresponde a ninguna pantalla de
            Plano. Puede que el enlace esté mal escrito o que la lámina se haya movido.
          </p>
          <Link to={home} className="btn btn-primary btn-lg">
            <Icon name="arrowLeft" size={16} /> {status === 'authed' ? 'Volver a proyectos' : 'Ir a iniciar sesión'}
          </Link>
        </div>
      </div>
    </div>
  );
}
