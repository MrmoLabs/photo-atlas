#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""照片地图：递归扫描文件夹，把带 EXIF GPS 的照片标注在本地网页地图上。

只读取照片，不修改、不移动、不上传任何原始文件。
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import http.client
import io
import json
import math
import mimetypes
import os
import re
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
import warnings
import webbrowser
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, unquote, urlparse

from amap_sdk import AMapSDK
from geodata import GeocodeError, ReverseGeocoder, normalize_place

APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = (APP_DIR / "static").resolve()
VENDOR_DIR = APP_DIR / "vendor"
if VENDOR_DIR.is_dir():
    sys.path.insert(0, str(VENDOR_DIR))

try:
    import pillow_heif

    pillow_heif.register_heif_opener()
    HEIC_SUPPORT = True
except Exception:  # pragma: no cover - optional dependency
    HEIC_SUPPORT = False

from PIL import Image, ImageOps, ExifTags  # noqa: E402

# Broken EXIF blocks in some real-world photos produce noisy Pillow warnings;
# they are already reported per file through the scan report.
warnings.filterwarnings("ignore", module=r"PIL(\..*)?")


APP_NAME = "照片地图"
DEFAULT_PORT = 18765
PORT_FALLBACK_ATTEMPTS = 30
IMAGE_EXTENSIONS = {
    ".jpg", ".jpeg", ".jpe", ".jfif", ".png", ".webp", ".heic", ".heif",
    ".tif", ".tiff", ".bmp", ".gif", ".avif",
}
THUMB_MAX_SIDE = 560
PREVIEW_MAX_SIDE = 2000
IMAGE_CACHE_BYTES = 192 * 1024 * 1024
SCAN_WORKERS = min(6, max(2, (os.cpu_count() or 4)))
HISTORY_CACHE_VERSION = 1
EXIF_READER_VERSION = 2  # upgrade individual rows lazily without discarding other albums
HISTORY_CACHE_FIELDS = ("status", "detail", "lat", "lon", "altitude", "date_taken", "camera",
                        "accuracy_m", "direction", "direction_ref", "datum", "gps_utc",
                        "speed_kmh", "gps_warning", "time_source", "date_warning")
HISTORY_CACHE_STATUSES = ("located", "no_gps", "invalid_gps")
HISTORY_CACHE_BATCH = 256
HISTORY_CACHE_MAX_ROWS = 200000
RENDER_DISK_CACHE_VERSION = 1
RENDER_DISK_CACHE_MB = 2048
_AUTO_CACHE = object()


# ---------------------------------------------------------------------------
# EXIF helpers
# ---------------------------------------------------------------------------

def _as_text(value):
    if value is None:
        return None
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace").strip("\x00 ").strip()
    return str(value).strip("\x00 ").strip()


def _as_float(value):
    try:
        number = float(value)
    except (TypeError, ValueError, ZeroDivisionError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _gps_degrees(gps, value_key, ref_key):
    """Convert EXIF GPS DMS rationals to signed decimal degrees."""
    raw = gps.get(value_key)
    if raw is None:
        return None
    try:
        parts = list(raw)
        if len(parts) != 3:
            return None
        degrees, minutes, seconds = (_as_float(p) for p in parts)
    except TypeError:
        return None
    if None in (degrees, minutes, seconds):
        return None
    if not (0 <= minutes < 60 and 0 <= seconds < 60):
        return None
    ref = (_as_text(gps.get(ref_key)) or "").upper()
    allowed = ("N", "S") if value_key == 2 else ("E", "W")
    if ref not in allowed or degrees < 0:
        return None
    value = degrees + minutes / 60.0 + seconds / 3600.0
    return -value if ref in ("S", "W") else value


def _parse_exif_datetime(exif_ifd, exif, metadata=None):
    for raw, source in ((exif_ifd.get(36867), "拍摄时间"), (exif_ifd.get(36868), "数字化时间"),
                        (exif.get(306), "EXIF 修改时间")):
        value = _as_text(raw)
        if not value:
            continue
        try:
            if len(value) < 19:
                raise ValueError("truncated EXIF date")
            date = datetime.strptime(value[:19].replace("T", " "), "%Y:%m:%d %H:%M:%S")
        except ValueError:
            if metadata is not None:
                metadata["date_warning"] = source + "无效"
            continue
        if metadata is not None:
            metadata["time_source"] = source
        return date.isoformat(sep=" ")
    return None


def _gps_details(gps):
    fields = {}
    error = _as_float(gps.get(31))
    if error is not None and 0 < error <= 100000:
        fields["accuracy_m"] = error
    direction = _as_float(gps.get(17))
    if direction is not None and 0 <= direction < 360:
        fields["direction"] = direction
        ref = (_as_text(gps.get(16)) or "").upper()
        fields["direction_ref"] = ref if ref in ("T", "M") else "?"
    datum = _as_text(gps.get(18))
    if datum:
        fields["datum"] = datum[:64]
        if re.sub("[^A-Z0-9]", "", datum.upper()) not in ("WGS84", "WGS1984"):
            fields["gps_warning"] = "坐标基准非 WGS-84，点位可能有偏差"
    speed = _as_float(gps.get(13))
    factor = {"K": 1, "M": 1.609344, "N": 1.852}.get((_as_text(gps.get(12)) or "").upper())
    if factor and speed is not None and 0 <= speed <= 10000:
        fields["speed_kmh"] = round(speed * factor, 2)
    try:
        h, m, sec = map(float, gps.get(7, ()))
        date = datetime.strptime(_as_text(gps.get(29)), "%Y:%m:%d")
        if h.is_integer() and m.is_integer() and 0 <= sec < 60:
            stamp = date.replace(hour=int(h), minute=int(m), second=int(sec))
            fields["gps_utc"] = stamp.isoformat(sep=" ") + " UTC"
    except (ValueError, TypeError, OverflowError, ZeroDivisionError):
        pass
    return fields


def inspect_image(path: Path, root: Path, history_cache=None):
    """Read EXIF metadata from one image. Never raises for a bad image.

    When history_cache is supplied, a record for an unchanged file (same
    absolute path, byte size and mtime_ns) is reused without opening the image.
    Only successfully inspected metadata statuses are cached; IO errors are
    retried on every scan so a transient lock or permission issue can recover.
    """
    try:
        stat = path.stat()
    except OSError as exc:
        return {"status": "error", "detail": "无法访问文件：%s" % exc}

    rel = path.relative_to(root).as_posix()
    base = {
        "name": path.name,
        "rel": rel,
        "ext": path.suffix.lower(),
        "size": stat.st_size,
        "file_modified": datetime.fromtimestamp(stat.st_mtime).astimezone().isoformat(timespec="seconds"),
        "_abs": str(path),
        "_mtime_ns": stat.st_mtime_ns,
    }
    if history_cache is not None:
        cached = history_cache.get(str(path), stat.st_size, stat.st_mtime_ns)
        if cached is not None:
            base.update(cached)
            base["_history_hit"] = True
            return base
    base["_history_hit"] = False

    def remember(fields):
        base.update(fields)
        if history_cache is not None:
            history_cache.put(str(path), stat.st_size, stat.st_mtime_ns, base)
        return base

    try:
        with Image.open(path) as img:
            exif = img.getexif()
            gps = exif.get_ifd(ExifTags.IFD.GPSInfo) if exif else {}
            try:
                exif_ifd = exif.get_ifd(ExifTags.IFD.Exif) if exif else {}
            except Exception:
                exif_ifd = {}
            base["date_taken"] = _parse_exif_datetime(exif_ifd, exif, base)
            make = _as_text(exif.get(271)) if exif else None
            model = _as_text(exif.get(272)) if exif else None
            camera = " ".join(x for x in (make, model) if x)
            if camera:
                base["camera"] = camera[:120]
    except Exception as exc:  # corrupt / unsupported / locked
        detail = "%s: %s" % (type(exc).__name__, str(exc))
        # Some Pillow errors embed repr(filename) with doubled backslashes.
        # Strip absolute locations before sending the message to the browser.
        for variant in sorted({str(path), str(path).replace("\\", "\\\\")}, key=len, reverse=True):
            detail = detail.replace(variant, path.name)
        for variant in sorted({str(root), str(root).replace("\\", "\\\\")}, key=len, reverse=True):
            detail = detail.replace(variant, "")
        base.update({"status": "error", "detail": detail[:200]})
        return base

    if not gps:
        return remember({"status": "no_gps", "detail": "图片没有 GPS 元数据"})
    if 2 in gps and 4 in gps and (
            (_as_text(gps.get(1)) or "").upper() not in ("N", "S") or
            (_as_text(gps.get(3)) or "").upper() not in ("E", "W")):
        return remember({"status": "invalid_gps", "detail": "经纬度方向缺失或错误，无法确定半球"})
    if (_as_text(gps.get(9)) or "").upper() == "V":
        return remember({"status": "invalid_gps", "detail": "设备标记 GPS 定位无效"})
    lat = _gps_degrees(gps, 2, 1)
    lon = _gps_degrees(gps, 4, 3)
    if lat is None or lon is None:
        return remember({"status": "invalid_gps", "detail": "GPS 字段不完整或无法解析"})
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return remember({"status": "invalid_gps", "detail": "GPS 数值超出有效范围"})
    if abs(lat) < 1e-9 and abs(lon) < 1e-9:
        return remember({"status": "invalid_gps", "detail": "GPS 坐标为 (0, 0)，通常是无效占位值"})

    base.update(_gps_details(gps))
    altitude = None
    alt_raw = gps.get(6)
    if alt_raw is not None:
        altitude = _as_float(alt_raw)
        if altitude is not None:
            try:
                alt_ref = gps.get(5, 0)
                if isinstance(alt_ref, bytes):
                    alt_ref = alt_ref[0] if alt_ref else 0
                elif isinstance(alt_ref, str):
                    alt_ref = int(alt_ref.strip() or 0)
                if int(alt_ref or 0) == 1:
                    altitude = -abs(altitude)
            except (TypeError, ValueError):
                pass
            if not (-12000.0 <= altitude <= 120000.0):
                altitude = None
            else:
                altitude = round(altitude, 2)

    return remember({"status": "located", "lat": round(lat, 8), "lon": round(lon, 8), "altitude": altitude})


# ---------------------------------------------------------------------------
# Persistent local caches: photo history metadata + rendered thumbnails
# ---------------------------------------------------------------------------

class PhotoHistoryCache:
    """SQLite cache of parsed EXIF results, local to this machine.

    A row is valid only when the absolute path, byte size and nanosecond mtime
    all match the file currently on disk. Only normalized inspection fields are
    stored (never image bytes); write batches are committed at the scan finish.
    """

    def __init__(self, path, max_rows=HISTORY_CACHE_MAX_ROWS):
        self.path = Path(path)
        self.max_rows = max(1, int(max_rows))
        self._lock = threading.RLock()
        self._conn = None
        self._pending = {}
        self._hits = 0
        self._misses = 0
        self._writes = 0
        self._errors = 0
        for attempt in range(2):
            try:
                self._open()
                break
            except (sqlite3.Error, OSError):
                self._errors += 1
                if self._conn is not None:
                    try:
                        self._conn.close()
                    except sqlite3.Error:
                        pass
                    self._conn = None
                if attempt == 0:
                    # A damaged local cache must never block photo scanning:
                    # keep it aside for diagnostics and recreate a fresh DB.
                    for suffix in ("", "-wal", "-shm"):
                        candidate = Path(str(self.path) + suffix)
                        if candidate.exists():
                            try:
                                os.replace(candidate, candidate.with_name(candidate.name + ".corrupt"))
                            except OSError:
                                pass

    def _open(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.path), timeout=8, check_same_thread=False)
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if version != HISTORY_CACHE_VERSION:
                conn.execute("DROP TABLE IF EXISTS photo_history")
                conn.execute(
                    "CREATE TABLE photo_history ("
                    "path TEXT PRIMARY KEY, size INTEGER NOT NULL, mtime_ns INTEGER NOT NULL, "
                    "status TEXT NOT NULL, metadata TEXT NOT NULL, updated_at REAL NOT NULL)"
                )
                conn.execute("PRAGMA user_version = %d" % HISTORY_CACHE_VERSION)
            else:
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS photo_history ("
                    "path TEXT PRIMARY KEY, size INTEGER NOT NULL, mtime_ns INTEGER NOT NULL, "
                    "status TEXT NOT NULL, metadata TEXT NOT NULL, updated_at REAL NOT NULL)"
                )
            conn.commit()
        except Exception:
            conn.close()
            raise
        self._conn = conn

    @staticmethod
    def _valid_payload(status, payload):
        if (not isinstance(payload, dict) or payload.get("status") != status
                or payload.get("reader_version") != EXIF_READER_VERSION):
            return False
        if status == "located":
            lat, lon = payload.get("lat"), payload.get("lon")
            if (not isinstance(lat, (int, float)) or isinstance(lat, bool)
                    or not isinstance(lon, (int, float)) or isinstance(lon, bool)
                    or not math.isfinite(lat) or not math.isfinite(lon)):
                return False
        return True

    def get(self, path, size, mtime_ns):
        with self._lock:
            if self._conn is None:
                self._misses += 1
                return None
            pending = self._pending.get(path)
            if pending is not None:
                row = (pending[1], pending[2], pending[3], pending[4])
            else:
                try:
                    row = self._conn.execute(
                        "SELECT size, mtime_ns, status, metadata FROM photo_history WHERE path = ?",
                        (path,),
                    ).fetchone()
                except sqlite3.Error:
                    self._errors += 1
                    self._misses += 1
                    return None
            if (row is None or row[0] != size or row[1] != mtime_ns
                    or row[2] not in HISTORY_CACHE_STATUSES):
                self._misses += 1
                return None
            try:
                payload = json.loads(row[3])
            except (TypeError, ValueError):
                self._errors += 1
                self._misses += 1
                return None
            if not self._valid_payload(row[2], payload):
                self._misses += 1
                return None
            self._hits += 1
            return {key: payload[key] for key in HISTORY_CACHE_FIELDS if key in payload}

    def put(self, path, size, mtime_ns, record):
        status = record.get("status")
        if status not in HISTORY_CACHE_STATUSES:
            return
        payload = {key: record[key] for key in HISTORY_CACHE_FIELDS if record.get(key) is not None}
        payload["reader_version"] = EXIF_READER_VERSION
        try:
            encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        except (TypeError, ValueError):
            self._errors += 1
            return
        row = (path, int(size), int(mtime_ns), status, encoded, time.time())
        with self._lock:
            if self._conn is None:
                return
            self._pending[path] = row
            if len(self._pending) >= HISTORY_CACHE_BATCH:
                self._flush_locked()

    def _flush_locked(self):
        if self._conn is None or not self._pending:
            return
        rows = list(self._pending.values())
        self._pending.clear()
        try:
            self._conn.executemany(
                "INSERT INTO photo_history(path, size, mtime_ns, status, metadata, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(path) DO UPDATE SET size=excluded.size, mtime_ns=excluded.mtime_ns, "
                "status=excluded.status, metadata=excluded.metadata, updated_at=excluded.updated_at",
                rows,
            )
            self._conn.commit()
            self._writes += len(rows)
            count = self._conn.execute("SELECT COUNT(*) FROM photo_history").fetchone()[0]
            if count > self.max_rows:
                self._conn.execute(
                    "DELETE FROM photo_history WHERE path IN "
                    "(SELECT path FROM photo_history ORDER BY updated_at ASC LIMIT ?)",
                    (count - self.max_rows,),
                )
                self._conn.commit()
        except sqlite3.Error:
            self._errors += 1
            try:
                self._conn.rollback()
            except sqlite3.Error:
                pass

    def flush(self):
        with self._lock:
            self._flush_locked()

    def stats(self):
        with self._lock:
            entries = 0
            if self._conn is not None:
                try:
                    entries = self._conn.execute("SELECT COUNT(*) FROM photo_history").fetchone()[0]
                except sqlite3.Error:
                    self._errors += 1
            size_bytes = 0
            for suffix in ("", "-wal", "-shm"):
                try:
                    size_bytes += os.path.getsize(str(self.path) + suffix)
                except OSError:
                    pass
            return {
                "ok": self._conn is not None,
                "version": HISTORY_CACHE_VERSION,
                "path": str(self.path),
                "entries": entries,
                "pending": len(self._pending),
                "max_rows": self.max_rows,
                "bytes": size_bytes,
                "hits": self._hits,
                "misses": self._misses,
                "writes": self._writes,
                "errors": self._errors,
            }

    def close(self):
        with self._lock:
            self._flush_locked()
            if self._conn is not None:
                try:
                    self._conn.close()
                except sqlite3.Error:
                    pass
                self._conn = None


