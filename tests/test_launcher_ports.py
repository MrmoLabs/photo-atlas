"""Tests for Windows-reserved / occupied port fallback and the direct launcher."""

import socket
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import photo_map


class LauncherPortTests(unittest.TestCase):
    def test_port_probe_detects_occupied_and_released_ports(self):
        holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            holder.bind(("127.0.0.1", 0))
            holder.listen(1)
            occupied = holder.getsockname()[1]
            self.assertFalse(photo_map._local_port_bindable(occupied))
        finally:
            holder.close()
        self.assertTrue(photo_map._local_port_bindable(occupied))
        self.assertFalse(photo_map._local_port_bindable(0))
        self.assertFalse(photo_map._local_port_bindable(70000))

    def test_all_preferred_ports_blocked_falls_back_to_os_assigned_port(self):
        with tempfile.TemporaryDirectory(prefix="photo-port-test-") as td:
            tmp = Path(td)
            manager = photo_map.ScanManager(history_cache=None, render_cache=None)
            try:
                with mock.patch.object(photo_map, "_local_port_bindable", return_value=False) as probe:
                    server = photo_map.create_photo_map_server(
                        manager, 18765, tile_cache_dir=tmp / "tiles", tile_cache_bytes=200_000,
                        prefetch_enabled=False, settings_path=tmp / "settings.json", start_prefetcher=False)
                try:
                    self.assertEqual(probe.call_count, photo_map.PORT_FALLBACK_ATTEMPTS)
                    self.assertGreater(server.server_address[1], 0)
                    self.assertNotEqual(server.server_address[1], 18765)
                    self.assertEqual(server.server_address[0], "127.0.0.1")
                    self.assertEqual(server.tile_cache.max_bytes, 200_000)
                    self.assertFalse(server.prefetcher.is_alive())
                finally:
                    server.server_close()
            finally:
                manager.close()

    def test_default_port_and_bat_do_not_hardcode_old_blocked_port(self):
        self.assertEqual(photo_map.DEFAULT_PORT, 18765)
        bat = (ROOT / "启动照片地图.bat").read_text(encoding="utf-8-sig")
        self.assertIn("photo_map.py", bat)
        self.assertNotIn("--ask-folder", bat)
        self.assertNotIn("--port", bat)
        self.assertNotIn("8765", bat)
        self.assertEqual(bat.strip().splitlines()[-1].strip().lower(), "if errorlevel 1 pause")


if __name__ == "__main__":
    unittest.main()
