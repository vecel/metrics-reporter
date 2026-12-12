import hashlib
import hmac
import os
import sqlite3
import time
from pathlib import Path

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

bearer_scheme = HTTPBearer(auto_error=False)


def authenticate_historical_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> str:
    configured_token = os.getenv("HISTORICAL_API_TOKEN", "")
    if not configured_token:
        raise HTTPException(
            status_code=503, detail="Historical API authentication is not configured"
        )
    if credentials is None or not hmac.compare_digest(
        credentials.credentials, configured_token
    ):
        raise HTTPException(
            status_code=401,
            detail="A valid bearer token is required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return hashlib.sha256(configured_token.encode("utf-8")).hexdigest()


def get_credits_database_path() -> Path:
    return Path(
        os.getenv("HISTORICAL_CREDITS_DB", "/data/historical-credits.sqlite3")
    )


def _initial_credits() -> int:
    try:
        credits = int(os.getenv("HISTORICAL_INITIAL_CREDITS", "0"))
    except ValueError as error:
        raise RuntimeError("HISTORICAL_INITIAL_CREDITS must be an integer") from error
    if credits < 0:
        raise RuntimeError("HISTORICAL_INITIAL_CREDITS cannot be negative")
    return credits


def _credit_refresh_seconds() -> int:
    try:
        seconds = int(os.getenv("HISTORICAL_CREDIT_REFRESH_SECONDS", "3600"))
    except ValueError as error:
        raise RuntimeError("HISTORICAL_CREDIT_REFRESH_SECONDS must be an integer") from error
    if seconds < 1:
        raise RuntimeError("HISTORICAL_CREDIT_REFRESH_SECONDS must be positive")
    return seconds


def _connect(database_path: Path) -> sqlite3.Connection:
    database_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database_path, timeout=10)
    connection.execute(
        "CREATE TABLE IF NOT EXISTS historical_accounts ("
        "token_hash TEXT PRIMARY KEY, credits INTEGER NOT NULL CHECK (credits >= 0), "
        "next_refill_at REAL NOT NULL)"
    )
    columns = {
        row[1] for row in connection.execute("PRAGMA table_info(historical_accounts)")
    }
    if "next_refill_at" not in columns:
        connection.execute(
            "ALTER TABLE historical_accounts "
            "ADD COLUMN next_refill_at REAL NOT NULL DEFAULT 0"
        )
    return connection


def reserve_historical_credit(account_id: str) -> int | None:
    connection = _connect(get_credits_database_path())
    try:
        connection.execute("BEGIN IMMEDIATE")
        now = time.time()
        refresh_seconds = _credit_refresh_seconds()
        connection.execute(
            "INSERT OR IGNORE INTO historical_accounts "
            "(token_hash, credits, next_refill_at) VALUES (?, ?, ?)",
            (account_id, _initial_credits(), now + refresh_seconds),
        )
        row = connection.execute(
            "SELECT credits, next_refill_at FROM historical_accounts WHERE token_hash = ?",
            (account_id,),
        ).fetchone()
        if row is None:
            connection.commit()
            return None

        credits, next_refill_at = row
        if now >= next_refill_at:
            elapsed_periods = int((now - next_refill_at) // refresh_seconds) + 1
            next_refill_at += elapsed_periods * refresh_seconds
            credits = _initial_credits()

        if credits < 1:
            connection.execute(
                "UPDATE historical_accounts SET next_refill_at = ? WHERE token_hash = ?",
                (next_refill_at, account_id),
            )
            connection.commit()
            return None

        remaining_credits = credits - 1
        connection.execute(
            "UPDATE historical_accounts SET credits = ?, next_refill_at = ? "
            "WHERE token_hash = ?",
            (remaining_credits, next_refill_at, account_id),
        )
        connection.commit()
        return remaining_credits
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def refund_historical_credit(account_id: str) -> None:
    connection = _connect(get_credits_database_path())
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            "UPDATE historical_accounts SET credits = credits + 1 WHERE token_hash = ?",
            (account_id,),
        )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()