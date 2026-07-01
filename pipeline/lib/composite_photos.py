#!/usr/bin/env python3
"""PHOTO ZONE 検出 ＋ 実写 cover-paste（PILベース・manifest 駆動）。

各 photo スライドの PHOTO ZONE を色検出し、zone_rule で読み順に整形してから
指定写真を cover-paste する。顔写真は face=north/center/south で見切れを防ぐ。

magick の gravity 罠を避けるため、貼り付けは Pillow の cover-paste で行う。
"""
from __future__ import annotations
import statistics as st
from pathlib import Path
from PIL import Image
from detect_zones import find_zones

# taste 別 PHOTO ZONE 明度バンド (lo, hi, sat)
BAND = {"lime": (200, 244, 26), "navy": (205, 246, 28), "dark": (28, 86, 26)}


def cover_paste(base: Image.Image, photo: Path, box, face="center") -> None:
    x, y, w, h = box
    pad = 3
    x, y, w, h = x + pad, y + pad, w - 2 * pad, h - 2 * pad
    img = Image.open(photo).convert("RGB")
    pw, ph = img.size
    scale = max(w / pw, h / ph)
    nw, nh = max(1, round(pw * scale)), max(1, round(ph * scale))
    img = img.resize((nw, nh), Image.LANCZOS)
    left = (nw - w) // 2
    if face == "north":
        top = 0
    elif face == "south":
        top = nh - h
    else:
        top = (nh - h) // 2
    left = max(0, min(left, nw - w)); top = max(0, min(top, nh - h))
    img = img.crop((left, top, left + w, top + h))
    base.paste(img, (x, y))


def _apply_zone_rule(zones: list, rule: str, n_photos: int) -> list:
    """zone_rule 文字列に従って検出ゾーンを読み順に整形する。
    対応ルール:
      None / "default"            : 検出順そのまま先頭 n 個
      "row_normalize"             : 1行カード行。x昇順＋y/h を中央値正規化（テキスト誤結合補正）
      "below_y:<N>"               : y>N のゾーンのみ x昇順で先頭 n 個
      "right_column_top3:<N>"     : x>N の右列のみ y昇順で先頭 3 個
      "two_rows_top2_bottom4:<N>" : y<N の上段2＋y>=N の下段4（各 x昇順）
      "big_plus_faces"           : 最大面積1枚＋右上(x>800,y<600)の顔2枚
    """
    z = list(zones)
    if not rule or rule == "default":
        return z[:n_photos]
    if rule == "row_normalize":
        if len(z) >= 3:
            z.sort(key=lambda b: b[0])
            my = st.median([b[1] for b in z]); mh = st.median([b[3] for b in z])
            z = [(b[0], int(my), b[2], int(mh)) for b in z]
        return z[:n_photos]
    if rule.startswith("below_y:"):
        thr = int(rule.split(":", 1)[1])
        return sorted([b for b in z if b[1] > thr], key=lambda b: b[0])[:n_photos]
    if rule.startswith("right_column_top3:"):
        thr = int(rule.split(":", 1)[1])
        z = [b for b in z if b[0] > thr]
        z.sort(key=lambda b: b[1])
        return z[:3]
    if rule.startswith("two_rows_top2_bottom4:"):
        thr = int(rule.split(":", 1)[1])
        top = sorted([b for b in z if b[1] < thr], key=lambda b: b[0])[:2]
        bot = sorted([b for b in z if b[1] >= thr], key=lambda b: b[0])[:4]
        return top + bot
    if rule == "big_plus_faces":
        z.sort(key=lambda b: -b[2] * b[3])
        big = z[0]
        faces = sorted([b for b in z[1:] if b[0] > 800 and b[1] < 600], key=lambda b: b[0])
        return [big] + faces[:2]
    # 未知ルールは default 扱い
    return z[:n_photos]


def zones_for(taste: str, slide: dict, img_path: Path) -> list:
    lo, hi, sat = BAND[taste]
    zones = find_zones(str(img_path), lo, hi, sat)
    photos = slide.get("photos", [])
    return _apply_zone_rule(zones, slide.get("zone_rule"), len(photos))


def composite_slide(taste: str, slide: dict, images_dir: Path, sources_dir: Path) -> tuple[int, int]:
    photos = slide.get("photos") or []
    if not photos:
        return (0, 0)
    p = images_dir / f"p{slide['page']:02d}.png"
    zones = zones_for(taste, slide, p)
    base = Image.open(p).convert("RGB")
    n = min(len(zones), len(photos))
    for i in range(n):
        cover_paste(base, sources_dir / photos[i]["src"], zones[i], photos[i].get("face", "center"))
    base.save(p)
    return (len(zones), n)
