COCOTB_TEST_MODULES := test_serial,test_network,test_debug,test_pulse,test_audio,test_control,test_concurrent
COV := 1
include ../common/sim.mk

SEEDS ?= 15
export SEEDS
export PYTHONPATH := $(ROOT):$(ROOT)/verification/protocols:$(ROOT)/verification/random:$(PYTHONPATH)

.DEFAULT_GOAL := coverage
include $(shell cocotb-config --makefiles)/Makefile.sim

.PHONY: coverage
coverage:
	mkdir -p data report
	rm -f data/directed.dat data/crv.dat data/merged.dat data/func_directed.json data/func_crv.json
	rm -rf report/annotated
	FUNC_COV_OUT=$(CURDIR)/data/func_directed.json \
		$(MAKE) sim COCOTB_TEST_MODULES=test_serial,test_network,test_debug,test_pulse,test_audio,test_control,test_concurrent \
		SIM_ARGS="+verilator+coverage+file+$(CURDIR)/data/directed.dat"
	FUNC_COV_OUT=$(CURDIR)/data/func_crv.json \
		$(MAKE) sim COCOTB_TEST_MODULES=crv_tb \
		SIM_ARGS="+verilator+coverage+file+$(CURDIR)/data/crv.dat"
	verilator_coverage --write data/merged.dat data/directed.dat data/crv.dat
	verilator_coverage --annotate report/annotated data/merged.dat
	python3 summarize_cov.py
