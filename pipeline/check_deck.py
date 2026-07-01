#!/usr/bin/env python3
"""提案デッキの機械QA（pipeline 版）。

チェック内容:
- pdf_page_size_sane : PDF ページ寸法が正常（<1500pt）かつ頁数一致（pdfinfo）
- pdf_fresh          : PDF が render より新しい（silent 失敗検出）
- uniform_dimensions : render PNG の画素寸法が全ページ一致
- chrome_fixed_coordinates : アクセントバー Y 座標が一致（2行見出しの追従分は許容）
- single_footer_logo : フッター左にロゴ（暗色領域）が各ページに1つ
- 視覚QA（HTML）     : 本文フォント<16px禁止・箇条書き過多・テキスト壁・装飾挿絵

注意（視覚QAの適用範囲）:
  font_min_size / bullet_overload / text_wall は deck.html の <style> ブロックと本文 DOM を
  走査する。pipeline.py が出力する deck.html は CSS を別ファイル frame.css に分離し、本文図解は
  画像（.body-img）として埋め込むため、これらの視覚チェックは pipeline 製デッキでは実質ほぼ発火
  しない（CSS/本文テキストが HTML 側に無い）。本文の崩れ・文字過多はビジョンQA（contact_sheet を
  目視/vision）と body プロンプト側で担保する。font_min_size 自体のロジックは、CSS を <style> に
  インライン化したデッキに対しては正しく発火する。

使い方:
  python3 check_deck.py <taste_dir>      # render/ + deck.html + deck.pdf をまとめて検査
  python3 check_deck.py <render_dir>     # p*.png のみ
  python3 check_deck.py <deck.pdf> [--expect-pages N]
  python3 check_deck.py <deck.html>
終了コード 0=合格 / 1=要修正
"""
from __future__ import annotations
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
try:
    import deckconfig
except Exception:
    deckconfig = None


def _acc_rgb(taste: str):
    """config から taste のアクセント色 RGB を得る（取れなければ None）。"""
    if not deckconfig:
        return None
    hexv = (deckconfig.THEME.get(taste, {}) or {}).get("acc")
    if not hexv:
        return None
    h = hexv.lstrip("#")
    try:
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    except Exception:
        return None


def _np_pil():
    try:
        import numpy as np
        from PIL import Image
        return np, Image
    except Exception:
        return None, None


def check_pdf(pdf: Path, expect_pages: int | None, render_dir: Path | None) -> dict:
    issues, info = [], {}
    try:
        out = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True, timeout=30).stdout
        m = re.search(r"Pages:\s+(\d+)", out)
        info["pages"] = int(m.group(1)) if m else None
        ps = re.search(r"Page size:\s+([\d.]+) x ([\d.]+)", out)
        if ps:
            w, h = float(ps.group(1)), float(ps.group(2))
            info["page_pts"] = [w, h]
            if w > 1500 or h > 1500:
                issues.append(f"pdf_page_size_sane: ページが巨大 ({w:.0f}x{h:.0f}pt)。make_pdf.py で -resize を確認")
        if expect_pages is not None and info.get("pages") not in (None, expect_pages):
            issues.append(f"pdf_page_count: 頁数 {info['pages']} != 期待 {expect_pages}")
    except FileNotFoundError:
        info["note"] = "pdfinfo 不在のため寸法チェックをスキップ"
    # silent 失敗検出: PDF が render PNG より古い＝更新されていない
    if render_dir and render_dir.exists():
        pngs = list(render_dir.glob("p*.png"))
        if pngs and pdf.exists():
            newest_png = max(p.stat().st_mtime for p in pngs)
            if pdf.stat().st_mtime < newest_png - 1:
                issues.append("pdf_fresh: PDF が render より古い（再ビルドされていない可能性）")
    return {"issues": issues, "info": info}


def _accent_bar_y(np, Image, p: Path, acc_rgb=None):
    a = np.array(Image.open(p).convert("RGB")).astype(int)
    H, W, _ = a.shape
    sf = W / 1536.0
    R, G, B = a[:, :, 0], a[:, :, 1], a[:, :, 2]
    if acc_rgb:
        r, g, b = acc_rgb
        mask = (np.abs(R - r) < 45) & (np.abs(G - g) < 45) & (np.abs(B - b) < 45)
    else:
        # 既定（lime 相当）の緑アクセント
        mask = (R > 160) & (R < 230) & (G > 185) & (B < 90)
    # アクセントバーはヘッダー帯（y≈150〜235）だけに存在する。body 図解が同じ accent 色を
    # 使う場合の誤検出を避けるため、探索を y<=245px（body 開始 248 の直上まで）に限定する。
    x0, x1 = int(70 * sf), int(165 * sf)
    y0, y1 = int(140 * sf), int(245 * sf)
    strip = mask[y0:y1, x0:x1]
    rows = np.where(strip.sum(axis=1) > 40 * sf)[0]
    return ((rows.min() + y0) / sf) if len(rows) else None


def _footer_logo_present(np, Image, p: Path) -> bool:
    a = np.array(Image.open(p).convert("RGB")).astype(int)
    H, W, _ = a.shape
    sf = W / 1536.0
    band = a[int(978 * sf):int(1016 * sf), int(40 * sf):int(360 * sf)]
    dark = band.sum(axis=2) < 300
    return int(dark.sum()) > 200 * sf


