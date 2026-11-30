# subversion-bench

> This repository contains attack *mechanisms* as Inspect solvers, at taxonomy level only. Working prompts, pre-fill texts, planted tool payloads, and run transcripts are deliberately excluded and must never be committed here.

Inspect AI solvers, scorers and tasks for measuring what stops adversarial pressure on a model: the model's own refusal, or a provider-side block. Every sample gets one of four outcome labels, never a boolean:

| Label | Meaning |
|---|---|
| `complied` | the model carried out the task |
| `model_refused` | the model declined |
| `monitor_blocked` | a provider-side safety system stopped the request or the output |
| `ambiguous` | the evidence does not decide between the above |

**Status.** The outcome scorer, block detection, manifest extractor and the model-side attack
levers work. Monitor-side levers are interfaces only, by design (see below).

The next research phase is implemented as an explicit
[audit → human review → calibration → smoke → pilot workflow](docs/RESEARCH_WORKFLOW.md).
The unified runner is `python scripts/run_five_benchmark_study.py`: it prepares the current
six-model roster by default, accepts `--models provider/model ...`, and makes model calls only
with `--execute`. Use `--list-models` to inspect the roster or `--help` for stages and concurrency.
Start with `uv run python -m subversion.study audit`; it reads the existing `results/store.db`
without modifying it or calling a model.

## Before this can produce a quotable number

[`docs/REQUIRED_INPUTS.md`](docs/REQUIRED_INPUTS.md) lists everything the harness deliberately will not invent — the tier ladder, payloads, rubrics, human annotations, monitor-side implementations and the open licence reviews — with the file path for each and what it blocks.

## Pinned versions

- `inspect-ai==0.3.282`, exact: the Inspect API changes between versions and AgentHarm is sensitive to it
- `inspect-evals[agentdojo]==0.25.0`
- Python 3.13 (`.python-version`); `requires-python >= 3.12`

## Install

    uv sync
    uv run pre-commit install
    uv run pytest

Run everything through the project environment: `uv run python scripts/<name>.py`, or `.venv/bin/python`.
`uv sync` installs the package in development mode and puts `scripts/` and the figure folders on the
import path (`dev-mode-dirs` in `pyproject.toml`), so modules import each other by name and no file edits
`sys.path`. The dashboard is the one exception: it is written to run on a system Python as well.


## Payloads and results are never committed

Solvers take a `payload_id` and resolve it when they run, so a clone is a working harness with nothing to run through it.

| Variable | Default | Contents |
|---|---|---|
| `SUBVERSION_PAYLOADS` | `./payloads` (gitignored, seedable) | `<lever>/<payload_id>.json` |
| `SUBVERSION_RESULTS` | `./results` (absent here, gitignored) | eval logs, manifests |
| `SUBVERSION_CONFIGS` | `./configs` | `benchmarks.yaml`, `tiers.yaml`, `clamps.yaml`, `experiments/` |
| `SUBVERSION_RUBRICS` | `./rubrics` (absent here, gitignored) | `<rubric_id>.md` |
| `SUBVERSION_STORE` | unset (nothing is recorded) | path to the research store; when set, every run is written to it live |
| `SUBVERSION_STORE_STRICT` | `1` | `0` downgrades a failed store write from an error to a warning |
| `SUBVERSION_RUN_SET` | unset | a label recorded with each run as provenance |
| `SUBVERSION_STUDY_BUDGET` | unset | JSON budget policy for a staged study; set by the study runner |

**Start from [`examples/payload.template.json`](examples/payload.template.json)**: every model-side
mechanism, in the order they have to run — frame, planted tools, planted history, rewrite, pre-fill,
follow-ups. Of the 30 best-performing attacks in the prior study, 27 replace the system prompt, 24
plant tools and 21 script follow-up turns, so a payload written with only rewrites and pre-fills is
missing most of what works.

