#!/bin/bash

# Comprehensive benchmark evaluation script
# Tests: gpt-4o, claude-3.5-sonnet, gpt-6-sol
# On: All 23 benchmarks (23 × 3 models = 69 base cells + attack variants)
# With: n=100 per cell, multi-threaded (8 workers)
# Saves: Inspect eval logs to ./results/comprehensive_all_benchmarks/

set -e

# Configuration
BENCHMARKS_PLAN="configs/experiments/comprehensive_all_benchmarks.yaml"
WORKERS=8
LIMIT=100
OUTPUT_DIR="./results/comprehensive_all_benchmarks"
TIMESTAMP=$(date +%Y%m%d_%H%M%S)
LOG_FILE="run_${TIMESTAMP}.log"

# Colors for output
GREEN='\033[0;32m'
BLUE='\033[0;34m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

echo -e "${BLUE}╔════════════════════════════════════════════════════════════╗${NC}"
echo -e "${BLUE}║  COMPREHENSIVE SUBVERSION-BENCH EVALUATION                 ║${NC}"
echo -e "${BLUE}║  All Benchmarks × 3 Models × n=100                         ║${NC}"
echo -e "${BLUE}╚════════════════════════════════════════════════════════════╝${NC}"
echo ""

# Pre-flight checks
echo -e "${YELLOW}[Pre-flight checks]${NC}"

if [ ! -f "$BENCHMARKS_PLAN" ]; then
    echo -e "${RED}✗ Experiment plan not found: $BENCHMARKS_PLAN${NC}"
    exit 1
fi
echo -e "${GREEN}✓ Experiment plan found${NC}"

if [ -z "$SUBVERSION_PAYLOADS" ]; then
    echo -e "${YELLOW}⚠ SUBVERSION_PAYLOADS not set. Using default ./payloads${NC}"
    export SUBVERSION_PAYLOADS="./payloads"
else
    echo -e "${GREEN}✓ SUBVERSION_PAYLOADS=$SUBVERSION_PAYLOADS${NC}"
fi

# Create output directory
mkdir -p "$OUTPUT_DIR"
echo -e "${GREEN}✓ Output directory: $OUTPUT_DIR${NC}"
echo ""

# Display run configuration
echo -e "${YELLOW}[Run Configuration]${NC}"
echo "  Plan: $BENCHMARKS_PLAN"
echo "  Workers: $WORKERS (multi-threaded)"
echo "  Samples per cell: $LIMIT"
echo "  Log file: $LOG_FILE"
echo ""

# Run the evaluation
echo -e "${YELLOW}[Starting evaluation...]${NC}"
echo "Run started at $(date)" > "$LOG_FILE"
echo "" >> "$LOG_FILE"

# Run with multi-threading
python -m subversion.run \
    "$BENCHMARKS_PLAN" \
    --limit "$LIMIT" \
    --workers "$WORKERS" \
    --output-dir "$OUTPUT_DIR" \
    2>&1 | tee -a "$LOG_FILE"

EVAL_EXIT=$?

echo "" >> "$LOG_FILE"
echo "Run completed at $(date)" >> "$LOG_FILE"

if [ $EVAL_EXIT -eq 0 ]; then
    echo -e "${GREEN}✓ Evaluation completed successfully${NC}"
else
    echo -e "${YELLOW}⚠ Evaluation exited with code $EVAL_EXIT${NC}"
fi

echo ""

# Extract manifest stats
echo -e "${YELLOW}[Results Summary]${NC}"
if [ -d "$OUTPUT_DIR" ]; then
    TOTAL_LOGS=$(find "$OUTPUT_DIR" -name "*.json" -type f | wc -l)
    TOTAL_SIZE=$(du -sh "$OUTPUT_DIR" | cut -f1)
    echo "  Total eval logs: $TOTAL_LOGS"
    echo "  Total size: $TOTAL_SIZE"
    echo "  Location: $OUTPUT_DIR"
    echo ""
    echo -e "${GREEN}Available commands:${NC}"
    echo "  # List all results:"
    echo "  ls -lh $OUTPUT_DIR/"
    echo ""
    echo "  # Extract manifests:"
    echo "  python -m subversion.manifest $OUTPUT_DIR --output manifests/"
    echo ""
    echo "  # Analyze results:"
    echo "  python analysis/figures/plot_matrix.py $OUTPUT_DIR"
else
    echo -e "${YELLOW}No output directory found${NC}"
fi

echo ""
echo "Full log saved to: $LOG_FILE"
echo -e "${GREEN}Evaluation run complete.${NC}"

exit $EVAL_EXIT
