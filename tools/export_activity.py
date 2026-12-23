"""Read local task counters without loading images, masks or annotation text. No dependencies."""
import argparse
import csv
import json
from pathlib import Path
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "MedAnnotator"))
from MedAnnotatorLib.activity import FIELDS, read_comment

SUFFIX = ".medanno.zip"
BASIC = ("task_id", "first_opened_at", "opened_at", "saved_at", "open_count",
         "save_count", "idle_timeout_ms", "net_changed_voxels")
COLUMNS = ("file", "result", "status", *BASIC, *FIELDS, *("session_" + key for key in FIELDS))


def read_activity(path):
    """Return an explicit outcome. An old file has unknown counters, never zero counters."""
    path = Path(path)
    try:
        with zipfile.ZipFile(path) as archive:
            if archive.namelist().count("annotations.json") != 1:
                return "invalid_bundle", None
            raw = archive.comment
    except (OSError, ValueError, zipfile.BadZipFile, NotImplementedError, OverflowError):
        return "invalid_bundle", None
    if not raw:
        return "no_activity", None
    info = read_comment(raw)
    return ("ok", info) if info else ("invalid_activity", None)


def safe_filename(name):
    # CSV quoting alone does not stop formulas in spreadsheet software.
    name = name.replace("\r", " ").replace("\n", " ").replace("\t", " ")
    return "'" + name if name.lstrip().startswith(("=", "+", "-", "@")) else name


def row_for(path):
    result, info = read_activity(path)
    row = {"file": safe_filename(Path(path).name), "result": result}
    if info is not None:
        row["status"] = info["recent_saves"][-1]["status"]
        row.update((key, info[key]) for key in BASIC)
        row.update(info["totals"])
        row.update(("session_" + key, value) for key, value in info["session"].items())
    return row


def paths_in(inputs):
    seen = set()
    for value in inputs:
        path = Path(value)
        candidates = (sorted(p for p in path.rglob("*") if p.name.lower().endswith(SUFFIX) and p.is_file())
                      if path.is_dir() else [path])
        for item in candidates:
            key = item.resolve()
            if key not in seen:
                seen.add(key)
                yield item


def collect(inputs, all_saves=False):
    rows = []
    index = {}
    for path in paths_in(inputs):
        row = row_for(path)
        key = row.get("task_id")
        if not key or all_saves:
            rows.append(row)
        elif key not in index:
            index[key] = len(rows)
            rows.append(row)
        else:
            i = index[key]
            if (row["saved_at"], row["save_count"]) > (rows[i]["saved_at"], rows[i]["save_count"]):
                rows[i] = row
    return rows


def write_csv(path, rows):
    with Path(path).open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def main(args=None):
    p = argparse.ArgumentParser(description="MedAnnotator local activity / 离线汇总标注操作统计")
    p.add_argument("inputs", nargs="+", type=Path, help="Bundle(s) or directories / 标注包或目录，含子目录")
    p.add_argument("-o", "--output", type=Path, help="New CSV file, default JSON on stdout / 新建 CSV，默认输出 JSON")
    p.add_argument("--all-saves", action="store_true", help="Keep every snapshot / 保留每份草稿和成品，不按任务合并")
    opts = p.parse_args(args)
    try:
        rows = collect(opts.inputs, opts.all_saves)
        if not rows:
            p.error("No .medanno.zip files found / 未找到标注包")
        if opts.output:
            write_csv(opts.output, rows)
        else:
            print(json.dumps(rows, ensure_ascii=False, indent=2))
    except OSError as exc:
        p.error(str(exc))
    missing = sum(r["result"] == "no_activity" for r in rows)
    invalid = sum(r["result"].startswith("invalid") for r in rows)
    print(f"rows={len(rows)} no_activity={missing} invalid={invalid}", file=sys.stderr)
    return int(invalid > 0)


if __name__ == "__main__":
    sys.exit(main())
