from __future__ import annotations
import zlib

from verification.coverage import functional_cov as fcov

# --- Shared Spec Helpers ---

def _crc16_reflected(word: int, poly: int, init: int = 0xFFFF, invert_out: bool = False) -> int:
    """16-bit reflected CRC over one 16-bit LSB-first word."""
    c = init & 0xFFFF
    for k in range(16):
        fb = (c ^ (word >> k)) & 1
        c = (c >> 1) ^ (poly if fb else 0)
    return (c ^ 0xFFFF) if invert_out else c


def crc32_ieee_fcs(words: list[int]) -> int:
    """Standard IEEE 802.3 CRC-32 FCS over little-endian 16-bit words."""
    raw = b"".join(w.to_bytes(2, "little") for w in words)
    return zlib.crc32(raw) & 0xFFFFFFFF


# --- Spec-Level Golden Models ---

def golden_read_id() -> dict:
    return {"id": b"ChronIO\x00"}


def golden_uart(tx_bytes: list[int], tper: int) -> dict:
    return {
        "rx": list(tx_bytes),
        "edge_offsets": [k * tper for k in range(10)],
    }


def golden_spi(ctrl_tx: list[int], targ_tx: list[int], mode: int) -> dict:
    _ = mode
    return {
        "bfm_rx": list(ctrl_tx),
        "ctrl_rx": list(targ_tx),
        "tgt_rx": list(ctrl_tx),
    }


def golden_i2c(tx_bytes: list[int], tper: int) -> dict:
    return {
        "tgt_rx": list(tx_bytes),
        "acks": [0] * len(tx_bytes),
        "scl_periods": [3 * tper] * 7,
    }


def golden_usb_ls(payload: int) -> dict:
    return {
        "hdr": 0xC380,  # SYNC (0x80) + DATA0 PID (0xC3), LSB-first
        "payload": payload,
        "fcs": _crc16_reflected(payload, 0xA001, init=0xFFFF, invert_out=True),
        "crc_ok": 1,
        "se0_marker": 0x005E,
        "saw_se0": True,
        "diff_ok": True,
    }


def golden_ethernet(data_words: list[int]) -> dict:
    fcs = crc32_ieee_fcs(data_words)
    return {
        "frame": list(data_words) + [fcs & 0xFFFF, (fcs >> 16) & 0xFFFF],
        "crc_ok": 1,
        "widths_ok": True,
    }


def golden_jtag(ir: int, idcode: int) -> dict:
    return {
        "ir": ir & 0xF,
        "idcode": idcode & 0xFFFFFFFF,
    }


def golden_swd(cmd_nibble: int, dpidr: int) -> dict:
    cmd = cmd_nibble & 0xF
    parity = bin(cmd).count("1") & 1
    req_header = 0x81 | (cmd << 1) | (parity << 5)
    return {
        "req_header": req_header,
        "ack": 0b001,
        "dpidr": dpidr & 0xFFFFFFFF,
        "par_ok": 1,
    }


def golden_ps2(frames: list[tuple[int, bool]]) -> dict:
    return {
        "words": [((0 if bad else 1) << 8) | (byte & 0xFF) for byte, bad in frames],
    }


def golden_can(payload: int) -> dict:
    return {
        "payload": payload,
        "crc": _crc16_reflected(payload, 0x4599, init=0xFFFF, invert_out=False),
        "crc_ok": 1,
        "stuff_ok": True,
    }


def golden_usart(tx_bytes: list[int]) -> dict:
    return {"rx": list(tx_bytes)}


def golden_i2s(left: list[int], right: list[int]) -> dict:
    return {"left": list(left), "right": list(right)}


def golden_ws2818(grb_bytes: tuple[int, int, int], tper: int = 25) -> dict:
    g, r, b = grb_bytes
    return {
        "pixel": (g << 16) | (r << 8) | b,
        "pulse_widths": [tper, 2 * tper],
        "bit_periods_ok": True,
        "late": 0,
    }


def golden_usb_fs(payload: int) -> dict:
    return golden_usb_ls(payload)


def golden_nes(states: list[int]) -> dict:
    return {"buttons": list(states)}


def golden_concurrent(
    uart_tx: list[int],
    uart_tper: int,
    eth_data: list[int],
    spi_tx: list[int],
    spi_miso: list[int],
    i2c_tx: list[int],
) -> dict:
    fcs = crc32_ieee_fcs(eth_data)
    return {
        "uart_rx": list(uart_tx),
        "uart_offsets": [k * uart_tper for k in range(8)],
        "uart_late": 0,
        "eth_frame": list(eth_data) + [fcs & 0xFFFF, (fcs >> 16) & 0xFFFF],
        "eth_widths_ok": True,
        "spi_bfm_rx": list(spi_tx),
        "spi_ctrl_rx": list(spi_miso),
        "i2c_rx": list(i2c_tx),
        "i2c_acks": [0] * len(i2c_tx),
        "i2c_late": 0,
    }


# --- Compare & Display ---

def compare_and_report(log, name: str, expected: dict, actual: dict, detail: str = "") -> None:
    """Compare DUT actual outputs against golden expected values and log a summary line."""
    for key, exp_val in expected.items():
        if key not in actual:
            raise AssertionError(f"[FAIL] {name} | missing key {key!r} in actual output")
        got_val = actual[key]
        if got_val != exp_val:
            raise AssertionError(f"[FAIL] {name} | {key}: got {got_val!r} != expected {exp_val!r}")
    suffix = f" | {detail}" if detail else ""
    log.info(f"[PASS] {name:<32s}{suffix}")
    if "10BASE-T" in name:
        fcov.record_cross("stream_x_crc_auto_x_manchester")
    elif "CAN" in name:
        fcov.record_cross("stream_x_crc_auto_x_can5")
    elif "USB" in name:
        fcov.record_cross("stream_x_crc_auto_x_usb6")
    elif "4-Lane Concurrent" in name:
        fcov.record_cross("concurrent_4lane_x_late0")
        fcov.record_corner("late_0")
    elif "WS2818" in name:
        fcov.record_corner("late_0")
