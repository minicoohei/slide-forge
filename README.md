# slide-forge

議事録・構成メモから、**固定座標クロム（ヘッダー/フッター/見出しが全ページ揃う）**の
提案デッキを自動生成するツールキット。出力は **編集可能 PPTX / HTML / PDF / PNG**。

- **本文図解**は OpenAI `gpt-image-2`（1536×1024）で1スライド1枚生成
- **見出し・eyebrow・アクセントバー・リード・出典・フッター・ページ番号**は後載せの固定 chrome
  （画像には描かせない → 全ページで完全に揃う）
- **構成（manifest.json）生成**は定額の LLM CLI（Claude Code / Codex）。**OpenAI キーは画像生成だけ**に使い、
  LLM エージェントには渡さない（課金隔離設計）
- 色・ロゴ・コピーライト・5問の選択肢は **`config.yaml` 一枚**で差し替え

## サンプル出力

同梱の `examples/sample_manifest.json` を既定（中立）config で生成した例。本文図解は
gpt-image-2、その上の見出し・アクセントバー・フッター等は全ページ固定座標の chrome。

**本文スライド**（閉じたリングの循環図＋固定 chrome）
![content slide](docs/images/content-slide.png)

**表紙**（本文図解を全面背景に、右側へタイトルを重畳）
![cover slide](docs/images/cover-slide.png)

> PPTX では見出し・リード・フッター等が**編集可能テキストボックス**、本文図解のみ画像。
> ブランド名／色／ロゴは `config.yaml` で差し替わる（上図は既定の `YOUR BRAND` / lime）。

## 設計（役割分担）

```
入力(手元の .md/.txt/.json/.pdf)
   │
   ▼  ① 構成生成：Claude Code or Codex（サブスク定額・OpenAIキー無し）
manifest.json（各スライドの見出し/リード/出典/body図解プロンプト）
   │
   ▼  ② 画像生成：OpenAI gpt-image-2（本文図解のみ・ハーネスのみがキーを持つ）
   ▼  ③ 固定chrome合成 → ④ render(HTML→PNG) → ⑤ PDF / ⑥ PPTX
deck.pptx / deck.pdf / deck.html / render/*.png  ＋ 機械QA
```

## 必要環境

- Python 3.11+（`pip install -r requirements.txt`）
- 外部 CLI: **ImageMagick**(`magick`), **Poppler**(`pdfinfo`/`pdftoppm`), **Node.js + Playwright**(chromium)
- 構成生成に **`claude`（Claude Code）または `codex` CLI** のどちらか（サブスク認証）
- 画像生成に **OpenAI API キー**（`OPENAI_API_KEY`）

```bash
pip install -r requirements.txt
cd pipeline/lib && npm install && npx playwright install chromium && cd ../..
cp .env.example .env            # OPENAI_API_KEY と LLM_BACKEND を設定
cp config.default.yaml config.yaml   # 自社ブランドに編集
```

## 使い方

### 1. まず API 無しで動作確認（同梱サンプル）

```bash
python cli.py build-only \
  --manifest examples/sample_manifest.json \
  --tastes lime --formats pptx html --no-regen --out examples/sample
# → examples/sample/lime/deck.pptx / deck.html
```

> ⚠️ **オフラインデモは `--out examples/sample --tastes lime` 固定**。同梱の本文画像が
> `examples/sample/lime/images/` にあるためで、`--out` や `--tastes` を変えると本文画像が無い
> **空デッキ**になります（その場合 `build-only` は `ok:false` と `missing_bodies` を返します）。
> 他の配色・自前の素材で作るには、次の `generate`（OpenAI キーで本文画像を実生成）を使ってください。

### 2. 本番（素材から生成）

```bash
python cli.py generate \
  --input notes.md --input data.pdf \
  --type SCQA --scenario 課題駆動 --tone コーポレート・ネイビー \
  --goal 承認を得たい（提案） --target 社外・初対面 \
  --tastes navy --formats pptx pdf png html --out ./out/job1
```

- `--input` / `--outline`（骨子優先）は複数指定可。`--input-text` で直接テキストも渡せる
- `--tastes` は `config.yaml` の palette キー。同梱プリセットは8種（`lime` `navy` `dark` `emerald`
  `royal` `sunset` `crimson` `slate` — 下の「カラーパターン」参照）。未指定ならトーンから自動決定
- `--formats` の許容値は **`pptx` `pdf` `png` `html`**（既定=全部）。絞ると速い（例 `--formats pptx`
  は PPTX のみ・render/PDF をスキップ）

