#!/usr/bin/env python3
"""render/*.png を結合して正寸法 PDF を組版し、pdfinfo/stat で自動検証する。

silent 失敗（PDF が更新されない・頁数不足・巨大ページ）を検出して非0終了する。
今回のパイプラインで PDF サイレント失敗が頻発したため、検証を必須化している。

組版方針:
- magick で明示的に -resize して 1ページ ≈ 1280x853pt 程度（<1500pt）に収める。
  （2x レンダ 3072px をそのまま density 300 で結合すると 1923pt の巨大ページになり
   check_deck.py の pdf_page_size_sane で弾かれるため）。
- コンタクトシート（montage）も併せて出力可能。
"""
from __future__ import annotations
import re
import subprocess
import time
from pathlib import Path

PAGE_W_PX = 1280  # PDF 1ページの目標横幅(px)。density 96 で 960pt → 16:9 で 640pt 高。十分 <1500pt。
DENSITY = 96


def _pdfinfo(pdf: Path) -> dict:
    try:
        out = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True, timeout=30).stdout
    except FileNotFoundError:
        return {}
    info = {}
    m = re.search(r"Pages:\s+(\d+)", out)
    if m:
        info["pages"] = int(m.group(1))
    m = re.search(r"Page size:\s+([\d.]+) x ([\d.]+)", out)
    if m:
        info["page_pts"] = [float(m.group(1)), float(m.group(2))]
    return info


def build_pdf(render_dir: Path, out_pdf: Path, expected_pages: int,
              contact: Path | None = None) -> dict:
    """render_dir/p*.png を結合して out_pdf を作り、検証結果 dict を返す。
    成功時 {"ok": True, ...}。失敗時 {"ok": False, "error": ...}。"""
    pages = sorted(render_dir.glob("p*.png"))
    if not pages:
        return {"ok": False, "error": f"no p*.png in {render_dir}"}

    before_mtime = out_pdf.stat().st_mtime if out_pdf.exists() else 0.0
    args = ["magick"] + [str(p) for p in pages] + [
        "-resize", f"{PAGE_W_PX}x", "-density", str(DENSITY),
        "-units", "PixelsPerInch", "-quality", "92", str(out_pdf),
    ]
    r = subprocess.run(args, capture_output=True, text=True)
    if r.returncode != 0:
        return {"ok": False, "error": f"magick failed: {r.stderr[:300]}"}

    # 検証1: ファイルが新しく書かれたか（stat タイムスタンプ）
    if not out_pdf.exists():
        return {"ok": False, "error": "PDF が生成されていない（silent 失敗）"}
    after_mtime = out_pdf.stat().st_mtime
    if after_mtime <= before_mtime:
        return {"ok": False, "error": f"PDF mtime が更新されていない（silent 失敗）: {after_mtime}"}

    # 検証2: 頁数・ページ寸法（pdfinfo）
    info = _pdfinfo(out_pdf)
    pages_n = info.get("pages")
    if pages_n is not None and pages_n != expected_pages:
        return {"ok": False, "error": f"頁数不一致: got {pages_n} expected {expected_pages}", "info": info}
    pts = info.get("page_pts")
    if pts and (pts[0] > 1500 or pts[1] > 1500):
        return {"ok": False, "error": f"ページが巨大 ({pts[0]:.0f}x{pts[1]:.0f}pt)", "info": info}

    if contact is not None:
        cols = 4 if len(pages) > 8 else 3
        subprocess.run(
            ["magick", "montage"] + [str(p) for p in pages] +
            ["-tile", f"{cols}x", "-geometry", "360x240+8+8", "-background", "white", str(contact)],
            check=False,
        )

    return {"ok": True, "pages": pages_n, "page_pts": pts,
            "mtime": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(after_mtime)),
            "size_bytes": out_pdf.stat().st_size}
