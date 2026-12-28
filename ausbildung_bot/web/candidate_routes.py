import re

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse

from .. import storage
from ..config import load_domains
from ..core.reply_kinds import OUTCOMES
from ..integrations.mail import check_login
from ..services import audit, profiles
from ..services.candidates import FEDERAL_STATES, LANGUAGE_LEVELS, MAIL_PROVIDERS
from ..services.priority import is_priority_folder
from ..services.secrets import MailSecrets, MissingKey, has_password
from ..services.sent import answer_wait, settle_interrupted
from ..services.users import User
from . import auth
from .routes import page
from .views import DOMAIN_LABELS

router = APIRouter()
connection_limiter = auth.RateLimiter(limit=5, window_seconds=600)
APP_PASSWORD_PROVIDERS = ("gmail", "yahoo")
FORM_FIELDS = ("first_name", "last_name", "full_name", "domain", "german_level", "earliest_start", "status", "phone", "address", "city", "mailbox_provider", "mailbox_address", "forward_to", "excluded_keywords")


def store() -> storage.SqliteStorage:
    return storage.current()


def accessible(user: User, candidate_id: str) -> dict:
    if not profiles.profile_path(store(), candidate_id).exists() or not auth.access().can_access(user, candidate_id):
        raise HTTPException(404)
    return profiles.read_profile(store(), candidate_id)


async def read_form(request: Request) -> tuple[profiles.ProfileForm, str]:
    data = await request.form()
    values = {name: str(data.get(name, ""))[:2000] for name in FORM_FIELDS}
    form = profiles.ProfileForm(
        **values,
        preferred_regions=tuple(str(region) for region in data.getlist("preferred_regions")),
        excluded_regions=tuple(str(region) for region in data.getlist("excluded_regions")),
    )
    return form, str(data.get("csrf", ""))


def form_page(request: Request, form: profiles.ProfileForm, errors: list[str], candidate_id: str = ""):
    domains = load_domains()
    return page(
        request, "candidate_form.html", nav="home", form=form, errors=errors, candidate_id=candidate_id,
        domains=[(key, DOMAIN_LABELS.get(key, domain.label)) for key, domain in domains.items()], levels=LANGUAGE_LEVELS,
        providers=[provider for provider in MAIL_PROVIDERS if provider != "other"], states=FEDERAL_STATES,
    )


@router.get("/candidates/new")
def new_candidate(request: Request, user: User = Depends(auth.require_user)):
    return form_page(request, profiles.ProfileForm(), [])


@router.post("/candidates/new")
async def create_candidate(request: Request, user: User = Depends(auth.require_user)):
    form, csrf = await read_form(request)
    auth.check_csrf(request, csrf)
    errors = profiles.validate(form, list(load_domains()), creating=True)
    existing = profiles.new_candidate_id(form)
    if not errors and existing and profiles.profile_path(store(), existing).exists() and auth.access().can_access(user, existing):
        return RedirectResponse(f"/candidates/{existing}?notice=already_created", status_code=303)
    if not errors:
        try:
            candidate_id = profiles.create_profile(store(), form)
        except ValueError as error:
            errors = [error.args[0]]  # not str(error): it would lose the Message
    if errors:
        return form_page(request, form, errors)
    auth.access().set_owner(candidate_id, user.id, user)
    audit.record(auth.connection(), user.id, "candidate_created", candidate_id)
    return RedirectResponse(f"/candidates/{candidate_id}", status_code=303)


@router.get("/candidates/{candidate_id}/edit")
def edit_candidate(request: Request, candidate_id: str, user: User = Depends(auth.require_user)):
    profile = accessible(user, candidate_id)
    return form_page(request, profiles.ProfileForm.from_profile(profile), [], candidate_id)


@router.post("/candidates/{candidate_id}/edit")
async def update_candidate(request: Request, candidate_id: str, user: User = Depends(auth.require_user)):
    profile = accessible(user, candidate_id)
    form, csrf = await read_form(request)
    auth.check_csrf(request, csrf)
    errors = profiles.validate(form, list(load_domains()), creating=False)
    if errors:
        return form_page(request, form, errors, candidate_id)
    updated = profiles.apply_form(profile, form)
    changed = profiles.changed_fields(profile, updated)
    if changed:
        profiles.save_profile(store(), candidate_id, updated)
        audit.record(auth.connection(), user.id, "candidate_updated", candidate_id, ", ".join(changed))
    return RedirectResponse(f"/candidates/{candidate_id}", status_code=303)


@router.post("/candidates/{candidate_id}/auto")
def toggle_auto(request: Request, candidate_id: str, enabled: str = Form("0"), csrf: str = Form(""), user: User = Depends(auth.require_user)):
    profile = accessible(user, candidate_id)
    auth.check_csrf(request, csrf)
    if enabled == "1":
        missing = [name for name, ok in profiles.readiness(store(), candidate_id, profile, has_password(store(), candidate_id)).items() if not ok]
        if missing:
            return RedirectResponse(f"/candidates/{candidate_id}?notice=missing", status_code=303)
        if not mailbox_tested(candidate_id):
            return RedirectResponse(f"/candidates/{candidate_id}?notice=test_needed", status_code=303)
    profiles.set_auto_apply(store(), candidate_id, enabled == "1")
    audit.record(auth.connection(), user.id, "auto_on" if enabled == "1" else "auto_off", candidate_id)
    return RedirectResponse(f"/candidates/{candidate_id}", status_code=303)