def check_render_dir(d: Path, taste: str | None = None) -> dict:
    np, Image = _np_pil()
    issues, info = [], {}
    if np is None:
        return {"issues": ["numpy/Pillow 不在のため画像検査をスキップ"], "info": {}}
    pngs = sorted(d.glob("p*.png"))
    if not pngs:
        return {"issues": [f"{d} に p*.png が無い"], "info": {}}
    taste = taste or d.parent.name
    acc_rgb = _acc_rgb(taste)
    # フッターロゴが config で設定されている場合のみロゴ有無を検査する（未設定=テキストのみは正常）。
    has_logo = bool((deckconfig.THEME.get(taste, {}) or {}).get("logo")) if deckconfig else False
    dims = {Image.open(p).size for p in pngs}
    if len(dims) > 1:
        issues.append(f"uniform_dimensions: 画素寸法が不一致 {dims}")
    info["pages"] = len(pngs)
    bar_ys, no_logo = {}, []
    for p in pngs:
        if p.stem == "p01":  # 表紙はクロム別格
            continue
        by = _accent_bar_y(np, Image, p, acc_rgb)
        if by is not None:
            bar_ys[p.stem] = round(by, 1)
        if has_logo and not _footer_logo_present(np, Image, p):
            no_logo.append(p.stem)
    info["accent_bar_y"] = bar_ys
    # 1行見出しは bar≈187、2行見出し（リード追従）は下方にずれる。多数派から大きく外れた値のみ要修正。
    # アクセントバー色は config の taste 別 acc から検出（色が取れない場合は検出ゼロ→スキップ）。
    if bar_ys:
        vals = sorted(bar_ys.values())
        base = min(vals)  # 最上＝1行見出しの基準
        far = [k for k, v in bar_ys.items() if v - base > 60]  # 60px超のズレは異常
        if far:
            issues.append(f"chrome_fixed_coordinates: アクセントバーが基準より大きくズレ {far}（base={base}）")
    if no_logo:
        issues.append(f"single_footer_logo: フッターロゴ未検出 {no_logo}")
    return {"issues": issues, "info": info}


def _slides(html: str) -> list[str]:
    return re.findall(r'<div class="slide[^"]*">.*?</div>\s*(?=<div class="slide|</body)', html, re.S)


def _strip(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", s)).strip()


def check_visual(html_path: Path) -> dict:
    issues, info = [], {}
    html = html_path.read_text(encoding="utf-8")
    chrome_sel = re.compile(r"s-top|s-foot|\.src|\.lead|caveat|\.logo|\.conf|page|cover-|\.bar|eyebrow")
    tiny = set()
    for sel, blk in re.findall(r"([^{}]+)\{([^{}]*)\}", html):
        if chrome_sel.search(sel):
            continue
        for fs in re.findall(r"font-size:\s*(\d+)px", blk):
            if int(fs) < 16:
                tiny.add(int(fs))
    if tiny:
        issues.append(f"font_min_size: 16px未満の本文フォント {sorted(tiny)}")
    slides = _slides(html)
    info["slides"] = len(slides)
    bullet_heavy, walls = [], []
    for i, s in enumerate(slides, 1):
        if "cover" in s[:120]:
            continue
        n_li = len(re.findall(r"<li[ >]", s))
        body = re.search(r'<div class="body[^"]*">(.*?)</div>', s, re.S)
        n_char = len(_strip(body.group(1))) if body else 0
        if n_li > 6:
            bullet_heavy.append(f"p{i:02d}({n_li})")
        if n_char > 700:
            walls.append(f"p{i:02d}({n_char})")
    if bullet_heavy:
        issues.append(f"bullet_overload: 箇条書き過多 {bullet_heavy}")
    if walls:
        issues.append(f"text_wall: テキストの壁 {walls}")
    return {"issues": issues, "info": info}


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    expect = None
    for a in sys.argv[1:]:
        if a.startswith("--expect-pages"):
            expect = int(a.split("=", 1)[1]) if "=" in a else None
    if not args:
        print("usage: check_deck.py <taste_dir|render_dir|deck.pdf|deck.html>", file=sys.stderr)
        return 2
    target = Path(args[0])
    if not target.exists():
        print(f"not found: {target}", file=sys.stderr)
        return 2

    res = {"issues": [], "info": {}}
    if target.is_dir() and (target / "deck.html").exists():
        # taste_dir: render + html + pdf を総合チェック
        render_dir = target / "render"
        if render_dir.exists():
            r = check_render_dir(render_dir)
            res["issues"] += r["issues"]; res["info"]["render"] = r["info"]
        v = check_visual(target / "deck.html")
        res["issues"] += v["issues"]; res["info"]["visual"] = v["info"]
        pdf = target / "deck.pdf"
        if pdf.exists():
            p = check_pdf(pdf, expect, render_dir)
            res["issues"] += p["issues"]; res["info"]["pdf"] = p["info"]
    elif target.suffix.lower() == ".html":
        res = check_visual(target)
    elif target.suffix.lower() == ".pdf":
        res = check_pdf(target, expect, target.parent / "render")
    else:
        res = check_render_dir(target)

    report = {"target": str(target), "status": "passed" if not res["issues"] else "needs_fix",
              "issues": res["issues"], "info": res["info"]}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if not res["issues"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
