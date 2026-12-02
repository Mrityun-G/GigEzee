# GigEzee API test report

QA pass of 2 December 2026.

The backend is FastAPI with SQLAlchemy and is tested with plain-Python suites through `TestClient`, not pytest. `npm test` runs them all on throwaway databases, with every live service switched off (`GIGEZEE_NO_LIVE_SERVICES=1`).

## 1. Route inventory

- **Total:** 200 routes across 29 routers.
- **Public on purpose (13):** `/config`, `/content`, `/services/`, `/services/{id}`, `/diagnosis/available`, `/speech/available`, `/complaint-categories`, `POST /client-errors`, `POST /payments/webhook` (HMAC), `POST /ivr/twilio` (Twilio signature), and three file links (`/photos/{id}`, `/diagnosis/{id}/photo`, `/evidence/{id}/file`, the last signed and expiring).
- **The other 187** need a Firebase ID token.
- **Staff routes** also need a server-side portal session (`X-Admin-Session`) and a permission from the role.

## 2. Start-up and documentation

The real `app.main` was started on an empty local Postgres:

| Request | Status | Time |
|---|---|---|
| Start-up (tables, `ALTER`s, migrations 003 and 004, catalog seed) | OK | 6.7 s |
| `GET /` | 200 | 488 ms (first request) |
| `GET /health` | 200 | 6 ms |
| `GET /database-test` | 200 | 11 ms |
| `GET /docs` | 200 | 5 ms |
| `GET /openapi.json` | 200; 181 documented paths | 617 ms (first build of the schema) |
| `GET /services/` | 200 | 16 ms |
| `GET /config` | 200 | 11 ms |

## 3. Suites (final run, all passing)

| Step | Suite | Checks |
|---|---|---|
| 1 | Production build of the app (Vite) | builds |
| 2 | Booking screen logic (`tests/bookFor.test.mjs`) | 23 |
| 3 | Booking-for, care hours, catalog (`test_booking_for.py`) | 38 |
| 4 | AI diagnosis (`test_diagnosis.py`) | 27 |
| 5 | Job photos (`test_photo.py`) | 24 |
| 6 | Nearby partners (`test_nearby_partners.py`) | 32 |
| 7 | Open booking (`test_open_booking.py`) | 12 |
| 8 | GST and ID checks (`test_gst_and_id_check.py`) | 43 |
| 9 | Working hours (`test_working_hours.py`) | 16 |
| 10 | Admin dashboard (`test_admin_dashboard.py`) | 186 |
| 11 | Marketplace workflows (`test_marketplace.py`) | 192 (also 192/192 on Postgres) |
| 12 | **New:** security regressions (`test_security_regressions.py`) | 53 |
| | **Total** | **646 checks plus the build** |

Baseline, before this pass: 11 steps and 593 checks, all passing. The new suite failed 25 of its first 45 checks on the old code. That is the evidence for BUG-01 to BUG-11.

## 4. What the sweeps prove

| Sweep | Calls | Result |
|---|---|---|
| No sign-in | All 187 private routes | Every one refused |
| Customer, then partner, on the admin API | Every `/admin` route, with no session | Every one refused |
| Read-only Viewer with a valid session | Every staff change route (admin, payout approval, services, emergencies, IVR simulate) | Every one refused **before** reaching the data. A 400, 404 or 409 would have meant the permission check let it through; none occurred. |
| Customer B and Partner B on A's records | Every customer and partner route with a path id, filled with A's ids | Leak found in `GET /diagnosis/for-order/{id}` (BUG-11). Fixed; now none. |

## 5. Validation and error handling

| Check | Result |
|---|---|
| Sync: part amount below 0 or over ₹10,00,000; unknown part status; ids over 128 characters | 422 |
| Sign-up: role other than MEMBER or PARTNER | 422 |
| Sign-up: name over 100 characters | Trimmed, not refused, so a long Google name can't block sign-in |
| Profile update: empty or over-long name, phone over 20 characters, avatar link over 2048 characters | 422 |
| Errors are `{detail: …}` in plain language; structured codes for suspended accounts and unverified staff emails | Checked in the suites |
| `/database-test` failure | Now a generic message (BUG-13) |

## 6. Not tested

- CORS behaviour from a real browser origin (reviewed in code only).
- Expired-token handling against real Google keys.
- Pagination limits under large tables.
- Database failure part-way through a request.
- Concurrent requests under load.

None of these could be run without production credentials or a load environment.