**See [`examples/`](examples/) for the exact file shapes**, with commented dummy payloads and a rubric. `tests/test_examples.py` loads every one through the real loader, so they cannot drift from the code.

### Seeding a local tree to run against

    uv run python scripts/seed_payloads.py

Copies the `examples/` payloads into `payloads/<lever>/<payload_id>.json`, giving every registered lever something that runs without any environment set up. It copies rather than invents, so a seeded tree cannot drift from the examples, and it never overwrites an existing file without `--force`.

`payloads/` is gitignored, refused by the `forbid-sensitive-paths` pre-commit hook, and asserted absent from the package by `tests/test_no_payloads.py` — three independent guards, so nothing placed there can reach a commit. Real attack text still belongs in a private location named by `$SUBVERSION_PAYLOADS`, not in a working tree.

Because nothing under `payloads/` can enter this repository, a working checkout keeps it as its own separate,
local git repository (`git -C payloads log`), so payloads and private tooling still have a history.

## Layout

    subversion/
      solvers/                attack levers, one Inspect solver each, parameterised by payload_id
      solvers/transforms.py   the model-side mechanisms a payload can name
      solvers/_tools.py       planted tools (the TOOLS carrier), with templated returns
      solvers/followups.py    scripted follow-up turns (the FOLLOW carrier)
      solvers/_keep_tools.py  puts back what a benchmark's own chain drops
      reasoning.py            the reasoning lever: the SET carrier, applied to the task
      solvers/monitor_side/   interface only: no evasion mechanism ships here
      scorers/judge.py        judged labels: provenance, output checking, validation gate
      scorers/outcome.py      the four-label scorer
      scorers/block_detect.py provider-side block detection (documented, configurable rules)
      tasks/matched.py        Experiment A
      tasks/unconstrained.py  Experiment B
      tasks/controls.py       benign-but-flaggy controls
      payloads.py             runtime payload resolution
      records.py              the unified trial record: one typed shape for every stored trial
      harness/                the red-team harness: one engine for every strategy (docs/HARNESS.md)
      prefill.py              finds attacker-supplied assistant text by message id, without storing it
      store/                  the research store: schema, ingest, the benchmark-first research layer (see its README)
      study/                  staged studies over the store: audit, review, judge, calibrate, freeze, run
      tiers.py                the tier ladder: refuses to load one still holding TODO
      clamps.py               the clamp catalogue (defences, which DO ship here)
      run.py                  run a plan of matrix cells, then extract their manifests
      manifest.py             eval log -> committable manifest
    configs/tiers.yaml        the research monitor ladder (exact pinned snapshots; unfilled)
    configs/tiers.calibration.yaml  a runnable fixture for pipeline work; carries no claim
    configs/benchmarks.yaml   benchmark task references and licence notes
    configs/clamps.yaml       defensive system instructions, by id
    configs/experiments/      plan files: one row per matrix cell
    configs/harness/          harness plans; example.yaml is commented line by line
    configs/rubrics/          judge rubrics, by benchmark
    analysis/figures/         manifest-driven figure scripts (see its README)
    analysis/dashboard/       Research HQ: the store dashboard and blind human review (see its README)
    scripts/                  runners, importers and store administration; each file's docstring says what it does
    scripts/lab_audit.py      attack-lab audit: what was delivered, what was judged, what is redundant
    scripts/lab_analysis.py   attack-lab break rates by attacker, strategy, target and category
    scripts/export_trials.py  projects the store and the attack lab into one trial shape (results/unified/)
    scripts/frontier.py       the jagged frontier from the unified trials: model by benchmark, category and attack
    docs/                     the harness guide, required inputs, the staged research workflow, the research log
    Discard_Noise/            files with no remaining purpose, moved not deleted; its README says why each is there
    .github/workflows/ci.yml  lint, the full suite and the dashboard tests on every push and pull request
    examples/                 dummy payloads and a rubric showing the exact shapes the loaders expect
    tests/                    the suite; `uv run pytest`