def mailbox_tested(candidate_id: str) -> bool:
    """False while the mailbox password was changed in the app and no connection test has succeeded since."""
    row = auth.connection().execute(
        "SELECT action FROM audit_log WHERE target = ? AND action IN ('mail_password_set', 'mail_test_ok', 'mail_test_failed') ORDER BY id DESC LIMIT 1",
        (candidate_id,),
    ).fetchone()
    return row is None or row[0] == "mail_test_ok"


def looks_like_app_password(provider: str, password: str) -> bool:
    """Gmail and Yahoo app passwords are 16 letters; the account's normal password is refused by their mail servers."""
    if provider not in APP_PASSWORD_PROVIDERS:
        return True
    return re.fullmatch(r"[A-Za-z]{16}", "".join(password.split())) is not None


@router.post("/candidates/{candidate_id}/password")
def set_password(request: Request, candidate_id: str, password: str = Form(""), csrf: str = Form(""), user: User = Depends(auth.require_user)):
    profile = accessible(user, candidate_id)
    auth.check_csrf(request, csrf)
    if not looks_like_app_password((profile.get("mailbox") or {}).get("provider") or "", password):
        return RedirectResponse(f"/candidates/{candidate_id}?notice=password_not_app", status_code=303)
    try:
        MailSecrets(store()).set(candidate_id, password, user.id)
    except ValueError:
        return RedirectResponse(f"/candidates/{candidate_id}?notice=password_invalid", status_code=303)
    audit.record(auth.connection(), user.id, "mail_password_set", candidate_id)
    return RedirectResponse(f"/candidates/{candidate_id}?notice=password_saved", status_code=303)


@router.post("/candidates/{candidate_id}/test-mail")
def test_mail(request: Request, candidate_id: str, csrf: str = Form(""), user: User = Depends(auth.require_user)):
    profile = accessible(user, candidate_id)
    auth.check_csrf(request, csrf)
    if not connection_limiter.allow(candidate_id):
        return RedirectResponse(f"/candidates/{candidate_id}?notice=test_limited", status_code=303)
    mailbox = profile.get("mailbox") or {}
    try:
        password = MailSecrets(store()).password(candidate_id)
    except MissingKey:
        password = None
    if not mailbox.get("address") or not mailbox.get("provider") or not password:
        return RedirectResponse(f"/candidates/{candidate_id}?notice=test_incomplete", status_code=303)
    try:
        check_login(mailbox["provider"], mailbox["address"], password)
        result = "test_ok"
    except Exception as error:
        result = "test_failed"
        audit.record(auth.connection(), user.id, "mail_test_failed", candidate_id, type(error).__name__)
    else:
        audit.record(auth.connection(), user.id, "mail_test_ok", candidate_id)
    return RedirectResponse(f"/candidates/{candidate_id}?notice={result}", status_code=303)


@router.post("/candidates/{candidate_id}/applications/{refnr}/outcome")
def set_outcome(request: Request, candidate_id: str, refnr: str, outcome: str = Form(""), csrf: str = Form(""), user: User = Depends(auth.require_user)):
    accessible(user, candidate_id)
    auth.check_csrf(request, csrf)
    if outcome not in OUTCOMES or refnr not in store().statuses(candidate_id):
        raise HTTPException(400)
    store().update_status(candidate_id, refnr, outcome=outcome or None, outcome_by=user.name)
    audit.record(auth.connection(), user.id, "outcome_set", candidate_id, f"{refnr}: {outcome or 'none'}")
    return RedirectResponse(f"/candidates/{candidate_id}?tab=applications", status_code=303)


@router.post("/candidates/{candidate_id}/applications/{refnr}/interrupted")
def settle_send(request: Request, candidate_id: str, refnr: str, mail_left: str = Form(""), csrf: str = Form(""), user: User = Depends(auth.require_user)):
    accessible(user, candidate_id)
    auth.check_csrf(request, csrf)
    candidate = next(candidate for candidate in store().candidates() if candidate.id == candidate_id)
    status = store().status(candidate_id, refnr)
    if mail_left not in ("yes", "no") or not status or is_priority_folder(refnr):
        raise HTTPException(400)
    if status.get("state") != "sending":
        notice = "send_answered"  # a second click, or somebody else was faster
    elif answer_wait(status):
        notice = "send_waiting"
    else:
        notice = "send_confirmed" if mail_left == "yes" else "send_again"
        settle_interrupted(candidate, refnr, mail_left == "yes", user.name)
        audit.record(auth.connection(), user.id, "interrupted_send_settled", candidate_id, f"{refnr}: {'sent' if mail_left == 'yes' else 'not sent'}")
    return RedirectResponse(f"/candidates/{candidate_id}?tab=applications&notice={notice}", status_code=303)


@router.post("/candidates/{candidate_id}/delete")
def delete_candidate(request: Request, candidate_id: str, confirm: str = Form(""), csrf: str = Form(""), user: User = Depends(auth.require_admin)):
    accessible(user, candidate_id)
    auth.check_csrf(request, csrf)
    if confirm.strip() != candidate_id:
        return RedirectResponse(f"/candidates/{candidate_id}?notice=delete_confirm", status_code=303)
    profiles.delete_candidate(store(), candidate_id)
    audit.record(auth.connection(), user.id, "candidate_deleted", candidate_id)
    return RedirectResponse("/", status_code=303)
