# Quickstart

## 0. 依存インストール
```bash
pip install -r requirements.txt
cd pipeline/lib && npm install && npx playwright install chromium && cd ../..
```
外部 CLI（`magick` / `pdfinfo` / `pdftoppm`）も入れる（macOS: `brew install imagemagick poppler`）。

## 1. API 無しで動作確認（同梱サンプル）
同梱の本文画像（`examples/sample/lime/images/`）を使うので OpenAI キー無しで HTML/PPTX が出る:
```bash
python cli.py build-only --manifest examples/sample_manifest.json \
  --tastes lime --formats pptx html --no-regen --out examples/sample
open examples/sample/lime/deck.pptx
```

> ⚠️ このデモは **`--out examples/sample --tastes lime` 固定**。`--out`/`--tastes` を変えると本文画像が
> 無い空デッキになり、`build-only` は `ok:false` + `missing_bodies` を返す。他の配色や自前素材は
> `generate`（下記）で本文画像を実生成する。

PDF/PNG も確認するなら（Playwright 必要）:
```bash
python cli.py build-only --manifest examples/sample_manifest.json \
  --tastes lime --formats pdf png --no-regen --out examples/sample
```

## 2. 認証を設定
```bash
cp .env.example .env
# OPENAI_API_KEY=sk-...            画像生成のみ
# LLM_BACKEND=claude               claude なら CLAUDE_CODE_OAUTH_TOKEN、codex なら CODEX_HOME
cp config.default.yaml config.yaml # brand/palette/logos を自社用に編集
```

## 3. 本番生成
```bash
python cli.py generate --input notes.md \
  --type SCQA --scenario 課題駆動 --tone コーポレート・ネイビー \
  --goal 承認を得たい（提案） --target 社外・初対面 \
  --tastes navy --formats pptx pdf png html --out ./out/job1
```

## 4. 修正
```bash
python cli.py revise --out ./out/job1 --instruction "p3をもっと強く"
```

## 5. 実画像の自動取得（オプション・既定OFF）
議事録中の実在固有名詞（企業ロゴ/人物宣材/製品）を Web から取得し、vision 照合に合格した
ものだけスライドに合成する。`.env` に `GEMINI_API_KEY`（必須）と `SERPAPI_KEY`（推奨）を設定して:
```bash
python cli.py fetch-assets --out ./out/job1          # 既存ジョブに後付け
python cli.py generate ... --fetch-assets            # 生成時にまとめて
```
> 取得画像の権利確認は利用者の責任（結果 JSON に出典 URL が残る）。詳細は README の
> 「実画像の自動取得」。

## トラブルシュート
- `OPENAI_API_KEY is not available` → `.env` に鍵を設定（画像生成のみで使う）。
- `render に失敗` → `npx playwright install chromium` 済みか確認。PPTX/HTML は render 不要。
- `codex/claude CLI が見つからない` → `LLM_BACKEND` に対応する CLI を PATH に。`build-only` は LLM 不要。
