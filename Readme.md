GigEzee (formerly **KOODAM**) is a community home-services marketplace connecting customers with verified local service partners across categories including **Cleaning & Sanitize**, **Electrical Works**, **Plumbing & Repair**, **AC & Appliance**, **Carpentry & Decor**, **Painting & Decor**, **Tech & Wi-Fi**, and **Elder & Pets**, along with emergency community assistance.
## Live Portals

Hosted on Google Cloud (see [docs/DEPLOY-GOOGLE-CLOUD.md](docs/DEPLOY-GOOGLE-CLOUD.md)):

- **Customer App:** https://gigezee-518310.web.app/
- **Partner Portal:** https://gigezee-518310.web.app/partner
- **Admin Portal:** https://gigezee-518310-admin.web.app/ *(standalone build of `admin-portal/`; see [docs/ADMIN-PORTAL.md](docs/ADMIN-PORTAL.md))*
- **API:** https://gigezee-api-157592341372.asia-south1.run.app/health

The older Vercel addresses (koodam-app.vercel.app and gigezee-admin-portal.vercel.app) redirect to these sites; keep both Vercel projects so old links work.



## Key Features

- **Customer, Partner & Admin Portals** — Dedicated flows for customers (`/`), service partners (`/partner` or `VITE_PORTAL=partner`), and staff operations (`src/admin` / `admin-portal/`).
- **AI Problem Diagnosis** — Customers can photograph a repair issue for automated diagnosis and service matching powered by Cohere Command A Vision (`COHERE_API_KEY`, with Anthropic Claude via `ANTHROPIC_API_KEY` retained for future use and an optional canned dev mode via `GIGEZEE_FAKE_AI`).
- **Live GPS Tracking & Nearby Map** — Real-time partner availability, neighborhood discovery, and live job tracking using Firebase Realtime Database and Google Maps (`VITE_GOOGLE_MAPS_API_KEY`, see `docs/GOOGLE-MAPS.md`), or Leaflet/OpenStreetMap with OSRM routing while no key is set.
- **Double OTP Verification & Job Evidence** — Server-issued arrival and completion codes (`POST /jobs/{order}/arrival/*` and `completion/*`) with optional Twilio SMS delivery, plus before/during/after photo and video evidence uploads stored in Supabase Storage.
- **Payments, Ledger & Partner Payouts** — Razorpay checkout and webhook verification, cash job confirmation, refunds, an append-only financial ledger, configurable trust fee and platform commission, and partner payouts/withdrawals via Razorpay Route and RazorpayX.
- **Offline Phone Booking (IVR)** — Twilio-powered voice booking flow for customers without smartphones.
- **In-App Chat & Video Calling** — Real-time order chat and WebRTC video calls (with optional TURN relay configuration).
- **Multi-Language & Voice Support** — UI translations for **English**, **Tamil**, and **Kannada** (`src/lib/translations.js`), plus voice input (Azure Speech, Sarvam or Gnani, see `docs/SPEECH-TO-TEXT.md`).
- **Book for Family & Referrals** — Book services on behalf of children, parents, or relatives, plus customer and partner referral flows.
- **Trust, Safety & Staff Governance** — Partner KYC review (Aadhaar, PAN, Voter ID, police certificate), working hours, strikes/suspensions, customer complaints & disputes, role-based admin permissions, staff MFA recovery codes, and audit logs.
- **Android APKs** — Packaged with Capacitor (`in.gigezee.app` for customers, `in.gigezee.partner` for partners) to build separate Customer (`gigezee-member.apk`) and Partner (`gigezee-partner.apk`) Android builds.

---

## Tech Stack

- **Frontend:** React 18, Vite 6, Tailwind CSS 3, Google Maps, Leaflet / React-Leaflet, Lucide Icons, Capacitor 8 (Android)
- **Backend:** FastAPI, Uvicorn, SQLAlchemy 2, Pydantic, Python
- **Auth, Data & Storage:** Firebase Authentication, Firebase Realtime Database, Firebase Storage, Supabase (PostgreSQL & Storage)
- **Integrations:** Razorpay / RazorpayX, Twilio (SMS & IVR), Cohere Vision / Anthropic Claude, Azure Speech-to-Text
- **Testing:** Node test runner, Python test suites (`backend/tests/`), Playwright (`test:e2e`), Firebase Emulator rules tests (`test:rules`)

---

## Repository Layout

