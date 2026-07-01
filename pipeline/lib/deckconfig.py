#!/usr/bin/env python3
"""アクティブ config（YAML）を1度だけロードし、パイプライン各所へ dict として供給する単一サーフェス。

- 探索順: 環境変数 DECK_CONFIG → リポジトリルートの config.yaml → config.default.yaml
- 公開: BRAND / FONTS / SLIDE / THEME(chrome色) / TRIM / IMAGE_PALETTES / PARAMS / ROLES / TASTES
- build_prompts.py / compose.py / make_pptx.py / cli.py はこのモジュールを import して参照する。
  こうすることで pipeline.py の関数シグネチャを変えずにブランドを差し替えられる。
"""
from __future__ import annotations
import os
from pathlib import Path

import yaml

_HERE = Path(__file__).resolve().parent          # pipeline/lib
_REPO_ROOT = _HERE.parents[1]                      # slide-forge/


def _config_path() -> Path:
    env = os.environ.get("DECK_CONFIG")
    if env:
        return Path(env).resolve()
    user = _REPO_ROOT / "config.yaml"
    if user.exists():
        return user
    return _REPO_ROOT / "config.default.yaml"


def _load() -> dict:
    p = _config_path()
    if not p.exists():
        raise FileNotFoundError(f"config が見つかりません: {p}（config.default.yaml を用意してください）")
    return yaml.safe_load(p.read_text(encoding="utf-8")) or {}


CONFIG_PATH = _config_path()
_CFG = _load()

BRAND: dict = _CFG.get("brand", {})
FONTS: list = _CFG.get("fonts", ["Hiragino Kaku Gothic ProN", "Noto Sans JP", "Meiryo"])
SLIDE: dict = _CFG.get("slide", {"aspect": "source"})

# chrome 配色（compose.THEME 相当）。trim は別 dict へ分離して compose.TRIM 互換にする。
_palette: dict = _CFG.get("palette", {})
THEME: dict = {}
TRIM: dict = {}
for _taste, _p in _palette.items():
    _p = dict(_p)
    _trim = _p.pop("trim", {"color": "white", "fuzz": 10})
    TRIM[_taste] = (_trim.get("color", "white"), int(_trim.get("fuzz", 10)))
    # compose 側は logo をキーで参照するため brand.logos から補完する
    _p.setdefault("logo", (BRAND.get("logos", {}) or {}).get(_taste, ""))
    THEME[_taste] = _p

IMAGE_PALETTES: dict = _CFG.get("image_palette", {})
PARAMS: dict = _CFG.get("params", {})
ROLES: dict = _CFG.get("roles", {"outline": "構成案・骨子優先", "meeting": "議事録・事実ソース"})

# 有効な taste の一覧（palette に定義されたキー）
TASTES: list = list(_palette.keys())

# フォント（CSS / PPTX 共通の第一候補・フォールバック）
FONT_STACK: str = ",".join(f'"{f}"' for f in FONTS)
FONT_PRIMARY: str = FONTS[0] if FONTS else "Noto Sans JP"


def tone_taste_map() -> dict:
    return (PARAMS.get("tone", {}) or {}).get("taste_map", {})


def default_tastes() -> list:
    return list(TASTES) or ["lime"]
