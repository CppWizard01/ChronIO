"""
AUTO-GENERATED FROM isa.yaml BY scripts/gen_isa.py — DO NOT EDIT MANUALLY
"""

INSTR_WIDTH = 32
DATA_WIDTH = 16
PC_WIDTH = 10
NUM_LANES = 4

OPCODES = {'SYS': 0, 'JMP': 1, 'CALL': 2, 'RET': 3, 'WAIT': 4, 'OUT': 5, 'IN': 6, 'SET': 7, 'MOV': 8, 'PUSH': 9, 'PULL': 10, 'LDI': 11, 'ALU': 12, 'BIT': 13, 'LD': 14, 'ST': 15, 'LINK': 16, 'XCHG': 17, 'LOOP': 18, 'JTBL': 19}
OPCODE_NAMES = {v: k for k, v in OPCODES.items()}
OPCODE_FIELDS = {'SYS': [('sub', 18, 15, 4), ('arg', 14, 0, 15)], 'JMP': [('cond', 18, 15, 4), ('pin_sel', 14, 10, 5), ('addr', 9, 0, 10)], 'CALL': [('rsvd', 18, 10, 9), ('addr', 9, 0, 10)], 'RET': [('rsvd', 18, 0, 19)], 'WAIT': [('mode', 18, 16, 3), ('pol', 15, 14, 2), ('srcA', 13, 10, 4), ('srcB', 9, 6, 4), ('tmo_en', 5, 5, 1), ('sync_tcmp', 4, 4, 1), ('rsvd', 3, 0, 4)], 'OUT': [('at', 18, 18, 1), ('ph', 17, 16, 2), ('dst', 15, 12, 4), ('cnt', 11, 8, 4), ('op', 7, 6, 2), ('ser', 5, 5, 1), ('rsvd', 4, 0, 5)], 'IN': [('at', 18, 18, 1), ('ph', 17, 16, 2), ('src', 15, 12, 4), ('cnt', 11, 8, 4), ('op', 7, 6, 2), ('ser', 5, 5, 1), ('rsvd2', 4, 0, 5)], 'SET': [('at', 18, 18, 1), ('ph', 17, 16, 2), ('dir', 15, 15, 1), ('hi', 14, 14, 1), ('rsvd', 13, 8, 6), ('imm8', 7, 0, 8)], 'MOV': [('dst', 18, 14, 5), ('src', 13, 9, 5), ('op', 8, 7, 2), ('rsvd', 6, 0, 7)], 'PUSH': [('blk', 18, 18, 1), ('iffull', 17, 17, 1), ('rsvd', 16, 0, 17)], 'PULL': [('blk', 18, 18, 1), ('ifempty', 17, 17, 1), ('rsvd', 16, 0, 17)], 'LDI': [('rd', 18, 16, 3), ('imm16', 15, 0, 16)], 'ALU': [('fn', 18, 15, 4), ('rd', 14, 12, 3), ('rs', 11, 9, 3), ('imm_en', 8, 8, 1), ('rt_imm8', 7, 0, 8)], 'BIT': [('fn', 18, 17, 2), ('rd', 16, 14, 3), ('rs', 13, 11, 3), ('rsvd', 10, 4, 7), ('bit_idx', 3, 0, 4)], 'LD': [('rd', 18, 16, 3), ('rs', 15, 13, 3), ('post_inc', 12, 12, 1), ('rsvd', 11, 8, 4), ('imm8', 7, 0, 8)], 'ST': [('rt', 18, 16, 3), ('rs', 15, 13, 3), ('post_inc', 12, 12, 1), ('rsvd', 11, 8, 4), ('imm8', 7, 0, 8)], 'LINK': [('fn', 18, 15, 4), ('reg_sel', 14, 12, 3), ('cnt', 11, 8, 4), ('rsvd', 7, 0, 8)], 'XCHG': [('at', 18, 18, 1), ('ph', 17, 16, 2), ('rsvd', 15, 12, 4), ('cnt', 11, 8, 4), ('rsvd2', 7, 6, 2), ('ser', 5, 5, 1), ('rsvd3', 4, 0, 5)], 'LOOP': [('use_X', 18, 18, 1), ('count', 17, 14, 4), ('len', 13, 10, 4), ('rsvd', 9, 0, 10)], 'JTBL': [('src', 18, 14, 5), ('mask', 13, 10, 4), ('rsvd', 9, 0, 10)]}

