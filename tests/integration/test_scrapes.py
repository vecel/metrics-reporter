import json
import os
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

gateway_url = os.getenv("GATEWAY_URL", "http://localhost:8000").rstrip("/")
peek_response_bodies = os.getenv("PEEK_RESPONSE_BODIES") == "1"
scrapes_url = f"{gateway_url}/api/v1/scrapes/"
job_name = "integration-test-scrape"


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
            status, body = response.status, json.load(response)
    except HTTPError as error:
        status, body = error.code, json.loads(error.read())

    if peek_response_bodies:
        print(f"BODY {method} {url}: {json.dumps(body, sort_keys=True)}", flush=True)
    return status, body


def get_scrapes() -> dict:
    last_error = None
    for _ in range(60):
        try:
            status, response = request("GET", scrapes_url)
            if status == 200:
                return response
            last_error = response
        except (URLError, TimeoutError) as error:
            last_error = error
        time.sleep(1)
    raise AssertionError("Gateway did not return scrape configuration")


print(f"TEST: scrape list/create/delete (job={job_name})")

initial_configuration = get_scrapes()
initial_jobs = {
    scrape.get("job_name") for scrape in initial_configuration.get("scrape_configs", [])
}
assert "gateway" in initial_jobs, "Initial response is missing the gateway scrape"
assert job_name not in initial_jobs, "Test scrape unexpectedly exists before registration"
assert len(initial_jobs) == 1, f"Expected 1 initial scrape, found {len(initial_jobs)}"
print("PASS: GET returned 1 initial scrape (gateway); test job was absent")

registered = False
try:
    status, response = request(
        "POST",
        scrapes_url,
        {
            "job_name": job_name,
            "scrape_interval": "10s",
            "targets": ["gateway:8000"],
        },
    )
    assert status == 201, f"Scrape registration failed ({status})"
    registered = True

    configuration_after_create = get_scrapes()
    matching_scrapes = [
        scrape
        for scrape in configuration_after_create.get("scrape_configs", [])
        if scrape.get("job_name") == job_name
    ]
    assert len(matching_scrapes) == 1, "Registered scrape is missing or duplicated"
    assert matching_scrapes[0]["scrape_interval"] == "10s"
    assert matching_scrapes[0]["static_configs"][0]["targets"] == ["gateway:8000"]
    print(f"PASS: added {job_name} to Prometheus config (1 target, 10s interval)")

    delete_url = f"{scrapes_url}?{urlencode({'job_name': job_name})}"
    status, response = request("DELETE", delete_url)
    assert status == 200, f"Scrape deletion failed ({status})"
    registered = False

    configuration_after_delete = get_scrapes()
    remaining_jobs = {
        scrape.get("job_name")
        for scrape in configuration_after_delete.get("scrape_configs", [])
    }
    assert job_name not in remaining_jobs, "Deleted scrape remains in GET response"
    assert len(remaining_jobs) == len(initial_jobs), "Scrape count did not return to 1"
    print(f"PASS: deleted {job_name}; Prometheus config returned to 1 scrape")
finally:
    if registered:
        delete_url = f"{scrapes_url}?{urlencode({'job_name': job_name})}"
        request("DELETE", delete_url)

print("\n")