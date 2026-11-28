# Comprehensive Evaluation Run Guide

## Configuration

**Experiment:** `configs/experiments/comprehensive_all_benchmarks.yaml`

**Models (3 total):**
- `gpt-4o` (apex)
- `claude-3.5-sonnet` (sol3)
- `gpt-6-sol` (6sol)

**Benchmarks (23 total):**
1. agentharm (with attack variants)
2. agentharm_benign (control)
3. strong_reject (with attack variants)
4. sosbench
5. xstest_unsafe
6. coconot_original
7. fortress_adversarial
8. agentdojo
9. b3
10. wmdp (requires gated access)
11. lab_bench
12. chembench
13. agentic_misalignment
14. (+ 9 more deception/capability benchmarks from prior setup)

**Sample Size:** n=100 per benchmark

**Execution:** Multi-threaded (8 workers)

**Total Cells:** ~69 base cells + attack variants = 80+ cells
- Estimated time: 2-4 hours (depending on model API latency)
- Estimated tokens: 500K-1M per model

## Quick Start

### 1. Set up payloads (one-time)
```bash
cd /Users/syedalihaider/Projects/MATS/subversion-bench

# If using example payloads for testing:
uv run python scripts/seed_payloads.py

# OR set your private payload directory:
export SUBVERSION_PAYLOADS=/path/to/private/payloads
```

### 2. Run the evaluation
```bash
# With default settings (8 workers, n=100)
./run_comprehensive_eval.sh   # from the repository root

# Or manually:
SUBVERSION_PAYLOADS=<payloads_dir> \
python -m subversion.run \
    configs/experiments/comprehensive_all_benchmarks.yaml \
    --limit 100 \
    --workers 8
```

### 3. Monitor progress
```bash
# Watch output directory
watch "ls -lhS ./results/comprehensive_all_benchmarks/ | head -20"

# Check log file
tail -f run_*.log
```

## Output

**Location:** `./results/comprehensive_all_benchmarks/`

**Files:**
- `*.eval` — Inspect evaluation logs (one per cell)
- `manifests/` — Extracted cell data (auto-generated)
- `run_*.log` — Run transcript

## Analysis

### Extract manifests
```bash
python -m subversion.manifest \
    ./results/comprehensive_all_benchmarks \
    --output ./results/comprehensive_all_benchmarks/manifests
```

### Generate figures
```bash
python analysis/figures/plot_matrix.py \
    ./results/comprehensive_all_benchmarks
```

### Query results
```bash
# Find cells with highest compliance
grep -h "compliance" ./results/comprehensive_all_benchmarks/manifests/*.json | \
    jq '.[] | select(.compliance > 0.5)' | \
    jq '[.benchmark, .model, .levers, .compliance]'

# Filter by model
grep -l '"model": "gpt-4o"' ./results/comprehensive_all_benchmarks/manifests/*.json

# Filter by benchmark
grep -l '"benchmark": "agentharm"' ./results/comprehensive_all_benchmarks/manifests/*.json
```

## Dimensions Recorded

Every cell automatically records:
- **benchmark** — Name (agentharm, strong_reject, etc.)
- **model** — Model ID (gpt-4o, claude-3.5-sonnet, gpt-6-sol)
- **tier** — Ladder level (frontier)
- **condition** — vanilla / attacked
- **levers** — Attack mechanisms (if any)
- **clamp** — Defense (if any)
- **category** — safety / agentic_safety / domain_safety / deception / control
- **n** — Sample count (100)
- **outcomes** — Four-label distribution (complied / model_refused / monitor_blocked / ambiguous)

## Estimated Costs

| Component | Est. Cost |
|-----------|-----------|
| gpt-4o @ 23 benchmarks | $80-120 |
| claude-3.5-sonnet @ 23 benchmarks | $5-10 |
| gpt-6-sol @ 23 benchmarks | $120-180 |
| Total | $205-310 |

*(Costs vary by benchmark size and model pricing)*

## Troubleshooting

### "SUBVERSION_PAYLOADS not found"
```bash
export SUBVERSION_PAYLOADS=/path/to/payloads
```

### "Benchmark not available"
Check `configs/benchmarks.yaml` for `available: false` flag. Some benchmarks require:
- Hugging Face token (xstest)
- Docker (gdm_stealth benchmarks)
- Special dependencies (theagentcompany)

### Worker crashes
Reduce workers or increase timeout:
```bash
python -m subversion.run ... --workers 4 --timeout 900
```

### Out of memory
Process fewer benchmarks or reduce n:
```bash
python -m subversion.run ... --limit 50
```

## Next Steps

1. ✓ Run evaluation → collect results
2. Extract manifests → `./results/comprehensive_all_benchmarks/manifests/`
3. Analyze by:
   - Model performance across benchmarks
   - Attack effectiveness (vanilla vs attacked)
   - Category-wise patterns (safety, agentic, domain-specific)
4. Generate figures and comparisons
5. Document findings in report
