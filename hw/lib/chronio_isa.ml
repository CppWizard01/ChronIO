(* ========================================================================== *)
(* AUTO-GENERATED FROM isa.yaml BY scripts/gen_isa.py — DO NOT EDIT MANUALLY  *)
(* ========================================================================== *)
open Base
open Hardcaml

let instr_width = 32
let data_width  = 16
let pc_width    = 10
let num_lanes   = 4

(* --- Common 32-Bit Instruction Word Bit Slices (Hardcaml Signal) --- *)
module Slice = struct
  open Signal
  let opcode  i = select i 31 27
  let delay   i = select i 26 22
  let sideset i = select i 21 19
  let operand i = select i 18 0

  (* Shared bit positions across OUT, IN, SET, XCHG *)
  let at_bit  i = bit i 18
  let phase   i = select i 17 16
  let cnt4    i = select i 11 8
  let ser_bit i = bit i 5
end

module Opcode = struct
  let width = 5
  type t =
    | SYS        (* 0x00: System ops (NOP, HALT, IRQ, SIG, CLR, TRIG, BRK, SYNC) mapped by sub *)
    | JMP        (* 0x01: Conditional or unconditional jump (pin_sel selects pin for PIN/NPIN) *)
    | CALL       (* 0x02: Subroutine call (pushes PC+1 to 4-deep hardware lane return stack) *)
    | RET        (* 0x03: Return from subroutine (pops lane return stack) *)
    | WAIT       (* 0x04: mode: 0=1-pin, 1=2-pin, 2=4-pin mask, 3=sync-word, 4=internal (auto-clears EVT on wake when pol[0]=1); sync_tcmp: TCMP <= TSTAMP + TPER *)
    | OUT        (* 0x05: Shift cnt bits (1..16, 0=16) out from OSR (ser=0: parallel 1-cycle, ser=1: serial stream at SERDIV through LCCFG) *)
    | IN         (* 0x06: Shift cnt bits (1..16, 0=16) in to ISR (ser=0: parallel 1-cycle, ser=1: serial stream at SERDIV through LCCFG) *)
    | SET        (* 0x07: Write 8-bit immediate to PINS (dir=0) or PINDIRS (dir=1); hi=0 writes [7:0], hi=1 writes [15:8] *)
    | MOV        (* 0x08: Move data between registers with optional transform (NONE, INV, BREV, BSWAP) *)
    | PUSH       (* 0x09: Push ISR to Receive FIFO *)
    | PULL       (* 0x0A: Pull Transmit FIFO to OSR *)
    | LDI        (* 0x0B: Load 16-bit immediate into GPR R0..R7 *)
    | ALU        (* 0x0C: Arithmetic and Logic Operations *)
    | BIT        (* 0x0D: Bitwise manipulation (BSET, BCLR, BTGL, BTST) *)
    | LD         (* 0x0E: Load from Data RAM (supports post-increment) *)
    | ST         (* 0x0F: Store to Data RAM (supports post-increment) *)
    | LINK       (* 0x10: Bitstream conditioning control (CRC reset/feed/check, stuffer reset, CDR lock) *)
    | XCHG       (* 0x11: Simultaneous OUT + IN shift of cnt bits (1..16, 0=16; ser=0: parallel, ser=1: serial full-duplex stream at SERDIV) *)
    | LOOP       (* 0x12: Hardware zero-overhead loop (count & len encode 1..16 with 0=16) *)
    | JTBL       (* 0x13: Computed table jump for PIDs *)
  [@@deriving sexp_of, compare, equal, enumerate]

  let to_int = function
    | SYS        -> 0x00
    | JMP        -> 0x01
    | CALL       -> 0x02
    | RET        -> 0x03
    | WAIT       -> 0x04
    | OUT        -> 0x05
    | IN         -> 0x06
    | SET        -> 0x07
    | MOV        -> 0x08
    | PUSH       -> 0x09
    | PULL       -> 0x0A
    | LDI        -> 0x0B
    | ALU        -> 0x0C
    | BIT        -> 0x0D
    | LD         -> 0x0E
    | ST         -> 0x0F
    | LINK       -> 0x10
    | XCHG       -> 0x11
    | LOOP       -> 0x12
    | JTBL       -> 0x13

  let to_signal t = Signal.of_int ~width (to_int t)
