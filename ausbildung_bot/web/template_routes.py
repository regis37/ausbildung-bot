from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse

from ..services import audit, profiles
from ..services import letter_templates as lt
from ..services.users import User
from . import auth
from .candidate_routes import accessible, store
from .routes import page

router = APIRouter()


def candidate_object(candidate_id: str):
    found = next((candidate for candidate in store().candidates() if candidate.id == candidate_id), None)
    if found is None:
        raise HTTPException(404)
    return found


def editor(request: Request, candidate_id: str, text: str, exists: bool, errors: list[str] = (), result=None, refnr: str = "", saved: bool = False):
    samples = lt.sample_offers(store().letters_dir, candidate_id)
    choices = [(folder.name, (folder / "offer.md").read_text(encoding="utf-8").splitlines()[0].lstrip("# ")[:90]) for folder in samples]
    return page(request, "template.html", nav="home", candidate=candidate_object(candidate_id), text=text, exists=exists, errors=list(errors), result=result, refnr=refnr or (choices[0][0] if choices else ""), choices=choices, saved=saved)


@router.get("/candidates/{candidate_id}/template")
def show_template(request: Request, candidate_id: str, saved: str = "", user: User = Depends(auth.require_user)):
    accessible(user, candidate_id)
    text, exists = lt.initial_text(profiles.template_file(store(), candidate_id))
    return editor(request, candidate_id, text, exists, saved=saved == "1")


@router.post("/candidates/{candidate_id}/template")
def save_or_preview(request: Request, candidate_id: str, text: str = Form(""), action: str = Form("preview"), refnr: str = Form(""), csrf: str = Form(""), user: User = Depends(auth.require_user)):
    accessible(user, candidate_id)
    auth.check_csrf(request, csrf)
    path = profiles.template_file(store(), candidate_id)
    template, errors = lt.parse_template(text)
    candidate = candidate_object(candidate_id)
    samples = {folder.name: folder for folder in lt.sample_offers(store().letters_dir, candidate_id)}
    if template is not None and action == "save":
        errors = lt.check_against_samples(template, candidate, list(samples.values()))
        if not errors:
            lt.save(path, text)
            audit.record(auth.connection(), user.id, "template_saved", candidate_id)
            return RedirectResponse(f"/candidates/{candidate_id}/template?saved=1", status_code=303)
    result = None
    if template is not None and refnr in samples:
        result = lt.preview(template, candidate, samples[refnr], lt.history_start(store().connection, candidate_id, refnr))
    return editor(request, candidate_id, text, path.exists(), errors, result, refnr)
