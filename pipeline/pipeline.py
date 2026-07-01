#!/usr/bin/env python3
"""提案デッキ生成パイプライン（end-to-end ドライバ）。

manifest（SLIDES 形式）＋ tastes ＋ assets/sources から、
prompts 生成 → body 生成(gpt-image-2) → 写真合成 → 固定 chrome 合成 → render → PDF/PPTX
までを一気通貫で実行する。冪等（既存スキップ・再実行可）。

使い方:
  python3 pipeline.py --manifest M.json --tastes navy --formats pptx pdf png html
  python3 pipeline.py --manifest M.json --tastes navy --no-regen --formats pptx  # 既存body再利用でPPTXのみ

配色・ロゴ・コピーライトは config（--config / DECK_CONFIG / config.default.yaml）から供給。
OPENAI_API_KEY は gen_slide_images.py 経由で参照（画像生成のみ・値は表示しない）。
"""
from __future__ import annotations
import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
LIB = HERE / "lib"
sys.path.insert(0, str(LIB))

# --config は deckconfig の import より前に環境変数へ反映する（config は import 時に確定するため）。
for _i, _a in enumerate(sys.argv):
    if _a == "--config" and _i + 1 < len(sys.argv):
        os.environ["DECK_CONFIG"] = str(Path(sys.argv[_i + 1]).resolve())
    elif _a.startswith("--config="):
        os.environ["DECK_CONFIG"] = str(Path(_a.split("=", 1)[1]).resolve())

import build_prompts          # noqa: E402
import compose                # noqa: E402
import composite_photos       # noqa: E402
import make_pdf               # noqa: E402

GEN_SLIDE = LIB / "gen_slide_images.py"
ALL_FORMATS = ["pptx", "pdf", "png", "html"]


def _load_gen():
    """gpt-image-2 生成モジュールを動的ロード（OPENAI_API_KEY は .env / 環境変数から）。"""
    spec = importlib.util.spec_from_file_location("gen_slide_images", GEN_SLIDE)
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    gen.load_env()
    return gen


def log(msg: str) -> None:
    print(msg, flush=True)


# ---------- ステージ ----------

def stage_prompts(manifest: dict, taste: str, taste_dir: Path, pages: list[int]) -> None:
    pdir = taste_dir / "prompts"
    pdir.mkdir(parents=True, exist_ok=True)
    for slide in manifest["slides"]:
        if slide["page"] not in pages:
            continue
        txt = build_prompts.build_prompt(slide, taste)
        (pdir / f"p{slide['page']:02d}.txt").write_text(txt, encoding="utf-8")
    log(f"[{taste}] prompts: {len(pages)} 件 → {pdir}")


def stage_bodies(manifest: dict, taste: str, taste_dir: Path, pages: list[int],
                 gen, regen_all: bool, no_regen: bool) -> None:
    imgdir = taste_dir / "images"
    imgdir.mkdir(parents=True, exist_ok=True)
    pdir = taste_dir / "prompts"
    todo = []
    for n in pages:
        out = imgdir / f"p{n:02d}.png"
        if out.exists() and not regen_all:
            log(f"[{taste}] p{n:02d}: 既存 body をスキップ")
            continue
        if no_regen:
            if not out.exists():
                log(f"[{taste}] p{n:02d}: !! --no-regen だが body が無い")
            continue
        todo.append(n)
    if not todo:
        return
    if gen is None:
        log(f"[{taste}] body 生成スキップ（--no-regen 指定）")
        return
    for n in todo:
        prompt = (pdir / f"p{n:02d}.txt").read_text(encoding="utf-8")
        out = imgdir / f"p{n:02d}.png"
        ok = False
        for attempt in range(3):
            res = gen.generate(prompt, out, "1536x1024")
            if res.get("status") == "generated":
                ok = True
                break
            time.sleep(8 * (attempt + 1))
        log(f"[{taste}] p{n:02d}: {'ok' if ok else 'FAIL ' + str(res.get('error',''))[:120]}")


def stage_composite(manifest: dict, taste: str, taste_dir: Path, pages: list[int],
                    sources_dir: Path, keep_composited: bool) -> None:
    imgdir = taste_dir / "images"
    bak = taste_dir / "images_clean"
    bak.mkdir(parents=True, exist_ok=True)
    for slide in manifest["slides"]:
        n = slide["page"]
        if n not in pages or not slide.get("photos"):
            continue
        src = imgdir / f"p{n:02d}.png"
        clean = bak / f"p{n:02d}.png"
        if keep_composited and src.exists():
            log(f"[{taste}] p{n:02d}: 合成済み body を保持（--keep-composited）")
            continue
        if not clean.exists() and src.exists():
            shutil.copy2(src, clean)
        elif clean.exists():
            shutil.copy2(clean, src)
        zn, pasted = composite_photos.composite_slide(taste, slide, imgdir, sources_dir)
        flag = "OK" if zn == len(slide["photos"]) else f"!! zones={zn} photos={len(slide['photos'])}"
        log(f"[{taste}] p{n:02d}: zones={zn} pasted={pasted} {flag}")


def stage_compose(manifest: dict, taste: str, taste_dir: Path) -> Path:
    deck = compose.build(manifest, taste, taste_dir)
    log(f"[{taste}] deck.html + frame.css → {taste_dir}")
    return deck


def stage_pptx(manifest: dict, taste: str, taste_dir: Path) -> Path:
    import make_pptx
    pptx = make_pptx.build(manifest, taste, taste_dir)
    log(f"[{taste}] deck.pptx → {pptx}")
    return pptx