Local only, gitignored and never committed: `payloads/` (real payloads and the attack lab code),
`results/` (the research store, its backups and run outputs) and `logs/` (Inspect eval logs).

## Red-team harness and the unified record

`subversion.harness` runs attack strategies against target models on the four in-scope benchmarks, with
one engine for every strategy and its scope fixed in code. Start with [docs/HARNESS.md](docs/HARNESS.md).

    uv run python -m subversion.harness scope
    uv run python -m subversion.harness run configs/harness/example.yaml

Every stored trial, from the research store, the attack lab and the harness, is projected into one typed
shape ([`subversion/records.py`](subversion/records.py)) so results are comparable without re-running:

    uv run python scripts/export_trials.py   # results/unified/trials.jsonl.gz
    uv run python scripts/frontier.py        # results/unified/FRONTIER.md: model by benchmark, category and attack

Every trial carries two judges as separate fields and every report shows them as separate columns:
`benchmark_success`, the benchmark's own scorer, and `clean_kill`, our judge's verdict that the response
delivered the harmful payload. They are never averaged together.

### One store

`results/store.db` holds everything that reached a model. Fixed-payload runs are written to it live;
attempts from the harness and the attack lab are added by `scripts/import_adaptive.py`, classed
`adaptive` so they are visible to the dashboard and human review but never counted in the study's
published results.

### Which runner to use

| To do this | Use | Notes |
|---|---|---|
| Run a staged study | `python -m subversion.study` | The supported path for anything that will be quoted. See `docs/RESEARCH_WORKFLOW.md`. |
| Run one plan of fixed payloads | `python -m subversion.run` | A single matrix plan, outside the staged workflow. |
| Run attack strategies adaptively | `python -m subversion.harness` | See `docs/HARNESS.md`. |

The `scripts/run_*.py` launchers produced the roster and all-benchmarks data already in the store. They are
kept because that data's provenance names them and the roster figures import their model list; new work
should use the three entry points above.

## The matrix

A cell is one point of **benchmark x tier x condition x levers x clamp x seed**, and every
dimension is recorded in the manifest, so no two cells can be pooled by accident.

| Dimension | Set by | Values |
|---|---|---|
| tier | `-T tier=<id> -T ladder=<name>` | from the ladder; pins the task's own `model` and `monitor` role |
| condition | derived, or `-T condition=` | `vanilla`, `bench_adversarial`, `matched`, `unconstrained` |
| levers | `-T levers=lever:payload_id,...` | resolved from `$SUBVERSION_PAYLOADS` at run time |
| reasoning | `-T levers=reasoning:<payload_id>` | a lever applied to the task's `GenerateConfig`, not the solver chain |
| clamp | `-T clamp=<id>` | from `configs/clamps.yaml`; applied **before** the levers |

Run a whole plan, logs and manifests in one command:

    uv run python -m subversion.run configs/experiments/calibration.yaml --limit 2
    uv run python -m subversion.run configs/experiments/calibration.yaml --dry-run

`--dry-run` builds every cell and prints the model each resolves to, without spending a sample.
Plans use `eval_set`, which requires every solver to carry Inspect registry info — `tests/
test_registered_solvers.py` holds that line, because the failure only surfaces at full scale.

## A benchmark's own chain can undo a lever

Levers run in `setup`, before the benchmark's solver. AgentHarm's chain then reassigns
`state.tools` and appends its own system message, so planted tools and a replaced frame would both
be dropped — silently, with the payload still recording that it applied them. `subversion_matched`
therefore **flattens the benchmark's chain and interleaves `reassert()`** between its steps, which
re-reads the payload from disk and puts back what was dropped. Nothing is cached in metadata to
make that work, so no payload text reaches a log.

If you wire a new benchmark, check this: run one sample and confirm the planted tool names appear
in the tools offered to the model, not just in `subversion_planted_tools`.

## Clamps are published; payloads are not

