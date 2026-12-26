"""Coordinate-only place lookups. No paths or image data are sent to providers."""
import http.client
import json
import math
import os
import re
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode

APP_DIR = Path(__file__).resolve().parent
AMAP = "https://restapi.amap.com/v3/"


class GeocodeError(RuntimeError):
    pass


def _clean_text(value):
    if not isinstance(value, str):
        return ""
    return re.sub(r"\s+", " ", value).strip()[:300]


def normalize_place(payload):
    """Reduce BigDataCloud's response to 国 / 省 / 市 / 区 and a tidy label."""
    cc = _clean_text(payload.get("countryCode")).upper()
    country = _clean_text(payload.get("countryName"))
    province = _clean_text(payload.get("principalSubdivision"))
    city = _clean_text(payload.get("city"))
    district = _clean_text(payload.get("locality"))

    if cc == "CN" or country in ("中华人民共和国", "中国"):
        country = "中国"
    if cc == "HK":
        country = "中国"
        province = province or "香港特别行政区"
        city = city or "香港"
    elif cc == "MO":
        country = "中国"
        province = province or "澳门特别行政区"
        city = city or "澳门"

    if cc in ("HK", "MO"):
        # 港澳没有“省/市”的常规层级，展示时跳过重复的城市名。
        display_parts = [country, province, district]
    else:
        display_parts = []
        for part in (country, province, city, district):
            if part and part not in display_parts:
                display_parts.append(part)
    display_parts = [part for part in display_parts if part]
    if not display_parts:
        raise GeocodeError("没有解析到行政区信息")
    return {
        "country": country,
        "province": province,
        "city": city,
        "district": district,
        "display": " · ".join(display_parts),
        "country_code": cc,
        "provider": "BigDataCloud",
    }


def _obj(value):
    return value if isinstance(value, dict) else {}


def _rows(value):
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _unique(*parts):
    return " · ".join(dict.fromkeys(p for p in parts if p))


def _distance(value):
    try:
        distance = float(value)
        if math.isfinite(distance) and 0 <= distance < 100000:
            return round(distance, 1)
    except (TypeError, ValueError, OverflowError):
        pass
    return None


def _nearby(rows):
    places = []
    for row in rows:
        name = _clean_text(row.get("name"))
        if name:
            places.append({"name": name, "distance_m": _distance(row.get("distance")),
                           "type": _clean_text(row.get("type")).split(";")[-1]})
    places.sort(key=lambda p: p["distance_m"] if p["distance_m"] is not None else math.inf)
    seen = set()
    result = []
    for p in places:
        if p["name"] not in seen:
            seen.add(p["name"])
            result.append(p)
    return result[:5]


def normalize_amap(payload):
    geo = _obj(payload.get("regeocode"))
    comp = _obj(geo.get("addressComponent"))
    place = {k: _clean_text(comp.get(k)) for k in ("country", "province", "city", "district", "township")}
    number = _obj(comp.get("streetNumber"))
    street = _clean_text(number.get("street"))
    house = _clean_text(number.get("number"))
    area = _unique(*(_clean_text(row.get("name")) for row in _rows(comp.get("businessAreas"))))
    address = _clean_text(geo.get("formatted_address"))
    neighborhood = _clean_text(_obj(comp.get("neighborhood")).get("name"))
    building = _clean_text(_obj(comp.get("building")).get("name"))
    display = address or _unique(*place.values(), street, house, neighborhood, building)
    if not display or display == place["country"]:
        raise GeocodeError("高德未返回有效的地区信息")
    place.update(provider="高德地图", display=display, address=address, street=street, house=house,
                 neighborhood=neighborhood, building=building, business=area,
                 pois=_nearby(_rows(geo.get("pois"))), roads=_nearby(_rows(geo.get("roads"))),
                 areas=_nearby(_rows(geo.get("aois"))))
    return place


def normalize_photon(payload, lat, lon):
    rows = []
    for f in _rows(payload.get("features")):
        coords = _obj(f.get("geometry")).get("coordinates")
        props = _obj(f.get("properties"))
        if not isinstance(coords, list) or len(coords) != 2 or not props:
            continue
        try:
            x, y = map(float, coords)
        except (TypeError, ValueError, OverflowError):
            continue
        if not (-180 <= x <= 180 and -90 <= y <= 90):
            continue
        h = (math.sin(math.radians(y-lat)/2)**2 +
             math.cos(math.radians(lat))*math.cos(math.radians(y))*math.sin(math.radians(x-lon)/2)**2)
        dist = 12742000 * math.asin(math.sqrt(min(1, h)))
        if dist <= 500:
            rows.append((dist, props))
    if not rows:
        raise GeocodeError("500 米内没有可供参考的 OpenStreetMap 地点")
    rows.sort(key=lambda row: row[0])
    nearest = rows[0][1]
    place = {k: _clean_text(nearest.get(v)) for k, v in (
        ("country", "country"), ("province", "state"), ("city", "city"), ("district", "district"),
        ("street", "street"), ("house", "housenumber"))}
    label = _unique(*place.values(), _clean_text(nearest.get("name")))
    if not label:
        raise GeocodeError("没有可显示的附近地名")
    place.update(provider="Photon / © OpenStreetMap contributors", display="附近 · " + label,
                 pois=_nearby([{"name": p.get("name"), "distance": d} for d, p in rows]))
    return place


