"""Device attachment routes: upload, preview, thumbnail and delete."""
from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from app.core.attachments import (
    AttachmentError,
    delete_attachment,
    get_attachment,
    list_attachments,
    save_upload,
)
from app.security.auth import Role, require_auth

router = APIRouter(prefix="/agent", tags=["attachments"])


@router.post("/attachments", dependencies=[Depends(require_auth(Role.ADMIN))])
async def upload_attachments(
    session_id: str = Form(...),
    files: List[UploadFile] = File(...),
):
    if not files:
        raise HTTPException(status_code=400, detail="no files")
    saved = []
    errors = []
    for upload in files:
        try:
            data = await upload.read()
            saved.append(save_upload(session_id, upload.filename or "", data))
        except AttachmentError as exc:
            errors.append({"name": upload.filename or "", "error": str(exc)})
    if not saved and errors:
        raise HTTPException(status_code=400, detail=errors[0]["error"])
    return {"session_id": session_id, "attachments": saved, "errors": errors}


@router.get(
    "/attachments/{session_id}",
    dependencies=[Depends(require_auth(Role.READER))],
)
async def get_session_attachments(session_id: str):
    return {"session_id": session_id, "attachments": list_attachments(session_id)}


@router.get(
    "/attachments/{session_id}/{attachment_id}",
    dependencies=[Depends(require_auth(Role.READER))],
)
async def download_attachment(session_id: str, attachment_id: str):
    try:
        path, mime = get_attachment(session_id, attachment_id, "blob")
    except AttachmentError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return FileResponse(path, media_type=mime)


@router.get(
    "/attachments/{session_id}/{attachment_id}/thumb",
    dependencies=[Depends(require_auth(Role.READER))],
)
async def attachment_thumbnail(session_id: str, attachment_id: str):
    try:
        path, mime = get_attachment(session_id, attachment_id, "thumb")
    except AttachmentError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return FileResponse(path, media_type=mime)


@router.delete(
    "/attachments/{session_id}/{attachment_id}",
    dependencies=[Depends(require_auth(Role.ADMIN))],
)
async def remove_attachment(session_id: str, attachment_id: str):
    deleted = delete_attachment(session_id, attachment_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="attachment not found")
    return {"deleted": True, "session_id": session_id, "attachment_id": attachment_id}
