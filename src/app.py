import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from dotenv import load_dotenv

from .config import ensure_dirs, log_file_path, load_runtime_config, LOCK_MAX_AGE_SEC, EXPORT_DIR, BASE_DIR
from .log_setup import setup_logging
from .lock import acquire_lock, release_lock
from .shipstation_client import fetch_stores_map, fetch_awaiting_orders_by_tag
from .tags import split_by_tags
from .orders import _safe_str, store_name_for_order

from .pdf.router import resolve_template, split_orders_by_template
from .pdf.merge import merge_pdfs
from .pdf.generic import build_generic_pdf
from .pdf.home_depot import build_home_depot_pdf
from .pdf.hd_supply import build_hd_supply_pdf
from .pdf.lowes import build_lowes_pdf

from .sftp_utils import sftp_upload

logger = logging.getLogger("packing_slips")


def main() -> None:
    ensure_dirs()
    setup_logging(log_file_path())

    dotenv_path = BASE_DIR / ".env"
    load_dotenv(dotenv_path=dotenv_path, override=True)

    cfg = load_runtime_config()
    acquire_lock(cfg.lock_path, max_age_sec=LOCK_MAX_AGE_SEC)
    try:
        auth = (cfg.ss_key, cfg.ss_secret)

        logger.info("==== Packing Slips Export START ====")
        logger.info(f"TAG_GOLF={cfg.tag_golf} TAG_CABINET={cfg.tag_cabinet}")

        stores_map = fetch_stores_map(auth=auth)
        logger.info(f"Stores loaded: {len(stores_map)}")

        orders_from_golf_call = fetch_awaiting_orders_by_tag(
            cfg.tag_golf, auth=auth
        )
        orders_from_cab_call = fetch_awaiting_orders_by_tag(
            cfg.tag_cabinet, auth=auth
        )

        golf_orders, cab_orders, both_orders = split_by_tags(
            orders_from_golf_call,
            orders_from_cab_call,
            tag_golf=cfg.tag_golf,
            tag_cab=cfg.tag_cabinet,
        )

        def sort_key(o: Dict[str, Any]) -> Tuple[int, str, str]:
            sn = store_name_for_order(o, stores_map)
            tmpl = resolve_template(sn)
            rank = {
                "HOME_DEPOT": 0,
                "HD_SUPPLY": 1,
                "LOWES": 2,
                "GENERIC": 3,
            }.get(tmpl, 99)
            return (rank, sn.lower(), _safe_str(o.get("orderNumber")))

        golf_orders.sort(key=sort_key)
        cab_orders.sort(key=sort_key)
        both_orders.sort(key=sort_key)

        ts = datetime.now().strftime("%Y%m%d_%H%M")

        def build_one_final_pdf(group_label: str, orders: List[Dict[str, Any]]) -> Optional[Path]:
            if not orders:
                return None

            buckets = split_orders_by_template(orders, stores_map)
            partials: List[Path] = []

            if buckets["HOME_DEPOT"]:
                p = EXPORT_DIR / f"__TMP_{group_label}_HOMEDEPOT_{ts}.pdf"
                try:
                    build_home_depot_pdf(buckets["HOME_DEPOT"], stores_map, p)
                    if p.exists():
                        partials.append(p)
                    else:
                        logger.warning(
                            f"HOME_DEPOT PDF was not created for {group_label}")
                except Exception as e:
                    logger.exception(
                        f"Failed to build HOME_DEPOT PDF for {group_label}: {e}")

            if buckets["HD_SUPPLY"]:
                p = EXPORT_DIR / f"__TMP_{group_label}_HDSUPPLY_{ts}.pdf"
                try:
                    logger.info(
                        f"Building HD_SUPPLY PDF for {group_label}: orders={len(buckets['HD_SUPPLY'])} path={p}"
                    )
                    result = build_hd_supply_pdf(
                        buckets["HD_SUPPLY"], stores_map, p
                    )
                    logger.info(f"build_hd_supply_pdf returned: {result}")
                    logger.info(f"Path exists after build: {p.exists()}")

                    if p.exists():
                        partials.append(p)
                    else:
                        logger.warning(
                            f"HD_SUPPLY PDF was not created for {group_label}"
                        )

                except Exception as e:
                    logger.exception(
                        f"Failed to build HD_SUPPLY PDF for {group_label}: {e}"
                    )

            if buckets["LOWES"]:
                p = EXPORT_DIR / f"__TMP_{group_label}_LOWES_{ts}.pdf"
                try:
                    build_lowes_pdf(buckets["LOWES"], stores_map, p)
                    if p.exists():
                        partials.append(p)
                    else:
                        logger.warning(
                            f"LOWES PDF was not created for {group_label}")
                except Exception as e:
                    logger.exception(
                        f"Failed to build LOWES PDF for {group_label}: {e}")

            if buckets["GENERIC"]:
                p = EXPORT_DIR / f"__TMP_{group_label}_GENERIC_{ts}.pdf"
                try:
                    build_generic_pdf(buckets["GENERIC"], stores_map, p)
                    if p.exists():
                        partials.append(p)
                    else:
                        logger.warning(
                            f"GENERIC PDF was not created for {group_label}")
                except Exception as e:
                    logger.exception(
                        f"Failed to build GENERIC PDF for {group_label}: {e}")

            if not partials:
                logger.warning(
                    f"No partial PDFs were created for {group_label}")
                return None

            final_pdf = EXPORT_DIR / f"PACKINGSLIPS_{group_label}_{ts}.pdf"
            pages = merge_pdfs(partials, final_pdf)

            for p in partials:
                try:
                    p.unlink(missing_ok=True)
                except Exception as e:
                    logger.warning(f"Could not delete temp pdf {p.name}: {e}")

            if pages <= 0:
                return None

            logger.info(
                f"{group_label} FINAL created: {final_pdf.name} pages={pages}")
            return final_pdf

        outputs: List[Path] = []

        p1 = build_one_final_pdf("GOLF", golf_orders)
        if p1:
            outputs.append(p1)

        p2 = build_one_final_pdf("CABINET", cab_orders)
        if p2:
            outputs.append(p2)

        if not outputs:
            logger.info(
                "No awaiting_shipment orders found (no PDFs uploaded).")
        else:
            for pdf_path in outputs:
                sftp_upload(
                    local_path=str(pdf_path),
                    remote_dir=cfg.remote_dir,
                    retries=4,
                    delay_sec=5,
                    timeout_sec=15,
                    ensure_dir=False,
                    atomic=True,
                )
                logger.info(
                    f"Uploaded FINAL: {pdf_path.name} -> {cfg.remote_dir}")

        logger.info("==== Packing Slips Export END ====")

    finally:
        release_lock(cfg.lock_path)
