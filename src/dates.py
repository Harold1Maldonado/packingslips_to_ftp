from datetime import datetime
from typing import Any


def format_date_mmddyyyy(value: Any) -> str:
    if value is None:
        return ""

    if isinstance(value, datetime):
        return value.strftime("%m/%d/%Y")

    s = str(value).strip()
    if not s:
        return ""

    s = s.replace("Z", "").replace("T", " ")
    if "." in s:
        s = s.split(".", 1)[0]

    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%m/%d/%Y"):
        try:
            dt = datetime.strptime(s, fmt)
            return dt.strftime("%m/%d/%Y")
        except Exception:
            pass

    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        try:
            y, m, d = s[:10].split("-")
            return f"{m}/{d}/{y}"
        except Exception:
            return ""

    return ""
