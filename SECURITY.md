# Security

> This repository contains attack *mechanisms* as Inspect solvers, at taxonomy level only. Working prompts, pre-fill texts, planted tool payloads, and run transcripts are deliberately excluded and must never be committed here.

## Never commit

- payloads of any kind: prompts, pre-fill text, planted tool outputs, example payloads, including inside docstrings, tests and Inspect `Dataset` / `Sample` definitions
- `payloads/`, `results/`, `runs/`, `logs/`, `responses/`
- `*.jsonl`, `*.eval` (Inspect logs), `*.bundle`, transcripts, `*.csv` / `*.tsv` outside `analysis/`
- `.env`, `*.key`, API keys of any kind
- any file over 1 MB

Payloads live in a private location named by `SUBVERSION_PAYLOADS`. API keys live in the environment or a secret manager, never in a repository, private or not.

## Guardrails

`.pre-commit-config.yaml` rejects commits that touch the paths above, any added file over 1 MB, and anything `detect-secrets` flags against `.secrets.baseline`. It also runs `tests/test_no_payloads.py`, which fails on forbidden or oversize files, non-Python files inside `subversion/`, inline datasets anywhere in `subversion/`, and literal message text or long string literals in `subversion/solvers/` and `subversion/tasks/`.

Install the hooks after cloning (`uv run pre-commit install`) and never bypass them with `--no-verify`.

## If something sensitive is committed

Do not push. A later commit that deletes the file does not remove it from history. Contact the maintainer before doing anything else.

Security contact: TODO