SYS_OPS = {'NOP': 0, 'HALT': 1, 'IRQ': 2, 'SIG': 3, 'CLR': 4, 'TRIG': 5, 'BRK': 6, 'SYNC': 7}
COND_CODES = {'ALWAYS': 0, 'Z': 1, 'NZ': 2, 'C': 3, 'NC': 4, 'X_DEC': 5, 'Y_DEC': 6, 'PIN': 7, 'NPIN': 8, 'OSRE': 9, 'RXF': 10, 'TXE': 11, 'SERBUSY': 12, 'T': 13, 'EVT': 14, 'CRCOK': 15}
WAIT_MODES = {'PIN1': 0, 'PIN2': 1, 'MASK4': 2, 'SYNC8': 3, 'INTERNAL': 4}
MOV_OPS = {'NONE': 0, 'INV': 1, 'BREV': 2, 'BSWAP': 3}
BIT_OPS = {'BSET': 0, 'BCLR': 1, 'BTGL': 2, 'BTST': 3}
OUT_DSTS = {'PINS': 0, 'PINDIRS': 1, 'PC': 2, 'NULL': 3, 'ISR': 4, 'LFSR': 5, 'PIPE': 6}
OUT_OPS = {'NORMAL': 0, 'AUTOPULL': 1, 'INVERT': 2, 'PULSE': 3}
IN_SRCS = {'PINS': 0, 'NULL': 1, 'ONES': 2, 'OSR': 3, 'TSTAMP': 4}
IN_OPS = {'NORMAL': 0, 'AUTOPUSH': 1, 'INVERT': 2}
LINK_OPS = {'CRC_RST': 0, 'CRC_REG': 1, 'CRC_OSR': 2, 'CRC_ISR': 3, 'CRC_CHK': 4, 'STUFF_RST': 5, 'CDR_RST': 6}
ALU_OPS = {'ADD': 0, 'SUB': 1, 'ADC': 2, 'SBC': 3, 'AND': 4, 'OR': 5, 'XOR': 6, 'SHL': 7, 'SHR': 8, 'ASR': 9, 'ROL': 10, 'ROR': 11, 'CMP': 12, 'TST': 13, 'PAR': 14, 'BREV8': 15}
HOST_SPI_CMDS = {'READ_ID': 0, 'WRITE_IMEM': 1, 'READ_IMEM': 2, 'LANE_CTRL': 3, 'PUSH_TX_FIFO': 4, 'POP_RX_FIFO': 5, 'READ_STATUS': 6, 'DBG_RW': 7, 'RUN_BIST': 255}
SFRS = {'R0': 0, 'R1': 1, 'R2': 2, 'R3': 3, 'R4': 4, 'R5': 5, 'R6': 6, 'R7': 7, 'X': 6, 'Y': 7, 'OSR': 8, 'ISR': 9, 'PINS': 10, 'PINDIRS': 11, 'TIME': 12, 'TCMP': 13, 'TSTAMP': 14, 'TMO': 15, 'FIFO': 16, 'CRCL': 17, 'CRCH': 18, 'POLYL': 19, 'POLYH': 20, 'SERDIV': 21, 'SERCFG': 22, 'LCCFG': 23, 'STATUS': 24, 'EVT': 25, 'TPER': 26, 'CRCCHK': 27, 'LANEID': 28, 'PINCFG0': 29, 'PINCFG1': 30, 'NULL': 31}


def encode_cnt4(n: int) -> int:
    """Encode 4-bit count field (1..16 where 0 encodes 16)."""
    assert 1 <= n <= 16
    return 0 if n == 16 else n


def pack_instr(opcode: int, operand: int, delay: int = 0, sideset: int = 0) -> int:
    """Pack a 32-bit ChronIO instruction word."""
    assert 0 <= opcode < 32
    assert 0 <= delay < 32
    assert 0 <= sideset < 8
    assert 0 <= operand < (1 << 19)
    return ((opcode & 0x1F) << 27) | ((delay & 0x1F) << 22) | ((sideset & 0x7) << 19) | (operand & 0x7FFFF)


def unpack_instr(word: int) -> dict:
    """Unpack top-level fields of a 32-bit ChronIO instruction word."""
    return {
        "opcode": (word >> 27) & 0x1F,
        "delay": (word >> 22) & 0x1F,
        "sideset": (word >> 19) & 0x7,
        "operand": word & 0x7FFFF,
    }
