import asyncio
import ctypes
import hashlib
import sys
import threading
import time
from pathlib import Path
from app.config import TTS_CACHE_DIR, settings

_play_lock = threading.Lock()


def _play_mp3_windows(path: Path):
    if sys.platform != "win32" or not path.exists():
        return
    with _play_lock:
        alias = f"ictc_tts_{int(time.time() * 1000) % 100000}"
        winmm = ctypes.windll.winmm
        try:
            winmm.mciSendStringW(f'open "{path}" type mpegvideo alias {alias}', None, 0, None)
            winmm.mciSendStringW(f"play {alias} wait", None, 0, None)
        except Exception:
            pass
        finally:
            try:
                winmm.mciSendStringW(f"close {alias}", None, 0, None)
            except Exception:
                pass


def _synthesize_to_file(text: str, voice: str, out_path: Path) -> bool:
    try:
        import edge_tts

        async def _run():
            comm = edge_tts.Communicate(text, voice)
            await comm.save(str(out_path))

        asyncio.run(_run())
        return out_path.exists() and out_path.stat().st_size > 0
    except Exception:
        return False


def speak_vietnamese_async(text: str):
    if not settings.tts_enabled or not text.strip():
        return

    def _worker():
        voice = settings.tts_voice or "vi-VN-NamMinhNeural"
        key = hashlib.md5(f"{voice}|{text}".encode("utf-8")).hexdigest()[:16]
        mp3_path = TTS_CACHE_DIR / f"tts_{key}.mp3"
        if not mp3_path.exists():
            ok = _synthesize_to_file(text, voice, mp3_path)
            if not ok:
                return
        _play_mp3_windows(mp3_path)

    threading.Thread(target=_worker, daemon=True).start()
