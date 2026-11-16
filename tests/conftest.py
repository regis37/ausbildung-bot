import pytest

from ausbildung_bot import storage


@pytest.fixture(autouse=True, params=["files", "sqlite"])
def temporary_storage(tmp_path, request):
    store = storage.FileStorage(tmp_path) if request.param == "files" else storage.SqliteStorage(tmp_path)
    storage.use(store)
    yield store
    storage.use(None)
    store.close()
