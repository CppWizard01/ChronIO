/* Static content for the ChronIO site. All numbers come from the repository. */
window.CHIO = {};

/* UART 8N1 TX loop excerpt (PC 7–14), as emitted by the ChronIO assembler */
CHIO.program = [
  { src: "// UART 8N1 TX loop — TPER = 521 (115 200 baud @ 60 MHz)" },
  { src: "tx_loop:" },
  { pc: 7, w: "50040000", src: "    pull                    // wait for byte from host TX FIFO", ex: "pull" },
  { pc: 8, w: "00038010", src: "    sync 16                 // start bit 16 clocks from now", ex: "sync" },
  { pc: 9, w: "38040000", src: "    set.at pins, {TX=0}     // start bit (LOW)", ex: "start" },
  { pc: 10, w: "80020400", src: "    repeat 8 {", ex: "loop" },
  { pc: 11, w: "28040100", src: "        out.at pins, 1      // 8 data bits, LSB first", ex: "data" },
  { src: "    }" },
  { pc: 12, w: "38040001", src: "    set.at pins, {TX=1}     // stop bit (HIGH)", ex: "stop" },
  { pc: 13, w: "20030000", src: "    wait time               // hold full stop bit", ex: "wait" },
  { pc: 14, w: "08000007", src: "    jmp tx_loop", ex: "jmp" }
];

/* Opcode table + operand sub-field layouts from the ISA specification */
CHIO.opcodes = [
  { hx: 0x00, mn: "SYS",  ds: "NOP, HALT, IRQ, SIG, CLR, SYNC — selected by sub-op.", f: [["sub",18,15],["arg",14,0]] },
  { hx: 0x01, mn: "JMP",  ds: "Conditional jump on 16 conditions incl. pin, timeout, CRC-OK.", f: [["cond",18,15],["rsvd",14,14],["pin_sel",13,10],["addr",9,0]] },
  { hx: 0x02, mn: "CALL", ds: "Push PC+1 to a 4-deep per-lane return stack.", f: [["rsvd",18,10],["addr",9,0]] },
  { hx: 0x03, mn: "RET",  ds: "Pop the lane return stack.", f: [["rsvd",18,0]] },
  { hx: 0x04, mn: "WAIT", ds: "Pin, pin-pair, sync-word or internal event; optional timeout and TCMP sync.", f: [["mode",18,16],["pol",15,14],["srcA",13,10],["srcB",9,6],["tmo_en",5,5],["sync_tcmp",4,4],["rsvd",3,0]] },
  { hx: 0x05, mn: "OUT",  ds: "Shift 1–16 bits from OSR — parallel, or serial through the link.", f: [["at",18,18],["rsvd",17,16],["dst",15,12],["cnt",11,8],["op",7,6],["ser",5,5],["rsvd2",4,0]] },
  { hx: 0x06, mn: "IN",   ds: "Shift 1–16 bits into ISR — parallel, or serial through the link.", f: [["at",18,18],["rsvd",17,16],["src",15,12],["cnt",11,8],["op",7,6],["ser",5,5],["rsvd2",4,0]] },
  { hx: 0x07, mn: "SET",  ds: "8-bit immediate to PINS or PINDIRS, low or high byte.", f: [["at",18,18],["rsvd",17,16],["dir",15,15],["hi",14,14],["rsvd2",13,8],["imm8",7,0]] },
  { hx: 0x08, mn: "MOV",  ds: "Register move with NONE / INV / BREV / BSWAP transform.", f: [["dst",18,14],["src",13,9],["op",8,7],["rsvd",6,0]] },
  { hx: 0x09, mn: "PUSH", ds: "ISR to own RX FIFO, or to another lane’s TX FIFO.", f: [["blk",18,18],["iffull",17,17],["other",16,16],["dst_lane",15,14],["rsvd",13,0]] },
  { hx: 0x0A, mn: "PULL", ds: "TX FIFO to OSR, blocking or not.", f: [["blk",18,18],["ifempty",17,17],["rsvd",16,0]] },
  { hx: 0x0B, mn: "LDI",  ds: "16-bit immediate into R0–R7.", f: [["rd",18,16],["imm16",15,0]] },
  { hx: 0x0C, mn: "ALU",  ds: "16 ops: add, sub, carry, logic, shifts, rotates, parity, brev8.", f: [["fn",18,15],["rd",14,12],["rs",11,9],["imm_en",8,8],["rt_imm8",7,0]] },
  { hx: 0x0D, mn: "BIT",  ds: "Set, clear, toggle or test a single bit.", f: [["fn",18,17],["rd",16,14],["rs",13,11],["rsvd",10,4],["bit_idx",3,0]] },
  { hx: 0x0E, mn: "LINK", ds: "Drive the link co-processor: CRC, stuffer, CDR, line-code LUT.", f: [["fn",18,15],["reg_sel",14,12],["cnt",11,8],["imm8",7,0]] },
  { hx: 0x0F, mn: "XCHG", ds: "Simultaneous OUT + IN — full-duplex in one instruction.", f: [["at",18,18],["rsvd",17,12],["cnt",11,8],["rsvd2",7,6],["ser",5,5],["rsvd3",4,0]] },
  { hx: 0x10, mn: "LOOP", ds: "Zero-overhead hardware loop, 1–16 iterations of 1–16 words.", f: [["use_X",18,18],["count",17,14],["len",13,10],["rsvd",9,0]] }
];

