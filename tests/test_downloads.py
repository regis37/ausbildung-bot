import smtplib
from types import SimpleNamespace

import pytest
import requests
from test_auto import LETTER, SETTINGS, WRITER, make_candidate, setup_apply

from ausbildung_bot.integrations.jobboard import MAX_DETAIL_FAILURES, JobSearchClient
from ausbildung_bot.services import sending


def http_error(status: int) -> requests.HTTPError:
    response = requests.Response()
    response.status_code = status
    return requests.HTTPError(response=response)


def client_raising(error: Exception) -> JobSearchClient:
    client = JobSearchClient()

    def fail(path, params=None):
        raise error

    client._get = fail
    return client


def test_removed_offer_is_not_found_and_does_not_block_others():
    client = client_raising(http_error(404))
    for _ in range(MAX_DETAIL_FAILURES + 2):
        assert client.fetch_details("10000-1-S") == {}
        assert client.last_detail_status == "not_found"
    assert not client.detail_disabled


def test_network_errors_disable_details_only_after_repeated_failures():
    client = client_raising(requests.ConnectionError("offline"))
    for attempt in range(1, MAX_DETAIL_FAILURES + 1):
        client.fetch_details("10000-1-S")
        assert client.last_detail_status == "error"
        assert client.detail_disabled == (attempt == MAX_DETAIL_FAILURES)


def setup_unavailable(tmp_path, monkeypatch, status: str):
    history, sent, folder = setup_apply(tmp_path, monkeypatch, LETTER)

    def prepare(offers, jobs):
        for offer in offers:
            offer.folder.mkdir(parents=True, exist_ok=True)
            (offer.folder / "offer.md").write_text("# x\n\n(description not available)\n", encoding="utf-8")
            jobs.last_detail_status = status

    monkeypatch.setattr(sending, "prepare_letters", prepare)
    return history, folder


def test_offer_gone_is_skipped(tmp_path, monkeypatch):
    history, folder = setup_unavailable(tmp_path, monkeypatch, "not_found")
    ok, message = sending.apply_to(history.entries["test-maria:r1"], make_candidate(), history, WRITER, SimpleNamespace(), SETTINGS, {})
    assert not ok and message == "skipped: offer no longer online"
    assert history.entries["test-maria:r1"]["status"] == "unavailable"


def test_download_error_is_retried_later(tmp_path, monkeypatch):
    history, folder = setup_unavailable(tmp_path, monkeypatch, "error")
    with pytest.raises(RuntimeError):
        sending.apply_to(history.entries["test-maria:r1"], make_candidate(), history, WRITER, SimpleNamespace(), SETTINGS, {})
    assert history.entries["test-maria:r1"]["status"] == "new"
    assert not (folder / "offer.md").exists() and not (folder / "skipped.txt").exists()


def test_refused_address_is_skipped(tmp_path, monkeypatch):
    history, sent, folder = setup_apply(tmp_path, monkeypatch, LETTER)

    def refuse(message, *args):
        raise smtplib.SMTPRecipientsRefused({"ausbildung@klinik-muster.de": (550, b"no such user")})

    monkeypatch.setattr(sending, "send_message", refuse)
    ok, message = sending.apply_to(history.entries["test-maria:r1"], make_candidate(), history, WRITER, SimpleNamespace(last_detail_status="ok"), SETTINGS, {"MAIL_PASSWORD_TEST_MARIA": "x"})
    assert not ok and "refused" in message
    assert history.entries["test-maria:r1"]["status"] == "skipped"
