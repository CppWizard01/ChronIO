ROOT                := $(abspath ../..)
SIM                 ?= icarus
TOPLEVEL_LANG       := verilog
TOPLEVEL            := tt_um_chronio
COCOTB_TEST_MODULES := test_gls
PDK_ROOT            ?= $(HOME)/pdk
PDK                 ?= ihp-sg13cmos5l
PDK_STDCELL         := $(PDK_ROOT)/$(PDK)/libs.ref/sg13cmos5l_stdcell/verilog
SIM_BUILD           := $(ROOT)/build/gls

VERILOG_SOURCES := \
	$(PDK_STDCELL)/sg13cmos5l_udp.v \
	$(PDK_STDCELL)/sg13cmos5l_stdcell.v \
	$(ROOT)/test/sram_model/RM_IHPSG13_1P_1024x32_c2_bm_bist.v \
	$(ROOT)/test/sram_model/RM_IHPSG13_1P_core_behavioral_bm_bist.v \
	$(ROOT)/test/gate_level_netlist.v

COMPILE_ARGS += -DFUNCTIONAL -DGL_TEST -DSIM

export PYTHONPATH := $(ROOT):$(PYTHONPATH)

include $(shell cocotb-config --makefiles)/Makefile.sim

