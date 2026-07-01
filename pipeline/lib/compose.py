#!/usr/bin/env python3
"""固定座標 chrome 合成器（manifest 駆動）。

gpt-image-2 が生成した BODY 図解（images/pNN.png、写真合成済み）の上に、taste 別の
固定 HTML chrome（eyebrow / headline / accent バー / lead / source / footer）を重畳し
deck.html + frame.css を <out>/<taste>/ に出力する。

設計原則:
- 後載せ固定 chrome で見出し・フッター・フォントを全スライドで統一。
- body 図解は周囲余白をトリミング（images_trim/）して .body-img に CONTAIN で最大化。
- 配色・ロゴ・コピーライト・フォントは config（deckconfig）から供給する。
"""
from __future__ import annotations
import subprocess
from pathlib import Path

import deckconfig

# taste 別トリミング背景色 / fuzz と chrome 配色は config から。
TRIM = deckconfig.TRIM
THEME = deckconfig.THEME


def trim_bodies(images_dir: Path, trim_dir: Path, taste: str, total: int) -> None:
    """images/pNN.png の周囲余白を自動トリミングして images_trim/pNN.png を作る。
    p01（表紙）は全面背景なのでトリミングせずコピー。"""
    bc, fuzz = TRIM[taste]
    trim_dir.mkdir(parents=True, exist_ok=True)
    for n in range(1, total + 1):
        src = images_dir / f"p{n:02d}.png"
        out = trim_dir / f"p{n:02d}.png"
        if not src.exists():
            continue
        if n == 1:
            subprocess.run(["magick", str(src), str(out)], check=True)
            continue
        subprocess.run(
            ["magick", str(src), "-bordercolor", bc, "-border", "2",
             "-fuzz", f"{fuzz}%", "-trim", "+repage", str(out)],
            check=True,
        )


def css(t: dict) -> str:
    return f""":root{{
  --bg:{t['bg']};--ink:{t['ink']};--acc:{t['acc']};--eb:{t['eyebrow']};
  --lead:{t['lead']};--src:{t['src']};--line:{t['line']};--conf:{t['conf']};--foot:{t['foot']};
}}
*{{margin:0;padding:0;box-sizing:border-box;}}
body{{font-family:{deckconfig.FONT_STACK},system-ui,sans-serif;
  color:var(--ink);background:#333;}}
.slide{{position:relative;width:1536px;height:1024px;background:var(--bg);overflow:hidden;}}
.slide + .slide{{margin-top:28px;}}

/* 表紙など全面画像（最背面） */
.bg{{position:absolute;inset:0;width:1536px;height:1024px;object-fit:cover;z-index:0;display:block;}}

/* body 図版：出典直下〜フッター直上いっぱい・横もほぼ全幅まで拡大。CONTAIN で端を切らず最大化。 */
.body-img{{position:absolute;z-index:1;top:248px;left:56px;right:56px;bottom:66px;overflow:hidden;}}
.body-img img{{width:100%;height:100%;object-fit:contain;object-position:center;display:block;}}

/* ===== 固定 chrome（最前面・全ページ完全固定） ===== */
.s-top{{position:absolute;z-index:3;top:0;left:0;right:0;height:54px;display:flex;
  align-items:center;justify-content:flex-end;padding:0 64px;
  font-size:15px;letter-spacing:.1em;color:var(--src);}}
.s-top .conf{{color:var(--conf);}}

.eyebrow{{position:absolute;z-index:3;top:74px;left:64px;right:64px;
  font-size:18px;font-weight:700;color:var(--eb);letter-spacing:.10em;}}

/* 見出し＋リード＋バー＋出典を1つのヘッダーブロックに。見出し高に追従しバー・出典が直下に詰まる。 */
.head{{position:absolute;z-index:3;top:100px;left:64px;right:64px;
  display:flex;flex-direction:column;}}
.headline{{font-size:39px;font-weight:800;line-height:1.16;color:var(--ink);}}
.lead{{margin-top:7px;font-size:19px;color:var(--lead);
  white-space:nowrap;overflow:hidden;text-overflow:clip;letter-spacing:-.005em;}}
.bar{{margin-top:6px;width:96px;height:8px;background:var(--acc);}}
.src{{margin-top:5px;font-size:13px;color:var(--src);}}

.s-foot{{position:absolute;z-index:3;bottom:0;left:0;right:0;height:46px;display:flex;
  align-items:center;justify-content:space-between;padding:0 64px;
  border-top:1px solid var(--line);font-size:14px;color:var(--foot);}}
.s-foot .logo{{height:20px;display:block;}}

/* 本文内マーク（固定枠・任意ロゴ。slide.mark にファイル名を指定した時のみ） */
.mark{{position:absolute;z-index:2;top:286px;right:72px;height:40px;}}
.mark img{{height:100%;display:block;}}

/* ===== 表紙タイトル（右2/3に重畳） ===== */
.cover-eyebrow{{position:absolute;z-index:3;top:300px;left:600px;right:96px;
  font-size:20px;font-weight:700;color:var(--eb);letter-spacing:.12em;}}
.cover-headline{{position:absolute;z-index:3;top:336px;left:600px;right:96px;
  font-size:62px;font-weight:900;line-height:1.18;color:var(--ink);letter-spacing:.01em;}}
.cover-uline{{position:absolute;z-index:3;top:540px;left:600px;width:120px;height:9px;background:var(--acc);}}
.cover-sub{{position:absolute;z-index:3;top:572px;left:600px;right:96px;
  font-size:26px;font-weight:700;color:var(--ink);}}
.cover-meta{{position:absolute;z-index:3;top:616px;left:600px;right:96px;
  font-size:17px;color:var(--src);}}
.cover-wm{{position:absolute;z-index:3;bottom:120px;left:64px;}}
.cover-wm img{{height:30px;display:block;}}
"""


