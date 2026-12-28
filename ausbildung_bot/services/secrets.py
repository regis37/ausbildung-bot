import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from ..integrations.mail import load_env, password_key
from ..storage import SqliteStorage, current

KEY_FILE_VARIABLE = "AUSBILDUNG_BOT_KEY_FILE"
MAX_PASSWORD_LENGTH = 200


class MissingKey(RuntimeError):
    pass


@dataclass(frozen=True)
class SecretInfo:
    updated_at: str
    updated_by: int | None


def key_path(store: SqliteStorage) -> Path:
    configured = os.environ.get(KEY_FILE_VARIABLE)
    return Path(configured) if configured else store.data_dir / "master.key"


def _create_key(path: Path) -> bytes:
    key = Fernet.generate_key()
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(handle, "wb") as file:
        file.write(key)
    return key


class MailSecrets:
    def __init__(self, store: SqliteStorage):
        self.connection = store.connection
        self.path = key_path(store)
        self._fernet: Fernet | None = None

    def _cipher(self, create: bool = False) -> Fernet:
        if self._fernet is None:
            if self.path.exists():
                key = self.path.read_bytes().strip()
            elif create and not os.environ.get(KEY_FILE_VARIABLE) and not self.candidates():
                key = _create_key(self.path)
            else:
                raise MissingKey(f"master key {self.path} not found: stored mailbox passwords cannot be read")
            self._fernet = Fernet(key)
        return self._fernet

    def candidates(self) -> list[str]:
        return [row[0] for row in self.connection.execute("SELECT candidate_id FROM mailbox_secrets ORDER BY candidate_id")]

    def info(self, candidate_id: str) -> SecretInfo | None:
        row = self.connection.execute("SELECT updated_at, updated_by FROM mailbox_secrets WHERE candidate_id = ?", (candidate_id,)).fetchone()
        return SecretInfo(*row) if row else None

    def set(self, candidate_id: str, password: str, actor_id: int | None) -> None:
        password = "".join(password.split())
        if not password or len(password) > MAX_PASSWORD_LENGTH:
            raise ValueError("invalid password")
        token = self._cipher(create=True).encrypt(password.encode()).decode()
        with self.connection:
            self.connection.execute(
                "INSERT INTO mailbox_secrets VALUES (?, ?, ?, ?) ON CONFLICT (candidate_id) DO UPDATE SET token = excluded.token, updated_at = excluded.updated_at, updated_by = excluded.updated_by",
                (candidate_id, token, datetime.now().isoformat(timespec="seconds"), actor_id),
            )

    def delete(self, candidate_id: str) -> None:
        with self.connection:
            self.connection.execute("DELETE FROM mailbox_secrets WHERE candidate_id = ?", (candidate_id,))

    def password(self, candidate_id: str) -> str | None:
        row = self.connection.execute("SELECT token FROM mailbox_secrets WHERE candidate_id = ?", (candidate_id,)).fetchone()
        if not row:
            return None
        try:
            return self._cipher().decrypt(row[0].encode()).decode()
        except InvalidToken as error:
            raise MissingKey(f"master key {self.path} does not match the stored mailbox passwords") from error


def runtime_env() -> dict[str, str]:
    env = load_env()
    store = current()
    if isinstance(store, SqliteStorage):
        secrets = MailSecrets(store)
        for candidate_id in secrets.candidates():
            env[password_key(candidate_id)] = secrets.password(candidate_id)
    return env


def has_password(store: SqliteStorage, candidate_id: str) -> bool:
    return MailSecrets(store).info(candidate_id) is not None or bool(load_env().get(password_key(candidate_id)))
