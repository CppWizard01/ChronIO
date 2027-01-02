/* Page orchestration: reveals, nav state, floorplan, repertoire, strata, lightbox. */
(function () {
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;

  /* ---------- Hero title stagger ---------- */
  const chars = $$(".hero-title .ch");
  chars.forEach((c, i) => {
    c.style.transitionDelay = (0.06 + i * 0.055).toFixed(3) + "s";
  });
  requestAnimationFrame(() => {
    requestAnimationFrame(() => document.body.classList.add("loaded"));
  });

  /* ---------- Reveal on scroll ---------- */
  const rvEls = $$(".rv, .line-rv");
  if (reduce) {
    rvEls.forEach((el) => el.classList.add("in"));
  } else {
    const io = new IntersectionObserver(
      (entries) => {
        entries.forEach((e) => {
          if (e.isIntersecting) {
            e.target.classList.add("in");
            io.unobserve(e.target);
          }
        });
      },
      { threshold: 0.05, rootMargin: "0px 0px -10px 0px" }
    );
    rvEls.forEach((el) => io.observe(el));
  }

  /* ---------- Scroll progress, nav theme, scroll-spy, sidebar ---------- */
  const nav = $("#nav");
  const prog = $("#progress");
  const navLinks = $$("#navIndex a");
  const navCrumb = $("#navCrumb");
  const sidebarToggle = $("#sidebarToggle");
  const sidebarScrim = $("#sidebarScrim");
  const sections = navLinks
    .map((a) => ({ a, el: $(a.getAttribute("href")) }))
    .filter((x) => x.el);
  const paperSections = $$('section[data-theme="paper"]');

  // Overlay sidebar: pops out from the left on load, hides on any click
  function setSidebar(open) {
    document.body.classList.toggle("sidebar-open", open);
    if (sidebarToggle) sidebarToggle.setAttribute("aria-expanded", String(open));
  }
  if (sidebarToggle) sidebarToggle.addEventListener("click", (e) => {
    e.stopPropagation();
    setSidebar(!document.body.classList.contains("sidebar-open"));
  });
  document.addEventListener("click", () => setSidebar(false));
  window.addEventListener("keydown", (e) => { if (e.key === "Escape") setSidebar(false); });
  setTimeout(() => setSidebar(true), reduce ? 0 : 650);

  let ticking = false;
  function onScroll() {
    ticking = false;
    const y = window.scrollY;
    const max = document.documentElement.scrollHeight - window.innerHeight;
    const pct = max > 0 ? Math.min(100, Math.max(0, (y / max) * 100)) : 0;
    if (prog) prog.style.width = pct + "%";
    if (nav) nav.classList.toggle("scrolled", y > 24);

    // Subtle nav tint when overlapping a surface section
    const probeY = y + 60;
    let onPaper = false;
    for (const s of paperSections) {
      const top = s.offsetTop;
      if (probeY >= top && probeY < top + s.offsetHeight) {
        onPaper = true;
        break;
      }
    }
    if (nav) nav.classList.toggle("on-paper", onPaper);

    // Scroll spy
    let active = sections[0] || null;
    const spyY = y + window.innerHeight * 0.3;
    for (const s of sections) {
      if (spyY >= s.el.offsetTop) active = s;
    }
    navLinks.forEach((a) => a.classList.toggle("active", active && active.a === a));
    if (navCrumb && active) navCrumb.textContent = active.a.dataset.title || active.a.textContent.trim();
  }
  window.addEventListener("scroll", () => {
    if (!ticking) {
      ticking = true;
      requestAnimationFrame(onScroll);
    }
  }, { passive: true });
  onScroll();

  /* ---------- II · Logical floorplan hover/click ---------- */
  let selectDiagram = () => {};
  (function floorplan() {
    const floor = $("#floor");
    const detail = $("#floorDetail");
    if (!floor || !detail) return;
    const blocks = $$(".blk", floor);
    function show(blk) {
      const info = CHIO.floor[blk.dataset.d];
      if (!info) return;
      blocks.forEach((b) => b.classList.toggle("on", b === blk));
      detail.innerHTML = `<div class="kicker">${info[0]}</div><div>${info[1]}</div>`;
    }
    blocks.forEach((blk) => {
      blk.addEventListener("mouseenter", () => show(blk));
      blk.addEventListener("click", () => {
        show(blk);
        const diagId = CHIO.floorDiagram && CHIO.floorDiagram[blk.dataset.d];
        if (diagId) selectDiagram(diagId);
      });
    });
  })();

  /* ---------- II · RTL block diagrams viewer ---------- */
  (function schematics() {
    const list = $("#schemList");
    const img = $("#schemImg");
    const title = $("#schemTitle");
    const desc = $("#schemDesc");
    const mod = $("#schemMod");
    const count = $("#schemCount");
    const prev = $("#schemPrev");
    const next = $("#schemNext");
    const itemsData = CHIO.diagrams || [];
    if (!list || !img || !itemsData.length) return;

    let cur = 0;
    const buttons = itemsData.map((d, i) => {
      const b = document.createElement("button");
      b.className = "schem-item";
      b.type = "button";
      b.innerHTML = `<span class="idx">${String(i + 1).padStart(2, "0")}</span><span><span class="sn">${d.n}</span><span class="sm">${d.mod}</span></span>`;
      b.addEventListener("click", () => showIndex(i));
      list.appendChild(b);
      return b;
    });

    function showIndex(idx) {
      cur = (idx + itemsData.length) % itemsData.length;
      const d = itemsData[cur];
      img.src = "assets/diagrams/" + d.f;
      img.alt = d.n + " RTL block diagram";
      if (title) title.textContent = d.n;
      if (desc) desc.textContent = d.d;
      if (mod) mod.textContent = d.mod;
      if (count) count.textContent = `${String(cur + 1).padStart(2, "0")} / ${itemsData.length}`;
      buttons.forEach((b, i) => b.classList.toggle("on", i === cur));
    }

    selectDiagram = (id) => {
      const i = itemsData.findIndex((d) => d.id === id);
      if (i >= 0) {
        showIndex(i);
        buttons[i].scrollIntoView({ block: "nearest", behavior: "smooth" });
        const panel = $("#schematics");
        if (panel) panel.scrollIntoView({ block: "nearest", behavior: "smooth" });
      }
    };

    if (prev) prev.addEventListener("click", () => showIndex(cur - 1));
    if (next) next.addEventListener("click", () => showIndex(cur + 1));
    showIndex(0);
  })();

  /* ---------- Compact protocol summary strip (driven by assets/results.json) ---------- */
  (function protoStrip() {
    const host = $("#protoStrip");
    if (!host) return;

    function renderFromResults(data) {
      const s = data.summary || {};
      const elTotal = $("#statTotalProtocols");
      const elSigrok = $("#statSigrokCount");
      const elHeading = $("#protoCountHeading");
      const elSplit = $("#checkerSplit");
      const elSplitDesc = $("#checkerSplitDesc");
      if (elTotal) elTotal.textContent = String(s.passed ?? s.total_protocols);
      if (elSigrok) elSigrok.textContent = String(s.sigrok);
      if (elHeading) elHeading.textContent = `${s.passed}/${s.total_protocols} verified protocols`;
      if (elSplit) elSplit.textContent = `${s.sigrok} + ${s.ref}`;
      if (elSplitDesc) {
        elSplitDesc.innerHTML =
          `<strong>${s.sigrok}</strong> independently decoded by <code class="i">sigrok-cli 0.7.2</code> ` +
          `(${s.blind} blind draws) + <strong>${s.ref}</strong> via project reference decoders.`;
      }
      const elTiming = $("#timingBreakdown");
      if (elTiming && s.timing_pass != null) {
        elTiming.innerHTML =
          `<strong>${s.timing_pass}</strong> <code class="i">PASS</code>, ` +
          `<strong>${s.timing_assumed}</strong> <code class="i">ASSUMED</code> on pre-loaded TX FIFO, ` +
          `<strong>${s.timing_no_at}</strong> <code class="i">NO_AT</code>, ` +
          `<strong>${s.timing_fail}</strong> <code class="i">FAIL</code> across ${s.total_files} firmware files`;
      }

      const groups = [
        { key: "serial", title: "Serial", span: "pg-4" },
        { key: "network", title: "Network", span: "pg-2" },
        { key: "devices", title: "Devices", span: "pg-3" },
        { key: "pulse", title: "Pulse", span: "pg-3" },
        { key: "debug", title: "Debug", span: "pg-2" },
        { key: "audio", title: "Audio", span: "pg-2" },
        { key: "concurrent", title: "4-Lane Demo", span: "pg-2" },
        { key: "drand", title: "Post-Freeze Blind Draw", span: "pg-6" },
      ];
      host.innerHTML = "";
      groups.forEach((g) => {
        const items = (data.protocols || []).filter((p) => p.family === g.key);
        if (!items.length) return;
        const col = document.createElement("div");
        col.className = "proto-group " + g.span;
        const pills = items.map((p) => {
          const badge = p.blind ? "drand · sigrok" : p.checker;
          const isRef = !p.independent_sigrok && !p.blind;
          const tmin = p.tper_min != null ? ` · TPER_min ${p.tper_min}` : "";
          const tip = `${p.status} · ${p.rate} · ${p.checker}${tmin}`;
          return `<span class="ppill${p.blind ? " blind" : ""}${isRef ? " dir" : ""}" title="${tip}"><strong>${p.name}</strong><em>${badge}</em></span>`;
        }).join("");
        col.innerHTML = `<div class="pg-head">${g.title} · ${items.length}</div><div class="pg-pills">${pills}</div>`;
        host.appendChild(col);
      });
    }

    function renderFallback() {
      if (!CHIO.protocols) return;
      const groups = [
        { key: "core", title: "Core · 9", span: "pg-3" },
        { key: "extra", title: "Extra & Concurrency · 6", span: "pg-3" },
        { key: "pool", title: "Pool Completion · 12", span: "pg-3" },
        { key: "extended", title: "Extended · 31", span: "pg-3" },
        { key: "blind", title: "Post-Freeze Blind Draw · 8", span: "pg-6" },
      ];
      groups.forEach((g) => {
        const items = CHIO.protocols.filter((p) => p.c === g.key);
        const col = document.createElement("div");
        col.className = "proto-group " + g.span;
        const pills = items.map((p) => {
          const badge = p.b || (g.key === "blind" ? "drand · sigrok" : "sigrok");
          const isRef = badge === "ref" || badge === "directed";
          return `<span class="ppill${g.key === "blind" ? " blind" : ""}${isRef ? " dir" : ""}" title="${p.r} — ${p.t}"><strong>${p.n}</strong><em>${badge}</em></span>`;
        }).join("");
        col.innerHTML = `<div class="pg-head">${g.title}</div><div class="pg-pills">${pills}</div>`;
        host.appendChild(col);
      });
    }

    fetch("assets/results.json")
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then(renderFromResults)
      .catch(renderFallback);
  })();

  /* ---------- VIII · Verification strata accordion ---------- */
  (function strata() {
    const host = $("#strata");
    if (!host) return;
    CHIO.strata.forEach((s, i) => {
      const d = document.createElement("div");
      d.className = "stratum" + (i === 0 ? " open" : "");
      d.innerHTML = `<div class="no">0${i + 1}</div>
        <div class="nm">${s.n}</div>
        <div class="q">${s.q}</div>
        <div class="res">${s.r}</div>
        <div class="more"><p>${s.m}</p></div>`;
      d.addEventListener("click", () => d.classList.toggle("open"));
      host.appendChild(d);
    });
  })();

  /* ---------- Lightbox for waveform captures & margin plots ---------- */
  (function lightbox() {
    const lb = document.createElement("div");
    lb.className = "lightbox";
    lb.innerHTML = `<button class="lb-close" aria-label="Close">ESC ×</button><img alt=""><div class="lb-cap"></div>`;
    document.body.appendChild(lb);
    const lbImg = $("img", lb);
    const lbCap = $(".lb-cap", lb);

    function open(src, cap, lightBg = false) {
      lbImg.src = src;
      lbImg.classList.toggle("light-bg", !!lightBg);
      lbCap.textContent = cap || "";
      lb.classList.add("open");
      document.body.style.overflow = "hidden";
    }
    function close() {
      lb.classList.remove("open");
      document.body.style.overflow = "";
    }
    lb.addEventListener("click", (e) => {
      if (e.target === lb || e.target.classList.contains("lb-close")) close();
    });
    window.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && lb.classList.contains("open")) close();
    });

    // Attach to capture stage & margin figures & layout render
    const capStage = $("#capStage");
    if (capStage) {
      capStage.style.cursor = "zoom-in";
      capStage.addEventListener("click", () => {
        const active = $("img.on", capStage);
        if (active) open(active.src, $("#capText")?.textContent || active.alt);
      });
    }
    $$(".shmoo figure img").forEach((img) => {
      img.style.cursor = "zoom-in";
      img.addEventListener("click", () => {
        const cap = img.closest("figure")?.querySelector("figcaption")?.textContent || img.alt;
        open(img.src, cap);
      });
    });
    const layoutImg = $("#layoutFrame img");
    if (layoutImg) {
      layoutImg.style.cursor = "zoom-in";
      layoutImg.addEventListener("click", () => open(layoutImg.src, "ChronIO GDS layout render (1724 × 711 µm)"));
    }
    const coreDiagStage = $("#coreDiagStage");
    if (coreDiagStage) {
      coreDiagStage.addEventListener("click", () => {
        const img = $("#coreDiagImg");
        if (img) open(img.src, "Core overview — top-level interconnect", true);
      });
    }
    const schemStage = $("#schemStage");
    if (schemStage) {
      schemStage.addEventListener("click", () => {
        const img = $("#schemImg");
        const t = $("#schemTitle")?.textContent || img?.alt || "";
        const m = $("#schemMod")?.textContent || "";
        if (img) open(img.src, m ? `${t} · ${m}` : t, true);
      });
    }
  })();
})();
