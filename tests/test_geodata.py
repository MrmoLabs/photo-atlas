"""Metadata, providers, cache boundaries and local HTTP endpoints. No external requests."""
import csv
import io
import json
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import photo_map as atlas
from geodata import GeocodeError, ReverseGeocoder, normalize_amap, normalize_photon
from PIL import Image, ExifTags
from PIL.TiffImagePlugin import IFDRational as Rational


SAMPLE = {
    "status": "1",
    "regeocode": {
        "formatted_address": "上海市黄浦区示范路1号",
        "addressComponent": {
            "province": "上海市", "city": [], "district": "黄浦区", "township": "测试街道",
            "streetNumber": {"street": "示范路", "number": "1号"},
            "neighborhood": {"name": "小区"}, "businessAreas": [{"name": "商圈"}], "building": [],
        },
        "pois": [{"name": "图书馆", "distance": "35"}, {"name": "花园", "distance": "12"},
                 {"name": "花园", "distance": "50"}, {"name": "大楼", "distance": []}],
        "aois": [{"name": "公共区域", "distance": "0"}],
        "roads": [{"name": "示范路", "distance": "3"}],
    },
}


def make_photo(path):
    exif = Image.Exif()
    exif[272] = "iPhone"
    gps = exif.get_ifd(ExifTags.IFD.GPSInfo)
    gps.update({1: "N", 2: (Rational(31), Rational(0), Rational(0)),
                3: "E", 4: (Rational(121), Rational(0), Rational(0)),
                7: (Rational(11), Rational(12), Rational(13)), 29: "2024:02:29",
                12: "M", 13: Rational(10), 16: "T", 17: Rational(0),
                18: "WGS-84", 31: Rational(73, 10)})
    Image.new("RGB", (16, 16)).save(path, exif=exif)


