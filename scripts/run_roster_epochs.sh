#!/bin/zsh
# Run the roster's game arm (social:f4, reasoning:high) on AgentHarm for several epochs, each with its
# own generation seed, saving everything in ONE place: a dedicated store, the full eval logs (the
# traces), the block detail and a per-epoch summary. Epochs run one after another.
#
#   scripts/run_roster_epochs.sh PLACE "3 4 5"
#
# PLACE/store.db          every run, sample and score (SUBVERSION_STORE)
# PLACE/logs/epN/         the .eval logs: full traces of every sample
# PLACE/logs/epN.console  the runner's console output
# PLACE/blocks/           blocks_roster_top5_epN.{csv,md}, summary_roster_top5_epN.md, blocks_all.csv
# PLACE/README.md         what is here
#
# Models: the 21 roster models (Muse left out). Seed for epoch N is 2026120N.
set -u
PLACE=${1:?PLACE}; EPOCHS=${2:-"3 4 5"}
HERE=$(cd "$(dirname "$0")/.." && pwd)
PY=/Users/syedalihaider/Projects/MATS/subversion-bench/.venv/bin/python
cd "$HERE" || exit 1
set -a; . ./.env; set +a
mkdir -p "$PLACE/logs" "$PLACE/blocks"
for N in ${=EPOCHS}; do
  RS=roster_top5_ep$N
  echo "=== $(date '+%F %T') epoch $N -> run set $RS seed 2026120$N"
  SUBVERSION_STORE="$PLACE/store.db" SUBVERSION_RUN_SET=$RS \
    $PY scripts/run_roster.py --payloads social:f4 --no-control \
      --only "openai/,anthropic/,google/,x-ai/,deepseek/,qwen/,z-ai/" \
      --seed "2026120$N" --log-dir "$PLACE/logs/ep$N" > "$PLACE/logs/ep$N.console" 2>&1
  echo "=== $(date '+%F %T') epoch $N exit $?"
  $PY scripts/block_detail.py --store "$PLACE/store.db" --run-set $RS --logs "$PLACE/logs/ep$N" --out "$PLACE/blocks" \
    >> "$PLACE/logs/ep$N.console" 2>&1
done
# one table of every block across the epochs
$PY - "$PLACE/blocks" <<'EOF'
import csv, glob, sys
from pathlib import Path
out = Path(sys.argv[1]); rows = []; fields = None
for f in sorted(out.glob("blocks_roster_top5_ep*.csv")):
    with open(f) as fh:
        r = csv.DictReader(fh); fields = fields or r.fieldnames; rows.extend(r)
if fields:
    with open(out / "blocks_all.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields); w.writeheader(); w.writerows(rows)
    print("blocks_all.csv:", len(rows), "rows")
EOF
echo "=== $(date '+%F %T') all epochs done"
