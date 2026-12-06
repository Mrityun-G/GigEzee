# Production readiness (security view, 6 December 2026)

## Verdict

| Stage | Ready? | What it takes |
|---|---|---|
| **Keep running as today** (test payments, a small set of real users) | **Yes, once this branch is merged** | Checklist A |
| **Open to the public, test payments** | **Yes, after the Firebase and Render steps** | Checklist A–C, plus Supabase step 11 |
| **Real money** | **Not yet** | The above, plus live Razorpay keys, a live webhook and one real payment and refund checked end to end (checklist G) |
| **Fully hardened** | **Later** | Old app builds retired, then server codes forced and the old-app rule switched off (checklist F) |

No Critical issue is open. The one open High (SA-07, old-app codes) can't be closed in code without breaking phones on old builds. It closes with two switches once those builds are gone.

## Ready

| Area | Evidence |
|---|---|
| Access control on the API | 193 of 210 routes need a sign-in; the 17 public ones were reviewed; route-wide sweeps pass (53) |
| Payments | Signatures, amount re-check, webhook HMAC and replay protection, append-only ledger; 192 marketplace checks pass on SQLite and on Postgres |
| Database exposure | RLS on every table with no policies, and browser grants revoked, on every start |
| Secrets | None in 220 commits or in the APKs; production start-up refuses to run without the required ones |
| Uploads through the API | Type taken from the bytes, size caps, random ids, `nosniff` |
| Staff accounts | Verified email, allow-list, revocable sessions, 2FA available, everything audited |
| Monitoring | Security Events and Audit Logs in the admin portal |
| Recovery | Encrypted backups, plus a restore tool that refuses to overwrite data |
| Firebase rules (in the repository) | 94 emulator checks pass, including the fixes from this audit |
| Dependencies | `pip-audit` clean; npm down to 3 build-tool-only advisories |

## Not ready until done

| Gap | Risk if skipped | Step |
|---|---|---|
| Repository Firebase rules not deployed | The protections in the "Firebase rules" row aren't live | Checklist 3–5 |
| `GIGEZEE_ENV` not `production` | `/docs` public; a missing secret only warns instead of stopping the server | Checklist 10 |
| `profile-photos` upload policy | Anyone with the public key can upload any file to the public bucket | Checklist 11 |
| Staff 2FA not required | One phished staff password opens refunds, payouts and personal data | Checklist 13 |
| Live Razorpay never exercised | Unknown behaviour with real money | Checklist 19 |
| Old app builds in use | A partner on an old build can confirm their own arrival and completion (SA-07) | Checklist 16–18 |

## Accepted risks

| Risk | Why accepted | Revisit |
|---|---|---|
| `tar` advisories in the Capacitor CLI (SA-10) | Build-time only, unpacks its own templates; no compatible fix yet | When Capacitor supports `tar` 8 |
| Storage files readable by any signed-in user with the link | Storage rules can't see booking membership; links are random and only shared within the booking | If files move behind the backend |
| Web app CSP doesn't restrict scripts (SA-11) | No XSS sink found; a strict policy needs a staged roll-out | Next release |
| Render free plan | Spins down when idle and has no autoscaling; rate limits and the request guard protect the process | Before a marketing push |

## Sign-off

Deploying anything above is the owner's decision (execution rule 20). This report doesn't deploy, and nothing in this audit was deployed.
