import html
import io
import json
import re
import sqlite3
import urllib.error
import urllib.request
from urllib.parse import quote

import pandas as pd
import streamlit as st
from database import create_db, get_user_results, save_result
from users import add_user, create_user_table, login_user

try:
    from ai_interviewer import (
        INTERVIEW_BANK as BASE_INTERVIEW_BANK,
        LANG_CODES as BASE_LANG_CODES,
        SPEECH_LOCALES as BASE_SPEECH_LOCALES,
        evaluate_answer,
        get_assistant_reply,
        speech_to_text,
        text_to_speech,
        translate_text,
    )
except Exception:
    BASE_INTERVIEW_BANK = {}
    BASE_LANG_CODES = {}
    BASE_SPEECH_LOCALES = {}

    def evaluate_answer(answer: str, keywords: list[str]) -> tuple[int, str]:
        ans_low = (answer or "").lower().strip()
        if not ans_low:
            return 0, "Please type or record an answer."
        hits = [k for k in keywords if k.lower() in ans_low]
        score = min(
            100,
            int((len(hits) / max(1, len(keywords))) * 80)
            + (20 if len(ans_low.split()) >= 8 else 0),
        )
        return score, f"Matched {len(hits)}/{len(keywords)} key concepts."

    def get_assistant_reply(question: str, lang_code: str = "en") -> str:
        return (
            f"Structured answer for '{question}': define the concept, explain how it works, "
            "and share a clear practical example."
        )

    def speech_to_text(audio_bytes: bytes, locale: str = "en-US") -> str:
        return ""

    def text_to_speech(text: str, lang_code: str = "en"):
        return None

    def translate_text(text: str, target_lang: str = "en") -> str:
        return text


st.set_page_config(
    page_title="AI Mock Interview & Resume Studio",
    page_icon="🎯",
    layout="wide",
    initial_sidebar_state="expanded",
)

BACKEND_URL = "http://127.0.0.1:5000"

LANG_CODES: dict[str, str] = {
    "English": "en",
    "Telugu": "te",
    "Hindi": "hi",
    "Tamil": "ta",
    "Kannada": "kn",
    "Malayalam": "ml",
    "Spanish": "es",
    "French": "fr",
    **BASE_LANG_CODES,
}

SPEECH_LOCALES: dict[str, str] = {
    "English": "en-US",
    "Telugu": "te-IN",
    "Hindi": "hi-IN",
    "Tamil": "ta-IN",
    "Kannada": "kn-IN",
    "Malayalam": "ml-IN",
    "Spanish": "es-ES",
    "French": "fr-FR",
    **BASE_SPEECH_LOCALES,
}

EXTRA_ROLES: dict[str, list[tuple[str, list[str]]]] = {
    "Python Developer": [
        (
            "What is the difference between a Python list and a tuple, and when do you use each?",
            ["mutable", "immutable", "tuple", "list", "performance"],
        ),
        (
            "How do decorators and generators work in Python?",
            ["decorator", "generator", "yield", "function", "memory"],
        ),
        (
            "Explain the Global Interpreter Lock (GIL) and how to handle CPU-bound vs I/O-bound tasks.",
            ["gil", "thread", "multiprocessing", "asyncio", "cpu"],
        ),
    ],
    "Frontend Developer": [
        (
            "Explain the Virtual DOM in React and how reconciliation improves performance.",
            ["virtual dom", "diffing", "reconciliation", "render", "state"],
        ),
        (
            "What is the difference between CSS Flexbox and CSS Grid?",
            ["flexbox", "grid", "row", "column", "layout"],
        ),
        (
            "How do useEffect and custom hooks work in React?",
            ["useeffect", "hook", "dependency", "lifecycle", "reusable"],
        ),
    ],
    "Data Analyst": [
        (
            "What is the difference between WHERE and HAVING in SQL?",
            ["where", "having", "group by", "aggregate", "filter"],
        ),
        (
            "How do you handle missing values and outliers before building a report or model?",
            ["missing", "null", "impute", "outlier", "clean"],
        ),
        (
            "Explain INNER JOIN vs LEFT JOIN with a business data example.",
            ["inner join", "left join", "matching", "null", "table"],
        ),
    ],
    "HR & Behavioral": [
        (
            "Tell me about yourself and why you are a strong fit for this role.",
            ["experience", "skills", "project", "goal", "value"],
        ),
        (
            "Describe a challenging project or deadline and how you resolved it.",
            ["challenge", "action", "result", "team", "solution"],
        ),
        (
            "What are your biggest strengths and one area you are actively improving?",
            ["strength", "improve", "learning", "feedback", "growth"],
        ),
    ],
}

INTERVIEW_BANK: dict[str, list[tuple[str, list[str]]]] = {
    **BASE_INTERVIEW_BANK,
    **EXTRA_ROLES,
}

KNOWN_SKILLS: list[str] = [
    "Python",
    "JavaScript",
    "TypeScript",
    "React",
    "Next.js",
    "HTML",
    "CSS",
    "SQL",
    "PostgreSQL",
    "MySQL",
    "MongoDB",
    "FastAPI",
    "Flask",
    "Django",
    "Node.js",
    "Pandas",
    "NumPy",
    "Power BI",
    "Tableau",
    "Excel",
    "Machine Learning",
    "Deep Learning",
    "Docker",
    "Git",
    "AWS",
]

