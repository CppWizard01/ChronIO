ROOT := $(abspath ../..)

PYTHON_PLOT ?= $(shell if python3 -c "import numpy, matplotlib" >/dev/null 2>&1; then echo python3; else echo ""; fi)

.PHONY: all uart uart_run uart_plot dpll dpll_run dpll_plot lane_isolation isolation lane_run lane_plot clean

all: uart dpll lane_isolation

uart: uart_run uart_plot
uart_run:
	$(MAKE) -f $(abspath Makefile.cocotb) \
		COCOTB_TEST_MODULES=tb \
		PYTHONPATH=$(CURDIR)/uart:$(ROOT)

uart_plot:
	@if [ -n "$(PYTHON_PLOT)" ]; then $(PYTHON_PLOT) uart/plot.py; \
	else echo "Run on Windows: C:\\Python313\\python.exe verification\\margins\\uart\\plot.py"; fi

dpll: dpll_run dpll_plot
dpll_run:
	$(MAKE) -f $(abspath Makefile.cocotb) \
		COCOTB_TEST_MODULES=tb \
		PYTHONPATH=$(CURDIR)/dpll:$(ROOT)

dpll_plot:
	@if [ -n "$(PYTHON_PLOT)" ]; then $(PYTHON_PLOT) dpll/plot.py; \
	else echo "Run on Windows: C:\\Python313\\python.exe verification\\margins\\dpll\\plot.py"; fi

isolation: lane_isolation
lane_isolation: lane_run lane_plot
lane_run:
	$(MAKE) -f $(abspath Makefile.cocotb) \
		COCOTB_TEST_MODULES=tb \
		PYTHONPATH=$(CURDIR)/lane_isolation:$(ROOT)

lane_plot:
	@if [ -n "$(PYTHON_PLOT)" ]; then $(PYTHON_PLOT) lane_isolation/plot.py; \
	else echo "Run on Windows: C:\\Python313\\python.exe verification\\margins\\lane_isolation\\plot.py"; fi

clean:
	rm -rf results.xml \
		uart/uart_eye.csv uart/uart_eye.png \
		dpll/dpll_margin.csv dpll/dpll_margin.png \
		lane_isolation/lane_st.csv lane_isolation/lane_st.png
