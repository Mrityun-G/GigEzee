import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

const page = (file) => fileURLToPath(new URL(file, import.meta.url));

// https://vitejs.dev/config/
export default defineConfig({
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
});