ROLE_TARGET_KEYWORDS: dict[str, list[str]] = {
    "Python Developer": [
        "Python",
        "FastAPI",
        "Django",
        "Flask",
        "SQL",
        "REST API",
        "Git",
        "OOP",
        "Unit Testing",
        "Docker",
    ],
    "Frontend Developer": [
        "HTML",
        "CSS",
        "JavaScript",
        "TypeScript",
        "React",
        "Responsive Design",
        "Git",
        "REST API",
        "Performance",
        "Accessibility",
    ],
    "Data Analyst": [
        "SQL",
        "Python",
        "Pandas",
        "Excel",
        "Power BI",
        "Tableau",
        "Data Cleaning",
        "Statistics",
        "Dashboard",
        "Visualization",
    ],
    "HR & Behavioral": [
        "Communication",
        "Teamwork",
        "Problem Solving",
        "Leadership",
        "Project",
        "Time Management",
        "Adaptability",
        "Stakeholder",
    ],
}


@st.cache_resource
def init_databases():
    create_user_table()
    create_db()


init_databases()


def _local_resume_text(payload: dict) -> str:
    lines: list[str] = []
    name_clean = (payload.get("full_name") or "Candidate Name").strip().upper()
    role = (payload.get("target_role") or "").strip()
    lines.append(name_clean)
    if role:
        lines.append(f"Target Role: {role}")

    contact = [
        str(x).strip()
        for x in [
            payload.get("email", ""),
            payload.get("phone", ""),
            payload.get("location", ""),
            payload.get("links", ""),
        ]
        if str(x).strip()
    ]
    if contact:
        lines.append(" | ".join(contact))
    lines.append("=" * 60)

    if (payload.get("summary") or "").strip():
        lines.append("\nSUMMARY")
        lines.append("-" * 60)
        lines.append(payload["summary"].strip())

    if (payload.get("skills") or "").strip():
        lines.append("\nSKILLS")
        lines.append("-" * 60)
        lines.append(payload["skills"].strip())

    for heading, key in [
        ("PROJECTS", "projects"),
        ("EXPERIENCE", "experience"),
        ("EDUCATION", "education"),
        ("CERTIFICATIONS", "certifications"),
    ]:
        raw_val = (payload.get(key) or "").strip()
        if raw_val:
            lines.append(f"\n{heading}")
            lines.append("-" * 60)
            for row in raw_val.splitlines():
                clean = row.strip().lstrip("-*•").strip()
                if clean:
                    lines.append(f"• {clean}")

    return "\n".join(lines)


def build_resume_html(resume_text: str, title: str = "ATS Resume") -> str:
    escaped = html.escape(resume_text or "")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>{html.escape(title)}</title>
