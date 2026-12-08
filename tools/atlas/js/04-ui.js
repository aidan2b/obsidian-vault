/* ==========================================================================
   Cartographic Location Atlas
   04-ui.js: Interactive UI Controller, Explorer Tabs, Spatial Radius,
             Multi-Entity Case Layers, Timeline Scrubber & Command Palette
   ========================================================================== */

(function (root) {
  "use strict";

  const Atlas = root.Atlas;
  if (!Atlas || typeof document === "undefined") return;

  const {
    NOTES,
    PLOTTED_NOTES,
    ENTITIES,
    LOC_TO_ENTITIES,
    WORLD_BY_PRIMARY,
    BY_COUNTRY,
    SPATIAL_BY_COUNTRY,
    NO_COUNTRY,
    HISTORICAL,
    OTHER_GEO,
    UNMATCHED_TERR,
    TAG_COUNTS,
    KIND_COUNTS,
    ENT_TAG_COUNTS,
    KIND_META,
    GENERATED,
    VAULT_NAME,
    MAX_CASE_ENTITIES = 8,
    state,
    filtered,
    esc,
    kindColor,
    kindLabel,
    caseEntityColor,
    coOccurringEntities,
    getFilteredEntities,
    sortNoteList,
    nearestNotes,
  } = Atlas;

  const SIDE_WIDTH_KEY = "vault_atlas_side_width_v1";
  const DEFAULT_SIDE_WIDTH = 416;
  const MIN_SIDE_WIDTH = 310;
  const LEGEND_KINDS = [
    "city", "building", "landmark", "infrastructure",
    "region", "country", "admin1", "landform", "waterbody",
  ];
  const ERA_PRESETS = [
    { id: "all",      label: "All",               range: null },
    { id: "coldwar",  label: "1945–1991 Cold War", range: [1945, 1991] },
    { id: "1970s",    label: "1970s",             range: [1970, 1979] },
    { id: "1990_09",  label: "1990–2009",         range: [1990, 2009] },
    { id: "2010_26",  label: "2010–2026",         range: [2010, 2026] },
  ];
  const RADIUS_PRESETS = [10, 50, 250];
  const MULTI_PLACE_ENTITIES_COUNT = ENTITIES.reduce((acc, e) => acc + (e.plotted >= 2 ? 1 : 0), 0);

  // Pre-index Countries, Regions, and Tags once for instant Ctrl+K Command Palette search
  const COUNTRY_INDEX = [...BY_COUNTRY.entries()].map(([key, ns]) => {
    const w = WORLD_BY_PRIMARY.get(key);
    const name = w ? w.n : key;
    const links = ns.reduce((s, f) => s + f.in, 0);
    return { key, name, q: name.toLowerCase(), count: ns.length, links };
  }).sort((a, b) => (b.links - a.links) || (b.count - a.count));

  const REGION_INDEX = (() => {
    const out = [];
    for (const [ckey, ns] of BY_COUNTRY.entries()) {
      const w = WORLD_BY_PRIMARY.get(ckey);
      const cName = w ? w.n : ckey;
      const byReg = new Map();
      for (const f of ns) {
        if (!f.region) continue;
        let rec = byReg.get(f.region);
        if (!rec) { rec = { count: 0, links: 0 }; byReg.set(f.region, rec); }
        rec.count++;
        rec.links += f.in;
      }
      for (const [reg, rec] of byReg.entries()) {
        out.push({
          ckey,
          cName,
          reg,
          q: `${reg} ${cName}`.toLowerCase(),
          count: rec.count,
          links: rec.links,
        });
      }
    }
    out.sort((a, b) => (b.links - a.links) || (b.count - a.count));
    return out;
  })();

  const TAG_INDEX = (() => {
    const combined = new Map();
    for (const [t, c] of TAG_COUNTS.entries()) {
      combined.set(t, { tag: t, placeCount: c, entCount: 0 });
    }
    for (const [t, c] of ENT_TAG_COUNTS.entries()) {
      const rec = combined.get(t);
      if (rec) rec.entCount = c;
      else combined.set(t, { tag: t, placeCount: 0, entCount: c });
    }
    return [...combined.values()].sort((a, b) => (b.placeCount + b.entCount) - (a.placeCount + a.entCount));
  })();

  // ---------- Cached DOM Elements ----------
  const $ = id => document.getElementById(id);

  const hudTlEl = $("hud-tl");
  const hudBlEl = $("hud-bl");
  const entBannerEl = $("ent-banner");
  const radiusBannerEl = $("radius-banner");
  const timelineBarEl = $("timeline-bar");
  const tlLabelEl = $("tl-label");
  const tlPresetsEl = $("tl-presets");
  const tlUndatedEl = $("tl-undated");
  const tlResetBtn = $("tl-reset");
  const tlCloseBtn = $("tl-close");
  const tlHistCanvas = $("tl-hist");
  const tlMinEl = $("tl-min");
  const tlMaxEl = $("tl-max");

  const legendEl = $("legend");
  const brandSubEl = $("brand-sub");
  const btnGlobe = $("btn-globe");
  const btnFlat = $("btn-flat");
  const btnRadius = $("btn-radius");
  const btnTimeline = $("btn-timeline");
  const btnCmd = $("btn-cmd");
  const btnExport = $("btn-export");
  const btnTheme = $("btn-theme");
  const btnHelp = $("btn-help");
  const btnSidebar = $("btn-sidebar");
  const btnZin = $("btn-zin");
  const btnZout = $("btn-zout");
  const btnReset = $("btn-reset");

  const sideEl = $("side");
  const resizerEl = $("side-resizer");
  const tabPlaces = $("tab-places");
  const tabEntities = $("tab-entities");
  const tabSaved = $("tab-saved");
  const cntPlaces = $("cnt-places");
  const cntEntities = $("cnt-entities");
  const cntSaved = $("cnt-saved");

  const crumbsEl = $("crumbs");
  const searchEl = $("search");
  const clearSearchBtn = $("clear-search");
  const placeFiltersEl = $("place-filters");
  const entFiltersEl = $("ent-filters");
  const savedFiltersEl = $("saved-filters");
  const selKind = $("sel-kind");
  const selTag = $("sel-tag");
  const selSort = $("sel-sort");
  const selETag = $("sel-etag");
  const selESort = $("sel-esort");
  const saveViewNameEl = $("save-view-name");
  const btnSaveView = $("btn-save-view");
  const chipsEl = $("active-chips");

  const kpisEl = $("kpis");
  const listEl = $("list");
  const insEl = $("inspector");
  const statsEl = $("stats");
  const helpModalEl = $("help-modal");
  const btnCloseHelp = $("btn-close-help");
  const cmdModalEl = $("cmd-modal");
  const cmdInputEl = $("cmd-input");
  const cmdResultsEl = $("cmd-results");
  const btnCloseCmd = $("btn-close-cmd");
  const toastEl = $("toast");

  const LAYER_BTNS = [
    ["btn-heat", "heat"],
    ["btn-labels", "labels"],
    ["btn-rings", "rings"],
    ["btn-grid", "grid"],
    ["btn-borders", "borders"],
  ];

  // Local UI state
  let renamingViewId = null;
  let sidebarCollapsed = false;
  let toastTimer = null;
  let cmdItems = [];
  let cmdActiveIdx = 0;
  let lastFocusBeforeModal = null;

  // ---------- Utilities ----------
  function obsidianHref(fileName) {
    return `obsidian://open?vault=${encodeURIComponent(VAULT_NAME)}&file=${encodeURIComponent(fileName)}`;
  }

  function fmtKm(km) {
    if (!isFinite(km)) return "—";
    if (km < 10) return `${km.toFixed(1)} km`;
    return `${Math.round(km).toLocaleString()} km`;
  }

  function slugify(str) {
    return String(str || "view")
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "")
      .slice(0, 48) || "view";
  }

  function showToast(msg) {
    if (!toastEl) return;
    toastEl.textContent = String(msg || "");
    toastEl.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      toastEl.classList.remove("show");
    }, 2000);
  }

  function copyText(txt, msg) {
    const str = String(txt || "");
    if (typeof navigator !== "undefined" && navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(str).then(
        () => showToast(msg || "Copied"),
        () => fallbackCopy(str, msg)
      );
    } else {
      fallbackCopy(str, msg);
    }
  }

  function fallbackCopy(str, msg) {
    try {
      const ta = document.createElement("textarea");
      ta.value = str;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      document.body.removeChild(ta);
      showToast(msg || "Copied");
    } catch (_) {
      showToast(msg || "Copied");
    }
  }

  function copyMarkdown() {
    if (typeof Atlas.generateCaseMarkdown !== "function") return "";
    const md = Atlas.generateCaseMarkdown();
    copyText(md, "Copied Obsidian Markdown dossier");
    return md;
  }

  function exportPNG() {
    if (typeof Atlas.exportMapPNG !== "function") return "";
    const title = Atlas.defaultViewName ? Atlas.defaultViewName() : "Location Atlas";
    const dataUrl = Atlas.exportMapPNG(title);
    if (!dataUrl) {
      showToast("PNG export unavailable");
      return "";
    }
    const filename = `vault-atlas-${slugify(title)}.png`;
    try {
      const a = document.createElement("a");
      a.href = dataUrl;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      showToast(`Exported ${filename}`);
    } catch (_) {
      showToast(`Prepared ${filename}`);
    }
    return dataUrl;
  }

  function formatDateShort(ts) {
    if (!ts) return "";
    try {
      const d = new Date(ts);
      const y = d.getFullYear();
      const m = String(d.getMonth() + 1).padStart(2, "0");
      const day = String(d.getDate()).padStart(2, "0");
      return `${y}-${m}-${day}`;
    } catch (_) {
      return "";
    }
  }

  // Keep stacked floating HUD banners & timeline bar strictly non-overlapping
  function syncHudOffsets() {
    const tlTop = hudTlEl ? (hudTlEl.offsetTop || 14) : 14;
    const tlH = hudTlEl ? (hudTlEl.offsetHeight || 38) : 38;
    let nextTop = tlTop + tlH + 8;

    if (entBannerEl) {
      entBannerEl.style.setProperty("--ent-banner-top", `${nextTop}px`);
      if (entBannerEl.classList.contains("open")) {
        nextTop += (entBannerEl.offsetHeight || 40) + 8;
      }
    }
    if (radiusBannerEl) {
      radiusBannerEl.style.setProperty("--radius-banner-top", `${nextTop}px`);
    }
    if (timelineBarEl && hudBlEl) {
      const blH = hudBlEl.offsetHeight || 72;
      timelineBarEl.style.setProperty("--timeline-bottom", `${blH + 22}px`);
    }
  }

  // ---------- Sidebar Resize & Collapse ----------
  function clampSideWidth(px) {
    const winW = typeof window !== "undefined" ? window.innerWidth : 1440;
    const maxW = Math.max(MIN_SIDE_WIDTH, Math.min(680, Math.round(winW * 0.58)));
    return Math.max(MIN_SIDE_WIDTH, Math.min(maxW, Math.round(px)));
  }

  function applySideWidth(px, persist) {
    const clamped = clampSideWidth(px);
    if (document.documentElement) {
      document.documentElement.style.setProperty("--side-width", `${clamped}px`);
    }
    if (persist) {
      try {
        if (typeof localStorage !== "undefined") localStorage.setItem(SIDE_WIDTH_KEY, String(clamped));
      } catch (_) { /* ignore */ }
    }
    syncHudOffsets();
  }

  function initSidebarResizer() {
    try {
      if (typeof localStorage !== "undefined") {
        const stored = Number(localStorage.getItem(SIDE_WIDTH_KEY));
        if (Number.isFinite(stored) && stored >= MIN_SIDE_WIDTH) {
          applySideWidth(stored, false);
        }
      }
    } catch (_) { /* ignore */ }

    if (!resizerEl || !sideEl) return;

    let dragging = false;

    const onMove = e => {
      if (!dragging) return;
      const winW = typeof window !== "undefined" ? window.innerWidth : 1440;
      applySideWidth(winW - e.clientX, false);
    };

    const onUp = () => {
      if (!dragging) return;
      dragging = false;
      document.body.classList.remove("resizing");
      const curW = sideEl.getBoundingClientRect ? sideEl.getBoundingClientRect().width : DEFAULT_SIDE_WIDTH;
      applySideWidth(curW, true);
      Atlas.resize();
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };

    resizerEl.addEventListener("mousedown", e => {
      if (e.button !== 0 || sidebarCollapsed) return;
      e.preventDefault();
      dragging = true;
      document.body.classList.add("resizing");
      window.addEventListener("mousemove", onMove);
      window.addEventListener("mouseup", onUp);
    });

    resizerEl.addEventListener("dblclick", () => {
      applySideWidth(DEFAULT_SIDE_WIDTH, true);
      Atlas.resize();
      showToast("Sidebar width reset");
    });

    resizerEl.addEventListener("keydown", e => {
      if (sidebarCollapsed) return;
      const curW = sideEl.getBoundingClientRect ? sideEl.getBoundingClientRect().width : DEFAULT_SIDE_WIDTH;
      if (e.key === "ArrowLeft") {
        e.preventDefault();
        applySideWidth(curW + 24, true);
        Atlas.resize();
      } else if (e.key === "ArrowRight") {
        e.preventDefault();
        applySideWidth(curW - 24, true);
        Atlas.resize();
      } else if (e.key === "Home") {
        e.preventDefault();
        applySideWidth(DEFAULT_SIDE_WIDTH, true);
        Atlas.resize();
      }
    });
  }

  function setSidebarCollapsed(collapsed) {
    sidebarCollapsed = !!collapsed;
    if (document.body) {
      document.body.classList.toggle("sidebar-collapsed", sidebarCollapsed);
    }
    if (btnSidebar) {
      btnSidebar.classList.toggle("on", !sidebarCollapsed);
      btnSidebar.setAttribute("aria-expanded", String(!sidebarCollapsed));
    }
    setTimeout(() => {
      Atlas.resize();
      syncHudOffsets();
      if (state.timelineOpen) drawTimelineHistogram();
    }, 220);
    Atlas.resize();
  }

  function toggleSidebar() {
    setSidebarCollapsed(!sidebarCollapsed);
  }

  function ensureSidebarOpen() {
    if (sidebarCollapsed) setSidebarCollapsed(false);
  }

  // ---------- Help Modal ----------
  function isHelpOpen() {
    return !!(helpModalEl && !helpModalEl.hidden);
  }

  function openHelpModal() {
    if (!helpModalEl) return;
    if (isCmdOpen()) closeCmdModal();
    lastFocusBeforeModal = document.activeElement;
    helpModalEl.hidden = false;
    if (btnCloseHelp) btnCloseHelp.focus();
  }

  function closeHelpModal() {
    if (!helpModalEl || helpModalEl.hidden) return;
    helpModalEl.hidden = true;
    if (btnHelp) btnHelp.focus();
  }

  function toggleHelpModal() {
    if (isHelpOpen()) closeHelpModal();
    else openHelpModal();
  }

  // ---------- Unified Command Palette (Ctrl+K) ----------
  function isCmdOpen() {
    return !!(cmdModalEl && !cmdModalEl.hidden);
  }

  function scoreMatch(haystackLower, qLower) {
    if (!qLower) return 1;
    if (haystackLower === qLower) return 120;
    if (haystackLower.startsWith(qLower)) return 90;
    const idx = haystackLower.indexOf(qLower);
    if (idx >= 0) return 60 - Math.min(30, idx);
    // Subsequence fuzzy fallback for short multi-token queries
    const tokens = qLower.split(/\s+/).filter(Boolean);
    if (tokens.length > 1 && tokens.every(tok => haystackLower.includes(tok))) return 45;
    return 0;
  }

  function searchCommandPalette(rawQuery) {
    const qRaw = String(rawQuery || "").trim();
    const q = qRaw.toLowerCase();
    const qTag = q.startsWith("#") ? q.slice(1) : q;
    const groups = [];

    // 1. Saved Views
    const views = Atlas.getSavedViews();
    const viewHits = views
      .map(v => ({ v, s: scoreMatch(v.name.toLowerCase(), q) }))
      .filter(x => x.s > 0)
      .sort((a, b) => b.s - a.s)
      .slice(0, q ? 5 : 3)
      .map(({ v }) => ({
        cat: "saved",
        catLabel: "Saved",
        title: v.name,
        sub: describeSavedView(v).slice(0, 3).join(" · "),
        meta: "View",
        run: () => {
          Atlas.loadView(v.id);
          showToast(`Loaded: ${v.name}`);
        },
      }));
    if (viewHits.length) groups.push({ label: "Saved Views", items: viewHits });

    // 2. Countries
    const cHits = COUNTRY_INDEX
      .map(c => ({ c, s: scoreMatch(c.q, q) }))
      .filter(x => x.s > 0)
      .sort((a, b) => (b.s - a.s) || (b.c.links - a.c.links))
      .slice(0, q ? 6 : 4)
      .map(({ c }) => ({
        cat: "country",
        catLabel: "Country",
        title: c.name,
        sub: `${c.count.toLocaleString()} vault places`,
        meta: `${c.links.toLocaleString()} links`,
        run: () => Atlas.openCountry(c.key),
      }));
    if (cHits.length) groups.push({ label: "Countries", items: cHits });

    // 3. Regions / States
    if (q) {
      const rHits = REGION_INDEX
        .map(r => ({ r, s: scoreMatch(r.reg.toLowerCase(), q) || (scoreMatch(r.q, q) * 0.7) }))
        .filter(x => x.s > 0)
        .sort((a, b) => (b.s - a.s) || (b.r.links - a.r.links))
        .slice(0, 6)
        .map(({ r }) => ({
          cat: "region",
          catLabel: "Region",
          title: r.reg,
          sub: r.cName,
          meta: `${r.count} places`,
          run: () => Atlas.openRegion(r.ckey, r.reg),
        }));
      if (rHits.length) groups.push({ label: "Regions & States", items: rHits });
    }

    // 4. Places
    const pHits = [];
    if (!q) {
      const topPlaces = PLOTTED_NOTES.slice().sort((a, b) => b.in - a.in).slice(0, 5);
      for (const f of topPlaces) {
        pHits.push({
          cat: "place",
          catLabel: kindLabel(f.k),
          title: f.t,
          sub: [f.region, f.wname || f.c].filter(Boolean).join(" · "),
          meta: `${f.in} links`,
          run: () => Atlas.selectNote(f.i, true, false),
        });
      }
    } else {
      const scoredP = [];
      for (const f of NOTES) {
        const s = scoreMatch(f.t.toLowerCase(), q);
        if (s > 0) scoredP.push({ f, s });
      }
      scoredP.sort((a, b) => (b.s - a.s) || (b.f.in - a.f.in));
      for (const { f } of scoredP.slice(0, 8)) {
        pHits.push({
          cat: "place",
          catLabel: kindLabel(f.k),
          title: f.t,
          sub: [f.region, f.wname || f.c].filter(Boolean).join(" · "),
          meta: f.hasCoords ? `${f.in} links` : "Unplaced",
          run: () => Atlas.selectNote(f.i, true, false),
        });
      }
    }
    if (pHits.length) groups.push({ label: "Places", items: pHits });

    // 5. Entities
    const eHits = [];
    if (!q) {
      for (const e of ENTITIES.slice(0, 5)) {
        eHits.push({
          cat: "entity",
          catLabel: "Entity",
          title: e.n,
          sub: `${e.plotted}/${e.locs.length} plotted${e.tg.length ? " · #" + e.tg[0] : ""}`,
          meta: `${e.in} links`,
          run: () => Atlas.openEntity(e.id),
        });
      }
    } else {
      const scoredE = [];
      for (const e of ENTITIES) {
        if (!e._q.includes(q)) continue;
        const s = scoreMatch(e.n.toLowerCase(), q) || 30;
        scoredE.push({ e, s });
      }
      scoredE.sort((a, b) => (b.s - a.s) || (b.e.in - a.e.in));
      for (const { e } of scoredE.slice(0, 8)) {
        eHits.push({
          cat: "entity",
          catLabel: "Entity",
          title: e.n,
          sub: `${e.plotted}/${e.locs.length} plotted${e.tg.length ? " · #" + e.tg.slice(0, 2).join(" #") : ""}`,
          meta: `${e.in} links`,
          run: () => {
            if (state.caseEntities && state.caseEntities.length >= 1 && state.caseEntities.length < MAX_CASE_ENTITIES && state.tab === "entities") {
              Atlas.addCaseEntity(e.id);
            } else {
              Atlas.openEntity(e.id);
            }
          },
        });
      }
    }
    if (eHits.length) groups.push({ label: "Entities", items: eHits });

    // 6. Tags
    if (qTag) {
      const tHits = TAG_INDEX
        .map(t => ({ t, s: scoreMatch(t.tag.toLowerCase(), qTag) }))
        .filter(x => x.s > 0)
        .sort((a, b) => (b.s - a.s) || ((b.t.placeCount + b.t.entCount) - (a.t.placeCount + a.t.entCount)))
        .slice(0, 6)
        .map(({ t }) => ({
          cat: "tag",
          catLabel: "#Tag",
          title: `#${t.tag}`,
          sub: t.placeCount ? `${t.placeCount} places · ${t.entCount} entities` : `${t.entCount} entities`,
          meta: "Filter",
          run: () => {
            if (t.placeCount > 0) {
              Atlas.setTab("places");
              Atlas.setTag(t.tag);
            } else {
              Atlas.setEntTag(t.tag);
            }
          },
        }));
      if (tHits.length) groups.push({ label: "Tags", items: tHits });
    }

    return groups;
  }

  function renderCmdResults(rawQuery) {
    if (!cmdResultsEl) return;
    const groups = searchCommandPalette(rawQuery);
    cmdItems = [];
    if (!groups.length) {
      cmdActiveIdx = 0;
      cmdResultsEl.innerHTML = `<div class="empty-state">No matches for "${esc(rawQuery)}".</div>`;
      return;
    }

    let html = "";
    let flatIdx = 0;
    for (const g of groups) {
      html += `<div class="cmd-group">${esc(g.label)}</div>`;
      for (const item of g.items) {
        cmdItems.push(item);
        const isAct = flatIdx === cmdActiveIdx;
        html +=
          `<button type="button" class="cmd-item${isAct ? " active" : ""}" role="option" aria-selected="${isAct ? "true" : "false"}" data-cmd-idx="${flatIdx}">` +
            `<div class="cmd-item-l">` +
              `<span class="cmd-cat cat-${esc(item.cat)}">${esc(item.catLabel)}</span>` +
              `<div class="cmd-text">` +
                `<div class="cmd-title">${esc(item.title)}</div>` +
                (item.sub ? `<div class="cmd-sub">${esc(item.sub)}</div>` : "") +
              `</div>` +
            `</div>` +
            (item.meta ? `<span class="cmd-meta">${esc(item.meta)}</span>` : "") +
          `</button>`;
        flatIdx++;
      }
    }
    if (cmdActiveIdx >= cmdItems.length) cmdActiveIdx = 0;
    cmdResultsEl.innerHTML = html;
  }

  function updateCmdActive(nextIdx) {
    if (!cmdItems.length || !cmdResultsEl) return;
    cmdActiveIdx = (nextIdx + cmdItems.length) % cmdItems.length;
    cmdResultsEl.querySelectorAll(".cmd-item").forEach(el => {
      const idx = Number(el.dataset.cmdIdx);
      const on = idx === cmdActiveIdx;
      el.classList.toggle("active", on);
      el.setAttribute("aria-selected", String(on));
      if (on && typeof el.scrollIntoView === "function") {
        el.scrollIntoView({ block: "nearest" });
      }
    });
  }

  function runCmdItem(idx) {
    const item = cmdItems[idx];
    if (!item) return;
    closeCmdModal();
    item.run();
  }

  function openCmdModal() {
    if (!cmdModalEl) return;
    if (isHelpOpen()) closeHelpModal();
    lastFocusBeforeModal = document.activeElement;
    cmdModalEl.hidden = false;
    cmdActiveIdx = 0;
    if (cmdInputEl) {
      cmdInputEl.value = "";
      renderCmdResults("");
      cmdInputEl.focus();
    } else {
      renderCmdResults("");
    }
  }

  function closeCmdModal() {
    if (!cmdModalEl || cmdModalEl.hidden) return;
    cmdModalEl.hidden = true;
    if (lastFocusBeforeModal && typeof lastFocusBeforeModal.focus === "function") {
      try { lastFocusBeforeModal.focus(); } catch (_) { /* ignore */ }
    }
  }

  // ---------- Collapsible Historical Timeline Scrubber ----------
  function drawTimelineHistogram() {
    if (!tlHistCanvas || !Atlas.getYearHistogram) return;
    const ctx = tlHistCanvas.getContext ? tlHistCanvas.getContext("2d") : null;
    if (!ctx) return;

    const hist = Atlas.getYearHistogram(10);
    if (!hist || !hist.buckets || !hist.buckets.length) return;

    const dpr = (typeof window !== "undefined" && window.devicePixelRatio) || 1;
    const cssW = tlHistCanvas.clientWidth || 560;
    const cssH = tlHistCanvas.clientHeight || 36;
    tlHistCanvas.width = Math.round(cssW * dpr);
    tlHistCanvas.height = Math.round(cssH * dpr);
    if (typeof ctx.setTransform === "function") ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, cssW, cssH);

    const isLight = state.theme === "light";
    const activeCol = isLight ? "#0284c7" : "#38bdf8";
    const activeNoteCol = isLight ? "#d97706" : "#fbbf24";
    const dimCol = isLight ? "rgba(100,116,139,0.24)" : "rgba(148,163,184,0.20)";
    const baseLineCol = isLight ? "rgba(15,23,42,0.14)" : "rgba(148,163,184,0.18)";

    const yrRange = state.yearRange;
    const bCount = hist.buckets.length;
    const stepW = cssW / Math.max(1, bCount);
    const barW = Math.max(2, stepW - 1.5);
    const maxVal = Math.max(1, Math.log1p(hist.maxCount || 1));

    // Baseline track
    ctx.fillStyle = baseLineCol;
    ctx.fillRect(0, cssH - 2, cssW, 2);

    for (let i = 0; i < bCount; i++) {
      const b = hist.buckets[i];
      const inRange = !yrRange || (b.end >= yrRange[0] && b.start <= yrRange[1]);
      const normH = b.count > 0 ? Math.max(3, (Math.log1p(b.count) / maxVal) * (cssH - 5)) : 1.5;
      const x = i * stepW + (stepW - barW) * 0.5;
      const y = cssH - 3 - normH;

      ctx.fillStyle = inRange ? activeCol : dimCol;
      ctx.fillRect(x, y, barW, normH);

      if (inRange && b.notes > 0) {
        const noteH = Math.max(2, Math.min(normH, (Math.log1p(b.notes) / maxVal) * (cssH - 5)));
        ctx.fillStyle = activeNoteCol;
        ctx.fillRect(x, cssH - 3 - noteH, barW, noteH);
      }
    }
  }

  function renderTimelineBar() {
    if (!timelineBarEl) return;
    const open = !!state.timelineOpen;
    timelineBarEl.hidden = !open;
    if (!open) return;

    const bounds = Atlas.getYearBounds ? Atlas.getYearBounds() : { min: 1500, max: 2026 };
    const lo = state.yearRange ? state.yearRange[0] : bounds.min;
    const hi = state.yearRange ? state.yearRange[1] : bounds.max;

    if (tlMinEl) {
      tlMinEl.min = String(bounds.min);
      tlMinEl.max = String(bounds.max);
      tlMinEl.value = String(lo);
    }
    if (tlMaxEl) {
      tlMaxEl.min = String(bounds.min);
      tlMaxEl.max = String(bounds.max);
      tlMaxEl.value = String(hi);
    }
    if (tlUndatedEl) {
      tlUndatedEl.checked = !!state.includeUndated;
    }
    if (tlLabelEl) {
      tlLabelEl.textContent = state.yearRange
        ? `${state.yearRange[0]} – ${state.yearRange[1]}`
        : `All years (${bounds.min}–${bounds.max})`;
    }
    if (tlPresetsEl) {
      tlPresetsEl.innerHTML = ERA_PRESETS.map(p => {
        const isOn = (!p.range && !state.yearRange) ||
          (p.range && state.yearRange && state.yearRange[0] === p.range[0] && state.yearRange[1] === p.range[1]);
        return (
          `<button type="button" class="tl-preset${isOn ? " on" : ""}" data-tl-preset="${esc(p.id)}">${esc(p.label)}</button>`
        );
      }).join("");
    }

    syncHudOffsets();
    drawTimelineHistogram();
  }

  // ---------- Legend & Toolbar Synchronization ----------
  function renderLegend() {
    if (!legendEl) return;
    legendEl.innerHTML = LEGEND_KINDS.map(k => {
      const isAct = state.kindFilter === k;
      const isDim = !!state.kindFilter && !isAct;
      const cls = `leg-item${isAct ? " active" : ""}${isDim ? " dimmed" : ""}`;
      return (
        `<button type="button" class="${cls}" data-k="${esc(k)}" aria-pressed="${isAct ? "true" : "false"}">` +
          `<span class="swatch" style="background:${kindColor(k)}"></span>${esc(kindLabel(k))}` +
        `</button>`
      );
    }).join("");
  }

  function syncToolbarAndInputs() {
    const isGlobe = state.mode === "globe";
    if (btnGlobe) {
      btnGlobe.classList.toggle("on", isGlobe);
      btnGlobe.setAttribute("aria-pressed", String(isGlobe));
    }
    if (btnFlat) {
      btnFlat.classList.toggle("on", !isGlobe);
      btnFlat.setAttribute("aria-pressed", String(!isGlobe));
    }

    for (const [id, key] of LAYER_BTNS) {
      const el = $(id);
      if (!el) continue;
      const on = !!state.layers[key];
      el.classList.toggle("on", on);
      el.setAttribute("aria-pressed", String(on));
    }

    if (btnRadius) {
      const radOn = !!(state.radiusMode || state.radiusQuery);
      btnRadius.classList.toggle("on", radOn);
      btnRadius.setAttribute("aria-pressed", String(radOn));
    }
    if (btnTimeline) {
      const tlOn = !!(state.timelineOpen || state.yearRange);
      btnTimeline.classList.toggle("on", tlOn);
      btnTimeline.setAttribute("aria-pressed", String(!!state.timelineOpen));
    }

    if (btnTheme) {
      const isLight = state.theme === "light";
      btnTheme.textContent = isLight ? "Dark" : "Light";
      btnTheme.classList.toggle("on", isLight);
      btnTheme.setAttribute("aria-pressed", String(isLight));
      btnTheme.title = isLight ? "Switch to Dark theme (T)" : "Switch to Cartographic Light theme (T)";
    }

    const tabs = [
      [tabPlaces, "places"],
      [tabEntities, "entities"],
      [tabSaved, "saved"],
    ];
    for (const [el, name] of tabs) {
      if (!el) continue;
      const on = state.tab === name;
      el.classList.toggle("on", on);
      el.setAttribute("aria-selected", String(on));
    }

    if (cntPlaces) cntPlaces.textContent = NOTES.length.toLocaleString();
    if (cntEntities) cntEntities.textContent = ENTITIES.length.toLocaleString();
    if (cntSaved) cntSaved.textContent = String(Atlas.getSavedViews().length);

    if (placeFiltersEl) placeFiltersEl.style.display = state.tab === "places" ? "flex" : "none";
    if (entFiltersEl) entFiltersEl.style.display = state.tab === "entities" ? "flex" : "none";
    if (savedFiltersEl) savedFiltersEl.style.display = state.tab === "saved" ? "flex" : "none";

    if (searchEl && document.activeElement !== searchEl && searchEl.value !== state.query) {
      searchEl.value = state.query;
    }
    if (clearSearchBtn) clearSearchBtn.style.display = state.query ? "block" : "none";
    if (selKind && selKind.value !== state.kindFilter) selKind.value = state.kindFilter;
    if (selTag && selTag.value !== state.tagFilter) selTag.value = state.tagFilter;
    if (selSort && selSort.value !== state.sortBy) selSort.value = state.sortBy;
    if (selETag && selETag.value !== state.entTagFilter) selETag.value = state.entTagFilter;
    if (selESort && selESort.value !== state.entSortBy) selESort.value = state.entSortBy;

    if (placeFiltersEl) {
      placeFiltersEl.querySelectorAll(".coord-pills button").forEach(b => {
        const on = b.dataset.cf === state.coordFilter;
        b.classList.toggle("on", on);
        b.setAttribute("aria-pressed", String(on));
      });
    }

    if (saveViewNameEl && document.activeElement !== saveViewNameEl) {
      saveViewNameEl.placeholder = `Name view (default: ${Atlas.defaultViewName()})…`;
    }
  }

  // ---------- Rendering Helpers ----------
  function renderNoteRow(f, showSub, extraRightHtml) {
    const sel = state.selectedNote === f ? " sel" : "";
    const dotCls = f.hasCoords ? "pdot" : "pdot empty";
    const sub = showSub ? [f.region, f.wname || f.c].filter(Boolean).join(" · ") : "";
    return (
      `<div class="row${sel}" tabindex="0" role="button" data-action="select-note" data-note-idx="${f.i}">` +
        `<div class="row-l">` +
          `<span class="${dotCls}" style="background:${kindColor(f.k)}" title="${f.hasCoords ? "Plotted" : "No coords"}"></span>` +
          `<div class="row-col">` +
            `<div class="row-title">${esc(f.t)}</div>` +
            (sub ? `<div class="row-sub">${esc(sub)}</div>` : "") +
          `</div>` +
        `</div>` +
        `<div class="row-r">` +
          (extraRightHtml || (f.k !== "city" ? `<span class="badge">${esc(kindLabel(f.k))}</span>` : "") +
          `<span class="num" title="Inbound links">${f.in || ""}</span>`) +
        `</div>` +
      `</div>`
    );
  }

  function renderEntityRow(e) {
    const pinned = state.caseEntities || [];
    const slotIdx = pinned.findIndex(x => x.id === e.id);
    const selCls = slotIdx >= 0 ? " sel" : "";
    const col = slotIdx >= 0 && caseEntityColor ? caseEntityColor(slotIdx) : "var(--ent-a)";
    const dot = slotIdx >= 0
      ? `<span class="edot" style="background:${col};box-shadow:0 0 7px ${col}"></span>`
      : `<span class="pdot" style="background:var(--ent-a)"></span>`;
    const tagSub = e.tg.length ? e.tg.slice(0, 3).map(t => "#" + t).join(" ") + " · " : "";
    const action = state.pickingB ? "add-case-entity" : "open-entity";
    return (
      `<div class="row${selCls}" tabindex="0" role="button" data-action="${action}" data-ent-id="${e.id}">` +
        `<div class="row-l">${dot}<div class="row-col">` +
          `<div class="row-title">${esc(e.n)}</div>` +
          `<div class="row-sub">${esc(tagSub)}${e.plotted}/${e.locs.length} plotted</div>` +
        `</div></div>` +
        `<div class="row-r"><span class="num" title="Vault inbound links">${e.in || ""}</span></div>` +
      `</div>`
    );
  }

  function renderChips() {
    if (!chipsEl) return;
    const parts = [];
    if (state.kindFilter) {
      parts.push(
        `<span class="chip">Kind: ${esc(kindLabel(state.kindFilter))} ` +
          `<button type="button" data-action="clear-kind" aria-label="Remove kind filter">×</button>` +
        `</span>`
      );
    }
    if (state.tagFilter) {
      parts.push(
        `<span class="chip">#${esc(state.tagFilter)} ` +
          `<button type="button" data-action="clear-tag" aria-label="Remove tag filter">×</button>` +
        `</span>`
      );
    }
    if (state.coordFilter !== "all") {
      parts.push(
        `<span class="chip">${state.coordFilter === "plotted" ? "Plotted only" : "Unplaced only"} ` +
          `<button type="button" data-action="clear-coord" aria-label="Remove coordinate filter">×</button>` +
        `</span>`
      );
    }
    if (state.entTagFilter) {
      parts.push(
        `<span class="chip">Entity #${esc(state.entTagFilter)} ` +
          `<button type="button" data-action="clear-etag" aria-label="Remove entity tag filter">×</button>` +
        `</span>`
      );
    }
    if (state.yearRange) {
      parts.push(
        `<span class="chip">${state.yearRange[0]}–${state.yearRange[1]} ` +
          `<button type="button" data-action="clear-years" aria-label="Remove year filter">×</button>` +
        `</span>`
      );
    }
    if (parts.length > 1) {
      parts.push(
        `<button type="button" class="chip chip-clear" data-action="clear-all-filters">Clear all</button>`
      );
    }
    chipsEl.innerHTML = parts.join("");
  }

  function renderKpis(scopeNotes, extraLabel, extraVal) {
    if (!kpisEl) return;
    const total = scopeNotes.length;
    const plotted = scopeNotes.filter(f => f.hasCoords).length;
    const links = scopeNotes.reduce((s, f) => s + f.in, 0);
    const pct = total ? Math.round((plotted / total) * 100) : 0;
    kpisEl.innerHTML =
      `<div class="kpi"><div class="v">${total.toLocaleString()}</div><div class="l">Notes</div></div>` +
      `<div class="kpi"><div class="v">${plotted.toLocaleString()}</div><div class="l">Plotted (${pct}%)</div></div>` +
      `<div class="kpi"><div class="v">${extraVal !== undefined ? esc(extraVal) : links.toLocaleString()}</div><div class="l">${esc(extraLabel || "Inbound Links")}</div></div>`;
  }

  // ---------- Multi-Entity Case Banner (#ent-banner) ----------
  function renderEntityBanner() {
    if (!entBannerEl) return;
    const pinned = state.caseEntities || [];
    if (!pinned.length) {
      entBannerEl.classList.remove("open");
      entBannerEl.innerHTML = "";
      return;
    }

    entBannerEl.classList.add("open");
    const summary = Atlas.getCaseSummary ? Atlas.getCaseSummary() : null;
    let html = pinned.map((ent, idx) => {
      const col = caseEntityColor ? caseEntityColor(idx) : "var(--ent-a)";
      return (
        `<span class="case-pill">` +
          `<span class="edot" style="background:${col};box-shadow:0 0 6px ${col}"></span>` +
          `<span>${esc(ent.n)}</span>` +
          `<span class="ent-count">(${ent.plotted}/${ent.locs.length})</span>` +
          `<button type="button" class="pill-x" data-action="remove-case-entity" data-ent-id="${ent.id}" aria-label="Remove ${esc(ent.n)}" title="Remove ${esc(ent.n)}">×</button>` +
        `</span>`
      );
    }).join("");

    if (pinned.length >= 2 && summary) {
      const hs = summary.hotspots.length;
      html += `<span class="ent-pill shared"><span class="edot sh"></span>${hs} ${hs === 1 ? "hotspot" : "hotspots"}</span>`;
    }
    if (pinned.length === 1) {
      html += `<a class="eb-btn" href="${esc(obsidianHref(pinned[0].n))}">Obsidian ↗</a>`;
    }
    if (pinned.length < MAX_CASE_ENTITIES) {
      html += `<button type="button" class="eb-btn cmp" data-action="start-compare">+ Add entity</button>`;
    }
    html +=
      `<button type="button" class="eb-btn" data-action="copy-md">Copy MD</button>` +
      `<button type="button" class="eb-btn" data-action="export-png">Export PNG</button>` +
      `<button type="button" class="eb-btn" data-action="quick-save-view">Save View</button>` +
      `<button type="button" class="eb-btn" data-action="clear-entities">× Exit</button>`;
    entBannerEl.innerHTML = html;
  }

  // ---------- Spatial Radius HUD Banner (#radius-banner) ----------
  function renderRadiusBanner() {
    if (!radiusBannerEl) return;
    const rq = state.radiusQuery;
    if (!rq && !state.radiusMode) {
      radiusBannerEl.classList.remove("open");
      radiusBannerEl.innerHTML = "";
      return;
    }

    radiusBannerEl.classList.add("open");
    if (!rq) {
      radiusBannerEl.innerHTML =
        `<span class="radius-badge">◎ Radius Query</span>` +
        `<span class="radius-coords">Click anywhere on map or Shift+Drag to drop a geodesic circle</span>` +
        `<button type="button" class="eb-btn" data-action="clear-radius">× Cancel</button>`;
      return;
    }

    const summary = Atlas.getRadiusSummary ? Atlas.getRadiusSummary() : null;
    const count = summary ? summary.notes.length : 0;
    const sliderVal = Math.max(5, Math.min(1500, Math.round(rq.km)));
    radiusBannerEl.innerHTML =
      `<span class="radius-badge">◎ ${esc(fmtKm(rq.km))}</span>` +
      `<span class="radius-coords">${rq.lat.toFixed(3)}°, ${rq.lon.toFixed(3)}° · ${count} places</span>` +
      `<span class="radius-presets">` +
        RADIUS_PRESETS.map(km =>
          `<button type="button" class="eb-btn${Math.round(rq.km) === km ? " on" : ""}" data-action="set-radius-km" data-km="${km}">${km} km</button>`
        ).join("") +
      `</span>` +
      `<input type="range" class="radius-slider" min="5" max="1500" step="5" value="${sliderVal}" data-radius-slider="1" aria-label="Adjust query radius in kilometers">` +
      `<button type="button" class="eb-btn" data-action="copy-md">Copy MD</button>` +
      `<button type="button" class="eb-btn" data-action="clear-radius">× Clear</button>`;
  }

  // ---------- Place Inspector Drawer ----------
  function renderInspector() {
    if (!insEl) return;
    const f = state.selectedNote;
    if (!f) {
      insEl.classList.remove("open");
      insEl.innerHTML = "";
      return;
    }
    insEl.classList.add("open");
    const obUrl = esc(obsidianHref(f.t));
    const kCol = kindColor(f.k);

    const locBits = [];
    if (f.wkey) {
      const w = WORLD_BY_PRIMARY.get(f.wkey);
      locBits.push(
        `<button type="button" class="meta-link" data-action="open-country" data-ckey="${esc(f.wkey)}">${esc(w ? w.n : f.wname)}</button>`
      );
      if (f.region) {
        locBits.push(
          `<button type="button" class="meta-link" data-action="open-region" data-ckey="${esc(f.wkey)}" data-reg="${esc(f.region)}">${esc(f.region)}</button>`
        );
      }
    } else if (f.c) {
      locBits.push(`<span>${esc(f.c)}</span>`);
    } else {
      locBits.push(`<span style="color:var(--dim)">No country assigned</span>`);
    }

    let html =
      `<div class="ins-head">` +
        `<div class="ins-title">${esc(f.t)}</div>` +
        `<button type="button" class="ins-close" data-action="close-inspector" aria-label="Close inspector" title="Close inspector (Esc)">×</button>` +
      `</div>` +
      `<div class="ins-meta">` +
        `<span class="badge" style="color:${kCol};border:1px solid ${kCol}55">${esc(kindLabel(f.k))}</span>` +
        `<span>${locBits.join(" ▸ ")}</span>` +
        `<span>· <b>${f.in}</b> inbound</span>` +
        (f.yr ? `<span class="badge">${f.yr[0] === f.yr[1] ? f.yr[0] : `${f.yr[0]}–${f.yr[1]}`}</span>` : "") +
        (f.hasCoords
          ? `<button type="button" class="ins-coords" data-action="copy-coords" data-lat="${f.lat}" data-lon="${f.lon}" title="Click to copy coordinates">${f.lat.toFixed(4)}, ${f.lon.toFixed(4)}</button>`
          : `<span class="badge">Unplaced</span>`) +
      `</div>` +
      `<div class="ins-actions">` +
        `<a class="btn primary" href="${obUrl}">Open in Obsidian ↗</a>` +
        `<button type="button" class="btn" data-action="copy-wikilink" data-title="${esc(f.t)}">Copy [[link]]</button>` +
        (f.hasCoords
          ? `<button type="button" class="btn" data-action="copy-coords" data-lat="${f.lat}" data-lon="${f.lon}">Copy coords</button>` +
            `<button type="button" class="btn" data-action="zoom-pin" data-lat="${f.lat}" data-lon="${f.lon}">Zoom pin</button>` +
            `<button type="button" class="btn" data-action="radius-around-pin" data-lat="${f.lat}" data-lon="${f.lon}">50 km zone</button>`
          : "") +
      `</div>`;

    const stacked = Atlas.getStackedAtClick ? Atlas.getStackedAtClick() : [];
    if (stacked.length > 1 && stacked.includes(f)) {
      html +=
        `<div class="ins-sec">Stacked at this spot (${stacked.length})</div>` +
        `<div class="link-chips">` +
          stacked.slice(0, 14).map(n =>
            `<button type="button" class="lchip${n === f ? " active" : ""}" data-action="select-stacked" data-note-idx="${n.i}">` +
              `<span class="pdot" style="background:${kindColor(n.k)}"></span>${esc(n.t)}` +
            `</button>`
          ).join("") +
        `</div>`;
    }

    if (f.ex) {
      html += `<div class="ins-excerpt">${esc(f.ex)}</div>`;
    }

    if (f.tg && f.tg.length) {
      html +=
        `<div class="ins-tags">` +
          f.tg.map(t =>
            `<button type="button" class="tag-pill" data-action="filter-tag" data-tag="${esc(t)}">#${esc(t)}</button>`
          ).join("") +
        `</div>`;
    }

    const linkedEnts = LOC_TO_ENTITIES[f.i] || [];
    if (linkedEnts.length) {
      const topEnts = linkedEnts.slice(0, 14).map(ei => ENTITIES[ei]).filter(Boolean);
      html +=
        `<div class="ins-sec">Vault entities linked here (${linkedEnts.length.toLocaleString()}) · click to map footprint</div>` +
        `<div class="link-chips">` +
          topEnts.map(e => {
            const eOb = esc(obsidianHref(e.n));
            return (
              `<span class="echip" tabindex="0" role="button" data-action="open-entity" data-ent-id="${e.id}">` +
                `<span class="edot a"></span>${esc(e.n)}` +
                `<span class="km">${e.plotted}</span>` +
                `<a class="ext" href="${eOb}" data-no-delegate="1" title="Open ${esc(e.n)} in Obsidian" aria-label="Open ${esc(e.n)} in Obsidian">↗</a>` +
              `</span>`
            );
          }).join("") +
        `</div>`;
    }

    if (f.lk && f.lk.length) {
      const chips = f.lk.map(idx => {
        const t = NOTES[idx];
        if (!t) return "";
        return (
          `<button type="button" class="lchip" data-action="select-note" data-note-idx="${idx}">` +
            `<span class="pdot${t.hasCoords ? "" : " empty"}" style="background:${kindColor(t.k)}"></span>${esc(t.t)}` +
          `</button>`
        );
      }).join("");
      if (chips) {
        html += `<div class="ins-sec">Linked vault locations (${f.lk.length})</div><div class="link-chips">${chips}</div>`;
      }
    }

    if (f.hasCoords) {
      const near = nearestNotes(f, 6);
      if (near.length) {
        html +=
          `<div class="ins-sec">Nearest plotted vault places</div>` +
          `<div class="link-chips">` +
            near.map(([km, n]) =>
              `<button type="button" class="lchip" data-action="select-note" data-note-idx="${n.i}">` +
                `<span class="pdot" style="background:${kindColor(n.k)}"></span>${esc(n.t)}` +
                `<span class="km">${esc(fmtKm(km))}</span>` +
              `</button>`
            ).join("") +
          `</div>`;
      }
    }

    insEl.innerHTML = html;
  }

  // ---------- Sidebar Radius Zone Analysis View ----------
  function renderRadiusAnalysis(summary) {
    const home = `<button type="button" class="crumb-btn" data-action="clear-radius">Globe</button>`;
    if (crumbsEl) {
      crumbsEl.innerHTML = `${home}<span class="sep">▸</span><span class="cur">Radius Zone (${esc(fmtKm(summary.km))})</span>`;
    }
    if (kpisEl) {
      kpisEl.innerHTML =
        `<div class="kpi"><div class="v">${summary.notes.length.toLocaleString()}</div><div class="l">Places in Zone</div></div>` +
        `<div class="kpi"><div class="v">${summary.totalEntities.toLocaleString()}</div><div class="l">Entities Intersecting</div></div>` +
        `<div class="kpi"><div class="v">${esc(fmtKm(summary.km))}</div><div class="l">Radius</div></div>`;
    }

    const sliderVal = Math.max(5, Math.min(1500, Math.round(summary.km)));
    let html =
      `<div class="radius-card">` +
        `<div class="ent-card-head">` +
          `<div class="ent-card-title">Spatial Radius Zone · ${summary.center.lat.toFixed(3)}°, ${summary.center.lon.toFixed(3)}°</div>` +
          `<button type="button" class="eb-btn" data-action="clear-radius">× Clear</button>` +
        `</div>` +
        `<div class="radius-card-controls">` +
          RADIUS_PRESETS.map(km =>
            `<button type="button" class="eb-btn${Math.round(summary.km) === km ? " on" : ""}" data-action="set-radius-km" data-km="${km}">${km} km</button>`
          ).join("") +
          `<input type="range" class="radius-slider" min="5" max="1500" step="5" value="${sliderVal}" data-radius-slider="1" aria-label="Adjust radius">` +
        `</div>` +
        `<div class="ins-actions" style="margin-bottom:0">` +
          `<button type="button" class="btn primary" data-action="copy-md">Copy MD Dossier</button>` +
          `<button type="button" class="btn" data-action="quick-save-view">Save View</button>` +
        `</div>` +
      `</div>`;

    if (summary.entities.length) {
      html +=
        `<h2>Top Vault Entities in Zone · click to pin <span class="sub">${summary.totalEntities.toLocaleString()}</span></h2>` +
        `<div class="link-chips" style="margin-bottom:8px">` +
          summary.entities.slice(0, 14).map(({ ent, hits }) => {
            const eOb = esc(obsidianHref(ent.n));
            return (
              `<span class="echip" tabindex="0" role="button" data-action="pin-entity-from-zone" data-ent-id="${ent.id}">` +
                `<span class="edot a"></span>${esc(ent.n)}` +
                `<span class="km">${hits}</span>` +
                `<a class="ext" href="${eOb}" data-no-delegate="1" title="Open ${esc(ent.n)} in Obsidian" aria-label="Open ${esc(ent.n)} in Obsidian">↗</a>` +
              `</span>`
            );
          }).join("") +
        `</div>`;
    }

    if (summary.tags.length) {
      html +=
        `<h2>Top #tags in Zone <span class="sub">${summary.tags.length}</span></h2>` +
        `<div class="ins-tags" style="margin-bottom:8px">` +
          summary.tags.slice(0, 12).map(({ tag, count }) =>
            `<button type="button" class="tag-pill" data-action="filter-tag" data-tag="${esc(tag)}">#${esc(tag)} (${count})</button>`
          ).join("") +
        `</div>`;
    }

    html += `<h2>Places in Zone (nearest first) <span class="sub">${summary.notes.length.toLocaleString()}</span></h2>`;
    if (summary.notes.length) {
      html += summary.notes.slice(0, 250).map(({ note, km }) =>
        renderNoteRow(note, true, `<span class="badge">${esc(fmtKm(km))}</span><span class="num">${note.in || ""}</span>`)
      ).join("");
      if (summary.notes.length > 250) {
        html += `<div class="hint">Showing nearest 250 of ${summary.notes.length.toLocaleString()} places in zone.</div>`;
      }
    } else {
      html += `<div class="empty-state">No plotted places match inside this ${esc(fmtKm(summary.km))} radius. Try expanding the radius or clearing filters.</div>`;
    }

    if (listEl) listEl.innerHTML = html;
  }

  // ---------- Tab 1: Places Explorer ----------
  function renderPlacesTab() {
    if (state.radiusQuery && Atlas.getRadiusSummary) {
      const summary = Atlas.getRadiusSummary();
      if (summary) {
        renderRadiusAnalysis(summary);
        return;
      }
    }

    const home = `<button type="button" class="crumb-btn" data-action="go-globe">Globe</button>`;

    if (state.level === "globe") {
      if (crumbsEl) crumbsEl.innerHTML = `<span class="cur">Globe</span>`;
      renderKpis(filtered.notes, "Countries", filtered.byCountry.size.toLocaleString());

      if (state.query) {
        const q = state.query.toLowerCase();
        const entHits = ENTITIES.filter(e => e._q.includes(q));
        const matches = sortNoteList(filtered.notes);
        let html = "";
        if (entHits.length) {
          html +=
            `<h2>Matching people &amp; orgs <span class="sub">${entHits.length.toLocaleString()}</span></h2>` +
            entHits.slice(0, 6).map(renderEntityRow).join("") +
            (entHits.length > 6
              ? `<div class="hint"><button type="button" class="link-btn" data-action="tab-entities">View all ${entHits.length.toLocaleString()} matching entities →</button></div>`
              : "");
        }
        html +=
          `<h2>Matching places <span class="sub">${matches.length.toLocaleString()}</span></h2>` +
          (matches.length
            ? matches.slice(0, 400).map(f => renderNoteRow(f, true)).join("") +
              (matches.length > 400
                ? `<div class="hint">Showing top 400 of ${matches.length.toLocaleString()} — refine search to narrow.</div>`
                : "")
            : (entHits.length ? "" : `<div class="empty-state">No places or entities match your search.</div>`));
        if (listEl) listEl.innerHTML = html;
        return;
      }

      const entries = [...filtered.byCountry.entries()].map(([k, ns]) => {
        const w = WORLD_BY_PRIMARY.get(k);
        const plotted = ns.filter(f => f.hasCoords).length;
        const links = ns.reduce((s, f) => s + f.in, 0);
        return { key: k, name: w ? w.n : k, count: ns.length, plotted, links };
      });
      if (state.sortBy === "alpha") entries.sort((a, b) => a.name.localeCompare(b.name));
      else if (state.sortBy === "links") entries.sort((a, b) => (b.links - a.links) || (b.count - a.count));
      else entries.sort((a, b) => (b.count - a.count) || (b.links - a.links));

      const maxCnt = Math.max(1, ...entries.map(e => e.count));
      let html = `<h2>Countries <span class="sub">${entries.length} matched</span></h2>`;
      if (!entries.length) {
        html += `<div class="hint">No country-matched notes under current filters.</div>`;
      } else {
        html += entries.map(e => {
          const pct = Math.round((e.plotted / Math.max(1, e.count)) * 100);
          const barW = Math.max(4, Math.round((Math.log1p(e.count) / Math.log1p(maxCnt)) * 100));
          return (
            `<div class="row" tabindex="0" role="button" data-action="open-country" data-ckey="${esc(e.key)}">` +
              `<div class="row-l"><div class="row-col">` +
                `<div class="row-title">${esc(e.name)}</div>` +
                `<div class="row-sub">${e.plotted}/${e.count} plotted (${pct}%) · ${e.links.toLocaleString()} links</div>` +
              `</div></div>` +
              `<div class="row-r">` +
                `<div class="bar-bg"><div class="bar-fg" style="width:${barW}%"></div></div>` +
                `<span class="num">${e.count}</span>` +
              `</div>` +
            `</div>`
          );
        }).join("");
      }

      const bNo = NO_COUNTRY.filter(f => filtered.set.has(f));
      const bHist = HISTORICAL.filter(f => filtered.set.has(f));
      const bOther = OTHER_GEO.filter(f => filtered.set.has(f));
      const bUnm = UNMATCHED_TERR.filter(f => filtered.set.has(f));
      if (bNo.length || bHist.length || bOther.length || bUnm.length) {
        html += `<h2>Unassigned &amp; Special Buckets</h2>`;
        if (bNo.length) {
          html +=
            `<button type="button" class="bucket-card" data-action="open-bucket" data-bucket="nocountry">` +
              `<div><div class="bt">No country / contested</div><div class="bd">Contested places, concepts &amp; unplaced stubs</div></div>` +
              `<span class="num">${bNo.length} ▸</span>` +
            `</button>`;
        }
        if (bHist.length) {
          html +=
            `<button type="button" class="bucket-card" data-action="open-bucket" data-bucket="hist">` +
              `<div><div class="bt">Historical polities</div><div class="bd">Empires, caliphates, ancient kingdoms</div></div>` +
              `<span class="num">${bHist.length} ▸</span>` +
            `</button>`;
        }
        if (bOther.length) {
          html +=
            `<button type="button" class="bucket-card" data-action="open-bucket" data-bucket="other">` +
              `<div><div class="bt">Landforms, waters &amp; regions</div><div class="bd">Mountains, rivers, seas without single country</div></div>` +
              `<span class="num">${bOther.length} ▸</span>` +
            `</button>`;
        }
        if (bUnm.length) {
          html +=
            `<button type="button" class="bucket-card" data-action="open-bucket" data-bucket="unmatched">` +
              `<div><div class="bt">Microstates &amp; historical territories</div><div class="bd">Malta, Bahrain, Isle of Man, USSR, Curaçao…</div></div>` +
              `<span class="num">${bUnm.length} ▸</span>` +
            `</button>`;
        }
      }
      if (listEl) listEl.innerHTML = html;
      return;
    }

    if (state.level === "country") {
      const w = WORLD_BY_PRIMARY.get(state.curKey);
      const cName = w ? w.n : state.curKey;
      const notes = (BY_COUNTRY.get(state.curKey) || []).filter(f => filtered.set.has(f));
      if (crumbsEl) {
        crumbsEl.innerHTML = `${home}<span class="sep">▸</span><span class="cur">${esc(cName)}</span>`;
      }

      const regMap = new Map();
      const noReg = [];
      for (const f of notes) {
        if (f.region) {
          if (!regMap.has(f.region)) regMap.set(f.region, []);
          regMap.get(f.region).push(f);
        } else {
          noReg.push(f);
        }
      }
      renderKpis(notes, "Regions", regMap.size.toLocaleString());

      if (state.query) {
        const shown = sortNoteList(notes);
        const html =
          `<h2>Matches in ${esc(cName)} <span class="sub">${shown.length}</span></h2>` +
          `<div class="hint"><button type="button" class="link-btn" data-action="search-globe">Search entire globe (${filtered.notes.length.toLocaleString()} matches) →</button></div>` +
          (shown.length
            ? shown.slice(0, 400).map(f => renderNoteRow(f, true)).join("")
            : `<div class="empty-state">No matching places in this country.</div>`);
        if (listEl) listEl.innerHTML = html;
        return;
      }

      let html = "";
      const regs = [...regMap.entries()].map(([r, ns]) => ({
        name: r,
        count: ns.length,
        plotted: ns.filter(f => f.hasCoords).length,
        links: ns.reduce((s, f) => s + f.in, 0),
      }));
      if (state.sortBy === "alpha") regs.sort((a, b) => a.name.localeCompare(b.name));
      else if (state.sortBy === "links") regs.sort((a, b) => (b.links - a.links) || (b.count - a.count));
      else regs.sort((a, b) => (b.count - a.count) || (b.links - a.links));

      if (regs.length) {
        html += `<h2>Regions / States <span class="sub">${regs.length} · hover to preview</span></h2>`;
        html += regs.map(r =>
          `<div class="row" tabindex="0" role="button" data-action="open-region" data-ckey="${esc(state.curKey)}" data-reg="${esc(r.name)}">` +
            `<div class="row-l"><div class="row-col">` +
              `<div class="row-title">${esc(r.name)}</div>` +
              `<div class="row-sub">${r.plotted}/${r.count} plotted · ${r.links.toLocaleString()} links</div>` +
            `</div></div>` +
            `<div class="row-r"><span class="num">${r.count} ▸</span></div>` +
          `</div>`
        ).join("");
      }

      const sortedNoReg = sortNoteList(noReg);
      html += `<h2>Cities / places without a region <span class="sub">${sortedNoReg.length}</span></h2>`;
      if (sortedNoReg.length) {
        html += sortedNoReg.slice(0, 300).map(f => renderNoteRow(f, false)).join("");
        if (sortedNoReg.length > 300) {
          html += `<div class="hint">…and ${sortedNoReg.length - 300} more (use search)</div>`;
        }
      } else {
        html += `<div class="hint">All places in ${esc(cName)} belong to a region.</div>`;
      }

      const spatial = sortNoteList((SPATIAL_BY_COUNTRY.get(state.curKey) || []).filter(f => filtered.set.has(f)));
      if (spatial.length) {
        html +=
          `<h2>Also plotted inside borders (no country tag) <span class="sub">${spatial.length}</span></h2>` +
          spatial.slice(0, 150).map(f => renderNoteRow(f, false)).join("") +
          (spatial.length > 150 ? `<div class="hint">…and ${spatial.length - 150} more (use search)</div>` : "");
      }

      if (listEl) listEl.innerHTML = html;
      return;
    }

    if (state.level === "region") {
      const w = WORLD_BY_PRIMARY.get(state.curKey);
      const cName = w ? w.n : state.curKey;
      const notes = (BY_COUNTRY.get(state.curKey) || [])
        .filter(f => filtered.set.has(f) && (f.region || "__none__") === state.curRegion);
      const regLabel = state.curRegion === "__none__" ? "No region" : state.curRegion;
      if (crumbsEl) {
        crumbsEl.innerHTML =
          `${home}<span class="sep">▸</span>` +
          `<button type="button" class="crumb-btn" data-action="open-country" data-ckey="${esc(state.curKey)}">${esc(cName)}</button>` +
          `<span class="sep">▸</span><span class="cur">${esc(regLabel)}</span>`;
      }
      renderKpis(notes);

      const sorted = sortNoteList(notes);
      const plotted = sorted.filter(f => f.hasCoords);
      const unplaced = sorted.filter(f => !f.hasCoords);
      let html = "";
      if (state.query) {
        html += `<div class="hint"><button type="button" class="link-btn" data-action="search-globe">Search entire globe (${filtered.notes.length.toLocaleString()} matches) →</button></div>`;
      }
      if (plotted.length) {
        html += `<h2>Plotted places <span class="sub">${plotted.length}</span></h2>` +
          plotted.map(f => renderNoteRow(f, false)).join("");
      }
      if (unplaced.length) {
        html += `<h2>Unplaced places <span class="sub">${unplaced.length}</span></h2>` +
          unplaced.map(f => renderNoteRow(f, false)).join("");
      }
      if (!sorted.length) html += `<div class="empty-state">No matching places in this region.</div>`;
      if (listEl) listEl.innerHTML = html;
      return;
    }

    if (state.level === "bucket") {
      const meta = {
        nocountry: ["No country / contested", NO_COUNTRY],
        hist:      ["Historical polities", HISTORICAL],
        other:     ["Landforms, waters & regions", OTHER_GEO],
        unmatched: ["Microstates & historical territories", UNMATCHED_TERR],
      }[state.curBucket] || ["Bucket", []];
      const src = sortNoteList(meta[1].filter(f => filtered.set.has(f)));
      if (crumbsEl) {
        crumbsEl.innerHTML = `${home}<span class="sep">▸</span><span class="cur">${esc(meta[0])}</span>`;
      }
      renderKpis(src);
      let html = `<h2>${esc(meta[0])} <span class="sub">${src.length.toLocaleString()}</span></h2>`;
      if (state.query) {
        html += `<div class="hint"><button type="button" class="link-btn" data-action="search-globe">Search entire globe (${filtered.notes.length.toLocaleString()} matches) →</button></div>`;
      }
      html += src.length
        ? src.slice(0, 450).map(f => renderNoteRow(f, true)).join("") +
          (src.length > 450
            ? `<div class="hint">Showing top 450 of ${src.length.toLocaleString()} — use search to filter.</div>`
            : "")
        : `<div class="empty-state">No places in this bucket match your filters.</div>`;
      if (listEl) listEl.innerHTML = html;
    }
  }

  // ---------- Tab 2: Entities & Multi-Entity Case Layers (1..8) ----------
  function renderEntitiesTab() {
    const pinned = state.caseEntities || [];
    const A = pinned[0] || null;
    const B = pinned[1] || null;
    const home = `<button type="button" class="crumb-btn" data-action="clear-entities">All Entities</button>`;
    const q = state.query.toLowerCase();

    if (!pinned.length || state.pickingB) {
      if (crumbsEl) {
        crumbsEl.innerHTML = state.pickingB && pinned.length
          ? `${home}<span class="sep">▸</span><span class="cur">Add to case (${pinned.length}/${MAX_CASE_ENTITIES})</span>`
          : `<span class="cur">Entities (${ENTITIES.length.toLocaleString()})</span>`;
      }

      const sorted = getFilteredEntities();
      if (kpisEl) {
        kpisEl.innerHTML =
          `<div class="kpi"><div class="v">${sorted.length.toLocaleString()}</div><div class="l">Entities</div></div>` +
          `<div class="kpi"><div class="v">${MULTI_PLACE_ENTITIES_COUNT.toLocaleString()}</div><div class="l">Multi-Place</div></div>` +
          `<div class="kpi"><div class="v">${PLOTTED_NOTES.length.toLocaleString()}</div><div class="l">Plotted Pins</div></div>`;
      }

      let html = "";
      if (state.pickingB && pinned.length) {
        const label = pinned.length === 1 ? pinned[0].n : `${pinned.length}-entity case`;
        html +=
          `<div class="pick-banner">` +
            `<span>Select an entity to add to <b>${esc(label)}</b> (${pinned.length}/${MAX_CASE_ENTITIES})</span>` +
            `<button type="button" class="eb-btn" data-action="cancel-compare">Cancel</button>` +
          `</div>`;
        if (!q && !state.entTagFilter) {
          const summary = pinned.length >= 2 && Atlas.getCaseSummary ? Atlas.getCaseSummary() : null;
          const co = summary && summary.suggested ? summary.suggested : coOccurringEntities(A, 12);
          if (co.length) {
            html +=
              `<h2>Suggested additions (specificity-ranked) <span class="sub">${co.length}</span></h2>` +
              co.map(({ ent, shared }) =>
                `<div class="row" tabindex="0" role="button" data-action="add-case-entity" data-ent-id="${ent.id}">` +
                  `<div class="row-l"><span class="edot b"></span><div class="row-col">` +
                    `<div class="row-title">${esc(ent.n)}</div>` +
                    `<div class="row-sub">${shared} shared · ${ent.plotted} plotted · ${ent.in} vault links</div>` +
                  `</div></div>` +
                  `<div class="row-r"><span class="badge badge-sh">${shared} ∩</span></div>` +
                `</div>`
              ).join("");
          }
        }
      }

      html +=
        `<h2>${q || state.entTagFilter ? "Matching entities" : "Top vault entities"} <span class="sub">${sorted.length.toLocaleString()}</span></h2>` +
        (sorted.length
          ? sorted.slice(0, 250).map(renderEntityRow).join("") +
            (sorted.length > 250
              ? `<div class="hint">Showing top 250 of ${sorted.length.toLocaleString()} — type to search all ${ENTITIES.length.toLocaleString()} entities.</div>`
              : "")
          : `<div class="empty-state">No entities match your filter.</div>`);
      if (listEl) listEl.innerHTML = html;
      return;
    }

    // 3–8 Entity Investigation Case Layer
    if (pinned.length >= 3 && Atlas.getCaseSummary) {
      const summary = Atlas.getCaseSummary();
      const unionCount = new Set(pinned.flatMap(e => e.locs)).size;

      if (crumbsEl) {
        crumbsEl.innerHTML = `${home}<span class="sep">▸</span><span class="cur">Case Layer (${pinned.length} entities)</span>`;
      }
      if (kpisEl) {
        kpisEl.innerHTML =
          `<div class="kpi"><div class="v c-shared">${summary.hotspots.length}</div><div class="l">Hotspots (≥2)</div></div>` +
          `<div class="kpi"><div class="v c-a">${pinned.length} / ${MAX_CASE_ENTITIES}</div><div class="l">Pinned</div></div>` +
          `<div class="kpi"><div class="v">${unionCount.toLocaleString()}</div><div class="l">Union Places</div></div>`;
      }

      let html =
        `<div class="ent-card cmp">` +
          `<div class="ent-card-head">` +
            `<div class="ent-card-title">Case Layer · ${pinned.length} Pinned Entities</div>` +
            `<button type="button" class="eb-btn" data-action="clear-entities">× Clear case</button>` +
          `</div>` +
          `<div class="case-chips">` +
            summary.entities.map(({ ent, color }) =>
              `<span class="case-pill">` +
                `<span class="edot" style="background:${color};box-shadow:none"></span>` +
                `<span>${esc(ent.n)}</span>` +
                `<a class="ext" href="${esc(obsidianHref(ent.n))}" data-no-delegate="1" title="Open in Obsidian">↗</a>` +
                `<button type="button" class="pill-x" data-action="remove-case-entity" data-ent-id="${ent.id}" aria-label="Remove ${esc(ent.n)}">×</button>` +
              `</span>`
            ).join("") +
          `</div>` +
          `<div class="ins-actions" style="margin-bottom:0">` +
            (pinned.length < MAX_CASE_ENTITIES
              ? `<button type="button" class="btn cmp" data-action="start-compare">+ Add entity</button>`
              : "") +
            `<button type="button" class="btn primary" data-action="copy-md">Copy MD</button>` +
            `<button type="button" class="btn" data-action="export-png">Export PNG</button>` +
            `<button type="button" class="btn" data-action="quick-save-view">Save View</button>` +
          `</div>` +
        `</div>`;

      html += `<h2><span class="h2-sh">● Convergence Hotspots (≥ 2 entities)</span> <span class="sub">${summary.hotspots.length}</span></h2>`;
      if (summary.hotspots.length) {
        html += summary.hotspots.slice(0, 120).map(h => {
          const dots = `<span class="hotspot-dots" title="${esc(h.entities.map(e => e.n).join(", "))}">` +
            h.colors.map(col => `<span class="hotspot-dot" style="background:${col}"></span>`).join("") +
            `</span><span class="badge badge-sh">${h.count} ∩</span>`;
          return renderNoteRow(h.note, true, dots);
        }).join("");
      } else {
        html += `<div class="hint">No places are shared by 2 or more entities in this case yet.</div>`;
      }

      if (summary.suggested && summary.suggested.length && pinned.length < MAX_CASE_ENTITIES) {
        html +=
          `<h2>Suggested Case Additions · click to pin <span class="sub">${summary.suggested.length}</span></h2>` +
          `<div class="link-chips" style="margin-bottom:8px">` +
            summary.suggested.slice(0, 12).map(({ ent, shared }) =>
              `<button type="button" class="echip" data-action="add-case-entity" data-ent-id="${ent.id}">` +
                `${esc(ent.n)} <span class="km">${shared} ∩</span>` +
              `</button>`
            ).join("") +
          `</div>`;
      }

      for (const pe of summary.perEntity) {
        const shownNotes = sortNoteList(pe.allNotes).slice(0, 30);
        html +=
          `<h2><span style="color:${pe.color}">● ${esc(pe.ent.n)}</span> <span class="sub">${pe.plotted}/${pe.total} plotted</span></h2>` +
          shownNotes.map(f => renderNoteRow(f, true)).join("");
      }

      if (listEl) listEl.innerHTML = html;
      return;
    }

    // 2-Entity Venn Compare (A ∩ B)
    if (B) {
      if (crumbsEl) {
        crumbsEl.innerHTML = `${home}<span class="sep">▸</span><span class="cur">${esc(A.n)} ∩ ${esc(B.n)}</span>`;
      }
      const locsA = A.locs.map(i => NOTES[i]).filter(Boolean);
      const locsB = B.locs.map(i => NOTES[i]).filter(Boolean);
      const shared = sortNoteList(locsA.filter(f => B.locSet.has(f.i)));
      const onlyA = sortNoteList(locsA.filter(f => !B.locSet.has(f.i)));
      const onlyB = sortNoteList(locsB.filter(f => !A.locSet.has(f.i)));
      const summary = Atlas.getCaseSummary ? Atlas.getCaseSummary() : null;

      if (kpisEl) {
        kpisEl.innerHTML =
          `<div class="kpi"><div class="v c-shared">${shared.length}</div><div class="l">Shared (A ∩ B)</div></div>` +
          `<div class="kpi"><div class="v c-a">${onlyA.length}</div><div class="l">A Only</div></div>` +
          `<div class="kpi"><div class="v c-b">${onlyB.length}</div><div class="l">B Only</div></div>`;
      }

      let html =
        `<div class="ent-card cmp">` +
          `<div class="ent-card-head">` +
            `<div class="ent-card-title">Overlap: ${esc(A.n)} ∩ ${esc(B.n)}</div>` +
            `<button type="button" class="eb-btn" data-action="clear-entity-b">× Clear B</button>` +
          `</div>` +
          `<div class="ins-actions" style="margin-bottom:0">` +
            `<a class="btn primary" href="${esc(obsidianHref(A.n))}">Open A ↗</a>` +
            `<a class="btn" href="${esc(obsidianHref(B.n))}">Open B ↗</a>` +
            `<button type="button" class="btn cmp" data-action="start-compare">+ Add 3rd</button>` +
            `<button type="button" class="btn" data-action="copy-md">Copy MD</button>` +
          `</div>` +
        `</div>`;
      html +=
        `<h2><span class="h2-sh">● Shared locations (A ∩ B)</span> <span class="sub">${shared.length}</span></h2>` +
        (shared.length
          ? shared.map(f => renderNoteRow(f, true)).join("")
          : `<div class="hint">No direct shared location notes between these two entities.</div>`);
      if (summary && summary.suggested && summary.suggested.length) {
        html +=
          `<h2>Suggested Case Additions · click to pin <span class="sub">${summary.suggested.length}</span></h2>` +
          `<div class="link-chips" style="margin-bottom:8px">` +
            summary.suggested.slice(0, 10).map(({ ent, shared: sh }) =>
              `<button type="button" class="echip" data-action="add-case-entity" data-ent-id="${ent.id}">` +
                `${esc(ent.n)} <span class="km">${sh} ∩</span>` +
              `</button>`
            ).join("") +
          `</div>`;
      }
      html +=
        `<h2><span class="h2-a">● ${esc(A.n)} only</span> <span class="sub">${onlyA.length}</span></h2>` +
        onlyA.slice(0, 120).map(f => renderNoteRow(f, true)).join("");
      html +=
        `<h2><span class="h2-b">● ${esc(B.n)} only</span> <span class="sub">${onlyB.length}</span></h2>` +
        onlyB.slice(0, 120).map(f => renderNoteRow(f, true)).join("");
      if (listEl) listEl.innerHTML = html;
      return;
    }

    // 1-Entity Footprint View
    if (crumbsEl) {
      crumbsEl.innerHTML = `${home}<span class="sep">▸</span><span class="cur">${esc(A.n)}</span>`;
    }
    const locsA = A.locs.map(i => NOTES[i]).filter(Boolean);
    renderKpis(locsA, "Vault Links", A.in.toLocaleString());
    const sorted = sortNoteList(locsA);
    const plotted = sorted.filter(f => f.hasCoords);
    const unplaced = sorted.filter(f => !f.hasCoords);
    let html =
      `<div class="ent-card">` +
        `<div class="ent-card-head">` +
          `<div class="ent-card-title">${esc(A.n)}</div>` +
          `<button type="button" class="eb-btn" data-action="clear-entities" aria-label="Exit entity footprint">×</button>` +
        `</div>` +
        (A.tg.length
          ? `<div class="ins-tags" style="margin-bottom:7px">` +
              A.tg.map(t =>
                `<button type="button" class="tag-pill" data-action="filter-etag" data-etag="${esc(t)}">#${esc(t)}</button>`
              ).join("") +
            `</div>`
          : "") +
        `<div class="ins-actions" style="margin-bottom:0">` +
          `<a class="btn primary" href="${esc(obsidianHref(A.n))}">Open in Obsidian ↗</a>` +
          `<button type="button" class="btn cmp" data-action="start-compare">+ Compare / Case</button>` +
          `<button type="button" class="btn" data-action="copy-md">Copy MD</button>` +
        `</div>` +
      `</div>`;

    if (plotted.length) {
      html += `<h2>Plotted footprint <span class="sub">${plotted.length}</span></h2>` +
        plotted.map(f => renderNoteRow(f, true)).join("");
    }
    if (unplaced.length) {
      html += `<h2>Unplaced locations <span class="sub">${unplaced.length}</span></h2>` +
        unplaced.map(f => renderNoteRow(f, true)).join("");
    }

    const co = coOccurringEntities(A, 12);
    if (co.length) {
      html +=
        `<h2>Shares locations with · click to overlap <span class="sub">${co.length}</span></h2>` +
        `<div class="link-chips" style="margin-bottom:8px">` +
          co.map(({ ent, shared }) =>
            `<button type="button" class="echip" data-action="add-case-entity" data-ent-id="${ent.id}">` +
              `${esc(ent.n)} <span class="km">${shared} ∩</span>` +
            `</button>`
          ).join("") +
        `</div>`;
    }
    if (listEl) listEl.innerHTML = html;
  }

  // ---------- Tab 3: Saved Views (Local Bookmarks) ----------
  function describeSavedView(v) {
    const bits = [];
    bits.push(v.mode === "flat" ? "2D Map" : "3D Globe");
    if (Array.isArray(v.caseEntityIds) && v.caseEntityIds.length >= 3) {
      bits.push(`Case (${v.caseEntityIds.length} entities)`);
    } else if (typeof v.entityAId === "number" && ENTITIES[v.entityAId]) {
      const a = ENTITIES[v.entityAId];
      const b = typeof v.entityBId === "number" ? ENTITIES[v.entityBId] : null;
      bits.push(b ? `${a.n} ∩ ${b.n}` : a.n);
    } else if (v.radiusQuery && isFinite(v.radiusQuery.km)) {
      bits.push(`Radius ${fmtKm(v.radiusQuery.km)}`);
    } else if (v.level === "region" && v.curKey) {
      const w = WORLD_BY_PRIMARY.get(v.curKey);
      bits.push(`${v.curRegion === "__none__" ? "No region" : v.curRegion}, ${w ? w.n : v.curKey}`);
    } else if (v.level === "country" && v.curKey) {
      const w = WORLD_BY_PRIMARY.get(v.curKey);
      bits.push(w ? w.n : v.curKey);
    } else if (v.level === "bucket" && v.curBucket) {
      bits.push(`Bucket: ${v.curBucket}`);
    } else {
      bits.push("Globe");
    }
    if (Array.isArray(v.yearRange) && v.yearRange.length === 2) bits.push(`${v.yearRange[0]}–${v.yearRange[1]}`);
    if (v.kindFilter) bits.push(kindLabel(v.kindFilter));
    if (v.tagFilter) bits.push(`#${v.tagFilter}`);
    if (v.entTagFilter) bits.push(`Entity #${v.entTagFilter}`);
    if (v.query) bits.push(`"${v.query}"`);
    const dt = formatDateShort(v.createdAt);
    if (dt) bits.push(dt);
    return bits;
  }

  function renderSavedTab() {
    const views = Atlas.getSavedViews();
    const q = state.query.toLowerCase();
    const shown = q ? views.filter(v => v.name.toLowerCase().includes(q)) : views;

    if (crumbsEl) {
      crumbsEl.innerHTML = `<span class="cur">Saved Views (${views.length})</span>`;
    }
    if (kpisEl) {
      const pinned = state.caseEntities || [];
      const scopeLabel = pinned.length >= 3
        ? `Case (${pinned.length})`
        : pinned.length
          ? "Entity"
          : state.radiusQuery
            ? "Radius"
            : state.level === "region"
              ? "Region"
              : state.level === "country"
                ? "Country"
                : "Globe";
      kpisEl.innerHTML =
        `<div class="kpi"><div class="v">${views.length}</div><div class="l">Saved</div></div>` +
        `<div class="kpi"><div class="v">${state.mode === "flat" ? "2D" : "3D"}</div><div class="l">Current View</div></div>` +
        `<div class="kpi"><div class="v">${esc(scopeLabel)}</div><div class="l">Active Scope</div></div>`;
    }

    if (!views.length) {
      if (listEl) {
        listEl.innerHTML =
          `<div class="empty-state">` +
            `No saved views yet.<br>` +
            `Click <b>+ Save view</b> above to bookmark your current camera, projection, layers, timeline, radius, and pinned case entities.<br><br>` +
            `Stored strictly in this browser's local storage.` +
          `</div>`;
      }
      return;
    }

    if (!shown.length) {
      if (listEl) listEl.innerHTML = `<div class="empty-state">No saved views match "${esc(state.query)}".</div>`;
      return;
    }

    let html = `<h2>Local bookmarks <span class="sub">${shown.length} · click to jump</span></h2>`;
    html += shown.map(v => {
      const metaBits = describeSavedView(v);
      const isRenaming = renamingViewId === v.id;
      return (
        `<div class="saved-card" data-view-id="${esc(v.id)}">` +
          (isRenaming
            ? `<form class="saved-rename-form" data-action="submit-rename" data-view-id="${esc(v.id)}">` +
                `<input class="finput" type="text" value="${esc(v.name)}" aria-label="Rename saved view" data-rename-input="1">` +
                `<button type="submit" class="eb-btn">Save</button>` +
                `<button type="button" class="eb-btn" data-action="cancel-rename">Cancel</button>` +
              `</form>`
            : `<div class="saved-card-top">` +
                `<div class="saved-name" tabindex="0" role="button" data-action="load-view" data-view-id="${esc(v.id)}">${esc(v.name)}</div>` +
              `</div>`) +
          `<div class="saved-meta">${metaBits.map(b => `<span>${esc(b)}</span>`).join("")}</div>` +
          `<div class="saved-actions">` +
            `<button type="button" class="eb-btn" data-action="load-view" data-view-id="${esc(v.id)}">Jump →</button>` +
            `<button type="button" class="eb-btn" data-action="start-rename" data-view-id="${esc(v.id)}">Rename</button>` +
            `<button type="button" class="eb-btn danger" data-action="delete-view" data-view-id="${esc(v.id)}">Delete</button>` +
          `</div>` +
        `</div>`
      );
    }).join("");

    if (listEl) {
      listEl.innerHTML = html;
      if (renamingViewId) {
        const inp = listEl.querySelector('input[data-rename-input="1"]');
        if (inp) {
          inp.focus();
          inp.select();
        }
      }
    }
  }

  // ---------- Master UI Render ----------
  function render() {
    syncToolbarAndInputs();
    renderEntityBanner();
    renderRadiusBanner();
    renderTimelineBar();
    renderChips();
    renderLegend();
    syncHudOffsets();

    if (state.tab === "entities") {
      renderEntitiesTab();
    } else if (state.tab === "saved") {
      renderSavedTab();
    } else {
      renderPlacesTab();
    }

    renderInspector();

    if (statsEl) {
      const hasFilter = !!(
        state.query ||
        state.kindFilter ||
        state.tagFilter ||
        state.coordFilter !== "all" ||
        state.entTagFilter ||
        state.yearRange
      );
      statsEl.innerHTML =
        `<span>${PLOTTED_NOTES.length.toLocaleString()} / ${NOTES.length.toLocaleString()} geocoded · ${BY_COUNTRY.size} countries</span>` +
        `<span>${hasFilter ? "Filtered: " + filtered.notes.length.toLocaleString() : "Offline · " + esc(String(GENERATED || "").slice(0, 10))}</span>`;
    }
  }

  // ---------- Unified Delegated Action Handler ----------
  function handleActionElement(el, event) {
    const action = el.dataset.action;
    if (!action) return;

    switch (action) {
      case "go-globe":
        Atlas.goGlobe(false);
        break;
      case "search-globe":
        Atlas.goGlobe(true);
        break;
      case "open-country":
        Atlas.openCountry(el.dataset.ckey);
        break;
      case "open-region":
        Atlas.openRegion(el.dataset.ckey, el.dataset.reg);
        break;
      case "open-bucket":
        Atlas.openBucket(el.dataset.bucket);
        break;
      case "select-note":
        Atlas.selectNote(Number(el.dataset.noteIdx), true, false);
        break;
      case "select-stacked":
        Atlas.selectNote(Number(el.dataset.noteIdx), false, true);
        break;
      case "close-inspector":
        Atlas.selectNote(null);
        break;
      case "copy-wikilink":
        copyText(`[[${el.dataset.title || ""}]]`, "Copied wikilink");
        break;
      case "copy-coords":
        copyText(`${el.dataset.lat}, ${el.dataset.lon}`, "Copied coordinates");
        break;
      case "zoom-pin":
        Atlas.flyTo(Number(el.dataset.lon), Number(el.dataset.lat), 4);
        break;
      case "radius-around-pin":
        Atlas.setTab("places");
        Atlas.setRadiusQuery(Number(el.dataset.lat), Number(el.dataset.lon), 50);
        break;
      case "set-radius-km":
        if (state.radiusQuery) {
          Atlas.setRadiusQuery(state.radiusQuery.lat, state.radiusQuery.lon, Number(el.dataset.km));
        }
        break;
      case "clear-radius":
        Atlas.clearRadiusQuery();
        break;
      case "pin-entity-from-zone": {
        const eid = Number(el.dataset.entId);
        if (state.caseEntities && state.caseEntities.length > 0) {
          Atlas.addCaseEntity(eid);
        } else {
          Atlas.openEntity(eid);
        }
        break;
      }
      case "filter-tag":
        Atlas.setTab("places");
        Atlas.setTag(el.dataset.tag || "");
        break;
      case "filter-etag":
        Atlas.setEntTag(el.dataset.etag || "");
        break;
      case "tab-entities":
        Atlas.setTab("entities");
        break;
      case "open-entity":
        Atlas.openEntity(Number(el.dataset.entId));
        break;
      case "pick-entity-b":
      case "add-case-entity":
        Atlas.addCaseEntity(Number(el.dataset.entId));
        break;
      case "remove-case-entity":
        Atlas.removeCaseEntity(Number(el.dataset.entId));
        break;
      case "start-compare":
        Atlas.startCompare();
        ensureSidebarOpen();
        if (searchEl) searchEl.focus();
        break;
      case "cancel-compare":
        Atlas.cancelCompare();
        break;
      case "clear-entity-b":
        Atlas.clearEntityB();
        break;
      case "clear-entities":
        Atlas.clearCaseEntities();
        break;
      case "copy-md":
        copyMarkdown();
        break;
      case "export-png":
        exportPNG();
        break;
      case "quick-save-view": {
        const v = Atlas.saveView();
        showToast(`Saved view: ${v.name}`);
        break;
      }
      case "clear-kind":
        Atlas.setKind("");
        break;
      case "clear-tag":
        Atlas.setTag("");
        break;
      case "clear-coord":
        Atlas.setCoordFilter("all");
        break;
      case "clear-etag":
        Atlas.setEntTag("");
        break;
      case "clear-years":
        Atlas.setYearRange(null);
        break;
      case "clear-all-filters":
        Atlas.clearAllFilters();
        if (state.yearRange) Atlas.setYearRange(null);
        break;
      case "load-view": {
        const id = el.dataset.viewId;
        const v = Atlas.getSavedViews().find(item => item.id === id);
        if (Atlas.loadView(id)) {
          showToast(v ? `Loaded: ${v.name}` : "Loaded saved view");
        }
        break;
      }
      case "start-rename":
        renamingViewId = el.dataset.viewId || null;
        renderSavedTab();
        break;
      case "cancel-rename":
        renamingViewId = null;
        renderSavedTab();
        break;
      case "delete-view": {
        const id = el.dataset.viewId;
        if (renamingViewId === id) renamingViewId = null;
        if (Atlas.deleteView(id)) {
          showToast("Deleted saved view");
        }
        break;
      }
      default:
        break;
    }

    if (event && action === "select-note") {
      Atlas.setHoveredPin(null);
    }
  }

  function bindDelegatedContainer(container) {
    if (!container) return;

    container.addEventListener("click", e => {
      if (e.target && e.target.closest && e.target.closest('[data-no-delegate="1"]')) return;
      const target = e.target && e.target.closest ? e.target.closest("[data-action]") : null;
      if (!target || !container.contains(target)) return;
      if (target.tagName === "FORM") return;
      handleActionElement(target, e);
    });

    container.addEventListener("input", e => {
      const slider = e.target && e.target.dataset && e.target.dataset.radiusSlider === "1" ? e.target : null;
      if (!slider || !state.radiusQuery) return;
      Atlas.setRadiusQuery(state.radiusQuery.lat, state.radiusQuery.lon, Number(slider.value));
    });

    container.addEventListener("keydown", e => {
      if (e.key !== "Enter" && e.key !== " ") return;
      const target = e.target && e.target.closest ? e.target.closest("[data-action]") : null;
      if (!target || !container.contains(target)) return;
      if (target.tagName === "BUTTON" || target.tagName === "A" || target.tagName === "INPUT" || target.tagName === "FORM") {
        return;
      }
      e.preventDefault();
      handleActionElement(target, e);
    });

    container.addEventListener("submit", e => {
      const form = e.target && e.target.closest ? e.target.closest('form[data-action="submit-rename"]') : null;
      if (!form || !container.contains(form)) return;
      e.preventDefault();
      const id = form.dataset.viewId;
      const inp = form.querySelector('input[data-rename-input="1"]');
      const nextName = inp ? inp.value.trim() : "";
      if (nextName && Atlas.renameView(id, nextName)) {
        renamingViewId = null;
        showToast("Renamed saved view");
      } else {
        renamingViewId = null;
        renderSavedTab();
      }
    });
  }

  // ---------- Bidirectional Sidebar <-> Map Hover Preview ----------
  function bindListHoverPreview() {
    if (!listEl) return;

    let lastRow = null;

    function clearRowHover(row) {
      if (!row) return;
      if (row.dataset.noteIdx !== undefined) {
        Atlas.setHoveredPin(null);
      } else if (row.dataset.reg !== undefined) {
        Atlas.setHoveredRegion(null, null);
      } else if (row.dataset.ckey !== undefined) {
        Atlas.setHoveredCountry(null);
      }
    }

    listEl.addEventListener("mouseover", e => {
      const row = e.target && e.target.closest ? e.target.closest(".row") : null;
      if (row === lastRow) return;
      clearRowHover(lastRow);
      lastRow = row;
      if (!row) return;

      if (row.dataset.noteIdx !== undefined) {
        const note = NOTES[Number(row.dataset.noteIdx)];
        if (note && note.hasCoords) Atlas.setHoveredPin(note);
      } else if (row.dataset.reg !== undefined) {
        Atlas.setHoveredRegion(row.dataset.ckey || state.curKey, row.dataset.reg);
      } else if (row.dataset.ckey !== undefined) {
        Atlas.setHoveredCountry(row.dataset.ckey);
      }
    });

    listEl.addEventListener("mouseleave", () => {
      clearRowHover(lastRow);
      lastRow = null;
    });
  }

  // ---------- Populate Static Dropdowns & Bind Controls ----------
  function initControls() {
    if (brandSubEl) {
      brandSubEl.textContent = `${PLOTTED_NOTES.length.toLocaleString()} plotted · ${ENTITIES.length.toLocaleString()} entities`;
    }

    if (selKind) {
      let kh = `<option value="">All kinds</option>`;
      for (const [k, meta] of Object.entries(KIND_META)) {
        const c = KIND_COUNTS.get(k) || 0;
        if (c) kh += `<option value="${esc(k)}">${esc(meta.label)} (${c})</option>`;
      }
      selKind.innerHTML = kh;
      selKind.addEventListener("change", e => Atlas.setKind(e.target.value));
    }

    if (selTag) {
      let th = `<option value="">All #tags</option>`;
      const sortedTags = [...TAG_COUNTS.entries()].sort((a, b) => (b[1] - a[1]) || a[0].localeCompare(b[0]));
      for (const [t, c] of sortedTags) {
        if (c >= 3) th += `<option value="${esc(t)}">#${esc(t)} (${c})</option>`;
      }
      selTag.innerHTML = th;
      selTag.addEventListener("change", e => Atlas.setTag(e.target.value));
    }

    if (selSort) selSort.addEventListener("change", e => Atlas.setSort(e.target.value));

    if (placeFiltersEl) {
      placeFiltersEl.querySelectorAll(".coord-pills button").forEach(b => {
        b.addEventListener("click", () => Atlas.setCoordFilter(b.dataset.cf));
      });
    }

    if (selETag) {
      let eth = `<option value="">All entity #tags</option>`;
      const sortedETags = [...ENT_TAG_COUNTS.entries()].sort((a, b) => (b[1] - a[1]) || a[0].localeCompare(b[0]));
      for (const [t, c] of sortedETags) {
        if (c >= 10) eth += `<option value="${esc(t)}">#${esc(t)} (${c.toLocaleString()})</option>`;
      }
      selETag.innerHTML = eth;
      selETag.addEventListener("change", e => Atlas.setEntTag(e.target.value));
    }

    if (selESort) selESort.addEventListener("change", e => Atlas.setEntSort(e.target.value));

    if (searchEl) {
      searchEl.addEventListener("input", e => Atlas.setQuery(e.target.value));
    }
    if (clearSearchBtn) {
      clearSearchBtn.addEventListener("click", () => {
        if (searchEl) {
          searchEl.value = "";
          searchEl.focus();
        }
        Atlas.setQuery("");
      });
    }

    function triggerSaveView() {
      const rawName = saveViewNameEl ? saveViewNameEl.value.trim() : "";
      const view = Atlas.saveView(rawName);
      if (saveViewNameEl) saveViewNameEl.value = "";
      showToast(`Saved view: ${view.name}`);
    }
    if (btnSaveView) btnSaveView.addEventListener("click", triggerSaveView);
    if (saveViewNameEl) {
      saveViewNameEl.addEventListener("keydown", e => {
        if (e.key === "Enter") {
          e.preventDefault();
          triggerSaveView();
        }
      });
    }

    // Top-left toolbar
    if (btnGlobe) btnGlobe.addEventListener("click", () => Atlas.setMode("globe"));
    if (btnFlat) btnFlat.addEventListener("click", () => Atlas.setMode("flat"));
    for (const [id, key] of LAYER_BTNS) {
      const el = $(id);
      if (el) el.addEventListener("click", () => Atlas.toggleLayer(key));
    }
    if (btnRadius) {
      btnRadius.addEventListener("click", () => {
        if (state.radiusQuery && !state.radiusMode) {
          Atlas.clearRadiusQuery();
        } else {
          const on = Atlas.setRadiusMode();
          if (on) showToast("Radius mode: click map or Shift+Drag");
        }
      });
    }
    if (btnTimeline) btnTimeline.addEventListener("click", () => Atlas.setTimelineOpen());
    if (btnCmd) btnCmd.addEventListener("click", openCmdModal);
    if (btnExport) btnExport.addEventListener("click", exportPNG);
    if (btnTheme) {
      btnTheme.addEventListener("click", () => {
        const next = Atlas.setTheme();
        showToast(next === "light" ? "Cartographic Light theme" : "Dark Slate theme");
      });
    }
    if (btnHelp) btnHelp.addEventListener("click", toggleHelpModal);
    if (btnSidebar) btnSidebar.addEventListener("click", toggleSidebar);

    // Zoom & Reset
    if (btnZin) btnZin.addEventListener("click", () => Atlas.zoomStep(1.45));
    if (btnZout) btnZout.addEventListener("click", () => Atlas.zoomStep(1 / 1.45));
    if (btnReset) btnReset.addEventListener("click", () => Atlas.goGlobe());

    // Legend clicks
    if (legendEl) {
      legendEl.addEventListener("click", e => {
        const item = e.target && e.target.closest ? e.target.closest(".leg-item") : null;
        if (!item) return;
        const k = item.dataset.k;
        Atlas.setKind(state.kindFilter === k ? "" : k);
      });
    }

    // Sidebar tabs
    if (tabPlaces) tabPlaces.addEventListener("click", () => Atlas.setTab("places"));
    if (tabEntities) tabEntities.addEventListener("click", () => Atlas.setTab("entities"));
    if (tabSaved) tabSaved.addEventListener("click", () => Atlas.setTab("saved"));

    // Timeline controls
    function syncSlidersFromInput(changedMin) {
      if (!tlMinEl || !tlMaxEl) return;
      const bounds = Atlas.getYearBounds ? Atlas.getYearBounds() : { min: 1500, max: 2026 };
      let lo = Number(tlMinEl.value);
      let hi = Number(tlMaxEl.value);
      if (lo > hi) {
        if (changedMin) { hi = lo; tlMaxEl.value = String(hi); }
        else { lo = hi; tlMinEl.value = String(lo); }
      }
      if (lo <= bounds.min && hi >= bounds.max) Atlas.setYearRange(null);
      else Atlas.setYearRange([lo, hi]);
    }
    if (tlMinEl) tlMinEl.addEventListener("input", () => syncSlidersFromInput(true));
    if (tlMaxEl) tlMaxEl.addEventListener("input", () => syncSlidersFromInput(false));
    if (tlUndatedEl) tlUndatedEl.addEventListener("change", e => Atlas.setIncludeUndated(e.target.checked));
    if (tlResetBtn) {
      tlResetBtn.addEventListener("click", () => {
        Atlas.setIncludeUndated(true);
        Atlas.setYearRange(null);
      });
    }
    if (tlCloseBtn) tlCloseBtn.addEventListener("click", () => Atlas.setTimelineOpen(false));
    if (tlPresetsEl) {
      tlPresetsEl.addEventListener("click", e => {
        const btn = e.target && e.target.closest ? e.target.closest("[data-tl-preset]") : null;
        if (!btn) return;
        const preset = ERA_PRESETS.find(p => p.id === btn.dataset.tlPreset);
        if (preset) Atlas.setYearRange(preset.range);
      });
    }

    // Help modal close controls
    if (btnCloseHelp) btnCloseHelp.addEventListener("click", closeHelpModal);
    if (helpModalEl) {
      helpModalEl.addEventListener("click", e => {
        if (e.target && e.target.dataset && e.target.dataset.closeHelp === "1") closeHelpModal();
      });
    }

    // Command palette modal controls
    if (btnCloseCmd) btnCloseCmd.addEventListener("click", closeCmdModal);
    if (cmdModalEl) {
      cmdModalEl.addEventListener("click", e => {
        if (e.target && e.target.dataset && e.target.dataset.closeCmd === "1") closeCmdModal();
      });
    }
    if (cmdInputEl) {
      cmdInputEl.addEventListener("input", e => {
        cmdActiveIdx = 0;
        renderCmdResults(e.target.value);
      });
      cmdInputEl.addEventListener("keydown", e => {
        if (e.key === "ArrowDown") {
          e.preventDefault();
          updateCmdActive(cmdActiveIdx + 1);
        } else if (e.key === "ArrowUp") {
          e.preventDefault();
          updateCmdActive(cmdActiveIdx - 1);
        } else if (e.key === "Enter") {
          e.preventDefault();
          runCmdItem(cmdActiveIdx);
        }
      });
    }
    if (cmdResultsEl) {
      cmdResultsEl.addEventListener("click", e => {
        const item = e.target && e.target.closest ? e.target.closest(".cmd-item") : null;
        if (!item) return;
        runCmdItem(Number(item.dataset.cmdIdx));
      });
      cmdResultsEl.addEventListener("mouseover", e => {
        const item = e.target && e.target.closest ? e.target.closest(".cmd-item") : null;
        if (!item) return;
        const idx = Number(item.dataset.cmdIdx);
        if (idx !== cmdActiveIdx) updateCmdActive(idx);
      });
    }

    // Delegated containers
    bindDelegatedContainer(crumbsEl);
    bindDelegatedContainer(chipsEl);
    bindDelegatedContainer(listEl);
    bindDelegatedContainer(insEl);
    bindDelegatedContainer(entBannerEl);
    bindDelegatedContainer(radiusBannerEl);
    bindListHoverPreview();

    if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
      window.addEventListener("resize", () => {
        syncHudOffsets();
        if (state.timelineOpen) drawTimelineHistogram();
      });
    }
  }

  // ---------- Keyboard Shortcuts ----------
  function initKeyboardShortcuts() {
    if (typeof window === "undefined" || typeof window.addEventListener !== "function") return;

    window.addEventListener("keydown", e => {
      // Ctrl+K / Cmd+K opens/toggles Command Palette from anywhere
      if ((e.ctrlKey || e.metaKey) && !e.altKey && (e.key === "k" || e.key === "K")) {
        e.preventDefault();
        if (isCmdOpen()) closeCmdModal();
        else openCmdModal();
        return;
      }

      if (e.ctrlKey || e.metaKey || e.altKey) return;

      const active = document.activeElement;
      const tag = active ? active.tagName : "";
      const inInput = tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA";

      if (e.key === "Escape") {
        if (isCmdOpen()) {
          e.preventDefault();
          closeCmdModal();
          return;
        }
        if (isHelpOpen()) {
          e.preventDefault();
          closeHelpModal();
          return;
        }
        if (renamingViewId) {
          e.preventDefault();
          renamingViewId = null;
          renderSavedTab();
          return;
        }
        if (inInput) {
          active.blur();
          return;
        }
        if (state.spiderfy && Atlas.clearSpiderfy) {
          Atlas.clearSpiderfy();
        } else if (state.radiusMode || state.radiusQuery) {
          Atlas.clearRadiusQuery();
        } else if (state.pickingB) {
          Atlas.cancelCompare();
        } else if (state.selectedNote) {
          Atlas.selectNote(null);
        } else if (state.caseEntities && state.caseEntities.length > 1) {
          Atlas.removeCaseEntity(state.caseEntities[state.caseEntities.length - 1].id);
        } else if (state.caseEntities && state.caseEntities.length === 1) {
          Atlas.clearCaseEntities();
        } else if (state.level === "region") {
          Atlas.openCountry(state.curKey);
        } else if (state.level === "country" || state.level === "bucket") {
          Atlas.goGlobe();
        }
        return;
      }

      if (inInput || isCmdOpen()) return;

      if (e.key === "?") {
        e.preventDefault();
        toggleHelpModal();
      } else if (e.key === "/") {
        e.preventDefault();
        ensureSidebarOpen();
        if (searchEl) searchEl.focus();
      } else if (e.key === "d" || e.key === "D") {
        const on = Atlas.setRadiusMode();
        if (on) showToast("Radius mode: click map or Shift+Drag");
      } else if (e.key === "l" || e.key === "L") {
        Atlas.setTimelineOpen();
      } else if (e.key === "p" || e.key === "P") {
        exportPNG();
      } else if (e.key === "e" || e.key === "E") {
        ensureSidebarOpen();
        Atlas.setTab(state.tab === "places" ? "entities" : "places");
      } else if (e.key === "g" || e.key === "G") {
        Atlas.setMode(state.mode === "globe" ? "flat" : "globe");
      } else if (e.key === "r" || e.key === "R") {
        Atlas.goGlobe();
      } else if (e.key === "+" || e.key === "=") {
        Atlas.zoomStep(1.35);
      } else if (e.key === "-") {
        Atlas.zoomStep(1 / 1.35);
      } else if (e.key === "b" || e.key === "B") {
        toggleSidebar();
      } else if (e.key === "t" || e.key === "T") {
        const next = Atlas.setTheme();
        showToast(next === "light" ? "Cartographic Light theme" : "Dark Slate theme");
      }
    });
  }

  // ---------- Wire Reactive State Subscription & Initial Render ----------
  initSidebarResizer();
  initControls();
  initKeyboardShortcuts();

  Atlas.onChange((_state, reason) => {
    if (reason === "nav" || reason === "entity" || reason === "tab") {
      renamingViewId = null;
    }
    if (reason === "radius" && state.radiusQuery && state.tab !== "places") {
      state.tab = "places";
    }
    render();
  });

  render();
  syncHudOffsets();

  // Expose UI controller helpers on window.Atlas.ui
  Atlas.ui = {
    render,
    showToast,
    copyText,
    copyMarkdown,
    exportPNG,
    toggleSidebar,
    setSidebarCollapsed,
    openHelpModal,
    closeHelpModal,
    toggleHelpModal,
    openCmdModal,
    closeCmdModal,
    searchCommandPalette,
    syncHudOffsets,
    drawTimelineHistogram,
  };
})(typeof window !== "undefined" ? window : globalThis);
