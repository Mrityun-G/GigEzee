import { isValidPhone } from './validators.js';

// Whether to stop and ask for a mobile number before showing the app.
// Sign-up asks for one, but Google sign-in doesn't give us one and older
// accounts may never have had one.
export const needsPhone = ({ signedIn, role, profile, activeOrder }) => {
  if (!signedIn || (role !== 'member' && role !== 'partner')) return false;

  // Not loaded from the server yet, so we don't know
  if (!profile?.id) return false;

  // The server refuses changes from a suspended account: asking would trap
  // them on a screen they can't get past
  if (profile.account_status === 'SUSPENDED') return false;

  // Never cover a job that is under way or waiting to be paid
  if (activeOrder?.orderId) return false;

  return !isValidPhone(profile.phone);
};
