#!/usr/bin/env python3
"""slide-forge CLI — 手元テキスト/ファイル＋5パラメータ → 提案デッキ（HTML/PDF/PNG/PPTX）。

役割分担（課金安全）:
- LLM エージェント(claude/codex CLI)＝**pipeline 形式 manifest.json のコンテンツ生成のみ**。
  OpenAIキー無し・許可ツールのみ（llm.py の許可リスト）。
- ハーネス(本ファイル)＝素材読込＋`pipeline.py`（gpt-image-2 / 固定chrome / render / PDF / PPTX）
  ＋QAループ。OPENAI_API_KEY はハーネス側だけが持つ（画像生成のみ）。

サブコマンド:
  generate       素材＋5問 → manifest 生成(LLM) → 全形式ビルド＋QA
  build-only     既存 manifest からビルド（LLM を呼ばない・検証用）
  manifest-only  LLM で manifest.json 生成のみ（画像・ビルド無し）
  revise         既存ジョブを指示で改訂 → 変更ページのみ再生成
"""
from __future__ import annotations
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PIPELINE = HERE / "pipeline"
PROMPTS = HERE / "prompts"
LIB = PIPELINE / "lib"

# .env の実行系設定を起動時に反映（シェル環境が優先。値は表示しない）。
# OPENAI_API_KEY は gen_slide_images 側で読む（エージェントに渡さない課金隔離を維持）。
_ENV_KEYS = {"LLM_BACKEND", "CLAUDE_CODE_OAUTH_TOKEN", "CODEX_HOME", "CODEX_SANDBOX",
             "CODEX_WEB_SEARCH", "DECK_CONFIG", "DECK_ASSETS", "WORK_DIR", "MAX_SLIDES",
             "REVIEW_MAX_ROUNDS", "REVIEW_CLEAN_STREAK", "DECK_TASTE_MODE", "AGENT_TIMEOUT"}
_env_file = HERE / ".env"
if _env_file.exists():
    for _line in _env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
        _k, _, _v = _line.strip().partition("=")
        if _k in _ENV_KEYS and _v and _k not in os.environ:
            os.environ[_k] = _v.split("#", 1)[0].strip().strip('"').strip("'")

# --config を deckconfig import 前に反映
for _i, _a in enumerate(sys.argv):
    if _a == "--config" and _i + 1 < len(sys.argv):
        os.environ["DECK_CONFIG"] = str(Path(sys.argv[_i + 1]).resolve())
    elif _a.startswith("--config="):
        os.environ["DECK_CONFIG"] = str(Path(_a.split("=", 1)[1]).resolve())

sys.path.insert(0, str(LIB))
import deckconfig  # noqa: E402

ALL_FORMATS = ["pptx", "pdf", "png", "html"]
PER_TASTE_FILES = ["deck.pptx", "deck.pdf", "contact_sheet.png", "deck.html"]
ROLE_LABEL = deckconfig.ROLES


# ---------- tastes ----------

def _taste_for_tone(tone: str) -> str:
    return deckconfig.tone_taste_map().get(tone) or deckconfig.default_tastes()[0]


def _resolve_tastes(tone: str, tastes=None) -> list[str]:
    valid = deckconfig.default_tastes()
    if tastes:
        return [t for t in tastes if t in valid] or valid
    if os.environ.get("DECK_TASTE_MODE", "single").lower() == "all":
        return list(valid)
    return [_taste_for_tone(tone)]


# ---------- 素材（ローカルのみ）----------

def _read_material_file(path: str) -> str:
    """.md/.txt/.json はテキスト、.pdf は pypdf で本文抽出。"""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"入力ファイルが無い: {p}")
    if p.suffix.lower() == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError:
            raise RuntimeError("pdf 入力には pypdf が必要です（pip install pypdf）")
        reader = PdfReader(str(p))
        return "\n".join((pg.extract_text() or "") for pg in reader.pages).replace("\x00", "").strip()
    return p.read_text(encoding="utf-8", errors="ignore")