class RenderedImageDiskCache:
    """Persistent LRU cache for browser-friendly JPEG thumbnails/previews.

    Entries are addressed by a SHA-256 digest over original path, size, mtime_ns,
    render kind and a format/algorithm version. Cache filenames therefore do
    not expose photo names, and changing any input automatically misses.
    """

    KINDS = ("thumb", "preview")

    def __init__(self, root, max_bytes):
        self.root = Path(root)
        self.max_bytes = max(0, int(max_bytes))
        self._lock = threading.RLock()
        self._entries = OrderedDict()  # "kind/shard/digest.jpg" -> bytes
        self._total = 0
        self._hits = 0
        self._misses = 0
        self._writes = 0
        self._errors = 0
        self._load_existing()

    @staticmethod
    def digest(path, stat, kind):
        raw = "\x00".join((
            os.path.normcase(os.path.abspath(str(path))),
            str(stat.st_mtime_ns), str(stat.st_size), str(kind), str(RENDER_DISK_CACHE_VERSION),
        ))
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    @staticmethod
    def _relative(kind, digest):
        return "%s/%s/%s.jpg" % (kind, digest[:2], digest)

    def _load_existing(self):
        if self.max_bytes <= 0 or not self.root.is_dir():
            return
        found = []
        hexdigits = set("0123456789abcdef")
        for kind in self.KINDS:
            base = self.root / kind
            if not base.is_dir():
                continue
            for shard in base.iterdir():
                if not shard.is_dir() or len(shard.name) != 2 or any(c not in hexdigits for c in shard.name):
                    continue
                for item in shard.iterdir():
                    digest = item.stem.lower()
                    if (not item.is_file() or item.suffix.lower() != ".jpg" or len(digest) != 64
                            or not digest.startswith(shard.name) or any(c not in hexdigits for c in digest)):
                        continue
                    try:
                        stat = item.stat()
                    except OSError:
                        continue
                    rel = self._relative(kind, digest)
                    found.append((stat.st_mtime_ns, rel, stat.st_size))
        found.sort(key=lambda row: row[0])
        with self._lock:
            for _mtime, rel, size in found:
                self._entries[rel] = size
                self._total += size
            self._evict_locked()

    def _evict_locked(self):
        while self._total > self.max_bytes and self._entries:
            rel, size = self._entries.popitem(last=False)
            self._total -= size
            try:
                (self.root / rel).unlink()
            except OSError:
                pass

    def get(self, path, stat, kind):
        if self.max_bytes <= 0:
            self._misses += 1
            return None
        rel = self._relative(kind, self.digest(path, stat, kind))
        with self._lock:
            if rel not in self._entries:
                self._misses += 1
                return None
            try:
                data = (self.root / rel).read_bytes()
            except OSError:
                self._total -= self._entries.pop(rel, 0)
                self._misses += 1
                return None
            self._entries.move_to_end(rel)
            self._hits += 1
            return data

    def put(self, path, stat, kind, data):
        if self.max_bytes <= 0 or not data:
            return
        rel = self._relative(kind, self.digest(path, stat, kind))
        target = self.root / rel
        tmp = target.with_name(".%s.%s.%s.part" % (target.name, os.getpid(), threading.get_ident()))
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_bytes(data)
            os.replace(tmp, target)
        except OSError:
            self._errors += 1
            try:
                tmp.unlink()
            except OSError:
                pass
            return
        with self._lock:
            old = self._entries.pop(rel, None)
            if old is not None:
                self._total -= old
            self._entries[rel] = len(data)
            self._total += len(data)
            self._writes += 1
            self._evict_locked()

    def stats(self):
        with self._lock:
            return {
                "ok": True,
                "version": RENDER_DISK_CACHE_VERSION,
                "path": str(self.root),
                "entries": len(self._entries),
                "bytes": self._total,
                "max_bytes": self.max_bytes,
                "hits": self._hits,
                "misses": self._misses,
                "writes": self._writes,
                "errors": self._errors,
            }


# ---------------------------------------------------------------------------
# Scan manager + thumbnail cache
# ---------------------------------------------------------------------------

