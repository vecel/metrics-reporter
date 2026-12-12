import os
import re
import tempfile
import threading
from pathlib import Path
from urllib.request import Request, urlopen

configuration_lock = threading.Lock()
duration_pattern = re.compile(r"(?:(\d+)y)?(?:(\d+)w)?(?:(\d+)d)?(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?(?:(\d+)ms)?")


def get_prometheus_config_dir() -> Path:
    return Path(os.getenv("PROMETHEUS_CONFIG_DIR", "/etc/prometheus"))


def get_prometheus_url() -> str:
    return os.getenv("PROMETHEUS_URL", "http://prometheus:9090")


def reload_prometheus(prometheus_url: str) -> None:
    request = Request(f"{prometheus_url}/-/reload", method="POST")
    with urlopen(request, timeout=5):
        pass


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