def _normalize_materials(inputs=None, input_texts=None, outlines=None, outline_texts=None) -> list[dict]:
    """{role, kind, text|path, origin} のリストに正規化。すべてローカル入力。"""
    mats: list[dict] = []
    for path in outlines or []:
        mats.append({"role": "outline", "kind": "file", "path": path, "origin": Path(path).name})
    for txt in outline_texts or []:
        mats.append({"role": "outline", "kind": "text", "text": txt, "origin": "構成案(text)"})
    for path in inputs or []:
        mats.append({"role": "meeting", "kind": "file", "path": path, "origin": Path(path).name})
    for txt in input_texts or []:
        mats.append({"role": "meeting", "kind": "text", "text": txt, "origin": "議事録(text)"})
    if not mats:
        raise ValueError("入力資料が必要です（--input / --input-text / --outline / --outline-text）")
    return mats


def _resolve_materials(mats: list[dict]) -> list[dict]:
    out = []
    for m in mats:
        text = _read_material_file(m["path"]) if m["kind"] == "file" else m.get("text", "")
        if text and text.strip():
            out.append({"role": m["role"], "origin": m.get("origin", m["role"]), "text": text})
    if not out:
        raise ValueError("入力資料の本文取得に失敗（空）")
    return out


def _compose_materials(resolved: list[dict]) -> str:
    blocks = []
    for i, m in enumerate(resolved, 1):
        label = ROLE_LABEL.get(m["role"], m["role"])
        blocks.append(f"### 資料{i} [{label}]（origin: {m['origin']}）\n{m['text'].strip()}")
    return "\n\n".join(blocks)


def _gather_materials(inputs=None, input_texts=None, outlines=None, outline_texts=None) -> tuple[str, list[dict]]:
    mats = _normalize_materials(inputs, input_texts, outlines, outline_texts)
    resolved = _resolve_materials(mats)
    return _compose_materials(resolved), resolved


# ---------- 写真セクション（任意・図解のみが既定）----------

def _load_photo_catalog(path) -> list[dict]:
    if not path or not Path(path).exists():
        return []
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    items = data.get("photos", data) if isinstance(data, dict) else data
    return [{"subject": it["subject"], "src": it["src"], "face": it.get("face", "center"),
             "note": it.get("note", "")} for it in items if it.get("subject") and it.get("src")]


def _photo_sections(catalog: list[dict]) -> tuple[str, str]:
    if not catalog:
        rules = ("- **写真・人物の顔は描かせない**（PHOTO ZONE を使わず図解のみで完結）。"
                 "実写素材は供給されていないため、人物は図解アイコン/カードで表現する。")
        return rules, ""
    rules = (
        "- **実写が活きる人物・作品は PHOTO ZONE を使う**（後段でハーネスが合成）。"
        "使うときは body_visual に「a clean light-{OLD} rounded rectangle PHOTO ZONE with a small PHOTO camera icon（顔は描かない）」を等間隔グリッドで描かせ、"
        "スライドに `photos:[{\"src\":\"<カタログのsrc>\",\"face\":\"north|center|south\"}]` と `zone_rule` を付ける。\n"
        "  - PHOTO ZONE の数と `photos` の数を一致させる。`zone_rule` は1行カード列なら `row_normalize`。\n"
        "  - **使ってよいのは下のカタログにある素材だけ**。無い素材・創作の人物を photos に書かない。\n"
        "  - 使った素材は fact_check.md に出典を記録する。")
    lines = "\n".join(f'  - {c["subject"]} → src="{c["src"]}" (face {c["face"]})'
                      + (f' ／ {c["note"]}' if c["note"] else "") for c in catalog)
    catalog_txt = ("\n## 利用可能な実写素材\n下記は許諾済みの素材です。**内容に対応するものだけ** PHOTO ZONE で使ってください。\n"
                   + lines + "\n")
    return rules, catalog_txt


