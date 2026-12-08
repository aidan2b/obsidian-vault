/* 02-geo.js — Cartographic projections (3D Orthographic Globe + 2D Flat Map),
 * Sutherland-Hodgman horizon-clipped ring tracing, geodesic distance & Prim MST,
 * smooth rounded convex hull, Admin-1 lookup/picking, and dynamic scale bar math.
 * 100% offline. Extends window.Atlas.
 */
(function (root) {
  "use strict";

  const Atlas = root.Atlas;
  if (!Atlas) throw new Error("02-geo.js requires 01-data.js to load first");

  const {
    RAD,
    DEG,
    WORLD,
    PLOTTED_NOTES,
    ADMIN1_BY_COUNTRY,
    BY_COUNTRY,
    WORLD_BY_PRIMARY,
    NOTES,
    ENTITIES,
    LOC_TO_ENTITIES,
    GENERATED,
    state,
    cam,
    filtered,
    norm,
    normReg,
    eachRingGroups,
    pip,
    kindLabel,
    getCaseSummary,
  } = Atlas;

  // Shared live viewport dimensions (updated by 03-renderer.js on resize)
  const viewport = Atlas.viewport || { W: 800, H: 600 };

  // ---------- 3D Orthographic Globe & 2D Flat Map Projections ----------
  function globeRadius() {
    return Math.min(viewport.W, viewport.H) * 0.43 * cam.gZoom;
  }

  // 3D orthographic forward projection for a point (cosLat, sinLat, lonRad)
  function projGlobe(cp, sp, lr, elev) {
    const l0 = cam.lon * RAD, p0 = cam.lat * RAD;
    const cp0 = Math.cos(p0), sp0 = Math.sin(p0);
    const dl = lr - l0;
    const cdl = Math.cos(dl), sdl = Math.sin(dl);
    const z = sp0 * sp + cp0 * cp * cdl;
    const R = globeRadius() * (elev || 1);
    const x = viewport.W * 0.5 + R * cp * sdl;
    const y = viewport.H * 0.5 - R * (cp0 * sp - sp0 * cp * cdl);
    return { x, y, z };
  }

  function unprojGlobe(px, py) {
    const R = globeRadius();
    if (R <= 0) return null;
    const nx = (px - viewport.W * 0.5) / R;
    const ny = -(py - viewport.H * 0.5) / R;
    const rho = Math.hypot(nx, ny);
    if (rho > 1) return null;
    const c = Math.asin(Math.min(1, rho));
    const l0 = cam.lon * RAD, p0 = cam.lat * RAD;
    const cp0 = Math.cos(p0), sp0 = Math.sin(p0);
    const sc = Math.sin(c), cc = Math.cos(c);
    const lat = Math.asin(
      Math.max(-1, Math.min(1, cc * sp0 + (rho > 1e-9 ? (ny * sc * cp0) / rho : 0)))
    );
    let lon = l0 + Math.atan2(nx * sc, rho * cp0 * cc - ny * sp0 * sc);
    lon = ((lon * DEG + 540) % 360) - 180;
    return [lon, lat * DEG];
  }

  function projFlat(lon, lat) {
    const W = viewport.W, H = viewport.H;
    const kLat = cam.span * (H / Math.max(1, W));
    return {
      x: W * 0.5 + ((lon - cam.cx) / cam.span) * W,
      y: H * 0.5 - ((lat - cam.cy) / kLat) * H,
      z: 1,
    };
  }

  function unprojFlat(px, py) {
    const W = viewport.W, H = viewport.H;
    const kLat = cam.span * (H / Math.max(1, W));
    const lon = cam.cx + ((px - W * 0.5) / Math.max(1, W)) * cam.span;
    const lat = cam.cy - ((py - H * 0.5) / Math.max(1, H)) * kLat;
    if (lat < -90 || lat > 90 || lon < -180 || lon > 180) return null;
    return [lon, lat];
  }

  function projectLL(lon, lat) {
    if (state.mode === "flat") return projFlat(lon, lat);
    const pr = lat * RAD;
    return projGlobe(Math.cos(pr), Math.sin(pr), lon * RAD, 1);
  }

  function unproject(px, py) {
    return state.mode === "flat" ? unprojFlat(px, py) : unprojGlobe(px, py);
  }

  // ---------- Sutherland-Hodgman Horizon-Clipped 3D Ring Tracing ----------
  function traceGlobeRing(ctx, r3, l0, cp0, sp0, R, cx, cy) {
    const n = r3.length;
    if (n < 3) return false;

    const pts = new Array(n);
    let anyFront = false, allFront = true;
    for (let i = 0; i < n; i++) {
      const v = r3[i];
      const dl = v[4] - l0;
      const cdl = Math.cos(dl), sdl = Math.sin(dl);
      const x = v[2] * sdl;
      const y = cp0 * v[3] - sp0 * v[2] * cdl;
      const z = sp0 * v[3] + cp0 * v[2] * cdl;
      if (z >= 0) anyFront = true;
      else allFront = false;
      pts[i] = [x, y, z];
    }
    if (!anyFront) return false;

    if (allFront) {
      ctx.moveTo(cx + R * pts[0][0], cy - R * pts[0][1]);
      for (let i = 1; i < n; i++) {
        ctx.lineTo(cx + R * pts[i][0], cy - R * pts[i][1]);
      }
      ctx.closePath();
      return true;
    }

    // Sutherland-Hodgman clip against z >= 0, tracking horizon boundary crossings
    const out = []; // [x, y, false | "exit" | "enter"]
    for (let i = 0; i < n; i++) {
      const a = pts[i];
      const b = pts[(i + 1) % n];
      const aIn = a[2] >= 0, bIn = b[2] >= 0;
      if (aIn) out.push([a[0], a[1], false]);
      if (aIn !== bIn) {
        const denom = a[2] - b[2];
        const t = Math.abs(denom) > 1e-12 ? a[2] / denom : 0.5;
        const ix = a[0] + t * (b[0] - a[0]);
        const iy = a[1] + t * (b[1] - a[1]);
        const h = Math.hypot(ix, iy) || 1;
        out.push([ix / h, iy / h, aIn ? "exit" : "enter"]);
      }
    }
    if (out.length < 3) return false;

    ctx.moveTo(cx + R * out[0][0], cy - R * out[0][1]);
    for (let i = 1; i <= out.length; i++) {
      const prev = out[i - 1];
      const cur = out[i % out.length];
      if (prev[2] === "exit" && cur[2] === "enter") {
        // Trace smoothly along the unit-circle horizon arc
        const a1 = Math.atan2(prev[1], prev[0]);
        const a2 = Math.atan2(cur[1], cur[0]);
        let da = a2 - a1;
        if (da > Math.PI) da -= 2 * Math.PI;
        if (da < -Math.PI) da += 2 * Math.PI;
        const steps = Math.max(3, Math.ceil(Math.abs(da) * 14));
        for (let s = 1; s <= steps; s++) {
          const ang = a1 + da * (s / steps);
          ctx.lineTo(cx + R * Math.cos(ang), cy - R * Math.sin(ang));
        }
      } else {
        ctx.lineTo(cx + R * cur[0], cy - R * cur[1]);
      }
    }
    ctx.closePath();
    return true;
  }

  function traceAdmin1Poly(ctx, a, isGlobe, l0, cp0, sp0, R, cx, cy) {
    let drew = false;
    if (isGlobe) {
      for (const r3 of a.rings3d) {
        if (traceGlobeRing(ctx, r3, l0, cp0, sp0, R, cx, cy)) drew = true;
      }
    } else {
      for (const r3 of a.rings3d) {
        for (let i = 0; i < r3.length; i++) {
          const pt = projFlat(r3[i][0], r3[i][1]);
          if (i === 0) ctx.moveTo(pt.x, pt.y);
          else ctx.lineTo(pt.x, pt.y);
        }
        ctx.closePath();
        drew = true;
      }
    }
    return drew;
  }

  // ---------- Haversine Distance & Nearest Vault Places ----------
  function haversineKm(lat1, lon1, lat2, lon2) {
    const dLat = (lat2 - lat1) * RAD;
    const dLon = (lon2 - lon1) * RAD;
    const sLat = Math.sin(dLat * 0.5);
    const sLon = Math.sin(dLon * 0.5);
    const a = sLat * sLat + Math.cos(lat1 * RAD) * Math.cos(lat2 * RAD) * sLon * sLon;
    return 6371 * 2 * Math.atan2(Math.sqrt(Math.max(0, a)), Math.sqrt(Math.max(0, 1 - a)));
  }

  function nearestNotes(note, k) {
    if (!note || !note.hasCoords) return [];
    const scored = [];
    for (const f of PLOTTED_NOTES) {
      if (f === note) continue;
      const d = haversineKm(note.lat, note.lon, f.lat, f.lon);
      scored.push([d, f]);
    }
    scored.sort((a, b) => a[0] - b[0]);
    return scored.slice(0, k || 6);
  }

  // ---------- Prim's Geodesic Minimum Spanning Tree ----------
  function computeEntityMST(pts, capLimit) {
    if (!pts || pts.length < 2) return [];
    const cap = pts.slice(0, capLimit || 60);
    const n = cap.length;
    const used = new Uint8Array(n);
    const minD = new Float64Array(n).fill(Infinity);
    const parent = new Int32Array(n).fill(-1);
    minD[0] = 0;
    const edges = [];

    for (let step = 0; step < n; step++) {
      let u = -1, best = Infinity;
      for (let i = 0; i < n; i++) {
        if (!used[i] && minD[i] < best) {
          best = minD[i];
          u = i;
        }
      }
      if (u < 0) break;
      used[u] = 1;
      if (parent[u] >= 0) edges.push([cap[parent[u]], cap[u]]);
      for (let v = 0; v < n; v++) {
        if (used[v]) continue;
        const d = haversineKm(cap[u].lat, cap[u].lon, cap[v].lat, cap[v].lon);
        if (d < minD[v]) {
          minD[v] = d;
          parent[v] = u;
        }
      }
    }
    return edges;
  }

  const _mstCache = new Map();
  function getEntityMST(ent) {
    if (!ent) return [];
    if (_mstCache.has(ent.id)) return _mstCache.get(ent.id);
    const pts = ent.locs.map(i => NOTES[i]).filter(f => f && f.hasCoords);
    const edges = computeEntityMST(pts);
    _mstCache.set(ent.id, edges);
    return edges;
  }

  // ---------- 2D Convex Hull & Smooth Rounded Region Shape Fallback ----------
  function convexHull2D(pts) {
    if (!pts || pts.length <= 2) return (pts || []).slice();
    const s = pts.slice().sort((a, b) => a.x - b.x || a.y - b.y);
    const cross = (o, a, b) => (a.x - o.x) * (b.y - o.y) - (a.y - o.y) * (b.x - o.x);
    const lower = [];
    for (const p of s) {
      while (lower.length >= 2 && cross(lower[lower.length - 2], lower[lower.length - 1], p) <= 0) {
        lower.pop();
      }
      lower.push(p);
    }
    const upper = [];
    for (let i = s.length - 1; i >= 0; i--) {
      const p = s[i];
      while (upper.length >= 2 && cross(upper[upper.length - 2], upper[upper.length - 1], p) <= 0) {
        upper.pop();
      }
      upper.push(p);
    }
    lower.pop();
    upper.pop();
    return lower.concat(upper);
  }

  function drawRegionShape(ctx, pts, isPreview, style) {
    if (!pts || !pts.length) return;
    const st = style || {};
    const fill = st.fill || (isPreview ? "rgba(52,211,153,0.12)" : "rgba(56,189,248,0.17)");
    const stroke = st.stroke || (isPreview ? "rgba(52,211,153,0.75)" : "rgba(56,189,248,0.88)");
    const glow = st.glow || (isPreview ? "rgba(52,211,153,0.28)" : "rgba(56,189,248,0.34)");
    const pad = 18;

    ctx.save();
    if (isPreview) ctx.setLineDash([5, 4]);

    if (pts.length === 1) {
      ctx.beginPath();
      ctx.arc(pts[0].x, pts[0].y, pad + 6, 0, Math.PI * 2);
      ctx.fillStyle = fill; ctx.fill();
      ctx.strokeStyle = glow; ctx.lineWidth = 5; ctx.stroke();
      ctx.strokeStyle = stroke; ctx.lineWidth = 1.6; ctx.stroke();
      ctx.restore();
      return;
    }

    if (pts.length === 2) {
      const a = pts[0], b = pts[1];
      const ang = Math.atan2(b.y - a.y, b.x - a.x);
      ctx.beginPath();
      ctx.arc(a.x, a.y, pad, ang + Math.PI / 2, ang + 1.5 * Math.PI);
      ctx.arc(b.x, b.y, pad, ang - Math.PI / 2, ang + Math.PI / 2);
      ctx.closePath();
      ctx.fillStyle = fill; ctx.fill();
      ctx.strokeStyle = glow; ctx.lineWidth = 5; ctx.stroke();
      ctx.strokeStyle = stroke; ctx.lineWidth = 1.6; ctx.stroke();
      ctx.restore();
      return;
    }

    const hull = convexHull2D(pts);
    if (hull.length < 3) {
      ctx.restore();
      drawRegionShape(ctx, [hull[0], hull[hull.length - 1]], isPreview, style);
      return;
    }

    // Expand hull smoothly outward from centroid so boundary encloses dots cleanly
    let cx = 0, cy = 0;
    for (const p of hull) { cx += p.x; cy += p.y; }
    cx /= hull.length; cy /= hull.length;
    const exp = hull.map(p => {
      const dx = p.x - cx, dy = p.y - cy;
      const d = Math.hypot(dx, dy) || 1;
      return { x: p.x + (dx / d) * pad, y: p.y + (dy / d) * pad };
    });

    // Smooth closed quadratic curve through midpoints of expanded hull
    ctx.beginPath();
    const n = exp.length;
    const m0x = (exp[n - 1].x + exp[0].x) * 0.5;
    const m0y = (exp[n - 1].y + exp[0].y) * 0.5;
    ctx.moveTo(m0x, m0y);
    for (let i = 0; i < n; i++) {
      const cur = exp[i];
      const nxt = exp[(i + 1) % n];
      ctx.quadraticCurveTo(cur.x, cur.y, (cur.x + nxt.x) * 0.5, (cur.y + nxt.y) * 0.5);
    }
    ctx.closePath();
    ctx.fillStyle = fill; ctx.fill();
    ctx.strokeStyle = glow; ctx.lineWidth = 5.5; ctx.stroke();
    ctx.strokeStyle = stroke; ctx.lineWidth = 1.7; ctx.stroke();
    ctx.restore();
  }

  function drawAdmin1Highlight(ctx, polys, isPreview, isGlobe, l0, cp0, sp0, R, cx, cy, style) {
    if (!polys || !polys.length) return;
    const st = style || {};
    const fill = st.fill || (isPreview ? "rgba(52,211,153,0.16)" : "rgba(56,189,248,0.22)");
    const stroke = st.stroke || (isPreview ? "rgba(52,211,153,0.85)" : "rgba(56,189,248,0.92)");
    const glow = st.glow || (isPreview ? "rgba(52,211,153,0.26)" : "rgba(56,189,248,0.34)");

    ctx.save();
    if (isPreview) ctx.setLineDash([5, 4]);
    ctx.beginPath();
    let drew = false;
    for (const a of polys) {
      if (traceAdmin1Poly(ctx, a, isGlobe, l0, cp0, sp0, R, cx, cy)) drew = true;
    }
    if (drew) {
      ctx.fillStyle = fill; ctx.fill();
      ctx.strokeStyle = glow; ctx.lineWidth = 4.5; ctx.stroke();
      ctx.strokeStyle = stroke; ctx.lineWidth = 1.6; ctx.stroke();
    }
    ctx.restore();
  }

  // ---------- Country & Admin-1 Lookup / Picking ----------
  function pickCountry(lon, lat) {
    for (const w of WORLD) {
      if (lon < w.bbox0 || lon > w.bbox2 || lat < w.bbox1 || lat > w.bbox3) continue;
      let hit = false;
      eachRingGroups(w.g, poly => {
        if (!hit && pip(lon, lat, poly)) hit = true;
      });
      if (hit) return w;
    }
    return null;
  }

  const ADMIN1_MATCH_CACHE = new Map();

  function findAdmin1Polygons(wkey, regName) {
    if (!wkey || !regName || regName === "__none__") return [];
    const ck = wkey + "|" + regName;
    if (ADMIN1_MATCH_CACHE.has(ck)) return ADMIN1_MATCH_CACHE.get(ck);
    const list = ADMIN1_BY_COUNTRY.get(wkey) || [];
    const target = normReg(regName);
    const rawTarget = norm(regName);
    // 1. Exact Admin-1 name/alias match
    let hits = list.filter(a => a.nameKeys.has(target) || (a.al || []).some(x => norm(x) === rawTarget));
    // 2. Macro-region or geonunit match (England, Scotland, Wales, Catalonia, Sicily, Corsica, Lombardy, Flanders)
    if (!hits.length) {
      hits = list.filter(a => (a.rgKey && a.rgKey === target) || (a.guKey && a.guKey === target));
    }
    ADMIN1_MATCH_CACHE.set(ck, hits);
    return hits;
  }

  function admin1Bbox(polys) {
    if (!polys || !polys.length) return null;
    let minX = 1e9, minY = 1e9, maxX = -1e9, maxY = -1e9;
    for (const a of polys) {
      const b = a.focusBbox;
      if (b[0] < minX) minX = b[0];
      if (b[2] > maxX) maxX = b[2];
      if (b[1] < minY) minY = b[1];
      if (b[3] > maxY) maxY = b[3];
    }
    if (maxX - minX > 180) return polys[0].focusBbox;
    return [minX, minY, maxX, maxY];
  }

  function pickAdmin1(wkey, lon, lat) {
    const list = ADMIN1_BY_COUNTRY.get(wkey);
    if (!list) return null;
    for (const a of list) {
      if (lon < a.bbox0 || lon > a.bbox2 || lat < a.bbox1 || lat > a.bbox3) continue;
      let hit = false;
      eachRingGroups(a.g, poly => {
        if (!hit && pip(lon, lat, poly)) hit = true;
      });
      if (hit) return a;
    }
    return null;
  }

  function matchAdmin1ToVaultRegion(wkey, a) {
    if (!a || !wkey) return null;
    const notes = BY_COUNTRY.get(wkey) || [];
    const regs = new Set();
    for (const f of notes) {
      if (f.region) regs.add(f.region);
    }
    // 1. Direct name match
    for (const r of regs) {
      const nr = normReg(r);
      if (a.nameKeys.has(nr) || (a.al || []).some(x => norm(x) === norm(r))) return r;
    }
    // 2. Macro-region / geonunit match (e.g. clicking any Scottish council area -> Scotland)
    for (const r of regs) {
      const nr = normReg(r);
      if ((a.rgKey && a.rgKey === nr) || (a.guKey && a.guKey === nr)) return r;
    }
    return null;
  }

  // ---------- Dynamic Cartographic Scale Bar Calculation ----------
  const SCALE_STEPS_KM = [
    0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000,
  ];

  function computeScaleBar() {
    const W = Math.max(1, viewport.W);
    const H = Math.max(1, viewport.H);
    const cx = W * 0.5, cy = H * 0.5;
    let kmPerPx = 0;

    if (state.mode === "globe") {
      const R = globeRadius();
      const dx = Math.max(8, Math.min(80, R * 0.22));
      const ll1 = unprojGlobe(cx - dx * 0.5, cy);
      const ll2 = unprojGlobe(cx + dx * 0.5, cy);
      if (ll1 && ll2) {
        kmPerPx = haversineKm(ll1[1], ll1[0], ll2[1], ll2[0]) / dx;
      }
      if (!isFinite(kmPerPx) || kmPerPx <= 0) {
        kmPerPx = 6371 / Math.max(1, R);
      }
    } else {
      const lat0 = Math.max(-84, Math.min(84, cam.cy));
      const degPerPx = cam.span / W;
      kmPerPx = degPerPx * 111.31949 * Math.max(0.08, Math.cos(lat0 * RAD));
    }

    if (!isFinite(kmPerPx) || kmPerPx <= 0) {
      return { km: 1000, mi: 621, px: 84, labelKm: "1,000 km", labelMi: "621 mi", label: "1,000 km · 621 mi", kmPerPx: 12 };
    }

    const targetPx = 92;
    let bestKm = SCALE_STEPS_KM[0];
    let bestDiff = Infinity;
    for (const step of SCALE_STEPS_KM) {
      const px = step / kmPerPx;
      if (px >= 50 && px <= 135) {
        const diff = Math.abs(px - targetPx);
        if (diff < bestDiff) {
          bestDiff = diff;
          bestKm = step;
        }
      }
    }
    if (bestDiff === Infinity) {
      // Fallback: pick closest step to targetPx
      for (const step of SCALE_STEPS_KM) {
        const diff = Math.abs((step / kmPerPx) - targetPx);
        if (diff < bestDiff) {
          bestDiff = diff;
          bestKm = step;
        }
      }
    }

    const px = Math.max(28, Math.min(156, Math.round(bestKm / kmPerPx)));
    const miRaw = bestKm * 0.621371;
    const labelKm = bestKm < 1
      ? `${Math.round(bestKm * 1000)} m`
      : `${bestKm.toLocaleString()} km`;
    const labelMi = miRaw < 1
      ? `${miRaw.toFixed(2)} mi`
      : miRaw < 10
        ? `${miRaw.toFixed(1)} mi`
        : `${Math.round(miRaw).toLocaleString()} mi`;

    return {
      km: bestKm,
      mi: Math.round(miRaw * 100) / 100,
      px,
      labelKm,
      labelMi,
      label: `${labelKm} · ${labelMi}`,
      kmPerPx,
    };
  }

  // ---------- Geodesic Circle & Spatial Radius Query ----------
  function geodesicCirclePoints(lat, lon, km, steps) {
    const n = Math.max(24, steps || 64);
    const phi1 = lat * RAD;
    const lam1 = lon * RAD;
    const sinP1 = Math.sin(phi1), cosP1 = Math.cos(phi1);
    const delta = Math.max(0.0001, Math.min(Math.PI * 0.96, km / 6371.0088));
    const sinD = Math.sin(delta), cosD = Math.cos(delta);
    const ring = new Array(n + 1);

    for (let k = 0; k <= n; k++) {
      const theta = (k / n) * Math.PI * 2;
      const sinP2 = Math.max(-1, Math.min(1, sinP1 * cosD + cosP1 * sinD * Math.cos(theta)));
      const phi2 = Math.asin(sinP2);
      const lam2 = lam1 + Math.atan2(Math.sin(theta) * sinD * cosP1, cosD - sinP1 * sinP2);
      let lonDeg = ((lam2 * DEG + 540) % 360) - 180;
      const latDeg = phi2 * DEG;
      const lr = lonDeg * RAD;
      ring[k] = [lonDeg, latDeg, Math.cos(phi2), sinP2, lr];
    }
    return ring;
  }

  function drawRadiusCircle(ctx, lat, lon, km, isGlobe, l0, cp0, sp0, R, cx, cy, style) {
    if (!isFinite(lat) || !isFinite(lon) || !isFinite(km) || km <= 0) return false;
    const st = style || {};
    const fill = st.fill || "rgba(45,212,191,0.13)";
    const stroke = st.stroke || "rgba(45,212,191,0.92)";
    const glow = st.glow || "rgba(45,212,191,0.28)";
    const r3 = geodesicCirclePoints(lat, lon, km, 64);

    ctx.save();
    let drew = false;
    if (isGlobe) {
      ctx.beginPath();
      drew = traceGlobeRing(ctx, r3, l0, cp0, sp0, R, cx, cy);
      if (drew) {
        ctx.fillStyle = fill;
        ctx.fill();
        ctx.strokeStyle = glow;
        ctx.lineWidth = 4.5;
        ctx.stroke();
        ctx.setLineDash([6, 4]);
        ctx.strokeStyle = stroke;
        ctx.lineWidth = 1.75;
        ctx.stroke();
      }
    } else {
      // Check if geodesic ring wraps across the ±180° antimeridian
      let wraps = false;
      for (let i = 1; i < r3.length; i++) {
        if (Math.abs(r3[i][0] - r3[i - 1][0]) > 180) { wraps = true; break; }
      }
      ctx.beginPath();
      if (!wraps) {
        for (let i = 0; i < r3.length; i++) {
          const pt = projFlat(r3[i][0], r3[i][1]);
          if (i === 0) ctx.moveTo(pt.x, pt.y);
          else ctx.lineTo(pt.x, pt.y);
        }
        ctx.closePath();
        drew = true;
        ctx.fillStyle = fill;
        ctx.fill();
        ctx.strokeStyle = glow;
        ctx.lineWidth = 4.5;
        ctx.stroke();
        ctx.setLineDash([6, 4]);
        ctx.strokeStyle = stroke;
        ctx.lineWidth = 1.75;
        ctx.stroke();
      } else {
        // Antimeridian-safe split stroke segments
        let pen = false;
        for (let i = 0; i < r3.length; i++) {
          if (i > 0 && Math.abs(r3[i][0] - r3[i - 1][0]) > 180) pen = false;
          const pt = projFlat(r3[i][0], r3[i][1]);
          if (!pen) { ctx.moveTo(pt.x, pt.y); pen = true; }
          else ctx.lineTo(pt.x, pt.y);
        }
        drew = true;
        ctx.strokeStyle = glow;
        ctx.lineWidth = 4.5;
        ctx.stroke();
        ctx.setLineDash([6, 4]);
        ctx.strokeStyle = stroke;
        ctx.lineWidth = 1.75;
        ctx.stroke();
      }
    }

    // Subtle center crosshair marker
    const cpt = projectLL(lon, lat);
    if (!isGlobe || cpt.z >= 0) {
      ctx.setLineDash([]);
      ctx.strokeStyle = stroke;
      ctx.lineWidth = 1.25;
      ctx.beginPath();
      ctx.moveTo(cpt.x - 5, cpt.y);
      ctx.lineTo(cpt.x + 5, cpt.y);
      ctx.moveTo(cpt.x, cpt.y - 5);
      ctx.lineTo(cpt.x, cpt.y + 5);
      ctx.stroke();
    }
    ctx.restore();
    return drew;
  }

  let _radiusCacheKey = "";
  let _radiusCacheVal = null;

  function invalidateRadiusCache() {
    _radiusCacheKey = "";
    _radiusCacheVal = null;
  }

  function getRadiusSummary() {
    const rq = state.radiusQuery;
    if (!rq || !isFinite(rq.lat) || !isFinite(rq.lon) || !isFinite(rq.km)) return null;
    const ck = `${rq.lat.toFixed(5)}|${rq.lon.toFixed(5)}|${rq.km.toFixed(2)}|${filtered.version}`;
    if (_radiusCacheKey === ck && _radiusCacheVal) return _radiusCacheVal;

    const inZone = [];
    const noteSet = new Set();
    const entHits = new Map();
    const tagCounts = new Map();

    for (const f of filtered.plotted) {
      const d = haversineKm(rq.lat, rq.lon, f.lat, f.lon);
      if (d <= rq.km) {
        inZone.push({ note: f, km: d });
        noteSet.add(f);
        const elist = LOC_TO_ENTITIES[f.i];
        if (elist) {
          for (const eidx of elist) {
            entHits.set(eidx, (entHits.get(eidx) || 0) + 1);
          }
        }
        if (f.tg) {
          for (const t of f.tg) {
            tagCounts.set(t, (tagCounts.get(t) || 0) + 1);
          }
        }
      }
    }

    inZone.sort((a, b) => (a.km - b.km) || (b.note.in - a.note.in));

    const entities = [...entHits.entries()]
      .map(([eidx, hits]) => ({
        ent: ENTITIES[eidx],
        hits,
        in: ENTITIES[eidx].in,
      }))
      .sort((a, b) => (b.hits - a.hits) || (b.in - a.in) || a.ent.n.localeCompare(b.ent.n))
      .slice(0, 30);

    const tags = [...tagCounts.entries()]
      .map(([tag, count]) => ({ tag, count }))
      .sort((a, b) => (b.count - a.count) || a.tag.localeCompare(b.tag))
      .slice(0, 15);

    const summary = {
      center: { lat: rq.lat, lon: rq.lon },
      km: rq.km,
      notes: inZone,
      noteSet,
      entities,
      totalEntities: entHits.size,
      tags,
    };
    _radiusCacheKey = ck;
    _radiusCacheVal = summary;
    return summary;
  }

  // ---------- Offline Obsidian Markdown Dossier Export ----------
  function generateCaseMarkdown() {
    const lines = [];
    const stamp = (GENERATED || "").slice(0, 10) || "offline";
    const yrNote = state.yearRange ? ` · Years: ${state.yearRange[0]}–${state.yearRange[1]}` : "";

    if (state.caseEntities && state.caseEntities.length) {
      const cs = getCaseSummary();
      const titleNames = cs.entities.map(x => x.ent.n).join(" + ");
      lines.push(`# Case Dossier: ${titleNames}`);
      lines.push("");
      lines.push(`> Generated offline from the vault Location Atlas (${stamp}${yrNote})`);
      lines.push(`> Pinned Entities: **${cs.entities.length}** · Convergence Hotspots (≥2): **${cs.hotspots.length}**`);
      lines.push("");
      lines.push("## Pinned Entities");
      for (const pe of cs.perEntity) {
        const yrStr = pe.ent.yr ? ` (${pe.ent.yr[0]}–${pe.ent.yr[1]})` : "";
        lines.push(`- [[${pe.ent.n}]] — ${pe.plotted}/${pe.total} plotted places · ${pe.sharedCount} shared · ${pe.ent.in} vault links${yrStr}`);
      }
      lines.push("");
      if (cs.hotspots.length) {
        lines.push("## Convergence Hotspots (≥ 2 Entities)");
        for (const hs of cs.hotspots.slice(0, 50)) {
          const f = hs.note;
          const coords = f.hasCoords ? ` \`${f.lat.toFixed(4)}, ${f.lon.toFixed(4)}\`` : "";
          const who = hs.entities.map(e => `[[${e.n}]]`).join(", ");
          lines.push(`- **${hs.count}×** [[${f.t}]]${coords} — ${who}`);
        }
        lines.push("");
      }
      lines.push("## Entity Footprints (Top Plotted Locations)");
      for (const pe of cs.perEntity) {
        const topLocs = pe.allNotes
          .filter(f => f.hasCoords)
          .sort((a, b) => b.in - a.in)
          .slice(0, 15);
        lines.push(`### [[${pe.ent.n}]]`);
        if (!topLocs.length) {
          lines.push("- _(No plotted locations)_");
        } else {
          for (const f of topLocs) {
            lines.push(`- [[${f.t}]] (\`${f.lat.toFixed(4)}, ${f.lon.toFixed(4)}\`, ${f.in} inbound)`);
          }
        }
        lines.push("");
      }
      if (cs.suggested.length) {
        lines.push("## Suggested Co-Occurring Entities");
        for (const s of cs.suggested.slice(0, 10)) {
          lines.push(`- [[${s.ent.n}]] (${s.shared} shared locations · ${s.ent.in} vault links)`);
        }
        lines.push("");
      }
      return lines.join("\n").trim() + "\n";
    }

    if (state.radiusQuery) {
      const rs = getRadiusSummary();
      const kmLbl = rs.km >= 10 ? Math.round(rs.km) : rs.km.toFixed(1);
      lines.push(`# Spatial Radius Query (${kmLbl} km)`);
      lines.push("");
      lines.push(`> Center: \`${rs.center.lat.toFixed(4)}, ${rs.center.lon.toFixed(4)}\` · Radius: **${kmLbl} km** (${stamp}${yrNote})`);
      lines.push(`> Places in Zone: **${rs.notes.length}** · Intersecting Entities: **${rs.totalEntities}**`);
      lines.push("");
      if (rs.entities.length) {
        lines.push("## Top Intersecting Vault Entities");
        for (const e of rs.entities.slice(0, 20)) {
          lines.push(`- [[${e.ent.n}]] — ${e.hits} place${e.hits === 1 ? "" : "s"} in zone · ${e.in} vault links`);
        }
        lines.push("");
      }
      if (rs.tags.length) {
        lines.push("## Top Tags in Zone");
        lines.push(rs.tags.slice(0, 12).map(t => `#${t.tag} (${t.count})`).join(" · "));
        lines.push("");
      }
      lines.push("## Places in Zone (Sorted by Distance)");
      for (const item of rs.notes.slice(0, 80)) {
        const f = item.note;
        const dStr = item.km < 10 ? item.km.toFixed(1) : Math.round(item.km);
        lines.push(`- [[${f.t}]] — ${dStr} km · ${kindLabel(f.k)} · \`${f.lat.toFixed(4)}, ${f.lon.toFixed(4)}\``);
      }
      lines.push("");
      return lines.join("\n").trim() + "\n";
    }

    if (state.selectedNote) {
      const f = state.selectedNote;
      lines.push(`# Location Brief: [[${f.t}]]`);
      lines.push("");
      const locPath = [f.wname || f.c, f.region].filter(Boolean).join(" ▸ ");
      lines.push(`- Kind: **${kindLabel(f.k)}**${locPath ? ` · ${locPath}` : ""} · ${f.in} inbound links`);
      if (f.hasCoords) lines.push(`- Coordinates: \`${f.lat.toFixed(4)}, ${f.lon.toFixed(4)}\``);
      if (f.yr) lines.push(`- Years mentioned: ${f.yr[0]}–${f.yr[1]}`);
      if (f.ex) lines.push(`\n> ${f.ex}`);
      const linkedEnts = (LOC_TO_ENTITIES[f.i] || []).slice(0, 20).map(ei => ENTITIES[ei]);
      if (linkedEnts.length) {
        lines.push("");
        lines.push("## Linked Vault Entities");
        for (const e of linkedEnts) lines.push(`- [[${e.n}]] (${e.plotted} plotted · ${e.in} links)`);
      }
      return lines.join("\n").trim() + "\n";
    }

    if ((state.level === "region" || state.level === "country") && state.curKey) {
      const w = WORLD_BY_PRIMARY.get(state.curKey);
      const scopeName = state.level === "region"
        ? `${state.curRegion === "__none__" ? "No region" : state.curRegion}, ${w ? w.n : state.curKey}`
        : (w ? w.n : state.curKey);
      let notes = (BY_COUNTRY.get(state.curKey) || []).filter(f => filtered.set.has(f));
      if (state.level === "region") {
        notes = notes.filter(f => (f.region || "__none__") === state.curRegion);
      }
      notes.sort((a, b) => b.in - a.in);
      lines.push(`# Regional Atlas Summary: ${scopeName}`);
      lines.push("");
      lines.push(`> ${notes.length} matched notes (${stamp}${yrNote})`);
      lines.push("");
      for (const f of notes.slice(0, 50)) {
        const coords = f.hasCoords ? ` \`${f.lat.toFixed(4)}, ${f.lon.toFixed(4)}\`` : "";
        lines.push(`- [[${f.t}]]${coords} — ${kindLabel(f.k)} (${f.in} links)`);
      }
      return lines.join("\n").trim() + "\n";
    }

    lines.push(`# Location Atlas Summary`);
    lines.push("");
    lines.push(`> ${filtered.plotted.length} plotted / ${filtered.notes.length} matched notes across ${filtered.byCountry.size} countries (${stamp}${yrNote})`);
    return lines.join("\n").trim() + "\n";
  }

  // ---------- Export onto window.Atlas ----------
  Object.assign(Atlas, {
    viewport,
    globeRadius,
    projGlobe,
    unprojGlobe,
    projFlat,
    unprojFlat,
    projectLL,
    unproject,
    traceGlobeRing,
    traceAdmin1Poly,
    haversineKm,
    nearestNotes,
    computeEntityMST,
    getEntityMST,
    convexHull2D,
    drawRegionShape,
    drawAdmin1Highlight,
    geodesicCirclePoints,
    drawRadiusCircle,
    getRadiusSummary,
    invalidateRadiusCache,
    generateCaseMarkdown,
    pickCountry,
    findAdmin1Polygons,
    admin1Bbox,
    pickAdmin1,
    matchAdmin1ToVaultRegion,
    computeScaleBar,
  });
})(typeof window !== "undefined" ? window : globalThis);
