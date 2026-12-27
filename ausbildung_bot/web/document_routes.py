from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, RedirectResponse

from ..services import audit
from ..services import documents as docs
from ..services import profiles
from ..services.users import User
from . import auth
from .candidate_routes import accessible, store

router = APIRouter()


def folder(candidate_id: str):
    return profiles.documents_dir(store(), candidate_id)


async def read_upload(upload: UploadFile) -> bytes:
    content = await upload.read(docs.MAX_BYTES + 1)
    if len(content) > docs.MAX_BYTES:
        raise docs.DocumentError("the file is larger than 10 MB")
    return content


def back(candidate_id: str, notice: str = "") -> RedirectResponse:
    suffix = f"&notice={notice}" if notice else ""
    return RedirectResponse(f"/candidates/{candidate_id}?tab=documents{suffix}", status_code=303)


def failed(candidate_id: str, error: docs.DocumentError) -> RedirectResponse:
    return RedirectResponse(f"/candidates/{candidate_id}?tab=documents&doc_error={str(error).replace(' ', '+')}", status_code=303)


@router.post("/candidates/{candidate_id}/documents")
async def upload_document(request: Request, candidate_id: str, file: UploadFile = File(...), label: str = Form(""), other: str = Form(""), translation_of: str = Form(""), csrf: str = Form(""), user: User = Depends(auth.require_user)):
    accessible(user, candidate_id)
    auth.check_csrf(request, csrf)
    try:
        content = await read_upload(file)
        position = int(translation_of) if translation_of.isdigit() else None
        name = docs.add(folder(candidate_id), content, other.strip() or label, position)
    except docs.DocumentError as error:
        return failed(candidate_id, error)
    audit.record(auth.connection(), user.id, "document_added", candidate_id, name)
    return back(candidate_id)


@router.post("/candidates/{candidate_id}/documents/{name}/replace")
async def replace_document(request: Request, candidate_id: str, name: str, file: UploadFile = File(...), csrf: str = Form(""), user: User = Depends(auth.require_user)):
    accessible(user, candidate_id)
    auth.check_csrf(request, csrf)
    try:
        docs.replace(folder(candidate_id), name, await read_upload(file))
    except docs.DocumentError as error:
        return failed(candidate_id, error)
    audit.record(auth.connection(), user.id, "document_replaced", candidate_id, name)
    return back(candidate_id)


@router.post("/candidates/{candidate_id}/documents/{name}/move")
def move_document(request: Request, candidate_id: str, name: str, step: int = Form(...), csrf: str = Form(""), user: User = Depends(auth.require_user)):
    accessible(user, candidate_id)
    auth.check_csrf(request, csrf)
    try:
        docs.move(folder(candidate_id), name, -1 if step < 0 else 1)
    except docs.DocumentError as error:
        return failed(candidate_id, error)
    audit.record(auth.connection(), user.id, "document_moved", candidate_id, name)
    return back(candidate_id)


@router.post("/candidates/{candidate_id}/documents/{name}/delete")
def delete_document(request: Request, candidate_id: str, name: str, csrf: str = Form(""), user: User = Depends(auth.require_user)):
    accessible(user, candidate_id)
    auth.check_csrf(request, csrf)
    try:
        docs.delete(folder(candidate_id), name)
    except docs.DocumentError as error:
        return failed(candidate_id, error)
    audit.record(auth.connection(), user.id, "document_deleted", candidate_id, name)
    return back(candidate_id)


@router.post("/candidates/{candidate_id}/photo")
async def upload_photo(request: Request, candidate_id: str, file: UploadFile = File(...), csrf: str = Form(""), user: User = Depends(auth.require_user)):
    accessible(user, candidate_id)
    auth.check_csrf(request, csrf)
    try:
        name = docs.set_photo(folder(candidate_id), await read_upload(file))
    except docs.DocumentError as error:
        return failed(candidate_id, error)
    audit.record(auth.connection(), user.id, "photo_set", candidate_id, name)
    return back(candidate_id)


@router.get("/candidates/{candidate_id}/documents/{name}")
def open_document(candidate_id: str, name: str, user: User = Depends(auth.require_user)):
    accessible(user, candidate_id)
    directory = folder(candidate_id)
    allowed = {d.name for group in docs.groups(directory) for d in group} | set(docs.unattached(directory)) | {docs.photo(directory)}
    if name not in allowed:
        raise HTTPException(404)
    return FileResponse(directory / name, headers={"Content-Disposition": f'inline; filename="{name}"', "X-Content-Type-Options": "nosniff"})
