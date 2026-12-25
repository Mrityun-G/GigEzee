// The app translates text it finds word for word in translations.js, so an
// FAQ answer reworded without a new translation silently shows in English.
// Checks the recently reworded answers in Tamil and Kannada.
// Run with: npm test
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

globalThis.window = globalThis;

const { translateText } = await import('../src/lib/translations.js');

const QUESTIONS = [
  'How do I book a helper?',
  'What is the Safety PIN for?',
  'How do I cancel or reschedule a booking?',
  'As a partner, how much do I earn from a job?',
  'How do I become a Service Partner?'
];

const read = (path) => readFileSync(new URL(path, import.meta.url), 'utf8');
const backend = read('../backend/app/app_config.py');
const screen = read('../src/screens/FAQScreen.jsx');

// The quoted answer on the line after a question
const answerIn = (source, question) => {
  const line = source.slice(source.indexOf(question)).split('\n')[1].trim();
  const text = line.match(/^"?a"?: (["'`])(.*)\1$/)?.[2];
  assert.ok(text, `no answer found for: ${question}`);
  return text;
};

const withFees = (text, commission, trustFee) =>
  text
    .replace(/\$?\{(commission_percent|commissionPercent)\}/, commission)
    .replace(/\$?\{(trust_fee|trustFee)\}/, trustFee);

const t = (name, fn) => { fn(); console.log('PASS', name); };

t('the app and the server start with the same answers', () => {
  for (const question of QUESTIONS) {
    assert.equal(
      withFees(answerIn(screen, question), 10, 20),
      withFees(answerIn(backend, question), 10, 20)
    );
  }
});

t('each answer is translated into Tamil and Kannada', () => {
  const scripts = { ta: /[\u0B80-\u0BFF]/, kn: /[\u0C80-\u0CFF]/ };

  for (const question of QUESTIONS) {
    for (const [language, script] of Object.entries(scripts)) {
      const shown = translateText(withFees(answerIn(backend, question), 10, 20), language);
      assert.match(shown || '', script, `${language}: ${question}`);
    }
  }
});

t('the earnings answer stays translated when staff change the fees', () => {
  const answer = withFees(answerIn(backend, 'As a partner, how much do I earn from a job?'), 12.5, 35);

  for (const language of ['ta', 'kn']) {
    const shown = translateText(answer, language);
    assert.ok(shown?.includes('12.5%') && shown.includes('₹35'), language);
  }
});
