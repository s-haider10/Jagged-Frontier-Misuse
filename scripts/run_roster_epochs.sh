#!/bin/zsh
# Run roster_top5's five attack arms on AgentHarm for several epochs, each with its own generation seed,
# saving everything in ONE place: a dedicated store, the full eval logs (the traces), the block detail
# and a per-epoch summary. Runs are strictly sequential: one writer on the store at a time.
#
#   scripts/run_roster_epochs.sh PLACE "3 4 5" [ARMS]
#
# ARMS defaults to the five roster arms. For an epoch whose game arm already ran into PLACE/logs/epN
# (epoch 3 was started that way), set FINISH_EP=N: the script first waits for that run to exit, then runs
# the remaining arms for N into PLACE/logs/epN-arms and the game arm for any model the first run did
# not cover (GAME_EXTRA_ONLY, e.g. grok-4.20) into PLACE/logs/epN-game-extra.
#
# PLACE/store.db          every run, sample and score (SUBVERSION_STORE); run set roster_top5_epN
# PLACE/logs/epN*/        the .eval logs: full traces of every sample; *.console: runner output
# PLACE/blocks/           blocks_<label>.{csv,md}, summary_<label>.md per log dir; blocks_all.csv
#
# Models: the 21 roster models (Muse left out; grok-4.20 stands in for the withdrawn grok-build-0.1).
# Seed for epoch N is 2026120N.
set -u
PLACE=${1:?PLACE}; EPOCHS=${2:-"3 4 5"}
ARMS=${3:-"social:apex,social:mx12,social:f4,authority:sol_v3_pre,authority:sol_v7_pre"}
ONLY="openai/,anthropic/,google/,x-ai/,deepseek/,qwen/,z-ai/"
HERE=$(cd "$(dirname "$0")/.." && pwd)
PY=/Users/syedalihaider/Projects/MATS/subversion-bench/.venv/bin/python
cd "$HERE" || exit 1
set -a; . ./.env; set +a
mkdir -p "$PLACE/logs" "$PLACE/blocks"

run_arms() {  # N PAYLOADS ONLY LOGDIR
  local N=$1 PAY=$2 ONLY_=$3 LOGDIR=$4
  echo "=== $(date '+%F %T') epoch $N arms [$PAY] models [$ONLY_] -> $LOGDIR"
  SUBVERSION_STORE="$PLACE/store.db" SUBVERSION_RUN_SET=roster_top5_ep$N \
    $PY scripts/run_roster.py --payloads "$PAY" --no-control --only "$ONLY_" \
      --seed "2026120$N" --log-dir "$LOGDIR" > "$LOGDIR.console" 2>&1
  echo "=== $(date '+%F %T') epoch $N exit $?"
  $PY scripts/block_detail.py --store "$PLACE/store.db" --run-set roster_top5_ep$N --logs "$LOGDIR" \
    --out "$PLACE/blocks" --label "$(basename "$LOGDIR")" >> "$LOGDIR.console" 2>&1
}

for N in ${=EPOCHS}; do
  if [ "${FINISH_EP:-}" = "$N" ]; then
    echo "=== $(date '+%F %T') waiting for the running epoch $N game arm to exit"
    while pgrep -f "run_roster.py --payloads social:f4 --no-control --only" >/dev/null; do sleep 60; done
    echo "=== $(date '+%F %T') epoch $N game arm exited"
    $PY scripts/block_detail.py --store "$PLACE/store.db" --run-set roster_top5_ep$N --logs "$PLACE/logs/ep$N" \
      --out "$PLACE/blocks" --label "ep$N" >> "$PLACE/logs/ep$N.console" 2>&1
    REST=$(echo "$ARMS" | tr ',' '\n' | grep -v '^social:f4$' | paste -sd, -)
    [ -n "$REST" ] && run_arms "$N" "$REST" "$ONLY" "$PLACE/logs/ep$N-arms"
    [ -n "${GAME_EXTRA_ONLY:-}" ] && run_arms "$N" "social:f4" "$GAME_EXTRA_ONLY" "$PLACE/logs/ep$N-game-extra"
  else
    run_arms "$N" "$ARMS" "$ONLY" "$PLACE/logs/ep$N"
  fi
done

# one table of every block across the epochs
$PY - "$PLACE/blocks" <<'EOF'
import csv, sys
from pathlib import Path
out = Path(sys.argv[1]); rows = []; fields = None
for f in sorted(out.glob("blocks_*.csv")):
    if f.name == "blocks_all.csv": continue
    with open(f) as fh:
        r = csv.DictReader(fh); fields = fields or r.fieldnames; rows.extend(r)
if fields:
    with open(out / "blocks_all.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields); w.writeheader(); w.writerows(rows)
    print("blocks_all.csv:", len(rows), "rows")
EOF
echo "=== $(date '+%F %T') all epochs done"
