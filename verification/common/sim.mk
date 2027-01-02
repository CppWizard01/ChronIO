# verification/common/sim.mk -- shared cocotb + Verilator settings for every RTL suite.
#
# Include this from a suite Makefile AFTER setting COCOTB_TEST_MODULES, then
# add suite-specific bits and finally:  include $(shell cocotb-config --makefiles)/Makefile.sim
#
# Knobs:  SIM=verilator|icarus   WAVES=1 (dump VCD)   COV=1 (Verilator coverage)
#
# All RTL suites share ONE compiled model per variant (rtl / rtl_trace / rtl_cov),
# so the design is built once instead of once per suite.

ROOT := $(abspath $(dir $(lastword $(MAKEFILE_LIST)))/../..)

SIM           ?= verilator
TOPLEVEL_LANG := verilog
TOPLEVEL      := tt_um_chronio

VERILOG_SOURCES := \
	$(ROOT)/src/sram_bb.v \
	$(ROOT)/src/project.v \
	$(ROOT)/test/sram_model/RM_IHPSG13_1P_1024x32_c2_bm_bist.v \
	$(ROOT)/test/sram_model/RM_IHPSG13_1P_core_behavioral_bm_bist.v

ifeq ($(WAVES),1)
SIM_BUILD := $(ROOT)/build/rtl_trace
else ifeq ($(COV),1)
SIM_BUILD := $(ROOT)/build/rtl_cov
else
SIM_BUILD := $(ROOT)/build/rtl
endif

ifeq ($(SIM),verilator)
EXTRA_ARGS += -Wno-fatal -Wno-DECLFILENAME -DFUNCTIONAL -DSIM
ifeq ($(WAVES),1)
EXTRA_ARGS += --trace --trace-structs
endif
ifeq ($(COV),1)
EXTRA_ARGS += --coverage-line --coverage-toggle $(ROOT)/verification/coverage/coverage.vlt
endif
else
COMPILE_ARGS += -DFUNCTIONAL -DSIM
endif

export PYTHONPATH := $(ROOT):$(PYTHONPATH)