class ScanManager:
    def __init__(self, history_cache=_AUTO_CACHE, render_cache=_AUTO_CACHE):
        if history_cache is _AUTO_CACHE:
            history_cache = PhotoHistoryCache(APP_DIR / "cache" / "photo-history.sqlite3")
        if render_cache is _AUTO_CACHE:
            try:
                render_mb = max(0.0, float(os.environ.get("PHOTO_MAP_RENDER_CACHE_MB", RENDER_DISK_CACHE_MB)))
            except ValueError:
                render_mb = RENDER_DISK_CACHE_MB
            render_cache = RenderedImageDiskCache(APP_DIR / "cache" / "renders", int(render_mb * 1024 * 1024))
        self._history_cache = history_cache
        self._render_cache = render_cache
        self._lock = threading.RLock()
        self._token = 0
        self._cancel = None
        self._state = {
            "token": 0, "root": None, "state": "idle",
            "total": 0, "processed": 0, "located": 0,
            "no_gps": 0, "invalid_gps": 0, "errors": 0,
            "cache_hits": 0, "cache_misses": 0,
        }
        self._items = []
        self._unlocated = []
        self._abs_by_id = []
        self._located_preview = []
        self._image_cache = OrderedDict()
        self._image_cache_bytes = 0
        self._inflight = {}
        self._inflight_lock = threading.Lock()

    # -- scanning -----------------------------------------------------------
    def start(self, raw_folder: str) -> dict:
        if not isinstance(raw_folder, str) or not raw_folder.strip():
            raise ValueError("请输入照片文件夹路径")
        cleaned = os.path.expandvars(raw_folder.strip().strip('"').strip("'"))
        if not cleaned:
            raise ValueError("请输入照片文件夹路径")
        candidate = Path(cleaned).expanduser()
        try:
            root = candidate.resolve(strict=True)
        except FileNotFoundError:
            raise ValueError("找不到这个文件夹：%s" % raw_folder.strip())
        except OSError as exc:
            raise ValueError("无法访问这个路径：%s" % exc)
        if not root.is_dir():
            raise ValueError("这个路径不是文件夹：%s" % root)

        with self._lock:
            if self._cancel is not None:
                self._cancel.set()
            self._token += 1
            token = self._token
            cancel = threading.Event()
            self._cancel = cancel
            self._items = []
            self._unlocated = []
            self._abs_by_id = []
            self._located_preview = []
            self._state = {
                "token": token, "root": str(root), "state": "enumerating",
                "total": 0, "processed": 0, "located": 0,
                "no_gps": 0, "invalid_gps": 0, "errors": 0,
                "cache_hits": 0, "cache_misses": 0,
                "started_at": time.time(),
            }
        threading.Thread(target=self._run, args=(token, root, cancel), daemon=True,
                         name="scan-%d" % token).start()
        return self.status(token)

    def _update(self, token, **fields):
        with self._lock:
            if self._token == token:
                self._state.update(fields)

    def _run(self, token, root: Path, cancel: threading.Event):
        try:
            files = []
            walk_errors = []

            def on_error(exc):
                walk_errors.append(str(exc))

            for dirpath, dirnames, filenames in os.walk(root, followlinks=False, onerror=on_error):
                if cancel.is_set():
                    self._finish(token, [], walk_errors, cancelled=True)
                    return
                dirnames.sort(key=str.casefold)
                for filename in sorted(filenames, key=str.casefold):
                    if os.path.splitext(filename)[1].lower() in IMAGE_EXTENSIONS:
                        files.append(Path(dirpath) / filename)

            self._update(token, state="scanning", total=len(files), processed=0,
                         skipped_dirs=len(walk_errors))
            if not files:
                self._finish(token, [], [], walk_errors)
                return

            results = []
            cancelled = False
            counters = {"located": 0, "no_gps": 0, "invalid_gps": 0, "errors": 0}
            with ThreadPoolExecutor(max_workers=SCAN_WORKERS, thread_name_prefix="exif") as pool:
                futures = {pool.submit(inspect_image, path, root, self._history_cache): path for path in files}
                for future in as_completed(futures):
                    if cancel.is_set():
                        cancelled = True
                        for f in futures:
                            f.cancel()
                        break
                    try:
                        record = future.result()
                    except Exception as exc:  # defensive: inspect_image should not raise
                        path = futures[future]
                        record = {"status": "error", "detail": "%s: %s" % (type(exc).__name__, exc),
                                  "name": path.name, "rel": path.relative_to(root).as_posix(),
                                  "ext": path.suffix.lower(), "size": 0, "_abs": str(path)}
                    results.append(record)
                    history_hit = bool(record.pop("_history_hit", False))
                    key = "errors" if record.get("status") == "error" else record.get("status", "errors")
                    counters[key] = counters.get(key, 0) + 1
                    with self._lock:
                        if self._token != token:
                            return
                        if record.get("status") == "located":
                            self._located_preview.append((record["lat"], record["lon"]))
                        self._state["processed"] += 1
                        self._state["cache_hits"] += 1 if history_hit else 0
                        self._state["cache_misses"] += 0 if history_hit else 1
                        for k, v in counters.items():
                            self._state[k] = v
            if cancelled or cancel.is_set():
                self._finish(token, results, walk_errors, cancelled=True, total_found=len(files))
                return
            self._finish(token, results, walk_errors)
        except Exception as exc:  # pragma: no cover
            traceback.print_exc()
            self._update(token, state="error", message="扫描时发生错误：%s" % exc,
                         finished_at=time.time())
        finally:
            if self._history_cache is not None:
                self._history_cache.flush()

    def _finish(self, token, results, walk_errors, cancelled=False, total_found=None):
        if self._history_cache is not None:
            self._history_cache.flush()
        located = sorted((r for r in results if r.get("status") == "located"),
                         key=lambda r: (r["rel"].casefold(), r["rel"]))
        others = sorted((r for r in results if r.get("status") != "located"),
                        key=lambda r: (r["rel"].casefold(), r["rel"]))
        items = []
        abs_paths = []
        for idx, record in enumerate(located):
            public = {k: v for k, v in record.items() if not k.startswith("_")}
            public["id"] = idx
            public["index_label"] = "%03d" % (idx + 1)
            items.append(public)
            abs_paths.append(record["_abs"])
        unlocated = []
        for record in others:
            public = {k: v for k, v in record.items() if not k.startswith("_")}
            unlocated.append(public)
        total = len(results) if total_found is None else total_found
        counters = {"located": len(located), "no_gps": 0, "invalid_gps": 0, "errors": 0}
        for record in others:
            key = record.get("status", "errors")
            counters[key if key in counters else "errors"] += 1
        with self._lock:
            if self._token != token:
                return
            self._items = items
            self._abs_by_id = abs_paths
            self._unlocated = unlocated
            self._state.update({
                "state": "cancelled" if cancelled else "done", "total": total, "processed": len(results),
                "cancelled": cancelled,
                **counters, "finished_at": time.time(),
                "duration_ms": int((time.time() - self._state.get("started_at", time.time())) * 1000),
                "skipped_dirs": len(walk_errors),
            })

    def cancel(self, token=None) -> dict:
        """Request cooperative cancellation of the current scan."""
        with self._lock:
            if token is not None and token != self._token:
                return {"ok": False, "state": "stale", "message": "这次扫描已不是当前任务"}
            state = self._state["state"]
            if state not in ("enumerating", "scanning") or self._cancel is None:
                return {"ok": False, "state": state, "message": "当前没有正在进行的扫描"}
            self._cancel.set()
            self._state["cancel_requested"] = True
            return {"ok": True, "token": self._token, "state": state}

    # -- public status / results -------------------------------------------
    def status(self, token=None) -> dict:
        with self._lock:
            if token is not None and self._token != token:
                return {"token": token, "state": "superseded", "message": "这次扫描已被新的扫描取代"}
            return dict(self._state)

    def located_points(self, token=None):
        """Lightweight GPS-only snapshot for background map warming."""
        with self._lock:
            if token is not None and self._token != token:
                return []
            return list(self._located_preview)

    def result(self, token=None) -> dict:
        with self._lock:
            if token is not None and self._token != token:
                raise KeyError("扫描结果已过期，请重新扫描")
            if self._state["state"] not in ("done", "cancelled"):
                raise RuntimeError("扫描尚未完成")
            return {
                "token": self._token, "root": self._state.get("root"),
                "items": list(self._items), "unlocated": list(self._unlocated),
            }

    def _item(self, token, item_id):
        with self._lock:
            if self._token != token or not (0 <= item_id < len(self._items)):
                raise KeyError("找不到这张照片")
            return dict(self._items[item_id])

    # -- on-demand thumbnails / previews -----------------------------------
    def _remember_image_locked(self, key, data):
        old = self._image_cache.pop(key, None)
        if old is not None:
            self._image_cache_bytes -= len(old)
        self._image_cache[key] = data
        self._image_cache.move_to_end(key)
        self._image_cache_bytes += len(data)
        while self._image_cache_bytes > IMAGE_CACHE_BYTES and len(self._image_cache) > 1:
            _, evicted = self._image_cache.popitem(last=False)
            self._image_cache_bytes -= len(evicted)

    def image_bytes(self, token, item_id, kind):
        item = self._item(token, item_id)
        if kind not in ("thumb", "preview"):
            raise KeyError("未知图片类型")
        with self._lock:
            path = self._abs_by_id[item_id]
        stat = os.stat(path)
        key = (path, stat.st_mtime_ns, stat.st_size, kind)
        with self._lock:
            data = self._image_cache.get(key)
            if data is not None:
                self._image_cache.move_to_end(key)
                return data
        # Collapse duplicate concurrent requests for the same image.
        with self._inflight_lock:
            event = self._inflight.get(key)
            leader = event is None
            if leader:
                event = threading.Event()
                self._inflight[key] = event
        if not leader:
            event.wait(timeout=30)
            with self._lock:
                cached = self._image_cache.get(key)
                if cached is not None:
                    return cached
        try:
            data = None
            if self._render_cache is not None:
                data = self._render_cache.get(path, stat, kind)
            if data is None:
                data = render_image(path, THUMB_MAX_SIDE if kind == "thumb" else PREVIEW_MAX_SIDE,
                                    84 if kind == "thumb" else 90)
                if self._render_cache is not None:
                    self._render_cache.put(path, stat, kind, data)
            with self._lock:
                self._remember_image_locked(key, data)
            return data
        finally:
            if leader:
                with self._inflight_lock:
                    self._inflight.pop(key, None)
                event.set()

    def cache_stats(self):
        return {
            "ok": True,
            "history": self._history_cache.stats() if self._history_cache is not None else None,
            "renders": self._render_cache.stats() if self._render_cache is not None else None,
            "memory_image_cache": {
                "entries": len(self._image_cache),
                "bytes": self._image_cache_bytes,
                "max_bytes": IMAGE_CACHE_BYTES,
            },
        }

    def close(self):
        if self._history_cache is not None:
            self._history_cache.close()

    def original_path(self, token, item_id):
        item = self._item(token, item_id)
        with self._lock:
            return self._abs_by_id[item_id], item["name"]

    def export_csv(self, token=None, geocoder=None) -> bytes:
        with self._lock:
            if token is not None and token != self._token:
                raise KeyError("扫描结果已过期，请重新扫描")
            if self._state["state"] not in ("done", "cancelled"):
                raise RuntimeError("扫描尚未完成")
            located = list(self._items)
            others = list(self._unlocated)
        buf = io.StringIO(newline="")
        writer = csv.writer(buf)
        extra = ["time_source", "date_warning", "datum", "gps_warning", "accuracy_m",
                 "direction", "direction_ref", "speed_kmh", "gps_utc"]
        address = ["provider", "display", "township", "street", "house", "neighborhood", "building", "business"]
        writer.writerow(["name", "relative_path", "status", "latitude", "longitude",
                         "altitude_m", "date_taken", "camera", "file_modified", "size_bytes", "detail"]
                        + extra + address + ["nearby_pois"])
        for r in located + sorted(others, key=lambda x: x.get("rel", "").casefold()):
            place = {}
            if geocoder and r.get("status") == "located" and not r.get("gps_warning"):
                place = geocoder.cached(r["lat"], r["lon"]) or {}
            nearby = " / ".join(p["name"] + (" (%s m)" % p["distance_m"] if p.get("distance_m") is not None else "")
                                for p in place.get("pois", []))
            row = [r.get("name"), r.get("rel"), r.get("status", "error"),
                   "%.8f" % r["lat"] if "lat" in r else "", "%.8f" % r["lon"] if "lon" in r else "",
                   r.get("altitude"), r.get("date_taken"), r.get("camera"), r.get("file_modified"),
                   r.get("size"), r.get("detail")]
            row += [r.get(k) for k in extra] + [place.get(k) for k in address] + [nearby]
            writer.writerow(["'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@"))
                             else v for v in row])
        return ("\ufeff" + buf.getvalue()).encode("utf-8")


