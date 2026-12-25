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
        data=json.dumps(body).encode() if body else None,
        headers=headers,
    )
    with urlopen(request, timeout=10) as response:
        return json.load(response)


if __name__ == "__main__":
    sale = "sales/" + api("sales", {"stock": 2})["id"]
    for scenario, expected in [
        ("lost_reply", "complete"),
        ("fulfilment_error", "cancelled"),
    ]:
        hold = api(sale + "/holds", {"buyer": scenario})
        path = (
            "orders/" + api("orders", {"hold": hold["id"], "scenario": scenario})["id"]
        )
        for _ in range(60):
            trace = api(path)
            if trace["timeline"][-1]["role"] == "notifications":
                break
            time.sleep(1)
        else:
            raise SystemExit(
                f"Workflow timed out at {trace['status']}, jobs {trace['jobs']}"
            )
        assert trace["status"] == expected, trace
        assert len(trace["ledger"]) == (1 if expected == "complete" else 2)
        print(scenario, expected)
    final = api(sale)
    assert final["balanced"] and final["sold"] == 1 and final["available"] == 1
    assert api("models")[0]["metrics"]["rows"] >= 50