CHIO.sfr = ["R0","R1","R2","R3","R4","R5","R6/X","R7/Y","OSR","ISR","PINS","PINDIRS","TIME","TCMP","TSTAMP","TMO","FIFO","CRCL","CRCH","POLYL","POLYH","SERDIV","SERCFG","LCCFG","STATUS","EVT","TPER","CRCCHKL","LANEID","PINCFG0","PINCFG1","CRCCHKH"];
CHIO.alu = ["ADD","SUB","ADC","SBC","AND","OR","XOR","SHL","SHR","ASR","ROL","ROR","CMP","TST","PAR","BREV8"];
CHIO.cond = ["ALWAYS","Z","NZ","C","NC","X_DEC","Y_DEC","PIN","NPIN","OSRE","RXF","TXE","SERBUSY","T","EVT","CRCOK"];

CHIO.protocols = [
  { c: "core", n: "UART", r: "115.2 kbaud · 1 Mbaud", t: ".at timed · 8N1 · TX + RX" },
  { c: "core", n: "SPI", r: "Modes 0–3", t: "controller + ext_clk target · CPOL/CPHA" },
  { c: "core", n: "I²C", r: "100 · 400 kHz", t: "open-drain pin matrix · ACK sampling" },
  { c: "core", n: "USB Low-Speed", r: "1.5 Mbps", t: "NRZI · 6-ones stuffing · DPLL · CRC-16 · SE0" },
  { c: "core", n: "10BASE-T", r: "10 Mbps", t: "Manchester · IEEE CRC-32 auto", b: "ref" },
  { c: "core", n: "JTAG", r: "TAP controller", t: "TMS/TDI/TDO · sideset clocking" },
  { c: "core", n: "SWD", r: "bidirectional", t: "turnaround · parity · ACK" },
  { c: "core", n: "PS/2", r: "device clocked", t: "odd parity · open-drain" },
  { c: "core", n: "CAN", r: "1 Mbps", t: "ISO 11898-1 · 5-same stuffing · CRC-15" },
  { c: "extra", n: "USART", r: "synchronous", t: "clocked serial", b: "ref" },
  { c: "extra", n: "I²S", r: "audio frames", t: "WS / SCK / SD" },
  { c: "extra", n: "WS2818 / WS2812B", r: "800 kHz", t: "pulse-width encoded LEDs" },
  { c: "extra", n: "USB Full-Speed", r: "12 Mbps", t: "NRZI · stuffing · CRC-16 · differential" },
  { c: "extra", n: "NES Gamepad", r: "latch + clock", t: "parallel-in shift" },
  { c: "extra", n: "4-Lane Concurrent", r: "UART · ETH · SPI · I²C", t: "4 lanes simultaneously · LATE = 0" },
  { c: "blind", n: "LIN 2.0", r: "19 200 baud", t: "break · sync · protected ID · checksum" },
  { c: "blind", n: "IR RC-6", r: "t = 444.4 µs", t: "Manchester mode 0 · toggle bit" },
  { c: "blind", n: "DALI", r: "1 200 bps", t: "Manchester · active-low" },
  { c: "blind", n: "Graycode", r: "1 µs / edge", t: "quadrature · fwd + rev" },
  { c: "blind", n: "IR NEC", r: "562.5 µs unit", t: "half-unit ticks · TPER < 32768" },
  { c: "blind", n: "Wiegand-26", r: "100 µs pulse", t: "D0/D1 · facility + card" },
  { c: "blind", n: "Modbus RTU", r: "115 200 baud", t: "on-chip CRC-16 0xA001" },
  { c: "blind", n: "MAX7219", r: "16-bit SPI", t: "LED matrix driver" },
  { c: "pool", n: "1-Wire", r: "pool", t: "single-wire presence & bit slots" },
  { c: "pool", n: "IR RC-5", r: "pool", t: "bi-phase Manchester IR" },
  { c: "pool", n: "MDIO", r: "pool", t: "IEEE 802.3 Clause 22 management" },
  { c: "pool", n: "Microwire", r: "pool", t: "3-wire serial EEPROM bus" },
  { c: "pool", n: "DMX512", r: "pool", t: "250 kbaud lighting break + slots" },
  { c: "pool", n: "MIDI", r: "pool", t: "31.25 kbaud serial" },
  { c: "pool", n: "Morse", r: "pool", t: "timed dit/dah keying" },
  { c: "pool", n: "SSI 32-bit", r: "pool", t: "synchronous serial encoder" },
  { c: "pool", n: "PWM", r: "pool", t: "cycle-exact pulse-width output" },
  { c: "pool", n: "AM230x / DHT22", r: "pool", t: "single-wire pulse-width sensor" },
  { c: "pool", n: "TDM Audio", r: "pool", t: "multi-slot serial audio frame" },
  { c: "pool", n: "S/PDIF", r: "pool", t: "bi-phase mark digital audio" },
  { c: "extended", n: "EM4100 RFID", r: "extended", t: "Manchester 64-bit tag frame" },
  { c: "extended", n: "DCF77", r: "1000× sim scale", t: "time-code pulse-width modulation" },
  { c: "extended", n: "SD (SPI)", r: "extended", t: "SPI-mode card command framing" },
  { c: "extended", n: "SD Bus", r: "extended", t: "CMD/DAT clocked bus" },
  { c: "extended", n: "HDMI-CEC", r: "extended", t: "single-wire control bus" },
  { c: "extended", n: "Qi Wireless", r: "extended", t: "bi-phase mark power packet" },
  { c: "extended", n: "Intel 8080", r: "extended", t: "8-bit parallel strobe bus" },
  { c: "extended", n: "HD44780 LCD", r: "extended", t: "8-bit parallel LCD interface" },
  { c: "extended", n: "SDI-12", r: "extended", t: "1200 baud inverted serial" },
  { c: "extended", n: "UPDI", r: "extended", t: "single-wire debug interface" },
  { c: "extended", n: "CAN FD", r: "500k → 2M BRS", t: "mid-frame bit rate switch · CRC-17 · SBC · 6 FSBs" },
  { c: "extended", n: "USB PD", r: "300 kbps BMC", t: "on-chip 4b5b symbol table · HW IEEE CRC-32" },
  { c: "extended", n: "ISO 14443A", r: "106 kbps", t: "Modified Miller X/Y/Z · HW odd parity" },
  { c: "extended", n: "Intel LPC", r: "4-bit LAD", t: "shared PC bus · tristate TAR1/SYNC/DATA/TAR2" },
  { c: "extended", n: "STM8 SWIM", r: "extended", t: "project reference decoder (UM0470)", b: "ref" },
  { c: "extended", n: "TM1637", r: "extended", t: "2-wire LED driver", b: "ref" },
  { c: "extended", n: "Sony SIRC", r: "extended", t: "pulse-width IR remote", b: "ref" },
  { c: "extended", n: "SENT", r: "extended", t: "automotive nibble pulse protocol", b: "ref" },
  { c: "extended", n: "NMRA DCC", r: "extended", t: "differential railway control", b: "ref" },
  { c: "extended", n: "N64 Joybus", r: "extended", t: "single-wire 4 µs bit cells", b: "ref" },
  { c: "extended", n: "Quad SPI", r: "extended", t: "4-bit nibble clocked transfer", b: "ref" },
  { c: "extended", n: "DShot300", r: "extended", t: "digital ESC frame + CRC", b: "ref" },
  { c: "extended", n: "XY2-100", r: "extended", t: "2 MHz galvo serial protocol", b: "ref" },
  { c: "extended", n: "BiSS-C", r: "extended", t: "unidirectional encoder stream", b: "ref" },
  { c: "extended", n: "HDLC / PPP", r: "extended", t: "5-ones stuffing + CRC-16-CCITT", b: "ref" },
  { c: "extended", n: "MIL-STD-1553B", r: "1 Mbps Manch II", t: "differential sync shapes · HW odd parity", b: "ref" },
  { c: "extended", n: "ARINC 429", r: "100 kbps RZ", t: "two-line bipolar RZ · HW brev8 label · odd parity", b: "ref" },
  { c: "extended", n: "MIPI I3C SDR", r: "OD → PP switch", t: "250 kHz open-drain to 937.5 kHz push-pull · T-bits", b: "ref" },
  { c: "extended", n: "ISO 7816-3", r: "1.875 MHz CLK", t: "2-lane card clock + half-duplex T=0 8E2", b: "ref" },
  { c: "extended", n: "KNX TP1", r: "bus contention", t: "2 competing lanes · collision backoff & retry", b: "ref" },
  { c: "extended", n: "Apple ADB", r: "bidirectional", t: "precise pulse widths · 800 µs Attn · 200 µs Tlt", b: "ref" },
  { c: "extended", n: "SEGA Maple Bus", r: "2-wire alt", t: "alternating SDCKA/SDCKB · XOR checksum" },
  { c: "extended", n: "IEEE-488 GPIB", r: "8-bit parallel", t: "active-LOW DIO[1..8] · DAV/ATN/EOI handshake" }
];

