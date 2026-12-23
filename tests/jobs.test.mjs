import assert from 'node:assert/strict';
// Checks the list of jobs customers pick from, and the requests sent to
// every partner nearby.
// Run with: npm test
import {
  durationLabel, isArranging, isBroadcast, newlyArranged, searchJobs, toJob, unansweredMessage, wasTakenByAnother
} from '../src/lib/jobs.js';
import { detectService } from '../src/lib/voiceIntent.js';
import { baseMinutesOf, priceForHours } from '../src/lib/bookFor.js';
const t = (name, fn) => { fn(); console.log('PASS', name); };

const plumbing = {
  id: 's1', title: 'Plumbing & Repair', category: 'Home', description: 'Leaks, taps and pipes',
  price: '399', duration_minutes: 60, icon: 'plumbing', requires_police_verification: false
};
const childCare = {
  id: 's2', title: 'Child Care', category: 'Care', description: 'Looking after children',
  price: 500, duration_minutes: 120, requires_police_verification: true
};
const jobs = [plumbing, childCare];
const titles = (list) => list.map((job) => job.title);

t('a job keeps its description, price and length', () => {
  const job = toJob(plumbing);
  assert.equal(job.desc, 'Leaks, taps and pipes');
  assert.equal(job.price, 399);
  assert.equal(job.durationMinutes, 60);
  assert.equal(toJob(childCare).requiresPoliceVerification, true);
});
t('care is priced by the hour from the job itself', () => {
  assert.equal(baseMinutesOf(toJob(childCare)), 120);
  assert.equal(priceForHours(toJob(childCare), 4), 1000);
});
t('a job with nothing filled in still opens', () => {
  assert.deepEqual([toJob({ id: 'x', title: 'New' }).desc, toJob({ id: 'x' }).price], ['', 0]);
});
t('lengths read naturally', () => {
  assert.deepEqual([45, 60, 90, 120, null].map(durationLabel), ['45 min', '1 hr', '1 hr 30 min', '2 hr', '']);
});
t('no search shows every job', () => assert.equal(searchJobs(jobs, '  ').length, 2));
t('search covers names and descriptions', () => {
  assert.deepEqual(titles(searchJobs(jobs, 'CHILD')), ['Child Care']);
  assert.deepEqual(titles(searchJobs(jobs, 'taps')), ['Plumbing & Repair']);
});
t('a trade that is in no job name still finds its job', () => {
  assert.deepEqual(titles(searchJobs(jobs, 'toilet flush', detectService('toilet flush'))), ['Plumbing & Repair']);
});
t('nonsense finds nothing', () => assert.equal(searchJobs(jobs, 'zzz').length, 0));
t('only requests sent to everyone count as shared', () => {
  assert.equal(isBroadcast({ broadcast: true }), true);
  assert.equal(isBroadcast({ partnerId: 'p1' }), false);
  assert.equal(isBroadcast(undefined), false);
});
t('a partner hears when somebody else took the job on screen', () => {
  assert.equal(wasTakenByAnother('o1', { o1: { status: 'TAKEN' } }), true);
  assert.equal(wasTakenByAnother('o1', { o1: { status: 'ACCEPTED' } }), false);
  assert.equal(wasTakenByAnother('o1', { o1: { status: 'WITHDRAWN' } }), false);
  assert.equal(wasTakenByAnother(null, { o1: { status: 'TAKEN' } }), false);
  assert.equal(wasTakenByAnother('o1', null), false);
});
t('all partners declining reads differently from no answer', () =>
  assert.notEqual(unansweredMessage('DECLINED'), unansweredMessage('EXPIRED')));
t('a request with GigEzee staff is told apart from one still out with partners', () => {
  assert.equal(isArranging({ arranging: true, bookingStatus: 'PENDING' }), true);
  assert.equal(isArranging({ bookingStatus: 'PENDING' }), false);
  assert.equal(isArranging({ arranging: false, bookingStatus: 'ACCEPTED' }), false);
  assert.notEqual(unansweredMessage('EXPIRED', true), unansweredMessage('EXPIRED'));
});
t('a partner is shown a job staff arranged, once', () => {
  const requests = {
    o1: { status: 'ACCEPTED', arrangedByStaff: true, serviceTitle: 'Carpentry' },
    o2: { status: 'ACCEPTED' },
    o3: { status: 'CANCELLED', arrangedByStaff: true }
  };
  assert.deepEqual(newlyArranged(requests, new Set()).map((job) => job.requestId), ['o1']);
  assert.deepEqual(newlyArranged(requests, new Set(['o1'])), []);
  // The first look after opening the app is only the starting point
  assert.deepEqual(newlyArranged(requests, null), []);
  assert.deepEqual(newlyArranged(null, new Set()), []);
});