def _manifest_prompt(params: dict, materials: str, out_dir: Path, catalog=None) -> str:
    tpl = (PROMPTS / "manifest_task.md").read_text(encoding="utf-8")
    photo_rules, photo_catalog = _photo_sections(catalog or [])
    for k, v in {
        "{{TYPE}}": params["type"], "{{SCENARIO}}": params["scenario"], "{{TONE}}": params["tone"],
        "{{GOAL}}": params["goal"], "{{TARGET}}": params["target"], "{{OUT}}": str(out_dir),
        "{{MAX_SLIDES}}": str(params["max_slides"]), "{{TASTES}}": ", ".join(params["tastes"]),
        "{{TASTES_JSON}}": ", ".join(f'"{t}"' for t in params["tastes"]),
        "{{PHOTO_RULES}}": photo_rules, "{{PHOTO_CATALOG}}": photo_catalog,
        "{{MATERIALS}}": materials.strip(), "{{MEETING_TEXT}}": materials.strip(),
        "{{BRAND}}": deckconfig.BRAND.get("name", ""),
    }.items():
        tpl = tpl.replace(k, v)
    return tpl


# ---------- pipeline / QA ----------

def run_pipeline(manifest_path: Path, build_dir: Path, tastes: list[str], formats: list[str],
                 assets=None, only=None, no_regen=False, regen_all=False) -> dict:
    cmd = [sys.executable, str(PIPELINE / "pipeline.py"),
           "--manifest", str(manifest_path), "--tastes", *tastes,
           "--formats", *formats, "--out", str(build_dir),
           "--config", str(deckconfig.CONFIG_PATH)]
    if assets:
        cmd += ["--assets", str(assets)]
    if only:
        cmd += ["--only", *only]
    if no_regen:
        cmd.append("--no-regen")
    if regen_all:
        cmd.append("--regen-all")
    p = subprocess.run(cmd, capture_output=True, text=True)
    images = len(re.findall(r"\bp\d{2}: ok\b", p.stdout))
    return {"ok": p.returncode == 0, "images_generated": images,
            "stdout_tail": p.stdout[-4000:], "stderr_tail": p.stderr[-2000:]}


def qa(build_dir: Path, tastes: list[str], expect_pages: int) -> dict:
    issues = {}
    for taste in tastes:
        td = build_dir / taste
        if not td.exists():
            issues[taste] = [f"taste_dir 不在: {td}"]
            continue
        r = subprocess.run([sys.executable, str(PIPELINE / "check_deck.py"), str(td),
                            f"--expect-pages={expect_pages}"], capture_output=True, text=True)
        try:
            rep = json.loads(r.stdout)
            if rep.get("issues"):
                issues[taste] = rep["issues"]
        except json.JSONDecodeError:
            issues[taste] = [r.stdout[-300:] or r.stderr[-300:]]
    return {"ok": not issues, "issues": issues}


def _collect_artifacts(build_dir: Path, tastes: list[str]) -> dict:
    artifacts = {}
    for taste in tastes:
        for name in PER_TASTE_FILES:
            f = build_dir / taste / name
            if f.exists():
                artifacts[f"{taste}/{name}"] = str(f)
    return artifacts


def _changed_pages(old, new) -> list[str]:
    if not old:
        return []
    om = {s["page"]: s for s in old.get("slides", [])}
    changed = []
    for s in new.get("slides", []):
        o = om.get(s["page"])
        if not o or any(o.get(k) != s.get(k) for k in ("body_visual", "headline", "eyebrow", "lead", "source")):
            changed.append(f"p{s['page']:02d}")
    return changed


def _validate_manifest(m: dict) -> dict:
    errs = []
    meta = m.get("meta", {})
    if "total" not in meta:
        errs.append("meta.total 無し")
    slides = m.get("slides", [])
    if not slides:
        errs.append("slides 空")
    pages = [s.get("page") for s in slides]
    if pages != list(range(1, len(slides) + 1)):
        errs.append(f"page が 1..N 連番でない: {pages}")
    if slides and not slides[0].get("cover"):
        errs.append("slides[0].cover が true でない")
    for s in slides:
        for k in ("eyebrow", "headline", "body_visual"):
            if not s.get(k):
                errs.append(f"p{s.get('page')}: {k} 無し")
    return {"ok": not errs, "issues": errs}


# ---------- 高水準コマンド ----------

def _params(type, scenario, tone, goal, target, tastes):
    return {"type": type, "scenario": scenario, "tone": tone, "goal": goal, "target": target,
            "tastes": tastes, "max_slides": int(os.environ.get("MAX_SLIDES", "11"))}


