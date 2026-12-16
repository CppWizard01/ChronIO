TEST ?= alu
SIM ?= icarus
SIM_BUILD = sim_build/$(TEST)
TOPLEVEL_LANG ?= verilog
VERILOG_SOURCES = $(PWD)/../../build/chronio_$(TEST).v
TOPLEVEL = chronio_$(TEST)
COCOTB_TEST_MODULES = $(TEST)_tb
export PYTHONPATH := $(PWD)/../..:$(PYTHONPATH)
include $(shell cocotb-config --makefiles)/Makefile.sim

$(VERILOG_SOURCES):
	mkdir -p $(PWD)/../../build
	dune exec --root $(PWD)/.. bin/emit.exe -- $(TEST) > $@
