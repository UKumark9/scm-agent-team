"""
User accounts: registering, signing in and staying signed in. Nothing here knows about
HTTP.

Passwords are never stored, only a salted scrypt hash that is slow to guess from. The
same goes for sessions: the browser holds a random token, and the database only its
hash, so a copy of the database can't be used to sign in.
"""

import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import threading
import time
import uuid

SESSION_SECONDS = 14 * 24 * 60 * 60
MIN_PASSWORD, MAX_PASSWORD = 10, 128
MAX_FAILURES = 5  # wrong passwords per account and address...
FAILURE_WINDOW = 15 * 60  # ...in this many seconds

# scrypt's cost. These use 32 MB and a fraction of a second for each password.
COST = {"n": 2**15, "r": 8, "p": 3}
EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")

TABLES = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    salt BLOB NOT NULL,
    password_hash BLOB NOT NULL,
    created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires REAL NOT NULL
);
"""


class SignInFailed(Exception):
    """Wrong email or password. Never says which, so nobody can probe for accounts."""


class TooManyAttempts(Exception):
    """Too many wrong passwords. The message is safe to show."""


def _token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


class Accounts:
    def __init__(self, path):
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(TABLES)
        self.lock = threading.Lock()  # the connection is shared between threads
        self.hashing = threading.Semaphore(4)  # a flood can't use up the memory
        self.failures = {}  # (email, address): times of recent wrong passwords
        self.no_salt = os.urandom(16)

    def close(self):
        self.db.close()

    def _hash(self, password, salt):
        with self.hashing:
            return hashlib.scrypt(
                password.encode(), salt=salt, maxmem=64 * 1024 * 1024, **COST
            )

    def _run(self, sql, *values):
        with self.lock, self.db:
            return self.db.execute(sql, values).fetchall()

    # ── Registering and signing in ───────────────────────────────────────────

    def register(self, name, email, password):
        name, email = " ".join(name.split()), email.strip().lower()
        if not 1 <= len(name) <= 80:
            raise ValueError("Enter your name, up to 80 characters.")
        if len(email) > 254 or not EMAIL.fullmatch(email):
            raise ValueError("Enter a valid email address.")
        if not MIN_PASSWORD <= len(password) <= MAX_PASSWORD:
            raise ValueError(
                f"Use a password of {MIN_PASSWORD} to {MAX_PASSWORD} characters."
            )
        if password.lower() in (email, name.lower()):
            raise ValueError("Your password can't be your name or email address.")
        user = {"id": uuid.uuid4().hex, "name": name, "email": email}
        salt = os.urandom(16)
        hashed = self._hash(password, salt)
        try:
            self._run(
                "INSERT INTO users VALUES (?, ?, ?, ?, ?, ?)",
                *(user["id"], email, name, salt, hashed, time.time()),
            )
        except sqlite3.IntegrityError:
            raise ValueError(
                "That email address already has an account. Sign in instead."
            ) from None
        return user

    def sign_in(self, email, password, address=""):
        email = email.strip().lower()
        attempt = (email, address)
        self._count_attempt(attempt)
        rows = self._run(
            "SELECT id, name, salt, password_hash FROM users WHERE email = ?", email
        )
        user_id, name, salt, expected = rows[0] if rows else ("", "", self.no_salt, b"")
        # Hash even when there is no such user, so that the time taken doesn't tell.
        if not hmac.compare_digest(self._hash(password, salt), expected):
            raise SignInFailed
        with self.lock:
            self.failures.pop(attempt, None)
        return {"id": user_id, "name": name, "email": email}

    def _count_attempt(self, attempt):
        """Counted before checking, so parallel guesses can't slip past the limit."""
        now = time.time()
        with self.lock:
            self.failures = {
                key: recent
                for key, times in self.failures.items()
                if (recent := [t for t in times if now - t < FAILURE_WINDOW])
            }
            times = self.failures.setdefault(attempt, [])
            if len(times) >= MAX_FAILURES:
                raise TooManyAttempts("Too many attempts. Try again in 15 minutes.")
            times.append(now)

    # ── Sessions ─────────────────────────────────────────────────────────────

    def start_session(self, user_id):
        """Returns the secret token that the browser keeps in a cookie."""
        token, now = secrets.token_urlsafe(32), time.time()
        self._run("DELETE FROM sessions WHERE expires < ?", now)
        self._run(
            "INSERT INTO sessions VALUES (?, ?, ?)",
            *(_token_hash(token), user_id, now + SESSION_SECONDS),
        )
        return token

    def user(self, token):
        """Who this token belongs to, or None."""
        if not token:
            return None
        rows = self._run(
            "SELECT users.id, name, email FROM sessions JOIN users "
            "ON users.id = user_id WHERE token_hash = ? AND expires > ?",
            *(_token_hash(token), time.time()),
        )
        return (
            dict(zip(("id", "name", "email"), rows[0], strict=True)) if rows else None
        )

    def end_session(self, token):
        if token:
            self._run("DELETE FROM sessions WHERE token_hash = ?", _token_hash(token))
