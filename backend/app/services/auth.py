"""Email + password accounts, with nothing but Python's standard library.

* Passwords are hashed with scrypt (a deliberately slow, memory-hard function) and a random salt per user; the password
  itself is never stored or logged. Checking uses a constant-time comparison.
* A login returns a random token (32 bytes). Only its SHA-256 hash is stored, so a copy of the database cannot be used
  to log in. Tokens expire after `SESSION_DAYS` and are deleted on logout.
"""

import base64
import hashlib
import hmac
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone

from app.storage.database import Database, now

SESSION_DAYS = 30
MAX_FAILED_LOGINS = 5  # per email, within FAILED_LOGIN_WINDOW seconds; then sign-in is refused until the oldest failure ages out
FAILED_LOGIN_WINDOW = 15 * 60
MIN_PASSWORD_CHARS = 8
_SCRYPT = {"n": 2**14, "r": 8, "p": 1}  # about 16 MB and tens of milliseconds per hash: slow for attackers, fine for logins


class AuthError(Exception):
    """A registration or login problem. `message` is safe to show (it never says which part of a login was wrong)."""

    def __init__(self, message: str, status: int) -> None:
        super().__init__(message)
        self.message, self.status = message, status


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT)
    encode = lambda b: base64.b64encode(b).decode()  # noqa: E731
    return f"scrypt${_SCRYPT['n']}${_SCRYPT['r']}${_SCRYPT['p']}${encode(salt)}${encode(digest)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, digest = stored.split("$")
        expected = base64.b64decode(digest)
        actual = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p), dklen=len(expected))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


_DUMMY: list[str] = []


def _dummy_hash() -> str:
    if not _DUMMY:
        _DUMMY.append(hash_password(secrets.token_urlsafe(16)))
    return _DUMMY[0]


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _normal_email(email: str) -> str:
    email = email.strip().lower()
    local, _, domain = email.partition("@")
    if not local or "." not in domain or len(email) > 254 or any(c.isspace() for c in email):
        raise AuthError("Please enter a valid email address.", 422)
    return email


class AuthService:
    def __init__(self, db: Database) -> None:
        self.db = db
        # Recent failed sign-ins per email, kept in memory (one server process; forgotten on restart).
        self._failures: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def _recent_failures(self, email: str) -> list[float]:
        cutoff = time.monotonic() - FAILED_LOGIN_WINDOW
        with self._lock:
            recent = [t for t in self._failures.get(email, []) if t > cutoff]
            self._failures[email] = recent
            return recent

    def _record_failure(self, email: str) -> None:
        with self._lock:
            self._failures.setdefault(email, []).append(time.monotonic())

    def register(self, email: str, password: str) -> tuple[dict, str]:
        email = _normal_email(email)
        if len(password) < MIN_PASSWORD_CHARS:
            raise AuthError(f"The password must have at least {MIN_PASSWORD_CHARS} characters.", 422)
        with self.db.connect() as conn:
            if conn.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
                raise AuthError("An account with this email already exists.", 409)
            cur = conn.execute("INSERT INTO users (email, password_hash, created_at) VALUES (?, ?, ?)", (email, hash_password(password), now()))
            user_id = cur.lastrowid
        return {"id": user_id, "email": email}, self._new_session(user_id)

    def login(self, email: str, password: str) -> tuple[dict, str]:
        try:
            email = _normal_email(email)
        except AuthError:
            raise AuthError("Wrong email or password.", 401) from None
        if len(self._recent_failures(email)) >= MAX_FAILED_LOGINS:
            raise AuthError("Too many failed sign-in attempts for this email. Please wait 15 minutes and try again.", 429)
        with self.db.connect() as conn:
            row = conn.execute("SELECT id, email, password_hash FROM users WHERE email = ?", (email,)).fetchone()
        # The same message (and a hash computed either way) whether the email or the password was wrong.
        if row is None:
            verify_password(password, _dummy_hash())  # one scrypt either way, so timing does not reveal which emails exist
            self._record_failure(email)
            raise AuthError("Wrong email or password.", 401)
        if not verify_password(password, row["password_hash"]):
            self._record_failure(email)
            raise AuthError("Wrong email or password.", 401)
        with self._lock:
            self._failures.pop(email, None)  # a successful sign-in clears the count
        return {"id": row["id"], "email": row["email"]}, self._new_session(row["id"])

    def _new_session(self, user_id: int) -> str:
        token = secrets.token_urlsafe(32)
        expires = (datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)).isoformat(timespec="seconds")
        with self.db.connect() as conn:
            conn.execute("INSERT INTO sessions (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                         (_token_hash(token), user_id, now(), expires))
        return token

    def user_for_token(self, token: str) -> dict | None:
        with self.db.connect() as conn:
            row = conn.execute("SELECT u.id, u.email, s.expires_at FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token_hash = ?",
                               (_token_hash(token),)).fetchone()
            if row is None:
                return None
            if row["expires_at"] < now():
                conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))
                return None
        return {"id": row["id"], "email": row["email"]}

    def _check_password(self, user_id: int, password: str) -> None:
        with self.db.connect() as conn:
            row = conn.execute("SELECT password_hash FROM users WHERE id = ?", (user_id,)).fetchone()
        if row is None or not verify_password(password, row["password_hash"]):
            raise AuthError("The current password is not correct.", 403)

    def change_password(self, user_id: int, token: str, current: str, new: str) -> None:
        """Needs the current password; signs out every OTHER session (this one stays signed in)."""
        self._check_password(user_id, current)
        if len(new) < MIN_PASSWORD_CHARS:
            raise AuthError(f"The password must have at least {MIN_PASSWORD_CHARS} characters.", 422)
        with self.db.connect() as conn:
            conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(new), user_id))
            conn.execute("DELETE FROM sessions WHERE user_id = ? AND token_hash != ?", (user_id, _token_hash(token)))

    def delete_account(self, user_id: int, password: str) -> None:
        """Needs the password. Removes the user and, through the database's cascades, everything they own."""
        self._check_password(user_id, password)
        with self.db.connect() as conn:
            conn.execute("DELETE FROM users WHERE id = ?", (user_id,))

    def logout(self, token: str) -> None:
        with self.db.connect() as conn:
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))
