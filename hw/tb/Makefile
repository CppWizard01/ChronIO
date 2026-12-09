SIM ?= icarus
TOPLEVEL_LANG ?= verilog
VERILOG_SOURCES = $(PWD)/../../build/chronio_alu.v
TOPLEVEL = chronio_alu
COCOTB_TEST_MODULES = alu_tb
export PYTHONPATH := $(PWD)/../..:$(PYTHONPATH)
include $(shell cocotb-config --makefiles)/Makefile.sim