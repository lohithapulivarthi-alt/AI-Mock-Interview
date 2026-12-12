import hashlib
import sqlite3

DB_NAME = "users.db"


def _hash_password(password: str) -> str:
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def create_user_table():
    with sqlite3.connect(DB_NAME) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password TEXT NOT NULL
            )
            """
        )


def add_user(username: str, password: str) -> tuple[bool, str]:
    username = username.strip()
    if not username or not password:
        return False, "Username and password cannot be empty."
    try:
        with sqlite3.connect(DB_NAME) as conn:
            conn.execute(
                "INSERT INTO users(username, password) VALUES(?, ?)",
                (username, _hash_password(password)),
            )
        return True, "Account created! Please login now."
    except sqlite3.IntegrityError:
        return False, "Username already exists. Try another one."


def login_user(username: str, password: str):
    with sqlite3.connect(DB_NAME) as conn:
        cur = conn.execute(
            "SELECT id, username FROM users WHERE username=? AND password=?",
            (username.strip(), _hash_password(password)),
        )
        return cur.fetchone()