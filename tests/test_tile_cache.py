"""Unit tests for the basemap tile proxy cache (no network required).

Run: python -m unittest discover -s tests -p "test_*.py" -v
"""

import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import photo_map


class FakeFetcher:
    def __init__(self, sizes=None, delay=0.0):
        self.sizes = sizes or {"streets": 200, "satellite": 300}
        self.delay = delay
        self.calls = []
        self.lock = threading.Lock()

    def __call__(self, provider, z, x, y):
        with self.lock:
            self.calls.append((provider, z, x, y))
            number = len(self.calls)
        if self.delay:
            time.sleep(self.delay)
        return bytes([number % 250 + 1]) * self.sizes[provider]


class TileCacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="photo-map-tiles-")
        self.root = Path(self.tmp.name)
        self._caches = []

    def tearDown(self):
        for cache in reversed(self._caches):
            cache.close()
        self.tmp.cleanup()

    def new_cache(self, max_bytes, fetcher):
        cache = photo_map.TileCache(self.root, max_bytes=max_bytes, fetcher=fetcher)
        self._caches.append(cache)
        return cache

    def test_miss_then_hit_and_persistent_disk_file(self):
        fetcher = FakeFetcher()
        cache = self.new_cache(1000, fetcher)
        data, ctype, state, etag = cache.get("streets", 1, 0, 0)
        self.assertEqual((len(data), ctype, state), (200, "image/png", "MISS"))
        self.assertTrue(etag.startswith('"tile-'))
        again, _, state2, etag2 = cache.get("streets", 1, 0, 0)
        self.assertEqual((again, state2, etag2), (data, "HIT", etag))
        self.assertEqual(len(fetcher.calls), 1)
        path = self.root / "streets" / "1" / "0" / "0.png"
        self.assertEqual(path.read_bytes(), data)
        stats = cache.stats()
        self.assertEqual((stats["entries"], stats["bytes"], stats["hits"], stats["misses"]), (1, 200, 1, 1))

    def test_quota_never_evicts_existing_tiles_and_reports_full(self):
        fetcher = FakeFetcher()
        cache = self.new_cache(1000, fetcher)
        cache.get("streets", 1, 0, 0)                 # 200 interactive
        cache.get("satellite", 2, 1, 0)               # +300
        cache.get("satellite", 2, 1, 1)               # +300 => 800 / 1000
        data, _, state, _ = cache.get("satellite", 2, 1, 2)  # +300 would exceed hard limit
        self.assertEqual(len(data), 300)
        self.assertEqual(state, "MISS")               # tile still returned to the browser
        stats = cache.stats()
        self.assertEqual((stats["entries"], stats["bytes"], stats["skipped_writes"]), (3, 800, 1))
        self.assertEqual(stats["pressure"], "prefetch_paused")
        self.assertTrue((self.root / "streets/1/0/0.png").exists())
        self.assertFalse((self.root / "satellite/2/1/2.jpg").exists())

        cache.get("streets", 2, 1, 1)                 # +200 => exactly full
        stats = cache.stats()
        self.assertEqual((stats["entries"], stats["bytes"], stats["pressure"]), (4, 1000, "full"))
        self.assertTrue((self.root / "streets/1/0/0.png").exists())  # oldest is not evicted
        self.assertEqual(len(fetcher.calls), 5)

        # Expanding makes room immediately; cached entries survive restart.
        cache.set_limit(2000)
        self.assertEqual(cache.stats()["pressure"], "ok")
        self.assertEqual(cache.get("satellite", 2, 1, 2)[2], "MISS")
        reloaded = self.new_cache(2000, lambda *args: self.fail("network must not be used"))
        self.assertEqual((reloaded.stats()["entries"], reloaded.stats()["bytes"]), (5, 1300))
        self.assertEqual(reloaded.get("satellite", 2, 1, 2)[2], "HIT")

    def test_prefetch_high_water_promotion_and_source_persistence(self):
        fetcher = FakeFetcher()
        cache = self.new_cache(1000, fetcher)
        self.assertEqual(cache.stats()["prefetch_high_water_bytes"], 800)
        for x, y in [(0, 0), (1, 0), (2, 0), (3, 0)]:
            _, _, state, _ = cache.get("streets", 2, x, y, source="prefetch")
            self.assertEqual(state, "MISS")
        stats = cache.stats()
        self.assertEqual((stats["bytes"], stats["prefetch_bytes"], stats["prefetch_entries"]), (800, 800, 4))
        self.assertEqual(stats["pressure"], "prefetch_paused")
        self.assertFalse(cache.prefetch_allowed())
        # Even if called, prefetch refuses to cross the high-water mark.
        _, _, state, _ = cache.get("streets", 2, 0, 1, source="prefetch")
        self.assertEqual(state, "SKIPPED")
        self.assertEqual(cache.stats()["bytes"], 800)

        # An interactive hit promotes the entry and protects its source tag.
        _, _, state, _ = cache.get("streets", 2, 1, 0)
        self.assertEqual(state, "HIT")
        stats = cache.stats()
        self.assertEqual((stats["promotions"], stats["prefetch_bytes"], stats["interactive_bytes"]), (1, 600, 200))
        # Interactive browsing may use the remaining 20% while prefetch stays paused.
        self.assertEqual(cache.get("streets", 2, 0, 1)[2], "MISS")
        stats = cache.stats()
        self.assertEqual((stats["bytes"], stats["interactive_bytes"], stats["prefetch_bytes"]), (1000, 400, 600))
        self.assertEqual(stats["pressure"], "full")

        reloaded = self.new_cache(1000, FakeFetcher())
        rs = reloaded.stats()
        self.assertEqual((rs["entries"], rs["bytes"], rs["prefetch_entries"], rs["interactive_bytes"]), (5, 1000, 3, 400))

    def test_clear_scope_generation_and_recovery(self):
        fetcher = FakeFetcher()
        cache = self.new_cache(1000, fetcher)
        cache.get("streets", 1, 0, 0)                         # interactive 200
        cache.get("streets", 2, 0, 0, source="prefetch")     # prefetch 200
        cache.get("streets", 2, 1, 0, source="prefetch")     # prefetch 200
        result = cache.clear("prefetch")
        self.assertEqual((result["removed_entries"], result["removed_bytes"]), (2, 400))
        stats = cache.stats()
        self.assertEqual((stats["entries"], stats["bytes"], stats["prefetch_entries"], stats["interactive_bytes"]),
                         (1, 200, 0, 200))
        self.assertEqual(cache.get("streets", 1, 0, 0)[2], "HIT")
        self.assertEqual(cache.get("streets", 2, 0, 0, source="prefetch")[2], "MISS")
        result = cache.clear("all")
        self.assertEqual((result["removed_entries"], result["removed_bytes"]), (2, 400))
        self.assertEqual((cache.stats()["entries"], cache.stats()["bytes"]), (0, 0))
        self.assertEqual(cache.get("streets", 1, 0, 0)[2], "MISS")
        with self.assertRaises(ValueError):
            cache.clear("interactive")

    def test_coalesces_concurrent_requests_for_same_tile(self):
        fetcher = FakeFetcher(delay=0.12)
        cache = self.new_cache(10000, fetcher)
        states = []
        lock = threading.Lock()

        def request():
            state = cache.get("streets", 1, 0, 0)[2]
            with lock:
                states.append(state)

        threads = [threading.Thread(target=request) for _ in range(10)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(len(fetcher.calls), 1)
        self.assertEqual((states.count("MISS"), states.count("HIT")), (1, 9))

    def test_esri_layers_share_connection_until_close(self):
        cache = self.new_cache(0, None)
        with patch("urllib.request.getproxies", return_value={}), patch("http.client.HTTPSConnection") as factory:
            conn = factory.return_value
            response = conn.getresponse.return_value.__enter__.return_value
            response.status = 200
            response.will_close = False
            response.headers.get_content_type.return_value = "image/png"
            response.read.return_value = b"image"
            for layer in ("satellite", "roads", "labels"):
                self.assertEqual(cache.get(layer, 2, 1, 1)[0], b"image")
            factory.assert_called_once_with("server.arcgisonline.com", timeout=10)
            self.assertEqual(conn.request.call_count, 3)
            conn.close.assert_not_called()
            cache.close()
            conn.close.assert_called_once()

    def test_proxy_and_stale_connection_fallback(self):
        cache = self.new_cache(0, None)
        response = MagicMock()
        response.headers.get_content_type.return_value = "image/png"
        response.read.return_value = b"proxy"
        with patch("urllib.request.urlopen") as fetch, patch("http.client.HTTPSConnection") as factory:
            fetch.return_value.__enter__.return_value = response
            with patch("urllib.request.getproxies", return_value={"https": "http://localhost"}):
                self.assertEqual(cache.get("roads", 3, 4, 2)[0], b"proxy")
                factory.assert_not_called()
            with patch("urllib.request.getproxies", return_value={}):
                factory.return_value.request.side_effect = ConnectionResetError()
                self.assertEqual(cache.get("satellite", 3, 4, 2)[0], b"proxy")
                factory.return_value.close.assert_called_once()
            self.assertEqual(fetch.call_count, 2)

    def test_rejects_unknown_provider_and_invalid_coordinates(self):
        cache = self.new_cache(1000, FakeFetcher())
        for args in [("evil", 1, 0, 0), ("streets", 19, 0, 0), ("streets", 1, 2, 0), ("streets", 1, 0, -1)]:
            with self.assertRaises(ValueError):
                cache.get(*args)
        self.assertEqual(cache.stats()["entries"], 0)

    def test_upstream_failure_is_counted_and_not_cached(self):
        def fail(*args):
            raise photo_map.TileFetchError("模拟上游失败")

        cache = self.new_cache(1000, fail)
        for _ in range(2):
            with self.assertRaises(photo_map.TileFetchError):
                cache.get("streets", 1, 0, 0)
        stats = cache.stats()
        self.assertEqual((stats["entries"], stats["errors"], stats["misses"]), (0, 2, 0))

    def test_zero_limit_disables_disk_cache_without_removing_files(self):
        existing = self.root / "streets" / "1" / "0" / "0.png"
        existing.parent.mkdir(parents=True)
        existing.write_bytes(b"old")
        fetcher = FakeFetcher()
        cache = self.new_cache(0, fetcher)
        self.assertEqual(len(cache.get("streets", 1, 0, 0)[0]), 200)
        self.assertEqual(len(cache.get("streets", 1, 0, 0)[0]), 200)
        self.assertEqual(len(fetcher.calls), 2)
        self.assertEqual(existing.read_bytes(), b"old")
        stats = cache.stats()
        self.assertEqual((stats["entries"], stats["bytes"], stats["misses"]), (0, 0, 2))


if __name__ == "__main__":
    unittest.main()
