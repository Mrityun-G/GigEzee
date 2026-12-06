import { existsSync, renameSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

const page = (file) => fileURLToPath(new URL(file, import.meta.url));

// The admin portal is its own website: its page is served at "/" both in
// development and once built, never the customer app's index.html.
const adminAtRoot = {
  name: 'gigezee-admin-at-root',

  // npm run dev:admin -> http://localhost:5174/ opens the portal
  configureServer(server) {
    server.middlewares.use((request, _response, next) => {
      const path = (request.url || '/').split('?')[0];
      const isPage = request.method === 'GET'
        && !path.startsWith('/@')
        && !path.startsWith('/src/')
        && !path.startsWith('/node_modules/')
        && !/\.[a-z0-9]+$/i.test(path);

      if (isPage) request.url = '/admin.html';

      next();
    });
  },

  // npm run build:admin -> admin-portal/dist/index.html, so any static
  // host serves the portal at the root of its own domain
  closeBundle() {
    const built = page('./admin-portal/dist/admin.html');

    if (existsSync(built)) renameSync(built, page('./admin-portal/dist/index.html'));
  }
};

// The admin portal on its own, for its own Vercel project and domain
// (e.g. admin-gigezee.vercel.app). Same source as /admin in the customer
// app (src/admin), built without any customer or partner screens.
//
//   npm run dev:admin     ->   http://localhost:5174/
//   npm run build:admin   ->   admin-portal/dist
//
// admin-portal/vercel.json deploys that folder; see docs/ADMIN-PORTAL.md.
// Built portals drop console.log/info/debug, like the customer app
// (vite.config.js): debug output can carry staff and customer details.
const dropDebugLogging = (command) =>
  command === 'build'
    ? { pure: ['console.log', 'console.info', 'console.debug'] }
    : undefined;

export default defineConfig(({ command }) => ({
  esbuild: dropDebugLogging(command),
  plugins: [react(), adminAtRoot],
  server: { port: 5174, host: true },
  // Its own dependency cache, apart from the customer app's
  // (node_modules/.vite). Two dev servers sharing one cache invalidate each
  // other's files ("504 Outdated Optimize Dep", a blank page). The browser
  // tests run two portals at once and give each its own folder.
  cacheDir: process.env.GIGEZEE_VITE_CACHE_DIR || 'node_modules/.vite-admin',
  build: {
    outDir: page('./admin-portal/dist'),
    emptyOutDir: true,
    rollupOptions: {
      input: { admin: page('./admin.html') },
      output: {
        manualChunks: {
          react: ['react', 'react-dom', 'react/jsx-runtime', 'react-dom/client'],
          firebase: ['firebase/app', 'firebase/auth']
        }
      }
    }
  }
}));
