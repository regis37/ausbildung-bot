import imaplib
import smtplib

import pytest

from ausbildung_bot import storage
from ausbildung_bot.services import sending


@pytest.fixture(autouse=True)
def no_mail_server(monkeypatch):
    """A test that reaches a real mail server fails, even when the code under test swallows the error."""
    attempts = []

    def refuse(host="", *args, **kwargs):
        attempts.append(host)
        raise OSError(f"a test tried to reach the mail server {host}")

    for module, name in ((smtplib, "SMTP"), (smtplib, "SMTP_SSL"), (imaplib, "IMAP4"), (imaplib, "IMAP4_SSL")):
        monkeypatch.setattr(module, name, refuse)
    yield
    assert attempts == []


@pytest.fixture(autouse=True)
def no_dns_lookups(monkeypatch):
    """Tests never ask the real DNS whether an employer's domain takes mail."""
    monkeypatch.setattr(sending, "domain_receives_mail", lambda address: True)


@pytest.fixture(autouse=True, params=["files", "sqlite"])
def temporary_storage(tmp_path, request):
    store = storage.FileStorage(tmp_path) if request.param == "files" else storage.SqliteStorage(tmp_path)
    storage.use(store)
    yield store
    storage.use(None)
    store.close()
