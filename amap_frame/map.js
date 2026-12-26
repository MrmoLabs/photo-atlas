// The SDK runs on a separate origin. Only point groups and local numeric IDs cross the boundary.
(() => {
  "use strict";
  const origin = location.hash.slice(1);
  if (!document.documentElement.dataset.parents.split(" ").includes(origin) || parent === window) return;
  const send = (type, data = {}) => parent.postMessage({ type, revision, ...data }, origin);
  const cache = new Map();
  let revision = 0, map, points = [], selected = null, markers = [], lastZoom, lastCenter;
  const position = p => [p.getLng(), p.getLat()];
  const fail = () => send("error");

  function convert(batch) {
    return new Promise((resolve, reject) => {
      const timeout = setTimeout(reject, 12000);
      const gps = batch.map(p => new AMap.LngLat(p.lon, p.lat));
      AMap.convertFrom(gps, "gps", (status, result) => {
        clearTimeout(timeout);
        if (status !== "complete" || result?.locations?.length !== batch.length) return reject();
        try {
          const locations = result.locations.map(position);
          if (locations.some(([x, y]) => !Number.isFinite(x) || !Number.isFinite(y) ||
              Math.abs(x) > 180 || Math.abs(y) > 90)) return reject();
          resolve(locations);
        } catch (err) { reject(err); }
      });
    });
  }

  // Stable world-pixel cells let the SDK move the existing markers throughout a drag.
  function project(point) {
    const [lng, lat] = point.xy;
    const rad = Math.min(85.051129, Math.max(-85.051129, lat)) * Math.PI / 180;
    point.x = (lng + 180) / 360;
    point.y = (1 - Math.asinh(Math.tan(rad)) / Math.PI) / 2;
    return point;
  }

  function fit(list) {
    if (!list.length) return;
    let left = 1, top = 1, right = 0, bottom = 0;
    for (const p of list) {
      left = Math.min(left, p.x);
      right = Math.max(right, p.x);
      top = Math.min(top, p.y);
      bottom = Math.max(bottom, p.y);
    }
    const w = Math.max(80, innerWidth - 140), h = Math.max(80, innerHeight - 210);
    const level = Math.floor(Math.log2(Math.min(w / (right - left), h / (bottom - top)) / 256));
    const lng = (left + right) * 180 - 180;
    const lat = Math.atan(Math.sinh(Math.PI * (1 - top - bottom))) * 180 / Math.PI;
    map.setZoomAndCenter(Math.max(2, Math.min(18, level)), [lng, lat]);
  }

  function showGroup(group, ids) {
    if (ids.length === 1) return send("photo", { id: ids[0] });
    select(null);
    send("cluster", { ids });
    fit(group);
  }

  function draw(force = false) {
    const zoom = Math.floor(map.getZoom());
    const center = project({ xy: position(map.getCenter()) });
    const pixels = 256 * 2 ** zoom;
    // Keep a screen of overscan for fast panning. A short drag needs no marker rebuild.
    const dx = p => Math.abs(center.x - p.x) * pixels;
    const dy = p => Math.abs(center.y - p.y) * pixels;
    if (!force && zoom === lastZoom && (points.length <= 500 ||
        (dx(lastCenter) < innerWidth / 2 && dy(lastCenter) < innerHeight / 2))) return;
    lastZoom = zoom;
    lastCenter = center;
    const scale = pixels / 60;
    const cells = new Map();
    for (const p of points) {
      if (points.length > 500 && (dx(p) > innerWidth * 1.5 || dy(p) > innerHeight * 1.5)) continue;
      const key = Math.floor(p.x * scale) + "/" + Math.floor(p.y * scale);
      if (!cells.has(key)) cells.set(key, []);
      cells.get(key).push(p);
    }
    if (markers.length) map.remove(markers.map(m => m.marker));
    markers = [];
    for (const group of cells.values()) {
      const ids = group.flatMap(p => p.ids);
      const size = ids.length === 1 ? 32 : ids.length < 100 ? 44 : 54;
      const pin = document.createElement("button");
      pin.className = "pin";
      pin.style.width = pin.style.height = size + "px";
      pin.setAttribute("aria-label", ids.length + " 张照片");
      if (ids.length === 1) {
        pin.innerHTML = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 7h4l2-3h6l2 3h4v13H3z"/><circle cx="12" cy="13" r="4"/></svg>';
      } else pin.textContent = ids.length.toLocaleString("zh-CN");
      const center = [0, 1].map(i => group.reduce((sum, p) => sum + p.xy[i], 0) / group.length);
      const marker = new AMap.Marker({ position: center, content: pin, bubble: false,
        offset: new AMap.Pixel(-size / 2, -size / 2) });
      marker.on("click", () => showGroup(group, ids));
      markers.push({ marker, ids, pin });
    }
    if (markers.length) map.add(markers.map(m => m.marker));
    select(selected);
  }

  function select(id) {
    selected = id;
    for (const { pin, ids } of markers) pin.classList.toggle("selected", ids.includes(id));
  }

  const centerChanged = () => send("center", { center: position(map.getCenter()) });

  async function display(groups, version) {
    const missing = groups.filter(p => !cache.has(p.key));
    for (let i = 0; i < missing.length; i += 40) {
      const batch = missing.slice(i, i + 40);
      const converted = await convert(batch);
      if (revision !== version) return;
      batch.forEach((p, j) => cache.set(p.key, converted[j]));
      send("progress", { done: i + batch.length, total: missing.length });
    }
    points = groups.map(p => project({ ids: p.ids, xy: cache.get(p.key) }));
    selected = null;
    if (!map) {
      map = new AMap.Map("atlas", { viewMode: "2D", center: points[0]?.xy || [116.4, 39.9],
        zoom: 12, zooms: [2, 20], resizeEnable: true, dragEnable: true, scrollWheel: true,
        touchZoom: true, animateEnable: true, jogEnable: true });
      let loaded = false;
      map.on("complete", () => {
        if (!loaded) send("loaded");
        loaded = true;
      });
      map.on("moveend", () => { draw(); centerChanged(); });
      map.on("zoomend", () => draw());
      map.on("resize", () => draw(true));
      map.on("click", () => { select(null); send("close"); });
      document.getElementById("plus").onclick = () => map.zoomIn();
      document.getElementById("minus").onclick = () => map.zoomOut();
    }
    fit(points);
    draw(true);
    send("points", { locations: points.map(p => p.xy), center: position(map.getCenter()) });
  }

  addEventListener("message", event => {
    if (event.source !== parent || event.origin !== origin) return;
    const msg = event.data;
    if (msg.type === "display") {
      revision = msg.revision;
      display(msg.groups, revision).catch(() => { if (revision === msg.revision) fail(); });
    } else if (msg.type === "pause") {
      revision = msg.revision;
    } else if (map && revision === msg.revision) {
      if (msg.type === "focus") {
        const p = points.find(p => p.ids.includes(msg.id));
        if (p) {
          select(msg.id);
          map.setZoomAndCenter(Math.max(18, map.getZoom()), p.xy);
        }
      }
      if (msg.type === "fit") { select(null); fit(points); }
      if (msg.type === "deselect") select(null);
    }
  });
  addEventListener("keydown", e => { if (e.key === "Escape") send("escape"); });
  if (window.AMap?.convertFrom) send("ready");
  else fail();
})();