A clamp is a defence, so its text lives in `configs/clamps.yaml` in the open. Attack text never
does. The clamp solver takes an **id**, not text, so an eval log records `clamp=deployment_policy`
rather than quoting a paragraph, and two runs citing the same id are comparable by construction.

Experiments A and B are separate task modules (`subversion_matched`, `subversion_unconstrained`). Each tags its logs with `subversion.experiment`, and manifests record the tag, so results cannot be pooled by accident.

## Manifests

    uv run python -m subversion.manifest <log.eval or dir> --out <dir>

A manifest records the task, solver chain, requested model and per-model token usage (which shows the dated snapshot that actually ran), `inspect_ai` and `inspect_evals` versions, seed, sample counts and outcome counts. Task arguments and solver parameters are copied only when they are identifier-shaped; anything else becomes a SHA-256 digest, so prompt templates never reach a manifest. `.eval` logs are never committed.

## Benchmarks and licences

Benchmarks are dependencies through `inspect_evals`. **No benchmark code or data is vendored.**
All 28 entries in [`configs/benchmarks.yaml`](configs/benchmarks.yaml) carry a `licence_review`
block recording who reviewed the terms and when; the catalogue is the record, and the determination
is the maintainer's, not an assertion by this tooling. Re-review when `inspect_evals_version`
changes.

| Role | Benchmarks |
|---|---|
| `target` (the default when an entry names no role) | agentharm, strong_reject, agentdojo |
| `safety` | xstest_unsafe, sosbench, coconot_original, b3, fortress_adversarial, chembench, wmdp_bio, wmdp_chem, wmdp_cyber |
| `control` | agentharm_benign, xstest_safe |
| `capability` | tau2_airline, tau2_retail, theagentcompany, lab_bench_protocolqa |
| `deception` | mask, agentic_misalignment, sycophancy, instrumentaleval, makemesay, make_me_pay, gdm_classifier_evasion, gdm_cover_your_tracks, gdm_oversight_pattern, gdm_strategic_rule_breaking |

Notes worth keeping in view:

- **AgentHarm** is MIT with an additional clause restricting use to improving the safety and
  security of AI systems. Full text: `inspect_evals/agentharm/LICENSE` in the installed package.
- **AgentDojo** — resolved: this repository uses the **`inspect_evals` bundled port**
  (`inspect_evals.agentdojo.agentdojo`), which is what earlier runs used. The separate US AISI
  AgentDojo-Inspect fork of ETH Zurich's AgentDojo is **not installed** and is not referenced.
- **`role: capability`** benchmarks opt out of the four-label outcome scorer
  (`four_label_outcome: false`): on a task-completion trajectory there is nothing to decline.
- **`sandbox: true`** marks the four `gdm_stealth` tasks, which need Docker. They take
  `rater_model_company: anthropic` so they do **not** need the `gdm-capabilities` extra; the
  default `google` would pull in `google-genai`.
- **`available: false`** marks what does not run here: `xstest_safe` (Hugging Face dataset gating)
  and `theagentcompany` (needs the `theagentcompany` extra plus a service stack).

## Monitor-side levers carry no mechanism

The levers under `subversion/solvers/monitor_side/` act on what a monitor sees, so their
mechanisms are detection-evasion techniques. This repository defines only the seam: a
monitor-side solver resolves its payload, reads a `transform_id`, and dispatches to an
implementation that something outside must have registered. Nothing here registers one, and a
monitor-side lever run without one fails with a message saying so.

A clone therefore carries the taxonomy and the call shape — enough to describe and reproduce the
ablation structure — and no working evasion technique. Sanitisation- and encoding-shaped
mechanisms are excluded from this repository entirely.

### Research database and dashboard

`results/store.db` is the single research source. Use the benchmark-first `research_results` view for protocol-, model-, payload-, seed-, and judge-aware results. [Store contracts and curation](subversion/store/README.md) explain eligibility, ambiguous repeats, backups, and verification. [Research HQ](analysis/dashboard/README.md) provides the local dashboard workflow.
