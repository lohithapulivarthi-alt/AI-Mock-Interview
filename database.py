import datetime
import sqlite3

DB_NAME = "interview.db"


def create_db():
    with sqlite3.connect(DB_NAME) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS interview_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                role TEXT NOT NULL,
                score INTEGER NOT NULL,
                feedback TEXT,
                created_at TEXT
            )
            """
        )


def save_result(name: str, role: str, score: int, feedback: str = ""):
    timestamp = datetime.datetime.now().strftime("%d %b %Y, %I:%M %p")
    with sqlite3.connect(DB_NAME) as conn:
        conn.execute(
            """
            INSERT INTO interview_results (name, role, score, feedback, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (name, role, score, feedback, timestamp),
        )


def get_user_results(name: str):
    with sqlite3.connect(DB_NAME) as conn:
        cur = conn.execute(
            """
            SELECT role, score, feedback, created_at
            FROM interview_results
            WHERE name = ?
            ORDER BY id DESC
            """,
            (name,),
        )
        return cur.fetchall()