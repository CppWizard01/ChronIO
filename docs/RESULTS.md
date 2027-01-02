# ChronIO Verification Results Table

Generated automatically by `make verify` (`scripts/gen_results.py`) from live Verilator RTL simulation XMLs and `sw/chio_timing.py`. Single source of truth for `README.md`, `site/index.html`, and `site/playground.html`.

- **Frozen RTL (`src/project.v` SHA-256):** `9dd508567e295c82c9f8200e6fd32d63b2e8f8c30d838c9acb72e15d296762c4` (`MATCH`)
- **Protocols Verified:** **67/67 PASS** (+ 4-lane concurrent demo: **PASS**)
- **Decoder Split:** **48** independent `sigrok-cli 0.7.2` (**8** post-freeze blind `drand` round `35196645`) + **19** project reference decoders
- **Static `.at` Timing:** **0 `FAIL`** · **20 `PASS`** · **21 `ASSUMED`** (pre-loaded TX FIFO) · **26 `NO_AT`** across **67** protocols (**25 `PASS`**, **21 `ASSUMED`**, **43 `NO_AT`** lanes across **71** `.chio` files; `—` marks non-`.at` link-coprocessor / sideset firmware)
- **`make verify` Scope:** Runs frozen-RTL hash check, lint, pytest, static timing, top-level `test/`, `tools/`, all protocol families, `drand/`, `random (SEEDS=3)`, and site staging. Does **not** run formal (`make formal` or `make verify FORMAL=1`), gate-level (`make gate-level`), or mutation (`make mutation`) by default.