CHIO.captures = [
  { f: "concurrent.png", n: "Four lanes", d: "UART 1 Mbaud, 10BASE-T, SPI mode 0 and I²C 400 kHz — one per lane, simultaneously." },
  { f: "usb_fs.png", n: "USB FS", d: "12 Mbps differential, NRZI with bit stuffing, CRC-16 and SE0 end-of-packet." },
  { f: "ethernet.png", n: "10BASE-T", d: "Manchester-encoded frame streamed from the link lane with automatic CRC-32." },
  { f: "uart.png", n: "UART", d: "0xC5 framed 8N1 by .at scheduling." },
  { f: "spi.png", n: "SPI", d: "Mode 0 controller using sideset for SCK and CS." },
  { f: "i2c.png", n: "I²C", d: "400 kHz open-drain controller with ACK sampling." },
  { f: "ws2818.png", n: "WS2818", d: "800 kHz pulse-width LED protocol." }
];

CHIO.strata = [
  { n: "Protocols", q: "Do all 67 protocols come out right?", r: "<b>67 / 67</b> pass", m: "Organized by family (serial, network, debug, pulse, audio, devices) plus 4-lane concurrent demo, checked against an independent GF(2)/zlib CRC oracle, wire-level SPI CPOL/CPHA checks, and project reference decoders. Regenerated by make verify into results.json." },
  { n: "Independent decode", q: "Does an outside decoder agree with the wire?", r: "<b>48</b> sigrok", m: "Raw 60 MHz pin captures fed to sigrok-cli 0.7.2 / libsigrokdecode 0.5.3 across the protocol families and blind draws. This layer caught the USB FS end-of-packet bug that directed tests missed." },
  { n: "Blind generality", q: "Can firmware implement protocols chosen after freeze?", r: "<b>8 / 8</b> pass", m: "drand round 35196645, zero RTL changes, frozen-RTL hash asserted before every test, decoded by sigrok-cli (post-trial sync slack on modbus.chio & wiegand.chio disclosed)." },
  { n: "Constrained random", q: "Does the RTL match the ISS on random programs?", r: "<b>9 / 9</b> pass", m: "Random programs (verification/random/) checked against the cycle-accurate Python ISS with exact ±0-cycle .at and timeout checks, plus time_wrap, pin_matrix and isa_closure. Found the out.inv isr bug." },
  { n: "Formal", q: "Does each block hold for every input, forever?", r: "<b>9 / 9</b> proofs", m: "SymbiYosys: 8 unbounded sequential proofs (abc pdr / bitwuzla induction) including lane_isolation over regfile, ctx and a twin-instance 4-lane gpio_ctrl; exhaustive combinational ALU." },
  { n: "Coverage", q: "What did the tests actually execute?", r: "<b>100 %</b> toggle", m: "Sampled from real SRAM instruction fetches, not from testbench intent: 91.09 % line, 95.82 % branch, 109/109 functional bins across ISA, corners and crosses." },
  { n: "Mutation", q: "Would the tests notice if the RTL were wrong?", r: "<b>134</b> killed / 200", m: "mcy fault injection on the frozen netlist source. Survivors drove new stress programs that closed two real checker gaps on CRCCHKL/H." },
  { n: "Gate-level", q: "Does the post-PnR netlist behave like the RTL?", r: "<b>8 / 8 + 1</b> pass", m: "Post-PnR netlist (verification/gate_level/) with unmodified IHP-Open-PDK cell models under Icarus 14.0 — zero X or Z. Timing closure is carried by OpenSTA." },
  { n: "Margins", q: "How much margin is there?", r: "<b>3</b> sweeps", m: "UART sampling eye, DPLL recovery margin and lane timing isolation (verification/margins/)." }
];