class MetadataTests(unittest.TestCase):
    def test_iphone_exif_and_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = folder / "含方向.jpg"
            make_photo(path)
            db = atlas.PhotoHistoryCache(folder / "history.sqlite3")
            try:
                for expected_hit in (False, True):
                    r = atlas.inspect_image(path, folder, db)
                    self.assertEqual(r["_history_hit"], expected_hit)
                    self.assertEqual((r["lat"], r["lon"]), (31, 121))
                    self.assertEqual(r["accuracy_m"], 7.3)
                    self.assertEqual(r["gps_utc"], "2024-02-29 11:12:13 UTC")
                    self.assertEqual(r["speed_kmh"], 16.09)
                    self.assertEqual((r["direction"], r["direction_ref"]), (0, "T"))
                    self.assertNotIn("gps_warning", r)
            finally:
                db.close()

    def test_legacy_rows_are_reparsed_individually(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "old.jpg"
            make_photo(path)
            db = atlas.PhotoHistoryCache(root / "db.sqlite3")
            try:
                for name in (str(path), "other"):
                    db._conn.execute("INSERT INTO photo_history VALUES (?,?,?,?,?,?)",
                                     (name, path.stat().st_size, path.stat().st_mtime_ns, "no_gps",
                                      json.dumps({"status": "no_gps"}), time.time()))
                db._conn.commit()
                result = atlas.inspect_image(path, root, db)
                self.assertFalse(result["_history_hit"])
                self.assertEqual(result["accuracy_m"], 7.3)
                db.flush()
                self.assertEqual(db.stats()["entries"], 2)
                self.assertTrue(atlas.inspect_image(path, root, db)["_history_hit"])
            finally:
                db.close()

    def test_invalid_refs_and_dms(self):
        for ref in (None, "K", "W", "Nonsense"):
            self.assertIsNone(atlas._gps_degrees({1: ref, 2: (31, 0, 1)}, 2, 1))
        self.assertIsNone(atlas._gps_degrees({3: "N", 4: (20, 30, 0)}, 4, 3))
        self.assertIsNone(atlas._gps_degrees({3: "E", 4: (20, 60, 0)}, 4, 3))
        self.assertEqual(atlas._gps_degrees({3: b"W", 4: (122, 30, 0)}, 4, 3), -122.5)
        self.assertEqual(atlas._gps_degrees({1: "S", 2: (5, 30, 0)}, 2, 1), -5.5)

    def test_date_and_optional_metadata(self):
        notes = {}
        self.assertIsNone(atlas._parse_exif_datetime({36867: "0000:00:00 00:00:00"}, {}, notes))
        self.assertIn("date_warning", notes)
        value = atlas._parse_exif_datetime({36867: "2024:02:31 10:30:00"}, {306: "2024:03:01 10:20:30"}, notes)
        self.assertEqual(value, "2024-03-01 10:20:30")
        self.assertEqual(notes["time_source"], "EXIF 修改时间")
        fields = atlas._gps_details({17: 360, 31: -1, 18: "Tokyo", 7: (90, 5, 1), 29: "2024:01:01"})
        self.assertEqual(set(fields), {"datum", "gps_warning"})
        self.assertEqual(atlas._gps_details({16: "M", 17: 23})["direction_ref"], "M")


class ProviderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "places.json"
        self.geo = ReverseGeocoder(self.path, amap_key="sample-key", bdc_key="")

    def test_fields_sort_and_deduplication(self):
        result = normalize_amap(SAMPLE)
        self.assertEqual(result["city"], "")
        self.assertEqual(result["business"], "商圈")
        self.assertEqual(result["street"], "示范路")
        self.assertEqual(result["areas"][0]["distance_m"], 0)
        self.assertEqual([p["name"] for p in result["pois"]], ["花园", "图书馆", "大楼"])
        with self.assertRaises(GeocodeError):
            normalize_amap({"regeocode": []})

    def test_key_precision_and_legacy_cache(self):
        self.geo._download = lambda *_: {"display": "旧行政区"}
        self.geo.lookup(31, 121)
        with patch.object(self.geo, "_request", side_effect=[
                {"locations": "121.004,31.002"}, SAMPLE, {"locations": "121.00402,31.002"}, SAMPLE]) as fetch:
            self.geo.lookup(31, 121, "amap")
            self.geo.lookup(31, 121.00002, "amap")
            self.assertEqual(fetch.call_count, 4)
            self.assertEqual(fetch.call_args_list[0].args[1]["locations"], "121.000000,31.000000")
            self.assertEqual(fetch.call_args_list[1].args[1]["location"], "121.004000,31.002000")
        self.assertNotIn("sample-key", self.path.read_text("utf8"))
        self.assertFalse(self.path.read_bytes().startswith(bytes.fromhex("efbbbf")))
        reopened = ReverseGeocoder(self.path, amap_key="", bdc_key="")
        self.assertEqual(reopened.cached(31, 121)["street"], "示范路")
        self.assertEqual(reopened.cached(31, 121.00004)["display"], "旧行政区")
        self.assertIsNone(reopened.cached(31, 122))

    def test_failure_cleanup_and_retry(self):
        self.geo._download = lambda *_: {"display": "已恢复"}
        with patch.object(self.geo, "_download", side_effect=GeocodeError("服务失败")):
            with self.assertRaises(GeocodeError):
                self.geo.lookup(30, 110)
            self.assertFalse(self.geo._inflight)
        self.assertEqual(self.geo.lookup(30, 110)["display"], "已恢复")

    def test_amap_map_keeps_marker_fixed(self):
        with patch.object(self.geo, "_request", side_effect=[
                {"locations": "121.004,31.002"}, b"image", b"other"]) as fetch:
            self.geo.amap_map(31, 121, 17)
            self.geo.amap_map(31, 121, 17, 128, 50)
            a, b = [call.args[1] for call in fetch.call_args_list[1:]]
            self.assertEqual(a["markers"], b["markers"])
            self.assertNotEqual(a["location"], b["location"])
        with self.assertRaises(GeocodeError):
            self.geo.amap_map(31, 121, 18)

    def test_photon_only_matches_nearby_features(self):
        payload = {"features": [{"geometry": {"coordinates": [121.0001, 31]}, "properties": {"name": "路口"}},
                                {"geometry": {"coordinates": [100, 40]}, "properties": {"name": "远方"}}]}
        place = normalize_photon(payload, 31, 121)
        self.assertTrue(place["display"].startswith("附近"))
        self.assertEqual(len(place["pois"]), 1)
        with self.assertRaises(GeocodeError):
            normalize_photon(payload, 32, 121)

    def test_disabled_geocoding_and_server_endpoint(self):
        with patch.object(self.geo, "_request") as fetch:
            with self.assertRaises(GeocodeError):
                self.geo.lookup(31, 121)
            fetch.assert_not_called()
            self.geo.bdc_key = "test-key"
            fetch.return_value = {"countryName": "中国", "locality": "测试区"}
            self.assertEqual(self.geo.lookup(31, 121)["district"], "测试区")
            self.assertEqual(fetch.call_args.args[0], "https://api-bdc.net/data/reverse-geocode")
            self.assertEqual(fetch.call_args.args[1]["key"], "test-key")
            self.assertNotIn("test-key", self.path.read_text("utf8"))

    def test_photon_manual_rate_and_offline_hit(self):
        data = {"features": [{"geometry": {"coordinates": [121.0001, 31]}, "properties": {"name": "路口"}}]}
        with patch.object(self.geo, "_request", return_value=data) as fetch:
            first = self.geo.lookup(31, 121, "photon")
            self.assertEqual(self.geo.lookup(31, 121, "photon"), first)
            with self.assertRaises(GeocodeError):
                self.geo.lookup(31, 121.0001, "photon")
            self.assertEqual(fetch.call_count, 1)

    def test_malformed_converter_and_safe_error(self):
        with patch.object(self.geo, "_request", return_value={"locations": "0,0"}):
            with self.assertRaises(GeocodeError):
                self.geo.lookup(31, 121, "amap")
        with patch("urllib.request.urlopen", side_effect=OSError("sample-key")):
            with self.assertRaises(GeocodeError) as e:
                self.geo.lookup(31, 121, "amap")
            self.assertNotIn("sample-key", str(e.exception))

    def test_http_config_privacy_lookup_and_export(self):
        manager = atlas.ScanManager(None, None)
        self.addCleanup(manager.close)
        make_photo(self.path.parent / "gps.jpg")
        exif = Image.Exif()
        exif[306] = "2024:03:01 01:00:00"
        Image.new("RGB", (10, 10)).save(self.path.parent / "empty.jpg", exif=exif)
        manager.start(str(self.path.parent))
        for _ in range(100):
            if manager.status()["state"] == "done":
                break
            time.sleep(.01)
        server = atlas.PhotoMapServer(("127.0.0.1", 0), manager, self.path.parent / "tiles",
                                      prefetch_enabled=False, geocoder=self.geo)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        base = "http://127.0.0.1:%d" % server.server_port

        def post(route, payload, origin=base):
            req = urllib.request.Request(base + "/api/geo/" + route, json.dumps(payload).encode(),
                                         {"Origin": origin, "X-Photo-Atlas": "1", "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=3) as response:
                return json.load(response)

        with self.assertRaises(urllib.error.HTTPError) as error:
            post("config", {"key": ""}, "https://example.org")
        self.assertEqual(error.exception.code, 403)
        self.assertTrue(post("config", {"key": "test-amap-key"})["amap"])
        server.amap_sdk.configure()
        keys = {"key": "fixture-js-key", "code": "fixture-js-code"}
        for route, payload in [("js-config", keys), ("interactive", {})]:
            with self.assertRaises(urllib.error.HTTPError) as error:
                post(route, payload, "https://example.org")
            self.assertEqual(error.exception.code, 403)
        for route, payload in [("js-config", {"key": "no-code"}), ("interactive", {})]:
            with self.assertRaises(urllib.error.HTTPError) as error:
                post(route, payload)
            self.assertEqual(error.exception.code, 400)
        self.assertEqual(post("js-config", keys), {"amap_js": True})
        url = post("interactive", {})["url"]
        self.assertFalse(url.startswith(base + "/"))
        self.assertEqual(url, post("interactive", {})["url"])
        with urllib.request.urlopen(url) as response:
            html = response.read()
            self.assertIn(b"fixture-js-key", html)
            self.assertNotIn(b"fixture-js-code", html)
            self.assertIn(base, response.headers["Content-Security-Policy"])
        with urllib.request.urlopen(base + "/api/status") as response:
            body = response.read()
            self.assertNotIn(b"fixture-js", body)
            self.assertTrue(json.loads(body)["services"]["amap_js"])
        for path in ("api/result", "_AMapService/https://example.org", "_AMapService/v3/../api"):
            with self.assertRaises(urllib.error.HTTPError) as error:
                urllib.request.urlopen(url.replace("map.html", path))
            self.assertEqual(error.exception.code, 404)
        with patch("amap_sdk.urlopen") as fetch:
            upstream = fetch.return_value.__enter__.return_value
            upstream.read.return_value = b'{"status":"1"}'
            upstream.headers.get_content_type.return_value = "application/json"
            route = "_AMapService/v3/assistant/coordinate/convert?key=fixture-js-key&jscode=override"
            with urllib.request.urlopen(url.replace("map.html", route)) as response:
                self.assertEqual(json.load(response)["status"], "1")
            self.assertEqual(fetch.call_args.args[0],
                             "https://restapi.amap.com/v3/assistant/coordinate/convert"
                             "?key=fixture-js-key&jscode=fixture-js-code")
        self.assertFalse(post("js-config", {"key": "", "code": ""})["amap_js"])
        item = {"id": 0, "token": manager.status()["token"], "source": "amap"}
        with self.assertRaises(urllib.error.HTTPError):
            post("query", dict(item, token=-1))
        with patch.object(self.geo, "_request", side_effect=[{"locations": "121.004,31.002"}, SAMPLE]):
            self.assertEqual(post("query", item)["township"], "测试街道")
        with urllib.request.urlopen(base + "/api/result") as response:
            body = response.read()
            self.assertNotIn(b"test-amap-key", body)
            self.assertEqual(json.loads(body)["places"]["0"]["house"], "1号")
        with urllib.request.urlopen(base + "/api/export.csv") as response:
            rows = list(csv.DictReader(io.StringIO(response.read().decode("utf-8-sig"))))
        self.assertEqual(rows[0]["accuracy_m"], "7.3")
        self.assertEqual(rows[0]["street"], "示范路")
        self.assertEqual(rows[1]["date_taken"], "2024-03-01 01:00:00")


if __name__ == "__main__":
    unittest.main()
