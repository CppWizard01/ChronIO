ROOT          := $(abspath ../..)
SIM           := verilator
TOPLEVEL_LANG := verilog
TOPLEVEL      := tt_um_chronio
SIM_BUILD     := $(ROOT)/build/coverage_cocotb
SEEDS         ?= 15
export SEEDS

VERILOG_SOURCES := \
	$(ROOT)/src/sram_bb.v \
	$(ROOT)/src/project.v \
	$(ROOT)/test/sram_model/RM_IHPSG13_1P_1024x32_c2_bm_bist.v \
	$(ROOT)/test/sram_model/RM_IHPSG13_1P_core_behavioral_bm_bist.v

EXTRA_ARGS += -Wno-fatal -Wno-DECLFILENAME -DFUNCTIONAL -DSIM --coverage-line --coverage-toggle $(CURDIR)/coverage.vlt
export PYTHONPATH := $(ROOT):$(ROOT)/verification/directed:$(ROOT)/verification/crv:$(PYTHONPATH)

.DEFAULT_GOAL := coverage

include $(shell cocotb-config --makefiles)/Makefile.sim

.PHONY: coverage
coverage:
	mkdir -p data report
	rm -f data/directed.dat data/crv.dat data/merged.dat data/func_directed.json data/func_crv.json
	rm -rf report/annotated
	FUNC_COV_OUT=$(CURDIR)/data/func_directed.json \
		$(MAKE) sim COCOTB_TEST_MODULES=known_prot_dir_tb,extra_prot_dir_tb \
		SIM_ARGS="+verilator+coverage+file+$(CURDIR)/data/directed.dat"
	FUNC_COV_OUT=$(CURDIR)/data/func_crv.json \
		$(MAKE) sim COCOTB_TEST_MODULES=crv_tb \
		SIM_ARGS="+verilator+coverage+file+$(CURDIR)/data/crv.dat"
	verilator_coverage --write data/merged.dat data/directed.dat data/crv.dat
	verilator_coverage --annotate report/annotated data/merged.dat
	python3 summarize_cov.py
