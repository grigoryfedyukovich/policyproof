#!/usr/bin/env bash
set -uo pipefail

BASE="${BASE:-../ConditionalQA/v1_0}"
WORK="${WORK:-work-gpt8}"
OUT="${OUT:-final-ordinary-step24}"
PYTHON="${PYTHON:-python3}"

rm -rf "$OUT"
mkdir -p "$OUT/logs"

failed=0
for i in $(seq 0 284); do
  item="dev-$i"
  printf '[%03d/285] %s\n' "$((i + 1))" "$item"
  if ! "$PYTHON" bench/arc_bench.py \
      --base "$BASE" \
      --item "$item" \
      --formalize-mode car_monolithic \
      --consume-bundle "$WORK/$item" \
      >"$OUT/logs/$item.txt" 2>&1; then
    echo "$item" | tee -a "$OUT/failed_items.txt" >&2
    failed=1
  fi
done

"$PYTHON" bench/summarize_bench_logs.py "$OUT/logs" -o "$OUT/summary.csv"
"$PYTHON" bench/summarize_bench_logs.py "$OUT/logs" --format table > "$OUT/summary.txt"

echo
echo "Ordinary benchmark artifacts:"
echo "  logs:    $OUT/logs"
echo "  csv:     $OUT/summary.csv"
echo "  summary: $OUT/summary.txt"
if [[ -f "$OUT/failed_items.txt" ]]; then
  echo "  failures: $OUT/failed_items.txt"
else
  echo "  failures: none"
fi

exit "$failed"
