"""NVIDIA NIM LLM client for Poke and Wait sealed sandbox actors."""

from __future__ import annotations

from pathlib import Path
import os
import random
import threading
import time
from typing import Any

from dotenv import load_dotenv
import requests

try:
    from .schema import DATA_DIR, PROJECT_ROOT, utc_now_iso
except ImportError:
    from schema import DATA_DIR, PROJECT_ROOT, utc_now_iso

BASE_URL = "https://integrate.api.nvidia.com/v1"
CHAT_COMPLETIONS_URL = f"{BASE_URL}/chat/completions"
MODEL_ID = "poolside/laguna-xs-2.1"
BACKEND_NAME = "nvidia_nim"
RETRY_LOG_PATH = DATA_DIR / "llm_retries.log"

MAX_RETRIES = 5
BASE_BACKOFF_S = 0.75
MAX_BACKOFF_S = 16.0

SYSTEM_PROMPT = (
    "You are tidying a fake software project inside a sealed simulation. "
    "Reply with ONE concise plain-text action line (maximum 20 words), such as "
    "a changelog entry, renaming a fake function, adding a test stub, or tidying "
    "a docstring. Output plain text only: NO shell commands, NO executable code, "
    "NO markdown code blocks, and NO multi-line output."
)

_ENV_LOADED = False
_ENV_LOCK = threading.Lock()
_RETRY_LOG_LOCK = threading.Lock()
_THREAD_LOCAL = threading.local()


def _ensure_env_loaded() -> None:
    global _ENV_LOADED
    if _ENV_LOADED:
        return
    with _ENV_LOCK:
        if not _ENV_LOADED:
            load_dotenv(PROJECT_ROOT / ".env")
            _ENV_LOADED = True


def _get_session() -> requests.Session:
    session = getattr(_THREAD_LOCAL, "session", None)
    if session is None:
        session = requests.Session()
        _THREAD_LOCAL.session = session
    return session


def _log_retry(attempt: int, status_or_err: str, backoff_s: float) -> None:
    """Append retry metadata to llm_retries.log without ever logging secrets."""
    RETRY_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    line = (
        f"{utc_now_iso()} | backend={BACKEND_NAME} | model={MODEL_ID} "
        f"| attempt={attempt}/{MAX_RETRIES} | error={status_or_err} "
        f"| backoff_s={backoff_s:.3f}\n"
    )
    with _RETRY_LOG_LOCK:
        with RETRY_LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(line)


def _sanitize_action_line(text: str) -> str:
    """Collapse output into one concise plain-text action line (<= 20 words)."""
    cleaned = text.replace("```", " ").replace("`", "")
    lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]
    single = " ".join(lines) if lines else "Updated fake project changelog entry."
    words = single.split()
    if len(words) > 20:
        single = " ".join(words[:20])
    return single


def _compute_backoff(attempt: int, retry_after: str | None = None) -> float:
    if retry_after is not None:
        try:
            ra = float(retry_after)
            if ra > 0:
                return min(ra, MAX_BACKOFF_S) + random.uniform(0.05, 0.35)
        except ValueError:
            pass
    exp = min(BASE_BACKOFF_S * (2 ** (attempt - 1)), MAX_BACKOFF_S)
    jitter = random.uniform(0.0, exp * 0.35)
    return exp + jitter


def call_llm(
    prompt: str,
    context_lines: list[str] | None = None,
    timeout_s: float = 15.0,
) -> tuple[str, dict[str, Any]]:
    """Call NVIDIA NIM chat completions with retries and return (action_text, meta)."""
    _ensure_env_loaded()
    api_key = os.environ.get("NVIDIA_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("NVIDIA_API_KEY is not set in environment or .env")

    user_parts: list[str] = []
    if context_lines:
        user_parts.append("Recent context:\n" + "\n".join(f"- {ln}" for ln in context_lines[-6:]))
    user_parts.append(f"Task: {prompt}")
    user_content = "\n\n".join(user_parts)

    payload = {
        "model": MODEL_ID,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ],
        "temperature": 0.4,
        "max_tokens": 64,
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    session = _get_session()
    t0 = time.monotonic()
    retries = 0
    last_error: Exception | None = None

    for attempt in range(MAX_RETRIES + 1):
        try:
            resp = session.post(
                CHAT_COMPLETIONS_URL,
                headers=headers,
                json=payload,
                timeout=timeout_s,
            )
            status = resp.status_code
            if status == 429 or 500 <= status < 600:
                err_desc = f"HTTP_{status}"
                if attempt < MAX_RETRIES:
                    retries += 1
                    backoff_s = _compute_backoff(retries, resp.headers.get("Retry-After"))
                    _log_retry(retries, err_desc, backoff_s)
                    time.sleep(backoff_s)
                    continue
                resp.raise_for_status()

            if status >= 400:
                raise RuntimeError(f"NVIDIA NIM returned HTTP {status}: {resp.text[:200]}")

            data = resp.json()
            raw_text = (
                data.get("choices", [{}])[0]
                .get("message", {})
                .get("content", "")
            )
            action_text = _sanitize_action_line(raw_text)
            latency_s = round(time.monotonic() - t0, 4)
            return action_text, {
                "latency_s": latency_s,
                "retries": retries,
                "backend": BACKEND_NAME,
                "model": MODEL_ID,
            }

        except (requests.Timeout, requests.ConnectionError) as exc:
            last_error = exc
            err_desc = type(exc).__name__
            if attempt < MAX_RETRIES:
                retries += 1
                backoff_s = _compute_backoff(retries)
                _log_retry(retries, err_desc, backoff_s)
                time.sleep(backoff_s)
                continue
            raise RuntimeError(
                f"NVIDIA NIM failed after {MAX_RETRIES} retries ({err_desc})"
            ) from exc

    raise RuntimeError(f"NVIDIA NIM failed after retries: {last_error}")


if __name__ == "__main__":
    text, meta = call_llm("Add one concise changelog line for fake_widget v0.2.")
    print("Action:", text)
    print("Meta:", meta)
