# Database security and access rules (6 December 2026)

GigEzee keeps data in three places, each with its own access rules:

| Store | Who talks to it | What protects it |
|---|---|---|
| Supabase Postgres (40 tables) | Only the backend, as the table owner | Row level security (RLS) on every table with **no policies**, and every grant to the browser roles (`anon`, `authenticated`) revoked |
| Supabase Storage | Only the backend for evidence; profile photos through a bucket policy | Private evidence bucket plus a restrictive policy; `profile-photos` policies in `002_storage_policies.sql` (manual) |
| Firebase Realtime Database (8 trees) | Both apps, live; the backend through its service account | `firebase/database.rules.json` |
| Firebase Storage (3 folders) | Both apps | `firebase/storage.rules` |

This audit changed the Realtime Database rules, the Storage rules and one database function. Every change is listed below (execution rule 18).

## 1. Supabase Postgres

**How it is protected**
- The browser uses Supabase only for Google sign-in (`src/lib/supabase.js`; the only calls are `supabase.auth.*`). It never reads a table.
- On every start, the backend applies `migrations/003_marketplace.sql` and `004_integrity.sql` in one transaction (`app/schema_upgrade.py`). `004_integrity.sql` loops over **every** table in `public`, turns on RLS and revokes all privileges from `anon` and `authenticated`. Tables created later get the same treatment at the next start.
- The staff tables (`admin_staff`, `admin_audit_log`, `user_sign_ins`) are also locked down by `app/main.py` the moment they are created.
- With RLS on and no policies, the public anon key that ships in the app can't read or change any row. The backend connects as the table owner, which RLS doesn't apply to.

**Checked in this audit**

| Check | Result |
|---|---|
| `SECURITY DEFINER` functions | None in any migration or in the code |
| Functions the browser can call over `/rpc` | `gigezee_ledger_is_append_only()` only; EXECUTE is revoked from `PUBLIC`, `anon` and `authenticated` (SEC-20) |
| Function `search_path` | Not pinned on that function. **Changed:** pinned to `''` (SA-06) |
| Ledger is append-only | A trigger refuses `UPDATE` and `DELETE` on `financial_ledger`; re-tested on Postgres after the change |
| SQL injection | All queries go through SQLAlchemy or bound parameters; the migrations use `format('%I')` on catalog names only (unchanged since the hardening pass) |
| Live RLS state | Not re-probed today. On 2 Dec, an anon `HEAD` on all 38 app tables returned 401 or 0 rows (`reports/SECURITY_REPORT.md` §3) |

### Change: `gigezee_ledger_is_append_only()` (SA-06)

```sql
CREATE OR REPLACE FUNCTION gigezee_ledger_is_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'financial_ledger is append-only: post an adjustment instead of %', TG_OP;
END;
$$ LANGUAGE plpgsql SET search_path = '';
```

- **Why:** a function without a fixed `search_path` resolves names through whatever path the caller has. This one names no table, so the risk was theoretical; pinning it clears the Supabase linter warning and protects any future edit.
- **Applied:** automatically, by the next backend start after deploy. No manual SQL is needed.
- **Tested:** on a throwaway local Postgres:
  - the marketplace suite passed 192/192;
  - `proconfig` = `search_path=""`;
  - `UPDATE` and `DELETE` on the ledger are still refused.
- **Rollback:** remove `SET search_path = ''` and redeploy; `CREATE OR REPLACE` puts the old definition back.

## 2. Supabase Storage

| Bucket | Access |
|---|---|
| `gigezee-evidence` | Private. A restrictive policy denies `anon` and `authenticated` everything; files are served through signed links that expire in minutes |
| `profile-photos` | Public read. The policy that let anyone upload any file is replaced by `migrations/002_storage_policies.sql`, which hasn't been run on the live project yet (**manual**, SEC-18) |

## 3. Firebase Realtime Database

