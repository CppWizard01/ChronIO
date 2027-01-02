/* Hero dial — a guilloché watch face whose hand steps through the four barrel lanes,
   floating in a field of "sand" that is densest at the bezel and thins outwards. */
(function () {
  const cv = document.getElementById("dial");
  if (!cv) return;
  const ctx = cv.getContext("2d");
  const wrap = cv.parentElement;
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  let W = 0, H = 0, dpr = 1, visible = true;
  let mx = 0, my = 0, tmx = 0, tmy = 0;

  const C = {
    ink: "20,24,31",
    bronze: "138,90,36",
    gold: "201,164,92",
    lanes: ["138,90,36", "138,90,36", "138,90,36", "138,90,36"],
    names: ["L0", "L1", "L2", "L3"]
  };
  const SANS = '-apple-system, BlinkMacSystemFont, "SF Pro Display", "Inter", sans-serif';
  const TONES = [`rgb(${C.bronze})`, `rgb(${C.gold})`, `rgb(${C.ink})`];
  const MONO = '"SF Mono", ui-monospace, "JetBrains Mono", monospace';

  /* ------------------------------------------------------------------
     Sand field (separate, larger canvas behind the dial)
     ------------------------------------------------------------------ */
  const sand = document.createElement("canvas");
  sand.className = "sand";
  sand.setAttribute("aria-hidden", "true");
  wrap.insertBefore(sand, cv);
  const sctx = sand.getContext("2d");
  let SW = 0, SH = 0, sdpr = 1;
  const REACH = 2.5; // canvas half-size in units of the dial radius
  const PARTS = [];

  function seedSand() {
    PARTS.length = 0;
    const N = 16000;
    for (let i = 0; i < N; i++) {
      // distance from dial centre in dial radii: dense at the rim, exponential fall-off
      let d;
      do { d = 0.97 + -Math.log(1 - Math.random()) * 0.46; } while (d > REACH - 0.05);
      const near = Math.max(0, 1 - (d - 1) / 1.2);
      const r = Math.random();
      PARTS.push({
        a: Math.random() * Math.PI * 2,
        d,
        s: 0.6 + Math.random() * (0.6 + near * 1.0),
        o: (0.3 + Math.random() * 0.6) * (0.35 + near * 0.65),
        tone: r < 0.62 ? 0 : r < 0.94 ? 1 : 2,
        ph: Math.random() * Math.PI * 2,
        sp: 0.6 + Math.random() * 0.8
      });
    }
  }

  function resize() {
    const r = cv.getBoundingClientRect();
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    W = r.width; H = r.height;
    cv.width = W * dpr; cv.height = H * dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    const sr = sand.getBoundingClientRect();
    sdpr = Math.min(window.devicePixelRatio || 1, 1.5);
    SW = sr.width; SH = sr.height;
    sand.width = SW * sdpr; sand.height = SH * sdpr;
    sctx.setTransform(sdpr, 0, 0, sdpr, 0, 0);
    drawSand();
  }
  seedSand();
  window.addEventListener("resize", () => { resize(); req(); });
  resize();

  window.addEventListener("pointermove", (e) => {
    tmx = e.clientX / innerWidth - 0.5;
    tmy = e.clientY / innerHeight - 0.5;
  });

  new IntersectionObserver(([e]) => { visible = e.isIntersecting; if (visible) req(); }).observe(cv);

  const TONES_UNUSED = null;
  // Static: drawn once (and on resize), never animated
  function drawSand() {
    sctx.clearRect(0, 0, SW, SH);
    const cx = SW / 2, cy = SH / 2;
    const R = (W / 1.3 / 2) * 0.96;
    for (let k = 0; k < 3; k++) {
      sctx.fillStyle = TONES[k];
      for (let i = 0; i < PARTS.length; i++) {
        const p = PARTS[i];
        if (p.tone !== k) continue;
        const x = cx + Math.cos(p.a) * p.d * R;
        const y = cy + Math.sin(p.a) * p.d * R;
        const edge = 1 - Math.pow(p.d / REACH, 2.2);
        sctx.globalAlpha = p.o * edge;
        if (p.s < 1.1) sctx.fillRect(x, y, p.s, p.s);
        else { sctx.beginPath(); sctx.arc(x, y, p.s * 0.5, 0, 6.2832); sctx.fill(); }
      }
    }
    sctx.globalAlpha = 1;
  }

  /* ------------------------------------------------------------------
     Dial
     ------------------------------------------------------------------ */
  function arcText(str, radius, startAng, size, color, spacing) {
    ctx.save();
    ctx.font = `500 ${size}px ${MONO}`;
    ctx.fillStyle = color;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    let a = startAng;
    for (const ch of str) {
      ctx.save();
      ctx.rotate(a);
      ctx.translate(0, -radius);
      ctx.fillText(ch, 0, 0);
      ctx.restore();
      a += spacing / radius;
    }
    ctx.restore();
  }
  function rr(x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath();
  }
  function ring(r) { ctx.beginPath(); ctx.arc(0, 0, r, 0, Math.PI * 2); ctx.stroke(); }

  // quartz-style stepping hand with a small overshoot
  function stepEase(p) {
    if (p >= 1) return 1;
    const s = 1.9;
    p = p - 1;
    return p * p * ((s + 1) * p + s) + 1;
  }

  const STEP_MS = 1100;
  let t0 = performance.now(), last = t0;
  let raf = 0;
  function req() { if (!raf) raf = requestAnimationFrame(draw); }

  function draw(now) {
    raf = 0;
    const t = (now - t0) / 1000;
    const dt = Math.min(0.1, (now - last) / 1000); last = now;
    mx += (tmx - mx) * 0.04; my += (tmy - my) * 0.04;

    ctx.clearRect(0, 0, W, H);
    const cx = W / 2, cy = H / 2;
    // canvas is 130% of the dial box so the drop shadow is never clipped into a box
    const R = Math.min(W, H) / 2 / 1.3 * 0.96;

    ctx.save();
    ctx.translate(cx, cy);

    // --- case: soft shadow + gilded bezel
    ctx.save();
    ctx.shadowColor = "rgba(90, 58, 16, 0.22)";
    ctx.shadowBlur = R * 0.22;
    ctx.shadowOffsetY = R * 0.05;
    ctx.fillStyle = "#e9d9b4";
    ctx.beginPath(); ctx.arc(0, 0, R, 0, Math.PI * 2); ctx.fill();
    ctx.restore();

    const bz = ctx.createLinearGradient(-R, -R, R, R);
    bz.addColorStop(0, "#f4e3b8"); bz.addColorStop(0.35, "#b98d45"); bz.addColorStop(0.6, "#8a5a24"); bz.addColorStop(1, "#e6cb8c");
    ctx.strokeStyle = bz; ctx.lineWidth = R * 0.034;
    ring(R * 0.983);
    ctx.lineWidth = 1; ctx.strokeStyle = "rgba(112, 71, 27, 0.5)";
    ring(R * 0.9655);

    // --- face
    const face = ctx.createRadialGradient(-R * 0.25, -R * 0.35, R * 0.05, 0, 0, R * 0.965);
    face.addColorStop(0, "#fffefa");
    face.addColorStop(0.7, "#f7f1e4");
    face.addColorStop(1, "#ebe2cf");
    ctx.fillStyle = face;
    ctx.beginPath(); ctx.arc(0, 0, R * 0.9655, 0, Math.PI * 2); ctx.fill();

    // inner ring accents
    ctx.lineWidth = 0.9;
    ctx.strokeStyle = `rgba(${C.gold},0.8)`;
    ring(R * 0.905);
    ctx.strokeStyle = `rgba(${C.gold},0.55)`;
    ring(R * 0.79); ring(R * 0.745);

    // --- minute track: 240 ticks (4 lanes × 60)
    for (let i = 0; i < 240; i++) {
      const a = (i / 240) * Math.PI * 2;
      const major = i % 20 === 0, quarter = i % 60 === 0, mid = i % 4 === 0;
      const r1 = R * 0.952;
      const r0 = quarter ? R * 0.9 : major ? R * 0.915 : mid ? R * 0.93 : R * 0.94;
      ctx.strokeStyle = quarter ? `rgba(${C.bronze},1)` : `rgba(${C.ink},${major ? 0.7 : mid ? 0.4 : 0.2})`;
      ctx.lineWidth = quarter ? 2.4 : major ? 1.3 : 0.7;
      ctx.beginPath();
      ctx.moveTo(Math.sin(a) * r0, -Math.cos(a) * r0);
      ctx.lineTo(Math.sin(a) * r1, -Math.cos(a) * r1);
      ctx.stroke();
    }

    ctx.textAlign = "center"; ctx.textBaseline = "middle";

    // --- step state
    const elapsed = now - t0;
    const step = Math.floor(elapsed / STEP_MS);
    const p = Math.min(1, (elapsed % STEP_MS) / 380);
    const handA = ((step - 1 + (reduce ? 1 : stepEase(p))) / 4) * Math.PI * 2;
    const lane = ((step % 4) + 4) % 4;

    // --- lane labels, lit while issuing
    ctx.font = `600 ${R * 0.068}px ${SANS}`;
    for (let i = 0; i < 4; i++) {
      const a = (i / 4) * Math.PI * 2;
      const r = R * 0.848;
      ctx.fillStyle = i === lane ? `rgb(${C.lanes[i]})` : `rgba(${C.ink},0.5)`;
      ctx.fillText(C.names[i], Math.sin(a) * r, -Math.cos(a) * r);
    }

    // --- lane arcs, centred on each label
    ctx.lineCap = "round";
    for (let i = 0; i < 4; i++) {
      const a0 = (i / 4) * Math.PI * 2 - Math.PI / 2 - Math.PI / 4 + 0.08;
      const a1 = a0 + Math.PI / 2 - 0.16;
      const active = i === lane;
      ctx.strokeStyle = `rgba(${C.lanes[i]},${active ? 1 : 0.28})`;
      ctx.lineWidth = active ? 3 : 1.2;
      ctx.beginPath(); ctx.arc(0, 0, R * 0.725, a0, a1); ctx.stroke();
    }

    // --- guilloché ring (gold)
    const ph = reduce ? 0 : t * 0.12;
    const N = 36;
    ctx.lineWidth = 0.7;
    for (let i = 0; i < N; i++) {
      const off = (i / N) * Math.PI * 2;
      ctx.strokeStyle = `rgba(${C.bronze},${0.2 + 0.14 * Math.sin(off * 2 + ph * 3)})`;
      ctx.beginPath();
      for (let s = 0; s <= 360; s += 2) {
        const th = (s / 180) * Math.PI;
        const r = R * (0.585 + 0.105 * Math.sin(10 * th + off + ph + mx * 0.8));
        const x = Math.cos(th) * r, y = Math.sin(th) * r;
        s === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
      }
      ctx.closePath();
      ctx.stroke();
    }
    ctx.strokeStyle = `rgba(${C.bronze},0.55)`;
    ctx.lineWidth = 1;
    ring(R * 0.455);

    // --- quatrefoil rings (four lanes)
    const M = 28;
    for (let j = 1; j <= M; j++) {
      const base = (j / M) * R * 0.43;
      const amp = R * 0.018 * Math.sin((j / M) * Math.PI) * (1 + my * 0.6);
      ctx.strokeStyle = `rgba(${C.ink},${0.06 + 0.1 * (j / M)})`;
      ctx.lineWidth = 0.6;
      ctx.beginPath();
      for (let s = 0; s <= 360; s += 2) {
        const th = (s / 180) * Math.PI;
        const r = base + amp * Math.sin(4 * th + j * 0.22 - ph * 2 + handA * 0.25);
        const x = Math.cos(th) * r, y = Math.sin(th) * r;
        s === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
      }
      ctx.closePath();
      ctx.stroke();
    }

    // --- issue window at 3 o'clock
    const wx = R * 0.26, ww = R * 0.17, wh = R * 0.11;
    ctx.fillStyle = "#fffdf8";
    ctx.strokeStyle = `rgba(${C.bronze},0.75)`;
    ctx.lineWidth = 1.2;
    rr(wx, -wh / 2, ww, wh, 6); ctx.fill(); ctx.stroke();
    ctx.fillStyle = `rgb(${C.lanes[lane]})`;
    ctx.font = `700 ${R * 0.055}px ${MONO}`;
    ctx.fillText("L" + lane, wx + ww / 2, 1);

    // --- signature at 6 o'clock
    ctx.font = `600 ${R * 0.056}px ${SANS}`;
    ctx.fillStyle = `rgba(${C.ink},0.88)`;
    ctx.fillText("ChronIO", 0, R * 0.255);

    // --- sweep hand (thin, ink)
    ctx.save();
    ctx.rotate(t * 0.12);
    ctx.strokeStyle = `rgba(${C.ink},0.5)`;
    ctx.lineWidth = 1;
    ctx.lineCap = "round";
    ctx.beginPath(); ctx.moveTo(0, 0); ctx.lineTo(0, -R * 0.42); ctx.stroke();
    ctx.restore();

    // --- lane hand (bronze) with soft shadow
    ctx.save();
    ctx.rotate(handA);
    ctx.shadowColor = "rgba(40,25,5,0.3)";
    ctx.shadowBlur = 6;
    ctx.shadowOffsetY = 2;
    ctx.strokeStyle = `rgb(${C.bronze})`;
    ctx.fillStyle = `rgb(${C.bronze})`;
    ctx.lineCap = "round";
    ctx.lineWidth = 2.2;
    ctx.beginPath(); ctx.moveTo(0, R * 0.15); ctx.lineTo(0, -R * 0.89); ctx.stroke();
    ctx.beginPath(); ctx.arc(0, R * 0.11, R * 0.022, 0, Math.PI * 2); ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(-R * 0.014, -R * 0.62); ctx.lineTo(0, -R * 0.72); ctx.lineTo(R * 0.014, -R * 0.62); ctx.lineTo(0, -R * 0.54); ctx.closePath();
    ctx.fill();
    ctx.restore();

    // --- centre cap
    ctx.fillStyle = "#fffdf8";
    ctx.beginPath(); ctx.arc(0, 0, R * 0.027, 0, Math.PI * 2); ctx.fill();
    ctx.strokeStyle = `rgb(${C.bronze})`; ctx.lineWidth = 2;
    ctx.beginPath(); ctx.arc(0, 0, R * 0.027, 0, Math.PI * 2); ctx.stroke();

    // --- glass reflection
    const gl = ctx.createLinearGradient(-R * 0.6, -R * 0.9, R * 0.3, R * 0.2);
    gl.addColorStop(0, "rgba(255,255,255,0.38)");
    gl.addColorStop(0.45, "rgba(255,255,255,0.06)");
    gl.addColorStop(1, "rgba(255,255,255,0)");
    ctx.fillStyle = gl;
    ctx.beginPath(); ctx.arc(0, 0, R * 0.95, Math.PI * 1.05, Math.PI * 1.72); ctx.bezierCurveTo(R * 0.4, -R * 0.4, -R * 0.4, -R * 0.1, -R * 0.95, 0); ctx.fill();

    ctx.restore();
    if (visible && !reduce) req();
  }

  if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => { resize(); req(); });
  req();
})();
