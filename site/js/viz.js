/* Interactive figures for the ChronIO write-up. Vanilla canvas / DOM, no dependencies. */
(function () {
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;

  const DARK = {
    bg: "#ffffff", fg: "#14181f", dim: "rgba(20,24,31,0.54)", faint: "rgba(201,164,92,0.34)", grid: "rgba(201,164,92,0.18)",
    gilt: "#8a5a24", hi: "#70471b", bad: "#b8292f", good: "#2d6a4f",
    lanes: ["#8a5a24", "#14181f", "#2d6a4f", "#b04a2f"]
  };
  const PAPER = {
    bg: "#ffffff", fg: "#14181f", dim: "rgba(20,24,31,0.54)", faint: "rgba(201,164,92,0.34)", grid: "rgba(201,164,92,0.18)",
    gilt: "#8a5a24", hi: "#70471b", bad: "#b8292f", good: "#2d6a4f",
    lanes: ["#8a5a24", "#14181f", "#2d6a4f", "#b04a2f"]
  };

  /* ---------- canvas helper ---------- */
  function fit(cv) {
    const H = +(cv.dataset.h || (cv.dataset.h = cv.getAttribute("height")));
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const W = cv.clientWidth || cv.parentElement.clientWidth;
    cv.style.height = H + "px";
    cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr);
    const ctx = cv.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return { ctx, W, H };
  }
  function onVisible(el, fn, opts) {
    const io = new IntersectionObserver((es) => es.forEach((e) => fn(e.isIntersecting, e)), opts || { threshold: 0.15 });
    io.observe(el);
    return io;
  }
  const mono = (px, w = 400) => `${w} ${px}px "SF Mono", ui-monospace, "JetBrains Mono", monospace`;
  const serif = (px, it = false) => `${it ? "italic " : ""}600 ${px}px -apple-system, BlinkMacSystemFont, "Inter", sans-serif`;
  function rrect(ctx, x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath();
  }
  function hexA(hex, a) {
    const n = parseInt(hex.slice(1), 16);
    return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
  }
  let resizeFns = [];
  let rT;
  window.addEventListener("resize", () => { clearTimeout(rT); rT = setTimeout(() => resizeFns.forEach((f) => f()), 120); });

  /* =====================================================================
     II · Barrel pipeline occupancy
     ===================================================================== */
  (function barrel() {
    const cv = $("#barrel"); if (!cv) return;
    const P = DARK;
    const stages = ["F1", "F2", "ID", "EX"];
    const stageNames = ["Fetch 1", "Fetch 2", "Decode", "Execute"];
    const COLS = 9, NOW = 5;
    let cycle = 7, frac = 0, playing = !reduce, trace = -1, last = 0, vis = false;
    const TICK = 900;
    const laneBase = [0x000, 0x00F, 0x020, 0x030];
    const laneLen = [15, 17, 16, 12];

    function draw() {
      const { ctx, W, H } = fit(cv);
      const L = 78, R = 18, T = 50, B = 32;
      const gridW = W - L - R;
      const cw = gridW / COLS;
      const rh = (H - T - B) / 4;
      ctx.clearRect(0, 0, W, H);

      // soft horizontal row dividers
      stages.forEach((s, i) => {
        const ry = T + rh * i;
        ctx.strokeStyle = "rgba(20,24,31,0.06)";
        ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(L, ry); ctx.lineTo(W - R, ry); ctx.stroke();

        ctx.textBaseline = "middle"; ctx.textAlign = "left";
        ctx.fillStyle = P.fg; ctx.font = mono(11.5, 600);
        ctx.fillText(s, 18, ry + rh / 2 - 7);
        ctx.fillStyle = P.dim;
        ctx.font = '500 9.5px -apple-system, BlinkMacSystemFont, "Inter", sans-serif';
        ctx.fillText(stageNames[i], 18, ry + rh / 2 + 9);
      });
      ctx.strokeStyle = "rgba(20,24,31,0.06)";
      ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(L, T + rh * 4); ctx.lineTo(W - R, T + rh * 4); ctx.stroke();

      // CYCLE column header
      ctx.fillStyle = P.dim; ctx.font = mono(9.5, 500);
      ctx.textAlign = "left"; ctx.textBaseline = "middle";
      ctx.fillText("CYCLE", 18, T - 20);

      // Soft rounded NOW highlight column (behind tiles)
      const nx = L + NOW * cw;
      rrect(ctx, nx + 1, T - 32, cw - 2, rh * 4 + 38, 10);
      ctx.fillStyle = "rgba(138,90,36,0.055)";
      ctx.fill();
      ctx.strokeStyle = "rgba(138,90,36,0.22)";
      ctx.lineWidth = 1;
      ctx.stroke();

      // Sliding tiles
      ctx.save();
      ctx.beginPath(); ctx.rect(L, 0, gridW, H); ctx.clip();
      const off = frac * cw;
      for (let k = -1; k <= COLS; k++) {
        const c = cycle - NOW + k;
        const x = L + k * cw - off;
        const isNow = c === cycle;
        ctx.fillStyle = isNow ? P.gilt : P.dim;
        ctx.font = mono(isNow ? 11 : 10, isNow ? 600 : 400);
        ctx.textAlign = "center"; ctx.textBaseline = "middle";
        ctx.fillText(String(c), x + cw / 2, T - 20);

        for (let s = 0; s < 4; s++) {
          const lane = (((c - s) % 4) + 4) % 4;
          const inst = Math.floor((c - s) / 4);
          const y = T + rh * s;
          const col = P.lanes[lane];
          const isDim = trace >= 0 && trace !== lane;
          const tx = x + 5, ty = y + 7, tw = cw - 10, th = rh - 14;

          ctx.save();
          ctx.globalAlpha = isDim ? 0.14 : 1;
          rrect(ctx, tx, ty, tw, th, 7);
          if (isNow) {
            ctx.save();
            ctx.shadowColor = "rgba(20,24,31,0.08)";
            ctx.shadowBlur = 7;
            ctx.shadowOffsetY = 2;
            ctx.fillStyle = "#ffffff";
            ctx.fill();
            ctx.restore();
            rrect(ctx, tx, ty, tw, th, 7);
            ctx.fillStyle = hexA(col, 0.14);
            ctx.fill();
            ctx.strokeStyle = hexA(col, 0.92);
            ctx.lineWidth = 1.6;
            ctx.stroke();
          } else {
            ctx.fillStyle = hexA(col, 0.055);
            ctx.fill();
            ctx.strokeStyle = hexA(col, 0.24);
            ctx.lineWidth = 1;
            ctx.stroke();
          }
          if (tw > 30) {
            ctx.fillStyle = isNow ? col : hexA(col, 0.78);
            ctx.font = mono(Math.min(12.5, tw * 0.26), isNow ? 600 : 500);
            ctx.fillText("L" + lane, x + cw / 2, y + rh / 2 - 7);
            ctx.fillStyle = hexA(col, isNow ? 0.78 : 0.52);
            ctx.font = mono(Math.min(10, tw * 0.21), 400);
            ctx.fillText("i" + inst, x + cw / 2, y + rh / 2 + 9);
          }
          ctx.restore();
        }
      }

      // trace one instruction's diagonal path + writeback → next fetch
      if (trace >= 0) {
        let c0 = cycle - 5;
        while ((((c0) % 4) + 4) % 4 !== trace) c0++;
        const pt = (c, s) => [L + (c - cycle + NOW) * cw - off + cw / 2, T + rh * s + rh / 2];
        const col = P.lanes[trace];
        ctx.strokeStyle = col; ctx.lineWidth = 1.8; ctx.setLineDash([]);
        ctx.beginPath();
        for (let s = 0; s < 4; s++) {
          const [px, py] = pt(c0 + s, s);
          s ? ctx.lineTo(px, py) : ctx.moveTo(px, py);
        }
        ctx.stroke();
        const [ex, ey] = pt(c0 + 3, 3), [fx, fy] = pt(c0 + 4, 0);
        ctx.setLineDash([4, 4]);
        ctx.beginPath();
        ctx.moveTo(ex + 6, ey - 12);
        ctx.bezierCurveTo(ex + cw * 0.65, ey - rh * 1.5, fx - cw * 0.25, fy + rh * 1.15, fx, fy + 16);
        ctx.stroke();
        ctx.setLineDash([]);

        // white-backed pill label clamped inside canvas
        const label = "retire → next fetch · 0 hazards";
        ctx.font = mono(9.5, 500);
        const lw = ctx.measureText(label).width + 14;
        const lh = 20;
        const lx = Math.max(L + 6, Math.min(fx + 10, W - R - lw - 6));
        const ly = T + rh * 0.92;
        rrect(ctx, lx, ly - lh / 2, lw, lh, 10);
        ctx.fillStyle = "rgba(255,255,255,0.95)";
        ctx.fill();
        ctx.strokeStyle = hexA(col, 0.45);
        ctx.lineWidth = 1;
        ctx.stroke();
        ctx.fillStyle = col;
        ctx.textAlign = "left"; ctx.textBaseline = "middle";
        ctx.fillText(label, lx + 7, ly);
      }
      ctx.restore();

      // Clean NOW pill below column
      const pw = 42, ph = 16, py = H - B + 16;
      rrect(ctx, nx + cw / 2 - pw / 2, py - ph / 2, pw, ph, 8);
      ctx.fillStyle = P.gilt;
      ctx.fill();
      ctx.fillStyle = "#ffffff";
      ctx.font = mono(9, 600);
      ctx.textAlign = "center"; ctx.textBaseline = "middle";
      ctx.fillText("NOW", nx + cw / 2, py + 0.5);
    }

    function updateState() {
      $("#barrelCycle").textContent = cycle;
      const cells = $$("#laneState > div");
      for (let l = 0; l < 4; l++) {
        const s = (((cycle - l) % 4) + 4) % 4;
        const inst = Math.floor((cycle - s) / 4);
        const pc = laneBase[l] + (((inst % laneLen[l]) + laneLen[l]) % laneLen[l]);
        cells[l].querySelector(".pc").textContent = "0x" + pc.toString(16).toUpperCase().padStart(3, "0");
        cells[l].querySelector(".pc").style.color = P.lanes[l];
        cells[l].querySelector(".st").textContent = "in " + stages[s];
      }
    }

    function loop(now) {
      if (!vis) return;
      if (playing) {
        if (!last) last = now;
        const d = now - last;
        frac = Math.min(1, d / TICK);
        frac = 1 - Math.pow(1 - Math.min(1, frac * 1.6), 3); // eased slide
        if (d >= TICK) { cycle++; frac = 0; last = now; updateState(); }
      }
      draw();
      requestAnimationFrame(loop);
    }

    $("#barrelPlay").addEventListener("click", (e) => {
      playing = !playing; last = 0; frac = 0;
      e.target.textContent = playing ? "Pause" : "Play";
      e.target.classList.toggle("on", playing);
    });
    $("#barrelStep").addEventListener("click", () => {
      playing = false; frac = 0; cycle++; updateState(); draw();
      const b = $("#barrelPlay"); b.textContent = "Play"; b.classList.remove("on");
    });
    $$("#barrelLegend .lane-chip").forEach((ch) => ch.addEventListener("click", () => {
      const l = +ch.dataset.lane;
      trace = trace === l ? -1 : l;
      $$("#barrelLegend .lane-chip").forEach((c) => {
        c.classList.toggle("on", +c.dataset.lane === trace);
        c.classList.toggle("dimmed", trace >= 0 && +c.dataset.lane !== trace);
      });
      draw();
    }));
    if (!playing) { const b = $("#barrelPlay"); b.textContent = "Play"; b.classList.remove("on"); }
    updateState(); draw();
    resizeFns.push(draw);
    onVisible(cv, (v) => { vis = v; if (v) { last = 0; requestAnimationFrame(loop); } });
  })();

  /* =====================================================================
     III · Relative delay vs absolute .at scheduling
     ===================================================================== */
  (function timing() {
    const cv = $("#timing"); if (!cv) return;
    const P = PAPER;
    const jit = $("#jit"), tper = $("#tper");
    const NB = 22;
    let seed = 7, anim = 0, raf = 0;
    const bits = [0, 1, 0, 1, 1, 0, 0, 1, 0, 1, 1, 1, 0, 0, 1, 0, 1, 0, 0, 1, 1, 0, 1];
    function rng() { seed = (seed * 1103515245 + 12345) & 0x7fffffff; return seed / 0x7fffffff; }

    function compute() {
      const J = +jit.value, T = +tper.value;
      const s0 = seed;
      const rel = [0], abs = [0];
      const late = T < 4;
      const Teff = Math.max(T, 4);
      for (let k = 1; k <= NB; k++) {
        rel.push(rel[k - 1] + T + Math.round(rng() * J));
        abs.push(late ? abs[k - 1] + Teff : k * T);
      }
      seed = s0;
      return { rel, abs, J, T, late };
    }

    function draw() {
      const { ctx, W, H } = fit(cv);
      const d = compute();
      const L = 180, R = 24;
      const span = NB * d.T * 1.0 + NB * d.J * 0.5 + d.T;
      const xs = (c) => L + (c / span) * (W - L - R) * Math.min(1, anim);
      const sx = (c) => L + (c / span) * (W - L - R);
      ctx.clearRect(0, 0, W, H);

      const rows = [
        { y: 70, lbl: "IDEAL GRID", sub: "k · TPER" },
        { y: 170, lbl: "DELAY LOOP", sub: "edge += TPER + code path" },
        { y: 270, lbl: ".AT", sub: "TCMP += TPER" }
      ];
      // ideal grid lines
      for (let k = 0; k <= NB; k++) {
        const x = sx(k * d.T);
        if (x > W - R) break;
        ctx.strokeStyle = P.grid; ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(x, 40); ctx.lineTo(x, H - 30); ctx.stroke();
        ctx.strokeStyle = P.faint;
        ctx.beginPath(); ctx.moveTo(x, rows[0].y - 10); ctx.lineTo(x, rows[0].y + 10); ctx.stroke();
      }
      ctx.textAlign = "left"; ctx.textBaseline = "middle";
      rows.forEach((r) => {
        ctx.fillStyle = P.fg; ctx.font = mono(10.5, 500); ctx.fillText(r.lbl, 20, r.y - 7);
        ctx.fillStyle = P.dim; ctx.font = mono(9.5); ctx.fillText(r.sub, 20, r.y + 9);
      });

      function wave(times, y, col, errCol) {
        ctx.save();
        ctx.beginPath(); ctx.rect(L - 2, 0, (W - L - R) * Math.min(1, anim) + 4, H); ctx.clip();
        const hgt = 22;
        ctx.strokeStyle = col; ctx.lineWidth = 1.6;
        ctx.beginPath();
        let lvl = 1;
        ctx.moveTo(L - 10, y - hgt / 2);
        for (let k = 0; k < NB; k++) {
          const x = sx(times[k]);
          const nl = bits[k];
          const yy = nl ? y - hgt / 2 : y + hgt / 2;
          ctx.lineTo(x, lvl ? y - hgt / 2 : y + hgt / 2);
          ctx.lineTo(x, yy);
          lvl = nl;
        }
        ctx.lineTo(sx(times[NB]), lvl ? y - hgt / 2 : y + hgt / 2);
        ctx.stroke();
        if (errCol) {
          for (let k = 1; k <= NB; k++) {
            const xi = sx(k * d.T), xa = sx(times[k]);
            if (Math.abs(xa - xi) < 0.5) continue;
            ctx.fillStyle = hexA(errCol, 0.16);
            ctx.fillRect(Math.min(xi, xa), y + hgt / 2 + 8, Math.abs(xa - xi), 6);
            ctx.fillStyle = errCol;
            ctx.fillRect(xa - 0.5, y + hgt / 2 + 6, 1, 10);
          }
        }
        ctx.restore();
      }
      wave(d.rel, rows[1].y, P.bad, P.bad);
      wave(d.abs, rows[2].y, d.late ? P.bad : P.good, d.late ? P.bad : null);

      // axis
      ctx.fillStyle = P.dim; ctx.font = mono(9.5); ctx.textAlign = "left";
      ctx.fillText("0", L, H - 16);
      ctx.textAlign = "right";
      ctx.fillText(`${Math.round(span)} clocks · ${(span / 60).toFixed(2)} µs`, W - R, H - 16);

      const errRel = (d.rel[NB] - NB * d.T) * 16.667;
      const errAbs = (d.abs[NB] - NB * d.T) * 16.667;
      $("#driftRel").textContent = fmtNs(errRel);
      $("#driftAbs").textContent = fmtNs(errAbs);
      $("#driftAbs").className = "v " + (d.late ? "bad" : "good");
      $("#jitV").textContent = "0–" + d.J;
      $("#tperV").textContent = d.T;
      const baud = 60e6 / d.T;
      $("#baudV").textContent = baud >= 1e6 ? (baud / 1e6).toFixed(3) + " Mbaud" : (baud / 1e3).toFixed(1) + " kbaud";
      $("#lateLamp").classList.toggle("lit", d.late);
    }
    function fmtNs(ns) { return ns >= 1000 ? (ns / 1000).toFixed(2) + " µs" : Math.round(ns) + " ns"; }

    function play() {
      cancelAnimationFrame(raf);
      if (reduce) { anim = 1; draw(); return; }
      anim = 0; const t0 = performance.now();
      const step = (now) => { anim = Math.min(1, (now - t0) / 1800); anim = 1 - Math.pow(1 - anim, 3); draw(); if (anim < 1) raf = requestAnimationFrame(step); };
      raf = requestAnimationFrame(step);
    }
    jit.addEventListener("input", () => { anim = 1; draw(); });
    tper.addEventListener("input", () => { anim = 1; draw(); });
    $("#timeReseed").addEventListener("click", () => { seed = (Math.random() * 1e9) | 0; play(); });
    resizeFns.push(draw);
    anim = 0; draw();
    let played = false;
    onVisible(cv, (v) => { if (v && !played) { played = true; play(); } }, { threshold: 0.4 });
  })();

  /* =====================================================================
     IV · Link lab — line code, stuffing, CRC
     ===================================================================== */
  (function linkLab() {
    const cv = $("#linewave"); if (!cv) return;
    const P = DARK;
    let bytes = [0x7E, 0x0F];
    let lc = "manchester", st = "usb", crc = "crc32";

    const LC = {
      nrz: "NRZ", nrz_inv: "NRZ inv", nrzi: "NRZI", manchester: "Manchester",
      manchester_thomas: "Manchester (Thomas)", biphase_m: "Biphase-M", biphase_s: "Biphase-S", miller: "Miller"
    };
    const TWO = { manchester: 1, manchester_thomas: 1, biphase_m: 1, biphase_s: 1, miller: 1 };
    const ST = { off: "Off", usb: "USB · 6 ones", can: "CAN · 5 same" };
    const CRC = {
      usb16: { n: "CRC-16/USB", w: 16, poly: 0xA001, init: 0xFFFF, xo: 0xFFFF },
      modbus: { n: "CRC-16/Modbus", w: 16, poly: 0xA001, init: 0xFFFF, xo: 0x0000 },
      crc32: { n: "CRC-32/IEEE", w: 32, poly: 0xEDB88320, init: 0xFFFFFFFF, xo: 0xFFFFFFFF }
    };

    function opts(host, map, cur, set) {
      host.innerHTML = "";
      Object.entries(map).forEach(([k, v]) => {
        const b = document.createElement("button");
        b.className = "ctl" + (k === cur() ? " on" : "");
        b.textContent = typeof v === "string" ? v : v.n;
        b.onclick = () => { set(k); $$(".ctl", host).forEach((x) => x.classList.remove("on")); b.classList.add("on"); render(); };
        host.appendChild(b);
      });
    }
    opts($("#lcOpts"), LC, () => lc, (k) => (lc = k));
    opts($("#stOpts"), ST, () => st, (k) => (st = k));
    opts($("#crcOpts"), CRC, () => crc, (k) => (crc = k));

    const dataBits = () => bytes.flatMap((b) => [0, 1, 2, 3, 4, 5, 6, 7].map((i) => (b >> i) & 1));

    function stuff(bits) {
      const out = [];
      if (st === "off") return bits.map((b) => ({ b, s: false }));
      let run = 0, prev = -1;
      for (const b of bits) {
        out.push({ b, s: false });
        if (st === "usb") {
          run = b ? run + 1 : 0;
          if (run === 6) { out.push({ b: 0, s: true }); run = 0; }
        } else {
          run = b === prev ? run + 1 : 1; prev = b;
          if (run === 5) { const sb = 1 - b; out.push({ b: sb, s: true }); prev = sb; run = 1; }
        }
      }
      return out;
    }

    function encode(seq) {
      const halves = [];
      let lvl = 1, prevBit = 1;
      for (const { b } of seq) {
        switch (lc) {
          case "nrz": halves.push(b, b); break;
          case "nrz_inv": halves.push(1 - b, 1 - b); break;
          case "nrzi": if (!b) lvl = 1 - lvl; halves.push(lvl, lvl); break;
          case "manchester": halves.push(b ? 0 : 1, b ? 1 : 0); break;
          case "manchester_thomas": halves.push(b ? 1 : 0, b ? 0 : 1); break;
          case "biphase_m": lvl = 1 - lvl; halves.push(lvl); if (b) lvl = 1 - lvl; halves.push(lvl); break;
          case "biphase_s": lvl = 1 - lvl; halves.push(lvl); if (!b) lvl = 1 - lvl; halves.push(lvl); break;
          case "miller":
            if (b) { halves.push(lvl); lvl = 1 - lvl; halves.push(lvl); }
            else { if (!prevBit) lvl = 1 - lvl; halves.push(lvl, lvl); }
            prevBit = b; break;
        }
      }
      return halves;
    }

    function crcCalc() {
      const c = CRC[crc];
      let r = c.init >>> 0;
      for (const byte of bytes) {
        r = (r ^ byte) >>> 0;
        for (let i = 0; i < 8; i++) r = (r & 1) ? ((r >>> 1) ^ c.poly) >>> 0 : r >>> 1;
      }
      r = (r ^ c.xo) >>> 0;
      if (c.w === 16) r &= 0xFFFF;
      return r;
    }

    function renderBits() {
      const host = $("#payloadBits"); host.innerHTML = "";
      dataBits().forEach((b, i) => {
        const el = document.createElement("button");
        el.className = "bit" + (b ? " one" : "") + (i === 8 ? " gap" : "");
        el.textContent = b;
        el.title = `byte ${i >> 3}, bit ${i & 7}`;
        el.onclick = () => { bytes[i >> 3] ^= 1 << (i & 7); render(); };
        host.appendChild(el);
      });
    }

    function render() {
      renderBits();
      const seq = stuff(dataBits());
      const sh = $("#streamBits"); sh.innerHTML = "";
      let nst = 0;
      seq.forEach((x) => {
        const el = document.createElement("span");
        el.className = "bit" + (x.b ? " one" : "") + (x.s ? " stuffed" : "");
        el.textContent = x.b; if (x.s) nst++;
        sh.appendChild(el);
      });
      $("#stuffNote").textContent = st === "off" ? "· stuffer off" : `· ${nst} bit${nst === 1 ? "" : "s"} inserted`;

      // waveform
      const halves = encode(seq);
      const { ctx, W, H } = fit(cv);
      ctx.clearRect(0, 0, W, H);
      const L = 20, R = 20, top = 56, hgt = 70;
      const n = seq.length;
      const bw = (W - L - R) / n;
      seq.forEach((x, i) => {
        const x0 = L + i * bw;
        if (x.s) { ctx.fillStyle = hexA(P.bad, 0.18); ctx.fillRect(x0, 22, bw, H - 40); }
        ctx.strokeStyle = P.grid; ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(x0, 22); ctx.lineTo(x0, H - 18); ctx.stroke();
        if (TWO[lc]) {
          ctx.setLineDash([1, 3]); ctx.strokeStyle = P.faint;
          ctx.beginPath(); ctx.moveTo(x0 + bw / 2, top - 6); ctx.lineTo(x0 + bw / 2, top + hgt + 6); ctx.stroke();
          ctx.setLineDash([]);
        }
        ctx.fillStyle = x.s ? P.bad : P.dim; ctx.font = mono(Math.min(11, bw * 0.55)); ctx.textAlign = "center"; ctx.textBaseline = "middle";
        ctx.fillText(x.b, x0 + bw / 2, 36);
      });
      ctx.strokeStyle = P.gilt; ctx.lineWidth = 1.8; ctx.lineJoin = "miter";
      ctx.beginPath();
      const yOf = (v) => (v ? top : top + hgt);
      let prev = halves[0];
      ctx.moveTo(L, yOf(prev));
      halves.forEach((v, j) => {
        const x = L + (j * bw) / 2;
        if (v !== prev) { ctx.lineTo(x, yOf(prev)); ctx.lineTo(x, yOf(v)); }
        prev = v;
      });
      ctx.lineTo(W - R, yOf(prev));
      ctx.stroke();
      ctx.fillStyle = P.dim; ctx.font = mono(9.5); ctx.textAlign = "left";
      ctx.fillText(`${LC[lc].toUpperCase()} · ${n} bit periods${TWO[lc] ? " · 2-phase" : ""}`, L, H - 6);

      // CRC
      const c = CRC[crc], v = crcCalc();
      $("#crcVal").textContent = "0x" + v.toString(16).toUpperCase().padStart(c.w / 4, "0");
      $("#crcSub").textContent = `${c.n} · reflected poly 0x${c.poly.toString(16).toUpperCase()} · over ${bytes.map((b) => "0x" + b.toString(16).toUpperCase().padStart(2, "0")).join(" ")}`;

      // generated .chio
      const flags = [];
      if (TWO[lc]) flags.push("two_phase");
      if (st === "usb") flags.push("stuff_len=6");
      if (st === "can") flags.push("stuff_len=5", "stuff_same");
      if (c.w === 32) flags.push("crc32");
      const lines = [
        `<span class="t-dir">.linecode</span> ${lc}`,
        `<span class="t-dir">.lccfg</span> ${flags.join(" ") || "<span class='t-cm'>// defaults</span>"}`,
        `<span class="t-dir">.set</span> <span class="t-reg">POLYL</span> = <span class="t-num">0x${(c.poly & 0xFFFF).toString(16).toUpperCase().padStart(4, "0")}</span>`
      ];
      if (c.w === 32) lines.push(`<span class="t-dir">.set</span> <span class="t-reg">POLYH</span> = <span class="t-num">0x${(c.poly >>> 16).toString(16).toUpperCase().padStart(4, "0")}</span>`);
      lines.push(`<span class="t-op">crc.rst</span>`, `<span class="t-op">out.ser</span> <span class="t-reg">pins</span>, <span class="t-num">16</span>  <span class="t-cm">// stream it</span>`);
      $("#chioOut").innerHTML = lines.join("\n");
    }
    render();
    resizeFns.push(render);
  })();

  /* =====================================================================
     V · Program listing, word decoder, UART run
     ===================================================================== */
  (function program() {
    const host = $("#progSrc"); if (!host) return;
    const P = DARK;
    const FCOL = ["#8a5a24", "#14181f", "#2d6a4f"];
    const SUBCOL = ["#b04a2f", "#c9a45c", "#4b607f", "#70471b", "#3d7a64", "#8a6d3b", "#5c636e"];

    function hl(src) {
      if (!src) return "";
      const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;");
      let code = src, cm = "";
      const ci = src.indexOf("//");
      if (ci >= 0) { code = src.slice(0, ci); cm = src.slice(ci); }
      let h = esc(code)
        .replace(/(^|\s)(\.[a-z]+)/g, '$1<span class="t-dir">$2</span>')
        .replace(/^(\s*)([a-z_]+:)/, '$1<span class="t-lbl">$2</span>')
        .replace(/^(\s+)([a-z]+)((?:\.[a-z]+)*)/, (m, s, op, mod) => `${s}<span class="t-op">${op}</span><span class="t-mod">${mod}</span>`)
        .replace(/\b(0x[0-9A-Fa-f]+|\d+)\b/g, '<span class="t-num">$1</span>')
        .replace(/\b(R[0-7]|TCMP|TPER|ISR|OSR|pins|TX|RX)\b/g, '<span class="t-reg">$1</span>');
      return h + (cm ? `<span class="t-cm">${esc(cm)}</span>` : "");
    }

    const rows = [];
    CHIO.program.forEach((ln) => {
      if (ln.lane !== undefined) {
        const d = document.createElement("div"); d.className = "src-lane"; d.textContent = ln.title; host.appendChild(d); return;
      }
      const el = document.createElement("div");
      el.className = "src-line" + (ln.w ? "" : " nohex");
      const pc = ln.pc !== undefined ? String(ln.pc).padStart(2, "0") : "";
      const srcHtml = ln.cont ? `<span class="t-cm">    ↳ ${ln.note}</span>` : hl(ln.src) + (ln.note && !ln.cont ? `<span class="t-cm">  · ${ln.note}</span>` : "");
      el.innerHTML = `<span class="pc">${pc}</span><span class="hex">${ln.w || ""}</span><span>${srcHtml}</span>`;
      if (ln.w) el.addEventListener("click", () => { stopRun(); select(ln, el); });
      host.appendChild(el);
      rows.push({ ln, el });
    });

    // bit cells
    const wb = $("#wbits"), wi = $("#widx");
    for (let i = 31; i >= 0; i--) {
      const c = document.createElement("div"); c.className = "wbit"; wb.appendChild(c);
      const x = document.createElement("div"); x.textContent = i % 4 === 3 || i === 0 ? i : ""; wi.appendChild(x);
    }
    const cells = $$(".wbit", wb);

    // atlas (optional)
    const atlas = $("#atlas");
    if (atlas) {
      CHIO.opcodes.forEach((o) => {
        const d = document.createElement("div");
        d.className = "op"; d.dataset.op = o.hx;
        d.innerHTML = `<div class="hx">0x${o.hx.toString(16).toUpperCase().padStart(2, "0")}</div><div class="mn">${o.mn}</div><div class="ds">${o.ds}</div>`;
        d.addEventListener("click", () => {
          const r = rows.find((r) => r.ln.w && (parseInt(r.ln.w, 16) >>> 27) === o.hx);
          if (r) { stopRun(); select(r.ln, r.el); r.el.scrollIntoView({ block: "nearest", behavior: "smooth" }); }
        });
        atlas.appendChild(d);
      });
    }

    function interp(op, name, v) {
      if (op === 0x08 && (name === "dst" || name === "src")) return CHIO.sfr[v] || "";
      if (op === 0x08 && name === "op") return ["NONE", "INV", "BREV", "BSWAP"][v];
      if (op === 0x0C && name === "fn") return CHIO.alu[v];
      if (op === 0x0C && (name === "rd" || name === "rs")) return "R" + v;
      if (op === 0x0B && name === "rd") return "R" + v;
      if (op === 0x01 && name === "cond") return CHIO.cond[v];
      if (op === 0x01 && name === "addr") return "→ " + v;
      if (op === 0x05 && name === "dst") return ["pins", "pindirs", "pc", "null", "isr"][v] || "null";
      if (op === 0x06 && name === "src") return ["pins", "null", "ones", "osr", "tstamp"][v] || "null";
      if ((op === 0x05 || op === 0x06 || op === 0x0F) && name === "cnt") return (v || 16) + " bit" + ((v || 16) > 1 ? "s" : "");
      if (name === "at") return v ? ".at — wait for TCMP" : "immediate";
      if (op === 0x07 && name === "dir") return v ? "PINDIRS" : "PINS";
      if (op === 0x10 && (name === "count" || name === "len")) return String(v || 16);
      if (op === 0x0B && name === "imm16") return String(v);
      if (op === 0x04 && name === "mode") return ["1-pin", "2-pin", "sync-word", "internal"][v] || "nop";
      if (op === 0x00 && name === "sub") return ["NOP", "HALT", "IRQ", "SIG", "CLR", "TRIG", "BRK", "SYNC"][v] || "NOP";
      return "";
    }

    let selEl = null;
    function select(ln, el) {
      if (selEl) selEl.classList.remove("sel");
      selEl = el; el.classList.add("sel");
      const w = parseInt(ln.w, 16) >>> 0;
      const op = w >>> 27;
      const o = CHIO.opcodes.find((x) => x.hx === op);
      const fields = [["OPCODE", 31, 27, FCOL[0], o ? o.mn : "NOP"], ["DELAY", 26, 22, FCOL[1]], ["SIDESET", 21, 19, FCOL[2]]];
      if (o) o.f.forEach((f, i) => fields.push([f[0], f[1], f[2], f[0].startsWith("rsvd") ? "rgba(29,29,31,0.14)" : SUBCOL[i % SUBCOL.length]]));
      const colOf = new Array(32);
      fields.forEach(([, hi, lo, col]) => { for (let b = lo; b <= hi; b++) colOf[b] = col; });
      cells.forEach((c, i) => {
        const bit = 31 - i, v = (w >>> bit) & 1;
        c.textContent = v; c.classList.toggle("one", !!v);
        c.style.setProperty("--f", colOf[bit] || "rgba(29,29,31,0.14)");
      });
      $("#wordSrc").innerHTML = `<span class="hexbig">0x${ln.w}</span>${hl((ln.cont ? "" : ln.src).trim()) || `<span class="t-cm">${ln.note}</span>`}`;
      const fh = $("#fields"); fh.innerHTML = "";
      fields.forEach(([name, hi, lo, col, forced]) => {
        if (name.startsWith("rsvd")) return;
        const v = (w >>> lo) & ((1 << (hi - lo + 1)) - 1);
        const meaning = forced || interp(op, name, v);
        const d = document.createElement("div"); d.className = "field";
        d.innerHTML = `<i style="background:${col}"></i><span class="fn">${name}</span><span class="fr">[${hi}${hi !== lo ? ":" + lo : ""}]</span><span class="fv">${v}${meaning ? `<span>${meaning}</span>` : ""}</span>`;
        fh.appendChild(d);
      });
      if (atlas) $$(".op", atlas).forEach((a) => a.classList.toggle("on", +a.dataset.op === op));
    }
    const first = rows.find((r) => r.ln.ex === "start");
    select(first.ln, first.el);

    /* --- UART run --- */
    const cv = $("#uartwave");
    let runTimer = null, runState = null;
    const exRow = (k) => rows.find((r) => r.ln.ex === k);

    function parseByte() {
      const s = $("#byteIn").value.trim();
      let v = /^0x/i.test(s) ? parseInt(s, 16) : s.length === 1 && isNaN(+s) ? s.charCodeAt(0) : parseInt(s, 10);
      if (isNaN(v)) v = 0xC5;
      return v & 0xFF;
    }

    function drawWave(nShown, byte) {
      const { ctx, W, H } = fit(cv);
      ctx.clearRect(0, 0, W, H);
      const L = 10, R = 10, top = 38, bot = 92;
      const labels = ["IDLE", "START", "d0", "d1", "d2", "d3", "d4", "d5", "d6", "d7", "STOP", "IDLE"];
      const levels = [1, 0, ...[0, 1, 2, 3, 4, 5, 6, 7].map((i) => (byte >> i) & 1), 1, 1];
      const bw = (W - L - R) / labels.length;
      labels.forEach((lb, i) => {
        const x = L + i * bw;
        ctx.strokeStyle = P.grid; ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(x, 20); ctx.lineTo(x, H - 18); ctx.stroke();
        ctx.fillStyle = i < nShown ? (i >= 2 && i <= 9 ? P.fg : P.dim) : "rgba(29,29,31,0.22)";
        ctx.font = mono(Math.min(10, bw * 0.24)); ctx.textAlign = "center";
        ctx.fillText(lb, x + bw / 2, 14);
        if (i >= 2 && i <= 9 && i < nShown) { ctx.fillStyle = P.gilt; ctx.font = mono(12, 500); ctx.fillText(levels[i], x + bw / 2, H - 6); }
      });
      ctx.strokeStyle = P.gilt; ctx.lineWidth = 1.8;
      ctx.beginPath();
      const y = (v) => (v ? top : bot);
      ctx.moveTo(L, y(levels[0]));
      for (let i = 0; i < Math.min(nShown, labels.length); i++) {
        const x = L + i * bw;
        if (i > 0 && levels[i] !== levels[i - 1]) { ctx.lineTo(x, y(levels[i - 1])); ctx.lineTo(x, y(levels[i])); }
        ctx.lineTo(x + bw, y(levels[i]));
      }
      ctx.stroke();
      if (nShown < labels.length && nShown > 0) {
        const x = L + nShown * bw;
        ctx.fillStyle = P.gilt; ctx.beginPath(); ctx.arc(x, y(levels[nShown - 1]), 3, 0, Math.PI * 2); ctx.fill();
      }
    }

    function stopRun() {
      clearTimeout(runTimer); runTimer = null;
      rows.forEach((r) => r.el.classList.remove("exec"));
      $("#runUart").textContent = "Run ▸";
    }

    function run() {
      stopRun();
      const byte = parseByte();
      $("#byteIn").value = "0x" + byte.toString(16).toUpperCase().padStart(2, "0");
      const seq = [
        ["pull", 1], ["sync", 1], ["start", 2],
        ...[0, 1, 2, 3, 4, 5, 6, 7].flatMap((i) => [["loop", 2 + i], ["data", 3 + i]]),
        ["stop", 11], ["wait", 11], ["jmp", 12]
      ];
      let k = 0;
      $("#runUart").textContent = "Running…";
      const tick = () => {
        rows.forEach((r) => r.el.classList.remove("exec"));
        if (k >= seq.length) { stopRun(); drawWave(12, byte); return; }
        const [ex, shown] = seq[k];
        const r = exRow(ex);
        r.el.classList.add("exec");
        select(r.ln, r.el);
        const top = r.el.offsetTop - host.clientHeight / 2;
        host.scrollTo({ top, behavior: "smooth" });
        drawWave(shown, byte);
        $("#uartReadout").innerHTML = ex === "data"
          ? `bit d${shown - 3} = <b>${(byte >> (shown - 3)) & 1}</b> · fires when TIME reaches TCMP, then TCMP += 521`
          : ex === "start" ? `start bit · <b>set.at</b> waits for TCMP, then drives TX low`
          : `TPER = 521 clocks = 8.683 µs per bit · 0.03 % baud error`;
        k++;
        runTimer = setTimeout(tick, ex === "loop" ? 160 : 420);
      };
      tick();
    }
    $("#runUart").addEventListener("click", () => (runTimer ? stopRun() : run()));
    $("#byteIn").addEventListener("keydown", (e) => { if (e.key === "Enter") run(); });
    drawWave(12, 0xC5);
    resizeFns.push(() => drawWave(12, parseByte()));
  })();

  /* =====================================================================
     VI · RTL captures
     ===================================================================== */
  (function captures() {
    const stage = $("#capStage"), tabs = $("#capTabs"); if (!stage) return;
    CHIO.captures.forEach((c, i) => {
      const img = new Image(); img.src = "assets/img/" + c.f; img.alt = c.n + " waveform"; img.loading = "lazy";
      if (!i) img.className = "on";
      stage.appendChild(img);
      const b = document.createElement("button"); b.className = "ctl" + (i ? "" : " on"); b.textContent = c.n;
      b.onclick = () => {
        $$("img", stage).forEach((x, j) => x.classList.toggle("on", j === i));
        $$(".ctl", tabs).forEach((x, j) => x.classList.toggle("on", j === i));
        $("#capText").textContent = c.d;
      };
      tabs.appendChild(b);
    });
    $("#capText").textContent = CHIO.captures[0].d;
  })();

  /* =====================================================================
     VII · drand blind draw
     ===================================================================== */
  (function trial() {
    const box = $("#trialBox"); if (!box) return;
    const pool = $("#pool");
    const D = CHIO.drand;
    D.pool.forEach((p) => { const c = document.createElement("div"); c.className = "pchip"; c.dataset.p = p; c.innerHTML = `${p}<span class="ord"></span>`; pool.appendChild(c); });
    const steps = $$(".tstep", box), rowsEl = $$("#results tbody tr");
    let timers = [];
    const at = (ms, fn) => timers.push(setTimeout(fn, ms));

    function reset() {
      timers.forEach(clearTimeout); timers = [];
      steps.forEach((s) => s.classList.remove("on"));
      $$(".pchip", pool).forEach((c) => { c.className = "pchip"; c.querySelector(".ord").textContent = ""; });
      rowsEl.forEach((r) => r.classList.remove("on"));
      $("#beacon").innerHTML = '<span class="dim">awaiting round 35196645…</span>';
    }
    function play() {
      reset();
      if (reduce) { finish(); return; }
      let t = 200;
      at(t, () => steps[0].classList.add("on")); t += 900;
      at(t, () => { steps[1].classList.add("on"); $("#beacon").innerHTML = '<span class="dim">GET /public/35196645 → </span><b>425 Too Early</b>'; }); t += 1300;
      at(t, () => {
        steps[2].classList.add("on");
        const hex = D.randomness; let i = 0;
        const typer = () => { i += 2; $("#beacon").innerHTML = '<span class="dim">randomness </span><b>' + hex.slice(0, i) + "</b>" + '<span class="dim">' + hex.slice(i).replace(/./g, "·") + "</span>"; if (i < hex.length) timers.push(setTimeout(typer, 22)); };
        typer();
      }); t += 1300;
      at(t, () => steps[3].classList.add("on")); t += 300;
      const chips = $$(".pchip", pool);
      D.drawn.forEach((p, k) => {
        for (let s = 0; s < 4; s++) {
          at(t + s * 70, () => { chips.forEach((c) => c.classList.remove("scan")); const free = chips.filter((c) => !c.classList.contains("drawn")); free[(Math.random() * free.length) | 0].classList.add("scan"); });
        }
        at(t + 300, () => {
          chips.forEach((c) => c.classList.remove("scan"));
          const c = chips.find((c) => c.dataset.p === p); c.classList.add("drawn"); c.querySelector(".ord").textContent = k + 1;
        });
        t += 420;
      });
      at(t, () => chips.forEach((c) => { if (!c.classList.contains("drawn")) c.classList.add("out"); })); t += 400;
      at(t, () => steps[4].classList.add("on"));
      rowsEl.forEach((r, k) => at(t + 150 * k, () => r.classList.add("on")));
    }
    function finish() {
      steps.forEach((s) => s.classList.add("on"));
      $("#beacon").innerHTML = '<span class="dim">randomness </span><b>' + D.randomness + "</b>";
      $$(".pchip", pool).forEach((c) => { const k = D.drawn.indexOf(c.dataset.p); if (k >= 0) { c.classList.add("drawn"); c.querySelector(".ord").textContent = k + 1; } else c.classList.add("out"); });
      rowsEl.forEach((r) => r.classList.add("on"));
    }
    reset();
    $("#trialReplay").addEventListener("click", play);
    let played = false;
    onVisible(box, (v) => { if (v && !played) { played = true; play(); } }, { threshold: 0.35 });
  })();

  /* =====================================================================
     VIII · Gauges, mutation bar
     ===================================================================== */
  (function gauges() {
    const g = $("#gauges"); if (!g) return;
    const R = 62, C = 2 * Math.PI * R;
    $$(".gauge", g).forEach((el) => {
      const v = +el.dataset.v;
      el.querySelector("svg").innerHTML = `
        <circle cx="75" cy="75" r="${R}" fill="none" stroke="rgba(201,164,92,0.28)" stroke-width="5"/>
        <circle class="arc" cx="75" cy="75" r="${R}" fill="none" stroke="#8a5a24" stroke-width="5" stroke-linecap="round"
          transform="rotate(-90 75 75)" stroke-dasharray="${C}" stroke-dashoffset="${C}" style="transition: stroke-dashoffset 1.4s cubic-bezier(.16,1,.3,1)"/>
        <text x="75" y="81" text-anchor="middle" font-family="-apple-system, BlinkMacSystemFont, Inter, sans-serif" font-weight="600" font-size="26" letter-spacing="-0.03em" fill="#14181f">${v % 1 ? v.toFixed(2) : v}<tspan font-size="14" font-weight="500" fill="#5a6270">%</tspan></text>`;
    });
    onVisible(g, (vis) => {
      if (!vis) return;
      $$(".gauge", g).forEach((el, i) => setTimeout(() => { el.querySelector(".arc").style.strokeDashoffset = C * (1 - el.dataset.v / 100); }, i * 140));
    }, { threshold: 0.4 });
    const mb = $("#mutBar");
    onVisible(mb, (vis) => { if (!vis) return; const [a, b, c] = mb.children; a.style.flexGrow = 134; b.style.flexGrow = 2; c.style.flexGrow = 64; }, { threshold: 0.5 });
  })();

  /* =====================================================================
     IX · Timing corners, power donut
     ===================================================================== */
  (function silicon() {
    const host = $("#corners"); if (!host) return;
    const PER = 16.667, SCALE = 20.5;
    const corners = [
      { n: "nom_slow", s: "1.08 V · 125 °C", slack: 0.589, f: 62.19 },
      { n: "nom_typ", s: "1.20 V · 25 °C", slack: 6.577, f: 99.07 },
      { n: "nom_fast", s: "1.32 V · −40 °C", slack: 9.982, f: 149.53 }
    ];
    corners.forEach((c, i) => {
      const path = PER - c.slack;
      const d = document.createElement("div"); d.className = "corner";
      d.innerHTML = `<div class="cn">${c.n}<span>${c.s}</span></div>
        <div class="track"><div class="fill" data-w="${(path / SCALE) * 100}"></div><div class="slack" data-l="${(path / SCALE) * 100}" data-w="${(c.slack / SCALE) * 100}"></div>
        <div class="mark" style="left:${(PER / SCALE) * 100}%" ${i === 0 ? 'data-l="16.67 ns · 60 MHz"' : ""}></div></div>
        <div class="fmax">${c.f.toFixed(2)}<small>MHz · +${c.slack.toFixed(3)} ns</small></div>`;
      host.appendChild(d);
    });
    $$(".slack", host).forEach((s) => (s.style.left = s.dataset.l + "%"));
    onVisible(host, (v) => {
      if (!v) return;
      $$(".fill", host).forEach((f) => (f.style.width = f.dataset.w + "%"));
      $$(".slack", host).forEach((s) => (s.style.width = s.dataset.w + "%"));
    }, { threshold: 0.4 });

    const svg = $("#powerDonut");
    const parts = [[16.34, "#8a5a24"], [3.69, "#2d6a4f"], [0.0325, "#b04a2f"]];
    const tot = 20.06, R = 72, C = 2 * Math.PI * R;
    let acc = 0, html = `<circle cx="90" cy="90" r="${R}" fill="none" stroke="rgba(201,164,92,0.22)" stroke-width="12"/>`;
    parts.forEach(([v, col]) => {
      const len = Math.max((v / tot) * C, 2);
      html += `<circle cx="90" cy="90" r="${R}" fill="none" stroke="${col}" stroke-width="12" stroke-dasharray="${len - 1.5} ${C}" stroke-dashoffset="${-acc}" transform="rotate(-90 90 90)"/>`;
      acc += len;
    });
    html += `<text x="90" y="87" text-anchor="middle" font-family="-apple-system, BlinkMacSystemFont, Inter, sans-serif" font-weight="600" font-size="28" letter-spacing="-0.03em" fill="#14181f">81%</text><text x="90" y="106" text-anchor="middle" font-family="-apple-system, BlinkMacSystemFont, Inter, sans-serif" font-weight="600" font-size="9.5" letter-spacing="1.2" fill="#5a6270">INTERNAL</text>`;
    svg.innerHTML = html;
  })();

  /* =====================================================================
     X · Audio players with real WAV peak waveforms
     ===================================================================== */
  (function audio() {
    const tracks = $$(".track[data-src]"); if (!tracks.length) return;
    const BINS = 120;
    const fmt = (s) => isFinite(s) && s >= 0 ? `${(s / 60) | 0}:${String((s % 60) | 0).padStart(2, "0")}` : "–:––";

    function parseWavPeaks(buf, bins) {
      const dv = new DataView(buf);
      if (dv.byteLength < 44) return null;
      const str = (off, len) => String.fromCharCode(...new Uint8Array(buf, off, len));
      if (str(0, 4) !== "RIFF" || str(8, 4) !== "WAVE") return null;

      let off = 12, audioFormat = 0, numChannels = 0, bitsPerSample = 0, byteRate = 0;
      let dataOff = -1, dataSize = 0;
      while (off + 8 <= dv.byteLength) {
        const id = str(off, 4);
        const size = dv.getUint32(off + 4, true);
        if (id === "fmt " && size >= 16) {
          audioFormat = dv.getUint16(off + 8, true);
          numChannels = dv.getUint16(off + 10, true);
          byteRate = dv.getUint32(off + 16, true);
          bitsPerSample = dv.getUint16(off + 22, true);
        } else if (id === "data") {
          dataOff = off + 8;
          dataSize = Math.min(size, dv.byteLength - dataOff);
          break;
        }
        off += 8 + size + (size & 1);
      }
      if (audioFormat !== 1 || bitsPerSample !== 16 || numChannels < 1 || dataOff < 0 || byteRate <= 0) {
        return null;
      }

      const frameBytes = numChannels * 2;
      const totalFrames = Math.floor(dataSize / frameBytes);
      const peaks = new Float32Array(bins);
      const stride = Math.max(1, Math.floor(totalFrames / (bins * 256)));
      let maxPeak = 0;

      for (let b = 0; b < bins; b++) {
        const f0 = Math.floor((b * totalFrames) / bins);
        const f1 = Math.max(f0 + 1, Math.floor(((b + 1) * totalFrames) / bins));
        let peak = 0;
        for (let f = f0; f < f1; f += stride) {
          const base = dataOff + f * frameBytes;
          for (let ch = 0; ch < numChannels; ch++) {
            const v = Math.abs(dv.getInt16(base + ch * 2, true)) / 32768;
            if (v > peak) peak = v;
          }
        }
        peaks[b] = peak;
        if (peak > maxPeak) maxPeak = peak;
      }
      if (maxPeak > 0) {
        for (let b = 0; b < bins; b++) peaks[b] /= maxPeak;
      }
      return { peaks, duration: dataSize / byteRate };
    }

    const players = tracks.map((el) => {
      const a = new Audio(); a.preload = "metadata"; a.src = el.dataset.src;
      const cv = el.querySelector("canvas"); cv.setAttribute("height", 110);
      const btn = el.querySelector(".play"), pos = el.querySelector(".pos"), time = el.querySelector(".time"), scrub = el.querySelector(".scrub");
      const p = { el, a, cv, btn, pos, time, peaks: null, wavDuration: 0, error: false, raf: 0 };

      const getDur = () => (isFinite(a.duration) && a.duration > 0 ? a.duration : p.wavDuration);
      const updateTime = () => {
        const d = getDur();
        if (d > 0) {
          pos.style.width = Math.min(100, (a.currentTime / d) * 100) + "%";
          time.textContent = `${fmt(a.currentTime)} / ${fmt(d)}`;
        } else {
          time.textContent = `${fmt(a.currentTime)}`;
        }
      };

      const seekAt = (clientX, target) => {
        const d = getDur();
        if (!d) return;
        const r = target.getBoundingClientRect();
        const frac = Math.max(0, Math.min(1, (clientX - r.left) / r.width));
        a.currentTime = frac * d;
        updateTime();
        drawScope(p);
      };

      btn.onclick = () => {
        if (a.paused) {
          players.forEach((o) => o !== p && !o.a.paused && o.a.pause());
          a.play().catch(() => {});
        } else a.pause();
      };
      a.addEventListener("play", () => {
        btn.setAttribute("aria-label", "Pause");
        btn.innerHTML = '<svg viewBox="0 0 16 16"><path d="M3 2h3.5v12H3zM9.5 2H13v12H9.5z"/></svg>';
        loop();
      });
      a.addEventListener("pause", () => {
        btn.setAttribute("aria-label", "Play");
        btn.innerHTML = '<svg viewBox="0 0 16 16"><path d="M3 1.5v13l11-6.5z"/></svg>';
        cancelAnimationFrame(p.raf);
        drawScope(p);
      });
      a.addEventListener("ended", () => { updateTime(); drawScope(p); });
      a.addEventListener("loadedmetadata", updateTime);
      a.addEventListener("timeupdate", () => { updateTime(); if (a.paused) drawScope(p); });
      scrub.addEventListener("click", (e) => seekAt(e.clientX, scrub));
      cv.addEventListener("click", (e) => seekAt(e.clientX, cv));

      function loop() {
        updateTime();
        drawScope(p);
        if (!a.paused) p.raf = requestAnimationFrame(loop);
      }

      drawScope(p);
      fetch(el.dataset.src)
        .then((res) => {
          if (!res.ok) throw new Error("HTTP " + res.status);
          return res.arrayBuffer();
        })
        .then((buf) => {
          const parsed = parseWavPeaks(buf, BINS);
          if (!parsed) throw new Error("Unsupported WAV format");
          p.peaks = parsed.peaks;
          p.wavDuration = parsed.duration;
          updateTime();
          drawScope(p);
        })
        .catch(() => {
          p.error = true;
          drawScope(p);
        });
      return p;
    });

    function drawScope(p) {
      const { ctx, W, H } = fit(p.cv);
      ctx.clearRect(0, 0, W, H);

      // subtle grid & midline
      ctx.strokeStyle = "rgba(20,24,31,0.07)";
      ctx.lineWidth = 1;
      for (let i = 1; i < 8; i++) {
        const gx = (W * i) / 8;
        ctx.beginPath(); ctx.moveTo(gx, 0); ctx.lineTo(gx, H); ctx.stroke();
      }
      ctx.beginPath(); ctx.moveTo(0, H / 2); ctx.lineTo(W, H / 2); ctx.stroke();

      if (!p.peaks) {
        ctx.fillStyle = "rgba(20,24,31,0.42)";
        ctx.font = mono(10.5, 500);
        ctx.textAlign = "center"; ctx.textBaseline = "middle";
        ctx.fillText(p.error ? "Serve over HTTP to load waveform" : "Loading waveform…", W / 2, H / 2);
        return;
      }

      const d = isFinite(p.a.duration) && p.a.duration > 0 ? p.a.duration : p.wavDuration;
      const frac = d > 0 ? Math.max(0, Math.min(1, p.a.currentTime / d)) : 0;
      const padX = 10;
      const usableW = Math.max(1, W - padX * 2);
      const step = usableW / p.peaks.length;
      const gap = 1.5;
      const barW = Math.max(1, step - gap);
      const midY = H / 2;
      const maxH = H * 0.42;

      for (let i = 0; i < p.peaks.length; i++) {
        const x = padX + i * step;
        const barFrac = (i + 0.5) / p.peaks.length;
        const amp = Math.pow(p.peaks[i], 0.85);
        const h = Math.max(2, amp * maxH * 2);
        const r = Math.min(barW / 2, h / 2, 2);
        rrect(ctx, x, midY - h / 2, barW, h, r);
        ctx.fillStyle = barFrac <= frac && frac > 0 ? "#8a5a24" : "rgba(138,90,36,0.25)";
        ctx.fill();
      }

      if (frac > 0) {
        const px = padX + frac * usableW;
        ctx.strokeStyle = "#8a5a24";
        ctx.lineWidth = 1.5;
        ctx.beginPath(); ctx.moveTo(px, 6); ctx.lineTo(px, H - 6); ctx.stroke();
      }
    }
    resizeFns.push(() => players.forEach(drawScope));
  })();
})();
