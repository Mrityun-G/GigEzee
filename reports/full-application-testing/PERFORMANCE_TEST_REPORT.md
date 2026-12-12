# Performance Test Report — GigEzee

**Source:** `reports/FINAL_QA_REPORT.md` §3, `reports/API_TEST_REPORT.md` §2, `reports/SECURITY_CONFIGURATION_GUIDE.md`  
**Mode:** READ-ONLY — source inspection + local benchmarks  
**Load testing against production:** NOT performed (per safety rules)

---

## 1. Performance Baseline (Local / Empty Database)

| Metric | Result | Evidence |
|--------|--------|----------|
| Backend start-up (tables, ALTERs, migrations 003+004, catalog seed) | 6.7 s | API_TEST_REPORT §2 |
| `GET /` | 488 ms (first request) | API_TEST_REPORT §2 |
| `GET /health` | 6 ms | API_TEST_REPORT §2 |
| `GET /health/ready` | ~11 ms | API_TEST_REPORT §2 |
| `GET /database-test` | ~11 ms | API_TEST_REPORT §2 |
| `GET /openapi.json` (first schema build) | 617 ms | API_TEST_REPORT §2 |
| `GET /services/` | 16 ms | API_TEST_REPORT §2 |
| `GET /config` | 11 ms | API_TEST_REPORT §2 |
| Simple reads | 6–16 ms locally | FINAL_QA_REPORT §3 |

---

## 2. Frontend Bundle Performance

| Component | Size | Notes |
|-----------|------|-------|
| Total bundle | ~1.4 MB uncompressed | GO-LIVE.md "Still open" |
| Gzipped | 365 KB | GO-LIVE.md "Still open" |
| Main chunk | 379 kB | FINAL_QA_REPORT §3 |
| Firebase | 407 kB | FINAL_QA_REPORT §3 |
| Supabase-js | 226 kB | Loaded on every start for Google sign-in only (BUG-25) |
| Leaflet map | 298 kB | Loads on demand |
| Admin portal | 124 kB | Loads on demand |

**Performance concern:** Single 1.4 MB chunk — slow first load on weak connections. Code-splitting map and Razorpay recommended (GO-LIVE.md).

---

## 3. Database Performance

| Check | Result | Evidence |
|-------|--------|----------|
| RLS on all tables | Adds minimal overhead | DATABASE_RLS_SECURITY_REPORT |
| Indexes on high-cardinality lookups | `ix_bookings_partner_id_status`, `ix_bookings_status_booking_time`, `ix_bookings_user_id`, `ix_partners_latitude_longitude` | main.py migration |
| N+1 queries | Not specifically audited | Source review only |
| Missing indexes | Not specifically audited | Source review only |
| Query performance under load | NOT TESTED | No isolated load environment |

---

## 4. Concurrency / Load

| Test | Result |
|------|--------|
| Concurrent booking requests | NOT TESTED — no isolated load environment |
| Concurrent partner acceptance | NOT TESTED |
| Duplicate payment events | Verified at code level (webhook idempotency) |
| High request volume | NOT TESTED |
| Rate limiting under burst | Per-process only (no Redis) |
| Load shedding (MAX_INFLIGHT) | Configurable, default 120 |

**Rate limiter limitation:** Per-process. On multiple Render workers, each worker allows the full quota independently. Redis recommended before scaling (GO-LIVE.md "Still open").

---

## 5. Memory / Resource Usage

| Check | Result |
|-------|--------|
| Memory leaks | NOT TESTED |
| Blocking operations | Synchronous routes run in thread pool (40 threads default) |
| Unhandled background tasks | Escalation sweeper runs on startup; flushes on shutdown |
| Connection pooling | Configurable (DB_POOL_SIZE=5, MAX_OVERFLOW=10) |

---

## 6. Performance Open Issues

| ID | Severity | Description |
|----|----------|-------------|
| Bundle size | — | 1.4 MB uncompressed; code-splitting recommended |
| supabase-js bundle | P3 | 226 kB loaded on every start for Google sign-in only (BUG-25) |
| Load testing | — | NOT TESTED — no isolated load environment |
| Rate limiter scaling | — | Per-process; Redis needed for multi-worker |
| Database index performance | — | NOT TESTED under production-sized data |

---

## 7. Performance Verdict

**Classification: LOCAL BASELINE GOOD; PRODUCTION LOAD NOT TESTED**

- Backend start-up 6.7 s; simple reads 6–16 ms — acceptable.
- Bundle size 1.4 MB may cause slow first load on weak connections.
- No load/performance testing against production or staging.
- Rate limiter is per-process — scaling concern.

**Blocker:** Performance testing requires an isolated staging environment with production-sized data.
