"""Unit tests for the basemap tile proxy cache (no network required).

Run: python -m unittest discover -s tests -p "test_*.py" -v
"""

import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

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

    def tearDown(self):
        self.tmp.cleanup()

    def test_miss_then_hit_and_persistent_disk_file(self):
        fetcher = FakeFetcher()
        cache = photo_map.TileCache(self.root, max_bytes=1000, fetcher=fetcher)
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

    def test_lru_eviction_and_reload_index(self):
        fetcher = FakeFetcher()
        cache = photo_map.TileCache(self.root, max_bytes=1000, fetcher=fetcher)
        cache.get("streets", 1, 0, 0)                 # 200
        for y in range(3):
            cache.get("satellite", 2, 1, y)          # +900 => evicts streets
        self.assertFalse((self.root / "streets/1/0/0.png").exists())
        self.assertEqual(cache.stats()["bytes"], 900)
        cache.get("satellite", 2, 1, 0)               # touch: y=1 becomes least recent
        fetcher.sizes["streets"] = 260
        cache.get("streets", 2, 1, 1)                 # +260 => evicts satellite y=1
        self.assertFalse((self.root / "satellite/2/1/1.jpg").exists())
        self.assertTrue((self.root / "satellite/2/1/0.jpg").exists())
        self.assertEqual(cache.stats()["bytes"], 860)
        reloaded = photo_map.TileCache(self.root, max_bytes=1000,
                                       fetcher=lambda *args: self.fail("network must not be used"))
        self.assertEqual((reloaded.stats()["entries"], reloaded.stats()["bytes"]), (3, 860))
        self.assertEqual(reloaded.get("satellite", 2, 1, 0)[2], "HIT")

    def test_coalesces_concurrent_requests_for_same_tile(self):
        fetcher = FakeFetcher(delay=0.12)
        cache = photo_map.TileCache(self.root, max_bytes=10000, fetcher=fetcher)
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

    def test_rejects_unknown_provider_and_invalid_coordinates(self):
        cache = photo_map.TileCache(self.root, max_bytes=1000, fetcher=FakeFetcher())
        for args in [("evil", 1, 0, 0), ("streets", 19, 0, 0), ("streets", 1, 2, 0), ("streets", 1, 0, -1)]:
            with self.assertRaises(ValueError):
                cache.get(*args)
        self.assertEqual(cache.stats()["entries"], 0)

    def test_upstream_failure_is_counted_and_not_cached(self):
        def fail(*args):
            raise photo_map.TileFetchError("模拟上游失败")

        cache = photo_map.TileCache(self.root, max_bytes=1000, fetcher=fail)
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
        cache = photo_map.TileCache(self.root, max_bytes=0, fetcher=fetcher)
        self.assertEqual(len(cache.get("streets", 1, 0, 0)[0]), 200)
        self.assertEqual(len(cache.get("streets", 1, 0, 0)[0]), 200)
        self.assertEqual(len(fetcher.calls), 2)
        self.assertEqual(existing.read_bytes(), b"old")
        stats = cache.stats()
        self.assertEqual((stats["entries"], stats["bytes"], stats["misses"]), (0, 0, 2))


if __name__ == "__main__":
    unittest.main()
