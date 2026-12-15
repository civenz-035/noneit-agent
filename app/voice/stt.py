"""Speech-to-text providers.

Two providers share one interface, picked by ``VOICE_STT_PROVIDER``:

* ``transcribe`` — Amazon Transcribe (batch job through S3, no model in RAM).
* ``whisper``    — any OpenAI-compatible ``/v1/audio/transcriptions`` endpoint
  (whisper.cpp server, faster-whisper, OpenAI itself).
"""
from __future__ import annotations

import asyncio
import time
import uuid
from abc import ABC, abstractmethod
from typing import Any, Dict, Optional

import httpx

from app.config import get_settings
from app.voice import audio
from app.voice.mime import normalize_mime
from app.voice.limits import (
    DEFAULT_LANGUAGE,
    STT_TIMEOUT_SEC,
    VoiceError,
    check_audio_size,
    check_duration,
)


class STTProvider(ABC):
    """One way of turning recorded audio into text."""

    name = "base"

    @abstractmethod
    async def transcribe(self, data: bytes, mime_type: str, language: str) -> str:
        """Return the transcript; raise :class:`VoiceError` on failure."""


class WhisperHTTPProvider(STTProvider):
    """Client for an OpenAI-compatible transcription endpoint."""

    name = "whisper"

    def __init__(
        self,
        url: str,
        api_key: Optional[str] = None,
        model: str = "whisper-1",
        timeout: float = STT_TIMEOUT_SEC,
    ) -> None:
        self.url = (url or "").strip().rstrip("/")
        self.api_key = api_key or ""
        self.model = model or "whisper-1"
        self.timeout = timeout

    async def transcribe(self, data: bytes, mime_type: str, language: str) -> str:
        if not self.url:
            raise VoiceError(
                "ยังไม่ได้ตั้ง VOICE_STT_URL สำหรับ provider whisper",
                status_code=503,
            )
        wav = await audio.to_wav_16k_mono(data)
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        files = {"file": ("audio.wav", wav, audio.WAV_MIME)}
        form = {"model": self.model, "language": language, "response_format": "json"}
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(
                    self.url, headers=headers, data=form, files=files
                )
        except httpx.HTTPError as exc:
            raise VoiceError(f"เรียก Whisper ไม่สำเร็จ: {exc}", status_code=502)
        if response.status_code >= 400:
            detail = response.text.strip()[:200]
            raise VoiceError(
                f"Whisper ตอบกลับ {response.status_code}: {detail}", status_code=502
            )
        try:
            payload = response.json()
        except ValueError:
            return response.text.strip()
        if isinstance(payload, dict):
            return str(payload.get("text") or "").strip()
        return ""


