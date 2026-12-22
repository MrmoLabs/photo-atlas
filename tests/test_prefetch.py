"""Unit/integration tests for idle GPS-driven map warming and cache controls."""

import json
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import photo_map


class FakeFetcher:
    def __init__(self, size=200, delay=0.0):
        self.size = size
        self.delay = delay
        self.calls = []
        self.lock = threading.Lock()

    def __call__(self, provider, z, x, y):
        if self.delay:
            time.sleep(self.delay)
        with self.lock:
            self.calls.append((provider, z, x, y))
            number = len(self.calls)
        return bytes([number % 250 + 1]) * self.size


class StubManager:
    def __init__(self, points, token=1, state="done"):
        self.points = list(points)
        self.token = token
        self.state = state

    def status(self):
        return {"token": self.token, "state": self.state}

    def located_points(self, token=None):
        return list(self.points) if token in (None, self.token) else []


def wait_for(predicate, timeout=4.0, interval=0.02):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False


class PrefetchPlannerTests(unittest.TestCase):
    def test_viewport_tiles_are_valid_and_cover_center(self):
        tiles = photo_map.TilePrefetcher.viewport_tiles(31.2397, 121.4906, 9, 1100, 900, padding_tiles=0.5)
        self.assertTrue(tiles)
        self.assertEqual(len(tiles), len(set(tiles)))
        for x, y in tiles:
            self.assertTrue(0 <= x < 1 << 9)
            self.assertTrue(0 <= y < 1 << 9)
        center_x, center_y = photo_map.TilePrefetcher._tile_xy(31.2397, 121.4906, 9)
        self.assertIn((int(center_x), int(center_y)), tiles)
        # Clamping at low zoom and near extreme latitude must not produce invalid tiles.
        for lat, lon in [(89.0, 179.0), (-89.0, -179.0), (0.0, 0.0)]:
            for x, y in photo_map.TilePrefetcher.viewport_tiles(lat, lon, 0, 2000, 2000, padding_tiles=2):
                self.assertEqual((x, y), (0, 0))

    def test_plan_prioritizes_nearest_photo_detail_views_and_deduplicates(self):
        cache = photo_map.TileCache(Path(tempfile.mkdtemp()), 10_000_000, fetcher=FakeFetcher())
        self.addCleanup(cache.close)
        worker = photo_map.TilePrefetcher(cache, StubManager([]), enabled=False)
        near = (31.2397, 121.4906)
        far = (48.8584, 2.2945)
        plan = worker.build_plan([far, near, near, far], near, 3, (1100, 900))
        self.assertTrue(plan)
        self.assertEqual(len(plan), len(set(plan)))
        self.assertTrue(all(provider == "streets" for provider, *_ in plan))
        self.assertTrue(all(provider != "satellite" for provider, *_ in plan))
        near_tiles = {(15, x, y) for x, y in worker.viewport_tiles(*near, 15, 1100, 900, 0.5)}
        far_tiles = {(15, x, y) for x, y in worker.viewport_tiles(*far, 15, 1100, 900, 0.5)}
        self.assertTrue(near_tiles and far_tiles)
        first_near = min(plan.index(("streets", z, x, y)) for z, x, y in near_tiles if ("streets", z, x, y) in plan)
        first_far = min(plan.index(("streets", z, x, y)) for z, x, y in far_tiles if ("streets", z, x, y) in plan)
        self.assertLess(first_near, first_far)
        # The first part also contains a halo around the current overview.
        overview = {("streets", 3, x, y) for x, y in worker.viewport_tiles(*near, 3, 1100, 900, 1.4)}
        self.assertTrue(any(key in overview for key in plan[:len(overview)]))
        cache.clear("all")


class PrefetchWorkerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="photo-prefetch-test-")
        self.root = Path(self.tmp.name)
        self.fetcher = FakeFetcher()
        self.cache = photo_map.TileCache(self.root / "tiles", 10_000_000, fetcher=self.fetcher)
        self.addCleanup(self.cache.close)

    def tearDown(self):
        self.cache.close()
        self.tmp.cleanup()

    def test_waits_pauses_on_interaction_resumes_on_idle_and_resets_on_new_scan(self):
        manager = StubManager([(31.2397, 121.4906), (31.2272, 121.4921)], token=1)
        worker = photo_map.TilePrefetcher(self.cache, manager, enabled=True, rate_interval=0.001, stale_after=5.0)
        worker.start()
        try:
            time.sleep(0.08)
            self.assertEqual(self.fetcher.calls, [])
            self.assertEqual(worker.stats()["state"], "waiting")
            worker.note_activity({"state": "idle", "center": [31.2397, 121.4906], "zoom": 9, "viewport": [1100, 900]})
            self.assertTrue(wait_for(lambda: worker.stats()["fetched"] >= 3))
            self.assertTrue(all(key[0] == "streets" for key in self.fetcher.calls))
            worker.note_interactive_tile()
            self.assertTrue(wait_for(lambda: worker.stats()["state"] == "paused_interacting"))
            count = len(self.fetcher.calls)
            time.sleep(0.18)
            self.assertEqual(len(self.fetcher.calls), count)
            # Heartbeats restore idle; warming resumes where it left off.
            worker.note_activity({"state": "idle", "center": [31.2397, 121.4906], "zoom": 9, "viewport": [1100, 900]})
            self.assertTrue(wait_for(lambda: len(self.fetcher.calls) > count))
            worker.note_activity({"state": "hidden", "center": [31.2397, 121.4906], "zoom": 9, "viewport": [1100, 900]})
            self.assertTrue(wait_for(lambda: worker.stats()["state"] == "paused_hidden"))
            # A new scan token with no GPS points clears the old queue.
            manager.token = 2
            manager.points = []
            worker.note_activity({"state": "idle", "center": [31.2397, 121.4906], "zoom": 9, "viewport": [1100, 900]})
            self.assertTrue(wait_for(lambda: worker.stats()["state"] == "idle_no_points"))
            stats = worker.stats()
            self.assertEqual(stats["points"], 0)
            self.assertEqual(stats["queued"], 0)
        finally:
            worker.stop()

    def test_stops_at_prefetch_high_water_without_evicting(self):
        small_root = self.root / "small"
        cache = photo_map.TileCache(small_root, 1000, fetcher=self.fetcher)  # prefetch limit 800 bytes
        manager = StubManager([(31.2397, 121.4906)])
        worker = photo_map.TilePrefetcher(cache, manager, enabled=True, rate_interval=0.001, stale_after=2.0)
        self.addCleanup(cache.close)
        worker.start()
        try:
            worker.note_activity({"state": "idle", "center": [31.2397, 121.4906], "zoom": 5, "viewport": [600, 600]})
            self.assertTrue(wait_for(lambda: worker.stats()["state"] == "capacity_high"))
            stats = cache.stats()
            self.assertEqual((stats["entries"], stats["bytes"]), (4, 800))
            self.assertEqual(stats["prefetch_bytes"], 800)
            self.assertEqual(worker.stats()["fetched"], 4)
            count = len(self.fetcher.calls)
            time.sleep(0.15)
            self.assertEqual(len(self.fetcher.calls), count)
        finally:
            worker.stop()
            cache.close()

    def test_clear_keeps_interactive_and_settings_service_script(self):
        # Populate one interactive and two prefetch tiles through the real service routes.
        manager = photo_map.ScanManager(history_cache=None, render_cache=None)
        server = photo_map.PhotoMapServer(("127.0.0.1", 0), manager, tile_cache_dir=self.root / "api-tiles",
                                          tile_cache_bytes=10_000_000, prefetch_enabled=True,
                                          settings_path=self.root / "cache-settings.json", start_prefetcher=False)
        server.tile_cache._fetcher = self.fetcher
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.03}, daemon=True)
        thread.start()
        base = "http://127.0.0.1:%d" % server.server_address[1]

        def get(path):
            return json.loads(urllib.request.urlopen(base + path, timeout=5).read())

        def post(path, payload):
            req = urllib.request.Request(base + path, data=json.dumps(payload).encode(),
                                         headers={"Content-Type": "application/json"}, method="POST")
            return json.loads(urllib.request.urlopen(req, timeout=5).read())

        try:
            r = urllib.request.urlopen(base + "/tiles/streets/1/0/0", timeout=5)
            self.assertEqual(r.status, 200)
            self.assertEqual(r.headers["X-Tile-Cache"], "MISS")
            self.assertEqual(len(r.read()), 200)
            server.tile_cache.get("streets", 2, 0, 0, source="prefetch")
            server.tile_cache.get("streets", 2, 1, 0, source="prefetch")
            status = get("/api/cache-stats")
            self.assertEqual(status["tiles"]["entries"], 3)
            self.assertEqual(status["tiles"]["prefetch_entries"], 2)
            self.assertIn("prefetch", status)
            self.assertEqual(status["prefetch"]["enabled"], True)

            activity = post("/api/prefetch/activity", {"state": "idle", "center": [31.2397, 121.4906],
                                                       "zoom": 9, "viewport": [1100, 900]})
            self.assertEqual(activity["state"], "idle")
            cleaned = post("/api/cache/clean", {"scope": "prefetch"})
            self.assertEqual((cleaned["removed_entries"], cleaned["removed_bytes"]), (2, 400))
            self.assertEqual((cleaned["tiles"]["entries"], cleaned["tiles"]["prefetch_entries"]), (1, 0))
            expanded = post("/api/cache/tile-limit", {"limit_mb": 3})
            self.assertEqual(expanded["tiles"]["max_bytes"], 3 * 1024 * 1024)
            self.assertEqual(json.loads((self.root / "cache-settings.json").read_text(encoding="utf-8"))["tile_cache_bytes"],
                             3 * 1024 * 1024)
            with self.assertRaises(urllib.error.HTTPError) as bad:
                post("/api/cache/tile-limit", {"limit_mb": 0})
            self.assertEqual(bad.exception.code, 400)
            with self.assertRaises(urllib.error.HTTPError) as bad:
                post("/api/cache/clean", {"scope": "everything"})
            self.assertEqual(bad.exception.code, 400)
            # New default is 2 GiB; a larger cache can be loaded from saved settings.
            self.assertEqual(photo_map.DEFAULT_TILE_CACHE_MB, 2048)
            saved_server = photo_map.PhotoMapServer(("127.0.0.1", 0), manager, tile_cache_dir=self.root / "api-tiles",
                                                    tile_cache_bytes=None, prefetch_enabled=True,
                                                    settings_path=self.root / "cache-settings.json",
                                                    start_prefetcher=False)
            self.assertEqual(saved_server.tile_cache.max_bytes, 3 * 1024 * 1024)
            saved_server.server_close()
        finally:
            server.shutdown()
            thread.join(3)
            server.server_close()
            manager.close()

    def test_scan_publishes_located_gps_incrementally(self):
        manager = photo_map.ScanManager(history_cache=None, render_cache=None)
        self.assertEqual(manager.located_points(), [])
        manager.start(str(ROOT / "demo_photos"))
        self.assertTrue(wait_for(lambda: manager.status()["state"] == "done", timeout=10))
        state = manager.status()
        points = manager.located_points(state["token"])
        self.assertEqual(len(points), state["located"])
        self.assertEqual(len(points), 18)
        self.assertTrue(all(len(p) == 2 for p in points))
        self.assertEqual(manager.located_points(state["token"] + 99), [])
        manager.close()


if __name__ == "__main__":
    unittest.main()
