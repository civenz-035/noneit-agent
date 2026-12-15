"""Server-side speech routes: speech-to-text and text-to-speech."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.security import Role, require_auth
from app.voice import MAX_TTS_CHARS, VoiceError, synthesize_speech, transcribe_audio

router = APIRouter()


class SpeechRequest(BaseModel):
    """Text to read aloud."""

    text: str = Field(..., min_length=1, max_length=MAX_TTS_CHARS)
    gender: Optional[str] = None
    rate: Optional[float] = Field(None, ge=0.5, le=2.0)
    pitch: Optional[float] = Field(None, ge=0.5, le=1.6)


@router.post("/voice/stt", dependencies=[Depends(require_auth(Role.ADMIN))])
async def voice_stt(
    file: UploadFile = File(...),
    language: str = Form("th"),
) -> dict:
    """Transcribe an uploaded clip (multipart field ``file``)."""
    data = await file.read()
    try:
        text = await transcribe_audio(data, file.content_type or "audio/ogg", language)
    except VoiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return {"text": text, "language": language}


@router.post("/voice/tts", dependencies=[Depends(require_auth(Role.ADMIN))])
async def voice_tts(payload: SpeechRequest) -> Response:
    """Read text aloud and return the audio bytes (MP3)."""
    if payload.gender and payload.gender not in {"female", "male"}:
        raise HTTPException(status_code=400, detail="gender must be female or male")
    try:
        kwargs = {}
        if payload.rate is not None:
            kwargs["rate"] = payload.rate
        if payload.pitch is not None:
            kwargs["pitch"] = payload.pitch
        audio, mime_type = await synthesize_speech(payload.text, payload.gender, **kwargs)
    except VoiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return Response(
        content=audio,
        media_type=mime_type,
        headers={"Cache-Control": "no-store"},
    )
