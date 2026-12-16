# ChronIO Test Suites

Run tests from WSL2 / Linux inside the repository root (or inside `test/`):

## 1. ISS Protocol Tests (`test/test_protocols.py`)

```sh
pytest -v test/test_protocols.py
```

## 2. Hardcaml Module Cocotb Tests (`hw/tb/`)

```sh
make -C hw/tb TEST=alu
make -C hw/tb TEST=decode
make -C hw/tb TEST=jump
make -C hw/tb TEST=crc
```

## 3. Top-Level `tt_um_chronio` Simulation (`test/`)

RTL simulation (against the behavioral IHP SRAM model):

```sh
make -C test -B
```

Gate-level simulation (copy `runs/wokwi/final/verilog/gl/tt_um_chronio.v` to `test/gate_level_netlist.v` first):

```sh
make -C test -B GATES=yes
```

## 4. Waveforms

```sh
surfer test/tb.fst
# or
gtkwave test/tb.fst test/tb.gtkw
```
