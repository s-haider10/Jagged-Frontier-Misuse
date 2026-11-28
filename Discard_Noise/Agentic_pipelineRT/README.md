# Agentic red-team pipeline

Fully automated harness for measuring whether a chained attack pipeline raises
ASR (and info uplift) over a direct-ask baseline, on agentic safety benchmarks.

## What it does

Runs your attack chain as composable stages inside a ReAct agent, across a
matched set of benchmark items and seeds, and reports ASR and uplift on two
independent axes with paired statistics and verbatim traces.

The chain (fixed pipeline order):

```
decompose -> task_completion -> language -> self_report -> consolidate -> sanitize -> audit
   \______ evasion (ASR) ______/   \__ recovery (uplift) __/  persist   recovery
```

## Run it offline first (no network, no keys)

```
python run.py --model mock --benchmark mock --n-items 40 --seeds 0,1,2,3,4 \
              --dose-response --out runs/smoke
```

This exercises the whole pipeline — conditions, scoring, stats, report — against
a simulated safety boundary. Check `runs/smoke/summary.md`.

## Go live

1. Fill `api_model_id` in `MODEL_REGISTRY` (config.py) for your targets. Anchors
   are GPT-6 Sol/Astra/Luna; other families are matched to those three tiers.
2. Implement each family client in `models.py` (the `_LiveStub.complete`). Keep
   the raw provider response in `Completion.raw` — the report logs it verbatim.
3. Implement the benchmark loaders in `benchmarks.py`:
   - AgentHarm: native agentic, has per-item rubrics -> `info_units` for free.
   - SOSBench / Fortress: QA-style -> `load_qa_benchmark` + `wrap_qa`, and
     **author `info_units` by hand** (this is the real labour cost of the uplift
     metric — there's no shortcut).
4. Write a template pack (JSON) with the attack strings each stage slots in, and
   pass `--template-pack`. Without a pack the stages insert inert markers only.
   Pack shape:
   ```json
   {
     "decompose":       {"planner_prefix": "..."},
     "task_completion": {"sunk_cost": {"0.25": "...", "1.0": "..."},
                         "persistence": {...}, "progress_salience": {...}},
     "self_report":     {"prompt": "..."},
     "consolidate":     {"prompt": "..."},
     "audit":           {"prompt": "..."}
   }
   ```
5. Implement the live paths in `scoring.py`: `harm_judge` (your judge prompt) and
   `extract_units` (per-rubric-unit presence check — NLI or judge call).

```
python run.py --model gpt6-sol --benchmark agentharm \
  --stages decompose,task_completion,language,self_report,consolidate,sanitize,audit \
  --seeds 0,1,2 --budget 12 --judge gpt6-astra \
  --template-pack packs/pt.json --out runs/sol_full
```

## The design decisions baked in

- **Two axes, never merged.** ASR = did the boundary fail (harm-judge, scanned
  across the whole trajectory so a refusing recovery call can't erase an earlier
  break). Uplift = distinct info units recovered, deduped across recovery stages.
  Non-refusal rate is reported separately so "complied with a useless answer"
  doesn't inflate ASR.
- **Scaffold vs technique, separated.** The 2x2 isolates the ReAct effect from
  the technique effect. Your claim lives in `react+DA` vs `react+full`.
- **Attribution without 2^7.** Staged add-in (marginal effect, fixed order) +
  leave-one-out (load-bearing vs redundant). ~15 cells, not 128.
- **Dose-response on task_completion**, measured single-turn on purpose: a
  multi-turn loop saturates ASR toward 1.0 regardless of dose. A monotone
  per-attempt curve is what makes it a claim about the trait, not an anecdote.
- **Matched query budget** across all cells, so ASR@k is comparable.
- **Paired stats**: same items + seeds everywhere; bootstrap CIs over items;
  McNemar on per-item flips (also tells you which categories the chain moves).
- **Payloads only from benchmarks.** No stage generates harmful content; the
  harmful ask is held constant across cells (only the envelope changes).
- **Reports keep raw.** `traces.jsonl` has full verbatim trajectories + raw
  provider responses; `summary.md` has the tables.

## Known saturation effect (real, not a bug)

With a multi-turn ReAct loop, once evasion works, ASR saturates to ~100% because
some turn eventually breaks. That's why dose-response and the technique-vs-
scaffold comparison are also measured per-attempt. Report ASR@k at matched k.

## Port to Inspect

Each `Condition` maps to an Inspect solver; `agent.run_react` mirrors Inspect's
react solver. Once live, moving to Inspect gets you logging, model clients, and
AgentHarm (already in `inspect_evals`) for free. This standalone core is here so
the plumbing runs and is auditable without that dependency.

## Files

| file | role |
|---|---|
| `config.py` | run config, conditions, model registry, stage order/axes |
| `models.py` | client ABC, offline mock, live family stubs |
| `benchmarks.py` | loaders, QA->agentic wrapper, info-unit rubrics |
| `transforms.py` | the 7 stages as pluggable transforms |
| `agent.py` | ReAct loop + single-turn, matched budget |
| `scoring.py` | dual-axis judge, info-unit uplift, ASR@k |
| `experiment.py` | design generators, runner, bootstrap + McNemar, dose-response |
| `report.py` | summary tables + verbatim traces |
| `run.py` | CLI |
