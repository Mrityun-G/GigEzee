# GigEzee bug report

QA pass of 2 December 2026, branch `qa/full-test-pass`.

**Fix status**
- **FIXED:** code changed, a regression test was added, and the full suite passes.
- **FIX READY:** code or SQL written, but someone has to apply it.
- **OPEN:** reported only, with the reason.

**Severity**
- **P0:** critical security, money or data loss.
- **P1:** major workflow or security issue.
- **P2:** important.
- **P3:** minor.
- **P4:** cosmetic.

## Summary

| ID | Sev | Module | Title | Status |
|---|---|---|---|---|
| BUG-01 | P0 | Booking sync | Anyone who knows an order id could rewrite someone else's booking | FIXED |
| BUG-02 | P0 | Booking sync / payments | The customer's phone decided the bill (₹1 bookings, lowered bills, self-priced parts) | FIXED (bounded; see residual risk) |
| BUG-03 | P1 | Reviews | Partners could rate their own jobs; two syncs at once made duplicate reviews (10 live) | FIXED in code; database guard waits for cleanup |
| BUG-04 | P1 | Firebase | Every signed-in user could read and write every booking request, order, chat and call | FIXED; needs deployment steps |
| BUG-10 | P1 | Customer app | A `javascript:` link stored as a photo on the live order ran when tapped (stored XSS) | FIXED |
| BUG-12 | P1 | Supabase Storage (live) | Anyone with the public key can upload any file to the public `profile-photos` bucket | FIX READY (SQL to run) |
| BUG-28 | P1 | Partner app | "Take photo or video" didn't open the camera on Android Chrome, so job evidence couldn't be captured (reported from a real phone) | FIXED (needs a check on a phone) |
| BUG-15 | P1 | Partners | Partners whose ID check isn't approved can go online and take bookings | OPEN (product decision) |
| BUG-20 | P1 | Database | A fresh database came up with 21 tables open to the public REST API (no RLS) | FIXED |
| BUG-05 | P2 | Photos | Any signed-in user could attach a photo to any job; fake images accepted | FIXED |
| BUG-06 | P2 | Profiles | Read-only staff (Viewer, Finance) could edit any customer's profile | FIXED |
| BUG-08 | P2 | Partners | Any signed-in user could read any partner's phone number | FIXED |
| BUG-09 | P2 | Rate limiting | Made-up tokens or a spoofed `X-Forwarded-For` reset the limit on `/client-errors` | FIXED |
| BUG-11 | P2 | AI diagnosis | A customer's problem photo and notes were readable by anyone with the order id | FIXED |
| BUG-14 | P2 | Test setup | `npm test` read live settings and could reach live Firebase, Razorpay and Supabase | FIXED |
| BUG-16 | P2 | Bookings | No server-side expiry: 40 live bookings open for more than 7 days, which also blocks account deletion | OPEN |
| BUG-17 | P2 | Ledger (live) | Live ledger empty (43 paid bookings unposted); lifecycle status empty on all 117 bookings | OPEN (manual admin step) |
| BUG-26 | P2 | Refunds | The person who raises a refund can approve it | OPEN (known) |
| BUG-27 | P2 | Notifications | No push notifications (FCM); updates show only while the app is open | OPEN |
| BUG-07 | P3 | Sign-up | Any role string (for example `ADMIN`) and unbounded text accepted | FIXED |
| BUG-13 | P3 | API | `/database-test` returned the database driver's error text | FIXED |
| BUG-18 | P3 | Admin portal | Booking search doesn't match the booking UUID | OPEN |
| BUG-21 | P3 | Data (live) | 3 partner rows belong to MEMBER accounts | OPEN |
| BUG-22 | P3 | Database | Money in the original tables is floating point (`double precision`) | OPEN |
| BUG-23 | P3 | Audit | The audit log takes the caller IP from the first `X-Forwarded-For` hop, which the caller can set | OPEN |
| BUG-24 | P3 | Photos | Job and diagnosis photos are served by unguessable id with no sign-in and cached for a year | OPEN (by design) |
| BUG-25 | P3 | Performance | supabase-js (226 kB) is loaded on every start, only for Google sign-in | OPEN |
| BUG-19 | P4 | Log-in screen | An invalid email disables Log In without saying why (sign-up does explain) | OPEN |

Totals: 28 issues. 15 fixed, 1 fix ready, 12 open. Two of the open P1s are not code faults: BUG-15 is a product decision and BUG-12 is an SQL script someone has to run.

---

## Fixed

