from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from .. import storage
from ..core.messages import Message
from ..services import audit
from ..services import settings as app_settings
from ..services.users import User
from . import auth
from .routes import page

router = APIRouter()
PAUSE_NOTE_MAX = 200
PAUSED_BY = "paused by {name}"


def pause_note(note: str | None) -> str | None:
    """The stored note, translatable when nobody gave a reason ("pause par" was stored until 2026-12-28)."""
    for name in auth.users().names().values():
        if note in (PAUSED_BY.format(name=name), f"pause par {name}"):
            return Message(PAUSED_BY, name=name)
    return note


def settings_page(request: Request, errors: list[str] = (), notice: str = "", status_code: int = 200) -> HTMLResponse:
    store = storage.current()
    connection = store.connection
    file_values = app_settings.file_values()
    changed = app_settings.overrides(connection)
    current = app_settings.effective(connection)
    rows = [
        {"setting": setting, "value": current.get(setting.key), "file_value": file_values.get(setting.key, setting.default), "changed": setting.key in changed}
        for setting in app_settings.SETTINGS
    ]
    response = page(request, "settings.html", nav="settings", rows=rows, errors=list(errors), notice=notice,
                    paused=store.is_paused(), paused_note=pause_note(store.pause_note()), max_per_run=current.get("max_per_run"))
    response.status_code = status_code
    return response


@router.get("/admin/settings", response_class=HTMLResponse)
def show_settings(request: Request, notice: str = "", user: User = Depends(auth.require_admin)):
    return settings_page(request, notice=notice)


@router.post("/admin/settings")
async def save_settings(request: Request, user: User = Depends(auth.require_admin)):
    form = await request.form()
    auth.check_csrf(request, str(form.get("csrf", "")))
    connection = storage.current().connection
    before = app_settings.overrides(connection)
    file_values = app_settings.file_values()
    new_values, errors = {}, []
    for setting in app_settings.SETTINGS:
        raw = str(form.get(setting.key, ""))
        try:
            value = app_settings.validate(setting.key, raw)
        except ValueError:
            errors.append(Message(
                "{setting}: a number between {minimum} and {maximum}",
                setting=Message(setting.label), minimum=setting.minimum, maximum=setting.maximum,
            ))
            continue
        # The same value as in the file is not an override: keeping it out lets a later file change apply.
        new_values[setting.key] = None if value == file_values.get(setting.key, setting.default) else value
    if errors:
        return settings_page(request, errors=errors, status_code=400)
    for key, value in new_values.items():
        if before.get(key) != value:
            app_settings.save(connection, key, value)
            old = before.get(key, file_values.get(key, app_settings.BY_KEY[key].default))
            new = value if value is not None else file_values.get(key, app_settings.BY_KEY[key].default)
            audit.record(auth.connection(), user.id, "setting_changed", key, f"{old} -> {new}")
    return RedirectResponse("/admin/settings?notice=saved", status_code=303)


@router.post("/admin/settings/pause")
def pause_sending(request: Request, note: str = Form(""), csrf: str = Form(""), user: User = Depends(auth.require_admin)):
    auth.check_csrf(request, csrf)
    note = " ".join(note.split())[:PAUSE_NOTE_MAX] or PAUSED_BY.format(name=user.name)
    storage.current().pause(note)
    audit.record(auth.connection(), user.id, "sending_paused", "", note)
    return RedirectResponse("/admin/settings?notice=paused", status_code=303)


@router.post("/admin/settings/resume")
def resume_sending(request: Request, csrf: str = Form(""), user: User = Depends(auth.require_admin)):
    auth.check_csrf(request, csrf)
    storage.current().resume()
    audit.record(auth.connection(), user.id, "sending_resumed", "")
    return RedirectResponse("/admin/settings?notice=resumed", status_code=303)
