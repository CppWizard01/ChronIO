# ChronIO v0.3 — ISA Reference Manual

> **Auto-generated from `isa.yaml` by `scripts/gen_isa.py`.**

## 1. 32-Bit Fixed Instruction Word Format
```text
 31   27 26   22 21  19 18                                  0
+-------+-------+------+-------------------------------------+
|OPCODE | DELAY |  SS  |            OPERAND (19b)            |
+-------+-------+------+-------------------------------------+
   5b      5b      3b                   19b
```

## 2. Opcode Table (`0x00` – `0x10`)
| Hex | Mnemonic | Operand Format `[18:0]` | Description |
|---|---|---|---|
| `0x00` | **SYS** | `sub[18:15] arg[14:0]` | System ops (NOP, HALT, IRQ, SIG, CLR, SYNC; TRIG/BRK reserved as NOP) mapped by sub |
| `0x01` | **JMP** | `cond[18:15] rsvd[14] pin_sel[13:10] addr[9:0]` | Conditional or unconditional jump (4-bit pin_sel selects pin 0..15 for PIN/NPIN) |
| `0x02` | **CALL** | `rsvd[18:10] addr[9:0]` | Subroutine call (pushes PC+1 to 4-deep hardware lane return stack) |
| `0x03` | **RET** | `rsvd[18:0]` | Return from subroutine (pops lane return stack) |
| `0x04` | **WAIT** | `mode[18:16] pol[15:14] srcA[13:10] srcB[9:6] tmo_en[5] sync_tcmp[4] rsvd[3:0]` | mode: 0=1-pin, 1=2-pin, 2=sync-word, 3=internal (auto-clears EVT on wake when pol[0]=1); sync_tcmp: TCMP <= TSTAMP + TPER |
| `0x05` | **OUT** | `at[18] rsvd[17:16] dst[15:12] cnt[11:8] op[7:6] ser[5] rsvd2[4:0]` | Shift cnt bits (1..16, 0=16) out from OSR (ser=0: parallel 1-cycle, ser=1: serial stream at SERDIV through LCCFG) |
| `0x06` | **IN** | `at[18] rsvd[17:16] src[15:12] cnt[11:8] op[7:6] ser[5] rsvd2[4:0]` | Shift cnt bits (1..16, 0=16) in to ISR (ser=0: parallel 1-cycle, ser=1: serial stream at SERDIV through LCCFG) |
| `0x07` | **SET** | `at[18] rsvd[17:16] dir[15] hi[14] rsvd2[13:8] imm8[7:0]` | Write 8-bit immediate to PINS (dir=0) or PINDIRS (dir=1); hi=0 writes [7:0], hi=1 writes [15:8] |
| `0x08` | **MOV** | `dst[18:14] src[13:9] op[8:7] rsvd[6:0]` | Move data between registers with optional transform (NONE, INV, BREV, BSWAP) |
| `0x09` | **PUSH** | `blk[18] iffull[17] other[16] dst_lane[15:14] rsvd[13:0]` | Push ISR to own Receive FIFO (other=0) or to dst_lane's Transmit FIFO (other=1) |
| `0x0A` | **PULL** | `blk[18] ifempty[17] rsvd[16:0]` | Pull Transmit FIFO to OSR |
| `0x0B` | **LDI** | `rd[18:16] imm16[15:0]` | Load 16-bit immediate into GPR R0..R7 |
| `0x0C` | **ALU** | `fn[18:15] rd[14:12] rs[11:9] imm_en[8] rt_imm8[7:0]` | Arithmetic and Logic Operations |
| `0x0D` | **BIT** | `fn[18:17] rd[16:14] rs[13:11] rsvd[10:4] bit_idx[3:0]` | Bitwise manipulation (BSET, BCLR, BTGL, BTST) |
| `0x0E` | **LINK** | `fn[18:15] reg_sel[14:12] cnt[11:8] imm8[7:0]` | Bitstream conditioning control on link lanes (0..num_link_lanes-1: CRC, stuffer, CDR, line-codec LUT) |
| `0x0F` | **XCHG** | `at[18] rsvd[17:12] cnt[11:8] rsvd2[7:6] ser[5] rsvd3[4:0]` | Simultaneous OUT + IN shift of cnt bits (1..16, 0=16; ser=0: parallel, ser=1: serial full-duplex stream at SERDIV) |
| `0x10` | **LOOP** | `use_X[18] count[17:14] len[13:10] rsvd[9:0]` | Hardware zero-overhead loop (count & len encode 1..16 with 0=16) |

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
| `0x17` | **LCCFG** | `RW` | Bit[0]=two_phase (0=1-phase, 1=2-phase), Bits[3:1]=stuff_len (0=off, 1..7), Bit[4]=dpll_en, Bit[5]=crc32 (0=16-bit, 1=32-bit), Bit[6]=stuff_same (0=ones-run, 1=same-bit-run), Bit[7]=diff_en, Bit[8]=stream_en, Bit[9]=crc_auto |
| `0x18` | **STATUS** | `R` | Bit[0]=Z, Bit[1]=C, Bit[2]=T, Bit[3]=LATE (sticky until reset), Bit[4]=SERBUSY, Bit[5]=CRCOK, Bits[11:8]=TX_LVL, Bits[15:12]=RX_LVL |
| `0x19` | **EVT** | `RW` | Event Flags (Interrupts/Triggers) |
| `0x1A` | **TPER** | `RW` | Time period auto-added to TCMP |
| `0x1B` | **CRCCHKL** | `RW` | Expected CRC residue (Low 16-bit) |
| `0x1C` | **LANEID** | `R` | Reads 0-3. Defines which of the 4 concurrent state machine lanes is executing. |
| `0x1D` | **PINCFG0** | `RW` | Bits[3:0]=out_base, Bits[7:4]=in_base, Bits[11:8]=set_base, Bits[15:12]=sideset_base |
| `0x1E` | **PINCFG1** | `RW` | Bits[3:0]=out_cnt, Bits[7:4]=set_cnt, Bits[9:8]=sideset_cnt, Bit[10]=sideset_opt (MSB enables), Bits[12:11]=rsvd, Bits[15:13]=evt_sel |
| `0x1F` | **CRCCHKH** | `RW` | Expected CRC residue (High 16-bit) |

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

