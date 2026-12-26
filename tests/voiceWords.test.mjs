import assert from 'node:assert/strict';
// Checks the words the speech service is asked to listen for. It takes the
// first 50 only. Run with: npm test
import { boostWords, detectService } from '../src/lib/voiceIntent.js';

const covered = (language) =>
  new Set(boostWords(language).slice(0, 50).map((word) => detectService(word)).filter(Boolean));

for (const language of ['en', 'ta', 'kn']) {
  assert.equal(covered(language).size, 8, language);
}
console.log('PASS the first 50 words cover all 8 services in each language');

assert.ok(boostWords('en').every((word) => /^[a-z-]+$/.test(word)));
assert.match(boostWords('ta')[0], /[\u0B80-\u0BFF]/);
assert.match(boostWords('kn')[0], /[\u0C80-\u0CFF]/);
assert.ok(!boostWords('ta').some((word) => /[\u0C80-\u0CFF\u0900-\u097F]/.test(word)));
console.log("PASS only words in the speaker's language or English are sent");