end

module Sys_op = struct
  let width = 4
  type t =
    | NOP        (* 0x00: No operation *)
    | HALT       (* 0x01: Halt lane execution *)
    | IRQ        (* 0x02: Assert host interrupt request *)
    | SIG        (* 0x03: Set inter-lane event flag EVT[arg[2:0]] *)
    | CLR        (* 0x04: Clear inter-lane event flag EVT[arg[2:0]] *)
    | TRIG       (* 0x05: Trigger protocol-aware logic analyzer capture *)
    | BRK        (* 0x06: Software breakpoint for debugging *)
    | SYNC       (* 0x07: Synchronize TCMP <= TIME + arg[14:0] (or TIME + TPER if arg=0) *)
  [@@deriving sexp_of, compare, equal, enumerate]

  let to_int = function
    | NOP        -> 0x00
    | HALT       -> 0x01
    | IRQ        -> 0x02
    | SIG        -> 0x03
    | CLR        -> 0x04
    | TRIG       -> 0x05
    | BRK        -> 0x06
    | SYNC       -> 0x07

  let to_signal t = Signal.of_int ~width (to_int t)
end

module Cond = struct
  let width = 4
  type t =
    | ALWAYS     (* 0x00: Unconditional execution *)
    | Z          (* 0x01: Zero flag set (Result is 0) *)
    | NZ         (* 0x02: Not Zero flag (Result != 0) *)
    | C          (* 0x03: Carry/Borrow flag set *)
    | NC         (* 0x04: No Carry/Borrow flag *)
    | X_DEC      (* 0x05: Decrement X register, true if X != 0 before decrement *)
    | Y_DEC      (* 0x06: Decrement Y register, true if Y != 0 before decrement *)
    | PIN        (* 0x07: Selected PIN state is High (1) *)
    | NPIN       (* 0x08: Selected PIN state is Low (0) *)
    | OSRE       (* 0x09: Output Shift Register Empty *)
    | RXF        (* 0x0A: Receive FIFO Full *)
    | TXE        (* 0x0B: Transmit FIFO Empty *)
    | SERBUSY    (* 0x0C: Serial bit-streamer (.SER) is busy shifting *)
    | T          (* 0x0D: Timeout flag set (last WAIT timed out) *)
    | EVT        (* 0x0E: Selected inter-lane event flag is active *)
    | CRCOK      (* 0x0F: CRC check passed *)
  [@@deriving sexp_of, compare, equal, enumerate]

  let to_int = function
    | ALWAYS     -> 0x00
    | Z          -> 0x01
    | NZ         -> 0x02
    | C          -> 0x03
    | NC         -> 0x04
    | X_DEC      -> 0x05
    | Y_DEC      -> 0x06
    | PIN        -> 0x07
    | NPIN       -> 0x08
    | OSRE       -> 0x09
    | RXF        -> 0x0A
    | TXE        -> 0x0B
    | SERBUSY    -> 0x0C
    | T          -> 0x0D
    | EVT        -> 0x0E
    | CRCOK      -> 0x0F

  let to_signal t = Signal.of_int ~width (to_int t)
end

module Wait_mode = struct
  let width = 3
  type t =
    | PIN1       (* 0x00: Wait on single pin srcA for pol (0=LOW, 1=HIGH, 2=RISE, 3=FALL) *)
    | PIN2       (* 0x01: Wait on 2-pin condition (pol: 0=I2C_START, 1=I2C_STOP, 2=USB_SE0, 3=USB_DIFF) *)
    | MASK4      (* 0x02: Wait for 4-pin masked match: (pins[in_base+:4] & srcB) == srcA *)
    | SYNC8      (* 0x03: Shift incoming bits into ISR until ISR[7:0] == {srcB, srcA} *)
    | INTERNAL   (* 0x04: Internal wait (srcA[1:0]: 0=TIME, 1=EVT with auto-clear if pol[0]=1, 2=SER, 3=FIFO) *)
  [@@deriving sexp_of, compare, equal, enumerate]

  let to_int = function
    | PIN1       -> 0x00
    | PIN2       -> 0x01
    | MASK4      -> 0x02
    | SYNC8      -> 0x03
    | INTERNAL   -> 0x04

  let to_signal t = Signal.of_int ~width (to_int t)
