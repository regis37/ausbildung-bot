import hashlib
import hmac
import re
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta

from ..core.messages import Message

ROLES = ("admin", "member")
STATUSES = ("pending", "active", "disabled")
EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", re.IGNORECASE)
MIN_PASSWORD_LENGTH = 10
MAX_FIELD_LENGTH = 120
SESSION_DAYS = 14
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**14, 8, 1
COLUMNS = "id, email, name, role, status, see_all, created_at"


@dataclass(frozen=True)
class User:
    id: int
    email: str
    name: str
    role: str
    status: str
    see_all: bool
    created_at: str

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    @property
    def sees_all(self) -> bool:
        return self.is_admin or self.see_all

    @property
    def active(self) -> bool:
        return self.status == "active"


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P)
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        computed = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P)
        return hmac.compare_digest(computed.hex(), digest)
    except (ValueError, TypeError):
        return False


DUMMY_HASH = hash_password("timing-equalizer")


def validate_signup(email: str, name: str, password: str) -> list[str]:
    errors = []
    if not EMAIL.fullmatch(email.strip()) or len(email) > MAX_FIELD_LENGTH:
        errors.append("invalid e-mail address")
    if not name.strip() or len(name) > MAX_FIELD_LENGTH:
        errors.append("name is required")
    if len(password) < MIN_PASSWORD_LENGTH:
        errors.append(Message("the password must have at least {count} characters", count=MIN_PASSWORD_LENGTH))
    return errors


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Users:
    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def _user(self, row) -> User | None:
        return User(row[0], row[1], row[2], row[3], row[4], bool(row[5]), row[6]) if row else None

    def create(self, email: str, name: str, password: str, role: str = "member", status: str = "pending") -> User:
        email = email.strip().lower()
        if self.by_email(email):
            raise ValueError("an account with this e-mail address already exists")
        with self.connection:
            cursor = self.connection.execute(
                "INSERT INTO users (email, name, password_hash, role, status, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (email, name.strip(), hash_password(password), role, status, _now()),
            )
        return self.by_id(cursor.lastrowid)

    def by_email(self, email: str) -> User | None:
        return self._user(self.connection.execute(f"SELECT {COLUMNS} FROM users WHERE email = ?", (email.strip().lower(),)).fetchone())

    def by_id(self, user_id: int) -> User | None:
        return self._user(self.connection.execute(f"SELECT {COLUMNS} FROM users WHERE id = ?", (user_id,)).fetchone())

    def all(self) -> list[User]:
        return [self._user(row) for row in self.connection.execute(f"SELECT {COLUMNS} FROM users ORDER BY status = 'pending' DESC, created_at")]

    def names(self) -> dict[int, str]:
        return {user.id: user.name for user in self.all()}

    def count_pending(self) -> int:
        return self.connection.execute("SELECT COUNT(*) FROM users WHERE status = 'pending'").fetchone()[0]

    def authenticate(self, email: str, password: str) -> User | None:
        row = self.connection.execute("SELECT password_hash FROM users WHERE email = ?", (email.strip().lower(),)).fetchone()
        if not verify_password(password, row[0] if row else DUMMY_HASH) or not row:
            return None
        return self.by_email(email)

    def set_status(self, user_id: int, status: str, actor_id: int | None = None) -> None:
        if status not in STATUSES:
            raise ValueError(f"unknown status {status}")
        with self.connection:
            self.connection.execute("UPDATE users SET status = ?, approved_by = COALESCE(?, approved_by) WHERE id = ?", (status, actor_id, user_id))
            if status != "active":
                self.connection.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))

    def set_see_all(self, user_id: int, see_all: bool) -> None:
        with self.connection:
            self.connection.execute("UPDATE users SET see_all = ? WHERE id = ?", (int(see_all), user_id))

    def open_session(self, user_id: int) -> str:
        token = secrets.token_urlsafe(32)
        expires = (datetime.now() + timedelta(days=SESSION_DAYS)).isoformat(timespec="seconds")
        with self.connection:
            self.connection.execute("DELETE FROM sessions WHERE expires_at < ?", (_now(),))
            self.connection.execute("INSERT INTO sessions VALUES (?, ?, ?, ?)", (_token_hash(token), user_id, secrets.token_urlsafe(16), expires))
        return token

    def session(self, token: str | None) -> tuple[User | None, str]:
        if not token:
            return None, ""
        row = self.connection.execute("SELECT user_id, csrf, expires_at FROM sessions WHERE token_hash = ?", (_token_hash(token),)).fetchone()
        if not row or row[2] < _now():
            return None, ""
        return self.by_id(row[0]), row[1]

    def close_session(self, token: str | None) -> None:
        if token:
            with self.connection:
                self.connection.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))
