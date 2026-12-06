import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

const page = (file) => fileURLToPath(new URL(file, import.meta.url));

// Debug logging (console.log/info/debug) prints whole bookings: customer
// names, phone numbers and addresses. Anyone holding the phone, or a
// browser extension, can read the console, so built apps drop those calls
// (security audit, 6 Dec 2026). Warnings and errors stay; the dev server
// keeps everything.
const dropDebugLogging = (command) =>
  command === 'build'
    ? { pure: ['console.log', 'console.info', 'console.debug'] }
    : undefined;

// https://vitejs.dev/config/
export default defineConfig(({ command }) => ({
  esbuild: dropDebugLogging(command),
  plugins: [react()],
  server:
  {
    port: 5173,
    host: true
  },
  build: {
    rollupOptions: {
      // Two pages: the customer and partner app (index.html, also /partner)
      // and the staff dashboard (admin.html, served at /admin). They share
      // the library chunks below but nothing else, so the dashboard adds
      // nothing to what a customer downloads.
      input: {
        main: page('./index.html'),
        admin: page('./admin.html')
      },
      output: {
        // Keep the big libraries in their own files. They change far less
        // often than our screens, so a returning visitor re-downloads only
        // what we actually changed. Leaflet lands here too, but nothing in
        // the first paint imports it, so it only arrives with a map screen.
        manualChunks: {
          react: ['react', 'react-dom', 'react/jsx-runtime', 'react-dom/client'],
          firebase: [
            'firebase/app',
            'firebase/auth',
            'firebase/database',
            'firebase/storage'
          ],
          map: ['leaflet', 'react-leaflet'],
          supabase: ['@supabase/supabase-js']
        }
      }
    }
  }
}));
