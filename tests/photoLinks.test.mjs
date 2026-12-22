import assert from 'node:assert/strict';
// Checks that job photos saved with an old server's address open from the
// current one. Run with: npm test
import { onCurrentServer } from '../src/lib/photoLinks.js';

const NOW = 'https://api.example';
const PHOTO = '/photos/0f8fad5b-d9cb-469f-a165-70867728950e';
const same = (url) => assert.equal(onCurrentServer(url, NOW), url);

for (const old of ['https://koodam-api.onrender.com', 'https://gigezee-api-x-ts.a.run.app', 'http://127.0.0.1:8000', NOW]) {
  assert.equal(onCurrentServer(old + PHOTO, NOW), NOW + PHOTO);
}
console.log('PASS a job photo opens from the current server');

same('https://firebasestorage.googleapis.com/v0/b/x/o/repairPhotos%2F1.jpg?alt=media');
same('https://x.supabase.co/storage/v1/object/public/profile-photos/a.jpg');
same(`https://elsewhere.example/a${PHOTO}`);
same(`https://elsewhere.example${PHOTO}/more`);
same('data:image/jpeg;base64,AAAA');
same('javascript:alert(1)');
same('');
same(null);
console.log('PASS any other link is left alone');