def render_image(path, max_side, quality):
    """Create an EXIF-orientation-correct, browser-friendly JPEG."""
    with Image.open(path) as img:
        try:
            img.draft("RGB", (max_side * 2, max_side * 2))
        except Exception:
            pass
        try:
            img.seek(0)
        except Exception:
            pass
        img = ImageOps.exif_transpose(img)
        if img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info):
            rgba = img.convert("RGBA")
            background = Image.new("RGB", rgba.size, (246, 247, 249))
            background.paste(rgba, mask=rgba.getchannel("A"))
            img = background
        elif img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        if img.mode == "L":
            img = img.convert("RGB")
        img.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        img.save(out, "JPEG", quality=quality, optimize=True, progressive=True)
        return out.getvalue()


# ---------------------------------------------------------------------------
# HTTP server
# ---------------------------------------------------------------------------

MIME_OVERRIDES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".json": "application/json; charset=utf-8",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".jpe": "image/jpeg",
    ".jfif": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".heic": "image/heic",
    ".heif": "image/heif",
    ".avif": "image/avif",
}


class FolderPicker:
    """Open the native folder chooser on this computer (one dialog at a time)."""

    def __init__(self):
        self._lock = threading.Lock()

    def pick(self, initial=None):
        if not self._lock.acquire(blocking=False):
            raise BlockingIOError("已有一个文件夹选择窗口打开，请先完成或关闭它")
        try:
            helper = APP_DIR / "folder_dialog.py"
            if not helper.is_file():
                raise RuntimeError("缺少文件夹选择组件 folder_dialog.py，请保持文件完整")
            command = [sys.executable, str(helper)]
            if isinstance(initial, str) and initial.strip():
                command += ["--initial", initial.strip()[:4096]]
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            try:
                proc = subprocess.run(
                    command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    text=True, encoding="utf-8", errors="replace",
                    timeout=1800, creationflags=flags,
                )
            except subprocess.TimeoutExpired:
                raise RuntimeError("文件夹选择窗口等待超时，请重试")
            except OSError as exc:
                raise RuntimeError("无法启动文件夹选择窗口：%s" % exc)
            if proc.returncode != 0:
                lines = [line.strip() for line in (proc.stderr or "").splitlines() if line.strip()]
                reason = lines[-1] if lines else "退出代码 %s" % proc.returncode
                raise RuntimeError("无法打开系统文件夹选择窗口：%s" % reason)
            lines = [line.strip() for line in (proc.stdout or "").splitlines() if line.strip()]
            if not lines:
                return None  # user cancelled
            path = os.path.normpath(os.path.abspath(lines[-1]))
            if not os.path.isdir(path):
                raise RuntimeError("所选文件夹已不存在或无法访问")
            return path
        finally:
            self._lock.release()


def reveal_in_file_manager(file_path):
    """Open the photo's folder in Explorer and select the original file."""
    path = os.path.normpath(os.path.abspath(str(file_path)))
    if os.name == "nt":
        subprocess.Popen(["explorer.exe", "/select,", path], close_fds=True)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", path])
    else:
        subprocess.Popen(["xdg-open", os.path.dirname(path)])


class TileFetchError(RuntimeError):
    """A basemap tile could not be loaded from its upstream server."""


TILE_PROVIDERS = {
    "streets": {
        "url": "https://tile.openstreetmap.de/{z}/{x}/{y}.png",
        "ext": "png",
        "content_type": "image/png",
        "max_zoom": 18,
    },
    "labels": {
        "url": "https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}",
        "ext": "png", "content_type": "image/png", "max_zoom": 18,
    },
    "roads": {
        "url": "https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Transportation/MapServer/tile/{z}/{y}/{x}",
        "ext": "png", "content_type": "image/png", "max_zoom": 18,
    },
    "satellite": {
        "url": "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        "ext": "jpg",
        "content_type": "image/jpeg",
        "max_zoom": 19,
    },
}
DEFAULT_TILE_CACHE_MB = 2048
TILE_PREFETCH_HIGH_WATER = 0.80
TILE_WARN_RATIO = 0.90
TILE_SOURCES = ("interactive", "prefetch")


