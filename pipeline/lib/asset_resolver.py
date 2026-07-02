"""固有名詞 → Web画像 自動取得 ＋ vision で名前↔画像の「ずれ」検証（オプション機能・既定OFF）。

manifest 中の実在固有名詞（企業ロゴ/人物宣材/製品画像/作品ビジュアル）を抽出し、
Web から候補画像を取得 → vision で「名前と画像が本当に一致するか」を厳格採点し、
OK のものだけをカタログとして返す。

役割分担（課金隔離）: 取得・vision 照合はハーネス側だけが鍵を持つ。LLM エージェントには渡さない。

必要な環境変数（この機能を使う場合のみ）:
- GEMINI_API_KEY : 固有名詞抽出＋vision 照合（必須）
- SERPAPI_KEY    : Google 画像検索による候補取得（推奨。無くても Clearbit/Wikipedia は動く）

公開関数:
- extract_entities(text)       : 文章から固有名詞を抽出 → [{name,type,hint_domain}]
- resolve_all(entities, dl_dir): 各エンティティを取得＋照合 → [{name,type,verdict,score,best_file,...}]
- VERDICT: score>=80 OK / 60-79 要確認 / <60 NG
"""
from __future__ import annotations
import base64
import json
import os
import re
import urllib.parse
from io import BytesIO
from pathlib import Path

import requests
from PIL import Image

UA = {"User-Agent": "slide-forge-asset-resolver/1.0"}
MAX_CAND = int(os.environ.get("MAX_CANDIDATES", "4"))
OK_TH = int(os.environ.get("ASSET_OK_SCORE", "80"))
CHK_TH = int(os.environ.get("ASSET_CHECK_SCORE", "60"))


# ---------- 固有名詞抽出（Gemini） ----------
def _gemini_key() -> str | None:
    return os.environ.get("GEMINI_API_KEY")


def _gemini_json(model: str, parts: list, max_tokens: int = 2048, thinking: int = 1024) -> tuple[dict | None, str]:
    key = _gemini_key()
    if not key:
        return None, "GEMINI_API_KEY未設定"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
    payload = {"contents": [{"parts": parts}],
               "generationConfig": {"responseMimeType": "application/json", "temperature": 0,
                                    "maxOutputTokens": max_tokens, "thinkingConfig": {"thinkingBudget": thinking}}}
    r = requests.post(url, json=payload, timeout=90)
    if not r.ok:
        return None, f"gemini HTTP {r.status_code}: {r.text[:140]}"
    j = r.json()
    cands = j.get("candidates") or []
    if not cands:
        return None, f"候補なし({json.dumps(j.get('promptFeedback', {}), ensure_ascii=False)[:100]})"
    parts_out = (cands[0].get("content") or {}).get("parts") or []
    if not parts_out:
        return None, f"空応答(finishReason={cands[0].get('finishReason')})"
    return _loads_loose(parts_out[0].get("text", "")), ""


def _loads_loose(txt: str) -> dict:
    t = txt.strip()
    if t.startswith("```"):
        t = t.strip("`")
        t = t.split("\n", 1)[1] if "\n" in t else t
    m = re.search(r"[\[{].*[\]}]", t, re.S)
    return json.loads(m.group(0) if m else t)


def extract_entities(text: str, max_n: int = 12) -> list[dict]:
    """文章から、画像で示す価値のある実在固有名詞を抽出。型と任意ドメインを付ける。
    返り値: [{"name","type","hint_domain"}]。Gemini 鍵が無ければ []。"""
    model = os.environ.get("EXTRACT_MODEL", os.environ.get("VISION_MODEL", "gemini-2.5-flash"))
    prompt = (
        "次のテキストから、提案資料で『実画像（ロゴ/宣材/製品/作品ビジュアル）を載せる価値のある実在の固有名詞』だけを抽出してください。\n"
        "- 種別は必ず次のどれか: 企業ロゴ / 人物宣材 / 製品画像 / 作品ビジュアル。\n"
        "- 一般語・抽象概念・自社の内部用語・架空名・人名でない役職は除外。実在し外部に画像があるものだけ。\n"
        "- 企業なら分かれば公式ドメインを hint_domain に（不明は空）。\n"
        f"- 最大{max_n}件。重複は1つに。\n"
        '必ず次のJSON配列のみ: [{"name":"固有名詞","type":"企業ロゴ|人物宣材|製品画像|作品ビジュアル","hint_domain":"example.com or 空"}]\n\n'
        "## テキスト\n" + text[:6000]
    )
    d, err = _gemini_json(model, [{"text": prompt}])
    if d is None:
        return []
    items = d.get("entities", d) if isinstance(d, dict) else d
    out = []
    seen = set()
    for it in items if isinstance(items, list) else []:
        nm = (it.get("name") or "").strip()
        ty = (it.get("type") or "").strip()
        if nm and ty and nm not in seen:
            seen.add(nm)
            out.append({"name": nm, "type": ty, "hint_domain": (it.get("hint_domain") or "").strip()})
    return out[:max_n]


# ---------- 画像候補の取得 ----------
def _src_logo(domain: str) -> list[tuple[str, str]]:
    return [("logo", f"https://logo.clearbit.com/{domain}?size=400")] if domain else []


def _src_wikipedia(name: str, lang: str) -> list[tuple[str, str]]:
    try:
        u = f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/{urllib.parse.quote(name)}"
        r = requests.get(u, headers=UA, timeout=15)
        if not r.ok:
            return []
        d = r.json()
        img = (d.get("originalimage") or {}).get("source") or (d.get("thumbnail") or {}).get("source")
        return [(f"wikipedia:{lang}", img)] if img else []
    except Exception:
        return []


