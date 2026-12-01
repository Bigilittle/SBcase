"""Подключение к HaaS и локальное состояние конкретного workspace."""

import hashlib
import json
import os
from pathlib import Path

from haas_sdk import AsyncHaaS


def required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise SystemExit(f"Укажите {name} в окружении.")
    return value


def connection_options() -> dict[str, str]:
    return {
        "base_url": required("HAAS_BASE_URL").rstrip("/"),
        "workspace_id": required("HAAS_WORKSPACE_ID"),
    }


def state_dir() -> Path:
    settings = json.dumps(connection_options(), sort_keys=True).encode()
    return Path(os.getenv("SBERHELP_STATE_DIR") or "state") / hashlib.sha256(settings).hexdigest()[:20]


def open_client() -> AsyncHaaS:
    return AsyncHaaS(**connection_options(), timeout=45, max_retries=2)


def coordinator_id() -> str:
    manifest = state_dir() / "agents.json"
    if not manifest.is_file():
        raise SystemExit("Сначала выполните python -m agent_runtime.install для этого workspace.")
    return json.loads(manifest.read_text(encoding="utf-8"))["main"]["id"]
