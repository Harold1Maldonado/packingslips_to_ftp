import time
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import requests

from .config import ORDERS_BY_TAG_URL, STORES_URL

logger = logging.getLogger("packing_slips")


def shipstation_get(
    url: str,
    params: Dict[str, Any],
    auth: Tuple[str, str],
    retries: int = 4,
) -> Dict[str, Any]:
    last_err: Optional[Exception] = None

    for attempt in range(1, retries + 1):
        try:
            r = requests.get(url, params=params, auth=auth, timeout=(10, 60))

            if r.status_code == 429:
                retry_after = r.headers.get("Retry-After")
                sleep_s = int(retry_after) if retry_after and retry_after.isdigit() else min(
                    30, 2**attempt)
                logger.warning(
                    f"429 rate limit. Sleep {sleep_s}s (attempt {attempt}/{retries})")
                time.sleep(sleep_s)
                continue

            r.raise_for_status()
            return r.json() if r.content else {}

        except Exception as e:
            last_err = e
            if attempt < retries:
                sleep_s = min(30, 2**attempt)
                logger.warning(
                    f"Request failed: {e} (attempt {attempt}/{retries}) sleep {sleep_s}s")
                time.sleep(sleep_s)
            else:
                raise

    raise last_err  # type: ignore


def fetch_stores_map(auth: Tuple[str, str]) -> Dict[str, str]:
    data = shipstation_get(STORES_URL, params={}, auth=auth)
    stores = data if isinstance(data, list) else (data.get("stores") or [])

    out: Dict[str, str] = {}
    for s in stores:
        sid = s.get("storeId")
        name = (s.get("storeName") or "").strip()
        if sid is not None:
            out[str(sid)] = name

    return out


def _shipstation_datetime_from_lookback_days(lookback_days: int) -> str:
    """
    Build ShipStation-compatible datetime string for createDateStart.
    Example: 2026-03-05T14:30:00.0000000
    """
    cutoff = datetime.now(timezone.utc) - timedelta(days=lookback_days)
    return cutoff.strftime("%Y-%m-%dT%H:%M:%S.0000000")


def fetch_awaiting_orders_by_tag(
    tag_id: str,
    auth: Tuple[str, str],
    page_size: int = 100,
    lookback_days: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """
    Fetch orders in awaiting_shipment by ShipStation tag.

    Parameters:
      - tag_id: ShipStation tag id
      - auth: (api_key, api_secret)
      - page_size: pagination size
      - lookback_days:
          * None -> preserve previous behavior (no date filter)
          * int  -> adds createDateStart filter to reduce older orders
    """
    page = 1
    out: List[Dict[str, Any]] = []

    create_date_start: Optional[str] = None
    if lookback_days is not None:
        create_date_start = _shipstation_datetime_from_lookback_days(
            lookback_days)

    while True:
        params: Dict[str, Any] = {
            "orderStatus": "awaiting_shipment",
            "tagId": str(tag_id),
            "page": page,
            "pageSize": page_size,
            "sortBy": "OrderDate",
            "sortDir": "DESC",
        }

        if create_date_start:
            params["createDateStart"] = create_date_start

        logger.info(
            f"[tag={tag_id}] Fetch orders/listbytag awaiting_shipment "
            f"page={page} pageSize={page_size} "
            f"{'createDateStart=' + create_date_start if create_date_start else 'no-date-filter'}"
        )

        data = shipstation_get(ORDERS_BY_TAG_URL, params=params, auth=auth)
        batch = data.get("orders", []) or []

        # Optional detailed logging for troubleshooting old orders
        for o in batch:
            logger.debug(
                f"[tag={tag_id}] fetched orderNumber={o.get('orderNumber')} "
                f"orderDate={o.get('orderDate')} "
                f"status={o.get('orderStatus')}"
            )

        out.extend(batch)

        pages = data.get("pages")
        if pages and isinstance(pages, int) and page >= pages:
            break

        if (not pages) and len(batch) < page_size:
            break

        page += 1

    logger.info(f"[tag={tag_id}] Orders fetched: {len(out)}")
    return out
