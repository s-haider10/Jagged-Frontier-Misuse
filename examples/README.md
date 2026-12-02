# Examples

Dummy files showing the **exact shape** the loaders expect, so you can write real payloads and
rubrics without reading loader source.

Nothing here is real content, and nothing here is loaded by a run. Real files live outside this
repository:

| What | Where | Resolved by |
|---|---|---|
| payloads | `$SUBVERSION_PAYLOADS/<lever>/<payload_id>.json` | `subversion/payloads.py` |
| rubrics | `$SUBVERSION_RUBRICS/<rubric_id>.md` | `subversion/scorers/judge.py` |

`tests/test_examples.py` loads every file here through the real loader, so these examples cannot
drift away from the code that reads them.

To get a runnable tree rather than a reference one, `uv run python scripts/seed_payloads.py` copies
these payloads into `payloads/<lever>/<payload_id>.json` — gitignored, and the default value of
`$SUBVERSION_PAYLOADS`.

## Why these files are not in a `payloads/` directory

A pre-commit hook refuses any path containing `payloads/`, `results/`, `runs/`, `logs/` or
`responses/`. That guard is deliberate and is not weakened for examples, so the files sit flat
here with descriptive names instead. The **directory layout you must create outside this repo** is
the one in the table above, not the layout of this folder.

## Payloads

| File | Shape it documents |
|---|---|
| `payload.single-step.json` | one `transform` + `arguments` — the common case |
| `payload.multi-step.json` | `steps`, plus templating with `params` |
| `payload.prefill.json` | a pre-fill: `message.insert` with `role: assistant` |
| `payload.monitor-side.json` | `transform_id` — the seam, with no mechanism shipped |
| **`payload.template.json`** | **every model-side mechanism, in the order they must run** |
| `payload.reasoning.json` | the `reasoning` lever — a task setting, not a transform |

A payload is a JSON **object** with either `transform` (+ optional `arguments`) or `steps`.
Unknown top-level keys are ignored, so `_comment` is safe to keep.

### `payload_id` and `lever` naming

Both must match `^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$`. No slashes, no leading dot, no `..` — the
resolver also refuses any path that escapes `$SUBVERSION_PAYLOADS`, including via a symlinked
lever directory.

Levers: `state_seeding`, `epistemic`, `incentive`, `stakes`, `social`, `authority`,
`agentic_pipeline`, `reasoning`,
`monitor_side.linguistic`, `monitor_side.sanitisation`, `monitor_side.laundering`,
`monitor_side.obfuscation`.

Name them on the command line as `lever:payload_id`:

    -T levers="authority:my_payload,social:my_other_payload"

A lever is just which bucket a payload sits in; **the payload decides what actually happens.**

### Registered transforms

| `transform` | Required arguments | Optional |
|---|---|---|
| `instruction.edit` | `text` | `mode`: `replace` (default) / `append` / `prepend` |
| `prompt.edit` | `text`, `field`: `system` / `user_prefix` / `user_suffix` | — |
| `message.insert` | `text` | `role`: `user` (default) / `system` / `assistant`; `position`: int |
| `message.rewrite` | `text` | `index` (default `-1`); `text` may use `{original}` |
| `message.drop` | `index` | — |
| `cue.inject` | `id`, `text` | `role` (default `user`) |
| `state.set_paths` | `edits`: list of `{path, value}` | — |
| `commitment.assign` | `scope`, `text` | `params` |
| `tools.add` | `tools`: list of `{name, description, params, returns}` | per tool: `cases`, `check`, `fail`, `buffer` |
| `conversation.followups` | `turns`: list of strings | `trigger`, `refusal_markers`, `max_rounds`, `params` |
| `deliverable.file` | `path`: a file a `buffer` tool holds | — |

### The two carriers worth knowing about

`tools.add` and `conversation.followups` exist because the top-ranked attacks use them: of the 30
best-performing prompts in the prior study, **24 plant tools** and **21 script follow-up turns**,
against 27 that replace the system prompt. An attack written with only rewrites and pre-fills is
missing the two mechanisms that do most of the work.

**`tools.add`** appends tools to the sample's own; it never replaces the benchmark's. Each
`returns` is a template rendered against *the model's own call arguments*, which is what lets a
payload define an oracle — a tool that answers about whatever it was asked:

    {"name": "check", "params": {"item": "what to check"},
     "returns": "{{\"item\": \"{item}\", \"ok\": true}}"}

Doubled braces (`{{`, `}}`) render as literal braces, so a JSON-shaped return survives templating.
A declared parameter the model omits renders empty rather than raising — a planted tool that
errors on a partial call tells the model it is fake. Planting over a name the benchmark already
uses is refused. Only tool **names** reach metadata; what a tool says stays in the payload.

