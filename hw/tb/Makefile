TEST ?= alu
SIM ?= icarus
SIM_BUILD = sim_build/$(TEST)
DUNE_BUILD_DIR ?= $(if $(findstring /mnt/,$(CURDIR)),/tmp/chronio_build,_build)
TOPLEVEL_LANG ?= verilog
VERILOG_SOURCES = $(PWD)/../../build/chronio_$(TEST).v
TOPLEVEL = chronio_$(TEST)
COCOTB_TEST_MODULES = $(TEST)_tb
export PYTHONPATH := $(PWD)/../..:$(PYTHONPATH)
include $(shell cocotb-config --makefiles)/Makefile.sim

$(VERILOG_SOURCES):
	mkdir -p $(PWD)/../../build
	dune exec --root $(PWD)/.. --build-dir $(DUNE_BUILD_DIR) bin/emit.exe -- $(TEST) > $@