def _confidential() -> str:
    return deckconfig.BRAND.get("confidential_label", "CONFIDENTIAL")


def _copyright() -> str:
    return deckconfig.BRAND.get("copyright", "")


def _logo_img(logo: str, cls: str = "logo") -> str:
    """logo ファイル名が指定されていれば img タグ、空なら空文字。"""
    return f'<img class="{cls}" src="../assets_web/{logo}">' if logo else ""


def chrome(n: int, total: int, eyebrow: str, headline: str, lead: str, src: str, logo: str) -> str:
    eb = f'<div class="eyebrow">{eyebrow}</div>' if eyebrow else ""
    hl = f'<div class="headline">{headline}</div>' if headline else ""
    ld = f'<div class="lead">{lead}</div>' if lead else ""
    bar = '<div class="bar"></div>' if headline else ""
    src_html = f'<div class="src">{src}</div>' if src else ""
    head = f'<div class="head">{hl}{ld}{bar}{src_html}</div>' if (headline or lead) else ""
    conf = f"{_confidential()}　{n:02d} / {total}"
    foot = f"{_copyright()}　{n:02d} / {total}".strip()
    return f"""  <div class="s-top"><span class="conf">{conf}</span></div>
  {eb}
  {head}
  <div class="s-foot">{_logo_img(logo)}<span>{foot}</span></div>"""


def _cover_html(slide: dict, total: int, body_img: str, cover_wm: str, cover_meta: dict) -> str:
    eyebrow = cover_meta.get("eyebrow", slide.get("eyebrow", ""))
    lines = cover_meta.get("headline_lines")
    if lines:
        hl = "<br>".join(lines)
    else:
        h = slide.get("headline", "")
        hl = h.replace("。", "。<br>", 1) if "。" in h[:-1] else h
    sub = cover_meta.get("sub", "")
    meta = cover_meta.get("meta", "")
    wm = f'<div class="cover-wm">{_logo_img(cover_wm, "")}</div>' if cover_wm else ""
    foot = f"{_copyright()}　01 / {total}".strip()
    return f"""<div class="slide">
  <img class="bg" src="{body_img}">
  <div class="cover-eyebrow">{eyebrow}</div>
  <div class="cover-headline">{hl}</div>
  <div class="cover-uline"></div>
  <div class="cover-sub">{sub}</div>
  <div class="cover-meta">{meta}</div>
  {wm}
  <div class="s-foot"><span></span><span>{foot}</span></div>
</div>"""


def slide_html(slide: dict, total: int, body_img: str, logo: str, cover_wm: str, cover_meta: dict) -> str:
    n = slide["page"]
    if slide.get("cover"):
        return _cover_html(slide, total, body_img, cover_wm, cover_meta)
    # 任意の本文内マーク（slide.mark にファイル名。assets_web 配下）
    mark = slide.get("mark")
    extra = f'<div class="mark">{_logo_img(mark, "")}</div>' if mark else ""
    return f"""<div class="slide">
  <div class="body-img"><img src="{body_img}"></div>
  {extra}
{chrome(n, total, slide.get("eyebrow", ""), slide.get("headline", ""), slide.get("lead", ""), slide.get("source", ""), logo)}
</div>"""


def build(manifest: dict, taste: str, taste_dir: Path) -> Path:
    """taste_dir/images/*.png（合成済み body）から deck.html + frame.css を生成する。"""
    t = THEME[taste]
    total = manifest["meta"]["total"]
    images_dir = taste_dir / "images"
    trim_dir = taste_dir / "images_trim"
    trim_bodies(images_dir, trim_dir, taste, total)
    (taste_dir / "frame.css").write_text(css(t), encoding="utf-8")

    cover_meta = manifest["meta"].get("cover", {})
    wm_cfg = deckconfig.BRAND.get("cover_watermark", {}) or {}
    cover_wm = wm_cfg.get("dark", "") if taste == "dark" else wm_cfg.get("light", "")
    slides_html = []
    for slide in sorted(manifest["slides"], key=lambda s: s["page"]):
        body_img = f"images_trim/p{slide['page']:02d}.png"
        slides_html.append(slide_html(slide, total, body_img, t.get("logo", ""), cover_wm, cover_meta))

    title = manifest["meta"].get("title", "提案資料")
    html = f"""<!DOCTYPE html><html lang="ja"><head><meta charset="UTF-8">
<title>{title}（{taste}）</title>
<link rel="stylesheet" href="frame.css">
</head><body>
{chr(10).join(slides_html)}
</body></html>"""
    out = taste_dir / "deck.html"
    out.write_text(html, encoding="utf-8")
    return out