def _out_dir(out, prefix) -> Path:
    d = Path(out).resolve() if out else Path(os.environ.get("WORK_DIR", "./out")) / f"{prefix}-{int(time.time())}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def generate(inputs=None, input_texts=None, outlines=None, outline_texts=None,
             type="SCQA", scenario="課題駆動", tone=None, goal="承認を得たい（提案）",
             target="社外・初対面", out=None, tastes=None, formats=None,
             assets=None, photo_catalog=None) -> dict:
    import llm
    started = time.time()
    tone = tone or next(iter((deckconfig.PARAMS.get("tone", {}).get("options") or {"": ""}).keys()))
    formats = [f for f in (formats or ALL_FORMATS) if f in ALL_FORMATS] or ALL_FORMATS
    sel = _resolve_tastes(tone, tastes)
    params = _params(type, scenario, tone, goal, target, sel)
    out_dir = _out_dir(out, "job")
    build_dir = out_dir / "deck"
    catalog = _load_photo_catalog(photo_catalog or os.environ.get("PHOTO_CATALOG"))
    materials, resolved = _gather_materials(inputs, input_texts, outlines, outline_texts)

    res = llm.run_agent(_manifest_prompt(params, materials, out_dir, catalog), workdir=str(out_dir))
    mf = out_dir / "manifest.json"
    if not res["ok"] or not mf.exists():
        return {"ok": False, "stage": "manifest", "out_dir": str(out_dir),
                "llm_tail": (res.get("stderr") or "")[-800:] or "manifest.json 未生成",
                "elapsed_sec": round(time.time() - started, 1)}
    manifest = json.loads(mf.read_text(encoding="utf-8"))
    expect = manifest.get("meta", {}).get("total") or len(manifest.get("slides", []))
    history = _review_loop(manifest, mf, build_dir, sel, expect, formats, assets)
    artifacts = _collect_artifacts(build_dir, sel)
    ok = bool(artifacts) and (history[-1]["qa_ok"] if history else False)
    return {"ok": ok, "elapsed_sec": round(time.time() - started, 1), "out_dir": str(out_dir),
            "build_dir": str(build_dir), "tastes": sel, "formats": formats,
            "artifacts": artifacts, "review_history": history,
            "qa": (history[-1] if history else {}),
            "materials": [{"role": m["role"], "origin": m["origin"]} for m in resolved],
            "project": manifest.get("meta", {}).get("title"), "pages": expect}


def _review_loop(manifest, mf, build_dir, tastes, expect, formats, assets) -> list[dict]:
    import llm
    max_rounds = int(os.environ.get("REVIEW_MAX_ROUNDS", "6"))
    clean_needed = int(os.environ.get("REVIEW_CLEAN_STREAK", "2"))
    history, clean_streak, prev = [], 0, None
    # QA は render/PDF が要るので pdf/png を含めた形式でビルドする
    qa_formats = list(dict.fromkeys(formats + (["pdf", "png"] if "pdf" not in formats else [])))
    for rnd in range(max_rounds):
        changed = _changed_pages(prev, manifest) if prev else None
        only = changed or None
        if only:
            for taste in tastes:
                for pg in only:
                    f = build_dir / taste / "images" / f"{pg}.png"
                    if f.exists():
                        f.unlink()
        build = run_pipeline(mf, build_dir, tastes, qa_formats, assets=assets, only=only)
        q = qa(build_dir, tastes, expect)
        mech = [] if build["ok"] else ["pipeline:" + build["stderr_tail"][-400:]]
        for taste, iss in q["issues"].items():
            mech += [f"[{taste}] {x}" for x in iss]
        blocking = bool(mech)
        history.append({"round": rnd, "build_ok": build["ok"], "qa_ok": q["ok"] and build["ok"],
                        "n_issues": len(mech), "issues": mech[:20]})
        if not blocking:
            clean_streak += 1
            if clean_streak >= clean_needed:
                break
            prev = json.loads(json.dumps(manifest))
            continue
        clean_streak = 0
        if rnd == max_rounds - 1:
            break
        prev = json.loads(json.dumps(manifest))
        fres = llm.run_agent(_fix_prompt(mf, mech), workdir=str(mf.parent))
        manifest = json.loads(mf.read_text(encoding="utf-8"))
    return history


