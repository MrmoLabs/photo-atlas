// Offline SDK test double. The frame, conversions, grouping and UI are production code.
window.batches = [];
window.deliveries = [];
window.addEventListener("message", e => {
  if (e.data.type === "display") window.deliveries.push(e.data.groups);
});
class Events {
  on(name, callback) { this[name] = callback; }
}
class LngLat {
  constructor(lng, lat) { this.lng = lng; this.lat = lat; }
  getLng() { return this.lng; }
  getLat() { return this.lat; }
}
window.AMap = {
  LngLat, Pixel: class {},
  convertFrom(points, kind, callback) {
    window.batches.push(points.length);
    if (kind !== "gps" || points.length > 40 || window.rejectGPS) return callback("error");
    setTimeout(() => callback("complete", {
      locations: points.map(p => new LngLat(p.lng + .01, p.lat + .01))
    }), 80);
  },
  Marker: class extends Events {
    constructor(options) {
      super();
      this.node = options.content;
      this.node.onclick = () => this.click();
    }
  },
  Map: class extends Events {
    constructor(id, opts) {
      super();
      window.testMap = this;
      this.el = document.getElementById(id);
      this.el.style.cssText += "display:flex;align-items:center;justify-content:center;flex-wrap:wrap;background:#e2edeb";
      this.setZoomAndCenter(opts.zoom, opts.center);
      this.opts = opts;
      this.el.onwheel = e => this.setZoomAndCenter(this.level - Math.sign(e.deltaY), this.xy);
      this.el.onpointermove = e => {
        if (e.buttons) this.setZoomAndCenter(this.level, [this.xy[0] - e.movementX * .001, this.xy[1]]);
      };
      setTimeout(() => this.complete(), 180);
    }
    add(markers) { this.el.append(...markers.map(m => m.node)); }
    remove(markers) { markers.forEach(m => m.node.remove()); }
    getZoom() { return this.level; }
    getCenter() { return new LngLat(...this.xy); }
    setZoomAndCenter(z, xy) {
      this.level = z;
      this.xy = xy;
      this.zoomend?.();
      this.moveend?.();
    }
    zoomIn() { this.setZoomAndCenter(this.level + 1, this.xy); }
    zoomOut() { this.setZoomAndCenter(this.level - 1, this.xy); }
  }
};