## 6. Deterministic Fallbacks & Non-Link Lanes
| Category | Rule | Behavior |
|---|---|---|
| `header_modifiers` | **delay_and_sideset** | delay[26:22] and sideset[21:19] execute unconditionally on every completed (non-stalled) instruction, including SYS.NOP and unused opcodes 0x11-0x1F |
| `non_link_lanes` | **link_opcode** | On lanes >= num_link_lanes (Lanes 2-3), LINK executes as NOP (no flags changed) |
| `non_link_lanes` | **ser_modifier** | On lanes >= num_link_lanes (Lanes 2-3), ser=1 on OUT/IN/XCHG is ignored (executes as ser=0, normal 1-cycle parallel shift) |
| `non_link_lanes` | **link_sfrs** | On lanes >= num_link_lanes (Lanes 2-3), CRCL/CRCH/POLYL/POLYH/SERDIV/SERCFG/LCCFG/CRCCHKL/CRCCHKH read 0x0000 and ignore writes |
| `non_link_lanes` | **status_flags** | On lanes >= num_link_lanes (Lanes 2-3), STATUS.SERBUSY (bit 4) and STATUS.CRCOK (bit 5) are hardwired 0 (JMP SERBUSY and JMP CRCOK always false) |
| `non_link_lanes` | **wait_ser** | On lanes >= num_link_lanes (Lanes 2-3), WAIT INTERNAL on SER (srcA[1:0]=2) sees SERBUSY=0 as a 0-cycle satisfied wake: clears T<=0, latches TSTAMP<=TIME, and sets TCMP<=TSTAMP+TPER if sync_tcmp=1 |
| `unused_encodings` | **opcodes_11_1F** | Execute as NOP (PC <= PC + 1, no register/flag change; delay/sideset still apply) |
| `unused_encodings` | **sys_sub_8_F** | Execute as NOP |
| `unused_encodings` | **wait_mode_4_7** | Execute as NOP (never stalls; leaves T, TSTAMP, TCMP unchanged) |
| `unused_encodings` | **out_dst_5_F** | Behaves as NULL (shifts cnt bits out of OSR and discards them) |
| `unused_encodings` | **in_src_5_F** | Behaves as NULL (shifts cnt zeros into ISR) |
| `unused_encodings` | **out_in_op_3** | Behaves as NORMAL (0x0) |
| `unused_encodings` | **link_fn_8_F** | Execute as NOP |
| `unused_encodings` | **rsvd_bits** | Ignored on decode (assembler emits 0) |