def _fix_prompt(mf: Path, issues: list[str]) -> str:
    tpl = PROMPTS / "manifest_fix.md"
    body = tpl.read_text(encoding="utf-8") if tpl.exists() else "manifest.json を最小修正してください。\n"
    body = body.replace("{{MANIFEST}}", str(mf))
    return body + "\n" + "\n".join(f"- {x}" for x in issues) + f"\n\n修正対象: {mf}\n"


def build_only(manifest_path, out=None, tastes=None, formats=None, no_regen=False,
               regen_all=False, assets=None) -> dict:
    mf = Path(manifest_path).resolve()
    manifest = json.loads(mf.read_text(encoding="utf-8"))
    expect = manifest.get("meta", {}).get("total") or len(manifest.get("slides", []))
    sel = [t for t in (tastes or deckconfig.default_tastes()) if t in deckconfig.default_tastes()] \
        or deckconfig.default_tastes()
    formats = [f for f in (formats or ALL_FORMATS) if f in ALL_FORMATS] or ALL_FORMATS
    out_dir = Path(out).resolve() if out else mf.parent / "deck"
    build = run_pipeline(mf, out_dir, sel, formats, assets=assets, no_regen=no_regen, regen_all=regen_all)
    q = qa(out_dir, sel, expect) if ("pdf" in formats or "png" in formats) else {"ok": build["ok"], "issues": {}}
    # --no-regen で本文画像が無いと「無言で空デッキ」になるため、欠落を検出して ok=false + 誘導。
    missing = [f"{t}/p{n:02d}" for t in sel for n in range(1, expect + 1)
               if not (out_dir / t / "images" / f"p{n:02d}.png").exists()]
    res = {"ok": build["ok"] and q["ok"] and not missing, "build": build, "qa": q,
           "artifacts": _collect_artifacts(out_dir, sel), "build_dir": str(out_dir)}
    if missing:
        res["missing_bodies"] = missing
        res["hint"] = ("本文画像が見つかりません。--no-regen は既存 body 必須です。"
                       "API 無しのオフラインデモは `--out examples/sample --tastes lime` を使うか、"
                       "`generate`（OpenAI キーで実生成）を使ってください。")
    return res


def manifest_only(inputs=None, input_texts=None, outlines=None, outline_texts=None,
                  type="SCQA", scenario="課題駆動", tone=None, goal="承認を得たい（提案）",
                  target="社外・初対面", out=None, tastes=None, photo_catalog=None) -> dict:
    import llm
    tone = tone or next(iter((deckconfig.PARAMS.get("tone", {}).get("options") or {"": ""}).keys()))
    sel = _resolve_tastes(tone, tastes)
    params = _params(type, scenario, tone, goal, target, sel)
    out_dir = _out_dir(out, "manifest")
    catalog = _load_photo_catalog(photo_catalog or os.environ.get("PHOTO_CATALOG"))
    materials, _ = _gather_materials(inputs, input_texts, outlines, outline_texts)
    res = llm.run_agent(_manifest_prompt(params, materials, out_dir, catalog), workdir=str(out_dir))
    mf = out_dir / "manifest.json"
    result = {"agent_ok": res["ok"], "out_dir": str(out_dir), "manifest_exists": mf.exists()}
    if mf.exists():
        try:
            m = json.loads(mf.read_text(encoding="utf-8"))
            result["valid_json"] = True
            result["schema"] = _validate_manifest(m)
            result["summary"] = {"title": m.get("meta", {}).get("title"),
                                 "total": m.get("meta", {}).get("total"),
                                 "n_slides": len(m.get("slides", []))}
        except json.JSONDecodeError as e:
            result["valid_json"] = False
            result["error"] = str(e)
    else:
        result["llm_tail"] = (res.get("stderr") or res.get("stdout") or "")[-800:]
    return result


