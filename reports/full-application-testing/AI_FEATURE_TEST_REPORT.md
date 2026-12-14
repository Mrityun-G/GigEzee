# AI Feature Test Report — GigEzee

**Source:** `backend/app/ai_diagnosis.py`, `backend/app/fake_diagnosis.py`, `src/screens/DiagnoseScreen.jsx`, `reports/TEST_CASES.md`, `reports/BUG_REPORT.md`  
**Mode:** READ-ONLY source inspection + automated test results  
**Real Anthropic API:** NOT called (no key configured in test environment)

---

## 1. AI Feature Overview

| Component | Detail |
|-----------|--------|
| Provider | Anthropic Claude (`claude-opus-5-5`) |
| Backend | `backend/app/ai_diagnosis.py` — `diagnose()` function |
| Frontend | `src/screens/DiagnoseScreen.jsx` |
| Admin | `src/admin/sections/AIManagement.jsx` |
| SDK | `ai: ^7.1.1` (frontend), `anthropic==1.15.0` (backend) |
| Config | `ANTHROPIC_API_KEY` (backend-only, never in bundle) |
| Fake mode | `GIGEZEE_FAKE_AI` — canned responses marked `[DEV FAKE]` |

---

## 2. AI Diagnosis Flow

1. Member photographs broken appliance + describes problem (text or voice)
2. Frontend sends image (base64) + note + language + available service titles to `POST /diagnosis/`
3. Backend calls Claude Opus 5.5 with system prompt + JSON schema
4. Returns structured triage: appliance, confidence, likely causes, questions, safety warning, urgency, service_title, summary_for_partner
5. App routes member to the correct service tile

---

## 3. AI Test Results

| ID | Scenario | Expected | Final Result | Baseline | Severity | Evidence |
|----|----------|----------|--------------|----------|----------|----------|
| TC-AI-01 | Successful diagnosis with valid photo + note | Structured JSON result | As expected | PASS | — | `test_diagnosis.py` (27) |
| TC-AI-02 | Malformed image type | Refused | Refused | PASS | — | `test_diagnosis.py` |
| TC-AI-03 | Missing model files / unavailable AI service | Fallback to canned or service selection | `DiagnosisUnavailable` raised | PASS | — | `test_diagnosis.py` |
| TC-AI-04 | AI service timeout | Timeout handling | `APIConnectionError` caught | PASS | — | `test_diagnosis.py` |
| TC-AI-05 | Abuse prevention (rate limiting) | Rate limited | `app/rate_limit.py` | PASS | — | `test_hardening.py` |
| TC-AI-06 | Real Anthropic API call | Real diagnosis | **NOT TESTED** — `ANTHROPIC_API_KEY` unset | — | — | — |
| TC-AI-07 | Fake AI mode | Canned `[DEV FAKE]` responses | Works | PASS | — | `fake_diagnosis.py` |

**AI test summary:** 6 PASS, 1 NOT TESTED (real API).

---

## 4. AI Safety Guardrails

| Guardrail | Implementation | Status |
|-----------|---------------|--------|
| No price estimates | System prompt forbids pricing | Code reviewed |
| No DIY repair instructions | System prompt forbids dismantling | Code reviewed |
| Safety warnings | `safety_warning` field for hazards | Code reviewed |
| Language support | English, Tamil, Kannada | `LANGUAGE_NAMES` dict |
| Service title validation | Must match available services exactly | `diagnose()` validates |
| Output schema | JSON schema enforced | `RESULT_SCHEMA` |
| Refusal handling | `stop_reason == "refusal"` checked | `diagnose()` |

---

## 5. AI-Specific Issues

| ID | Severity | Description |
|----|----------|-------------|
| `ANTHROPIC_API_KEY` unset | — | Production uses fake AI (canned responses) |
| Real API not tested | — | No key in test environment |
| Fake AI in production risk | — | `config.py` raises if `FAKE_AI` AND `IS_PRODUCTION` |
| supabase-js bundle size | P3 | 226 kB loaded on every start for Google sign-in only (BUG-25) |

---

## 6. AI Verdict

**Classification: LOGIC VERIFIED WITH FAKES; REAL API NOT TESTED**

- 27 diagnosis test checks pass.
- Safety guardrails, output validation, language support all implemented.
- `ANTHROPIC_API_KEY` not configured — production currently uses canned `[DEV FAKE]` responses.
- Real Claude API call never made; cannot verify latency, cost, or quality of real diagnoses.

**Production readiness for AI: NOT READY** until `ANTHROPIC_API_KEY` configured and real API tested.
