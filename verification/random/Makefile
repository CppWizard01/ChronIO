COCOTB_TEST_MODULES := crv_tb
include ../common/sim.mk
SEEDS ?= 15
export SEEDS

ifeq ($(WAVES),1)
$(shell mkdir -p waves)
SIM_ARGS += --trace --trace-file waves/crv.vcd
endif
include $(shell cocotb-config --makefiles)/Makefile.sim