class ReverseGeocoder:
    """New detail records are keyed by provider and six-decimal WGS-84 coordinates."""

    MIN_INTERVAL = 0.3

    def __init__(self, cache_path=None, *, amap_key=None, bdc_key=None):
        self.amap_key = (amap_key if amap_key is not None else os.getenv("PHOTO_MAP_AMAP_KEY", "")).strip()
        self.bdc_key = (bdc_key if bdc_key is not None else os.getenv("PHOTO_MAP_BDC_KEY", "")).strip()
        self._photon_next = 0.0
        self._converted = {}
        self._cache_path = Path(cache_path) if cache_path else (APP_DIR / "cache" / "geocode-cache.json")
        self._lock = threading.RLock()
        self._hits = 0
        self._misses = 0
        self._writes = 0
        self._errors = 0
        self._inflight = {}
        self._gate = threading.Semaphore(2)
        self._pace_lock = threading.Lock()
        self._next_slot = 0.0
        self._places = {}
        self._load_cache()

    def services(self):
        return {"amap": bool(self.amap_key), "bdc": bool(self.bdc_key)}

    def set_amap_key(self, key):
        with self._lock:
            self.amap_key = key
            self._converted.clear()

    def _load_cache(self):
        try:
            raw = json.loads(self._cache_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("places"), dict):
                for key, value in raw["places"].items():
                    if not isinstance(value, dict) or not _clean_text(value.get("display")):
                        continue
                    if not all(isinstance(value.get(field, []), list) and
                               all(isinstance(p, dict) and _clean_text(p.get("name")) for p in value.get(field, []))
                               for field in ("areas", "roads", "pois")):
                        continue
                    self._places[key] = value
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            self._errors += 1

    def _save_cache_locked(self):
        try:
            self._cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._cache_path.with_name(self._cache_path.name + ".tmp")
            tmp.write_text(json.dumps({"version": 2, "places": self._places}, ensure_ascii=False, indent=1),
                           encoding="utf-8")
            os.replace(tmp, self._cache_path)
            return True
        except OSError:
            self._errors += 1
            return False  # read-only installs still work with the in-memory cache

    @staticmethod
    def cache_key(lat, lon):
        return "%.4f,%.4f" % (round(float(lat), 4), round(float(lon), 4))

    def _pace(self):
        with self._pace_lock:
            now = time.monotonic()
            slot = max(now, self._next_slot)
            self._next_slot = slot + self.MIN_INTERVAL
        delay = slot - time.monotonic()
        if delay > 0:
            time.sleep(delay)

    def _request(self, endpoint, params, image=False):
        request = urllib.request.Request(endpoint + "?" + urlencode(params),
                                         headers={"User-Agent": "PhotoAtlasLocal/2.0"})
        try:
            with self._gate:
                self._pace()
                with urllib.request.urlopen(request, timeout=8) as response:
                    data = response.read(4 * 1024 * 1024 + 1)
            if len(data) > 4 * 1024 * 1024:
                raise GeocodeError("地图服务响应过大")
            if image and data.startswith((bytes.fromhex("89504e47"), bytes.fromhex("ffd8ff"))):
                return data
            payload = json.loads(data)
            if not isinstance(payload, dict):
                raise GeocodeError("地图服务返回格式异常")
            if endpoint.startswith(AMAP) and (image or str(payload.get("status")) != "1"):
                code = str(payload.get("infocode", ""))
                raise GeocodeError("高德查询失败，请检查 Key、权限和额度" +
                                   ("（" + code + "）" if re.fullmatch(r"[0-9]{5}", code) else ""))
            return payload
        except (OSError, ValueError, OverflowError, RecursionError, http.client.HTTPException):
            # URLs in HTTP exceptions can contain both coordinates and credentials.
            raise GeocodeError("无法获得地图数据，请检查网络和服务配置") from None

    def _convert(self, lat, lon):
        if not self.amap_key:
            raise GeocodeError("请先设置高德 Web 服务 Key")
        point = "%.6f,%.6f" % (lon, lat)
        with self._lock:
            if point in self._converted:
                return self._converted[point]
        result = self._request(AMAP + "assistant/coordinate/convert", {
            "locations": point, "coordsys": "gps", "key": self.amap_key})
        try:
            x, y = map(float, _clean_text(result.get("locations")).split(","))
            if -180 <= x <= 180 and -90 <= y <= 90 and abs(x-lon) < 0.05 and abs(y-lat) < 0.05:
                converted = "%.6f,%.6f" % (x, y)
                with self._lock:
                    if len(self._converted) >= 4096:
                        self._converted.clear()
                    self._converted[point] = converted
                return converted
        except ValueError:
            pass
        raise GeocodeError("高德坐标转换失败")

    def amap_map(self, lat, lon, zoom, dx=0, dy=0, width=880, height=560):
        if zoom not in range(3, 18):
            raise GeocodeError("高德地图缩放范围为 3 至 17 级")
        location = self._convert(lat, lon)
        # Pan only the viewport in projected AMap pixels. The marker stays at the converted GPS point.
        x, y = map(float, location.split(","))
        scale = 256 * 2 ** zoom
        if abs(y) > 85 or max(abs(dx), abs(dy)) > scale:
            raise GeocodeError("已超出街区图的显示范围")
        x += dx * 360 / scale
        y = math.degrees(math.atan(math.sinh(math.asinh(math.tan(math.radians(y))) - dy*2*math.pi/scale)))
        if abs(x) > 180 or abs(y) > 85:
            raise GeocodeError("已超出街区图的显示范围")
        return self._request(AMAP + "staticmap", {"location": "%.6f,%.6f" % (x, y), "zoom": zoom,
                             "size": "%d*%d" % (width, height), "key": self.amap_key,
                             "markers": "mid,,A:" + location}, image=True)

    def _download(self, lat, lon):
        if not self.bdc_key:
            raise GeocodeError("尚未配置全球地名服务")
        payload = self._request("https://api-bdc.net/data/reverse-geocode", {
            "latitude": "%.6f" % lat, "longitude": "%.6f" % lon,
            "localityLanguage": "zh-Hans", "key": self.bdc_key})
        return normalize_place(payload)

    def _fetch(self, lat, lon, source):
        if source == "amap":
            location = self._convert(lat, lon)
            return normalize_amap(self._request(AMAP + "geocode/regeo", {
                "location": location, "extensions": "all", "radius": 500, "key": self.amap_key}))
        if source == "photon":
            with self._lock:
                now = time.monotonic()
                if self._photon_next > now:
                    raise GeocodeError("公共查询仅供偶尔单张使用，请稍后再试")
                self._photon_next = now + 3
            payload = self._request("https://photon.komoot.io/reverse",
                                    {"lat": "%.6f" % lat, "lon": "%.6f" % lon, "limit": 8, "radius": 0.5})
            return normalize_photon(payload, lat, lon)
        if source == "bdc":
            return self._download(lat, lon)
        raise GeocodeError("不支持的地名服务")

    def _key(self, lat, lon, source):
        if source == "bdc":
            return self.cache_key(lat, lon)  # administrative names, including legacy records
        return "%s:%.6f,%.6f" % (source, lat, lon)

    def cached(self, lat, lon):
        with self._lock:
            for source in ("amap", "photon", "bdc"):
                value = self._places.get(self._key(lat, lon, source))
                if value:
                    self._hits += 1
                    return dict(value, source=source)
        return None

    def lookup(self, lat, lon, source="bdc"):
        key = self._key(lat, lon, source)
        with self._lock:
            cached = self._places.get(key)
            if cached:
                self._hits += 1
                return dict(cached)
            event = self._inflight.get(key)
            if event is None:
                event = self._inflight[key] = threading.Event()
                leader = True
            else:
                leader = False
        if not leader:
            event.wait(timeout=25)
            with self._lock:
                if key in self._places:
                    self._hits += 1
                    return dict(self._places[key])
            raise GeocodeError("地区解析服务暂时不可用，请稍后重试")
        try:
            place = self._fetch(lat, lon, source)
            place["fetched_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
            with self._lock:
                self._places[key] = place
                if self._save_cache_locked():
                    self._writes += 1
            return dict(place)
        except Exception:
            with self._lock:
                self._errors += 1
            raise
        finally:
            with self._lock:
                self._misses += 1
                self._inflight.pop(key, None)
                event.set()

    def stats(self):
        with self._lock:
            try:
                size_bytes = self._cache_path.stat().st_size
            except OSError:
                size_bytes = 0
            return {
                "ok": True,
                "kind": "reverse-geocode",
                "path": str(self._cache_path),
                "entries": len(self._places),
                "bytes": size_bytes,
                "hits": self._hits,
                "misses": self._misses,
                "writes": self._writes,
                "errors": self._errors,
            }
