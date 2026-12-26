MCY  ?= /home/dhairya/oss-cad-suite/bin/mcy
JOBS ?= 4

.PHONY: all run init status survivors clean

all: run

init:
ifneq ($(SIZE),)
	sed -i 's/^size .*/size $(SIZE)/' config.mcy
endif
	$(MCY) init -f

run: init
	$(MCY) run -j$(JOBS)
	$(MCY) status

status:
	$(MCY) status

survivors:
	$(MCY) list --details | grep -E 'UNCOVERED|^$$|mutation' || true

clean:
	rm -rf database tasks
