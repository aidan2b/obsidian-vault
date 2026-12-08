/* 01-data.js — Data normalization, geographic/entity indexing, reactive state,
 * fast filter recomputation, co-occurrence specificity, and localStorage views.
 * 100% offline, zero network calls. Exposes window.Atlas namespace.
 */
(function (root) {
  "use strict";

  const RAD = Math.PI / 180;
  const DEG = 180 / Math.PI;

  // ---------- Raw Payload Resolution ----------
  // Reads window.__ATLAS_DATA__ (set in template.html) cleanly with zero eval
  const raw = (root && root.__ATLAS_DATA__) || {};
  const _worldData = raw.WORLD || raw.world || (typeof WORLD !== "undefined" ? WORLD : []);
  const _admin1Data = raw.ADMIN1 || raw.admin1 || (typeof ADMIN1 !== "undefined" ? ADMIN1 : []);
  const _notesData = raw.NOTES || raw.notes || (typeof NOTES !== "undefined" ? NOTES : []);
  const _entRaw = raw.ENT_RAW || raw.entities || (typeof ENT_RAW !== "undefined" ? ENT_RAW : { tv: [], e: [] });
  const _generated = raw.GENERATED || raw.generated || (typeof GENERATED !== "undefined" ? GENERATED : "");
  const _vaultName = raw.VAULT_NAME || raw.vault || (typeof VAULT_NAME !== "undefined" ? VAULT_NAME : "vault");

  // ---------- Kind Visual Palette (Dual Theme) ----------
  const KIND_META = {
    city:                { label: "City",           color: "#38bdf8", lightColor: "#0284c7" },
    building:            { label: "Building",       color: "#fb7185", lightColor: "#be123c" },
    landmark:            { label: "Landmark",       color: "#fbbf24", lightColor: "#b45309" },
    infrastructure:      { label: "Infrastructure", color: "#a78bfa", lightColor: "#6d28d9" },
    region:              { label: "Region",         color: "#34d399", lightColor: "#047857" },
    country:             { label: "Country",        color: "#f59e0b", lightColor: "#c2410c" },
    admin1:              { label: "State / Admin1", color: "#fb923c", lightColor: "#ea580c" },
    landform:            { label: "Landform",       color: "#2dd4bf", lightColor: "#0f766e" },
    waterbody:           { label: "Waterbody",      color: "#22d3ee", lightColor: "#0369a1" },
    "historical-polity": { label: "Historical",     color: "#c084fc", lightColor: "#7e22ce" },
    unclassified:        { label: "Unclassified",   color: "#94a3b8", lightColor: "#475569" },
  };

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"]/g, c => (
      { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]
    ));
  }

  // ---------- Normalization & Aliases ----------
  function norm(name) {
    if (!name) return "";
    return String(name)
      .normalize("NFKD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLowerCase()
      .replace(/[^a-z0-9]/g, "");
  }

  const ALIAS = {
    russia: "russia", russianfederation: "russia",
    chechnya: "russia", dagestan: "russia",
    southkorea: "southkorea", korea: "southkorea", republicofkorea: "southkorea",
    northkorea: "northkorea", demrepkorea: "northkorea",
    czechia: "czechia", czechrepublic: "czechia",
    vietnam: "vietnam", laos: "laos", laopeoplesdemocraticrepublic: "laos",
    venezuela: "venezuela", bolivarianrepublicofvenezuela: "venezuela",
    palestine: "palestine", westbankandgaza: "palestine", occupiedpalestinianterritory: "palestine",
    usa: "unitedstatesofamerica", unitedstates: "unitedstatesofamerica",
    unitedstatesofamerica: "unitedstatesofamerica", utahterritory: "unitedstatesofamerica",
    uk: "unitedkingdom", unitedkingdom: "unitedkingdom",
    unitedkingdomofgreatbritainandnorthernireland: "unitedkingdom",
    greatbritain: "unitedkingdom", england: "unitedkingdom",
    scotland: "unitedkingdom", wales: "unitedkingdom",
    germany: "germany", bavaria: "germany", westgermany: "germany",
    spain: "spain", catalonia: "spain",
    myanmar: "myanmar", burma: "myanmar",
    swaziland: "eswatini", eswatini: "eswatini",
    macedonia: "northmacedonia", northmacedonia: "northmacedonia",
    congo: "republicofthecongo", republicofthecongo: "republicofthecongo",
    congodemocraticrepublic: "democraticrepublicofthecongo",
    drcongo: "democraticrepublicofthecongo", demrepcongo: "democraticrepublicofthecongo",
    bahamas: "bahamas", thebahamas: "bahamas",
    serbia: "serbia", republicofserbia: "serbia",
    easttimor: "timorleste", timorleste: "timorleste",
  };

  // Sub-national country labels that should become admin1 when rolled into parent state
  const SUBNATIONAL_AS_REGION = new Set([
    "England", "Scotland", "Wales", "Bavaria", "Catalonia", "Chechnya", "Dagestan", "Utah Territory",
  ]);

  const REG_ALIAS = {
    catalonia: "cataluna", cataluna: "cataluna",
    sicily: "sicilia", sicilia: "sicilia",
    lombardy: "lombardia", lombardia: "lombardia",
    piedmont: "piemonte", piemonte: "piemonte",
    tuscany: "toscana", toscana: "toscana",
    sardinia: "sardegna", sardegna: "sardegna",
    corsica: "corse", corse: "corse",
    brittany: "bretagne", bretagne: "bretagne",
    flanders: "flemish", flemish: "flemish", flemishregion: "flemish",
    wallonia: "walloon", walloon: "walloon", walloonregion: "walloon",
    bavaria: "bavaria", bayern: "bavaria",
    hesse: "hesse", hessen: "hesse",
    saxony: "saxony", sachsen: "saxony",
    washingtondc: "districtofcolumbia", dc: "districtofcolumbia",
    brussels: "brusselscapital", brusselscapitalregion: "brusselscapital",
    rhone: "rhone", hautsdeseine: "hautsdeseine",
  };

  // Contested places: strictly preserve sovereignty neutrality (spatialWkey MUST remain null)
  const CONTESTED_NEUTRAL = new Set([
    "Jerusalem", "Hebron", "Golan Heights", "Holy Land",
    "Khan Younis", "Gaza City", "Beit El",
    "Egypt–Gaza border", "Egypt-Gaza border",
  ]);

  function matchKey(rawName) {
    if (!rawName) return null;
    const n = norm(rawName);
    return ALIAS[n] || n;
  }

  function normReg(rawName) {
    if (!rawName) return "";
    const s = norm(rawName);
    if (REG_ALIAS[s]) return REG_ALIAS[s];
    const stripped = s.replace(
      /(province|state|governorate|district|oblast|region|canton|county|department|municipality|prefecture|territory)$/,
      ""
    );
    if (stripped && REG_ALIAS[stripped]) return REG_ALIAS[stripped];
    return stripped || s;
  }

  // ---------- Lightweight Geometry Helpers (used during indexing & shared with 02-geo.js) ----------
  function eachRingGroups(g, fn) {
    if (!g) return;
    if (g.type === "Polygon") fn(g.coordinates);
    else if (g.type === "MultiPolygon") g.coordinates.forEach(fn);
  }

  function ringAreaApprox(ring) {
    let a = 0;
    for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
      a += (ring[j][0] + ring[i][0]) * (ring[j][1] - ring[i][1]);
    }
    return Math.abs(a) * 0.5;
  }

  function pip(lon, lat, rings) {
    let inside = false;
    for (const ring of rings) {
      let inRing = false;
      for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
        const xi = ring[i][0], yi = ring[i][1], xj = ring[j][0], yj = ring[j][1];
        if (((yi > lat) !== (yj > lat)) && (lon < ((xj - xi) * (lat - yi)) / (yj - yi) + xi)) {
          inRing = !inRing;
        }
      }
      if (inRing) inside = !inside;
    }
    return inside;
  }

  // ---------- Index WORLD (50m Countries) ----------
  const WORLD_BY_KEY = new Map();
  const WORLD_BY_PRIMARY = new Map();

  for (const w of _worldData) {
    const primary = matchKey(w.n);
    w.key = primary;
    for (const cand of (w.al || [w.n])) {
      const k = matchKey(cand);
      if (k && !WORLD_BY_KEY.has(k)) WORLD_BY_KEY.set(k, w);
    }
    if (primary && !WORLD_BY_KEY.has(primary)) WORLD_BY_KEY.set(primary, w);
    if (primary) WORLD_BY_PRIMARY.set(primary, w);

    let minX = 1e9, minY = 1e9, maxX = -1e9, maxY = -1e9;
    w.rings3d = []; // precomputed arrays of [lon, lat, cosLat, sinLat, lonRad]
    let bestPoly = null, bestScore = -1;

    eachRingGroups(w.g, poly => {
      const outer = poly[0];
      let pMinX = 1e9, pMinY = 1e9, pMaxX = -1e9, pMaxY = -1e9;
      for (const pt of outer) {
        if (pt[0] < pMinX) pMinX = pt[0];
        if (pt[0] > pMaxX) pMaxX = pt[0];
        if (pt[1] < pMinY) pMinY = pt[1];
        if (pt[1] > pMaxY) pMaxY = pt[1];
      }
      const containsLabel = pip(w.lx, w.ly, poly);
      const area = ringAreaApprox(outer);
      const score = (containsLabel ? 1e9 : 0) + area;
      if (score > bestScore) {
        bestScore = score;
        bestPoly = [pMinX, pMinY, pMaxX, pMaxY];
      }

      for (const ring of poly) {
        const r3 = new Array(ring.length);
        for (let i = 0; i < ring.length; i++) {
          const lon = ring[i][0], lat = ring[i][1];
          if (lon < minX) minX = lon;
          if (lon > maxX) maxX = lon;
          if (lat < minY) minY = lat;
          if (lat > maxY) maxY = lat;
          const lr = lon * RAD, pr = lat * RAD;
          r3[i] = [lon, lat, Math.cos(pr), Math.sin(pr), lr];
        }
        w.rings3d.push(r3);
      }
    });

    w.bbox0 = minX; w.bbox1 = minY; w.bbox2 = maxX; w.bbox3 = maxY;
    // Smart antimeridian-safe focus bboxes
    w.focusBbox = bestPoly || [minX, minY, maxX, maxY];
    if (w.key === "unitedstatesofamerica") w.focusBbox = [-126, 24, -66, 50];
    if (w.key === "russia") w.focusBbox = [27, 42, 165, 76];
    if (w.key === "france") w.focusBbox = [-5.5, 41.3, 9.8, 51.3];
  }

  function _pickCountryFast(lon, lat) {
    for (const w of _worldData) {
      if (lon < w.bbox0 || lon > w.bbox2 || lat < w.bbox1 || lat > w.bbox3) continue;
      let hit = false;
      eachRingGroups(w.g, poly => {
        if (!hit && pip(lon, lat, poly)) hit = true;
      });
      if (hit) return w;
    }
    return null;
  }

  // ---------- Index ADMIN1 (State / Province Polygons) ----------
  const ADMIN1_BY_COUNTRY = new Map();
  for (const a of _admin1Data) {
    const w = WORLD_BY_KEY.get(matchKey(a.c));
    if (!w) continue;
    a.wkey = w.key;
    a.rings3d = [];
    let minX = 1e9, minY = 1e9, maxX = -1e9, maxY = -1e9;
    let bestRingBox = null, bestRingArea = -1;

    eachRingGroups(a.g, poly => {
      const outer = poly[0];
      let pMinX = 1e9, pMinY = 1e9, pMaxX = -1e9, pMaxY = -1e9;
      for (const pt of outer) {
        if (pt[0] < pMinX) pMinX = pt[0];
        if (pt[0] > pMaxX) pMaxX = pt[0];
        if (pt[1] < pMinY) pMinY = pt[1];
        if (pt[1] > pMaxY) pMaxY = pt[1];
      }
      const area = ringAreaApprox(outer);
      if (area > bestRingArea) {
        bestRingArea = area;
        bestRingBox = [pMinX, pMinY, pMaxX, pMaxY];
      }

      for (const ring of poly) {
        const r3 = new Array(ring.length);
        for (let i = 0; i < ring.length; i++) {
          const lon = ring[i][0], lat = ring[i][1];
          if (lon < minX) minX = lon;
          if (lon > maxX) maxX = lon;
          if (lat < minY) minY = lat;
          if (lat > maxY) maxY = lat;
          const lr = lon * RAD, pr = lat * RAD;
          r3[i] = [lon, lat, Math.cos(pr), Math.sin(pr), lr];
        }
        a.rings3d.push(r3);
      }
    });

    a.bbox0 = minX; a.bbox1 = minY; a.bbox2 = maxX; a.bbox3 = maxY;
    if (maxX - minX > 180) {
      if (w.key === "unitedstatesofamerica" || norm(a.n) === "alaska") {
        a.focusBbox = [-168, 52, -130, 71];
      } else if (bestRingBox && (bestRingBox[2] - bestRingBox[0]) <= 180) {
        a.focusBbox = bestRingBox;
      } else {
        a.focusBbox = [-168, 52, -130, 71];
      }
    } else {
      a.focusBbox = [minX, minY, maxX, maxY];
    }

    a.nameKeys = new Set((a.al || [a.n]).map(normReg).filter(Boolean));
    a.rgKey = a.rg ? normReg(a.rg) : "";
    a.guKey = a.gu ? normReg(a.gu) : "";
    if (!ADMIN1_BY_COUNTRY.has(w.key)) ADMIN1_BY_COUNTRY.set(w.key, []);
    ADMIN1_BY_COUNTRY.get(w.key).push(a);
  }

  // ---------- Case Entity Palette (Up to 8 Pinned Investigation Entities) ----------
  const MAX_CASE_ENTITIES = 8;
  const CASE_COLORS = [
    "#fbbf24", "#f472b6", "#38bdf8", "#a78bfa",
    "#fb923c", "#2dd4bf", "#e879f9", "#facc15",
  ];
  const CASE_COLORS_LIGHT = [
    "#d97706", "#db2777", "#0284c7", "#7c3aed",
    "#ea580c", "#0d9488", "#c026d3", "#ca8a04",
  ];

  // ---------- Index NOTES ----------
  const BY_COUNTRY = new Map();
  const SPATIAL_BY_COUNTRY = new Map();
  const NO_COUNTRY = [];
  const HISTORICAL = [];
  const OTHER_GEO = [];
  const UNMATCHED_TERR = [];
  const TAG_COUNTS = new Map();
  const KIND_COUNTS = new Map();
  const NOTES_BY_TITLE = new Map();
  let _minYear = 9999, _maxYear = -9999, _datedNotes = 0, _datedEntities = 0;

  for (const f of _notesData) {
    f.hasCoords = (typeof f.lat === "number" && typeof f.lon === "number");
    if (f.hasCoords) {
      f.lr = f.lon * RAD;
      f.pr = f.lat * RAD;
      f.cp = Math.cos(f.pr);
      f.sp = Math.sin(f.pr);
      f.vx = f.cp * Math.cos(f.lr);
      f.vy = f.cp * Math.sin(f.lr);
      f.vz = f.sp;
    }
    if (Array.isArray(f.yr) && f.yr.length >= 2) {
      const y0 = Number(f.yr[0]), y1 = Number(f.yr[1]);
      if (isFinite(y0) && isFinite(y1)) {
        f.yr = [Math.min(y0, y1), Math.max(y0, y1)];
        if (f.yr[0] < _minYear) _minYear = f.yr[0];
        if (f.yr[1] > _maxYear) _maxYear = f.yr[1];
        _datedNotes++;
      } else {
        f.yr = null;
      }
    } else {
      f.yr = null;
    }
    f.region = f.a || (SUBNATIONAL_AS_REGION.has(f.c) ? f.c : "");
    const w = f.c ? WORLD_BY_KEY.get(matchKey(f.c)) : null;
    f.wkey = w ? w.key : null;
    f.wname = w ? w.n : (f.c || "");
    f.spatialWkey = null;

    f._q = (
      f.t + " " + f.region + " " + f.c + " " + f.wname + " " +
      (f.tg ? f.tg.map(x => "#" + x).join(" ") : "") + " " + (f.ex || "")
    ).toLowerCase();

    NOTES_BY_TITLE.set(f.t, f);
    KIND_COUNTS.set(f.k, (KIND_COUNTS.get(f.k) || 0) + 1);
    if (f.tg) {
      for (const t of f.tg) TAG_COUNTS.set(t, (TAG_COUNTS.get(t) || 0) + 1);
    }

    if (f.k === "historical-polity") {
      HISTORICAL.push(f);
      f.bucket = "hist";
    } else if (!f.c) {
      if (f.k === "landform" || f.k === "waterbody" || f.k === "admin1" || f.k === "region") {
        OTHER_GEO.push(f);
        f.bucket = "other";
      } else {
        NO_COUNTRY.push(f);
        f.bucket = "nocountry";
      }
      // Strictly preserve sovereignty neutrality for contested places
      if (f.hasCoords && !CONTESTED_NEUTRAL.has(f.t) && f.k !== "country") {
        const sw = _pickCountryFast(f.lon, f.lat);
        if (sw) {
          f.spatialWkey = sw.key;
          if (!SPATIAL_BY_COUNTRY.has(sw.key)) SPATIAL_BY_COUNTRY.set(sw.key, []);
          SPATIAL_BY_COUNTRY.get(sw.key).push(f);
        }
      }
    } else if (w) {
      if (!BY_COUNTRY.has(w.key)) BY_COUNTRY.set(w.key, []);
      BY_COUNTRY.get(w.key).push(f);
      f.bucket = "country";
    } else {
      UNMATCHED_TERR.push(f);
      f.bucket = "unmatched";
    }
  }

  const PLOTTED_NOTES = _notesData.filter(f => f.hasCoords);

  // ---------- Index ENTITIES & Reverse LOC_TO_ENTITIES ----------
  const ENT_TAG_VOCAB = (_entRaw && _entRaw.tv) || [];
  const LOC_TO_ENTITIES = Array.from({ length: _notesData.length }, () => []);
  const ENT_TAG_COUNTS = new Map();
  const ENTITIES_BY_NAME = new Map();

  const ENTITIES = ((_entRaw && _entRaw.e) || []).map((row, idx) => {
    const name = row[0], inb = row[1], locs = row[2], tids = row[3], rawYr = row[4];
    const tags = tids.map(ti => ENT_TAG_VOCAB[ti]);
    let plottedCnt = 0;
    for (const li of locs) {
      if (_notesData[li]) {
        LOC_TO_ENTITIES[li].push(idx);
        if (_notesData[li].hasCoords) plottedCnt++;
      }
    }
    for (const t of tags) ENT_TAG_COUNTS.set(t, (ENT_TAG_COUNTS.get(t) || 0) + 1);
    let yr = null;
    if (Array.isArray(rawYr) && rawYr.length >= 2) {
      const y0 = Number(rawYr[0]), y1 = Number(rawYr[1]);
      if (isFinite(y0) && isFinite(y1)) {
        yr = [Math.min(y0, y1), Math.max(y0, y1)];
        if (yr[0] < _minYear) _minYear = yr[0];
        if (yr[1] > _maxYear) _maxYear = yr[1];
        _datedEntities++;
      }
    }
    const ent = {
      id: idx,
      n: name,
      in: inb,
      locs,
      locSet: new Set(locs),
      plotted: plottedCnt,
      tg: tags,
      yr,
      _q: (name + " " + tags.map(t => "#" + t).join(" ")).toLowerCase(),
    };
    ENTITIES_BY_NAME.set(name, ent);
    return ent;
  });

  const YEAR_BOUNDS = {
    min: _minYear <= _maxYear ? _minYear : 1500,
    max: _minYear <= _maxYear ? _maxYear : 2026,
    datedNotes: _datedNotes,
    datedEntities: _datedEntities,
  };

  function getYearBounds() {
    return Object.assign({}, YEAR_BOUNDS);
  }

  function matchesYearRange(yr, range, includeUndated) {
    if (!range) return true;
    if (!yr) return !!includeUndated;
    return yr[1] >= range[0] && yr[0] <= range[1];
  }

  const _histCache = new Map();
  function getYearHistogram(bucketYears) {
    const step = Math.max(1, Math.round(bucketYears || 10));
    if (_histCache.has(step)) return _histCache.get(step);
    const minB = Math.floor(YEAR_BOUNDS.min / step) * step;
    const maxB = YEAR_BOUNDS.max;
    const buckets = [];
    for (let y = minB; y <= maxB; y += step) {
      buckets.push({
        start: y,
        end: Math.min(maxB, y + step - 1),
        notes: 0,
        entities: 0,
        count: 0,
      });
    }
    const nBuckets = buckets.length;
    if (nBuckets > 0) {
      for (const f of _notesData) {
        if (!f.yr) continue;
        const i0 = Math.max(0, Math.floor((f.yr[0] - minB) / step));
        const i1 = Math.min(nBuckets - 1, Math.floor((f.yr[1] - minB) / step));
        for (let i = i0; i <= i1; i++) buckets[i].notes++;
      }
      for (const e of ENTITIES) {
        if (!e.yr) continue;
        const i0 = Math.max(0, Math.floor((e.yr[0] - minB) / step));
        const i1 = Math.min(nBuckets - 1, Math.floor((e.yr[1] - minB) / step));
        for (let i = i0; i <= i1; i++) buckets[i].entities++;
      }
    }
    let maxNotes = 0, maxEntities = 0, maxCount = 0;
    for (const b of buckets) {
      b.count = b.notes + b.entities;
      if (b.notes > maxNotes) maxNotes = b.notes;
      if (b.entities > maxEntities) maxEntities = b.entities;
      if (b.count > maxCount) maxCount = b.count;
    }
    const res = {
      bucketYears: step,
      min: minB,
      max: maxB,
      maxNotes,
      maxEntities,
      maxCount,
      buckets,
    };
    _histCache.set(step, res);
    return res;
  }

  // Co-occurring entities weighted by inverse-log-frequency specificity: 1 / log(locFreq + 2)
  function coOccurringEntities(ent, limit) {
    if (!ent || !ent.locs) return [];
    const scores = new Map();
    const sharedCnt = new Map();
    for (const li of ent.locs) {
      const list = LOC_TO_ENTITIES[li];
      if (!list || list.length > 2500) continue; // skip ultra-generic hubs like bare US
      const w = 1 / Math.log(list.length + 2);
      for (const eidx of list) {
        if (eidx === ent.id) continue;
        scores.set(eidx, (scores.get(eidx) || 0) + w);
        sharedCnt.set(eidx, (sharedCnt.get(eidx) || 0) + 1);
      }
    }
    return [...scores.entries()]
      .sort((a, b) => (b[1] - a[1]) || (ENTITIES[b[0]].in - ENTITIES[a[0]].in))
      .slice(0, limit || 10)
      .map(([eidx, score]) => ({
        ent: ENTITIES[eidx],
        shared: sharedCnt.get(eidx) || 1,
        score,
      }));
  }

  // ---------- Safe Local-Only Storage (zero network) ----------
  const THEME_STORAGE_KEY = "mud_atlas_theme";
  const VIEWS_STORAGE_KEY = "mud_atlas_saved_views";
  const _memStorage = new Map();

  function _storageGet(key) {
    try {
      if (typeof root.localStorage !== "undefined" && root.localStorage) {
        const v = root.localStorage.getItem(key);
        if (v !== null) return v;
      }
    } catch (_) { /* ignore private mode / sandbox errors */ }
    return _memStorage.has(key) ? _memStorage.get(key) : null;
  }

  function _storageSet(key, val) {
    _memStorage.set(key, val);
    try {
      if (typeof root.localStorage !== "undefined" && root.localStorage) {
        root.localStorage.setItem(key, val);
      }
    } catch (_) { /* ignore quota / sandbox errors */ }
  }

  function _loadInitialTheme() {
    const saved = _storageGet(THEME_STORAGE_KEY);
    return (saved === "light" || saved === "dark") ? saved : "dark";
  }

  function _loadSavedViews() {
    const rawJson = _storageGet(VIEWS_STORAGE_KEY);
    if (!rawJson) return [];
    try {
      const parsed = JSON.parse(rawJson);
      return Array.isArray(parsed) ? parsed : [];
    } catch (_) {
      return [];
    }
  }

  function _persistSavedViews(views) {
    try {
      _storageSet(VIEWS_STORAGE_KEY, JSON.stringify(views));
    } catch (_) { /* ignore */ }
  }

  // ---------- Centralized Reactive Application State ----------
  const initialTheme = _loadInitialTheme();
  const state = {
    tab: "places",          // "places" | "entities" | "saved"
    mode: "globe",          // "globe" | "flat"
    theme: initialTheme,    // "dark" | "light"
    level: "globe",         // "globe" | "country" | "region" | "bucket"
    curKey: null,           // world primary key
    curRegion: null,        // admin1 string (or "__none__" for no-region)
    curBucket: null,        // "nocountry" | "hist" | "other" | "unmatched"
    selectedNote: null,     // note object in Inspector
    caseEntities: [],       // up to 8 pinned investigation entities
    entityA: null,          // synced alias for caseEntities[0] || null
    entityB: null,          // synced alias for caseEntities[1] || null
    pickingB: false,        // true when picking another entity to add/compare
    radiusMode: false,      // true when Spatial Radius placement tool is armed
    radiusQuery: null,      // { lat, lon, km } | null
    yearRange: null,        // [minY, maxY] | null
    includeUndated: true,   // include undated notes/entities when yearRange active
    timelineOpen: false,    // collapsible timeline bar visibility
    spiderfy: null,         // { anchorLat, anchorLon, notes: [...] } | null
    query: "",
    coordFilter: "all",     // "all" | "plotted" | "unplaced"
    kindFilter: "",         // "" or kind
    tagFilter: "",          // "" or research tag
    sortBy: "links",        // "links" | "count" | "alpha"
    entTagFilter: "",       // "" or entity tag
    entSortBy: "links",     // "links" | "locs" | "alpha"
    layers: {
      heat: false,
      labels: true,
      rings: true,
      grid: true,
      borders: true,
    },
  };

  function caseEntityColor(slotIdx, theme) {
    const th = theme || state.theme;
    const arr = th === "light" ? CASE_COLORS_LIGHT : CASE_COLORS;
    return arr[((slotIdx || 0) % arr.length + arr.length) % arr.length];
  }

  function syncLegacyEntities() {
    state.entityA = state.caseEntities[0] || null;
    state.entityB = state.caseEntities[1] || null;
  }

  function getCaseSummary() {
    const pinned = state.caseEntities;
    if (!pinned || !pinned.length) {
      return { entities: [], hotspots: [], perEntity: [], suggested: [] };
    }
    const entities = pinned.map((ent, idx) => ({
      ent,
      idx,
      color: caseEntityColor(idx),
    }));
    const pinnedIds = new Set(pinned.map(e => e.id));
    const locSlots = new Map(); // locIdx -> [slotIdx...]
    for (let slot = 0; slot < pinned.length; slot++) {
      for (const li of pinned[slot].locs) {
        if (!_notesData[li]) continue;
        let arr = locSlots.get(li);
        if (!arr) { arr = []; locSlots.set(li, arr); }
        arr.push(slot);
      }
    }

    const hotspots = [];
    for (const [li, slots] of locSlots.entries()) {
      if (slots.length < 2) continue;
      hotspots.push({
        note: _notesData[li],
        count: slots.length,
        slotIndices: slots.slice(),
        entities: slots.map(s => pinned[s]),
        colors: slots.map(s => caseEntityColor(s)),
      });
    }
    hotspots.sort((a, b) => (b.count - a.count) || (b.note.in - a.note.in) || a.note.t.localeCompare(b.note.t));

    const perEntity = pinned.map((ent, idx) => {
      const allNotes = ent.locs.map(i => _notesData[i]).filter(Boolean);
      const sharedNotes = [];
      const uniqueNotes = [];
      for (const f of allNotes) {
        const slots = locSlots.get(f.i);
        if (slots && slots.length >= 2) sharedNotes.push(f);
        else uniqueNotes.push(f);
      }
      return {
        ent,
        idx,
        color: caseEntityColor(idx),
        total: allNotes.length,
        plotted: ent.plotted,
        sharedCount: sharedNotes.length,
        sharedNotes,
        uniqueNotes,
        allNotes,
      };
    });

    // Suggested additions: inverse-log-frequency co-occurrence across the entire case
    const scores = new Map();
    const sharedLocCnt = new Map();
    const touchedCaseSlots = new Map();
    for (const [li, slots] of locSlots.entries()) {
      const list = LOC_TO_ENTITIES[li];
      if (!list || list.length > 2500) continue;
      // Locations already shared by multiple pinned entities carry extra investigative weight
      const baseW = (1 / Math.log(list.length + 2)) * (1 + (slots.length - 1) * 0.6);
      for (const eidx of list) {
        if (pinnedIds.has(eidx)) continue;
        scores.set(eidx, (scores.get(eidx) || 0) + baseW);
        sharedLocCnt.set(eidx, (sharedLocCnt.get(eidx) || 0) + 1);
        let tset = touchedCaseSlots.get(eidx);
        if (!tset) { tset = new Set(); touchedCaseSlots.set(eidx, tset); }
        for (const s of slots) tset.add(s);
      }
    }
    const suggested = [...scores.entries()]
      .map(([eidx, score]) => {
        const tset = touchedCaseSlots.get(eidx);
        const caseHit = tset ? tset.size : 1;
        return {
          ent: ENTITIES[eidx],
          shared: sharedLocCnt.get(eidx) || 1,
          caseEntitiesTouched: caseHit,
          score: score * (1 + (caseHit - 1) * 0.45),
        };
      })
      .sort((a, b) => (b.score - a.score) || (b.ent.in - a.ent.in))
      .slice(0, 12);

    return { entities, hotspots, perEntity, suggested };
  }

  // Apply initial theme attribute to <html> immediately
  if (typeof document !== "undefined" && document.documentElement) {
    document.documentElement.setAttribute("data-theme", state.theme);
  }

  // Camera state (shared between 02-geo.js and 03-renderer.js)
  const cam = {
    lon: -20, lat: 24, gZoom: 1.0,
    cx: 0, cy: 18, span: 340,
  };

  // Saved views cache
  let savedViews = _loadSavedViews();

  function kindColor(k, theme) {
    const meta = KIND_META[k] || KIND_META.unclassified;
    const th = theme || state.theme;
    return th === "light" ? meta.lightColor : meta.color;
  }

  function kindLabel(k) {
    return (KIND_META[k] || KIND_META.unclassified).label;
  }

  // ---------- Fast Filter Recomputation ----------
  const filtered = {
    notes: _notesData,
    set: new Set(_notesData),
    plotted: PLOTTED_NOTES,
    byCountry: new Map(),
    version: 0,
  };

  function recomputeFilters() {
    const q = state.query.toLowerCase();
    const cf = state.coordFilter;
    const kf = state.kindFilter;
    const tf = state.tagFilter;
    const yr = state.yearRange;
    const incU = state.includeUndated;
    const out = [];
    const fset = new Set();
    const fplot = [];
    const fbc = new Map();

    for (const f of _notesData) {
      if (cf === "plotted" && !f.hasCoords) continue;
      if (cf === "unplaced" && f.hasCoords) continue;
      if (kf && f.k !== kf) continue;
      if (tf && (!f.tg || !f.tg.includes(tf))) continue;
      if (yr && !matchesYearRange(f.yr, yr, incU)) continue;
      if (q && !f._q.includes(q)) continue;
      out.push(f);
      fset.add(f);
      if (f.hasCoords) fplot.push(f);
      if (f.wkey && f.bucket === "country") {
        let arr = fbc.get(f.wkey);
        if (!arr) { arr = []; fbc.set(f.wkey, arr); }
        arr.push(f);
      }
    }
    filtered.notes = out;
    filtered.set = fset;
    filtered.plotted = fplot;
    filtered.byCountry = fbc;
    filtered.version++;
    return filtered;
  }

  function getFilteredEntities() {
    const q = state.query.toLowerCase();
    const tf = state.entTagFilter;
    const yr = state.yearRange;
    const incU = state.includeUndated;
    let arr = ENTITIES;
    if (tf || q || yr) {
      arr = ENTITIES.filter(e => {
        if (tf && !e.tg.includes(tf)) return false;
        if (yr && !matchesYearRange(e.yr, yr, incU)) return false;
        if (q && !e._q.includes(q)) return false;
        return true;
      });
    } else {
      arr = ENTITIES.slice();
    }
    if (state.entSortBy === "alpha") {
      arr.sort((a, b) => a.n.localeCompare(b.n));
    } else if (state.entSortBy === "locs") {
      arr.sort((a, b) => (b.plotted - a.plotted) || (b.in - a.in));
    } else {
      arr.sort((a, b) => (b.in - a.in) || (b.plotted - a.plotted));
    }
    return arr;
  }

  function sortNoteList(arr) {
    const copy = arr.slice();
    if (state.sortBy === "alpha") copy.sort((a, b) => a.t.localeCompare(b.t));
    else copy.sort((a, b) => (b.in - a.in) || a.t.localeCompare(b.t));
    return copy;
  }

  // ---------- Reactive Change Subscriptions ----------
  const _listeners = new Set();
  const _hoverListeners = new Set();

  function onChange(fn) {
    if (typeof fn === "function") _listeners.add(fn);
    return () => _listeners.delete(fn);
  }

  function emitChange(reason) {
    for (const fn of _listeners) {
      try { fn(state, reason || "state"); } catch (err) {
        if (typeof console !== "undefined" && console.error) console.error("[Atlas.onChange]", err);
      }
    }
  }

  function onHover(fn) {
    if (typeof fn === "function") _hoverListeners.add(fn);
    return () => _hoverListeners.delete(fn);
  }

  function emitHover(info) {
    for (const fn of _hoverListeners) {
      try { fn(info); } catch (err) {
        if (typeof console !== "undefined" && console.error) console.error("[Atlas.onHover]", err);
      }
    }
  }

  // ---------- Saved Views CRUD ----------
  function defaultViewName() {
    const yrSuffix = state.yearRange ? ` (${state.yearRange[0]}–${state.yearRange[1]})` : "";
    if (state.caseEntities.length > 2) {
      return `${state.caseEntities[0].n} + ${state.caseEntities.length - 1} entities${yrSuffix}`;
    }
    if (state.entityA && state.entityB) return `${state.entityA.n} ∩ ${state.entityB.n}${yrSuffix}`;
    if (state.entityA) return `${state.entityA.n}${yrSuffix}`;
    if (state.radiusQuery) {
      const rq = state.radiusQuery;
      const kmLbl = rq.km >= 10 ? Math.round(rq.km) : rq.km.toFixed(1);
      return `Radius ${kmLbl} km (${rq.lat.toFixed(2)}°, ${rq.lon.toFixed(2)}°)${yrSuffix}`;
    }
    if (state.selectedNote) return `${state.selectedNote.t}${yrSuffix}`;
    if (state.level === "region" && state.curKey) {
      const w = WORLD_BY_PRIMARY.get(state.curKey);
      const reg = state.curRegion === "__none__" ? "No region" : state.curRegion;
      return `${reg}, ${w ? w.n : state.curKey}${yrSuffix}`;
    }
    if (state.level === "country" && state.curKey) {
      const w = WORLD_BY_PRIMARY.get(state.curKey);
      return `${w ? w.n : state.curKey}${yrSuffix}`;
    }
    if (state.query) return `Search: ${state.query}${yrSuffix}`;
    if (state.tagFilter) return `#${state.tagFilter}${yrSuffix}`;
    if (state.kindFilter) return `Kind: ${kindLabel(state.kindFilter)}${yrSuffix}`;
    return (state.mode === "flat" ? "2D Map View" : "3D Globe View") + yrSuffix;
  }

  function getSavedViews() {
    return savedViews.slice();
  }

  function reloadSavedViews() {
    savedViews = _loadSavedViews();
    return getSavedViews();
  }

  function saveView(name) {
    const cleanName = (name && String(name).trim()) || defaultViewName();
    const view = {
      id: "v_" + Date.now() + "_" + Math.random().toString(36).slice(2, 7),
      name: cleanName,
      createdAt: Date.now(),
      mode: state.mode,
      cam: {
        lon: cam.lon, lat: cam.lat, gZoom: cam.gZoom,
        cx: cam.cx, cy: cam.cy, span: cam.span,
      },
      level: state.level,
      curKey: state.curKey,
      curRegion: state.curRegion,
      curBucket: state.curBucket,
      selectedNoteIdx: state.selectedNote ? state.selectedNote.i : null,
      caseEntityIds: state.caseEntities.map(e => e.id),
      entityAId: state.entityA ? state.entityA.id : null,
      entityBId: state.entityB ? state.entityB.id : null,
      radiusQuery: state.radiusQuery
        ? { lat: state.radiusQuery.lat, lon: state.radiusQuery.lon, km: state.radiusQuery.km }
        : null,
      yearRange: state.yearRange ? [state.yearRange[0], state.yearRange[1]] : null,
      includeUndated: state.includeUndated,
      query: state.query,
      coordFilter: state.coordFilter,
      kindFilter: state.kindFilter,
      tagFilter: state.tagFilter,
      entTagFilter: state.entTagFilter,
      layers: Object.assign({}, state.layers),
    };
    savedViews = [view, ...savedViews];
    _persistSavedViews(savedViews);
    emitChange("savedViews");
    return view;
  }

  function renameView(id, newName) {
    const clean = String(newName || "").trim();
    if (!clean) return false;
    let changed = false;
    savedViews = savedViews.map(v => {
      if (v.id === id) {
        changed = true;
        return Object.assign({}, v, { name: clean });
      }
      return v;
    });
    if (changed) {
      _persistSavedViews(savedViews);
      emitChange("savedViews");
    }
    return changed;
  }

  function deleteView(id) {
    const before = savedViews.length;
    savedViews = savedViews.filter(v => v.id !== id);
    if (savedViews.length !== before) {
      _persistSavedViews(savedViews);
      emitChange("savedViews");
      return true;
    }
    return false;
  }

  function persistTheme(theme) {
    _storageSet(THEME_STORAGE_KEY, theme);
  }

  // Initial filter compute
  recomputeFilters();

  // ---------- Expose window.Atlas Namespace ----------
  const Atlas = root.Atlas || {};
  Object.assign(Atlas, {
    // Constants & metadata
    RAD,
    DEG,
    GENERATED: _generated,
    VAULT_NAME: _vaultName,
    KIND_META,
    MAX_CASE_ENTITIES,
    CASE_COLORS,
    CASE_COLORS_LIGHT,
    YEAR_BOUNDS,
    ALIAS,
    SUBNATIONAL_AS_REGION,
    REG_ALIAS,
    CONTESTED_NEUTRAL,

    // Indexed datasets
    WORLD: _worldData,
    ADMIN1: _admin1Data,
    NOTES: _notesData,
    PLOTTED_NOTES,
    ENTITIES,
    ENT_TAG_VOCAB,
    LOC_TO_ENTITIES,
    WORLD_BY_KEY,
    WORLD_BY_PRIMARY,
    ADMIN1_BY_COUNTRY,
    BY_COUNTRY,
    SPATIAL_BY_COUNTRY,
    NO_COUNTRY,
    HISTORICAL,
    OTHER_GEO,
    UNMATCHED_TERR,
    TAG_COUNTS,
    KIND_COUNTS,
    ENT_TAG_COUNTS,
    NOTES_BY_TITLE,
    ENTITIES_BY_NAME,

    // Reactive state & filtered view
    state,
    cam,
    filtered,

    // Pure helpers
    esc,
    norm,
    normReg,
    matchKey,
    kindColor,
    kindLabel,
    caseEntityColor,
    syncLegacyEntities,
    getCaseSummary,
    getYearBounds,
    getYearHistogram,
    matchesYearRange,
    eachRingGroups,
    ringAreaApprox,
    pip,
    coOccurringEntities,
    recomputeFilters,
    getFilteredEntities,
    sortNoteList,

    // Events
    onChange,
    emitChange,
    onHover,
    emitHover,

    // LocalStorage Saved Views & Theme persistence
    getSavedViews,
    reloadSavedViews,
    saveView,
    renameView,
    deleteView,
    defaultViewName,
    persistTheme,
  });

  root.Atlas = Atlas;
})(typeof window !== "undefined" ? window : globalThis);
