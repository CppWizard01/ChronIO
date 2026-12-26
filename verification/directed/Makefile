ROOT          := $(abspath ../..)
SIM           ?= verilator
TOPLEVEL_LANG := verilog
TOPLEVEL      := tt_um_chronio
WAVE_FILE     ?= waves/chronio_directed.vcd
ifeq ($(ALL),1)
COCOTB_TEST_MODULES := known_prot_dir_tb,extra_prot_dir_tb
else ifeq ($(EXTRA),1)
COCOTB_TEST_MODULES := extra_prot_dir_tb
else
COCOTB_TEST_MODULES := known_prot_dir_tb
endif
ifeq ($(WAVES),1)
SIM_BUILD     := $(ROOT)/build/directed_cocotb_vcd
else
SIM_BUILD     := $(ROOT)/build/directed_cocotb
endif

VERILOG_SOURCES := \
	$(ROOT)/src/sram_bb.v \
	$(ROOT)/src/project.v \
	$(ROOT)/test/sram_model/RM_IHPSG13_1P_1024x32_c2_bm_bist.v \
	$(ROOT)/test/sram_model/RM_IHPSG13_1P_core_behavioral_bm_bist.v

ifeq ($(SIM),verilator)
EXTRA_ARGS += -Wno-fatal -Wno-DECLFILENAME -DFUNCTIONAL -DSIM
ifeq ($(WAVES),1)
$(shell mkdir -p $(dir $(WAVE_FILE)))
EXTRA_ARGS += --trace --trace-structs
SIM_ARGS   += --trace --trace-file $(WAVE_FILE)
endif
else
COMPILE_ARGS += -DFUNCTIONAL -DSIM
endif

export PYTHONPATH := $(ROOT):$(PYTHONPATH)

include $(shell cocotb-config --makefiles)/Makefile.sim

.PHONY: waves
waves:
	$(MAKE) WAVES=1 WAVE_FILE=waves/uart_115200.vcd       COCOTB_TEST_FILTER=test_uart_115200
	$(MAKE) WAVES=1 WAVE_FILE=waves/spi_mode0.vcd         COCOTB_TEST_FILTER=test_spi_ctrl_and_target/mode=0
	$(MAKE) WAVES=1 WAVE_FILE=waves/i2c_400khz.vcd        COCOTB_TEST_FILTER=test_i2c_400khz_ctrl_and_target
	$(MAKE) WAVES=1 WAVE_FILE=waves/ethernet_10mbps.vcd   COCOTB_TEST_FILTER=test_ethernet_10base_t_10mbps
	$(MAKE) EXTRA=1 WAVES=1 WAVE_FILE=waves/usb_fs_12mbps.vcd    COCOTB_TEST_FILTER=test_usb_fs_12mbps
	$(MAKE) EXTRA=1 WAVES=1 WAVE_FILE=waves/ws2818_800khz.vcd    COCOTB_TEST_FILTER=test_ws2818
	$(MAKE) EXTRA=1 WAVES=1 WAVE_FILE=waves/concurrent_4lane.vcd COCOTB_TEST_FILTER=test_concurrent_4_lanes
