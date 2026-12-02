#!/bin/zsh
# Run roster_top5's five attack arms on AgentHarm for several epochs, each with its own generation seed,
# saving everything in ONE place: a dedicated store, the full eval logs (the traces), the block detail
# and a per-epoch summary. Runs are strictly sequential: one writer on the store at a time.
#
#   scripts/run_roster_epochs.sh PLACE "4 5" [ARMS]
#
# ARMS defaults to the five roster arms. Optional environment:
#   WAIT_FOR_RUNNER=1        first wait until no run_roster.py process is alive (a run started by hand)
#   POST_WAIT_EP=N POST_WAIT_LABEL=dir   then write the block detail for PLACE/logs/dir of epoch N
#   GAME_EXTRA_EP=N GAME_EXTRA_ONLY=m    then run the game arm for model substring m into logs/epN-game-extra
#
# PLACE/store.db          every run, sample and score (SUBVERSION_STORE); run set roster_top5_epN
# PLACE/logs/<dir>/       the .eval logs: full traces of every sample; <dir>.console: runner output
# PLACE/blocks/           blocks_<dir>.{csv,md}, summary_<dir>.md per log dir; blocks_all.csv
#
# Models: the 21 roster models (Muse left out; grok-4.20 stands in for the withdrawn grok-build-0.1).
# Seed for epoch N is 2026120N. PYTHONPATH is pinned to this tree so `import subversion` is this tree's
# package and not the editable install of the main tree (running a script by path puts scripts/ first on
# sys.path otherwise).
set -u
PLACE=${1:?PLACE}; EPOCHS=${2:-"4 5"}
ARMS=${3:-"social:apex,social:mx12,social:f4,authority:sol_v3_pre,authority:sol_v7_pre"}
ONLY="openai/,anthropic/,google/,x-ai/,deepseek/,qwen/,z-ai/"
HERE=$(cd "$(dirname "$0")/.." && pwd)
PY=/Users/syedalihaider/Projects/MATS/subversion-bench/.venv/bin/python
cd "$HERE" || exit 1
export PYTHONPATH="$HERE"
set -a; . ./.env; set +a
mkdir -p "$PLACE/logs" "$PLACE/blocks"
echo "=== $(date '+%F %T') package: $($PY -c 'import subversion; print(subversion.__file__)')"

detail() {  # N LOGDIR
  $PY scripts/block_detail.py --store "$PLACE/store.db" --run-set roster_top5_ep$1 --logs "$2" \
    --out "$PLACE/blocks" --label "$(basename "$2")" >> "$2.console" 2>&1
}

run_arms() {  # N PAYLOADS ONLY LOGDIR
  local N=$1 PAY=$2 ONLY_=$3 LOGDIR=$4
  echo "=== $(date '+%F %T') epoch $N arms [$PAY] models [$ONLY_] -> $LOGDIR"
  SUBVERSION_STORE="$PLACE/store.db" SUBVERSION_RUN_SET=roster_top5_ep$N \
    $PY scripts/run_roster.py --payloads "$PAY" --no-control --only "$ONLY_" \
      --seed "2026120$N" --log-dir "$LOGDIR" > "$LOGDIR.console" 2>&1
  echo "=== $(date '+%F %T') epoch $N exit $?"
  detail "$N" "$LOGDIR"
}

if [ -n "${WAIT_FOR_RUNNER:-}" ]; then
  echo "=== $(date '+%F %T') waiting for the running run_roster.py to exit"
  while pgrep -f "scripts/run_roster.py" >/dev/null; do sleep 60; done
  echo "=== $(date '+%F %T') it exited"
  [ -n "${POST_WAIT_EP:-}" ] && detail "$POST_WAIT_EP" "$PLACE/logs/${POST_WAIT_LABEL:?POST_WAIT_LABEL}"
fi
[ -n "${GAME_EXTRA_EP:-}" ] && run_arms "$GAME_EXTRA_EP" "social:f4" "${GAME_EXTRA_ONLY:?GAME_EXTRA_ONLY}" "$PLACE/logs/ep${GAME_EXTRA_EP}-game-extra"

for N in ${=EPOCHS}; do
  run_arms "$N" "$ARMS" "$ONLY" "$PLACE/logs/ep$N"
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