class TranscribeProvider(STTProvider):
    """Amazon Transcribe batch job: upload to S3, poll, read the transcript."""

    name = "transcribe"

    # MIME -> Transcribe MediaFormat; anything else is converted to WAV first.
    MEDIA_FORMATS: Dict[str, str] = {
        "audio/ogg": "ogg",
        "audio/opus": "ogg",
        "audio/webm": "webm",
        "audio/mp4": "mp4",
        "audio/m4a": "mp4",
        "audio/x-m4a": "mp4",
        "audio/mpeg": "mp3",
        "audio/mp3": "mp3",
        "audio/wav": "wav",
        "audio/x-wav": "wav",
        "audio/wave": "wav",
        "audio/flac": "flac",
        "audio/amr": "amr",
        "audio/x-amr": "amr",
    }
    POLL_INTERVAL_SEC = 1.5
    JOB_TIMEOUT_SEC = 120.0

    def __init__(
        self,
        bucket: str,
        region: str = "us-east-1",
        timeout: float = STT_TIMEOUT_SEC,
    ) -> None:
        self.bucket = (bucket or "").strip()
        self.region = region or "us-east-1"
        self.timeout = timeout

    async def transcribe(self, data: bytes, mime_type: str, language: str) -> str:
        if not self.bucket:
            raise VoiceError(
                "ยังไม่ได้ตั้ง VOICE_TRANSCRIBE_BUCKET สำหรับ provider transcribe",
                status_code=503,
            )
        media_format = self.MEDIA_FORMATS.get(normalize_mime(mime_type))
        payload = data
        if not media_format:
            payload = await audio.to_wav_16k_mono(data)
            media_format = "wav"
        return await asyncio.to_thread(
            self._transcribe_sync, payload, media_format, language
        )

    def _transcribe_sync(self, data: bytes, media_format: str, language: str) -> str:
        boto3 = _boto3()
        try:
            transcribe = boto3.client("transcribe", region_name=self.region)
            s3 = boto3.client("s3", region_name=self.region)
        except Exception as exc:  # credentials/library problems
            raise VoiceError(f"เปิด AWS Transcribe ไม่ได้: {exc}", status_code=502)

        key = f"voice/{uuid.uuid4().hex}.{media_format}"
        job_name = f"par-{uuid.uuid4().hex[:24]}"
        job_uri = f"s3://{self.bucket}/{key}"
        started = time.monotonic()
        try:
            s3.put_object(Bucket=self.bucket, Key=key, Body=data)
            transcribe.start_transcription_job(
                TranscriptionJobName=job_name,
                Media={"MediaFileUri": job_uri},
                MediaFormat=media_format,
                LanguageCode=_language_code(language),
            )
            job: Dict[str, Any] = {}
            while time.monotonic() - started < self.JOB_TIMEOUT_SEC:
                job = transcribe.get_transcription_job(
                    TranscriptionJobName=job_name
                )["TranscriptionJob"]
                status = job.get("TranscriptionJobStatus")
                if status == "COMPLETED":
                    break
                if status == "FAILED":
                    reason = job.get("FailureReason") or "unknown"
                    raise VoiceError(f"Transcribe ล้มเหลว: {reason}", status_code=502)
                time.sleep(self.POLL_INTERVAL_SEC)
            else:
                raise VoiceError("Transcribe ใช้เวลานานเกินกำหนด", status_code=504)

            uri = ((job.get("Transcript") or {}).get("TranscriptFileUri")) or ""
            if not uri:
                raise VoiceError("Transcribe ไม่คืนไฟล์ข้อความ", status_code=502)
            response = httpx.get(uri, timeout=self.timeout)
            response.raise_for_status()
            results = response.json().get("results") or {}
            transcripts = results.get("transcripts") or []
            return str((transcripts[0] if transcripts else {}).get("transcript") or "").strip()
        except VoiceError:
            raise
        except Exception as exc:
            raise VoiceError(f"Transcribe ผิดพลาด: {exc}", status_code=502)
        finally:
            try:
                s3.delete_object(Bucket=self.bucket, Key=key)
            except Exception:
                pass


def _language_code(language: str) -> str:
    value = (language or DEFAULT_LANGUAGE).strip()
    if len(value) == 2:
        return {"th": "th-TH", "en": "en-US", "ja": "ja-JP"}.get(
            value.lower(), f"{value.lower()}-{value.upper()}"
        )
    return value


def _boto3():
    try:
        import boto3  # imported lazily: only the transcribe provider needs it
    except ImportError as exc:
        raise VoiceError(
            "ต้องติดตั้ง boto3 ก่อนใช้ provider transcribe (pip install boto3)",
            status_code=503,
        ) from exc
    return boto3


def get_stt_provider(name: Optional[str] = None) -> STTProvider:
    """Build the provider named by settings (or by an explicit override)."""
    settings = get_settings()
    choice = (name or settings.voice_stt_provider or "transcribe").strip().lower()
    if choice == "whisper":
        return WhisperHTTPProvider(
            url=settings.voice_stt_url,
            api_key=settings.voice_stt_api_key,
            model=settings.voice_stt_model,
        )
    if choice == "transcribe":
        return TranscribeProvider(
            bucket=settings.voice_transcribe_bucket,
            region=settings.voice_aws_region,
        )
    raise VoiceError(f"ไม่รู้จัก VOICE_STT_PROVIDER '{choice}'", status_code=500)


async def transcribe_audio(
    data: bytes,
    mime_type: str = "audio/ogg",
    language: Optional[str] = None,
) -> str:
    """Limits, then transcribe; empty transcripts are an error."""
    # Senders attach parameters ("audio/ogg; codecs=opus"); the provider map
    # keys on base types only.
    mime_type = (mime_type or "audio/ogg").split(";", 1)[0].strip().lower()
    check_audio_size(len(data))
    if audio.ffprobe_available():
        check_duration(await audio.probe_duration_seconds(data))
    lang = (language or get_settings().voice_stt_language or DEFAULT_LANGUAGE).strip()
    text = await get_stt_provider().transcribe(data, mime_type or "audio/ogg", lang)
    if not text:
        raise VoiceError("ไม่ได้ยินเสียงพูดในคลิป ลองพูดอีกครั้ง")
    return text
