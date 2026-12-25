"""Stands in for Google's BigQuery in the tests and the admin demo."""
from datetime import date, datetime


class Answer:
    def __init__(self, body, status=200):
        self.body, self.status_code, self.ok = body, status, status < 400

    def json(self):
        return self.body


class FakeBigQuery:
    def __init__(self, rows=(), tables=("gcp_billing_export_v1_0A1B2C_333333_D4E5F6",), tables_status=200,
                 query_status=200, complete=True):
        self.rows, self.tables, self.complete = rows, tables, complete
        self.tables_status, self.query_status = tables_status, query_status
        self.queries = []

    def get(self, url, **_):
        return Answer({"tables": [{"tableReference": {"tableId": name}} for name in self.tables]}, self.tables_status)

    def post(self, url, json, **_):
        self.queries.append(json)
        return Answer({"jobComplete": self.complete, "rows": [{"f": [{"v": v} for v in row]} for row in self.rows]},
                      self.query_status)


def cost_row(day: date, service, cost, credit=None, recent=True):
    """One line of the answer. By default the trial credit pays all of it."""
    return [day.strftime("%Y-%m"), day.isoformat() if recent else None, service, str(cost),
            str(cost if credit is None else credit), day.isoformat(), str(int(datetime.now().timestamp()) - 3 * 3600)]
