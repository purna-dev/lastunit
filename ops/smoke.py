"""Exercise broker-backed checkout from outside the containers."""

import json
import os
import time
from urllib.request import Request, urlopen


def api(path, body=None):
    headers = {"Content-Type": "application/json"}
    if token := os.getenv("OPERATOR_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    request = Request(
        "http://127.0.0.1:8080/api/v1/" + path,
        data=json.dumps(body).encode() if body is not None else None,
        headers=headers,
    )
    with urlopen(request, timeout=10) as response:
        return json.load(response)


def wait_for(path, *, parked=False):
    for _ in range(60):
        trace = api(path)
        if parked and any(j["state"] == "dead" for j in trace["jobs"]):
            return trace
        if trace["notification"] is not None:
            assert not parked, trace
            return trace
        time.sleep(1)
    raise SystemExit(f"Workflow timed out at {trace['status']}, jobs {trace['jobs']}")


def exercise_checkout():
    sale = "sales/" + api("sales", {"stock": 5})["id"]
    for scenario, expected, ledger in [
        ("success", "complete", ["charge"]),
        ("decline", "cancelled", []),
        ("lost_reply", "complete", ["charge"]),
        ("fulfilment_error", "cancelled", ["charge", "refund"]),
        ("outage", "complete", ["charge"]),
    ]:
        hold = api(sale + "/holds", {"buyer": scenario})
        command = {"hold": hold["id"], "scenario": scenario}
        oid = api("orders", command)["id"]
        assert api("orders", command)["id"] == oid
        path = "orders/" + oid
        if scenario == "outage":
            parked = wait_for(path, parked=True)
            assert parked["inventory"] == "processing" and not parked["ledger"]
            assert oid in {o["id"] for o in api("orders?parked=true")}
            assert api(path + "/replay", {})["task"] == "pay"
        trace = wait_for(path)
        assert trace["notification"] == trace["status"] == expected, trace
        assert [entry["kind"] for entry in trace["ledger"]] == ledger, trace
        pay = next(job for job in trace["jobs"] if job["task"] == "pay")
        assert pay["replays"] == int(scenario == "outage")
        assert pay["attempts"] == (2 if scenario == "lost_reply" else 1)
        assert api(sale + "?buyer=" + scenario)["receipts"][0]["order_id"] == oid
        print(scenario, expected)
    final = api(sale)
    assert final["balanced"] and final["sold"] == 3 and final["available"] == 2


if __name__ == "__main__":
    exercise_checkout()
    model = next(m for m in api("models") if m["active"])
    assert model["metrics"]["rows"] >= 50
    prediction = api(
        "models/predict",
        {"distance_km": 19, "queue_depth": 35, "rain_mm": 8, "promised_min": 60},
    )
    assert prediction["version"] == model["version"] and 0 <= prediction["risk"] <= 1
    print("Scored with active model", model["version"])