end

module Mov_op = struct
  let width = 2
  type t =
    | NONE       (* 0x00: Normal copy: dst <= src *)
    | INV        (* 0x01: Bitwise invert: dst <= ~src *)
    | BREV       (* 0x02: 16-bit bit-reverse: dst <= bitrev16(src) *)
    | BSWAP      (* 0x03: Byte swap: dst <= {src[7:0], src[15:8]} *)
  [@@deriving sexp_of, compare, equal, enumerate]

  let to_int = function
    | NONE       -> 0x00
    | INV        -> 0x01
    | BREV       -> 0x02
    | BSWAP      -> 0x03

  let to_signal t = Signal.of_int ~width (to_int t)
end

module Bit_op = struct
  let width = 2
  type t =
    | BSET       (* 0x00: Set bit: rd <= rs | (1 << bit_idx) *)
    | BCLR       (* 0x01: Clear bit: rd <= rs & ~(1 << bit_idx) *)
    | BTGL       (* 0x02: Toggle bit: rd <= rs ^ (1 << bit_idx) *)
    | BTST       (* 0x03: Test bit: Z <= ((rs >> bit_idx) & 1) == 0 *)
  [@@deriving sexp_of, compare, equal, enumerate]

  let to_int = function
    | BSET       -> 0x00
    | BCLR       -> 0x01
    | BTGL       -> 0x02
    | BTST       -> 0x03

  let to_signal t = Signal.of_int ~width (to_int t)
end

module Out_dst = struct
  let width = 4
  type t =
    | PINS       (* 0x00: Drive mapped output pins *)
    | PINDIRS    (* 0x01: Drive mapped output enables *)
    | PC         (* 0x02: Shift cnt bits into low bits of PC *)
    | NULL       (* 0x03: Discard cnt bits from OSR *)
    | ISR        (* 0x04: Loopback cnt bits from OSR into ISR *)
    | LFSR       (* 0x05: Stream bits from 32-bit LFSR/CRC generator (60 Mbps PRBS BERT mode) *)
    | PIPE       (* 0x06: Zero-copy cut-through pipe into Lane (N+1) OSR *)
  [@@deriving sexp_of, compare, equal, enumerate]

  let to_int = function
    | PINS       -> 0x00
    | PINDIRS    -> 0x01
    | PC         -> 0x02
    | NULL       -> 0x03
    | ISR        -> 0x04
    | LFSR       -> 0x05
    | PIPE       -> 0x06

  let to_signal t = Signal.of_int ~width (to_int t)
end

module Out_op = struct
  let width = 2
  type t =
    | NORMAL     (* 0x00: Normal shift *)
    | AUTOPULL   (* 0x01: Auto-pull next 16-bit word from TX FIFO when OSR empties *)
    | INVERT     (* 0x02: Bitwise invert driven pin values *)
    | PULSE      (* 0x03: 1-clock (16.67 ns) glitch/crowbar pulse at TCMP then snap back *)
  [@@deriving sexp_of, compare, equal, enumerate]

  let to_int = function
    | NORMAL     -> 0x00
    | AUTOPULL   -> 0x01
    | INVERT     -> 0x02
    | PULSE      -> 0x03

  let to_signal t = Signal.of_int ~width (to_int t)
end

