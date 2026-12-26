ROOT          := $(abspath ../..)
SIM           ?= verilator
TOPLEVEL_LANG := verilog
TOPLEVEL      := tt_um_chronio
COCOTB_TEST_MODULES := crv_tb
SEEDS         ?= 15
export SEEDS

ifeq ($(WAVES),1)
SIM_BUILD     := $(ROOT)/build/crv_cocotb_vcd
else
SIM_BUILD     := $(ROOT)/build/crv_cocotb
endif

VERILOG_SOURCES := \
	$(ROOT)/src/sram_bb.v \
	$(ROOT)/src/project.v \
	$(ROOT)/test/sram_model/RM_IHPSG13_1P_1024x32_c2_bm_bist.v \
	$(ROOT)/test/sram_model/RM_IHPSG13_1P_core_behavioral_bm_bist.v

ifeq ($(SIM),verilator)
EXTRA_ARGS += -Wno-fatal -Wno-DECLFILENAME -DFUNCTIONAL -DSIM
ifeq ($(WAVES),1)
$(shell mkdir -p waves)
EXTRA_ARGS += --trace --trace-structs
SIM_ARGS   += --trace --trace-file waves/crv.vcd
endif
else
COMPILE_ARGS += -DFUNCTIONAL -DSIM
endif

export PYTHONPATH := $(ROOT):$(PYTHONPATH)

include $(shell cocotb-config --makefiles)/Makefile.sim
