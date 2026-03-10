from typing import Dict, Any, List
from ..src.orders import store_name_for_order

AMAZON_STORES = {"Amazon CA", "Amazon MX", "Amazon Store"}
SHOPIFY_STORES = {"Xtreme Mats", "Xtreme Mats VIP"}

HOME_DEPOT_STORES = {"The Home Depot", "HD Pro"}
HD_SUPPLY_STORES = {"HD Supply Facilities Maintenance"}
LOWES_STORES = {"Lowes"}


def is_amazon_store(store_name: str) -> bool:
    return (store_name or "").strip() in AMAZON_STORES


def resolve_template(store_name: str) -> str:
    sn = (store_name or "").strip()
    if sn in HOME_DEPOT_STORES:
        return "HOME_DEPOT"
    if sn in HD_SUPPLY_STORES:
        return "HD_SUPPLY"
    if sn in LOWES_STORES:
        return "LOWES"
    return "GENERIC"


def split_orders_by_template(orders: List[Dict[str, Any]], stores_map: Dict[str, str]) -> Dict[str, List[Dict[str, Any]]]:
    buckets: Dict[str, List[Dict[str, Any]]] = {
        "GENERIC": [], "HOME_DEPOT": [], "HD_SUPPLY": [], "LOWES": []}
    for o in orders:
        sn = store_name_for_order(o, stores_map)
        tmpl = resolve_template(sn)
        buckets[tmpl].append(o)
    return buckets