| Protocol | Family | Checker | Status | `TPER_min` | Timing | Firmware | Notes |
| :--- | :--- | :--- | :-: | :-: | :-: | :--- | :--- |
| **UART** | `serial` | `sigrok` | **PASS** | `8` | `PASS` | [`uart.chio`](../sw/protocols/serial/uart.chio) | 115.2k / 1 Mbaud |
| **SPI (Modes 0-3)** | `serial` | `sigrok` | **PASS** | — | `NO_AT` | [`spi0.chio`](../sw/protocols/serial/spi0.chio)–[`spi3.chio`](../sw/protocols/serial/spi3.chio) | Modes 0-3 Ctrl+Tgt |
| **I2C** | `serial` | `sigrok` | **PASS** | `8` | `PASS` | [`i2c.chio`](../sw/protocols/serial/i2c.chio) | 100 / 400 kHz |
| **USART** | `serial` | `ref` | **PASS** | — | `NO_AT` | [`usart.chio`](../sw/protocols/serial/usart.chio) | Synchronous UART |
| **Quad SPI** | `serial` | `ref` | **PASS** | — | `NO_AT` | [`qspi.chio`](../sw/protocols/serial/qspi.chio) | Fast Read 0xEB |
| **MIPI I3C SDR** | `serial` | `ref` | **PASS** | `22` | `PASS` | [`i3c_sdr.chio`](../sw/protocols/serial/i3c_sdr.chio) | 250k OD -> 937.5k PP |
| **ISO/IEC 7816-3** | `serial` | `ref` | **PASS** | `24` | `PASS` | [`iso7816.chio`](../sw/protocols/serial/iso7816.chio) | 1.875 MHz CLK + T=0 |
| **Microwire** | `serial` | `sigrok` | **PASS** | — | `NO_AT` | [`microwire.chio`](../sw/protocols/serial/microwire.chio) | 3-wire EEPROM |
| **MDIO Clause 22** | `serial` | `sigrok` | **PASS** | — | `NO_AT` | [`mdio.chio`](../sw/protocols/serial/mdio.chio) | PHY management |
| **MIDI** | `serial` | `sigrok` | **PASS** | `12` | `ASSUMED` | [`midi.chio`](../sw/protocols/serial/midi.chio) | 31.25 kbaud |
| **DMX512** | `serial` | `sigrok` | **PASS** | `16` | `ASSUMED` | [`dmx512.chio`](../sw/protocols/serial/dmx512.chio) | 250 kbaud |
| **Bosch SSI32** | `serial` | `sigrok` | **PASS** | — | `NO_AT` | [`ssi32.chio`](../sw/protocols/serial/ssi32.chio) | SPI-framed CTRL/ACK |
| **SD Card (SPI)** | `serial` | `sigrok` | **PASS** | — | `NO_AT` | [`sd_spi.chio`](../sw/protocols/serial/sd_spi.chio) | CMD0 / CMD8 SPI |
| **SD Card (SD Bus)** | `serial` | `sigrok` | **PASS** | — | `NO_AT` | [`sd_bus.chio`](../sw/protocols/serial/sd_bus.chio) | CMD0 / CMD8 + CRC-7 |
| **SDI-12** | `serial` | `sigrok` | **PASS** | `32` | `ASSUMED` | [`sdi12.chio`](../sw/protocols/serial/sdi12.chio) | 1200 baud inv 7E1 |
| **Intel 8080** | `serial` | `sigrok` | **PASS** | — | `NO_AT` | [`bus8080.chio`](../sw/protocols/serial/bus8080.chio) | 8-bit parallel strobe |
| **Intel LPC** | `serial` | `sigrok` | **PASS** | — | `NO_AT` | [`lpc.chio`](../sw/protocols/serial/lpc.chio) | 4-bit LAD + TAR |
| **USB Low-Speed** | `network` | `sigrok` | **PASS** | — | `NO_AT` | [`usb_ls.chio`](../sw/protocols/network/usb_ls.chio) | 1.5 Mbps NRZI |
| **USB Full-Speed** | `network` | `sigrok` | **PASS** | — | `NO_AT` | [`usb_fs.chio`](../sw/protocols/network/usb_fs.chio) | 12 Mbps NRZI |
| **10BASE-T Ethernet** | `network` | `ref` | **PASS** | — | `NO_AT` | [`ethernet.chio`](../sw/protocols/network/ethernet.chio) | 10 Mbps Manchester |
| **CAN** | `network` | `sigrok` | **PASS** | — | `NO_AT` | [`can.chio`](../sw/protocols/network/can.chio) | 1 Mbps CAN 2.0A |
| **CAN FD** | `network` | `sigrok` | **PASS** | `14` | `ASSUMED` | [`can_fd.chio`](../sw/protocols/network/can_fd.chio) | sigrok + ISO 11898-1 CRC-17 |
| **HDLC / PPP** | `network` | `ref` | **PASS** | — | `NO_AT` | [`hdlc.chio`](../sw/protocols/network/hdlc.chio) | 5-ones stuff + CCITT |
| **USB Power Delivery** | `network` | `sigrok` | **PASS** | — | `NO_AT` | [`usb_pd.chio`](../sw/protocols/network/usb_pd.chio) | 300 kbps BMC + 4b5b |
| **HDMI-CEC** | `network` | `sigrok` | **PASS** | `38` | `ASSUMED` | [`hdmi_cec.chio`](../sw/protocols/network/hdmi_cec.chio) | Single-wire control |
| **KNX TP1** | `network` | `ref` | **PASS** | `36` | `PASS` | [`knx.chio`](../sw/protocols/network/knx.chio) | 2-lane contention |
| **JTAG TAP** | `debug` | `sigrok` | **PASS** | — | `NO_AT` | [`jtag.chio`](../sw/protocols/debug/jtag.chio) | IEEE 1149.1 |
| **ARM SWD** | `debug` | `sigrok` | **PASS** | — | `NO_AT` | [`swd.chio`](../sw/protocols/debug/swd.chio) | Turnaround + PAR |
| **STM8 SWIM** | `debug` | `ref` | **PASS** | `32` | `ASSUMED` | [`swim.chio`](../sw/protocols/debug/swim.chio) | sigrok 0.5.3 swim/pd.py bug |
| **AVR UPDI** | `debug` | `sigrok` | **PASS** | `16` | `ASSUMED` | [`updi.chio`](../sw/protocols/debug/updi.chio) | 115.2k 8E2 HW PAR |
| **WS2818 / WS2812B** | `pulse` | `sigrok` | **PASS** | `20` | `ASSUMED` | [`ws2818.chio`](../sw/protocols/pulse/ws2818.chio) | 800 kHz GRB LED |
| **1-Wire** | `pulse` | `sigrok` | **PASS** | `30` | `ASSUMED` | [`onewire_link.chio`](../sw/protocols/pulse/onewire_link.chio) | Reset + Skip ROM |
| **IR RC-5** | `pulse` | `sigrok` | **PASS** | `24` | `PASS` | [`ir_rc5.chio`](../sw/protocols/pulse/ir_rc5.chio) | Bi-phase Manchester |
| **Sony SIRC** | `pulse` | `ref` | **PASS** | `24` | `PASS` | [`sirc.chio`](../sw/protocols/pulse/sirc.chio) | 12-bit pulse-width IR |
| **EM4100 RFID** | `pulse` | `sigrok` | **PASS** | `38` | `PASS` | [`em4100.chio`](../sw/protocols/pulse/em4100.chio) | 64-bit Manchester |
| **ISO 14443A** | `pulse` | `sigrok` | **PASS** | `42` | `ASSUMED` | [`iso14443a.chio`](../sw/protocols/pulse/iso14443a.chio) | 106k Modified Miller |
| **WPC Qi Wireless** | `pulse` | `sigrok` | **PASS** | `52` | `ASSUMED` | [`qi.chio`](../sw/protocols/pulse/qi.chio) | Bi-phase mark |
| **Morse** | `pulse` | `sigrok` | **PASS** | `12` | `PASS` | [`morse.chio`](../sw/protocols/pulse/morse.chio) | Timed dit/dah |
| **PWM** | `pulse` | `sigrok` | **PASS** | `15` | `PASS` | [`pwm.chio`](../sw/protocols/pulse/pwm.chio) | 100 kHz 20/50/80% |
| **DCF77** | `pulse` | `sigrok` | **PASS** | `78` | `ASSUMED` | [`dcf77.chio`](../sw/protocols/pulse/dcf77.chio) | 1000x sim scale |
| **DShot300** | `pulse` | `ref` | **PASS** | `20` | `PASS` | [`dshot.chio`](../sw/protocols/pulse/dshot.chio) | Digital ESC + CRC-4 |
| **I2S Stereo** | `audio` | `sigrok` | **PASS** | — | `NO_AT` | [`i2s.chio`](../sw/protocols/audio/i2s.chio) | 16-bit Philips I2S |
| **TDM Audio** | `audio` | `sigrok` | **PASS** | — | `NO_AT` | [`tdm_audio.chio`](../sw/protocols/audio/tdm_audio.chio) | 4-ch x 16-bit |
| **S/PDIF** | `audio` | `sigrok` | **PASS** | `58` | `ASSUMED` | [`spdif.chio`](../sw/protocols/audio/spdif.chio) | Bi-phase mark B/W/M |
| **PS/2 Keyboard** | `devices` | `sigrok` | **PASS** | — | `NO_AT` | [`ps2.chio`](../sw/protocols/devices/ps2.chio) | 11-bit odd parity |
| **NES Gamepad** | `devices` | `sigrok` | **PASS** | — | `NO_AT` | [`nes.chio`](../sw/protocols/devices/nes.chio) | Latch + shift |
| **N64 Joybus** | `devices` | `ref` | **PASS** | `24` | `PASS` | [`n64.chio`](../sw/protocols/devices/n64.chio) | 4 us bidirectional |
| **Apple Desktop Bus** | `devices` | `ref` | **PASS** | `18` | `PASS` | [`adb.chio`](../sw/protocols/devices/adb.chio) | 800 us Attn + reply |
| **TM1637** | `devices` | `ref` | **PASS** | — | `NO_AT` | [`tm1637.chio`](../sw/protocols/devices/tm1637.chio) | 2-wire LED + ACK |
| **HD44780 LCD** | `devices` | `sigrok` | **PASS** | `14` | `ASSUMED` | [`hd44780.chio`](../sw/protocols/devices/hd44780.chio) | 8-bit parallel LCD |
| **AM230x / DHT22** | `devices` | `sigrok` | **PASS** | `46` | `ASSUMED` | [`am230x.chio`](../sw/protocols/devices/am230x.chio) | Single-wire sensor |
| **SAE J2716 SENT** | `devices` | `ref` | **PASS** | `40` | `ASSUMED` | [`sent.chio`](../sw/protocols/devices/sent.chio) | Automotive nibbles |
| **NMRA DCC** | `devices` | `ref` | **PASS** | `44` | `ASSUMED` | [`dcc.chio`](../sw/protocols/devices/dcc.chio) | Railway packet |
| **XY2-100** | `devices` | `ref` | **PASS** | — | `NO_AT` | [`xy2_100.chio`](../sw/protocols/devices/xy2_100.chio) | 2 MHz laser galvo |
| **BiSS-C** | `devices` | `ref` | **PASS** | — | `NO_AT` | [`biss_c.chio`](../sw/protocols/devices/biss_c.chio) | Encoder + inv CRC-6 |
| **MIL-STD-1553B** | `devices` | `ref` | **PASS** | `18` | `PASS` | [`mil1553.chio`](../sw/protocols/devices/mil1553.chio) | 1 Mbps Manch II |
| **ARINC 429** | `devices` | `ref` | **PASS** | `22` | `PASS` | [`arinc429.chio`](../sw/protocols/devices/arinc429.chio) | 100 kbps bipolar RZ |
| **SEGA Maple Bus** | `devices` | `sigrok` | **PASS** | `32` | `PASS` | [`maple_bus.chio`](../sw/protocols/devices/maple_bus.chio) | 2-wire alt CLK/DATA |
| **IEEE-488 GPIB** | `devices` | `sigrok` | **PASS** | `12` | `PASS` | [`gpib.chio`](../sw/protocols/devices/gpib.chio) | 8-bit DIO + DAV/ATN/EOI |
| **LIN 2.0** | `drand` | drand · `sigrok` | **PASS** | `12` | `ASSUMED` | [`lin.chio`](../verification/drand/programs/lin.chio) | blind drand #35196645 |
| **IR RC-6** | `drand` | drand · `sigrok` | **PASS** | `24` | `PASS` | [`ir_rc6.chio`](../verification/drand/programs/ir_rc6.chio) | blind drand #35196645 |
| **DALI** | `drand` | drand · `sigrok` | **PASS** | `24` | `PASS` | [`dali.chio`](../verification/drand/programs/dali.chio) | blind drand #35196645 |
| **Graycode** | `drand` | drand · `sigrok` | **PASS** | `4` | `PASS` | [`graycode.chio`](../verification/drand/programs/graycode.chio) | blind drand #35196645 |
| **IR NEC** | `drand` | drand · `sigrok` | **PASS** | `28` | `ASSUMED` | [`ir_nec.chio`](../verification/drand/programs/ir_nec.chio) | blind drand #35196645 |
| **Wiegand-26** | `drand` | drand · `sigrok` | **PASS** | `28` | `ASSUMED` | [`wiegand.chio`](../verification/drand/programs/wiegand.chio) | blind drand #35196645 (sync 40) |
| **Modbus RTU** | `drand` | drand · `sigrok` | **PASS** | `16` | `ASSUMED` | [`modbus.chio`](../verification/drand/programs/modbus.chio) | blind drand #35196645 (sync 24) |
| **MAX7219** | `drand` | drand · `sigrok` | **PASS** | — | `NO_AT` | [`max7219.chio`](../verification/drand/programs/max7219.chio) | blind drand #35196645 |
| **4-Lane Concurrent** | `concurrent` | `sigrok + ref` | **PASS** | `8` | `PASS` | [`concurrent.chio`](../sw/protocols/concurrent.chio) | 4 lanes simultaneously, LATE=0 |
