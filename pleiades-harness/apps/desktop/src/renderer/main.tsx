import React from 'react';
import { createRoot } from 'react-dom/client';
// Identidade "Observatório": uma superfamília só, nas três larguras (ver theme.css).
// Sans é variável (cobre os pesos 350-650 que o app usa); Condensed e Mono são
// estáticos, então importamos só os pesos realmente referenciados.
import '@fontsource-variable/ibm-plex-sans';
import '@fontsource/ibm-plex-sans-condensed/600.css';
import '@fontsource/ibm-plex-sans-condensed/700.css';
import '@fontsource/ibm-plex-mono/400.css';
import '@fontsource/ibm-plex-mono/500.css';
import '@fontsource/ibm-plex-mono/600.css';
import './styles/theme.css';
import './styles/app.css';
import { App } from './App';
import { AppProvider } from './store';
import { AppErrorBoundary } from './components/AppErrorBoundary';

createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <AppErrorBoundary>
      <AppProvider>
        <App />
      </AppProvider>
    </AppErrorBoundary>
  </React.StrictMode>,
);
