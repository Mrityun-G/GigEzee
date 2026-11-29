import { getApps, initializeApp } from 'firebase/app';
import { getAuth } from 'firebase/auth';

// The dashboard signs in to the same Firebase project as the apps, but
// under its own name, so a staff member's dashboard login never mixes with
// a customer or partner login in the same browser (see lib/firebase.js for
// how the two apps do the same).
const firebaseConfig = {
  apiKey: import.meta.env.VITE_FIREBASE_API_KEY,
  authDomain: import.meta.env.VITE_FIREBASE_AUTH_DOMAIN,
  databaseURL: import.meta.env.VITE_FIREBASE_DATABASE_URL,
  projectId: import.meta.env.VITE_FIREBASE_PROJECT_ID,
  storageBucket: import.meta.env.VITE_FIREBASE_STORAGE_BUCKET,
  messagingSenderId: import.meta.env.VITE_FIREBASE_MESSAGING_SENDER_ID,
  appId: import.meta.env.VITE_FIREBASE_APP_ID
};

export const isFirebaseConfigured = Boolean(
  firebaseConfig.apiKey && firebaseConfig.authDomain && firebaseConfig.projectId
);

// Local demo only (npm run dev with VITE_ADMIN_DEMO=1, against
// backend/tests/dev_admin_demo.py, which accepts this fake sign-in).
// import.meta.env.DEV is false in every build, so this is always false in
// production - and the real backend checks every token anyway.
export const DEMO = import.meta.env.DEV && import.meta.env.VITE_ADMIN_DEMO === '1';

const APP_NAME = 'gigezee-admin';

const adminApp = isFirebaseConfigured
  ? getApps().find((app) => app.name === APP_NAME) || initializeApp(firebaseConfig, APP_NAME)
  : null;

export const adminAuth = adminApp ? getAuth(adminApp) : null;