class TileCache:
    """Large unified disk cache for basemap tiles with explicit cleanup.

    Files are never evicted automatically. Entries are tagged interactive or
    prefetch in a small SQLite sidecar. Background warming stops at the 80%
    high-water mark; interactive browsing may fill the remaining space. At
    100% new tiles are still served but are no longer written until the user
    clears cache data or raises the limit.
    """

    def __init__(self, root, max_bytes, fetcher=None):
        self.root = Path(root)
        self.max_bytes = max(0, int(max_bytes))
        self._lock = threading.RLock()
        self._inflight_lock = threading.Lock()
        self._inflight = {}
        self._gate = threading.Semaphore(6)
        self._esri_idle = []
        self._esri_closed = False
        self._entries = OrderedDict()  # (provider, z, x, y) -> bytes
        self._sources = {}             # (provider, z, x, y) -> interactive | prefetch
        self._total = 0
        self._hits = 0
        self._misses = 0
        self._errors = 0
        self._promotions = 0
        self._prefetch_hits = 0
        self._prefetch_misses = 0
        self._prefetch_capacity_skips = 0
        self._skipped_writes = 0
        self._cleared_entries = 0
        self._cleared_bytes = 0
        self._clear_generation = 0
        self._conn = None
        self._fetcher = fetcher or self._download_tile
        self._open_index()
        self._load_existing()

    # -- metadata index -----------------------------------------------------
    def _connect_index(self):
        self.root.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.root / "_tile-index.sqlite3"), timeout=8, check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS tiles ("
            "provider TEXT NOT NULL, z INTEGER NOT NULL, x INTEGER NOT NULL, y INTEGER NOT NULL, "
            "size INTEGER NOT NULL, source TEXT NOT NULL, PRIMARY KEY(provider, z, x, y))"
        )
        conn.commit()
        return conn

    def _open_index(self):
        try:
            self._conn = self._connect_index()
        except (sqlite3.Error, OSError):
            self._errors += 1
            self._conn = None
            for suffix in ("", "-wal", "-shm"):
                bad = Path(str(self.root / "_tile-index.sqlite3") + suffix)
                if bad.exists():
                    try:
                        os.replace(bad, bad.with_name(bad.name + ".corrupt"))
                    except OSError:
                        pass
            try:
                self._conn = self._connect_index()
            except (sqlite3.Error, OSError):
                self._errors += 1
                self._conn = None

    def _persist_tile_locked(self, key, size, source):
        if self._conn is None:
            return
        try:
            self._conn.execute(
                "INSERT INTO tiles(provider,z,x,y,size,source) VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(provider,z,x,y) DO UPDATE SET size=excluded.size, source=excluded.source",
                (*key, int(size), source),
            )
            self._conn.commit()
        except sqlite3.Error:
            self._errors += 1

    def _load_existing(self):
        with self._lock:
            self._entries.clear()
            self._sources.clear()
            self._total = 0
            if self.max_bytes <= 0:
                return  # caching disabled; leave existing files untouched
            found = []
            if self.root.is_dir():
                for provider, cfg in TILE_PROVIDERS.items():
                    base = self.root / provider
                    if not base.is_dir():
                        continue
                    for zdir in base.iterdir():
                        if not zdir.is_dir() or not zdir.name.isdigit():
                            continue
                        z = int(zdir.name)
                        if z > cfg["max_zoom"]:
                            continue
                        for xdir in zdir.iterdir():
                            if not xdir.is_dir() or not xdir.name.isdigit():
                                continue
                            x = int(xdir.name)
                            n = 1 << z
                            if x >= n:
                                continue
                            for tile_file in xdir.iterdir():
                                if (not tile_file.is_file() or tile_file.suffix.lower() != "." + cfg["ext"]
                                        or not tile_file.stem.isdigit()):
                                    continue
                                y = int(tile_file.stem)
                                if y >= n:
                                    continue
                                try:
                                    stat = tile_file.stat()
                                except OSError:
                                    continue
                                found.append((stat.st_mtime_ns, (provider, z, x, y), stat.st_size))
            previous = {}
            if self._conn is not None:
                try:
                    for provider, z, x, y, size, source in self._conn.execute(
                            "SELECT provider,z,x,y,size,source FROM tiles"):
                        previous[(provider, z, x, y)] = (size, source)
                except sqlite3.Error:
                    self._errors += 1
            rows = []
            for _mtime, key, size in sorted(found, key=lambda item: item[0]):
                old = previous.get(key)
                source = old[1] if old and old[0] == size and old[1] in TILE_SOURCES else "interactive"
                self._entries[key] = size
                self._sources[key] = source
                self._total += size
                rows.append((*key, size, source))
            if self._conn is not None:
                try:
                    self._conn.execute("DELETE FROM tiles")
                    self._conn.executemany(
                        "INSERT INTO tiles(provider,z,x,y,size,source) VALUES(?,?,?,?,?,?)", rows)
                    self._conn.commit()
                except sqlite3.Error:
                    self._errors += 1

    def _path(self, provider, z, x, y):
        return self.root / provider / str(z) / str(x) / ("%d.%s" % (y, TILE_PROVIDERS[provider]["ext"]))

    @staticmethod
    def validate(provider, z, x, y):
        if provider not in TILE_PROVIDERS:
            raise ValueError("不支持的底图")
        if z < 0 or z > TILE_PROVIDERS[provider]["max_zoom"]:
            raise ValueError("底图缩放级别超出范围")
        n = 1 << z
        if x < 0 or y < 0 or x >= n or y >= n:
            raise ValueError("底图坐标超出范围")

    @staticmethod
    def etag(data):
        return '"tile-%s"' % hashlib.sha1(data).hexdigest()[:20]

    def _read_cached_locked(self, key):
        if key not in self._entries:
            return None
        path = self._path(*key)
        try:
            data = path.read_bytes()
        except OSError:
            old = self._entries.pop(key, 0)
            self._sources.pop(key, None)
            self._total -= old
            if self._conn is not None:
                try:
                    self._conn.execute(
                        "DELETE FROM tiles WHERE provider=? AND z=? AND x=? AND y=?", key)
                    self._conn.commit()
                except sqlite3.Error:
                    self._errors += 1
            return None
        self._entries.move_to_end(key)
        return data

    def _set_source_locked(self, key, source):
        if self._sources.get(key) == source:
            return
        self._sources[key] = source
        self._persist_tile_locked(key, self._entries[key], source)

    def _prefetch_limit_locked(self):
        return int(self.max_bytes * TILE_PREFETCH_HIGH_WATER) if self.max_bytes > 0 else 0

    def _store(self, key, data, source, generation):
        if self.max_bytes <= 0:
            return False
        with self._lock:
            if generation != self._clear_generation:
                return False
            size = len(data)
            if key in self._entries:
                if source == "interactive" and self._sources.get(key) != "interactive":
                    self._set_source_locked(key, "interactive")
                return True
            if self._total + size > self.max_bytes:
                if source == "prefetch":
                    self._prefetch_capacity_skips += 1
                else:
                    self._skipped_writes += 1
                return False
            # Admission is checked before a tile starts: one in-flight tile may
            # cross the 80% high-water mark slightly, then warming stops.
            if source == "prefetch" and self._total >= self._prefetch_limit_locked():
                self._prefetch_capacity_skips += 1
                return False
            path = self._path(*key)
            tmp = path.with_name(".%s.%s.%s.part" % (path.name, os.getpid(), threading.get_ident()))
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp.write_bytes(data)
                os.replace(tmp, path)
            except OSError:
                self._errors += 1
                try:
                    tmp.unlink()
                except OSError:
                    pass
                return False
            self._entries[key] = size
            self._sources[key] = source
            self._total += size
            self._persist_tile_locked(key, size, source)
            return True

    def _read_tile_response(self, request):
        """Reuse TLS across Esri imagery, roads and labels. Keep urllib for proxies and redirects."""
        limit = 8 * 1024 * 1024
        conn = None
        if request.host == "server.arcgisonline.com" and not urllib.request.getproxies().get("https"):
            with self._lock:
                if self._esri_idle:
                    last_used, conn = self._esri_idle.pop()
                    if time.monotonic() - last_used > 15:
                        conn.close()
                        conn = None
            conn = conn or http.client.HTTPSConnection(request.host, timeout=10)
            try:
                conn.request("GET", request.selector, headers=dict(request.header_items()))
                with conn.getresponse() as response:
                    if response.status == 200:
                        ctype = response.headers.get_content_type().lower()
                        data = response.read(limit + 1)
                        if len(data) <= limit and not response.will_close and conn.sock is not None:
                            with self._lock:
                                if not self._esri_closed:
                                    self._esri_idle.append((time.monotonic(), conn))
                                    conn = None
                        return ctype, data
                    if not 300 <= response.status < 400:
                        raise urllib.error.HTTPError(request.full_url, response.status, response.reason,
                                                     response.headers, None)
            except (http.client.RemoteDisconnected, BrokenPipeError, ConnectionResetError):
                # A previously idle connection may have been closed upstream.
                pass
            finally:
                if conn is not None:
                    conn.close()
        with urllib.request.urlopen(request, timeout=15) as response:
            return response.headers.get_content_type().lower(), response.read(limit + 1)

    def _download_tile(self, provider, z, x, y):
        cfg = TILE_PROVIDERS[provider]
        url = cfg["url"].format(z=z, x=x, y=y)
        request = urllib.request.Request(url, headers={
            "User-Agent": "PhotoAtlasLocal/1.3 (local personal photo map; on-demand tile cache)",
            "Accept": "image/png,image/jpeg,image/*;q=0.8",
        })
        last_error = "底图服务暂时不可用"
        for attempt in range(2):
            try:
                with self._gate:
                    content_type, data = self._read_tile_response(request)
                if data and len(data) <= 8 * 1024 * 1024 and content_type.startswith("image/"):
                    return data
                last_error = "底图服务返回了无效的瓦片数据"
            except urllib.error.HTTPError as exc:
                last_error = "底图服务返回 HTTP %d" % exc.code
                if exc.code not in (429, 500, 502, 503, 504):
                    break
            except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as exc:
                last_error = "无法连接底图服务（%s）" % type(exc).__name__
            if attempt == 0:
                time.sleep(0.4)
        raise TileFetchError(last_error)

    def get(self, provider, z, x, y, source="interactive"):
        """Return (bytes, content_type, state, etag).

        Interactive hits promote a prefetch entry. New tiles are returned even
        when full, but are only persisted while within the configured quota.
        """
        self.validate(provider, z, x, y)
        if source not in TILE_SOURCES:
            raise ValueError("未知的缓存来源")
        key = (provider, z, x, y)
        with self._lock:
            generation = self._clear_generation
            data = self._read_cached_locked(key)
            if data is not None:
                self._hits += 1
                if source == "prefetch":
                    self._prefetch_hits += 1
                elif self._sources.get(key) == "prefetch":
                    self._set_source_locked(key, "interactive")
                    self._promotions += 1
                return data, TILE_PROVIDERS[provider]["content_type"], "HIT", self.etag(data)
        with self._inflight_lock:
            event = self._inflight.get(key)
            leader = event is None
            if leader:
                event = threading.Event()
                self._inflight[key] = event
        if not leader:
            event.wait(timeout=25)
            with self._lock:
                data = self._read_cached_locked(key)
                if data is not None:
                    self._hits += 1
                    if source == "prefetch":
                        self._prefetch_hits += 1
                    elif self._sources.get(key) == "prefetch":
                        self._set_source_locked(key, "interactive")
                        self._promotions += 1
                    return data, TILE_PROVIDERS[provider]["content_type"], "HIT", self.etag(data)
            # The leader may have skipped storing (e.g. capacity); fetch directly.
            return self.get(provider, z, x, y, source)
        try:
            try:
                data = self._fetcher(provider, z, x, y)
                if not isinstance(data, (bytes, bytearray)) or not data:
                    raise TileFetchError("底图服务返回了空的瓦片")
            except TileFetchError:
                with self._lock:
                    self._errors += 1
                raise
            except Exception as exc:
                with self._lock:
                    self._errors += 1
                raise TileFetchError("加载底图瓦片失败（%s）" % type(exc).__name__)
            data = bytes(data)
            stored = self._store(key, data, source, generation)
            with self._lock:
                self._misses += 1
                if source == "prefetch":
                    self._prefetch_misses += 1
            state = "MISS" if source == "interactive" or stored else "SKIPPED"
            return data, TILE_PROVIDERS[provider]["content_type"], state, self.etag(data)
        finally:
            with self._inflight_lock:
                self._inflight.pop(key, None)
            event.set()

    def has(self, provider, z, x, y):
        with self._lock:
            return (provider, z, x, y) in self._entries

    def prefetch_allowed(self):
        with self._lock:
            return (self.max_bytes > 0 and self._total < self.max_bytes
                    and self._total < self._prefetch_limit_locked())

    def clear(self, scope="prefetch"):
        if scope not in ("prefetch", "all"):
            raise ValueError("未知的清理范围")
        with self._lock:
            self._clear_generation += 1
            keys = [key for key in self._entries if scope == "all" or self._sources.get(key) == "prefetch"]
            removed_bytes = 0
            for key in keys:
                size = self._entries.pop(key, 0)
                self._sources.pop(key, None)
                removed_bytes += size
                self._total -= size
                try:
                    self._path(*key).unlink()
                except OSError:
                    pass
                if self._conn is not None:
                    try:
                        self._conn.execute(
                            "DELETE FROM tiles WHERE provider=? AND z=? AND x=? AND y=?", key)
                    except sqlite3.Error:
                        self._errors += 1
            if self._conn is not None:
                try:
                    self._conn.commit()
                except sqlite3.Error:
                    self._errors += 1
            self._cleared_entries += len(keys)
            self._cleared_bytes += removed_bytes
            return {"ok": True, "scope": scope, "removed_entries": len(keys),
                    "removed_bytes": removed_bytes}

    def set_limit(self, max_bytes):
        new_limit = max(0, int(max_bytes))
        with self._lock:
            was_disabled = self.max_bytes <= 0
            self.max_bytes = new_limit
            if was_disabled and new_limit > 0:
                self._load_existing()
            return self.stats()

    def stats(self):
        with self._lock:
            prefetch_bytes = 0
            prefetch_entries = 0
            for key, size in self._entries.items():
                if self._sources.get(key) == "prefetch":
                    prefetch_bytes += size
                    prefetch_entries += 1
            ratio = (self._total / self.max_bytes) if self.max_bytes > 0 else 0
            if self.max_bytes <= 0:
                pressure = "disabled"
            elif self._total >= self.max_bytes:
                pressure = "full"
            elif self._total >= int(self.max_bytes * TILE_WARN_RATIO):
                pressure = "warning"
            elif self._total >= self._prefetch_limit_locked():
                pressure = "prefetch_paused"
            else:
                pressure = "ok"
            return {
                "ok": True,
                "entries": len(self._entries),
                "bytes": self._total,
                "max_bytes": self.max_bytes,
                "prefetch_high_water_bytes": self._prefetch_limit_locked(),
                "prefetch_bytes": prefetch_bytes,
                "prefetch_entries": prefetch_entries,
                "interactive_bytes": self._total - prefetch_bytes,
                "usage_ratio": round(ratio, 4),
                "pressure": pressure,
                "hits": self._hits,
                "misses": self._misses,
                "errors": self._errors,
                "promotions": self._promotions,
                "prefetch_hits": self._prefetch_hits,
                "prefetch_misses": self._prefetch_misses,
                "prefetch_capacity_skips": self._prefetch_capacity_skips,
                "skipped_writes": self._skipped_writes,
                "cleared_entries": self._cleared_entries,
                "cleared_bytes": self._cleared_bytes,
                "root": str(self.root),
            }

    def close(self):
        with self._lock:
            self._esri_closed = True
            for _, connection in self._esri_idle:
                connection.close()
            self._esri_idle.clear()
            if self._conn is not None:
                try:
                    self._conn.close()
                except sqlite3.Error:
                    pass
                self._conn = None