CHIO.drand = {
  randomness: "e7b55eb9325a930a4361e58d527480892cb79cbe8e70339103d5d9fd60422ff3",
  pool: ["onewire_link","dali","ir_nec","ir_rc5","ir_rc6","mdio","microwire","wiegand","dmx512","midi","lin","modbus","spdif","tdm_audio","am230x","graycode","morse","max7219","ssi32","pwm"],
  drawn: ["lin","ir_rc6","dali","graycode","ir_nec","wiegand","modbus","max7219"]
};

CHIO.floor = {
  host: ["Host SPI target", "4-wire SPI mode 0 on <code class='i'>ui[2:0]</code> / <code class='i'>uo[0]</code>. Seven commands — <code class='i'>READ_ID</code> returns <code class='i'>\"ChronIO\\0\"</code>, <code class='i'>WRITE_IMEM</code>, <code class='i'>READ_IMEM</code>, <code class='i'>LANE_CTRL</code>, <code class='i'>PUSH_TX_FIFO</code>, <code class='i'>POP_RX_FIFO</code>, <code class='i'>READ_STATUS</code>. Lanes boot halted so firmware loads safely."],
  sram: ["Shared instruction SRAM", "One IHP hard macro, <code class='i'>RM_IHPSG13_1P_1024x32_c2_bm_bist</code>: 1 024 fixed-width 32-bit instructions. <code class='i'>.lane</code> sections are relocated sequentially into the single image; the barrel gives each lane its own fetch slot, so one port is enough."],
  gpio: ["Pin matrix", "Per-lane OUT/IN/SET/sideset windows configured by <code class='i'>PINCFG0/1</code>; open-drain masks on the bidirectional bank for I²C. Formally proven: a victim lane’s pins are unaffected by arbitrary activity on the other three."],
  ctx: ["Lane contexts", "PC, enable, halt, delay counter, Z/C/T flags and sticky LATE per lane, plus the zero-overhead loop and a 4-deep return stack. Proven frozen outside the lane’s barrel slot."],
  pipe: ["Barrel pipeline", "<code class='i'>F1 → F2 → ID → EX</code> with lane = cycle mod 4. Two fetch stages absorb the SRAM read latency; decode and execute never see a dependency on an in-flight instruction from the same lane."],
  regs: ["Register files", "Eight 16-bit GPRs (R6 = X, R7 = Y loop counters), output and input shift registers with autopull/autopush, and TX/RX FIFOs to the host. Lanes can push into each other’s TX FIFO for hand-offs."],
  time: ["Timebase", "Global free-running 16-bit <code class='i'>TIME</code>. Each lane has <code class='i'>TCMP</code> (target), <code class='i'>TPER</code> (auto-step), <code class='i'>TSTAMP</code> (captured edge time) and <code class='i'>TMO</code> (wait timeout). <code class='i'>.at</code> fires when <code class='i'>TIME</code> reaches <code class='i'>TCMP</code>."],
  link: ["Link co-processor (lanes 0–1)", "2-phase, 4-state TX LUT + 8-bit RX truth table (reset default NRZ), generic 1–7 run-length stuffer (ones-run or same-bit-run), edge-locking DPLL and a reflected 16/32-bit LFSR CRC with residue check. On lanes 2–3 these opcodes are defined NOPs."]
};

