# Dependency and Secrets Audit Report — GigEzee

**Source:** `package.json`, `backend/requirements.txt`, `reports/security-2026-12-06/VULNERABILITY_REPORT.md`, `reports/SECURITY_REPORT.md`, `reports/SECURITY_CONFIGURATION_GUIDE.md`  
**Mode:** READ-ONLY — source inspection + audit results from QA pass 2 December 2026  
**Secrets:** Never printed in this report

---

## 1. Frontend Dependencies (`package.json`)

### Production Dependencies

| Package | Version | Purpose |
|---------|---------|---------|
| @capacitor/android | ^8.5.2 | Android wrapper |
| @capacitor/cli | ^8.5.2 | Capacitor CLI |
| @capacitor/core | ^8.5.2 | Capacitor core |
| @supabase/supabase-js | ^2.116.0 | Supabase client (Google sign-in, avatars) |
| ai | ^7.1.1 | AI SDK |
| clsx | ^2.1.1 | Utility |
| firebase | ^11.3.1 | Firebase Auth, RTDB, Storage |
| leaflet | ^1.9.4 | Map display |
| lucide-react | ^0.475.0 | Icons |
| react | ^18.3.1 | UI framework |
| react-dom | ^18.3.1 | UI framework |
| react-leaflet | ^4.2.1 | Map bindings |

### Dev Dependencies

| Package | Version | Purpose |
|---------|---------|---------|
| @playwright/test | ^1.65.2 | E2E testing |
| @vitejs/plugin-react | ^4.3.4 | Vite React plugin |
| autoprefixer | ^10.4.20 | CSS prefixing |
| postcss | ^8.5.1 | CSS processing |
| tailwindcss | ^3.4.17 | CSS framework |
| vite | ^6.1.0 | Build tool |

### Overrides

| Package | Version | Reason |
|---------|---------|--------|
| @grpc/grpc-js | ^1.14.7 | Security fix (SA-05) |

---

## 2. Backend Dependencies (`backend/requirements.txt`)

| Package | Version | Purpose |
|---------|---------|---------|
| fastapi | 0.141.1 | Web framework |
| uvicorn | 0.52.3 | ASGI server |
| SQLAlchemy | 2.0.49 | ORM |
| psycopg2-binary | 2.9.13 | PostgreSQL driver |
| pydantic | 2.13.4 | Data validation |
| python-multipart | 0.0.34 | Form parsing |
| email-validator | 2.3.0 | Email validation |
| python-dotenv | 1.2.2 | Env loading |
| requests | 2.34.2 | HTTP client |
| PyJWT | 2.15.1 | JWT handling |
| cryptography | 50.0.0 | Encryption |
| firebase-admin | 7.7.0 | Firebase Admin SDK |
| anthropic | 1.15.0 | Claude AI |
| bcrypt | 5.1.0 | Password hashing (recovery codes) |

---

## 3. Dependency Vulnerability Scan Results

### npm audit (6 Dec 2026)

| State | Count | Details |
|-------|-------|---------|
| Before fixes | 7 | 5 High, 2 Moderate |
| After fixes | 3 | 1 High, 2 Moderate |
| Remaining | 3 | All inside Capacitor build tool (`tar`, `glob`, `minimatch`) |

**SA-10 (Low, accepted):** `tar` 7.5.24 (High: path escapes) and `rimraf` → `glob`/`minimatch` (Moderate). CLI runs only on developer machine, unpacks its own templates. Fix needs `tar` 8; newest Capacitor CLI (9.1.0) still requires `tar` 7.

### pip-audit (6 Dec 2026)

| Result | Details |
|--------|---------|
| Clean | No known vulnerabilities (13 pinned packages) |

---

## 4. Secrets Audit

### Secret Pattern Search Across Git History

| Scope | Result |
|-------|--------|
| 12 secret patterns searched | Anthropic, Razorpay live/test, private keys, service-account keys, Postgres URLs with passwords, Supabase service-role JWTs, Twilio, Gnani, GIGEZEE/Razorpay secrets in files, Firebase web keys |
| Commits scanned | All 220 commits |
| Matches found | **0** |
| Search validation | Confirmed working by matching a known string (37 files) |

### Secrets Inside Committed APKs

