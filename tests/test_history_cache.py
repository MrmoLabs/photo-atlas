"""Tests for persistent photo metadata history and rendered-image disk cache.

No external network or user photos are used; only the bundled synthetic demo.
Run: python -m unittest discover -s tests -p "test_*.py" -v
"""

import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import photo_map

DEMO = ROOT / "demo_photos"
DEMO_REGIONAL = DEMO / "2024" / "春·江南"
SAMPLE_LOCATED = DEMO_REGIONAL / "上海·外滩的黄昏.jpg"


def wait_scan(manager, timeout=15):
    deadline = time.time() + timeout
    while time.time() < deadline:
        state = manager.status()
        if state.get("state") in ("done", "cancelled", "error"):
            return state
        time.sleep(0.02)
    raise AssertionError("scan did not finish in time")


class PhotoHistoryCacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="photo-history-test-")
        self.root = Path(self.tmp.name)
        self.photos = self.root / "photos"
        self.photos.mkdir()
        self.sample = self.photos / "外滩.jpg"
        shutil.copyfile(SAMPLE_LOCATED, self.sample)
        self.db = self.root / "cache" / "photo-history.sqlite3"

    def tearDown(self):
        self.tmp.cleanup()

    def test_located_metadata_hit_survives_restart_and_mtime_invalidates(self):
        cache = photo_map.PhotoHistoryCache(self.db)
        first = photo_map.inspect_image(self.sample, self.photos, cache)
        self.assertEqual(first["status"], "located")
        self.assertFalse(first["_history_hit"])
        self.assertEqual(cache.stats()["entries"], 0)  # still in write batch
        cache.flush()
        stats = cache.stats()
        self.assertEqual((stats["entries"], stats["hits"], stats["misses"], stats["writes"]), (1, 0, 1, 1))
        second = photo_map.inspect_image(self.sample, self.photos, cache)
        self.assertTrue(second["_history_hit"])
        self.assertEqual(cache.stats()["hits"], 1)
        for key in ("status", "lat", "lon", "altitude", "date_taken", "camera", "detail", "size", "rel"):
            self.assertEqual(first.get(key), second.get(key), key)
        cache.close()

        # New process-like instance reloads SQLite and reuses the same entry.
        reopened = photo_map.PhotoHistoryCache(self.db)
        third = photo_map.inspect_image(self.sample, self.photos, reopened)
        self.assertTrue(third["_history_hit"])
        self.assertEqual(third["lat"], first["lat"])
        self.assertEqual(reopened.stats()["hits"], 1)
        # Changing only mtime must invalidate, even when the path and size match.
        stat = self.sample.stat()
        os.utime(self.sample, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
        changed = photo_map.inspect_image(self.sample, self.photos, reopened)
        self.assertFalse(changed["_history_hit"])
        reopened.flush()
        stats = reopened.stats()
        self.assertEqual((stats["entries"], stats["hits"], stats["misses"], stats["writes"]), (1, 1, 1, 1))
        self.assertEqual(reopened.stats()["entries"], 1)  # updated in place, no duplicate path
        reopened.close()

    def test_no_gps_result_is_cached_but_read_error_is_retried(self):
        cache = photo_map.PhotoHistoryCache(self.db)
        no_gps = photo_map.inspect_image(DEMO / "杂项" / "有相机信息但没有GPS.jpeg", DEMO / "杂项", cache)
        self.assertEqual(no_gps["status"], "no_gps")
        self.assertFalse(no_gps["_history_hit"])
        again = photo_map.inspect_image(DEMO / "杂项" / "有相机信息但没有GPS.jpeg", DEMO / "杂项", cache)
        self.assertEqual(again["status"], "no_gps")
        self.assertTrue(again["_history_hit"])
        self.assertEqual((cache.stats()["entries"], cache.stats()["pending"]), (0, 1))

        bad = self.photos / "broken.jpg"
        bad.write_bytes(b"this is not an image")
        for _ in range(2):
            record = photo_map.inspect_image(bad, self.photos, cache)
            self.assertEqual(record["status"], "error")
            self.assertFalse(record["_history_hit"])
        cache.flush()
        stats = cache.stats()
        self.assertEqual((stats["entries"], stats["hits"]), (1, 1))
        self.assertEqual(stats["misses"], 3)
        cache.close()

    def test_corrupt_database_is_quarantined_and_recreated(self):
        self.db.parent.mkdir(parents=True)
        self.db.write_bytes(b"not a sqlite database" * 20)
        cache = photo_map.PhotoHistoryCache(self.db)
        stats = cache.stats()
        self.assertTrue(stats["ok"])
        self.assertGreaterEqual(stats["errors"], 1)
        self.assertEqual(stats["entries"], 0)
        self.assertTrue((self.db.parent / (self.db.name + ".corrupt")).exists())
        record = photo_map.inspect_image(self.sample, self.photos, cache)
        self.assertEqual(record["status"], "located")
        cache.close()


class RenderedImageDiskCacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="render-cache-test-")
        self.root = Path(self.tmp.name)
        self.photo = self.root / "original-private-name.jpg"
        shutil.copyfile(SAMPLE_LOCATED, self.photo)
        self.stat = self.photo.stat()

    def tearDown(self):
        self.tmp.cleanup()

    def test_put_hit_reload_and_hashed_filename(self):
        cache_dir = self.root / "renders"
        cache = photo_map.RenderedImageDiskCache(cache_dir, 100000)
        self.assertIsNone(cache.get(self.photo, self.stat, "thumb"))
        data = b"\xff\xd8" + b"rendered" * 400 + b"\xff\xd9"
        cache.put(self.photo, self.stat, "thumb", data)
        self.assertEqual(cache.get(self.photo, self.stat, "thumb"), data)
        stats = cache.stats()
        self.assertEqual((stats["entries"], stats["bytes"], stats["misses"], stats["hits"], stats["writes"]),
                         (1, len(data), 1, 1, 1))
        files = list(cache_dir.rglob("*.jpg"))
        self.assertEqual(len(files), 1)
        self.assertNotIn("original-private-name", str(files[0]))
        self.assertEqual(len(files[0].stem), 64)
        # A new instance recovers the disk entry without rendering again.
        reopened = photo_map.RenderedImageDiskCache(cache_dir, 100000)
        self.assertEqual(reopened.get(self.photo, self.stat, "thumb"), data)
        self.assertEqual((reopened.stats()["hits"], reopened.stats()["misses"]), (1, 0))

    def test_kind_mtime_and_size_are_part_of_the_key(self):
        cache = photo_map.RenderedImageDiskCache(self.root / "renders", 100000)
        cache.put(self.photo, self.stat, "thumb", b"thumb-bytes")
        self.assertIsNone(cache.get(self.photo, self.stat, "preview"))
        self.assertIsNone(cache.get(self.photo, SimpleNamespace(st_mtime_ns=self.stat.st_mtime_ns + 1,
                                                              st_size=self.stat.st_size), "thumb"))
        self.assertIsNone(cache.get(self.photo, SimpleNamespace(st_mtime_ns=self.stat.st_mtime_ns,
                                                              st_size=self.stat.st_size + 1), "thumb"))
        self.assertEqual(cache.get(self.photo, self.stat, "thumb"), b"thumb-bytes")

    def test_lru_evicts_least_recently_used_and_zero_disables_disk(self):
        cache = photo_map.RenderedImageDiskCache(self.root / "renders", max_bytes=8)
        fake = SimpleNamespace(st_mtime_ns=1, st_size=1)
        cache.put("a.jpg", fake, "thumb", b"AAAA")
        cache.put("b.jpg", fake, "thumb", b"BBBB")
        self.assertEqual(cache.get("a.jpg", fake, "thumb"), b"AAAA")  # A recent, B least recent
        cache.put("c.jpg", fake, "thumb", b"CCCC")
        stats = cache.stats()
        self.assertEqual((stats["entries"], stats["bytes"]), (2, 8))
        self.assertIsNone(cache.get("b.jpg", fake, "thumb"))
        self.assertEqual(cache.get("a.jpg", fake, "thumb"), b"AAAA")
        self.assertEqual(cache.get("c.jpg", fake, "thumb"), b"CCCC")
        disabled = photo_map.RenderedImageDiskCache(self.root / "disabled", max_bytes=0)
        disabled.put("z.jpg", fake, "preview", b"ZZZZ")
        self.assertIsNone(disabled.get("z.jpg", fake, "preview"))
        self.assertFalse((self.root / "disabled").exists())


class ScanManagerHistoryIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="manager-history-test-")
        self.root = Path(self.tmp.name)
        self.history_path = self.root / "cache" / "photo-history.sqlite3"
        self.render_path = self.root / "cache" / "renders"

    def tearDown(self):
        self.tmp.cleanup()

    def new_manager(self):
        history = photo_map.PhotoHistoryCache(self.history_path)
        renders = photo_map.RenderedImageDiskCache(self.render_path, 64 * 1024 * 1024)
        return photo_map.ScanManager(history_cache=history, render_cache=renders)

    def test_rescan_and_thumbnails_reuse_disk_across_manager_restart(self):
        first = self.new_manager()
        first.start(str(DEMO))
        state = wait_scan(first)
        self.assertEqual(state["state"], "done")
        # Whole synthetic demo: 26 images -> 18 located + 4 no_gps + 2 invalid_gps + 2 errors.
        # The 24 successful inspections are cached; the 2 unreadable files are retried.
        self.assertEqual((state["processed"], state["located"], state["errors"]), (26, 18, 2))
        self.assertEqual((state["cache_hits"], state["cache_misses"]), (0, 26))
        self.assertEqual(first.cache_stats()["history"]["entries"], 24)
        token = state["token"]
        thumb1 = first.image_bytes(token, 0, "thumb")
        self.assertTrue(thumb1.startswith(b"\xff\xd8"))
        render_stats = first.cache_stats()["renders"]
        self.assertEqual((render_stats["hits"], render_stats["misses"], render_stats["writes"]), (0, 1, 1))
        # Second request in the same process is served by the in-memory layer.
        self.assertEqual(first.image_bytes(token, 0, "thumb"), thumb1)
        self.assertEqual(first.cache_stats()["renders"]["hits"], 0)
        first.close()

        second = self.new_manager()
        second.start(str(DEMO))
        state2 = wait_scan(second)
        self.assertEqual(state2["state"], "done")
        self.assertEqual((state2["processed"], state2["located"], state2["errors"]), (26, 18, 2))
        self.assertEqual((state2["cache_hits"], state2["cache_misses"]), (24, 2))
        history2 = second.cache_stats()["history"]
        self.assertEqual((history2["entries"], history2["hits"], history2["writes"]), (24, 24, 0))
        thumb2 = second.image_bytes(state2["token"], 0, "thumb")
        self.assertEqual(thumb2, thumb1)
        renders2 = second.cache_stats()["renders"]
        self.assertEqual((renders2["entries"], renders2["hits"], renders2["misses"], renders2["writes"]),
                         (1, 1, 0, 0))
        second.close()


if __name__ == "__main__":
    unittest.main()
