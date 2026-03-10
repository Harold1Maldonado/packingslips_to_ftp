import logging
from typing import Any, Dict, List, Tuple

logger = logging.getLogger("packing_slips")


def order_has_tag(order: Dict[str, Any], tag_id: str) -> bool:
    tags = order.get("tagIds") or order.get("tags") or []
    if isinstance(tags, list):
        for t in tags:
            if str(t) == str(tag_id):
                return True
            if isinstance(t, dict) and str(t.get("tagId")) == str(tag_id):
                return True
    return False


def split_by_tags(
    orders_from_golf_call: List[Dict[str, Any]],
    orders_from_cab_call: List[Dict[str, Any]],
    tag_golf: str,
    tag_cab: str,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    all_map: Dict[str, Dict[str, Any]] = {}
    for o in (orders_from_golf_call + orders_from_cab_call):
        oid = str(o.get("orderId") or o.get("orderNumber") or "")
        if oid:
            all_map[oid] = o

    golf_only: List[Dict[str, Any]] = []
    cabinet_only: List[Dict[str, Any]] = []
    both: List[Dict[str, Any]] = []
    neither: List[Dict[str, Any]] = []

    for _, o in all_map.items():
        has_g = order_has_tag(o, tag_golf)
        has_c = order_has_tag(o, tag_cab)
        if has_g and has_c:
            both.append(o)
        elif has_g:
            golf_only.append(o)
        elif has_c:
            cabinet_only.append(o)
        else:
            neither.append(o)

    if neither:
        logger.warning(
            f"[TAGS] Orders with neither tag (unexpected): {len(neither)}")

    logger.info(
        f"[TAGS] Split results: GOLF={len(golf_only)} CABINET={len(cabinet_only)} BOTH={len(both)}")
    return golf_only, cabinet_only, both