class TilePrefetcher(threading.Thread):
    """Low-priority background warmer driven by located GPS and browser idle state."""

    DETAIL_ZOOM = 15
    RATE_INTERVAL = 0.35
    STALE_REPORT_SECONDS = 8.0
    MAX_PLAN_TILES = 30000

    def __init__(self, cache, manager, enabled=True, rate_interval=None, stale_after=None):
        super().__init__(daemon=True, name="tile-prefetch")
        self.cache = cache
        self.manager = manager
        self.enabled = bool(enabled)
        self.rate_interval = self.RATE_INTERVAL if rate_interval is None else float(rate_interval)
        self.stale_after = self.STALE_REPORT_SECONDS if stale_after is None else float(stale_after)
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._lock = threading.RLock()
        self._activity = "idle" if enabled else "disabled"
        self._last_report = 0.0
        self._center = None
        self._zoom = None
        self._viewport = None
        self._maintenance = False
        self._queue = []
        self._queue_index = 0
        self._plan_sig = None
        self._planned_points = 0
        self._fetched = 0
        self._existing = 0
        self._errors = 0
        self._bytes_fetched = 0
        self._next_allowed = 0.0
        self._last_error = None
        self._state = "disabled" if not enabled else "waiting"

    def stop(self):
        self._stop_event.set()
        self._wake_event.set()
        if self.is_alive():
            self.join(timeout=2.5)

    def note_activity(self, payload):
        state = payload.get("state")
        if state not in ("idle", "interacting", "hidden"):
            raise ValueError("未知的预取活动状态")
        center = payload.get("center")
        zoom = payload.get("zoom")
        viewport = payload.get("viewport")
        parsed_center = parsed_viewport = None
        parsed_zoom = None
        if center is not None:
            if (not isinstance(center, (list, tuple)) or len(center) != 2
                    or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in center)
                    or not (-85.1 <= center[0] <= 85.1) or not (-540.0 <= center[1] <= 540.0)):
                raise ValueError("地图中心坐标无效")
            parsed_center = (float(center[0]), float(center[1]))
        if zoom is not None:
            if isinstance(zoom, bool) or not isinstance(zoom, (int, float)) or not math.isfinite(zoom):
                raise ValueError("地图缩放级别无效")
            parsed_zoom = max(0, min(19, int(round(zoom))))
        if viewport is not None:
            if (not isinstance(viewport, (list, tuple)) or len(viewport) != 2
                    or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in viewport)
                    or not (64 <= viewport[0] <= 12000 and 64 <= viewport[1] <= 12000)):
                raise ValueError("地图窗口尺寸无效")
            parsed_viewport = (int(round(viewport[0])), int(round(viewport[1])))
        with self._lock:
            self._activity = state
            self._last_report = time.monotonic()
            if parsed_center is not None:
                self._center = parsed_center
            if parsed_zoom is not None:
                self._zoom = parsed_zoom
            if parsed_viewport is not None:
                self._viewport = parsed_viewport
        self._wake_event.set()
        return {"ok": True, "state": state}

    def note_interactive_tile(self):
        with self._lock:
            self._activity = "interacting"
            self._last_report = time.monotonic()
        self._wake_event.set()

    def wake(self):
        self._wake_event.set()

    @staticmethod
    def _distance_km(a_lat, a_lon, b_lat, b_lon):
        p1, p2 = math.radians(a_lat), math.radians(b_lat)
        dp = p2 - p1
        dl = math.radians(b_lon - a_lon)
        h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
        return 6371.0088 * 2 * math.asin(min(1.0, math.sqrt(h)))

    @classmethod
    def _tile_xy(cls, lat, lon, z):
        n = 1 << z
        lat = max(-85.05112878, min(85.05112878, float(lat)))
        x = ((float(lon) + 180.0) / 360.0 * n)
        y = (1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0 * n
        return x, y

    @classmethod
    def viewport_tiles(cls, lat, lon, zoom, width, height, padding_tiles=0.5):
        """Tile coordinates covering a viewport centered on lat/lon at zoom."""
        z = max(0, min(int(zoom), TILE_PROVIDERS["streets"]["max_zoom"]))
        n = 1 << z
        cx, cy = cls._tile_xy(lat, lon, z)
        half_w = width / (2.0 * 256.0) + padding_tiles
        half_h = height / (2.0 * 256.0) + padding_tiles
        xmin = max(0, math.floor(cx - half_w))
        xmax = min(n - 1, math.floor(cx + half_w))
        ymin = max(0, math.floor(cy - half_h))
        ymax = min(n - 1, math.floor(cy + half_h))
        return [(x, y) for x in range(xmin, xmax + 1) for y in range(ymin, ymax + 1)]

    def build_plan(self, points, center, zoom, viewport):
        """Return deduplicated streets tiles, nearest photo views first."""
        width, height = viewport or (1100, 900)
        zoom = max(0, min(int(zoom if zoom is not None else 3), TILE_PROVIDERS["streets"]["max_zoom"]))
        center = center or (26.0, 88.0)
        tasks = []
        seen = set()

        def add(z, x, y):
            if len(tasks) >= self.MAX_PLAN_TILES:
                return False
            key = ("streets", z, x, y)
            if key not in seen:
                seen.add(key)
                tasks.append(key)
            return True

        # A thin halo around the current interactive view for smoother panning.
        for x, y in self.viewport_tiles(center[0], center[1], zoom, width, height, padding_tiles=1.4):
            add(zoom, x, y)

        # Individual photo views predicted when a card or marker is selected.
        unique = {}
        for lat, lon in points:
            unique[(round(float(lat), 6), round(float(lon), 6))] = (float(lat), float(lon))
        ranked = sorted(unique.values(),
                        key=lambda p: self._distance_km(center[0], center[1], p[0], p[1]))
        detail_zoom = self.DETAIL_ZOOM
        for lat, lon in ranked:
            for x, y in self.viewport_tiles(lat, lon, detail_zoom, width, height, padding_tiles=0.5):
                if not add(detail_zoom, x, y):
                    return tasks
        return tasks

    def _drop_plan_locked(self):
        self._queue = []
        self._queue_index = 0
        self._plan_sig = None
        self._planned_points = 0

    def clear_cache(self, scope):
        with self._lock:
            self._maintenance = True
            self._drop_plan_locked()
        self._wake_event.set()
        try:
            return self.cache.clear(scope)
        finally:
            with self._lock:
                self._maintenance = False
            self._wake_event.set()

    def notify_capacity_changed(self):
        self._wake_event.set()

    def run(self):
        while not self._stop_event.is_set():
            self._wake_event.wait(timeout=0.1)
            self._wake_event.clear()
            if self._stop_event.is_set():
                break
            try:
                self._tick()
            except Exception as exc:  # background warming must never kill the server
                with self._lock:
                    self._errors += 1
                    self._last_error = "%s: %s" % (type(exc).__name__, exc)
                    self._state = "error"
                self._stop_event.wait(0.5)

    def _tick(self):
        now = time.monotonic()
        with self._lock:
            if not self.enabled:
                self._state = "disabled"
                return
            if self._maintenance:
                self._state = "maintenance"
                return
            activity = self._activity
            last_report = self._last_report
            center, zoom, viewport = self._center, self._zoom, self._viewport
        scan = self.manager.status()
        token = scan.get("token")
        if (activity != "idle" or last_report <= 0 or now - last_report > self.stale_after):
            with self._lock:
                if self._plan_sig is not None and self._plan_sig[0] != token:
                    self._drop_plan_locked()
                if activity == "hidden":
                    self._state = "paused_hidden"
                elif activity == "interacting":
                    self._state = "paused_interacting"
                elif last_report <= 0 or now - last_report > self.stale_after:
                    self._state = "waiting"
                else:
                    self._state = "waiting"
            return
        points = self.manager.located_points(token)
        if not points or center is None or zoom is None or viewport is None:
            with self._lock:
                self._drop_plan_locked()
                self._state = "idle_no_points"
            return
        if not self.cache.prefetch_allowed():
            with self._lock:
                self._state = "capacity_high"
            return
        sig = (token, round(center[0], 5), round(center[1], 5), int(zoom), viewport[0], viewport[1], len(points))
        with self._lock:
            if sig != self._plan_sig:
                self._queue = self.build_plan(points, center, zoom, viewport)
                self._queue_index = 0
                self._plan_sig = sig
                self._planned_points = len(points)
            queue, index = self._queue, self._queue_index
        # Skip already-cached tiles without occupying the rate budget.
        while index < len(queue) and index - self._queue_index < 500:
            if self.cache.has(*queue[index]):
                index += 1
                with self._lock:
                    self._existing += 1
                    self._queue_index = index
            else:
                break
        if index >= len(queue):
            with self._lock:
                self._queue_index = index
                self._state = "complete"
            return
        if now < self._next_allowed:
            with self._lock:
                self._state = "prefetching"
            return
        key = queue[index]
        with self._lock:
            self._state = "prefetching"
        try:
            data, _ctype, result_state, _etag = self.cache.get(*key, source="prefetch")
        except TileFetchError as exc:
            with self._lock:
                self._errors += 1
                self._last_error = str(exc)
                self._next_allowed = time.monotonic() + min(30.0, max(1.0, self.rate_interval * (2 ** min(self._errors, 6))))
            return
        with self._lock:
            self._next_allowed = time.monotonic() + max(0.0, self.rate_interval)
            self._last_error = None
            if result_state == "SKIPPED":
                self._state = "capacity_high"
                return
            self._queue_index = index + 1
            if result_state == "HIT":
                self._existing += 1
            else:
                self._fetched += 1
                self._bytes_fetched += len(data)

    def stats(self):
        with self._lock:
            queued = len(self._queue)
            return {
                "ok": True,
                "enabled": self.enabled,
                "state": self._state,
                "activity": self._activity,
                "token": self._plan_sig[0] if self._plan_sig else None,
                "points": self._planned_points,
                "queued": queued,
                "processed": min(self._queue_index, queued),
                "fetched": self._fetched,
                "existing": self._existing,
                "errors": self._errors,
                "bytes_fetched": self._bytes_fetched,
                "last_error": self._last_error,
                "rate_interval_seconds": self.rate_interval,
                "detail_zoom": self.DETAIL_ZOOM,
                "stale_after_seconds": self.stale_after,
            }


class PhotoMapServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, address, manager, tile_cache_dir=None, tile_cache_bytes=None,
                 prefetch_enabled=True, prefetcher_rate=None, settings_path=None,
                 start_prefetcher=True, geocoder=None):
        self.manager = manager
        self.folder_picker = FolderPicker()
        self.geocoder = geocoder or ReverseGeocoder()
        self.amap_sdk = AMapSDK()
        self._settings_lock = threading.Lock()
        self.settings_path = Path(settings_path) if settings_path else (APP_DIR / "cache" / "cache-settings.json")
        if tile_cache_bytes is None:
            env_limit = os.environ.get("PHOTO_MAP_TILE_CACHE_MB")
            if env_limit is not None:
                try:
                    tile_cache_bytes = int(max(0.0, float(env_limit)) * 1024 * 1024)
                except ValueError:
                    tile_cache_bytes = int(DEFAULT_TILE_CACHE_MB * 1024 * 1024)
            else:
                saved = self._load_settings().get("tile_cache_bytes")
                if isinstance(saved, int) and not isinstance(saved, bool) and saved > 0:
                    tile_cache_bytes = saved
                else:
                    tile_cache_bytes = int(DEFAULT_TILE_CACHE_MB * 1024 * 1024)
        if tile_cache_dir is None:
            tile_cache_dir = os.environ.get("PHOTO_MAP_TILE_CACHE_DIR") or None
        self.tile_cache = TileCache(Path(tile_cache_dir) if tile_cache_dir else APP_DIR / "cache" / "tiles",
                                    tile_cache_bytes)
        if not prefetch_enabled or os.environ.get("PHOTO_MAP_PREFETCH", "1") == "0":
            prefetch_enabled = False
        self.prefetcher = TilePrefetcher(self.tile_cache, manager, enabled=prefetch_enabled,
                                         rate_interval=prefetcher_rate)
        try:
            super().__init__(address, Handler)
        except Exception:
            self.tile_cache.close()
            raise
        if start_prefetcher and prefetch_enabled:
            self.prefetcher.start()

    def _load_settings(self):
        try:
            data = json.loads(self.settings_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def set_tile_cache_limit_mb(self, limit_mb):
        if (isinstance(limit_mb, bool) or not isinstance(limit_mb, (int, float))
                or not math.isfinite(limit_mb) or not (1 <= limit_mb <= 1048576)):
            raise ValueError("缓存上限需为 1–1048576 MB 的数字")
        new_bytes = int(limit_mb * 1024 * 1024)
        stats = self.tile_cache.set_limit(new_bytes)
        with self._settings_lock:
            try:
                self.settings_path.parent.mkdir(parents=True, exist_ok=True)
                settings = self._load_settings()
                settings["tile_cache_bytes"] = new_bytes
                tmp = self.settings_path.with_name(self.settings_path.name + ".tmp")
                tmp.write_text(json.dumps(settings, ensure_ascii=False, indent=1), encoding="utf-8")
                os.replace(tmp, self.settings_path)
            except OSError:
                pass  # runtime limit still applies even if the local setting cannot be saved
        self.prefetcher.notify_capacity_changed()
        return stats

    def server_close(self):
        try:
            self.amap_sdk.configure()
            self.prefetcher.stop()
        finally:
            self.tile_cache.close()
            super().server_close()

    def handle_error(self, request, client_address):
        error = sys.exc_info()[1]
        if isinstance(error, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)):
            return  # the browser closed a connection; not an application error
        super().handle_error(request, client_address)