```text
├── src/                  # Customer & partner React app + src/admin/ staff portal
├── admin-portal/         # Standalone Vercel root for the Admin Portal build
├── android/              # Capacitor Android project
├── backend/              # FastAPI backend, SQLAlchemy models, routers, migrations & tests
│   ├── app/              # API routers, models, auth, ledger, escalations, config
│   ├── migrations/       # SQL & Python database/RLS/storage migrations
│   ├── scripts/          # Backup, restore & backfill utilities
│   └── tests/            # Backend unit, security, marketplace & demo server scripts
├── docs/                 # API, Admin Portal & Marketplace architecture docs
├── firebase/             # Realtime Database & Storage security rules + emulator tests
├── tests/                # Frontend unit tests, test runner & Playwright E2E specs
└── tools/                # APK build script (build-apks.mjs)
```

---

## Local Development

### 1. Environment Variables

Copy the example environment files and fill in your credentials:

- Frontend: copy `.env.example` to `.env`
- Backend: copy `backend/.env.example` to `backend/.env`

> Never put server secrets (`DATABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `RAZORPAY_KEY_SECRET`, `COHERE_API_KEY`, `ANTHROPIC_API_KEY`, `AZURE_SPEECH_KEY`, `SARVAM_API_KEY`, `GNANI_API_KEY`, `TWILIO_AUTH_TOKEN`, `GIGEZEE_SECRET_KEY`) in `.env` `VITE_*` variables—they belong in `backend/.env`.

### 2. Run the Backend

```bash
cd backend
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# macOS/Linux:        source .venv/bin/activate
pip install -r requirements.txt
python -m uvicorn app.main:app --port 8000 --reload
```

When `GIGEZEE_ENV` is not set to `production`, interactive FastAPI docs are available at `http://127.0.0.1:8000/docs`.

### 3. Run the Frontend

From the repository root:

```bash
npm install
npm run dev
```

- Customer app: `http://localhost:5173/`
- Partner portal: `http://localhost:5173/partner`
- Admin portal (standalone dev server): `npm run dev:admin` → `http://localhost:5174/`

### 4. Local Admin Portal Demo (No Live Services Required)

To try the admin portal locally against a seeded throwaway SQLite database without connecting to Supabase or Firebase:

```bash
# Terminal 1 (from backend/)
python tests/dev_admin_demo.py

# Terminal 2 (from repository root, PowerShell)
$env:VITE_ADMIN_DEMO="1"; $env:VITE_BACKEND_URL="http://127.0.0.1:8011"; npm run dev:admin
```

---

## Building

### Web Builds

```bash
npm run build        # Builds customer & partner app into dist/
npm run build:admin  # Builds standalone admin portal into admin-portal/dist/
```

### Android APKs

```bash
npm run apk                      # API from .env.production's VITE_BACKEND_URL
# Or point the APKs at another API:
# BACKEND=https://gigezee-api-157592341372.asia-south1.run.app npm run apk
# BACKEND=local npm run apk      # laptop backend on the Wi-Fi network
```

Outputs `apks/gigezee-member.apk` and `apks/gigezee-partner.apk`.

---

## Testing

```bash
npm test          # Runs app build check, JS unit tests, and backend test suites
npm run test:e2e  # Runs Playwright end-to-end browser tests
npm run test:rules # Runs Firebase Realtime DB & Storage rules tests (requires Java)
```

---

## Further Documentation

- [GO-LIVE.md](GO-LIVE.md) — Production setup, Supabase RLS, Firebase rules, backups & release checklist
- [docs/ADMIN-PORTAL.md](docs/ADMIN-PORTAL.md) — Admin portal roles, sessions & standalone deployment
- [docs/API.md](docs/API.md) — Marketplace job verification, payments, refunds & evidence API reference
- [docs/MARKETPLACE-ARCHITECTURE.md](docs/MARKETPLACE-ARCHITECTURE.md) — System architecture & data flow
- [docs/MARKETPLACE-DELIVERY.md](docs/MARKETPLACE-DELIVERY.md) — Marketplace delivery details
- [DATABASE_MIGRATION_GUIDE.md](DATABASE_MIGRATION_GUIDE.md) — Database schema migration instructions
- [SECURITY_CONFIGURATION_GUIDE.md](SECURITY_CONFIGURATION_GUIDE.md) — Security configuration reference
- [ROLLBACK_GUIDE.md](ROLLBACK_GUIDE.md) — Rollback procedures
