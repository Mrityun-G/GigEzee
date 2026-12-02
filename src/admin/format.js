// Formatting and the words the dashboard uses for each status

const inrPaise = new Intl.NumberFormat('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const inrWhole = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 0 });
const compactFormat = new Intl.NumberFormat('en-IN', { notation: 'compact', maximumFractionDigits: 1 });

// ₹1,200 for whole rupees, ₹6,805.10 when there are paise
export const rupees = (value, { compact = false, whole = false } = {}) => {
  const number = Number(value || 0);

  if (compact && Math.abs(number) >= 10000) {
    return `₹${compactFormat.format(number)}`;
  }

  const hasPaise = Math.round(number * 100) % 100 !== 0;

  return `₹${(whole || !hasPaise ? inrWhole : inrPaise).format(whole ? Math.round(number) : number)}`;
};

export const count = (value) => inrWhole.format(Number(value || 0));

export const compact = (value) => {
  const number = Number(value || 0);
  return Math.abs(number) >= 10000 ? compactFormat.format(number) : inrWhole.format(number);
};

export const percent = (value, digits = 0) =>
  value === null || value === undefined ? '—' : `${Number(value).toFixed(digits)}%`;

const dateTimeFormat = new Intl.DateTimeFormat('en-IN', {
  day: 'numeric', month: 'short', year: 'numeric', hour: 'numeric', minute: '2-digit'
});
const dateFormat = new Intl.DateTimeFormat('en-IN', { day: 'numeric', month: 'short', year: 'numeric' });
const dayFormat = new Intl.DateTimeFormat('en-IN', { day: 'numeric', month: 'short' });

const asDate = (value) => {
  if (!value) return null;
  // Plain YYYY-MM-DD days are local calendar days, not UTC midnight
  const date = /^\d{4}-\d{2}-\d{2}$/.test(value) ? new Date(`${value}T00:00:00`) : new Date(value);
  return Number.isNaN(date.getTime()) ? null : date;
};

export const dateTime = (value) => {
  const date = asDate(value);
  return date ? dateTimeFormat.format(date) : '—';
};

export const dateOnly = (value) => {
  const date = asDate(value);
  return date ? dateFormat.format(date) : '—';
};

export const dayLabel = (value) => {
  const date = asDate(value);
  return date ? dayFormat.format(date) : '';
};

export const timeAgo = (value) => {
  const date = asDate(value);

  if (!date) return '—';

  const seconds = Math.round((Date.now() - date.getTime()) / 1000);
  const future = seconds < 0;
  const abs = Math.abs(seconds);

  const unit = abs < 60 ? [abs, 's']
    : abs < 3600 ? [Math.round(abs / 60), ' min']
      : abs < 86400 ? [Math.round(abs / 3600), ' h']
        : abs < 86400 * 30 ? [Math.round(abs / 86400), ' d']
          : null;

  if (!unit) return dateOnly(value);
  if (abs < 45 && !future) return 'just now';

  return future ? `in ${unit[0]}${unit[1]}` : `${unit[0]}${unit[1]} ago`;
};

export const shortId = (id) => (id ? String(id).slice(0, 8) : '—');

export const bytes = (value) => {
  const number = Number(value || 0);
  if (number < 1024) return `${number} B`;
  if (number < 1024 * 1024) return `${(number / 1024).toFixed(1)} KB`;
  if (number < 1024 ** 3) return `${(number / 1024 / 1024).toFixed(1)} MB`;
  return `${(number / 1024 ** 3).toFixed(2)} GB`;
};

export const duration = (seconds) => {
  const total = Number(seconds || 0);
  const days = Math.floor(total / 86400);
  const hours = Math.floor((total % 86400) / 3600);
  const minutes = Math.floor((total % 3600) / 60);

  if (days) return `${days} d ${hours} h`;
  if (hours) return `${hours} h ${minutes} min`;
  return `${minutes} min`;
};

export const sentence = (value) => {
  if (!value) return '—';
  const text = String(value).replace(/_/g, ' ').toLowerCase();
  return text.charAt(0).toUpperCase() + text.slice(1);
};

// ---------------------------------------------------------------------------
// Status words and tones. Tones map to the status palette in ui.jsx and always
// show with a label (and an icon), never colour alone.
// ---------------------------------------------------------------------------

const pick = (table) => (value) => table[value] || { label: sentence(value), tone: 'neutral' };

export const bookingStatus = pick({
  PENDING: { label: 'Waiting for partner', tone: 'warning' },
  ACCEPTED: { label: 'Accepted', tone: 'info' },
  IN_PROGRESS: { label: 'In progress', tone: 'info' },
  COMPLETED: { label: 'Completed', tone: 'good' },
  CANCELLED: { label: 'Cancelled', tone: 'neutral' },
  DECLINED: { label: 'Declined', tone: 'neutral' },
  EXPIRED: { label: 'Expired', tone: 'neutral' }
});

export const paymentStatus = pick({
  PAID: { label: 'Paid', tone: 'good' },
  PENDING: { label: 'Not paid', tone: 'neutral' },
  UNPAID: { label: 'Unpaid', tone: 'serious' }
});

export const payoutStatus = pick({
  WAITING_FOR_ACCOUNT: { label: 'Held: no payout account', tone: 'warning' },
  SENT: { label: 'Sent to partner', tone: 'info' },
  SETTLED: { label: 'In their bank', tone: 'good' },
  FAILED: { label: 'Transfer failed', tone: 'critical' },
  CASH_COLLECTED: { label: 'Paid in cash', tone: 'neutral' }
});

export const withdrawalStatus = pick({
  REQUESTED: { label: 'Waiting for staff', tone: 'warning' },
  PROCESSING: { label: 'Being paid', tone: 'info' },
  PAID: { label: 'Paid', tone: 'good' },
  REJECTED: { label: 'Rejected', tone: 'critical' },
  FAILED: { label: 'Failed', tone: 'critical' }
});

export const complaintStatus = pick({
  OPEN: { label: "Waiting for partner's reply", tone: 'warning' },
  RESPONDED: { label: 'Partner replied', tone: 'info' },
  NEEDS_REVIEW: { label: 'Waiting for GigEzee', tone: 'serious' },
  ESCALATED: { label: 'Escalated: no reply', tone: 'critical' },
  RESOLVED: { label: 'Resolved', tone: 'good' },
  UPHELD: { label: 'Upheld', tone: 'good' },
  DISMISSED: { label: 'Dismissed', tone: 'neutral' }
});

export const verificationStatus = pick({
  NOT_SUBMITTED: { label: 'Not submitted', tone: 'neutral' },
  UNDER_REVIEW: { label: 'Waiting for review', tone: 'warning' },
  VERIFIED: { label: 'Verified', tone: 'good' },
  REJECTED: { label: 'Rejected', tone: 'critical' }
});

export const partnerStatus = pick({
  ACTIVE: { label: 'Active', tone: 'good' },
  SUSPENDED: { label: 'Suspended', tone: 'serious' },
  DEACTIVATED: { label: 'Deactivated', tone: 'critical' }
});

export const emergencyStatus = pick({
  PENDING: { label: 'Waiting', tone: 'critical' },
  ASSIGNED: { label: 'Partner assigned', tone: 'warning' },
  IN_PROGRESS: { label: 'In progress', tone: 'info' },
  RESOLVED: { label: 'Resolved', tone: 'good' },
  CANCELLED: { label: 'Cancelled', tone: 'neutral' }
});

export const integrationStatus = pick({
  ok: { label: 'Working', tone: 'good' },
  warning: { label: 'Needs attention', tone: 'warning' },
  off: { label: 'Not set up', tone: 'neutral' }
});

export const PROVIDERS = {
  'google.com': 'Google',
  password: 'Email & password',
  phone: 'Phone (OTP)',
  ivr: 'Phone call booking',
  unknown: 'Not recorded yet'
};

export const providerLabel = (value) => PROVIDERS[value || 'unknown'] || value;

export const PORTALS = { member: 'Customer app', partner: 'Partner app', admin: 'Admin dashboard' };

export const RELATIONS = {
  CHILD: 'Their child', RELATIVE: 'A relative', FRIEND: 'A friend', GUEST: 'A guest'
};

export const urgencyLabel = pick({
  routine: { label: 'Routine', tone: 'neutral' },
  soon: { label: 'Soon', tone: 'warning' },
  urgent: { label: 'Urgent', tone: 'critical' }
});

export const deviceName = (agent) => {
  if (!agent) return 'Unknown device';
  if (/android/i.test(agent)) return /wv\)/i.test(agent) ? 'Android app' : 'Android browser';
  if (/iphone|ipad/i.test(agent)) return 'iPhone / iPad';
  if (/edg\//i.test(agent)) return 'Edge';
  if (/chrome/i.test(agent)) return 'Chrome';
  if (/firefox/i.test(agent)) return 'Firefox';
  if (/safari/i.test(agent)) return 'Safari';
  return agent.slice(0, 40);
};

// ---------------------------------------------------------------------------
// Marketplace records
// ---------------------------------------------------------------------------

export const lifecycleStatus = pick({
  PENDING: { label: 'Pending · partner assigned', tone: 'warning' },
  PARTNER_ACCEPTED: { label: 'Partner accepted', tone: 'info' },
  PARTNER_REJECTED: { label: 'Partner rejected', tone: 'neutral' },
  EXPIRED: { label: 'Expired', tone: 'neutral' },
  PARTNER_ARRIVED: { label: 'Partner arrived', tone: 'info' },
  IN_PROGRESS: { label: 'Service in progress', tone: 'info' },
  COMPLETION_REQUESTED: { label: 'Completion requested', tone: 'warning' },
  COMPLETED: { label: 'Completed', tone: 'good' },
  CANCELLED: { label: 'Cancelled', tone: 'neutral' },
  DISPUTED: { label: 'Disputed', tone: 'critical' },
  REFUNDED: { label: 'Refunded', tone: 'serious' }
});

export const transactionStatus = pick({
  CREATED: { label: 'Started', tone: 'neutral' },
  AUTHORIZED: { label: 'Authorised', tone: 'warning' },
  CAPTURED: { label: 'Captured', tone: 'good' },
  FAILED: { label: 'Failed', tone: 'critical' }
});

export const refundStatus = pick({
  REQUESTED: { label: 'Waiting for approval', tone: 'warning' },
  PROCESSING: { label: 'Processing', tone: 'info' },
  PROCESSED: { label: 'Refunded', tone: 'good' },
  FAILED: { label: 'Failed', tone: 'critical' },
  REJECTED: { label: 'Rejected', tone: 'neutral' },
  NONE: { label: 'None', tone: 'neutral' },
  PARTIAL: { label: 'Part refunded', tone: 'serious' },
  FULL: { label: 'Fully refunded', tone: 'serious' }
});

export const evidenceStatus = pick({
  NONE: { label: 'No evidence', tone: 'neutral' },
  PENDING_REVIEW: { label: 'Waiting for review', tone: 'warning' },
  APPROVED: { label: 'Approved', tone: 'good' },
  REJECTED: { label: 'Rejected', tone: 'critical' },
  MORE_REQUESTED: { label: 'More requested', tone: 'serious' },
  FLAGGED: { label: 'Flagged as suspicious', tone: 'critical' }
});

export const otpOutcome = pick({
  ISSUED: { label: 'Code sent', tone: 'info' },
  SUCCESS: { label: 'Verified', tone: 'good' },
  WRONG_CODE: { label: 'Wrong code', tone: 'serious' },
  EXPIRED: { label: 'Expired code', tone: 'warning' },
  LOCKED: { label: 'Locked', tone: 'critical' },
  NO_ACTIVE_CODE: { label: 'No code sent', tone: 'neutral' },
  RATE_LIMITED: { label: 'Too many codes', tone: 'critical' },
  NOT_ALLOWED: { label: 'Not allowed', tone: 'neutral' },
  OVERRIDE: { label: 'Staff override', tone: 'brand' }
});

export const stageState = pick({
  NOT_STARTED: { label: 'Not started', tone: 'neutral' },
  CODE_SENT: { label: 'Code sent', tone: 'info' },
  VERIFIED: { label: 'Verified by code', tone: 'good' },
  OVERRIDDEN: { label: 'Staff override', tone: 'brand' },
  LOCKED: { label: 'Locked', tone: 'critical' }
});

export const disputeStatus = pick({
  OPEN: { label: 'Open', tone: 'warning' },
  RESPONDED: { label: 'Partner replied', tone: 'info' },
  NEEDS_REVIEW: { label: 'Needs a decision', tone: 'critical' },
  INVESTIGATING: { label: 'Investigating', tone: 'serious' },
  ESCALATED: { label: 'Escalated', tone: 'serious' },
  RESOLVED: { label: 'Resolved', tone: 'good' },
  UPHELD: { label: 'Upheld', tone: 'good' },
  DISMISSED: { label: 'Dismissed', tone: 'neutral' }
});

export const priorityTone = pick({
  URGENT: { label: 'Urgent', tone: 'critical' },
  HIGH: { label: 'High', tone: 'serious' },
  NORMAL: { label: 'Normal', tone: 'neutral' },
  LOW: { label: 'Low', tone: 'neutral' }
});

export const verificationStage = pick({
  REGISTERED: { label: 'Registered', tone: 'neutral' },
  DOCUMENTS_SUBMITTED: { label: 'Documents submitted', tone: 'warning' },
  UNDER_REVIEW: { label: 'Under review', tone: 'info' },
  VERIFIED: { label: 'Verified', tone: 'good' },
  REJECTED: { label: 'Rejected', tone: 'critical' }
});

export const accountStatus = pick({
  ACTIVE: { label: 'Active', tone: 'good' },
  SUSPENDED: { label: 'Suspended', tone: 'critical' }
});
