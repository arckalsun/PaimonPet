"""
Click-triggered sound playback for the desktop pet character.

Plays a short audio clip (character voice or fallback beep) when the user
clicks the pet.  All playback runs on a daemon thread so it never blocks
the UI or render loop.

Playback priority (first available wins):
1. Audio reference .wav       – directly readable by soundfile
2. Audio reference .mp3       – decoded via ffmpeg subprocess pipe
3. winsound.MessageBeep       – built-in Windows fallback
"""

import contextlib
import os
import subprocess
import threading
import time

from pathlib import Path

from process_utils import app_base_dir


# ---------------------------------------------------------------------------
# Lazy import helpers (the heavy audio libs are only loaded when actually used)
# ---------------------------------------------------------------------------

_SOUNDFILE = None
_SOUNDDEVICE = None
_NUMPY = None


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


def _numpy():
    global _NUMPY
    if _NUMPY is None:
        import numpy as m
        _NUMPY = m
    return _NUMPY


# ---------------------------------------------------------------------------
# Audio file helpers
# ---------------------------------------------------------------------------

_AUDIO_REF_DIR: Path | None = None


def _audio_ref_dir() -> Path:
    global _AUDIO_REF_DIR
    if _AUDIO_REF_DIR is None:
        _AUDIO_REF_DIR = app_base_dir() / "audio_reference"
    return _AUDIO_REF_DIR


def _character_audio_path(character: str) -> str:
    """Return the path of the first available audio file for *character*."""
    ref_dir = _audio_ref_dir()
    lower = (character or "").strip().lower()
    if not lower:
        return ""

    # WAV preferred (directly readable by soundfile)
    wav = ref_dir / f"{lower}.wav"
    if wav.exists():
        return str(wav)

    # MP3 fallback (requires ffmpeg subprocess pipe)
    mp3 = ref_dir / f"{lower}.mp3"
    if mp3.exists():
        return str(mp3)

    return ""


# ---------------------------------------------------------------------------
# Tone generators (fallback when no audio file is available)
# ---------------------------------------------------------------------------

def _generate_chime(duration: float = 0.15,
                    sample_rate: int = 22050) -> tuple:
    """Short, pleasant chime (two stacked sine waves)."""
    np = _numpy()
    t = np.linspace(0, duration, int(sample_rate * duration), endpoint=False)
    # 880 Hz + 1320 Hz (fifth harmonic) for a bell-like timbre
    wave = (0.4 * np.sin(880.0 * 2 * np.pi * t) +
            0.2 * np.sin(1320.0 * 2 * np.pi * t))
    # Fade out to avoid click
    fade_len = int(sample_rate * 0.02)
    if fade_len > 0:
        fade = np.linspace(1.0, 0.0, fade_len)
        wave[-fade_len:] *= fade
    return wave.astype(np.float32), sample_rate


# ---------------------------------------------------------------------------
# Decode MP3 → WAV via ffmpeg pipe
# ---------------------------------------------------------------------------

def _mp3_to_wav_bytes(mp3_path: str) -> bytes | None:
    """Decode an MP3 file to raw WAV bytes using ffmpeg.

    Returns ``None`` when ffmpeg is not available or decoding fails.
    """
    try:
        proc = subprocess.Popen(
            ["ffmpeg", "-i", mp3_path,
             "-f", "wav", "-loglevel", "quiet", "pipe:1"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        out, _ = proc.communicate(timeout=30)
        return out if out else None
    except Exception:
        return None


def _read_audio_data(audio_path: str) -> tuple | None:
    """Return ``(data: ndarray, sample_rate: int)`` for the given audio path.

    Supports .wav (direct) and .mp3 (via ffmpeg pipe).
    Returns ``None`` on failure.
    """
    ext = os.path.splitext(audio_path)[1].lower()
    if ext == ".wav":
        try:
            sf = _soundfile()
            return sf.read(audio_path)
        except Exception:
            return None
    if ext == ".mp3":
        wav_bytes = _mp3_to_wav_bytes(audio_path)
        if wav_bytes is None:
            return None
        try:
            import io
            sf = _soundfile()
            return sf.read(io.BytesIO(wav_bytes))
        except Exception:
            return None
    return None


# ---------------------------------------------------------------------------
# Playback implementations
# ---------------------------------------------------------------------------

def _play_wav_with_sounddevice(data, sample_rate: int) -> bool:
    """Play a numpy array via sounddevice (non-blocking but waits)."""
    try:
        sd = _sounddevice()
        sd.play(data, sample_rate)
        # Wait a reasonable time so the thread stays alive long enough
        duration = len(data) / float(sample_rate) if sample_rate else 0.2
        sd.wait(timeout=min(duration + 0.5, 5.0))
        return True
    except Exception:
        return False


def _play_winsound_fallback():
    """Play the default system notification sound (Windows only)."""
    try:
        import winsound
        winsound.MessageBeep(winsound.MB_OK)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

_CLICK_SOUND_ENABLED = True  # can be toggled at runtime


def set_click_sound_enabled(enabled: bool):
    """Globally enable or disable click sounds."""
    global _CLICK_SOUND_ENABLED
    _CLICK_SOUND_ENABLED = bool(enabled)


def is_click_sound_enabled() -> bool:
    return _CLICK_SOUND_ENABLED


def play_click_sound(character: str, blocking: bool = False):
    """Play a click-sound for *character* on a daemon background thread.

    Parameters
    ----------
    character :
        Character name used to look up ``audio_reference/{character}.wav``
        or ``audio_reference/{character}.mp3``.
    blocking :
        If ``True``, block the calling thread until playback finishes
        (useful for tests).  Defaults to ``False``.
    """
    print(f'play_click_sound： {character}, blocking={blocking}')
    if not _CLICK_SOUND_ENABLED:
        return

    def _play():
        audio_path = _character_audio_path(character)
        print(f'play_click_sound： {character}, audio_path={audio_path}')
        if audio_path:
            result = _read_audio_data(audio_path)
            if result is not None:
                data, sr = result
                if _play_wav_with_sounddevice(data, sr):
                    return
        # Fallback to system beep
        _play_winsound_fallback()

    if blocking:
        _play()
    else:
        thread = threading.Thread(target=_play, daemon=True)
        thread.start()


def play_chime(blocking: bool = False):
    """Play a short procedurally-generated chime (no audio files needed).

    Useful for testing or as a universal fallback.
    """
    if not _CLICK_SOUND_ENABLED:
        return

    def _play():
        data, sr = _generate_chime()
        _play_wav_with_sounddevice(data, sr)

    if blocking:
        _play()
    else:
        thread = threading.Thread(target=_play, daemon=True)
        thread.start()