def _src_serpapi(query: str, n: int) -> list[tuple[str, str]]:
    key = os.environ.get("SERPAPI_KEY") or os.environ.get("SERPAPI_API_KEY")
    if not key:
        return []
    try:
        r = requests.get("https://serpapi.com/search.json",
                         params={"engine": "google_images", "q": query, "api_key": key, "num": "20"}, timeout=30)
        if not r.ok:
            return []
        return [("serpapi", it.get("original") or it.get("thumbnail"))
                for it in (r.json().get("images_results") or [])[: n * 2]
                if (it.get("original") or it.get("thumbnail"))]
    except Exception:
        return []


def _candidates(ent: dict) -> list[tuple[str, str]]:
    name, typ = ent["name"], ent["type"]
    c: list[tuple[str, str]] = []
    if "企業" in typ:
        c += _src_logo(ent.get("hint_domain", "")) + _src_serpapi(f"{name} ロゴ logo", MAX_CAND)
    elif "人物" in typ:
        c += _src_serpapi(f"{name} 宣材 ポートレート", MAX_CAND)
    elif "製品" in typ:
        c += _src_serpapi(f"{name} product official", MAX_CAND)
    else:
        c += _src_serpapi(f"{name} キービジュアル poster", MAX_CAND)
    c += _src_wikipedia(ent.get("ja") or name, "ja") or _src_wikipedia(name, "en")
    seen, uniq = set(), []
    for s, u in c:
        if u and u not in seen:
            seen.add(u)
            uniq.append((s, u))
    return uniq[:MAX_CAND]


def _download_png(url: str, dest: Path) -> bool:
    try:
        r = requests.get(url, headers=UA, timeout=25)
        r.raise_for_status()
        im = Image.open(BytesIO(r.content)).convert("RGB")
        im.thumbnail((900, 900))
        dest.parent.mkdir(parents=True, exist_ok=True)
        im.save(dest, "PNG")
        return True
    except Exception:
        return False


# ---------- vision でずれ検証 ----------
def _vision_prompt(name: str, typ: str) -> str:
    return (
        f"あなたは画像照合の厳格な検査官です。次の画像が対象「{name}」（種別: {typ}）を正しく表しているか判定してください。\n"
        f"最重要: 画像内に見えるブランド名・表記・社名・人物が、対象『{name}』と綴り/読みまで厳密に一致しなければ別物として大きく減点する。\n"
        f"  例: 対象が『ABEX』なのに画像が『avex(エイベックス)』なら、似ていても別会社なので score=0。\n"
        "- 企業ロゴ: その企業の公式ロゴのみ可。別会社・無関係・汎用素材はNG。\n"
        "- 人物: その人物本人のみ可。別人・キャラクター・無関係はNG。\n"
        "- 製品/作品: その製品/作品のものだけ可。別物・無関係はNG。\n"
        "まず画像に見える文字や対象を読み取り、対象名と突き合わせてから採点する。判別不能は score を下げる。"
        '必ず次のJSONのみ: {"shows":"内容30字","seen_text":"画像内の主要文字","match":true/false,"score":0-100,"reason":"理由40字"}'
    )


def vision_score(name: str, typ: str, img_path: Path) -> dict:
    model = os.environ.get("VISION_MODEL", "gemini-2.5-flash")
    if not _gemini_key():
        return {"score": None, "reason": "GEMINI_API_KEY未設定", "shows": ""}
    b64 = base64.b64encode(img_path.read_bytes()).decode()
    parts = [{"text": _vision_prompt(name, typ)},
             {"inline_data": {"mime_type": "image/png", "data": b64}}]
    d, err = _gemini_json(model, parts)
    if d is None:
        return {"score": None, "reason": err, "shows": ""}
    return {"score": d.get("score"), "match": d.get("match"),
            "reason": d.get("reason", ""), "shows": d.get("shows", ""), "seen_text": d.get("seen_text", "")}


def verdict_of(score) -> str:
    if score is None:
        return "ERROR"
    if score >= OK_TH:
        return "OK"
    if score >= CHK_TH:
        return "要確認"
    return "NG"


def resolve_all(entities: list[dict], dl_dir: Path) -> list[dict]:
    """各エンティティを取得＋照合し、最良候補と verdict を返す。画像は dl_dir に保存。"""
    dl_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for i, ent in enumerate(entities, 1):
        name, typ = ent["name"], ent["type"]
        scored = []
        for j, (src, url) in enumerate(_candidates(ent), 1):
            safe = "".join(c if c.isalnum() else "_" for c in name)[:24]
            dest = dl_dir / f"{i:02d}_{safe}_{j}.png"
            if not _download_png(url, dest):
                continue
            v = vision_score(name, typ, dest)
            v.update({"source": src, "url": url, "file": dest.name, "path": str(dest)})
            scored.append(v)
        scored.sort(key=lambda x: (x["score"] is not None, x["score"] or -1), reverse=True)
        best = scored[0] if scored else {}
        results.append({
            "name": name, "type": typ, "score": best.get("score"),
            "verdict": verdict_of(best.get("score")), "shows": best.get("shows", ""),
            "reason": best.get("reason", ""), "source": best.get("source", ""),
            "best_file": best.get("file", ""), "best_path": best.get("path", ""),
            "best_url": best.get("url", ""), "n_candidates": len(scored), "candidates": scored,
        })
    return results
