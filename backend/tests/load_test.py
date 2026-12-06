"""Load test for the GigEzee API (run against tests/load_server.py only).

    python tests/load_test.py --base http://127.0.0.1:8099 --manifest load.json \
        --users 50,100,500,1000 --seconds 60 --think 1.0 --pg <local postgres uri> --out results.json

Each virtual user is one seeded customer with its own sign-in and its own
network address (X-Forwarded-For, as Render's proxy would add), and loops
over what the app does: open the landing config and services, load the
home screen's nearby partners, check notifications, the open booking and
the bill history, and sync their booking. Between requests it waits about
--think seconds (randomised), like a person using the app.

Reported per stage: requests, throughput, average/p50/p95/p99 latency,
errors (5xx and network failures), rate-limited answers (429), and the
server's CPU, memory and database connections while it ran.

These are measurements of this machine, not promises about production.
"""
import argparse
import asyncio
import json
import random
import statistics
import time
from collections import Counter, defaultdict

import httpx

try:
    import psutil
except ImportError:  # still useful without the resource figures
    psutil = None

try:
    import psycopg2
except ImportError:
    psycopg2 = None

SCENARIO = [
    ("GET /config", 10),
    ("GET /services/", 10),
    ("GET /services/with-partners", 25),
    ("GET /me/notifications", 20),
    ("GET /me/open-booking", 15),
    ("GET /bookings/billing", 10),
    ("POST /bookings/sync", 10),
]
NAMES = [name for name, _ in SCENARIO]
WEIGHTS = [weight for _, weight in SCENARIO]


def percentile(values, share):
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round(share * (len(ordered) - 1)))))
    return ordered[index]


async def one_request(client, name, person, index, manifest):
    headers = {
        "Authorization": f"Bearer loadtest-{person['uid']}",
        # The address Render's proxy appends; one per simulated person
        "X-Forwarded-For": f"10.{index // 65536 % 256}.{index // 256 % 256}.{index % 256}",
    }

    if name == "GET /config":
        return await client.get("/config", headers={"X-Forwarded-For": headers["X-Forwarded-For"]})
    if name == "GET /services/":
        return await client.get("/services/", headers={"X-Forwarded-For": headers["X-Forwarded-For"]})
    if name == "GET /services/with-partners":
        return await client.get("/services/with-partners", params={"lat": manifest["lat"], "lng": manifest["lng"]},
                                headers=headers)
    if name == "GET /me/notifications":
        return await client.get("/me/notifications", headers=headers)
    if name == "GET /me/open-booking":
        return await client.get("/me/open-booking", headers=headers)
    if name == "GET /bookings/billing":
        return await client.get(f"/bookings/billing/{person['customer_id']}", headers=headers)
    if name == "POST /bookings/sync":
        return await client.post("/bookings/sync", headers=headers, json={
            "firebase_order_id": person["order_id"], "customer_id": person["customer_id"],
            "partner_id": person["partner_id"], "service_id": person["service_id"],
            "booking_status": "PENDING", "current_step": 1, "address": f"Load address {index}",
            "latitude": manifest["lat"], "longitude": manifest["lng"], "total_amount": person["total"],
            "gst_percent": 0, "cgst": 0, "sgst": 0, "payment_status": "PENDING", "extra_charges": [],
        })
    raise ValueError(name)


async def virtual_user(index, client, manifest, stop_at, think, results):
    person = manifest["customers"][index % len(manifest["customers"])]
    rng = random.Random(index)
    await asyncio.sleep(rng.random() * think)  # don't all start in the same millisecond

    while time.monotonic() < stop_at:
        name = rng.choices(NAMES, WEIGHTS)[0]
        started = time.perf_counter()

        try:
            response = await one_request(client, name, person, index, manifest)
            status = response.status_code
        except httpx.HTTPError as error:
            status = f"network:{type(error).__name__}"

        results.append((name, status, (time.perf_counter() - started) * 1000))
        await asyncio.sleep(think * (0.5 + rng.random()))


