"""Tests for persistent resolved-place cache and cache defaults (no network)."""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import photo_map


def fake_download(self, lat, lon):
    return photo_map.normalize_place({
        "countryCode": "CN",
        "countryName": "中国",
        "principalSubdivision": "上海市",
        "city": "上海市",
        "locality": "浦东新区",
    })


class ResolvedPlaceCacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="place-cache-test-")
        self.path = Path(self.tmp.name) / "cache" / "geocode-cache.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_located_place_is_written_reused_and_reloaded(self):
        calls = []
        cache = photo_map.ReverseGeocoder(self.path)

        def download(lat, lon):
            calls.append((lat, lon))
            return fake_download(cache, lat, lon)

        cache._download = download
        first = cache.lookup(31.2397, 121.4906)
        self.assertEqual(first["display"], "中国 · 上海市 · 浦东新区")
        self.assertEqual(first["provider"], "BigDataCloud")
        self.assertTrue(first["fetched_at"])
        self.assertEqual(len(calls), 1)
        self.assertTrue(self.path.is_file())
        stats = cache.stats()
        self.assertEqual((stats["entries"], stats["hits"], stats["misses"], stats["writes"], stats["errors"]),
                         (1, 0, 1, 1, 0))
        self.assertGreater(stats["bytes"], 0)
        # Coordinates in the same ~11 m cell are served from memory, no request.
        again = cache.lookup(31.239704, 121.49058)
        self.assertEqual(again["display"], first["display"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(cache.stats()["hits"], 1)

        # A fresh server instance reloads the resolved landmark from disk.
        reopened = photo_map.ReverseGeocoder(self.path)
        reopened._download = lambda *_: self.fail("reloaded landmark must not call the network")
        restored = reopened.lookup(31.2397, 121.4906)
        self.assertEqual(restored["display"], "中国 · 上海市 · 浦东新区")
        self.assertEqual(restored["country"], "中国")
        self.assertEqual(restored["district"], "浦东新区")
        self.assertEqual(restored["fetched_at"], first["fetched_at"])
        stats = reopened.stats()
        self.assertEqual((stats["entries"], stats["hits"], stats["misses"], stats["writes"], stats["errors"]),
                         (1, 1, 0, 0, 0))
        # A different coordinate cell is a miss and is appended to the same file.
        reopened._download = lambda lat, lon: fake_download(reopened, lat, lon)
        other = reopened.lookup(39.9042, 116.4074)
        self.assertTrue(other["display"])
        self.assertEqual(reopened.stats()["entries"], 2)
        self.assertEqual(reopened.stats()["misses"], 1)
        self.assertEqual(reopened.stats()["writes"], 1)

    def test_failed_lookup_is_not_cached_and_corrupt_file_is_tolerated(self):
        cache = photo_map.ReverseGeocoder(self.path)

        def fail(*_):
            raise photo_map.GeocodeError("模拟服务不可用")

        cache._download = fail
        with self.assertRaises(photo_map.GeocodeError):
            cache.lookup(31.2397, 121.4906)
        stats = cache.stats()
        self.assertEqual((stats["entries"], stats["hits"], stats["misses"], stats["writes"], stats["errors"]),
                         (0, 0, 1, 0, 1))
        self.assertFalse(self.path.exists())

        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text("{broken json", encoding="utf-8")
        recovered = photo_map.ReverseGeocoder(self.path)
        self.assertEqual(recovered.stats()["errors"], 1)
        self.assertEqual(recovered.stats()["entries"], 0)
        recovered._download = lambda *_: fake_download(recovered, 0, 0)
        place = recovered.lookup(31.2397, 121.4906)
        self.assertEqual(place["district"], "浦东新区")
        self.assertGreaterEqual(recovered.stats()["errors"], 1)
        self.assertEqual(recovered.stats()["entries"], 1)
        self.assertEqual(photo_map.ReverseGeocoder(self.path).stats()["entries"], 1)


class CacheDefaultTests(unittest.TestCase):
    def test_render_disk_cache_default_is_two_gibibytes(self):
        self.assertEqual(photo_map.RENDER_DISK_CACHE_MB, 2048)
        self.assertEqual(photo_map.RENDER_DISK_CACHE_MB * 1024 * 1024, 2 * 1024 ** 3)


if __name__ == "__main__":
    unittest.main()
