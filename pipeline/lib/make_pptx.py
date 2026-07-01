#!/usr/bin/env python3
"""固定座標クロムを保った「編集可能 PPTX」出力器（compose.py と同じ座標系）。

- body 図解（images_trim/pNN.png、表紙は images/p01.png）は Picture として object-fit:contain で配置
- eyebrow / headline / lead / source / footer / ページ番号 は編集可能な TextBox
- accent bar / cover の下線は塗り Rectangle シェイプ（編集可能）
- 配色・フォント・コピーライト・ロゴは compose と同じ config（deckconfig）から供給

座標は compose.py の CSS 絶対座標（1536×1024px キャンバス）をそのまま px で持ち、
Canvas がスライドサイズ（source=1:1 / 16x9=レターボックス）へ換算する。
"""
from __future__ import annotations
from pathlib import Path

from PIL import Image
from pptx import Presentation
from pptx.util import Emu, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE
from pptx.oxml.ns import qn

import deckconfig

EMU_PER_INCH = 914400
PX_DPI = 96
CANVAS_W, CANVAS_H = 1536, 1024


def _rgb(hexstr: str) -> RGBColor:
    return RGBColor.from_string((hexstr or "#000000").lstrip("#"))


class Canvas:
    """1536×1024px 座標 → スライド EMU への換算。source は 1:1、16x9 は縦横比維持で中央寄せ。"""

    def __init__(self, aspect: str = "source"):
        if aspect in ("16x9", "16:9"):
            self.sw, self.sh = Emu(12192000), Emu(6858000)   # 13.333 x 7.5 in
            scale = min(self.sw / CANVAS_W, self.sh / CANVAS_H)
            self.scale = scale
            self.ox = (self.sw - CANVAS_W * scale) / 2
            self.oy = (self.sh - CANVAS_H * scale) / 2
        else:
            self.scale = float(EMU_PER_INCH) / PX_DPI          # 9525 EMU/px
            self.sw = Emu(round(CANVAS_W * self.scale))
            self.sh = Emu(round(CANVAS_H * self.scale))
            self.ox = self.oy = 0.0

    def x(self, px: float) -> Emu: return Emu(round(self.ox + px * self.scale))
    def y(self, px: float) -> Emu: return Emu(round(self.oy + px * self.scale))
    def l(self, px: float) -> Emu: return Emu(round(px * self.scale))          # noqa: E743
    def pt(self, px: float) -> Pt: return Pt(px * 0.75 * (self.scale / 9525.0))


def _set_ea_font(run, name: str) -> None:
    """East Asian（日本語）フォントも指定する（latin だけだと日本語が別フォントになる）。"""
    run.font.name = name
    rPr = run._r.get_or_add_rPr()
    for tag in ("a:latin", "a:ea", "a:cs"):
        el = rPr.find(qn(tag))
        if el is None:
            el = rPr.makeelement(qn(tag), {})
            rPr.append(el)
        el.set("typeface", name)


def _textbox(slide, cv: Canvas, x, y, w, h, text, px_size, rgb,
             *, bold=False, weight=None, align=PP_ALIGN.LEFT, wrap=True,
             anchor=MSO_ANCHOR.TOP, letter=None):
    tb = slide.shapes.add_textbox(cv.x(x), cv.y(y), cv.l(w), cv.l(h))
    tf = tb.text_frame
    tf.word_wrap = wrap
    tf.vertical_anchor = anchor
    for m in ("margin_left", "margin_right", "margin_top", "margin_bottom"):
        setattr(tf, m, 0)
    tf.auto_size = None
    para = tf.paragraphs[0]
    para.alignment = align
    # <br> / 改行は段落分割
    lines = str(text).replace("<br>", "\n").split("\n")
    for i, ln in enumerate(lines):
        p = para if i == 0 else tf.add_paragraph()
        p.alignment = align
        run = p.add_run()
        run.text = ln
        run.font.size = cv.pt(px_size)
        run.font.bold = bool(bold) or (weight is not None and weight >= 700)
        run.font.color.rgb = rgb
        _set_ea_font(run, deckconfig.FONT_PRIMARY)
    return tb


