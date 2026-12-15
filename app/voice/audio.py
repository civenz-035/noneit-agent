"""Audio probing and conversion backed by ffmpeg/ffprobe.

Every helper writes into a private temp directory and removes it again, so a
failed conversion never leaves audio files behind on the host.
"""
from __future__ import annotations

import asyncio
import json
import shutil
import tempfile
from pathlib import Path
from typing import List, Optional

from app.voice.limits import VoiceError

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")
PROBE_TIMEOUT_SEC = 20.0
CONVERT_TIMEOUT_SEC = 60.0
WAV_MIME = "audio/wav"
OGG_MIME = "audio/ogg"


def ffmpeg_available() -> bool:
    return bool(FFMPEG)


def ffprobe_available() -> bool:
    return bool(FFPROBE)


def require_ffmpeg() -> str:
    if not FFMPEG:
        raise VoiceError(
            "ไม่พบ ffmpeg บนเครื่องนี้ — ติดตั้ง ffmpeg ก่อนใช้ฟีเจอร์เสียง",
            status_code=503,
        )
    return FFMPEG


async def _run(command: List[str], timeout: float) -> bytes:
    process = await asyncio.create_subprocess_exec(
        *command,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout)
    except asyncio.TimeoutError:
        process.kill()
        await process.wait()
        raise VoiceError("ประมวลผลเสียงนานเกินกำหนด", status_code=504)
    if process.returncode != 0:
        detail = stderr.decode("utf-8", "ignore").strip().splitlines()
        tail = detail[-1] if detail else "unknown error"
        raise VoiceError(f"แปลงไฟล์เสียงไม่สำเร็จ: {tail}", status_code=400)
    return stdout


def _write_temp(data: bytes, suffix: str) -> Path:
    handle = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
    try:
        handle.write(data)
        handle.flush()
    finally:
        handle.close()
    return Path(handle.name)


async def probe_duration_seconds(data: bytes, suffix: str = ".bin") -> Optional[float]:
    """Return the clip length, or ``None`` when the container is unreadable."""
    if not FFPROBE:
        return None
    path = _write_temp(data, suffix)
    try:
        output = await _run(
            [
                FFPROBE,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "json",
                str(path),
            ],
            PROBE_TIMEOUT_SEC,
        )
        payload = json.loads(output.decode("utf-8", "ignore") or "{}")
        value = (payload.get("format") or {}).get("duration")
        return float(value) if value is not None else None
    except (VoiceError, ValueError, json.JSONDecodeError):
        return None
    finally:
        path.unlink(missing_ok=True)


async def _convert(data: bytes, suffix: str, args: List[str]) -> bytes:
    require_ffmpeg()
    source = _write_temp(data, suffix)
    target = source.with_name(source.stem + "-out")
    try:
        await _run([FFMPEG, "-y", "-i", str(source), *args, str(target)], CONVERT_TIMEOUT_SEC)
        return target.read_bytes()
    finally:
        source.unlink(missing_ok=True)
        target.unlink(missing_ok=True)


async def to_wav_16k_mono(data: bytes, suffix: str = ".bin") -> bytes:
    """PCM WAV, 16 kHz mono — what Whisper endpoints expect."""
    return await _convert(
        data,
        suffix,
        ["-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", "-f", "wav"],
    )


async def to_ogg_opus(data: bytes, suffix: str = ".bin") -> bytes:
    """Ogg/Opus mono — the format WhatsApp renders as a voice note."""
    return await _convert(
        data,
        suffix,
        [
            "-ac",
            "1",
            "-ar",
            "48000",
            "-c:a",
            "libopus",
            "-b:a",
            "32k",
            "-application",
            "voip",
            "-f",
            "ogg",
        ],
    )
