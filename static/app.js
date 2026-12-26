/* 照片地图 · Photo Atlas — front-end application */
(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);

  const sdk = { active: false, frame: null, ready: false, loaded: false, revision: 0,
    request: 0, center: null, locations: new Map(), groups: [] };

  const PIN_SVG = [
    '<svg viewBox="0 0 38 47" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">',
    '<path d="M19 1.6C10 1.6 2.7 8.6 2.7 17.6c0 5.3 2.5 10.6 6.3 15.6C13 38.8 19 45.2 19 45.2s6-6.4 10-12c3.8-5 6.3-10.3 6.3-15.6 0-9-7.3-16-16.3-16Z" fill="currentColor" stroke="#fff" stroke-width="2.4" stroke-linejoin="round"/>',
    '<g fill="none" stroke="#fff" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">',
    '<path d="M10.7 15.1h3.1l1.4-2.3h7.6l1.4 2.3h3.1c.8 0 1.4.6 1.4 1.4v9.7c0 .8-.6 1.4-1.4 1.4H10.7c-.8 0-1.4-.6-1.4-1.4v-9.7c0-.8.6-1.4 1.4-1.4Z"/>',
    '<circle cx="19" cy="20.9" r="3.5"/>',
    "</g></svg>",
  ].join("");

  const ICONS = {
    zoom: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 4H5.8C4.8 4 4 4.8 4 5.8V9M15 4h3.2c1 0 1.8.8 1.8 1.8V9M20 15v3.2c0 1-.8 1.8-1.8 1.8H15M9 20H5.8c-1 0-1.8-.8-1.8-1.8V15"/><path d="M9 9h6v6H9z"/></svg>',
    clock: '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 1.8"/></svg>',
    pin: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 21s7-6.1 7-11.5a7 7 0 1 0-14 0C5 14.9 12 21 12 21Z"/><circle cx="12" cy="9.5" r="2.4"/></svg>',
    mountain: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m3 19 6-10 4 6 3-4 5 8H3Z"/></svg>',
    camera: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 8.5c0-1 .8-1.8 1.8-1.8h2l1.4-1.8h5.6l1.4 1.8h2c1 0 1.8.8 1.8 1.8v8.2c0 1-.8 1.8-1.8 1.8H5.8c-1 0-1.8-.8-1.8-1.8V8.5Z"/><circle cx="12" cy="12.5" r="3.2"/></svg>',
    arrow: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 16 16 8M9 8h7v7"/></svg>',
    chevron: '<svg class="card-arrow" viewBox="0 0 24 24" aria-hidden="true"><path d="m9 6 6 6-6 6"/></svg>',
    calendar: '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="4" y="5.5" width="16" height="14.5" rx="2.5"/><path d="M4 10h16M8.5 3.5v4M15.5 3.5v4"/></svg>',
    globe: '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8.5"/><path d="M3.7 12h16.6M12 3.5c2.6 2.4 4 5.3 4 8.5s-1.4 6.1-4 8.5c-2.6-2.4-4-5.3-4-8.5s1.4-6.1 4-8.5Z"/></svg>',
    near: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m3.5 10.2 17.3-6.5-6.3 17.1-3.2-6.9-7.8-3.7Z"/></svg>',
    folder: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3.5 7.2c0-1 .8-1.8 1.8-1.8h4l2 2.2h7.4c1 0 1.8.8 1.8 1.8v8.4c0 1-.8 1.8-1.8 1.8H5.3c-1 0-1.8-.8-1.8-1.8V7.2Z"/><path d="M3.8 10.4h16.4"/></svg>',
  };

  const REASON_LABEL = { no_gps: "无 GPS", invalid_gps: "GPS 无效", error: "无法读取" };
  const REASON_ICON = {
    no_gps: '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3.5" y="5" width="17" height="14" rx="2.5"/><path d="m8 9.5 8 5M16 9.5l-8 5"/></svg>',
    invalid_gps: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 21s7-6.1 7-11.5a7 7 0 1 0-14 0C5 14.9 12 21 12 21Z"/><path d="M12 6.8v5.4M12 15.1h.01"/></svg>',
    error: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 3.5h7l5 5V20a1.5 1.5 0 0 1-1.5 1.5h-10A1.5 1.5 0 0 1 5 20V5A1.5 1.5 0 0 1 6.5 3.5Z"/><path d="M13 3.5v5h5M9.5 13l5 5M14.5 13l-5 5"/></svg>',
  };

  const state = {
    status: null,
    token: 0,
    root: null,
    loadedToken: null,
    items: [],
    mapItems: [],
    unlocated: [],
    filtered: [],
    markers: new Map(),
    cardById: new Map(),
    distances: new Map(),
    mapCenter: null,
    clusterFilter: null,
    locations: new Map(),
    locationObserver: null,
    distanceTimer: null,
    lastDistanceTick: 0,
    activeId: null,
    pollTimer: null,
    loadingResult: false,
    submitting: false,
    basemap: "streets",
    tileErrors: 0,
    displayedMode: "streets",
    failedBase: null,
    referenceError: false,
    sidebarCollapsed: false,
    reportFilter: "all",
    lbList: [],
    lbIndex: 0,
    lbSeq: 0,
    lbReturnFocus: null,
    reportReturnFocus: null,
    connErrorShown: false,
    scanStartedHere: false,
    pickingFolder: false,
    cancelling: false,
    basemapAttached: false,
    hasFittedResults: false,
    preserveNextView: false,
    prefetchMode: "idle",
    prefetchIdleTimer: null,
    prefetchHeartbeat: null,
    prefetchLastSent: 0,
    cachePollTimer: null,
    cacheLastTiles: null,
  };

  // =====================================================================
  // Map + layers
  // =====================================================================
  const map = L.map("map", {
    zoomControl: false,
    minZoom: 2,
    maxZoom: 19,
    worldCopyJump: false,
    attributionControl: true,
    fadeAnimation: true,
  });
  map.setView([26, 88], 3, { animate: false });

  const baseLayers = {
    streets: L.tileLayer("/tiles/streets/{z}/{x}/{y}", {
      minZoom: 2,
      maxZoom: 19,
      maxNativeZoom: 18,
      updateWhenIdle: true,
      updateWhenZooming: false,
      keepBuffer: 4,
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors',
    }),
    satellite: L.tileLayer("/tiles/satellite/{z}/{x}/{y}", {
      minZoom: 2,
      maxZoom: 19,
      updateWhenIdle: false,
      updateInterval: 160,
      updateWhenZooming: false,
      keepBuffer: 4,
      attribution: "Tiles &copy; Esri &mdash; Source: Esri, Maxar, Earthstar Geographics, and the GIS User Community",
    }),
  };
  const references = ["roads", "labels"].map((provider, i) =>
    L.tileLayer("/tiles/" + provider + "/{z}/{x}/{y}", {
      minZoom: 2, maxZoom: 19, maxNativeZoom: 17, zIndex: 3 + i, updateWhenIdle: true, updateWhenZooming: false, keepBuffer: 3,
      attribution: "Esri, HERE, Garmin, OpenStreetMap contributors",
    }));
  // Keep the last complete map under the incoming layer until its visible tiles settle.
  let currentBase = baseLayers.streets;
  let pendingBase = null;
  let retireTimer = 0;
  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

  function syncReferences() {
    state.displayedMode = state.basemap;
    const hybrid = state.basemap === "hybrid" && currentBase === baseLayers.satellite;
    for (const layer of references) {
      if (hybrid) layer.addTo(map);
      else layer.remove();
    }
  }

  references.forEach(layer => {
    layer.on("tileloadstart", ({tile}) => { tile.fetchPriority = "low"; });
    layer.on("tileerror", () => {
      if (state.basemap === "hybrid" && !state.referenceError) {
        state.referenceError = true;
        showToast("部分道路或地名未加载，可切换到标准地图查看", "error");
      }
    });
  });

  function attachBasemap() {
    if (state.basemapAttached) return;
    state.basemapAttached = true;
    currentBase = baseLayers[state.basemap === "streets" ? "streets" : "satellite"];
    currentBase.addTo(map);
    syncReferences();
  }

  function finishBaseSwitch(layer) {
    if (layer !== pendingBase) return;
    const old = currentBase;
    pendingBase = null;
    $("basemap-switch").removeAttribute("aria-busy");
    // A failed base must not leave a patchwork of streets and satellite imagery.
    if (state.tileErrors) {
      layer.remove();
      state.failedBase = state.basemap;
      state.basemap = state.displayedMode;
      syncReferences();
      if (!streetItem && !sdk.active) markBasemap(state.basemap);
      $("tile-warning").hidden = false;
      return;
    }
    currentBase = layer;
    layer.getContainer().classList.remove("map-incoming");
    syncReferences();
    retireTimer = window.setTimeout(() => {
      if (old !== currentBase && old !== pendingBase) old.remove();
    }, reduceMotion.matches ? 0 : 240);
  }

  Object.values(baseLayers).forEach(layer => {
    layer.on("loading", () => {
      if (layer !== (pendingBase || currentBase)) return;
      state.tileErrors = 0;
      state.failedBase = null;
      $("tile-warning").hidden = true;
    });
    layer.on("tileerror", () => {
      if (layer !== (pendingBase || currentBase)) return;
      state.tileErrors += 1;
      if (!pendingBase && state.tileErrors >= 3) $("tile-warning").hidden = false;
    });
    // Leaflet still reads layer._map after firing load. Roll back only after that call returns.
    layer.on("load", () => queueMicrotask(() => {
      if (!layer.isLoading()) finishBaseSwitch(layer);
    }));
  });

  L.control.zoom({ position: "bottomright" }).addTo(map);
  L.control.scale({ position: "bottomleft", imperial: false, maxWidth: 110 }).addTo(map);

  const cluster = L.markerClusterGroup({
    showCoverageOnHover: false,
    maxClusterRadius: 50,
    spiderfyOnMaxZoom: true,
    zoomToBoundsOnClick: true,
    animate: true,
    animateAddingMarkers: false,
    removeOutsideVisibleBounds: true,
    spiderfyDistanceMultiplier: 1.25,
    spiderLegPolylineOptions: { weight: 1.6, color: "#e2552b", opacity: 0.55 },
    iconCreateFunction: (group) => {
      const count = group.getChildCount();
      const size = count < 10 ? 44 : count < 100 ? 50 : count < 1000 ? 56 : 62;
      return L.divIcon({
        html: '<div class="cluster-bubble"><span>' + (count > 9999 ? "9999+" : count) + "</span></div>",
        className: "photo-cluster",
        iconSize: L.point(size, size),
      });
    },
  });
  map.addLayer(cluster);

  // Clicking a numbered cluster narrows the left-hand list to its photos.
  // The map itself keeps every marker and still performs its normal zoom/spiderfy.
  cluster.on("clusterclick", (event) => {
    const members = event.layer.getAllChildMarkers()
      .map((marker) => marker.options.photoId)
      .filter((id) => id !== undefined && id !== null);
    if (!members.length) return;
    state.clusterFilter = new Set(members);
    map.closePopup();
    applyFilter({ rebuildMap: false });
    scrollToResults();
  });

  map.on("move", scheduleDistanceUpdate);
  map.on("moveend", () => {
    if (state.distanceTimer) {
      window.clearTimeout(state.distanceTimer);
      state.distanceTimer = null;
    }
    state.lastDistanceTick = performance.now();
    updateDistancesAndSort();
  });

  // =====================================================================
  // Small helpers
  // =====================================================================
  function pad(n) {
    return String(n).padStart(2, "0");
  }

  function parseDateTime(value) {
    if (!value) return null;
    const m = /^(\d{4})[-:](\d{2})[-:](\d{2})[ T](\d{2}):(\d{2})/.exec(String(value));
    if (!m) return null;
    return { y: m[1], mo: m[2], d: m[3], h: m[4], mi: m[5] };
  }

  function formatDateTimeLong(value) {
    const p = parseDateTime(value);
    if (!p) return value || "未知";
    return p.y + "年" + Number(p.mo) + "月" + Number(p.d) + "日 " + p.h + ":" + p.mi;
  }

  function formatDateShort(value) {
    const p = parseDateTime(value);
    return p ? p.y + "-" + p.mo + "-" + p.d : "";
  }

  function formatDMS(value, isLat) {
    const abs = Math.abs(Number(value));
    let d = Math.floor(abs);
    let mFloat = (abs - d) * 60;
    let m = Math.floor(mFloat);
    let s = Math.round((mFloat - m) * 60 * 100) / 100;
    if (s >= 60) { s -= 60; m += 1; }
    if (m >= 60) { m -= 60; d += 1; }
    const dir = isLat ? (value >= 0 ? "N" : "S") : (value >= 0 ? "E" : "W");
    return d + "°" + pad(m) + "′" + s.toFixed(2).padStart(5, "0") + "″" + dir;
  }

  function photoTime(item) {
    return item.date_taken || item.file_modified || "";
  }

  function imageUrl(id, kind) {
    return "/api/image/" + encodeURIComponent(state.token) + "/" + encodeURIComponent(id) + "/" + kind;
  }

  function folderOf(rel) {
    const parts = String(rel || "").split("/");
    parts.pop();
    return parts.length ? parts.join(" / ") : "文件夹根目录";
  }

  function countReasons(list) {
    const counts = { no_gps: 0, invalid_gps: 0, error: 0 };
    list.forEach((r) => { if (counts[r.status] !== undefined) counts[r.status] += 1; });
    return counts;
  }

  function showToast(message, type, duration) {
    const el = document.createElement("div");
    el.className = "toast" + (type === "error" ? " error" : "");
    el.textContent = message;
    $("toast-region").appendChild(el);
    window.setTimeout(() => {
      el.style.opacity = "0";
      el.style.transition = "opacity .25s";
      window.setTimeout(() => el.remove(), 280);
    }, duration || 2800);
  }

  // =====================================================================
  // Distance from map centre (Haversine, kilometres)
  // =====================================================================
  const EARTH_RADIUS_KM = 6371.0088;

  function haversineKm(lat1, lon1, lat2, lon2) {
    const rad = Math.PI / 180;
    const dLat = (lat2 - lat1) * rad;
    const dLon = (lon2 - lon1) * rad;
    const a = Math.sin(dLat / 2) ** 2
      + Math.cos(lat1 * rad) * Math.cos(lat2 * rad) * Math.sin(dLon / 2) ** 2;
    return 2 * EARTH_RADIUS_KM * Math.asin(Math.min(1, Math.sqrt(a)));
  }

  function formatDistance(km) {
    if (!isFinite(km)) return "—";
    if (km < 1) return Math.round(km * 1000) + " m";
    if (km < 100) return km.toFixed(1) + " km";
    return Math.round(km).toLocaleString("zh-CN") + " km";
  }

  function formatCenter(lat, lng) {
    const ns = lat >= 0 ? "N" : "S";
    const ew = lng >= 0 ? "E" : "W";
    return Math.abs(lat).toFixed(4) + "°" + ns + ", " + Math.abs(lng).toFixed(4) + "°" + ew;
  }

  function refreshMapCenter() {
    const c = sdk.center || map.getCenter();
    const lng = ((c.lng + 180) % 360 + 360) % 360 - 180;
    state.mapCenter = { lat: c.lat, lng: lng };
    const label = $("sort-center-text");
    if (label) label.textContent = (sdk.center ? "高德中心 " : "中心 ") + formatCenter(c.lat, lng);
    return state.mapCenter;
  }

  function measureAndSort(items) {
    const center = refreshMapCenter();
    const distances = new Map();
    items.forEach((item) => {
      const xy = sdk.center ? sdk.locations.get(item.id) : [item.lon, item.lat];
      distances.set(item.id, xy ? haversineKm(center.lat, center.lng, xy[1], xy[0]) : Infinity);
    });
    state.distances = distances;
    return items.slice().sort((a, b) => distances.get(a.id) - distances.get(b.id) || a.id - b.id);
  }

  function updateDistanceLabels() {
    state.filtered.forEach((item) => {
      const card = state.cardById.get(item.id);
      if (!card) return;
      const label = card.querySelector(".distance-text");
      if (label) {
        const text = formatDistance(state.distances.get(item.id));
        if (label.textContent !== text) label.textContent = text;
      }
    });
  }

  function updateDistancesAndSort() {
    refreshMapCenter();
    if (!state.filtered.length) return;
    const oldOrder = state.filtered.map((item) => item.id).join(",");
    state.filtered = measureAndSort(state.filtered);
    updateDistanceLabels();
    const newOrder = state.filtered.map((item) => item.id).join(",");
    if (oldOrder !== newOrder) {
      const list = $("photo-list");
      let next = list.firstElementChild;
      for (const item of state.filtered) {
        const card = state.cardById.get(item.id);
        if (!card) continue;
        if (card === next) next = next.nextElementSibling;
        else list.insertBefore(card, next);
      }
    }
    const banner = $("sort-banner");
    banner.classList.add("is-live");
    window.clearTimeout(updateDistancesAndSort._pulse);
    updateDistancesAndSort._pulse = window.setTimeout(() => banner.classList.remove("is-live"), 450);
  }

  function scheduleDistanceUpdate() {
    // Do not detach and reinsert hundreds of cards during a drag. Sort on moveend.
    if (state.filtered.length > 120) return;
    const interval = 110;
    const elapsed = performance.now() - state.lastDistanceTick;
    if (elapsed >= interval) {
      state.lastDistanceTick = performance.now();
      updateDistancesAndSort();
      return;
    }
    if (!state.distanceTimer) {
      state.distanceTimer = window.setTimeout(() => {
        state.distanceTimer = null;
        state.lastDistanceTick = performance.now();
        updateDistancesAndSort();
      }, interval - elapsed);
    }
  }

  function scrollToResults() {
    const scroller = $("side-scroll");
    const results = $("results");
    if (!scroller || !results || results.hidden) return;
    const top = results.getBoundingClientRect().top - scroller.getBoundingClientRect().top + scroller.scrollTop - 8;
    scroller.scrollTo({ top: Math.max(0, top), behavior: "smooth" });
  }

  // =====================================================================
  // Place information is indexed locally. Only selected providers can receive coordinates.
  const services = { amap: false, bdc: false };
  const lookups = new Map();
  let detailItem = null;
  const pointKey = item => item.lat.toFixed(6) + "," + item.lon.toFixed(6);

  function directionLabel(item) {
    if (item.direction == null) return "";
    const ref = { T: "真北", M: "磁北", "?": "基准未知" }[item.direction_ref];
    const compass = ["北", "东北", "东", "东南", "南", "西南", "西", "西北"];
    return compass[Math.round(item.direction / 45) % 8] + " " + Number(item.direction.toFixed(1)) + "° (" + ref + ")";
  }

  function nearbyLabel(place) {
    return place.name + (place.distance_m == null ? "" : " 约 " + Math.round(place.distance_m) + " m");
  }

  function paintLocationNode(node, entry) {
    const item = state.items[Number(node.dataset.locationId)];
    if (!item) return;
    const data = entry?.data;
    const busy = entry?.status === "loading";
    const coordinates = item.lat.toFixed(6) + "°, " + item.lon.toFixed(6) + "°";
    if (node.classList.contains("card-location")) {
      node.classList.toggle("is-loading", busy);
      node.classList.toggle("is-error", !!entry?.error);
      const label = data?.display || (busy ? "正在查询地名…" : coordinates);
      const nearest = data?.pois?.[0];
      node.querySelector(".loc-text").textContent = item.gps_warning || label;
      const nearby = node.parentElement?.querySelector(".card-nearby");
      if (nearby) {
        nearby.hidden = !nearest;
        nearby.textContent = nearest ? "附近 · " + nearbyLabel(nearest) : "";
      }
      node.title = entry?.error || (data ? label + " · " + data.provider : "点开照片可查询街道和附近地标");
      return;
    }

    node.replaceChildren();
    const line = (className, text) => {
      const row = document.createElement("div");
      row.className = className;
      row.textContent = text;
      node.appendChild(row);
      return row;
    };
    const header = line("place-heading", "");
    const label = document.createElement("span");
    label.innerHTML = ICONS.pin;
    label.append("拍摄位置");
    header.appendChild(label);
    if (!item.gps_warning) {
      const source = entry?.failedSource || (services.amap ? "amap" : "photon");
      const provider = { amap: "高德", photon: "Photon", bdc: "BigDataCloud" }[source];
      const query = document.createElement("button");
      query.type = "button";
      query.className = "place-query";
      query.disabled = busy;
      query.textContent = busy ? "查询中…" : entry?.error ? "重试查询" : provider + " 查周边";
      query.title = "将此坐标发送给 " + provider + " 查询周边地点";
      query.onclick = event => {
        // Repainting the pending state replaces the button before Leaflet handles the click.
        event.stopPropagation();
        ensureLocation(item.id, source, true);
      };
      if (busy || entry?.error || data?.source !== source) header.appendChild(query);
      else header.append(data.provider);
    }
    line("place-address", data?.display || coordinates);
    if (data) {
      const address = [data.township, [data.street, data.house].filter(Boolean).join(""),
        data.neighborhood, data.building, data.business].filter(t => t && !data.display.includes(t));
      if (address.length) line("place-context", [...new Set(address)].join(" · "));
      const near = [...(data.pois || []), ...(data.areas || []), ...(data.roads || [])];
      const unique = near.filter((row, i) => near.findIndex(other => other.name === row.name) === i);
      if (unique.length) line("place-nearby", "附近 · " + unique.slice(0, 3).map(nearbyLabel).join("　"));
    } else if (!busy && !entry?.error && !item.gps_warning) {
      line("place-context", "查询周边时会发送此坐标");
    }
    const readings = [item.accuracy_m ? "水平误差约 " + item.accuracy_m + " m" : "",
      directionLabel(item), item.altitude == null ? "" : "海拔 " + item.altitude + " m"].filter(Boolean);
    if (readings.length) line("place-readings", readings.join("　"));
    if (item.gps_warning || entry?.error) line("place-error", item.gps_warning || entry.error);
  }

  function showLocation(node, item) {
    node.dataset.locationId = item.id;
    paintLocationNode(node, state.locations.get(item.id));
  }

  function updateLocationViews(id) {
    const entry = state.locations.get(id);
    const card = state.cardById.get(id);
    if (card) paintLocationNode(card.querySelector(".card-location"), entry);
    for (const node of [$("lb-place"), $("amap-place"), $("amap-photo").querySelector(".place-summary")]) {
      if (node?.dataset.locationId === String(id)) paintLocationNode(node, entry);
    }
    if (detailItem?.id === id && $("geo-dialog").open) renderDetail();
    const marker = state.markers.get(id);
    if (marker?.isPopupOpen()) {
      const node = marker.getPopup().getElement()?.querySelector(".place-summary");
      if (node) paintLocationNode(node, entry);
      requestAnimationFrame(() => ensurePopupInView(marker));
    }
  }

  async function geoRequest(action, payload, signal) {
    const response = await fetch("/api/geo/" + action, {
      signal, method: "POST", headers: { "Content-Type": "application/json", "X-Photo-Atlas": "1" },
      body: JSON.stringify(payload),
    });
    if (!response.ok) throw new Error((await response.json()).error || "地图查询失败");
    return action === "map" ? response.blob() : response.json();
  }

  function ensureLocation(id, source = $("geo-mode").value, manual = false) {
    const item = state.items[id];
    const token = state.token;
    const existing = state.locations.get(id);
    if (!item || item.gps_warning || source === "local" ||
        (!manual && existing?.data && (existing.data.source === source || source === "bdc"))) return;
    const key = token + ":" + source + ":" + pointKey(item);
    if (lookups.has(key)) return lookups.get(key);
    if (!manual && (existing?.manual || existing?.error && existing.failedSource === source)) return;
    const peers = state.byPoint.get(pointKey(item));
    const request = geoRequest("query", { token, id, source })
      .then(data => {
        if (token !== state.token) return;
        peers.forEach(peer => {
          if (state.locations.get(peer)?.pending !== key) return;
          state.locations.set(peer, { status: "ready", data, manual });
          updateLocationViews(peer);
        });
      })
      .catch(err => {
        if (token !== state.token) return;
        peers.forEach(peer => {
          const prev = state.locations.get(peer);
          if (prev?.pending !== key) return;
          state.locations.set(peer, { status: "error", data: prev.data, error: err.message, failedSource: source });
          updateLocationViews(peer);
        });
      })
      .finally(() => lookups.delete(key));
    lookups.set(key, request);
    peers.forEach(peer => {
      state.locations.set(peer, { status: "loading", pending: key, data: state.locations.get(peer)?.data });
      updateLocationViews(peer);
    });
    return request;
  }

  function section(parent, title, rows) {
    const visible = rows.filter(([, value]) => value != null && value !== "");
    if (!visible.length) return;
    const heading = document.createElement("h3");
    heading.textContent = title;
    const dl = document.createElement("dl");
    visible.forEach(([label, value]) => {
      const dt = document.createElement("dt");
      const dd = document.createElement("dd");
      dt.textContent = label;
      dd.textContent = value;
      dl.append(dt, dd);
    });
    parent.append(heading, dl);
  }

  function renderDetail() {
    const item = detailItem;
    const entry = state.locations.get(item.id);
    const data = entry?.data || {};
    const busy = entry?.status === "loading";
    $("geo-address").textContent = data.display || (busy ? "正在解析位置…" : "原始 GPS 坐标");
    $("geo-provider").textContent = data.provider ?
      data.provider + " · " + (data.fetched_at || "").slice(0, 10) :
      item.lat.toFixed(6) + "°, " + item.lon.toFixed(6) + "°";
    $("geo-amap").disabled = $("geo-photon").disabled = !!item.gps_warning || busy;
    $("geo-retry").hidden = !entry?.error;
    $("geo-amap").textContent = services.amap ? "高德查周边" : "配置高德";
    $("geo-map").disabled = !!item.gps_warning;
    $("geo-open").hidden = !!item.gps_warning;
    $("geo-open").href = "https://uri.amap.com/marker?coordinate=wgs84&callnative=0&name=" +
      encodeURIComponent("拍摄位置") + "&position=" + item.lon.toFixed(6) + "," + item.lat.toFixed(6);
    showGeoMessage(item.gps_warning || entry?.error || (busy ? "正在查询周边…" : ""));
    const local = $("geo-local");
    local.replaceChildren();
    section(local, "地址参考", [
      ["街道 / 乡镇", data.township], ["道路与门牌", [data.street, data.house].filter(Boolean).join(" ")],
      ["社区", data.neighborhood], ["建筑", data.building], ["商圈", data.business],
    ]);
    for (const [key, title] of [["areas", "周边区域"], ["pois", "附近地标"], ["roads", "附近道路"]]) {
      section(local, title, (data[key] || []).map(row => [
        row.name, [row.type, row.distance_m == null ? "距离未知" : "约 " + row.distance_m + " m"].filter(Boolean).join(" · "),
      ]));
    }
    const meta = $("geo-metadata");
    meta.replaceChildren();
    section(meta, "原始定位 · EXIF", [
      ["经纬度", item.lat.toFixed(8) + ", " + item.lon.toFixed(8)],
      ["坐标基准", item.datum || "未写入，按 WGS-84 显示"],
      ["水平误差", item.accuracy_m ? item.accuracy_m + " m" : "设备未记录"],
      ["海拔", item.altitude == null ? "" : item.altitude + " m"], ["拍摄朝向", directionLabel(item)],
      ["移动速度", item.speed_kmh == null ? "" : item.speed_kmh + " km/h"],
      ["GPS 时间", item.gps_utc], [item.time_source || "文件时间", photoTime(item)],
      ["日期提示", item.date_warning], ["设备", item.camera],
    ]);
  }

  function showGeoMessage(message) {
    $("geo-message").textContent = message;
    $("geo-message").hidden = !message;
  }

  // AMap supplies a single image per viewport. Keep the displayed and requested
  // centres separate so another drag can begin while the network is catching up.
  const streetCanvas = $("geo-canvas");
  const streetFrames = new Map();
  let streetItem = null;
  let streetView = null;
  let displayedView = null;
  let streetRequest = null;
  let streetTimer = 0;
  let drag = null;

  function cancelStreetRequest() {
    clearTimeout(streetTimer);
    streetRequest?.abort();
    streetRequest = null;
  }

  function clearStreetFrames() {
    for (const url of streetFrames.values()) URL.revokeObjectURL(url);
    streetFrames.clear();
  }

  function hideAmap() {
    cancelStreetRequest();
    streetItem = streetView = displayedView = drag = null;
    $("geo-map-box").hidden = true;
    delete $("amap-place").dataset.locationId;
    $("geo-map-box").classList.remove("has-frame");
    streetCanvas.querySelectorAll(".old-street-frame").forEach(node => node.remove());
    const img = $("geo-map-image");
    img.hidden = true;
    img.removeAttribute("src");
    img.style.transform = "";
    markBasemap(state.basemap);
    document.querySelector(".sort-title").textContent = "按距地图中心由近到远";
  }

  function streetControls() {
    $("geo-level").textContent = streetView.zoom + " 级";
    $("geo-in").disabled = streetView.zoom >= 17;
    $("geo-out").disabled = streetView.zoom <= 3;
  }

  function previewStreet(x = 0, y = 0, animate = false) {
    if (!displayedView || displayedView.id !== streetView.id) return;
    const img = $("geo-map-image");
    const scale = 2 ** (streetView.zoom - displayedView.zoom);
    const dx = (displayedView.dx * scale - streetView.dx) * displayedView.px + x;
    const dy = (displayedView.dy * scale - streetView.dy) * displayedView.py + y;
    img.style.transition = animate && !reduceMotion.matches ? "transform 150ms ease-out" : "none";
    img.style.transform = "translate3d(" + dx + "px," + dy + "px,0) scale(" + scale + ")";
  }

  async function loadStreetFrame(view, key) {
    const controller = new AbortController();
    streetRequest = controller;
    let url = streetFrames.get(key);
    const cached = !!url;
    try {
      if (!cached) {
        const blob = await geoRequest("map", view, controller.signal);
        if (controller.signal.aborted) return;
        url = URL.createObjectURL(blob);
      }
      const next = new Image();
      next.alt = "高德地图上的拍摄位置";
      next.draggable = false;
      next.src = url;
      await next.decode();
      if (controller.signal.aborted || view !== streetView) return;
      streetFrames.delete(key);
      streetFrames.set(key, url);
      if (streetFrames.size > 8) {
        const oldest = streetFrames.keys().next().value;
        URL.revokeObjectURL(streetFrames.get(oldest));
        streetFrames.delete(oldest);
      }
      next.id = "geo-map-image";
      const previous = $("geo-map-image");
      previous.replaceWith(next);
      if (!reduceMotion.matches && displayedView?.id === view.id && previous.src !== next.src) {
        previous.removeAttribute("id");
        previous.className = "old-street-frame";
        streetCanvas.insertBefore(previous, next);
        const blend = next.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 130 });
        blend.onfinish = blend.oncancel = () => previous.remove();
      }
      displayedView = { ...view, px: next.clientWidth / view.width, py: next.clientHeight / view.height };
      $("geo-map-box").classList.add("has-frame");
      $("geo-progress").hidden = true;
    } catch (err) {
      if (controller.signal.aborted || view !== streetView) return;
      if (displayedView?.id === view.id) {
        streetView = displayedView;
        previewStreet(0, 0, true);
        streetControls();
      } else {
        $("geo-map-box").classList.remove("has-frame");
        $("geo-map-image").hidden = true;
        displayedView = null;
      }
      $("geo-progress").textContent = err.message + " · 点击回到照片重试";
      $("geo-progress").hidden = false;
    } finally {
      if (url && !cached && streetFrames.get(key) !== url) URL.revokeObjectURL(url);
      if (streetRequest === controller) streetRequest = null;
    }
  }

  function viewAmap(item, zoom = 17, dx = 0, dy = 0, debounce = false) {
    if (!services.amap) return openSettings();
    if (!item) return showToast("请先选择一张含 GPS 的照片");
    if (item.gps_warning) return showToast(item.gps_warning, "error");
    cancelStreetRequest();
    drag = null;
    if (sdk.active) leaveInteractive();
    streetItem = item;
    $("geo-map-box").hidden = false;
    $("geo-map-image").classList.toggle("previous-photo", !!displayedView && displayedView.id !== item.id);
    markBasemap(null);
    document.querySelector(".sort-title").textContent = "按距全图中心由近到远";
    $("amap-detail").textContent = item.name + "　›";
    if ($("amap-place").dataset.locationId !== String(item.id)) {
      showLocation($("amap-place"), item);
      ensureLocation(item.id);
    }
    $("geo-level").textContent = zoom + " 级";
    const width = Math.min(1024, Math.max(128, streetCanvas.clientWidth));
    const height = Math.min(1024, Math.max(128, streetCanvas.clientHeight));
    const view = { token: state.token, id: item.id, zoom, dx: Math.round(dx), dy: Math.round(dy), width, height };
    const key = [view.token, pointKey(item), zoom, view.dx, view.dy, width, height].join("/");
    streetView = view;
    streetControls();
    previewStreet(0, 0, displayedView?.zoom !== zoom);
    $("geo-progress").textContent = displayedView?.id === item.id ? "正在更新街区图…" : "正在加载高德街区图…";
    $("geo-progress").hidden = streetFrames.has(key);
    if (debounce && !streetFrames.has(key)) {
      streetTimer = setTimeout(() => loadStreetFrame(view, key), 120);
    } else {
      loadStreetFrame(view, key);
    }
  }

  function zoomStreet(delta) {
    const { zoom, dx, dy } = streetView;
    const level = Math.max(3, Math.min(17, zoom + delta));
    if (level === zoom) return;
    const factor = 2 ** (level - zoom);
    viewAmap(streetItem, level, dx * factor, dy * factor, true);
  }

  streetCanvas.onpointerdown = e => {
    if (e.button !== 0 || !e.isPrimary || !displayedView || displayedView.id !== streetView.id) return;
    cancelStreetRequest();
    displayedView.px = $("geo-map-image").clientWidth / displayedView.width;
    displayedView.py = $("geo-map-image").clientHeight / displayedView.height;
    streetCanvas.setPointerCapture(e.pointerId);
    drag = { x: e.clientX, y: e.clientY, pointerId: e.pointerId };
  };
  streetCanvas.onpointermove = e => {
    if (drag?.pointerId === e.pointerId) previewStreet(e.clientX - drag.x, e.clientY - drag.y);
  };
  streetCanvas.onpointerup = e => {
    if (drag?.pointerId !== e.pointerId) return;
    const x = drag.x - e.clientX, y = drag.y - e.clientY;
    drag = null;
    if (!x && !y && streetView.zoom === displayedView.zoom &&
        streetView.dx === displayedView.dx && streetView.dy === displayedView.dy) return;
    const { zoom, dx, dy } = streetView;
    viewAmap(streetItem, zoom, dx + x / displayedView.px, dy + y / displayedView.py, true);
  };
  streetCanvas.onlostpointercapture = e => {
    if (drag?.pointerId !== e.pointerId) return;
    const { zoom, dx, dy } = streetView;
    viewAmap(streetItem, zoom, dx, dy, true);
  };

  function openDetail(item) {
    detailItem = item;
    $("geo-title").textContent = item.name;
    $("geo-thumb").src = imageUrl(item.id, "thumb");
    renderDetail();
    $("geo-dialog").showModal();
    $("geo-dialog").querySelector(".geo-scroll").scrollTop = 0;
  }

  $("geo-dialog").addEventListener("close", () => { detailItem = null; });
  $("geo-focus").onclick = () => {
    const id = detailItem.id;
    if (streetItem) hideAmap();
    $("geo-dialog").close();
    closeLightbox();
    focusPhoto(id);
  };
  $("lb-geo").onclick = () => openDetail(state.lbList[state.lbIndex]);
  $("geo-retry").onclick = () => ensureLocation(detailItem.id, state.locations.get(detailItem.id).failedSource, true);
  $("geo-photon").onclick = () => ensureLocation(detailItem.id, "photon", true);
  $("geo-amap").onclick = () => services.amap ? ensureLocation(detailItem.id, "amap", true) : openSettings();
  $("geo-map").onclick = () => {
    if (!services.amap) return openSettings();
    const item = detailItem;
    $("geo-dialog").close();
    closeLightbox();
    viewAmap(item);
  };
  $("geo-hide").onclick = hideAmap;
  $("geo-in").onclick = () => zoomStreet(1);
  $("geo-out").onclick = () => zoomStreet(-1);
  $("geo-center").onclick = () => viewAmap(streetItem);
  $("amap-detail").onclick = () => openDetail(streetItem);
  // Only numeric IDs and GPS point groups are sent to the separate SDK origin.
  function sdkSend(type, data = {}) {
    sdk.frame?.contentWindow.postMessage({ type, revision: sdk.revision, ...data }, sdk.origin);
  }

  function dismissPreview() {
    $("amap-preview").hidden = true;
    $("amap-photo").replaceChildren();
    if (sdk.active) sdkSend("deselect");
  }
  $("amap-dismiss").onclick = dismissPreview;

  function leaveInteractive(dispose = false) {
    if (!sdk.active && !sdk.frame) return;
    sdk.active = false;
    ++sdk.revision;
    clearTimeout(sdk.timer);
    sdkSend("pause");
    sdk.center = null;
    sdk.locations.clear();
    sdk.groups = [];
    $("amap-stage").classList.remove("visible");
    $("amap-stage").inert = true;
    $("amap-status").hidden = true;
    $("map").inert = false;
    dismissPreview();
    if (dispose || !sdk.loaded) {
      sdk.frame?.remove();
      sdk.frame = null;
      sdk.ready = sdk.loaded = false;
    }
    markBasemap(state.basemap);
    if (state.mapItems.length && sdk.refit) fitAll(state.mapItems, { animate: false });
    sdk.refit = false;
    updateFilterUI();
    updateDistancesAndSort();
    sendPrefetchActivity("idle");
  }

  function sdkFailed(message) {
    leaveInteractive(true);
    showToast(message || "高德地图未能加载，请检查网络、JS API 密钥及坐标转换额度", "error", 6000);
  }

  function sdkProgress(text) {
    $("amap-status").textContent = text;
    $("amap-status").hidden = false;
    clearTimeout(sdk.timer);
    sdk.timer = setTimeout(() => sdkFailed(), 18000);
  }

  function syncInteractive() {
    ++sdk.revision;
    dismissPreview();
    const groups = new Map();
    for (const item of state.mapItems) {
      if (item.gps_warning) continue;
      const key = pointKey(item);
      if (!groups.has(key)) groups.set(key, { key, lat: item.lat, lon: item.lon, ids: [] });
      groups.get(key).ids.push(item.id);
    }
    sdk.groups = [...groups.values()];
    sdk.pending = true;
    sdk.locations.clear();
    sdkProgress(sdk.ready ? "正在定位 " + groups.size + " 个拍摄地点…" : "正在连接高德地图…");
    if (sdk.ready) sdkSend("display", { groups: sdk.groups });
  }

  async function enterInteractive() {
    if (!services.amap_js) return openSettings();
    if (sdk.active) return;
    if (!state.mapItems.some(item => !item.gps_warning)) return showToast("当前没有可用于高德地图的 GPS 坐标");
    if (streetItem) hideAmap();
    map.closePopup();
    ++focusRevision;
    sdk.active = true;
    markBasemap("amap");
    sendPrefetchActivity("hidden");
    syncInteractive();
    if (sdk.frame) return;
    const request = ++sdk.request;
    try {
      const { url } = await geoRequest("interactive", {});
      if (!sdk.active || request !== sdk.request) return;
      sdk.origin = new URL(url).origin;
      const frame = document.createElement("iframe");
      frame.title = "高德交互地图";
      frame.sandbox = "allow-scripts allow-same-origin";
      frame.referrerPolicy = "no-referrer";
      frame.src = url + "#" + location.origin;
      sdk.frame = frame;
      $("amap-stage").append(frame);
    } catch (err) {
      if (sdk.active && request === sdk.request) sdkFailed(err.message);
    }
  }

  function sdkEscape() {
    if (!$("amap-preview").hidden) dismissPreview();
    else leaveInteractive();
  }

  function validPosition(p) {
    return Array.isArray(p) && p.length === 2 && p.every(Number.isFinite) &&
      Math.abs(p[0]) <= 180 && Math.abs(p[1]) <= 90;
  }

  window.addEventListener("message", event => {
    if (!sdk.active || !sdk.frame || event.source !== sdk.frame.contentWindow || event.origin !== sdk.origin) return;
    const msg = event.data;
    if (!msg) return;
    if (msg.type === "ready" && !sdk.ready) {
      sdk.ready = true;
      sdkSend("display", { groups: sdk.groups });
      return;
    }
    if (msg.type === "error" && (!sdk.ready || msg.revision === sdk.revision)) return sdkFailed();
    if (msg.type === "loaded") sdk.loaded = true;
    else if (msg.revision !== sdk.revision) return;
    if (msg.type === "progress") return sdkProgress("已转换 " + msg.done + " / " + msg.total + " 个地点");
    if (msg.type === "points") {
      if (!Array.isArray(msg.locations) || msg.locations.length !== sdk.groups.length ||
          !msg.locations.every(validPosition)) return sdkFailed();
      sdk.groups.forEach((group, i) => {
        for (const id of group.ids) sdk.locations.set(id, msg.locations[i]);
      });
      sdk.pending = false;
    }
    if (validPosition(msg.center)) sdk.center = { lng: msg.center[0], lat: msg.center[1] };
    if (sdk.pending || !sdk.loaded) return;
    switch (msg.type) {
      case "loaded":
      case "points":
        clearTimeout(sdk.timer);
        $("amap-status").hidden = true;
        $("amap-stage").inert = false;
        $("map").inert = true;
        $("amap-stage").classList.add("visible");
        updateFilterUI();
        if (state.mapItems.length > sdk.locations.size) {
          showToast((state.mapItems.length - sdk.locations.size) + " 张照片坐标基准不明，已跳过");
        }
        updateDistancesAndSort();
        break;
      case "center": updateDistancesAndSort(); break;
      case "close": dismissPreview(); break;
      case "escape": sdkEscape(); break;
      case "photo":
        if (!sdk.locations.has(msg.id)) return;
        if (state.clusterFilter && !state.clusterFilter.has(msg.id)) {
          state.clusterFilter = null;
          applyFilter({ rebuildMap: false });
        }
        focusPhoto(msg.id);
        break;
      case "cluster": {
        if (!Array.isArray(msg.ids)) return;
        const ids = msg.ids.filter(id => sdk.locations.has(id));
        if (!ids.length) return;
        dismissPreview();
        state.clusterFilter = new Set(ids);
        applyFilter({ rebuildMap: false });
        if (window.innerWidth <= 880) setSidebarCollapsed(false);
        scrollToResults();
        break;
      }
    }
  });
  $("amap-view").onclick = enterInteractive;

  async function configureInteractive(key, code) {
    $("js-form").reset();
    try {
      Object.assign(services, await geoRequest("js-config", { key, code }));
      leaveInteractive(true);
      openSettings();
      $("js-message").textContent = services.amap_js ? "已设置，打开地图时验证密钥。" : "已停用高德交互地图。";
    } catch (err) {
      $("js-message").textContent = err.message;
    }
  }
  $("js-form").onsubmit = event => {
    event.preventDefault();
    configureInteractive($("js-key").value.trim(), $("js-code").value.trim());
  };
  $("js-clear").onclick = () => configureInteractive("", "");

  function openSettings() {
    $("js-state").textContent = services.amap_js ? "已配置交互地图" : "未配置 · 需要单独的 JS API 密钥";
    $("js-clear").hidden = !services.amap_js;
    $("js-message").textContent = "";
    $("service-state").textContent = services.amap ? "已配置 Key，可在照片详情中查周边和查看街区图。" : "未配置 Web 服务 Key。";
    $("amap-clear").hidden = !services.amap;
    $("service-message").textContent = "";
    for (const option of $("geo-mode").options) {
      option.disabled = option.value !== "local" && !services[option.value];
    }
    if (!$("service-dialog").open) $("service-dialog").showModal();
  }

  async function configureAmap(key) {
    $("amap-key").value = "";
    try {
      Object.assign(services, await geoRequest("config", { key }));
      if (streetItem) hideAmap();
      clearStreetFrames();
      if (!services.amap && $("geo-mode").value === "amap") $("geo-mode").value = "local";
      openSettings();
      if (detailItem) renderDetail();
      document.querySelectorAll(".place-summary[data-location-id]").forEach(node => {
        paintLocationNode(node, state.locations.get(Number(node.dataset.locationId)));
      });
      $("service-message").textContent = services.amap ? "已设置，首次查询时验证 Key。" : "本次运行已停用高德 Web 服务。";
    } catch (err) {
      $("service-message").textContent = err.message;
    }
  }
  $("amap-form").onsubmit = event => { event.preventDefault(); configureAmap($("amap-key").value.trim()); };
  $("amap-clear").onclick = () => configureAmap("");
  $("geo-settings").onclick = $("geo-config").onclick = openSettings;
  $("service-dialog").onclose = () => { $("js-form").reset(); $("amap-key").value = ""; };
  document.querySelectorAll("[data-close]").forEach(button => {
    button.onclick = () => button.closest("dialog").close();
  });
  $("geo-mode").onchange = () => {
    state.locations.forEach(entry => { entry.manual = false; });
    if (state.activeId != null) ensureLocation(state.activeId);
    if (state.locationObserver) {
      state.locationObserver.disconnect();
      state.cardById.forEach(card => state.locationObserver.observe(card));
    }
    if (detailItem) ensureLocation(detailItem.id);
  };

  function initLocationObserver() {
    if (!("IntersectionObserver" in window)) return;
    state.locationObserver = new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        if (!entry.isIntersecting || !entry.target.isConnected) return;
        const id = Number(entry.target.dataset.id);
        ensureLocation(id);
      });
    }, { root: $("side-scroll"), rootMargin: "180px 0px", threshold: 0.01 });
  }

  // =====================================================================
  // Reveal the original photo in Windows File Explorer
  // =====================================================================
  async function revealPhoto(id, button) {
    if (button) {
      if (button.disabled) return;
      button.disabled = true;
    }
    try {
      const res = await fetch("/api/reveal", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token: state.token, id: id }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || "HTTP " + res.status);
    } catch (err) {
      showToast("无法打开文件资源管理器：" + err.message, "error", 4200);
    } finally {
      if (button) button.disabled = false;
    }
  }

  // =====================================================================
  // Sidebar show/hide
  // =====================================================================
  function setSidebarCollapsed(collapsed) {
    state.sidebarCollapsed = collapsed;
    $("app").classList.toggle("sidebar-collapsed", collapsed);
    $("reopen-btn").hidden = !collapsed;
    window.setTimeout(() => map.invalidateSize({ pan: false }), 330);
  }

  $("collapse-btn").addEventListener("click", () => setSidebarCollapsed(true));
  $("reopen-btn").addEventListener("click", () => setSidebarCollapsed(false));

  // =====================================================================
  // Markers, popups, list
  // =====================================================================
  const gpsOverlay = L.layerGroup().addTo(map);

  function drawGPS(item) {
    gpsOverlay.clearLayers();
    const point = [item.lat, item.lon];
    if (item.accuracy_m && !item.gps_warning) {
      L.circle(point, { radius: item.accuracy_m, color: "#087db7", weight: 1.7,
        fillOpacity: 0.15, interactive: false, className: "gps-accuracy" }).addTo(gpsOverlay);
    }
    if (item.direction != null && item.direction_ref === "T" && !item.gps_warning) {
      const icon = L.divIcon({ className: "gps-bearing", iconSize: [132, 132],
        html: '<div style="transform:rotate(' + Number(item.direction) + 'deg)"></div>' });
      L.marker(point, { icon, pane: "overlayPane", interactive: false, keyboard: false }).addTo(gpsOverlay);
    }
  }

  function makeMarker(item) {
    const icon = L.divIcon({
      className: "photo-pin-icon",
      html: PIN_SVG,
      iconSize: [38, 47],
      iconAnchor: [19, 45],
      popupAnchor: [0, -39],
      tooltipAnchor: [0, -39],
    });
    const marker = L.marker([item.lat, item.lon], {
      icon: icon,
      title: item.name,
      riseOnHover: true,
      keyboard: true,
      photoId: item.id,
    });
    marker.bindTooltip(item.name, {
      direction: "top",
      offset: [0, -38],
      opacity: 1,
      className: "photo-tip",
    });
    marker.bindPopup(() => buildPopup(item), {
      maxWidth: 332,
      minWidth: 280,
      className: "photo-popup-shell",
      autoPanPadding: [36, 36],
      closeButton: true,
    });
    marker.on("popupopen", () => {
      setActive(item.id, true);
      drawGPS(item);
      if (map.getZoom() < 18) {
        window.requestAnimationFrame(() => {
          if (marker.isPopupOpen() && map.getZoom() < 18) focusPhoto(item.id);
        });
      }
      // MarkerCluster may open the popup while a zoom animation is still settling,
      // which can skip Leaflet's automatic pan. Re-check once layout/animation ends.
      window.setTimeout(() => ensurePopupInView(marker), 80);
      window.setTimeout(() => ensurePopupInView(marker), 380);
    });
    marker.on("popupclose", () => {
      if (state.activeId === item.id) { setActive(null, false); gpsOverlay.clearLayers(); }
    });
    return marker;
  }

  function ensurePopupInView(marker) {
    const popup = marker.getPopup && marker.getPopup();
    if (!popup || !marker.isPopupOpen()) return;
    const el = popup.getElement();
    if (!el) return;
    const box = map.getContainer().getBoundingClientRect();
    const rect = el.getBoundingClientRect();
    const margin = 14;
    const topClearance = 62; // keep the popup below the floating status pill
    const visible = rect.top >= box.top + topClearance && rect.bottom <= box.bottom - margin
      && rect.left >= box.left + margin && rect.right <= box.right - margin;
    if (visible) return;
    const markerPoint = map.latLngToContainerPoint(marker.getLatLng());
    const gap = Math.max(10, markerPoint.y - (rect.bottom - box.top));
    let padTop = Math.ceil(rect.height + gap + topClearance);
    const padSide = Math.ceil(rect.width / 2 + margin);
    const maxPadTop = Math.max(24, box.height - margin * 2);
    if (padTop > maxPadTop) padTop = maxPadTop;
    map.panInside(marker.getLatLng(), {
      paddingTopLeft: L.point(padSide, padTop),
      paddingBottomRight: L.point(padSide, margin),
      animate: true,
      duration: 0.28,
    });
  }

  function buildPopup(item) {
    const root = document.createElement("article");
    root.className = "photo-popup";

    const media = document.createElement("div");
    media.className = "popup-media";
    const img = document.createElement("img");
    img.alt = item.name;
    img.decoding = "async";
    img.draggable = false;
    img.src = imageUrl(item.id, "thumb");
    img.addEventListener("error", () => { img.style.opacity = "0"; });
    media.appendChild(img);
    const zoomBtn = document.createElement("button");
    zoomBtn.type = "button";
    zoomBtn.className = "popup-zoom";
    zoomBtn.innerHTML = ICONS.zoom + "<span>查看大图</span>";
    zoomBtn.addEventListener("click", (event) => {
      event.stopPropagation();
      openLightbox(item.id);
    });
    media.appendChild(zoomBtn);
    root.appendChild(media);

    const body = document.createElement("div");
    body.className = "popup-body";
    const name = document.createElement("h3");
    name.className = "popup-name";
    name.textContent = item.name;
    name.title = item.name;
    const rel = document.createElement("p");
    rel.className = "popup-rel";
    rel.textContent = item.rel;
    rel.title = item.rel;
    body.append(name, rel);

    const place = document.createElement("section");
    place.className = "place-summary";
    showLocation(place, item);
    body.prepend(place);

    const time = document.createElement("div");
    time.className = "popup-time";
    time.textContent = (item.time_source || "文件时间") + " · " + formatDateTimeLong(photoTime(item));
    body.appendChild(time);
    const coords = document.createElement("div");
    coords.className = "popup-coordinates";
    coords.textContent = formatDMS(item.lat, true) + "  " + formatDMS(item.lon, false);
    coords.title = item.lat.toFixed(8) + ", " + item.lon.toFixed(8);
    body.appendChild(coords);

    const foot = document.createElement("div");
    foot.className = "popup-foot";
    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = "popup-detail";
    chip.textContent = "更多信息 ›";
    chip.onclick = () => openDetail(item);
    const actions = document.createElement("div");
    actions.className = "popup-actions";
    const folderButton = document.createElement("button");
    folderButton.type = "button";
    folderButton.className = "popup-link folder-link";
    folderButton.title = "在文件资源管理器中打开所在文件夹，并选中这张原图";
    folderButton.innerHTML = ICONS.folder + "<span>打开文件夹</span>";
    folderButton.addEventListener("click", (event) => {
      event.stopPropagation();
      revealPhoto(item.id, folderButton);
    });
    const link = document.createElement("a");
    link.className = "popup-link";
    link.href = imageUrl(item.id, "original");
    link.target = "_blank";
    link.rel = "noopener";
    link.innerHTML = "<span>打开原图</span>" + ICONS.arrow;
    actions.append(folderButton, link);
    foot.append(chip, actions);
    body.appendChild(foot);
    root.appendChild(body);
    ensureLocation(item.id);
    return root;
  }

  function setActive(id, scrollCard) {
    if (state.activeId !== null) {
      const oldCard = document.querySelector('.photo-card[data-id="' + state.activeId + '"]');
      if (oldCard) oldCard.classList.remove("is-active");
      const oldMarker = state.markers.get(state.activeId);
      if (oldMarker && oldMarker.getElement()) oldMarker.getElement().classList.remove("is-active");
    }
    state.activeId = id;
    if (id === null || id === undefined) return;
    const card = document.querySelector('.photo-card[data-id="' + id + '"]');
    if (card) {
      card.classList.add("is-active");
      if (scrollCard && !state.sidebarCollapsed) {
        card.scrollIntoView({ block: "nearest", behavior: "smooth" });
      }
    }
    const marker = state.markers.get(id);
    if (marker && marker.getElement()) marker.getElement().classList.add("is-active");
  }

  function renderPhotoList(items) {
    const list = $("photo-list");
    const frag = document.createDocumentFragment();
    state.cardById = new Map();
    items.forEach((item) => {
      const card = document.createElement("button");
      card.type = "button";
      card.className = "photo-card" + (item.id === state.activeId ? " is-active" : "");
      card.dataset.id = String(item.id);
      card.title = "在地图上查看：" + item.name;
      card.setAttribute("aria-label", "在地图上查看 " + item.name);

      const thumb = document.createElement("div");
      thumb.className = "card-thumb";
      const img = document.createElement("img");
      img.loading = "lazy";
      img.decoding = "async";
      img.alt = "";
      img.draggable = false;
      img.src = imageUrl(item.id, "thumb");
      img.addEventListener("error", () => {
        img.remove();
        thumb.classList.add("noimg");
      });
      thumb.appendChild(img);

      const body = document.createElement("div");
      body.className = "card-body";
      const nm = document.createElement("span");
      nm.className = "card-name";
      nm.textContent = item.name;
      const rel = document.createElement("span");
      rel.className = "card-rel";
      rel.textContent = folderOf(item.rel);

      const location = document.createElement("span");
      location.className = "card-location";
      location.dataset.locationId = String(item.id);
      location.innerHTML = ICONS.globe + '<span class="loc-text"></span>';

      const meta = document.createElement("div");
      meta.className = "card-meta";
      const date = document.createElement("span");
      date.className = "card-date";
      date.innerHTML = ICONS.calendar;
      const dateText = document.createElement("span");
      dateText.textContent = formatDateShort(photoTime(item)) || "日期未知";
      date.appendChild(dateText);
      const distance = document.createElement("span");
      distance.className = "card-distance";
      distance.title = "这张照片到当前地图中心的直线距离（大圆距离）";
      distance.innerHTML = ICONS.near + '<span class="distance-text"></span>';
      distance.querySelector(".distance-text").textContent = formatDistance(state.distances.get(item.id));
      meta.append(date, distance);
      const nearby = document.createElement("span");
      nearby.className = "card-nearby";
      body.append(nm, rel, location, nearby, meta);
      showLocation(location, item);

      const arrow = document.createElement("span");
      arrow.innerHTML = ICONS.chevron;
      card.append(thumb, body, arrow.firstChild);
      card.addEventListener("click", () => focusPhoto(item.id));
      state.cardById.set(item.id, card);
      frag.appendChild(card);
    });
    list.replaceChildren(frag);
    if (state.locationObserver) {
      state.locationObserver.disconnect();
      state.cardById.forEach((card) => state.locationObserver.observe(card));
    }
  }

  function rebuildMarkers(items) {
    cluster.clearLayers();
    state.markers.clear();
    state.activeId = null;
    const markers = items.map((item) => {
      const marker = makeMarker(item);
      state.markers.set(item.id, marker);
      return marker;
    });
    if (markers.length) cluster.addLayers(markers);
  }

  let focusRevision = 0;
  function focusPhoto(id) {
    const marker = state.markers.get(id);
    if (!marker) return;
    if (sdk.active && !sdk.locations.has(id)) {
      return showToast(state.items[id].gps_warning || "请等待高德坐标转换完成");
    }
    if (window.innerWidth <= 880) setSidebarCollapsed(true);
    map.closePopup();
    setActive(id, true);
    const item = state.items[id];
    if (sdk.active) {
      sdkSend("focus", { id });
      $("amap-photo").replaceChildren(buildPopup(item));
      $("amap-preview").hidden = false;
      ensureLocation(id);
      return;
    }
    if (streetItem) {
      if (item.gps_warning) hideAmap();
      else return viewAmap(item);
    }
    map.setView([item.lat, item.lon], Math.max(18, map.getZoom()), { animate: false });
    const revision = ++focusRevision;
    cluster.zoomToShowLayer(marker, () => {
      if (revision === focusRevision && state.markers.get(id) === marker) marker.openPopup();
    });
  }

  function fitAll(items, options) {
    if (sdk.active) {
      dismissPreview();
      sdkSend("fit");
      return;
    }
    const list = items || state.mapItems;
    const animate = !(options && options.animate === false);
    if (!list.length) return;
    if (list.length === 1) {
      map.setView([list[0].lat, list[0].lon], 18, { animate: animate });
      return;
    }
    const bounds = L.latLngBounds(list.map((p) => [p.lat, p.lon]));
    map.fitBounds(bounds, {
      paddingTopLeft: [46, 86],
      paddingBottomRight: [68, 112],
      maxZoom: 15,
      animate: animate,
      duration: animate ? 0.6 : 0,
    });
  }

  function updateFilterUI() {
    const total = state.items.length;
    const mapTotal = sdk.active && !sdk.pending ? sdk.locations.size : state.mapItems.length;
    const shown = state.filtered.length;
    const q = $("search-input").value.trim();
    const narrowedByCluster = !!state.clusterFilter;
    $("result-count").textContent = (q || narrowedByCluster) ? shown + " / " + total : String(total);
    $("search-clear").hidden = !q;
    $("photo-list").hidden = shown === 0;
    $("empty-filter").hidden = shown !== 0;
    $("cluster-filter-chip").hidden = !narrowedByCluster;
    if (narrowedByCluster) $("cluster-filter-count").textContent = String(shown);
    if (total === 0 || mapTotal === 0) {
      $("map-pill").hidden = true;
      $("fit-btn").hidden = true;
    } else if (mapTotal === total && !narrowedByCluster) {
      $("map-pill-text").textContent = "共 " + total + " 张照片在地图上 · 点击标记查看";
      $("map-pill").hidden = false;
      $("fit-btn").hidden = false;
    } else if (mapTotal === total) {
      $("map-pill-text").textContent = "地图上共 " + total + " 张 · 左侧列表仅显示所选聚合内 " + shown + " 张";
      $("map-pill").hidden = false;
      $("fit-btn").hidden = false;
    } else if (!narrowedByCluster) {
      $("map-pill-text").textContent = "已筛选显示 " + mapTotal + " / " + total + " 张";
      $("map-pill").hidden = false;
      $("fit-btn").hidden = false;
    } else {
      $("map-pill-text").textContent = "地图显示 " + mapTotal + " / " + total + " 张 · 列表仅显示所选聚合内 " + shown + " 张";
      $("map-pill").hidden = false;
      $("fit-btn").hidden = false;
    }
  }

  function applyFilter(options) {
    if (streetItem) hideAmap();
    const opts = options || {};
    const tokens = $("search-input").value.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const matched = state.items.filter((item) => {
      if (!tokens.length) return true;
      const place = state.locations.get(item.id)?.data || {};
      const haystack = [
        place.display, place.street, place.business, place.building, place.neighborhood, place.township,
        ...[place.pois, place.areas, place.roads].flatMap(rows => (rows || []).map(row => row.name)),
        item.name, item.rel, item.date_taken || "", item.file_modified || "",
        item.camera || "", item.ext || "", formatDateTimeLong(photoTime(item)),
      ].join(" ").toLowerCase();
      return tokens.every((t) => haystack.includes(t));
    });
    state.mapItems = matched;
    const listItems = state.clusterFilter
      ? matched.filter((item) => state.clusterFilter.has(item.id))
      : matched;
    map.closePopup();
    state.filtered = measureAndSort(listItems);
    renderPhotoList(state.filtered);
    if (opts.rebuildMap !== false) rebuildMarkers(matched);
    updateFilterUI();
    if (sdk.active && opts.rebuildMap !== false) {
      sdk.refit = true;
      syncInteractive();
    } else if (opts.fit && matched.length) fitAll(matched, { animate: opts.animateFit !== false });
  }

  let searchTimer = null;
  $("search-input").addEventListener("input", () => {
    $("search-clear").hidden = !$("search-input").value;
    window.clearTimeout(searchTimer);
    searchTimer = window.setTimeout(() => {
      if (state.loadedToken === state.token) applyFilter({ fit: true });
    }, 180);
  });
  $("search-clear").addEventListener("click", () => {
    $("search-input").value = "";
    $("search-clear").hidden = true;
    window.clearTimeout(searchTimer);
    if (state.loadedToken === state.token) applyFilter({ fit: true });
    $("search-input").focus();
  });
  $("reset-filter-btn").addEventListener("click", () => {
    $("search-input").value = "";
    $("search-clear").hidden = true;
    state.clusterFilter = null;
    if (state.loadedToken === state.token) applyFilter({ fit: true, rebuildMap: true });
  });
  $("clear-cluster-filter").addEventListener("click", () => {
    state.clusterFilter = null;
    if (state.loadedToken === state.token) applyFilter({ rebuildMap: false });
  });
  $("fit-btn").addEventListener("click", () => fitAll(state.mapItems));
  $("export-btn").addEventListener("click", () => {
    if (!state.items.length) return;
    const a = document.createElement("a");
    a.href = "/api/export.csv";
    a.download = "photo-map-points.csv";
    document.body.appendChild(a);
    a.click();
    a.remove();
    showToast("正在导出 CSV，共 " + state.items.length + " 个已定位点位");
  });

  // =====================================================================
  // Basemap switch + tile retry
  // =====================================================================
  function setBasemap(name) {
    if (!["streets", "satellite", "hybrid"].includes(name)) return;
    if (streetItem) hideAmap();
    if (sdk.active) leaveInteractive();
    if (name === state.basemap) return;
    const target = baseLayers[name === "hybrid" ? "satellite" : name];
    state.basemap = name;
    state.failedBase = null;
    state.referenceError = false;
    $("tile-warning").hidden = true;
    markBasemap(name);
    if (!state.basemapAttached || target === pendingBase) return;
    if (pendingBase) {
      pendingBase.remove();
      pendingBase = null;
      $("basemap-switch").removeAttribute("aria-busy");
    }
    // Satellite and hybrid share exactly the same imagery and DOM tiles.
    if (target === currentBase) {
      syncReferences();
      return;
    }
    window.clearTimeout(retireTimer);
    state.tileErrors = 0;
    $("basemap-switch").setAttribute("aria-busy", "true");
    currentBase.setZIndex(1);
    pendingBase = target;
    target.setZIndex(2).addTo(map);
    target.getContainer().classList.add("map-incoming");
    if (!target.isLoading()) finishBaseSwitch(target);
  }
  function markBasemap(name) {
    $("amap-view").classList.toggle("active", name === "amap");
    $("amap-view").setAttribute("aria-pressed", String(name === "amap"));
    document.querySelectorAll("[data-basemap]").forEach((btn) => {
      const on = btn.dataset.basemap === name;
      btn.classList.toggle("active", on);
      btn.setAttribute("aria-pressed", on ? "true" : "false");
    });
  }
  document.querySelectorAll("[data-basemap]").forEach((btn) => {
    btn.addEventListener("click", () => setBasemap(btn.dataset.basemap));
  });
  $("retry-tiles").addEventListener("click", () => {
    state.tileErrors = 0;
    $("tile-warning").hidden = true;
    if (state.failedBase) return setBasemap(state.failedBase);
    currentBase.redraw();
    if (state.basemap === "hybrid") references.forEach((layer) => layer.redraw());
  });

  // =====================================================================
  // Idle-aware background tile warming
  // =====================================================================
  const PREFETCH_IDLE_MS = 2500;
  const PREFETCH_HEARTBEAT_MS = 1800;

  function sendPrefetchActivity(mode) {
    if (!state.token) return;
    const center = map.getCenter();
    const size = map.getSize();
    const payload = {
      state: document.hidden || sdk.active || streetItem || state.basemap !== "streets" ? "hidden" : mode,
      token: state.token,
      center: [center.lat, center.lng],
      zoom: map.getZoom(),
      viewport: [Math.max(64, size.x), Math.max(64, size.y)],
    };
    state.prefetchLastSent = Date.now();
    fetch("/api/prefetch/activity", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      keepalive: true,
    }).catch(() => {});
  }

  function markPrefetchInteraction() {
    window.clearTimeout(state.prefetchIdleTimer);
    state.prefetchMode = "interacting";
    const now = Date.now();
    if (now - state.prefetchLastSent > 220) sendPrefetchActivity("interacting");
    state.prefetchIdleTimer = window.setTimeout(() => {
      state.prefetchMode = "idle";
      sendPrefetchActivity("idle");
      refreshCacheStatus();
    }, PREFETCH_IDLE_MS);
  }

  function startPrefetchReporter() {
    ["pointerdown", "wheel", "touchstart", "keydown"].forEach((type) => {
      window.addEventListener(type, markPrefetchInteraction, { passive: true });
    });
    map.on("movestart zoomstart dragstart", markPrefetchInteraction);
    document.addEventListener("visibilitychange", () => {
      window.clearTimeout(state.prefetchIdleTimer);
      if (document.hidden) {
        state.prefetchMode = "hidden";
        sendPrefetchActivity("hidden");
      } else {
        markPrefetchInteraction();
        refreshCacheStatus();
      }
    });
    state.prefetchHeartbeat = window.setInterval(() => {
      if (!state.token) return;
      if (document.hidden) {
        sendPrefetchActivity("hidden");
      } else if (state.prefetchMode === "idle" || Date.now() - state.prefetchLastSent >= PREFETCH_HEARTBEAT_MS) {
        sendPrefetchActivity(state.prefetchMode === "idle" ? "idle" : "interacting");
      }
    }, PREFETCH_HEARTBEAT_MS);
  }

  // =====================================================================
  // Map tile cache capacity notice, cleanup and expansion
  // =====================================================================
  function formatCacheBytes(bytes) {
    if (bytes >= 1024 * 1024 * 1024) return (bytes / (1024 * 1024 * 1024)).toFixed(1) + " GB";
    if (bytes >= 1024 * 1024) return (bytes / (1024 * 1024)).toFixed(1) + " MB";
    if (bytes >= 1024) return Math.round(bytes / 1024) + " KB";
    return Math.round(bytes || 0) + " B";
  }

  function setCacheNoticeMessage(text, isError) {
    const msg = $("cache-notice-msg");
    msg.hidden = !text;
    msg.textContent = text || "";
    msg.style.color = isError ? "#a43624" : "";
  }

  function setCacheActionsDisabled(disabled) {
    ["cache-clear-prefetch", "cache-clear-all", "cache-expand-btn", "cache-expand-apply", "cache-expand-cancel"]
      .forEach((id) => { $(id).disabled = disabled; });
  }

  function updateCacheNotice(tiles, prefetch) {
    if (!tiles || typeof tiles.bytes !== "number") return;
    state.cacheLastTiles = tiles;
    const max = tiles.max_bytes || 0;
    const used = tiles.bytes || 0;
    const ratio = max > 0 ? Math.min(1, used / max) : 0;
    const pressure = tiles.pressure || "ok";
    const show = max > 0 && (pressure === "warning" || pressure === "full");
    const notice = $("cache-notice");
    notice.hidden = !show;
    if (!show) {
      $("cache-expand-form").hidden = true;
      setCacheNoticeMessage("", false);
      return;
    }
    const full = pressure === "full";
    notice.classList.toggle("is-full", full);
    const percent = Math.min(100, Math.round(ratio * 100));
    $("cache-notice-title").textContent = full ? "地图缓存已满，新瓦片暂不保存" : "地图缓存即将已满";
    $("cache-notice-text").textContent = full
      ? "仍可正常浏览地图；清理或扩容后会恢复本地缓存。"
      : "后台预热已暂停，剩余空间留给主动浏览；建议清理旧瓦片或扩容。";
    $("cache-usage-fill").style.width = (ratio * 100).toFixed(1) + "%";
    $("cache-usage-label").textContent = "已用 " + formatCacheBytes(used) + " / " + formatCacheBytes(max) + "（" + percent + "%）";
    const prefetchBytes = tiles.prefetch_bytes || 0;
    let rightLabel = prefetchBytes > 0 ? "其中预取 " + formatCacheBytes(prefetchBytes) : "";
    if (!full && prefetch && prefetch.state === "capacity_high") rightLabel = "预取已暂停";
    $("cache-prefetch-label").textContent = rightLabel;
    $("cache-clear-prefetch").hidden = !(tiles.prefetch_entries > 0);
  }

  async function refreshCacheStatus() {
    try {
      const res = await fetch("/api/cache-stats", { cache: "no-store" });
      if (!res.ok) return;
      const data = await res.json();
      updateCacheNotice(data.tiles, data.prefetch);
    } catch (_err) {
      /* Cache status is advisory; map browsing continues if it is unavailable. */
    }
  }

  async function postCacheAction(url, payload) {
    const res = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || data.ok === false) throw new Error(data.error || ("HTTP " + res.status));
    return data;
  }

  async function clearTileCache(scope) {
    setCacheNoticeMessage("", false);
    setCacheActionsDisabled(true);
    try {
      const data = await postCacheAction("/api/cache/clean", { scope: scope });
      updateCacheNotice(data.tiles, data.prefetch);
      const freed = formatCacheBytes(data.removed_bytes || 0);
      showToast("已清理 " + (data.removed_entries || 0) + " 张地图瓦片，释放 " + freed);
    } catch (err) {
      setCacheNoticeMessage("清理失败：" + (err.message || "请稍后重试"), true);
    } finally {
      setCacheActionsDisabled(false);
    }
  }

  $("cache-clear-prefetch").addEventListener("click", () => clearTileCache("prefetch"));
  $("cache-clear-all").addEventListener("click", () => clearTileCache("all"));
  $("cache-expand-btn").addEventListener("click", () => {
    const form = $("cache-expand-form");
    form.hidden = false;
    const tiles = state.cacheLastTiles || {};
    const currentMb = Math.max(1, Math.round((tiles.max_bytes || 0) / (1024 * 1024)));
    const suggested = Math.min(1048576, Math.max(4096, Math.ceil(currentMb * 2 / 1024) * 1024));
    $("cache-limit-input").value = String(suggested);
    setCacheNoticeMessage("", false);
    $("cache-limit-input").focus();
    $("cache-limit-input").select();
  });
  $("cache-expand-cancel").addEventListener("click", () => {
    $("cache-expand-form").hidden = true;
  });
  $("cache-expand-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const limitMb = Number($("cache-limit-input").value);
    if (!Number.isFinite(limitMb) || limitMb < 1 || limitMb > 1048576) {
      setCacheNoticeMessage("请输入 1–1048576 之间的上限（MB）", true);
      return;
    }
    setCacheActionsDisabled(true);
    try {
      const data = await postCacheAction("/api/cache/tile-limit", { limit_mb: limitMb });
      $("cache-expand-form").hidden = true;
      updateCacheNotice(data.tiles, data.prefetch);
      showToast("地图缓存上限已调整为 " + formatCacheBytes(data.tiles.max_bytes));
    } catch (err) {
      setCacheNoticeMessage("扩容失败：" + (err.message || "请稍后重试"), true);
    } finally {
      setCacheActionsDisabled(false);
    }
  });

  // =====================================================================
  // Lightbox
  // =====================================================================
  function openLightbox(id) {
    const list = state.mapItems.length ? state.mapItems : state.items;
    const index = list.findIndex((p) => p.id === id);
    if (index < 0) return;
    state.lbList = list;
    state.lbIndex = index;
    state.lbReturnFocus = document.activeElement;
    $("lightbox").hidden = false;
    showLightboxItem();
  }

  function showLightboxItem() {
    const item = state.lbList[state.lbIndex];
    if (!item) return;
    const seq = ++state.lbSeq;
    const loader = $("lb-loader");
    loader.hidden = false;
    loader.querySelector("small").textContent = "正在加载大图…";
    const img = $("lb-img");
    img.hidden = true;
    img.removeAttribute("src");
    img.alt = item.name;

    $("lb-name").textContent = item.name;
    $("lb-name").title = item.rel;
    $("lb-counter").textContent = (state.lbIndex + 1) + " / " + state.lbList.length;
    $("lb-time").textContent = (item.time_source || "文件时间") + " · " + formatDateTimeLong(photoTime(item));
    $("lb-coords").textContent = formatDMS(item.lat, true) + "  " + formatDMS(item.lon, false) + "  ·  " + item.lat.toFixed(6) + ", " + item.lon.toFixed(6);
    showLocation($("lb-place"), item);
    $("lb-place").parentElement.scrollTop = 0;
    ensureLocation(item.id);
    $("lb-camera-wrap").hidden = !item.camera;
    $("lb-camera").textContent = item.camera || "";
    $("lb-path").textContent = item.rel;
    $("lb-path").title = item.rel;
    $("lb-original").href = imageUrl(item.id, "original");
    $("lb-prev").disabled = state.lbList.length < 2;
    $("lb-next").disabled = state.lbList.length < 2;

    const loaderImg = new Image();
    loaderImg.onload = () => {
      if (seq !== state.lbSeq) return;
      img.src = loaderImg.src;
      loader.hidden = true;
      img.hidden = false;
    };
    loaderImg.onerror = () => {
      if (seq !== state.lbSeq) return;
      loader.querySelector("small").textContent = "无法加载这张照片的大图";
      showToast("无法加载预览：" + item.name, "error");
    };
    loaderImg.src = imageUrl(item.id, "preview");
  }

  function stepLightbox(delta) {
    if (state.lbList.length < 2) return;
    state.lbIndex = (state.lbIndex + delta + state.lbList.length) % state.lbList.length;
    showLightboxItem();
  }

  function closeLightbox() {
    if ($("lightbox").hidden) return;
    $("lightbox").hidden = true;
    delete $("lb-place").dataset.locationId;
    state.lbSeq += 1;
    $("lb-img").removeAttribute("src");
    if (state.lbReturnFocus && typeof state.lbReturnFocus.focus === "function" && document.contains(state.lbReturnFocus)) {
      state.lbReturnFocus.focus({ preventScroll: true });
    }
    state.lbReturnFocus = null;
  }

  $("lb-close").addEventListener("click", closeLightbox);
  document.querySelector(".lightbox-backdrop").addEventListener("click", closeLightbox);
  $("lb-prev").addEventListener("click", () => stepLightbox(-1));
  $("lb-next").addEventListener("click", () => stepLightbox(1));
  $("lb-reveal").addEventListener("click", () => {
    const item = state.lbList[state.lbIndex];
    if (item) revealPhoto(item.id, $("lb-reveal"));
  });

  // =====================================================================
  // Report modal
  // =====================================================================
  function renderReportSummary() {
    const s = state.status || {};
    const summary = $("report-summary");
    summary.replaceChildren();
    const defs = [
      { key: "located", label: "已定位", count: s.located || 0 },
      { key: "no_gps", label: "无 GPS", count: s.no_gps || 0 },
      { key: "invalid_gps", label: "GPS 无效", count: s.invalid_gps || 0 },
      { key: "error", label: "无法读取", count: s.errors || 0 },
    ];
    defs.forEach((def) => {
      const clickable = def.key !== "located" && def.count > 0;
      const node = document.createElement(clickable ? "button" : "div");
      if (clickable) node.type = "button";
      node.className = "summary-chip k-" + def.key + (state.reportFilter === def.key ? " active" : "");
      if (clickable) {
        node.title = state.reportFilter === def.key ? "再次点击显示全部未定位文件" : "只看这一类";
        node.addEventListener("click", () => {
          state.reportFilter = state.reportFilter === def.key ? "all" : def.key;
          renderReportSummary();
          renderReportList();
        });
      }
      const label = document.createElement("span");
      label.className = "sum-label";
      const dot = document.createElement("span");
      dot.className = "sum-dot";
      label.append(dot, document.createTextNode(def.label));
      const num = document.createElement("span");
      num.className = "sum-num";
      num.textContent = String(def.count);
      node.append(label, num);
      summary.appendChild(node);
    });
  }

  function renderReportList() {
    const list = $("report-list");
    list.replaceChildren();
    const items = state.unlocated.filter((r) => state.reportFilter === "all" || r.status === state.reportFilter);
    if (!items.length) {
      const empty = document.createElement("div");
      empty.className = "report-empty";
      empty.textContent = state.unlocated.length ? "这个类别下没有文件" : "所有图片都已成功定位";
      list.appendChild(empty);
    }
    const frag = document.createDocumentFragment();
    items.forEach((r) => {
      const row = document.createElement("div");
      row.className = "report-item";
      const reason = REASON_LABEL[r.status] ? r.status : "error";
      const icon = document.createElement("span");
      icon.className = "reason-icon r-" + reason;
      icon.innerHTML = REASON_ICON[reason];
      const main = document.createElement("div");
      main.className = "report-item-main";
      const name = document.createElement("div");
      name.className = "report-name";
      name.textContent = r.name || "(未知文件名)";
      const rel = document.createElement("div");
      rel.className = "report-rel";
      rel.textContent = r.rel || "";
      main.append(name, rel);
      if (reason !== "no_gps" && r.detail) {
        const detail = document.createElement("div");
        detail.className = "report-detail";
        detail.textContent = r.detail;
        main.appendChild(detail);
      }
      const tag = document.createElement("span");
      tag.className = "reason-tag t-" + reason;
      tag.textContent = REASON_LABEL[reason];
      row.append(icon, main, tag);
      frag.appendChild(row);
    });
    list.appendChild(frag);
    list.scrollTop = 0;
    $("report-foot-text").textContent = "共 " + state.unlocated.length + " 张未定位 · 仅做核对，不会修改文件";
  }

  function openReport() {
    state.reportFilter = "all";
    state.reportReturnFocus = document.activeElement;
    renderReportSummary();
    renderReportList();
    $("report-modal").hidden = false;
    $("report-list").scrollTop = 0;
    $("report-close").focus({ preventScroll: true });
    window.requestAnimationFrame(() => { $("report-list").scrollTop = 0; });
  }

  function closeReport() {
    if ($("report-modal").hidden) return;
    $("report-modal").hidden = true;
    if (state.reportReturnFocus && typeof state.reportReturnFocus.focus === "function" && document.contains(state.reportReturnFocus)) {
      state.reportReturnFocus.focus({ preventScroll: true });
    }
    state.reportReturnFocus = null;
  }

  $("report-btn").addEventListener("click", openReport);
  $("stat-unlocated-btn").addEventListener("click", openReport);
  $("report-close").addEventListener("click", closeReport);
  document.querySelectorAll("[data-report-close]").forEach((el) => el.addEventListener("click", closeReport));

  document.addEventListener("keydown", (event) => {
    if (document.querySelector("dialog[open]")) return;
    if (streetItem && event.key === "Escape") { hideAmap(); return; }
    if (!$("lightbox").hidden) {
      if (event.key === "Escape") { event.preventDefault(); closeLightbox(); }
      else if (event.key === "ArrowLeft") { event.preventDefault(); stepLightbox(-1); }
      else if (event.key === "ArrowRight") { event.preventDefault(); stepLightbox(1); }
      return;
    }
    if (sdk.active && $("report-modal").hidden && event.key === "Escape") { sdkEscape(); return; }
    if (!$("report-modal").hidden && event.key === "Escape") {
      event.preventDefault();
      closeReport();
    }
  });

  // =====================================================================
  // Scan flow
  // =====================================================================
  function clearAlert() {
    $("alert").hidden = true;
    $("folder-input").classList.remove("invalid");
  }

  function showAlert(message, markInput) {
    $("alert-text").textContent = message;
    $("alert").hidden = false;
    $("folder-input").classList.toggle("invalid", markInput !== false);
  }

  function setPickingState(picking) {
    state.pickingFolder = picking;
    $("browse-btn").disabled = picking;
    $("browse-btn-label").textContent = picking ? "选择中…" : "选择";
    $("welcome-pick-btn").disabled = picking;
    $("welcome-pick-label").textContent = picking ? "正在打开文件夹窗口…" : "选择本机文件夹";
  }

  async function pickFolder() {
    if (state.pickingFolder) return;
    setPickingState(true);
    try {
      const hint = $("folder-input").value.trim() || state.root || "";
      const res = await fetch("/api/pick-folder", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ initial: hint }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        showAlert(data.error || "无法打开系统文件夹选择窗口（HTTP " + res.status + "）", false);
        return;
      }
      if (!data.path) return; // 用户取消：保持输入框与当前地图不变
      clearAlert();
      $("folder-input").value = data.path;
      const form = $("scan-form");
      if (typeof form.requestSubmit === "function") form.requestSubmit();
      else form.dispatchEvent(new Event("submit", { cancelable: true, bubbles: true }));
    } catch (err) {
      showAlert("无法连接本地文件选择服务：" + err.message, false);
    } finally {
      setPickingState(false);
    }
  }

  function showIdle() {
    $("idle-panel").hidden = false;
    $("progress-panel").hidden = true;
    $("scan-notice").hidden = true;
    $("stats").hidden = true;
    $("results").hidden = true;
    $("no-located").hidden = true;
    $("sidebar-footer").hidden = true;
    $("welcome-overlay").hidden = false;
    $("map-empty").hidden = true;
    $("map-pill").hidden = true;
    $("fit-btn").hidden = true;
    $("scan-btn").disabled = false;
    $("scan-btn-label").textContent = "扫描照片";
  }

  function showScanning(s) {
    $("idle-panel").hidden = true;
    $("progress-panel").hidden = false;
    $("stats").hidden = true;
    $("results").hidden = true;
    $("no-located").hidden = true;
    $("sidebar-footer").hidden = true;
    $("welcome-overlay").hidden = true;
    $("map-empty").hidden = true;
    $("map-pill").hidden = true;
    $("fit-btn").hidden = true;
    $("scan-btn").disabled = true;
    $("scan-btn-label").textContent = "扫描中…";
    const stopping = state.cancelling || !!s.cancel_requested;
    $("cancel-scan-btn").disabled = stopping;
    $("cancel-scan-label").textContent = stopping ? "正在停止…" : "停止扫描";
    const track = $("progress-track");
    const bar = $("progress-bar");
    if (s.state === "enumerating") {
      track.classList.add("indeterminate");
      bar.style.width = "";
      $("progress-title").textContent = "正在查找图片…";
      $("progress-detail").textContent = "递归遍历文件夹及所有子文件夹";
      $("progress-foot").textContent = s.root || "";
    } else {
      track.classList.remove("indeterminate");
      const total = s.total || 0;
      const processed = s.processed || 0;
      bar.style.width = (total ? Math.min(100, (processed / total) * 100) : 0) + "%";
      $("progress-title").textContent = stopping ? "正在停止扫描…" : "正在读取照片信息…";
      $("progress-detail").textContent = "已处理 " + processed + " / " + total + " 张图片";
      $("progress-foot").textContent = "已发现带位置信息的照片 " + (s.located || 0) + " 张 · 只读元数据，不修改原图";
    }
  }

  function resetForScan() {
    if (sdk.active || sdk.frame) leaveInteractive(true);
    if (streetItem) hideAmap();
    clearStreetFrames();
    gpsOverlay.clearLayers();
    if (state.root && !state.preserveNextView) $("geo-mode").value = "local";
    window.clearTimeout(state.pollTimer);
    state.pollTimer = null;
    map.closePopup();
    cluster.clearLayers();
    state.markers.clear();
    state.activeId = null;
    state.items = [];
    state.mapItems = [];
    state.filtered = [];
    state.cardById.clear();
    state.distances.clear();
    state.locations.clear();
    $("geo-dialog").close();
    state.clusterFilter = null;
    state.cancelling = false;
    state.distances = new Map();
    if (state.locationObserver) state.locationObserver.disconnect();
    if (state.distanceTimer) {
      window.clearTimeout(state.distanceTimer);
      state.distanceTimer = null;
    }
    state.unlocated = [];
    state.loadedToken = null;
    state.loadingResult = false;
    state.reportFilter = "all";
    $("photo-list").replaceChildren();
    $("cluster-filter-chip").hidden = true;
    $("scan-notice").hidden = true;
    $("sort-banner").classList.remove("is-live");
    closeLightbox();
    closeReport();
    $("search-input").value = "";
    $("search-clear").hidden = true;
  }

  function renderOutcome() {
    const s = state.status || {};
    const shouldFit = !state.preserveNextView;
    state.preserveNextView = false;
    $("progress-panel").hidden = true;
    $("idle-panel").hidden = true;
    $("welcome-overlay").hidden = true;
    $("stats").hidden = false;
    $("scan-btn").disabled = false;
    $("scan-btn-label").textContent = "重新扫描";
    const located = state.items.length;
    const unlocated = state.unlocated.length;
    const interrupted = s.state === "cancelled";
    $("scan-notice").hidden = !interrupted;
    if (interrupted) {
      const processed = s.processed || 0;
      const total = s.total || 0;
      $("scan-notice-title").textContent = "扫描已中断";
      $("scan-notice-text").textContent = total > 0
        ? "已处理 " + processed + " / " + total + " 张图片；下方是中断前已读取的部分结果，未处理的图片未计入。"
        : "在查找文件阶段已停止，尚未读取照片。可以修改路径后重新扫描。";
    }
    $("stat-located").textContent = String(located);
    $("stat-total").textContent = String(s.total || 0);
    $("stat-unlocated").textContent = String(unlocated);
    $("sidebar-footer").hidden = unlocated === 0;
    const reasons = countReasons(state.unlocated);
    const parts = [];
    if (reasons.no_gps) parts.push(reasons.no_gps + " 张无 GPS");
    if (reasons.invalid_gps) parts.push(reasons.invalid_gps + " 张 GPS 无效");
    if (reasons.error) parts.push(reasons.error + " 张无法读取");
    $("report-btn-title").textContent = "未定位明细（" + unlocated + " 张）";
    $("report-btn-sub").textContent = parts.join(" · ") || "查看没有位置信息的图片";
    const historyHits = s.cache_hits || 0;
    const historyTotal = historyHits + (s.cache_misses || 0);
    const historyNote = historyHits > 0 && historyTotal > 0
      ? " · 历史缓存命中 " + historyHits + " / " + historyTotal + " 张"
      : "";
    $("located-foot-text").textContent = interrupted
      ? (located ? "扫描中断 · 显示已读取的部分结果" : "扫描中断 · 暂无已定位照片")
      : (located ? "已读取 EXIF 经纬度" + historyNote : "没有找到带有效 GPS 的照片");
    if (located === 0) {
      $("results").hidden = true;
      $("no-located").hidden = false;
      $("map-empty").hidden = false;
      $("map-pill").hidden = true;
      $("fit-btn").hidden = true;
      if (interrupted) {
        $("no-located-title").textContent = (s.processed || 0) > 0 ? "扫描已中断，已处理的图片没有 GPS" : "扫描已中断";
        $("no-located-text").textContent = (s.processed || 0) > 0
          ? "中断前已处理 " + s.processed + " / " + (s.total || 0) + " 张图片，其中没有可标注的 GPS 位置。未处理的图片没有参与本次结果。"
          : "在查找文件阶段已停止，尚未读取任何照片。可以重新扫描，完成后显示结果。";
        $("map-empty-text").textContent = (s.processed || 0) > 0
          ? "扫描已中断：已处理的 " + s.processed + " 张图片中没有可用的 EXIF GPS 坐标。"
          : "扫描已中断，尚未读取照片。";
      } else {
        $("no-located-title").textContent = "没有找到带 GPS 的照片";
        $("no-located-text").textContent = "扫描已完成，但这个文件夹里的图片没有可用的经纬度信息。可以展开下方明细查看每张图片的原因。";
        $("map-empty-text").textContent = "本次共扫描 " + (s.total || 0) + " 张图片，但没有找到可用的 EXIF GPS 经纬度。";
      }
      map.closePopup();
      cluster.clearLayers();
      state.markers.clear();
      state.activeId = null;
      return;
    }
    $("no-located-title").textContent = "没有找到带 GPS 的照片";
    $("no-located-text").textContent = "扫描已完成，但这个文件夹里的图片没有可用的经纬度信息。可以展开下方明细查看每张图片的原因。";
    $("no-located").hidden = true;
    $("map-empty").hidden = true;
    $("results").hidden = false;
    applyFilter({ fit: shouldFit, animateFit: state.hasFittedResults });
    if (shouldFit) state.hasFittedResults = true;
    if (window.innerWidth <= 880) setSidebarCollapsed(true);
  }

  async function loadResult(token) {
    if (state.loadingResult) return;
    state.loadingResult = true;
    try {
      const res = await fetch("/api/result?token=" + encodeURIComponent(token), { cache: "no-store" });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || "读取结果失败（" + res.status + "）");
      if (data.token !== token) return;
      state.loadedToken = token;
      state.items = data.items || [];
      Object.assign(services, data.services);
      state.byPoint = new Map();
      for (const item of state.items) {
        if (item.gps_warning) continue;
        const key = pointKey(item);
        if (!state.byPoint.has(key)) state.byPoint.set(key, []);
        state.byPoint.get(key).push(item.id);
        if (data.places?.[item.id]) state.locations.set(item.id, { status: "ready", data: data.places[item.id] });
      }
      state.unlocated = data.unlocated || [];
      state.root = data.root || state.root;
      if (data.root) $("folder-input").value = data.root;
      renderOutcome();
    } catch (err) {
      showToast("读取扫描结果失败：" + err.message + "，正在重试", "error");
      schedulePoll(1200);
    } finally {
      state.loadingResult = false;
    }
  }

  function schedulePoll(ms) {
    window.clearTimeout(state.pollTimer);
    state.pollTimer = window.setTimeout(pollStatus, ms || 220);
  }

  async function pollStatus() {
    try {
      const res = await fetch("/api/status?ts=" + Date.now(), { cache: "no-store" });
      if (!res.ok) throw new Error("HTTP " + res.status);
      const s = await res.json();
      state.connErrorShown = false;
      await handleStatus(s);
    } catch (err) {
      if (!state.connErrorShown) {
        showToast("与本地服务的连接中断，正在重试…", "error");
        state.connErrorShown = true;
      }
      schedulePoll(1300);
    }
  }

  async function handleStatus(s) {
    state.status = s;
    if (s.root) {
      state.root = s.root;
      if (document.activeElement !== $("folder-input")) $("folder-input").value = s.root;
    }
    if (s.state === "scanning" || s.state === "enumerating") {
      state.token = s.token;
      showScanning(s);
      schedulePoll(220);
    } else if (s.state === "done" || s.state === "cancelled") {
      state.cancelling = false;
      state.token = s.token;
      if (state.loadedToken !== s.token) await loadResult(s.token);
    } else if (s.state === "error") {
      $("progress-panel").hidden = true;
      $("scan-btn").disabled = false;
      $("scan-btn-label").textContent = "重新扫描";
      showAlert(s.message || "扫描时发生错误，请重试");
    } else if (s.state === "idle") {
      showIdle();
    }
  }

  async function cancelScan() {
    if (state.cancelling) return;
    if (!state.status || (state.status.state !== "enumerating" && state.status.state !== "scanning")) return;
    state.cancelling = true;
    $("cancel-scan-btn").disabled = true;
    $("cancel-scan-label").textContent = "正在停止…";
    try {
      const res = await fetch("/api/cancel", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token: state.token }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || "HTTP " + res.status);
      if (data.ok === false && data.state !== "stale" && data.state !== "cancelled") {
        state.cancelling = false;
        showToast(data.message || "当前没有正在进行的扫描");
        if (state.status) showScanning(state.status);
      }
      schedulePoll(45);
    } catch (err) {
      state.cancelling = false;
      $("cancel-scan-btn").disabled = false;
      $("cancel-scan-label").textContent = "停止扫描";
      showToast("停止扫描失败：" + err.message, "error");
    }
  }

  $("cancel-scan-btn").addEventListener("click", cancelScan);

  function normalizeFolderForCompare(value) {
    return String(value || "").trim().replace(/\//g, "\\").replace(/\\+$/g, "").toLowerCase();
  }

  $("scan-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    if (state.submitting) return;
    const raw = $("folder-input").value.trim();
    clearAlert();
    if (!raw) {
      showAlert("请输入照片文件夹的完整路径，例如 D:\\Photos");
      $("folder-input").focus();
      return;
    }
    state.submitting = true;
    $("scan-btn").disabled = true;
    $("scan-btn-label").textContent = "正在连接…";
    try {
      const res = await fetch("/api/scan", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ folder: raw }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        $("scan-btn").disabled = false;
        $("scan-btn-label").textContent = state.loadedToken ? "重新扫描" : "扫描照片";
        showAlert(data.error || "无法开始扫描（HTTP " + res.status + "）");
        $("folder-input").focus();
        return;
      }
      state.scanStartedHere = true;
      state.token = data.token;
      $("folder-input").value = data.root || raw;
      // Re-scanning the same folder keeps the current map position/zoom;
      // switching to another folder gets a fresh fit to its photos.
      state.preserveNextView = !!(state.loadedToken && state.items.length && state.root && data.root
        && normalizeFolderForCompare(state.root) === normalizeFolderForCompare(data.root));
      resetForScan();
      await handleStatus(data);
    } catch (err) {
      $("scan-btn").disabled = false;
      $("scan-btn-label").textContent = state.loadedToken ? "重新扫描" : "扫描照片";
      showAlert("无法连接本地服务：" + err.message);
    } finally {
      state.submitting = false;
    }
  });

  $("welcome-focus-btn").addEventListener("click", () => {
    if (state.sidebarCollapsed) setSidebarCollapsed(false);
    $("folder-input").focus();
    $("folder-input").select();
  });
  $("browse-btn").addEventListener("click", pickFolder);
  $("welcome-pick-btn").addEventListener("click", pickFolder);
  $("folder-input").addEventListener("input", clearAlert);

  // =====================================================================
  // Boot
  // =====================================================================
  initLocationObserver();
  startPrefetchReporter();
  state.cachePollTimer = window.setInterval(refreshCacheStatus, 5000);
  refreshCacheStatus();
  (async function init() {
    try {
      const res = await fetch("/api/status?ts=" + Date.now(), { cache: "no-store" });
      if (!res.ok) throw new Error("HTTP " + res.status);
      const s = await res.json();
      state.status = s;
      Object.assign(services, s.services);
      if (s.root) {
        state.root = s.root;
        $("folder-input").value = s.root;
      }
      if (s.state === "done" || s.state === "cancelled") {
        state.token = s.token;
        if (window.innerWidth <= 880) setSidebarCollapsed(true);
        await loadResult(s.token);
        attachBasemap();
      } else if (s.state === "scanning" || s.state === "enumerating") {
        state.token = s.token;
        if (window.innerWidth <= 880) setSidebarCollapsed(true);
        showScanning(s);
        attachBasemap();
        schedulePoll(220);
      } else {
        showIdle();
        attachBasemap();
      }
    } catch (err) {
      showIdle();
      showAlert("无法连接本地照片地图服务，请确认启动窗口仍在运行。");
    }
  })();
})();
