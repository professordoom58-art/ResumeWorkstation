import json, os, threading
import openpyxl
from safeio import atomic_json, read_json, xl_text


def test_atomic_json_roundtrip_and_no_temp_left(tmp_path):
    f = tmp_path / "sub" / "x.json"
    atomic_json(str(f), {"a": "ü", "n": 1}, indent=1)
    assert read_json(str(f)) == {"a": "ü", "n": 1}
    assert [p.name for p in f.parent.iterdir()] == ["x.json"]


def test_read_json_missing_returns_default(tmp_path):
    assert read_json(str(tmp_path / "nope.json"), {"d": 1}) == {"d": 1}


def test_concurrent_atomic_writes_never_leave_a_partial_file(tmp_path):
    f = str(tmp_path / "p.json")
    atomic_json(f, {"i": -1})
    errors = []

    def writer(k):
        for i in range(40):
            atomic_json(f, {"i": i, "w": k, "pad": "x" * 2000})

    def reader():
        for _ in range(200):
            try:
                with open(f, encoding="utf-8") as fh:
                    json.load(fh)
            except PermissionError:
                pass  # Windows: file mid-replace; read_json retries this case
            except json.JSONDecodeError as e:
                errors.append(e)

    ts = [threading.Thread(target=writer, args=(k,)) for k in range(3)] + [threading.Thread(target=reader)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert not errors
    assert read_json(f)["i"] == 39


def test_xl_text_keeps_formula_text_as_text(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    xl_text(ws.cell(1, 1, '=HYPERLINK("http://evil","click")'))
    xl_text(ws.cell(2, 1, "- Pharmacist -"))
    ws.cell(3, 1, "=1+1")  # a deliberate formula elsewhere is untouched
    path = tmp_path / "t.xlsx"
    wb.save(path)
    ws2 = openpyxl.load_workbook(path).active
    assert ws2.cell(1, 1).data_type == "s" and ws2.cell(1, 1).value.startswith("=HYPERLINK")
    assert ws2.cell(2, 1).value == "- Pharmacist -"
    assert ws2.cell(3, 1).data_type == "f"