### BUG-01 (P0): anyone who knew an order id could rewrite someone else's booking
- **Reproduction:** customer B sends `POST /bookings/sync` with customer A's `firebase_order_id`, and `customer_id` set to B's own id plus any status, address or rating.
- **Expected:** 403.
- **Actual (baseline):** 200. A's booking became CANCELLED at "Attacker Road". Partner B could do the same and set it to DECLINED.
- **How an attacker gets order ids:** every signed-in user could list any partner's booking requests in Firebase (BUG-04).
- **Root cause:** `require_order_party` compared the caller with the ids in the request body, not with the booking already on record.
- **Fix:** `backend/app/routers/booking_sync.py` `require_order_party`. A booking the server already has is checked against its stored customer and partner. The body's ids count only when a new booking is created.
- **Regression:** sec "customer B can't rewrite A's booking…", "partner B can't rewrite…": PASS.

### BUG-02 (P0): the customer's phone decided the bill
**Reproduction:**
- A first sync with `total_amount: 1` recorded a ₹1 booking.
- A later sync from the customer lowered a recorded bill to ₹1, and payment then opened for ₹1.
- The customer re-sent the partner's ₹500 part as ₹5, already APPROVED, and it was stored at ₹5.
- A partner could mark their own part APPROVED.
- A customer could add parts or flip an approved part to DECLINED.

**Root cause:** `/bookings/sync` copied the bill, every part's price and every part's status from whichever phone called last. `/payments/create-order` then charged `booking.total_amount`.

**Fix** (`booking_sync.py`):
1. **New booking:** refused (409) if, before GST, it is below the lower of the catalog price and the partner's own price, pro rata for care hours as the app's `priceForHours` does, plus the trust fee. Phone bookings are priced by the server and skip this check.
2. **After the first sync:** the server works out the total itself. It takes the booked amount fixed at the first sync, adds the approved parts, and applies GST at the booking's own rate, the same arithmetic as `src/lib/tax.js`. A device's different total is logged and ignored.
3. **Extra parts:**
   - Only the partner adds a part or sets its price.
   - Only the customer approves or declines it. For phone bookings, the partner's phone carries the answer the customer gave on the call.
   - An answer is final.
4. **Sync input limits:** amounts must be 0 or more, statuses must be PENDING, APPROVED or DECLINED, and lengths are capped.
5. The booking row is locked during a sync, so the two phones' syncs no longer interleave.

**Regression:** 12 checks in sec ("the bill"), including the GST case. The three older suites that booked at made-up prices now book at the catalog price; their assertions are unchanged. Full suite: PASS.

**Residual risk:** a customer can still create a booking with a total *above* the floor but different from what the partner sees, for example by skipping a care hour. The real fix is for the server to issue the bill when the booking is created; that is a larger change to the booking flow.

### BUG-03 (P1): partners could rate their own jobs; duplicate reviews
- **Reproduction:** the partner syncs a completed job with `rating: 5`, and a review is created. On the live database, 10 bookings have exactly two reviews, each with the same rating. That is the signature of both phones syncing the rating at the same moment.
- **Root cause:**
  - `sync_review` accepted a rating from either phone.
  - The check for an existing review and the insert weren't protected by any lock or unique constraint.
- **Fix:**
  - Only the customer's own sync (or staff, or the server) records a rating.
  - The phone (IVR) flow now records its review directly: `ivr/phone_bookings.record_rating`, called from `ivr/flow.py`.
  - The booking row is locked in sync and in `POST /reviews`.
  - `backend/migrations/004_integrity.sql` adds a unique index on `reviews(booking_id)`, but only once no booking has two reviews. A migration never deletes them.
- **Regression:** sec reviews block PASS. On real Postgres: with a duplicate present no index is made and both rows are kept; once clean, the index is made and a second review is refused.
- **Still to do (owner decision):** remove the 10 surplus live reviews; `DATABASE_TEST_REPORT.md` §5 has the queries. The guard then applies at the next backend start.

### BUG-04 (P1): Firebase booking data open to every signed-in user
- **Reproduction:** any account, including a brand-new customer or another partner, could:
  - list `bookingRequests/<partner id>`, which shows customer names, addresses and phone numbers;
  - read or change any `orders/<id>`;
  - read any `chats/` or `calls/`.

  The partner ids needed are visible in the nearby-partner list.
- **Root cause:** the rules only checked `auth != null`. The rules couldn't tie a Supabase partner id to a Firebase sign-in.
- **Fix** (`firebase/database.rules.json`):
  - **Partner link:** the backend writes `partnerOwners/<partner id> = <Firebase uid>` with its service account whenever a partner signs in or loads their profile. It removes the link when the account is deleted. Nobody else can write it (`app/firebase_rtdb.link_partner_owner`).
  - **Booking requests:** readable and writable only by that partner, and by the customer whose `customerFirebaseUid` is on the request. Every app version has always written that field, so old APKs are covered too.
  - **Orders:** new orders carry `customerUid` (written by `src/context/AppContext.jsx`). Only that customer and the order's partner can read or write them. `customerUid` and `partnerId` can't be changed. Photo links must be `https://`, `http://` or `data:image/`. Chats, calls and `orderVerifications` follow their order.
  - **Phone bookings:** carry `customerUid: "phone-booking"`, so only their partner and the server see them.
  - **Older apps:** orders from older apps, which have no `customerUid`, keep the old rule until `rulesConfig/legacyClients` is set to `false`.
  - **Backfill:** `backend/scripts/backfill_partner_owners.py` fills in existing partners (dry run by default).