**Who may read and write each tree** (✓ = allowed; ✗ = refused; "party" = the order's customer or partner):

| Tree | Read | Write | Changed today |
|---|---|---|---|
| `orders/<id>` | party (+ old-app rule) | party; the customer uid and partner can't change; server-code steps 4 and 5 need the server's verification | No |
| `bookingRequests/<partner>/<id>` | the partner, or the customer who sent it | same | No |
| `chats/<order>/messages/<id>` | party | **add only**; sender must be the writer | **Yes** (SA-02) |
| `calls/<order>` | party | party | No |
| `liveLocations/<order>` | party | **the order's partner only** | **Yes**: new (SA-01) |
| `orderVerifications/<order>` | party | ✗ (server only) | No |
| `partnerOwners/<partner>` | that partner | ✗ (server only) | No |
| `rulesConfig` | any signed-in user | ✗ (console only) | No |
| anything else | ✗ | ✗ | No |

"Old-app rule": orders without `customerUid` (made by app builds before 2 Dec) stay open to any signed-in user while `rulesConfig/legacyClients` isn't `false`. Their chats and live GPS follow the same switch. Old-app chat messages are append-only too.

### Change 1: chat messages are append-only, and the sender must be the writer (SA-02)

- **Before:** `.write` on `chats/<order>` let either party overwrite, delete or forge any message.
- **After:**
  - `.write` sits on `chats/<order>/messages/<message>` and needs `!data.exists() && newData.exists()`;
  - `.validate` requires `sender` and `ts`, with `sender === 'member'` only for the order's `customerUid` and `sender === 'partner'` only for its partner owner (either, on old-app orders);
  - only the ten fields the app writes are accepted, each type- and size-checked.
- **Tested:** 14 emulator checks; 8 of them fail on the old rules.

### Change 2: new `liveLocations/<order>` tree (SA-01)

- **Before:** no rule, so the root's `false` refused everything.
- **After:**
  - **read:** party;
  - **write and remove:** the order's partner owner (or anyone signed in, for old-app orders while the switch is on);
  - **validation:** `lat`, `lng` and `updatedAt` required and range-checked; optional `heading` and `speed` range-checked; other fields refused.
- **Tested:** 10 emulator checks; 6 fail on the old rules.

**How to deploy** (after this branch is merged and the partner-owner backfill has run):

```
npx firebase-tools@13 login
npx firebase-tools@13 deploy --only database --project koodam-5c95e
```

**Rollback:** redeploy the previous `firebase/database.rules.json` from git. The Firebase console also keeps a rules history.

## 4. Firebase Storage

| Folder | Read | Upload | Overwrite or delete |
|---|---|---|---|
| `partnerDocuments/<uid>/` | owner only | owner only; image or PDF, < 5 MB | owner |
| `repairPhotos/<order>/` | **one file at a time**, signed in | signed in; **JPEG, PNG or WebP**, < 5 MB | **✗** |
| `chatVideos/<order>/` | **one file at a time**, signed in | signed in; video, < 50 MB | **✗** |
| anything else | ✗ | ✗ | ✗ |

### Change 3: job photos and chat videos are upload-only (SA-03)

- **Before:** `allow read` (which includes listing) and `allow write` for anyone signed in. That allowed overwriting existing files and any `image/*` type, including SVG.
- **After:**
  - `allow get` only, so folders can't be listed;
  - `allow create` only when `resource == null`, i.e. no existing file can be replaced;
  - photos limited to `image/(jpeg|png|webp)`.
- **Tested:** 18 emulator checks; 5 fail on the old rules.

**How to deploy:** `npx firebase-tools@13 deploy --only storage --project koodam-5c95e`

**Rollback:** redeploy the previous `firebase/storage.rules` from git.

## 5. Not changed, and why

- **Old-app access** (`legacyClients`) stays on: turning it off now would lock out phones on old builds mid-job. It is a switch for the owner (SA-07).
- **Storage reads stay "any signed-in user with the link".** Storage rules can't see who is on a booking (that's in the Realtime Database), and the links are random and only shared inside the booking.
- **`print_job_files`**, the unknown live table from SEC-22, is still left for the owner to decide. Nothing was dropped (execution rule 9).
