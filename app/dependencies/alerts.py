import hashlib
import os
import re
from pathlib import Path

import yaml
from fastapi import Depends
from pydantic import BaseModel, ConfigDict, Field, StrictStr, field_validator

from app.dependencies.prometheus import duration_pattern, get_prometheus_config_dir

alert_name_pattern = re.compile(r"[a-zA-Z_][a-zA-Z0-9_:]*")
label_name_pattern = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]*")


class AlertConfiguration(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    alert: StrictStr = Field(min_length=1, max_length=200)
    expr: StrictStr = Field(min_length=1)
    for_duration: StrictStr | None = Field(default=None, alias="for")
    labels: dict[StrictStr, StrictStr] = Field(default_factory=dict)
    annotations: dict[StrictStr, StrictStr] = Field(default_factory=dict)

    @field_validator("alert")
    @classmethod
    def validate_alert_name(cls, value: str) -> str:
        if not alert_name_pattern.fullmatch(value):
            raise ValueError("alert must be a valid Prometheus rule name")
        return value

    @field_validator("expr")
    @classmethod
    def validate_expression(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("expr must not be blank")
        return value

    @field_validator("for_duration")
    @classmethod
    def validate_for_duration(cls, value: str | None) -> str | None:
        if value is None:
            return value
        match = duration_pattern.fullmatch(value)
        if not match or not any(int(part or 0) > 0 for part in match.groups()):
            raise ValueError("for must be a positive Prometheus duration")
        return value

    @field_validator("labels")
    @classmethod
    def validate_label_names(cls, value: dict[str, str]) -> dict[str, str]:
        for name in value:
            if not label_name_pattern.fullmatch(name) or name.startswith("__"):
                raise ValueError(f"invalid alert label name: {name}")
        return value


def get_alert_config_dir(
    prometheus_config_dir: Path = Depends(get_prometheus_config_dir),
) -> Path:
    return prometheus_config_dir / "alert_configs"


def get_alert_config_path(alert_config_dir: Path, alert_name: str) -> Path:
    filename = f"{hashlib.sha256(alert_name.encode('utf-8')).hexdigest()}.yml"
    return alert_config_dir / filename


def get_registered_alerts(alert_config_dir: Path) -> list[dict]:
    alerts = []
    for path in sorted(alert_config_dir.glob("*.yml")):
        file_config = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if not isinstance(file_config, dict):
            raise ValueError(f"Invalid alert configuration file: {path.name}")
        for group in file_config.get("groups", []):
            if not isinstance(group, dict):
                raise ValueError(f"Invalid alert configuration file: {path.name}")
            for rule in group.get("rules", []):
                if not isinstance(rule, dict) or "alert" not in rule:
                    raise ValueError(f"Invalid alert configuration file: {path.name}")
                alerts.append(rule)
    return alerts