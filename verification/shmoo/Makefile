ROOT          := $(abspath ../..)
SIM           ?= verilator
TOPLEVEL_LANG := verilog
TOPLEVEL      := tt_um_chronio
SIM_BUILD     := $(ROOT)/build/shmoo_cocotb

VERILOG_SOURCES := \
	$(ROOT)/src/sram_bb.v \
	$(ROOT)/src/project.v \
	$(ROOT)/test/sram_model/RM_IHPSG13_1P_1024x32_c2_bm_bist.v \
	$(ROOT)/test/sram_model/RM_IHPSG13_1P_core_behavioral_bm_bist.v

ifeq ($(SIM),verilator)
EXTRA_ARGS += -Wno-fatal -Wno-DECLFILENAME -DFUNCTIONAL -DSIM
else
COMPILE_ARGS += -DFUNCTIONAL -DSIM
endif

PYTHON_PLOT ?= $(shell if python3 -c "import numpy, matplotlib" >/dev/null 2>&1; then echo python3; else echo ""; fi)

.PHONY: all uart_eye uart_run uart_plot dpll_margin dpll dpll_run dpll_plot lane_st isolation lane_run lane_plot clean

all: uart_eye dpll_margin lane_st

uart_eye: uart_run uart_plot
uart_run:
	$(MAKE) -f $(abspath Makefile.cocotb) \
		COCOTB_TEST_MODULES=tb \
		PYTHONPATH=$(CURDIR)/uart_eye:$(ROOT)

uart_plot:
	@if [ -n "$(PYTHON_PLOT)" ]; then $(PYTHON_PLOT) uart_eye/plot.py; \
	else echo "Run on Windows: C:\\Python313\\python.exe verification\\shmoo\\uart_eye\\plot.py"; fi

dpll: dpll_margin
dpll_margin: dpll_run dpll_plot
dpll_run:
	$(MAKE) -f $(abspath Makefile.cocotb) \
		COCOTB_TEST_MODULES=tb \
		PYTHONPATH=$(CURDIR)/dpll_margin:$(ROOT)

dpll_plot:
	@if [ -n "$(PYTHON_PLOT)" ]; then $(PYTHON_PLOT) dpll_margin/plot.py; \
	else echo "Run on Windows: C:\\Python313\\python.exe verification\\shmoo\\dpll_margin\\plot.py"; fi

isolation: lane_st
lane_st: lane_run lane_plot
lane_run:
	$(MAKE) -f $(abspath Makefile.cocotb) \
		COCOTB_TEST_MODULES=tb \
		PYTHONPATH=$(CURDIR)/lane_st:$(ROOT)

lane_plot:
	@if [ -n "$(PYTHON_PLOT)" ]; then $(PYTHON_PLOT) lane_st/plot.py; \
	else echo "Run on Windows: C:\\Python313\\python.exe verification\\shmoo\\lane_st\\plot.py"; fi

clean:
	rm -rf $(SIM_BUILD) results.xml \
		uart_eye/uart_eye.csv uart_eye/uart_eye.png \
		dpll_margin/dpll_margin.csv dpll_margin/dpll_margin.png \
		lane_st/lane_st.csv lane_st/lane_st.png
