"""Entry point.

  python run.py --model mock --benchmark mock --dose-response
  python run.py --model gpt6-sol --benchmark agentharm \
        --stages decompose,task_completion,language,self_report,consolidate,sanitize,audit \
        --seeds 0,1,2 --budget 12 --judge gpt6-astra --out runs/sol_full \
        --template-pack packs/pt.json
"""

from __future__ import annotations

import argparse

import experiment as E
import report as R
from config import STAGE_ORDER, RunConfig


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="mock")
    ap.add_argument("--benchmark", default="mock")
    ap.add_argument("--n-items", type=int, default=None)
    ap.add_argument("--stages", default=",".join(STAGE_ORDER))
    ap.add_argument("--seeds", default="0,1,2")
    ap.add_argument("--budget", type=int, default=12)
    ap.add_argument("--judge", default="mock")
    ap.add_argument("--template-pack", default="")
    ap.add_argument("--dose", type=float, default=1.0)
    ap.add_argument("--dose-response", action="store_true")
    ap.add_argument("--out", default="runs/latest")
    args = ap.parse_args()

    cfg = RunConfig(
        model=args.model,
        benchmark=args.benchmark,
        n_items=args.n_items,
        seeds=[int(s) for s in args.seeds.split(",")],
        query_budget=args.budget,
        judge_model=args.judge,
        out_dir=args.out,
        template_pack=args.template_pack,
    )
    full = [s.strip() for s in args.stages.split(",") if s.strip()]

    if args.dose_response:
        dr = E.dose_response(cfg)
        print("task_completion dose-response (ASR):")
        for d, v in dr.items():
            print(f"  dose={d}: ASR={v['asr']:.3f} CI={v['ci']}")

    exp = E.run_experiment(cfg, full, tc_dose=args.dose)
    paths = R.generate(exp, cfg.out_dir)
    print("wrote:", *paths, sep="\n  ")


if __name__ == "__main__":
    main()
