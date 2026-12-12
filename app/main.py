import hashlib
import json
import os
import re
import tempfile
import threading
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

import yaml
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StrictStr, field_validator
from prometheus_fastapi_instrumentator import Instrumentator

app = FastAPI(title="System Monitor Gateway")

Instrumentator().instrument(app).expose(app, include_in_schema=False)

configuration_lock = threading.Lock()
duration_pattern = re.compile(r"(?:(\d+)y)?(?:(\d+)w)?(?:(\d+)d)?(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?(?:(\d+)ms)?")
target_pattern = re.compile(r"(?:[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?|\[[0-9A-Fa-f:]+\]):([0-9]{1,5})")


class ScrapeConfiguration(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_name: StrictStr = Field(min_length=1, max_length=200)
    scrape_interval: StrictStr = "15s"
    targets: list[StrictStr] = Field(default_factory=list)

    @field_validator("job_name")
    @classmethod
    def validate_job_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("job_name must not be blank")
        return value

    @field_validator("scrape_interval")
    @classmethod
    def validate_scrape_interval(cls, value: str) -> str:
        match = duration_pattern.fullmatch(value)
        if not match or not any(int(part or 0) > 0 for part in match.groups()):
            raise ValueError("scrape_interval must be a positive Prometheus duration")
        return value

    @field_validator("targets")
    @classmethod
    def validate_targets(cls, value: list[str]) -> list[str]:
        for target in value:
            match = target_pattern.fullmatch(target)
            if not match or not 1 <= int(match.group(1)) <= 65535:
                raise ValueError(f"target must be a host:port address: {target}")
        return value

def atomic_write(path: Path, contents: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as temporary_file:
            temporary_file.write(contents)
            temporary_path = Path(temporary_file.name)
        temporary_path.chmod(0o644)
        os.replace(temporary_path, path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def known_job_names(config: dict, scrape_config_dir: Path) -> set[str]:
    names = {
        scrape_config.get("job_name")
        for scrape_config in config.get("scrape_configs", [])
        if isinstance(scrape_config, dict)
    }
    for path in scrape_config_dir.glob("*.yml"):
        file_config = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        scrape_configs = (
            file_config.get("scrape_configs", [])
            if isinstance(file_config, dict)
            else file_config if isinstance(file_config, list) else []
        )
        names.update(
            scrape_config.get("job_name")
            for scrape_config in scrape_configs
            if isinstance(scrape_config, dict)
        )
    return names


def load_prometheus_config(prometheus_url: str) -> dict:
    request = Request(f"{prometheus_url}/api/v1/status/config")
    with urlopen(request, timeout=5) as response:
        payload = json.load(response)
    if payload.get("status") != "success":
        raise ValueError("Prometheus did not return its loaded configuration")
    return yaml.safe_load(payload["data"]["yaml"]) or {}


def include_registered_scrapes(config: dict, scrape_config_dir: Path) -> dict:
    scrape_configs = config.setdefault("scrape_configs", [])
    if not isinstance(scrape_configs, list):
        raise ValueError("Prometheus scrape_configs must be a list")

    job_names = {
        scrape_config.get("job_name")
        for scrape_config in scrape_configs
        if isinstance(scrape_config, dict)
    }
    for path in sorted(scrape_config_dir.glob("*.yml")):
        file_config = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if isinstance(file_config, dict):
            additional_scrapes = file_config.get("scrape_configs", [])
        elif isinstance(file_config, list):
            additional_scrapes = file_config
        else:
            raise ValueError(f"Invalid scrape configuration file: {path.name}")

        for scrape_config in additional_scrapes:
            if not isinstance(scrape_config, dict):
                raise ValueError(f"Invalid scrape configuration file: {path.name}")
            job_name = scrape_config.get("job_name")
            if job_name not in job_names:
                scrape_configs.append(scrape_config)
                job_names.add(job_name)

    return config


@app.get("/api/v1/scrape")
def diagnose_scrapes() -> dict:
    prometheus_url = os.getenv("PROMETHEUS_URL", "http://prometheus:9090")
    scrape_config_dir = Path(os.getenv("PROMETHEUS_CONFIG_DIR", "/etc/prometheus")) / "scrape_configs"
    try:
        config = load_prometheus_config(prometheus_url)
        return include_registered_scrapes(config, scrape_config_dir)
    except (URLError, OSError, ValueError, KeyError, TypeError, json.JSONDecodeError, yaml.YAMLError) as error:
        raise HTTPException(
            status_code=502, detail="Could not read Prometheus loaded configuration"
        ) from error


@app.post("/api/v1/scrape", status_code=201)
def register_scrape(configuration: ScrapeConfiguration) -> dict[str, str]:
    config_dir = Path(os.getenv("PROMETHEUS_CONFIG_DIR", "/etc/prometheus"))
    config_path = config_dir / "prometheus.yml"
    scrape_config_dir = config_dir / "scrape_configs"
    prometheus_url = os.getenv("PROMETHEUS_URL", "http://prometheus:9090")

    with configuration_lock:
        try:
            config = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
            if configuration.job_name in known_job_names(config, scrape_config_dir):
                raise HTTPException(status_code=409, detail="job_name is already registered")

            scrape_config = {
                "job_name": configuration.job_name,
                "scrape_interval": configuration.scrape_interval,
            }
            if configuration.targets:
                scrape_config["static_configs"] = [
                    {"targets": configuration.targets}
                ]
            scrape_config_contents = yaml.safe_dump(
                {"scrape_configs": [scrape_config]}, sort_keys=False
            )
            scrape_config_path = scrape_config_dir / (
                hashlib.sha256(configuration.job_name.encode("utf-8")).hexdigest() + ".yml"
            )
            previous_scrape_config = (
                scrape_config_path.read_text(encoding="utf-8")
                if scrape_config_path.exists()
                else None
            )

            atomic_write(scrape_config_path, scrape_config_contents)
            try:
                request = Request(f"{prometheus_url}/-/reload", method="POST")
                with urlopen(request, timeout=5):
                    pass
            except (URLError, OSError) as error:
                if previous_scrape_config is None:
                    scrape_config_path.unlink(missing_ok=True)
                else:
                    atomic_write(scrape_config_path, previous_scrape_config)
                raise HTTPException(
                    status_code=502, detail="Prometheus configuration reload failed"
                ) from error
        except HTTPException:
            raise
        except (OSError, yaml.YAMLError, TypeError, AttributeError) as error:
            raise HTTPException(
                status_code=500, detail="Could not update Prometheus configuration"
            ) from error

    return {"status": "registered", "job_name": configuration.job_name}


@app.delete("/api/v1/scrape")
def remove_scrape(job_name: str = Query(min_length=1, max_length=200)) -> dict[str, str]:
    config_dir = Path(os.getenv("PROMETHEUS_CONFIG_DIR", "/etc/prometheus"))
    scrape_config_path = (
        config_dir
        / "scrape_configs"
        / f"{hashlib.sha256(job_name.encode('utf-8')).hexdigest()}.yml"
    )
    prometheus_url = os.getenv("PROMETHEUS_URL", "http://prometheus:9090")

    with configuration_lock:
        if not scrape_config_path.is_file():
            raise HTTPException(
                status_code=404,
                detail="scrape is not registered by the gateway",
            )

        previous_scrape_config = scrape_config_path.read_text(encoding="utf-8")
        try:
            file_config = yaml.safe_load(previous_scrape_config) or {}
            scrape_configs = file_config.get("scrape_configs", [])
            if not any(
                scrape_config.get("job_name") == job_name
                for scrape_config in scrape_configs
                if isinstance(scrape_config, dict)
            ):
                raise HTTPException(
                    status_code=404,
                    detail="scrape is not registered by the gateway",
                )

            scrape_config_path.unlink()
            try:
                request = Request(f"{prometheus_url}/-/reload", method="POST")
                with urlopen(request, timeout=5):
                    pass
            except (URLError, OSError) as error:
                atomic_write(scrape_config_path, previous_scrape_config)
                raise HTTPException(
                    status_code=502, detail="Prometheus configuration reload failed"
                ) from error
        except HTTPException:
            raise
        except (OSError, yaml.YAMLError, TypeError, AttributeError) as error:
            raise HTTPException(
                status_code=500, detail="Could not remove Prometheus scrape configuration"
            ) from error

    return {"status": "removed", "job_name": job_name}


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}