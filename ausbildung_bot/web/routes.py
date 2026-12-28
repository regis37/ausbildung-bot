from pathlib import Path

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from .. import storage
from ..services import audit
from ..services.users import User, validate_signup
from . import auth, i18n
from .views import READINESS_LABELS, activity, candidate_detail, candidate_summary, run_status, todos

router = APIRouter()
templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
login_limiter = auth.RateLimiter()
signup_limiter = auth.RateLimiter(limit=5)


def page(request: Request, template: str, **context) -> HTMLResponse:
    user = getattr(request.state, "user", None)
    pending = auth.users().count_pending() if user and user.is_admin else 0
    lang = getattr(request.state, "lang", i18n.DEFAULT)
    here = request.url.path + (f"?{request.url.query}" if request.url.query else "")
    return templates.TemplateResponse(request, template, {
        "user": user, "csrf": getattr(request.state, "csrf", ""), "pending_count": pending,
        "lang": lang, "_": i18n.translator(lang), "languages": i18n.LANGUAGES, "here": here, **context,
    })


@router.get("/lang/{code}")
def switch_language(code: str, next: str = "/"):
    response = RedirectResponse(i18n.safe_next(next), status_code=303)
    if code in i18n.LANGUAGES:
        response.set_cookie(i18n.COOKIE, code, max_age=i18n.COOKIE_SECONDS, httponly=True, samesite="lax", secure=auth.secure_cookies())
    return response


@router.get("/login", response_class=HTMLResponse)
def login_form(request: Request):
    if auth.current_user(request):
        return RedirectResponse("/", status_code=303)
    return page(request, "login.html", error="")


@router.post("/login")
def login(request: Request, email: str = Form(""), password: str = Form("")):
    if not login_limiter.allow(auth.client_key(request)):
        return page(request, "login.html", error="too many attempts, try again in 15 minutes")
    user = auth.users().authenticate(email, password)
    if user is None or user.status == "disabled":
        return page(request, "login.html", error="unknown e-mail address or wrong password")
    audit.record(auth.connection(), user.id, "login")
    response = RedirectResponse("/" if user.active else "/pending", status_code=303)
    auth.start_session(response, user)
    return response


@router.get("/signup", response_class=HTMLResponse)
def signup_form(request: Request):
    return page(request, "signup.html", errors=[], email="", name="")


@router.post("/signup")
def signup(request: Request, email: str = Form(""), name: str = Form(""), password: str = Form("")):
    if not signup_limiter.allow(auth.client_key(request)):
        return page(request, "signup.html", errors=["too many attempts, try again in 15 minutes"], email=email, name=name)
    errors = validate_signup(email, name, password)
    if errors:
        return page(request, "signup.html", errors=errors, email=email, name=name)
    try:
        user = auth.users().create(email, name, password)
    except ValueError as error:
        return page(request, "signup.html", errors=[str(error)], email=email, name=name)
    audit.record(auth.connection(), user.id, "signup", user.email)
    response = RedirectResponse("/pending", status_code=303)
    auth.start_session(response, user)
    return response


@router.get("/pending", response_class=HTMLResponse)
def pending(request: Request):
    user = auth.current_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    if user.active:
        return RedirectResponse("/", status_code=303)
    return page(request, "pending.html")


@router.post("/logout")
def logout(request: Request, csrf: str = Form("")):
    auth.current_user(request)
    auth.check_csrf(request, csrf)
    return auth.end_session(request)


@router.get("/", response_class=HTMLResponse)
def dashboard(request: Request, user: User = Depends(auth.require_user)):
    store = storage.current()
    access = auth.access()
    ownerships, names = access.ownerships(), auth.users().names()
    candidates = access.visible(user, store.candidates())
    summaries = [candidate_summary(store, candidate, ownerships.get(candidate.id), names) for candidate in candidates]
    from ..services import profiles
    from ..services.secrets import has_password
    missing = {
        candidate.id: [
            READINESS_LABELS.get(item, item)
            for item, ok in profiles.readiness(store, candidate.id, candidate.profile, has_password(store, candidate.id)).items() if not ok
        ]
        for candidate in candidates
    }
    for summary in summaries:
        summary["missing"] = missing[summary["candidate"].id]
    feed = activity(store, {candidate.id: candidate.name for candidate in candidates}, {candidate.id for candidate in candidates})
    return page(request, "dashboard.html", nav="home", summaries=summaries, run=run_status(store), todos=todos(summaries, missing, i18n.translator(getattr(request.state, "lang", i18n.DEFAULT))), activity=feed)


