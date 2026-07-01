"""LLMバックエンド抽象（定額・ツール許可制・認証境界）。

設計（確定）:
- 全APIキー（OpenAI 等）は **ハーネス側だけ**が持つ。
- エージェント（codex/claude）には **許可リストの最小env＋サブスク認証のみ** を渡す。
  → OpenAI従量キー・その他の秘密キーは原理的に到達不能（課金/漏えい事故を封じる）。
- codex は ChatGPTサブ認証固定＋workspace-writeサンドボックス（既定でネット遮断）。
"""
from __future__ import annotations
import json
import os
import re
import subprocess

# Codex は終了時に stderr へ "tokens used\n<N>" を出す。Claude は --output-format json の usage。
_CODEX_TOKENS_RE = re.compile(r"tokens used\s*[\r\n]+\s*([\d,]+)")


def _parse_tokens(backend: str, stdout: str, stderr: str) -> int | None:
    """エージェントのトークン使用量を抽出（取れなければ None）。コスト記録(T4)用。"""
    if backend == "codex":
        m = _CODEX_TOKENS_RE.search(stderr) or _CODEX_TOKENS_RE.search(stdout)
        return int(m.group(1).replace(",", "")) if m else None
    try:  # claude --output-format json
        data = json.loads(stdout)
        u = data.get("usage") or {}
        tot = (u.get("input_tokens", 0) + u.get("output_tokens", 0)
               + u.get("cache_read_input_tokens", 0) + u.get("cache_creation_input_tokens", 0))
        return tot or None
    except Exception:
        return None

# エージェントに渡してよい“安全な”基本env（秘密を含まない）
SAFE_BASE = ["PATH", "HOME", "USER", "LANG", "LC_ALL", "TERM", "TMPDIR", "TZ", "NODE_PATH"]

CLAUDE_ALLOWED = [
    "Read", "Write", "Edit", "Glob", "Grep",
    "Bash(python3:*)", "Bash(node:*)", "Bash(npx playwright:*)",
    "Bash(magick:*)", "Bash(pdftoppm:*)", "Bash(pdfinfo:*)",
    "Bash(ls:*)", "Bash(mkdir:*)", "Bash(cp:*)", "Bash(mv:*)", "Bash(cat:*)",
]
CLAUDE_DISALLOWED = [
    "Bash(curl:*)", "Bash(wget:*)", "Bash(git push:*)", "Bash(gh:*)",
    "Bash(rm:*)", "Bash(ssh:*)", "WebFetch", "WebSearch",
]


def _agent_env(backend: str) -> dict:
    """許可リスト方式：安全な基本env＋当該バックエンドのサブスク認証だけを渡す（秘密キーは渡さない）。"""
    env = {k: os.environ[k] for k in SAFE_BASE if k in os.environ}
    if backend == "codex":
        if "CODEX_HOME" in os.environ:
            env["CODEX_HOME"] = os.environ["CODEX_HOME"]
        env["PREFERRED_AUTH_METHOD"] = "chatgpt"   # サブスク(定額)認証に固定
    else:  # claude
        tok = os.environ.get("CLAUDE_CODE_OAUTH_TOKEN")
        if not tok:
            raise RuntimeError("CLAUDE_CODE_OAUTH_TOKEN(定額Max)が未設定。")
        env["CLAUDE_CODE_OAUTH_TOKEN"] = tok       # OAuth(定額)のみ。ANTHROPIC_API_KEYは渡さない
    return env


def run_agent(prompt: str, workdir: str, timeout: int | None = None) -> dict:
    backend = os.environ.get("LLM_BACKEND", "codex").lower()
    timeout = timeout or int(os.environ.get("AGENT_TIMEOUT", "600"))
    workdir = os.path.abspath(workdir)  # cwd と --cd/--add-dir の二重相対解決を防ぐ
    env = _agent_env(backend)
    if backend == "claude":
        cmd = ["claude", "-p", prompt, "--output-format", "json",
               "--permission-mode", "acceptEdits", "--add-dir", workdir,
               "--allowedTools", *CLAUDE_ALLOWED, "--disallowedTools", *CLAUDE_DISALLOWED]
    else:
        # exec=非対話。workspace-write=作業ディレクトリのみ書込可。承認はnever固定。
        # --skip-git-repo-check: job ディレクトリ/Railway の /app は非gitでも実行可にする。
        # codex 自身のモデルAPIアクセスは別途必要（プロンプトは positional argv で渡す）。
        # sandbox は env で切替。Linux コンテナ(Railway)は Landlock 不可で workspace-write が
        # 書き込み失敗するため、CODEX_SANDBOX=danger-full-access にする（コンテナ自体が隔離境界）。
        sandbox = os.environ.get("CODEX_SANDBOX", "workspace-write")
        cmd = ["codex", "exec", "--sandbox", sandbox,
               "-c", 'approval_policy="never"', "--skip-git-repo-check"]
        # opt-in: 事実裏付け用に web_search ツールを許可（定額のまま・要 fact-check）。
        # ネット遮断を一部緩めるため既定OFF。CODEX_WEB_SEARCH=1 の時だけ有効化。
        if os.environ.get("CODEX_WEB_SEARCH", "").lower() in ("1", "true", "on", "yes"):
            cmd += ["-c", "tools.web_search=true"]
        cmd += ["--cd", workdir, prompt]
    try:
        # stdin=DEVNULL 必須: codex exec は stdin を読みに行き、EOF が来ないと無限ブロックする。
        p = subprocess.run(cmd, cwd=workdir, env=env, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"ok": False, "stdout": "", "tokens": None,
                "stderr": f"{backend} がタイムアウト（{timeout}s 無応答）。"
                          "モデルAPIに到達できていない可能性（ネット/サブスク認証/CODEX_HOME を確認）。"}
    except FileNotFoundError:
        return {"ok": False, "stdout": "", "tokens": None,
                "stderr": f"{backend} CLI が見つからない（PATH を確認）。"}
    return {"ok": p.returncode == 0, "stdout": p.stdout[-4000:], "stderr": p.stderr[-2000:],
            "tokens": _parse_tokens(backend, p.stdout, p.stderr)}
