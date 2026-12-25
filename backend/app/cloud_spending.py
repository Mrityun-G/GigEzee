"""
What Google Cloud costs, and how much free trial credit is used.

Google has no API for the credit left. The figures come from its billing
export instead: tables that Google keeps up to date in BigQuery, a few hours
to a day behind. deploy/gcp/deploy.sh spending makes the dataset, and the
export is switched on by hand in the Google Cloud console
(docs/DEPLOY-GOOGLE-CLOUD.md, section 10).

There is no key to keep: on Cloud Run the server signs in as its own
service account, which may only read that one dataset.
"""

import os
import re
import threading
import time
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

import requests
from google.auth.exceptions import GoogleAuthError

from app.config import NO_LIVE_SERVICES

DATASET = "gigezee_billing"

# The free trial, as the Google Cloud console shows it. The export doesn't
# say how big the credit is or when it ends.
CREDIT_TOTAL = 27732.0
TRIAL_STARTED = date(2026, 12, 21)
TRIAL_ENDS = date(2027, 3, 21)

INDIA = timezone(timedelta(hours=5, minutes=30))
DAYS_SHOWN = 30

API = "https://bigquery.googleapis.com/bigquery/v2"
SCOPES = ("https://www.googleapis.com/auth/bigquery",)
TABLE = re.compile(r"gcp_billing_export_v1_[A-Z0-9_]+")

# Google adds new costs a few times a day, so asking more often is waste.
# A dataset that is still empty is checked again sooner.
KEEP_SECONDS = 30 * 60
KEEP_WAITING_SECONDS = 60

# A mistake can never cost more than reading this much
MAX_BYTES = 10 * 1024 ** 3

_lock = threading.Lock()
_cache = {"until": 0.0, "value": None}


class SpendingUnavailable(RuntimeError):
    """Google couldn't be asked, or gave no usable answer."""


class NotSetUp(SpendingUnavailable):
    """The dataset isn't there, or this server may not read it."""


def connect():
    """(signed-in HTTP session, project id). Tests replace this."""
    # Cloud Run sets K_SERVICE; anywhere else there is nobody to sign in as
    if NO_LIVE_SERVICES or not os.getenv("K_SERVICE"):
        raise NotSetUp("The API isn't running on Google Cloud.")

    import google.auth
    from google.auth.transport.requests import AuthorizedSession

    credentials, project = google.auth.default(scopes=SCOPES)
    return AuthorizedSession(credentials), project


def _answer(response) -> dict:
    if response.status_code in (403, 404):
        raise NotSetUp(f"BigQuery answered {response.status_code}")

    if not response.ok:
        raise SpendingUnavailable(f"BigQuery answered {response.status_code}")

    return response.json()


def _query(table: str, today: date) -> dict:
    # `credits` are negative. PROMOTION is the trial credit; the others
    # (free tier, discounts) really make the service cheaper.
    return {
        "query": f"""
            WITH lines AS (
              SELECT DATE(usage_start_time, 'Asia/Kolkata') AS day,
                     service.description AS service,
                     cost,
                     (SELECT IFNULL(SUM(c.amount), 0) FROM UNNEST(credits) c WHERE c.type = 'PROMOTION') AS promotion,
                     (SELECT IFNULL(SUM(c.amount), 0) FROM UNNEST(credits) c WHERE IFNULL(c.type, '') != 'PROMOTION') AS other,
                     export_time
              FROM `{table}`
            )
            SELECT FORMAT_DATE('%Y-%m', day) AS month,
                   IF(day >= @since, day, NULL) AS recent_day,
                   service,
                   SUM(cost + other) AS cost,
                   -SUM(promotion) AS credit,
                   MIN(day) AS first_day,
                   UNIX_SECONDS(MAX(export_time)) AS updated
            FROM lines
            GROUP BY month, recent_day, service
        """,
        "useLegacySql": False,
        "timeoutMs": 20000,
        "maxResults": 10000,
        "maximumBytesBilled": str(MAX_BYTES),
        "parameterMode": "NAMED",
        "queryParameters": [{
            "name": "since",
            "parameterType": {"type": "DATE"},
            "parameterValue": {"value": (today - timedelta(days=DAYS_SHOWN - 1)).isoformat()},
        }],
    }


def _load(today: date) -> dict:
    try:
        session, project = connect()
        tables = _answer(session.get(
            f"{API}/projects/{project}/datasets/{DATASET}/tables", params={"maxResults": 100}, timeout=20))
        names = [item["tableReference"]["tableId"] for item in tables.get("tables", [])]
        table = next((name for name in names if TABLE.fullmatch(name)), None)

        if table is None:
            return {"status": "waiting"}

        result = _answer(session.post(
            f"{API}/projects/{project}/queries", json=_query(f"{project}.{DATASET}.{table}", today), timeout=40))
    except NotSetUp:
        return {"status": "not_set_up"}
    except (requests.RequestException, GoogleAuthError) as error:
        raise SpendingUnavailable(type(error).__name__) from error

    if not result.get("jobComplete") or result.get("pageToken"):
        raise SpendingUnavailable("BigQuery didn't return the whole answer")

    rows = [[cell["v"] for cell in row["f"]] for row in result.get("rows", [])]
    return _summary(rows, today) if rows else {"status": "waiting"}


def _summary(rows: list, today: date) -> dict:
    this_month = today.strftime("%Y-%m")
    days, months, services = defaultdict(float), defaultdict(float), defaultdict(float)
    used = 0.0

    for month, day, service, cost, credit, _, _ in rows:
        cost = float(cost)
        used += float(credit)
        months[month] += cost

        if day:
            days[day] += cost

        if month == this_month:
            services[service or "Other"] += cost

    shown = [(today - timedelta(days=back)).isoformat() for back in reversed(range(DAYS_SHOWN))]

    return {
        "status": "ready",
        "credit_used": round(used, 2),
        "credit_left": round(max(CREDIT_TOTAL - used, 0), 2),
        "month_cost": round(months[this_month], 2),
        "first_day": min(row[5] for row in rows),
        "updated_at": datetime.fromtimestamp(int(max(int(row[6]) for row in rows)), timezone.utc).isoformat(),
        "days": [{"date": day, "cost": round(days[day], 2)} for day in shown],
        "months": [{"month": month, "cost": round(months[month], 2)} for month in sorted(months, reverse=True)],
        "services": [
            {"service": name, "cost": round(cost, 2)}
            for name, cost in sorted(services.items(), key=lambda item: -item[1])
            if round(cost, 2) > 0
        ],
    }


def spending() -> dict:
    """The figures for the admin portal. Raises SpendingUnavailable."""
    today = datetime.now(INDIA).date()

    with _lock:
        if _cache["value"] is None or time.monotonic() >= _cache["until"]:
            value = _load(today)
            keep = KEEP_SECONDS if value["status"] == "ready" else KEEP_WAITING_SECONDS
            _cache.update(value=value, until=time.monotonic() + keep)

        value = _cache["value"]

    return {
        **value,
        "credit_total": CREDIT_TOTAL,
        "trial_started": TRIAL_STARTED.isoformat(),
        "trial_ends": TRIAL_ENDS.isoformat(),
        "days_left": max((TRIAL_ENDS - today).days, 0),
    }