class Handler(BaseHTTPRequestHandler):
    server_version = "PhotoMap/1.0"
    protocol_version = "HTTP/1.1"

    @property
    def manager(self) -> ScanManager:
        return self.server.manager

    def log_message(self, fmt, *args):  # keep console quiet and clean
        pass

    # -- low-level responses ------------------------------------------------
    def _headers(self, status, content_type, length, extra=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if extra:
            for key, value in extra.items():
                self.send_header(key, value)
        self.end_headers()

    def _json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._headers(status, "application/json; charset=utf-8", len(body),
                      {"Cache-Control": "no-store"})
        if self.command != "HEAD":
            self.wfile.write(body)

    def _error(self, status, message):
        self._json(status, {"error": message})

    def _file(self, path: Path, cache_control="no-cache"):
        try:
            data = path.read_bytes()
        except OSError:
            self._error(HTTPStatus.NOT_FOUND, "找不到文件")
            return
        ctype = MIME_OVERRIDES.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        self._headers(HTTPStatus.OK, ctype, len(data), {"Cache-Control": cache_control})
        if self.command != "HEAD":
            self.wfile.write(data)

    # -- routing ------------------------------------------------------------
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        try:
            parsed = urlparse(self.path)
            path = unquote(parsed.path)
            if path in ("/", "/index.html"):
                self._file(STATIC_DIR / "index.html")
                return
            if path.startswith("/static/"):
                rel = path[len("/static/"):]
                target = (STATIC_DIR / rel).resolve()
                try:
                    target.relative_to(STATIC_DIR)
                except ValueError:
                    self._error(HTTPStatus.FORBIDDEN, "禁止访问")
                    return
                if not target.is_file():
                    self._error(HTTPStatus.NOT_FOUND, "找不到文件")
                    return
                self._file(target)
                return
            if path == "/api/status":
                geo = self.server.geocoder
                self._json(HTTPStatus.OK, dict(self.manager.status(), services=dict(geo.services(), amap_js=self.server.amap_sdk.configured)))
                return
            if path == "/api/tile-stats":
                self._json(HTTPStatus.OK, self.server.tile_cache.stats())
                return
            if path == "/api/cache-stats":
                payload = self.manager.cache_stats()
                payload["tiles"] = self.server.tile_cache.stats()
                payload["places"] = self.server.geocoder.stats()
                payload["prefetch"] = self.server.prefetcher.stats()
                self._json(HTTPStatus.OK, payload)
                return
            m = re.match(r"^/tiles/([a-z]+)/(\d+)/(\d+)/(\d+)$", path)
            if m:
                provider, z, x, y = m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4))
                self.server.prefetcher.note_interactive_tile()
                try:
                    data, content_type, cache_state, etag = self.server.tile_cache.get(provider, z, x, y)
                except ValueError as exc:
                    self._error(HTTPStatus.NOT_FOUND, str(exc))
                    return
                except TileFetchError as exc:
                    self._error(HTTPStatus.BAD_GATEWAY, str(exc))
                    return
                cache_headers = {
                    "Cache-Control": "public, max-age=2592000, immutable",
                    "ETag": etag,
                    "X-Tile-Cache": cache_state,
                }
                if self.headers.get("If-None-Match") == etag:
                    self.send_response(HTTPStatus.NOT_MODIFIED)
                    for key, value in cache_headers.items():
                        self.send_header(key, value)
                    self.end_headers()
                    return
                self._headers(HTTPStatus.OK, content_type, len(data), cache_headers)
                if self.command != "HEAD":
                    self.wfile.write(data)
                return
            if path == "/api/result":
                try:
                    payload = self.manager.result(None)
                    geo = self.server.geocoder
                    payload["services"] = dict(geo.services(), amap_js=self.server.amap_sdk.configured)
                    places = {}
                    for item in payload["items"]:
                        if not item.get("gps_warning"):
                            place = geo.cached(item["lat"], item["lon"])
                            if place:
                                places[item["id"]] = place
                    payload["places"] = places
                except RuntimeError as exc:
                    self._error(HTTPStatus.CONFLICT, str(exc))
                else:
                    self._json(HTTPStatus.OK, payload)
                return
            if path == "/api/export.csv":
                try:
                    data = self.manager.export_csv(None, self.server.geocoder)
                except RuntimeError as exc:
                    self._error(HTTPStatus.CONFLICT, str(exc))
                else:
                    self._headers(HTTPStatus.OK, "text/csv; charset=utf-8", len(data), {
                        "Content-Disposition": "attachment; filename=\"photo-map-points.csv\"",
                        "Cache-Control": "no-store",
                    })
                    if self.command != "HEAD":
                        self.wfile.write(data)
                return
            m = re.match(r"^/api/location/(\d+)/(\d+)$", path)
            if m:
                token, item_id = int(m.group(1)), int(m.group(2))
                try:
                    item = self.manager._item(token, item_id)
                    if item.get("gps_warning"):
                        raise GeocodeError(item["gps_warning"])
                    geo = self.server.geocoder
                    place = geo.cached(item["lat"], item["lon"])
                    if place is None:
                        if self.headers.get("X-Photo-Atlas") != "1":
                            raise GeocodeError("请在照片地图中查询")
                        place = dict(geo.lookup(item["lat"], item["lon"]), source="bdc")
                except KeyError as exc:
                    self._error(HTTPStatus.NOT_FOUND, str(exc.args[0]) if exc.args else "找不到照片")
                except GeocodeError as exc:
                    self._error(HTTPStatus.SERVICE_UNAVAILABLE, str(exc))
                else:
                    payload = {"ok": True, "id": item_id}
                    payload.update(place)
                    self._json(HTTPStatus.OK, payload)
                return
            m = re.match(r"^/api/image/(\d+)/(\d+)/(thumb|preview|original)$", path)
            if m:
                token, item_id, kind = int(m.group(1)), int(m.group(2)), m.group(3)
                try:
                    if kind == "original":
                        original, filename = self.manager.original_path(token, item_id)
                        self._stream_original(Path(original), filename)
                    else:
                        data = self.manager.image_bytes(token, item_id, kind)
                        self._headers(HTTPStatus.OK, "image/jpeg", len(data), {
                            "Cache-Control": "private, max-age=3600",
                        })
                        if self.command != "HEAD":
                            self.wfile.write(data)
                except KeyError as exc:
                    self._error(HTTPStatus.NOT_FOUND, str(exc.args[0]) if exc.args else "找不到图片")
                except (OSError, ValueError) as exc:
                    self._error(HTTPStatus.UNPROCESSABLE_ENTITY, "无法生成图片预览：%s" % exc)
                return
            self._error(HTTPStatus.NOT_FOUND, "页面不存在")
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except Exception as exc:  # pragma: no cover
            traceback.print_exc()
            try:
                self._error(HTTPStatus.INTERNAL_SERVER_ERROR, "服务器内部错误：%s" % exc)
            except Exception:
                pass

    def _stream_original(self, path: Path, filename: str):
        try:
            f = open(path, "rb")
        except OSError as exc:
            self._error(HTTPStatus.NOT_FOUND, "无法打开原文件：%s" % exc)
            return
        with f:
            size = os.fstat(f.fileno()).st_size
            ctype = MIME_OVERRIDES.get(path.suffix.lower()) or "application/octet-stream"
            self._headers(HTTPStatus.OK, ctype, size, {
                "Cache-Control": "no-store",
                "Content-Disposition": "inline; filename*=UTF-8''" + quote(filename),
            })
            if self.command == "HEAD":
                return
            while True:
                chunk = f.read(1024 * 256)
                if not chunk:
                    break
                self.wfile.write(chunk)

    def _geo_post(self, path, payload):
        origin = self.headers.get("Origin", "")
        if (self.headers.get("X-Photo-Atlas") != "1" or
                origin not in ("http://127.0.0.1:%s" % self.server.server_port,
                               "http://localhost:%s" % self.server.server_port)):
            self._error(HTTPStatus.FORBIDDEN, "请在本机照片地图中操作")
            return
        geo = self.server.geocoder
        if path == "/api/geo/js-config":
            try:
                self.server.amap_sdk.configure(payload.get("key"), payload.get("code"))
            except ValueError as exc:
                self._error(HTTPStatus.BAD_REQUEST, str(exc))
                return
            self._json(HTTPStatus.OK, {"amap_js": self.server.amap_sdk.configured})
            return
        if path == "/api/geo/interactive":
            url = self.server.amap_sdk.frame_url(self.server.server_port)
            if not url:
                self._error(HTTPStatus.BAD_REQUEST, "请先配置高德 JS API Key 和安全密钥")
                return
            self._json(HTTPStatus.OK, {"url": url})
            return
        if path == "/api/geo/config":
            key = payload.get("key")
            if not isinstance(key, str) or not re.fullmatch("[A-Za-z0-9_-]{8,128}|", key):
                self._error(HTTPStatus.BAD_REQUEST, "请检查高德 Web 服务 Key 格式")
                return
            geo.set_amap_key(key)
            self._json(HTTPStatus.OK, {"amap": bool(key)})
            return
        token, item_id = payload.get("token"), payload.get("id")
        if type(token) is not int or type(item_id) is not int:
            self._error(HTTPStatus.BAD_REQUEST, "照片编号无效")
            return
        try:
            item = self.manager._item(token, item_id)
            if item.get("gps_warning"):
                raise GeocodeError(item["gps_warning"])
            lat, lon = item["lat"], item["lon"]
            if path == "/api/geo/map":
                zoom = payload.get("zoom", 17)
                if type(zoom) is not int:
                    raise GeocodeError("缩放级别无效")
                view = [payload.get(k, default) for k, default in (("dx", 0), ("dy", 0),
                                                                   ("width", 880), ("height", 560))]
                if any(type(n) is not int for n in view) or not all(128 <= n <= 1024 for n in view[2:]):
                    raise GeocodeError("无效的高德地图视野")
                data = geo.amap_map(lat, lon, zoom, *view)
                mime = "image/png" if data.startswith(b"\x89PNG") else "image/jpeg"
                self._headers(HTTPStatus.OK, mime, len(data), {"Cache-Control": "no-store"})
                self.wfile.write(data)
                return
            source = payload.get("source")
            if source not in ("amap", "photon", "bdc"):
                raise GeocodeError("无效的地点来源")
            place = geo.lookup(lat, lon, source)
            self._json(HTTPStatus.OK, dict(place, source=source))
        except KeyError:
            self._error(HTTPStatus.NOT_FOUND, "找不到这张照片")
        except GeocodeError as exc:
            self._error(HTTPStatus.SERVICE_UNAVAILABLE, str(exc))

    def do_POST(self):
        try:
            path = urlparse(self.path).path
            if path not in ("/api/geo/interactive", "/api/geo/js-config", "/api/geo/config", "/api/geo/map", "/api/geo/query", "/api/scan", "/api/pick-folder", "/api/cancel", "/api/reveal",
                            "/api/prefetch/activity", "/api/cache/clean", "/api/cache/tile-limit"):
                self._error(HTTPStatus.NOT_FOUND, "接口不存在")
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                length = 0
            if length <= 0 or length > 65536:
                self._error(HTTPStatus.BAD_REQUEST, "请求格式无效")
                return
            try:
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                self._error(HTTPStatus.BAD_REQUEST, "请求格式无效")
                return
            if not isinstance(payload, dict):
                self._error(HTTPStatus.BAD_REQUEST, "请求格式无效")
                return
            if path.startswith("/api/geo/"):
                self._geo_post(path, payload)
                return
            if path == "/api/cancel":
                token = payload.get("token")
                if token is not None and (isinstance(token, bool) or not isinstance(token, int)):
                    self._error(HTTPStatus.BAD_REQUEST, "请求格式无效")
                    return
                self._json(HTTPStatus.OK, self.manager.cancel(token))
                return
            if path == "/api/prefetch/activity":
                try:
                    result = self.server.prefetcher.note_activity(payload)
                except ValueError as exc:
                    self._error(HTTPStatus.BAD_REQUEST, str(exc))
                else:
                    self._json(HTTPStatus.OK, result)
                return
            if path == "/api/cache/clean":
                scope = payload.get("scope")
                if scope not in ("prefetch", "all"):
                    self._error(HTTPStatus.BAD_REQUEST, "清理范围无效")
                    return
                result = self.server.prefetcher.clear_cache(scope)
                result["tiles"] = self.server.tile_cache.stats()
                result["prefetch"] = self.server.prefetcher.stats()
                self._json(HTTPStatus.OK, result)
                return
            if path == "/api/cache/tile-limit":
                try:
                    tile_stats = self.server.set_tile_cache_limit_mb(payload.get("limit_mb"))
                except ValueError as exc:
                    self._error(HTTPStatus.BAD_REQUEST, str(exc))
                else:
                    self._json(HTTPStatus.OK, {"ok": True, "tiles": tile_stats,
                                               "prefetch": self.server.prefetcher.stats()})
                return
            if path == "/api/reveal":
                token, item_id = payload.get("token"), payload.get("id")
                if any(isinstance(v, bool) or not isinstance(v, int) for v in (token, item_id)):
                    self._error(HTTPStatus.BAD_REQUEST, "请求格式无效")
                    return
                try:
                    original, _name = self.manager.original_path(token, item_id)
                    os.stat(original)
                except (KeyError, OSError):
                    self._error(HTTPStatus.NOT_FOUND, "这张照片已不在当前扫描结果中，请重新扫描")
                    return
                try:
                    reveal_in_file_manager(original)
                except Exception as exc:
                    self._error(HTTPStatus.INTERNAL_SERVER_ERROR, "无法打开文件资源管理器：%s" % exc)
                else:
                    self._json(HTTPStatus.OK, {"ok": True, "folder": os.path.dirname(original)})
                return
            if path == "/api/pick-folder":
                initial = payload.get("initial")
                try:
                    selected = self.server.folder_picker.pick(initial)
                except BlockingIOError as exc:
                    self._error(HTTPStatus.CONFLICT, str(exc))
                except RuntimeError as exc:
                    self._error(HTTPStatus.INTERNAL_SERVER_ERROR, str(exc))
                else:
                    if selected:
                        self._json(HTTPStatus.OK, {"path": selected})
                    else:
                        self._json(HTTPStatus.OK, {"cancelled": True})
                return
            folder = payload.get("folder")
            try:
                status = self.manager.start(folder)
            except ValueError as exc:
                self._error(HTTPStatus.BAD_REQUEST, str(exc))
                return
            self._json(HTTPStatus.OK, status)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except Exception as exc:  # pragma: no cover
            traceback.print_exc()
            try:
                self._error(HTTPStatus.INTERNAL_SERVER_ERROR, "服务器内部错误：%s" % exc)
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def _local_port_bindable(port, host="127.0.0.1"):
    """Probe a loopback TCP port without keeping it bound."""
    if isinstance(port, bool) or not isinstance(port, int) or not (1 <= port <= 65535):
        return False
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        probe.bind((host, port))
        return True
    except OSError:
        return False
    finally:
        probe.close()