def watch_server(pid, pg_uri, stop, samples):
    process = psutil.Process(pid) if psutil and pid else None

    if process:
        process.cpu_percent(None)

    connection = psycopg2.connect(pg_uri) if psycopg2 and pg_uri else None

    if connection:
        connection.autocommit = True

    while not stop.is_set():
        sample = {}

        if process:
            try:
                sample["cpu"] = process.cpu_percent(None)
                sample["rss_mb"] = process.memory_info().rss / 1024 / 1024
                sample["threads"] = process.num_threads()
            except psutil.Error:
                pass

        if connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND pid <> pg_backend_pid()")
                sample["db_connections"] = cursor.fetchone()[0]

        samples.append(sample)
        stop.wait(1.0)

    if connection:
        connection.close()


async def stage(base, manifest, users, seconds, think, pg_uri):
    import threading

    results = []
    samples = []
    stop = threading.Event()
    watcher = threading.Thread(target=watch_server, args=(manifest.get("pid"), pg_uri, stop, samples), daemon=True)
    watcher.start()

    limits = httpx.Limits(max_connections=users + 10, max_keepalive_connections=users + 10)
    started = time.monotonic()

    async with httpx.AsyncClient(base_url=base, timeout=httpx.Timeout(60.0), limits=limits) as client:
        stop_at = time.monotonic() + seconds
        await asyncio.gather(*(virtual_user(i, client, manifest, stop_at, think, results) for i in range(users)))

    elapsed = time.monotonic() - started
    stop.set()
    watcher.join(timeout=5)

    latencies = [ms for _, status, ms in results if isinstance(status, int) and status < 500 and status != 429]
    statuses = Counter(str(status) for _, status, _ in results)
    errors = sum(count for status, count in statuses.items() if status.startswith("network") or status.startswith("5"))
    limited = statuses.get("429", 0)
    per_route = defaultdict(list)

    for name, status, ms in results:
        if isinstance(status, int) and status < 500 and status != 429:
            per_route[name].append(ms)

    def stat(key, fn):
        values = [sample[key] for sample in samples if key in sample]
        return round(fn(values), 1) if values else None

    return {
        "users": users,
        "seconds": round(elapsed, 1),
        "requests": len(results),
        "throughput_rps": round(len(results) / elapsed, 1) if elapsed else 0,
        "avg_ms": round(statistics.mean(latencies), 1) if latencies else None,
        "p50_ms": round(percentile(latencies, 0.50), 1) if latencies else None,
        "p95_ms": round(percentile(latencies, 0.95), 1) if latencies else None,
        "p99_ms": round(percentile(latencies, 0.99), 1) if latencies else None,
        "max_ms": round(max(latencies), 1) if latencies else None,
        "errors": errors,
        "error_rate_pct": round(100 * errors / len(results), 2) if results else None,
        "rate_limited": limited,
        "statuses": dict(statuses),
        "routes_p95_ms": {name: round(percentile(values, 0.95), 1) for name, values in sorted(per_route.items())},
        "server_cpu_avg_pct": stat("cpu", statistics.mean),
        "server_cpu_max_pct": stat("cpu", max),
        "server_rss_max_mb": stat("rss_mb", max),
        "server_threads_max": stat("threads", max),
        "db_connections_max": stat("db_connections", max),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8099")
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--users", default="50,100,500,1000")
    parser.add_argument("--seconds", type=int, default=60)
    parser.add_argument("--think", type=float, default=1.0)
    parser.add_argument("--pg", default="")
    parser.add_argument("--out", default="")
    args = parser.parse_args()

    manifest = json.load(open(args.manifest))
    report = []

    for users in [int(value) for value in args.users.split(",")]:
        result = asyncio.run(stage(args.base, manifest, users, args.seconds, args.think, args.pg))
        report.append(result)
        print(json.dumps(result), flush=True)
        time.sleep(5)  # let the server settle between stages

    if args.out:
        with open(args.out, "w") as handle:
            json.dump(report, handle, indent=2)


if __name__ == "__main__":
    main()
