# ChronIO top-level entry point.  `make help` lists everything.
# Run from a Linux/WSL shell with cocotb, Verilator, Icarus, OSS-CAD-Suite and dune on PATH.

VER := verification

.PHONY: help hw lint test-top protocols timing check-frozen protocols-all protocols-sim tools smoke random coverage formal margins gate-level mutation drand two-chip site site-clean results-check verify clean distclean

help:
	@echo "Design"
	@echo "  make hw          regenerate ISA artefacts + src/project.v from Hardcaml"
	@echo "  make lint        Verilator lint of src/project.v"
	@echo "Quick checks"
	@echo "  make timing      static .at deadline / WCET checker tests + protocol sweep"
	@echo "  make tools       RTL timing-boundary & playground parity cocotb tests"
	@echo "  make site        stage generated assets/examples into site/"
	@echo "  make site-clean  remove staged copies from site/"
	@echo "  make smoke       lint + concurrent + 3-seed random         (minutes)"
	@echo "Verification (verification/README.md)"
	@echo "  make protocols-sim | tools | two-chip | random | coverage | formal | margins | gate-level | mutation | drand"
	@echo "  make check-frozen verify src/project.v SHA-256 against verification/drand/commitment.json"
	@echo "  make protocols-all check-frozen + all 67 protocols (protocols-sim + drand)"
	@echo "  make verify      one-command verification + results table (JOBS=4 SEEDS=3 FORMAL=0; excludes formal/gate-level/mutation — run make formal, make gate-level, make mutation separately)"
	@echo "  make results-check verify verification/results.json, docs/RESULTS.md and README.md are in sync"
	@echo "Housekeeping"
	@echo "  make clean       delete simulation output (keeps toolchain caches)"
	@echo "  make distclean   clean + remove build/ and mutation database"

hw:
	python3 scripts/gen_isa.py
	dune exec --root hw bin/emit.exe -- top > src/project.v

lint:
	verilator --lint-only -Wall -Wno-DECLFILENAME src/project.v src/sram_bb.v

test-top:
	$(MAKE) -C test

protocols:
	pytest -q test/test_protocols.py

timing:
	pytest -q test/test_chio_timing.py
	python3 sw/chio_timing.py sw/protocols verification/drand/programs

check-frozen:
	python3 -c "import hashlib, json, pathlib, sys; exp = json.loads(pathlib.Path('verification/drand/commitment.json').read_text())['rtl_sha256']; got = hashlib.sha256(pathlib.Path('src/project.v').read_bytes()).hexdigest(); print('src/project.v SHA-256:', got); assert got == exp, f'MISMATCH: expected {exp}'; print('FROZEN HASH MATCH')"

protocols-all: check-frozen protocols-sim drand

protocols-sim:
	$(MAKE) -C $(VER)/protocols

tools:
	$(MAKE) -C $(VER)/tools

random:
	$(MAKE) -C $(VER)/random SEEDS=$(or $(SEEDS),15)

coverage:
	$(MAKE) -C $(VER)/coverage

formal:
	$(MAKE) -C $(VER)/formal

margins:
	$(MAKE) -C $(VER)/margins

gate-level:
	$(MAKE) -C $(VER)/gate_level

mutation:
	$(MAKE) -C $(VER)/mutation

drand:
	$(MAKE) -C $(VER)/drand

two-chip:
	$(MAKE) -C $(VER)/two_chip

site:
	python3 scripts/build_site.py

site-clean:
	python3 scripts/build_site.py --clean

smoke: lint
	$(MAKE) -C $(VER)/protocols FAMILY=concurrent
	$(MAKE) -C $(VER)/random SEEDS=3

results-check:
	python3 scripts/gen_results.py --check

verify:
	python3 scripts/run_verify.py --jobs $(or $(JOBS),4) --seeds $(or $(SEEDS),3) $(if $(filter 1,$(FORMAL)),--formal,)

clean:
	rm -rf test/sim_build $(VER)/*/sim_build $(VER)/formal/*_prove $(VER)/formal/*_cover
	find . -name results.xml -not -path './.git/*' -delete
	find . -name __pycache__ -not -path './.git/*' -prune -exec rm -rf {} +
	rm -rf .pytest_cache $(VER)/*/waves/*.vcd $(VER)/*/waves/*.fst $(VER)/protocols/waveforms/*.vcd $(VER)/protocols/waveforms/*.fst

distclean: clean
	rm -rf build $(VER)/mutation/database $(VER)/mutation/tasks $(VER)/coverage/report/annotated