def create_photo_map_server(manager, preferred_port=DEFAULT_PORT, **server_options):
    """Bind the preferred port range, then let the OS choose a free port.

    Windows may reserve whole ranges (WinError 10013) through excluded port
    ranges or dynamic port reservations. Probing first avoids repeatedly
    constructing the cache/server for ports the OS will never allow, and the
    OS-assigned fallback keeps the launcher working even if all 30 are blocked.
    """
    start = max(1, int(preferred_port))
    last_error = None
    for port in range(start, min(65535, start + PORT_FALLBACK_ATTEMPTS - 1) + 1):
        if not _local_port_bindable(port):
            continue
        try:
            return PhotoMapServer(("127.0.0.1", port), manager, **server_options)
        except OSError as exc:
            last_error = exc
    for _attempt in range(3):
        try:
            return PhotoMapServer(("127.0.0.1", 0), manager, **server_options)
        except OSError as exc:
            last_error = exc
    detail = ("%s（系统错误 %s）" % (last_error, getattr(last_error, "winerror", ""))
              if last_error else "没有可用端口")
    raise OSError("找不到可用本地端口：首选 %d 及其后 %d 个端口均不可绑定，系统自动分配也失败：%s"
                  % (start, PORT_FALLBACK_ATTEMPTS, detail))


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    parser = argparse.ArgumentParser(description="照片地图：把带 EXIF GPS 的照片标注到本地网页地图")
    parser.add_argument("folder", nargs="?", help="照片文件夹路径（可省略，在网页中输入）")
    parser.add_argument("--folder", "-f", dest="folder_opt", help="照片文件夹路径")
    parser.add_argument("--port", "-p", type=int, default=DEFAULT_PORT,
                        help="首选本地端口，默认 %d；不可用（含被 Windows 保留）时自动改试后续端口，仍失败则由系统分配" % DEFAULT_PORT)
    parser.add_argument("--no-browser", action="store_true", help="启动后不自动打开浏览器")
    parser.add_argument("--ask-folder", action="store_true", help="可选：启动时在终端询问照片文件夹路径（默认批处理与命令行都不询问）")
    parser.add_argument("--tile-cache-mb", type=float, default=None, metavar="MB",
                        help="本地底图瓦片缓存上限（MB），默认 2048（2 GB）；也可用环境变量 PHOTO_MAP_TILE_CACHE_MB")
    parser.add_argument("--no-tile-prefetch", action="store_true",
                        help="关闭空闲时根据照片 GPS 的后台瓦片预加载；也可用环境变量 PHOTO_MAP_PREFETCH=0")
    parser.add_argument("--render-cache-mb", type=float, default=None, metavar="MB",
                        help="缩略图/大图渲染结果的磁盘缓存上限（MB），默认 2048；0 表示关闭，也可用环境变量 PHOTO_MAP_RENDER_CACHE_MB")
    args = parser.parse_args(argv)
    folder = args.folder_opt or args.folder or os.environ.get("PHOTO_MAP_FOLDER") or None
    if args.ask_folder and not folder:
        try:
            print()
            print("  照片地图 · Photo Atlas")
            print("  " + "─" * 48)
            print("  请粘贴照片文件夹的完整路径，或直接把文件夹拖到本窗口，然后按回车。")
            print("  留空直接按回车：打开网页后再输入路径。")
            print()
            folder = input("  文件夹路径: ").strip() or None
        except (EOFError, KeyboardInterrupt):
            folder = None
            print()

    if not (STATIC_DIR / "index.html").is_file():
        print("错误：缺少 static/index.html，文件不完整。", file=sys.stderr)
        return 2
    if not HEIC_SUPPORT:
        print("提示：未加载 HEIC 解码组件，HEIC/HEIF 照片会显示为无法读取。", file=sys.stderr)

    render_cache = None
    if args.render_cache_mb is not None:
        render_cache = RenderedImageDiskCache(APP_DIR / "cache" / "renders",
                                              int(max(0.0, args.render_cache_mb) * 1024 * 1024))
    manager = ScanManager() if render_cache is None else ScanManager(render_cache=render_cache)
    if folder:
        try:
            manager.start(folder)
        except ValueError as exc:
            print("错误：%s" % exc, file=sys.stderr)
            return 2

    tile_cache_bytes = None
    if args.tile_cache_mb is not None:
        tile_cache_bytes = int(max(0.0, args.tile_cache_mb) * 1024 * 1024)
    try:
        httpd = create_photo_map_server(manager, args.port, tile_cache_bytes=tile_cache_bytes,
                                        prefetch_enabled=not args.no_tile_prefetch)
    except OSError as exc:
        print("错误：%s" % exc, file=sys.stderr)
        return 2
    actual_port = httpd.server_address[1]
    url = "http://127.0.0.1:%d/" % actual_port
    print("=" * 56)
    print("  %s 已启动" % APP_NAME)
    if actual_port != max(1, args.port):
        print("  提示：首选端口 %d 被占用或被 Windows 系统保留，已自动改用 %d。" % (args.port, actual_port))
    print("  浏览器访问：%s" % url)
    print("  仅在本机运行，不会上传照片。按 Ctrl+C 结束。")
    cache_stats = httpd.tile_cache.stats()
    print("  底图瓦片缓存：%s（上限 %.0f MB，已有 %.1f MB / %d 张）" % (
        cache_stats["root"], cache_stats["max_bytes"] / (1024 * 1024),
        cache_stats["bytes"] / (1024 * 1024), cache_stats["entries"]))
    if httpd.prefetcher.enabled:
        print("  后台瓦片预加载：已启用（仅在浏览器空闲时低速运行，达到 80% 高水位后停止预热）")
    else:
        print("  后台瓦片预加载：已关闭")
    manager_stats = manager.cache_stats()
    if manager_stats.get("history"):
        history_stats = manager_stats["history"]
        print("  照片历史缓存：%s（已有 %d 条，本次已命中 %d 次 / 未命中 %d 次）" % (
            history_stats["path"], history_stats["entries"], history_stats["hits"], history_stats["misses"]))
    if manager_stats.get("renders"):
        render_stats = manager_stats["renders"]
        print("  缩略图磁盘缓存：%s（上限 %.0f MB，已有 %.1f MB / %d 张）" % (
            render_stats["path"], render_stats["max_bytes"] / (1024 * 1024),
            render_stats["bytes"] / (1024 * 1024), render_stats["entries"]))
    print("=" * 56, flush=True)
    if not (args.no_browser or os.environ.get("PHOTO_MAP_NO_BROWSER")):
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever(poll_interval=0.3)
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        httpd.server_close()
        manager.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
