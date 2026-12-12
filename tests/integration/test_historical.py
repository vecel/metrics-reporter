import json
import os
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

gateway_url = os.getenv("GATEWAY_URL", "http://localhost:8000").rstrip("/")
token = os.getenv("HISTORICAL_API_TOKEN", "")
credit_refresh_seconds = int(os.getenv("HISTORICAL_CREDIT_REFRESH_SECONDS", "5"))
historical_url = f"{gateway_url}/api/v1/historical"


def request(params: dict[str, float | str], bearer_token: str | None = None) -> tuple[int, dict]:
    headers = {}
    if bearer_token:
        headers["Authorization"] = f"Bearer {bearer_token}"
    request_message = Request(
        f"{historical_url}?{urlencode(params)}",
        headers=headers,
    )
    try:
        with urlopen(request_message, timeout=10) as response:
            return response.status, json.load(response)
    except HTTPError as error:
        return error.code, json.loads(error.read())


end = int(time.time()) - 3_900
base_params = {"query": "up", "start": end - 300, "end": end, "step": 60}

print("TEST: historical query authentication and credits")

status, response = request(base_params)
assert status == 401, f"Expected 401 without a token, got {status}"
print("PASS: request without token rejected with 401")

recent_params = {**base_params, "end": int(time.time()) - 1_800}
status, response = request(recent_params, token)
assert status == 422, f"Expected 422 for data newer than 1 hour, got {status}"
print("PASS: query ending less than 1 hour ago rejected with 422")

status, response = request(base_params, token)
assert status == 200, f"Historical query failed ({status}): {response}"
assert response["status"] == "success"
assert response["credits_remaining"] == 1
print("PASS: authenticated historical query consumed 1 of 2 credits")

status, response = request(base_params, token)
assert status == 200, f"Second historical query failed ({status}): {response}"
assert response["credits_remaining"] == 0
print("PASS: second query consumed the final credit")

status, response = request(base_params, token)
assert status == 402, f"Expected 402 with no credits, got {status}"
print("PASS: query without remaining credits rejected with 402")

time.sleep(credit_refresh_seconds + 1)
status, response = request(base_params, token)
assert status == 200, f"Expected credits to refresh, got {status}: {response}"
assert response["credits_remaining"] == 1
print(f"PASS: credits refreshed after {credit_refresh_seconds} seconds")