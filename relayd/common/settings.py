import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


def _env_or_file(name: str) -> str | None:
    path = os.environ.get(f"{name}_FILE")
    if path:
        with open(path) as handle:
            return handle.read().strip()
    return os.environ.get(name)


def _load_toml(path: str | Path | None) -> dict[str, Any]:
    if not path:
        return {}
    with open(path, "rb") as handle:
        data = tomllib.load(handle)
    section = data.get("relayd")
    return dict(section) if isinstance(section, dict) else data


_ENV_MAP: dict[str, tuple[str, Any, type]] = {
    "db_path": ("RELAY_DB", "/data/relay.db", str),
    "mailu_url": ("MAILU_URL", "http://admin", str),
    "mailu_token": ("MAILU_API_TOKEN", "", str),
    "policy_host": ("POLICYD_HOST", "0.0.0.0", str),
    "policy_port": ("POLICYD_PORT", 10040, int),
    "window_seconds": ("CAP_WINDOW", 3600, int),
    "default_cap": ("DEFAULT_CAP", 60, int),
    "default_queue_limit": ("DEFAULT_QUEUE_LIMIT", 1000, int),
    "queue_cache_seconds": ("QUEUE_CACHE_SECONDS", 5.0, float),
    "message_retention_days": ("MESSAGE_RETENTION_DAYS", 90, int),
    "caller_header": ("CALLER_HEADER", "x-relay-caller", str),
    "alert_webhook": ("ALERT_WEBHOOK", "", str),
    "relay_ip": ("RELAY_IP", "", str),
    "relay_hostname": ("RELAY_HOSTNAME", "", str),
    "policyd_check": ("POLICYD_CHECK", "policyd:10040", str),
    "postfix_queue_url": ("POSTFIX_QUEUE_URL", "", str),
    "postfix_queue_token": ("POSTFIX_QUEUE_TOKEN", "", str),
}


def _resolve(name: str, file_data: dict[str, Any] | None = None) -> Any:
    env_name, default, cast = _ENV_MAP[name]
    raw = _env_or_file(env_name)
    if raw is not None:
        return cast(raw)
    if file_data and name in file_data:
        return cast(file_data[name])
    return default


@dataclass(frozen=True)
class Settings:
    db_path: str = field(default_factory=lambda: _resolve("db_path"))
    mailu_url: str = field(default_factory=lambda: _resolve("mailu_url"))
    mailu_token: str = field(default_factory=lambda: _resolve("mailu_token"))
    policy_host: str = field(default_factory=lambda: _resolve("policy_host"))
    policy_port: int = field(default_factory=lambda: _resolve("policy_port"))
    window_seconds: int = field(default_factory=lambda: _resolve("window_seconds"))
    default_cap: int = field(default_factory=lambda: _resolve("default_cap"))
    default_queue_limit: int = field(default_factory=lambda: _resolve("default_queue_limit"))
    queue_cache_seconds: float = field(default_factory=lambda: _resolve("queue_cache_seconds"))
    message_retention_days: int = field(default_factory=lambda: _resolve("message_retention_days"))
    caller_header: str = field(default_factory=lambda: _resolve("caller_header"))
    alert_webhook: str = field(default_factory=lambda: _resolve("alert_webhook"))
    relay_ip: str = field(default_factory=lambda: _resolve("relay_ip"))
    relay_hostname: str = field(default_factory=lambda: _resolve("relay_hostname"))
    policyd_check: str = field(default_factory=lambda: _resolve("policyd_check"))
    postfix_queue_url: str = field(default_factory=lambda: _resolve("postfix_queue_url"))
    postfix_queue_token: str = field(default_factory=lambda: _resolve("postfix_queue_token"))

    @classmethod
    def load(cls, config_path: str | Path | None = None) -> "Settings":
        """Loads settings from an optional TOML file (RELAY_CONFIG) with env var overrides."""
        file_data = _load_toml(config_path or os.environ.get("RELAY_CONFIG"))
        return cls(**{name: _resolve(name, file_data) for name in _ENV_MAP})