module In_src = struct
  let width = 4
  type t =
    | PINS       (* 0x00: Sample mapped input pins *)
    | NULL       (* 0x01: Shift cnt zeros into ISR *)
    | ONES       (* 0x02: Shift cnt ones into ISR *)
    | OSR        (* 0x03: Loopback cnt bits from OSR into ISR *)
    | TSTAMP     (* 0x04: Shift low cnt bits of TSTAMP into ISR *)
  [@@deriving sexp_of, compare, equal, enumerate]

  let to_int = function
    | PINS       -> 0x00
    | NULL       -> 0x01
    | ONES       -> 0x02
    | OSR        -> 0x03
    | TSTAMP     -> 0x04

  let to_signal t = Signal.of_int ~width (to_int t)
end

module In_op = struct
  let width = 2
  type t =
    | NORMAL     (* 0x00: Normal shift into ISR *)
    | AUTOPUSH   (* 0x01: Auto-push ISR to RX FIFO when 16 bits have been shifted in *)
    | INVERT     (* 0x02: Bitwise invert sampled pin values *)
  [@@deriving sexp_of, compare, equal, enumerate]

  let to_int = function
    | NORMAL     -> 0x00
    | AUTOPUSH   -> 0x01
    | INVERT     -> 0x02

  let to_signal t = Signal.of_int ~width (to_int t)
end

module Link_op = struct
  let width = 4
  type t =
    | CRC_RST    (* 0x00: Reset 32-bit CRC accumulator (0xFFFFFFFF if cnt[0]=0 else 0x00000000) *)
    | CRC_REG    (* 0x01: Feed cnt bits from GPR R[reg_sel] into CRC *)
    | CRC_OSR    (* 0x02: Feed cnt bits from OSR into CRC *)
    | CRC_ISR    (* 0x03: Feed cnt bits from ISR into CRC *)
    | CRC_CHK    (* 0x04: Compare CRC against CRCCHK (or Ethernet 0xDEBB20E3) and update Z/CRCOK *)
    | STUFF_RST  (* 0x05: Reset bit-stuffer / destuffer consecutive-bit counter *)
    | CDR_RST    (* 0x06: Reset DPLL clock-data recovery phase tracker *)
  [@@deriving sexp_of, compare, equal, enumerate]

  let to_int = function
    | CRC_RST    -> 0x00
    | CRC_REG    -> 0x01
    | CRC_OSR    -> 0x02
    | CRC_ISR    -> 0x03
    | CRC_CHK    -> 0x04
    | STUFF_RST  -> 0x05
    | CDR_RST    -> 0x06

  let to_signal t = Signal.of_int ~width (to_int t)
end

module Alu_op = struct
  let width = 4
  type t =
    | ADD        (* 0x00: Add A + B *)
    | SUB        (* 0x01: C = borrow (A < B) *)
    | ADC        (* 0x02: Add A + B + C *)
    | SBC        (* 0x03: C = borrow *)
    | AND        (* 0x04: Bitwise AND *)
    | OR         (* 0x05: Bitwise OR *)
    | XOR        (* 0x06: Bitwise exclusive OR *)
    | SHL        (* 0x07: Shift Left Logical, zero fill LSB *)
    | SHR        (* 0x08: Shift Right Logical, zero fill MSB *)
    | ASR        (* 0x09: Arithmetic Shift Right, sign extend *)
    | ROL        (* 0x0A: Rotate Left *)
    | ROR        (* 0x0B: Rotate Right *)
    | CMP        (* 0x0C: Subtract, updates Z/C only *)
    | TST        (* 0x0D: AND, updates Z only *)
    | PAR        (* 0x0E: Calculate parity *)
    | BREV8      (* 0x0F: Reverse 8 bits *)
  [@@deriving sexp_of, compare, equal, enumerate]

  let to_int = function
    | ADD        -> 0x00
    | SUB        -> 0x01
    | ADC        -> 0x02
    | SBC        -> 0x03
    | AND        -> 0x04
    | OR         -> 0x05
    | XOR        -> 0x06
    | SHL        -> 0x07
    | SHR        -> 0x08
    | ASR        -> 0x09
    | ROL        -> 0x0A
    | ROR        -> 0x0B
    | CMP        -> 0x0C
    | TST        -> 0x0D
    | PAR        -> 0x0E
    | BREV8      -> 0x0F

  let to_signal t = Signal.of_int ~width (to_int t)
