#!/usr/bin/env python3
"""Generate and verify verification/results.json, docs/RESULTS.md, and the README summary."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sw.chio_timing import analyze_file

RESULTS_JSON = ROOT / "verification" / "results.json"
RESULTS_MD = ROOT / "docs" / "RESULTS.md"
README_MD = ROOT / "README.md"
COMMIT_JSON = ROOT / "verification" / "drand" / "commitment.json"
RTL_FILE = ROOT / "src" / "project.v"

BEGIN_MARK = "<!-- BEGIN:RESULTS_SUMMARY -->"
END_MARK = "<!-- END:RESULTS_SUMMARY -->"

@dataclass(frozen=True)
class ProtocolSpec:
    id: str
    name: str
    family: str
    files: tuple[str, ...]
    checker: str  # "sigrok" | "ref" | "sigrok + ref"
    independent_sigrok: bool
    blind: bool
    rate: str
    tests: tuple[str, ...]
    note: str = ""
    is_protocol: bool = True

REGISTRY: tuple[ProtocolSpec, ...] = (
    ProtocolSpec("uart", "UART", "serial", ("sw/protocols/serial/uart.chio",), "sigrok", True, False, "115.2k / 1 Mbaud", ("test_uart_115200", "test_sigrok_uart_115200", "test_uart_1mbaud", "test_sigrok_uart_1mbaud")),
    ProtocolSpec("spi", "SPI (Modes 0-3)", "serial", ("sw/protocols/serial/spi0.chio", "sw/protocols/serial/spi1.chio", "sw/protocols/serial/spi2.chio", "sw/protocols/serial/spi3.chio"), "sigrok", True, False, "Modes 0-3 Ctrl+Tgt", ("test_spi_ctrl_and_target/mode=0", "test_spi_ctrl_and_target/mode=1", "test_spi_ctrl_and_target/mode=2", "test_spi_ctrl_and_target/mode=3", "test_sigrok_spi_modes/mode=0", "test_sigrok_spi_modes/mode=1", "test_sigrok_spi_modes/mode=2", "test_sigrok_spi_modes/mode=3")),
    ProtocolSpec("i2c", "I2C", "serial", ("sw/protocols/serial/i2c.chio",), "sigrok", True, False, "100 / 400 kHz", ("test_i2c_400khz_ctrl_and_target", "test_sigrok_i2c_400khz", "test_i2c_100khz_ctrl_and_target")),
    ProtocolSpec("usart", "USART", "serial", ("sw/protocols/serial/usart.chio",), "ref", False, False, "Synchronous UART", ("test_usart",)),
    ProtocolSpec("qspi", "Quad SPI", "serial", ("sw/protocols/serial/qspi.chio",), "ref", False, False, "Fast Read 0xEB", ("test_qspi",)),
    ProtocolSpec("i3c_sdr", "MIPI I3C SDR", "serial", ("sw/protocols/serial/i3c_sdr.chio",), "ref", False, False, "250k OD -> 937.5k PP", ("test_i3c_sdr",)),
    ProtocolSpec("iso7816", "ISO/IEC 7816-3", "serial", ("sw/protocols/serial/iso7816.chio",), "ref", False, False, "1.875 MHz CLK + T=0", ("test_iso7816",)),
    ProtocolSpec("microwire", "Microwire", "serial", ("sw/protocols/serial/microwire.chio",), "sigrok", True, False, "3-wire EEPROM", ("test_pool_microwire",)),
    ProtocolSpec("mdio", "MDIO Clause 22", "serial", ("sw/protocols/serial/mdio.chio",), "sigrok", True, False, "PHY management", ("test_pool_mdio",)),
    ProtocolSpec("midi", "MIDI", "serial", ("sw/protocols/serial/midi.chio",), "sigrok", True, False, "31.25 kbaud", ("test_pool_midi",)),
    ProtocolSpec("dmx512", "DMX512", "serial", ("sw/protocols/serial/dmx512.chio",), "sigrok", True, False, "250 kbaud", ("test_pool_dmx512",)),
    ProtocolSpec("ssi32", "Bosch SSI32", "serial", ("sw/protocols/serial/ssi32.chio",), "sigrok", True, False, "SPI-framed CTRL/ACK", ("test_pool_ssi32",)),
    ProtocolSpec("sd_spi", "SD Card (SPI)", "serial", ("sw/protocols/serial/sd_spi.chio",), "sigrok", True, False, "CMD0 / CMD8 SPI", ("test_ext_sd_spi",)),
    ProtocolSpec("sd_bus", "SD Card (SD Bus)", "serial", ("sw/protocols/serial/sd_bus.chio",), "sigrok", True, False, "CMD0 / CMD8 + CRC-7", ("test_ext_sd_bus",)),
    ProtocolSpec("sdi12", "SDI-12", "serial", ("sw/protocols/serial/sdi12.chio",), "sigrok", True, False, "1200 baud inv 7E1", ("test_ext_sdi12",)),
    ProtocolSpec("bus8080", "Intel 8080", "serial", ("sw/protocols/serial/bus8080.chio",), "sigrok", True, False, "8-bit parallel strobe", ("test_ext_bus8080",)),
    ProtocolSpec("lpc", "Intel LPC", "serial", ("sw/protocols/serial/lpc.chio",), "sigrok", True, False, "4-bit LAD + TAR", ("test_ext_lpc",)),
    ProtocolSpec("usb_ls", "USB Low-Speed", "network", ("sw/protocols/network/usb_ls.chio",), "sigrok", True, False, "1.5 Mbps NRZI", ("test_usb_ls_1p5mbps", "test_sigrok_usb_ls_1p5mbps")),
    ProtocolSpec("usb_fs", "USB Full-Speed", "network", ("sw/protocols/network/usb_fs.chio",), "sigrok", True, False, "12 Mbps NRZI", ("test_usb_fs_12mbps", "test_sigrok_usb_fs_12mbps")),
    ProtocolSpec("ethernet", "10BASE-T Ethernet", "network", ("sw/protocols/network/ethernet.chio",), "ref", False, False, "10 Mbps Manchester", ("test_ethernet_10base_t_10mbps",)),
    ProtocolSpec("can", "CAN", "network", ("sw/protocols/network/can.chio",), "sigrok", True, False, "1 Mbps CAN 2.0A", ("test_can_1mbps", "test_sigrok_can_1mbps")),
    ProtocolSpec("can_fd", "CAN FD", "network", ("sw/protocols/network/can_fd.chio",), "sigrok", True, False, "500k -> 2M BRS", ("test_ext_can_fd",), "sigrok + ISO 11898-1 CRC-17"),
    ProtocolSpec("hdlc", "HDLC / PPP", "network", ("sw/protocols/network/hdlc.chio",), "ref", False, False, "5-ones stuff + CCITT", ("test_hdlc",)),
    ProtocolSpec("usb_pd", "USB Power Delivery", "network", ("sw/protocols/network/usb_pd.chio",), "sigrok", True, False, "300 kbps BMC + 4b5b", ("test_ext_usb_pd",)),
    ProtocolSpec("hdmi_cec", "HDMI-CEC", "network", ("sw/protocols/network/hdmi_cec.chio",), "sigrok", True, False, "Single-wire control", ("test_ext_hdmi_cec",)),
    ProtocolSpec("knx", "KNX TP1", "network", ("sw/protocols/network/knx.chio",), "ref", False, False, "2-lane contention", ("test_knx",)),
    ProtocolSpec("jtag", "JTAG TAP", "debug", ("sw/protocols/debug/jtag.chio",), "sigrok", True, False, "IEEE 1149.1", ("test_jtag", "test_sigrok_jtag")),
    ProtocolSpec("swd", "ARM SWD", "debug", ("sw/protocols/debug/swd.chio",), "sigrok", True, False, "Turnaround + PAR", ("test_swd", "test_sigrok_swd")),
    ProtocolSpec("swim", "STM8 SWIM", "debug", ("sw/protocols/debug/swim.chio",), "ref", False, False, "UM0470 single-wire", ("test_ext_swim",), "sigrok 0.5.3 swim/pd.py bug"),
    ProtocolSpec("updi", "AVR UPDI", "debug", ("sw/protocols/debug/updi.chio",), "sigrok", True, False, "115.2k 8E2 HW PAR", ("test_ext_updi",)),
    ProtocolSpec("ws2818", "WS2818 / WS2812B", "pulse", ("sw/protocols/pulse/ws2818.chio",), "sigrok", True, False, "800 kHz GRB LED", ("test_ws2818", "test_sigrok_ws2818")),
    ProtocolSpec("onewire_link", "1-Wire", "pulse", ("sw/protocols/pulse/onewire_link.chio",), "sigrok", True, False, "Reset + Skip ROM", ("test_pool_onewire",)),
    ProtocolSpec("ir_rc5", "IR RC-5", "pulse", ("sw/protocols/pulse/ir_rc5.chio",), "sigrok", True, False, "Bi-phase Manchester", ("test_pool_ir_rc5",)),
    ProtocolSpec("sirc", "Sony SIRC", "pulse", ("sw/protocols/pulse/sirc.chio",), "ref", False, False, "12-bit pulse-width IR", ("test_sirc",)),
    ProtocolSpec("em4100", "EM4100 RFID", "pulse", ("sw/protocols/pulse/em4100.chio",), "sigrok", True, False, "64-bit Manchester", ("test_ext_em4100",)),
    ProtocolSpec("iso14443a", "ISO 14443A", "pulse", ("sw/protocols/pulse/iso14443a.chio",), "sigrok", True, False, "106k Modified Miller", ("test_ext_iso14443a",)),
    ProtocolSpec("qi", "WPC Qi Wireless", "pulse", ("sw/protocols/pulse/qi.chio",), "sigrok", True, False, "Bi-phase mark", ("test_ext_qi",)),
    ProtocolSpec("morse", "Morse", "pulse", ("sw/protocols/pulse/morse.chio",), "sigrok", True, False, "Timed dit/dah", ("test_pool_morse",)),
    ProtocolSpec("pwm", "PWM", "pulse", ("sw/protocols/pulse/pwm.chio",), "sigrok", True, False, "100 kHz 20/50/80%", ("test_pool_pwm",)),
    ProtocolSpec("dcf77", "DCF77", "pulse", ("sw/protocols/pulse/dcf77.chio",), "sigrok", True, False, "Time-code PWM", ("test_ext_dcf77",), "1000x sim scale"),
    ProtocolSpec("dshot", "DShot300", "pulse", ("sw/protocols/pulse/dshot.chio",), "ref", False, False, "Digital ESC + CRC-4", ("test_dshot",)),
    ProtocolSpec("i2s", "I2S Stereo", "audio", ("sw/protocols/audio/i2s.chio",), "sigrok", True, False, "16-bit Philips I2S", ("test_i2s", "test_sigrok_i2s")),
    ProtocolSpec("tdm_audio", "TDM Audio", "audio", ("sw/protocols/audio/tdm_audio.chio",), "sigrok", True, False, "4-ch x 16-bit", ("test_pool_tdm_audio",)),
    ProtocolSpec("spdif", "S/PDIF", "audio", ("sw/protocols/audio/spdif.chio",), "sigrok", True, False, "Bi-phase mark B/W/M", ("test_pool_spdif",)),
    ProtocolSpec("ps2", "PS/2 Keyboard", "devices", ("sw/protocols/devices/ps2.chio",), "sigrok", True, False, "11-bit odd parity", ("test_ps2", "test_sigrok_ps2")),
    ProtocolSpec("nes", "NES Gamepad", "devices", ("sw/protocols/devices/nes.chio",), "sigrok", True, False, "Latch + shift", ("test_nes", "test_sigrok_nes")),
    ProtocolSpec("n64", "N64 Joybus", "devices", ("sw/protocols/devices/n64.chio",), "ref", False, False, "4 us bidirectional", ("test_n64",)),
    ProtocolSpec("adb", "Apple Desktop Bus", "devices", ("sw/protocols/devices/adb.chio",), "ref", False, False, "800 us Attn + reply", ("test_adb",)),
    ProtocolSpec("tm1637", "TM1637", "devices", ("sw/protocols/devices/tm1637.chio",), "ref", False, False, "2-wire LED + ACK", ("test_tm1637",)),
    ProtocolSpec("hd44780", "HD44780 LCD", "devices", ("sw/protocols/devices/hd44780.chio",), "sigrok", True, False, "8-bit parallel LCD", ("test_ext_hd44780",)),
    ProtocolSpec("am230x", "AM230x / DHT22", "devices", ("sw/protocols/devices/am230x.chio",), "sigrok", True, False, "Single-wire sensor", ("test_pool_am230x",)),
    ProtocolSpec("sent", "SAE J2716 SENT", "devices", ("sw/protocols/devices/sent.chio",), "ref", False, False, "Automotive nibbles", ("test_sent",)),
    ProtocolSpec("dcc", "NMRA DCC", "devices", ("sw/protocols/devices/dcc.chio",), "ref", False, False, "Railway packet", ("test_dcc",)),
    ProtocolSpec("xy2_100", "XY2-100", "devices", ("sw/protocols/devices/xy2_100.chio",), "ref", False, False, "2 MHz laser galvo", ("test_xy2_100",)),
    ProtocolSpec("biss_c", "BiSS-C", "devices", ("sw/protocols/devices/biss_c.chio",), "ref", False, False, "Encoder + inv CRC-6", ("test_biss_c",)),
    ProtocolSpec("mil1553", "MIL-STD-1553B", "devices", ("sw/protocols/devices/mil1553.chio",), "ref", False, False, "1 Mbps Manch II", ("test_mil1553",)),
    ProtocolSpec("arinc429", "ARINC 429", "devices", ("sw/protocols/devices/arinc429.chio",), "ref", False, False, "100 kbps bipolar RZ", ("test_arinc429",)),
    ProtocolSpec("maple_bus", "SEGA Maple Bus", "devices", ("sw/protocols/devices/maple_bus.chio",), "sigrok", True, False, "2-wire alt CLK/DATA", ("test_ext_maple_bus",)),
    ProtocolSpec("gpib", "IEEE-488 GPIB", "devices", ("sw/protocols/devices/gpib.chio",), "sigrok", True, False, "8-bit DIO + DAV/ATN/EOI", ("test_ext_gpib",)),
    ProtocolSpec("lin", "LIN 2.0", "drand", ("verification/drand/programs/lin.chio",), "sigrok", True, True, "19.2 kbaud", ("test_drand_lin",), "blind drand #35196645"),
    ProtocolSpec("ir_rc6", "IR RC-6", "drand", ("verification/drand/programs/ir_rc6.chio",), "sigrok", True, True, "t = 444.4 us", ("test_drand_ir_rc6",), "blind drand #35196645"),
    ProtocolSpec("dali", "DALI", "drand", ("verification/drand/programs/dali.chio",), "sigrok", True, True, "1,200 bps Manch", ("test_drand_dali",), "blind drand #35196645"),
    ProtocolSpec("graycode", "Graycode", "drand", ("verification/drand/programs/graycode.chio",), "sigrok", True, True, "1.0 us/edge", ("test_drand_graycode",), "blind drand #35196645"),
    ProtocolSpec("ir_nec", "IR NEC", "drand", ("verification/drand/programs/ir_nec.chio",), "sigrok", True, True, "0.5t = 281.25 us", ("test_drand_ir_nec",), "blind drand #35196645"),
    ProtocolSpec("wiegand", "Wiegand-26", "drand", ("verification/drand/programs/wiegand.chio",), "sigrok", True, True, "100 us / 500 us", ("test_drand_wiegand",), "blind drand #35196645 (sync 40)"),
    ProtocolSpec("modbus", "Modbus RTU", "drand", ("verification/drand/programs/modbus.chio",), "sigrok", True, True, "115.2k + HW CRC-16", ("test_drand_modbus",), "blind drand #35196645 (sync 24)"),
    ProtocolSpec("max7219", "MAX7219", "drand", ("verification/drand/programs/max7219.chio",), "sigrok", True, True, "16-bit SPI LED", ("test_drand_max7219",), "blind drand #35196645"),
    ProtocolSpec("concurrent", "4-Lane Concurrent", "concurrent", ("sw/protocols/concurrent.chio",), "sigrok + ref", False, False, "UART+ETH+SPI+I2C", ("test_concurrent_4_lanes", "test_sigrok_concurrent_4_lanes"), "4 lanes simultaneously, LATE=0", is_protocol=False),
)

def validate_registry() -> None:
    on_disk = sorted(
        p.relative_to(ROOT).as_posix()
        for p in list((ROOT / "sw" / "protocols").rglob("*.chio"))
        + list((ROOT / "verification" / "drand" / "programs").glob("*.chio"))
    )
    in_reg = sorted(f for spec in REGISTRY for f in spec.files)
    assert on_disk == in_reg, f"Registry file mismatch! missing={set(on_disk)-set(in_reg)} extra={set(in_reg)-set(on_disk)}"
    protos = [s for s in REGISTRY if s.is_protocol]
    assert len(protos) == 67, f"Expected 67 protocols, got {len(protos)}"
    assert sum(1 for s in protos if s.independent_sigrok) == 48
    assert sum(1 for s in protos if not s.independent_sigrok) == 19
    assert sum(1 for s in protos if s.blind) == 8
    assert len(in_reg) == 71

def parse_junit_dir(xml_dir: Path) -> dict[str, str]:
    outcomes: dict[str, str] = {}
    for xp in sorted(xml_dir.glob("*.xml")):
        tree = ET.parse(xp)
        for tc in tree.getroot().iter("testcase"):
            name = tc.attrib["name"]
            if tc.find("skipped") is not None:
                continue
            failed = tc.find("failure") is not None or tc.find("error") is not None
            outcomes[name] = "FAIL" if failed else "PASS"
    return outcomes

def timing_for_files(files: tuple[str, ...]) -> tuple[int | None, int | None, str]:
    tpers: list[int] = []
    tmins: list[int] = []
    statuses: list[str] = []
    for rel in files:
        rep = analyze_file(ROOT / rel)
        for lr in rep.lanes:
            if lr.tper_used is not None:
                tpers.append(lr.tper_used)
            if lr.tper_min is not None:
                tmins.append(lr.tper_min)
            statuses.append(lr.status)
    if "FAIL" in statuses:
        st = "FAIL"
    elif "ASSUMED" in statuses:
        st = "ASSUMED"
    elif "PASS" in statuses:
        st = "PASS"
    else:
        st = "NO_AT"
    return (min(tpers) if tpers else None), (max(tmins) if tmins else None), st

def build_results(outcomes: dict[str, str]) -> dict:
    validate_registry()
    commit = json.loads(COMMIT_JSON.read_text(encoding="utf-8"))
    rtl_sha = hashlib.sha256(RTL_FILE.read_bytes()).hexdigest()
    frozen_match = rtl_sha == commit["rtl_sha256"]

    rows = []
    for spec in REGISTRY:
        tper_used, tper_min, t_status = timing_for_files(spec.files)
        test_statuses = {t: outcomes.get(t, "NOT_RUN") for t in spec.tests}
        if all(v == "PASS" for v in test_statuses.values()):
            status = "PASS"
        elif any(v == "FAIL" for v in test_statuses.values()):
            status = "FAIL"
        else:
            status = "NOT_RUN"
        rows.append(
            {
                "id": spec.id,
                "name": spec.name,
                "family": spec.family,
                "is_protocol": spec.is_protocol,
                "files": list(spec.files),
                "checker": spec.checker,
                "independent_sigrok": spec.independent_sigrok,
                "blind": spec.blind,
                "rate": spec.rate,
                "status": status,
                "tper_used": tper_used,
                "tper_min": tper_min,
                "timing_status": t_status,
                "tests": list(spec.tests),
                "note": spec.note,
            }
        )

    protos = [r for r in rows if r["is_protocol"]]
    # Per-lane static timing breakdown across all .chio files (matches `sw/chio_timing.py`)
    lane_counts = {"PASS": 0, "ASSUMED": 0, "NO_AT": 0, "FAIL": 0}
    for r in rows:
        for rel in r["files"]:
            rep = analyze_file(ROOT / rel)
            for lr in rep.lanes:
                lane_counts[lr.status] = lane_counts.get(lr.status, 0) + 1

    summary = {
        "total_protocols": len(protos),
        "concurrent_demo": any(not r["is_protocol"] and r["status"] == "PASS" for r in rows),
        "sigrok": sum(1 for r in protos if r["independent_sigrok"]),
        "ref": sum(1 for r in protos if not r["independent_sigrok"]),
        "blind": sum(1 for r in protos if r["blind"]),
        "passed": sum(1 for r in protos if r["status"] == "PASS"),
        "failed": sum(1 for r in protos if r["status"] == "FAIL"),
        "not_run": sum(1 for r in protos if r["status"] == "NOT_RUN"),
        "timing_pass": sum(1 for r in protos if r["timing_status"] == "PASS"),
        "timing_assumed": sum(1 for r in protos if r["timing_status"] == "ASSUMED"),
        "timing_no_at": sum(1 for r in protos if r["timing_status"] == "NO_AT"),
        "timing_fail": sum(1 for r in rows if r["timing_status"] == "FAIL"),
        "lanes_timing_pass": lane_counts["PASS"],
        "lanes_timing_assumed": lane_counts["ASSUMED"],
        "lanes_timing_no_at": lane_counts["NO_AT"],
        "lanes_timing_fail": lane_counts["FAIL"],
        "total_files": sum(len(r["files"]) for r in rows),
        "read_id_status": outcomes.get("test_read_id", "NOT_RUN"),
        "rtl_sha256": rtl_sha,
        "frozen_match": frozen_match,
    }
    return {"summary": summary, "protocols": rows}

def render_results_md(data: dict) -> str:
    s = data["summary"]
    lines = [
        "# ChronIO Verification Results Table",
        "",
        "Generated automatically by `make verify` (`scripts/gen_results.py`) from live Verilator RTL simulation XMLs and `sw/chio_timing.py`. Single source of truth for `README.md`, `site/index.html`, and `site/playground.html`.",
        "",
        f"- **Frozen RTL (`src/project.v` SHA-256):** `{s['rtl_sha256']}` (`{'MATCH' if s['frozen_match'] else 'MISMATCH'}`)",
        f"- **Protocols Verified:** **{s['passed']}/{s['total_protocols']} PASS** (+ 4-lane concurrent demo: **{'PASS' if s['concurrent_demo'] else 'FAIL'}**)",
        f"- **Decoder Split:** **{s['sigrok']}** independent `sigrok-cli 0.7.2` (**{s['blind']}** post-freeze blind `drand` round `35196645`) + **{s['ref']}** project reference decoders",
        f"- **Static `.at` Timing:** **{s['timing_fail']} `FAIL`** · **{s['timing_pass']} `PASS`** · **{s['timing_assumed']} `ASSUMED`** (pre-loaded TX FIFO) · **{s['timing_no_at']} `NO_AT`** across **{s['total_protocols']}** protocols (**{s['lanes_timing_pass']} `PASS`**, **{s['lanes_timing_assumed']} `ASSUMED`**, **{s['lanes_timing_no_at']} `NO_AT`** lanes across **{s['total_files']}** `.chio` files; `—` marks non-`.at` link-coprocessor / sideset firmware)",
        f"- **`make verify` Scope:** Runs frozen-RTL hash check, lint, pytest, static timing, top-level `test/`, `tools/`, all protocol families, `drand/`, `random (SEEDS=3)`, and site staging. Does **not** run formal (`make formal` or `make verify FORMAL=1`), gate-level (`make gate-level`), or mutation (`make mutation`) by default.",
        "",
        "| Protocol | Family | Checker | Status | `TPER_min` | Timing | Firmware | Notes |",
        "| :--- | :--- | :--- | :-: | :-: | :-: | :--- | :--- |",
    ]
    for r in data["protocols"]:
        tmin = f"`{r['tper_min']}`" if r["tper_min"] is not None else "—"
        if len(r["files"]) == 1:
            fw = f"[`{Path(r['files'][0]).name}`](../{r['files'][0]})"
        else:
            fw = f"[`{Path(r['files'][0]).name}`](../{r['files'][0]})–[`{Path(r['files'][-1]).name}`](../{r['files'][-1]})"
        chk = "drand · `sigrok`" if r["blind"] else f"`{r['checker']}`"
        lines.append(
            f"| **{r['name']}** | `{r['family']}` | {chk} | **{r['status']}** | {tmin} | `{r['timing_status']}` | {fw} | {r['note'] or r['rate']} |"
        )
    lines.append("")
    return "\n".join(lines)

def render_readme_summary(data: dict) -> str:
    s = data["summary"]
    return (
        f"{BEGIN_MARK}\n"
        f"> **Verified Protocol Table ([`docs/RESULTS.md`](docs/RESULTS.md) · [`verification/results.json`](verification/results.json)):** "
        f"**{s['passed']}/{s['total_protocols']} protocols PASS** (+ 4-lane concurrent demo **{'PASS' if s['concurrent_demo'] else 'FAIL'}**) — "
        f"**{s['sigrok']}** decoded by `sigrok-cli 0.7.2` (**{s['blind']}** blind `drand` round `35196645`) + **{s['ref']}** project reference decoders · "
        f"static `.at` timing: **{s['timing_pass']} `PASS`**, **{s['timing_assumed']} `ASSUMED`** (TX FIFO), **{s['timing_no_at']} `NO_AT`**, **{s['timing_fail']} `FAIL`** across **{s['total_files']}** `.chio` files · "
        f"frozen RTL `{s['rtl_sha256'][:8]}...` (`{'MATCH' if s['frozen_match'] else 'MISMATCH'}`).\n"
        f"{END_MARK}"
    )

def splice_readme(text: str, block: str) -> str:
    pat = re.compile(re.escape(BEGIN_MARK) + r".*?" + re.escape(END_MARK), flags=re.S)
    assert pat.search(text), f"Missing {BEGIN_MARK} ... {END_MARK} markers in README.md"
    return pat.sub(block, text, count=1)

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--xml-dir", type=Path, help="directory containing cocotb JUnit *.xml files")
    ap.add_argument("--write", action="store_true", help="write results.json, docs/RESULTS.md, and update README.md")
    ap.add_argument("--check", action="store_true", help="verify committed results.json, docs/RESULTS.md, and README.md are in sync and all PASS")
    args = ap.parse_args()

    if args.check:
        if not RESULTS_JSON.exists():
            print("ERROR: verification/results.json missing; run `make verify` first.", file=sys.stderr)
            return 1
        existing = json.loads(RESULTS_JSON.read_text(encoding="utf-8"))
        if args.xml_dir:
            outcomes = parse_junit_dir(args.xml_dir)
        else:
            outcomes = {}
            for r in existing["protocols"]:
                for t in r["tests"]:
                    outcomes[t] = r["status"]
            outcomes["test_read_id"] = existing["summary"].get("read_id_status", "PASS")
        fresh = build_results(outcomes)
        s = fresh["summary"]
        errs = []
        if not s["frozen_match"]:
            errs.append("Frozen RTL SHA-256 mismatch!")
        if s["failed"] or s["not_run"] or not s["concurrent_demo"] or s["read_id_status"] != "PASS":
            errs.append(f"Non-passing tests: failed={s['failed']} not_run={s['not_run']} concurrent={s['concurrent_demo']} read_id={s['read_id_status']}")
        if s["timing_fail"]:
            errs.append(f"Static timing failures: {s['timing_fail']}")
        if json.dumps(fresh, indent=2) + "\n" != RESULTS_JSON.read_text(encoding="utf-8"):
            errs.append("verification/results.json is out of sync with live timing/registry")
        if render_results_md(fresh) != RESULTS_MD.read_text(encoding="utf-8"):
            errs.append("docs/RESULTS.md is out of sync with verification/results.json")
        readme_now = README_MD.read_text(encoding="utf-8")
        if splice_readme(readme_now, render_readme_summary(fresh)) != readme_now:
            errs.append("README.md RESULTS_SUMMARY block is out of sync")
        if errs:
            for e in errs:
                print(f"CHECK FAIL: {e}", file=sys.stderr)
            return 1
        print(
            f"RESULTS CHECK OK: {s['passed']}/{s['total_protocols']} protocols PASS "
            f"({s['sigrok']} sigrok + {s['ref']} ref, {s['blind']} blind, 0 timing fails, frozen hash MATCH)"
        )
        return 0

    if not args.xml_dir:
        ap.error("--xml-dir is required unless --check is set")

    outcomes = parse_junit_dir(args.xml_dir)
    data = build_results(outcomes)
    s = data["summary"]

    if args.write:
        RESULTS_JSON.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")
        RESULTS_MD.write_text(render_results_md(data), encoding="utf-8", newline="\n")
        readme_old = README_MD.read_text(encoding="utf-8")
        README_MD.write_text(splice_readme(readme_old, render_readme_summary(data)), encoding="utf-8", newline="\n")
        print("Wrote verification/results.json, docs/RESULTS.md, and updated README.md")

    print(
        f"Summary: {s['passed']}/{s['total_protocols']} PASS "
        f"(failed={s['failed']}, not_run={s['not_run']}, concurrent={s['concurrent_demo']}, "
        f"sigrok={s['sigrok']}, ref={s['ref']}, blind={s['blind']}, timing_fail={s['timing_fail']})"
    )
    if not s["frozen_match"] or s["failed"] or s["not_run"] or not s["concurrent_demo"] or s["timing_fail"] or s["read_id_status"] != "PASS":
        return 1
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