| Scope | Result |
|-------|--------|
| APKs unpacked and scanned | `apks/gigezee-member.apk`, `apks/gigezee-partner.apk` |
| Matches found | **0** |

### Secrets in Built Bundles

| Bundle | console.log | console.debug | PARTNER BOOKING DATA |
|--------|-------------|---------------|---------------------|
| `dist` (customer app) | 0 | 0 | 0 |
| `admin-portal/dist` | 0 | 0 | 0 |
| Live web app (before deploy) | 13 | present | present |

### VITE_ Variables (Public — Shipped in Browser Bundle)

| Variable | Status | Risk |
|----------|--------|------|
| `VITE_FIREBASE_API_KEY` | Public by design (Firebase) | Low |
| `VITE_FIREBASE_AUTH_DOMAIN` | Public by design | Low |
| `VITE_FIREBASE_DATABASE_URL` | Public by design | Low |
| `VITE_FIREBASE_PROJECT_ID` | Public by design | Low |
| `VITE_FIREBASE_STORAGE_BUCKET` | Public by design | Low |
| `VITE_FIREBASE_MESSAGING_SENDER_ID` | Public by design | Low |
| `VITE_FIREBASE_APP_ID` | Public by design | Low |
| `VITE_BACKEND_URL` | Public by design | Low |
| `VITE_SUPABASE_URL` | Public by design | Low |
| `VITE_SUPABASE_ANON_KEY` | Public by design — RLS blocks all reads | Low (RLS enforced) |
| `VITE_RAZORPAY_KEY_ID` | Public by design — key ID only | Low |
| `VITE_GA_MEASUREMENT_ID` | Optional — unset | None |
| `VITE_SENTRY_DSN` | Optional — unset | None |
| `VITE_APP_VERSION` | Optional — unset | None |
| `VITE_OSRM_URL` | Optional — unset | None |
| `VITE_TURN_URLS/USERNAME/CREDENTIAL` | Optional — unset | None (SA-12) |
| `VITE_ADMIN_PORTAL_URL` | Optional — unset | None |
| `AI_GATEWAY_API_KEY` | In `.env.local` — NOT VITE_-prefixed, not bundled | Low |

### Backend Secrets (Server-Only — Never in Bundle)

| Variable | Status | Risk if Exposed |
|----------|--------|-----------------|
| `DATABASE_URL` | Required | High — full DB access |
| `SUPABASE_SERVICE_ROLE_KEY` | Required | Critical — bypasses RLS |
| `FIREBASE_PROJECT_ID` | Required | Medium |
| `ALLOWED_ORIGINS` | Required | Medium |
| `RAZORPAY_KEY_ID/SECRET` | Required | Critical — payment access |
| `RAZORPAY_WEBHOOK_SECRET` | Required | High — webhook forgery |
| `GNANI_API_KEY` | Optional | Medium |
| `GIGEZEE_SECRET_KEY` | Required (32+ chars) | Critical — code hashing, MFA encryption |
| `GIGEZEE_ADMIN_EMAILS` | Required | High — admin access |
| `TWILIO_AUTH_TOKEN` | Optional | High — SMS spoofing |
| `SMTP_HOST/USER/PASSWORD` | Optional | High — email spoofing |
| `FIREBASE_SERVICE_ACCOUNT` | Optional | Critical — Firebase admin access |
| `GIGEZEE_BACKUP_KEY` | Optional | Critical — backup decryption |

---

## 5. Dependency & Secrets Open Issues

| ID | Severity | Description |
|----|----------|-------------|
| SA-05 | Low (npm: High) | `@grpc/grpc-js` advisories — fixed via override to 1.14.7 |
| SA-10 | Low | `tar`, `glob`, `minimatch` in Capacitor CLI — accepted |
| npm audit remaining | Low | 3 build-tool-only advisories |
| Bundle size | — | 1.4 MB uncompressed; supabase-js 226 kB loaded on every start (BUG-25) |

---

## 6. Dependency & Secrets Verdict

**Classification: SECRETS SECURE; DEPENDENCY ADVISORIES MINIMAL**

- No secrets in 220 commits or in committed APKs.
- `pip-audit` clean.
- `npm audit` down to 3 build-tool-only advisories (accepted).
- All `VITE_` variables are publishable by design.
- Backend secrets are server-only.
