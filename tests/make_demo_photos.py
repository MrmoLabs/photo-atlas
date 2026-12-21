#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate synthetic, GPS-tagged travel-poster images used to test 照片地图.

Everything is drawn locally with Pillow; no external photos are downloaded.
Run:  python tests/make_demo_photos.py [output_dir]
"""
from __future__ import annotations

import io
import math
import random
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "vendor"))

from PIL import Image, ImageDraw, ImageFont, ExifTags  # noqa: E402
from PIL.TiffImagePlugin import IFDRational  # noqa: E402

import pillow_heif  # noqa: E402

W, H = 1200, 800
FONT_BOLD = r"C:\Windows\Fonts\msyhbd.ttc"
FONT_REG = r"C:\Windows\Fonts\msyh.ttc"


def mix(c1, c2, t):
    t = max(0.0, min(1.0, t))
    return tuple(int(round(c1[i] + (c2[i] - c1[i]) * t)) for i in range(3))


def gradient(img, top, bottom):
    px = img.load()
    for y in range(H):
        t = y / (H - 1)
        t = t * t * (3 - 2 * t) * 0.35 + t * 0.65
        color = mix(top, bottom, t)
        for x in range(W):
            px[x, y] = color


def draw_ridge(draw, rng, base_y, amp, color):
    points = [(-20, H + 20), (-20, base_y)]
    x = -20
    y = base_y + rng.uniform(-0.08, 0.08) * amp
    points.append((x, y))
    while x < W + 20:
        span = rng.uniform(130, 250)
        nx = min(W + 30, x + span)
        peak_x = x + span * rng.uniform(0.35, 0.65)
        peak_y = base_y - rng.uniform(amp * 0.35, amp)
        points.append((peak_x, peak_y))
        y = base_y + rng.uniform(-0.12, 0.08) * amp
        points.append((nx, y))
        x = nx
    points += [(W + 30, H + 20)]
    draw.polygon(points, fill=color)
    return points


def draw_skyline(draw, rng, color, window_color, base_y, height, horizon):
    x = rng.uniform(-20, 20)
    while x < W + 20:
        bw = rng.uniform(38, 96)
        bh = rng.uniform(height * 0.28, height)
        top = base_y - bh
        draw.rectangle((x, top, x + bw, H), fill=color)
        style = rng.random()
        if style < 0.28:
            draw.rectangle((x + bw * 0.44, top - bh * 0.22, x + bw * 0.56, top), fill=color)
            draw.line((x + bw * 0.5, top - bh * 0.48, x + bw * 0.5, top - bh * 0.2), fill=color, width=3)
        elif style < 0.48:
            draw.polygon([(x, top), (x + bw, top), (x + bw * 0.5, top - bh * 0.26)], fill=color)
        if bh > 100 and rng.random() < 0.8:
            cols = max(2, int(bw // 20))
            rows = max(3, int(bh // 30))
            for r in range(rows):
                for c in range(cols):
                    if rng.random() < 0.47:
                        wx = x + 8 + c * ((bw - 16) / cols)
                        wy = top + 13 + r * 25
                        draw.rectangle((wx, wy, wx + 6, wy + 10), fill=window_color)
        x += bw + rng.uniform(1, 10)


def artwork(palette, cn_title, en_title, seed):
    rng = random.Random(seed)
    kind = palette["kind"]
    img = Image.new("RGB", (W, H), palette["sky_top"])
    gradient(img, palette["sky_top"], palette["sky_bottom"])

    # Sun and soft glow
    sx = W * rng.uniform(0.63, 0.8)
    sy = H * rng.uniform(0.22, 0.34)
    radius = rng.uniform(46, 76)
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    for mult, alpha in [(3.4, 22), (2.4, 30), (1.7, 50), (1.25, 75)]:
        r = radius * mult
        gd.ellipse((sx - r, sy - r * 0.82, sx + r, sy + r * 0.82), fill=palette["sun"] + (alpha,))
    img = Image.alpha_composite(img.convert("RGBA"), glow).convert("RGB")
    d = ImageDraw.Draw(img)
    d.ellipse((sx - radius, sy - radius, sx + radius, sy + radius), fill=palette["sun"])

    # Thin clouds
    for _ in range(4):
        cx = rng.uniform(40, W - 240)
        cy = rng.uniform(110, 320)
        cw = rng.uniform(90, 250)
        cc = mix(palette["sky_bottom"], (255, 255, 255), 0.42)
        d.rounded_rectangle((cx, cy, cx + cw, cy + 9), radius=5, fill=cc)
        d.rounded_rectangle((cx + cw * 0.18, cy - 9, cx + cw * 0.68, cy + 3), radius=6, fill=cc)

    if kind == "water":
        horizon = H * rng.uniform(0.55, 0.61)
        draw_ridge(d, rng, horizon + 12, 138, palette["far"])
        draw_ridge(d, rng, horizon + 42, 82, palette["mid"])
    elif kind == "city":
        horizon = H * 0.68
        draw_ridge(d, rng, horizon - 180, 120, palette["far"])
    else:
        horizon = H * 0.67
        draw_ridge(d, rng, horizon, 165, palette["far"])
        draw_ridge(d, rng, horizon + 55, 128, palette["mid"])
        draw_ridge(d, rng, horizon + 128, 92, palette["near"])

    if kind == "water":
        # Sea gradient
        for y in range(int(horizon), H):
            t = max(0.0, (y - horizon) / (H - horizon))
            color = mix(palette["far"], palette["near"], t ** 0.82)
            d.line((0, y, W, y), fill=color)
        # Sun reflection
        for _ in range(32):
            ry = rng.uniform(horizon + 6, H - 12)
            spread = 36 + (ry - horizon) * 0.5
            rx = sx + rng.uniform(-spread, spread)
            rw = rng.uniform(12, 60) * (0.45 + (ry - horizon) / (H - horizon))
            color = mix(palette["sun"], palette["far"], rng.uniform(0.08, 0.42))
            d.rounded_rectangle((rx - rw, ry, rx + rw, ry + rng.uniform(2.5, 5.5)), radius=2, fill=color)
        # Gentle waves
        for _ in range(26):
            wy = rng.uniform(horizon + 18, H - 45)
            wx = rng.uniform(-40, W)
            ww = rng.uniform(40, 150)
            color = mix(palette["sky_bottom"], palette["near"], 0.26)
            d.arc((wx, wy, wx + ww, wy + 22), 198, 342, fill=color, width=2)
        # A small sailboat
        bx, by = W * rng.uniform(0.19, 0.34), horizon + rng.uniform(50, 108)
        boat = palette["near"]
        d.polygon([(bx - 46, by), (bx + 52, by), (bx + 36, by + 14), (bx - 34, by + 14)], fill=boat)
        d.line((bx, by, bx, by - 92), fill=boat, width=3)
        d.polygon([(bx + 4, by - 88), (bx + 4, by - 14), (bx + 48, by - 14)], fill=palette["sun"])
        d.polygon([(bx - 4, by - 76), (bx - 4, by - 16), (bx - 34, by - 16)], fill=palette["sky_bottom"])

    if kind == "city":
        draw_skyline(d, rng, palette["mid"], mix(palette["sun"], palette["mid"], 0.55), H * 0.72 + 22, 215, horizon)
        draw_skyline(d, rng, palette["near"], mix(palette["sun"], palette["near"], 0.36), H + 25, 310, horizon)
    elif kind == "mountain":
        # Tiny birds
        for _ in range(5):
            bx, by = W * rng.uniform(0.15, 0.58), H * rng.uniform(0.23, 0.43)
            s = rng.uniform(5, 9)
            d.line((bx - s, by, bx, by - s * 0.6, bx + s, by), fill=palette["near"], width=2, joint="curve")
    elif kind == "water" and palette.get("city_water"):
        draw_skyline(d, rng, palette["near"], mix(palette["sun"], palette["near"], 0.5), horizon + 4, 140, horizon)

    # Subtle foreground frame for readability
    shade = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shade)
    for i in range(250):
        alpha = int(126 * (i / 250) ** 1.7)
        sd.line((0, H - 250 + i, W, H - 250 + i), fill=(8, 16, 26, alpha))
    img = Image.alpha_composite(img.convert("RGBA"), shade).convert("RGB")
    d = ImageDraw.Draw(img)

    cn_font = ImageFont.truetype(FONT_BOLD, 78)
    en_font = ImageFont.truetype(FONT_BOLD, 23)
    tag_font = ImageFont.truetype(FONT_REG, 22)
    x0, y0 = 70, H - 208
    d.rounded_rectangle((x0, y0 + 8, x0 + 76, y0 + 14), radius=3, fill=palette["accent"])
    d.text((x0 + 94, y0 - 4), "TRAVEL NOTES", font=en_font, fill=(255, 255, 255, 220))
    d.text((x0 - 3, y0 + 32), cn_title, font=cn_font, fill=(255, 255, 255), stroke_width=1, stroke_fill=(15, 25, 35))
    d.text((x0 + 2, y0 + 138), en_title, font=tag_font, fill=(240, 240, 240))
    return img


PALETTES = {
    "shanghai": dict(kind="city", sky_top=(83, 116, 166), sky_bottom=(255, 174, 122), sun=(255, 226, 170), far=(185, 115, 128), mid=(110, 75, 107), near=(37, 39, 71), accent=(255, 142, 96)),
    "hangzhou": dict(kind="water", city_water=False, sky_top=(153, 214, 212), sky_bottom=(245, 241, 221), sun=(255, 247, 209), far=(123, 173, 162), mid=(78, 142, 130), near=(31, 86, 88), accent=(247, 166, 110)),
    "chengdu": dict(kind="mountain", sky_top=(166, 195, 165), sky_bottom=(238, 236, 211), sun=(255, 246, 208), far=(157, 177, 153), mid=(105, 136, 112), near=(54, 82, 69), accent=(244, 175, 112)),
    "dali": dict(kind="water", city_water=False, sky_top=(89, 164, 222), sky_bottom=(204, 237, 246), sun=(255, 249, 216), far=(122, 165, 197), mid=(73, 124, 165), near=(26, 69, 101), accent=(255, 169, 110)),
    "lhasa": dict(kind="mountain", sky_top=(67, 142, 214), sky_bottom=(204, 235, 251), sun=(255, 250, 216), far=(154, 174, 202), mid=(111, 124, 157), near=(71, 67, 103), accent=(255, 149, 91)),
    "xian": dict(kind="city", sky_top=(231, 169, 112), sky_bottom=(253, 230, 186), sun=(255, 245, 210), far=(213, 153, 103), mid=(168, 107, 77), near=(83, 48, 50), accent=(255, 126, 84)),
    "tokyo": dict(kind="city", sky_top=(228, 149, 185), sky_bottom=(255, 232, 213), sun=(255, 246, 218), far=(221, 147, 170), mid=(171, 103, 135), near=(91, 62, 94), accent=(255, 143, 150)),
    "kyoto": dict(kind="mountain", sky_top=(231, 154, 107), sky_bottom=(255, 229, 191), sun=(255, 243, 191), far=(204, 126, 109), mid=(157, 79, 80), near=(86, 44, 58), accent=(255, 191, 112)),
    "hongkong": dict(kind="water", city_water=True, sky_top=(48, 76, 126), sky_bottom=(252, 162, 148), sun=(255, 223, 174), far=(144, 98, 145), mid=(88, 63, 117), near=(29, 28, 65), accent=(255, 120, 133)),
    "paris": dict(kind="city", sky_top=(171, 152, 211), sky_bottom=(255, 221, 202), sun=(255, 242, 212), far=(181, 159, 200), mid=(132, 111, 166), near=(65, 58, 103), accent=(255, 159, 116)),
    "london": dict(kind="water", city_water=True, sky_top=(115, 149, 183), sky_bottom=(223, 233, 238), sun=(255, 247, 222), far=(132, 153, 172), mid=(86, 111, 134), near=(35, 55, 77), accent=(255, 172, 119)),
    "newyork": dict(kind="city", sky_top=(70, 100, 148), sky_bottom=(248, 165, 119), sun=(255, 231, 178), far=(179, 103, 114), mid=(111, 74, 110), near=(31, 34, 64), accent=(255, 142, 93)),
    "sydney": dict(kind="water", city_water=True, sky_top=(72, 177, 214), sky_bottom=(221, 245, 236), sun=(255, 244, 197), far=(92, 177, 183), mid=(54, 146, 161), near=(20, 85, 108), accent=(255, 169, 104)),
    "rio": dict(kind="mountain", sky_top=(248, 137, 115), sky_bottom=(255, 220, 160), sun=(255, 247, 208), far=(177, 109, 153), mid=(124, 75, 124), near=(45, 40, 86), accent=(255, 196, 108)),
    "capetown": dict(kind="mountain", sky_top=(84, 168, 217), sky_bottom=(247, 238, 205), sun=(255, 248, 213), far=(154, 184, 190), mid=(109, 143, 155), near=(53, 81, 98), accent=(255, 177, 111)),
    "reykjavik": dict(kind="mountain", sky_top=(107, 156, 191), sky_bottom=(225, 238, 244), sun=(255, 251, 234), far=(158, 184, 204), mid=(113, 143, 170), near=(54, 78, 104), accent=(255, 176, 128)),
}


def to_dms(value):
    ref = ("S" if value < 0 else "N")
    a = abs(value)
    d = int(a)
    mf = (a - d) * 60
    m = int(mf)
    s = (mf - m) * 60
    return ref, (IFDRational(d, 1), IFDRational(m, 1), IFDRational(int(round(s * 10000)), 10000))


def build_exif(meta):
    exif = Image.Exif()
    make, model = meta["camera"].split(" ", 1)
    exif[271] = make
    exif[272] = model
    exif[306] = meta["dt"].replace("-", ":")
    exif[40961] = 1  # sRGB
    exif_ifd = exif.get_ifd(ExifTags.IFD.Exif)
    exif_ifd[36867] = meta["dt"].replace("-", ":")
    exif_ifd[36868] = meta["dt"].replace("-", ":")
    exif_ifd[40962] = W
    exif_ifd[40963] = H
    gps = exif.get_ifd(ExifTags.IFD.GPSInfo)
    lat_ref, lat = to_dms(meta["lat"])
    lon_ref, lon = to_dms(meta["lon"])
    if meta["lon"] < 0:
        lon_ref = "W"
    elif meta["lon"] >= 0:
        lon_ref = "E"
    gps[1] = lat_ref
    gps[2] = lat
    gps[3] = lon_ref
    gps[4] = lon
    gps[5] = b"\x00"
    gps[6] = IFDRational(int(round(meta["alt"] * 100)), 100)
    return exif


def photo(path, palette_key, cn_title, en_title, seed, exif_meta=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    img = artwork(PALETTES[palette_key], cn_title, en_title, seed)
    ext = path.suffix.lower()
    exif = build_exif(exif_meta) if exif_meta else None
    if ext in (".jpg", ".jpeg"):
        img.save(path, "JPEG", quality=87, optimize=True, progressive=True, exif=exif or b"")
    elif ext == ".png":
        img.save(path, "PNG", optimize=True, exif=exif)
    elif ext == ".webp":
        img.save(path, "WEBP", quality=86, method=4, exif=exif)
    elif ext in (".heic", ".heif"):
        pillow_heif.from_pillow(img).save(path, quality=78, exif=exif)
    else:
        raise ValueError("unsupported demo extension: " + ext)


DEMOS = [
    # 2024 / 春·江南
    dict(path="2024/春·江南/上海·外滩的黄昏.jpg", palette="shanghai", cn="上海 · 外滩", en="THE BUND · SHANGHAI", lat=31.2397, lon=121.4906, alt=4.2, dt="2024-04-06 17:42:10", camera="Apple iPhone 15 Pro"),
    dict(path="2024/春·江南/上海·豫园的清晨.png", palette="hangzhou", cn="上海 · 豫园", en="YU GARDEN · SHANGHAI", lat=31.2272, lon=121.4921, alt=6.5, dt="2024-04-07 08:15:30", camera="Apple iPhone 15 Pro"),
    dict(path="2024/春·江南/上海·武康路的梧桐.webp", palette="shanghai", cn="上海 · 武康路", en="WUKANG ROAD · SHANGHAI", lat=31.2046, lon=121.4342, alt=7.1, dt="2024-04-07 15:20:00", camera="SONY ILCE-7M4"),
    dict(path="2024/春·江南/杭州·西湖的晨雾.jpg", palette="hangzhou", cn="杭州 · 西湖", en="WEST LAKE · HANGZHOU", lat=30.2431, lon=120.1500, alt=15.0, dt="2024-04-08 06:58:12", camera="SONY ILCE-7M4"),
    # 2024 / 夏·西南
    dict(path="2024/夏·西南/成都·宽窄巷子.jpg", palette="chengdu", cn="成都 · 宽窄巷子", en="KUANZHAI ALLEY · CHENGDU", lat=30.6636, lon=104.0530, alt=506.0, dt="2024-07-12 10:26:18", camera="FUJIFILM X-T5"),
    dict(path="2024/夏·西南/大理·洱海日暮.jpg", palette="dali", cn="大理 · 洱海", en="ERHAI LAKE · DALI", lat=25.7420, lon=100.1960, alt=1972.0, dt="2024-07-14 19:05:44", camera="DJI FC8482"),
    dict(path="2024/夏·西南/拉萨·布达拉宫.jpg", palette="lhasa", cn="拉萨 · 布达拉宫", en="POTALA PALACE · LHASA", lat=29.6578, lon=91.1172, alt=3650.0, dt="2024-07-18 09:12:05", camera="Apple iPhone 15 Pro"),
    dict(path="2024/夏·西南/西安·钟楼夜色.jpg", palette="xian", cn="西安 · 钟楼", en="BELL TOWER · XI'AN", lat=34.2610, lon=108.9423, alt=412.0, dt="2024-07-21 20:03:31", camera="Canon EOS R6"),
    # 2024 / 秋·远方
    dict(path="2024/秋·远方/东京·涩谷街头.jpg", palette="tokyo", cn="东京 · 涩谷", en="SHIBUYA · TOKYO", lat=35.6595, lon=139.7005, alt=38.0, dt="2024-10-03 18:22:37", camera="SONY ILCE-7M4"),
    dict(path="2024/秋·远方/京都·清水寺的秋.jpg", palette="kyoto", cn="京都 · 清水寺", en="KIYOMIZU-DERA · KYOTO", lat=34.9949, lon=135.7850, alt=113.0, dt="2024-10-05 09:41:12", camera="FUJIFILM X-T5"),
    dict(path="2024/秋·远方/香港·维多利亚港.jpeg", palette="hongkong", cn="香港 · 维多利亚港", en="VICTORIA HARBOUR · HONG KONG", lat=22.2930, lon=114.1690, alt=8.0, dt="2024-10-12 19:33:27", camera="Apple iPhone 15 Pro"),
    dict(path="2024/秋·远方/巴黎·埃菲尔铁塔.jpg", palette="paris", cn="巴黎 · 埃菲尔铁塔", en="EIFFEL TOWER · PARIS", lat=48.8584, lon=2.2945, alt=35.0, dt="2024-10-18 16:55:02", camera="Canon EOS R6"),
    dict(path="2024/秋·远方/伦敦·塔桥.jpg", palette="london", cn="伦敦 · 塔桥", en="TOWER BRIDGE · LONDON", lat=51.5055, lon=-0.0754, alt=10.0, dt="2024-10-20 11:08:49", camera="Apple iPhone 15 Pro"),
    dict(path="2024/秋·远方/纽约·中央公园.jpg", palette="newyork", cn="纽约 · 中央公园", en="CENTRAL PARK · NEW YORK", lat=40.7829, lon=-73.9654, alt=38.0, dt="2024-10-22 08:17:33", camera="SONY ILCE-7M4"),
    dict(path="2024/秋·远方/悉尼·歌剧院.jpg", palette="sydney", cn="悉尼 · 歌剧院", en="OPERA HOUSE · SYDNEY", lat=-33.8568, lon=151.2153, alt=5.6, dt="2024-10-25 16:30:22", camera="Apple iPhone 15 Pro"),
    dict(path="2024/秋·远方/里约·基督山.jpg", palette="rio", cn="里约 · 基督山", en="CORCOVADO · RIO DE JANEIRO", lat=-22.9519, lon=-43.2105, alt=700.0, dt="2024-10-28 14:12:08", camera="Canon EOS R6"),
    dict(path="2024/秋·远方/开普敦·桌山.jpg", palette="capetown", cn="开普敦 · 桌山", en="TABLE MOUNTAIN · CAPE TOWN", lat=-33.9628, lon=18.4098, alt=1085.0, dt="2024-10-30 10:02:51", camera="FUJIFILM X-T5"),
    dict(path="2024/秋·远方/雷克雅未克·海岸.heic", palette="reykjavik", cn="雷克雅未克 · 海岸", en="THE COAST · REYKJAVIK", lat=64.1466, lon=-21.9426, alt=14.0, dt="2024-11-02 13:47:16", camera="Apple iPhone 15 Pro"),
]


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "demo_photos"
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    for i, meta in enumerate(DEMOS):
        path = out / meta["path"]
        photo(path, meta["palette"], meta["cn"], meta["en"], 100 + i, meta)
        print("located ", meta["path"], path.stat().st_size)

    # --- images without usable GPS -------------------------------------
    misc = out / "杂项"
    misc.mkdir(parents=True, exist_ok=True)
    plain = dict(cn="没有定位的截图", en="SCREENSHOT · NO LOCATION", seed=901)
    img = artwork(PALETTES["london"], plain["cn"], plain["en"], plain["seed"])
    img.save(misc / "截图 2024-05-01.png", "PNG", optimize=True)
    img.save(misc / "聊天里保存的照片.jpg", "JPEG", quality=85, optimize=True)
    img.save(misc / "编辑后导出的图片.webp", "WEBP", quality=82, method=4)
    # a real camera tag but no GPS at all
    no_gps_exif = Image.Exif()
    no_gps_exif[271] = "Apple"
    no_gps_exif[272] = "iPhone 12"
    img.save(misc / "有相机信息但没有GPS.jpeg", "JPEG", quality=85, optimize=True, exif=no_gps_exif)

    invalid0 = dict(lat=0.0, lon=0.0, alt=0.0, dt="2024-05-04 12:00:00", camera="TestCam NullGPS")
    photo(misc / "坐标为零的占位图.jpg", "newyork", "无效坐标 · 零值", "INVALID GPS · ZERO", 910, invalid0)

    invalid_range = dict(lat=123.456, lon=121.4737, alt=10.0, dt="2024-05-05 12:00:00", camera="TestCam BadGPS")
    photo(misc / "纬度越界的异常照片.jpg", "xian", "无效坐标 · 越界", "INVALID GPS · OUT OF RANGE", 911, invalid_range)

    (misc / "损坏的照片.jpg").write_bytes(b"\xff\xd8\xff\xe0 this is a deliberately broken jpeg for testing \x00\x01\x02")
    (misc / "空文件.heic").write_bytes(b"")
    (misc / "说明.txt").write_text("这不是图片，扫描时应被忽略。", encoding="utf-8")
    (misc / "行程记录.mp4").write_bytes(b"not a real video - extension should be ignored")
    print("created", len(list(out.rglob('*'))), "entries at", out)
    print("demo images prepared:", len(DEMOS), "located + 8 without usable GPS")


if __name__ == "__main__":
    main()