@router.get("/candidates/{candidate_id}", response_class=HTMLResponse)
def candidate(request: Request, candidate_id: str, notice: str = "", doc_error: str = "", tab: str = "", user: User = Depends(auth.require_user)):
    from ..services import documents, profiles
    from ..services.priority import PriorityList
    from ..services.secrets import MailSecrets, has_password

    store = storage.current()
    found = next((candidate for candidate in store.candidates() if candidate.id == candidate_id), None)
    if found is None or not auth.access().can_access(user, candidate_id):
        raise HTTPException(404)
    names = auth.users().names()
    summary = candidate_summary(store, found, auth.access().ownership(candidate_id), names)
    secret = MailSecrets(store).info(candidate_id)
    ready = profiles.readiness(store, candidate_id, found.profile, has_password(store, candidate_id))
    folder = profiles.documents_dir(store, candidate_id)
    priority = PriorityList(store).for_candidate(candidate_id)
    address = ((found.mailbox or {}).get("address") or "").strip().lower()
    shared_with = [
        other.name for other in store.candidates()
        if other.id != candidate_id and address and ((other.mailbox or {}).get("address") or "").strip().lower() == address
    ]
    if tab not in ("priority", "applications", "replies", "documents"):
        tab = "documents" if doc_error else ("priority" if priority else "applications")
    return page(
        request, "candidate.html", nav="home", tab=tab, summary=summary, profile=found.profile, ready=ready, notice=notice, doc_error=doc_error[:200],
        readiness_labels=READINESS_LABELS, shared_with=shared_with,
        document_groups=documents.groups(folder), unattached=documents.unattached(folder), photo=documents.photo(folder), labels=documents.LABELS,
        secret=secret, secret_by=names.get(secret.updated_by, "") if secret else "", priority=priority,
        **candidate_detail(store, found),
    )


@router.get("/admin", response_class=HTMLResponse)
def admin(request: Request, user: User = Depends(auth.require_admin)):
    users = auth.users()
    everyone = users.all()
    names = {user.id: user.name for user in everyone}
    ownerships = auth.access().ownerships()
    candidates = [(candidate, ownerships.get(candidate.id)) for candidate in storage.current().candidates()]
    events = [(event, names.get(event.actor_id, "")) for event in audit.recent(auth.connection())]
    return page(request, "admin.html", nav="admin", everyone=everyone, candidates=candidates, names=names, events=events)


@router.post("/admin/users/{user_id}/status")
def set_user_status(request: Request, user_id: int, status: str = Form(...), csrf: str = Form(""), user: User = Depends(auth.require_admin)):
    auth.check_csrf(request, csrf)
    if status not in ("active", "disabled") or user_id == user.id:
        raise HTTPException(400)
    target = auth.users().by_id(user_id)
    if target is None:
        raise HTTPException(404)
    auth.users().set_status(user_id, status, actor_id=user.id)
    audit.record(auth.connection(), user.id, f"user_{status}", target.email)
    return RedirectResponse("/admin", status_code=303)


@router.post("/admin/users/{user_id}/see-all")
def set_see_all(request: Request, user_id: int, see_all: str = Form("0"), csrf: str = Form(""), user: User = Depends(auth.require_admin)):
    auth.check_csrf(request, csrf)
    target = auth.users().by_id(user_id)
    if target is None:
        raise HTTPException(404)
    auth.users().set_see_all(user_id, see_all == "1")
    audit.record(auth.connection(), user.id, "see_all_on" if see_all == "1" else "see_all_off", target.email)
    return RedirectResponse("/admin", status_code=303)


@router.post("/admin/candidates/{candidate_id}/owner")
def set_owner(request: Request, candidate_id: str, owner_id: str = Form(""), csrf: str = Form(""), user: User = Depends(auth.require_admin)):
    auth.check_csrf(request, csrf)
    if candidate_id not in {candidate.id for candidate in storage.current().candidates()}:
        raise HTTPException(404)
    owner = auth.users().by_id(int(owner_id)) if owner_id.isdigit() else None
    if owner_id and owner is None:
        raise HTTPException(400)
    auth.access().set_owner(candidate_id, owner.id if owner else None, user)
    audit.record(auth.connection(), user.id, "owner_set", candidate_id, owner.email if owner else "nobody")
    return RedirectResponse("/admin", status_code=303)
