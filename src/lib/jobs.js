// The jobs (services) customers pick from, and the requests they send.
// Customers never choose a partner: a request goes to every partner online
// near them, and the first to accept is linked to it
// (backend/app/job_requests.py).

// A service row from GET /services/ in the shape the booking screens use
export const toJob = (service) => ({
  id: service.id,
  title: service.title,
  desc: service.description || '',
  price: Number(service.price || 0),
  icon: service.icon || '',
  tag: service.tag || '',
  // How long the price covers; care is booked by the hour
  durationMinutes: Number(service.duration_minutes) || null,
  requiresPoliceVerification: Boolean(service.requires_police_verification)
});

// "45 min", "1 hr", "1 hr 30 min", or '' when the job has no set length
export const durationLabel = (minutes) => {
  const total = Number(minutes) || 0;
  const hours = Math.floor(total / 60);

  return [hours && `${hours} hr`, total % 60 && `${total % 60} min`]
    .filter(Boolean)
    .join(' ');
};

// Jobs matching what was typed or said. `meantTitle` is the job the words
// point to (lib/voiceIntent), for words like "electrician" that aren't in
// any job's name.
export const searchJobs = (services, text, meantTitle = null) => {
  const query = String(text || '').trim().toLowerCase();

  if (!query) return services;

  return services.filter(
    (service) =>
      service.title === meantTitle ||
      [service.title, service.category, service.description].some((field) =>
        field?.toLowerCase().includes(query)
      )
  );
};

// Sent to everyone nearby, so only the server may close or assign it
export const isBroadcast = (order) => Boolean(order?.broadcast);

// Nobody nearby could take it, so GigEzee staff are finding a partner
// farther away (backend/app/routers/admin_job_requests.py)
export const isArranging = (order) =>
  Boolean(order?.arranging) && order.bookingStatus === 'PENDING';

// Jobs staff gave this partner that weren't there when the app last looked.
// `known` is the set of order ids already seen, or null on the first look.
export const newlyArranged = (requests, known) =>
  known
    ? Object.entries(requests || {})
        .filter(([id, request]) =>
          request?.arrangedByStaff && request.status === 'ACCEPTED' && !known.has(id))
        .map(([id, request]) => ({ ...request, requestId: id }))
    : [];

// What the customer is told when a request ends with nobody taking it
export const unansweredMessage = (status, arranging = false) =>
  arranging
    ? "We couldn't find a partner for this time. Please try another time."
    : status === 'DECLINED'
    ? 'No partner near you could take this job. Please try another time.'
    : 'No partner accepted in time. Please try again.';

// What an open partner app should do when its offers change: the offer that
// was on screen may have gone to somebody else
export const wasTakenByAnother = (shownRequestId, requests) =>
  Boolean(shownRequestId) && requests?.[shownRequestId]?.status === 'TAKEN';
