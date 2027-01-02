#!/usr/bin/env bash
set -euo pipefail

TIER="${1:-t1}"
ROOT="$(cd "$PRJDIR/../.." && pwd)"

# 1. Inject all batch mutations behind an 8-bit `mutsel` control port.
bash "$SCRIPTS/create_mutated.sh" -c -w 8 -i input.txt -o mutated.v -d ../../database/design.il

# 2. Put ChronIO venv (cocotb) and system Verilator ahead of OSS CAD Suite.
unset PYTHONHOME PYTHONEXECUTABLE
export PATH="${CHRONIO_VENV:-$HOME/.venvs/chronio}/bin:/usr/local/bin:$PATH"

# 3. Compile once on Linux native /tmp and run all mutants in this batch in one Verilator process.
SIM_BUILD_DIR="/tmp/chronio_mcy_${TASK}"
trap 'rm -rf "$SIM_BUILD_DIR"' EXIT

cat > sim.mk << EOF
TOPLEVEL_LANG := verilog
TOPLEVEL      := tt_um_chronio
SIM           := verilator
COCOTB_TEST_MODULES := mut_tb
SIM_BUILD     := $SIM_BUILD_DIR
VERILOG_SOURCES := \\
	$TASKDIR/mutated.v \\
	$ROOT/test/sram_model/RM_IHPSG13_1P_1024x32_c2_bm_bist.v \\
	$ROOT/test/sram_model/RM_IHPSG13_1P_core_behavioral_bm_bist.v
EXTRA_ARGS    := -Wno-fatal -Wno-DECLFILENAME -Wno-UNOPTFLAT -Wno-WIDTHEXPAND -Wno-WIDTHTRUNC -Wno-CASEOVERLAP --output-split 15000 -DFUNCTIONAL -DSIM
include \$(shell cocotb-config --makefiles)/Makefile.sim
EOF

export PYTHONPATH="$ROOT:$PRJDIR:$ROOT/verification/protocols:$ROOT/verification/random:${PYTHONPATH:-}"
export MUT_TIER="$TIER"
export MUT_INPUT="$TASKDIR/input.txt"
export MUT_OUTPUT="$TASKDIR/output.txt"
export COCOTB_RESULTS_FILE="$TASKDIR/results.xml"

rm -f "$MUT_OUTPUT"
make -j4 -f sim.mk

# 4. Verify every mutation produced a result line.
in_lines="$(wc -l < "$MUT_INPUT")"
if [[ ! -f "$MUT_OUTPUT" ]]; then
  echo "ERROR: $MUT_OUTPUT was not produced" >&2
  exit 1
fi
out_lines="$(wc -l < "$MUT_OUTPUT")"
if [[ "$in_lines" -ne "$out_lines" ]]; then
  echo "ERROR: line count mismatch (input=$in_lines, output=$out_lines)" >&2
  exit 1
fi
