/* 03-renderer.js — Dual-theme 60fps Canvas2D cartographic renderer, strict 10-layer
 * Z-ordering engine, cubic ease-out fly-to & inertia, stacked pin picking,
 * Admin-1 direct hover/click drill-down, and complete window.Atlas action API.
 * 100% offline, zero network calls.
 */
(function (root) {
  "use strict";

  const Atlas = root.Atlas;
  if (!Atlas) throw new Error("03-renderer.js requires 01-data.js and 02-geo.js to load first");

  const {
    RAD,
    DEG,
    WORLD,
    NOTES,
    PLOTTED_NOTES,
    ENTITIES,
    WORLD_BY_PRIMARY,
    ADMIN1_BY_COUNTRY,
    BY_COUNTRY,
    GENERATED,
    MAX_CASE_ENTITIES,
    state,
    cam,
    filtered,
    viewport,
    esc,
    kindColor,
    kindLabel,
    caseEntityColor,
    syncLegacyEntities,
    defaultViewName,
    recomputeFilters,
    emitChange,
    emitHover,
    persistTheme,
    getSavedViews,
    globeRadius,
    projGlobe,
    projFlat,
    unprojFlat,
    projectLL,
    unproject,
    traceGlobeRing,
    traceAdmin1Poly,
    haversineKm,
    getEntityMST,
    drawRegionShape,
    drawAdmin1Highlight,
    drawRadiusCircle,
    getRadiusSummary,
    invalidateRadiusCache,
    pickCountry,
    findAdmin1Polygons,
    admin1Bbox,
    pickAdmin1,
    matchAdmin1ToVaultRegion,
    computeScaleBar,
  } = Atlas;

  function hexToRgba(hex, alpha) {
    const clean = String(hex || "").replace("#", "");
    if (clean.length !== 6) return `rgba(56,189,248,${alpha})`;
    const r = parseInt(clean.slice(0, 2), 16);
    const g = parseInt(clean.slice(2, 4), 16);
    const b = parseInt(clean.slice(4, 6), 16);
    return `rgba(${r},${g},${b},${alpha})`;
  }

  // ---------- Dual-Theme Cartographic Palettes ----------
  const PALETTES = {
    dark: {
      atmInner: "rgba(56,189,248,0.16)",
      atmMid: "rgba(56,189,248,0.04)",
      atmOuter: "rgba(56,189,248,0)",
      ocean0: "#122338",
      ocean1: "#0b1523",
      ocean2: "#060c14",
      flatOcean: "#08101b",
      globeRim: "rgba(125,211,252,0.22)",
      grid: "rgba(148,163,184,0.09)",
      countryEmpty: "#131b26",
      countrySel: "#1f4a6b",
      countrySelInRegion: "#163047",
      countryHov: "#244762",
      countryHovEmpty: "#1d2735",
      countryStroke: "rgba(5,10,18,0.85)",
      countryStrokeSel: "rgba(56,189,248,0.85)",
      countryStrokeSelInRegion: "rgba(56,189,248,0.45)",
      countryStrokeHov: "rgba(125,211,252,0.55)",
      admin1Border: "rgba(148,163,184,0.26)",
      admin1BorderBg: "rgba(148,163,184,0.14)",
      heatBlend: "lighter",
      heatInner: (w) => `rgba(245,158,11,${w})`,
      heatMid: (w) => `rgba(56,189,248,${w * 0.45})`,
      heatOuter: "rgba(56,189,248,0)",
      ringFill: "rgba(245,158,11,0.20)",
      ringStroke: "rgba(245,158,11,0.72)",
      ringText: "#fef3c7",
      regionSel: {
        fill: "rgba(56,189,248,0.22)",
        stroke: "rgba(56,189,248,0.92)",
        glow: "rgba(56,189,248,0.34)",
      },
      regionPreview: {
        fill: "rgba(52,211,153,0.16)",
        stroke: "rgba(52,211,153,0.85)",
        glow: "rgba(52,211,153,0.26)",
      },
      hullSel: {
        fill: "rgba(56,189,248,0.17)",
        stroke: "rgba(56,189,248,0.88)",
        glow: "rgba(56,189,248,0.34)",
      },
      hullPreview: {
        fill: "rgba(52,211,153,0.12)",
        stroke: "rgba(52,211,153,0.75)",
        glow: "rgba(52,211,153,0.28)",
      },
      radiusStyle: {
        fill: "rgba(45,212,191,0.13)",
        stroke: "rgba(45,212,191,0.92)",
        glow: "rgba(45,212,191,0.28)",
      },
      arcA: "#fbbf24",
      arcB: "#f472b6",
      arcLink: "#38bdf8",
      pinShared: "#34d399",
      pinA: "#fbbf24",
      pinB: "#f472b6",
      pinSelFill: "#ffffff",
      pinSelStroke: "#38bdf8",
      pinPulseStroke: "rgba(56,189,248,0.75)",
      pinHighlightStroke: "#04080e",
      pinDefaultStroke: "rgba(6,10,16,0.88)",
      haloShared: "rgba(52,211,153,0.34)",
      hotspotOuterHalo: "rgba(52,211,153,0.16)",
      hotspotBadgeText: "#031812",
      haloA: "rgba(251,191,36,0.26)",
      haloB: "rgba(244,114,182,0.26)",
      haloRegion: "rgba(255,255,255,0.22)",
      haloRadius: "rgba(45,212,191,0.30)",
      spiderSpoke: "rgba(148,163,184,0.72)",
      spiderCenter: "rgba(56,189,248,0.68)",
      bgPinAlphaEntity: 0.14,
      bgPinAlphaRegion: 0.16,
      bgPinAlphaCountry: 0.22,
      labelBg: "rgba(6,11,18,0.80)",
      labelBorder: null,
      labelText: "#dce6f2",
      labelTextForce: "#ffffff",
      exportBg: "#080d14",
      exportHeaderBg: "#0f1724",
      exportBorder: "#243244",
      exportText: "#f1f5f9",
      exportSubtext: "#94a3b8",
      choropleth: (t) => {
        const r = Math.round(20 + t * 24);
        const g = Math.round(40 + t * 56);
        const b = Math.round(58 + t * 72);
        return `rgb(${r},${g},${b})`;
      },
    },

    light: {
      atmInner: "rgba(56,130,196,0.18)",
      atmMid: "rgba(56,130,196,0.05)",
      atmOuter: "rgba(56,130,196,0)",
      ocean0: "#ddebf4",
      ocean1: "#c5ddeb",
      ocean2: "#a6c6dc",
      flatOcean: "#cce0ee",
      globeRim: "rgba(30,64,96,0.28)",
      grid: "rgba(51,84,114,0.14)",
      countryEmpty: "#ede7da",
      countrySel: "#c4dceb",
      countrySelInRegion: "#d6e5ee",
      countryHov: "#b9d4e5",
      countryHovEmpty: "#e2dac9",
      countryStroke: "rgba(96,88,74,0.44)",
      countryStrokeSel: "rgba(2,132,199,0.92)",
      countryStrokeSelInRegion: "rgba(3,105,161,0.58)",
      countryStrokeHov: "rgba(2,132,199,0.75)",
      admin1Border: "rgba(71,85,105,0.34)",
      admin1BorderBg: "rgba(71,85,105,0.18)",
      heatBlend: "source-over",
      heatInner: (w) => `rgba(217,119,6,${Math.min(0.36, w * 1.15)})`,
      heatMid: (w) => `rgba(14,116,144,${Math.min(0.22, w * 0.55)})`,
      heatOuter: "rgba(14,116,144,0)",
      ringFill: "rgba(180,83,9,0.16)",
      ringStroke: "rgba(180,83,9,0.78)",
      ringText: "#451a03",
      regionSel: {
        fill: "rgba(2,132,199,0.16)",
        stroke: "rgba(3,105,161,0.92)",
        glow: "rgba(2,132,199,0.22)",
      },
      regionPreview: {
        fill: "rgba(4,120,87,0.14)",
        stroke: "rgba(4,120,87,0.86)",
        glow: "rgba(4,120,87,0.20)",
      },
      hullSel: {
        fill: "rgba(2,132,199,0.14)",
        stroke: "rgba(3,105,161,0.88)",
        glow: "rgba(2,132,199,0.20)",
      },
      hullPreview: {
        fill: "rgba(4,120,87,0.12)",
        stroke: "rgba(4,120,87,0.80)",
        glow: "rgba(4,120,87,0.18)",
      },
      radiusStyle: {
        fill: "rgba(13,148,136,0.12)",
        stroke: "rgba(15,118,110,0.92)",
        glow: "rgba(13,148,136,0.22)",
      },
      arcA: "#b45309",
      arcB: "#be185d",
      arcLink: "#0284c7",
      pinShared: "#059669",
      pinA: "#d97706",
      pinB: "#db2777",
      pinSelFill: "#0f172a",
      pinSelStroke: "#0284c7",
      pinPulseStroke: "rgba(2,132,199,0.82)",
      pinHighlightStroke: "#ffffff",
      pinDefaultStroke: "rgba(255,255,255,0.90)",
      haloShared: "rgba(5,150,105,0.28)",
      hotspotOuterHalo: "rgba(5,150,105,0.14)",
      hotspotBadgeText: "#ffffff",
      haloA: "rgba(217,119,6,0.24)",
      haloB: "rgba(219,39,119,0.24)",
      haloRegion: "rgba(255,255,255,0.72)",
      haloRadius: "rgba(13,148,136,0.26)",
      spiderSpoke: "rgba(51,65,85,0.64)",
      spiderCenter: "rgba(2,132,199,0.75)",
      bgPinAlphaEntity: 0.22,
      bgPinAlphaRegion: 0.24,
      bgPinAlphaCountry: 0.28,
      labelBg: "rgba(252,250,245,0.90)",
      labelBorder: "rgba(71,85,105,0.24)",
      labelText: "#1e293b",
      labelTextForce: "#020617",
      exportBg: "#f5f1e6",
      exportHeaderBg: "#ece6d8",
      exportBorder: "#cfc6b4",
      exportText: "#0f172a",
      exportSubtext: "#475569",
      choropleth: (t) => {
        // Warm archival ivory-sage -> muted cartographic slate-teal
        const r = Math.round(233 - t * 92);
        const g = Math.round(227 - t * 48);
        const b = Math.round(211 - t * 10);
        return `rgb(${r},${g},${b})`;
      },
    },
  };

  function getPalette() {
    return state.theme === "light" ? PALETTES.light : PALETTES.dark;
  }

  function countryFill(w, count, isSel, isHov, inRegion, pal) {
    if (isSel) return inRegion ? pal.countrySelInRegion : pal.countrySel;
    if (isHov) return count > 0 ? pal.countryHov : pal.countryHovEmpty;
    if (count <= 0) return pal.countryEmpty;
    const t = Math.min(1, Math.log1p(count) / Math.log1p(1200));
    return pal.choropleth(t);
  }

  // ---------- Canvas & Renderer Runtime State ----------
  let cv = typeof document !== "undefined" ? document.getElementById("cv") : null;
  let ctx = cv ? cv.getContext("2d") : null;

  let anim = null;
  const vel = { lon: 0, lat: 0 };
  let hoveredCountry = null;
  let hoveredAdmin1 = null;
  let hoveredPin = null;
  let hoveredRegion = null; // { key, region }
  let stackedAtClick = [];
  let visiblePins = []; // [{ n, x, y, r, primary }]
  let pulseT = 0;
  let selectAnimUntil = 0;
  let rafId = null;
  let lastScale = null;

  function _now() {
    return typeof performance !== "undefined" && performance.now ? performance.now() : Date.now();
  }

  function setCanvas(canvasEl) {
    cv = canvasEl || null;
    ctx = cv ? cv.getContext("2d") : null;
    if (cv && typeof cv.clientWidth === "number" && cv.clientWidth > 0) {
      viewport.W = cv.clientWidth;
      viewport.H = cv.clientHeight || viewport.H;
    } else if (cv && typeof cv.width === "number" && cv.width > 0) {
      viewport.W = cv.width;
      viewport.H = cv.height || viewport.H;
    }
  }

  // ---------- Smooth Camera Fly-To Animation ----------
  function flyTo(targetLon, targetLat, targetSpan, dur) {
    const duration = dur || 650;
    const start = _now();
    const dLon = ((targetLon - cam.lon + 540) % 360) - 180;
    const gZoomTarget = Math.max(1.0, Math.min(26, 135 / Math.max(4.5, targetSpan)));
    const flatSpanTarget = Math.max(0.08, Math.min(360, targetSpan));
    const clampedLat = Math.max(-85, Math.min(85, targetLat));
    anim = {
      start,
      duration,
      sLon: cam.lon, eLon: cam.lon + dLon,
      sLat: cam.lat, eLat: clampedLat,
      sGZ: cam.gZoom, eGZ: gZoomTarget,
      sCx: cam.cx, eCx: targetLon,
      sCy: cam.cy, eCy: clampedLat,
      sSp: cam.span, eSp: flatSpanTarget,
    };
    vel.lon = vel.lat = 0;
    requestFrame();
  }

  function flyToBbox(b) {
    if (!b || b.length < 4) return;
    const cx = (b[0] + b[2]) * 0.5;
    const cy = (b[1] + b[3]) * 0.5;
    const dx = Math.max(1.2, b[2] - b[0]);
    const dy = Math.max(1.2, b[3] - b[1]);
    const aspect = viewport.W / Math.max(1, viewport.H);
    const span = Math.max(dx, dy * aspect) * 1.45;
    flyTo(cx, cy, Math.min(180, Math.max(2.2, span)));
  }

  function flyToNotes(notes, fallbackBbox) {
    const pts = (notes || []).filter(f => f && f.hasCoords);
    if (!pts.length) {
      if (fallbackBbox) flyToBbox(fallbackBbox);
      return;
    }
    if (pts.length === 1) {
      flyTo(pts[0].lon, pts[0].lat, 8);
      return;
    }
    let minX = 1e9, maxX = -1e9, minY = 1e9, maxY = -1e9;
    for (const p of pts) {
      if (p.lon < minX) minX = p.lon;
      if (p.lon > maxX) maxX = p.lon;
      if (p.lat < minY) minY = p.lat;
      if (p.lat > maxY) maxY = p.lat;
    }
    if (maxX - minX > 180 && fallbackBbox) {
      flyToBbox(fallbackBbox);
    } else {
      flyToBbox([minX, minY, maxX, maxY]);
    }
  }

  function zoomStep(factor) {
    anim = null;
    if (state.spiderfy) state.spiderfy = null;
    if (state.mode === "globe") {
      cam.gZoom = Math.max(0.85, Math.min(38, cam.gZoom * factor));
    } else {
      cam.span = Math.max(0.08, Math.min(360, cam.span / factor));
    }
    requestFrame();
  }

  // ---------- Great-Circle Geodesic Arcs ----------
  function drawArc(lat1, lon1, lat2, lon2, color, alpha) {
    const W = viewport.W;
    const p1 = lat1 * RAD, l1 = lon1 * RAD;
    const p2 = lat2 * RAD, l2 = lon2 * RAD;
    const v1 = [Math.cos(p1) * Math.cos(l1), Math.cos(p1) * Math.sin(l1), Math.sin(p1)];
    const v2 = [Math.cos(p2) * Math.cos(l2), Math.cos(p2) * Math.sin(l2), Math.sin(p2)];
    const dot = Math.max(-1, Math.min(1, v1[0] * v2[0] + v1[1] * v2[1] + v1[2] * v2[2]));
    const omega = Math.acos(dot);
    if (!isFinite(omega) || omega < 1e-4) return;
    const sinO = Math.sin(omega);
    if (Math.abs(sinO) < 1e-9) return;
    const steps = Math.max(18, Math.min(48, Math.ceil(omega * 26)));

    ctx.save();
    ctx.strokeStyle = color;
    ctx.globalAlpha = alpha;
    ctx.lineWidth = 1.65;
    ctx.beginPath();
    let pen = false;
    let prevX = null;

    for (let s = 0; s <= steps; s++) {
      const t = s / steps;
      const a = Math.sin((1 - t) * omega) / sinO;
      const b = Math.sin(t * omega) / sinO;
      const vx = a * v1[0] + b * v2[0];
      const vy = a * v1[1] + b * v2[1];
      const vz = a * v1[2] + b * v2[2];
      const lat = Math.asin(Math.max(-1, Math.min(1, vz)));
      const lon = Math.atan2(vy, vx);
      let pt;
      if (state.mode === "globe") {
        const lift = 1 + Math.min(0.14, omega * 0.08) * Math.sin(Math.PI * t);
        pt = projGlobe(Math.cos(lat), Math.sin(lat), lon, lift);
        if (pt.z < -0.05) { pen = false; continue; }
      } else {
        pt = projFlat(lon * DEG, lat * DEG);
        if (prevX !== null && Math.abs(pt.x - prevX) > W * 0.45) pen = false;
        prevX = pt.x;
      }
      if (!pen) { ctx.moveTo(pt.x, pt.y); pen = true; }
      else ctx.lineTo(pt.x, pt.y);
    }
    ctx.stroke();
    ctx.restore();
  }

  // ---------- Main Canvas Renderer (STRICT 10-LAYER Z-ORDERING INVARIANT) ----------
  function draw() {
    if (!ctx) return;
    const W = viewport.W, H = viewport.H;
    if (W <= 0 || H <= 0) return;

    const pal = getPalette();
    ctx.clearRect(0, 0, W, H);
    visiblePins = [];

    const isGlobe = state.mode === "globe";
    const R = globeRadius();
    const cx = W * 0.5, cy = H * 0.5;
    const l0 = cam.lon * RAD, p0 = cam.lat * RAD;
    const cp0 = Math.cos(p0), sp0 = Math.sin(p0);

    // Viewport bounds for fast 2D culling
    const kLat = cam.span * (H / Math.max(1, W));
    const viewMinLon = cam.cx - cam.span * 0.55;
    const viewMaxLon = cam.cx + cam.span * 0.55;
    const viewMinLat = cam.cy - kLat * 0.55;
    const viewMaxLat = cam.cy + kLat * 0.55;

    // =========================================================================
    // LAYER 1: Ocean / Atmosphere / Graticule
    // =========================================================================
    if (isGlobe) {
      const atm = ctx.createRadialGradient(cx, cy, R * 0.94, cx, cy, R * 1.14);
      atm.addColorStop(0, pal.atmInner);
      atm.addColorStop(0.55, pal.atmMid);
      atm.addColorStop(1, pal.atmOuter);
      ctx.fillStyle = atm;
      ctx.beginPath();
      ctx.arc(cx, cy, R * 1.14, 0, Math.PI * 2);
      ctx.fill();

      const ocean = ctx.createRadialGradient(cx - R * 0.28, cy - R * 0.28, R * 0.08, cx, cy, R);
      ocean.addColorStop(0, pal.ocean0);
      ocean.addColorStop(0.65, pal.ocean1);
      ocean.addColorStop(1, pal.ocean2);
      ctx.fillStyle = ocean;
      ctx.beginPath();
      ctx.arc(cx, cy, R, 0, Math.PI * 2);
      ctx.fill();

      ctx.save();
      ctx.beginPath();
      ctx.arc(cx, cy, R, 0, Math.PI * 2);
      ctx.clip();
    } else {
      ctx.fillStyle = pal.flatOcean;
      ctx.fillRect(0, 0, W, H);
    }

    if (state.layers.grid) {
      ctx.save();
      ctx.strokeStyle = pal.grid;
      ctx.lineWidth = 0.8;
      const step = isGlobe
        ? (cam.gZoom > 3 ? 10 : 30)
        : (cam.span < 25 ? 5 : cam.span < 80 ? 15 : 30);
      ctx.beginPath();
      if (isGlobe) {
        for (let lat = -60; lat <= 60; lat += step) {
          const pr = lat * RAD, cp = Math.cos(pr), sp = Math.sin(pr);
          let pen = false;
          for (let lon = -180; lon <= 180; lon += 4) {
            const pt = projGlobe(cp, sp, lon * RAD, 1);
            if (pt.z < 0) { pen = false; continue; }
            if (!pen) { ctx.moveTo(pt.x, pt.y); pen = true; } else ctx.lineTo(pt.x, pt.y);
          }
        }
        for (let lon = -180; lon < 180; lon += step) {
          const lr = lon * RAD;
          let pen = false;
          for (let lat = -84; lat <= 84; lat += 4) {
            const pr = lat * RAD;
            const pt = projGlobe(Math.cos(pr), Math.sin(pr), lr, 1);
            if (pt.z < 0) { pen = false; continue; }
            if (!pen) { ctx.moveTo(pt.x, pt.y); pen = true; } else ctx.lineTo(pt.x, pt.y);
          }
        }
      } else {
        for (let lat = -90; lat <= 90; lat += step) {
          const p1 = projFlat(-180, lat), p2 = projFlat(180, lat);
          ctx.moveTo(p1.x, p1.y); ctx.lineTo(p2.x, p2.y);
        }
        for (let lon = -180; lon <= 180; lon += step) {
          const p1 = projFlat(lon, -90), p2 = projFlat(lon, 90);
          ctx.moveTo(p1.x, p1.y); ctx.lineTo(p2.x, p2.y);
        }
      }
      ctx.stroke();
      ctx.restore();
    }

    // =========================================================================
    // LAYER 2: 50m Country Polygons
    // =========================================================================
    const activeKey = (state.level === "country" || state.level === "region") ? state.curKey : null;
    const inRegion = state.level === "region";

    for (const w of WORLD) {
      if (!isGlobe && (w.bbox2 < viewMinLon || w.bbox0 > viewMaxLon || w.bbox3 < viewMinLat || w.bbox1 > viewMaxLat)) {
        continue;
      }
      const cnt = (filtered.byCountry.get(w.key) || []).length;
      const isSel = activeKey === w.key;
      const isHov = hoveredCountry === w;
      ctx.beginPath();
      let drew = false;
      if (isGlobe) {
        for (const r3 of w.rings3d) {
          if (traceGlobeRing(ctx, r3, l0, cp0, sp0, R, cx, cy)) drew = true;
        }
      } else {
        for (const r3 of w.rings3d) {
          for (let i = 0; i < r3.length; i++) {
            const pt = projFlat(r3[i][0], r3[i][1]);
            if (i === 0) ctx.moveTo(pt.x, pt.y); else ctx.lineTo(pt.x, pt.y);
          }
          ctx.closePath();
          drew = true;
        }
      }
      if (!drew) continue;
      ctx.fillStyle = countryFill(w, cnt, isSel, isHov, inRegion, pal);
      ctx.fill();
      ctx.strokeStyle = isSel
        ? (inRegion ? pal.countryStrokeSelInRegion : pal.countryStrokeSel)
        : isHov
          ? pal.countryStrokeHov
          : pal.countryStroke;
      ctx.lineWidth = isSel ? (inRegion ? 1.1 : 1.5) : isHov ? 1.1 : 0.65;
      ctx.stroke();
    }

    // =========================================================================
    // LAYER 3: Internal Admin-1 State / Province Borders
    // =========================================================================
    const caseList = state.caseEntities || [];
    const hasEntity = caseList.length > 0;
    const radiusSummary = state.radiusQuery ? getRadiusSummary() : null;
    const hasRadius = !!(state.radiusQuery && radiusSummary);

    if (state.layers.borders && !hasEntity) {
      if (activeKey) {
        const a1List = ADMIN1_BY_COUNTRY.get(activeKey);
        if (a1List && a1List.length) {
          ctx.save();
          ctx.beginPath();
          for (const a of a1List) {
            traceAdmin1Poly(ctx, a, isGlobe, l0, cp0, sp0, R, cx, cy);
          }
          ctx.strokeStyle = pal.admin1Border;
          ctx.lineWidth = 0.8;
          ctx.stroke();
          ctx.restore();
        }
      } else if ((isGlobe && cam.gZoom >= 3.2) || (!isGlobe && cam.span <= 55)) {
        // Subtle ambient Admin-1 borders when zoomed in close without a country lock
        ctx.save();
        ctx.beginPath();
        let anyA1 = false;
        for (const [wkey, a1List] of ADMIN1_BY_COUNTRY) {
          const w = WORLD_BY_PRIMARY.get(wkey);
          if (!w) continue;
          if (!isGlobe && (w.bbox2 < viewMinLon || w.bbox0 > viewMaxLon || w.bbox3 < viewMinLat || w.bbox1 > viewMaxLat)) {
            continue;
          }
          for (const a of a1List) {
            if (!isGlobe && (a.bbox2 < viewMinLon || a.bbox0 > viewMaxLon || a.bbox3 < viewMinLat || a.bbox1 > viewMaxLat)) {
              continue;
            }
            if (traceAdmin1Poly(ctx, a, isGlobe, l0, cp0, sp0, R, cx, cy)) anyA1 = true;
          }
        }
        if (anyA1) {
          ctx.strokeStyle = pal.admin1BorderBg;
          ctx.lineWidth = 0.65;
          ctx.stroke();
        }
        ctx.restore();
      }
    }

    // =========================================================================
    // LAYER 4: Optional Density Heat Glow
    // =========================================================================
    if (state.layers.heat) {
      ctx.save();
      ctx.globalCompositeOperation = pal.heatBlend;
      const rad = isGlobe
        ? Math.max(10, Math.min(26, 15 * Math.sqrt(cam.gZoom)))
        : Math.max(10, Math.min(28, 300 / Math.sqrt(Math.max(0.08, cam.span))));
      for (const f of filtered.plotted) {
        const pt = isGlobe ? projGlobe(f.cp, f.sp, f.lr, 1) : projFlat(f.lon, f.lat);
        if (isGlobe && pt.z < 0.02) continue;
        if (pt.x < -rad || pt.x > W + rad || pt.y < -rad || pt.y > H + rad) continue;
        const wgt = Math.min(0.28, 0.045 + Math.log1p(f.in) * 0.028);
        const g = ctx.createRadialGradient(pt.x, pt.y, 0, pt.x, pt.y, rad);
        g.addColorStop(0, pal.heatInner(wgt));
        g.addColorStop(0.5, pal.heatMid(wgt));
        g.addColorStop(1, pal.heatOuter);
        ctx.fillStyle = g;
        ctx.beginPath();
        ctx.arc(pt.x, pt.y, rad, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.restore();
    }

    // =========================================================================
    // LAYER 5: Smooth-Fading Country Count Rings
    // =========================================================================
    const ringAlpha = isGlobe
      ? Math.max(0, Math.min(1, (2.2 - cam.gZoom) / 0.7))
      : Math.max(0, Math.min(1, (cam.span - 95) / 50));
    const zoomedOut = isGlobe ? cam.gZoom < 2.0 : cam.span > 110;

    if (state.layers.rings && ringAlpha > 0.02 && !activeKey && !hasEntity && !hasRadius) {
      ctx.save();
      ctx.globalAlpha = ringAlpha;
      for (const [key, notes] of filtered.byCountry) {
        const w = WORLD_BY_PRIMARY.get(key);
        if (!w || !notes.length) continue;
        const pt = projectLL(w.lx, w.ly);
        if (isGlobe && pt.z < 0.08) continue;
        const r = Math.min(22, 3.8 + 1.55 * Math.sqrt(notes.length));
        ctx.beginPath();
        ctx.arc(pt.x, pt.y, r, 0, Math.PI * 2);
        ctx.fillStyle = pal.ringFill;
        ctx.fill();
        ctx.strokeStyle = pal.ringStroke;
        ctx.lineWidth = 1.2;
        ctx.stroke();
        if (notes.length >= 15) {
          ctx.fillStyle = pal.ringText;
          ctx.font = "600 10px system-ui, sans-serif";
          ctx.textAlign = "center";
          ctx.textBaseline = "middle";
          ctx.fillText(String(notes.length), pt.x, pt.y);
        }
      }
      ctx.textAlign = "left";
      ctx.textBaseline = "alphabetic";
      ctx.restore();
    }

    // Partition visible pins into primary (in-scope), hovered-region preview, and dimmed bg
    const scaleBoost = isGlobe
      ? Math.min(1.75, 0.78 + Math.log1p(cam.gZoom) * 0.36)
      : Math.min(1.95, 0.78 + Math.log1p(360 / Math.max(0.08, cam.span)) * 0.25);

    const primaryPins = [];
    const previewPins = [];
    const bgPins = [];

    const pinSource = hasEntity
      ? (state.yearRange ? filtered.plotted : PLOTTED_NOTES)
      : filtered.plotted;

    for (const f of pinSource) {
      const pt = isGlobe ? projGlobe(f.cp, f.sp, f.lr, 1) : projFlat(f.lon, f.lat);
      if (isGlobe && pt.z < 0.02) continue;
      if (pt.x < -14 || pt.x > W + 14 || pt.y < -14 || pt.y > H + 14) continue;
      let inScope = true;
      let inPreview = false;
      let inRadius = false;
      let entRole = null; // "shared" | "a" | "b" | "cN" | null
      let entSlot = -1;
      let hotspotCount = 0;

      if (hasEntity) {
        let firstSlot = -1;
        for (let s = 0; s < caseList.length; s++) {
          if (caseList[s].locSet.has(f.i)) {
            if (firstSlot < 0) firstSlot = s;
            hotspotCount++;
          }
        }
        if (hotspotCount >= 2) {
          entRole = "shared";
        } else if (hotspotCount === 1) {
          entSlot = firstSlot;
          entRole = firstSlot === 0 ? "a" : firstSlot === 1 ? "b" : ("c" + firstSlot);
        }
        inScope = hotspotCount > 0;
      } else if (hasRadius) {
        inRadius = radiusSummary.noteSet.has(f);
        inScope = inRadius;
      } else if (activeKey) {
        const sameCountry = (f.wkey === activeKey || (!inRegion && f.spatialWkey === activeKey));
        if (inRegion) {
          inScope = (f.wkey === activeKey) && ((f.region || "__none__") === state.curRegion);
        } else {
          inScope = sameCountry;
          if (
            hoveredRegion &&
            hoveredRegion.key === activeKey &&
            f.wkey === activeKey &&
            (f.region || "__none__") === hoveredRegion.region
          ) {
            inPreview = true;
          }
        }
      }

      const baseR = Math.min(8.5, (1.85 + Math.log1p(f.in) * 0.58) * scaleBoost);
      const r = hotspotCount >= 2
        ? Math.max(7.6, baseR + 2.8 + Math.min(2.4, (hotspotCount - 2) * 0.55))
        : entRole
          ? baseR + 1.5
          : ((inRegion && inScope) || inPreview || inRadius ? baseR + 1.1 : baseR);
      const item = {
        n: f,
        x: pt.x,
        y: pt.y,
        r,
        inRegionHighlight: !hasEntity && !hasRadius && ((inRegion && inScope) || inPreview),
        inRadius,
        entRole,
        entSlot,
        hotspotCount,
      };
      if (inPreview) previewPins.push(item);
      if (inScope) primaryPins.push(item);
      else bgPins.push(item);
    }

    // =========================================================================
    // LAYER 6: Highlighted Region Shape & Spatial Radius Geodesic Circle
    //          STRICTLY BELOW ALL PINS AND GEODESIC ARCS!
    // =========================================================================
    if (!hasEntity && inRegion) {
      const a1Polys = findAdmin1Polygons(activeKey, state.curRegion);
      if (a1Polys.length) {
        drawAdmin1Highlight(ctx, a1Polys, false, isGlobe, l0, cp0, sp0, R, cx, cy, pal.regionSel);
      } else if (primaryPins.length) {
        drawRegionShape(ctx, primaryPins, false, pal.hullSel);
      }
    } else if (!hasEntity && hoveredRegion) {
      const a1Polys = findAdmin1Polygons(hoveredRegion.key, hoveredRegion.region);
      if (a1Polys.length) {
        drawAdmin1Highlight(ctx, a1Polys, true, isGlobe, l0, cp0, sp0, R, cx, cy, pal.regionPreview);
      } else if (previewPins.length) {
        drawRegionShape(ctx, previewPins, true, pal.hullPreview);
      }
    } else if (!hasEntity && hoveredAdmin1 && activeKey) {
      drawAdmin1Highlight(ctx, [hoveredAdmin1], true, isGlobe, l0, cp0, sp0, R, cx, cy, pal.regionPreview);
    }

    if (state.radiusQuery) {
      const rq = state.radiusQuery;
      drawRadiusCircle(ctx, rq.lat, rq.lon, rq.km, isGlobe, l0, cp0, sp0, R, cx, cy, pal.radiusStyle);
    }

    // =========================================================================
    // LAYER 7: Dimmed Out-of-Scope Background Pins
    // =========================================================================
    if (bgPins.length) {
      ctx.save();
      ctx.globalAlpha = hasEntity
        ? pal.bgPinAlphaEntity
        : (inRegion || hasRadius)
          ? pal.bgPinAlphaRegion
          : pal.bgPinAlphaCountry;
      for (const p of bgPins) {
        const rr = Math.max(1.5, p.r * 0.68);
        ctx.beginPath();
        ctx.arc(p.x, p.y, rr, 0, Math.PI * 2);
        ctx.fillStyle = kindColor(p.n.k);
        ctx.fill();
        visiblePins.push({ n: p.n, x: p.x, y: p.y, r: rr, primary: false });
      }
      ctx.restore();
    }

    // =========================================================================
    // LAYER 8: Geodesic Arcs (Multi-Entity MSTs + Selected Note Links)
    //          STRICTLY BELOW PRIMARY / ENTITY / CONVERGENCE PINS!
    // =========================================================================
    if (hasEntity) {
      const arcAlpha = caseList.length > 2 ? 0.36 : caseList.length === 2 ? 0.44 : 0.58;
      for (let slot = 0; slot < caseList.length; slot++) {
        const arcCol = slot === 0 ? pal.arcA : slot === 1 ? pal.arcB : caseEntityColor(slot);
        for (const [u, v] of getEntityMST(caseList[slot])) {
          drawArc(u.lat, u.lon, v.lat, v.lon, arcCol, arcAlpha);
        }
      }
    }

    const selN = state.selectedNote;
    if (selN && selN.hasCoords && selN.lk && selN.lk.length) {
      for (const tidx of selN.lk) {
        const target = NOTES[tidx];
        if (!target) continue;
        let tlat = target.lat, tlon = target.lon;
        if (!target.hasCoords && target.wkey) {
          const tw = WORLD_BY_PRIMARY.get(target.wkey);
          if (tw) { tlat = tw.ly; tlon = tw.lx; }
        }
        if (typeof tlat === "number" && typeof tlon === "number") {
          drawArc(selN.lat, selN.lon, tlat, tlon, pal.arcLink, 0.58);
        }
      }
    }

    // =========================================================================
    // LAYER 9: Primary / Highlighted Region / Radius / Multi-Entity & Hotspot Pins
    //          + Map-Space Spiderfy (ALWAYS STRICTLY ABOVE SHAPES AND ARCS!)
    // =========================================================================
    primaryPins.sort((a, b) => {
      const ra = a.hotspotCount >= 2 ? (10 + a.hotspotCount) : a.entRole ? 2 : (a.inRegionHighlight || a.inRadius) ? 1 : 0;
      const rb = b.hotspotCount >= 2 ? (10 + b.hotspotCount) : b.entRole ? 2 : (b.inRegionHighlight || b.inRadius) ? 1 : 0;
      if (ra !== rb) return ra - rb;
      return a.n.in - b.n.in;
    });

    const isGlobeDecluttered = !hasEntity && !activeKey && !hasRadius && (
      (isGlobe && cam.gZoom < 1.85) || (!isGlobe && cam.span > 125)
    );

    for (const p of primaryPins) {
      const isSel = selN === p.n;
      const isHov = hoveredPin === p.n;

      // Zoom-adaptive Globe decluttering: soften low-link stubs at global zoom
      if (isGlobeDecluttered && p.n.in <= 1 && !isSel && !isHov) {
        const rr = 1.25;
        ctx.save();
        ctx.globalAlpha = 0.52;
        ctx.beginPath();
        ctx.arc(p.x, p.y, rr, 0, Math.PI * 2);
        ctx.fillStyle = kindColor(p.n.k);
        ctx.fill();
        ctx.restore();
        visiblePins.push({ n: p.n, x: p.x, y: p.y, r: rr, primary: true });
        continue;
      }

      const col = p.hotspotCount >= 2
        ? pal.pinShared
        : p.entSlot === 0
          ? pal.pinA
          : p.entSlot === 1
            ? pal.pinB
            : p.entSlot >= 2
              ? caseEntityColor(p.entSlot)
              : kindColor(p.n.k);
      const rr = isSel ? p.r + 2.4 : isHov ? p.r + 1.6 : p.r;

      // Luminous outer halos (concentric double halo for >=2 entity convergence hotspots)
      if (p.hotspotCount >= 2 && !isSel) {
        ctx.beginPath();
        ctx.arc(p.x, p.y, rr + 6.5, 0, Math.PI * 2);
        ctx.fillStyle = pal.hotspotOuterHalo;
        ctx.fill();
        ctx.beginPath();
        ctx.arc(p.x, p.y, rr + 3.4, 0, Math.PI * 2);
        ctx.fillStyle = pal.haloShared;
        ctx.fill();
      } else if ((p.inRegionHighlight || p.inRadius || p.entRole) && !isSel) {
        ctx.beginPath();
        ctx.arc(p.x, p.y, rr + 2.9, 0, Math.PI * 2);
        ctx.fillStyle = p.entSlot === 0
          ? pal.haloA
          : p.entSlot === 1
            ? pal.haloB
            : p.entSlot >= 2
              ? hexToRgba(col, state.theme === "light" ? 0.24 : 0.26)
              : p.inRadius
                ? pal.haloRadius
                : pal.haloRegion;
        ctx.fill();
      }

      // 2.6s selection pulse ring (settles cleanly to steady halo at 0% idle CPU)
      if (isSel) {
        const pulsing = pulseT < selectAnimUntil;
        const mult = pulsing ? (1 + 0.45 * (0.5 + 0.5 * Math.sin(pulseT * 0.008))) : 1.25;
        ctx.beginPath();
        ctx.arc(p.x, p.y, (rr + 4) * mult, 0, Math.PI * 2);
        ctx.strokeStyle = pal.pinPulseStroke;
        ctx.lineWidth = 1.8;
        ctx.stroke();
      }

      ctx.beginPath();
      ctx.arc(p.x, p.y, rr, 0, Math.PI * 2);
      ctx.fillStyle = (isSel || isHov) ? pal.pinSelFill : col;
      ctx.fill();
      ctx.strokeStyle = isSel
        ? pal.pinSelStroke
        : (p.inRegionHighlight || p.inRadius || p.entRole)
          ? pal.pinHighlightStroke
          : pal.pinDefaultStroke;
      ctx.lineWidth = isSel ? 2.2 : (p.inRegionHighlight || p.inRadius || p.entRole) ? 1.4 : 0.9;
      ctx.stroke();

      // Crisp numeric convergence badge (2, 3, 4...) centered on multi-entity hotspots
      if (p.hotspotCount >= 2) {
        ctx.fillStyle = (isSel || isHov) ? pal.pinSelStroke : pal.hotspotBadgeText;
        ctx.font = "700 10px system-ui, sans-serif";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(String(p.hotspotCount), p.x, p.y + 0.5);
        ctx.textAlign = "left";
        ctx.textBaseline = "alphabetic";
      }

      visiblePins.push({ n: p.n, x: p.x, y: p.y, r: rr, primary: true });
    }

    // Map-Space Spiderfy (fanned radial cluster: delicate spokes STRICTLY BELOW fanned pins!)
    if (state.spiderfy && state.spiderfy.notes && state.spiderfy.notes.length >= 2) {
      const sp = state.spiderfy;
      const apt = projectLL(sp.anchorLon, sp.anchorLat);
      if (!isGlobe || apt.z >= 0) {
        const sNotes = sp.notes.slice(0, 14);
        const count = sNotes.length;
        const fanned = [];
        for (let i = 0; i < count; i++) {
          let rad, ang;
          if (count <= 8) {
            rad = Math.max(26, 20 + count * 2.2);
            ang = -Math.PI * 0.5 + (i / count) * Math.PI * 2;
          } else if (i < 6) {
            rad = 28;
            ang = -Math.PI * 0.5 + (i / 6) * Math.PI * 2;
          } else {
            const outerN = count - 6;
            rad = 52;
            ang = -Math.PI * 0.5 + ((i - 6 + 0.5) / outerN) * Math.PI * 2;
          }
          fanned.push({
            n: sNotes[i],
            x: apt.x + Math.cos(ang) * rad,
            y: apt.y + Math.sin(ang) * rad,
          });
        }

        // Step A: Delicate spoke lines + cluster anchor ring (STRICTLY BELOW fanned pins!)
        ctx.save();
        ctx.strokeStyle = pal.spiderSpoke;
        ctx.lineWidth = 1.15;
        ctx.beginPath();
        for (const fp of fanned) {
          ctx.moveTo(apt.x, apt.y);
          ctx.lineTo(fp.x, fp.y);
        }
        ctx.stroke();

        ctx.beginPath();
        ctx.arc(apt.x, apt.y, 4.2, 0, Math.PI * 2);
        ctx.fillStyle = pal.spiderCenter;
        ctx.fill();
        ctx.strokeStyle = pal.pinHighlightStroke;
        ctx.lineWidth = 1.1;
        ctx.stroke();
        ctx.restore();

        // Step B: Fanned individual building pins (STRICTLY ABOVE spokes!)
        for (const fp of fanned) {
          const isSel = selN === fp.n;
          const isHov = hoveredPin === fp.n;
          const rr = isSel ? 7.4 : isHov ? 6.6 : 5.6;
          const col = kindColor(fp.n.k);

          ctx.beginPath();
          ctx.arc(fp.x, fp.y, rr + 2.4, 0, Math.PI * 2);
          ctx.fillStyle = pal.haloRegion;
          ctx.fill();

          ctx.beginPath();
          ctx.arc(fp.x, fp.y, rr, 0, Math.PI * 2);
          ctx.fillStyle = (isSel || isHov) ? pal.pinSelFill : col;
          ctx.fill();
          ctx.strokeStyle = isSel ? pal.pinSelStroke : pal.pinHighlightStroke;
          ctx.lineWidth = isSel ? 2.1 : 1.35;
          ctx.stroke();

          visiblePins.push({ n: fp.n, x: fp.x, y: fp.y, r: rr, primary: true, spiderfied: true });
        }
      }
    }

    // Globe rim highlight (unclip sphere BEFORE Layer 10 hub labels so eastern limb labels never clip mid-word)
    if (isGlobe) {
      ctx.restore();
      ctx.beginPath();
      ctx.arc(cx, cy, R, 0, Math.PI * 2);
      ctx.strokeStyle = pal.globeRim;
      ctx.lineWidth = 1.25;
      ctx.stroke();
    }

    // =========================================================================
    // LAYER 10: Collision-Avoiding Smart Hub Labels + Dynamic Scale Bar
    // =========================================================================
    if (state.layers.labels && primaryPins.length) {
      const maxLabels = isGlobe
        ? Math.min(42, Math.round(10 + cam.gZoom * 6))
        : Math.min(55, Math.round(12 + (360 / Math.max(1, cam.span)) * 2.5));
      const sorted = primaryPins.slice().sort((a, b) => {
        if (a.n === selN) return -1;
        if (b.n === selN) return 1;
        if (a.n === hoveredPin) return -1;
        if (b.n === hoveredPin) return 1;
        const ha = a.hotspotCount || 0, hb = b.hotspotCount || 0;
        if (ha !== hb) return hb - ha;
        return b.n.in - a.n.in;
      });
      const placed = [];
      ctx.font = "600 11px system-ui, sans-serif";
      ctx.textBaseline = "middle";
      let count = 0;
      for (const p of sorted) {
        if (count >= maxLabels) break;
        const forceCollision = (p.n === selN || p.n === hoveredPin);
        const isHotspot = (p.hotspotCount >= 2 || p.entRole === "shared");
        if (!forceCollision && !isHotspot && !hasEntity && p.n.in < 2 && zoomedOut) continue;
        const text = p.n.t.split(",")[0];
        const tw = ctx.measureText(text).width;
        const bx0 = p.x + p.r + 4, by0 = p.y - 7, bx1 = bx0 + tw + 6, by1 = p.y + 7;
        if (bx1 > W - 8 || bx0 < 8 || by0 < 48 || by1 > H - 48) continue;
        let hit = false;
        if (!forceCollision) {
          for (const b of placed) {
            if (!(bx1 < b[0] || bx0 > b[2] || by1 < b[1] || by0 > b[3])) { hit = true; break; }
          }
        }
        if (hit) continue;
        placed.push([bx0 - 2, by0 - 1, bx1 + 2, by1 + 1]);
        count++;
        ctx.fillStyle = pal.labelBg;
        ctx.fillRect(bx0 - 2, by0, tw + 6, 14);
        if (pal.labelBorder) {
          ctx.strokeStyle = pal.labelBorder;
          ctx.lineWidth = 0.7;
          ctx.strokeRect(bx0 - 2, by0, tw + 6, 14);
        }
        ctx.fillStyle = (forceCollision || isHotspot) ? pal.labelTextForce : pal.labelText;
        ctx.fillText(text, bx0 + 1, p.y);
      }
      ctx.textBaseline = "alphabetic";
    }

    // Dynamic Cartographic Scale Bar + HUD Counters
    lastScale = computeScaleBar();
    if (typeof document !== "undefined") {
      const pinsEl = document.getElementById("cur-pins");
      if (pinsEl) pinsEl.textContent = primaryPins.length.toLocaleString();
      const zoomEl = document.getElementById("cur-zoom");
      if (zoomEl) {
        zoomEl.textContent = isGlobe
          ? `Globe ${cam.gZoom.toFixed(1)}×`
          : `2D ${cam.span.toFixed(cam.span < 10 ? 1 : 0)}°`;
      }
      const scaleLine = document.getElementById("scale-line");
      const scaleLabel = document.getElementById("scale-label");
      if (scaleLine) scaleLine.style.width = `${lastScale.px}px`;
      if (scaleLabel) scaleLabel.textContent = lastScale.label;
    }
  }

  // ---------- 60fps Demand-Driven Animation Loop (0% Idle CPU) ----------
  function requestFrame() {
    if (rafId !== null) return;
    if (typeof requestAnimationFrame !== "function") {
      draw();
      return;
    }
    rafId = requestAnimationFrame(tick);
  }

  function tick(now) {
    rafId = null;
    let needMore = false;
    pulseT = now;

    if (anim) {
      const rawT = Math.min(1, (now - anim.start) / anim.duration);
      const t = 1 - Math.pow(1 - rawT, 3); // cubic ease-out
      cam.lon = ((anim.sLon + (anim.eLon - anim.sLon) * t + 540) % 360) - 180;
      cam.lat = anim.sLat + (anim.eLat - anim.sLat) * t;
      cam.gZoom = anim.sGZ + (anim.eGZ - anim.sGZ) * t;
      cam.cx = anim.sCx + (anim.eCx - anim.sCx) * t;
      cam.cy = anim.sCy + (anim.eCy - anim.sCy) * t;
      cam.span = anim.sSp + (anim.eSp - anim.sSp) * t;
      if (rawT >= 1) anim = null;
      else needMore = true;
    } else if (Math.abs(vel.lon) > 0.02 || Math.abs(vel.lat) > 0.02) {
      cam.lon = ((cam.lon + vel.lon + 540) % 360) - 180;
      cam.lat = Math.max(-85, Math.min(85, cam.lat + vel.lat));
      vel.lon *= 0.90;
      vel.lat *= 0.90;
      needMore = true;
    }

    if (state.selectedNote && state.selectedNote.hasCoords && now < selectAnimUntil) {
      needMore = true;
    }

    draw();
    if (needMore) requestFrame();
  }

  // ---------- Multi-Pin Stacked Cluster & Spiderfy Picking ----------
  function _pickPinRecords(px, py) {
    const hits = [];
    for (let i = visiblePins.length - 1; i >= 0; i--) {
      const p = visiblePins[i];
      const d = Math.hypot(px - p.x, py - p.y);
      if (d <= Math.max(7.5, p.r + 3.5)) {
        hits.push({ n: p.n, d, primary: p.primary, spiderfied: !!p.spiderfied });
      }
    }
    hits.sort((a, b) => {
      if (a.spiderfied !== b.spiderfied) return a.spiderfied ? -1 : 1;
      if (a.primary !== b.primary) return a.primary ? -1 : 1;
      if (Math.abs(a.d - b.d) > 3) return a.d - b.d;
      return b.n.in - a.n.in;
    });
    return hits;
  }

  function pickPins(px, py) {
    return _pickPinRecords(px, py).map(h => h.n);
  }

  function pickPin(px, py) {
    const hits = pickPins(px, py);
    return hits.length ? hits[0] : null;
  }

  function openSpiderfy(notes, anchorLat, anchorLon) {
    const valid = (notes || []).filter(f => f && f.hasCoords).slice(0, 14);
    if (valid.length < 2) {
      state.spiderfy = null;
      requestFrame();
      return false;
    }
    const lat = typeof anchorLat === "number" ? anchorLat : valid[0].lat;
    const lon = typeof anchorLon === "number" ? anchorLon : valid[0].lon;
    state.spiderfy = { anchorLat: lat, anchorLon: lon, notes: valid };
    stackedAtClick = valid.slice();
    emitChange("spiderfy");
    requestFrame();
    return true;
  }

  function clearSpiderfy(silent) {
    if (!state.spiderfy) return false;
    state.spiderfy = null;
    if (!silent) {
      emitChange("spiderfy");
      requestFrame();
    }
    return true;
  }

  // ---------- Hover Setters (for bidirectional sidebar <-> map preview) ----------
  function setHoveredPin(noteOrNull) {
    if (hoveredPin === noteOrNull) return;
    hoveredPin = noteOrNull || null;
    requestFrame();
  }

  function setHoveredCountry(worldOrKeyOrNull) {
    const w = typeof worldOrKeyOrNull === "string"
      ? (WORLD_BY_PRIMARY.get(worldOrKeyOrNull) || null)
      : (worldOrKeyOrNull || null);
    if (hoveredCountry === w) return;
    hoveredCountry = w;
    requestFrame();
  }

  function setHoveredRegion(key, region) {
    const next = (key && region) ? { key, region } : null;
    const prevKey = hoveredRegion ? hoveredRegion.key : null;
    const prevReg = hoveredRegion ? hoveredRegion.region : null;
    const nextKey = next ? next.key : null;
    const nextReg = next ? next.region : null;
    if (prevKey === nextKey && prevReg === nextReg) return;
    hoveredRegion = next;
    requestFrame();
  }

  // ---------- Reactive Navigation, Filter, Theme & Layer Actions ----------
  function setTheme(nextTheme) {
    const target = nextTheme
      ? (nextTheme === "light" ? "light" : "dark")
      : (state.theme === "light" ? "dark" : "light");
    if (state.theme === target) return state.theme;
    state.theme = target;
    persistTheme(target);
    if (typeof document !== "undefined" && document.documentElement) {
      document.documentElement.setAttribute("data-theme", target);
    }
    emitChange("theme");
    requestFrame();
    return target;
  }

  function setMode(m) {
    if (m !== "globe" && m !== "flat") return;
    if (state.mode === m) return;
    anim = null;
    state.spiderfy = null;
    if (m === "flat") {
      cam.cx = cam.lon;
      cam.cy = cam.lat;
      cam.span = Math.max(0.5, Math.min(360, 180 / cam.gZoom));
    } else {
      cam.lon = ((cam.cx + 540) % 360) - 180;
      cam.lat = Math.max(-85, Math.min(85, cam.cy));
      cam.gZoom = Math.max(1.0, Math.min(34, 180 / Math.max(5, cam.span)));
    }
    state.mode = m;
    emitChange("mode");
    requestFrame();
  }

  function toggleLayer(layerKey, forceVal) {
    if (!Object.prototype.hasOwnProperty.call(state.layers, layerKey)) return false;
    state.layers[layerKey] = typeof forceVal === "boolean" ? forceVal : !state.layers[layerKey];
    emitChange("layer");
    requestFrame();
    return state.layers[layerKey];
  }

  function goGlobe(keepSearch) {
    state.tab = "places";
    state.level = "globe";
    state.curKey = null;
    state.curRegion = null;
    state.curBucket = null;
    state.caseEntities = [];
    syncLegacyEntities();
    state.pickingB = false;
    state.spiderfy = null;
    hoveredRegion = null;
    hoveredAdmin1 = null;
    if (!keepSearch) {
      state.selectedNote = null;
      stackedAtClick = [];
    }
    flyTo(-18, 24, 340);
    emitChange("nav");
    requestFrame();
  }

  function openCountry(key) {
    const w = WORLD_BY_PRIMARY.get(key);
    if (!w) return;
    state.tab = "places";
    state.level = "country";
    state.curKey = key;
    state.curRegion = null;
    state.curBucket = null;
    state.caseEntities = [];
    syncLegacyEntities();
    state.pickingB = false;
    state.spiderfy = null;
    hoveredRegion = null;
    hoveredAdmin1 = null;
    if (state.selectedNote && state.selectedNote.wkey !== key && state.selectedNote.spatialWkey !== key) {
      state.selectedNote = null;
      stackedAtClick = [];
    }
    flyToBbox(w.focusBbox);
    emitChange("nav");
    requestFrame();
  }

  function openRegion(key, regName) {
    const w = WORLD_BY_PRIMARY.get(key);
    state.tab = "places";
    state.level = "region";
    state.curKey = key;
    state.curRegion = regName;
    state.curBucket = null;
    state.caseEntities = [];
    syncLegacyEntities();
    state.pickingB = false;
    state.spiderfy = null;
    hoveredRegion = null;
    hoveredAdmin1 = null;
    if (
      state.selectedNote &&
      (state.selectedNote.wkey !== key || (state.selectedNote.region || "__none__") !== regName)
    ) {
      state.selectedNote = null;
      stackedAtClick = [];
    }
    const a1Polys = findAdmin1Polygons(key, regName);
    const a1Box = admin1Bbox(a1Polys);
    if (a1Box) {
      flyToBbox(a1Box);
    } else {
      const regNotes = (BY_COUNTRY.get(key) || []).filter(f => (f.region || "__none__") === regName);
      flyToNotes(regNotes, w ? w.focusBbox : null);
    }
    emitChange("nav");
    requestFrame();
  }

  function openBucket(b) {
    state.tab = "places";
    state.level = "bucket";
    state.curBucket = b;
    state.curKey = null;
    state.curRegion = null;
    state.spiderfy = null;
    hoveredRegion = null;
    hoveredAdmin1 = null;
    state.selectedNote = null;
    stackedAtClick = [];
    emitChange("nav");
    requestFrame();
  }

  function selectNote(idx, doFly, keepStack) {
    if (idx === null || idx === undefined) {
      state.selectedNote = null;
      stackedAtClick = [];
      emitChange("select");
      requestFrame();
      return;
    }
    const f = typeof idx === "object" ? idx : NOTES[idx];
    if (!f) return;
    state.selectedNote = f;
    if (!keepStack) {
      stackedAtClick = [];
      state.spiderfy = null;
    }
    selectAnimUntil = _now() + 2600;
    if (doFly && f.hasCoords) {
      state.spiderfy = null;
      const targetSpan = state.mode === "flat" ? Math.min(cam.span, 12) : 22;
      flyTo(f.lon, f.lat, targetSpan);
    }
    emitChange("select");
    requestFrame();
  }

  function setTab(t) {
    if (t !== "places" && t !== "entities" && t !== "saved") return;
    state.tab = t;
    emitChange("tab");
    requestFrame();
  }

  function _flyToCaseEntities() {
    const pinned = state.caseEntities;
    if (!pinned.length) return;
    if (pinned.length === 1) {
      const pts = pinned[0].locs.map(i => NOTES[i]).filter(f => f && f.hasCoords);
      if (pts.length) flyToNotes(pts, null);
      return;
    }
    const locCnt = new Map();
    for (const ent of pinned) {
      for (const li of ent.locs) locCnt.set(li, (locCnt.get(li) || 0) + 1);
    }
    const sharedPts = [];
    const unionPts = [];
    for (const [li, cnt] of locCnt.entries()) {
      const f = NOTES[li];
      if (!f || !f.hasCoords) continue;
      unionPts.push(f);
      if (cnt >= 2) sharedPts.push(f);
    }
    flyToNotes(sharedPts.length ? sharedPts : unionPts, null);
  }

  function addCaseEntity(eidx) {
    const e = typeof eidx === "object" ? eidx : ENTITIES[eidx];
    if (!e) return false;
    if (state.caseEntities.some(x => x.id === e.id)) {
      state.tab = "entities";
      state.pickingB = false;
      emitChange("entity");
      return false;
    }
    if (state.caseEntities.length >= MAX_CASE_ENTITIES) return false;
    state.tab = "entities";
    state.caseEntities = state.caseEntities.concat([e]);
    syncLegacyEntities();
    state.pickingB = false;
    state.spiderfy = null;
    _flyToCaseEntities();
    emitChange("entity");
    requestFrame();
    return true;
  }

  function removeCaseEntity(eidx) {
    const targetId = typeof eidx === "object" && eidx ? eidx.id : Number(eidx);
    const next = state.caseEntities.filter(x => x.id !== targetId);
    if (next.length === state.caseEntities.length) return false;
    state.caseEntities = next;
    syncLegacyEntities();
    if (!next.length) state.pickingB = false;
    else _flyToCaseEntities();
    emitChange("entity");
    requestFrame();
    return true;
  }

  function clearCaseEntities() {
    state.caseEntities = [];
    syncLegacyEntities();
    state.pickingB = false;
    emitChange("entity");
    requestFrame();
  }

  function openEntity(eidx) {
    const e = typeof eidx === "object" ? eidx : ENTITIES[eidx];
    if (!e) return;
    state.tab = "entities";
    state.caseEntities = [e];
    syncLegacyEntities();
    state.pickingB = false;
    state.spiderfy = null;
    _flyToCaseEntities();
    emitChange("entity");
    requestFrame();
  }

  function startCompare() {
    if (!state.caseEntities.length) return;
    if (state.caseEntities.length >= MAX_CASE_ENTITIES) return;
    state.tab = "entities";
    state.pickingB = true;
    emitChange("entity");
  }

  function cancelCompare() {
    state.pickingB = false;
    emitChange("entity");
  }

  function pickEntityB(eidx) {
    const e = typeof eidx === "object" ? eidx : ENTITIES[eidx];
    if (!e || !state.caseEntities.length) return;
    if (state.caseEntities.some(x => x.id === e.id)) return;
    state.tab = "entities";
    if (state.caseEntities.length === 1) {
      state.caseEntities = [state.caseEntities[0], e];
    } else if (state.caseEntities.length < MAX_CASE_ENTITIES) {
      state.caseEntities = state.caseEntities.concat([e]);
    } else {
      state.caseEntities = [state.caseEntities[0], e].concat(state.caseEntities.slice(2));
    }
    syncLegacyEntities();
    state.pickingB = false;
    state.spiderfy = null;
    _flyToCaseEntities();
    emitChange("entity");
    requestFrame();
  }

  function clearEntityB() {
    if (state.caseEntities.length <= 1) return;
    state.caseEntities = [state.caseEntities[0]];
    syncLegacyEntities();
    state.pickingB = false;
    _flyToCaseEntities();
    emitChange("entity");
    requestFrame();
  }

  function clearEntities() {
    clearCaseEntities();
  }

  // ---------- Spatial Radius Query Actions ----------
  function setRadiusMode(enabled) {
    const next = typeof enabled === "boolean" ? enabled : !state.radiusMode;
    if (state.radiusMode === next) return next;
    state.radiusMode = next;
    if (next) state.spiderfy = null;
    if (cv) cv.classList.toggle("crosshair", next);
    emitChange("radius");
    requestFrame();
    return next;
  }

  function setRadiusQuery(lat, lon, km) {
    if (!isFinite(lat) || !isFinite(lon) || !isFinite(km)) return null;
    const clampedLat = Math.max(-85, Math.min(85, Number(lat)));
    const clampedLon = ((Number(lon) + 540) % 360) - 180;
    const clampedKm = Math.max(1, Math.min(10000, Number(km)));
    state.radiusQuery = { lat: clampedLat, lon: clampedLon, km: clampedKm };
    state.spiderfy = null;
    invalidateRadiusCache();
    emitChange("radius");
    requestFrame();
    return state.radiusQuery;
  }

  function clearRadiusQuery() {
    state.radiusQuery = null;
    state.radiusMode = false;
    if (cv) cv.classList.remove("crosshair");
    invalidateRadiusCache();
    emitChange("radius");
    requestFrame();
  }

  // ---------- Temporal / Timeline Actions ----------
  function setYearRange(rangeOrNull) {
    if (!rangeOrNull) {
      state.yearRange = null;
    } else {
      const y0 = Math.round(Number(rangeOrNull[0]));
      const y1 = Math.round(Number(rangeOrNull[1]));
      if (!isFinite(y0) || !isFinite(y1)) return;
      state.yearRange = [Math.min(y0, y1), Math.max(y0, y1)];
    }
    recomputeFilters();
    invalidateRadiusCache();
    emitChange("timeline");
    requestFrame();
  }

  function setIncludeUndated(bool) {
    state.includeUndated = !!bool;
    recomputeFilters();
    invalidateRadiusCache();
    emitChange("timeline");
    requestFrame();
  }

  function setTimelineOpen(bool) {
    const next = typeof bool === "boolean" ? bool : !state.timelineOpen;
    state.timelineOpen = next;
    emitChange("timeline");
    return next;
  }

  // ---------- Offline HiDPI PNG Export (0 network) ----------
  function exportMapPNG(customTitle) {
    const fallbackPng = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=";
    if (typeof document === "undefined" || typeof document.createElement !== "function") {
      return fallbackPng;
    }
    // Ensure canvas is freshly rendered before snapshot
    if (cv && ctx) draw();

    const off = document.createElement("canvas");
    if (!off || typeof off.getContext !== "function" || typeof off.toDataURL !== "function") {
      return fallbackPng;
    }

    const pal = getPalette();
    const dpr = Math.min(2, (typeof root.devicePixelRatio === "number" && root.devicePixelRatio > 0) ? root.devicePixelRatio : 2);
    const mapW = Math.max(320, viewport.W || 1000);
    const mapH = Math.max(240, viewport.H || 700);
    const headerH = 44;
    const footerH = 38;
    const totalW = mapW;
    const totalH = headerH + mapH + footerH;

    off.width = Math.round(totalW * dpr);
    off.height = Math.round(totalH * dpr);
    const octx = off.getContext("2d");
    if (!octx) return fallbackPng;

    if (typeof octx.setTransform === "function") octx.setTransform(dpr, 0, 0, dpr, 0, 0);

    // Background fill
    octx.fillStyle = pal.exportBg;
    octx.fillRect(0, 0, totalW, totalH);

    // Header bar
    octx.fillStyle = pal.exportHeaderBg;
    octx.fillRect(0, 0, totalW, headerH);
    octx.strokeStyle = pal.exportBorder;
    octx.lineWidth = 1;
    octx.beginPath();
    octx.moveTo(0, headerH - 0.5);
    octx.lineTo(totalW, headerH - 0.5);
    octx.stroke();

    const titleText = String(customTitle || defaultViewName() || "Location Atlas");
    octx.fillStyle = pal.exportText;
    octx.font = "700 13px -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif";
    octx.textBaseline = "middle";
    octx.fillText("LOCATION ATLAS", 16, headerH * 0.5);

    octx.fillStyle = pal.exportSubtext;
    octx.font = "600 12.5px -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif";
    octx.fillText("—  " + titleText, 212, headerH * 0.5);

    const metaRight = [
      state.yearRange ? `${state.yearRange[0]}–${state.yearRange[1]}` : null,
      (GENERATED || "").slice(0, 10) || null,
    ].filter(Boolean).join(" · ");
    if (metaRight) {
      octx.textAlign = "right";
      octx.font = "500 11px ui-monospace, SFMono-Regular, Menlo, monospace";
      octx.fillText(metaRight, totalW - 16, headerH * 0.5);
      octx.textAlign = "left";
    }

    // Draw live map canvas snapshot
    if (cv && typeof octx.drawImage === "function") {
      try {
        octx.drawImage(cv, 0, 0, cv.width, cv.height, 0, headerH, mapW, mapH);
      } catch (_) { /* mock canvas without image buffer */ }
    }

    // Footer bar (legend swatches + scale bar + offline badge)
    const fy = headerH + mapH;
    octx.fillStyle = pal.exportHeaderBg;
    octx.fillRect(0, fy, totalW, footerH);
    octx.strokeStyle = pal.exportBorder;
    octx.beginPath();
    octx.moveTo(0, fy + 0.5);
    octx.lineTo(totalW, fy + 0.5);
    octx.stroke();

    // Left legend swatches
    let lx = 16;
    const midY = fy + footerH * 0.5;
    octx.font = "600 11px -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif";
    if (state.caseEntities.length) {
      for (let i = 0; i < Math.min(5, state.caseEntities.length); i++) {
        const ent = state.caseEntities[i];
        const col = caseEntityColor(i);
        octx.beginPath();
        octx.arc(lx + 4, midY, 4, 0, Math.PI * 2);
        octx.fillStyle = col;
        octx.fill();
        octx.fillStyle = pal.exportText;
        const lbl = ent.n.length > 18 ? ent.n.slice(0, 17) + "…" : ent.n;
        octx.fillText(lbl, lx + 12, midY);
        lx += 22 + (typeof octx.measureText === "function" ? octx.measureText(lbl).width : lbl.length * 6.2);
        if (lx > totalW - 340) break;
      }
      if (state.caseEntities.length >= 2 && lx < totalW - 280) {
        octx.beginPath();
        octx.arc(lx + 4, midY, 4.5, 0, Math.PI * 2);
        octx.fillStyle = pal.pinShared;
        octx.fill();
        octx.fillStyle = pal.exportText;
        octx.fillText("Convergence (≥2)", lx + 12, midY);
      }
    } else if (state.radiusQuery) {
      const rq = state.radiusQuery;
      const kmLbl = rq.km >= 10 ? Math.round(rq.km) : rq.km.toFixed(1);
      octx.fillStyle = pal.exportText;
      octx.fillText(`Radius ${kmLbl} km @ ${rq.lat.toFixed(3)}°, ${rq.lon.toFixed(3)}°`, lx, midY);
    } else {
      const kinds = ["city", "building", "landmark", "infrastructure", "region"];
      for (const k of kinds) {
        octx.beginPath();
        octx.arc(lx + 4, midY, 3.8, 0, Math.PI * 2);
        octx.fillStyle = kindColor(k);
        octx.fill();
        octx.fillStyle = pal.exportSubtext;
        const lbl = kindLabel(k);
        octx.fillText(lbl, lx + 11, midY);
        lx += 20 + (typeof octx.measureText === "function" ? octx.measureText(lbl).width : lbl.length * 6);
      }
    }

    // Right scale bar + offline footer
    const sc = lastScale || computeScaleBar();
    const offlineText = "100% Offline Vault Export";
    octx.textAlign = "right";
    octx.fillStyle = pal.exportSubtext;
    octx.font = "500 10.5px ui-monospace, SFMono-Regular, Menlo, monospace";
    octx.fillText(offlineText, totalW - 16, midY);

    const scaleRight = totalW - 188;
    const scaleLeft = scaleRight - sc.px;
    octx.strokeStyle = pal.exportText;
    octx.lineWidth = 1.5;
    octx.beginPath();
    octx.moveTo(scaleLeft, midY - 2);
    octx.lineTo(scaleLeft, midY + 4);
    octx.lineTo(scaleRight, midY + 4);
    octx.lineTo(scaleRight, midY - 2);
    octx.stroke();
    octx.fillStyle = pal.exportText;
    octx.font = "600 10px ui-monospace, SFMono-Regular, Menlo, monospace";
    octx.fillText(sc.label, scaleLeft - 8, midY + 1);
    octx.textAlign = "left";
    octx.textBaseline = "alphabetic";

    try {
      const url = off.toDataURL("image/png");
      return (typeof url === "string" && url.startsWith("data:image/png;base64,")) ? url : fallbackPng;
    } catch (_) {
      return fallbackPng;
    }
  }

  function setQuery(q) {
    state.query = String(q || "").trim();
    recomputeFilters();
    emitChange("filter");
    requestFrame();
  }

  function setKind(k) {
    state.kindFilter = k || "";
    recomputeFilters();
    emitChange("filter");
    requestFrame();
  }

  function setTag(t) {
    state.tagFilter = t || "";
    recomputeFilters();
    emitChange("filter");
    requestFrame();
  }

  function setCoordFilter(cf) {
    state.coordFilter = cf || "all";
    recomputeFilters();
    emitChange("filter");
    requestFrame();
  }

  function setSort(sortBy) {
    state.sortBy = sortBy || "links";
    emitChange("sort");
  }

  function setEntTag(t) {
    state.entTagFilter = t || "";
    state.tab = "entities";
    if (!state.pickingB) {
      state.caseEntities = [];
      syncLegacyEntities();
    }
    emitChange("filter");
    requestFrame();
  }

  function setEntSort(sortBy) {
    state.entSortBy = sortBy || "links";
    emitChange("sort");
  }

  function clearAllFilters() {
    state.kindFilter = "";
    state.tagFilter = "";
    state.coordFilter = "all";
    state.query = "";
    state.entTagFilter = "";
    state.yearRange = null;
    state.includeUndated = true;
    recomputeFilters();
    invalidateRadiusCache();
    emitChange("filter");
    requestFrame();
  }

  function loadView(id) {
    const view = getSavedViews().find(v => v.id === id);
    if (!view) return false;
    state.mode = (view.mode === "flat" ? "flat" : "globe");
    state.level = view.level || "globe";
    state.curKey = view.curKey || null;
    state.curRegion = view.curRegion || null;
    state.curBucket = view.curBucket || null;
    state.selectedNote = (typeof view.selectedNoteIdx === "number" && NOTES[view.selectedNoteIdx])
      ? NOTES[view.selectedNoteIdx]
      : null;

    if (Array.isArray(view.caseEntityIds) && view.caseEntityIds.length) {
      state.caseEntities = view.caseEntityIds
        .map(eid => ENTITIES[eid])
        .filter(Boolean)
        .slice(0, MAX_CASE_ENTITIES);
    } else {
      const legacy = [];
      if (typeof view.entityAId === "number" && ENTITIES[view.entityAId]) legacy.push(ENTITIES[view.entityAId]);
      if (typeof view.entityBId === "number" && ENTITIES[view.entityBId]) legacy.push(ENTITIES[view.entityBId]);
      state.caseEntities = legacy;
    }
    syncLegacyEntities();
    state.pickingB = false;

    state.radiusQuery = (view.radiusQuery && isFinite(view.radiusQuery.lat) && isFinite(view.radiusQuery.lon) && isFinite(view.radiusQuery.km))
      ? { lat: view.radiusQuery.lat, lon: view.radiusQuery.lon, km: view.radiusQuery.km }
      : null;
    state.radiusMode = false;
    if (cv) cv.classList.remove("crosshair");

    state.yearRange = (Array.isArray(view.yearRange) && view.yearRange.length >= 2)
      ? [Number(view.yearRange[0]), Number(view.yearRange[1])]
      : null;
    state.includeUndated = typeof view.includeUndated === "boolean" ? view.includeUndated : true;

    state.query = view.query || "";
    state.coordFilter = view.coordFilter || "all";
    state.kindFilter = view.kindFilter || "";
    state.tagFilter = view.tagFilter || "";
    state.entTagFilter = view.entTagFilter || "";
    if (view.layers) {
      for (const k of Object.keys(state.layers)) {
        if (typeof view.layers[k] === "boolean") state.layers[k] = view.layers[k];
      }
    }
    stackedAtClick = [];
    state.spiderfy = null;
    hoveredRegion = null;
    hoveredAdmin1 = null;
    if (state.selectedNote) selectAnimUntil = _now() + 2600;
    recomputeFilters();
    invalidateRadiusCache();

    if (view.cam) {
      const targetLon = state.mode === "flat" ? view.cam.cx : view.cam.lon;
      const targetLat = state.mode === "flat" ? view.cam.cy : view.cam.lat;
      const targetSpan = state.mode === "flat"
        ? view.cam.span
        : Math.max(4.5, 135 / Math.max(0.85, view.cam.gZoom || 1));
      flyTo(targetLon, targetLat, targetSpan, 550);
    }
    emitChange("loadView");
    requestFrame();
    return true;
  }

  // ---------- Hover Tooltip Rendering & Canvas Pointer Interaction ----------
  function positionTip(tipEl, px, py) {
    const pad = 14;
    let tx = px + pad, ty = py + pad;
    if (tx + 265 > viewport.W) tx = px - 265 - pad;
    if (ty + 86 > viewport.H) ty = py - 86 - pad;
    tipEl.style.left = Math.max(8, tx) + "px";
    tipEl.style.top = Math.max(8, ty) + "px";
  }

  function hideTip(tipEl) {
    if (!tipEl) return;
    tipEl.style.display = "none";
    tipEl.setAttribute("aria-hidden", "true");
  }

  function renderDefaultTip(tipEl, px, py, hits, pin, a1, a1Reg, ctry, activeKey) {
    if (!tipEl) return;
    if (pin) {
      let extraLine = "";
      if (state.caseEntities.length) {
        const matched = state.caseEntities.filter(e => e.locSet.has(pin.i));
        if (matched.length >= 2) {
          extraLine = `<div class="tb tip-stack">Convergence (${matched.length}): ${matched.map(e => esc(e.n)).join(" · ")}</div>`;
        } else if (matched.length === 1) {
          extraLine = `<div class="tb">Entity: ${esc(matched[0].n)}</div>`;
        }
      } else if (state.radiusQuery && pin.hasCoords) {
        const dKm = haversineKm(state.radiusQuery.lat, state.radiusQuery.lon, pin.lat, pin.lon);
        if (dKm <= state.radiusQuery.km) {
          extraLine = `<div class="tb">${dKm < 10 ? dKm.toFixed(1) : Math.round(dKm)} km from radius center</div>`;
        }
      }
      tipEl.innerHTML =
        `<div class="tt">${esc(pin.t)}</div>` +
        `<div class="ts">` +
          `<span style="color:${kindColor(pin.k)}">${esc(kindLabel(pin.k))}</span>` +
          (pin.region ? `<span>${esc(pin.region)}</span>` : "") +
          `<span>${pin.in} links</span>` +
          (pin.yr ? `<span>${pin.yr[0]}${pin.yr[1] !== pin.yr[0] ? "–" + pin.yr[1] : ""}</span>` : "") +
        `</div>` +
        extraLine +
        (hits.length > 1 ? `<div class="tb tip-stack">+${hits.length - 1} more stacked here · Click to fan out</div>` : "") +
        (pin.tg && pin.tg.length ? `<div class="tb">${pin.tg.slice(0, 5).map(t => "#" + esc(t)).join(" ")}</div>` : "");
      tipEl.style.display = "block";
      tipEl.setAttribute("aria-hidden", "false");
      positionTip(tipEl, px, py);
    } else if (a1) {
      const regName = a1Reg || a1.n;
      const ns = a1Reg ? (BY_COUNTRY.get(activeKey) || []).filter(f => filtered.set.has(f) && f.region === a1Reg) : [];
      const pl = ns.filter(f => f.hasCoords).length;
      const top = ns.length ? ns.slice().sort((a, b) => b.in - a.in)[0] : null;
      const w = WORLD_BY_PRIMARY.get(activeKey);
      tipEl.innerHTML =
        `<div class="tt">${esc(regName)}</div>` +
        `<div class="ts"><span>${esc(w ? w.n : a1.c)}</span><span>${ns.length} notes</span><span>${pl} plotted</span></div>` +
        (top
          ? `<div class="tb">Top hub: ${esc(top.t)} (${top.in})${a1Reg !== state.curRegion ? " · Click to drill into region" : ""}</div>`
          : `<div class="tb">${a1Reg ? "No filtered notes" : "No regional vault notes"}</div>`);
      tipEl.style.display = "block";
      tipEl.setAttribute("aria-hidden", "false");
      positionTip(tipEl, px, py);
    } else if (ctry) {
      const ns = filtered.byCountry.get(ctry.key) || [];
      const pl = ns.filter(f => f.hasCoords).length;
      const top = ns.length ? ns.slice().sort((a, b) => b.in - a.in)[0] : null;
      const isCur = ctry.key === state.curKey;
      tipEl.innerHTML =
        `<div class="tt">${esc(ctry.n)}</div>` +
        `<div class="ts"><span>${ns.length} notes</span><span>${pl} plotted</span></div>` +
        (top
          ? `<div class="tb">Top hub: ${esc(top.t)} (${top.in})${isCur ? "" : " · Click to drill in"}</div>`
          : `<div class="tb">No vault notes</div>`);
      tipEl.style.display = "block";
      tipEl.setAttribute("aria-hidden", "false");
      positionTip(tipEl, px, py);
    } else {
      hideTip(tipEl);
    }
  }

  let drag = null;
  let radiusDrag = null;

  function _bindCanvasEvents() {
    if (!cv || typeof root.addEventListener !== "function") return;
    const tipEl = typeof document !== "undefined" ? document.getElementById("tip") : null;
    const curLlEl = typeof document !== "undefined" ? document.getElementById("cur-ll") : null;

    cv.addEventListener("mousedown", e => {
      if (e.button !== 0) return;
      anim = null;
      vel.lon = vel.lat = 0;

      // Shift+Drag anywhere OR dragging with Radius tool armed draws a live geodesic circle
      if (e.shiftKey || state.radiusMode) {
        const rect = cv.getBoundingClientRect();
        const px = e.clientX - rect.left, py = e.clientY - rect.top;
        const ll = unproject(px, py);
        if (ll) {
          radiusDrag = {
            x: e.clientX, y: e.clientY,
            centerLon: ll[0], centerLat: ll[1],
            moved: false,
          };
          cv.classList.add("crosshair");
          return;
        }
      }

      drag = {
        x: e.clientX, y: e.clientY, lastX: e.clientX, lastY: e.clientY,
        lon: cam.lon, lat: cam.lat, cx: cam.cx, cy: cam.cy, moved: false,
      };
      cv.classList.add("dragging");
    });

    root.addEventListener("mousemove", e => {
      if (!cv) return;
      const rect = cv.getBoundingClientRect();
      const px = e.clientX - rect.left, py = e.clientY - rect.top;

      if (radiusDrag) {
        const dx = e.clientX - radiusDrag.x, dy = e.clientY - radiusDrag.y;
        if (Math.hypot(dx, dy) > 4) radiusDrag.moved = true;
        const ll = unproject(px, py);
        if (ll && radiusDrag.moved) {
          const km = Math.max(2, Math.min(8000, haversineKm(radiusDrag.centerLat, radiusDrag.centerLon, ll[1], ll[0])));
          state.radiusQuery = { lat: radiusDrag.centerLat, lon: radiusDrag.centerLon, km };
          state.spiderfy = null;
          invalidateRadiusCache();
          hideTip(tipEl);
          requestFrame();
        }
        return;
      }

      if (drag) {
        const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
        const stepX = e.clientX - drag.lastX, stepY = e.clientY - drag.lastY;
        drag.lastX = e.clientX; drag.lastY = e.clientY;
        if (Math.hypot(dx, dy) > 3) {
          drag.moved = true;
          if (state.spiderfy) state.spiderfy = null;
        }

        if (state.mode === "globe") {
          const sens = 115 / Math.max(1, globeRadius());
          cam.lon = ((drag.lon - dx * sens + 540) % 360) - 180;
          cam.lat = Math.max(-85, Math.min(85, drag.lat + dy * sens));
          vel.lon = -stepX * sens * 0.7;
          vel.lat = stepY * sens * 0.7;
        } else {
          const kLat = cam.span * (viewport.H / Math.max(1, viewport.W));
          cam.cx = drag.cx - (dx / Math.max(1, viewport.W)) * cam.span;
          cam.cy = Math.max(-85, Math.min(85, drag.cy + (dy / Math.max(1, viewport.H)) * kLat));
        }
        hideTip(tipEl);
        requestFrame();
        return;
      }

      if (px < 0 || py < 0 || px > viewport.W || py > viewport.H) {
        hideTip(tipEl);
        return;
      }

      const ll = unproject(px, py);
      if (curLlEl) curLlEl.textContent = ll ? `${ll[1].toFixed(2)}°, ${ll[0].toFixed(2)}°` : "—";

      const hits = pickPins(px, py);
      const pin = hits.length ? hits[0] : null;
      const activeKey = (state.level === "country" || state.level === "region") ? state.curKey : null;
      const a1 = (!pin && ll && activeKey && !state.caseEntities.length) ? pickAdmin1(activeKey, ll[0], ll[1]) : null;
      const a1Reg = a1 ? matchAdmin1ToVaultRegion(activeKey, a1) : null;
      const ctry = (!pin && !a1 && ll) ? pickCountry(ll[0], ll[1]) : null;
      const nextHovReg = (a1 && a1Reg && state.level === "country") ? { key: activeKey, region: a1Reg } : null;

      const changed = (
        pin !== hoveredPin ||
        ctry !== hoveredCountry ||
        a1 !== hoveredAdmin1 ||
        (nextHovReg ? nextHovReg.region : null) !== (hoveredRegion ? hoveredRegion.region : null)
      );

      hoveredPin = pin;
      hoveredAdmin1 = a1;
      const overSidebar = e.target && typeof e.target.closest === "function" && e.target.closest("#side");
      if (a1) hoveredRegion = nextHovReg;
      else if (!a1 && hoveredRegion && !overSidebar) hoveredRegion = null;
      hoveredCountry = ctry;

      const clickable = !!(
        pin ||
        (a1 && a1Reg && a1Reg !== state.curRegion) ||
        (ctry && ctry.key !== state.curKey && filtered.byCountry.has(ctry.key))
      );
      cv.classList.toggle("pointer", !state.radiusMode && clickable);

      renderDefaultTip(tipEl, px, py, hits, pin, a1, a1Reg, ctry, activeKey);

      if (changed) {
        emitHover({
          px, py, ll, pin, pins: hits, admin1: a1, admin1Region: a1Reg, country: ctry, activeKey,
        });
        requestFrame();
      }
    });

    root.addEventListener("mouseup", e => {
      if (radiusDrag) {
        const rd = radiusDrag;
        radiusDrag = null;
        const defaultKm = state.radiusQuery && !rd.moved
          ? state.radiusQuery.km
          : Math.max(10, Math.min(250, Math.round((lastScale || computeScaleBar()).km * 1.2)));
        if (!rd.moved) {
          state.radiusQuery = { lat: rd.centerLat, lon: rd.centerLon, km: defaultKm };
        }
        state.radiusMode = false;
        cv.classList.remove("crosshair");
        state.spiderfy = null;
        invalidateRadiusCache();
        emitChange("radius");
        requestFrame();
        return;
      }

      if (!drag) return;
      cv.classList.remove("dragging");
      const moved = drag.moved;
      drag = null;
      if (moved) {
        if (state.mode === "globe") requestFrame(); // inertia decay
        return;
      }
      const rect = cv.getBoundingClientRect();
      const px = e.clientX - rect.left, py = e.clientY - rect.top;
      if (px < 0 || py < 0 || px > viewport.W || py > viewport.H) return;

      // 1. Pin click takes top priority (Map-Space Spiderfy + stacked cluster support!)
      const recs = _pickPinRecords(px, py);
      if (recs.length) {
        const hits = recs.map(r => r.n);
        const clickedSpider = recs[0].spiderfied;
        const zoomedInEnough = (state.mode === "flat" && cam.span < 25) || (state.mode === "globe" && cam.gZoom > 3.5);
        if (clickedSpider) {
          // Clicking a fanned building selects it while keeping spiderfy open
          selectNote(hits[0].i, false, true);
          return;
        }
        if (hits.length >= 2 && zoomedInEnough) {
          openSpiderfy(hits, hits[0].lat, hits[0].lon);
          selectNote(hits[0].i, false, true);
          return;
        }
        state.spiderfy = null;
        stackedAtClick = hits.length > 1 ? hits : [];
        selectNote(hits[0].i, false, true);
        return;
      }

      // Clicking empty space collapses active spiderfy first
      if (state.spiderfy) {
        clearSpiderfy();
        return;
      }

      // 2. Direct Admin-1 state/province click inside active country drills straight into Region!
      const ll = unproject(px, py);
      if (ll) {
        const activeKey = (state.level === "country" || state.level === "region") ? state.curKey : null;
        if (activeKey && !state.caseEntities.length) {
          const a1 = pickAdmin1(activeKey, ll[0], ll[1]);
          if (a1) {
            const regName = matchAdmin1ToVaultRegion(activeKey, a1);
            if (regName && regName !== state.curRegion) {
              openRegion(activeKey, regName);
              return;
            }
          }
        }
        // 3. Country click drills ONLY into a DIFFERENT country (never accidental zoom-out!)
        const w = pickCountry(ll[0], ll[1]);
        if (w && w.key !== state.curKey && BY_COUNTRY.has(w.key)) {
          openCountry(w.key);
        }
      }
    });

    cv.addEventListener("wheel", e => {
      e.preventDefault();
      anim = null;
      if (state.spiderfy) state.spiderfy = null;
      const factor = e.deltaY < 0 ? 1.16 : 1 / 1.16;
      if (state.mode === "flat") {
        // Zoom toward cursor in 2D Flat Map mode
        const rect = cv.getBoundingClientRect();
        const px = e.clientX - rect.left, py = e.clientY - rect.top;
        const before = unprojFlat(px, py);
        cam.span = Math.max(0.08, Math.min(360, cam.span / factor));
        const after = unprojFlat(px, py);
        if (before && after) {
          cam.cx += before[0] - after[0];
          cam.cy = Math.max(-85, Math.min(85, cam.cy + before[1] - after[1]));
        }
      } else {
        cam.gZoom = Math.max(0.85, Math.min(38, cam.gZoom * factor));
      }
      requestFrame();
    }, { passive: false });

    // ResizeObserver keeps canvas razor-sharp whenever sidebar resizes or collapses
    if (typeof ResizeObserver === "function") {
      const stage = document.getElementById("stage") || cv;
      const ro = new ResizeObserver(() => resize());
      ro.observe(stage);
    }
    root.addEventListener("resize", resize);
  }

  function resize() {
    if (!cv || !ctx) return;
    const dpr = (typeof root.devicePixelRatio === "number" && root.devicePixelRatio > 0)
      ? root.devicePixelRatio
      : 1;
    const w = cv.clientWidth || viewport.W || 800;
    const h = cv.clientHeight || viewport.H || 600;
    viewport.W = w;
    viewport.H = h;
    cv.width = Math.round(w * dpr);
    cv.height = Math.round(h * dpr);
    if (typeof ctx.setTransform === "function") {
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
    draw();
  }

  // Bind DOM events & perform initial canvas draw if running in browser
  _bindCanvasEvents();
  if (cv && ctx) {
    resize();
  }

  // ---------- Export Complete Public Engine API onto window.Atlas ----------
  Object.assign(Atlas, {
    PALETTES,
    getPalette,
    setCanvas,
    resize,
    draw,
    requestFrame,
    flyTo,
    flyToBbox,
    flyToNotes,
    zoomStep,
    pickPins,
    pickPin,
    getVisiblePins: () => visiblePins,
    getStackedAtClick: () => stackedAtClick,
    getScaleBar: () => lastScale || computeScaleBar(),

    // Hover preview setters
    setHoveredPin,
    setHoveredCountry,
    setHoveredRegion,

    // State/navigation/theme/layer actions
    setTheme,
    setMode,
    toggleLayer,
    goGlobe,
    openCountry,
    openRegion,
    openBucket,
    selectNote,
    setTab,
    addCaseEntity,
    removeCaseEntity,
    clearCaseEntities,
    openEntity,
    startCompare,
    cancelCompare,
    pickEntityB,
    clearEntityB,
    clearEntities,
    setRadiusMode,
    setRadiusQuery,
    clearRadiusQuery,
    setYearRange,
    setIncludeUndated,
    setTimelineOpen,
    openSpiderfy,
    clearSpiderfy,
    exportMapPNG,
    setQuery,
    setKind,
    setTag,
    setCoordFilter,
    setSort,
    setEntTag,
    setEntSort,
    clearAllFilters,
    loadView,
  });
})(typeof window !== "undefined" ? window : globalThis);
