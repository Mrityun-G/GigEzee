# Google Maps

The maps, address search and driving routes in the customer, partner and admin
apps use Google Maps once `VITE_GOOGLE_MAPS_API_KEY` is set. Without it, or if
Google refuses the key or can't be reached, they use OpenStreetMap, so nothing
goes blank.

## Turn it on

In Cloud Shell, once this is merged to `main`:

```bash
cd ~/GigEzee && git checkout main && git pull && bash deploy/gcp/deploy.sh maps
```

It turns on the four Google services, makes the key, saves it in
`.env.production` and publishes both websites. The key is never shown, and must
never be committed, pasted in a chat or put in a screenshot. Running the step
again is safe.

The Android apps contain a copy of the website's screens, so they switch to
Google Maps when they are next rebuilt with the same `.env.production`.

## Limit what can be spent

Everyone who opens a website can read its map key. Google accepts this one only
from `gigezee-518310.web.app`, `gigezee-518310-admin.web.app` and the Android
apps (`https://localhost`), and only for these four services. A determined
person can fake the address, so also set daily limits:

1. Open [Google Maps Platform → Quotas](https://console.cloud.google.com/google/maps-apis/quotas?project=gigezee-518310).
2. Choose each service below, tick the **per day** limit, click **Edit**, type
   the number and click **Submit request**.

| Service | Limit per day |
|---|---|
| Maps JavaScript API (map loads) | 2,000 |
| Geocoding API (requests) | 2,000 |
| Places API (New) (autocomplete, and place details) | 2,000 |
| Routes API (compute routes) | 2,000 |

At these limits a month stays inside Google's free allowance for India. When a
limit is reached, address search uses OpenStreetMap and routes become straight
lines until the next day. Raise the limits as the business grows.

## What it costs

Free each month for businesses billed in India with most of their use there,
then the price for each further 1,000
([Google's list](https://developers.google.com/maps/billing-and-pricing/pricing-india),
checked 23 December 2026):

| What | When it is used | Free a month | Then, per 1,000 |
|---|---|---|---|
| Dynamic Maps | a map opens | 70,000 | $2.10 |
| Geocoding | finding the current area, or a typed address | 70,000 | $1.50 |
| Autocomplete | an area search | 70,000 | $0.85 |
| Place Details | an area is picked | 70,000 | $1.50 |
| Compute Routes | a partner sets off, or leaves the route | 70,000 | $1.50 |

Routes are asked for again only when the partner leaves the road they were
given (`remainingRoute` in `src/lib/route.js`).

## Good to know

- Google allows coordinates found by its address search to be kept for 30 days.
  Bookings keep theirs for longer, so older ones need clearing.
- Phone bookings (`backend/app/ivr/phone_bookings.py`) still look up PIN codes
  with OpenStreetMap. A server needs its own key, limited by IP address.
- A new website address must be added to `maps()` in `deploy/gcp/deploy.sh`,
  then run the step again.
