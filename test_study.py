"""Small local tests with fictional records. No network or downloaded data."""
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import h5py
import numpy as np
import zstandard

import compare
import fetch_cellflow as fetch
import study


class ArchiveResponse(io.BytesIO):
    def __init__(self, data, status=200, content_range=""):
        super().__init__(data)
        self.status = status
        self.headers = {"Content-Range": content_range}


class StudyTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "tiny.hdf5"

    def fixture(self, bad=False):
        side = np.dtype([("uuid", "S16"), ("domain", "S24"), ("len", "u4"),
                         ("cells", [("time", "f4"), ("direction", "i1")], 3)])
        records = np.zeros(4, dtype=[("uuid", "S16"), ("entry", side), ("exit", side)])
        for i, row in enumerate(records):
            row["uuid"] = f"pair-secret-{i}"
            for name in ("entry", "exit"):
                row[name]["uuid"] = f"{name}-{i}"
                row[name]["domain"] = b"test.invalid"
                row[name]["len"] = i + 1
        if bad:
            records[3]["entry"]["uuid"] = b"entry-0"
            records[3]["exit"]["domain"] = b"other.invalid"
            records[2]["exit"]["len"] = 0
            records[2]["uuid"] = b""
        with h5py.File(self.path, "w") as f:
            f.create_dataset(study.DATASET, data=records)

    def test_paired_comparison(self):
        path = Path(__file__).parent/"examples"/"synthetic.csv"
        result = compare.compare(path, reps=200)
        self.assertEqual(result["difference_of_differences"], 2)
        self.assertTrue(result["small_sample_warning"])
        self.assertEqual(compare.compare(path, reps=200), result)

    def test_invalid_pairing(self):
        path = self.root/"bad.csv"
        path.write_text(",".join(compare.COLUMNS) + "\n1,partial,1,10,2,12\n")
        with self.assertRaises(ValueError):
            compare.compare(path)

    def test_constant_base_rate(self):
        rows = [study.simulate(*args) for args in study.SCENARIOS]
        self.assertEqual({r["prevalence"] for r in rows}, {0.0001})
        self.assertEqual([r["missing_entry"] for r in rows], [0, .5, .9, .5])
        self.assertEqual([r["missing_exit"] for r in rows], [0, .5, .9, .9])

    def test_omission_bounds(self):
        rows = study.omission_controls(range(1, 101))
        self.assertEqual(rows, study.omission_controls(range(1, 101)))
        self.assertEqual([r["retained"] for r in rows], [90, 50, 10])
        for row in rows:
            self.assertLessEqual(row["omit_longest_mean"], row["random_mean"])
            self.assertLessEqual(row["random_mean"], row["omit_shortest_mean"])
        self.assertEqual(study.omission_controls([2]), [])

    def test_wrong_preview_rejected(self):
        import preview
        with self.assertRaises(ValueError):
            preview.preview(b"invalid")

    def test_output_limit_covers_record(self):
        self.assertGreaterEqual(fetch.MAX_OUT, fetch.HDF_BYTES)
        self.assertGreater(fetch.HDF_BYTES, study.PAPER_PAIRS * 160208)

    def test_counts_report(self):
        self.fixture()
        target = self.root / "counts"
        counts = Path(__file__).parent / "examples" / "synthetic.csv"
        study.report(target, study.audit(self.path), compare.compare(counts, reps=100))
        self.assertTrue((target / "omissions.csv").is_file())
        self.assertEqual(json.loads((target / "comparison.json").read_text())["difference_of_differences"], 2)

    def test_limits(self):
        self.assertEqual(study.simulate(2, 5, 0)["missing_entry"], 1)
        self.assertEqual(study.simulate(4, 2, 2)["missing_exit"], 0)
        for args in [(0, 1, 0), (1, 2, 2), (2, 1, -1), (3, 4, .5)]:
            with self.assertRaises(ValueError):
                study.simulate(*args)

    def test_good_rows_and_output_privacy(self):
        self.fixture()
        result = study.audit(self.path, block=2)
        self.assertTrue(result["one_to_one_by_id_in_checked_rows"])
        self.assertEqual(result["cell_counts"]["entry"]["median"], 2.5)
        target = self.root/"report"
        study.report(target, result)
        self.assertEqual(json.loads((target/"audit.json").read_text())["total_rows"], 4)
        for p in target.iterdir():
            content = p.read_text(encoding="utf-8")
            for text in ("test.invalid", "pair-secret", "entry-0", "exit-1", str(self.root)):
                self.assertNotIn(text, content)

    def test_malformed_rows_and_sampling(self):
        self.fixture(bad=True)
        result = study.audit(self.path, block=1)
        self.assertEqual(result["duplicate_rows"]["entry"], 1)
        self.assertEqual(result["blank_ids"]["pair"], 1)
        self.assertEqual(result["domain_mismatches"], 1)
        self.assertFalse(result["one_to_one_by_id_in_checked_rows"])
        self.assertFalse(study.audit(self.path, limit=2)["full_scan"])

    def test_schema_error(self):
        with h5py.File(self.path, "w") as f:
            f.create_dataset("unrelated", data=[0])
        with self.assertRaises(ValueError):
            study.audit(self.path)

    def test_compressed_roundtrip(self):
        self.fixture()
        raw = self.path.read_bytes()
        packed = zstandard.ZstdCompressor().compress(raw)
        archive = self.root/"test.zst"
        archive.write_bytes(packed)
        check = "md5:" + hashlib.md5(packed, usedforsecurity=False).hexdigest()
        fetch.verify(archive, check, len(packed))
        unpacked = self.root/"copy.hdf5"
        fetch.decompress(archive, unpacked)
        self.assertEqual(study.audit(unpacked), study.audit(self.path))
        with self.assertRaises(FileExistsError):
            fetch.decompress(archive, unpacked)
        with self.assertRaises(ValueError):
            fetch.verify(archive, "md5:" + "0"*32, len(packed))

    @patch("fetch_cellflow.urlopen")
    def test_resume(self, opener):
        dest = self.root/"fake.zst"
        (self.root/"fake.zst.part").write_bytes(b"ab")
        opener.return_value = ArchiveResponse(b"cd", 206, "bytes 2-3/4")
        fetch.download(dest, "sha256:" + hashlib.sha256(b"abcd").hexdigest(), size=4)
        self.assertEqual(dest.read_bytes(), b"abcd")
        self.assertEqual(opener.call_args.args[0].get_header("Range"), "bytes=2-")

    @patch("fetch_cellflow.urlopen")
    def test_restart_if_range_ignored(self, opener):
        dest = self.root/"fake.zst"
        (self.root/"fake.zst.part").write_bytes(b"ab")
        opener.return_value = ArchiveResponse(b"abcd")
        fetch.download(dest, "sha256:" + hashlib.sha256(b"abcd").hexdigest(), size=4)
        self.assertEqual(dest.read_bytes(), b"abcd")


if __name__ == "__main__":
    unittest.main()
