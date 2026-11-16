import pytest

from ausbildung_bot import storage


@pytest.fixture(autouse=True)
def temporary_storage(tmp_path):
    store = storage.FileStorage(tmp_path)
    storage.use(store)
    yield store
    storage.use(None)
