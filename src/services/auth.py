# local user accounts for the admin/viewer split; passwords are salted and hashed
import hashlib
import hmac
import secrets
from contextlib import closing

from services import db
from utils.device import now_iso

# pbkdf2 work factor; high enough to slow brute force, fast enough for a desktop login
ITERATIONS = 200_000

SCHEMA = """
CREATE TABLE IF NOT EXISTS app_users (
    username TEXT PRIMARY KEY,
    salt TEXT NOT NULL,
    pwd_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'admin',
    created_at TEXT NOT NULL
);
"""


# opens a db connection and makes sure the users table exists
def connect():
    connection = db.connect()
    connection.executescript(SCHEMA)
    return connection


# returns the pbkdf2 hash of a password with the given salt, as hex
def hash_password(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), ITERATIONS).hex()


# True once at least one admin account exists (used to show the first-run setup)
def has_admin():
    with closing(connect()) as connection:
        return connection.execute("SELECT 1 FROM app_users WHERE role = 'admin' LIMIT 1").fetchone() is not None


# creates a user with a fresh random salt; raises if the username is taken
def create_user(username, password, role="admin"):
    username = username.strip()
    if not username or not password:
        raise ValueError("username and password are required")
    salt = secrets.token_hex(16)
    with closing(connect()) as connection, connection:
        connection.execute(
            "INSERT INTO app_users (username, salt, pwd_hash, role, created_at) VALUES (?, ?, ?, ?, ?)",
            (username, salt, hash_password(password, salt), role, now_iso()))


# returns the user's role when the password matches, otherwise None
def verify(username, password):
    with closing(connect()) as connection:
        row = connection.execute(
            "SELECT salt, pwd_hash, role FROM app_users WHERE username = ?", (username.strip(),)).fetchone()
    if row is None:
        return None
    # constant-time compare so a wrong password cannot be timed character by character
    if hmac.compare_digest(row["pwd_hash"], hash_password(password, row["salt"])):
        return row["role"]
    return None


# changes an existing user's password with a new salt
def set_password(username, password):
    salt = secrets.token_hex(16)
    with closing(connect()) as connection, connection:
        connection.execute("UPDATE app_users SET salt = ?, pwd_hash = ? WHERE username = ?",
                           (salt, hash_password(password, salt), username.strip()))
