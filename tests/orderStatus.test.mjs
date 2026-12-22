import assert from 'node:assert/strict';
// Checks what each app shows once a partner arrives or a job is cancelled.
// Run with: npm test
import { isClosedBooking, isPartnerAtDoor, wasJobCancelled } from '../src/lib/orderStatus.js';
const t = (name, fn) => { fn(); console.log('PASS', name); };

const onTheWay = { bookingStatus: 'ACCEPTED', currentStep: 3 };
const atDoor = { ...onTheWay, verified: { arrivalAt: '2026-12-22T13:36:00Z' } };

t('on the way until the arrival code is accepted', () => {
  assert.equal(isPartnerAtDoor(onTheWay), false);
  assert.equal(isPartnerAtDoor({ ...onTheWay, arrivalRequestedAt: '2026-12-22T13:35:00Z' }), false);
});
t('arrived once the code is accepted', () => assert.equal(isPartnerAtDoor(atDoor), true));
t('not "arrived" any more once work starts', () => assert.equal(isPartnerAtDoor({ ...atDoor, currentStep: 4 }), false));
t('no order is not an arrival', () => assert.equal(isPartnerAtDoor(undefined), false));
t('a cancelled job is closed, a finished one is not', () => {
  assert.equal(isClosedBooking({ bookingStatus: 'CANCELLED' }), true);
  assert.equal(isClosedBooking({ bookingStatus: 'COMPLETED' }), false);
  assert.equal(isClosedBooking(atDoor), false);
});
t('the partner is told once when an open job is cancelled', () => {
  const cancelled = { ...atDoor, bookingStatus: 'CANCELLED' };
  assert.equal(wasJobCancelled(atDoor, cancelled), true);
  assert.equal(wasJobCancelled(cancelled, cancelled), false);
  assert.equal(wasJobCancelled(null, cancelled), false);
});
