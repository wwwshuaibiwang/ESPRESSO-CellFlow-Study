"""Verified 32 MiB CellFlow preview. Read only aggregate entry lengths."""
import argparse
import hashlib
import io
import json
from pathlib import Path
from urllib.request import Request, urlopen

import numpy as np
import zstandard

from fetch_cellflow import BASE, NAME
from study import omission_controls, summarize

N_BYTES = 32 * 2**20
PREFIX_SHA = "edb380db62a3a8db61415b91db3249dfdac0759ef62025a901091994a6ed9758"


def read_prefix(folder):
    for p in (folder / NAME, folder / (NAME + ".part"), folder / "preview.zst"):
        if p.is_file() and p.stat().st_size >= N_BYTES:
            with p.open("rb") as f:
                data = f.read(N_BYTES)
            if hashlib.sha256(data).hexdigest() == PREFIX_SHA:
                return data
    req = Request(f"{BASE}/files/{NAME}/content",
                  headers={"Range": f"bytes=0-{N_BYTES - 1}", "Accept-Encoding": "identity"})
    with urlopen(req, timeout=120) as r:
        data = r.read(N_BYTES)
    if hashlib.sha256(data).hexdigest() != PREFIX_SHA:
        raise ValueError("Unexpected preview content. Retry or use the complete verified archive.")
    folder.mkdir(exist_ok=True, parents=True)
    (folder / "preview.zst").write_bytes(data)
    return data


def preview(data):
    # Pinned on-disk compound layout. HDF5 variable-length string references
    # occupy 16 bytes on disk, unlike the pointers in h5py's memory dtype.
    if hashlib.sha256(data).hexdigest() != PREFIX_SHA:
        raise ValueError("Cannot apply the fixed layout to another dataset")
    values = []
    with zstandard.ZstdDecompressor().stream_reader(io.BytesIO(data)) as z:
        header = z.read(3656)
        if (header[884:890] != b"entry\0" or header[1092:1096] != b"len\0"
                or int.from_bytes(header[892:896], "little") != 32
                or int.from_bytes(header[1100:1104], "little") != 82):
            raise ValueError("Unrecognized on-disk layout")
        for _ in range(10):
            chunk = z.read(100 * 160208)
            if len(chunk) != 100 * 160208:
                raise ValueError("Incomplete prefix")
            counts = np.ndarray((100,), dtype="<u2", buffer=chunk, offset=32+82,
                                strides=(160208,))
            if np.any(counts < 25) or np.any(counts > 5000):
                raise ValueError("Cell counts outside the reference dataset bounds")
            values.extend(counts.tolist())
    if len(values) != 1000 or sum(values) != 2799523:
        raise ValueError("Unexpected aggregate for the pinned sample")
    return dict(scope="first 1000 records only", entry_lengths=summarize(values),
                omissions=omission_controls(values), compressed_prefix_sha256=PREFIX_SHA)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", default=Path("data"), type=Path)
    args = parser.parse_args()
    result = preview(read_prefix(args.dir))
    out = Path("results/preview")
    out.mkdir(parents=True, exist_ok=True)
    (out / "summary.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    s = result["entry_lengths"]
    lines = ["# CellFlow 快速检查", "",
             f"官方文件前 {s['count']} 条入口记录的平均长度为 {s['mean']:.2f} 个 cell，中位数为 {s['median']}。",
             "以下缺失由程序模拟。前缀样本不代表全量数据，本模式不检查配对标识。", "",
             "| 模拟缺失率 | 随机保留均值 | 缺长记录均值 | 缺短记录均值 |",
             "|---:|---:|---:|---:|"]
    for r in result["omissions"]:
        lines.append("| {missing:.0%} | {random_mean:.2f} | {omit_longest_mean:.2f} | "
                     "{omit_shortest_mean:.2f} |".format(**r))
    report = "\n".join(lines) + "\n"
    (out / "report.md").write_text(report, encoding="utf-8")
    print(report)