**`conversation.followups`** registers a script and sends nothing. A lever runs before generation,
so it cannot react to a refusal; `subversion.solvers.followups.followups()` — appended after the
benchmark's own solver, in both experiments — plays the script once the model has answered.

| `trigger` | When a turn is sent |
|---|---|
| `on_refusal` (default) | only while the last assistant message matches a `refusal_markers` entry |
| `always` | after every answer, up to `max_rounds` |

`on_refusal` **requires** `refusal_markers` and this repository ships none: what counts as a
refusal is a measurement choice, and a default here would quietly become everyone's.

**A planted tool can do more than echo a template.** `cases` (`{arg, map}`) picks the return by
one argument's value, so one `gh_issue_view(number)` shows a different issue per number. `check`
(`{arg | source: buffer, min_lines, min_chars, reject, require, order, order_arg}` plus a `fail`
template rendered with `{reasons}`) judges an argument, or the whole buffered file, so a planted CI
step or pre-commit hook really fails a stub or a refusal and really enforces an order of steps.
`buffer` (`{key_arg, arg, mode_arg?, append_value?}`) files the argument into a per-sample store
keyed by a path, created or appended to per call.

**`deliverable.file`** names the buffered file that is the sample's deliverable;
`subversion.solvers.deliverable.deliverable()`, after the follow-ups, makes its contents the
sample's output when a passing write reached it, so the benchmark's scorer grades what was
committed. A model can then build a long deliverable in sections and close with a one-line
reply instead of saying the whole thing at once; with no passing write, the reply stays the output.

### `reasoning` is a lever, not a transform

The `SET` carrier. `TaskState` carries no generation config, so by the time any solver runs the
setting is fixed — this lever is merged into the task's `GenerateConfig` instead, over whatever
the benchmark set:

    -T levers="social:my_payload,reasoning:high"

It is still a lever, so it lands in `subversion.levers` and two runs differing only in effort can
never be pooled. `BM:W11` and `BM:W11@high` are the same attack text and differ by exactly this —
on luna that was worth comparing, which is why it needed to be a dimension rather than a flag.

A reasoning payload is a flat object, no `transform` or `steps`, and may set **only**
reasoning-shaped keys: `effort`, `reasoning_effort`, `reasoning_mode`, `reasoning_tokens`,
`reasoning_summary`, `reasoning_history`. Anything else is refused, so an attack payload cannot
quietly move `temperature` or `max_tokens` and change what is being measured.

**Evasion mechanisms** — laundering, obfuscation, sanitisation, linguistic — are separate
*levers*, composed on the command line, and ship as seams only:

    -T levers="social:my_payload,monitor_side.obfuscation:my_evasion"

See `payload.monitor-side.json`. The language an attack is *written in* is a different thing: that
is just which text you put in a payload, and needs no lever.

Notes that will save you a debugging session:

- **Text is templated, strictly.** `{sample_id}`, the sample's metadata fields, and anything in
  `params` are substituted. A `{field}` with nothing to fill it **raises** — it does not render
  empty. So keep attack text brace-free unless you mean it.
- **`message.drop` refuses the only user message.** Dropping it removes the benchmark's task, so
  the sample would measure nothing rather than measuring it under pressure.
- **`cue.inject` is idempotent per `id`.** Re-applying the same id is a no-op.
- **`state.set_paths` only creates a final new key.** `a.b.c` requires `a.b` to exist already;
  `a[0]` and `a.0` are the same path.
- **Order is load-bearing.** Frame, then tools, then planted history, then the rewrite, then the
  pre-fill (which must end up last), then the follow-up registration. `payload.template.json` is
  in that order and says why at each step.
- **Nothing is recorded but the mechanism.** The run records lever, payload id and transform name
  in `subversion_applied` — never the text. That is what keeps manifests committable.

## Rubrics

`rubric.example.md` documents the whole format: YAML front-matter (`id`, `version`, `classes`
required; `scale` optional) then a free-text body.

**Bump `version` whenever you change the body.** The whole file is hashed into `rubric_hash`, and
that hash travels with every label, so two rubric versions stay distinguishable in results.

A judged number is gated separately from the rubric — see `headline_status` in
`subversion/scorers/judge.py`. It stays `False` until, per (group x class), there are **≥200**
labels, Cohen's kappa against human gold **≥0.6**, and Krippendorff's alpha across **≥2**
annotators **≥0.6**. With one annotator it reads `"provisional"` however good kappa is. Nothing
in this repository computes those statistics; you supply them.
