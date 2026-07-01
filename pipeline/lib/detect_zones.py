#!/usr/bin/env python3
"""PHOTO ZONE（薄灰/暗灰の角丸プレースホルダー）矩形を検出してテイスト別に出力。
合成前の座標確認用。fill/aspect でフィルタし読み順（上→下・左→右）に並べる。
使い方: python3 detect_zones.py <img> [lo] [hi] [sat]
"""
import sys
from collections import deque
import numpy as np
from PIL import Image


def find_zones(path, lo, hi, sat=22, minw=70, minh=70, minarea=8000, max_ar=4.5):
    arr = np.array(Image.open(path).convert("RGB")).astype(int)
    H, W, _ = arr.shape
    mx = arr.max(2); mn = arr.min(2); mean = arr.mean(2)
    mask = ((mx - mn) < sat) & (mean > lo) & (mean < hi)
    visited = np.zeros_like(mask, bool); boxes = []; step = 2
    for sy in range(0, H, step):
        for sx in range(0, W, step):
            if not mask[sy, sx] or visited[sy, sx]:
                continue
            q = deque([(sy, sx)]); visited[sy, sx] = True
            x0 = x1 = sx; y0 = y1 = sy; cnt = 0
            while q:
                y, x = q.popleft(); cnt += 1
                x0 = min(x0, x); x1 = max(x1, x); y0 = min(y0, y); y1 = max(y1, y)
                for dy, dx in ((step, 0), (-step, 0), (0, step), (0, -step)):
                    ny, nx = y + dy, x + dx
                    if 0 <= ny < H and 0 <= nx < W and mask[ny, nx] and not visited[ny, nx]:
                        visited[ny, nx] = True; q.append((ny, nx))
            w = x1 - x0; h = y1 - y0
            ar = w / max(h, 1)
            fill = cnt * step * step / max(w * h, 1)
            if w > minw and h > minh and w * h > minarea and 0.18 < fill and (1 / max_ar) < ar < max_ar:
                boxes.append((x0, y0, w, h))
    boxes = merge(boxes)
    boxes.sort(key=lambda b: (round(b[1] / 60), b[0]))
    return boxes


def merge(boxes, gap=16):
    out = []
    for b in sorted(boxes, key=lambda b: -b[2] * b[3]):
        x, y, w, h = b
        keep = True
        for ox, oy, ow, oh in out:
            if x > ox - gap and y > oy - gap and x + w < ox + ow + gap and y + h < oy + oh + gap:
                keep = False; break
        if keep:
            out.append(b)
    return out


if __name__ == "__main__":
    img = sys.argv[1]
    lo = int(sys.argv[2]) if len(sys.argv) > 2 else 195
    hi = int(sys.argv[3]) if len(sys.argv) > 3 else 240
    sat = int(sys.argv[4]) if len(sys.argv) > 4 else 22
    z = find_zones(img, lo, hi, sat)
    print(f"{img}: {len(z)} zones")
    for b in z:
        print("  ", b)