def _rect(slide, cv: Canvas, x, y, w, h, rgb):
    shp = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, cv.x(x), cv.y(y), cv.l(w), cv.l(h))
    shp.fill.solid()
    shp.fill.fore_color.rgb = rgb
    shp.line.fill.background()
    shp.shadow.inherit = False
    return shp


def _picture_contain(slide, cv: Canvas, path: Path, box):
    """CSS object-fit:contain を再現して box 内に中央配置。"""
    bx, by, bw, bh = box
    try:
        iw, ih = Image.open(path).size
    except Exception:
        iw, ih = bw, bh
    scale = min(bw / iw, bh / ih)
    dw, dh = iw * scale, ih * scale
    dx, dy = bx + (bw - dw) / 2, by + (bh - dh) / 2
    slide.shapes.add_picture(str(path), cv.x(dx), cv.y(dy), cv.l(dw), cv.l(dh))


def _picture_h(slide, cv: Canvas, path: Path, x, y, h_px):
    """高さ h_px 固定・アスペクト維持で配置（フッターロゴ/ウォーターマーク）。"""
    try:
        iw, ih = Image.open(path).size
        w_px = h_px * (iw / ih)
    except Exception:
        w_px = h_px * 3
    slide.shapes.add_picture(str(path), cv.x(x), cv.y(y), height=cv.l(h_px))
    return w_px


def _est_lines(headline: str, per_line: int = 34) -> int:
    if not headline:
        return 1
    if "<br>" in headline or "\n" in headline:
        return min(2, headline.replace("<br>", "\n").count("\n") + 1)
    return 2 if len(headline) > per_line else 1


def _blank(prs):
    return prs.slides.add_slide(prs.slide_layouts[6])


def _bg(slide, rgb):
    slide.background.fill.solid()
    slide.background.fill.fore_color.rgb = rgb


def _footer(slide, cv, n, total, theme, logo_path):
    _rect(slide, cv, 0, 978, CANVAS_W, 1, _rgb(theme["line"]))
    if logo_path and Path(logo_path).exists():
        _picture_h(slide, cv, Path(logo_path), 64, 988, 20)
    copy = deckconfig.BRAND.get("copyright", "")
    _textbox(slide, cv, 64, 988, 1408, 46, f"{copy}　{n:02d} / {total}".strip(),
             14, _rgb(theme["foot"]), align=PP_ALIGN.RIGHT, anchor=MSO_ANCHOR.MIDDLE, wrap=False)


def _content_slide(prs, cv, slide_d, total, taste_dir, theme, logo_path):
    slide = _blank(prs)
    _bg(slide, _rgb(theme["bg"]))
    n = slide_d["page"]
    body = taste_dir / "images_trim" / f"p{n:02d}.png"
    if not body.exists():
        body = taste_dir / "images" / f"p{n:02d}.png"
    if body.exists():
        _picture_contain(slide, cv, body, (56, 248, 1424, 710))
    # 任意の本文内マーク（slide.mark）
    mark = slide_d.get("mark")
    if mark:
        mp = taste_dir.parent / "assets_web" / mark
        if mp.exists():
            _picture_h(slide, cv, mp, 1536 - 72 - 120, 286, 40)
    # 上部ステータスバー
    _textbox(slide, cv, 64, 0, 1408, 54,
             f"{deckconfig.BRAND.get('confidential_label','CONFIDENTIAL')}　{n:02d} / {total}",
             15, _rgb(theme["conf"]), align=PP_ALIGN.RIGHT, anchor=MSO_ANCHOR.MIDDLE, wrap=False)
    # eyebrow
    if slide_d.get("eyebrow"):
        _textbox(slide, cv, 64, 74, 1408, 26, slide_d["eyebrow"], 18, _rgb(theme["eyebrow"]), bold=True)
    # headline + lead + accent bar + source（compose の flex 流を1行/2行で近似）
    hl = slide_d.get("headline", "")
    if hl:
        _textbox(slide, cv, 64, 100, 1408, 100, hl, 39, _rgb(theme["ink"]), weight=800)
    hl_h = 45 if _est_lines(hl) == 1 else 90
    ld = slide_d.get("lead", "")
    lead_y = 100 + hl_h + 7
    if ld:
        _textbox(slide, cv, 64, lead_y, 1408, 28, ld, 19, _rgb(theme["lead"]), wrap=False)
    bar_y = lead_y + (24 if ld else 0) + 6
    if hl:
        _rect(slide, cv, 64, bar_y, 96, 8, _rgb(theme["acc"]))
    src = slide_d.get("source", "")
    if src:
        _textbox(slide, cv, 64, bar_y + 8 + 5, 1408, 20, src, 13, _rgb(theme["src"]), wrap=False)
    _footer(slide, cv, n, total, theme, logo_path)
    return slide


