#!/usr/bin/env python3
"""manifest 駆動の BODY-only プロンプトビルダ。

gpt-image-2 には【BODY 図解のみ】を描かせる。見出し・アクセントバー・リード・
フッター・ロゴ・ページ番号・CONFIDENTIAL は後段の固定 HTML chrome（compose.py）で
重畳するため、画像には描かせない。

配色は {ACC}/{INK}/{OLD}/{BG}/{SUB} トークンを taste 別に差し替える（config.image_palette）。
ブランド名（house style の冠）は config.brand.name。
"""
from __future__ import annotations

import deckconfig

# 後方互換: pipeline.py は build_prompts.PALETTES で有効 taste を判定する。
PALETTES = deckconfig.IMAGE_PALETTES

COMMON = """Create the BODY DIAGRAM ONLY of a clean, VISUAL-FIRST Japanese business proposal slide (16:9, 1536x1024) in {BRAND} house style. ONE message; a single dominant diagram is the hero; minimal text. Ad-agency-grade polish: precise alignment, generous spacing, crisp flat icons.

CRITICAL LAYOUT — THIS IMAGE IS A BODY LAYER ONLY:
- DO NOT draw any eyebrow label, headline/title text, accent bar, lead-in sentence, source line, footer, hairline, wordmark/logo, page number, or "CONFIDENTIAL". These are added later as a fixed HTML overlay. Drawing them is a DEFECT.
- MAKE THE DIAGRAM BIG: the body diagram must fill ALMOST THE WHOLE CANVAS (roughly y=40 to y=984). Maximize the diagram so it is large and bold, edge to edge within the safe margins.
- Keep only a SMALL safe margin so nothing is clipped at the edges: TOP ~40px, BOTTOM ~40px, LEFT/RIGHT ~64px empty {BG}. There is NO need for a large top margin — the header/headline is a separate overlay layer drawn ON TOP, so the diagram may extend high.
- Use the full vertical space (top ~40px down to bottom ~40px). Center the diagram and scale it up to occupy this large area.

PALETTE (strict, ONLY these): background={BG}, labels/body text inside the diagram={INK}, accent & "new/共創" parts={ACC}, sub/minor labels={SUB}, muted "従来/old" parts={OLD}. {PDESC} Flat design, no gradients, no photorealism, no decorative noise.
TYPOGRAPHY: clean Japanese sans-serif (Hiragino / Noto Sans JP). Labels are small-to-medium; the diagram—not text—carries the slide.

DESIGN RULES (strict):
- ONE dominant diagram/visual with flat ICONS, that conveys the message at a glance.
- In-diagram bullets at most 3, SHORT keywords; prefer labels INSIDE the diagram.
- 循環/エコシステム = CLOSED RING of curved clockwise arrows between ADJACENT boxes (last returns to first; heads touch each box; NO arrows to center, NO spokes — a wheel turning). 一方通行 = straight one-way arrows ending in a 行き止まり stop. Muted {OLD}=old, {ACC}=new.
- PHOTO ZONE (when specified): draw a clean light-{OLD} rounded rectangle with a tiny 'PHOTO' camera icon centered — a placeholder where a real photo is composited later. Keep zones a clean grid, equal size, evenly spaced. Do NOT draw faces.
TEXT RULES: render every Japanese string EXACTLY, no typos, no invented numbers. (But again: NO title/headline/footer/logo text.)
OUTPUT: generate ONLY this single body-diagram image. The diagram should be LARGE, filling y≈40 to y≈984 with only small safe margins (top/bottom ~40px, left/right ~64px). Do not leave a big empty top band.

BODY DIAGRAM CONTENT:
"""


def _apply_palette(text: str, pal: dict) -> str:
    return (text.replace("{ACC}", pal["ACC"]).replace("{INK}", pal["INK"])
            .replace("{OLD}", pal["OLD"]).replace("{BG}", pal["BG"]).replace("{SUB}", pal["SUB"]))


def build_prompt(slide: dict, taste: str) -> str:
    """1スライド分の body-only プロンプト文字列を返す。"""
    pal = PALETTES[taste]
    brand = deckconfig.BRAND.get("name", "") or "clean corporate"
    common = (COMMON.replace("{BRAND}", brand)
              .replace("{BG}", pal["BG"]).replace("{INK}", pal["INK"]).replace("{ACC}", pal["ACC"])
              .replace("{SUB}", pal["SUB"]).replace("{OLD}", pal["OLD"]).replace("{PDESC}", pal["desc"]))
    visual = _apply_palette(slide["body_visual"], pal)
    return common + visual + "\n"
