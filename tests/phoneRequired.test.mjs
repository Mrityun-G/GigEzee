import assert from 'node:assert/strict';
// Checks who is asked for a mobile number before the app opens.
// Run with: npm test
import { needsPhone } from '../src/lib/phoneRequired.js';
const t = (name, fn) => { fn(); console.log('PASS', name); };

const profile = { id: 'u1', phone: null, account_status: 'ACTIVE' };
const customer = { signedIn: true, role: 'member', profile, activeOrder: { orderId: null } };

t('a customer or partner without a number is asked', () => {
  assert.equal(needsPhone(customer), true);
  assert.equal(needsPhone({ ...customer, role: 'partner' }), true);
  assert.equal(needsPhone({ ...customer, profile: { ...profile, phone: '12345' } }), true);
});
t('one with a number is not', () => {
  assert.equal(needsPhone({ ...customer, profile: { ...profile, phone: '+91 98765 43210' } }), false);
});
t('nor is anyone signed out, or whose profile has not loaded', () => {
  assert.equal(needsPhone({ ...customer, signedIn: false }), false);
  assert.equal(needsPhone({ ...customer, role: 'welcome' }), false);
  assert.equal(needsPhone({ ...customer, profile: { phone: '' } }), false);
});
t('a job under way is never covered', () => {
  assert.equal(needsPhone({ ...customer, activeOrder: { orderId: 'o1' } }), false);
});
t('a suspended account, which could not save one, is not trapped', () => {
  assert.equal(needsPhone({ ...customer, profile: { ...profile, account_status: 'SUSPENDED' } }), false);
});