CHIO.diagrams = [
  { id: "core_overview", f: "core_overview.png", n: "Core overview", mod: "Top-level", cat: "core", d: "Top-level interconnect of pins/shifters, timing/event/pin control, and host/pipeline/FIFO subsystems." },
  { id: "barrel_pipeline", f: "barrel_pipeline.png", n: "Barrel pipeline", mod: "Pipeline", cat: "core", d: "4-stage F1 → F2 → ID → EX round-robin barrel pipeline feeding per-lane state and global timebase." },
  { id: "ctx", f: "ctx.png", n: "Lane context", mod: "Lane state", cat: "core", d: "Per-lane PC mux, 4-deep call stack (S0–S3), zero-overhead loop controller, ready gate, and {z, c, t, late} flags." },
  { id: "regfile", f: "regfile.png", n: "Register file", mod: "Lane state", cat: "exec", d: "4 lanes × 8 GPRs (R0–R7) with 5:32 write-enable decode and lane-muxed rs/rt/X/Y read ports." },
  { id: "alu", f: "alu.png", n: "ALU", mod: "Execution", cat: "exec", d: "16-bit adder/subtractor, logic ops, barrel shifter, parity XOR tree, brev8, carry/zero flag logic, and CMP/TST write-enable gate." },
  { id: "jump", f: "jump.png", n: "Jump unit", mod: "Execution", cat: "exec", d: "16-way condition mux (ALWAYS, Z/NZ, C/NC, X_DEC/Y_DEC, PIN/NPIN, OSRE, RXF, TXE, SER_BSY, T, EVT, CRC) and decrement pulses." },
  { id: "shift", f: "shift.png", n: "Shift engine", mod: "Execution", cat: "exec", d: "OSR (MSB/LSB shift, autopull, saturation counter) and ISR (shift-and-merge, load/clear, fill counter)." },
  { id: "timebase", f: "timebase.png", n: "Timebase & events", mod: "Timed I/O", cat: "io", d: "Shared 16-bit TIME counter, 8-bit EVT set/clear matrix, per-lane TSTAMP/TPER/TCMP, at_due/at_late comparator, and pending .at buffer." },
  { id: "wait", f: "wait.png", n: "Wait unit", mod: "Timed I/O", cat: "io", d: "Saved wait config, Sync8 bit-stream matcher, pin/event/FIFO condition checker, and tmo_limit/tmo_cnt timeout counter." },
  { id: "gpio_ctrl", f: "gpio_ctrl.png", n: "GPIO pin matrix", mod: "Pin matrix", cat: "io", d: "2-FF input synchronizer + edge-delay register, 4-lane OR merge for uo/uio/oe, host_irq OR on uo[1], and spi_miso mux on uo[0]." },
  { id: "line_codec", f: "line_codec.png", n: "Line codec", mod: "Link co-processor", cat: "link", d: "SERDIV/SERCFG/LCCFG config regs, DPLL clock generator, serial control FSM, and programmable TX/RX LUTs with bit stuffing." },
  { id: "crc", f: "crc.png", n: "CRC engine", mod: "Link co-processor", cat: "link", d: "8-step reflected LFSR engine with programmable poly, 1–8 bit feed mux, init control, and exp residue comparator (crc_ok)." },
  { id: "fifo", f: "fifo.png", n: "FIFO", mod: "Buffering", cat: "core", d: "Parameterized ring buffer (depth 8 on lanes 0–1, depth 4 on lanes 2–3) with registered head_r bypass mux and full/empty level tracking." },
  { id: "host_spi", f: "host_spi.png", n: "Host SPI FSM", mod: "Host interface", cat: "link", d: "4-wire SPI target command state machine (0x00 READ_ID through 0x06 STATUS) with streaming IMEM and FIFO byte loops." },
  { id: "sram", f: "sram.png", n: "Instruction SRAM", mod: "Memory", cat: "core", d: "1024×32 single-port IHP SRAM wrapper (MEN = en & ~rst, complementary WEN/REN, 10-bit ADDR, 32-bit DIN/rd_data)." }
];

CHIO.floorDiagram = {
  host: "host_spi",
  sram: "sram",
  gpio: "gpio_ctrl",
  ctx: "ctx",
  pipe: "barrel_pipeline",
  regs: "regfile",
  time: "timebase",
  link: "line_codec"
};
