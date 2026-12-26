# ChronIO `.chio` Flagship Protocol Library

12 standalone `.chio` files covering the 9 target protocols, with TX/RX or Controller/Target lanes paired inside each file and SPI Modes 0–3 separated for clarity (`ui_in[2:0]` and `uo_out[0]` reserved for Host SPI; `uo_out[1]` is `host_irq`).

| # | File(s) | Lanes | Pins | Key Hardware Features Exercised |
|---|---|---|---|---|
| 1 | `uart.chio` | 0 (TX), 1 (RX) | `uo[2]`, `ui[3]` | 115,200 baud (and 1 Mbaud) `.at`, `sync`, `wait.sync`, `TSTAMP`/`TCMP`/`TPER` |
| 2 | `spi0.chio`–`spi3.chio` | 0 (Controller), 1 (Target) | `uo[2:4]`, `ui[3:6]` | Full-duplex `side_opt` controller + hardware `ext_clk` target (`CPOL`/`CPHA` Modes 0–3) |
| 3 | `i2c.chio` | 0 (Controller), 1 (Target) | `uio[1:0]` | Exact 400 kHz / 100 kHz `.at` controller + on-chip open-drain target |
| 4 | `usb_ls.chio` | 0 (TX), 1 (RX) | `uo[2:3]`, `ui[3:4]` | 1.5 Mbps differential NRZI, 6-ones stuffing, DPLL, `DATA0`, USB CRC-16, SE0 EOP |
| 5 | `ethernet.chio` | 0 (TX), 1 (RX) | `uo[2]`, `ui[3]` | 10.000 Mbps 10BASE-T Manchester stream, `crc_auto` CRC-32 residue check |
| 6 | `jtag.chio` | 0 (TAP Controller) | `uo[2:4]`, `ui[3]` | 4-wire IEEE 1149.1 TAP FSM, IR load, 32-bit `IDCODE` read |
| 7 | `swd.chio` | 0 (Host) | `uio[1:0]` | ARM SWD `DPIDR` read, `PINDIRS` turnaround, hardware `PAR` request & 32-bit check |
| 8 | `ps2.chio` | 0 (Receiver) | `ui[3:4]` | PS/2 11-bit frame decoder with start/stop and odd `PAR` check |
| 9 | `can.chio` | 0 (TX), 1 (RX) | `uo[2]`, `ui[3]` | 1.000 Mbps 5-same-bit stuffing, hardware CRC-16, `crc.chk`, `CRCOK` |

## Verify All on Verilator RTL

```bash
make -C verification/directed
```
