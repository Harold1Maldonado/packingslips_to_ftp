import os
from dataclasses import dataclass
from pathlib import Path
from datetime import datetime

SHIPSTATION_BASE = "https://ssapi.shipstation.com"
ORDERS_BY_TAG_URL = f"{SHIPSTATION_BASE}/orders/listbytag"
STORES_URL = f"{SHIPSTATION_BASE}/stores"

BASE_DIR = Path(__file__).resolve().parents[1]  # project/
EXPORT_DIR = BASE_DIR / "exports"
LOG_DIR = BASE_DIR / "logs"

LOCK_MAX_AGE_SEC = 2 * 60 * 60  # 2 hours


def ensure_dirs() -> None:
    EXPORT_DIR.mkdir(exist_ok=True)
    LOG_DIR.mkdir(exist_ok=True)


def log_file_path() -> Path:
    return LOG_DIR / f"packing_slips_{datetime.now().strftime('%Y-%m-%d')}.log"


class ConfigError(RuntimeError):
    pass


def require_env(name: str) -> str:
    v = os.environ.get(name)
    if not v:
        raise ConfigError(f"Missing required env var: {name}")
    return v


@dataclass(frozen=True)
class RuntimeConfig:
    ss_key: str
    ss_secret: str
    tag_golf: str
    tag_cabinet: str
    remote_dir: str
    lock_path: Path


def load_runtime_config() -> RuntimeConfig:
    ss_key = require_env("SHIPSTATION_API_KEY")
    ss_secret = require_env("SHIPSTATION_API_SECRET")

    remote_dir = (os.environ.get("FTP_BASE_DIR")
                  or "/3pl/xtr/shipstation_orders/inbound/").rstrip("/")
    tag_golf = (os.environ.get("TAG_GOLF") or "").strip()
    tag_cabinet = (os.environ.get("TAG_CABINET") or "").strip()
    if not tag_golf or not tag_cabinet:
        raise ConfigError("TAG_GOLF and TAG_CABINET must be set in .env")

    lock_path = EXPORT_DIR / ".lock_packingslips"
    return RuntimeConfig(
        ss_key=ss_key,
        ss_secret=ss_secret,
        tag_golf=tag_golf,
        tag_cabinet=tag_cabinet,
        remote_dir=remote_dir,
        lock_path=lock_path,
    )
