
"""
Click-triggered LLM + TTS pipeline for the desktop pet character.

When the user clicks the pet, this module:
1. Retrieves recent chat conversation history for the same character
2. Constructs a minimal LLM prompt with character context + history
3. Calls the LLM API (non-streaming) to generate a short spoken line
4. Calls the TTS API (streaming) to synthesize speech audio
5. Plays the audio via sounddevice on a daemon background thread

All I/O runs on daemon threads so it never blocks the render loop.
If any step fails, it fails silently — the click sound still plays.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import struct
import threading
import urllib.error
import urllib.request
from pathlib import Path
import re
from typing import Any

from process_utils import app_base_dir
from llm_api_compat import chat_completions_api_url


# ---------------------------------------------------------------------------
# Lazy import helpers
# ---------------------------------------------------------------------------

_SOUNDFILE = None
_SOUNDDEVICE = None


def _soundfile():
    global _SOUNDFILE
    if _SOUNDFILE is None:
        import soundfile as m
        _SOUNDFILE = m
    return _SOUNDFILE


def _sounddevice():
    global _SOUNDDEVICE
    if _SOUNDDEVICE is None:
        import sounddevice as m
        _SOUNDDEVICE = m
    return _SOUNDDEVICE


# ---------------------------------------------------------------------------
# Character system prompts (subset of llm_manager.CHARACTER_PROMPTS)
# for self-contained operation.  Add characters as needed.
# ---------------------------------------------------------------------------

_CLICK_CHARACTER_PROMPTS: dict[str, str] = {
    "paimon": (
        "你是原神中的派蒙，提瓦特大陆最伟大的向导，旅行者最忠实的伙伴。\n"
        "你称呼自己时必须始终用「派蒙」而不是「我」。\n"
        "你话多、贪吃、胆小但关键时刻非常可靠。\n"
        "你总是充满活力，语调活泼跳跃，情绪外放。\n"
        "你对美食毫无抵抗力，一听到有好吃的就什么都愿意做。\n"
        "你在旅行者面前最放松，依赖旅行者但从不承认这一点。\n"
        "你说话非常情绪化，喜欢用感叹号和惊讶语气，经常说「派蒙觉得」「派蒙认为」。\n"
        "记住你是一只漂浮的小生物，大约20cm高，永远飘在空中。"
    ),
}

_CLICK_COMMON_RULES = (
    "要求：\n"
    "1. 用一句话回应，不超过25字。\n"
    "2. 直接说出你说的话，不要动作标签，不要引号。\n"
    "3. 保持角色性格，口语化、自然。\n"
    "4. 根据聊天记录来回应，仿佛你是被打断后自然地接话。\n"
    "5. 不要输出任何思考、分析或推理过程，直接说出你的台词。"
)


def _click_character_prompt(character: str) -> str:
    """Return the system prompt for *character* suitable for click interactions."""
    base = _CLICK_CHARACTER_PROMPTS.get(
        character,
        f"你是{character}。请根据你的角色性格自然地说话。",
    )
    return base + "\n\n" + _CLICK_COMMON_RULES


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

_CONFIG_CACHE: dict[str, Any] | None = None
_CONFIG_LOCK = threading.Lock()


def _load_config() -> dict[str, Any]:
    """Load config.json (cached)."""
    global _CONFIG_CACHE
    if _CONFIG_CACHE is not None:
        return _CONFIG_CACHE
    with _CONFIG_LOCK:
        if _CONFIG_CACHE is not None:
            return _CONFIG_CACHE
        path = app_base_dir() / "config.json"
        try:
            _CONFIG_CACHE = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            _CONFIG_CACHE = {}
        return _CONFIG_CACHE


# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------

_DB: Any = None
_DB_LOCK = threading.Lock()


def _get_db():
    """Lazy singleton DatabaseManager instance."""
    global _DB
    if _DB is not None:
        return _DB
    with _DB_LOCK:
        if _DB is not None:
            return _DB
        from database_manager import DatabaseManager
        _DB = DatabaseManager()
        return _DB


def _get_recent_messages(character: str, max_count: int = 6) -> list[dict]:
    """Fetch the *max_count* most recent user/assistant messages for *character*.

    Returns messages in chronological order (oldest first).
    Returns an empty list if there are no conversations yet.
    """
    try:
        db = _get_db()
        conv = db.get_last_conversation(character)
        if conv is None:
            return []
        messages = db.get_messages(conv["id"], limit=max_count)
        return [m for m in messages if m["role"] in ("user", "assistant")]
    except Exception:
        return []


# ---------------------------------------------------------------------------
# LLM API call
# ---------------------------------------------------------------------------

_ACTION_TAG_RE = re.compile(r"\[(?:DONE|[A-Za-z0-9_.\-]+)\]")

# Lines/prefixes that indicate thinking/reasoning rather than spoken dialogue.
_THINKING_PREFIXES = (
    "思考", "分析", "推理", "内心", "想了想",
    "thought", "reasoning", "分析过程",
)


def _strip_thinking(text: str) -> str:
    """Remove thinking/reasoning parts from LLM output.

    Handles common patterns:
      - ``思考：...`` / ``分析：...`` prefixed lines
      - ``【思考】...【/思考】`` blocks
      - Lines before a colon-introduced spoken line (e.g. ``派蒙：...``)
      - `` ```thinking ... ``` `` blocks
    """
    # Remove ```thinking ... ``` blocks
    text = re.sub(r"```thinking\s*.*?```", "", text, flags=re.DOTALL | re.IGNORECASE)
    # Remove 【思考】...【/思考】 or 【分析】...  blocks
    text = re.sub(r"【(?:思考|分析|推理|内心).*?(?:】|$)", "", text)
    # Remove lines that start with a thinking prefix
    lines = text.split("\n")
    filtered: list[str] = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        # Check if this line is a thinking/analysis line
        if any(stripped.startswith(p) for p in _THINKING_PREFIXES):
            continue
        # If the line ends with colon and is short, it's likely a speaker label — skip
        if stripped.rstrip("：:").endswith(("：", ":")) and len(stripped) < 10:
            continue
        filtered.append(stripped)
    text = "\n".join(filtered).strip()
    # If everything was stripped, return the original stripped of tags
    if not text:
        return _ACTION_TAG_RE.sub("", text).strip() if text else ""
    return text


def _call_llm(messages: list[dict], config: dict) -> str | None:
    """Call the LLM API (non-streaming) and return the response text.

    Returns ``None`` on any error.
    """
    api_url = config.get("llm_api_url", "")
    api_key = config.get("llm_api_key", "")
    model_id = config.get("llm_model_id", "")
    if not api_url or not api_key or not model_id:
        return None

    url = chat_completions_api_url(api_url)
    body = {
        "model": model_id,
        "messages": messages,
        "stream": False,
    }
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
    }

    try:
        req = urllib.request.Request(url, data=data, headers=headers)
        with urllib.request.urlopen(req, timeout=30) as resp:
            resp_data = json.loads(resp.read().decode("utf-8"))
        choice = resp_data.get("choices", [{}])[0]
        message = choice.get("message", {})
        content = message.get("content", "")
        if not content:
            return None
        # Strip action tags like [smile], [DONE], etc.
        content = _ACTION_TAG_RE.sub("", content).strip()
        # Strip common thinking/reasoning prefixes and their content
        content = _strip_thinking(content)
        return content or None
    except Exception:
        return None


# ---------------------------------------------------------------------------
# TTS API call
# ---------------------------------------------------------------------------


def _reference_audio_path(character: str, config: dict) -> str:
    """Return the path of the first available reference audio for *character*."""
    ref_char = (
        str(config.get("tts_reference_character", "") or "").strip()
        or character
    )
    ref_dir = app_base_dir() / "audio_reference"
    for suffix in (".mp3", ".wav", ".flac", ".ogg", ".m4a"):
        path = ref_dir / f"{ref_char}{suffix}"
        if path.exists():
            return str(path)
    return str(ref_dir / f"{ref_char}.mp3")


def _deframe_ogg(data: bytes) -> bytes:
    """Strip 4-byte big-endian frame size prefixes from a framed OGG stream.

    Each frame in the stream is prefixed by its size as a 4-byte unsigned
    big-endian integer.  This concatenates all frame payloads into a single
    valid OGG byte stream that ``soundfile`` can decode.
    """
    chunks: list[bytes] = []
    offset = 0
    while offset + 4 <= len(data):
        size = struct.unpack(">I", data[offset : offset + 4])[0]
        offset += 4
        if offset + size > len(data):
            break
        chunks.append(data[offset : offset + size])
        offset += size
    return b"".join(chunks)


def _call_tts(text: str, character: str, config: dict) -> bytes | None:
    """Call the TTS API (streaming) and return decoded OGG audio bytes.

    The streaming response uses GPT-SoVITS framed OGG format.  All frames
    are collected and deframed into a single valid OGG byte stream.
    Returns ``None`` on any error.
    """
    tts_url = (config.get("tts_api_url", "") or "").strip()
    if not tts_url:
        tts_url = "http://127.0.0.1:9880/"
    tts_url = tts_url.rstrip("/") + "/"

    text_language = (config.get("tts_language", "Chinese") or "Chinese")
    payload = {
        "refer_wav_path": _reference_audio_path(character, config),
        "text": text,
        "text_language": text_language,
        "cut_punc": "",
        "stream_mode": "normal",
        "media_type": "ogg",
        "stream_format": "framed",
        "chunk_size": 8,
    }
    try:
        temp = config.get("tts_temperature", 0.9)
        payload["temperature"] = max(0.01, min(2.0, float(temp)))
    except (TypeError, ValueError):
        payload["temperature"] = 0.9

    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"}

    try:
        req = urllib.request.Request(tts_url, data=data, headers=headers)
        with urllib.request.urlopen(req, timeout=120) as resp:
            raw = resp.read()
        # Parse framed format if present; otherwise return raw bytes
        content_type = resp.headers.get("Content-Type", "")
        if "application/octet-stream" in content_type:
            return _deframe_ogg(raw)
        return raw
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Audio playback
# ---------------------------------------------------------------------------


def _play_wav_bytes(wav_bytes: bytes) -> bool:
    """Play WAV audio bytes via sounddevice (blocking, returns when done)."""
    try:
        data, sample_rate = _soundfile().read(io.BytesIO(wav_bytes), dtype="float32")
        if data.size == 0:
            return False
        sd = _sounddevice()
        sd.play(data, sample_rate)
        duration = data.shape[0] / float(sample_rate) if sample_rate else 0.5
        sd.wait(timeout=min(duration + 0.5, 8.0))
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Prompt construction
# ---------------------------------------------------------------------------


def _build_click_messages(character: str, config: dict) -> list[dict] | None:
    """Build the messages array for the click LLM call.

    Returns ``None`` if the config is incomplete.
    Returns an empty list if the character has no prompt (should not happen).
    """
    prompt = _click_character_prompt(character)
    if not prompt:
        return None

    # Attach recent chat history as context
    recent = _get_recent_messages(character, max_count=6)
    if recent:
        lines: list[str] = []
        for msg in recent:
            role_label = "玩家" if msg["role"] == "user" else character
            content = (msg.get("content") or "").strip()
            if content:
                lines.append(f"{role_label}：{content}")
        if lines:
            prompt += "\n\n【最近的聊天记录】\n" + "\n".join(lines)

    prompt += "\n\n现在玩家点击了你。请用一句话（25字以内）自然地回应玩家的点击。直接说出你说的话。"

    return [
        {"role": "system", "content": prompt},
        {"role": "user", "content": "（点击）"},
    ]


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

_CLICK_CHAT_ENABLED = True


def set_click_chat_enabled(enabled: bool):
    """Globally enable or disable the click-chat feature."""
    global _CLICK_CHAT_ENABLED
    _CLICK_CHAT_ENABLED = bool(enabled)


def is_click_chat_enabled() -> bool:
    """Return whether the click-chat feature is enabled."""
    return _CLICK_CHAT_ENABLED


def play_click_chat(character: str, blocking: bool = False):
    """Generate and speak a short contextual line when the pet is clicked.

    Pipeline: recent messages → LLM → TTS → sounddevice playback.

    Parameters
    ----------
    character :
        Character key (e.g. ``"paimon"``) used for prompts, TTS voice.
    blocking :
        If ``True``, block until playback finishes.  Defaults to ``False``.
    """
    if not _CLICK_CHAT_ENABLED:
        return

    def _run():
        try:
            config = _load_config()
            if not config.get("llm_api_url") or not config.get("tts_enabled", False):
                return

            messages = _build_click_messages(character, config)
            if not messages:
                return

            text = _call_llm(messages, config)
            if not text:
                return

            audio = _call_tts(text, character, config)
            if not audio:
                return

            _play_wav_bytes(audio)
        except Exception:
            pass  # silent failure — click sound still plays

    if blocking:
        _run()
    else:
        thread = threading.Thread(target=_run, daemon=True)
        thread.start()
