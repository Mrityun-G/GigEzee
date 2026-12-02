// Tests firebase/database.rules.json on the Firebase emulator, with a
// signed-in test user (what the apps can do) and the emulator's owner
// token (what the backend's service account can do). Nothing real is touched.
//
//   npm run test:rules
//
// Needs Java (the database emulator is a Java program).
const { initializeApp } = require('firebase/app');
const { getAuth, connectAuthEmulator, signInAnonymously } = require('firebase/auth');
const { getDatabase, connectDatabaseEmulator, ref, set, update, remove } = require('firebase/database');

const NS = 'demo-gigezee-default-rtdb';
let passed = 0, failed = 0;
const check = (name, ok, info = '') => { ok ? passed++ : failed++; console.log(`${ok ? 'PASS' : 'FAIL'} ${name}${ok ? '' : ` | ${info}`}`); };
const attempt = async (fn) => { try { await fn(); return true; } catch (e) { return false; } };
const adminPut = async (path, value) => {
  const r = await fetch(`http://127.0.0.1:9000/${path}.json?ns=${NS}`, { method: 'PUT', headers: { Authorization: 'Bearer owner' }, body: JSON.stringify(value) });
  if (!r.ok) throw new Error(await r.text());
};

(async () => {
  const app = initializeApp({ apiKey: 'fake', projectId: NS, databaseURL: `http://127.0.0.1:9000?ns=${NS}` });
  const auth = getAuth(app);
  connectAuthEmulator(auth, 'http://127.0.0.1:9099', { disableWarnings: true });
  const db = getDatabase(app);
  connectDatabaseEmulator(db, '127.0.0.1', 9000);
  await signInAnonymously(auth);

  // Old-style order: the phones drive it, exactly as before
  check('legacy: create order', await attempt(() => set(ref(db, 'orders/legacy1'), { orderId: 'legacy1', currentStep: 1, safetyPin: '1234', totalAmount: 500 })));
  check('legacy: start work from the phone', await attempt(() => update(ref(db, 'orders/legacy1'), { currentStep: 4, serviceStatus: 'in_progress', completionOtp: '5678' })));
  check('legacy: complete from the phone', await attempt(() => update(ref(db, 'orders/legacy1'), { currentStep: 5, bookingStatus: 'COMPLETED' })));
  check('legacy: payment update still works', await attempt(() => update(ref(db, 'orders/legacy1'), { paymentStatus: 'PAID', totalPaid: 500 })));

  // Server-code order
  check('server: create order', await attempt(() => set(ref(db, 'orders/srv1'), { orderId: 'srv1', otpMode: 'server', currentStep: 1, totalAmount: 500 })));
  check('server: accept (step 3) from the phone', await attempt(() => update(ref(db, 'orders/srv1'), { currentStep: 3, bookingStatus: 'ACCEPTED' })));
  check('server: other fields still writable', await attempt(() => update(ref(db, 'orders/srv1'), { partnerLat: 13.08, partnerLng: 80.21, etaMinutes: 4 })));
  check('server: phone cannot start work itself', !(await attempt(() => update(ref(db, 'orders/srv1'), { currentStep: 4, serviceStatus: 'in_progress' }))));
  check('server: phone cannot write a verification', !(await attempt(() => set(ref(db, 'orderVerifications/srv1/startedAt'), 'now'))));
  check('server: phone cannot forge verified/ on the order to get through', !(await attempt(() => update(ref(db, 'orders/srv1'), { 'verified/startedAt': 'x', currentStep: 4 }))));
  check('server: phone cannot switch the order to app codes', !(await attempt(() => update(ref(db, 'orders/srv1'), { otpMode: 'app' }))));
  await adminPut('orderVerifications/srv1/startedAt', '2026-12-02T10:00:00Z');
  check('server: after the server verifies the start, step 4 is allowed', await attempt(() => update(ref(db, 'orders/srv1'), { currentStep: 4 })));
  check('server: phone cannot complete itself', !(await attempt(() => update(ref(db, 'orders/srv1'), { currentStep: 5, bookingStatus: 'COMPLETED' }))));
  await adminPut('orderVerifications/srv1/completionAt', '2026-12-02T11:00:00Z');
  check('server: after the server verifies completion, step 5 is allowed', await attempt(() => update(ref(db, 'orders/srv1'), { currentStep: 5, paymentStatus: 'PAID' })));
  check('server: a new order cannot be created already started', !(await attempt(() => set(ref(db, 'orders/srv2'), { orderId: 'srv2', otpMode: 'server', currentStep: 4 }))));

  // Known gap: deleting otpMode
  await set(ref(db, 'orders/srv3'), { orderId: 'srv3', otpMode: 'server', currentStep: 3 });
  const removed = await attempt(() => remove(ref(db, 'orders/srv3/otpMode')));
  const thenStarted = removed && await attempt(() => update(ref(db, 'orders/srv3'), { currentStep: 4 }));
  check('server: phone cannot remove the server-code marker', !removed, 'removal allowed');
  check('server: ...so it cannot slip past the start check', !thenStarted);
  check('server: a whole order can still be removed (cancelled requests)', await attempt(() => remove(ref(db, 'orders/srv3'))));
  check('legacy: a legacy order can still gain no marker and be removed', await attempt(() => remove(ref(db, 'orders/legacy1'))));

  console.log(`\n${passed} passed, ${failed} failed`);
  process.exit(failed ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(2); });
