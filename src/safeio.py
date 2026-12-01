# -*- coding: utf-8 -*-
"""Small file helpers shared by the scraper, the Excel bridge and the Telegram pinger.

atomic_json / atomic_text write to a temp file in the same folder and os.replace() it over the target, so a reader
(telegram_status.py every 10 min, a sender, a second sweep) never sees a half-written file and a crash never leaves
one behind. read_json tolerates the brief window on Windows where the target is being replaced.
xl_text keeps scraped strings from turning into Excel formulas.
"""
import json, os, tempfile, time


def atomic_text(path, text, encoding="utf-8"):
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix="." + os.path.basename(path) + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline="") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        for attempt in range(10):  # Windows: the target may be open in another reader for a moment
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if attempt == 9:
                    raise
                time.sleep(0.2)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def atomic_json(path, data, **kw):
    kw.setdefault("ensure_ascii", False)
    atomic_text(path, json.dumps(data, **kw))


def read_json(path, default=None):
    """Parsed JSON, or `default` when the file is missing. Retries a few times on a partial/locked read."""
    if not os.path.exists(path):
        return default
    for attempt in range(5):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, PermissionError):
            if attempt == 4:
                raise
            time.sleep(0.2)


def read_text(path, default=""):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return f.read()


FORMULA_LEAD = ("=", "+", "-", "@", "\t", "\r")


def xl_text(cell):
    """Call after writing scraped text into an openpyxl cell. openpyxl stores any string that starts with '=' as a
    formula; force such cells back to plain text so a posting titled '=HYPERLINK(...)' or '=cmd|...' is shown, never
    evaluated. Strings starting with + - @ are already stored as text by openpyxl and stay as they are (a role such
    as '- Pharmacist -' must keep its wording)."""
    v = cell.value
    if isinstance(v, str) and v.startswith(FORMULA_LEAD) and cell.data_type == "f":
        cell.data_type = "s"
    return cell
