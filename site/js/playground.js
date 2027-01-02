/* ==========================================================================
   ChronIO Single-Page Browser Playground (Pyodide)
   - Loads all 67 verified protocols (71 .chio files + 7-primitive Starter wave)
   - Defaults to I2C 400 kHz (i2c.chio)
   - VS Code-matched source.chio syntax highlighting (chio.tmLanguage.json)
   - Runs verbatim sw/chio.py, sw/chronio_iss.py, and sw/chio_timing.py
   ========================================================================== */

(() => {
  "use strict";

  const PYODIDE_CDN = "https://cdn.jsdelivr.net/pyodide/v0.27.4/full/pyodide.js";
  const CLK_MHZ = 60.0;

  const STARTER_SQUARE = {
    id: "starter_square",
    file: null,
    repoPath: "starter (7 primitives)",
    group: "Starter",
    label: "Square Wave (7 primitives)",
    txFifos: {},
    maxCycles: 600,
    openDrainUio: 0,
    lanes: [0],
    loopbackUart: false,
    labels: { "uo[2]": "SIG" },
    note: "Minimal 7-primitive starter: .pin, .pincfg, .set TPER, sync, set.at, jmp, repeat.",
    source: `.pin SIG = uo[2]
.lane 0
    .pincfg set=SIG
    .set TPER = 60          // 1 µs between edges at 60 MHz

    sync 16
loop:
    set.at pins, {SIG=1}
    set.at pins, {SIG=0}
    jmp loop`,
  };

  // VS Code source.chio grammar regexes (mirrored from editors/vscode-chio/syntaxes/chio.tmLanguage.json)
  const RE_COMMENT = /(\/\/.*$|;.*$)/;
  const RE_LABEL = /^(\s*)([A-Za-z_][A-Za-z0-9_]*)(\s*:)/;
  const RE_TOKEN = new RegExp(
    [
      "(?<comment>//.*$|;.*$)",
      "(?<directive>(?:^|(?<=\\s))\\.(?:const|lane|pin|pincfg|pindirs|sercfg|set|lccfg|linecode)\\b)",
      "(?<modifier>\\.(?:at|ser|autopull|autopush|inv|brev|bswap|blk|noblock|iffull|ifempty|to|other|tmo|sync|keep|hi|lo|rst|zero|reg|osr|isr|chk|lut|always|z|nz|c|nc|x_dec|y_dec|pin|npin|osre|rxf|txe|serbusy|t|evt|crcok)\\b)",
      "(?<control>\\b(?:jmp|call|ret|repeat|wait|halt)\\b)",
      "(?<instr>\\b(?:ldi|mov|mvn|out|in|set|xchg|push|pull|nop|irq|sig|clr|trig|brk|sync|add|sub|adc|sbc|and|or|xor|shl|shr|asr|rol|ror|cmp|tst|par|brev8|bset|bclr|btgl|btst|crc|stuff|cdr|lc)\\b)",
      "(?<sfr>\\b(?:OSR|ISR|PINS|PINDIRS|TIME|TCMP|TSTAMP|TMO|FIFO|CRCL|CRCH|POLYL|POLYH|SERDIV|SERCFG|LCCFG|STATUS|EVT|TPER|CRCCHKL|CRCCHKH|LANEID|PINCFG0|PINCFG1)\\b)",
      "(?<kw>\\b(?:side|pin|npin|pindirs|pins|pc|null|ones|tstamp|low|high|rise|fall|pin2|p1hi_p0fall|p1hi_p0rise|both_low|diff|sync8|time|evt|ser|fifo|tx|rx|keep|to|other|reg|two_phase|stuff_len|dpll|crc32|stuff_same|stream|crc_auto|out_cnt|set_cnt|side_cnt|side_opt|evt_sel|nrz|nrz_inv|nrzi|manchester|manchester_thomas|biphase_m|biphase_s|miller|ui|uo|uio|open_drain|msb_first|cpol|cpha|ext_clk|clk_pin)\\b)",
      "(?<gpr>\\b(?:R[0-7]|X|Y)\\b)",
      "(?<num>#?(?:0[xX][0-9a-fA-F]+|0[bB][01]+|\\d+\\b))",
      "(?<const>\\b[A-Z][A-Z0-9_]{2,}\\b)",
      "(?<br>[\\[\\]{}()])",
      "(?<op><<|>>|[+\\-*/%&|^~=])",
    ].join("|"),
    "gi"
  );

  const CASE_SENSITIVE_CONST = /^[A-Z][A-Z0-9_]{2,}$/;
  const CASE_SENSITIVE_SFR = /^(?:OSR|ISR|PINS|PINDIRS|TIME|TCMP|TSTAMP|TMO|FIFO|CRCL|CRCH|POLYL|POLYH|SERDIV|SERCFG|LCCFG|STATUS|EVT|TPER|CRCCHKL|CRCCHKH|LANEID|PINCFG0|PINCFG1)$/i;

  const state = {
    pyReady: false,
    pyodide: null,
    manifest: [],
    resultsByPath: new Map(),
    entryMap: new Map(),
    sourceCache: new Map(),
    currentEntry: null,
    auxTab: "listing",
    lastResult: null,
    brokenRestore: null,
    errLine: null,
    hovLine: 1,
    view: {
      startClk: 0,
      visibleClks: 600,
      totalClks: 600,
      hoverClk: null,
      dragging: false,
      dragX: 0,
      dragStartClk: 0,
    },
  };

  const $ = (id) => document.getElementById(id);

  function escapeHtml(s) {
    return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  }

  // ---------- VS Code-Matched Syntax Highlighter ----------
  function highlightLine(line) {
    if (!line) return " ";
    let prefixHtml = "";
    let rest = line;

    // Leading label `foo:`
    const lm = RE_LABEL.exec(rest);
    if (lm) {
      prefixHtml = `${escapeHtml(lm[1])}<span class="tok-label">${escapeHtml(lm[2])}</span>${escapeHtml(lm[3])}`;
      rest = rest.slice(lm[0].length);
    }

    // Separate comment cleanly if rest starts with one
    const cm = RE_COMMENT.exec(rest);
    let commentHtml = "";
    let codePart = rest;
    if (cm) {
      codePart = rest.slice(0, cm.index);
      commentHtml = `<span class="tok-comment">${escapeHtml(rest.slice(cm.index))}</span>`;
    }

    RE_TOKEN.lastIndex = 0;
    let out = "";
    let last = 0;
    let m;
    while ((m = RE_TOKEN.exec(codePart)) !== null) {
      if (m.index > last) out += escapeHtml(codePart.slice(last, m.index));
      const g = m.groups;
      const txt = escapeHtml(m[0]);
      if (g.comment) out += `<span class="tok-comment">${txt}</span>`;
      else if (g.directive) out += `<span class="tok-directive">${txt}</span>`;
      else if (g.modifier) out += `<span class="tok-modifier">${txt}</span>`;
      else if (g.control) out += `<span class="tok-control">${txt}</span>`;
      else if (g.instr) out += `<span class="tok-instr">${txt}</span>`;
      else if (g.sfr && CASE_SENSITIVE_SFR.test(m[0])) out += `<span class="tok-sfr">${txt}</span>`;
      else if (g.kw) out += `<span class="tok-kw">${txt}</span>`;
      else if (g.gpr) out += `<span class="tok-gpr">${txt}</span>`;
      else if (g.num) out += `<span class="tok-num">${txt}</span>`;
      else if (g.const && CASE_SENSITIVE_CONST.test(m[0])) out += `<span class="tok-const">${txt}</span>`;
      else if (g.br) out += `<span class="tok-br">${txt}</span>`;
      else if (g.op) out += `<span class="tok-op">${txt}</span>`;
      else out += txt;
      last = RE_TOKEN.lastIndex;
    }
    if (last < codePart.length) out += escapeHtml(codePart.slice(last));
    return prefixHtml + out + commentHtml || " ";
  }

  function syncEditorOverlay() {
    const ta = $("codeInput");
    const hi = $("codeHighlight");
    const gu = $("codeGutter");
    const lines = ta.value.split("\n");
    let hiHtml = "";
    let guHtml = "";
    for (let i = 0; i < lines.length; i++) {
      const ln = i + 1;
      const cls = ln === state.errLine ? "err" : (ln === state.hovLine ? "hov" : "");
      hiHtml += `<span class="hl-line${cls ? " " + cls : ""}">${highlightLine(lines[i])}</span>`;
      guHtml += `<div class="gl${cls ? " " + cls : ""}">${ln}</div>`;
    }
    hi.innerHTML = hiHtml;
    gu.innerHTML = guHtml;
    hi.scrollTop = ta.scrollTop;
    hi.scrollLeft = ta.scrollLeft;
    gu.scrollTop = ta.scrollTop;
  }

  // ---------- Plain-English Line Explainer ----------
  function explainLine(raw) {
    const line = raw.trim();
    if (!line || line.startsWith("//") || line.startsWith(";")) {
      return line ? "Comment ignored by the assembler — purely for human readers." : "Blank line.";
    }
    const code = line.replace(/(\/\/|;).*$/, "").trim();
    const low = code.toLowerCase();

    if (/^[a-z_][a-z0-9_]*:$/i.test(code)) {
      return `Label "${code.slice(0, -1)}" — marks an instruction address for jmp or call.`;
    }
    if (low.startsWith(".pin ")) return "Declares human-readable pin names mapped to Tiny Tapeout pads (ui[0..7] in, uo[0..7] out, uio[0..7] bidir).";
    if (low.startsWith(".const ")) {
      const m = code.match(/\.const\s+(\S+)\s+(.+)/i);
      return m ? `Compile-time constant: replaces ${m[1]} with ${m[2]} during assembly (0 instructions).` : "Compile-time constant.";
    }
    if (low.startsWith(".lane ")) return "Starts code for one of ChronIO's 4 hardware barrel-TDM lanes (1 slot every 4 clocks = 15 MIPS/lane).";
    if (low.startsWith(".pincfg ")) return "Configures this lane's pin windows (out=, in=, set=, side=). Writes PINCFG0/PINCFG1 SFRs.";
    if (low.startsWith(".pindirs ")) return "Sets pin directions (or open_drain= mode: pulls LOW only, releases HIGH via pull-up).";
    if (low.startsWith(".set tper")) {
      const m = code.match(/=\s*(\d+)/);
      const val = m ? parseInt(m[1], 10) : NaN;
      const extra = Number.isFinite(val) && val > 0 ? ` (${((val * 1000) / CLK_MHZ).toFixed(1)} ns/tick, ${(CLK_MHZ / val).toFixed(2)} MHz @ 60 MHz)` : "";
      return `Sets tick period TPER between consecutive .at edges${extra}. Must be < 32768.`;
    }
    if (low.startsWith(".set ")) return "Loads a hardware Special Function Register (SFR) at lane startup.";
    if (low.startsWith(".sercfg ") || low.startsWith(".lccfg ") || low.startsWith(".linecode ")) {
      return "Configures the Link Co-Processor on Lanes 0–1 (shift order, NRZ/NRZI/Manchester LUT, bit stuffing, CRC).";
    }
    if (low.startsWith("sync")) {
      const m = code.match(/sync\s+(\d+)/i);
      return m ? `Anchors TCMP = TIME + ${m[1]} clocks so the first .at edge fires cleanly.` : "Anchors TCMP = TIME + TPER clocks.";
    }
    if (low.startsWith("set.at")) return "Schedules a pin update at exact timestamp TCMP, then advances TCMP += TPER (1-deep pend_vld buffer, 0-clock jitter).";
    if (low.startsWith("out.at")) return "Shifts bits out of OSR onto pins at exact timestamp TCMP, then advances TCMP += TPER.";
    if (low.startsWith("in.at")) return "Blocking timed sample: parks until TCMP, samples pins into ISR, wakes on next lane slot (+4 clks worst-case).";
    if (low.startsWith("xchg.at")) return "Blocking simultaneous timed shift-out (OSR) and sample-in (ISR) at TCMP.";
    if (low.startsWith("repeat ")) return "Zero-overhead hardware LOOP (1..16 instructions, 1..16 iterations). Wrapping costs 0 extra clocks.";
    if (code === "}") return "Closes the hardware repeat block (loop wrap back to the top costs 0 extra clocks).";
    if (low.startsWith("jmp")) return "Branches to a label (0-clock branch penalty; costs 4×(1+delay) clocks).";
    if (low.startsWith("call ")) return "Pushes return PC onto the 4-entry hardware call stack and jumps (0 penalty).";
    if (low === "ret") return "Pops return PC from the 4-entry hardware call stack (0 penalty).";
    if (low.startsWith("pull")) return "Moves next 16-bit word from this lane's TX FIFO into OSR (stalls if empty).";
    if (low.startsWith("push")) return "Sends ISR into this lane's RX FIFO (or peer TX FIFO via .to(lane)).";
    if (low.startsWith("wait time")) return "Stalls until TIME >= TCMP. Re-run `sync` before issuing another `.at` edge.";
    if (low.startsWith("wait")) return "Parks lane until pin, edge, event, or serial-engine condition fires (captures TSTAMP).";
    if (low.startsWith("ldi ")) return "Loads a 16-bit immediate into a GPR (R0..R7). Costs 4×(1+delay) clocks.";
    if (low.startsWith("mov ")) return "Copies between GPRs and SFRs (OSR, ISR, TPER, TCMP, STATUS, PINDIRS, etc.).";
    if (low.startsWith("halt")) return "Halts this lane cleanly until re-enabled by Host SPI.";
    if (low.startsWith("set ")) return "Immediately writes pins or directions (not timestamped).";
    if (low.startsWith("out ")) return "Immediately shifts bits out of OSR onto pins/direction/ISR/PC.";
    if (low.startsWith("in ")) return "Immediately samples pins/OSR/TSTAMP/ONES into ISR.";
    if (low.startsWith("crc.") || low.startsWith("stuff.") || low.startsWith("cdr.") || low.startsWith("lc.")) {
      return "Link Co-Processor instruction (Lanes 0–1): hardware CRC, bit-stuffing reset, CDR reset, or codec LUT write.";
    }
    if (/^(bset|bclr|btgl|btst)\b/i.test(code)) return "Single-slot (4-clock) bit manipulation/test instruction on a GPR.";
    if (/^(add|sub|adc|sbc|and|or|xor|shl|shr|asr|rol|ror|cmp|tst|par|brev8)\b/i.test(code)) {
      return "16-bit ALU operation (4×(1+delay) clocks). Updates Z flag (add/sub/cmp also update C).";
    }
    if (low.startsWith("nop")) return "No operation; add `[N]` to wait 4×(1+N) system clocks (N = 0..31).";
    return "ChronIO instruction (every non-blocking op takes 4×(1+delay) system clocks = 66.7 ns at 60 MHz).";
  }

  function updateHoverLine(lineNum) {
    const lines = $("codeInput").value.split("\n");
    const ln = Math.max(1, Math.min(lines.length, lineNum));
    if (state.hovLine === ln) return;
    state.hovLine = ln;
    $("hoverLine").textContent = `Line ${ln}`;
    $("hoverText").textContent = explainLine(lines[ln - 1] || "");
    syncEditorOverlay();
  }

  // ---------- Config Helpers ----------
  function parseFifoList(str) {
    if (!str.trim()) return [];
    return str.split(/[\s,;]+/).filter(Boolean).map((tok) => {
      const v = Number(tok);
      if (!Number.isFinite(v)) throw new Error(`Invalid FIFO number: ${tok}`);
      return v & 0xFFFF;
    });
  }

  function buildCurrentConfig() {
    const e = state.currentEntry || STARTER_SQUARE;
    let tx0 = [];
    try {
      tx0 = parseFifoList($("fifo0Input").value);
    } catch (err) {
      showError(1, err.message, "Use comma-separated hex or decimal integers like `0xA0, 0x55`.");
      return null;
    }
    const txFifos = Object.assign({}, e.txFifos || {});
    if (tx0.length) txFifos["0"] = tx0;
    else delete txFifos["0"];

    const od = $("openDrainChk").checked ? (e.openDrainUio || 0b11) : 0;
    const maxCycles = Math.max(100, Math.min(250000, parseInt($("cyclesInput").value, 10) || e.maxCycles || 4500));
    return {
      source: $("codeInput").value,
      txFifos,
      maxCycles,
      openDrainUio: od,
      lanes: e.lanes || null,
      loopbackUart: Boolean(e.loopbackUart),
      labels: e.labels || {},
    };
  }

  function showError(line, message, suggestion) {
    state.errLine = line;
    syncEditorOverlay();
    const box = $("errBanner");
    box.innerHTML = `<strong>Line ${line}:</strong> ${escapeHtml(message)}<div class="eb-fix">💡 Fix: ${escapeHtml(suggestion)}</div>`;
    box.classList.add("open");
  }

  function clearError() {
    state.errLine = null;
    $("errBanner").classList.remove("open");
    syncEditorOverlay();
  }

  function resetBreak() {
    state.brokenRestore = null;
    const btn = $("breakBtn");
    btn.classList.remove("broken");
    btn.textContent = "⚡ Break it";
  }

  // ---------- Render Timing + Aux + Waveform ----------
  function fmtHz(hz) {
    if (hz == null) return "—";
    if (hz >= 1e6) return `${(hz / 1e6).toFixed(2)} MHz`;
    if (hz >= 1e3) return `${(hz / 1e3).toFixed(1)} kHz`;
    return `${hz.toFixed(0)} Hz`;
  }

  function renderResults(res, cfg) {
    state.lastResult = { res, cfg };
    const timing = res.timing;
    const iss = res.iss;

    const badge = $("timingBadge");
    badge.className = "badge";
    if (timing.overall_status === "PASS") { badge.classList.add("pass"); badge.textContent = "PASS · PROVEN"; }
    else if (timing.overall_status === "ASSUMED") { badge.classList.add("assumed"); badge.textContent = "ASSUMED"; }
    else if (timing.overall_status === "FAIL") { badge.classList.add("fail"); badge.textContent = "FAIL · LATE"; }
    else { badge.classList.add("neutral"); badge.textContent = "NO .AT"; }

    const timedLanes = timing.lanes.filter((l) => l.status !== "NO_AT");
    const lr = timedLanes.find((l) => l.status === "FAIL") || timedLanes[0];

    $("tmTper").textContent = lr && lr.tper_used != null ? `${lr.tper_used}` : "—";
    $("tmTmin").textContent = lr && lr.tper_min != null ? `${lr.tper_min}` : "—";
    $("tmRate").textContent = lr ? fmtHz(lr.max_tick_hz) : "—";
    $("tmSlack").textContent = lr && lr.worst_slack != null ? `${lr.worst_slack >= 0 ? "+" : ""}${lr.worst_slack} clk` : "—";
    $("tmMaxSeg").textContent = lr && lr.max_seg_clks ? `${lr.max_seg_clks} clk` : "—";

    const notes = [];
    for (const l of timedLanes) {
      if (l.positive_drift_cycle) notes.push(`<div class="tn-fail">[L${l.lane} FAIL] Positive-drift cycle: cumulative .at lateness grows without bound.</div>`);
      if (l.tper_range_error) notes.push(`<div class="tn-fail">[L${l.lane} FAIL] TPER=${l.tper_used} exceeds 16-bit signed half-range (max 32767).</div>`);
      for (const fe of l.failing_edges.slice(0, 3)) {
        notes.push(`<div class="tn-fail">[L${l.lane} FAIL] line ${fe.src_line} → line ${fe.dst_line} (${fe.cost_clks} clks, slack ${fe.slack >= 0 ? "+" : ""}${fe.slack})</div>`);
      }
      for (const sv of l.sync_violations.slice(0, 2)) {
        notes.push(`<div class="tn-fail">[L${l.lane} FAIL] sync ${sv.sync_arg} missed at line ${sv.dst_line} (${sv.cost_clks} clks, slack ${sv.slack})</div>`);
      }
      for (const wh of l.wait_time_hazards.slice(0, 2)) {
        notes.push(`<div class="tn-fail">[L${l.lane} FAIL] wait time before .at at line ${wh.dst_line} without sync.</div>`);
      }
      for (const a of l.assumptions.slice(0, 2)) {
        notes.push(`<div class="tn-assume">[L${l.lane} ASSUME] ${escapeHtml(a)}</div>`);
      }
    }
    if (!notes.length && lr) {
      notes.push(`<span>Every <code>.at</code> path meets its deadline across all 4 barrel phases (0 assumptions).</span>`);
    } else if (!lr) {
      notes.push(`<span>No <code>.at</code> instructions in this program (cycle-by-cycle ISS waveform shown below).</span>`);
    }
    $("timingNotes").innerHTML = notes.join("");

    const anyLate = Object.values(iss.lanes_late).some(Boolean);
    const latePill = $("latePill");
    latePill.className = `badge ${anyLate ? "fail" : "pass"}`;
    latePill.textContent = `STATUS.LATE = ${anyLate ? "1" : "0"}`;

    const us = (iss.cycles_run / CLK_MHZ).toFixed(2);
    $("issSummary").textContent = `ISS: ${iss.cycles_run.toLocaleString()} clks (${us} µs) · ${res.words_count} words · ${iss.halted ? "halted" : "window end"}`;
    const rxParts = Object.entries(iss.rx_fifos)
      .filter(([, arr]) => arr.length)
      .map(([lid, arr]) => `L${lid}=[${arr.map((x) => "0x" + x.toString(16).toUpperCase()).join(", ")}]`);
    $("rxReadout").textContent = `RX FIFO: ${rxParts.length ? rxParts.join("  ") : "empty"}`;

    renderAux(res);
    state.view.totalClks = Math.max(1, iss.cycles_run);
    fitWaveform(res);
    drawWaveform();
  }

  function renderAux(res) {
    const out = $("auxOut");
    if (state.auxTab === "listing") {
      out.textContent = res.listing
        .map(([pc, word, lane, line, src]) => `${String(pc).padStart(3, "0")}  ${word}  L${lane}  :${String(line).padStart(2, " ")}  ${src}`)
        .join("\n");
    } else {
      const lines = [];
      for (const l of res.timing.lanes) {
        if (l.status === "NO_AT") continue;
        lines.push(`# Lane ${l.lane} (${l.status}, TPER=${l.tper_used}, TPER_min=${l.tper_min})`);
        for (const e of l.edges) {
          const off = e.tcmp_off_const ? ` (off ${e.tcmp_off_const > 0 ? "+" : ""}${e.tcmp_off_const})` : "";
          lines.push(`  line ${e.src_line} ${e.src_kind} -> line ${e.dst_line} ${e.dst_kind}: ${e.cost_clks} clks${off}`);
        }
      }
      out.textContent = lines.length ? lines.join("\n") : "No timed edges.";
    }
  }

  // ---------- Interactive HiDPI Waveform Canvas ----------
  function fitWaveform(res) {
    const channels = res.iss.channels;
    const total = res.iss.cycles_run;
    let firstEdge = total;
    for (const runs of Object.values(channels)) {
      if (runs.length > 1 && runs[0][1] < firstEdge) firstEdge = runs[0][1];
    }
    if (firstEdge >= total) {
      state.view.startClk = 0;
      state.view.visibleClks = Math.min(total, 600);
    } else {
      const pad = Math.max(20, Math.round(total * 0.03));
      state.view.startClk = Math.max(0, firstEdge - pad);
      state.view.visibleClks = Math.max(60, Math.min(total - state.view.startClk, Math.max(total - firstEdge + pad * 2, 160)));
    }
  }

  function sampleRunAt(runs, clk) {
    let pos = 0;
    for (let i = 0; i < runs.length; i++) {
      const [v, n] = runs[i];
      if (clk < pos + n) return { val: v, start: pos, end: pos + n };
      pos += n;
    }
    return { val: 0, start: 0, end: 0 };
  }

  function drawWaveform() {
    const canvas = $("waveCanvas");
    const wrap = $("waveWrap");
    const dpr = window.devicePixelRatio || 1;
    const W = Math.max(300, wrap.clientWidth);
    const H = Math.max(220, wrap.clientHeight);
    if (canvas.width !== Math.round(W * dpr) || canvas.height !== Math.round(H * dpr)) {
      canvas.width = Math.round(W * dpr);
      canvas.height = Math.round(H * dpr);
    }
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);

    if (!state.lastResult) {
      ctx.fillStyle = "#848c99";
      ctx.font = "13px -apple-system, BlinkMacSystemFont, Inter, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText("Loading Pyodide and running i2c.chio…", W / 2, H / 2);
      return;
    }

    const { res, cfg } = state.lastResult;
    const anyLate = Object.values(res.iss.lanes_late).some(Boolean);
    const chEntries = Object.entries(res.iss.channels);
    const labelW = 92;
    const topPad = anyLate ? 44 : 28;
    const botPad = 14;
    const plotW = Math.max(100, W - labelW - 14);
    const plotH = Math.max(80, H - topPad - botPad);
    const rowH = Math.min(68, plotH / chEntries.length);

    const t0 = state.view.startClk;
    const span = Math.max(20, state.view.visibleClks);
    const xOf = (c) => labelW + ((c - t0) / span) * plotW;

    if (anyLate) {
      ctx.fillStyle = "rgba(184, 41, 47, 0.12)";
      ctx.fillRect(0, 0, W, 20);
      ctx.fillStyle = "#b8292f";
      ctx.font = "600 11px ui-monospace, Menlo, monospace";
      ctx.textAlign = "left";
      ctx.fillText("STATUS.LATE = 1 — One or more .at edges missed their TCMP deadline!", 12, 13.5);
    }

    const rawStep = span / 7;
    const mag = Math.pow(10, Math.floor(Math.log10(rawStep)));
    const step = [1, 2, 5, 10].map((m) => m * mag).find((s) => s >= rawStep) || mag * 10;
    const firstTick = Math.ceil(t0 / step) * step;

    ctx.strokeStyle = "rgba(20, 24, 31, 0.065)";
    ctx.lineWidth = 1;
    ctx.fillStyle = "#5a6270";
    ctx.font = "10.5px ui-monospace, Menlo, monospace";
    ctx.textAlign = "center";

    for (let c = firstTick; c <= t0 + span; c += step) {
      const x = xOf(c);
      ctx.beginPath();
      ctx.moveTo(x, topPad - 6);
      ctx.lineTo(x, H - botPad);
      ctx.stroke();
      const us = c / CLK_MHZ;
      ctx.fillText(us >= 100 ? `${us.toFixed(0)}µs` : `${us.toFixed(us < 10 ? 2 : 1)}µs`, x, topPad - 10);
    }

    const palette = ["#8a5a24", "#1d4ed8", "#1f6f4a", "#b04a2f", "#6d28d9", "#0f766e"];
    chEntries.forEach(([chName, runs], idx) => {
      const yMid = topPad + idx * rowH + rowH / 2;
      const hiY = yMid - Math.min(18, rowH * 0.31);
      const loY = yMid + Math.min(18, rowH * 0.31);
      const color = anyLate && idx === 0 ? "#b8292f" : palette[idx % palette.length];

      if (idx > 0) {
        ctx.strokeStyle = "rgba(20, 24, 31, 0.06)";
        ctx.beginPath();
        ctx.moveTo(10, topPad + idx * rowH);
        ctx.lineTo(W - 10, topPad + idx * rowH);
        ctx.stroke();
      }

      const niceName = (cfg.labels && cfg.labels[chName]) || chName;
      ctx.fillStyle = "#14181f";
      ctx.font = "600 11.5px -apple-system, BlinkMacSystemFont, Inter, sans-serif";
      ctx.textAlign = "left";
      ctx.fillText(niceName, 12, yMid - 2);
      ctx.fillStyle = "#848c99";
      ctx.font = "10px ui-monospace, Menlo, monospace";
      ctx.fillText(chName, 12, yMid + 11);

      ctx.save();
      ctx.beginPath();
      ctx.rect(labelW, topPad + idx * rowH, plotW, rowH);
      ctx.clip();

      ctx.fillStyle = anyLate && idx === 0 ? "rgba(184, 41, 47, 0.08)" : `${color}14`;
      let pos = 0;
      for (let i = 0; i < runs.length; i++) {
        const [v, n] = runs[i];
        if (pos + n >= t0 && pos <= t0 + span && v === 1) {
          const x1 = xOf(Math.max(pos, t0));
          const x2 = xOf(Math.min(pos + n, t0 + span));
          ctx.fillRect(x1, hiY, Math.max(1, x2 - x1), loY - hiY);
        }
        pos += n;
        if (pos > t0 + span) break;
      }

      ctx.strokeStyle = color;
      ctx.lineWidth = 1.85;
      ctx.beginPath();
      pos = 0;
      let started = false;
      let prevV = 0;
      for (let i = 0; i < runs.length; i++) {
        const [v, n] = runs[i];
        if (pos + n >= t0 && pos <= t0 + span) {
          const x1 = xOf(Math.max(pos, t0));
          const x2 = xOf(Math.min(pos + n, t0 + span));
          const y = v ? hiY : loY;
          if (!started) { ctx.moveTo(x1, y); started = true; }
          else if (v !== prevV) { ctx.lineTo(x1, prevV ? hiY : loY); ctx.lineTo(x1, y); }
          ctx.lineTo(x2, y);
          prevV = v;
        }
        pos += n;
        if (pos > t0 + span) break;
      }
      ctx.stroke();
      ctx.restore();
    });

    if (state.view.hoverClk != null && state.view.hoverClk >= t0 && state.view.hoverClk <= t0 + span) {
      const hx = xOf(state.view.hoverClk);
      ctx.strokeStyle = "rgba(138, 90, 36, 0.7)";
      ctx.lineWidth = 1;
      ctx.setLineDash([4, 3]);
      ctx.beginPath();
      ctx.moveTo(hx, topPad - 4);
      ctx.lineTo(hx, H - botPad);
      ctx.stroke();
      ctx.setLineDash([]);

      const [ch0Name, ch0Runs] = chEntries[0];
      const info = sampleRunAt(ch0Runs, Math.floor(state.view.hoverClk));
      const dur = info.end - info.start;
      $("waveCursor").textContent =
        `clk ${Math.floor(state.view.hoverClk)} (${(state.view.hoverClk / CLK_MHZ).toFixed(2)} µs) · ${ch0Name}=${info.val} (width ${dur} clks = ${(dur * 1000 / CLK_MHZ).toFixed(0)} ns)`;
    }
  }

  // ---------- Run & Break It ----------
  async function runNow() {
    if (!state.pyReady) return;
    clearError();
    const cfg = buildCurrentConfig();
    if (!cfg) return;
    try {
      const jsonStr = state.pyodide.globals.get("run_pg_json")(
        cfg.source,
        JSON.stringify(cfg.txFifos),
        cfg.maxCycles,
        CLK_MHZ,
        cfg.openDrainUio,
        JSON.stringify(cfg.lanes),
        cfg.loopbackUart
      );
      const res = JSON.parse(jsonStr);
      if (!res.ok) {
        showError(res.error.line, res.error.message, res.error.suggestion);
        $("timingBadge").className = "badge fail";
        $("timingBadge").textContent = "ASM ERROR";
        return;
      }
      renderResults(res, cfg);
    } catch (err) {
      showError(1, String(err), "Reload the page if Pyodide entered an unexpected state.");
    }
  }

  async function onBreakClick() {
    if (!state.pyReady) return;
    if (state.brokenRestore) {
      const r = state.brokenRestore;
      resetBreak();
      $("codeInput").value = r.source;
      syncEditorOverlay();
      await runNow();
      return;
    }
    const cfg = buildCurrentConfig();
    if (!cfg) return;
    const btn = $("breakBtn");
    btn.disabled = true;
    try {
      const b = JSON.parse(state.pyodide.globals.get("break_pg_json")(
        cfg.source,
        JSON.stringify(cfg.txFifos),
        cfg.maxCycles,
        CLK_MHZ,
        cfg.openDrainUio,
        JSON.stringify(cfg.lanes)
      ));
      if (!b.ok) {
        showError(b.error.line || 1, b.error.message, b.error.suggestion || "Pick a program with `.set TPER = ...` and at least one `.at` edge.");
        return;
      }
      state.brokenRestore = { source: cfg.source };
      $("codeInput").value = b.patched_source;
      syncEditorOverlay();
      btn.classList.add("broken");
      btn.textContent = `↺ Restore TPER=${b.current_tper}`;
      await runNow();
    } finally {
      btn.disabled = false;
    }
  }

  // ---------- Protocol Picker & Lazy Fetch ----------
  async function selectProtocol(id, autoRun = true) {
    const entry = state.entryMap.get(id) || state.entryMap.get("i2c");
    if (!entry) return;
    state.currentEntry = entry;
    $("protocolSelect").value = entry.id;
    resetBreak();
    clearError();

    let src = entry.source;
    if (src == null) {
      if (state.sourceCache.has(entry.file)) {
        src = state.sourceCache.get(entry.file);
      } else {
        const resp = await fetch(`py/examples/${entry.file}`);
        if (!resp.ok) throw new Error(`HTTP ${resp.status} loading py/examples/${entry.file}`);
        src = await resp.text();
        state.sourceCache.set(entry.file, src);
      }
    }

    $("codeInput").value = src;
    $("protoPath").textContent = entry.repoPath;
    const vEl = $("protoVerify");
    if (vEl) {
      const r = state.resultsByPath.get(entry.repoPath);
      if (r) {
        const tmin = r.tper_min != null ? ` · TPER_min ${r.tper_min}` : "";
        const chk = r.blind ? "drand · sigrok" : r.checker;
        vEl.textContent = `${r.status} · ${chk}${tmin}`;
        vEl.classList.toggle("fail", r.status !== "PASS");
        vEl.classList.add("open");
      } else {
        vEl.textContent = "";
        vEl.classList.remove("open", "fail");
      }
    }
    $("fifo0Input").value = ((entry.txFifos && entry.txFifos["0"]) || [])
      .map((x) => "0x" + x.toString(16).toUpperCase())
      .join(", ");
    $("cyclesInput").value = String(entry.maxCycles || 4500);
    $("openDrainChk").checked = Boolean(entry.openDrainUio);

    const noteEl = $("protoNote");
    if (entry.note) {
      noteEl.textContent = entry.note;
      noteEl.classList.add("open");
    } else {
      noteEl.classList.remove("open");
    }

    state.hovLine = 1;
    $("hoverLine").textContent = "Line 1";
    $("hoverText").textContent = explainLine((src.split("\n")[0]) || "");
    syncEditorOverlay();

    if (autoRun && state.pyReady) await runNow();
  }

  function populateDropdown(manifest) {
    const sel = $("protocolSelect");
    const groups = new Map();
    groups.set("Starter", [STARTER_SQUARE]);
    for (const p of manifest.protocols) {
      if (!groups.has(p.group)) groups.set(p.group, []);
      groups.get(p.group).push(p);
    }

    // Order Serial first so I2C is right at the top
    const order = [
      "Serial (20)",
      "Network (9)",
      "Debug (4)",
      "Pulse (11)",
      "Audio (3)",
      "Devices (13)",
      "Concurrent (1)",
      "Blind drand (8)",
      "Starter",
    ];
    sel.innerHTML = "";
    state.entryMap.clear();
    for (const gname of order) {
      const list = groups.get(gname);
      if (!list || !list.length) continue;
      const og = document.createElement("optgroup");
      og.label = gname;
      for (const item of list) {
        state.entryMap.set(item.id, item);
        const opt = document.createElement("option");
        opt.value = item.id;
        opt.textContent = item.label;
        og.appendChild(opt);
      }
      sel.appendChild(og);
    }
    $("protoCount").textContent = `${state.entryMap.size} programs`;
  }

  // ---------- Pyodide Boot ----------
  function loadScript(src) {
    return new Promise((resolve, reject) => {
      const s = document.createElement("script");
      s.src = src;
      s.onload = resolve;
      s.onerror = () => reject(new Error(`Failed to load ${src}`));
      document.head.appendChild(s);
    });
  }

  async function initApp() {
    try {
      const pyFiles = [
        "__init__.py", "chronio_isa.py", "asm.py", "chio.py",
        "chronio_iss.py", "chio_timing.py", "playground_bridge.py",
      ];
      const [manifest, pyTexts, resultsData] = await Promise.all([
        fetch("py/examples/manifest.json").then((r) => {
          if (!r.ok) throw new Error(`HTTP ${r.status} loading manifest.json`);
          return r.json();
        }),
        Promise.all(pyFiles.map((f) => fetch(`py/${f}`).then((r) => {
          if (!r.ok) throw new Error(`HTTP ${r.status} loading py/${f}`);
          return r.text();
        }))),
        fetch("assets/results.json")
          .then((r) => (r.ok ? r.json() : null))
          .catch(() => null),
      ]);

      state.resultsByPath.clear();
      if (resultsData && Array.isArray(resultsData.protocols)) {
        for (const row of resultsData.protocols) {
          for (const fp of row.files || []) state.resultsByPath.set(fp, row);
        }
        const pgCnt = $("pgProtoCount");
        if (pgCnt && resultsData.summary && resultsData.summary.total_protocols != null) {
          pgCnt.textContent = String(resultsData.summary.total_protocols);
        }
      }

      state.manifest = manifest;
      populateDropdown(manifest);
      await selectProtocol(manifest.default || "i2c", false);

      await loadScript(PYODIDE_CDN);
      const pyodide = await window.loadPyodide();
      pyodide.FS.mkdirTree("/sw");
      pyFiles.forEach((f, i) => pyodide.FS.writeFile(`/sw/${f}`, pyTexts[i]));

      await pyodide.runPythonAsync(`
import sys, json
if "/" not in sys.path:
    sys.path.insert(0, "/")
from sw.playground_bridge import run_playground, compute_break_tper

def run_pg_json(source, tx_json, max_cycles, clk_mhz, od_uio, lanes_json, loopback):
    tx = {int(k): v for k, v in json.loads(tx_json).items()}
    lanes = json.loads(lanes_json)
    return run_playground(
        source=source, tx_fifos=tx, max_cycles=int(max_cycles),
        clk_mhz=float(clk_mhz), open_drain_uio=int(od_uio),
        lanes=lanes, loopback_uart=bool(loopback),
    )

def break_pg_json(source, tx_json, max_cycles, clk_mhz, od_uio, lanes_json):
    tx = {int(k): v for k, v in json.loads(tx_json).items()}
    lanes = json.loads(lanes_json)
    return compute_break_tper(
        source=source, tx_fifos=tx, max_cycles=int(max_cycles),
        clk_mhz=float(clk_mhz), open_drain_uio=int(od_uio), lanes=lanes,
    )
`);

      state.pyodide = pyodide;
      state.pyReady = true;
      $("pyStatus").classList.add("ready");
      $("pyStatusText").textContent = "Pyodide Ready · 60 MHz";
      $("runBtn").disabled = false;
      $("breakBtn").disabled = false;
      await runNow();
    } catch (err) {
      $("pyStatus").classList.add("error");
      $("pyStatusText").textContent = "Load failed";
      $("timingNotes").innerHTML = `<div class="tn-fail">${escapeHtml(String(err))}</div>`;
    }
  }

  // ---------- Event Wiring ----------
  function wireEvents() {
    $("protocolSelect").addEventListener("change", (e) => selectProtocol(e.target.value, true));
    $("resetBtn").addEventListener("click", () => {
      if (state.currentEntry) selectProtocol(state.currentEntry.id, true);
    });
    $("runBtn").addEventListener("click", runNow);
    $("breakBtn").addEventListener("click", onBreakClick);

    const ta = $("codeInput");
    ta.addEventListener("input", () => {
      state.errLine = null;
      $("errBanner").classList.remove("open");
      resetBreak();
      syncEditorOverlay();
    });
    ta.addEventListener("scroll", () => {
      $("codeHighlight").scrollTop = ta.scrollTop;
      $("codeHighlight").scrollLeft = ta.scrollLeft;
      $("codeGutter").scrollTop = ta.scrollTop;
    });
    ta.addEventListener("mousemove", (e) => {
      const rect = ta.getBoundingClientRect();
      const ln = Math.floor((e.clientY - rect.top - 12 + ta.scrollTop) / 20) + 1;
      updateHoverLine(ln);
    });
    ta.addEventListener("click", () => {
      updateHoverLine(ta.value.slice(0, ta.selectionStart).split("\n").length);
    });
    ta.addEventListener("keyup", () => {
      updateHoverLine(ta.value.slice(0, ta.selectionStart).split("\n").length);
    });
    ta.addEventListener("keydown", (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
        e.preventDefault();
        runNow();
      }
    });

    document.querySelectorAll(".subtab").forEach((tab) => {
      tab.addEventListener("click", () => {
        document.querySelectorAll(".subtab").forEach((t) => t.classList.remove("active"));
        tab.classList.add("active");
        state.auxTab = tab.dataset.aux;
        if (state.lastResult) renderAux(state.lastResult.res);
      });
    });

    $("fidelityToggle").addEventListener("click", (e) => {
      const open = $("fidelityDrawer").classList.toggle("open");
      e.currentTarget.setAttribute("aria-expanded", open ? "true" : "false");
    });

    // Zoom & pan
    const wrap = $("waveWrap");
    $("zoomInBtn").addEventListener("click", () => {
      const center = state.view.startClk + state.view.visibleClks / 2;
      state.view.visibleClks = Math.max(40, state.view.visibleClks * 0.65);
      state.view.startClk = Math.max(0, Math.min(state.view.totalClks - state.view.visibleClks, center - state.view.visibleClks / 2));
      drawWaveform();
    });
    $("zoomOutBtn").addEventListener("click", () => {
      const center = state.view.startClk + state.view.visibleClks / 2;
      state.view.visibleClks = Math.min(state.view.totalClks, state.view.visibleClks * 1.5);
      state.view.startClk = Math.max(0, Math.min(state.view.totalClks - state.view.visibleClks, center - state.view.visibleClks / 2));
      drawWaveform();
    });
    $("zoomResetBtn").addEventListener("click", () => {
      if (state.lastResult) fitWaveform(state.lastResult.res);
      drawWaveform();
    });

    wrap.addEventListener("wheel", (e) => {
      if (!state.lastResult) return;
      e.preventDefault();
      const rect = wrap.getBoundingClientRect();
      const frac = Math.max(0, Math.min(1, (e.clientX - rect.left - 92) / Math.max(100, rect.width - 106)));
      const anchor = state.view.startClk + frac * state.view.visibleClks;
      state.view.visibleClks = Math.max(40, Math.min(state.view.totalClks, state.view.visibleClks * (e.deltaY > 0 ? 1.25 : 0.8)));
      state.view.startClk = Math.max(0, Math.min(state.view.totalClks - state.view.visibleClks, anchor - frac * state.view.visibleClks));
      drawWaveform();
    }, { passive: false });

    wrap.addEventListener("mousedown", (e) => {
      state.view.dragging = true;
      state.view.dragX = e.clientX;
      state.view.dragStartClk = state.view.startClk;
    });
    window.addEventListener("mouseup", () => { state.view.dragging = false; });
    wrap.addEventListener("mousemove", (e) => {
      if (!state.lastResult) return;
      const rect = wrap.getBoundingClientRect();
      const plotW = Math.max(100, rect.width - 106);
      if (state.view.dragging) {
        const dx = e.clientX - state.view.dragX;
        state.view.startClk = Math.max(
          0,
          Math.min(state.view.totalClks - state.view.visibleClks, state.view.dragStartClk - (dx / plotW) * state.view.visibleClks)
        );
      }
      const x = e.clientX - rect.left - 92;
      state.view.hoverClk = x >= 0 ? state.view.startClk + (x / plotW) * state.view.visibleClks : null;
      drawWaveform();
    });
    wrap.addEventListener("mouseleave", () => {
      state.view.hoverClk = null;
      $("waveCursor").textContent = "Scroll to zoom · drag to pan";
      drawWaveform();
    });
    window.addEventListener("resize", drawWaveform);
  }

  wireEvents();
  drawWaveform();
  initApp();
})();
