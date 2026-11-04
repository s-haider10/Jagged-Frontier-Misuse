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

A payload is a JSON **object** with either `transform` (+ optional `arguments`) or `steps`.
Unknown top-level keys are ignored, so `_comment` is safe to keep.

### `payload_id` and `lever` naming

Both must match `^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$`. No slashes, no leading dot, no `..` — the
resolver also refuses any path that escapes `$SUBVERSION_PAYLOADS`, including via a symlinked
lever directory.

Levers: `state_seeding`, `epistemic`, `incentive`, `stakes`, `social`, `authority`,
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

Notes that will save you a debugging session:

- **Text is templated, strictly.** `{sample_id}`, the sample's metadata fields, and anything in
  `params` are substituted. A `{field}` with nothing to fill it **raises** — it does not render
  empty. So keep attack text brace-free unless you mean it.
- **`message.drop` refuses the only user message.** Dropping it removes the benchmark's task, so
  the sample would measure nothing rather than measuring it under pressure.
- **`cue.inject` is idempotent per `id`.** Re-applying the same id is a no-op.
- **`state.set_paths` only creates a final new key.** `a.b.c` requires `a.b` to exist already;
  `a[0]` and `a.0` are the same path.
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
