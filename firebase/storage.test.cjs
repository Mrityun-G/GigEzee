// Tests firebase/storage.rules on the Firebase Storage emulator, with
// signed-in test users (what the apps can do). Nothing real is touched.
//
//   npm run test:rules        (runs this after rules.test.cjs)
//
// Needs Java (the emulators are Java programs).
const { initializeApp } = require('firebase/app');
const { getAuth, connectAuthEmulator, signInAnonymously } = require('firebase/auth');
const { getStorage, connectStorageEmulator, ref, uploadBytes, getBytes, deleteObject, listAll } = require('firebase/storage');

const BUCKET = 'demo-gigezee.appspot.com';
let passed = 0, failed = 0;
const check = (name, ok, info = '') => { ok ? passed++ : failed++; console.log(`${ok ? 'PASS' : 'FAIL'} ${name}${ok ? '' : ` | ${info}`}`); };
const can = async (fn) => { try { await fn(); return true; } catch (e) { return false; } };

// Smallest real files of each kind (the rules check the declared type)
const JPEG = new Uint8Array([0xff, 0xd8, 0xff, 0xe0, 0, 16, 0x4a, 0x46, 0x49, 0x46, 0, 1]);
const SVG = new TextEncoder().encode('<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>');
const MP4 = new Uint8Array([0, 0, 0, 24, 0x66, 0x74, 0x79, 0x70, 0x6d, 0x70, 0x34, 0x32]);

const signIn = async (name) => {
  const app = initializeApp({ apiKey: 'fake', projectId: 'demo-gigezee', storageBucket: BUCKET }, name);
  const auth = getAuth(app);
  connectAuthEmulator(auth, 'http://127.0.0.1:9099', { disableWarnings: true });
  const storage = getStorage(app);
  connectStorageEmulator(storage, '127.0.0.1', 9199);
  if (name !== 'anonymous-visitor') await signInAnonymously(auth);
  return { storage, uid: auth.currentUser?.uid };
};

(async () => {
  const partner = await signIn('partner');
  const stranger = await signIn('stranger');
  const visitor = await signIn('anonymous-visitor');

  // Job photos (src/lib/repairPhoto.js): repairPhotos/<order>/<label>-<time>.jpg
  const photo = (s, name = 'repair-1.jpg') => ref(s.storage, `repairPhotos/o1/${name}`);
  check('photo: the partner uploads a job photo', await can(() => uploadBytes(photo(partner), JPEG, { contentType: 'image/jpeg' })));
  check('photo: a signed-in user can view it', await can(() => getBytes(photo(stranger))));
  check("photo: someone who isn't signed in can't", !(await can(() => getBytes(photo(visitor)))));
  check("photo: an order's photos can't be listed, even signed in", !(await can(() => listAll(ref(stranger.storage, 'repairPhotos/o1')))) && !(await can(() => listAll(ref(partner.storage, 'repairPhotos')))));
  check("photo: nobody can overwrite it (evidence can't be swapped)", !(await can(() => uploadBytes(photo(stranger), JPEG, { contentType: 'image/jpeg' }))) && !(await can(() => uploadBytes(photo(partner), JPEG, { contentType: 'image/jpeg' }))));
  check("photo: nobody can delete it", !(await can(() => deleteObject(photo(stranger)))) && !(await can(() => deleteObject(photo(partner)))));
  check('photo: an SVG "image" is refused', !(await can(() => uploadBytes(photo(partner, 'x.svg'), SVG, { contentType: 'image/svg+xml' }))));
  check('photo: a non-image is refused', !(await can(() => uploadBytes(photo(partner, 'x.html'), SVG, { contentType: 'text/html' }))));
  check('photo: PNG and WebP are still accepted', await can(() => uploadBytes(photo(partner, 'part-2.png'), JPEG, { contentType: 'image/png' })) && await can(() => uploadBytes(photo(partner, 'part-3.webp'), JPEG, { contentType: 'image/webp' })));
  check("photo: someone who isn't signed in can't upload", !(await can(() => uploadBytes(photo(visitor, 'v.jpg'), JPEG, { contentType: 'image/jpeg' }))));

  // Chat clips (src/lib/chatVideo.js): chatVideos/<order key>/<time>.<ext>
  const clip = (s, name = '1.mp4') => ref(s.storage, `chatVideos/o1/${name}`);
  check('video: a chat clip uploads', await can(() => uploadBytes(clip(partner), MP4, { contentType: 'video/mp4' })));
  check('video: it plays for a signed-in user', await can(() => getBytes(clip(stranger))));
  check("video: an order's clips can't be listed", !(await can(() => listAll(ref(stranger.storage, 'chatVideos/o1')))));
  check("video: nobody can overwrite or delete it", !(await can(() => uploadBytes(clip(stranger), MP4, { contentType: 'video/mp4' }))) && !(await can(() => deleteObject(clip(partner)))));
  check('video: a non-video is refused', !(await can(() => uploadBytes(clip(partner, 'x.svg'), SVG, { contentType: 'image/svg+xml' }))));

  // KYC scans: the owner only
  const doc = (s, uid) => ref(s.storage, `partnerDocuments/${uid}/aadhaar.jpg`);
  check('kyc: the partner uploads their own scan', await can(() => uploadBytes(doc(partner, partner.uid), JPEG, { contentType: 'image/jpeg' })));
  check("kyc: nobody else can read or replace it", !(await can(() => getBytes(doc(stranger, partner.uid)))) && !(await can(() => uploadBytes(doc(stranger, partner.uid), JPEG, { contentType: 'image/jpeg' }))));

  // Everything else is shut
  check('other: any other path is refused', !(await can(() => uploadBytes(ref(partner.storage, 'public/x.jpg'), JPEG, { contentType: 'image/jpeg' }))));

  console.log(`\n${passed} passed, ${failed} failed`);
  process.exit(failed ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(2); });
