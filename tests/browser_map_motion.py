"""Optional offline Edge/Playwright regression test for map transitions."""
import io
import json
import sys
import tempfile
import threading
import time
from pathlib import Path

from playwright.sync_api import sync_playwright
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import photo_map as atlas


def picture(size, color):
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, "PNG")
    return out.getvalue()


def run(folder, baseline):
    geo = atlas.ReverseGeocoder(folder / "places.json", amap_key="fixture", bdc_key="")
    views = []

    def request(endpoint, params, image=False):
        if image:
            views.append(params["location"])
            time.sleep(.36)
            return picture(tuple(map(int, params["size"].split("*"))), "#cee1bc")
        if "convert" in endpoint:
            return {"locations": params["locations"]}
        if "geocode/regeo" in endpoint:
            return {"regeocode": {"formatted_address": "示例区示例街1号",
                                  "pois": [{"name": "示例车站", "distance": "25"}]}}
        raise AssertionError(endpoint)

    geo._request = request
    scanner = atlas.ScanManager(None, None)
    scanner.start(str(ROOT / "demo_photos"))
    for _ in range(300):
        if scanner.status()["state"] == "done":
            break
        time.sleep(.02)
    assert scanner.status()["located"] == 18
    for photo in scanner._items:
        photo.update(accuracy_m=7, direction=90, direction_ref="T")
    server = atlas.PhotoMapServer(("127.0.0.1", 0), scanner, folder / "tiles",
                                  prefetch_enabled=False, geocoder=geo)
    server.amap_sdk.configure()
    images = {key: picture((256, 256), color) for key, color in
              zip(("streets", "satellite", "labels", "roads"), ("#ddd", "#364d40", "#333", "#777"))}

    reject_satellite = False

    def tile(provider, *coords):
        if provider == "satellite" and reject_satellite:
            raise atlas.TileFetchError("unavailable")
        if provider != "streets":
            time.sleep(.12)
        return images[provider]

    server.tile_cache._fetcher = tile
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            page.set_default_timeout(7000)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.route("https://webapi.amap.com/maps**", lambda route: route.fulfill(
                path=str(ROOT / "tests" / "amap_fixture.js"), content_type="application/javascript"))
            page.goto("http://127.0.0.1:" + str(server.server_port))
            page.locator(".photo-card").first.wait_for()
            page.wait_for_timeout(550)
            empty_ms = page.evaluate("""async () => {
              const start = performance.now();
              document.querySelector('[data-basemap=satellite]').click();
              while (!document.querySelector('.leaflet-tile-loaded') && performance.now()-start < 4000)
                await new Promise(requestAnimationFrame);
              return Math.round(performance.now()-start);
            }""")
            page.wait_for_selector('img.leaflet-tile-loaded[src*="/satellite/"]')
            page.wait_for_timeout(1000)
            retained = page.evaluate("""() => {
              const old = [...document.querySelectorAll('img[src*="/satellite/"]')];
              document.querySelector('[data-basemap=hybrid]').click();
              return [old.filter(node => node.isConnected).length, old.length];
            }""")
            page.wait_for_selector('img.leaflet-tile-loaded[src*="/roads/"]')
            page.wait_for_selector('img.leaflet-tile-loaded[src*="/labels/"]')
            if baseline:
                page.click("#amap-view")
            else:
                page.click(".photo-card[data-id='0']")
                page.click(".photo-popup .popup-detail")
                page.click("#geo-map")
            page.wait_for_selector("#geo-map-image[src]")
            page.wait_for_timeout(300)
            page.mouse.move(780, 320)
            page.mouse.down()
            page.mouse.move(660, 320, steps=4)
            page.mouse.up()
            page.wait_for_timeout(80)
            dx = page.locator("#geo-map-image").evaluate("img => new DOMMatrix(getComputedStyle(img).transform).m41")
            page.wait_for_timeout(700)
            print("empty_ms", empty_ms, "satellite_retained", retained, "drag_dx_after_release", dx)
            if not baseline:
                assert empty_ms < 60 and retained[0] == retained[1] > 0 and abs(dx + 120) < 2
                assert len(views) == 2 and views[0] != views[1]
                page.locator("#geo-out").evaluate("btn => {btn.click(); btn.click(); btn.click()}")
                page.wait_for_timeout(700)
                assert len(views) == 3 and page.inner_text("#geo-level") == "14 级"
                page.click("#geo-center")
                page.wait_for_timeout(300)
                assert len(views) == 3, "returning to a cached view should not contact AMap"
                page.click("#geo-hide")
                page.evaluate("""() => {
                    for (const name of ["streets","satellite","streets","hybrid","streets"])
                        document.querySelector("[data-basemap=" + name + "]").click();
                }""")
                page.wait_for_timeout(650)
                assert page.locator(".leaflet-tile-pane > .leaflet-layer").count() == 1
                assert not page.locator(".map-incoming").count()
                assert page.locator('img[src*="/streets/"].leaflet-tile-loaded').count() > 0
                page.click(".photo-card[data-id='3']")
                page.wait_for_timeout(700)
                page.click(".photo-popup .place-query")
                page.wait_for_selector(".photo-popup .place-nearby")
                for selector in (".photo-popup", "#lb-place", "#amap-place"):
                    if selector == "#lb-place":
                        page.click(".popup-zoom")
                    elif selector == "#amap-place":
                        page.click("#lb-close")
                        page.click(".photo-popup .popup-detail")
                        page.click("#geo-map")
                    text = page.inner_text(selector)
                    assert "示例区示例街" in text and "示例车站" in text and "水平误差" in text, text
                    assert not page.is_visible("#geo-dialog")
                page.click("#geo-hide")
                assert "示例车站" in page.inner_text(".photo-card[data-id='3']")
                reject_satellite = True
                page.click("[data-basemap=satellite]")
                page.wait_for_selector("#tile-warning")
                assert page.locator("[data-basemap=streets].active").count() == 1
                assert page.locator('img[src*="/streets/"].leaflet-tile-loaded').count() > 0
                reject_satellite = False
                page.click("#retry-tiles")
                page.wait_for_selector('img.leaflet-tile-loaded[src*="/satellite/"]')
                page.wait_for_selector("#basemap-switch[aria-busy]", state="detached")
                assert page.locator("[data-basemap=satellite].active").count() == 1
                print("rapid zoom, cached view, rapid switching, inline locations and retry passed")
                static_calls = len(views)
                page.click("#amap-view")
                page.wait_for_selector("#js-form")
                assert not page.locator("#amap-stage iframe").count()
                page.fill("#js-key", "fixture-js-key")
                page.fill("#js-code", "fixture-js-code")
                page.click("#js-form button")
                page.wait_for_selector("#js-clear")
                page.click("#service-dialog footer button")
                page.click("#amap-view")
                page.wait_for_selector("#amap-stage iframe", state="attached")
                page.click("[data-basemap=hybrid]")
                page.wait_for_timeout(400)
                assert page.locator("[data-basemap=hybrid].active").count() == 1
                assert not page.locator("#amap-stage.visible").count()
                page.click("#amap-view")
                page.wait_for_selector("#amap-stage.visible")
                frame = page.locator("#amap-stage iframe").element_handle().content_frame()
                assert frame.evaluate("testMap.opts.dragEnable && testMap.opts.scrollWheel && testMap.opts.touchZoom")
                groups = frame.evaluate("deliveries[0]")
                assert sum(len(g["ids"]) for g in groups) == 18
                assert all(set(g) == {"key", "ids", "lat", "lon"} for g in groups)
                assert frame.evaluate("batches") == [len(groups)]
                assert len(views) == static_calls
                zoom = frame.evaluate("testMap.level")
                page.mouse.move(760, 230)
                page.mouse.wheel(0, -150)
                frame.wait_for_function("testMap.level === " + str(zoom + 1))
                center = page.inner_text("#sort-center-text")
                page.mouse.down()
                page.mouse.move(730, 230, steps=5)
                page.mouse.up()
                page.wait_for_function("text => document.querySelector('#sort-center-text').innerText !== text", arg=center)
                frame.evaluate("testMap.setZoomAndCenter(2, testMap.xy)")
                frame.locator(".pin").first.wait_for()
                frame.evaluate("Array.from(document.querySelectorAll('.pin')).find(pin => +pin.textContent > 1).click()")
                page.wait_for_selector("#cluster-filter-chip")
                assert int(page.inner_text("#cluster-filter-count")) >= 2
                page.click("#clear-cluster-filter")
                page.click(".photo-card[data-id='3']")
                page.wait_for_selector("#amap-preview .place-nearby")
                assert "示例车站" in page.inner_text("#amap-preview")
                point = next(g for g in groups if 3 in g["ids"])
                assert frame.evaluate("testMap.xy") == [point["lon"] + .01, point["lat"] + .01]
                page.click("#amap-dismiss")
                page.click("#fit-btn")
                name = scanner._items[3]["name"]
                page.fill("#search-input", name)
                frame.wait_for_function("deliveries.at(-1).flatMap(g=>g.ids).length === 1")
                frame.click(".pin")
                page.wait_for_selector("#amap-preview")
                page.click("#search-clear")
                frame.wait_for_function("deliveries.at(-1).flatMap(g=>g.ids).length === 18")
                page.click("[data-basemap=streets]")
                page.click("#amap-view")
                page.wait_for_selector("#amap-stage.visible")
                assert frame.evaluate("batches") == [len(groups)]
                assert len(views) == static_calls
                def large_album(route):
                    result = route.fetch().json()
                    photos = []
                    for i in range(84):
                        photos.append(dict(result["items"][0], id=i, name=f"fixture-{i}.jpg",
                                           lat=30.0 + min(i, 82) / 100, lon=120.0))
                    photos[0]["gps_warning"] = "未知坐标基准"
                    result["items"] = photos
                    route.fulfill(content_type="application/json", body=json.dumps(result))

                page.route("**/api/result?*", large_album)
                page.set_viewport_size({"width": 390, "height": 710})
                page.reload()
                page.click("#reopen-btn")
                page.wait_for_selector(".photo-card")
                page.fill("#search-input", "fixture-83.jpg")
                page.wait_for_function("document.querySelectorAll('.photo-card').length === 1")
                page.click("#collapse-btn")
                page.click("#amap-view")
                page.wait_for_selector("#amap-stage.visible")
                frame = page.locator("#amap-stage iframe").element_handle().content_frame()
                assert frame.evaluate("batches") == [1]
                page.click("#reopen-btn")
                page.click("#search-clear")
                frame.wait_for_function("batches.length === 4")
                page.wait_for_selector("#amap-status", state="hidden")
                assert frame.evaluate("batches") == [1, 40, 40, 1]
                assert frame.evaluate("deliveries.at(-1).some(p => p.ids.join() === '82,83')")
                assert "83 / 84" in page.text_content("#map-pill-text")
                page.click("#collapse-btn")
                frame.evaluate("testMap.setZoomAndCenter(18, testMap.xy)")
                frame.evaluate("document.querySelector('.pin[aria-label=\"2 张照片\"]').click()")
                page.wait_for_selector("#cluster-filter-chip")
                assert page.inner_text("#cluster-filter-count") == "2"
                page.click(".photo-card[data-id='83']")
                page.wait_for_selector("#amap-preview")
                assert page.locator("#amap-preview").bounding_box()["width"] < 390
                page.click("#amap-dismiss")
                page.set_viewport_size({"width": 1280, "height": 800})
                page.reload()
                page.wait_for_selector(".photo-card")
                page.fill("#search-input", "fixture-83.jpg")
                page.wait_for_function("document.querySelectorAll('.photo-card').length === 1")
                page.click("#amap-view")
                page.wait_for_selector("#amap-stage.visible")
                frame = page.locator("#amap-stage iframe").element_handle().content_frame()
                frame.evaluate("window.rejectGPS = true")
                page.click("#search-clear")
                page.wait_for_selector("#amap-stage iframe", state="detached")
                assert page.is_visible("[data-basemap=streets].active")
                print("filtered activation, batch limits, duplicate coordinates, datum exclusion and recovery passed")
                page.click("#geo-settings")
                page.click("#js-clear")
                page.wait_for_selector("#js-clear", state="hidden")
                assert page.is_visible("#amap-clear")
                print("interactive AMap: 18 photos, zoom, drag, cluster, list, popup, search, cache and disable passed")
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        scanner.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        run(Path(tmp), "--baseline" in sys.argv)