end

module Host_cmd = struct
  let width = 8
  type t =
    | READ_ID    (* 0x00: Read 8-byte ASCII Silicon ID ('ChronIO\0') *)
    | WRITE_IMEM (* 0x01: Write 32-bit instruction word to IMEM[addr10] (when lanes halted) *)
    | READ_IMEM  (* 0x02: Read 32-bit instruction word from IMEM[addr10] *)
    | LANE_CTRL  (* 0x03: Enable, halt, single-step, or reset lanes [3:0] *)
    | PUSH_TX_FIFO (* 0x04: Push 16-bit word into selected lane's TX FIFO *)
    | POP_RX_FIFO (* 0x05: Pop 16-bit word from selected lane's RX FIFO *)
    | READ_STATUS (* 0x06: Read lane STATUS registers & FIFO levels *)
    | DBG_RW     (* 0x07: Debug read/write lane PC, GPRs, or breakpoint *)
    | RUN_BIST   (* 0xFF: Run on-chip 1024x32 SRAM March-C self-test and return pass bit *)
  [@@deriving sexp_of, compare, equal, enumerate]

  let to_int = function
    | READ_ID    -> 0x00
    | WRITE_IMEM -> 0x01
    | READ_IMEM  -> 0x02
    | LANE_CTRL  -> 0x03
    | PUSH_TX_FIFO -> 0x04
    | POP_RX_FIFO -> 0x05
    | READ_STATUS -> 0x06
    | DBG_RW     -> 0x07
    | RUN_BIST   -> 0xFF

  let to_signal t = Signal.of_int ~width (to_int t)
end

module Sfr = struct
  let width = 5
  type t =
    | R0         (* 0x00: GPR 0 *)
    | R1         (* 0x01: GPR 1 *)
    | R2         (* 0x02: GPR 2 *)
    | R3         (* 0x03: GPR 3 *)
    | R4         (* 0x04: GPR 4 *)
    | R5         (* 0x05: GPR 5 *)
    | X          (* 0x06: GPR 6 / Loop counter X *)
    | Y          (* 0x07: GPR 7 / Loop counter Y *)
    | OSR        (* 0x08: Output Shift Register (Data out) *)
    | ISR        (* 0x09: Input Shift Register (Data in) *)
    | PINS       (* 0x0A: Read returns {bidir_in[7:0], inputs[7:0]}; Write drives {bidir_out[7:0], outputs[15:8]} *)
    | PINDIRS    (* 0x0B: Bits [7:0]: 0=Input, 1=Output for bidir [23:16]. Bits [15:8]: Open-Drain mask for bidir [23:16]. *)
    | TIME       (* 0x0C: Global free-running system timer *)
    | TCMP       (* 0x0D: Target timestamp; auto-increments by TPER on .AT *)
    | TSTAMP     (* 0x0E: Hardware captured edge time *)
    | TMO        (* 0x0F: Reload value in 4-clock lane slots *)
    | FIFO       (* 0x10: Read pops TX FIFO, Write pushes RX FIFO *)
    | CRCL       (* 0x11: CRC Current Value / Result (Low 16-bit) *)
    | CRCH       (* 0x12: CRC Current Value / Result (High 16-bit) *)
    | POLYL      (* 0x13: CRC Polynomial (Low 16-bit) *)
    | POLYH      (* 0x14: CRC Polynomial (High 16-bit) *)
    | SERDIV     (* 0x15: Bit-stream clock divider for .SER mode on OUT/IN/XCHG *)
    | SERCFG     (* 0x16: Bit[0]=CPOL, Bit[1]=CPHA, Bit[2]=MSB_First, Bit[3]=Ext_Clk, Bits[7:4]=Clk_Pin *)
    | LCCFG      (* 0x17: Bits[2:0]: 0=Raw, 1=NRZI, 2=Manchester. Bit[3]=Bit-Stuff En. Bit[4]=DPLL En. Bit[5]=CRC32 Residue Mode. Bit[6]=Stuff Mode (0=USB 6-ones, 1=CAN 5-identical). Bit[7]=DIFF_EN (zero-skew differential D+/D- pair on out_base & out_base+1). *)
    | STATUS     (* 0x18: Bit[0]=Z, Bit[1]=C, Bit[2]=T, Bit[3]=LATE, Bit[4]=SERBUSY, Bit[5]=CRCOK, Bits[10:8]=TX_LVL, Bits[14:12]=RX_LVL *)
    | EVT        (* 0x19: Event Flags (Interrupts/Triggers) *)
    | TPER       (* 0x1A: Time period auto-added to TCMP *)
    | CRCCHK     (* 0x1B: Target CRC residue (HW handles 32-bit Ethernet const natively) *)
    | LANEID     (* 0x1C: Reads 0-3. Defines which of the 4 concurrent state machine lanes is executing. *)
    | PINCFG0    (* 0x1D: Bits[3:0]=out_base, Bits[7:4]=in_base, Bits[11:8]=set_base, Bits[15:12]=sideset_base *)
    | PINCFG1    (* 0x1E: Bits[3:0]=out_cnt, Bits[7:4]=set_cnt, Bits[9:8]=sideset_cnt, Bit[10]=sideset_opt (MSB enables), Bit[11]=open_drain, Bits[15:13]=evt_sel *)
    | NULL       (* 0x1F: Bit bucket: reads as 0, writes are ignored *)
  [@@deriving sexp_of, compare, equal, enumerate]

  let to_int = function
    | R0         -> 0x00
    | R1         -> 0x01
    | R2         -> 0x02
    | R3         -> 0x03
    | R4         -> 0x04
    | R5         -> 0x05
    | X          -> 0x06
    | Y          -> 0x07
    | OSR        -> 0x08
    | ISR        -> 0x09
    | PINS       -> 0x0A
    | PINDIRS    -> 0x0B
    | TIME       -> 0x0C
    | TCMP       -> 0x0D
    | TSTAMP     -> 0x0E
    | TMO        -> 0x0F
    | FIFO       -> 0x10
    | CRCL       -> 0x11
    | CRCH       -> 0x12
    | POLYL      -> 0x13
    | POLYH      -> 0x14
    | SERDIV     -> 0x15
    | SERCFG     -> 0x16
    | LCCFG      -> 0x17
    | STATUS     -> 0x18
    | EVT        -> 0x19
    | TPER       -> 0x1A
    | CRCCHK     -> 0x1B
    | LANEID     -> 0x1C
    | PINCFG0    -> 0x1D
    | PINCFG1    -> 0x1E
    | NULL       -> 0x1F

  let gpr_index = function
    | R0         -> 0
    | R1         -> 1
    | R2         -> 2
    | R3         -> 3
    | R4         -> 4
    | R5         -> 5
    | X          -> 6
    | Y          -> 7
    | _ -> failwith "Target register is an SFR, not a 3-bit GPR (R0..R5, X, Y)"

  let to_signal t = Signal.of_int ~width (to_int t)
end

(* Encode 4-bit count field (1..16 where 0 encodes 16) *)
let encode_cnt4 (n : int) : int =
  assert (n >= 1 && n <= 16);
  if n = 16 then 0 else n

(* Pack a 32-bit ChronIO instruction word from opcode, delay, sideset, operand *)
let pack_instr ~(opcode : Opcode.t) ?(delay = 0) ?(sideset = 0) (operand : int) : int =
  assert (delay >= 0 && delay < 32);
  assert (sideset >= 0 && sideset < 8);
  assert (operand >= 0 && operand < (1 lsl 19));
  ((Opcode.to_int opcode) lsl 27)
  lor (delay lsl 22)
  lor (sideset lsl 19)
  lor (operand land 0x7FFFF)
