import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';

// Tipografias empaquetadas (sin CDN externo: la CSP no necesita abrir fuentes a terceros).
import '@fontsource-variable/bricolage-grotesque/wght.css';
import '@fontsource/ibm-plex-sans/latin-400.css';
import '@fontsource/ibm-plex-sans/latin-500.css';
import '@fontsource/ibm-plex-sans/latin-600.css';
import '@fontsource/ibm-plex-mono/latin-400.css';
import '@fontsource/ibm-plex-mono/latin-500.css';
import './styles/base.css';
import './styles/overlays.css';
import './styles/auth.css';
import './styles/shell.css';
import './styles/projects.css';
import './styles/people.css';
import './styles/workspace.css';

import App from './App';

createRoot(document.getElementById('root') as HTMLElement).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
