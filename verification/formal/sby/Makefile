ROOT     := $(abspath ../../..)
OUT_DIR  := $(ROOT)/build/formal
DUNE     := dune exec --root=$(ROOT)/hw --build-dir=/tmp/chronio_hw_build bin/emit.exe --
SBY      := sby

BLOCKS   := alu fifo timebase shift crc wait host_spi line_codec

.PHONY: all clean $(BLOCKS)

all: $(BLOCKS)
	@echo ""
	@echo "=== Formal summary ==="
	@for b in $(BLOCKS); do \
		printf "  %-12s prove=%-4s cover=%-4s\n" "$$b" \
			"$$(cat $${b}_prove/status 2>/dev/null || echo MISS)" \
			"$$(cat $${b}_cover/status 2>/dev/null || echo MISS)"; \
	done

$(OUT_DIR):
	@mkdir -p $(OUT_DIR)

$(OUT_DIR)/chronio_alu.v: $(ROOT)/hw/lib/alu.ml $(ROOT)/hw/bin/emit.ml | $(OUT_DIR)
	$(DUNE) alu > $@

$(OUT_DIR)/chronio_fifo.v: $(ROOT)/hw/lib/fifo.ml $(ROOT)/hw/bin/emit.ml | $(OUT_DIR)
	$(DUNE) fifo > $@

$(OUT_DIR)/chronio_timebase_global.v: $(ROOT)/hw/lib/timebase.ml $(ROOT)/hw/bin/emit.ml | $(OUT_DIR)
	$(DUNE) timebase_global > $@

$(OUT_DIR)/chronio_timebase_port.v: $(ROOT)/hw/lib/timebase.ml $(ROOT)/hw/bin/emit.ml | $(OUT_DIR)
	$(DUNE) timebase_port > $@

$(OUT_DIR)/chronio_shift.v: $(ROOT)/hw/lib/shift.ml $(ROOT)/hw/bin/emit.ml | $(OUT_DIR)
	$(DUNE) shift > $@

$(OUT_DIR)/chronio_crc.v: $(ROOT)/hw/lib/crc.ml $(ROOT)/hw/bin/emit.ml | $(OUT_DIR)
	$(DUNE) crc > $@

$(OUT_DIR)/chronio_wait.v: $(ROOT)/hw/lib/wait.ml $(ROOT)/hw/bin/emit.ml | $(OUT_DIR)
	$(DUNE) wait > $@

$(OUT_DIR)/chronio_host_spi.v: $(ROOT)/hw/lib/host_spi.ml $(ROOT)/hw/bin/emit.ml | $(OUT_DIR)
	$(DUNE) host_spi > $@

$(OUT_DIR)/chronio_line_codec.v: $(ROOT)/hw/lib/line_codec.ml $(ROOT)/hw/bin/emit.ml | $(OUT_DIR)
	$(DUNE) line_codec > $@

alu: $(OUT_DIR)/chronio_alu.v alu.sby alu_formal.sv
	$(SBY) -f alu.sby

fifo: $(OUT_DIR)/chronio_fifo.v fifo.sby fifo_formal.sv
	$(SBY) -f fifo.sby

timebase: $(OUT_DIR)/chronio_timebase_global.v $(OUT_DIR)/chronio_timebase_port.v timebase.sby timebase_formal.sv
	$(SBY) -f timebase.sby

shift: $(OUT_DIR)/chronio_shift.v shift.sby shift_formal.sv
	$(SBY) -f shift.sby

crc: $(OUT_DIR)/chronio_crc.v crc.sby crc_formal.sv
	$(SBY) -f crc.sby

wait: $(OUT_DIR)/chronio_wait.v wait.sby wait_formal.sv
	$(SBY) -f wait.sby

host_spi: $(OUT_DIR)/chronio_host_spi.v host_spi.sby host_spi_formal.sv
	$(SBY) -f host_spi.sby

line_codec: $(OUT_DIR)/chronio_line_codec.v line_codec.sby line_codec_formal.sv
	$(SBY) -f line_codec.sby

clean:
	rm -rf *_prove *_cover $(OUT_DIR)
