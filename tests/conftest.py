import pytest

from ausbildung_bot.worker import auto

from ausbildung_bot import storage


@pytest.fixture(autouse=True)
def no_dns_lookups(monkeypatch):
    """Tests never ask the real DNS whether an employer's domain takes mail."""
    monkeypatch.setattr(auto, "domain_receives_mail", lambda address: True)


@pytest.fixture(autouse=True, params=["files", "sqlite"])
def temporary_storage(tmp_path, request):
    store = storage.FileStorage(tmp_path) if request.param == "files" else storage.SqliteStorage(tmp_path)
    storage.use(store)
    yield store
    storage.use(None)
    store.close()