def revise(out_dir, instruction, tastes=None, formats=None, assets=None) -> dict:
    import llm
    started = time.time()
    out_dir = Path(out_dir).resolve()
    mf = out_dir / "manifest.json"
    build_dir = out_dir / "deck"
    if not mf.exists():
        return {"ok": False, "stage": "revise", "error": "元ジョブの manifest.json が無い"}
    sel = [t for t in (tastes or deckconfig.default_tastes()) if t in deckconfig.default_tastes()] \
        or deckconfig.default_tastes()
    formats = [f for f in (formats or ALL_FORMATS) if f in ALL_FORMATS] or ALL_FORMATS
    old = json.loads(mf.read_text(encoding="utf-8"))
    tpl = PROMPTS / "manifest_revise.md"
    prompt = (tpl.read_text(encoding="utf-8") if tpl.exists()
              else "manifest.json を指示で最小修正: {{MANIFEST}}\n指示: {{INSTRUCTION}}\n")
    prompt = prompt.replace("{{MANIFEST}}", str(mf)).replace("{{INSTRUCTION}}", instruction.strip())
    res = llm.run_agent(prompt, workdir=str(out_dir))
    if not res["ok"]:
        return {"ok": False, "stage": "revise", "llm_tail": (res.get("stderr") or "")[-800:]}
    new = json.loads(mf.read_text(encoding="utf-8"))
    expect = new.get("meta", {}).get("total") or len(new.get("slides", []))
    changed = _changed_pages(old, new)
    if changed:
        for taste in sel:
            for pg in changed:
                f = build_dir / taste / "images" / f"{pg}.png"
                if f.exists():
                    f.unlink()
    qa_formats = list(dict.fromkeys(formats + (["pdf", "png"] if "pdf" not in formats else [])))
    build = run_pipeline(mf, build_dir, sel, qa_formats, assets=assets, only=changed or None)
    q = qa(build_dir, sel, expect)
    artifacts = _collect_artifacts(build_dir, sel)
    return {"ok": build["ok"] and q["ok"] and bool(artifacts), "changed_pages": changed,
            "tastes": sel, "artifacts": artifacts, "qa": q,
            "elapsed_sec": round(time.time() - started, 1),
            "project": new.get("meta", {}).get("title"), "pages": expect}


# ---------- 実画像の自動取得（オプション・既定OFF） ----------

def _manifest_text(manifest: dict) -> str:
    """固有名詞抽出のための manifest 全文（タイトル＋各スライドの文言＋body_visual）。"""
    parts = [manifest.get("meta", {}).get("title", "")]
    for s in manifest.get("slides", []):
        for k in ("eyebrow", "headline", "lead", "source", "body_visual"):
            if s.get(k):
                parts.append(str(s[k]))
    return "\n".join(p for p in parts if p)


def _inject_prompt(mf_path: Path, catalog: list[dict]) -> str:
    tpl = PROMPTS / "manifest_inject_assets.md"
    body = tpl.read_text(encoding="utf-8") if tpl.exists() else (
        "既存 manifest.json に、下記カタログの実画像を載せる PHOTO ZONE を最小注入し上書き保存してください。"
        "pipeline スキーマ厳守・画像/ネット禁止・関係スライドが無い subject は使わない。\n"
        "manifest: {{MANIFEST}}\nカタログ:\n{{CATALOG}}\n")
    cat = "\n".join(f'- {c["subject"]} → src="{c["src"]}" (face {c["face"]})'
                    + (f' ／ {c["note"]}' if c.get("note") else "") for c in catalog)
    return body.replace("{{MANIFEST}}", str(mf_path)).replace("{{CATALOG}}", cat)


