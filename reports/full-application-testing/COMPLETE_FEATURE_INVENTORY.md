# Complete Feature Inventory — GigEzee

**Source:** Cross-referenced from `docs/MARKETPLACE-ARCHITECTURE.md`, `GO-LIVE.md`, `SECURITY_CONFIGURATION_GUIDE.md`, `reports/BUG_REPORT.md`, `reports/FINAL_QA_REPORT.md`, `reports/TEST_CASES.md`, and all router modules.  
**Mode:** READ-ONLY source inspection — no runtime verification against live services for signed-in flows.

---

## Legend

| Column | Meaning |
|--------|---------|
| Auth | Authentication required: None / Firebase ID token / Server session (X-Admin-Session) |
| Authz | Authorization: None / Role / Permission / Party (booking customer or partner) |
| Tests | `sec` = test_security_regressions.py, `mkt` = test_marketplace.py, `e2e` = Playwright, `live` = read-only probe |
| Status | PASS / PARTIAL / BLOCKED / NOT IMPLEMENTED / NOT TESTED / NOT VERIFIED |

---

## Feature Inventory Table

| # | Feature | Frontend Location | Backend API | DB Tables | Auth | Authz | External Deps | Existing Tests | Status |
|---|---------|---|---|---|---|---|---|---|---|
| 1 | Customer sign-up | `src/screens/AuthScreen.jsx` | `routers/user.py` | `users` | Firebase ID token | Role = MEMBER/PARTNER only | Firebase | `sec`, `test_admin_dashboard.py` | PASS |
| 2 | Customer login | `src/screens/AuthScreen.jsx` | `routers/user.py` | `users` | Firebase ID token | MEMBER/PARTNER | Firebase | e2e (public screens) | PASS (UI), BLOCKED (live sign-in) |
| 3 | Google sign-in | `src/screens/AuthScreen.jsx` | `routers/user.py` | `users` | Firebase ID token | MEMBER/PARTNER | Firebase | e2e (button visible) | PASS (UI) |
| 4 | Session persistence | `src/context/AppContext.jsx` | `routers/user.py` | `users` | Firebase ID token | — | Firebase | `sec` | PASS |
| 5 | Token refresh | `src/context/AppContext.jsx` | `routers/user.py` | `users` | Firebase ID token | — | Firebase | Source reviewed | NOT TESTED |
| 6 | Expired sessions | `src/context/AppContext.jsx` | `routers/user.py` | `users` | Firebase ID token | — | Firebase | Source reviewed | NOT TESTED |
| 7 | Invalid credentials | `src/screens/AuthScreen.jsx` | `routers/user.py` | `users` | Firebase ID token | — | Firebase | e2e | PASS |
| 8 | Duplicate registration | `src/screens/AuthScreen.jsx` | `routers/user.py` | `users` | Firebase ID token | — | Firebase | `sec: "deleting the account removes that link"` | PASS |
| 9 | Invalid email formats | `src/screens/AuthScreen.jsx` | `schemas/user.py` | `users` | — | — | — | e2e | PARTIAL (log-in no reason — BUG-19) |
| 10 | Password validation | `src/screens/AuthScreen.jsx` | `schemas/user.py` | `users` | Firebase ID token | — | Firebase | `sec` | PASS |
| 11 | Protected routes | `src/App.jsx` | All 193 private routes | — | Firebase ID token / server session | — | — | `sec` sweep (53 checks) | PASS |
| 12 | Unauthorized access | All frontend | All backend | — | None | — | — | `sec`, e2e Scenario H | PASS |
| 13 | Account state changes | `src/screens/ProfileScreen.jsx` | `routers/user.py` | `users` | Firebase ID token | Owner / `customers` perm | Firebase | `sec` | PASS |
| 14 | Account deletion | `src/components/DeleteAccountDialog.jsx` | `routers/user.py` | `users`, `staff_mfa` | Firebase ID token | Owner | Firebase | `sec` | PASS |
| 15 | Profile creation/edit | `src/screens/ProfileScreen.jsx` | `routers/user.py` | `users` | Firebase ID token | Owner / `customers` perm | Firebase | `sec` | PASS |
| 16 | Profile retrieval | `src/screens/ProfileScreen.jsx` | `routers/user.py` | `users` | Firebase ID token | Owner / staff | Firebase | `sec` | PASS |
| 17 | Contact information | `src/screens/ProfileScreen.jsx` | `routers/user.py` | `users` | Firebase ID token | Owner / staff | Firebase | `sec` | PASS |
| 18 | Address management | — | — | — | — | — | — | — | NOT IMPLEMENTED (TC-PROF-05) |
| 19 | Profile image upload | `src/screens/ProfileScreen.jsx` | `routers/user.py` (avatar) | `users` | Firebase ID token | Owner | Supabase Storage | `test_photo.py` | BLOCKED (no isolated Supabase project) |
| 20 | Access to another user's profile | `src/screens/ProfileScreen.jsx` | `routers/user.py` | `users` | Firebase ID token | Owner / staff | Firebase | `sec` | PASS |
| 21 | Service categories (public) | `src/screens/SearchScreen.jsx` | `routers/service.py` | `services` | None | None | — | `test_booking_for.py` | PASS |
| 22 | Service listing | `src/screens/SearchScreen.jsx` | `routers/service.py` | `services` | None | None | — | `test_booking_for.py` | PASS |
| 23 | Service details | `src/screens/SearchScreen.jsx` | `routers/service.py` | `services` | None | None | — | `test_booking_for.py` | PASS |
| 24 | Category filtering | `src/screens/SearchScreen.jsx` | `routers/service.py` | `services`, `partner_services` | None | None | — | `test_booking_for.py` | PASS |
| 25 | Search | `src/screens/SearchScreen.jsx` | `routers/service.py` | `services` | None | None | — | Source reviewed | NOT TESTED (signed-in) |
| 26 | Location-based availability | `src/screens/NearbyMapScreen.jsx` | `routers/partner.py` | `partners`, `partner_services` | None | None | Supabase | `test_nearby_partners.py` (32) | PASS |
| 27 | Service images | `public/` assets | — | `services` (icon) | None | None | — | Source reviewed | NOT TESTED |
| 28 | Dynamic pricing | `src/lib/tax.js` | `app/tax.py` | `booking_details` | Firebase ID token | Booking party | — | `test_gst_and_id_check.py` | PASS |
| 29 | Empty results | `src/screens/SearchScreen.jsx` | `routers/service.py` | `services` | None | None | — | Source reviewed | NOT TESTED |
| 30 | Invalid search inputs | `src/screens/SearchScreen.jsx` | `routers/service.py` | `services` | None | None | — | Source reviewed | NOT TESTED |
| 31 | Frontend/backend category consistency | `src/` vs `backend/app/service_catalog.py` | `routers/service.py` | `services` | None | None | — | `test_booking_for.py` | PASS |
| 32 | Booking: select service | `src/screens/BookingScreen.jsx` | `routers/booking.py` | `bookings` | Firebase ID token | Customer | — | `test_booking_for.py` | PASS |
| 33 | Booking: problem description | `src/screens/BookingScreen.jsx` | `routers/booking_sync.py` | `bookings` | Firebase ID token | Customer | Firebase RTDB | `test_booking_for.py` | PASS |
| 34 | Booking: upload photos | `src/screens/BookingScreen.jsx` | `routers/photo.py` | `photos` | Firebase ID token | Customer | Supabase | `test_photo.py` | PASS |
| 35 | Booking: select location | `src/screens/BookingScreen.jsx` | `routers/booking.py` | `booking_recipients` | Firebase ID token | Customer | — | `test_booking_for.py` | PASS |
| 36 | Booking: select date/time | `src/screens/BookingScreen.jsx` | `routers/booking.py` | `bookings` | Firebase ID token | Customer | — | `test_booking_for.py` | PASS |
| 37 | Booking: view available partners | `src/screens/NearbyMapScreen.jsx` | `routers/partner.py` | `partners` | None | None | Supabase | `test_nearby_partners.py` | PASS |
| 38 | Booking: select partner | `src/screens/BookingScreen.jsx` | `routers/booking.py` | `bookings` | Firebase ID token | Customer | Firebase RTDB | `test_booking_for.py` | PASS |
| 39 | Booking: see correct price | `src/screens/BookingScreen.jsx` | `routers/booking_sync.py` (server bill) | `booking_details` | Firebase ID token | Customer | — | `sec` (BUG-02) | PASS |
| 40 | Booking: confirm | `src/screens/BookingScreen.jsx` | `routers/booking_sync.py` | `bookings` | Firebase ID token | Customer | Firebase RTDB | `test_marketplace.py` | PASS |
| 41 | Booking stored in database | `routers/booking_sync.py` | `routers/booking_sync.py` | `bookings`, `booking_details` | Firebase ID token | Customer | Supabase | `test_marketplace.py` | PASS |
| 42 | Partner receives booking request | `src/screens/PartnerDashboard.jsx` | `app/firebase_rtdb.py` | `bookingRequests` (RTDB) | Firebase ID token | Partner | Firebase RTDB | `test_marketplace.py` | PASS |
| 43 | Partner accepts/rejects | `src/screens/PartnerDashboard.jsx` | `routers/jobs.py`, `app/lifecycle.py` | `bookings`, `booking_status_history` | Firebase ID token | Partner | Firebase RTDB | `test_marketplace.py` | PASS |
| 44 | Customer receives status | `src/screens/BookingScreen.jsx` | `routers/booking.py` | `bookings` | Firebase ID token | Customer | Firebase RTDB | `test_marketplace.py` | PASS |
| 45 | Booking lifecycle progression | `src/screens/BookingScreen.jsx` | `app/lifecycle.py` | `booking_status_history` | Firebase ID token | Booking party | Firebase RTDB | `test_marketplace.py` | PASS |
| 46 | Booking cancellation | `src/screens/BookingScreen.jsx` | `routers/booking.py` | `bookings` | Firebase ID token | Customer | — | Source reviewed | NOT TESTED |
| 47 | Completed bookings in history | `src/screens/BookingScreen.jsx` | `routers/booking.py` | `bookings` | Firebase ID token | Customer | — | `test_marketplace.py` | PASS |
| 48 | Duplicate booking submissions | `src/screens/BookingScreen.jsx` | `routers/booking_sync.py` | `bookings` | Firebase ID token | Customer | — | `sec` (unique order id) | NOT TESTED (load) |
| 49 | Repeated clicks / race conditions | `src/screens/BookingScreen.jsx` | `routers/booking_sync.py` (row lock) | `bookings` | Firebase ID token | Customer | — | `sec` (row lock) | NOT TESTED (load) |
| 50 | Network failures | `src/` | All routers | — | Firebase ID token | — | — | Source reviewed | NOT TESTED |
| 51 | Invalid booking IDs | `src/screens/BookingScreen.jsx` | All booking routes | `bookings` | Firebase ID token | Booking party | — | `sec` | PASS |
| 52 | Unauthorized booking modifications | `src/screens/BookingScreen.jsx` | `routers/booking_sync.py` (`require_order_party`) | `bookings` | Firebase ID token | Booking party | — | `sec` (BUG-01) | PASS |
| 53 | Customer cannot modify another's booking | `src/screens/BookingScreen.jsx` | `routers/booking_sync.py` | `bookings` | Firebase ID token | Booking party | — | `sec` (BUG-01) | PASS |
| 54 | Booking for child/parent/relative | `src/screens/BookingScreen.jsx` | `routers/booking_sync.py` | `booking_recipients` | Firebase ID token | Customer | — | `test_booking_for.py` (38) | PASS |
| 55 | Correct contact for beneficiary | `src/screens/BookingScreen.jsx` | `routers/booking_sync.py` | `booking_recipients` | Firebase ID token | Customer | — | `test_booking_for.py` | PASS |
| 56 | Arrival verification for beneficiary | `src/components/CustomerCodePanel.jsx` | `app/otp.py` | `orderVerifications` | Firebase ID token | Booking party | Firebase RTDB | `test_marketplace.py` | PASS |
| 57 | Completion verification for beneficiary | `src/components/CustomerCodePanel.jsx` | `app/otp.py` | `orderVerifications` | Firebase ID token | Booking party | Firebase RTDB | `test_marketplace.py` | PASS |
| 58 | Partner location updates | `src/context/AppContext.jsx` | `app/firebase_rtdb.py` | `liveLocations` (RTDB) | Firebase ID token | Partner | Firebase RTDB | Firebase rules tests | Rules NOT deployed |
| 59 | Customer tracking | `src/screens/LiveTrackingScreen.jsx` | `app/firebase_rtdb.py` | `liveLocations` (RTDB) | Firebase ID token | Customer | Firebase RTDB | Firebase rules tests | Rules NOT deployed |
| 60 | Location permissions | `android/` (Capacitor) | — | — | — | — | — | Source inspected | Device NOT TESTED |
| 61 | GPS unavailable | `src/screens/LiveTrackingScreen.jsx` | `app/firebase_rtdb.py` | `liveLocations` (RTDB) | Firebase ID token | — | Firebase RTDB | Source reviewed | NOT TESTED |
| 62 | Location timeout | `src/screens/LiveTrackingScreen.jsx` | `app/firebase_rtdb.py` | `liveLocations` (RTDB) | Firebase ID token | — | Firebase RTDB | Source reviewed | NOT TESTED |
| 63 | Incorrect coordinates | `src/context/AppContext.jsx` | `app/firebase_rtdb.py` | `liveLocations` (RTDB) | Firebase ID token | — | Firebase RTDB | SA-01 (validation) | PASS (rules) |
| 64 | Unauthorized location access | `app/firebase_rtdb.py` | `app/firebase_rtdb.py` | `liveLocations` (RTDB) | Firebase ID token | Booking party | Firebase RTDB | Firebase rules tests | Rules NOT deployed |
| 65 | Tracking after booking completion | `app/firebase_rtdb.py` | `app/firebase_rtdb.py` | `liveLocations` (RTDB) | Firebase ID token | — | Firebase RTDB | Source reviewed | NOT TESTED |
| 66 | Tracking after cancellation | `app/firebase_rtdb.py` | `app/firebase_rtdb.py` | `liveLocations` (RTDB) | Firebase ID token | — | Firebase RTDB | Source reviewed | NOT TESTED |
| 67 | No access to another's location | `app/firebase_rtdb.py` | `app/firebase_rtdb.py` | `liveLocations` (RTDB) | Firebase ID token | Booking party | Firebase RTDB | Firebase rules tests | Rules NOT deployed |
| 68 | Booking created notification | `app/messaging.py` | `app/messaging.py` | `notifications`, `notification_deliveries` | Firebase ID token | User | Twilio/SMTP | `test_marketplace.py` | PASS (fake) |
| 69 | Booking accepted notification | `app/messaging.py` | `app/messaging.py` | `notifications` | Firebase ID token | User | Twilio/SMTP | `test_marketplace.py` | PASS (fake) |
| 70 | Booking rejected notification | `app/messaging.py` | `app/messaging.py` | `notifications` | Firebase ID token | User | Twilio/SMTP | `test_marketplace.py` | PASS (fake) |
| 71 | Partner arrived notification | `app/messaging.py` | `app/messaging.py` | `notifications` | Firebase ID token | User | Twilio/SMTP | `test_marketplace.py` | PASS (fake) |
| 72 | Service started notification | `app/messaging.py` | `app/messaging.py` | `notifications` | Firebase ID token | User | Twilio/SMTP | `test_marketplace.py` | PASS (fake) |
| 73 | Service completed notification | `app/messaging.py` | `app/messaging.py` | `notifications` | Firebase ID token | User | Twilio/SMTP | `test_marketplace.py` | PASS (fake) |
| 74 | Booking cancelled notification | `app/messaging.py` | `app/messaging.py` | `notifications` | Firebase ID token | User | Twilio/SMTP | `test_marketplace.py` | PASS (fake) |
| 75 | Payment success notification | `app/messaging.py` | `app/messaging.py` | `notifications` | Firebase ID token | User | Twilio/SMTP | `test_marketplace.py` | PASS (fake) |
| 76 | Payment failure notification | `app/messaging.py` | `app/messaging.py` | `notifications` | Firebase ID token | User | Twilio/SMTP | `test_marketplace.py` | PASS (fake) |
| 77 | Refund status notification | `app/messaging.py` | `app/messaging.py` | `notifications` | Firebase ID token | User | Twilio/SMTP | `test_marketplace.py` | PASS (fake) |
| 78 | Duplicate notifications | `app/messaging.py` | `app/messaging.py` | `notification_deliveries` | Firebase ID token | User | Twilio/SMTP | `test_marketplace.py` | PASS |
| 79 | Missing/delayed notifications | `app/messaging.py` | `app/messaging.py` | `notification_deliveries` | Firebase ID token | User | Twilio/SMTP | `test_marketplace.py` | PASS (fake) |
| 80 | Booking history | `src/screens/BookingScreen.jsx` | `routers/booking.py` | `bookings` | Firebase ID token | Customer | — | `sec` | PASS |
| 81 | Booking details | `src/screens/BookingScreen.jsx` | `routers/booking.py` | `bookings`, `booking_details` | Firebase ID token | Customer | — | `sec` | PASS |
| 82 | Payment history | `src/screens/BillingScreen.jsx` | `routers/payment.py` | `payments`, `booking_details` | Firebase ID token | Customer | — | `sec` | PASS |
| 83 | Complaints | `src/components/ComplaintPanel.jsx` | `routers/escalations.py` | `complaints` | Firebase ID token | Customer | — | `test_marketplace.py` | PASS |
| 84 | Support requests | `src/components/ComplaintPanel.jsx` | `routers/escalations.py` | `complaints`, `partner_escalations` | Firebase ID token | Customer | — | `test_marketplace.py` | PASS |
| 85 | Issue reporting | `src/components/ComplaintPanel.jsx` | `routers/escalations.py` | `complaints` | Firebase ID token | Customer | — | `test_marketplace.py` | PASS |
| 86 | Uploaded evidence | `src/components/ComplaintPanel.jsx` | `routers/photo.py` | `service_evidence` | Firebase ID token | Booking party | Supabase | `test_marketplace.py` | PASS (API) |
| 87 | Customer feedback/ratings | `src/screens/BookingScreen.jsx` | `routers/review.py` | `reviews` | Firebase ID token | Customer | — | `sec` (BUG-03) | PASS |
| 88 | Partner registration | `src/screens/AuthScreen.jsx` | `routers/user.py` | `users`, `partners` | Firebase ID token | Role = PARTNER | Firebase | `sec` | PASS |
| 89 | Partner login | `src/screens/AuthScreen.jsx` | `routers/user.py` | `users` | Firebase ID token | PARTNER | Firebase | e2e | PASS (UI) |
| 90 | Partner logout | `src/screens/AuthScreen.jsx` | `routers/user.py` | `users` | Firebase ID token | — | Firebase | `sec` | PASS |
| 91 | Partner session persistence | `src/context/AppContext.jsx` | `routers/user.py` | `users` | Firebase ID token | — | Firebase | `sec` | PASS |
| 92 | Partner password handling | `src/screens/AuthScreen.jsx` | `routers/user.py` | `users` | Firebase ID token | — | Firebase | `sec` | PASS |
| 93 | Partner Google login | `src/screens/AuthScreen.jsx` | `routers/user.py` | `users` | Firebase ID token | — | Firebase | e2e | PASS (UI) |
| 94 | Partner unauthorized access | `src/screens/PartnerDashboard.jsx` | `routers/partner.py` | `partners` | Firebase ID token | PARTNER | Firebase | `sec` | PASS |
| 95 | Partner suspended account | `src/screens/PartnerDashboard.jsx` | `routers/partner.py` | `partners` (suspended_until) | Firebase ID token | PARTNER | — | Source reviewed | NOT TESTED |
| 96 | Partner deactivated account | `src/screens/PartnerDashboard.jsx` | `routers/partner.py` | `partners` (deactivated_at) | Firebase ID token | PARTNER | — | Source reviewed | NOT TESTED |
| 97 | Partner personal information | `src/screens/ProfileScreen.jsx` | `routers/partner.py` | `partners`, `users` | Firebase ID token | Partner | Firebase | `sec` | PASS |
| 98 | Partner ID document submission | `src/screens/ProfileScreen.jsx` | `routers/partner.py` | `partner_documents` | Firebase ID token | Partner | Firebase Storage | `test_gst_and_id_check.py` (43) | PASS |
| 99 | Partner document uploads | `src/screens/ProfileScreen.jsx` | `routers/partner.py` | `partner_documents` | Firebase ID token | Partner | Firebase Storage | `test_gst_and_id_check.py` | PASS |
| 100 | Partner verification status | `src/screens/ProfileScreen.jsx` | `routers/partner.py` | `partners` (id_check_status) | Firebase ID token | Partner / staff | — | `test_gst_and_id_check.py` | PASS |
| 101 | Partner admin approval | `src/admin/sections/PartnerVerification.jsx` | `routers/admin_ops.py` | `partners` | Server session | Super Admin | — | `test_admin_dashboard.py` | PASS |
| 102 | Partner admin rejection | `src/admin/sections/PartnerVerification.jsx` | `routers/admin_ops.py` | `partners` | Server session | Super Admin | — | `test_admin_dashboard.py` | PASS |
| 103 | Partner re-submission | `src/screens/ProfileScreen.jsx` | `routers/partner.py` | `partner_documents` | Firebase ID token | Partner | Firebase Storage | Source reviewed | NOT TESTED |
| 104 | Partner expired/invalid documents | `src/screens/ProfileScreen.jsx` | `routers/partner.py` | `partner_documents` | Firebase ID token | Partner | — | Source reviewed | NOT TESTED |
| 105 | Partner document access permissions | `app/firebase_rtdb.py` | `app/firebase_rtdb.py` | `partnerDocuments` (RTDB Storage) | Firebase ID token | Owner only | Firebase Storage | Firebase rules tests | Rules NOT deployed |
| 106 | Partner cannot access another's KYC | `app/firebase_rtdb.py` | `app/firebase_rtdb.py` | `partnerDocuments` | Firebase ID token | Owner only | Firebase Storage | Firebase rules tests | Rules NOT deployed |
| 107 | Partner dashboard statistics | `src/screens/PartnerDashboard.jsx` | `routers/partner.py` | `partners`, `bookings` | Firebase ID token | Partner | — | `sec` | PASS |
| 108 | Partner earnings | `src/components/PartnerPayouts.jsx` | `routers/payouts.py` | `partner_withdrawals`, `booking_payouts` | Firebase ID token | Partner / Finance | RazorpayX | `test_marketplace.py` | PASS (fake) |
| 109 | Partner booking counts | `src/screens/PartnerDashboard.jsx` | `routers/partner.py` | `bookings` | Firebase ID token | Partner | — | `sec` | PASS |
| 110 | Partner completed jobs | `src/screens/PartnerDashboard.jsx` | `routers/partner.py` | `bookings` | Firebase ID token | Partner | — | `sec` | PASS |
| 111 | Partner pending jobs | `src/screens/PartnerDashboard.jsx` | `routers/partner.py` | `bookings` | Firebase ID token | Partner | — | `sec` | PASS |
| 112 | Partner rejected jobs | `src/screens/PartnerDashboard.jsx` | `routers/partner.py` | `bookings` | Firebase ID token | Partner | — | `sec` | PASS |
| 113 | Partner performance information | `src/screens/PartnerDashboard.jsx` | `routers/partner.py` | `partners` (reliability score) | Firebase ID token | Partner | — | Source reviewed | NOT TESTED |
| 114 | Partner availability | `src/screens/PartnerDashboard.jsx` | `routers/partner.py` | `partners` (working_hours) | Firebase ID token | Partner | — | `test_working_hours.py` (16) | PASS |
| 115 | Partner profile settings | `src/screens/ProfileScreen.jsx` | `routers/partner.py` | `partners`, `users` | Firebase ID token | Partner | Firebase | `sec` | PASS |
| 116 | Partner incoming booking requests | `src/screens/PartnerDashboard.jsx` | `routers/jobs.py` | `bookingRequests` (RTDB) | Firebase ID token | Partner | Firebase RTDB | `test_marketplace.py` | PASS |
| 117 | Partner accept booking | `src/screens/PartnerDashboard.jsx` | `routers/jobs.py`, `app/lifecycle.py` | `bookings` | Firebase ID token | Partner | Firebase RTDB | `test_marketplace.py` | PASS |
| 118 | Partner reject booking | `src/screens/PartnerDashboard.jsx` | `routers/jobs.py`, `app/lifecycle.py` | `bookings` | Firebase ID token | Partner | Firebase RTDB | `test_marketplace.py` | PASS |
| 119 | Partner booking details | `src/screens/PartnerDashboard.jsx` | `routers/jobs.py` | `bookings`, `booking_details` | Firebase ID token | Partner | — | `test_marketplace.py` | PASS |
| 120 | Partner customer information visibility | `src/screens/PartnerDashboard.jsx` | `routers/partner.py` (contact rule) | `users`, `partners` | Firebase ID token | Partner / booking customer | — | `sec` (BUG-08) | PASS |
| 121 | Partner job status updates | `src/components/PartnerJobPanel.jsx` | `app/lifecycle.py` | `booking_status_history` | Firebase ID token | Partner | Firebase RTDB | `test_marketplace.py` | PASS |
| 122 | Partner arrival verification | `src/components/PartnerJobPanel.jsx` | `app/otp.py` | `orderVerifications` | Firebase ID token | Partner | Firebase RTDB | `test_marketplace.py` | PASS |
| 123 | Partner completion verification | `src/components/PartnerJobPanel.jsx` | `app/otp.py` | `orderVerifications` | Firebase ID token | Partner | Firebase RTDB | `test_marketplace.py` | PASS |
| 124 | Partner job cancellation | `src/components/PartnerJobPanel.jsx` | `routers/jobs.py` | `bookings` | Firebase ID token | Partner | — | `test_marketplace.py` | PASS |
| 125 | Partner booking history | `src/screens/PartnerDashboard.jsx` | `routers/partner.py` | `bookings` | Firebase ID token | Partner | — | `sec` | PASS |
| 126 | Partner cannot accept another's booking | `routers/jobs.py` | `routers/jobs.py` | `bookings` | Firebase ID token | Partner (owner) | — | `sec` | PASS |
| 127 | Arrival OTP generation | `app/otp.py` | `app/otp.py` | `orderVerifications` | Firebase ID token | Booking party | — | `test_marketplace.py` (workflow 2) | PASS |
| 128 | Arrival OTP expiration | `app/otp.py` | `app/otp.py` | `orderVerifications` | Firebase ID token | Booking party | — | `test_marketplace.py` | PASS |
| 129 | Arrival OTP validation | `app/otp.py` | `app/otp.py` | `orderVerifications` | Firebase ID token | Booking party | — | `test_marketplace.py` | PASS |
| 130 | Invalid arrival OTP rejection | `app/otp.py` | `app/otp.py` | `orderVerifications` | Firebase ID token | Booking party | — | `test_marketplace.py` | PASS |
| 131 | Repeated arrival OTP attempts | `app/otp.py` | `app/otp.py` | `orderVerifications` | Firebase ID token | Booking party | — | `test_marketplace.py` | PASS |
| 132 | Arrival OTP rate limiting | `app/rate_limit.py` | `app/rate_limit.py` | — | — | — | — | `test_hardening.py` | PASS |
| 133 | Arrival OTP reuse prevention | `app/otp.py` (`last_used_step`) | `app/otp.py` | `orderVerifications` | Firebase ID token | Booking party | — | `test_marketplace.py` | PASS |
| 134 | Completion OTP generation | `app/otp.py` | `app/otp.py` | `orderVerifications` | Firebase ID token | Booking party | — | `test_marketplace.py` (workflow 4) | PASS |
| 135 | Completion OTP expiration | `app/otp.py` | `app/otp.py` | `orderVerifications` | Firebase ID token | Booking party | — | `test_marketplace.py` | PASS |
| 136 | Completion OTP validation | `app/otp.py` | `app/otp.py` | `orderVerifications` | Firebase ID token | Booking party | — | `test_marketplace.py` | PASS |
| 137 | Invalid completion OTP rejection | `app/otp.py` | `app/otp.py` | `orderVerifications` | Firebase ID token | Booking party | — | `test_marketplace.py` | PASS |
| 138 | Completion OTP booking association | `app/otp.py` | `app/otp.py` | `orderVerifications` | Firebase ID token | Booking party | — | `test_marketplace.py` | PASS |
| 139 | Completion OTP partner association | `app/otp.py` | `app/otp.py` | `orderVerifications` | Firebase ID token | Partner | — | `test_marketplace.py` | PASS |
| 140 | Completion OTP customer association | `app/otp.py` | `app/otp.py` | `orderVerifications` | Firebase ID token | Customer | — | `test_marketplace.py` | PASS |
| 141 | Status transition restrictions | `app/lifecycle.py` | `app/lifecycle.py` | `booking_status_history` | Firebase ID token | Booking party | — | `test_marketplace.py` | PASS |
| 142 | No completion without valid verification | `app/lifecycle.py` | `app/lifecycle.py` | `bookings` | Firebase ID token | Booking party | — | `test_marketplace.py` | PASS |
| 143 | No bypass of arrival verification | `app/lifecycle.py` | `app/lifecycle.py` | `bookings` | Firebase ID token | Booking party | — | `test_marketplace.py` | PASS |
| 144 | Concurrent OTP requests | `app/otp.py` | `app/otp.py` | `orderVerifications` | Firebase ID token | — | — | `test_marketplace.py` | NOT TESTED (load) |
| 145 | OTP replay attempts | `app/otp.py` | `app/otp.py` | `orderVerifications` | Firebase ID token | Booking party | — | `test_marketplace.py` | PASS |
| 146 | Earnings calculation | `app/ledger.py`, `app/tax.py` | `routers/payouts.py` | `booking_payouts` | Firebase ID token | Partner / Finance | — | `test_marketplace.py` | PASS |
| 147 | Commission calculation | `app/tax.py` (`calculate_split`) | `routers/payouts.py` | `booking_payouts` | Firebase ID token | Finance | — | `PAYMENT_TEST_REPORT §2` | PASS |
| 148 | Partner payout records | `routers/payouts.py` | `routers/payouts.py` | `partner_withdrawals` | Firebase ID token | Partner / Finance | RazorpayX | `test_marketplace.py` | PASS |
| 149 | Payout status | `routers/payouts.py` | `routers/payouts.py` | `partner_withdrawals` | Firebase ID token | Partner / Finance | RazorpayX | `test_marketplace.py` | PASS |
| 150 | Failed payout | `routers/payouts.py` | `routers/payouts.py` | `partner_withdrawals` | Firebase ID token | Finance | RazorpayX | `test_marketplace.py` | PASS |
| 151 | Duplicate payout requests | `routers/payouts.py` | `routers/payouts.py` | `partner_withdrawals` | Firebase ID Token | Finance | RazorpayX | `test_marketplace.py` | PASS |
| 152 | Payout retry handling | `app/payouts.py` | `routers/payouts.py` | `partner_withdrawals` | Firebase ID Token | Finance | RazorpayX | `test_marketplace.py` | PASS |
| 153 | Payout idempotency | `app/payouts.py` (idempotency key) | `routers/payouts.py` | `partner_withdrawals` | Firebase ID Token | Finance | RazorpayX | `test_marketplace.py` | PASS |
| 154 | Transaction reconciliation | `app/ledger.py` | `routers/admin_finance.py` | `financial_ledger` | Firebase ID Token | Finance / Super Admin | — | `test_marketplace.py` | PASS |
| 155 | Refund adjustments | `app/ledger.py` | `routers/admin_finance.py` | `financial_ledger`, `refunds` | Firebase ID Token | Finance | — | `test_marketplace.py` | PASS |
| 156 | No double payout for same transaction | `routers/payouts.py` (row lock) | `routers/payouts.py` | `partner_withdrawals`, `booking_payouts` | Firebase ID Token | Finance | RazorpayX | `test_marketplace.py` | PASS |
| 157 | Referral code generation | — | — | — | — | — | — | — | NOT IMPLEMENTED |
| 158 | Referral sharing | — | — | — | — | — | — | — | NOT IMPLEMENTED |
| 159 | Referral registration | — | — | — | — | — | — | — | NOT IMPLEMENTED |
| 160 | Duplicate referral attempts | — | — | — | — | — | — | — | NOT IMPLEMENTED |
| 161 | Referral eligibility | — | — | — | — | — | — | — | NOT IMPLEMENTED |
| 162 | Referral reward calculation | — | — | — | — | — | — | — | NOT IMPLEMENTED |
| 163 | Referral reward history | — | — | — | — | — | — | — | NOT IMPLEMENTED |
| 164 | Referral fraud prevention | — | — | — | — | — | — | — | NOT IMPLEMENTED |
| 165 | Admin login | `src/admin/AdminApp.jsx` | `routers/admin_core.py` | `admin_staff`, `admin_sessions` | Server session | Staff email allow-list | Firebase | `test_admin_dashboard.py` | PASS |
| 166 | Admin logout | `src/admin/AdminApp.jsx` | `routers/admin_core.py` | `admin_sessions` | Server session | Staff | — | `test_admin_dashboard.py` | PASS |
| 167 | Admin session expiry | `src/admin/AdminApp.jsx` | `routers/admin_core.py` | `admin_sessions` | Server session | Staff | — | `test_admin_dashboard.py` | PASS |
| 168 | Admin role validation | `src/admin/AdminApp.jsx` | `app/authz.py` | `admin_staff` | Server session | Role | — | `test_admin_dashboard.py` | PASS |
| 169 | Admin route protection | `src/admin/AdminApp.jsx` | All `/admin` routes | — | Server session | Permission | — | `sec` sweep | PASS |
| 170 | Admin unauthorized user access | `src/admin/AdminApp.jsx` | All `/admin` routes | — | Server session | Permission | — | `sec`, e2e Scenario H | PASS |
| 171 | Admin privilege escalation | `app/authz.py` | `app/authz.py` | `admin_staff` | Server session | Role | — | `sec` | PASS |
| 172 | Admin direct API without auth | All `/admin` routes | All `/admin` routes | — | None | — | — | `sec` | PASS |
| 173 | Admin dashboard statistics | `src/admin/sections/Dashboard.jsx` | `routers/admin_dashboard.py` | All tables | Server session | Super Admin | — | `test_admin_dashboard.py` (186) | PASS |
| 174 | Admin partner verification | `src/admin/sections/PartnerVerification.jsx` | `routers/admin_ops.py` | `partner_documents` | Server session | Super Admin | Firebase Storage | `test_admin_dashboard.py` | PASS |
| 175 | Admin customer management | `src/admin/sections/Users.jsx` | `routers/admin_people.py` | `users` | Server session | Super Admin / Support | — | `test_admin_dashboard.py` | PASS |
| 176 | Admin booking monitoring | `src/admin/sections/Bookings.jsx` | `routers/admin_ops.py` | `bookings` | Server session | Super Admin / Support | — | `test_admin_dashboard.py` | PASS |
| 177 | Admin financial monitoring | `src/admin/sections/Finance.jsx` | `routers/admin_finance.py` | `financial_ledger`, `payments` | Server session | Finance / Super Admin | — | `test_marketplace.py` | PASS |
| 178 | Admin evidence access | `src/admin/sections/ServiceEvidence.jsx` | `routers/admin_evidence.py` | `service_evidence` | Server session | OWNER | Supabase | `test_marketplace.py` | PASS |
| 179 | Admin complaint verification | `src/admin/sections/Disputes.jsx` | `routers/admin_disputes.py` | `complaints`, `dispute_history` | Server session | Support / Finance | — | `test_marketplace.py` | PASS |
| 180 | Admin audit logs | `src/admin/sections/AuditLogs.jsx` | `app/audit.py` | `admin_audit_log` | Server session | OWNER / Viewer | — | `test_admin_dashboard.py` | PASS |
| 181 | Admin staff management | `src/admin/sections/StaffAccess.jsx` | `routers/admin_people.py` | `admin_staff` | Server session | Super Admin | — | `test_admin_dashboard.py` | PASS |
| 182 | Admin MFA | `src/admin/mfa.jsx` | `backend/app/staff_mfa.py` | `staff_mfa` | Server session | OWNER / ALL staff | — | `test_hardening.py` | PASS |
| 183 | Admin add partner | `src/admin/sections/AddPartnerDialog.jsx` | `routers/admin_core.py` (`POST /admin/partners`) | `partners`, `users` | Server session | `partners` permission | Firebase sign-in | e2e Scenario I | PASS |
| 184 | Admin evidence retention | `src/admin/sections/` | `app/evidence_store.py` | `service_evidence` | Server session | OWNER | Supabase | `test_marketplace.py` | Button only |
| 185 | Admin notifications | `src/admin/sections/Notifications.jsx` | `app/messaging.py` | `notification_deliveries` | Server session | Support / Super Admin | — | Source reviewed | NOT TESTED |
| 186 | Admin marketing | `src/admin/sections/Marketing.jsx` | — | — | Server session | Super Admin | — | Source reviewed | NOT TESTED |
| 187 | Admin support | `src/admin/sections/Support.jsx` | — | — | Server session | Support / Super Admin | — | Source reviewed | NOT TESTED |
| 188 | Admin emergencies | `src/admin/sections/Emergencies.jsx` | `routers/emergency.py` | `emergency_requests` | Server session | Super Admin | — | Source reviewed | NOT TESTED |
| 189 | Admin reports | `src/admin/sections/Reports.jsx` | `routers/admin_insight.py` | All tables | Server session | Super Admin | — | `test_admin_dashboard.py` | PASS |
| 190 | Admin system monitoring | `src/admin/sections/SystemMonitoring.jsx` | `routers/admin_core.py` | — | Server session | Super Admin | — | `test_admin_dashboard.py` | PASS |
| 191 | Admin AI management | `src/admin/sections/AIManagement.jsx` | `routers/admin_insight.py` | `diagnoses` | Server session | Super Admin | Anthropic | Source reviewed | NOT TESTED |
| 192 | Admin locations | `src/admin/sections/Locations.jsx` | `app/working_hours.py` | `partners` (working_hours) | Server session | Super Admin | — | Source reviewed | NOT TESTED |
| 193 | Admin database explorer | `src/admin/sections/DatabaseExplorer.jsx` | `routers/admin_core.py` | All tables (blocked list) | Server session | OWNER only | — | `test_admin_dashboard.py` | PASS |
| 194 | Admin integrity | `src/admin/sections/Integrity.jsx` | `app/ledger.py` | `financial_ledger` | Server session | OWNER | — | `test_marketplace.py` | PASS |
| 195 | Admin OTP logs | `src/admin/sections/OtpLogs.jsx` | `app/otp.py` | `orderVerifications` | Server session | Super Admin | — | Source reviewed | NOT TESTED |
| 196 | Admin settings | `src/admin/sections/SystemSettings.jsx` | `routers/app_config.py` | `app_config` | Server session | Super Admin | — | `test_admin_dashboard.py` | PASS |
| 197 | Phone booking (IVR) | `src/screens/OfflineModeScreen.jsx` | `app/ivr/phone_bookings.py`, `routers/ivr.py` | `bookings` (source=phone) | None (server-only) | Server | Twilio | Source reviewed | NOT TESTED |
| 198 | Push notifications | — | — | `notifications` | Firebase ID token | User | FCM (missing) | — | NOT IMPLEMENTED (BUG-27) |
| 199 | Referrals (customer) | — | — | — | — | — | — | — | NOT IMPLEMENTED |
| 200 | Referrals (partner) | — | — | — | — | — | — | — | NOT IMPLEMENTED |
| 201 | Discounts/coupons | — | `app/tax.py` | `booking_details` (discount column) | — | — | — | — | NOT IMPLEMENTED |
| 202 | AI diagnosis (photo triage) | `src/screens/DiagnoseScreen.jsx` | `routers/diagnosis.py`, `app/ai_diagnosis.py` | `diagnoses` | Firebase ID token | Booking party | Anthropic | `test_diagnosis.py` (27) | PASS (fake), Real NOT TESTED |
| 203 | Evidence retention purge | `src/admin/sections/` | `app/evidence_store.py` | `service_evidence` | Server session | OWNER | Supabase | `test_marketplace.py` | Manual button |
| 204 | Android app build | `android/` | — | — | — | — | Capacitor | Source inspected | Device NOT TESTED |
| 205 | Android voice input (Gnani) | `src/components/VoiceAssistant.jsx` | `routers/speech.py` | — | Firebase ID token | — | Gnani API | Source reviewed | NOT TESTED |
| 206 | Android video calls (TURN) | `src/components/VideoCall.jsx` | — | — | Firebase ID token | — | TURN (optional) | Source reviewed | NOT TESTED |

---

## Summary Counts

| Category | Count |
|----------|-------|
| Total features inventoried | 206 |
| Implemented & tested (PASS) | ~150 |
| Partially tested (PARTIAL) | ~10 |
| Blocked (needs credentials/infrastructure) | ~20 |
| Not implemented | 9 (referrals ×2, discounts, address book, push notifications, etc.) |
| Not tested (source only) | ~25 |
