# deck manifest スキーマ（slide-forge pipeline）

`pipeline.py --manifest <file.json>` が読む JSON。各スライドの chrome テキスト
（eyebrow / headline / lead / source）と body 図解プロンプト、写真ゾーンの素材マップを
1 ファイルに持つ。**新デッキ＝新 manifest** で作れる。

サンプル: `examples/sample_manifest.json`（4 枚）。

## トップレベル

```jsonc
{
  "meta": {
    "title": "サンプル提案資料",                 // HTML <title> / フッターには出さない
    "total": 4,                                 // 総ページ数（PDF 頁数検証に使う）
    "cover": {                                  // p01（表紙）のタイトル重畳テキスト
      "eyebrow": "PROPOSAL",
      "headline_lines": ["新規事業の", "共創プラン"],  // 改行を明示（cover-headline）
      "sub": "〜 データで示す成長の道筋 〜",
      "meta": "2026.07 / サンプル株式会社"
    }
  },
  "tastes": ["lime", "navy", "dark"],   // 参考値。実際の生成対象は CLI --tastes が優先
  "slides": [ /* 下記 */ ]
}
```

## slides[] の各要素

```jsonc
{
  "page": 2,                       // 1 始まりのページ番号（PNG/PDF の pNN に対応）
  "cover": false,                  // true=表紙レイアウト（全面背景＋右2/3タイトル）。p01 のみ
  "eyebrow": "課題 / ISSUE",       // 固定 chrome：見出し上の小ラベル（eyebrow 色）
  "headline": "…",                 // 固定 chrome：大見出し（1〜2行。2行でもバー追従）
  "lead": "…",                     // 固定 chrome：見出し直下のリード（常に1行・溢れは詰めて隠す）
  "source": "出典: …",             // 固定 chrome：アクセントバー下の出典（無ければ ""）
  "body_visual": "HERO VISUAL: …", // gpt-image-2 への body-only プロンプト本文（後述トークン使用可）

  // --- 写真スライドのみ（PHOTO ZONE に実写を合成） ---
  "photos": [
    { "src": "sub/photo_a.jpg", "face": "north" },   // src は assets/sources/ 相対
    { "src": "sub/photo_b.jpg", "face": "center" }   // face: north(頭頂寄せ)/center/south(顎寄せ)
  ],
  "zone_rule": "row_normalize",    // 検出ゾーンの整形ルール（下表）
  "mark": "partner_logo.png"       // 任意：本文右上に重ねるロゴ画像（assets_web/ 配下）。省略可
}
```

### body_visual で使えるパレットトークン
プロンプト本文に書くと taste 別に差し替わる（config.image_palette）:
`{ACC}`（アクセント）, `{INK}`（本文文字）, `{OLD}`（従来/muted）, `{BG}`（背景）, `{SUB}`（補助）。
**重要**: body は図解のみ。見出し・バー・フッター・ロゴ・ページ番号・CONFIDENTIAL を描かせない
（描かせると DEFECT。後段の固定 chrome が重畳する）。

### zone_rule（PHOTO ZONE の読み順整形）
gpt-image-2 が描く PHOTO ZONE（薄い角丸プレースホルダ）を色検出した後、どう並べ・絞るか。

| zone_rule | 動作 |
|---|---|
| 省略 / `"default"` | 検出順（上→下・左→右）で先頭 N 個 |
| `"row_normalize"` | 1行カード行。x昇順＋ y/h を中央値に正規化（テキスト誤結合を補正） |
| `"below_y:380"` | y>380 のゾーンのみ x昇順で先頭 N |
| `"right_column_top3:900"` | x>900 の右列のみ y昇順で 3 個 |
| `"two_rows_top2_bottom4:320"` | y<320 上段2＋y>=320 下段4（各 x昇順） |
| `"big_plus_faces"` | 最大面積1枚＋右上(x>800,y<600)の顔2枚 |

> ゾーン検出は本質的にファジー。検出数が photos 数に満たない場合は警告（`!! zones=…`）が出る。
> 納品済みデッキを忠実再現したい場合は `pipeline.py --keep-composited` で再合成をスキップする。

## 出力ディレクトリ構成（out/<manifest-stem>/）
```
<out>/
  assets_web/                 # ロゴ等（HTML が ../assets_web を参照）
  <taste>/
    prompts/pNN.txt           # body-only プロンプト
    images/pNN.png            # gpt-image-2 body（写真合成後）
    images_clean/pNN.png      # 写真合成前 body（再合成用バックアップ）
    images_trim/pNN.png       # 周囲余白トリミング版（.body-img / PPTX body 用）
    deck.html / frame.css     # 固定 chrome 重畳（HTML）
    deck.pptx                 # 編集可能 PowerPoint（固定 chrome=テキストボックス）
    render/pNN.png            # render.js（playwright）出力
    deck.pdf / contact_sheet.png
```
