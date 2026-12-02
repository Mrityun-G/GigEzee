import React from 'react';
import ReactDOM from 'react-dom/client';
import AdminApp from './AdminApp';
import './admin.css';

// Once the portal has its own address (VITE_ADMIN_PORTAL_URL), /admin on the
// customer app's domain sends staff there instead of signing in here
const PORTAL_URL = (import.meta.env.VITE_ADMIN_PORTAL_URL || '').trim();

const portalOrigin = (() => {
  try {
    return PORTAL_URL ? new URL(PORTAL_URL).origin : null;
  } catch {
    return null;
  }
})();

if (portalOrigin && portalOrigin !== window.location.origin) {
  window.location.replace(`${PORTAL_URL.replace(/\/$/, '')}/${window.location.hash}`);
} else {
  ReactDOM.createRoot(document.getElementById('admin-root')).render(
    <React.StrictMode>
      <AdminApp />
    </React.StrictMode>
  );
}
