"""Parse Verilator code coverage (.dat) + Python functional coverage (.json) into one report."""

from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path
from typing import Dict, List, Tuple

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from verification.coverage.functional_cov import load_and_merge

DATA_DIR = HERE / "data"
REPORT_DIR = HERE / "report"

_REC_RE = re.compile(r"^C '(.+)' (\d+)\s*$")


def _parse_dat(path: Path) -> Dict[str, List[Tuple[int, str, str, int]]]:
    """Return {'line': [...], 'toggle': [...]} entries for `src/project.v`.

    Each entry is `(hits, line_no, signal_or_obj, page)`.
    """
    out: Dict[str, List[Tuple[int, str, str, int]]] = {"line": [], "branch": [], "toggle": []}
    if not path.exists():
        return out

    with path.open("r", encoding="utf-8", errors="replace") as f:
        for raw in f:
            if not raw.startswith("C '"):
                continue
            m = _REC_RE.match(raw)
            if not m:
                continue
            body, hits_s = m.group(1), m.group(2)
            hits = int(hits_s)
            kv: Dict[str, str] = {}
            for pair in body.split("\x01"):
                if "\x02" in pair:
                    k, v = pair.split("\x02", 1)
                    kv[k] = v
            fname = kv.get("f", "")
            if not fname.endswith("src/project.v"):
                continue
            ctype = kv.get("t", "")
            if ctype in out:
                obj = kv.get("o", kv.get("h", ""))
                # Strip leading bit index / direction suffix? Keep raw for exact signal audit.
                out[ctype].append((hits, kv.get("l", ""), obj, 1))
    return out


def _stats(entries: List[Tuple[int, str, str, int]]) -> Tuple[int, int, float]:
    total = len(entries)
    hit = sum(1 for h, _, _, _ in entries if h > 0)
    pct = (100.0 * hit / total) if total else 0.0
    return hit, total, pct


def _base_signal_name(obj: str) -> str:
    # Verilator toggle names look like `tt_um_chronio._123_[3]` or `top.tt_um_chronio.sig[0]`
    s = obj.split(".")[-1]
    return s.split("[", 1)[0]


def main() -> None:
    d_dat = _parse_dat(DATA_DIR / "directed.dat")
    c_dat = _parse_dat(DATA_DIR / "crv.dat")
    m_dat = _parse_dat(DATA_DIR / "merged.dat")

    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    # Code coverage stats
    dl_h, dl_t, dl_p = _stats(d_dat["line"])
    cl_h, cl_t, cl_p = _stats(c_dat["line"])
    ml_h, ml_t, ml_p = _stats(m_dat["line"])

    dt_h, dt_t, dt_p = _stats(d_dat["toggle"])
    ct_h, ct_t, ct_p = _stats(c_dat["toggle"])
    mt_h, mt_t, mt_p = _stats(m_dat["toggle"])

    db_h, db_t, db_p = _stats(d_dat["branch"])
    cb_h, cb_t, cb_p = _stats(c_dat["branch"])
    mb_h, mb_t, mb_p = _stats(m_dat["branch"])

    # Uncovered toggle audit (real RTL vs. tied-off SRAM BIST/constant signals)
    uncov_sig: Counter[str] = Counter()
    bist_uncov = 0
    for hits, _ln, obj, _ in m_dat["toggle"]:
        if hits == 0:
            name = _base_signal_name(obj)
            if any(tok in name.lower() for tok in ("bist", "sram", "ena", "vpwr", "vgnd")):
                bist_uncov += 1
            uncov_sig[name] += 1

    # Uncovered line numbers
    uncov_lines = sorted({int(ln) for hits, ln, _, _ in m_dat["line"] if hits == 0 and ln.isdigit()})

    # Functional coverage merge
    func = load_and_merge(DATA_DIR / "func_directed.json", DATA_DIR / "func_crv.json")
    ft = func["totals"]

    def fpct(pair: List[int]) -> str:
        return f"{pair[0]}/{pair[1]} ({(100.0 * pair[0] / pair[1]) if pair[1] else 0.0:.1f}%)"

    md: List[str] = [
        "# ChronIO Coverage Summary",
        "",
        "Baseline code coverage (Verilator `--coverage-line --coverage-toggle`, vendor SRAM models waived via `coverage.vlt`) and 3-tier Python functional coverage across `directed/` (21 tests) and `crv/` (7 profiles).",
        "",
        "## 1. Code Coverage (`src/project.v`)",
        "",
        "| Metric | Directed (21) | CRV (7) | Merged |",
        "| :--- | ---: | ---: | ---: |",
        f"| **Line** | {dl_h}/{dl_t} (**{dl_p:.2f}%**) | {cl_h}/{cl_t} (**{cl_p:.2f}%**) | {ml_h}/{ml_t} (**{ml_p:.2f}%**) |",
        f"| **Branch** | {db_h}/{db_t} (**{db_p:.2f}%**) | {cb_h}/{cb_t} (**{cb_p:.2f}%**) | {mb_h}/{mb_t} (**{mb_p:.2f}%**) |",
        f"| **Toggle** | {dt_h}/{dt_t} (**{dt_p:.2f}%**) | {ct_h}/{ct_t} (**{ct_p:.2f}%**) | {mt_h}/{mt_t} (**{mt_p:.2f}%**) |",
        "",
        f"- Uncovered lines in `src/project.v`: **{len(uncov_lines)}**"
        + (f" (sample: {uncov_lines[:20]})" if uncov_lines else ""),
        f"- Uncovered toggle points total: **{mt_t - mt_h}** (incl. **{bist_uncov}** matching `bist`/`sram`/`ena`/`vpwr`/`vgnd`)",
        "",
        "### Top 20 Uncovered Toggle Signals (`merged.dat`)",
        "",
        "| Signal | Uncovered Toggle Points |",
        "| :--- | ---: |",
    ]
    for sig_name, cnt in uncov_sig.most_common(20):
        md.append(f"| `{sig_name}` | {cnt} |")

    md.extend([
        "",
        "## 2. Functional Coverage (3-Tier Spec Bins)",
        "",
        "| Tier | Group | Directed | CRV | Merged | Missed Bins |",
        "| :--- | :--- | ---: | ---: | ---: | :--- |",
    ])
    for row in func["rows"]:
        tot = row["total"]
        missed_s = ", ".join(f"`{b}`" for b in row["missed"]) if row["missed"] else "—"
        md.append(
            f"| `{row['tier']}` | `{row['group']}` | "
            f"{row['dir_hit']}/{tot} | {row['crv_hit']}/{tot} | "
            f"**{row['merged_hit']}/{tot}** | {missed_s} |"
        )
    md.extend([
        f"| **Total** | **All Bins** | **{fpct(ft['dir'])}** | **{fpct(ft['crv'])}** | **{fpct(ft['merged'])}** | — |",
        "",
    ])

    report_path = REPORT_DIR / "coverage_summary.md"
    report_text = "\n".join(md)
    report_path.write_text(report_text, encoding="utf-8")
    print(report_text)
    print(f"\nSaved {report_path}")


if __name__ == "__main__":
    main()
