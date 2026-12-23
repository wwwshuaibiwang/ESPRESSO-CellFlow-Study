#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export PYTHONUTF8=1
mode="${1:-demo}"
case "$mode" in
  demo) exec "${PYTHON:-python3}" study.py --demo ;;
  test|setup|preview|fetch|sample|audit|full) ;;
  *) echo 'Usage: bash run.sh [setup|test|preview|fetch|sample|audit|full|demo]' >&2; exit 2 ;;
esac
python_bin=.venv/bin/python
if [[ -x .venv/Scripts/python.exe ]]; then python_bin=.venv/Scripts/python.exe; fi
if [[ ! -x "$python_bin" ]]; then
  py=""
  for p in "${PYTHON:-}" python3 python3.12 python3.11 python3.10 python; do
    [[ -n "$p" ]] || continue
    if command -v "$p" >/dev/null && "$p" -c 'import sys, venv; sys.exit(not (3,10)<=sys.version_info[:2]<=(3,12))' 2>/dev/null; then
      py="$p"
      break
    fi
  done
  if [[ -z "$py" ]]; then
    echo 'Python 3.10, 3.11 or 3.12 with venv is required. Try PYTHON=python3.11 bash run.sh setup' >&2
    exit 2
  fi
  "$py" -m venv .venv
  if [[ -x .venv/Scripts/python.exe ]]; then python_bin=.venv/Scripts/python.exe; fi
fi
"$python_bin" -V
if ! "$python_bin" -c 'import importlib.metadata as m, pathlib, sys
requirements = pathlib.Path("requirements.txt").read_text(encoding="utf-8").splitlines()
sys.exit(any(m.version(k)!=v for k,v in (line.split("==") for line in requirements if "==" in line)))' 2>/dev/null; then
  "$python_bin" -m pip install --only-binary=:all: -r requirements.txt
fi
if [[ "$mode" == setup || "$mode" == test || "$mode" == full ]]; then
  "$python_bin" -m unittest -q test_study
  if [[ "$mode" != full ]]; then exit 0; fi
fi
data_dir="${CELLFLOW_DIR:-data}"
if [[ "$mode" == preview ]]; then
  exec "$python_bin" preview.py --dir "$data_dir"
fi
if [[ "$mode" != audit ]]; then
  "$python_bin" -u fetch_cellflow.py --dir "$data_dir"
fi
if [[ "$mode" == fetch ]]; then exit 0; fi
if [[ ! -r "$data_dir/cellflow.hdf5" ]]; then
  echo 'Missing cellflow.hdf5. Run bash run.sh fetch first or set CELLFLOW_DIR.' >&2
  exit 2
fi
limit=0
if [[ "$mode" == sample ]]; then limit=1000; fi
if [[ "$mode" == audit ]]; then mode=full; fi
output="results/$mode"
extra=()
if [[ -n "${COUNTS_CSV:-}" ]]; then
  extra+=(--counts "$COUNTS_CSV")
  output="results/${mode}_with_counts"
fi
"$python_bin" -u study.py --input "$data_dir/cellflow.hdf5" --limit "$limit" --out "$output" "${extra[@]}"
cat "$output/report.md"