### 3. 修正（既存ジョブを指示で改訂）

```bash
python cli.py revise --out ./out/job1 --instruction "p3 をもっと強く。効果の数字を大きく。"
```

変更ページの本文画像だけ再生成する（課金最小）。

### 4. 実画像の自動取得（オプション・既定OFF）

議事録に登場する**実在の企業ロゴ・人物宣材・製品画像**を Web から自動取得してスライドに載せられる。
取ってきた画像は vision で「名前と画像が本当に一致するか」を厳格照合し、**合格（score≥80）したものだけ**使う
（似た名前の別会社ロゴなどは自動で弾く）。

```bash
# 既存ジョブに後付けで注入
python cli.py fetch-assets --out ./out/job1

# 生成時にまとめて（generate 完了後に自動実行）
python cli.py generate --input notes.md ... --fetch-assets
```

- 必要キー: `GEMINI_API_KEY`（抽出＋vision照合・必須）、`SERPAPI_KEY`（Google画像検索・推奨）
- 取得元: Clearbit Logo API / Wikipedia / Google Images（SerpAPI）
- 照合OKの素材が無いスライドは**図解のまま**（無理に載せない）。変更ページだけ再生成するため課金最小
- ⚠️ **取得画像の権利・利用可否の確認は利用者の責任**。結果 JSON の `catalog[].note` に出典URLが残る
- Web を使いたくない場合は `--photo-catalog`（手元の画像カタログ JSON）で同じ合成が可能

### Claude Code スキルとして

`skill/SKILL.md` を Claude Code のスキルとして使うと、**AskUserQuestion で5問**（型/シナリオ/トーン/目的/ターゲット）を
対話で選んで生成できる。詳細は `skill/SKILL.md`。

## カスタマイズ（config.yaml）

`config.default.yaml` をコピーして編集し、`DECK_CONFIG=./config.yaml`（`.env`）で読み込む。

| 項目 | 変わるもの |
|---|---|
| `brand.name/copyright/confidential_label` | 画像プロンプトの house style 名・フッター・上部バー |
| `brand.logos` / `assets_web/` | フッターロゴ・ウォーターマーク（画像は `assets_web/` に置く） |
| `palette.<taste>` | 固定 chrome の配色（見出し/アクセント/罫線 等） |
| `image_palette.<taste>` | gpt-image-2 のパレットトークン（`{ACC}{INK}{OLD}{BG}{SUB}`） |
| `params.*` | 対話5問の選択肢・説明・トーン→taste 対応 |

## カラーパターン（プリセット）

`config.default.yaml` に8つの配色プリセットを同梱。`--tastes <key>` で選ぶ（トーンの5問からは
`params.tone.taste_map` で対応づく）。色を変えても固定座標レイアウトは不変。

![palettes](docs/images/palettes.png)

| key | 用途の目安 | アクセント |
|---|---|---|
| `lime` | 明るい・勢い・スタートアップ | 黄緑 #C4D700 |
| `navy` | 信頼・堅実・BtoB | 紺 #00529C |
| `dark` | 高級感・ドラマ性（暗背景） | 金 #C9A24A |
| `emerald` | 成長・クリーン・環境/ヘルスケア | 緑 #059669 |
| `royal` | クリエイティブ・上質 | 紫 #7C3AED |
| `sunset` | 親しみ・エネルギッシュ | 橙 #EA580C |
| `crimson` | シャープ・モノクロ＋一点強調 | 赤 #DC2626 |
| `slate` | モダン・テック（暗背景） | 空色 #38BDF8 |

新しい配色は `config.yaml` の `palette.<key>`（chrome色）と `image_palette.<key>`（gpt-image
トークン）に1つ追加するだけで増やせる（`docs/config.md`）。

## 出力形式

| 形式 | 中身 |
|---|---|
| **PPTX** | 見出し/リード/フッター等が**編集可能テキストボックス**、本文図解は画像。PowerPoint/Keynote で直接編集 |
| HTML | `deck.html` + `frame.css`（固定 chrome 重畳・ブラウザで確認/微修正） |
| PDF | render(1536×1024 PNG)→ImageMagick 結合。頁数・寸法を機械検証 |
| PNG | `render/pNN.png`（コンタクトシートも生成） |

## 品質保証（QA）

`pipeline/check_deck.py`（機械QA）が PDF 寸法・頁数・全ページの寸法一致・アクセントバー座標・
フッターロゴ・箇条書き過多・テキスト量をチェック。`docs/qa-checklist.md` に手動レビュー観点。

## ライセンス
MIT