def _cover_slide(prs, cv, slide_d, total, taste_dir, theme, cover_meta):
    slide = _blank(prs)
    _bg(slide, _rgb(theme["bg"]))
    n = slide_d["page"]
    bg = taste_dir / "images" / f"p{n:02d}.png"
    if not bg.exists():
        bg = taste_dir / "images_trim" / f"p{n:02d}.png"
    if bg.exists():
        # full-bleed cover（object-fit:cover 相当。source アスペクト一致のため単純全面）
        slide.shapes.add_picture(str(bg), cv.x(0), cv.y(0), cv.l(CANVAS_W), cv.l(CANVAS_H))
    eyebrow = cover_meta.get("eyebrow", slide_d.get("eyebrow", ""))
    if eyebrow:
        _textbox(slide, cv, 600, 300, 840, 28, eyebrow, 20, _rgb(theme["eyebrow"]), bold=True)
    lines = cover_meta.get("headline_lines")
    hl = "<br>".join(lines) if lines else slide_d.get("headline", "")
    if hl:
        _textbox(slide, cv, 600, 336, 840, 200, hl, 62, _rgb(theme["ink"]), weight=900)
    _rect(slide, cv, 600, 540, 120, 9, _rgb(theme["acc"]))
    if cover_meta.get("sub"):
        _textbox(slide, cv, 600, 572, 840, 40, cover_meta["sub"], 26, _rgb(theme["ink"]), bold=True)
    if cover_meta.get("meta"):
        _textbox(slide, cv, 600, 616, 840, 28, cover_meta["meta"], 17, _rgb(theme["src"]))
    # ウォーターマーク
    wm_cfg = deckconfig.BRAND.get("cover_watermark", {}) or {}
    wm = wm_cfg.get("dark", "") if _taste_is_dark(theme) else wm_cfg.get("light", "")
    if wm:
        wp = taste_dir.parent / "assets_web" / wm
        if wp.exists():
            _picture_h(slide, cv, wp, 64, 904, 30)
    copy = deckconfig.BRAND.get("copyright", "")
    _textbox(slide, cv, 64, 988, 1408, 46, f"{copy}　01 / {total}".strip(),
             14, _rgb(theme["foot"]), align=PP_ALIGN.RIGHT, anchor=MSO_ANCHOR.MIDDLE, wrap=False)
    return slide


def _taste_is_dark(theme: dict) -> bool:
    # bg が暗い（近黒）なら dark 系ウォーターマークを選ぶ
    bg = (theme.get("bg", "#ffffff")).lstrip("#")
    try:
        r, g, b = int(bg[0:2], 16), int(bg[2:4], 16), int(bg[4:6], 16)
        return (r + g + b) < 220
    except Exception:
        return False


def build(manifest: dict, taste: str, taste_dir: Path) -> Path:
    """taste_dir/images_trim/*.png（compose 済み）と manifest から deck.pptx を生成する。"""
    theme = deckconfig.THEME[taste]
    logo_path = ""
    logo_name = theme.get("logo", "")
    if logo_name:
        cand = taste_dir.parent / "assets_web" / logo_name
        logo_path = str(cand) if cand.exists() else ""
    total = manifest["meta"]["total"]
    cover_meta = manifest["meta"].get("cover", {})

    cv = Canvas(deckconfig.SLIDE.get("aspect", "source"))
    prs = Presentation()
    prs.slide_width = cv.sw
    prs.slide_height = cv.sh

    for slide_d in sorted(manifest["slides"], key=lambda s: s["page"]):
        if slide_d.get("cover"):
            _cover_slide(prs, cv, slide_d, total, taste_dir, theme, cover_meta)
        else:
            _content_slide(prs, cv, slide_d, total, taste_dir, theme, logo_path)

    out = taste_dir / "deck.pptx"
    prs.save(str(out))
    return out
