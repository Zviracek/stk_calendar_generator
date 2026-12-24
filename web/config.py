import os
from dataclasses import dataclass, field

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _version() -> str:
    try:
        return open(os.path.join(ROOT, "VERSION")).read().strip()
    except OSError:
        return "dev"


@dataclass
class Settings:
    secret_key: str = field(default_factory=lambda: os.environ.get("SECRET_KEY", ""))
    base_url: str = field(default_factory=lambda: os.environ.get("BASE_URL", "").rstrip("/"))
    cookie_secure: str = field(default_factory=lambda: os.environ.get("COOKIE_SECURE", "auto"))
    session_days: int = field(default_factory=lambda: int(os.environ.get("SESSION_DAYS", "14")))
    version: str = field(default_factory=_version)

    @property
    def https_only(self) -> bool:
        if self.cookie_secure.lower() in ("1", "true", "yes"):
            return True
        if self.cookie_secure.lower() in ("0", "false", "no"):
            return False
        return self.base_url.startswith("https://")
