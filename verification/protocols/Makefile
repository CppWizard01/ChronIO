ALL_FAMILIES := test_serial,test_network,test_debug,test_pulse,test_audio,test_control,test_concurrent

ifdef FAMILY
COCOTB_TEST_MODULES := test_$(FAMILY)
else ifeq ($(CORE),1)
COCOTB_TEST_MODULES := test_serial,test_network,test_debug,test_pulse,test_audio,test_control,test_concurrent
else
COCOTB_TEST_MODULES := $(ALL_FAMILIES)
endif
include ../common/sim.mk

WAVE_FILE ?= waveforms/chronio_protocols.vcd
ifeq ($(WAVES),1)
$(shell mkdir -p $(dir $(WAVE_FILE)))
SIM_ARGS += --trace --trace-file $(WAVE_FILE)
endif

include $(shell cocotb-config --makefiles)/Makefile.sim

.PHONY: waves
waves:
	$(MAKE) FAMILY=serial     WAVES=1 WAVE_FILE=waveforms/uart.vcd       COCOTB_TEST_FILTER=test_uart_115200
	$(MAKE) FAMILY=serial     WAVES=1 WAVE_FILE=waveforms/spi.vcd        COCOTB_TEST_FILTER=test_spi_ctrl_and_target/mode=0
	$(MAKE) FAMILY=serial     WAVES=1 WAVE_FILE=waveforms/i2c.vcd        COCOTB_TEST_FILTER=test_i2c_400khz_ctrl_and_target
	$(MAKE) FAMILY=network    WAVES=1 WAVE_FILE=waveforms/ethernet.vcd   COCOTB_TEST_FILTER=test_ethernet_10base_t_10mbps
	$(MAKE) FAMILY=network    WAVES=1 WAVE_FILE=waveforms/usb_fs.vcd     COCOTB_TEST_FILTER=test_usb_fs_12mbps
	$(MAKE) FAMILY=pulse      WAVES=1 WAVE_FILE=waveforms/ws2818.vcd     COCOTB_TEST_FILTER=test_ws2818
	$(MAKE) FAMILY=concurrent WAVES=1 WAVE_FILE=waveforms/concurrent.vcd COCOTB_TEST_FILTER=test_concurrent_4_lanes
