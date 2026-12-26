**English** | [简体中文](README.zh-CN.md)

# Photo Atlas

**Pin your GPS-tagged travel photos on an interactive map — right from your own computer.**

Photo Atlas is a local photo-visualization tool: choose any folder and it recursively finds images, reads EXIF capture time, camera, altitude and GPS coordinates, and plots located photos on a zoomable map with switchable basemaps. Your originals are only read on this machine — they are never uploaded, modified, or moved.

![Photo Atlas overview: clustered map, distance sorting, administrative regions, and history cache hits](docs/preview.png)

> Every screenshot in this README was generated from the **synthetic demo photos** bundled with the repository. No real albums or personal data are shown.

## Location details

Photo popups, the lightbox and AMap show the address, nearby places and GPS readings inline. Satellite and hybrid share imagery, and switching base layers keeps the previous view visible during loading. The map shows a horizontal error circle and true-north bearing when recorded. Search and CSV include cached places. Photon is available for occasional manual lookups.

For **interactive AMap**, enter a [Web JS API key and security code](https://lbs.amap.com/api/javascript-api-v2/guide/abc/jscode) under map settings, or set both `PHOTO_MAP_AMAP_JS_KEY` and `PHOTO_MAP_AMAP_JS_CODE` before launch. Choose 高德 to pan, zoom and explore matching photos in clusters. This loads the online SDK and sends matching GPS coordinates to AMap for conversion, including new matches as you change the search. The SDK runs on a separate loopback origin. The local proxy supplies the security code. The map receives no images or filenames.

For address lookups and the single-photo neighborhood image in photo details, use a separate AMap **Web Service key** or set `PHOTO_MAP_AMAP_KEY`. For worldwide administrative labels set `PHOTO_MAP_BDC_KEY` and select BigDataCloud. Automatic address lookups are opt-in for the current page.

## Highlights

| Feature | What it does |
|---|---|
| Native folder picker | Opens the standard Windows folder-selection dialog. You can also paste a path or drag a folder onto the launcher |
| Recursive scanning | Finds images in subfolders: JPG, PNG, WebP, HEIC, HEIF, TIFF and more. The HEIC decoder is bundled |
| EXIF & GPS | Converts degrees/minutes/seconds to decimal degrees and handles south/west hemispheres, altitude below sea level, capture time, and camera make/model. Corrupt files and photos without GPS are counted separately |
| Interruptible scans | Click **Stop scanning** at any time. Photos already inspected are kept as clearly marked partial results; scan again later for a complete run |
| Interactive map | Street, satellite and hybrid layers with local tile caching, plus optional online AMap. All four support photo clustering, filtering and list navigation |
| Idle background warming | After GPS is read, the local backend can proactively cache predicted map views while you are idle: a halo around the current view, then detail views for located photos nearest the map center first. Interaction pauses warming immediately |
| Cluster-linked photo list | Click a numbered cluster to narrow the sidebar to its photos, then clear the filter whenever you like. Other map markers stay visible |
| Sort by map center | The sidebar orders photos by great-circle distance to the current map center, nearest first, and shows each distance. Reordering updates live while you drag or zoom |
| Location details | Focus at zoom 18. Inspect recorded horizontal error, camera direction, speed, GPS time, datum, and nearby places |
| Photo details & lightbox | Popups show a thumbnail, capture time, DMS and decimal coordinates, altitude, and region. The lightbox supports previous/next navigation, keyboard controls, and large touch-friendly buttons |
| Originals & Explorer | Open the original in your browser, or ask File Explorer to reveal the folder and select the original file. Files are never moved or rewritten |
| Search, report & CSV | Filter by filename, relative path, date, or camera model in real time. Review unlocated photos by reason. Export UTF-8 CSV with BOM for Excel or GIS tools |
| Local history cache | EXIF summaries and rendered thumbnails/previews for unchanged photos are cached on this machine, making rescans and revisits much faster |

For the complete operating guide, limitations, and detailed privacy notes, see [使用说明.md](使用说明.md) (in Chinese).

## Screenshots

### Photo details: capture info, region, and quick actions

Click a sidebar card or map pin to locate the photo and expand its cluster. The popup shows the complete thumbnail, relative path, capture time, coordinates, altitude, and administrative region, with direct buttons to reveal the folder or open the original.

![Photo popup for the Shanghai Bund: coordinates, altitude, region, and action buttons](docs/preview-popup.png)

### Immersive lightbox

The lightbox keeps the region, capture details, and actions visible. Browse with previous/next buttons, `←` / `→`, `Esc`, or large touch-friendly controls. Formats such as HEIC are converted server-side to browser-friendly JPEG.

![Lightbox showing the Bund demo poster, photo metadata, region, and Explorer action](docs/preview-lightbox.png)

### Click a cluster to focus the list

Numbers on the map show how many photos a cluster contains. Click one to keep only those photos in the sidebar. An orange filter chip with a **Clear filter** action appears, while every other map marker remains visible.

![After clicking the cluster numbered 4, the sidebar lists only Chengdu, Dali, Xi'an, and Lhasa](docs/preview-cluster.png)

### Interrupt a scan without losing partial results

Click **Stop scanning** while a scan is running. Photos already read stay in the stats, list, and map immediately; unprocessed images are not counted. The screenshot below shows a manual stop at `6 / 26` images.

![Interrupted scan state: 6 of 26 processed, with the six partial results still shown](docs/preview-interrupted.png)

## Quick start

### Requirements

- Windows 10 / 11 x64
- Python 3.12 with **Pillow** installed. The native folder picker also needs Python's bundled Tkinter
- The bundled `vendor/` directory provides `pillow-heif 1.9.0` and its HEIF decoder DLL; no separate HEIC install is needed
- Leaflet and the default interface are bundled locally. Only the optional interactive AMap view loads its SDK online.

### Launch

The easiest way is to double-click [启动照片地图.bat](启动照片地图.bat). It starts the local service and opens the web page directly—no path prompt. Use **Choose** (or paste a path) in the page to pick a photo folder. You can also drag a folder onto the launcher to open it immediately.

From PowerShell:

```powershell
git clone https://github.com/MrmoLabs/photo-atlas.git
cd photo-atlas

# Scan a photo folder and open the browser automatically
python photo_map.py --folder "D:\Photos\Travel"

# Do not open a browser automatically; choose a port
python photo_map.py --folder "D:\Photos\Travel" --port 18765 --no-browser
```

Useful options:

| Option | Purpose |
|---|---|
| `--folder` / `-f` | Photo folder to scan at startup |
| `--port` / `-p` | Preferred port, default `18765`. If busy or reserved by Windows, the next available ports are tried automatically, then an OS-assigned free port |
| `--no-browser` | Do not open a browser automatically |
| `--tile-cache-mb` | Disk-cache limit for basemap tiles, default `2048 MB` (2 GB); `0` disables disk caching. The value can also be changed from the web UI |
| `--no-tile-prefetch` | Disable idle background tile warming; can also be set with `PHOTO_MAP_PREFETCH=0` |
| `--render-cache-mb` | Disk-cache limit for rendered thumbnails/previews, default `2048 MB` (2 GB); `0` disables disk caching |

The server listens only on `127.0.0.1` and is not exposed to your LAN or the internet.

### Try the built-in demo

`demo_photos/` contains 26 travel-poster-style images drawn locally with Pillow: 18 with valid GPS, 4 without GPS, 2 with invalid GPS, and 2 corrupt or empty files.

```powershell
python photo_map.py --folder demo_photos
```

To regenerate the synthetic photos, run `python tests/make_demo_photos.py`. Everything is generated locally; no images are downloaded.

## Local caches and performance

Photo Atlas never uploads originals or copies of them to the network. It does keep several kinds of derived cache under the local `cache/` directory to avoid repeated work; all can be deleted at any time:

| Cache | Location | Default limit / invalidation |
|---|---|---|
| EXIF history summaries | `cache/photo-history.sqlite3` | Up to 200,000 entries. Validated against absolute path, byte size, and `mtime_ns`; a changed file is read again. Unreadable files are not cached |
| Rendered thumbnails / previews | `cache/renders/` | **2 GB (2048 MB) LRU by default.** The key includes path, size, `mtime_ns`, render kind, and render version; filenames are hashes |
| Basemap tiles | `cache/tiles/` | **2 GB (2048 MB) unified quota by default; no automatic LRU eviction.** Background warming stops at 80% (about 1.6 GB) so the rest stays available for interactive browsing. At 90%+ the sidebar warns you; when full, new tiles still display but are not written until you free space or raise the limit. A small SQLite index records whether each tile came from browsing or prefetch |
| Places | `cache/geocode-cache.json` | Administrative labels use four decimals. Detailed addresses and nearby places use provider-specific six-decimal keys |

On a local library with thousands of photos, building the history cache reduced a rescan from well over ten seconds to about 0.6 seconds. Reopening the same map area serves every tile from the local disk cache, and rendered thumbnails remain reusable after a server restart. See [使用说明.md](使用说明.md) for detailed benchmarks and environment notes (in Chinese).

### Background tile warming and capacity controls

- **When it runs:** only while the page is visible, the browser has reported no user interaction for about 2.5 seconds, and no foreground tile request is pending. Any map drag, zoom, click, wheel, key press, or hidden tab pauses the worker; stale browser heartbeats also pause it.
- **What it predicts:** a thin halo around the current view for smoother panning, followed by the individual photo-detail view (`z15`) for each located photo, nearest to the current map center first. Tiles are deduplicated across nearby photos and already-cached tiles are skipped. The worker uses one low-rate request at a time and only standard streets tiles by default; satellite imagery is not prefetched.
- **No silent eviction:** existing tiles are never deleted to make room. At the 80% high-water mark background warming pauses. At 90% a persistent yellow notice appears with **Clear prefetched tiles / Clear all tiles / Expand**. At 100% it turns red and new tiles are served without being saved.
- **Cleanup and expansion:** clearing prefetched tiles keeps tiles you actually browsed. Expansion takes effect immediately and is saved in local `cache/cache-settings.json`; an explicit `--tile-cache-mb` or `PHOTO_MAP_TILE_CACHE_MB` still takes precedence at startup.
- **Status:** `/api/cache-stats` reports `tiles` (bytes, quota, pressure, prefetch bytes, hit/miss/promotion counters, skipped writes) and `prefetch` (state, points, plan size, processed, fetched, existing, errors).

## Privacy and data boundaries

- **Originals are never uploaded.** Photos are only read on this machine; EXIF is not written back, and files are never copied or moved.
- **Place labels default to local cache only.** Manual queries and opt-in automatic lookups send coordinates to the chosen provider. AMap, Photon and BigDataCloud receive no images or filenames.
- **Basemaps require a network request.** On first visit to a new area, the local backend requests tiles from OpenStreetMap / Esri. Cached tiles are preferred afterward and remain available offline. When idle background warming is enabled, predicted areas derived from photo GPS may be requested **before you open those photos**; only tile coordinates are sent, never photo files. Use `--no-tile-prefetch` or `PHOTO_MAP_PREFETCH=0` to disable it.
- **Caches are sensitive derived data.** The history SQLite database stores paths, times, camera details, and coordinates in plain text; the render directory holds thumbnails generated from originals. They stay in the local `cache/` directory and are **never committed to Git or pushed to GitHub**. Stop the server and delete the whole `cache/` directory to rebuild from scratch.
- This GitHub repository contains only source code, tests, documentation, third-party dependencies, and synthetic demo photos generated by script.

## Tests

```powershell
python -m unittest discover -s tests -p "test_*.py" -v
```

The unit/integration tests cover GPS metadata, provider responses, coordinate conversion, CSV, basemap writes, no-eviction quotas, the 80% prefetch high-water mark, source promotion and persistence, scoped cleanup and expansion; idle/interaction/hidden pauses, staleness, new-scan cancellation, rate limiting and tile-plan prioritization; service APIs and saved settings; occupied/reserved port probing and OS-assigned fallback; photo-history cache hits/invalidation, corrupt-database recovery and rendered-image caching; and persistent resolved-place caching plus the 2 GB render-cache default. Tests use synthetic or tiny in-memory tiles and require no internet access.

## Project layout

```text
photo-map/
├─ photo_map.py             Backend: scanning, EXIF, local HTTP server, tile/history caches, CSV
├─ geodata.py              Place providers, coordinate conversion and cache
├─ amap_sdk.py             Local AMap SDK and security proxy
├─ amap_frame/             Isolated interactive AMap frame
├─ folder_dialog.py         Windows native folder-picker helper
├─ 启动照片地图.bat         Double-click launcher
├─ static/                  Vanilla HTML / CSS / JS and bundled Leaflet assets
├─ vendor/                  pillow-heif and HEIF decoder DLLs
├─ demo_photos/             Synthetic demo photos (not a real album)
├─ docs/                    README and guide screenshots
├─ tests/                   Demo generator and unit tests
├─ cache/                   Created only at runtime; Git-ignored and absent from the repo
├─ 使用说明.md              Full Chinese guide: features, privacy, limits, and validation notes
├─ README.md                English README (default on GitHub)
└─ README.zh-CN.md          Chinese README
```

## Third-party components

- [Leaflet 1.9.4](https://leafletjs.com/) (BSD-2-Clause) and [Leaflet.markercluster 1.5.3](https://github.com/Leaflet/Leaflet.markercluster) (MIT). License files are in `static/vendor/leaflet/`.
- [pillow-heif 1.9.0](https://github.com/bigcat88/pillow_heif) (BSD-3-Clause) and its bundled decoding components. See `vendor/pillow_heif-1.9.0.dist-info/licenses/`.
- Basemap data and imagery are provided by OpenStreetMap contributors, Esri, and their data providers. Attribution remains visible on the map; follow each provider's terms of service when using the app.
