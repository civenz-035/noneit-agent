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


def _atempo_chain(factor: float) -> List[str]:
    """Build ffmpeg atempo filters (each stage accepts 0.5..2.0)."""
    stages: List[str] = []
    remaining = max(0.25, min(4.0, factor))
    while remaining > 2.0:
        stages.append("atempo=2.0")
        remaining /= 2.0
    while remaining < 0.5:
        stages.append("atempo=0.5")
        remaining *= 2.0
    stages.append(f"atempo={remaining:.3f}")
    return stages


async def adjust_mp3_speed_pitch(
    data: bytes,
    rate: float = 1.0,
    pitch: float = 1.0,
    sample_rate: int = 24000,
) -> bytes:
    """Shift pitch and/or speed of an MP3 clip via ffmpeg."""
    rate_clamped = max(0.5, min(2.0, rate))
    pitch_clamped = max(0.5, min(1.6, pitch))
    if abs(rate_clamped - 1.0) < 0.02 and abs(pitch_clamped - 1.0) < 0.02:
        return data
    filters: List[str] = []
    if abs(pitch_clamped - 1.0) >= 0.02:
        shifted_sr = int(round(sample_rate * pitch_clamped))
        filters.append(f"asetrate={shifted_sr}")
        filters.append(f"aresample={sample_rate}")
    tempo = rate_clamped / pitch_clamped
    if abs(tempo - 1.0) >= 0.02:
        filters.extend(_atempo_chain(tempo))
    if not filters:
        return data
    return await _convert(
        data,
        ".mp3",
        ["-af", ",".join(filters), "-c:a", "libmp3lame", "-q:a", "4", "-f", "mp3"],
    )
