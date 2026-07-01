# 固定座標クロムの座標仕様（CSS ↔ PPTX 対応）

キャンバスは **1536×1024px（3:2）**。HTML(compose.py) と PPTX(make_pptx.py) は同じ px 座標を使う。
PPTX は `EMU_PER_PX = 9525`（914400 EMU/inch ÷ 96 px/inch）で 1:1 変換、フォントは `pt = px × 0.75`。
スライドサイズ = 1536×1024px = 16.0 × 10.667 in（`slide.aspect: source`）。

## content スライド

| 要素 | x, y, w, h (px) | フォント/色 | PPTX 種別 |
|---|---|---|---|
| body 図解 | 56, 248, 1424, 710 | — | Picture（contain・中央寄せ） |
| 上部バー（CONFIDENTIAL＋頁） | 64, 0, 1408, 54（右寄せ） | 15px / conf | TextBox |
| eyebrow | 64, 74, 1408, 26 | 18px bold / eyebrow | TextBox |
| headline | 64, 100, 1408, 100 | 39px 800 / ink | TextBox（word_wrap） |
| lead | 64, y*, 1408, 28 | 19px / lead | TextBox |
| accent bar | 64, y*, 96, 8 | fill=acc | Rectangle |
| source | 64, y*, 1408, 20 | 13px / src | TextBox |
| footer 罫線 | 0, 978, 1536, 1 | line | Rectangle |
| footer ロゴ | 64, 988, auto, 20 | logo png | Picture |
| footer copyright＋頁 | 64, 988, 1408, 46（右寄せ） | 14px / foot | TextBox |

`y*`（lead / bar / source）は見出し行数に追従（compose.py の flex 流を近似）。
1行見出し: headline≈45px → lead y≈152 / bar y≈182 / source y≈195。2行見出しは +45px シフト。
`check_deck.py` のアクセントバー座標許容は基準から +60px 以内。

## cover スライド

| 要素 | x, y, w, h (px) | フォント |
|---|---|---|
| 全面背景画像 | 0, 0, 1536, 1024（full-bleed） | — |
| cover-eyebrow | 600, 300, 840, 28 | 20px bold |
| cover-headline | 600, 336, 840, 200 | 62px 900（`headline_lines` を改行） |
| cover-uline | 600, 540, 120, 9 | Rectangle fill=acc |
| cover-sub | 600, 572, 840, 40 | 26px bold |
| cover-meta | 600, 616, 840, 28 | 17px / src |
| cover-watermark | 64, 904, auto, 30 | logo |
| footer copyright | 右下 | 14px |

## body 画像の contain フィット
`scale = min(box_w/img_w, box_h/img_h)`、描画サイズ = `img × scale`、box 内で中央寄せ。
（CSS `object-fit:contain` と同じ。PPTX の add_picture は既定でストレッチするため手計算で再現。）
