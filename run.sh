#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mode="${1:-demo}"
py="${PYTHON:-python3}"
case "$mode" in
  demo) exec "$py" study.py --demo ;;
  test|sample|full) ;;
  *) echo 'Usage: bash run.sh [demo|test|sample|full]' >&2; exit 2 ;;
esac
if [[ ! -x .venv/bin/python ]]; then
  "$py" -c 'import sys; assert (3,10)<=sys.version_info[:2]<=(3,12), "Use Python 3.10, 3.11 or 3.12"'
  "$py" -m venv .venv
fi
python_bin=.venv/bin/python
if ! "$python_bin" -c 'import importlib.metadata as m, pathlib, sys
requirements = pathlib.Path("requirements.txt").read_text(encoding="utf-8").splitlines()
sys.exit(any(m.version(k)!=v for k,v in (line.split("==") for line in requirements if "==" in line)))' 2>/dev/null; then
  "$python_bin" -m pip install --only-binary=:all: -r requirements.txt
fi
"$python_bin" -m unittest -v test_study
if [[ "$mode" == test ]]; then exit 0; fi
data_dir="${CELLFLOW_DIR:-data}"
"$python_bin" fetch_cellflow.py --dir "$data_dir"
limit=0
if [[ "$mode" == sample ]]; then limit=1000; fi
"$python_bin" study.py --input "$data_dir/cellflow.hdf5" --limit "$limit" --out "results/$mode"
cat "results/$mode/report.md"