def fetch_assets(out_dir, tastes=None, formats=None, regen=True) -> dict:
    """既存ジョブの manifest から固有名詞を抽出 → Web取得＋vision照合 → OKのみ
    assets/sources に保存し、LLM で PHOTO ZONE を注入 → 変更頁のみ再生成する。

    既定OFFのオプション機能。GEMINI_API_KEY（抽出+照合）が必須、SERPAPI_KEY（画像検索）推奨。
    取得画像の権利確認は利用者の責任（fact 用に出典URLを結果へ残す）。
    """
    import llm
    started = time.time()
    out_dir = Path(out_dir).resolve()
    mf = out_dir / "manifest.json"
    build_dir = out_dir / "deck"
    if not mf.exists():
        return {"ok": False, "stage": "fetch-assets", "error": "元ジョブの manifest.json が無い"}
    # .env から取得系キーを読み込む（gen_slide_images と同じ流儀・値は表示しない）
    env_file = HERE / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            k, _, v = line.strip().partition("=")
            if k in {"GEMINI_API_KEY", "SERPAPI_KEY", "SERPAPI_API_KEY", "VISION_MODEL",
                     "EXTRACT_MODEL"} and v and k not in os.environ:
                os.environ[k] = v.strip().strip('"').strip("'")
    if not os.environ.get("GEMINI_API_KEY"):
        return {"ok": False, "stage": "fetch-assets",
                "error": "GEMINI_API_KEY 未設定（実画像取得は抽出+vision照合に Gemini を使う）"}
    sys.path.insert(0, str(LIB))
    import asset_resolver  # noqa: E402
    manifest = json.loads(mf.read_text(encoding="utf-8"))
    old = json.loads(json.dumps(manifest))
    sel = [t for t in (tastes or deckconfig.default_tastes()) if t in deckconfig.default_tastes()] \
        or deckconfig.default_tastes()
    formats = [f for f in (formats or ALL_FORMATS) if f in ALL_FORMATS] or ALL_FORMATS

    # per-job assets ルート（assets_web=既定からコピー、assets/sources=取得画像）
    assets_root = out_dir / "assets_root"
    sources = assets_root / "assets" / "sources"
    sources.mkdir(parents=True, exist_ok=True)
    default_web = Path(os.environ.get("DECK_ASSETS", HERE / "assets_web"))
    dest_web = assets_root / "assets_web"
    if default_web.exists() and not dest_web.exists():
        shutil.copytree(default_web, dest_web)

    # 1) 抽出 → 2) 取得＋vision照合（OKのみカタログ化）
    entities = asset_resolver.extract_entities(_manifest_text(manifest))
    resolved = asset_resolver.resolve_all(entities, sources) if entities else []
    ok = [r for r in resolved if r["verdict"] == "OK" and r["best_file"]]
    catalog = [{"subject": r["name"], "src": r["best_file"], "face": "center",
                "note": f'{r["source"]} / {r["best_url"]}'} for r in ok]
    summary = {"entities": len(entities), "ok": len(ok),
               "ng_or_check": len(resolved) - len(ok),
               "ok_subjects": [r["name"] for r in ok]}
    if not catalog:
        return {"ok": True, "changed_pages": [], "catalog": [], "summary": summary,
                "note": "照合OKの素材なし → 図解のまま変更しない",
                "assets_dir": str(assets_root), "elapsed_sec": round(time.time() - started, 1)}

    # 3) LLM で PHOTO ZONE を最小注入
    res = llm.run_agent(_inject_prompt(mf, catalog), workdir=str(out_dir))
    if not res["ok"]:
        return {"ok": False, "stage": "inject", "summary": summary,
                "llm_tail": (res.get("stderr") or "")[-600:] or "注入失敗",
                "elapsed_sec": round(time.time() - started, 1)}
    new = json.loads(mf.read_text(encoding="utf-8"))
    expect = new.get("meta", {}).get("total") or len(new.get("slides", []))
    changed = _changed_pages(old, new)

    # 4) 変更頁のみ再生成（per-job assets で実画像を合成）
    artifacts, q = {}, {"ok": True, "issues": {}}
    built_ok = True
    if regen and changed:
        for taste in sel:
            for pg in changed:
                f = build_dir / taste / "images" / f"{pg}.png"
                if f.exists():
                    f.unlink()
        qa_formats = list(dict.fromkeys(formats + (["pdf", "png"] if "pdf" not in formats else [])))
        build = run_pipeline(mf, build_dir, sel, qa_formats, assets=str(assets_root), only=changed)
        q = qa(build_dir, sel, expect)
        artifacts = _collect_artifacts(build_dir, sel)
        built_ok = build["ok"] and q["ok"]
    return {"ok": built_ok, "changed_pages": changed, "catalog": catalog, "summary": summary,
            "assets_dir": str(assets_root), "artifacts": artifacts, "qa": q,
            "rights_note": "取得画像の権利/利用可否の確認は利用者の責任（note に出典URLあり）",
            "elapsed_sec": round(time.time() - started, 1)}


