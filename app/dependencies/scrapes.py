import hashlib
import json
import os
import re
import tempfile
import threading
from pathlib import Path
from urllib.request import Request, urlopen

import yaml
from fastapi import Depends
from pydantic import BaseModel, ConfigDict, Field, StrictStr, field_validator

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


def get_prometheus_config_dir() -> Path:
    return Path(os.getenv("PROMETHEUS_CONFIG_DIR", "/etc/prometheus"))


def get_scrape_config_dir(
    prometheus_config_dir: Path = Depends(get_prometheus_config_dir),
) -> Path:
    return prometheus_config_dir / "scrape_configs"


def get_prometheus_url() -> str:
    return os.getenv("PROMETHEUS_URL", "http://prometheus:9090")


def get_registered_scrapes(scrape_config_dir: Path) -> list[dict]:
    scrapes = []
    for path in sorted(scrape_config_dir.glob("*.yml")):
        file_config = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if isinstance(file_config, dict):
            file_scrapes = file_config.get("scrape_configs", [])
        elif isinstance(file_config, list):
            file_scrapes = file_config
        else:
            raise ValueError(f"Invalid scrape configuration file: {path.name}")

        for scrape_config in file_scrapes:
            if not isinstance(scrape_config, dict):
                raise ValueError(f"Invalid scrape configuration file: {path.name}")
            scrapes.append(scrape_config)
    return scrapes


def get_known_job_names(config: dict, scrape_config_dir: Path) -> set[str]:
    names = {
        scrape_config.get("job_name")
        for scrape_config in config.get("scrape_configs", [])
        if isinstance(scrape_config, dict)
    }
    names.update(
        scrape_config.get("job_name")
        for scrape_config in get_registered_scrapes(scrape_config_dir)
    )
    return names


def get_scrape_config_path(scrape_config_dir: Path, job_name: str) -> Path:
    filename = f"{hashlib.sha256(job_name.encode('utf-8')).hexdigest()}.yml"
    return scrape_config_dir / filename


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
    for scrape_config in get_registered_scrapes(scrape_config_dir):
        job_name = scrape_config.get("job_name")
        if job_name not in job_names:
            scrape_configs.append(scrape_config)
            job_names.add(job_name)

    return config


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