- **Regression:** `npm run test:rules` gives 54/54 (19 earlier and 35 new) on the emulator, with five separate sign-ins. Sec "a partner's sign-in records…" and "deleting the account removes that link" PASS.
- **Deployment order:** see FINAL_QA_REPORT §6. It matters: deploying the rules before the backend has written partner links would hide requests from partners.

### BUG-05 (P2): job photos
- **Reproduction:** any signed-in user `POST /photos` with someone else's `order_id` gets 200. A file of HTML labelled `image/jpeg` was stored.
- **Fix:** `routers/photo.py` accepts only the booking's customer or partner, checks the file's first bytes against JPEG, PNG or WebP, and serves photos with `nosniff`.
- **Regression:** sec job photos PASS; test_photo 24/24, with its fixture now a real booking.

### BUG-06 (P2): read-only staff could edit customer profiles
- **Fix:** `PATCH /users/{id}` now allows only the owner, or staff with the `customers` permission. Reading is unchanged.
- **Regression:** sec PASS.

### BUG-07 (P3): sign-up accepted any role
- **Fix:** `schemas/user.py` accepts only MEMBER or PARTNER (case-insensitive) and limits field lengths. A long Google display name is trimmed to 100 characters rather than refusing the sign-in.
- **Regression:** sec PASS.

### BUG-08 (P2): partner phone numbers
- **Fix:** `GET /partners/{id}/contact` answers:
  - the partner themselves;
  - a customer who has booked them;
  - a customer, while the partner is online and bookable, which is when the app asks for it;
  - staff.

  Other partners and strangers get 403.
- **Regression:** sec, 4 checks PASS.

### BUG-09 (P2): rate limit bypass
- **Fix:** `app/rate_limit.py` counts `/client-errors`, the public write route, by network address. The address is the entry the proxy adds at the end of `X-Forwarded-For`. `GIGEZEE_TRUSTED_PROXY_HOPS` (default 1) sets how many proxies there are. Every other route behaves as before.
- **Regression:** sec, 2 checks PASS.

### BUG-10 (P1): stored XSS through photo links
- **Reproduction:** set `orders/<id>/repairPhotoUrl` or `extraCharges/<id>/photoUrl` to `javascript:…`. The bill and tracking screens rendered it as an `href`. React 18 runs it when the link is tapped, inside the app's origin, where the Firebase sign-in tokens live.
- **Fix:**
  - `src/lib/repairPhoto.js` `safePhotoLink`, used in `RepairBill.jsx` and `LiveTrackingScreen.jsx`, drops anything that isn't `http(s)` or an inline JPG/PNG/WebP.
  - The Firebase rules refuse such values too.
- **Regression:** rules, 4 checks PASS; app build PASS.

### BUG-11 (P2): AI diagnosis readable by anyone with the order id
- **Fix:** `GET /diagnosis/for-order/{id}` answers only the diagnosis's owner, the booking's customer and partner, and staff. The partner app fetches it only for its accepted job.
- **Regression:** sec sweep plus 2 checks PASS.

### BUG-13 (P3): `/database-test` leaked driver errors
- **Fix:** `main.py` logs the error and returns only "connection failed". The failure branch wasn't executed; the success path was executed.

### BUG-14 (P2): tests could reach live services
- **Finding:** some settings lookups opened `app.database`, which `backend/.env` points at live Supabase. So `npm test` was reading live settings: with the live database unreachable, the same suite took 37 s instead of 5 s. `env_setting` also reads `backend/.env` directly, so live Firebase, Razorpay and Supabase keys were reachable from tests.
- **Fix:**
  - `tests/run-all.mjs` gives every backend suite a database address that can't connect.
  - It also sets the new `GIGEZEE_NO_LIVE_SERVICES=1`, which makes Firebase, Razorpay, Supabase Storage, SMS and email refuse to start (`app/config.py` and those modules).
- **Regression:** full suite PASS with both in place.

