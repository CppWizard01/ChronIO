#!/usr/bin/env python3
"""Commit to a future drand Quicknet round and draw 8 protocols from POOL."""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import random
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
COMMIT_FILE = HERE / "commitment.json"
BEACON_FILE = HERE / "beacon.json"
RESULT_FILE = HERE / "draw_result.json"

CHAIN_HASH = "52db9ba70e0cc0f6eaf7803dd07447a1f5477735fd3f661792ba94600c84e971"
API_BASE = f"https://api.drand.sh/{CHAIN_HASH}/public"
DRAW_COUNT = 8
FUTURE_ROUNDS = 6  # ~18s ahead on 3s Quicknet

POOL = [
    "onewire_link",
    "dali",
    "ir_nec",
    "ir_rc5",
    "ir_rc6",
    "mdio",
    "microwire",
    "wiegand",
    "dmx512",
    "midi",
    "lin",
    "modbus",
    "spdif",
    "tdm_audio",
    "am230x",
    "graycode",
    "morse",
    "max7219",
    "ssi32",
    "pwm",
]

def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

def fetch_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "chronio-drand/1.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))

def cmd_commit() -> int:
    if COMMIT_FILE.exists():
        sys.exit(f"ERROR: {COMMIT_FILE} already exists — refusing to overwrite commitment!")

    rtl = REPO / "src" / "project.v"
    netlist = REPO / "test" / "gate_level_netlist.v"
    latest = fetch_json(f"{API_BASE}/latest")
    latest_round = int(latest["round"])
    target_round = latest_round + FUTURE_ROUNDS

    commitment = {
        "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "chain_hash": CHAIN_HASH,
        "latest_round_at_commit": latest_round,
        "target_round": target_round,
        "draw_count": DRAW_COUNT,
        "rtl_sha256": sha256_file(rtl),
        "netlist_sha256": sha256_file(netlist),
        "pool": POOL,
        "selection_algorithm": "random.Random(int(randomness, 16)).sample(pool, draw_count)",
    }
    COMMIT_FILE.write_text(json.dumps(commitment, indent=2) + "\n", encoding="utf-8")
    print(f"Committed to future drand round {target_round} (latest={latest_round}, +{FUTURE_ROUNDS} rounds)")
    print(f"RTL SHA-256:     {commitment['rtl_sha256']}")
    print(f"Netlist SHA-256: {commitment['netlist_sha256']}")
    print(f"Saved: {COMMIT_FILE}")
    return 0

def cmd_draw() -> int:
    if not COMMIT_FILE.exists():
        sys.exit(f"ERROR: {COMMIT_FILE} not found — run --commit first.")

    commitment = json.loads(COMMIT_FILE.read_text(encoding="utf-8"))
    target_round = int(commitment["target_round"])
    url = f"{API_BASE}/{target_round}"
    deadline = time.time() + 60

    beacon = None
    while time.time() < deadline:
        try:
            beacon = fetch_json(url)
            break
        except urllib.error.HTTPError as e:
            if e.code in (404, 425):
                print(f"Waiting for drand round {target_round} (HTTP {e.code})...")
                time.sleep(2)
            else:
                raise

    if beacon is None:
        sys.exit(f"ERROR: timed out waiting for drand round {target_round}")

    assert int(beacon["round"]) == target_round, f"round mismatch: {beacon}"
    expected_rand = hashlib.sha256(bytes.fromhex(beacon["signature"])).hexdigest()
    assert expected_rand == beacon["randomness"], "drand randomness != sha256(signature)!"

    BEACON_FILE.write_text(json.dumps(beacon, indent=2) + "\n", encoding="utf-8")
    drawn = random.Random(int(beacon["randomness"], 16)).sample(
        commitment["pool"], int(commitment["draw_count"])
    )
    result = {
        "target_round": target_round,
        "randomness": beacon["randomness"],
        "signature": beacon["signature"],
        "rtl_sha256": commitment["rtl_sha256"],
        "netlist_sha256": commitment["netlist_sha256"],
        "drawn": drawn,
    }
    RESULT_FILE.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"Verified drand round {target_round}: randomness={beacon['randomness']}")
    print("Drawn protocols:")
    for i, name in enumerate(drawn, 1):
        print(f"  {i}. {name}")
    return 0

def main() -> int:
    ap = argparse.ArgumentParser(description="ChronIO drand blind protocol draw")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--commit", action="store_true")
    g.add_argument("--draw", action="store_true")
    args = ap.parse_args()
    return cmd_commit() if args.commit else cmd_draw()

if __name__ == "__main__":
    raise SystemExit(main())
