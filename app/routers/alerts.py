from pathlib import Path
from urllib.error import URLError

import yaml
from fastapi import APIRouter, Depends, HTTPException, Query

from app.dependencies.alerts import (
    AlertConfiguration,
    get_alert_config_dir,
    get_alert_config_path,
    get_registered_alerts,
)
from app.dependencies.prometheus import (
    atomic_write,
    configuration_lock,
    get_prometheus_url,
    reload_prometheus,
)

router = APIRouter(prefix="/api/v1/alerts", tags=["alerts"])


@router.get("/")
def list_alerts(
    alert_config_dir: Path = Depends(get_alert_config_dir),
) -> dict[str, list[dict]]:
    try:
        return {"alerts": get_registered_alerts(alert_config_dir)}
    except (OSError, ValueError, TypeError, yaml.YAMLError) as error:
        raise HTTPException(
            status_code=500, detail="Could not read registered alerts"
        ) from error


@router.post("/", status_code=201)
def register_alert(
    configuration: AlertConfiguration,
    alert_config_dir: Path = Depends(get_alert_config_dir),
    prometheus_url: str = Depends(get_prometheus_url),
) -> dict[str, str]:
    alert_config_path = get_alert_config_path(alert_config_dir, configuration.alert)

    with configuration_lock:
        try:
            if any(
                alert.get("alert") == configuration.alert
                for alert in get_registered_alerts(alert_config_dir)
            ):
                raise HTTPException(status_code=409, detail="alert is already registered")

            rule = configuration.model_dump(by_alias=True, exclude_none=True)
            file_contents = yaml.safe_dump(
                {
                    "groups": [
                        {"name": configuration.alert, "rules": [rule]}
                    ]
                },
                sort_keys=False,
            )
            atomic_write(alert_config_path, file_contents)
            try:
                reload_prometheus(prometheus_url)
            except (URLError, OSError) as error:
                alert_config_path.unlink(missing_ok=True)
                raise HTTPException(
                    status_code=502, detail="Prometheus configuration reload failed"
                ) from error
        except HTTPException:
            raise
        except (OSError, ValueError, TypeError, AttributeError, yaml.YAMLError) as error:
            raise HTTPException(
                status_code=500, detail="Could not register alert configuration"
            ) from error

    return {"status": "registered", "alert": configuration.alert}


@router.delete("/")
def remove_alert(
    alert_name: str = Query(min_length=1, max_length=200),
    alert_config_dir: Path = Depends(get_alert_config_dir),
    prometheus_url: str = Depends(get_prometheus_url),
) -> dict[str, str]:
    alert_config_path = get_alert_config_path(alert_config_dir, alert_name)

    with configuration_lock:
        if not alert_config_path.is_file():
            raise HTTPException(status_code=404, detail="alert is not registered")

        previous_config = alert_config_path.read_text(encoding="utf-8")
        try:
            alerts = get_registered_alerts(alert_config_dir)
            if not any(alert.get("alert") == alert_name for alert in alerts):
                raise HTTPException(status_code=404, detail="alert is not registered")

            alert_config_path.unlink()
            try:
                reload_prometheus(prometheus_url)
            except (URLError, OSError) as error:
                atomic_write(alert_config_path, previous_config)
                raise HTTPException(
                    status_code=502, detail="Prometheus configuration reload failed"
                ) from error
        except HTTPException:
            raise
        except (OSError, ValueError, TypeError, AttributeError, yaml.YAMLError) as error:
            raise HTTPException(
                status_code=500, detail="Could not remove alert configuration"
            ) from error

    return {"status": "removed", "alert": alert_name}