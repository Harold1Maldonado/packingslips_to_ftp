import time
from datetime import datetime
from pathlib import Path
import logging

logger = logging.getLogger("packing_slips")


def acquire_lock(lock_path: Path, max_age_sec: int) -> None:
    now = time.time()
    if lock_path.exists():
        try:
            age = now - lock_path.stat().st_mtime
        except Exception:
            age = 0
        if age < max_age_sec:
            raise RuntimeError(
                f"Lock exists and is recent ({int(age)}s): {lock_path}")
        logger.warning(f"Stale lock detected ({int(age)}s). Replacing lock.")
    lock_path.write_text(f"{datetime.now().isoformat()}\n", encoding="utf-8")


def release_lock(lock_path: Path) -> None:
    try:
        lock_path.unlink(missing_ok=True)
    except Exception as e:
        logger.warning(f"Could not remove lock: {e}")
