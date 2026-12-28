from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse

from ..services import audit
from ..services.applications import Application, build_pdf
from ..services.priority import APPROVED, DONE_BY_HAND, DRAFT, ERROR, MANUAL, REMOVED, SENDING, PriorityList, Target, clean_fields
from ..services.sent import answer_wait
from ..services.users import User
from . import auth
from .candidate_routes import accessible, store
from .routes import page
from .template_routes import candidate_object
from .views import wait_label

router = APIRouter()
FIELDS = ("employer", "occupation", "email", "link", "address", "salutation", "about", "personal")


def priority_list() -> PriorityList:
    return PriorityList(store())


def target_of(user: User, candidate_id: str, target_id: int) -> Target:
    accessible(user, candidate_id)
    target = priority_list().get(candidate_id, target_id)
    if target is None or target.state == REMOVED:
        raise HTTPException(404)
    return target


def back(candidate_id: str, target_id: int | None = None, notice: str = "") -> RedirectResponse:
    if target_id:
        url = f"/candidates/{candidate_id}/priority/{target_id}" + (f"?notice={notice}" if notice else "")
    else:
        url = f"/candidates/{candidate_id}?tab=priority" + (f"&notice={notice}" if notice else "")
    return RedirectResponse(url, status_code=303)


async def read_fields(request: Request) -> tuple[dict, str]:
    data = await request.form()
    return {name: str(data.get(name, ""))[:3000] for name in FIELDS}, str(data.get("csrf", ""))


def review_page(request: Request, candidate_id: str, target: Target, errors: list[str] = (), letter: str | None = None, mail: str | None = None, values: dict | None = None, notice: str = ""):
    priorities = priority_list()
    saved_letter, saved_mail = priorities.letter(target)
    history = store().history()
    wait = answer_wait(store().status(candidate_id, target.refnr)) if target.state == SENDING else None
    return page(
        request, "priority.html", nav="home", candidate=candidate_object(candidate_id), target=target, errors=list(errors), notice=notice, wait=wait_label(wait),
        letter=saved_letter if letter is None else letter, mail=saved_mail if mail is None else mail,
        values=values or {name: getattr(target, name) or "" for name in FIELDS},
        warnings=priorities.duplicates({"email": target.email, "employer": target.employer}, history, ignore_id=target.id),
    )


@router.post("/candidates/{candidate_id}/priority")
async def add_target(request: Request, candidate_id: str, user: User = Depends(auth.require_user)):
    accessible(user, candidate_id)
    fields, csrf = await read_fields(request)
    auth.check_csrf(request, csrf)
    values, errors = clean_fields(fields)
    if errors:
        return RedirectResponse(f"/candidates/{candidate_id}?tab=priority&notice=priority_invalid", status_code=303)
    target = priority_list().add(candidate_object(candidate_id), values, user.id)
    audit.record(auth.connection(), user.id, "priority_added", candidate_id, target.employer)
    return back(candidate_id, target.id)


@router.get("/candidates/{candidate_id}/priority/{target_id}")
def review(request: Request, candidate_id: str, target_id: int, notice: str = "", user: User = Depends(auth.require_user)):
    return review_page(request, candidate_id, target_of(user, candidate_id, target_id), notice=notice)


@router.post("/candidates/{candidate_id}/priority/{target_id}/details")
async def update_details(request: Request, candidate_id: str, target_id: int, user: User = Depends(auth.require_user)):
    target = target_of(user, candidate_id, target_id)
    fields, csrf = await read_fields(request)
    auth.check_csrf(request, csrf)
    if not target.editable:
        raise HTTPException(400)
    values, errors = clean_fields(fields)
    if errors:
        return review_page(request, candidate_id, target, errors, values=fields)
    target = priority_list().update(candidate_object(candidate_id), target, values)
    audit.record(auth.connection(), user.id, "priority_updated", candidate_id, target.employer)
    return back(candidate_id, target.id, "regenerated")


@router.post("/candidates/{candidate_id}/priority/{target_id}/texts")
def save_texts(request: Request, candidate_id: str, target_id: int, letter: str = Form(""), mail: str = Form(""), action: str = Form("save"), csrf: str = Form(""), user: User = Depends(auth.require_user)):
    target = target_of(user, candidate_id, target_id)
    auth.check_csrf(request, csrf)
    if not target.editable:
        raise HTTPException(400)
    priorities = priority_list()
    candidate = candidate_object(candidate_id)
    problems = priorities.save_texts(candidate, target, letter[:10000], mail[:4000])
    if problems:
        return review_page(request, candidate_id, target, problems, letter, mail)
    audit.record(auth.connection(), user.id, "priority_text_saved", candidate_id, target.employer)
    if action == "approve":
        problems = priorities.approve(candidate, priorities.get(candidate_id, target_id), user.id)
        if problems:
            return review_page(request, candidate_id, priorities.get(candidate_id, target_id), problems)
        audit.record(auth.connection(), user.id, "priority_approved", candidate_id, target.employer)
        return back(candidate_id, notice="approved")
    return back(candidate_id, target.id, "saved")


@router.post("/candidates/{candidate_id}/priority/{target_id}/state")
def change_state(request: Request, candidate_id: str, target_id: int, state: str = Form(""), csrf: str = Form(""), user: User = Depends(auth.require_user)):
    target = target_of(user, candidate_id, target_id)
    auth.check_csrf(request, csrf)
    allowed = {
        DRAFT: (APPROVED, ERROR, SENDING),
        DONE_BY_HAND: (MANUAL, DRAFT, ERROR),
        REMOVED: (DRAFT, APPROVED, MANUAL, ERROR),
    }
    if target.state == state:  # a second click
        return back(candidate_id)
    if target.state == SENDING and answer_wait(store().status(candidate_id, target.refnr)):
        return back(candidate_id, target.id, "send_waiting")
    if target.state not in allowed.get(state, ()):
        raise HTTPException(400)
    priority_list().set_state(target, state, "set back to draft after an interrupted sending: check the Sent folder first" if target.state == SENDING else "")
    audit.record(auth.connection(), user.id, f"priority_{state}", candidate_id, target.employer)
    return back(candidate_id)


@router.post("/candidates/{candidate_id}/priority/{target_id}/move")
def move(request: Request, candidate_id: str, target_id: int, step: int = Form(0), csrf: str = Form(""), user: User = Depends(auth.require_user)):
    target = target_of(user, candidate_id, target_id)
    auth.check_csrf(request, csrf)
    if step not in (-1, 1):
        raise HTTPException(400)
    priority_list().move(target, step)
    return back(candidate_id)


@router.get("/candidates/{candidate_id}/priority/{target_id}/pdf")
def pdf(candidate_id: str, target_id: int, user: User = Depends(auth.require_user)):
    target = target_of(user, candidate_id, target_id)
    application = Application(candidate_object(candidate_id), priority_list().folder(target))
    if not application.letter_path.exists():
        raise HTTPException(404)
    path = build_pdf(application)
    return FileResponse(path, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{path.name}"', "X-Content-Type-Options": "nosniff"})
