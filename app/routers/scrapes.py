import json
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

import yaml
from fastapi import APIRouter, Depends, HTTPException, Query

from app.dependencies.scrapes import (
    ScrapeConfiguration,
    atomic_write,
    configuration_lock,
    get_known_job_names,
    get_prometheus_config_dir,
    get_prometheus_url,
    get_registered_scrapes,
    get_scrape_config_dir,
    get_scrape_config_path,
    include_registered_scrapes,
    load_prometheus_config,
)

router = APIRouter(prefix="/api/v1/scrapes", tags=["scrapes"])


@router.get("/")
def diagnose_scrapes(
    scrape_config_dir: Path = Depends(get_scrape_config_dir),
    prometheus_url: str = Depends(get_prometheus_url),
) -> dict:
    try:
        config = load_prometheus_config(prometheus_url)
        return include_registered_scrapes(config, scrape_config_dir)
    except (
        URLError,
        OSError,
        ValueError,
        KeyError,
        TypeError,
        json.JSONDecodeError,
        yaml.YAMLError,
    ) as error:
        raise HTTPException(
            status_code=502, detail="Could not read Prometheus loaded configuration"
        ) from error


@router.post("/", status_code=201)
def register_scrape(
    configuration: ScrapeConfiguration,
    prometheus_config_dir: Path = Depends(get_prometheus_config_dir),
    scrape_config_dir: Path = Depends(get_scrape_config_dir),
    prometheus_url: str = Depends(get_prometheus_url),
) -> dict[str, str]:
    config_path = prometheus_config_dir / "prometheus.yml"

    with configuration_lock:
        try:
            config = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
            if configuration.job_name in get_known_job_names(config, scrape_config_dir):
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
            scrape_config_path = get_scrape_config_path(
                scrape_config_dir, configuration.job_name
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


@router.delete("/")
def remove_scrape(
    job_name: str = Query(min_length=1, max_length=200),
    scrape_config_dir: Path = Depends(get_scrape_config_dir),
    prometheus_url: str = Depends(get_prometheus_url),
) -> dict[str, str]:
    scrape_config_path = get_scrape_config_path(scrape_config_dir, job_name)

    with configuration_lock:
        if not scrape_config_path.is_file():
            raise HTTPException(
                status_code=404,
                detail="scrape is not registered by the gateway",
            )

        previous_scrape_config = scrape_config_path.read_text(encoding="utf-8")
        try:
            registered_scrapes = get_registered_scrapes(scrape_config_dir)
            if not any(scrape.get("job_name") == job_name for scrape in registered_scrapes):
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