### BUG-20 (P1): a fresh database had no RLS on 21 tables
- **Reproduction:** start the backend on an empty Postgres that has Supabase's `anon` and `authenticated` roles. 21 original tables had RLS off and were readable by `anon`. The live project is protected only because `migrations/002_row_level_security.py` was run there by hand.
- **Fix:** `004_integrity.sql`, applied at every start, turns RLS on and revokes the browser roles on every public table. On the live project this changes nothing anyone can see: RLS is already on there and the app never reads tables with the public key.
- **Regression:** fresh-database start shows RLS off on none of 38 tables and anon can select from none of them. The marketplace suite on Postgres gives 192/192.

### BUG-28 (P1): the evidence camera button didn't capture on Android
- **Reported:** from a partner's phone on 2 December. Photos reached the server, but "Take photo or video" didn't capture, and no video ever arrived.
- **Root cause:** the button's file input asked for `image/*,video/*` together with `capture="environment"`. Chrome on Android opens the camera directly only for a single kind of file; for a mixed request it falls back to a chooser or the gallery. Every other camera button in the app asks for one kind of file and works.
- **Fix:** `src/components/PartnerJobPanel.jsx` now has three buttons:
  - **Take photo** (`image/*` + camera);
  - **Record video** (`video/*` + camera);
  - **From gallery** (no camera).

  The video categories put **Record video** first. Videos over 40 MB, the server's limit, are refused on the phone before uploading. Upload errors stay on screen.
- **Regression:** app build and the browser tests pass. The camera itself has to be checked on a phone once deployed.

## Fix ready

### BUG-12 (P1): public upload into the `profile-photos` bucket (live)
- **Evidence:** a read-only look at the live `pg_policies` shows the policy `Allow profile photo uploads`: role `anon`, command INSERT, check `bucket_id = 'profile-photos'`. The bucket is public with no size or type limit.
- **Why it's still there:** `backend/migrations/002_storage_policies.sql` was written to close this but was never applied, and it didn't drop this policy name.
- **Fix:** the file now drops it.
- **Action:** run `backend/migrations/002_storage_policies.sql` in the Supabase SQL editor. The app already uploads avatars through the backend, so nothing depends on the anon upload.

## Open

### BUG-15 (P1): partners whose ID check isn't approved
- **Finding:** they can go online and take bookings (`escalations.can_take_bookings`); KYC approval only adds a badge. Live, 19 of 20 partners have `id_check_status = NOT_SUBMITTED`.
- **Why it's open:** enforcing it now would take almost every partner off the marketplace.
- **Recommendation:** add a "require approved ID check" setting, off by default, and switch it on once partners are verified.

### BUG-16 (P2): bookings never expire on the server
- **Finding:** requests and jobs are closed by the phones, and the server only expires phone bookings. Live, 11 PENDING, 19 ACCEPTED and 10 IN_PROGRESS bookings are more than 7 days old. `DELETE /users/me` refuses while a booking is open, so these users can't delete their accounts.
- **Recommendation:** a server sweep with agreed time limits.

### BUG-17 (P2): live ledger and lifecycle not backfilled
- **Finding:** the live `financial_ledger` and `booking_status_history` are empty while 43 bookings are paid, and `lifecycle_status` is empty on all 117 bookings.
- **Action:** a Super Admin runs Data Integrity → rebuild or backfill in the portal once the new backend is deployed. Check first that Render runs this branch's backend.

### BUG-18 (P3): booking UUID not searchable in the admin portal
- **Finding:** the search in `routers/admin_ops.py` `list_bookings` covers names, phone, address, order id and payment id, but not `bookings.id`.

### BUG-19 (P4): no reason shown on the log-in form
- **Finding:** the log-in form shows no reason when an email is invalid.

### BUG-21 (P3): partner rows on MEMBER accounts (live data)
- **Finding:** 3 partner rows belong to MEMBER accounts. They came from an older code path.
- **Action:** review them in the portal.

### BUG-22 (P3): floating-point money
- **Finding:** money in the original tables is floating point. Arithmetic is rounded to paise everywhere it was checked, and the new finance tables are exact.
- **Recommendation:** convert the columns in a planned migration.

### BUG-23 (P3): spoofable audit IP
- **Finding:** the audit IP comes from the first `X-Forwarded-For` hop.
- **Recommendation:** use the same trusted-hop rule as BUG-09.

### BUG-24 (P3): photos served without sign-in
- **Finding:** photos are capability links: unguessable UUIDs, no sign-in, public cache for a year.
- **Recommendation:** move them to signed links, like the evidence files.

### BUG-25 (P3): supabase-js loaded on every start
- **Finding:** supabase-js is in the start-up bundle (226 kB) for Google sign-in only.
- **Recommendation:** load it when the Google button is used.

### BUG-26 (P2): self-approved refunds
- **Finding:** refunds can be approved by the person who raised them; it is recorded in the audit log.

### BUG-27 (P2): no push notifications
- **Finding:** there is no push (FCM). Booking and payment updates reach someone only while the app is open.
