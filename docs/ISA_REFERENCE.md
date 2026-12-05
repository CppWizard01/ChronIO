# ChronIO v0.2 — ISA Reference Manual

> **Auto-generated from `isa.yaml` by `scripts/gen_isa.py`.**

## 1. 32-Bit Fixed Instruction Word Format
```text
 31   27 26   22 21  19 18                                  0
+-------+-------+------+-------------------------------------+
|OPCODE | DELAY |  SS  |            OPERAND (19b)            |
+-------+-------+------+-------------------------------------+
   5b      5b      3b                   19b
```

## 2. Opcode Table (`0x00` – `0x13`)
| Hex | Mnemonic | Operand Format `[18:0]` | Description |
|---|---|---|---|
| `0x00` | **SYS** | `sub[18:15] arg[14:0]` | System ops (NOP, HALT, IRQ, SIG, CLR, TRIG, BRK, SYNC) mapped by sub |
| `0x01` | **JMP** | `cond[18:15] pin_sel[14:10] addr[9:0]` | Conditional or unconditional jump (pin_sel selects pin for PIN/NPIN) |
| `0x02` | **CALL** | `rsvd[18:10] addr[9:0]` | Subroutine call (pushes PC+1 to 4-deep hardware lane return stack) |
| `0x03` | **RET** | `rsvd[18:0]` | Return from subroutine (pops lane return stack) |
| `0x04` | **WAIT** | `mode[18:16] pol[15:14] srcA[13:10] srcB[9:6] tmo_en[5] sync_tcmp[4] rsvd[3:0]` | mode: 0=1-pin, 1=2-pin, 2=4-pin mask, 3=sync-word, 4=internal (auto-clears EVT on wake when pol[0]=1); sync_tcmp: TCMP <= TSTAMP + TPER |
| `0x05` | **OUT** | `at[18] ph[17:16] dst[15:12] cnt[11:8] op[7:6] ser[5] rsvd[4:0]` | Shift cnt bits (1..16, 0=16) out from OSR (ser=0: parallel 1-cycle, ser=1: serial stream at SERDIV through LCCFG) |
| `0x06` | **IN** | `at[18] ph[17:16] src[15:12] cnt[11:8] op[7:6] ser[5] rsvd2[4:0]` | Shift cnt bits (1..16, 0=16) in to ISR (ser=0: parallel 1-cycle, ser=1: serial stream at SERDIV through LCCFG) |
| `0x07` | **SET** | `at[18] ph[17:16] dir[15] hi[14] rsvd[13:8] imm8[7:0]` | Write 8-bit immediate to PINS (dir=0) or PINDIRS (dir=1); hi=0 writes [7:0], hi=1 writes [15:8] |
| `0x08` | **MOV** | `dst[18:14] src[13:9] op[8:7] rsvd[6:0]` | Move data between registers with optional transform (NONE, INV, BREV, BSWAP) |
| `0x09` | **PUSH** | `blk[18] iffull[17] rsvd[16:0]` | Push ISR to Receive FIFO |
| `0x0A` | **PULL** | `blk[18] ifempty[17] rsvd[16:0]` | Pull Transmit FIFO to OSR |
| `0x0B` | **LDI** | `rd[18:16] imm16[15:0]` | Load 16-bit immediate into GPR R0..R7 |
| `0x0C` | **ALU** | `fn[18:15] rd[14:12] rs[11:9] imm_en[8] rt_imm8[7:0]` | Arithmetic and Logic Operations |
| `0x0D` | **BIT** | `fn[18:17] rd[16:14] rs[13:11] rsvd[10:4] bit_idx[3:0]` | Bitwise manipulation (BSET, BCLR, BTGL, BTST) |
| `0x0E` | **LD** | `rd[18:16] rs[15:13] post_inc[12] rsvd[11:8] imm8[7:0]` | Load from Data RAM (supports post-increment) |
| `0x0F` | **ST** | `rt[18:16] rs[15:13] post_inc[12] rsvd[11:8] imm8[7:0]` | Store to Data RAM (supports post-increment) |
| `0x10` | **LINK** | `fn[18:15] reg_sel[14:12] cnt[11:8] rsvd[7:0]` | Bitstream conditioning control (CRC reset/feed/check, stuffer reset, CDR lock) |
| `0x11` | **XCHG** | `at[18] ph[17:16] rsvd[15:12] cnt[11:8] rsvd2[7:6] ser[5] rsvd3[4:0]` | Simultaneous OUT + IN shift of cnt bits (1..16, 0=16; ser=0: parallel, ser=1: serial full-duplex stream at SERDIV) |
| `0x12` | **LOOP** | `use_X[18] count[17:14] len[13:10] rsvd[9:0]` | Hardware zero-overhead loop (count & len encode 1..16 with 0=16) |
| `0x13` | **JTBL** | `src[18:14] mask[13:10] rsvd[9:0]` | Computed table jump for PIDs |

