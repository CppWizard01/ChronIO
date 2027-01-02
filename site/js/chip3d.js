/* Interactive WebGL2 3D GDS viewer for tt_um_chronio (IHP SG13CMOS5L, 1724 × 711 µm).
   Zero external dependencies: instanced 3D box rendering directly from chip3d.bin. */
(function () {
  const root = document.getElementById("chip-3d");
  if (!root) return;

  const stage = root.querySelector(".c3d-stage");
  const cv = root.querySelector("#c3dCanvas");
  const hud = root.querySelector("#c3dHud");
  const labelLayer = root.querySelector("#c3dLabels");
  const layerBar = root.querySelector("#c3dLayers");
  const explodeEl = root.querySelector("#c3dExplode");
  const explodeVal = root.querySelector("#c3dExplodeVal");
  if (!cv) return;

  const gl = cv.getContext("webgl2", { antialias: true, alpha: false, powerPreference: "high-performance" });
  if (!gl) {
    if (hud) hud.textContent = "WebGL2 unavailable in this browser";
    return;
  }

  /* ---------- Shaders ---------- */
  const VS = `#version 300 es
  precision highp float;
  layout(location=0) in vec3 aPos;
  layout(location=1) in vec3 aNorm;
  layout(location=2) in vec4 aRect; // normalized [x0, y0, x1, y1] in 0..1

  uniform mat4 uMVP;
  uniform vec2 uDie;
  uniform vec2 uZ;       // (z0, z1) in world units
  uniform float uSingle; // 1.0 for substrate single box

  out vec3 vNorm;
  out vec3 vWorld;

  void main() {
    vec2 p0 = uSingle > 0.5 ? vec2(0.0) : aRect.xy;
    vec2 p1 = uSingle > 0.5 ? vec2(1.0) : aRect.zw;
    vec2 xy = mix(p0, p1, aPos.xy) * uDie - uDie * 0.5;
    float z = mix(uZ.x, uZ.y, aPos.z);
    vec3 wpos = vec3(xy.x, z, -xy.y);
    vWorld = wpos;
    vNorm = vec3(aNorm.x, aNorm.z, -aNorm.y);
    gl_Position = uMVP * vec4(wpos, 1.0);
  }`;

  const FS = `#version 300 es
  precision highp float;
  in vec3 vNorm;
  in vec3 vWorld;

  uniform vec3 uColor;
  uniform vec3 uEye;
  uniform float uMetal;

  out vec4 fragColor;

  void main() {
    vec3 N = normalize(vNorm);
    vec3 V = normalize(uEye - vWorld);
    vec3 L1 = normalize(vec3(0.55, 0.85, 0.42));
    vec3 L2 = normalize(vec3(-0.65, 0.45, -0.55));

    float d1 = max(dot(N, L1), 0.0);
    float d2 = max(dot(N, L2), 0.0);
    float hemi = 0.5 + 0.5 * N.y;

    vec3 H1 = normalize(L1 + V);
    float spec = pow(max(dot(N, H1), 0.0), mix(18.0, 56.0, uMetal)) * mix(0.12, 0.48, uMetal);

    // Subtle top-face sheen + side darkening for crisp architectural relief
    float ao = mix(0.72, 1.0, smoothstep(-0.2, 0.9, N.y));
    vec3 col = uColor * (0.28 + 0.22 * hemi + 0.62 * d1 + 0.22 * d2) * ao;
    col += mix(vec3(1.0, 0.97, 0.9), uColor * 1.4, uMetal * 0.5) * spec;

    // Gentle distance fog into obsidian stage
    float dist = length(uEye - vWorld);
    float fog = smoothstep(2.6, 6.2, dist);
    col = mix(col, vec3(0.055, 0.063, 0.082), fog * 0.55);

    fragColor = vec4(pow(max(col, 0.0), vec3(1.0 / 2.1)), 1.0);
  }`;

  function compile(type, src) {
    const s = gl.createShader(type);
    gl.shaderSource(s, src);
    gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
    return s;
  }
  const prog = gl.createProgram();
  gl.attachShader(prog, compile(gl.VERTEX_SHADER, VS));
  gl.attachShader(prog, compile(gl.FRAGMENT_SHADER, FS));
  gl.linkProgram(prog);
  gl.useProgram(prog);

  const U = {
    mvp: gl.getUniformLocation(prog, "uMVP"),
    die: gl.getUniformLocation(prog, "uDie"),
    z: gl.getUniformLocation(prog, "uZ"),
    single: gl.getUniformLocation(prog, "uSingle"),
    color: gl.getUniformLocation(prog, "uColor"),
    eye: gl.getUniformLocation(prog, "uEye"),
    metal: gl.getUniformLocation(prog, "uMetal"),
  };

  /* ---------- Unit box geometry (0..1)^3 ---------- */
  const boxVerts = new Float32Array([
    // +Z (top)
    0,0,1, 0,0,1,  1,0,1, 0,0,1,  1,1,1, 0,0,1,  0,1,1, 0,0,1,
    // -Z (bottom)
    0,1,0, 0,0,-1, 1,1,0, 0,0,-1, 1,0,0, 0,0,-1, 0,0,0, 0,0,-1,
    // +Y (north)
    0,1,1, 0,1,0,  1,1,1, 0,1,0,  1,1,0, 0,1,0,  0,1,0, 0,1,0,
    // -Y (south)
    0,0,0, 0,-1,0, 1,0,0, 0,-1,0, 1,0,1, 0,-1,0, 0,0,1, 0,-1,0,
    // +X (east)
    1,0,1, 1,0,0,  1,0,0, 1,0,0,  1,1,0, 1,0,0,  1,1,1, 1,0,0,
    // -X (west)
    0,0,0, -1,0,0, 0,0,1, -1,0,0, 0,1,1, -1,0,0, 0,1,0, -1,0,0,
  ]);
  const boxIdx = new Uint16Array([
    0,1,2, 0,2,3,  4,5,6, 4,6,7,  8,9,10, 8,10,11,
    12,13,14, 12,14,15,  16,17,18, 16,18,19,  20,21,22, 20,22,23
  ]);

  const vao = gl.createVertexArray();
  gl.bindVertexArray(vao);

  const vbo = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
  gl.bufferData(gl.ARRAY_BUFFER, boxVerts, gl.STATIC_DRAW);
  gl.enableVertexAttribArray(0);
  gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 24, 0);
  gl.enableVertexAttribArray(1);
  gl.vertexAttribPointer(1, 3, gl.FLOAT, false, 24, 12);

  const ebo = gl.createBuffer();
  gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, ebo);
  gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, boxIdx, gl.STATIC_DRAW);

  const instBuf = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, instBuf);
  gl.enableVertexAttribArray(2);
  gl.vertexAttribPointer(2, 4, gl.UNSIGNED_SHORT, true, 8, 0);
  gl.vertexAttribDivisor(2, 1);

  /* ---------- Minimal mat4 helpers ---------- */
  function persp(fovy, asp, near, far) {
    const f = 1 / Math.tan(fovy / 2), nf = 1 / (near - far);
    return new Float32Array([f/asp,0,0,0, 0,f,0,0, 0,0,(far+near)*nf,-1, 0,0,2*far*near*nf,0]);
  }
  function lookAt(e, c, u) {
    let zx = e[0]-c[0], zy = e[1]-c[1], zz = e[2]-c[2];
    let l = Math.hypot(zx, zy, zz) || 1; zx/=l; zy/=l; zz/=l;
    let xx = u[1]*zz - u[2]*zy, xy = u[2]*zx - u[0]*zz, xz = u[0]*zy - u[1]*zx;
    l = Math.hypot(xx, xy, xz) || 1; xx/=l; xy/=l; xz/=l;
    const yx = zy*xz - zz*xy, yy = zz*xx - zx*xz, yz = zx*xy - zy*xx;
    return new Float32Array([
      xx, yx, zx, 0,  xy, yy, zy, 0,  xz, yz, zz, 0,
      -(xx*e[0]+xy*e[1]+xz*e[2]), -(yx*e[0]+yy*e[1]+yz*e[2]), -(zx*e[0]+zy*e[1]+zz*e[2]), 1
    ]);
  }
  function mul(a, b) {
    const o = new Float32Array(16);
    for (let c = 0; c < 4; c++)
      for (let r = 0; r < 4; r++)
        o[c*4+r] = a[r]*b[c*4] + a[4+r]*b[c*4+1] + a[8+r]*b[c*4+2] + a[12+r]*b[c*4+3];
    return o;
  }

  /* ---------- Camera & UI state ---------- */
  function topViewCam() {
    const asp = Math.max(0.5, W / H);
    const dieW = 2.0;
    const dieH = manifest ? 2.0 * (manifest.die.h / manifest.die.w) : 0.824;
    const tanHalf = Math.tan(0.34);
    const d = Math.max((dieH * 0.5 / 0.90) / tanHalf, (dieW * 0.5 / 0.90) / (tanHalf * asp));
    return { yaw: 0.0, pitch: 1.55, dist: d, tx: 0, ty: 0, tz: 0 };
  }
  let cam = { yaw: 0.0, pitch: 1.55, dist: 1.55, tx: 0, ty: 0, tz: 0 };
  let tgt = { ...cam };
  let explode = 0.0;
  const stretch = 6.0;
  let showLabels = true, autoSpin = false;
  let manifest = null, loaded = false, visible = false, raf = 0;
  const layerVis = {};
  const labelEls = [];

  /* ---------- Resize ---------- */
  let W = 1, H = 1;
  function resize() {
    const r = stage.getBoundingClientRect();
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    W = Math.max(1, r.width); H = Math.max(1, r.height);
    cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr);
    gl.viewport(0, 0, cv.width, cv.height);
    needDraw();
  }
  window.addEventListener("resize", resize);

  /* ---------- Pointer orbit / pan / zoom ---------- */
  let drag = null;
  cv.addEventListener("pointerdown", (e) => {
    autoSpin = false;
    cv.setPointerCapture(e.pointerId);
    drag = { id: e.pointerId, x: e.clientX, y: e.clientY, pan: e.button === 2 || e.shiftKey };
  });
  cv.addEventListener("contextmenu", (e) => e.preventDefault());
  cv.addEventListener("pointermove", (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    drag.x = e.clientX; drag.y = e.clientY;
    if (drag.pan) {
      const s = tgt.dist * 0.0014;
      const cy = Math.cos(tgt.yaw), sy = Math.sin(tgt.yaw);
      tgt.tx -= (dx * cy + dy * sy) * s;
      tgt.tz -= (dy * cy - dx * sy) * s;
    } else {
      tgt.yaw -= dx * 0.0065;
      tgt.pitch = Math.max(0.12, Math.min(1.54, tgt.pitch + dy * 0.0065));
    }
    needDraw();
  });
  cv.addEventListener("pointerup", (e) => { if (drag && e.pointerId === drag.id) drag = null; });
  cv.addEventListener("wheel", (e) => {
    e.preventDefault();
    autoSpin = false;
    tgt.dist = Math.max(0.45, Math.min(4.6, tgt.dist * (1 + e.deltaY * 0.001)));
    needDraw();
  }, { passive: false });

  /* ---------- Controls wiring ---------- */
  const resetBtn = root.querySelector("#c3dResetBtn");
  if (resetBtn) {
    resetBtn.addEventListener("click", () => {
      autoSpin = false;
      Object.assign(tgt, topViewCam());
      explode = 0.0;
      if (explodeEl) explodeEl.value = "0";
      if (explodeVal) explodeVal.textContent = "0";
      needDraw();
    });
  }

  if (explodeEl) {
    explodeEl.addEventListener("input", () => {
      explode = +explodeEl.value;
      if (explodeVal) explodeVal.textContent = explode === 0 ? "0" : explode.toFixed(1) + "×";
      needDraw();
    });
  }

  /* ---------- Load binary GDS data ---------- */
  async function loadData() {
    if (loaded) return;
    loaded = true;
    try {
      const [mRes, bRes] = await Promise.all([
        fetch("assets/chip3d.json"),
        fetch("assets/chip3d.bin")
      ]);
      manifest = await mRes.json();
      const buf = await bRes.arrayBuffer();

      gl.bindBuffer(gl.ARRAY_BUFFER, instBuf);
      gl.bufferData(gl.ARRAY_BUFFER, buf, gl.STATIC_DRAW);

      // Build layer toggle pills (grouping sram_base + sram_top under one SRAM pill)
      if (layerBar) {
        layerBar.innerHTML = "";
        const uiLayers = [
          { ids: ["pins"], label: "I/O Pins", rgb: [245, 209, 122] },
          { ids: ["m4"], label: "Metal 4 · PDN", rgb: [209, 168, 97] },
          { ids: ["m3"], label: "Metal 3", rgb: [79, 171, 140] },
          { ids: ["m2"], label: "Metal 2", rgb: [89, 143, 194] },
          { ids: ["stdcells"], label: "Stdcells", rgb: [56, 79, 115] },
          { ids: ["sram_base", "sram_top"], label: "SRAM Macro", rgb: [66, 152, 120] },
        ];
        uiLayers.forEach((u) => {
          u.ids.forEach((id) => (layerVis[id] = true));
          const b = document.createElement("button");
          b.type = "button";
          b.className = "c3d-pill on";
          b.innerHTML = `<i style="background:rgb(${u.rgb.join(",")})"></i>${u.label}`;
          b.addEventListener("click", () => {
            const next = !layerVis[u.ids[0]];
            u.ids.forEach((id) => (layerVis[id] = next));
            b.classList.toggle("on", next);
            needDraw();
          });
          layerBar.appendChild(b);
        });
        // Labels toggle pill in the same bar
        const lbPill = document.createElement("button");
        lbPill.type = "button";
        lbPill.className = "c3d-pill on";
        lbPill.innerHTML = `<i style="background:#c9a45c"></i>Labels`;
        lbPill.addEventListener("click", () => {
          showLabels = !showLabels;
          lbPill.classList.toggle("on", showLabels);
          if (labelLayer) labelLayer.style.display = showLabels ? "" : "none";
          needDraw();
        });
        layerBar.appendChild(lbPill);
      }

      // Build 3D callout labels
      if (labelLayer && manifest.labels) {
        labelLayer.innerHTML = "";
        manifest.labels.forEach((lb) => {
          const el = document.createElement("div");
          el.className = "c3d-callout";
          el.textContent = lb.text;
          labelLayer.appendChild(el);
          labelEls.push({ el, ...lb });
        });
      }

      if (hud) {
        hud.textContent = `IHP SG13CMOS5L · ${manifest.die.w.toFixed(0)} × ${manifest.die.h.toFixed(0)} µm`;
      }
      resize();
      Object.assign(cam, topViewCam());
      Object.assign(tgt, cam);
      needDraw();
    } catch (err) {
      if (hud) hud.textContent = "Could not load 3D GDS dataset";
      console.error(err);
    }
  }

  /* ---------- Render loop ---------- */
  function needDraw() { if (!raf && visible) raf = requestAnimationFrame(render); }

  function render() {
    raf = 0;
    if (!manifest || !visible) return;

    if (autoSpin) tgt.yaw += 0.0022;

    // Smooth camera damping
    let moving = autoSpin;
    for (const k of ["yaw", "pitch", "dist", "tx", "ty", "tz"]) {
      const d = tgt[k] - cam[k];
      if (Math.abs(d) > 0.0004) { cam[k] += d * 0.14; moving = true; }
      else cam[k] = tgt[k];
    }

    const scaleXY = 2.0 / manifest.die.w; // die width = 2.0 world units
    const dieW = manifest.die.w * scaleXY;
    const dieH = manifest.die.h * scaleXY;
    const scaleZ = scaleXY * stretch;

    const ex = cam.tx + cam.dist * Math.cos(cam.pitch) * Math.sin(cam.yaw);
    const ey = cam.ty + cam.dist * Math.sin(cam.pitch);
    const ez = cam.tz + cam.dist * Math.cos(cam.pitch) * Math.cos(cam.yaw);

    const proj = persp(0.68, W / H, 0.05, 25.0);
    const view = lookAt([ex, ey, ez], [cam.tx, cam.ty, cam.tz], [0, 1, 0]);
    const mvp = mul(proj, view);

    gl.enable(gl.DEPTH_TEST);
    gl.enable(gl.CULL_FACE);
    gl.clearColor(0.055, 0.063, 0.082, 1.0);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);

    gl.useProgram(prog);
    gl.bindVertexArray(vao);
    gl.uniformMatrix4fv(U.mvp, false, mvp);
    gl.uniform2f(U.die, dieW, dieH);
    gl.uniform3f(U.eye, ex, ey, ez);

    // 1. Silicon substrate slab
    gl.uniform1f(U.single, 1.0);
    gl.uniform2f(U.z, -0.025, 0.0);
    gl.uniform3f(U.color, 0.09, 0.11, 0.15);
    gl.uniform1f(U.metal, 0.2);
    gl.drawElements(gl.TRIANGLES, 36, gl.UNSIGNED_SHORT, 0);

    // 2. Instanced GDS layers
    gl.uniform1f(U.single, 0.0);
    const layerIdxMap = { stdcells: 0, sram_base: 0, m2: 1, m3: 2, sram_top: 2.6, m4: 3, pins: 3.6 };

    for (const L of manifest.layers) {
      if (!layerVis[L.id] || L.count === 0) continue;
      const idx = layerIdxMap[L.id] || 0;
      const gap = idx * explode * 0.024;
      const z0 = L.z0 * scaleZ + gap;
      const z1 = L.z1 * scaleZ + gap;
      gl.uniform2f(U.z, z0, z1);
      gl.uniform3f(U.color, L.color[0], L.color[1], L.color[2]);
      gl.uniform1f(U.metal, L.id === "stdcells" ? 0.18 : 0.72);

      // Re-bind attribute pointer with layer byte offset (8 bytes per rect)
      gl.bindBuffer(gl.ARRAY_BUFFER, instBuf);
      gl.vertexAttribPointer(2, 4, gl.UNSIGNED_SHORT, true, 8, L.offset * 8);
      gl.drawElementsInstanced(gl.TRIANGLES, 36, gl.UNSIGNED_SHORT, 0, L.count);
    }

    // 3. Project 3D callout labels
    if (showLabels && labelEls.length) {
      const topGap = 3.6 * explode * 0.024;
      for (const lb of labelEls) {
        const wx = lb.x * scaleXY - dieW * 0.5;
        const wy = lb.z * scaleZ + topGap + 0.03;
        const wz = -(lb.y * scaleXY - dieH * 0.5);
        const cx = mvp[0]*wx + mvp[4]*wy + mvp[8]*wz + mvp[12];
        const cy = mvp[1]*wx + mvp[5]*wy + mvp[9]*wz + mvp[13];
        const cw = mvp[3]*wx + mvp[7]*wy + mvp[11]*wz + mvp[15];
        if (cw > 0.1) {
          const sx = (cx / cw * 0.5 + 0.5) * W;
          const sy = (1 - (cy / cw * 0.5 + 0.5)) * H;
          lb.el.style.transform = `translate(-50%, -50%) translate(${sx.toFixed(1)}px, ${sy.toFixed(1)}px)`;
          lb.el.style.opacity = (sx > 20 && sx < W - 20 && sy > 20 && sy < H - 20) ? "1" : "0";
        } else {
          lb.el.style.opacity = "0";
        }
      }
    }

    if (moving) raf = requestAnimationFrame(render);
  }

  new IntersectionObserver(([e]) => {
    visible = e.isIntersecting;
    if (visible) { loadData(); resize(); needDraw(); }
  }, { rootMargin: "200px 0px" }).observe(root);
})();
