"""Backend-only configuration with an optional feature-local .env file."""

from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values
import ipaddress
import math
import re
from urllib.parse import urlsplit


ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


@dataclass(frozen=True)
class Settings:
    server_hostname: str = field(default="", repr=False)
    http_path: str = field(default="", repr=False)
    token: str = field(default="", repr=False)
    origin: str = "http://127.0.0.1:5000"
    deadline_seconds: float = 120.0

    def __post_init__(self):
        parsed = urlsplit(self.origin)
        try:
            loopback = ipaddress.ip_address(parsed.hostname).is_loopback
        except ValueError:
            loopback = parsed.hostname == "localhost"
        if (
            parsed.scheme != "http" or not loopback or parsed.username or parsed.password
            or parsed.path or parsed.query or parsed.fragment or not parsed.port
            or self.origin != f"http://{parsed.netloc}"
        ):
            raise ValueError("KPI_ORIGIN must be an explicit HTTP loopback origin and port.")
        if (
            isinstance(self.deadline_seconds, bool)
            or not math.isfinite(self.deadline_seconds) or self.deadline_seconds <= 0
        ):
            raise ValueError("KPI_DEADLINE_SECONDS must be finite and positive.")

    @property
    def host(self):
        return urlsplit(self.origin).netloc

    @property
    def configured(self):
        return bool(
            isinstance(self.server_hostname, str)
            and re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?", self.server_hostname)
            and ".." not in self.server_hostname
            and isinstance(self.http_path, str)
            and re.fullmatch(r"/sql/1\.0/warehouses/[A-Za-z0-9_-]+", self.http_path)
            and isinstance(self.token, str) and self.token.strip()
            and not any(c.isspace() for c in self.token)
        )

    @classmethod
    def from_env(cls, env, *, env_file=None):
        if env_file is not None:
            # Explicit local file only; no upward search or process-env mutation.
            # File values win so editing .env takes effect after a restart.
            env = {**env, **dotenv_values(env_file, interpolate=False)}
        return cls(
            server_hostname=env.get("DATABRICKS_SERVER_HOSTNAME", ""),
            http_path=env.get("DATABRICKS_HTTP_PATH", ""),
            token=env.get("DATABRICKS_TOKEN", ""),
            origin=env.get("KPI_ORIGIN", "http://127.0.0.1:5000"),
            deadline_seconds=float(env.get("KPI_DEADLINE_SECONDS", "120")),
        )