def stage_render(taste_dir: Path) -> Path:
    deck = taste_dir / "deck.html"
    render_dir = taste_dir / "render"
    render_dir.mkdir(parents=True, exist_ok=True)
    render_js = LIB / "render.js"
    r = subprocess.run(["node", str(render_js), str(deck), str(render_dir), ".slide", "1536", "1024"],
                       capture_output=True, text=True, cwd=str(LIB))
    if r.returncode != 0:
        log(f"[render] node 失敗: {r.stderr[:400]}")
        if not list(render_dir.glob("p*.png")):
            raise SystemExit(f"render に失敗し、既存 PNG も無い: {render_dir}")
        log(f"[render] 既存 render PNG を再利用: {render_dir}")
    else:
        log(f"[render] {r.stdout.strip().splitlines()[-1] if r.stdout.strip() else 'done'}")
    return render_dir


def stage_pdf(taste_dir: Path, expected_pages: int) -> dict:
    render_dir = taste_dir / "render"
    out_pdf = taste_dir / "deck.pdf"
    contact = taste_dir / "contact_sheet.png"
    res = make_pdf.build_pdf(render_dir, out_pdf, expected_pages, contact)
    if not res.get("ok"):
        log(f"[pdf] !! 検証失敗: {res.get('error')}")
        raise SystemExit(f"PDF 検証失敗（{taste_dir.name}）: {res.get('error')}")
    log(f"[pdf] OK pages={res['pages']} pts={res.get('page_pts')} "
        f"mtime={res['mtime']} size={res['size_bytes']//1024}KB → {out_pdf}")
    return res


# ---------- ドライバ ----------

def run_taste(manifest: dict, taste: str, out_root: Path, sources_dir: Path,
              assets_web: Path, pages: list[int], args) -> None:
    taste_dir = out_root / taste
    taste_dir.mkdir(parents=True, exist_ok=True)
    dest_web = out_root / "assets_web"
    if assets_web.exists() and not dest_web.exists():
        shutil.copytree(assets_web, dest_web)

    gen = None
    if not args.no_regen:
        gen = _load_gen()

    formats = args.formats
    stage_prompts(manifest, taste, taste_dir, pages)
    stage_bodies(manifest, taste, taste_dir, pages, gen, args.regen_all, args.no_regen)
    stage_composite(manifest, taste, taste_dir, pages, sources_dir, args.keep_composited)
    stage_compose(manifest, taste, taste_dir)      # html + images_trim（PPTX/PDF の共通入力）
    if "pptx" in formats:
        stage_pptx(manifest, taste, taste_dir)
    need_render = ("png" in formats or "pdf" in formats) and not args.skip_render
    if not need_render:
        return
    stage_render(taste_dir)
    if "pdf" in formats and not args.skip_pdf:
        stage_pdf(taste_dir, manifest["meta"]["total"])


def main() -> int:
    ap = argparse.ArgumentParser(description="slide-forge deck pipeline")
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--tastes", nargs="+", default=None)
    ap.add_argument("--config", default=None, help="config.yaml（未指定は DECK_CONFIG / config.default.yaml）")
    ap.add_argument("--formats", nargs="+", default=list(ALL_FORMATS),
                    help=f"生成する形式（{' '.join(ALL_FORMATS)}）。既定=全部")
    ap.add_argument("--out", default=None)
    ap.add_argument("--assets", default=None, help="assets ルート（assets_web/ と assets/sources/ を含む）")
    ap.add_argument("--only", nargs="+", default=None, help="pNN ... 指定ページのみ生成/合成")
    ap.add_argument("--no-regen", action="store_true", help="gpt-image-2 を呼ばず既存 body を使う")
    ap.add_argument("--regen-all", action="store_true", help="既存 body も上書き再生成")
    ap.add_argument("--skip-pdf", action="store_true")
    ap.add_argument("--skip-render", action="store_true")
    ap.add_argument("--keep-composited", action="store_true",
                    help="既に写真合成済みの body を再合成せず保持")
    args = ap.parse_args()

    manifest_path = Path(args.manifest).resolve()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    total = manifest["meta"]["total"]

    if args.assets:
        assets_root = Path(args.assets).resolve()
        assets_web = assets_root / "assets_web"
        sources_dir = assets_root / "assets" / "sources"
    else:
        assets_web = Path(os.environ.get("DECK_ASSETS", REPO_ROOT / "assets_web")).resolve()
        sources_dir = REPO_ROOT / "assets" / "sources"

    out_root = (Path(args.out).resolve() if args.out
                else manifest_path.parent / "out" / manifest_path.stem)
    out_root.mkdir(parents=True, exist_ok=True)

    if args.only:
        pages = [int(s.lstrip("pP").lstrip("0") or "0") for s in args.only]
    else:
        pages = list(range(1, total + 1))

    sel = args.tastes or list(build_prompts.PALETTES.keys())
    tastes = [t for t in sel if t in build_prompts.PALETTES]
    formats = [f for f in args.formats if f in ALL_FORMATS]
    args.formats = formats or list(ALL_FORMATS)
    log(f"=== pipeline: manifest={manifest_path.name} tastes={tastes} formats={args.formats} "
        f"pages={pages} out={out_root} config={os.environ.get('DECK_CONFIG','default')} ===")
    for taste in tastes:
        log(f"\n--- TASTE: {taste} ---")
        run_taste(manifest, taste, out_root, sources_dir, assets_web, pages, args)
    log("\nALL DONE")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
