# config.yaml リファレンス

`config.default.yaml` をコピーして `config.yaml` を作り、`.env` の `DECK_CONFIG=./config.yaml`
（または `--config`）で読み込む。探索順は `DECK_CONFIG` → `config.yaml` → `config.default.yaml`。

```yaml
brand:
  name: "ACME"                      # 画像プロンプトの "<name> house style"
  copyright: "© ACME Inc."          # フッター右
  confidential_label: "CONFIDENTIAL"# 上部ステータスバー
  logos: { lime: logo.png, navy: logo_navy.png, dark: logo_white.png }  # assets_web/ 配下・空可
  cover_watermark: { light: wm.png, dark: wm_white.png }

fonts: ["Hiragino Kaku Gothic ProN", "Noto Sans JP", "Meiryo"]
slide: { aspect: source }           # source(1536x1024) | 16x9

palette:        # 固定 chrome の配色（taste ごと）
  <taste>: { bg, ink, acc, eyebrow, lead, src, line, conf, foot, trim: {color, fuzz} }

image_palette:  # gpt-image-2 のパレットトークン（taste ごと）
  <taste>: { BG, INK, ACC, SUB, OLD, desc }

params:         # 対話5問。type/scenario/tone/goal/target。tone は taste_map で palette に対応
  tone: { label, options: {...}, taste_map: { <選択肢>: <taste> } }

roles:          # 入力素材の役割ラベル
  outline: "構成案・骨子優先"
  meeting: "議事録・事実ソース"
```

## カラープリセット
同梱の8プリセット（`--tastes <key>`）: `lime` `navy` `dark` `emerald` `royal` `sunset` `crimson` `slate`。
一覧プレビューは README の「カラーパターン」節（`docs/images/palettes.png`）。新規追加は `palette.<key>`
（chrome色）と `image_palette.<key>`（gpt-image トークン）に同名キーで1つずつ足すだけ。

## ポイント
- **taste キー**（palette / image_palette のキー）が `--tastes` で使える値。上記8種以外も追加可。
- **ロゴは同梱しない**。利用者が `assets_web/` に置き、`brand.logos` にファイル名を書く。空なら
  フッターはテキストのみになる。
- `slide.aspect: 16x9` にすると 13.333×7.5in スライドに縦横比維持でレターボックス配置する。
- 色を変えても**固定座標は不変**（1536×1024 前提）。座標を変えるには `pipeline/lib/compose.py` と
  `make_pptx.py` の px を揃えて編集する（`docs/coordinates.md`）。
