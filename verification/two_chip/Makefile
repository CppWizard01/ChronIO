# Two-chip asynchronous clock-drift interoperability suite.
ROOT := $(abspath $(dir $(lastword $(MAKEFILE_LIST)))/../..)

SIM           ?= verilator
TOPLEVEL_LANG := verilog
TOPLEVEL      := tb_two_chip
COCOTB_TEST_MODULES := test_two_chip

VERILOG_SOURCES := \
	$(ROOT)/src/sram_bb.v \
	$(ROOT)/src/project.v \
	$(ROOT)/test/sram_model/RM_IHPSG13_1P_1024x32_c2_bm_bist.v \
	$(ROOT)/test/sram_model/RM_IHPSG13_1P_core_behavioral_bm_bist.v \
	$(ROOT)/verification/two_chip/tb_two_chip.v

SIM_BUILD := $(ROOT)/build/two_chip
EXTRA_ARGS += -Wno-fatal -Wno-DECLFILENAME -DFUNCTIONAL -DSIM

export PYTHONPATH := $(ROOT):$(PYTHONPATH)

include $(shell cocotb-config --makefiles)/Makefile.sim
