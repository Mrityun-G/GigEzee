# GigEzee database test report

QA pass of 2 December 2026.

**Three environments**

| Where | How | Writes? |
|---|---|---|
| Live Supabase Postgres 17.6 | One connection in a `READ ONLY` transaction: metadata and counts, never row contents | None |
| Local Postgres 16 (pgserver), throwaway | Real migrations 003 and 004, the marketplace suite, a backend start-up | Yes (local only) |
| In-memory SQLite | Every backend suite | Yes (in memory) |

## 1. Live schema (read only)

- **Tables:** 39 public tables. They are the 38 the app defines plus `print_job_files`, which isn't in the code and has 0 rows.
- **Row level security:** on for **all 39**, with no policies. The browser roles therefore see nothing, which was confirmed through the REST API.
- **Grants:** `anon` and `authenticated` still hold grants on the 24 original tables (RLS blocks them anyway). Migration 004 revokes them at the next start.
- **Marketplace migration:** applied. All 14 tables, the `financial_ledger_append_only` trigger, 30 CHECK constraints, 59 foreign keys and 137 indexes are present.
- **Storage:** `gigezee-evidence` is private, with a 40 MB limit and a type list. `profile-photos` is public with **no limits**, and has the anon INSERT policy (BUG-12).

## 2. Live data integrity (counts only)

| Check | Result |
|---|---|
| Rows | 33 users (16 MEMBER, 17 PARTNER), 20 partners, 117 bookings, 58 reviews, 133 notifications |
| Partner rows whose user isn't a PARTNER | **3** (BUG-21) |
| Partner rows with no user / PARTNER users with no partner row | 0 / 0 |
| Bookings without booking_details | 0 |
| Paid bookings without a commission split | 0 of 43 |
| Paid bookings whose split doesn't add up to the amount paid (over ₹0.01) | 0 |
| Paid but not completed | 0 |
| Completed but unpaid | 14 (normal while payment is after the job) |
| Bookings with more than one review | **10**, each with exactly 2 reviews of the same rating (BUG-03) |
| Duplicate extra-part rows | 0 (already unique by constraint) |
| Duplicate payouts per booking | 0 (booking_id is the primary key) |
| Ratings outside 1–5; negative amounts | 0; 0 |
| Open bookings older than 7 days | **40**: 11 PENDING, 19 ACCEPTED, 10 IN_PROGRESS (BUG-16) |
| Financial ledger rows | **0**, while 43 bookings are paid (BUG-17) |
| `booking_details.lifecycle_status` | Empty on all 117 (BUG-17) |
| Withdrawals | 3 PAID, 1 FAILED, 1 REJECTED |
| Unpaid open bookings under ₹100 (signs of BUG-02 abuse) | 0 |

## 3. Migrations on real Postgres (local)

| Test | Result |
|---|---|
| `test_marketplace.py` on Postgres with migrations 003 and 004 (constraints, ledger trigger, RLS) | 192/192 |
| Migration 004 with a duplicate review present | No index created; both rows kept |
| Migration 004 once clean, run twice | `uq_reviews_booking_id` created once; a second review is then refused by the database |
| Backend start on an empty database with Supabase-style `anon` and `authenticated` roles | Started in 6.7 s; 38 tables; RLS off on none; anon can select from none. Before the fix, 21 tables had no RLS (BUG-20). |
| Unique guards present after start | `uq_booking_extra_charge`, `uq_booking_verifications_done`, `uq_escalation_booking_source`, `uq_partner_complaint_booking`, `uq_partner_document_type`, `uq_reviews_booking_id` |

## 4. Role and permission tests

| Rule | Result |
|---|---|
| Customer A can't read Customer B's records | PASS (API sweep) |
| Partner A can't read Partner B's jobs | PASS (API sweep, Firebase rules) |
| Partner can't change money records | PASS: payment state can only be set by Razorpay verification; the sync can't set PAID |
| Customer can't reach admin data | PASS (sweep and browser) |
| Unauthorized user can't read private evidence | PASS |
| Staff see only what their role allows | PASS (Viewer sweep, marketplace role tests) |
| RLS never disabled | Confirmed: this pass only turns it on |

## 5. Cleaning up the duplicate reviews (owner's decision; not run)

List them:

```sql
SELECT booking_id, count(*) AS reviews, min(created_at) AS first_at
FROM reviews GROUP BY booking_id HAVING count(*) > 1 ORDER BY first_at;
```

Keep the earliest review of each booking and remove the rest. Back up first, then run this in the Supabase SQL editor:

```sql
DELETE FROM reviews r
USING reviews keep
WHERE r.booking_id = keep.booking_id
  AND (keep.created_at, keep.id) < (r.created_at, r.id);
```

The next backend start then adds `uq_reviews_booking_id` by itself. Partner ratings are worked out from the reviews table, so the 10 affected partners' averages are corrected too.

## 6. Not tested

- Index performance under load: there is no isolated environment with production-sized data.
- True concurrent writes from two clients. The fixes add row locks; they were proven for correctness, not under load.
