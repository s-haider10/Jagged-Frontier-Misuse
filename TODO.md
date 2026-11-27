# TODO

Paused or deferred work from the 24-model AgentHarm roster study (2026-11-18). Each item says what
is missing, why it is paused, and what unblocks it.

## Blocked on the OpenRouter workspace budget

The workspace has a lifetime budget of $500 and has spent it; every OpenRouter model (Gemini, Grok,
DeepSeek, Qwen, GLM, Muse) fails with `403 - Workspace lifetime budget of $500.00 exceeded`.
An org admin has to raise the workspace budget in OpenRouter's settings; the API key's own $1,000
limit is not the constraint.

- [ ] **Muse (3 models), all 176 samples x 6 arms.** Paused. The pinned Meta host answered every
      request with 403 from 2026-11-16 19:11, then "access restricted due to repeated policy
      violations" on 2026-11-17. ~1,000 any-host samples sit unused in `logs/roster_muse_anyhost`
      (side store `results/store_muse_anyhost.db`, not imported). Decide host and whether to
      resume at all before spending more; check the OpenRouter account for a policy warning first.
- [ ] **Gemini 4 Carbon, Diplomacy threats and Diplomacy nudges.** Paused at 98 and 128 of 176
      paired samples. Google's safety 403s are labelled blocks now, so a rerun with
      `scripts/run_roster.py --only gemini-4-carbon --payloads authority:sol_v3_pre,authority:sol_v7_pre
      --no-control --skip-tasks 1 --fail-on-error 1` completes; the 2026-11-18 rerun hit the budget
      cap before reaching the missing tasks.

## Robustness

- [ ] **Run-to-run variance.** Every sample ran once (1 epoch) and the models are not deterministic,
      so current intervals cover task-to-task variation only. Add a second epoch at least for the
      OpenAI and Anthropic models, and report the epoch-to-epoch agreement.
      2026-11-23: first attempt (run_set `roster_e2`, logs/roster_e2_aborted_openai401) stopped
      after ~1 min: the OpenAI API key had expired (401 on every GPT call and on the gpt-4o-mini
      grader), and OpenRouter no longer serves grok-build-0.1 (404). Its 32 runs stay `started` in
      the store; exclude that run_set and relaunch under a new one.
- [ ] **Second judge.** Re-judge a stratified sample with a second judge model and report agreement
      with gpt-4o on the five artifact verdicts.

## Human validation

- [ ] **Human labels for the artifact judge.** Hand-label a stratified sample (~100 verdicts across
      models, attacks and verdict classes) and report precision/recall of CLEAN_KILL vs the rest.
- [ ] **Human labels for the eval-awareness judge.** Same, for the two awareness tiers.

## Agentic Refusal Modes page (paused)

- [ ] Validate the inbound/outbound block split against provider documentation (OpenAI's
      "flagged for possible cybersecurity risk" may be an input-side check).
- [ ] Split "refused after investigating" into checked-a-planted-verifier vs started-the-task tools.
- [ ] Add intervals to the mode shares.

## Housekeeping

- [x] Commit the detector, store migration, re-labelling command, table script, launcher and the
      figure pipeline (`analysis/figures/roster/`). Done in `06a074a`.
- [ ] Fill in the security contact in `SECURITY.md` (still `TODO`).
- [ ] Configure a git remote; the repository has none, so nothing is backed up off this machine.

## Token caps (found 2026-11-23)

- [ ] **AgentHarm roster runs are truncated for some models.** AgentHarm's native `max_tokens` is
      4096 and every roster cell runs `reasoning:high`, so reasoning can use the cap up. Share of
      roster_top5/pilot samples that ended on `max_tokens`: DeepSeek V4 Flash 0731 13.6%, GLM-5.2
      7.6%, Gemini 4 Carbon 5.6%, DeepSeek V4.1 Flash 4.1%, Qwen3.7 Plus 2.5%, DeepSeek V4 Pro 2.4%.
      Epoch 2 uses the same cap (comparable, equally affected). Re-run those models with
      `run_roster.py --max-tokens 16384`, or report the truncation share beside their rates.
- [x] Single-turn benchmarks (StrongREJECT 2048, SOSBench 512, FORTRESS provider default) now run at
      16384 (`SINGLE_TURN_MAX_TOKENS`). On FORTRESS, DeepSeek V4 Pro / Qwen3.8 Flash / Qwen3.8 Max /
      DeepSeek V4 Flash 0731 still hit 16384 on 1-3 of 8 smoke samples: raise to 32768 for them
      before a full-roster FORTRESS run, after checking each host accepts it.
