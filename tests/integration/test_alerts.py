import json
import os
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

gateway_url = os.getenv("GATEWAY_URL", "http://localhost:8000").rstrip("/")
peek_response_bodies = os.getenv("PEEK_RESPONSE_BODIES") == "1"
alerts_url = f"{gateway_url}/api/v1/alerts/"
alert_name = "IntegrationTestAlert"


def request(method: str, url: str, body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request_message = Request(
        url,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urlopen(request_message, timeout=5) as response:
            status, response_body = response.status, json.load(response)
    except HTTPError as error:
        status, response_body = error.code, json.loads(error.read())

    if peek_response_bodies:
        print(
            f"BODY {method} {url}: {json.dumps(response_body, sort_keys=True)}",
            flush=True,
        )
    return status, response_body


def get_alerts() -> list[dict]:
    last_error = None
    for _ in range(60):
        try:
            status, response = request("GET", alerts_url)
            if status == 200:
                return response["alerts"]
            last_error = response
        except (URLError, TimeoutError) as error:
            last_error = error
        time.sleep(1)
    raise AssertionError(f"Gateway did not return alert configuration: {last_error}")


print(f"TEST: alert list/create/delete (alert={alert_name})")

initial_alerts = get_alerts()
assert not initial_alerts, f"Expected 0 initial alerts, found {len(initial_alerts)}"
print("PASS: GET returned 0 initial alerts")

registered = False
try:
    status, response = request(
        "POST",
        alerts_url,
        {
            "alert": alert_name,
            "expr": "up == 0",
            "for": "1m",
            "labels": {"severity": "warning"},
            "annotations": {"summary": "A monitored target is down"},
        },
    )
    assert status == 201, f"Alert registration failed ({status}): {response}"
    registered = True

    created_alerts = get_alerts()
    matching_alerts = [alert for alert in created_alerts if alert.get("alert") == alert_name]
    assert len(matching_alerts) == 1, "Registered alert is missing or duplicated"
    alert = matching_alerts[0]
    assert alert["expr"] == "up == 0"
    assert alert["for"] == "1m"
    assert alert["labels"] == {"severity": "warning"}
    assert alert["annotations"] == {"summary": "A monitored target is down"}
    print(f"PASS: added {alert_name} to Prometheus config (1 rule, 1m pending)")

    delete_url = f"{alerts_url}?{urlencode({'alert_name': alert_name})}"
    status, response = request("DELETE", delete_url)
    assert status == 200, f"Alert deletion failed ({status}): {response}"
    registered = False

    remaining_alerts = get_alerts()
    assert not any(alert.get("alert") == alert_name for alert in remaining_alerts)
    assert len(remaining_alerts) == len(initial_alerts), "Alert count did not return to 0"
    print(f"PASS: deleted {alert_name}; Prometheus config returned to 0 alerts")
finally:
    if registered:
        delete_url = f"{alerts_url}?{urlencode({'alert_name': alert_name})}"
        request("DELETE", delete_url)

print("\n")