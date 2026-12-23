"""Compare paired aggregate rates from two evaluation sources. Standard library only."""
import argparse
import csv
import json
import math
from pathlib import Path
from random import Random
from statistics import mean

COLUMNS = ("block", "condition", "gt_events", "gt_total", "cs_events", "cs_total")


def compare(path, seed=2026, reps=5000):
    groups = {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = csv.DictReader(f)
        if tuple(rows.fieldnames or ()) != COLUMNS:
            raise ValueError(f"Expected CSV header: {','.join(COLUMNS)}")
        for row in rows:
            key = row["block"], row["condition"]
            if None in row or not key[0] or key[1] not in ("complete", "partial") or key in groups:
                raise ValueError("Need one row per block and condition")
            a, n, b, m = [int(row[c]) for c in COLUMNS[2:]]
            if not (0 <= a <= n and 0 <= b <= m and m == n and n > 0):
                raise ValueError("Paired groups must have equal positive totals and valid counts")
            groups[key] = 100.0 * (b-a)/n
    blocks = sorted({k[0] for k in groups})
    if len(blocks) < 2 or len(groups) != 2 * len(blocks):
        raise ValueError("Provide at least two blocks, each with complete and partial rows")
    full = [groups[k, "complete"] for k in blocks]
    partial = [groups[k, "partial"] for k in blocks]
    differences = [p-c for p, c in zip(partial, full)]
    rng = Random(seed)
    if reps < 100:
        raise ValueError("Use at least 100 bootstrap replicates")
    boot = sorted(mean(rng.choices(differences, k=len(blocks))) for _ in range(reps))
    return {
        "blocks": len(blocks), "units": "percentage points", "weighting": "equal per block",
        "complete_cs_minus_gt": mean(full), "partial_cs_minus_gt": mean(partial),
        "difference_of_differences": mean(differences),
        "paired_block_bootstrap_95_interval": [boot[math.floor((reps-1)*.025)],
                                               boot[math.ceil((reps-1)*.975)]],
        "seed": seed, "replicates": reps,
        "small_sample_warning": len(blocks) < 20,
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("csv", type=Path)
    args = p.parse_args()
    print(json.dumps(compare(args.csv), indent=2))
