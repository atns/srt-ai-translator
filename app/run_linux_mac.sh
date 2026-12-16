#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
if ! command -v python3 >/dev/null 2>&1; then
  echo "Δεν βρέθηκε python3. Εγκατάστησέ την από https://www.python.org/downloads/"
  exit 1
fi
if [ -z "$1" ]; then
  echo "Έλεγχος key..."
  python3 srt_ai_el.py --check || true
  echo
  echo "Χρήση: ./run_linux_mac.sh movie.srt"
  exit 0
fi
python3 srt_ai_el.py "$1"
