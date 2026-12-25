"""Tests for Google Cloud costs in the admin portal (app/cloud_spending.py).
BigQuery is a stand-in; Google is never called. Run with: npm test
"""
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import requests
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import authz, cloud_spending
from app.authz import require_user
from app.routers import admin_spending
from fake_bigquery import FakeBigQuery, cost_row

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    passed, failed = passed + bool(ok), failed + (not ok)
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {detail}"))


api = FastAPI()
api.include_router(admin_spending.router)
api.dependency_overrides[require_user] = lambda: SimpleNamespace(id=1)
client = TestClient(api)
role = "OWNER"
authz._staff_or_403 = lambda user, request: role
authz.permission_overrides = lambda: {}
real_connect = cloud_spending.connect


def forget():
    cloud_spending._cache.update(until=0.0, value=None)


def ask(bigquery):
    forget()
    cloud_spending.connect = lambda: (bigquery, "proj")
    return client.get("/admin/cloud-spending")


today = datetime.now(cloud_spending.INDIA).date()
last_month = today.replace(day=1) - timedelta(days=1)

bigquery = FakeBigQuery(rows=[
    cost_row(today, "Cloud SQL", 40.5),
    cost_row(today, "Cloud Run", 100),
    cost_row(today, None, 0.001),
    # Before the last 30 days: Google sends the month's total, without days
    cost_row(last_month, "Cloud SQL", 700, credit=600, recent=False),
])
r = ask(bigquery)
data = r.json()
check("the credit used is what the trial paid, and the rest is left",
      (data["credit_used"], data["credit_left"]) == (740.5, round(27732 - 740.5, 2)), data)
check("this month's cost and services leave out last month",
      data["month_cost"] == 140.5
      and data["services"] == [{"service": "Cloud Run", "cost": 100.0}, {"service": "Cloud SQL", "cost": 40.5}], data)
check("every one of the last 30 days is there, ending today",
      len(data["days"]) == 30 and data["days"][-1] == {"date": today.isoformat(), "cost": 140.5}
      and data["days"][0]["cost"] == 0, data["days"])
check("months are newest first", [m["cost"] for m in data["months"]] == [140.5, 700.0], data["months"])
check("the first day with costs is given", data["first_day"] == last_month.isoformat(), data["first_day"])
check("the query names the export table and has a size limit",
      "`proj.gigezee_billing.gcp_billing_export_v1_0A1B2C_333333_D4E5F6`" in bigquery.queries[0]["query"]
      and int(bigquery.queries[0]["maximumBytesBilled"]) > 0, bigquery.queries)

client.get("/admin/cloud-spending")
check("opening the page again doesn't ask Google again", len(bigquery.queries) == 1, len(bigquery.queries))

for name, bigquery, status in (
    ("no dataset yet", FakeBigQuery(tables_status=404), "not_set_up"),
    ("no permission yet", FakeBigQuery(tables_status=403), "not_set_up"),
    ("export not started", FakeBigQuery(tables=()), "waiting"),
    ("only another kind of table", FakeBigQuery(tables=("gcp_billing_export_resource_v1_0A",)), "waiting"),
    ("a table with no costs", FakeBigQuery(), "waiting"),
):
    data = ask(bigquery).json()
    check(f"{name}: {status}, with the trial's size and end",
          data["status"] == status and data["credit_total"] == 27732 and data["trial_ends"] == "2027-03-21", data)

for name, bigquery in (("Google has a fault", FakeBigQuery(query_status=500)),
                       ("the answer isn't finished", FakeBigQuery(complete=False))):
    r = ask(bigquery)
    check(f"{name}: a plain 502, and it is not remembered",
          r.status_code == 502 and "Try again" in r.json()["detail"] and cloud_spending._cache["value"] is None, r.text)


class Offline:
    def get(self, *_, **__):
        raise requests.ConnectionError("secret detail")


r = ask(Offline())
check("no network: 502 without the details", r.status_code == 502 and "secret" not in r.text, r.text)

forget()
cloud_spending.connect = real_connect
os.environ.pop("K_SERVICE", None)
check("away from Google Cloud nothing is called",
      client.get("/admin/cloud-spending").json()["status"] == "not_set_up")

for role, status in (("ADMIN", 200), ("FINANCE", 200), ("OPERATIONS", 403), ("SUPPORT", 403), ("VIEWER", 403)):
    r = client.get("/admin/cloud-spending")
    check(f"{role} gets {status}", r.status_code == status, r.text)

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
