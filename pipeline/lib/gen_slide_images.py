#!/usr/bin/env python3
"""スライドの body 画像を gpt-image-2 で生成する。

pipeline 同梱の自己完結モジュール。

使い方:
    python3 gen_slide_images.py <prompt.txt> <out.png> [size]
.env の OPENAI_API_KEY を参照（値は表示しない）。size 既定 1536x1024。
ネスト深さに依存せず、このファイルから上方向に最初に見つかった .env を読む。
"""
from __future__ import annotations

import base64
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

MODEL = os.environ.get("OPENAI_IMAGE_MODEL", "gpt-image-2")


def _find_env() -> Path | None:
    """このファイルから上方向に走査し、最初に見つかった .env を返す。"""
    for parent in Path(__file__).resolve().parents:
        cand = parent / ".env"
        if cand.exists():
            return cand
    return None


def load_env() -> None:
    env_path = _find_env()
    if env_path is None:
        return
    for line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        if key in {"OPENAI_API_KEY", "OPENAI_PROJECT", "OPENAI_ORG_ID"} and key not in os.environ:
            os.environ[key] = val.strip().strip('"').strip("'")


def generate(prompt: str, out_path: Path, size: str) -> dict:
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is not available")
    payload = {"model": MODEL, "prompt": prompt, "size": size, "quality": "high", "n": 1}
    req = urllib.request.Request(
        "https://api.openai.com/v1/images/generations",
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
    )
    if os.environ.get("OPENAI_PROJECT"):
        req.add_header("OpenAI-Project", os.environ["OPENAI_PROJECT"])
    if os.environ.get("OPENAI_ORG_ID"):
        req.add_header("OpenAI-Organization", os.environ["OPENAI_ORG_ID"])
    try:
        with urllib.request.urlopen(req, timeout=300) as res:
            data = json.loads(res.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        return {"status": "failed", "httpStatus": exc.code, "error": body[:800]}
    item = data["data"][0]
    b64 = item.get("b64_json")
    if not b64:
        return {"status": "failed", "error": "no b64_json"}
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(base64.b64decode(b64))
    return {"status": "generated", "path": str(out_path), "revised_prompt": item.get("revised_prompt", "")[:200]}


def main() -> int:
    if len(sys.argv) < 3:
        print("usage: gen_slide_images.py <prompt.txt> <out.png> [size]", file=sys.stderr)
        return 2
    load_env()
    prompt = Path(sys.argv[1]).read_text(encoding="utf-8")
    out_path = Path(sys.argv[2])
    size = sys.argv[3] if len(sys.argv) > 3 else "1536x1024"
    result = generate(prompt, out_path, size)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result.get("status") == "generated" else 1


if __name__ == "__main__":
    raise SystemExit(main())