<style>
  body {{ font-family: Arial, Helvetica, sans-serif; margin: 36px; color: #111827; line-height: 1.5; }}
  pre {{ white-space: pre-wrap; font-family: Arial, Helvetica, sans-serif; font-size: 14px; }}
</style>
</head>
<body>
<pre>{escaped}</pre>
</body>
</html>"""


def build_resume_pdf_bytes(resume_text: str) -> bytes | None:
    try:
        from fpdf import FPDF

        pdf = FPDF()
        pdf.set_auto_page_break(auto=True, margin=12)
        pdf.add_page()
        pdf.set_font("Helvetica", size=10)
        for line in (resume_text or "").splitlines():
            safe_line = line.encode("latin-1", errors="replace").decode("latin-1")
            pdf.multi_cell(0, 5.5, safe_line)
        out = pdf.output()
        if isinstance(out, (bytes, bytearray)):
            return bytes(out)
        return str(out).encode("latin-1", errors="replace")
    except Exception:
        return None


def extract_pdf_text(uploaded_file) -> str:
    raw_bytes = uploaded_file.getvalue()
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(raw_bytes))
        pages = [page.extract_text() or "" for page in reader.pages]
        text = "\n".join(pages).strip()
        if text:
            return text
    except Exception:
        pass

    try:
        import fitz

        doc = fitz.open(stream=raw_bytes, filetype="pdf")
        pages = [page.get_text() or "" for page in doc]
        text = "\n".join(pages).strip()
        if text:
            return text
    except Exception:
        pass

    return ""


def _local_resume_questions(resume_text: str, role: str) -> tuple[list[str], list[tuple[str, list[str]]]]:
    skills = [
        sk
        for sk in KNOWN_SKILLS
        if re.search(r"(?<!\w)" + re.escape(sk.lower()) + r"(?!\w)", (resume_text or "").lower())
    ][:6]
    if not skills:
        skills = ["Projects", "Problem Solving", "Teamwork"]

    q_bank: list[tuple[str, list[str]]] = []
    for sk in skills[:3]:
        q_bank.append(
            (
                f"Your resume highlights {sk}. Walk me through a project where you used {sk} and explain how you solved a key problem.",
                [sk.lower(), "project", "problem", "solution", "result"],
            )
        )
    q_bank.append(
        (
            f"How do your experience with {', '.join(skills[:2])} and your project work align with the {role} role?",
            [s.lower() for s in skills[:3]] + ["role", "experience"],
        )
    )
    return skills, q_bank


def _local_ats_check(resume_text: str, role: str, job_description: str = "") -> dict:
    clean_res = (resume_text or "").strip()
    target_kws = ROLE_TARGET_KEYWORDS.get(role, ROLE_TARGET_KEYWORDS["Python Developer"])
    if job_description.strip():
        extra = [
            sk
            for sk in KNOWN_SKILLS
            if re.search(r"(?<!\w)" + re.escape(sk.lower()) + r"(?!\w)", job_description.lower())
            and sk not in target_kws
        ]
        target_kws = (target_kws + extra)[:14]

    if not clean_res:
        return {
            "ats_score": 0,
            "matched_keywords": [],
            "missing_keywords": target_kws[:8],
            "suggestions": [
                "Enter or upload your resume text to calculate your ATS score."
            ],
            "evaluator": "fallback",
        }

    low = clean_res.lower()
    matched = [
        k for k in target_kws if re.search(r"(?<!\w)" + re.escape(k.lower()) + r"(?!\w)", low)
    ]
    missing = [k for k in target_kws if k not in matched]
    score = (
        min(100, int(round((len(matched) / max(1, len(target_kws))) * 75)) + 25)
        if matched
        else 20
    )

    suggestions: list[str] = []
    if missing:
        suggestions.append(f"Add missing keywords where applicable: {', '.join(missing[:5])}.")
    if not re.search(r"\b\d+%|\b\d+\s*(?:years?|yrs?|x)\b", low):
        suggestions.append("Include numbers or metrics (e.g., accuracy %, time saved, project count).")
    if not suggestions:
        suggestions.append("Good keyword alignment! Keep bullet points concise and action-oriented.")

    return {
        "ats_score": score,
        "matched_keywords": matched,
        "missing_keywords": missing[:8],
        "suggestions": suggestions,
        "evaluator": "fallback",
    }


def safe_translate(text: str, lang_code: str) -> str:
    if not text or not lang_code or lang_code.lower() in ("en", "english"):
        return text
    try:
        out = translate_text(text, lang_code)
        return out if out else text
    except Exception:
        return text


def _post_json(url: str, payload: dict, timeout: float = 4.0) -> dict | None:
    try:
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if 200 <= resp.status < 300:
                return json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError, Exception):
        return None
    return None


def _get_json(url: str, timeout: float = 3.0) -> dict | None:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            if 200 <= resp.status < 300:
                return json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError, Exception):
        return None
    return None


def is_backend_online() -> bool:
    try:
        with urllib.request.urlopen(f"{BACKEND_URL}/api/health", timeout=1.5) as resp:
            return resp.status == 200
    except Exception:
        return False


def build_resume_via_backend(payload: dict) -> tuple[str, str]:
    res = _post_json(f"{BACKEND_URL}/api/build-resume", payload, timeout=20.0)
    if res and str(res.get("resume_text") or "").strip():
        return str(res["resume_text"]).strip(), str(res.get("generator") or "backend")
    return _local_resume_text(payload), "fallback"


def check_ats_via_backend(
    resume_text: str, role: str, job_description: str, language: str, lang_code: str
) -> dict:
    res = _post_json(
        f"{BACKEND_URL}/api/ats-check",
        {
            "resume_text": resume_text[:4500],
            "role": role,
            "job_description": job_description[:2000],
            "language": language,
            "lang_code": lang_code,
        },
        timeout=20.0,
    )
    if res and "ats_score" in res:
        return {
            "ats_score": max(0, min(100, int(res.get("ats_score", 0)))),
            "matched_keywords": list(res.get("matched_keywords") or []),
            "missing_keywords": list(res.get("missing_keywords") or []),
            "suggestions": list(res.get("suggestions") or []),
            "evaluator": str(res.get("evaluator") or "backend"),
        }
    return _local_ats_check(resume_text, role, job_description)


def generate_resume_questions_via_backend(
    resume_text: str, role: str
) -> tuple[list[str], list[tuple[str, list[str]]]]:
    res = _post_json(
        f"{BACKEND_URL}/api/resume-questions",
        {"resume_text": resume_text[:4000], "role": role},
        timeout=18.0,
    )
    if res and isinstance(res.get("questions"), list) and res["questions"]:
        skills = [str(s) for s in (res.get("detected_skills") or []) if str(s).strip()]
        parsed_q: list[tuple[str, list[str]]] = []
        for item in res["questions"]:
            q_str = str(item.get("question") or "").strip()
            kw_list = [str(k).strip() for k in (item.get("keywords") or []) if str(k).strip()]
            if q_str:
                parsed_q.append((q_str, kw_list or ["concept", "example"]))
        if parsed_q:
            return skills, parsed_q
    return _local_resume_questions(resume_text, role)


def _fallback_correct_answer(question_text: str, keywords: list[str], role: str) -> str:
    clean_kw = [kw.strip() for kw in keywords if kw and kw.strip()]
    if clean_kw:
        return (
            f"For a strong {role} answer to '{question_text}', mention key points like "
            f"{', '.join(clean_kw)} and give a clear practical example."
        )
    return f"For '{question_text}', explain the core concept clearly with a practical example."


def evaluate_via_backend(
    role: str,
    q_index: int,
    question_text: str,
    answer: str,
    keywords: list[str],
    language: str,
    lang_code: str,
) -> dict:
    res = _post_json(
        f"{BACKEND_URL}/api/evaluate",
        {
            "role": role,
            "question_index": q_index,
            "answer": answer,
            "language": language,
            "lang_code": lang_code,
        },
        timeout=18.0,
    )
    if res and "score" in res and "feedback" in res:
        score_val = max(0, min(100, int(res["score"])))
        is_correct_val = bool(res.get("is_correct", score_val >= 60))
        status_en = "Correct" if is_correct_val else "Wrong / Needs Improvement"
        status_val = str(res.get("status") or safe_translate(status_en, lang_code))
        correct_ans_val = str(
            res.get("correct_answer")
            or safe_translate(_fallback_correct_answer(question_text, keywords, role), lang_code)
        )
        return {
            "score": score_val,
            "is_correct": is_correct_val,
            "status": status_val,
            "feedback": str(res["feedback"]),
            "correct_answer": correct_ans_val,
            "evaluator": str(res.get("evaluator") or "backend"),
        }

    score_val, feedback_val = evaluate_answer(answer, keywords)
    score_int = max(0, min(100, int(score_val)))
    is_correct_val = score_int >= 60
    status_en = "Correct" if is_correct_val else "Wrong / Needs Improvement"
    return {
        "score": score_int,
        "is_correct": is_correct_val,
        "status": safe_translate(status_en, lang_code),
        "feedback": safe_translate(str(feedback_val), lang_code),
        "correct_answer": safe_translate(
            _fallback_correct_answer(question_text, keywords, role), lang_code
        ),
        "evaluator": "fallback",
    }


def assistant_via_backend(question: str, language: str, lang_code: str) -> str:
    res = _post_json(
        f"{BACKEND_URL}/api/assistant",
        {"question": question, "language": language, "lang_code": lang_code},
        timeout=20.0,
    )
    if res:
        text = res.get("reply") or res.get("answer")
        if text:
            return str(text)
    raw = get_assistant_reply(question, lang_code)
    return safe_translate(raw, lang_code)


def save_result_via_backend(username: str, role: str, score: int, feedback: str) -> None:
    res = _post_json(
        f"{BACKEND_URL}/api/results",
        {"username": username, "role": role, "score": score, "feedback": feedback},
    )
    if not res or res.get("status") != "saved":
        save_result(username, role, score, feedback)


def fetch_results_via_backend(username: str) -> list[tuple]:
    res = _get_json(f"{BACKEND_URL}/api/results/{quote(username)}")
    if res and isinstance(res.get("results"), list):
        return [
            (
                item.get("role", ""),
                item.get("score", 0),
                item.get("feedback", ""),
                item.get("date", ""),
            )
            for item in res["results"]
        ]
    return get_user_results(username)


def clear_results_via_backend(username: str) -> None:
    try:
        req = urllib.request.Request(
            f"{BACKEND_URL}/api/results/{quote(username)}",
            method="DELETE",
        )
        with urllib.request.urlopen(req, timeout=4.0):
            pass
    except Exception:
        pass

    try:
        from database import clear_user_results  # type: ignore

        clear_user_results(username)
    except Exception:
        conn = sqlite3.connect("interview.db")
        try:
            conn.execute("DELETE FROM results WHERE username = ?", (username,))
            conn.commit()
        finally:
            conn.close()


# ---------------- ROYAL INDIGO & CORAL ATTRACTIVE CSS ----------------
st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Outfit:wght@400;500;600;700;800&display=swap');

    html, body, .stApp {
        font-family: 'Outfit', sans-serif;
        background: linear-gradient(155deg, #13112b 0%, #1a173d 45%, #111827 100%);
        color: #f8fafc;
    }

    section[data-testid="stSidebar"] {
        background: linear-gradient(180deg, #181536 0%, #0f1224 100%);
        border-right: 1px solid rgba(251, 113, 133, 0.24);
    }

    .studio-banner {
        position: relative;
        background: linear-gradient(125deg, #4f46e5 0%, #7c3aed 48%, #ec4899 100%);
        border: 1px solid rgba(255, 255, 255, 0.28);
        padding: 1.8rem 2.15rem;
        border-radius: 22px;
        margin-bottom: 1.35rem;
        box-shadow: 0 18px 42px rgba(124, 58, 237, 0.32);
    }
    .studio-banner h1 {
        margin: 0;
        font-size: 2.08rem;
        font-weight: 800;
        color: #ffffff;
        letter-spacing: -0.02em;
    }
    .studio-banner p {
        margin: 0.45rem 0 0;
        color: #fdf2f8;
        font-size: 1.02rem;
        opacity: 0.96;
    }
    .badge-strip {
        display: flex;
        flex-wrap: wrap;
        gap: 0.55rem;
        margin-top: 1rem;
    }
    .badge-pill {
        background: rgba(17, 24, 39, 0.35);
        backdrop-filter: blur(8px);
        border: 1px solid rgba(255, 255, 255, 0.34);
        color: #ffffff;
        padding: 0.32rem 0.88rem;
        border-radius: 999px;
        font-size: 0.8rem;
        font-weight: 600;
    }

    div[data-testid="stMetric"] {
        background: linear-gradient(145deg, rgba(35, 31, 78, 0.88), rgba(20, 24, 48, 0.92));
        border: 1px solid rgba(167, 139, 250, 0.28);
        padding: 1rem 1.2rem;
        border-radius: 16px;
        box-shadow: 0 10px 24px rgba(0, 0, 0, 0.3);
        transition: transform 0.2s ease, border-color 0.2s ease;
    }
    div[data-testid="stMetric"]:hover {
        transform: translateY(-2px);
        border-color: #fb7185;
    }

    .stButton > button[kind="primary"],
    .stFormSubmitButton > button[kind="primary"] {
        background: linear-gradient(135deg, #f97316 0%, #ec4899 100%) !important;
        color: #ffffff !important;
        font-weight: 700 !important;
        border: none !important;
        border-radius: 12px !important;
        padding: 0.58rem 1.15rem !important;
        box-shadow: 0 8px 22px rgba(236, 72, 153, 0.34) !important;
        transition: all 0.2s ease !important;
    }
    .stButton > button[kind="primary"]:hover,
    .stFormSubmitButton > button[kind="primary"]:hover {
        filter: brightness(1.08);
        transform: translateY(-1px);
    }

    .stButton > button:not([kind="primary"]),
    .stDownloadButton > button {
        background: rgba(35, 31, 78, 0.82) !important;
        color: #f1f5f9 !important;
        border: 1px solid rgba(167, 139, 250, 0.34) !important;
        border-radius: 12px !important;
        font-weight: 600 !important;
        transition: all 0.2s ease !important;
    }
    .stButton > button:not([kind="primary"]):hover,
    .stDownloadButton > button:hover {
        border-color: #fb7185 !important;
        color: #ffffff !important;
        background: rgba(55, 42, 104, 0.95) !important;
    }

    .stTabs [data-baseweb="tab-list"] {
        gap: 0.5rem;
        background: rgba(20, 24, 48, 0.8);
        padding: 0.42rem;
        border-radius: 14px;
        border: 1px solid rgba(167, 139, 250, 0.22);
    }
    .stTabs [data-baseweb="tab"] {
        border-radius: 10px;
        padding: 0.5rem 1rem;
        font-weight: 600;
    }
    .stTabs [aria-selected="true"] {
        background: linear-gradient(135deg, rgba(249, 115, 22, 0.24), rgba(236, 72, 153, 0.28)) !important;
        color: #fda4af !important;
    }

    div[data-testid="stVerticalBlockBorderWrapper"] {
        border-radius: 16px !important;
        border-color: rgba(167, 139, 250, 0.25) !important;
        background: rgba(23, 22, 54, 0.72) !important;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# Session Defaults
for key, default in {
    "logged_in": False,
    "username": "",
    "q_index": 0,
    "current_role": list(INTERVIEW_BANK.keys())[0],
    "interview_answers": [],
    "latest_eval": None,
    "custom_questions": None,
    "resume_skills": [],
    "built_resume_text": "",
    "resume_generator": "fallback",
    "ats_result": None,
    "chat_history": [],
    "last_audio_hash": None,
}.items():
    if key not in st.session_state:
        st.session_state[key] = default

# ---------------- LOGIN / SIGNUP SCREEN ----------------
if not st.session_state.logged_in:
    st.markdown(
        """
        <div class="studio-banner">
            <h1>🎯 AI Mock Interview & Resume Studio</h1>
            <p>Mock interviews, AI resume builder, ATS score checker, and multilingual mentor in 8 languages.</p>
            <div class="badge-strip">
                <span class="badge-pill">🌐 8 Languages</span>
                <span class="badge-pill">📄 AI Resume Builder + ATS</span>
                <span class="badge-pill">⚡ FastAPI + SQLite</span>
                <span class="badge-pill">📊 TXT & CSV Reports</span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    _, col_c, _ = st.columns([1, 1.35, 1])
    with col_c:
        tab_login, tab_signup = st.tabs(["🔐 Sign In", "📝 Create Account"])
        with tab_login:
            with st.form("login_form"):
                u_name = st.text_input("Username")
                u_pass = st.text_input("Password", type="password")
                if st.form_submit_button("Sign In", use_container_width=True, type="primary"):
                    user = login_user(u_name, u_pass)
                    if user:
                        st.session_state.logged_in = True
                        st.session_state.username = user[1]
                        st.rerun()
                    else:
                        st.error("Invalid username or password.")

        with tab_signup:
            with st.form("signup_form"):
                new_user = st.text_input("Choose Username")
                new_pass = st.text_input("Choose Password", type="password")
                if st.form_submit_button("Create Account", use_container_width=True):
                    ok, msg = add_user(new_user, new_pass)
                    if ok:
                        st.success(msg)
                    else:
                        st.error(msg)
    st.stop()

# ---------------- SIDEBAR CONTROLS ----------------
with st.sidebar:
    st.markdown(f"### 👤 {st.session_state.username}")
    if is_backend_online():
        st.success("🟢 Backend API: Connected (:5000)")
    else:
        st.warning("🟡 Backend API: Offline (Local Fallback)")

    selected_lang = st.selectbox("🌐 Output Language", list(LANG_CODES.keys()))
    lang_code = LANG_CODES[selected_lang]
    voice_enabled = st.toggle("🔊 Voice Audio Playback", value=False)

    st.caption(f"Locale: `{lang_code}` • {len(INTERVIEW_BANK)} Roles Available")
    st.divider()

    if st.button("🚪 Sign Out", use_container_width=True):
        st.session_state.logged_in = False
        st.session_state.username = ""
        st.rerun()

# ---------------- MAIN HEADER ----------------
st.markdown(
    f"""
    <div class="studio-banner">
        <h1>🎯 AI Mock Interview & Resume Studio</h1>
        <p>Role & Resume Interviews • AI Resume Builder • ATS Score Checker • Multilingual Mentor</p>
        <div class="badge-strip">
            <span class="badge-pill">👤 {st.session_state.username}</span>
            <span class="badge-pill">🌐 {selected_lang} ({lang_code})</span>
            <span class="badge-pill">🎯 {len(INTERVIEW_BANK)} Roles</span>
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

tab1, tab2, tab3, tab4 = st.tabs(
    [
        "🎤 Mock Interview",
        "📄 Resume Builder & ATS",
        "📊 Results & Analytics",
        "🤖 Multilingual Assistant",
    ]
)

# ================= TAB 1: MOCK INTERVIEW =================
with tab1:
    c1, c2 = st.columns([2.2, 1])
    with c1:
        role = st.selectbox("Target Interview Track", list(INTERVIEW_BANK.keys()))
    with c2:
        st.write("")
        st.write("")
        if st.button("🔄 Reset Session", use_container_width=True):
            st.session_state.q_index = 0
            st.session_state.interview_answers = []
            st.session_state.latest_eval = None
            st.session_state.current_role = role
            st.rerun()

    if role != st.session_state.current_role:
        st.session_state.current_role = role
        st.session_state.q_index = 0
        st.session_state.interview_answers = []
        st.session_state.latest_eval = None
        st.session_state.custom_questions = None
        st.session_state.resume_skills = []

    with st.expander("📄 Resume PDF Custom Questions (Optional)"):
        uploaded_resume = st.file_uploader("Upload your Resume (PDF)", type=["pdf"])
        r_col1, r_col2 = st.columns([1.5, 1])
        with r_col1:
            if st.button("✨ Generate Resume Questions", use_container_width=True):
                if uploaded_resume is None:
                    st.warning("Please upload a PDF resume first.")
                else:
                    extracted = extract_pdf_text(uploaded_resume)
                    if not extracted:
                        st.warning(
                            "Could not read PDF text (install `pypdf` or use a text-based PDF). Using role questions."
                        )
                    else:
                        skills_found, custom_q = generate_resume_questions_via_backend(extracted, role)
                        st.session_state.custom_questions = custom_q
                        st.session_state.resume_skills = skills_found
                        st.session_state.q_index = 0
                        st.session_state.interview_answers = []
                        st.session_state.latest_eval = None
                        st.rerun()
        with r_col2:
            if st.session_state.custom_questions is not None:
                if st.button("↩️ Use Standard Role Questions", use_container_width=True):
                    st.session_state.custom_questions = None
                    st.session_state.resume_skills = []
                    st.session_state.q_index = 0
                    st.session_state.interview_answers = []
                    st.session_state.latest_eval = None
                    st.rerun()

        if st.session_state.resume_skills:
            st.success(f"Detected Resume Skills: **{', '.join(st.session_state.resume_skills)}**")

    questions = (
        st.session_state.custom_questions
        if st.session_state.custom_questions
        else INTERVIEW_BANK[role]
    )
    total_q = len(questions)
    idx = st.session_state.q_index

    st.progress(min(idx / total_q, 1.0), text=f"Question Progress: {min(idx, total_q)} / {total_q}")

    if idx < total_q:
        raw_q, keywords = questions[idx]
        display_q = safe_translate(raw_q, lang_code)

        with st.container(border=True):
            mode_badge = "Resume Custom" if st.session_state.custom_questions else role
            st.caption(f"{mode_badge} • Question {idx + 1} of {total_q}")
            st.markdown(f"### {display_q}")
            if voice_enabled:
                q_audio = text_to_speech(display_q, lang_code)
                if q_audio:
                    st.audio(q_audio, format="audio/mp3")

        ans_text = st.text_area("Write your answer:", key=f"ans_{idx}", height=125)
        voice_ans = st.audio_input("Or record your answer via microphone:", key=f"mic_{idx}")

        if st.button("✅ Submit Answer", type="primary"):
            final_answer = ans_text.strip()
            if not final_answer and voice_ans is not None:
                final_answer = speech_to_text(
                    voice_ans.getvalue(), SPEECH_LOCALES.get(selected_lang, "en-US")
                )

            if not final_answer:
                st.warning("Please type or record an answer before submitting.")
            else:
                eval_data = evaluate_via_backend(
                    role, idx, raw_q, final_answer, keywords, selected_lang, lang_code
                )
                record = {
                    "question_en": raw_q,
                    "question": safe_translate(raw_q, lang_code),
                    "answer": final_answer,
                    "score": eval_data["score"],
                    "is_correct": eval_data["is_correct"],
                    "status": eval_data["status"],
                    "tip": eval_data["feedback"],
                    "correct_answer": eval_data["correct_answer"],
                    "evaluator": eval_data.get("evaluator", "fallback"),
                }
                st.session_state.interview_answers.append(record)
                st.session_state.latest_eval = record
                st.session_state.q_index += 1
                st.rerun()

        prev = st.session_state.latest_eval
        if prev is not None and st.session_state.q_index > 0:
            with st.container(border=True):
                mode_tag = "Gemini AI" if prev.get("evaluator") == "gemini" else "Local Fallback"
                if prev["is_correct"]:
                    st.success(f"✅ Previous Answer: **{prev['status']}** ({prev['score']}/100 • {mode_tag})")
                else:
                    st.error(f"❌ Previous Answer: **{prev['status']}** ({prev['score']}/100 • {mode_tag})")
                st.markdown(f"**Feedback:** {prev['tip']}")
                st.info(f"**Recommended Answer:** {prev['correct_answer']}")
    else:
        st.success("🎉 Interview Session Completed!")
        results = st.session_state.interview_answers
        avg_score = int(sum(r["score"] for r in results) / len(results)) if results else 0
        correct_count = sum(1 for r in results if r.get("is_correct"))
        summary_feedback = " | ".join(
            f"Q{i+1} [{r.get('status', 'Evaluated')}]: {r['tip']}" for i, r in enumerate(results)
        )

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Average Score", f"{avg_score} / 100")
        m2.metric("Correct Answers", f"{correct_count} / {len(results)}")
        m3.metric("Track", role)
        m4.metric("Readiness", "Interview Ready 🌟" if avg_score >= 70 else "Needs Practice 💪")

        for i, item in enumerate(results, start=1):
            with st.container(border=True):
                q_text = safe_translate(item.get("question_en") or item["question"], lang_code)
                badge = "✅" if item.get("is_correct") else "❌"
                mode_tag = "Gemini AI" if item.get("evaluator") == "gemini" else "Local Fallback"
                st.markdown(
                    f"**Q{i}:** {q_text} — {badge} **{item.get('status', '')}** ({item['score']}/100 • {mode_tag})"
                )
                st.markdown(f"**Your Answer:** {item['answer']}")
                st.markdown(f"**Feedback:** {safe_translate(item['tip'], lang_code)}")
                st.info(f"**Recommended Answer:** {safe_translate(item['correct_answer'], lang_code)}")

        b1, b2, b3 = st.columns(3)
        with b1:
            if st.button("💾 Save Result", type="primary", use_container_width=True):
                save_result_via_backend(st.session_state.username, role, avg_score, summary_feedback)
                st.toast("Saved via backend to interview.db!", icon="✅")
                st.success("Result saved to your profile.")

        txt_lines = [
            f"Candidate: {st.session_state.username}",
            f"Track: {role}",
            f"Language: {selected_lang}",
            f"Average Score: {avg_score} / 100 ({correct_count}/{len(results)} Correct)",
            "-" * 45,
        ]
        for i, item in enumerate(results, start=1):
            q_src = item.get("question_en") or item["question"]
            txt_lines.append(f"Q{i}: {q_src}")
            txt_lines.append(f"Status: {item.get('status', 'Evaluated')} | Score: {item['score']}/100")
            txt_lines.append(f"Your Answer: {item['answer']}")
            txt_lines.append(f"Feedback: {item['tip']}")
            txt_lines.append(f"Recommended Answer: {item['correct_answer']}")
            txt_lines.append("-" * 45)
        report_txt = "\n".join(txt_lines)

        report_df = pd.DataFrame(
            [
                {
                    "Question": r.get("question_en") or r["question"],
                    "Status": r.get("status", "Evaluated"),
                    "Score": r["score"],
                    "Your Answer": r["answer"],
                    "Feedback": r["tip"],
                    "Recommended Answer": r["correct_answer"],
                }
                for r in results
            ]
        )
        csv_buf = io.StringIO()
        report_df.to_csv(csv_buf, index=False)

        with b2:
            st.download_button(
                "📄 Download TXT Report",
                data=report_txt.encode("utf-8"),
                file_name=f"{role.lower().replace(' ', '_')}_interview_report.txt",
                mime="text/plain",
                use_container_width=True,
            )

        with b3:
            st.download_button(
                "📊 Download CSV Report",
                data=csv_buf.getvalue().encode("utf-8"),
                file_name=f"{role.lower().replace(' ', '_')}_interview_report.csv",
                mime="text/csv",
                use_container_width=True,
            )

# ================= TAB 2: RESUME BUILDER & ATS =================
with tab2:
    sub_build, sub_ats = st.tabs(["🛠️ AI Resume Builder", "🎯 ATS Score Checker"])

    with sub_build:
        st.caption("Enter your details and the backend/AI builds an ATS-ready resume for you.")
        with st.form("resume_builder_form"):
            f1, f2 = st.columns(2)
            with f1:
                rb_name = st.text_input("Full Name", value=st.session_state.username)
                rb_email = st.text_input("Email", placeholder="name@example.com")
                rb_phone = st.text_input("Phone", placeholder="+91 98765 43210")
            with f2:
                rb_role = st.selectbox("Target Role", list(INTERVIEW_BANK.keys()))
                rb_location = st.text_input("Location", placeholder="Hyderabad / Vijayawada, India")
                rb_links = st.text_input("GitHub / LinkedIn / Portfolio", placeholder="github.com/username")

            rb_summary = st.text_area(
                "Professional Summary",
                height=85,
                placeholder="Motivated developer with hands-on experience building web apps, APIs, and data workflows...",
            )
            rb_skills = st.text_input(
                "Key Skills (comma-separated)",
                placeholder="Python, FastAPI, SQL, React, Git, Docker",
            )
            rb_projects = st.text_area(
                "Projects (one per line)",
                height=100,
                placeholder="AI Mock Interview App — Built FastAPI backend and Streamlit UI with multilingual evaluation\nSales Analytics Dashboard — Cleaned SQL/CSV data and built interactive KPI charts",
            )
            rb_experience = st.text_area(
                "Experience / Internships (one per line)",
                height=90,
                placeholder="Software / Data Intern — Automated data processing and improved query speed by 30%",
            )
            rb_education = st.text_area(
                "Education (one per line)",
                height=75,
                placeholder="B.Tech in Computer Science / Related Field — CGPA / Year",
            )
            rb_certs = st.text_input(
                "Certifications (optional)",
                placeholder="Python Programming, SQL Essentials",
            )

            submitted_rb = st.form_submit_button("✨ Build ATS Resume", type="primary", use_container_width=True)

        if submitted_rb:
            built_txt, gen_mode = build_resume_via_backend(
                {
                    "full_name": rb_name,
                    "target_role": rb_role,
                    "email": rb_email,
                    "phone": rb_phone,
                    "location": rb_location,
                    "links": rb_links,
                    "summary": rb_summary,
                    "skills": rb_skills,
                    "projects": rb_projects,
                    "experience": rb_experience,
                    "education": rb_education,
                    "certifications": rb_certs,
                }
            )
            st.session_state.built_resume_text = built_txt
            st.session_state.resume_generator = gen_mode

        if st.session_state.built_resume_text:
            gen_label = "Gemini AI" if st.session_state.resume_generator == "gemini" else "Structured Builder"
            with st.container(border=True):
                st.subheader(f"📋 Generated Resume Preview ({gen_label})")
                st.code(st.session_state.built_resume_text, language="text")

                pdf_bytes = build_resume_pdf_bytes(st.session_state.built_resume_text)
                safe_user = (st.session_state.username or "candidate").strip().lower().replace(" ", "_")

                if pdf_bytes:
                    d1, d2, d3, d4 = st.columns(4)
                else:
                    d1, d2, d4 = st.columns(3)
                    d3 = None

                with d1:
                    st.download_button(
                        "📄 Download TXT",
                        data=st.session_state.built_resume_text.encode("utf-8"),
                        file_name=f"{safe_user}_resume.txt",
                        mime="text/plain",
                        use_container_width=True,
                    )
                with d2:
                    st.download_button(
                        "🌐 Download HTML",
                        data=build_resume_html(st.session_state.built_resume_text).encode("utf-8"),
                        file_name=f"{safe_user}_resume.html",
                        mime="text/html",
                        use_container_width=True,
                    )
                if pdf_bytes and d3 is not None:
                    with d3:
                        st.download_button(
                            "📕 Download PDF",
                            data=pdf_bytes,
                            file_name=f"{safe_user}_resume.pdf",
                            mime="application/pdf",
                            use_container_width=True,
                        )
                with d4:
                    if st.button("🎤 Custom Interview", use_container_width=True):
                        skills_found, custom_q = generate_resume_questions_via_backend(
                            st.session_state.built_resume_text, st.session_state.current_role
                        )
                        st.session_state.custom_questions = custom_q
                        st.session_state.resume_skills = skills_found
                        st.session_state.q_index = 0
                        st.session_state.interview_answers = []
                        st.session_state.latest_eval = None
                        st.success("Custom interview questions ready in the 'Mock Interview' tab!")

    with sub_ats:
        st.caption("Backend/AI checks your ATS score, matched/missing keywords, and improvement tips.")
        ats_role = st.selectbox("Select Role for ATS Check", list(INTERVIEW_BANK.keys()), key="ats_role_sel")
        ats_pdf = st.file_uploader("Upload Resume PDF (optional)", type=["pdf"], key="ats_pdf_up")

        default_res_text = st.session_state.built_resume_text
        if ats_pdf is not None:
            pdf_txt = extract_pdf_text(ats_pdf)
            if pdf_txt:
                default_res_text = pdf_txt

        ats_resume_input = st.text_area(
            "Resume Content",
            value=default_res_text,
            height=180,
            placeholder="Paste your resume text here or build/upload one above...",
        )
        ats_jd_input = st.text_area(
            "Job Description (optional, for higher accuracy)",
            height=110,
            placeholder="Paste the job description requirements here...",
        )

        if st.button("🔍 Calculate ATS Score", type="primary"):
            st.session_state.ats_result = check_ats_via_backend(
                resume_text=ats_resume_input,
                role=ats_role,
                job_description=ats_jd_input,
                language=selected_lang,
                lang_code=lang_code,
            )

        ats_res = st.session_state.ats_result
        if ats_res is not None:
            sc = int(ats_res.get("ats_score", 0))
            st.progress(min(sc / 100.0, 1.0), text=f"ATS Compatibility Score: {sc} / 100")

            am1, am2, am3 = st.columns(3)
            am1.metric("ATS Score", f"{sc} / 100")
            am2.metric("Matched Keywords", len(ats_res.get("matched_keywords") or []))
            am3.metric("Missing Keywords", len(ats_res.get("missing_keywords") or []))

            if ats_res.get("matched_keywords"):
                st.success(f"**Matched Keywords:** {', '.join(ats_res['matched_keywords'])}")
            if ats_res.get("missing_keywords"):
                st.warning(f"**Missing Keywords:** {', '.join(ats_res['missing_keywords'])}")

            if ats_res.get("suggestions"):
                with st.container(border=True):
                    st.markdown("### 💡 ATS Improvement Tips")
                    for tip in ats_res["suggestions"]:
                        st.markdown(f"- {tip}")

# ================= TAB 3: RESULTS & ANALYTICS =================
with tab3:
    rows = fetch_results_via_backend(st.session_state.username)
    if not rows:
        st.info("No saved interviews yet. Complete a mock interview and click 'Save Result'.")
    else:
        df = pd.DataFrame(rows, columns=["Role", "Score", "Feedback", "Date"])
        role_filter = st.selectbox("Filter by Role", ["All Roles"] + sorted(df["Role"].unique().tolist()))
        filtered_df = df if role_filter == "All Roles" else df[df["Role"] == role_filter]

        c1, c2, c3 = st.columns(3)
        c1.metric("Completed Sessions", len(filtered_df))
        c2.metric("Average Score", f"{filtered_df['Score'].mean():.1f}%")
        c3.metric("Highest Score", f"{filtered_df['Score'].max()}%")

        st.subheader("📈 Score Trend")
        st.bar_chart(filtered_df.set_index("Date")["Score"])

        hist_l, hist_r = st.columns([4, 1])
        with hist_l:
            st.subheader("🗂️ Attempt History")
        with hist_r:
            if st.button("🗑️ Clear History", use_container_width=True):
                clear_results_via_backend(st.session_state.username)
                st.rerun()

        st.dataframe(filtered_df, use_container_width=True, hide_index=True)

# ================= TAB 4: MULTILINGUAL ASSISTANT =================
with tab4:
    top_l, top_r = st.columns([4, 1])
    with top_l:
        st.caption(f"Ask interview, career, or technical questions in {selected_lang}.")
    with top_r:
        if st.button("🗑️ Clear Chat", use_container_width=True):
            st.session_state.chat_history = []
            st.rerun()

    q_cols = st.columns(4)
    quick_prompts = [
        ("🎤 Self Intro", "How to give a strong self introduction in an interview?"),
        ("📄 Resume Tips", "Give me top resume tips for freshers."),
        ("🤝 Strengths & Weaknesses", "How should I answer strengths and weaknesses?"),
        ("💻 Core Concepts", "Explain object-oriented programming in simple terms."),
    ]
    for col, (label, prompt_text) in zip(q_cols, quick_prompts):
        if col.button(label, use_container_width=True):
            reply = assistant_via_backend(prompt_text, selected_lang, lang_code)
            audio = text_to_speech(reply, lang_code) if voice_enabled else None
            st.session_state.chat_history.append({"user": prompt_text, "bot": reply, "audio": audio})
            st.rerun()

    mic_doubt = st.audio_input("🎙️ Speak your question")
    if mic_doubt is not None:
        raw = mic_doubt.getvalue()
        if hash(raw) != st.session_state.last_audio_hash:
            st.session_state.last_audio_hash = hash(raw)
            spoken = speech_to_text(raw, SPEECH_LOCALES.get(selected_lang, "en-US"))
            if spoken:
                reply = assistant_via_backend(spoken, selected_lang, lang_code)
                audio = text_to_speech(reply, lang_code) if voice_enabled else None
                st.session_state.chat_history.append({"user": spoken, "bot": reply, "audio": audio})
                st.rerun()

    if user_doubt := st.chat_input(f"Ask a question ({selected_lang} output)..."):
        reply = assistant_via_backend(user_doubt, selected_lang, lang_code)
        audio = text_to_speech(reply, lang_code) if voice_enabled else None
        st.session_state.chat_history.append({"user": user_doubt, "bot": reply, "audio": audio})
        st.rerun()

    for chat in reversed(st.session_state.chat_history):
        with st.container(border=True):
            st.markdown(f"**🧑 You:** {chat['user']}")
            st.markdown(f"**🤖 Assistant ({selected_lang}):** {chat['bot']}")
            if chat.get("audio"):
                st.audio(chat["audio"], format="audio/mp3")