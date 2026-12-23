"""Fetch only the public CellFlow dataset. Never upload data or run third-party code."""
from __future__ import annotations

import argparse
import hashlib
from http.client import IncompleteRead
import json
from pathlib import Path
import shutil
import time
from urllib.request import Request, urlopen
from urllib.error import URLError

BASE = "https://zenodo.org/api/records/19560962"
NAME = "cellflow.hdf5.zst"
SIZE = 2755481980
CHECKSUM = "md5:26cc7646599c1b3f965b5c509809a86f"
CHUNK = 2**20
HDF_BYTES = 27_169_301_960  # HDF5 end-of-address in the published v0 superblock
MAX_OUT = 30 * 2**30


def verify(path, checksum, size=SIZE):
    algorithm, expected = checksum.split(":", 1)
    if algorithm not in {"md5", "sha256", "sha512"}:
        raise ValueError("Unsupported file checksum")
    if path.stat().st_size != size:
        raise ValueError(f"Length mismatch: {path.name}")
    digest = hashlib.new(algorithm, usedforsecurity=False)
    with path.open("rb") as src:
        for block in iter(lambda: src.read(CHUNK), b""):
            digest.update(block)
    if digest.hexdigest().lower() != expected.lower():
        raise ValueError(f"Checksum mismatch: {path.name}. Move the bad file aside and retry.")


def download(dest, checksum, size=SIZE):
    if dest.is_file():
        verify(dest, checksum, size)
        return
    part = dest.with_suffix(dest.suffix + ".part")
    for attempt in range(4):
        offset = part.stat().st_size if part.exists() else 0
        if offset >= size:
            break
        headers = {"Accept-Encoding": "identity"}
        if offset:
            headers["Range"] = f"bytes={offset}-"
        try:
            req = Request(f"{BASE}/files/{NAME}/content", headers=headers)
            with urlopen(req, timeout=120) as response:
                if response.status == 206:
                    if not response.headers.get("Content-Range", "").startswith(f"bytes {offset}-"):
                        raise ValueError("Unexpected Content-Range")
                elif response.status == 200:
                    offset = 0
                else:
                    raise ValueError(f"Unexpected response: {response.status}")
                with part.open("ab" if offset else "wb") as out:
                    while block := response.read(CHUNK):
                        if out.tell() + len(block) > size:
                            raise ValueError("Archive exceeds declared size.")
                        out.write(block)
                        if out.tell() // (128 * CHUNK) != (out.tell() - len(block)) // (128 * CHUNK):
                            print(f"{out.tell()/size:.0%}", flush=True)
        except (URLError, TimeoutError, ConnectionError, IncompleteRead) as exc:
            if attempt == 3:
                raise
            print(f"Network error: {exc}. Retrying...", flush=True)
            time.sleep(2 ** attempt)
    verify(part, checksum, size)
    part.replace(dest)


def decompress(archive, dest, expected_size=None):
    import h5py
    import zstandard
    part = dest.with_suffix(".hdf5.part")
    if dest.exists():
        raise FileExistsError(dest)
    with archive.open("rb") as src, part.open("wb") as out:
        with zstandard.ZstdDecompressor().stream_reader(src) as reader:
            while chunk := reader.read(4 * CHUNK):
                if out.tell() + len(chunk) > MAX_OUT:
                    raise ValueError("Unexpectedly large archive")
                out.write(chunk)
                if out.tell() % (2**30) == 0:
                    print(f"Uncompressed {out.tell() // 2**30} GiB", flush=True)
    with h5py.File(part, "r") as data:
        if "correlated_circuits" not in data:
            raise ValueError("Missing correlated_circuits in the archive")
    if expected_size is not None and part.stat().st_size < expected_size:
        raise ValueError("HDF5 data is incomplete. Check the archive and disk space.")
    part.replace(dest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", type=Path, default=Path("data"))
    args = parser.parse_args()
    args.dir.mkdir(exist_ok=True, parents=True)
    target = args.dir / "cellflow.hdf5"
    archive = args.dir / NAME
    if target.is_file():
        print("Using existing HDF5. No network access. Source checksum not rechecked.")
        return
    free = shutil.disk_usage(args.dir).free
    partial = args.dir / (NAME + '.part')
    pending = 0 if archive.exists() else SIZE
    if partial.is_file() and pending:
        pending = max(0, SIZE - partial.stat().st_size)
    old_out = target.with_suffix('.hdf5.part')
    reusable = old_out.stat().st_size if old_out.is_file() else 0
    if free + reusable < HDF_BYTES + pending + 2**30:
        raise SystemExit("Insufficient space. Reserve about 35 GiB on the data volume.")
    checksum = CHECKSUM
    print("Source:", BASE, NAME, checksum, flush=True)
    download(archive, checksum)
    print("Verified. Decompressing...", flush=True)
    decompress(archive, target, expected_size=HDF_BYTES)
    (args.dir / "source.json").write_text(json.dumps(
        {"record": BASE, "name": NAME, "compressed_bytes": SIZE, "checksum": checksum},
        indent=2) + "\n", encoding="utf-8")
    print("Ready:", target)


if __name__ == "__main__":
    main()