# ---------- CLI ----------

def _add_common(sp):
    sp.add_argument("--config")
    sp.add_argument("--tastes", nargs="+", default=None)
    sp.add_argument("--formats", nargs="+", default=None, help=" ".join(ALL_FORMATS))
    sp.add_argument("--out")
    sp.add_argument("--assets")


def _add_params(sp):
    sp.add_argument("--type", default="SCQA")
    sp.add_argument("--scenario", default="課題駆動")
    sp.add_argument("--tone", default=None)
    sp.add_argument("--goal", default="承認を得たい（提案）")
    sp.add_argument("--target", default="社外・初対面")


def _add_inputs(sp):
    sp.add_argument("--input", action="append", default=[], help="議事録/事実の .md/.txt/.json/.pdf（複数可）")
    sp.add_argument("--input-text", action="append", default=[], help="議事録/事実の直接テキスト（複数可）")
    sp.add_argument("--outline", action="append", default=[], help="構成案/骨子の .md/.txt/.json/.pdf（複数可）")
    sp.add_argument("--outline-text", action="append", default=[], help="構成案の直接テキスト（複数可）")
    sp.add_argument("--photo-catalog", help="宣材カタログ JSON（任意・既定=図解のみ）")


def main():
    ap = argparse.ArgumentParser(description="slide-forge deck generator")
    sub = ap.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("generate", help="素材＋5問 → manifest 生成 → 全形式ビルド")
    _add_common(g); _add_params(g); _add_inputs(g)
    g.add_argument("--fetch-assets", action="store_true",
                   help="生成後に実画像（ロゴ/宣材/製品）をWeb取得+vision照合して注入（既定OFF・要 GEMINI_API_KEY）")

    b = sub.add_parser("build-only", help="既存 manifest からビルド（LLM 無し）")
    _add_common(b)
    b.add_argument("--manifest", required=True)
    b.add_argument("--no-regen", action="store_true")
    b.add_argument("--regen-all", action="store_true")

    m = sub.add_parser("manifest-only", help="LLM で manifest.json 生成のみ")
    _add_common(m); _add_params(m); _add_inputs(m)

    r = sub.add_parser("revise", help="既存ジョブを指示で改訂")
    _add_common(r)
    r.add_argument("--instruction", required=True)

    fa = sub.add_parser("fetch-assets",
                        help="実画像（ロゴ/宣材/製品）をWeb取得+vision照合してデッキに注入（要 GEMINI_API_KEY）")
    _add_common(fa)
    fa.add_argument("--no-regen", action="store_true", help="注入のみ（再ビルドしない）")

    a = ap.parse_args()
    if a.cmd == "build-only":
        out = build_only(a.manifest, out=a.out, tastes=a.tastes, formats=a.formats,
                         no_regen=a.no_regen, regen_all=a.regen_all, assets=a.assets)
    elif a.cmd == "manifest-only":
        out = manifest_only(inputs=a.input, input_texts=a.input_text, outlines=a.outline,
                            outline_texts=a.outline_text, type=a.type, scenario=a.scenario,
                            tone=a.tone, goal=a.goal, target=a.target, out=a.out,
                            tastes=a.tastes, photo_catalog=a.photo_catalog)
    elif a.cmd == "revise":
        out = revise(out_dir=a.out, instruction=a.instruction, tastes=a.tastes,
                     formats=a.formats, assets=a.assets)
    elif a.cmd == "fetch-assets":
        out = fetch_assets(out_dir=a.out, tastes=a.tastes, formats=a.formats,
                           regen=not a.no_regen)
    else:
        out = generate(inputs=a.input, input_texts=a.input_text, outlines=a.outline,
                       outline_texts=a.outline_text, type=a.type, scenario=a.scenario,
                       tone=a.tone, goal=a.goal, target=a.target, out=a.out, tastes=a.tastes,
                       formats=a.formats, assets=a.assets, photo_catalog=a.photo_catalog)
        if a.fetch_assets and out.get("ok"):
            out["fetch_assets"] = fetch_assets(out_dir=out["out_dir"], tastes=a.tastes,
                                               formats=a.formats)
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