## 3. Special Function Registers (`0x00` – `0x1F`)
| Hex | Register | Access | Description |
|---|---|---|---|
| `0x00` | **R0_R7** | `RW` | GPRs (6=X, 7=Y) |
| `0x08` | **OSR** | `RW` | Output Shift Register (Data out) |
| `0x09` | **ISR** | `RW` | Input Shift Register (Data in) |
| `0x0A` | **PINS** | `RW` | Read returns {bidir_in[7:0], inputs[7:0]}; Write drives {bidir_out[7:0], outputs[15:8]} |
| `0x0B` | **PINDIRS** | `RW` | Bits [7:0]: 0=Input, 1=Output for bidir [23:16]. Bits [15:8]: Open-Drain mask for bidir [23:16]. |
| `0x0C` | **TIME** | `R` | Global free-running system timer |
| `0x0D` | **TCMP** | `RW` | Target timestamp; auto-increments by TPER on .AT |
| `0x0E` | **TSTAMP** | `R` | Hardware captured edge time |
| `0x0F` | **TMO** | `RW` | Reload value in 4-clock lane slots |
| `0x10` | **FIFO** | `RW` | Read pops TX FIFO, Write pushes RX FIFO |
| `0x11` | **CRCL** | `RW` | CRC Current Value / Result (Low 16-bit) |
| `0x12` | **CRCH** | `RW` | CRC Current Value / Result (High 16-bit) |
| `0x13` | **POLYL** | `RW` | CRC Polynomial (Low 16-bit) |
| `0x14` | **POLYH** | `RW` | CRC Polynomial (High 16-bit) |
| `0x15` | **SERDIV** | `RW` | Bit-stream clock divider for .SER mode on OUT/IN/XCHG |
| `0x16` | **SERCFG** | `RW` | Bit[0]=CPOL, Bit[1]=CPHA, Bit[2]=MSB_First, Bit[3]=Ext_Clk, Bits[7:4]=Clk_Pin |
| `0x17` | **LCCFG** | `RW` | Bits[2:0]: 0=Raw, 1=NRZI, 2=Manchester. Bit[3]=Bit-Stuff En. Bit[4]=DPLL En. Bit[5]=CRC32 Residue Mode. Bit[6]=Stuff Mode (0=USB 6-ones, 1=CAN 5-identical). Bit[7]=DIFF_EN (zero-skew differential D+/D- pair on out_base & out_base+1). |
| `0x18` | **STATUS** | `R` | Bit[0]=Z, Bit[1]=C, Bit[2]=T, Bit[3]=LATE, Bit[4]=SERBUSY, Bit[5]=CRCOK, Bits[10:8]=TX_LVL, Bits[14:12]=RX_LVL |
| `0x19` | **EVT** | `RW` | Event Flags (Interrupts/Triggers) |
| `0x1A` | **TPER** | `RW` | Time period auto-added to TCMP |
| `0x1B` | **CRCCHK** | `RW` | Target CRC residue (HW handles 32-bit Ethernet const natively) |
| `0x1C` | **LANEID** | `R` | Reads 0-3. Defines which of the 4 concurrent state machine lanes is executing. |
| `0x1D` | **PINCFG0** | `RW` | Bits[3:0]=out_base, Bits[7:4]=in_base, Bits[11:8]=set_base, Bits[15:12]=sideset_base |
| `0x1E` | **PINCFG1** | `RW` | Bits[3:0]=out_cnt, Bits[7:4]=set_cnt, Bits[9:8]=sideset_cnt, Bit[10]=sideset_opt (MSB enables), Bit[11]=open_drain, Bits[15:13]=evt_sel |
| `0x1F` | **NULL** | `RW` | Bit bucket: reads as 0, writes are ignored |

## 4. Branch Condition Codes (`0x0` – `0xF`)
| Hex | Condition | Description |
|---|---|---|
| `0x0` | **ALWAYS** | Unconditional execution |
| `0x1` | **Z** | Zero flag set (Result is 0) |
| `0x2` | **NZ** | Not Zero flag (Result != 0) |
| `0x3` | **C** | Carry/Borrow flag set |
| `0x4` | **NC** | No Carry/Borrow flag |
| `0x5` | **X_DEC** | Decrement X register, true if X != 0 before decrement |
| `0x6` | **Y_DEC** | Decrement Y register, true if Y != 0 before decrement |
| `0x7` | **PIN** | Selected PIN state is High (1) |
| `0x8` | **NPIN** | Selected PIN state is Low (0) |
| `0x9` | **OSRE** | Output Shift Register Empty |
| `0xA` | **RXF** | Receive FIFO Full |
| `0xB` | **TXE** | Transmit FIFO Empty |
| `0xC` | **SERBUSY** | Serial bit-streamer (.SER) is busy shifting |
| `0xD` | **T** | Timeout flag set (last WAIT timed out) |
| `0xE` | **EVT** | Selected inter-lane event flag is active |
| `0xF` | **CRCOK** | CRC check passed |

## 5. ALU Operations (`0x0` – `0xF`)
| Hex | Operation | Description |
|---|---|---|
| `0x0` | **ADD** | Add A + B |
| `0x1` | **SUB** | C = borrow (A < B) |
| `0x2` | **ADC** | Add A + B + C |
| `0x3` | **SBC** | C = borrow |
| `0x4` | **AND** | Bitwise AND |
| `0x5` | **OR** | Bitwise OR |
| `0x6` | **XOR** | Bitwise exclusive OR |
| `0x7` | **SHL** | Shift Left Logical, zero fill LSB |
| `0x8` | **SHR** | Shift Right Logical, zero fill MSB |
| `0x9` | **ASR** | Arithmetic Shift Right, sign extend |
| `0xA` | **ROL** | Rotate Left |
| `0xB` | **ROR** | Rotate Right |
| `0xC` | **CMP** | Subtract, updates Z/C only |
| `0xD` | **TST** | AND, updates Z only |
| `0xE` | **PAR** | Calculate parity |
| `0xF` | **BREV8** | Reverse 8 bits |
