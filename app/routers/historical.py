import json
import math
import time
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from fastapi import APIRouter, Depends, HTTPException, Query

from app.dependencies.historical import (
    authenticate_historical_user,
    refund_historical_credit,
    reserve_historical_credit,
)
from app.dependencies.prometheus import get_prometheus_url

router = APIRouter(tags=["historical"])

MINIMUM_DATA_AGE_SECONDS = 60 * 60
MAX_RANGE_SECONDS = 30 * 24 * 60 * 60
MAX_QUERY_POINTS = 11_000


@router.get("/api/v1/historical")
def get_historical_data(
    query: str = Query(min_length=1, max_length=2_000),
    start: float = Query(gt=0),
    end: float = Query(gt=0),
    step: float = Query(default=60, gt=0),
    account_id: str = Depends(authenticate_historical_user),
    prometheus_url: str = Depends(get_prometheus_url),
) -> dict:
    if not all(math.isfinite(value) for value in (start, end, step)):
        raise HTTPException(status_code=422, detail="Time values must be finite")
    if start >= end:
        raise HTTPException(status_code=422, detail="start must be earlier than end")
    if end > time.time() - MINIMUM_DATA_AGE_SECONDS:
        raise HTTPException(
            status_code=422,
            detail="Historical query end must be at least one hour in the past",
        )
    if end - start > MAX_RANGE_SECONDS:
        raise HTTPException(status_code=422, detail="Query range cannot exceed 30 days")
    if math.ceil((end - start) / step) > MAX_QUERY_POINTS:
        raise HTTPException(
            status_code=422,
            detail=f"Query resolution exceeds {MAX_QUERY_POINTS} points",
        )

    remaining_credits = reserve_historical_credit(account_id)
    if remaining_credits is None:
        raise HTTPException(status_code=402, detail="Insufficient historical query credits")

    params = urlencode(
        {"query": query, "start": start, "end": end, "step": step}
    )
    request = Request(f"{prometheus_url}/api/v1/query_range?{params}")
    try:
        with urlopen(request, timeout=30) as response:
            prometheus_response = json.load(response)
    except (URLError, OSError, json.JSONDecodeError) as error:
        refund_historical_credit(account_id)
        raise HTTPException(
            status_code=502, detail="Prometheus historical query failed"
        ) from error

    if not isinstance(prometheus_response, dict) or prometheus_response.get("status") != "success":
        refund_historical_credit(account_id)
        raise HTTPException(
            status_code=422,
            detail="Prometheus rejected the historical query",
        )

    return {
        "status": "success",
        "data": prometheus_response["data"],
        "credits_remaining": remaining_credits,
    }