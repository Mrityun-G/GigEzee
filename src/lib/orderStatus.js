// A booking in one of these is over; nothing about it is still actionable.
// (COMPLETED is deliberately absent: the member still owes a payment and a
// rating after the work is done, so the request stays open to them.)
export const CLOSED_BOOKING_STATUSES = ['DECLINED', 'EXPIRED', 'CANCELLED', 'WITHDRAWN'];

export const isClosedBooking = (order) =>
  CLOSED_BOOKING_STATUSES.includes(order?.bookingStatus);

// The partner is at the door and their arrival code was accepted, but work
// hasn't started: on server-code bookings they photograph the problem first,
// and the order stays on step 3 until they do. (On older bookings the code
// itself moves the order to step 4.)
export const isPartnerAtDoor = (order) =>
  order?.currentStep === 3 && Boolean(order.verified?.arrivalAt);

// The partner's open job was called off. False for the first snapshot,
// which has nothing before it to compare with.
export const wasJobCancelled = (previous, next) =>
  Boolean(previous) &&
  previous.bookingStatus !== next.bookingStatus &&
  ['CANCELLED', 'WITHDRAWN'].includes(next.bookingStatus);
