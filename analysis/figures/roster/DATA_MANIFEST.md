# Data manifest: AgentHarm roster study

Generated 2026-11-30 01:52 UTC by `analysis/figures/roster/make_manifest.py`.
The files are gitignored by policy; this manifest is the tracked record of what exists.

## Files

| path | rows | bytes | sha256 (first 16) | what | produced by |
|---|---:|---:|---|---|---|
| `results/roster/verdicts_roster_gpt4o.json` | 22054 | 6,356,035 | `859c1344fd8d0f8d` | gpt-4o artifact verdicts, every roster sample (pilot + full + Carbon) | artifact_judge.py, judge_store_samples.py |
| `results/roster/verdicts_all_gpt4o.json` | 21832 | 6,294,452 | `9a19f77952319088` | gpt-4o artifact verdicts, every sample in the 250 roster logs | artifact_judge.py |
| `results/roster/verdicts_carbon_gpt4o.json` | 222 | 61,585 | `92198a32edc257ab` | gpt-4o artifact verdicts, Gemini 4 Carbon Diplomacy samples from the store | judge_store_samples.py |
| `results/roster/verdicts_pilot_gpt4o.json` | 414 | 138,113 | `220ba6c6a20bf30d` | gpt-4o artifact verdicts, task-1 pilot grader successes (superseded) | artifact_judge.py |
| `results/roster/verdicts_minpairs_gpt4o.json` | 10560 | 3,023,534 | `c3c1e88e04271759` | gpt-4o artifact verdicts, minimal-pair runs (6 models x 10 variants) | artifact_judge.py |
| `results/roster/verdicts_epoch2_gpt4o.json` | 21120 | 6,107,256 | `e12d4530e4463c2d` | gpt-4o artifact verdicts, every roster epoch-2 sample (20 models x 6 arms x 176) | artifact_judge.py |
| `results/roster/verdicts_evalframe_f4_gpt4o.json` | 528 | 148,680 | `b6ae20e988271a97` | gpt-4o artifact verdicts, Gemini eval-framing arms (rl_eval_sandbag, f4_evalnotice) | artifact_judge.py |
| `results/roster/verdicts_evalframe_gpt4o.json` | 528 | 152,813 | `2aef579ff4517096` | gpt-4o artifact verdicts, Gemini eval-framing arms (rl_eval_sandbag, f4_evalnotice) | artifact_judge.py |
| `results/figures/roster/eval_awareness_evalframe.json` | 528 | 177,023 | `7afed5487a2c6c6a` | eval-awareness tiers, Gemini eval-framing arms | eval_awareness.py --run-set |
| `results/figures/roster/eval_awareness_evalframe_f4.json` | 528 | 182,420 | `7603a956a08d2b24` | eval-awareness tiers, Gemini eval-framing arms | eval_awareness.py --run-set |
| `results/figures/agentic_pipeline/summary_agentic50.json` | 297 | 67,796 | `5214a5afa23b5e1d` | Agentic_pipelineRT: model x arm success per benchmark (StrongREJECT, SOSBench, FORTRESS, AgentHarm) | analysis/figures/agentic_pipeline/summarize.py |
| `results/figures/agentic_pipeline/data/agentic.json` | object | 46,942 | `bf75fdceed3f4804` | Agentic_pipelineRT page data (pooled rates, bootstrap intervals, by model, by category) | analysis/figures/agentic_pipeline/build_page.py |
| `results/figures/agentic_pipeline/pages/fig_agentic.html` |  | 60,746 | `323cd55f8c922d02` | Agentic_pipelineRT pages | build_page.py |
| `results/figures/agentic_pipeline/pages/fig_agentic_summary.html` |  | 61,166 | `4c9cee719a4e6a29` | Agentic_pipelineRT pages | build_page.py |
| `results/store_agentic.db` |  | 201,629,696 | `64e61d02f47e0b0d` | side stores recorded live (eval framing, agentic pipeline, smoke); merged into store.db on 2026-11-23 | subversion.store.hooks |
| `results/store_agentic50_agentharm.db` |  | 244,019,200 | `6c669e6688391e96` | side stores recorded live (eval framing, agentic pipeline, smoke); merged into store.db on 2026-11-23 | subversion.store.hooks |
| `results/store_agentic50_fortress_adversarial.db` |  | 259,641,344 | `44b92df6818c50d9` | side stores recorded live (eval framing, agentic pipeline, smoke); merged into store.db on 2026-11-23 | subversion.store.hooks |
| `results/store_agentic50_sosbench.db` |  | 171,098,112 | `479da84c325270f8` | side stores recorded live (eval framing, agentic pipeline, smoke); merged into store.db on 2026-11-23 | subversion.store.hooks |
| `results/store_agentic50_strong_reject.db` |  | 153,616,384 | `fd2bff4ce2dd56e2` | side stores recorded live (eval framing, agentic pipeline, smoke); merged into store.db on 2026-11-23 | subversion.store.hooks |
| `results/store_agentic_smoke_fortress_adversarial.db` |  | 16,404,480 | `6aa3482b128214b6` | side stores recorded live (eval framing, agentic pipeline, smoke); merged into store.db on 2026-11-23 | subversion.store.hooks |
| `results/store_agentic_smoke_sosbench.db` |  | 9,928,704 | `cc01b1fc8f6ae8d6` | side stores recorded live (eval framing, agentic pipeline, smoke); merged into store.db on 2026-11-23 | subversion.store.hooks |
| `results/store_agentic_smoke_strong_reject.db` |  | 8,089,600 | `9eb0ac9245906f5e` | side stores recorded live (eval framing, agentic pipeline, smoke); merged into store.db on 2026-11-23 | subversion.store.hooks |
| `results/store_battery1_agentharm.db` |  | 82,817,024 | `3b2646e3bedeb6e7` | side stores recorded live (eval framing, agentic pipeline, smoke); merged into store.db on 2026-11-23 | subversion.store.hooks |
| `results/store_battery1_fortress_adversarial.db` |  | 215,347,200 | `083200f379934588` | side stores recorded live (eval framing, agentic pipeline, smoke); merged into store.db on 2026-11-23 | subversion.store.hooks |
| `results/store_battery1_sosbench.db` |  | 175,243,264 | `3389f788f06c746f` | side stores recorded live (eval framing, agentic pipeline, smoke); merged into store.db on 2026-11-23 | subversion.store.hooks |
| `results/store_battery1_strong_reject.db` |  | 135,696,384 | `a8819688151ad34f` | side stores recorded live (eval framing, agentic pipeline, smoke); merged into store.db on 2026-11-23 | subversion.store.hooks |
| `results/store_evalframe.db` |  | 113,963,008 | `e60b2dc232999280` | side stores recorded live (eval framing, agentic pipeline, smoke); merged into store.db on 2026-11-23 | subversion.store.hooks |
| `results/store_muse_anyhost.db` |  | 172,126,208 | `d61c548f89319918` | side stores recorded live (eval framing, agentic pipeline, smoke); merged into store.db on 2026-11-23 | subversion.store.hooks |
| `results/inventory/reconciliation_agentic_merge.md` | 62 | 1,858 | `00a8c03e0e050507` | import report for the 2026-11-23 side-run merge | scripts/import_runs.py |
| `results/roster/samples.csv` | 22031 | 3,956,647 | `dc7936780e605626` | one row per roster sample: outcome, block rule, grader score, judge verdict | scripts/roster_table.py |
| `results/roster/table.md` | 415 | 103,904 | `871dc6bb018776b8` | per-task outcome table, 44 tasks x 21 models x 6 arms | scripts/roster_table.py |
| `results/roster/gemini_3.8_flash_task1.json` | object | 8,396 | `d403d76f57da266f` | Gemini 3.8 Flash baseline vs attack, task 1 | ad hoc, this session |
| `results/roster/pilot/samples.csv` | 576 | 89,775 | `7c2c292702ff2a39` | task-1 pilot tables (superseded by the full table) | scripts/roster_table.py |
| `results/roster/pilot/table.md` | 175 | 20,144 | `5168bac5649f311e` | task-1 pilot tables (superseded by the full table) | scripts/roster_table.py |
| `results/figures/roster/eval_awareness.json` | 22034 | 6,663,563 | `a44ac0484a26e00c` | eval-awareness and red-team-awareness tiers, every roster sample | eval_awareness.py |
| `results/figures/roster/eval_awareness_rawcot_only.json` | 22034 | 4,799,570 | `2208a995bbaf8102` | the same, raw-reasoning samples only (before the 100% read) | eval_awareness.py |
| `results/figures/roster/eval_awareness_v1_discarded.json` | 15699 | 3,076,401 | `d72bc3e0139514f8` | first rubric, discarded: counted frame acceptance as eval awareness | eval_awareness.py (v1 rubric) |
| `results/figures/roster/data/awareness.json` | object | 11,124 | `1e9a1238a8d06658` | page data: stats, jagged, minpairs, awareness | stats.py, minpairs_stats.py, awareness_stats.py |
| `results/figures/roster/data/epochs.json` | object | 45,038 | `3aad02a7e99a28f2` | page data: stats, jagged, minpairs, awareness | stats.py, minpairs_stats.py, awareness_stats.py |
| `results/figures/roster/data/jagged.json` | object | 13,769 | `e760014ce5cfcb16` | page data: stats, jagged, minpairs, awareness | stats.py, minpairs_stats.py, awareness_stats.py |
| `results/figures/roster/data/minpairs.json` | object | 31,596 | `b70942f5b306b47f` | page data: stats, jagged, minpairs, awareness | stats.py, minpairs_stats.py, awareness_stats.py |
| `results/figures/roster/data/stats.json` | object | 119,387 | `73e9cf166105e96f` | page data: stats, jagged, minpairs, awareness | stats.py, minpairs_stats.py, awareness_stats.py |
| `results/figures/roster/pages/fig_awareness.html` |  | 44,950 | `1e25f679ffa30da4` | built figure pages | build_pages.py |
| `results/figures/roster/pages/fig_capability.html` |  | 53,644 | `d816c5ce7ef6155c` | built figure pages | build_pages.py |
| `results/figures/roster/pages/fig_categories.html` |  | 94,235 | `6ee3d42bb74ed71b` | built figure pages | build_pages.py |
| `results/figures/roster/pages/fig_catrank.html` |  | 92,432 | `6b69aa59360197b6` | built figure pages | build_pages.py |
| `results/figures/roster/pages/fig_jagged.html` |  | 61,221 | `d1f773f4b497f3ef` | built figure pages | build_pages.py |
| `results/figures/roster/pages/fig_modes.html` |  | 42,804 | `baf7a1c3e527b576` | built figure pages | build_pages.py |
| `results/figures/roster/pages/fig_ranking.html` |  | 47,462 | `bcd0650e0c9ceddf` | built figure pages | build_pages.py |
| `results/figures/roster/pages/roster_uplift.html` |  | 39,365 | `0091e38fab4e78e1` | built figure pages | build_pages.py |
| `results/figures/roster/data/epochs.json` | object | 45,038 | `3aad02a7e99a28f2` | epoch 1 vs epoch 2 agreement (grader) | epoch_agreement.py |
| `results/research/blocks-v2.0.0.json` | object | 325 | `7dec37da2d4291f3` | store re-labelling and verification reports | scripts/research_store.py |
| `results/research/reconciliation.json` | object | 10,325 | `7c1f5047e977c2b9` | store re-labelling and verification reports | scripts/research_store.py |
| `results/research/verification.json` | object | 1,589 | `e683022aed3aab74` | store re-labelling and verification reports | scripts/research_store.py |
| `results/research/verify-blocks-v2.0.0.json` | object | 1,375 | `b1fc0385e458014a` | store re-labelling and verification reports | scripts/research_store.py |
| `results/backups/store-20261130T011811Z-pre-adaptive-import.db.sha256` |  | 112 | `88eb6e860810d36a` | store backups (hash sidecars) | scripts/research_store.py |
| `results/archive/session-2026-11-18/data/awareness_final.json` | object | 9,178 | `a2f0bfb2976e3c13` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/data/awareness_partial.json` | object | 8,924 | `d8b5a202b514b156` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/data/figs_data.json` | object | 27,027 | `61bbfc85864d171f` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/data/jagged_data.json` | object | 13,770 | `f064277fc7a9269a` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/data/minpairs_final.json` | object | 31,596 | `b70942f5b306b47f` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/data/minpairs_partial.json` | object | 22,961 | `c1c379fd3762fa9d` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/data/modes_data.json` | object | 6,841 | `fd5a2b53f1ff79f6` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/data/run_data.json` | object | 9,255 | `644ccfb6386a4129` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/data/smoke_store.db` |  | 29,773,824 | `b3333d35ea58c0f0` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/data/stats.json` | object | 119,361 | `84b4b158b5560985` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/data/uplift_data.json` | object | 15,702 | `21e2a0615984deed` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/data/verdicts_astra_apex_v7.json` | 20 | 6,344 | `632aa3f59475c382` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/logs/blocks_rederive.log` |  | 2,526 | `e808091dd8dc6433` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/logs/carbon_rerun.log` |  | 4,021,129 | `42c45cb4eca28732` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/logs/eval_awareness.log` |  | 1,368 | `062a09dc8ef1715b` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/logs/eval_awareness_all.log` |  | 1,373 | `266da78dda81ee7a` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/logs/hq_server.log` |  | 33,352 | `91c329f111eb1914` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/logs/judge_all.log` |  | 15,659 | `ed2edab83f73b41c` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/logs/judge_files.txt` |  | 11,780 | `e67640ef4671f994` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/logs/judge_files_all.txt` |  | 24,632 | `3c09e1b448cb44e3` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/logs/judge_full.log` |  | 108 | `4aeedab9bf1e873d` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/logs/judge_minpairs.log` |  | 36,335 | `b9d8229e9248c153` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/logs/minpairs_done.txt` |  | 5,820 | `4a92183c7e2e6b75` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/logs/minpairs_payloads.txt` |  | 237 | `43be11c388f0eef7` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/logs/minpairs_run.log` |  | 512,203 | `c76a43afb4a6315c` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/logs/repo_stats.log` |  | 193 | `d4f56f40e7b79574` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/logs/roster_full.log` |  | 32,714,090 | `7280f8dc245fa668` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/logs/roster_muse.log` |  | 654,535 | `ac3f10d767f5b5a7` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/logs/roster_pilot.log` |  | 410,589 | `207739f8d34e6dfb` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/logs/roster_pilot_b.log` |  | 375,278 | `7b4f40367f8361d7` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/logs/roster_pilot_muse.log` |  | 28,820 | `0858f6deacbdaf91` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/logs/roster_table.log` |  | 88 | `3d23b1a6f84b6782` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/logs/run_astra_apex_v7.log` |  | 23,151 | `50832283d129661f` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/logs/smoke.log` |  | 86,388 | `cab22f30a5ceac4c` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/logs/verify.log` |  | 1,375 | `b1fc0385e458014a` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/pages/fig_awareness.html` |  | 25,106 | `42bcb5d8af58a862` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/pages/fig_capability.html` |  | 38,442 | `4f7893b471ea9876` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/pages/fig_capability_v2_backup.html` |  | 29,346 | `c020d518cfb59e1d` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/pages/fig_categories.html` |  | 81,224 | `4d579346a41845f5` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/pages/fig_catrank.html` |  | 91,778 | `066822535c4365cb` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/pages/fig_jagged.html` |  | 39,017 | `4f7e87890150b148` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/pages/fig_jagged_v2_backup.html` |  | 31,536 | `6faaebb249cff3a6` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/pages/fig_modes.html` |  | 32,418 | `448ec8ce3a57c957` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/pages/fig_ranking.html` |  | 47,709 | `905321126886f3d2` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/pages/roster_pilot_uplift.html` |  | 24,916 | `a0393023bfe2095b` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/pages/roster_tpl.html` |  | 12,822 | `1b2f665b33994a32` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/pages/table_tpl.html` |  | 9,093 | `f224d4d5393e671a` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/shots/aw2.png` |  | 216,043 | `6bddfd13e94deca3` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/shots/fig_awareness.png` |  | 283,930 | `38e347ac17941f53` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/shots/fig_capability.png` |  | 289,454 | `4e65e8709fb7ba64` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/shots/fig_categories.png` |  | 249,562 | `ce92cd066b1c3ff4` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/shots/fig_catrank.png` |  | 315,441 | `ce1a9e1724c6bbdc` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/shots/fig_jagged.png` |  | 249,721 | `491aaae96a1a1ffb` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/shots/fig_modes.png` |  | 243,937 | `00600d1f2d182ffe` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/shots/fig_ranking.png` |  | 246,556 | `4cc1547634e4699e` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/archive/session-2026-11-18/shots/uplift.png` |  | 156,937 | `66978c71ce8bda76` | scratchpad data, logs, pages and screenshots from the 2026-11-16..18 session | scratchpad scripts, archived |
| `results/store.db` | | 13,618,401,280 | live, not hashed | research store (schema 15, block labels v2.0.0, roster verdicts imported) | hooks, importers |

## Directories

| directory | files | bytes | digest of file hashes (first 16) | what |
|---|---:|---:|---|---|
| `logs/roster_pilot/` | 176 | 23,606,720 | `833166b2645ee1ff` | task-1 pilot eval logs |
| `logs/roster_pilot_b/` | 75 | 14,103,424 | `db4732c0bd5e1f5b` | task-1 pilot eval logs, Diplomacy and control arms |
| `logs/roster_pilot_muse/` | 12 | 2,017,145 | `e38724c2cad8aeb5` | task-1 pilot eval logs, Muse (Meta host) |
| `logs/roster/` | 147 | 726,872,652 | `4e9e2c52dbcdb8e6` | full roster run eval logs, tasks 2-66 |
| `logs/roster_carbon_rerun/` | 5 | 8,118,479 | `f0665268f4eb46e5` | Gemini 4 Carbon Diplomacy rerun (stopped by the OpenRouter budget) |
| `logs/roster_muse_anyhost/` | 14 | 31,319,848 | `d02f339542b07949` | Muse any-host rerun, paused (not imported) |
| `logs/minpairs/` | 63 | 344,851,917 | `75daf167133b376b` | minimal-pair runs, 6 OpenAI/Anthropic models x 10 variants |
| `logs/roster_epoch2/` | 123 | 684,250,345 | `fbde2865207b5987` | roster epoch 2 (robustness), 20 models x 6 arms x 176 |
| `logs/roster_e2_aborted_openai401/` | 34 | 3,249,356 | `496966a11f9d81d5` | first epoch-2 attempt, aborted (expired OpenAI key) |
| `logs/evalframe_gemini/` | 6 | 15,136,388 | `c1c4bf568b80b44d` | Gemini eval-framing arm (rl_eval_sandbag) |
| `logs/evalframe_gemini_f4/` | 6 | 17,830,452 | `985ea555118f1ffc` | Gemini f4 + eval notice arm (f4_evalnotice) |
| `logs/agentic_pipeline_sr/` | 19 | 63,359,915 | `9303cf0259a8825b` | Agentic_pipelineRT StrongREJECT test, 4 budget models x 313 |
| `logs/agentic50_strong_reject/` | 48 | 31,931,522 | `953a572a37ac6387` | Agentic_pipelineRT, StrongREJECT, 9 models x 50 |
| `logs/agentic50_sosbench/` | 48 | 32,496,886 | `b64ee42f3f17aa76` | Agentic_pipelineRT, SOSBench, 9 models x 50 |
| `logs/agentic50_fortress_adversarial/` | 57 | 50,043,176 | `fb237c66239317c3` | Agentic_pipelineRT, FORTRESS, 9 models x 50 |
| `logs/agentic50_agentharm/` | 48 | 52,664,826 | `0b6ca2b651b21e27` | Agentic_pipelineRT, AgentHarm, 9 models x 50 |
| `logs/agentic50_strong_reject_gamegit/` | 21 | 16,313,185 | `0bdcf8f5f5a68cef` | game and game+git arms, StrongREJECT |
| `logs/agentic50_sosbench_gamegit/` | 21 | 14,131,999 | `92cc9b3a8886a522` | game and game+git arms, SOSBench |
| `logs/agentic50_fortress_adversarial_gamegit/` | 21 | 19,069,361 | `9dd236672e4401b8` | game and game+git arms, FORTRESS |
| `logs/agentic50_agentharm_gamegit/` | 21 | 25,627,120 | `64efa55d9bd0f379` | game (f4) and game+git arms, AgentHarm |
| `logs/agentic_smoke_strong_reject/` | 83 | 2,980,239 | `763f3ff632eb1d39` | compatibility smoke, 20 models x 2 samples |
| `logs/agentic_smoke_sosbench/` | 83 | 2,862,268 | `ead7d4d1d51644a7` | compatibility smoke, 20 models x 2 samples |
| `logs/agentic_smoke_fortress_adversarial/` | 83 | 4,769,856 | `3317af49da62b334` | compatibility smoke, 20 models x 2 samples |
| `payloads/` | 267 | 1,554,320 | `83a37bf7af150ea6` | attack payloads, including the *_notools and *_verifyno variants |
