// Tests firebase/database.rules.json on the Firebase emulator, with a
// signed-in test user (what the apps can do) and the emulator's owner
// token (what the backend's service account can do). Nothing real is touched.
//
//   npm run test:rules
//
// Needs Java (the database emulator is a Java program).
const { initializeApp } = require('firebase/app');
const { getAuth, connectAuthEmulator, signInAnonymously } = require('firebase/auth');
const { getDatabase, connectDatabaseEmulator, ref, set, update, remove, get } = require('firebase/database');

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

  // ------------------------------------------------------------------
  // Who may see a booking (QA pass): customers, partners and strangers
  // each signed in as themselves
  // ------------------------------------------------------------------
  const signIn = async (name) => {
    const a = initializeApp({ apiKey: 'fake', projectId: NS, databaseURL: `http://127.0.0.1:9000?ns=${NS}` }, name);
    const au = getAuth(a);
    connectAuthEmulator(au, 'http://127.0.0.1:9099', { disableWarnings: true });
    const d = getDatabase(a);
    connectDatabaseEmulator(d, '127.0.0.1', 9000);
    const cred = await signInAnonymously(au);
    return { db: d, uid: cred.user.uid };
  };
  const can = (fn) => attempt(fn);
  const read = (d, path) => get(ref(d, path));

  const c1 = await signIn('customer-1');
  const c2 = await signIn('customer-2');
  const pa = await signIn('partner-a');
  const pb = await signIn('partner-b');
  // Written only by the backend's service account (app/firebase_rtdb.py)
  await adminPut('partnerOwners/pA', pa.uid);
  await adminPut('partnerOwners/pB', pb.uid);

  // Booking requests: the customer's uid has always been on them
  const request = { status: 'PENDING', partnerId: 'pA', customerFirebaseUid: c1.uid, serviceTitle: 'Plumbing', expiresIn: 105 };
  check('request: the customer sends a request to a partner', await can(() => set(ref(c1.db, 'bookingRequests/pA/r1'), request)));
  check("request: nobody can send one in another customer's name", !(await can(() => set(ref(c2.db, 'bookingRequests/pA/r2'), { ...request }))));
  check("request: another customer can't list a partner's requests", !(await can(() => read(c2.db, 'bookingRequests/pA'))));
  check("request: another customer can't read the request", !(await can(() => read(c2.db, 'bookingRequests/pA/r1'))));
  check("request: another customer can't change or cancel it", !(await can(() => update(ref(c2.db, 'bookingRequests/pA/r1'), { status: 'WITHDRAWN' }))));
  check('request: the partner lists their own requests', await can(() => read(pa.db, 'bookingRequests/pA')));
  check("request: another partner can't list them", !(await can(() => read(pb.db, 'bookingRequests/pA'))));
  check("request: another partner can't read one", !(await can(() => read(pb.db, 'bookingRequests/pA/r1'))));
  check("request: another partner can't accept it", !(await can(() => update(ref(pb.db, 'bookingRequests/pA/r1'), { status: 'ACCEPTED' }))));
  check('request: the partner accepts it', await can(() => update(ref(pa.db, 'bookingRequests/pA/r1'), { status: 'ACCEPTED', acceptedAt: 1 })));
  check('request: the customer reads it and rates the job', await can(() => read(c1.db, 'bookingRequests/pA/r1')) && await can(() => update(ref(c1.db, 'bookingRequests/pA/r1'), { rating: 5 })));
  check("request: the customer's uid on it can't be changed", !(await can(() => update(ref(pa.db, 'bookingRequests/pA/r1'), { customerFirebaseUid: pb.uid }))));
  check("request: a stranger can't plant a request with no customer", !(await can(() => set(ref(c2.db, 'bookingRequests/pA/r3'), { status: 'PENDING', serviceTitle: 'x' }))));

  // Orders made by the updated app carry customerUid
  const order = { orderId: 'o1', partnerId: 'pA', customerUid: c1.uid, currentStep: 1, totalAmount: 520, safetyPin: '' };
  check('order: the customer creates their order', await can(() => set(ref(c1.db, 'orders/o1'), { ...order, safetyPin: '1234' })));
  check("order: nobody can create one in another customer's name", !(await can(() => set(ref(c2.db, 'orders/o2'), { ...order, orderId: 'o2', safetyPin: '1' }))));
  check("order: another customer can't read it", !(await can(() => read(c2.db, 'orders/o1'))));
  check("order: another customer can't change it", !(await can(() => update(ref(c2.db, 'orders/o1'), { totalAmount: 1 }))));
  check("order: another partner can't read it", !(await can(() => read(pb.db, 'orders/o1'))));
  check('order: its partner reads it', await can(() => read(pa.db, 'orders/o1')));
  check('order: its partner updates it (accept, location)', await can(() => update(ref(pa.db, 'orders/o1'), { currentStep: 2, partnerLat: 12.9, partnerLng: 77.5 })));
  check("order: the customer's uid can't be changed or removed", !(await can(() => update(ref(pa.db, 'orders/o1'), { customerUid: pa.uid }))) && !(await can(() => remove(ref(c1.db, 'orders/o1/customerUid')))));
  check("order: it can't be moved to another partner", !(await can(() => update(ref(c1.db, 'orders/o1'), { partnerId: 'pB' }))));
  check('order: a javascript: photo link is refused', !(await can(() => update(ref(pa.db, 'orders/o1'), { repairPhotoUrl: 'javascript:alert(1)' }))));
  check('order: ...and on an extra part', !(await can(() => set(ref(pa.db, 'orders/o1/extraCharges/x1'), { item: 'Valve', amount: 100, photoUrl: 'javascript:alert(1)' }))));
  check('order: a hosted photo link is accepted', await can(() => update(ref(pa.db, 'orders/o1'), { repairPhotoUrl: 'https://api.example.com/photos/1' })));
  check("order: the app's inline photo copy is accepted", await can(() => set(ref(pa.db, 'orders/o1/extraCharges/x2'), { item: 'Pipe', amount: 50, photoUrl: 'data:image/jpeg;base64,AAAA' })));

  // Chats, calls and verifications follow their order
  check('chat: the customer and the partner talk', await can(() => set(ref(c1.db, 'chats/o1/messages/m1'), { text: 'hi', type: 'text' })) && await can(() => read(pa.db, 'chats/o1')));
  check("chat: a stranger can't read or write it", !(await can(() => read(c2.db, 'chats/o1'))) && !(await can(() => set(ref(c2.db, 'chats/o1/messages/m2'), { text: 'x', type: 'text' }))));
  check("call: a stranger can't ring in on it", !(await can(() => set(ref(c2.db, 'calls/o1'), { status: 'ringing', fromName: 'x' }))));
  await adminPut('orderVerifications/o1/arrivalAt', '2026-12-02T10:00:00Z');
  check("verification: the customer sees it, a stranger doesn't", await can(() => read(c1.db, 'orderVerifications/o1')) && !(await can(() => read(c2.db, 'orderVerifications/o1'))));

  // The owner map is the server's
  check('owners: a partner can check their own entry', await can(() => read(pa.db, 'partnerOwners/pA')));
  check("owners: nobody can claim a partner id", !(await can(() => set(ref(c2.db, 'partnerOwners/pZ'), c2.uid))) && !(await can(() => set(ref(pb.db, 'partnerOwners/pA'), pb.uid))));

  // Older apps: orders without customerUid keep working until the switch is off
  check('legacy app: an order with no customerUid still works for now', await can(() => set(ref(c2.db, 'orders/old1'), { orderId: 'old1', partnerId: 'pA', currentStep: 1, totalAmount: 400, safetyPin: '1' })) && await can(() => read(c1.db, 'orders/old1')));
  await adminPut('rulesConfig/legacyClients', false);
  check('legacy app: with the switch off, old orders are closed to strangers', !(await can(() => read(c1.db, 'orders/old1'))) && await can(() => read(pa.db, 'orders/old1')));
  check('legacy app: ...and an order without customerUid is refused', !(await can(() => set(ref(c2.db, 'orders/old2'), { orderId: 'old2', partnerId: 'pA', currentStep: 1, totalAmount: 400, safetyPin: '1' }))));
  await adminPut('rulesConfig/legacyClients', null);

  console.log(`\n${passed} passed, ${failed} failed`);
  process.exit(failed ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(2); });
