# `.chio` Protocol Firmware (`sw/protocols/`)

62 standalone `.chio` protocol files organized by family (plus [`concurrent.chio`](concurrent.chio) = 63 files in `sw/protocols/`) and the 8 post-freeze blind-drawn protocols in [`verification/drand/programs/`](../../verification/drand/programs/) (71 `.chio` files total) — **67 distinct protocols** (+ 4-lane concurrent demo) verified on the frozen RTL (`src/project.v`, SHA-256 `9dd50856...`) with zero hardware changes: **48** decoded by `sigrok-cli 0.7.2` and **19** by project-written reference/golden decoders.

![4-lane concurrent RTL simulation waveform](../../verification/protocols/waveforms/concurrent.png)

## Families (`sw/protocols/`)

| Directory | Files | Highlights | Test Command |
| :--- | :---: | :--- | :--- |
| [`serial/`](serial/) | 20 | UART, SPI 0–3, I²C, USART, QSPI, I3C SDR, ISO 7816, Microwire, MDIO, MIDI, DMX512, SSI32, SD-SPI, SD-Bus, SDI-12, 8080, LPC | `make -C verification/protocols FAMILY=serial` |
| [`network/`](network/) | 9 | USB LS/FS, 10BASE-T Ethernet, CAN, CAN FD, HDLC, USB PD, HDMI-CEC, KNX | `make -C verification/protocols FAMILY=network` |
| [`debug/`](debug/) | 4 | JTAG, ARM SWD, STM8 SWIM, AVR UPDI | `make -C verification/protocols FAMILY=debug` |
| [`pulse/`](pulse/) | 11 | WS2818, 1-Wire, RC-5, SIRC, EM4100, ISO 14443A, Qi, Morse, PWM, DCF77, DShot300 | `make -C verification/protocols FAMILY=pulse` |
| [`audio/`](audio/) | 3 | I²S, TDM Audio, S/PDIF | `make -C verification/protocols FAMILY=audio` |
| [`devices/`](devices/) | 15 | PS/2, NES, N64, ADB, TM1637, HD44780, AM230x, SENT, DCC, XY2-100, BiSS-C, MIL-STD-1553B, ARINC 429, Maple Bus, IEEE-488 GPIB | `make -C verification/protocols FAMILY=control` |
| [`concurrent.chio`](concurrent.chio) | 1 | 4-lane simultaneous demo: UART 1M + 10BASE-T + SPI0 + I²C 400k | `make -C verification/protocols FAMILY=concurrent` |

## Blind-Draw Trial (`verification/drand/programs/`, 8 Protocols)

All 8 blind-drawn protocols (`drand` Quicknet round `35196645`, decoded by `sigrok-cli 0.7.2`) stay inside [`verification/drand/programs/`](../../verification/drand/programs/) and are linked directly here so every one of the 67 protocols is one click away:

| Protocol | Firmware | Rate / Feature | Blind-Trial File Status |
| :--- | :--- | :--- | :--- |
| **LIN 2.0** | [`lin.chio`](../../verification/drand/programs/lin.chio) | 19,200 baud, Break + Sync + PID + checksum | Original blind-trial version |
| **IR RC-6 (Mode 0)** | [`ir_rc6.chio`](../../verification/drand/programs/ir_rc6.chio) | `t = 444.4 µs` Manchester, toggle bit | Original blind-trial version |
| **DALI** | [`dali.chio`](../../verification/drand/programs/dali.chio) | 1,200 bps Manchester forward frame | Original blind-trial version |
| **Graycode Quadrature** | [`graycode.chio`](../../verification/drand/programs/graycode.chio) | `1.0 µs/edge` fwd/rev encoder | Original blind-trial version |
| **IR NEC** | [`ir_nec.chio`](../../verification/drand/programs/ir_nec.chio) | `0.5t = 281.25 µs` half-unit ticks | Original blind-trial version |
| **Wiegand-26** | [`wiegand.chio`](../../verification/drand/programs/wiegand.chio) | `100 µs` pulse, `500 µs` gap | Post-trial `sync 40` slack edit |
| **Modbus RTU** | [`modbus.chio`](../../verification/drand/programs/modbus.chio) | 115,200 baud, HW CRC-16 (`0xA001`) | Post-trial `sync 24` slack edit |
| **MAX7219** | [`max7219.chio`](../../verification/drand/programs/max7219.chio) | 16-bit SPI Mode 0 LED matrix | Original blind-trial version |

Full provenance: [`verification/drand/README.md`](../../verification/drand/README.md).

## How to Run

```bash
make protocols-all    # check-frozen + all 67 protocols (protocols-sim + drand)
make timing           # static .at deadline / WCET check across all 71 .chio files
```

## Links Onward

- Full 67-protocol table, decoder notes, and caveats: [`docs/PROTOCOLS.md`](../../docs/PROTOCOLS.md)
- How to add a new protocol: [`docs/PROGRAMMING_GUIDE.md`](../../docs/PROGRAMMING_GUIDE.md)
