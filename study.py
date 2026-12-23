"""Offline CellFlow integrity audit and aggregate missingness controls."""
from __future__ import annotations

import argparse
from collections import Counter
import csv
import json
from pathlib import Path
import platform
import random
from statistics import median

DATASET = "correlated_circuits"
PAPER_PAIRS = 169432
# All four controls have exactly the same positive-pair prevalence.
SCENARIOS = [(10000, 10000, 10000), (5000, 5000, 2500),
             (1000, 1000, 100), (1000, 5000, 500)]


def missingness(m, n, k):
    if not all(type(v) is int for v in (m, n, k)) or not (m > 0 and n > 0 and 0 <= k <= min(m, n)):
        raise ValueError("Require positive integer m, n and 0 <= k <= min(m, n)")
    return dict(m=m, n=n, k=k, candidates=m*n, negatives=m*n-k, prevalence=k/(m*n),
                missing_entry=(m-k)/m, missing_exit=(n-k)/n, required_pairs=m+n-k)


def simulate(m, n, k, seed=2026):
    """Make two synthetic ID sets with a known overlap, without any trace data."""
    row = missingness(m, n, k)
    ids = list(range(m+n-k))
    random.Random(seed).shuffle(ids)
    left, right = set(ids[:m]), set(ids[m-k:])
    observed = len(left & right)
    if (len(left), len(right), observed) != (m, n, k):
        raise RuntimeError("Unexpected sample overlap")
    return {**row, "observed_overlap": observed}


def summarize(values):
    if not values:
        return {"count": 0}
    return {"count": len(values), "min": min(values), "median": median(values),
            "mean": sum(values)/len(values), "max": max(values)}


def audit(path, limit=0, block=64):
    """Count conflicts in existing labels. Do not infer links or save sample identifiers."""
    import h5py
    import numpy as np
    if block < 1 or limit < 0:
        raise ValueError("Invalid block or limit")
    ids = {key: Counter() for key in ("pair", "entry", "exit")}
    lengths = {key: [] for key in ("entry", "exit")}
    blank = Counter()
    valid = 0
    domain_mismatches = 0
    domain_missing = 0
    with h5py.File(path, "r") as f:
        if DATASET not in f or not isinstance(f.get(DATASET, getlink=True), h5py.HardLink):
            raise ValueError("Expected a local correlated_circuits dataset")
        data = f[DATASET]
        if not isinstance(data, h5py.Dataset) or data.ndim != 1 or not len(data):
            raise ValueError("Need a non-empty 1D dataset")
        if not {"uuid", "entry", "exit"} <= set(data.dtype.names or ()):
            raise ValueError("Expected uuid, entry, exit")
        for side in lengths:
            if not {"uuid", "domain", "len"} <= set(data.dtype[side].names or ()):
                raise ValueError(f"Missing uuid/domain/len in {side}")
        total = len(data)
        count = min(limit, total) if limit else total
        for start in range(0, count, block):
            batch = data[start:min(count, start+block)]
            for row in batch:
                ok = True
                for name, obj in (("pair", row), ("entry", row["entry"]), ("exit", row["exit"])):
                    uid = obj["uuid"]
                    if isinstance(uid, np.ndarray):
                        uid = uid.tobytes()
                    if uid is None or uid == b"" or uid == "":
                        blank[name] += 1
                        ok = False
                    else:
                        ids[name][uid] += 1
                    if name != "pair":
                        length = int(obj["len"])
                        lengths[name].append(length)
                        ok = ok and length > 0
                left, right = row["entry"]["domain"], row["exit"]["domain"]
                if not left or not right:
                    domain_missing += 1
                elif left != right:
                    domain_mismatches += 1
                valid += int(ok)
    duplicate_rows = {name: sum(n-1 for n in c.values()) for name, c in ids.items()}
    one_to_one = valid == count and not any(duplicate_rows.values())
    return {"total_rows": total, "paper_reference_rows": PAPER_PAIRS, "checked_rows": count,
            "full_scan": count == total, "nonempty_rows": valid,
            "unique_ids": {name: len(c) for name, c in ids.items()},
            "blank_ids": {name: blank[name] for name in ids},
            "duplicate_rows": duplicate_rows, "domain_mismatches": domain_mismatches,
            "domain_missing": domain_missing, "one_to_one_by_id_in_checked_rows": one_to_one,
            "cell_counts": {s: summarize(v) for s, v in lengths.items()},
            "software": {"python": platform.python_version(), "h5py": h5py.__version__,
                         "numpy": np.__version__}}


def report(out, info=None):
    out.mkdir(parents=True, exist_ok=True)
    rows = [simulate(*args) for args in SCENARIOS]
    with (out/"controls.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    lines = ["# CellFlow 数据核查", ""]
    if info is not None:
        (out/"audit.json").write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
        label = "全量" if info["full_scan"] else "前缀抽样"
        result = "通过" if info["one_to_one_by_id_in_checked_rows"] else "存在异常，请核对 audit.json"
        lines.extend([f"已检查 {info['checked_rows']} / {info['total_rows']} 行（{label}）。",
                      f"记录非空且两侧标识各自唯一的检查结果为 **{result}**。",
                      f"域名字段不一致 {info['domain_mismatches']} 行，缺失 {info['domain_missing']} 行。",
                      "", "文件只包含采集者已配对的记录。无法据此估计未入库的流量比例。", ""])
        if info["total_rows"] != PAPER_PAIRS:
            lines.append(f"注意，文件总行数与论文报告的 {PAPER_PAIRS} 对有差异，请检查数据版本。\n")
    else:
        lines.extend(["仅运行了合成对照，未读取实测样本。", ""])
    lines.extend(["## 合成对照", "", "下表复核集合交集和分母。所有数字均由设定产生。",
                  "", "| 入口数 | 出口数 | 交集 | 正对比例 | 入口缺失 | 出口缺失 |",
                  "|---:|---:|---:|---:|---:|---:|"])
    for r in rows:
        lines.append("| {m} | {n} | {observed_overlap} | {prevalence:.4%} | "
                     "{missing_entry:.1%} | {missing_exit:.1%} |".format(**r))
    lines.extend(["", "四组的正对比例相同，元素缺失率不同。该对照不能证明模型误报或数据推导偏差。"])
    (out/"report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(out/"report.md")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--input", type=Path, help="Local CellFlow HDF5")
    mode.add_argument("--demo", action="store_true", help="Synthetic IDs only")
    parser.add_argument("--limit", type=int, default=0, help="First N rows, 0 scans all")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.demo:
        report(args.out or Path("results/demo"))
    else:
        info = audit(args.input, args.limit)
        report(args.out or Path("results")/("sample" if args.limit else "full"), info)


if __name__ == "__main__":
    main()
