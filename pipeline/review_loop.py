#!/usr/bin/env python3
"""品質ループのドライバ（機械QA部分）。

render → check_deck.py を回し、機械QAの high 指摘を JSON で集計する。
ビジョンQA（見出し/フッター固定・リード一行・body赤枠充填・顔見切れ・配色一貫）は
人/エージェントが contact_sheet を見て判定する（観点は LOOP.md 参照）。

high 指摘が 2周連続ゼロになるまで回すのがゴール（合否は終了コードで返す）。

使い方:
  python3 review_loop.py <out_root> --tastes lime navy dark --expect-pages 11
  → 各 taste_dir の check_deck を実行し、全 taste が passed なら 0、そうでなければ 1。
"""
from __future__ import annotations
import argparse
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def run_check(taste_dir: Path, expect_pages: int) -> dict:
    r = subprocess.run(
        [sys.executable, str(HERE / "check_deck.py"), str(taste_dir), f"--expect-pages={expect_pages}"],
        capture_output=True, text=True,
    )
    try:
        return json.loads(r.stdout)
    except json.JSONDecodeError:
        return {"target": str(taste_dir), "status": "error", "issues": [r.stdout + r.stderr]}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out_root")
    ap.add_argument("--tastes", nargs="+", default=["lime", "navy", "dark"])
    ap.add_argument("--expect-pages", type=int, default=11)
    args = ap.parse_args()

    out_root = Path(args.out_root)
    all_pass = True
    print("=== 機械QA（check_deck）===")
    for taste in args.tastes:
        td = out_root / taste
        if not td.exists():
            print(f"[{taste}] taste_dir 不在: {td}")
            all_pass = False
            continue
        rep = run_check(td, args.expect_pages)
        status = rep.get("status")
        print(f"[{taste}] {status}")
        for iss in rep.get("issues", []):
            print(f"    - {iss}")
        if status != "passed":
            all_pass = False

    print("\n=== ビジョンQA観点（contact_sheet を目視 or vision で確認）===")
    for v in (
        "見出し・eyebrow・フッターが全ページ固定座標で一致しているか",
        "リードが常に一行（折返し・見切れが無い）か",
        "body 図版が .body-img 枠（赤枠相当）をほぼ充填しているか（余白過大でない）",
        "人物写真の顔が見切れていない（頭頂〜顎が枠内）か",
        "配色（acc/ink/bg）が taste 内で一貫しているか",
        "画像内に重複した見出し/フッター/ページ番号が描かれていないか",
    ):
        print(f"    [ ] {v}")
    print("\n→ high 指摘が出たら manifest/プロンプト/zone_rule を修正→該当ページのみ "
          "`pipeline.py --only pNN` で再ビルド→本ループを再実行。2周連続ゼロで完了。")
    return 0 if all_pass else 1


if __name__ == "__main__":
    raise SystemExit(main())
