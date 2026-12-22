// Job photos live in the database and are served by the API at
// /photos/<id>. The app saves the whole address with the booking, so older
// bookings still name the server that was in use at the time (Render, then
// Cloud Run in Sydney). The photo moved with the database: only the start of
// the address is out of date. Any other link is returned unchanged.
const JOB_PHOTO = /^https?:\/\/[^/?#]+(\/photos\/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})$/i;

export const onCurrentServer = (url, backendUrl) => {
  const match = JOB_PHOTO.exec(String(url || '').trim());

  return match ? `${backendUrl}${match[1]}` : url;
};
