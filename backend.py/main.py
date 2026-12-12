import json
import os
import re
import sqlite3
import sys
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

# Project root folder (AI-Mock-Interview) ni Python path lo add chestundi
ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.append(ROOT_DIR)

from database import get_user_results, save_result

try:
    from ai_interviewer import (
        INTERVIEW_BANK as BASE_INTERVIEW_BANK,
        LANG_CODES as BASE_LANG_CODES,
        evaluate_answer,
        get_assistant_reply as base_assistant_reply,
        translate_text,
    )
except Exception:
    BASE_INTERVIEW_BANK = {}
    BASE_LANG_CODES = {}

    def evaluate_answer(answer: str, keywords: list[str]) -> tuple[int, str]:
        ans_low = (answer or "").lower().strip()
        if not ans_low:
            return 0, "Please provide a clear answer."
        matched = [k for k in keywords if k.lower() in ans_low]
        score = min(
            100,
            int((len(matched) / max(1, len(keywords))) * 80)
            + (20 if len(ans_low.split()) >= 8 else 0),
        )
        missing = [k for k in keywords if k.lower() not in ans_low]
        tip = (
            f"Good coverage! Included: {', '.join(matched)}."
            if matched
            else "Try adding core technical terms and a short example."
        )
        if missing:
            tip += f" Consider mentioning: {', '.join(missing[:3])}."
        return score, tip

    def base_assistant_reply(question: str, lang_code: str = "en") -> str:
        return ""

    def translate_text(text: str, target_lang: str = "en") -> str:
        return text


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


class GeminiEvalSchema(BaseModel):
    score: int = Field(..., ge=0, le=100)
    feedback: str = Field(..., min_length=1)
    correct_answer: str = Field(..., min_length=1)


class ResumeQuestionItem(BaseModel):
    question: str
    keywords: list[str]


class GeminiResumeSchema(BaseModel):
    detected_skills: list[str]
    questions: list[ResumeQuestionItem]


class GeminiAtsSchema(BaseModel):
    ats_score: int = Field(..., ge=0, le=100)
    matched_keywords: list[str]
    missing_keywords: list[str]
    suggestions: list[str]


class GeminiBuiltResumeSchema(BaseModel):
    resume_text: str = Field(..., min_length=1)


def safe_translate(text: str, lang_code: str) -> str:
    if not text or not lang_code or lang_code.lower() in ("en", "english"):
        return text
    try:
        translated = translate_text(text, lang_code)
        return translated if translated else text
    except Exception:
        return text


def _format_structured_resume_fallback(payload: dict) -> str:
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

    summary = (payload.get("summary") or "").strip()
    if summary:
        lines.append("\nSUMMARY")
        lines.append("-" * 60)
        lines.append(summary)

    skills = (payload.get("skills") or "").strip()
    if skills:
        lines.append("\nSKILLS")
        lines.append("-" * 60)
        lines.append(skills)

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


def build_resume_smart(payload: dict) -> tuple[str, str]:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if api_key:
        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=api_key)
            prompt = (
                "Create a clean, ATS-friendly plain-text resume from these candidate details:\n"
                f"Name: {payload.get('full_name', '')}\n"
                f"Target Role: {payload.get('target_role', '')}\n"
                f"Email: {payload.get('email', '')}\n"
                f"Phone: {payload.get('phone', '')}\n"
                f"Location: {payload.get('location', '')}\n"
                f"Links: {payload.get('links', '')}\n"
                f"Summary: {payload.get('summary', '')}\n"
                f"Skills: {payload.get('skills', '')}\n"
                f"Projects:\n{payload.get('projects', '')}\n"
                f"Experience:\n{payload.get('experience', '')}\n"
                f"Education:\n{payload.get('education', '')}\n"
                f"Certifications:\n{payload.get('certifications', '')}\n\n"
                "Use crisp action verbs, clear section headings (SUMMARY, SKILLS, PROJECTS, EXPERIENCE, EDUCATION, CERTIFICATIONS), "
                "and keep formatting clean for Applicant Tracking Systems without inventing false facts."
            )
            response = client.models.generate_content(
                model="gemini-2.5-flash",
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=(
                        "You are an expert ATS resume writer. Polish wording and action bullets "
                        "faithfully from the provided details and return only valid JSON matching the schema."
                    ),
                    response_mime_type="application/json",
                    response_schema=GeminiBuiltResumeSchema,
                    temperature=0.35,
                ),
            )
            raw_json = getattr(response, "text", None)
            if raw_json:
                parsed = json.loads(raw_json)
                built = str(parsed.get("resume_text") or "").strip()
                if built:
                    return built, "gemini"
        except Exception:
            pass

    return _format_structured_resume_fallback(payload), "fallback"


def extract_skills_from_text(resume_text: str) -> list[str]:
    found: list[str] = []
    for skill in KNOWN_SKILLS:
        pattern = r"(?<!\w)" + re.escape(skill.lower()) + r"(?!\w)"
        if re.search(pattern, (resume_text or "").lower()):
            found.append(skill)
    return found[:8] if found else ["Problem Solving", "Projects", "Communication"]


def _extract_jd_keywords(role: str, job_description: str) -> list[str]:
    base_kw = ROLE_TARGET_KEYWORDS.get(role, ROLE_TARGET_KEYWORDS["Python Developer"])
    jd_text = (job_description or "").strip()
    if not jd_text:
        return base_kw

    extra_found: list[str] = []
    for sk in KNOWN_SKILLS:
        if re.search(r"(?<!\w)" + re.escape(sk.lower()) + r"(?!\w)", jd_text.lower()):
            if sk not in base_kw and sk not in extra_found:
                extra_found.append(sk)

    stop_words = {
        "with",
        "that",
        "have",
        "from",
        "this",
        "your",
        "will",
        "role",
        "work",
        "team",
        "experience",
        "skills",
        "strong",
        "good",
        "using",
        "able",
        "knowledge",
    }
    words = re.findall(r"[A-Za-z][A-Za-z0-9+#.-]{2,}", jd_text)
    freq: dict[str, int] = {}
    for w in words:
        low = w.lower()
        if low not in stop_words:
            freq[w] = freq.get(w, 0) + 1
    top_words = [
        k
        for k, _ in sorted(freq.items(), key=lambda x: x[1], reverse=True)
        if k.lower() not in {b.lower() for b in base_kw}
    ][:5]

    combined = list(base_kw) + extra_found[:4] + top_words
    return combined[:14]


def evaluate_ats_smart(
    resume_text: str,
    role: str,
    job_description: str = "",
    language: str = "English",
    lang_code: str = "en",
) -> dict:
    clean_resume = (resume_text or "").strip()
    target_kws = _extract_jd_keywords(role, job_description)

    if not clean_resume:
        return {
            "ats_score": 0,
            "matched_keywords": [],
            "missing_keywords": target_kws[:8],
            "suggestions": [
                safe_translate(
                    "Add your summary, technical skills, projects, and measurable achievements to calculate an ATS score.",
                    lang_code,
                )
            ],
            "evaluator": "fallback",
        }

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if api_key:
        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=api_key)
            prompt = (
                f"Target Role: {role}\n"
                f"Job Description:\n{(job_description or 'Standard ' + role + ' requirements')[:1500]}\n\n"
                f"Candidate Resume:\n{clean_resume[:3500]}\n\n"
                f"Evaluate ATS compatibility (0-100) for {role}. "
                "Provide matched_keywords, missing_keywords, and 3-5 actionable suggestions "
                f"written in {language} ({lang_code})."
            )
            response = client.models.generate_content(
                model="gemini-2.5-flash",
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=(
                        "You are an expert ATS (Applicant Tracking System) resume reviewer. "
                        "Return only valid JSON matching the schema."
                    ),
                    response_mime_type="application/json",
                    response_schema=GeminiAtsSchema,
                    temperature=0.3,
                ),
            )
            raw_json = getattr(response, "text", None)
            if raw_json:
                parsed = json.loads(raw_json)
                score_val = max(0, min(100, int(parsed.get("ats_score", 0))))
                matched = [
                    str(x).strip() for x in (parsed.get("matched_keywords") or []) if str(x).strip()
                ][:10]
                missing = [
                    str(x).strip() for x in (parsed.get("missing_keywords") or []) if str(x).strip()
                ][:10]
                suggestions = [
                    str(x).strip() for x in (parsed.get("suggestions") or []) if str(x).strip()
                ][:6]
                if suggestions:
                    return {
                        "ats_score": score_val,
                        "matched_keywords": matched,
                        "missing_keywords": missing,
                        "suggestions": suggestions,
                        "evaluator": "gemini",
                    }
        except Exception:
            pass

    res_low = clean_resume.lower()
    matched_kw = [
        kw for kw in target_kws if re.search(r"(?<!\w)" + re.escape(kw.lower()) + r"(?!\w)", res_low)
    ]
    missing_kw = [kw for kw in target_kws if kw not in matched_kw]

    kw_ratio = len(matched_kw) / max(1, len(target_kws))
    kw_points = int(round(kw_ratio * 65))

    sections = ["experience", "project", "education", "skill"]
    sec_hits = sum(1 for s in sections if s in res_low)
    sec_points = int(round((sec_hits / len(sections)) * 20))

    has_metrics = bool(re.search(r"\b\d+%|\b\d+\s*(?:years?|yrs?|x|ms|s)\b", res_low))
    has_contact = bool(re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+|\+?\d[\d\s-]{8,}", clean_resume))
    bonus_points = (8 if has_metrics else 0) + (7 if has_contact else 0)

    total_score = max(0, min(100, kw_points + sec_points + bonus_points))

    tips_en: list[str] = []
    if missing_kw:
        tips_en.append(
            f"Include missing role keywords where genuine: {', '.join(missing_kw[:5])}."
        )
    if sec_hits < 3:
        tips_en.append(
            "Use clear standard headings like Skills, Projects, Experience, and Education."
        )
    if not has_metrics:
        tips_en.append(
            "Add quantified outcomes (percentages, speedups, users, or scale) to your bullet points."
        )
    if not has_contact:
        tips_en.append("Ensure your email address and phone number are clearly listed at the top.")
    if not tips_en:
        tips_en.append(
            "Strong keyword and section alignment! Tailor your top summary to the exact job description."
        )

    return {
        "ats_score": total_score,
        "matched_keywords": matched_kw,
        "missing_keywords": missing_kw[:8],
        "suggestions": [safe_translate(t, lang_code) for t in tips_en],
        "evaluator": "fallback",
    }


def build_resume_questions(resume_text: str, role: str) -> tuple[list[str], list[dict]]:
    skills = extract_skills_from_text(resume_text)
    api_key = os.getenv("GEMINI_API_KEY", "").strip()

    if api_key and (resume_text or "").strip():
        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=api_key)
            prompt = (
                f"Target Role: {role}\n"
                f"Detected Skills: {', '.join(skills)}\n"
                f"Resume Excerpt:\n{(resume_text or '')[:3000]}\n\n"
                "Create 4 tailored interview questions based on the candidate's resume skills and projects. "
                "For each question, include 4-5 short evaluation keywords."
            )
            response = client.models.generate_content(
                model="gemini-2.5-flash",
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=(
                        "You are a technical interviewer creating tailored questions from a resume. "
                        "Return only valid JSON."
                    ),
                    response_mime_type="application/json",
                    response_schema=GeminiResumeSchema,
                    temperature=0.4,
                ),
            )
            raw_json = getattr(response, "text", None)
            if raw_json:
                parsed = json.loads(raw_json)
                q_list = parsed.get("questions") or []
                if q_list:
                    clean_q = [
                        {
                            "question": str(item.get("question", "")).strip(),
                            "keywords": [
                                str(k).lower() for k in (item.get("keywords") or []) if str(k).strip()
                            ],
                        }
                        for item in q_list
                        if str(item.get("question", "")).strip()
                    ]
                    if clean_q:
                        det = [
                            str(s)
                            for s in (parsed.get("detected_skills") or skills)
                            if str(s).strip()
                        ][:6]
                        return det or skills, clean_q[:5]
        except Exception:
            pass

    generated: list[dict] = []
    for sk in skills[:3]:
        generated.append(
            {
                "question": f"Your resume mentions {sk}. Explain a real project or task where you used {sk} and what challenge you solved.",
                "keywords": [sk.lower(), "project", "challenge", "result", "design"],
            }
        )
    generated.append(
        {
            "question": f"How do your skills in {', '.join(skills[:2])} prepare you for a {role} position?",
            "keywords": [s.lower() for s in skills[:3]] + ["role", "impact"],
        }
    )
    return skills, generated


def _build_smart_fallback(question: str, language: str) -> str:
    q_low = (question or "").strip().lower()

    if "self intro" in q_low or "introduce" in q_low or "about yourself" in q_low:
        return (
            "Here is a clean 60-second self-introduction structure:\n"
            "1. **Present:** Your current role/degree and core focus (e.g., Python, SQL, or Frontend).\n"
            "2. **Past:** 1-2 key projects or internships with measurable outcomes.\n"
            "3. **Future:** Why this role excites you and how you can add value to the team.\n\n"
            "*Tip:* Keep it crisp, confident, and tailored to the job description."
        )

    if "resume" in q_low:
        return (
            "Strong resume tips for interviews:\n"
            "- Keep it to **1 page** (for freshers/early career) with clean headings and bullet points.\n"
            "- Start bullets with **action verbs** and show **impact/numbers** (e.g., reduced query time or built an API).\n"
            "- Match skills and keywords directly to the target role.\n"
            "- Avoid generic objectives; highlight real projects with links to code/demos."
        )

    if "strength" in q_low or "weakness" in q_low:
        return (
            "How to answer Strengths & Weaknesses:\n"
            "- **Strength:** Pick 1-2 job-relevant strengths (like problem-solving or debugging) and back them up with a real project example.\n"
            "- **Weakness:** Choose a genuine minor skill gap (like over-detailing or public speaking), explain what you do to manage it, and show progress."
        )

    return (
        f"Here is a clear way to approach **\"{question.strip()}\"** ({language}):\n"
        "- **Direct Answer:** Start with a concise 2-3 sentence summary of the core idea.\n"
        "- **Key Points:** Break down how it works, when to use it, and important trade-offs.\n"
        "- **Example:** Share a concrete code snippet or real-world scenario.\n\n"
        "*(Tip: Set `GEMINI_API_KEY` in your environment for dynamic AI responses.)*"
    )


def generate_mentor_reply(question: str, language: str, lang_code: str) -> str:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if api_key:
        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=api_key)
            prompt = (
                f"User question: {question}\n"
                f"Respond in {language} (language code: {lang_code}). "
                "Give a clear, structured, practical answer with short bullet points and an example if relevant."
            )
            response = client.models.generate_content(
                model="gemini-2.5-flash",
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=(
                        "You are a sharp, encouraging technical and career mock-interview mentor. "
                        "Explain concepts simply, directly, and practically without fluff."
                    ),
                    temperature=0.5,
                ),
            )
            if response and getattr(response, "text", None):
                return response.text.strip()
        except Exception:
            pass

    legacy_text = ""
    try:
        legacy_text = (base_assistant_reply(question, lang_code) or "").strip()
    except Exception:
        legacy_text = ""

    if legacy_text and len(legacy_text) > 25:
        return safe_translate(legacy_text, lang_code)

    fallback_en = _build_smart_fallback(question, language)
    return safe_translate(fallback_en, lang_code)


def build_correct_answer(question_text: str, keywords: list[str], role: str) -> str:
    clean_kw = [kw.strip() for kw in keywords if kw and kw.strip()]
    if clean_kw:
        return (
            f"For a strong {role} answer to '{question_text}', cover key points such as "
            f"{', '.join(clean_kw)}. Start with a clear definition, explain how it works, "
            f"and give a concise practical example."
        )
    return (
        f"For '{question_text}', give a clear definition, explain the main steps or trade-offs, "
        f"and share a practical example."
    )


def evaluate_answer_smart(
    role: str,
    question_text: str,
    answer: str,
    keywords: list[str],
    language: str,
    lang_code: str,
) -> dict:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if api_key and (answer or "").strip():
        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=api_key)
            prompt = (
                f"Role: {role}\n"
                f"Interview Question: {question_text}\n"
                f"Expected Concept Keywords: {', '.join(keywords)}\n"
                f"Candidate Answer: {answer.strip()}\n"
                f"Target Language: {language} ({lang_code})\n\n"
                "Grade the candidate answer from 0 to 100 based on accuracy, clarity, and completeness "
                "(>= 60 means the answer is generally correct/acceptable). "
                "Write 'feedback' and 'correct_answer' (a strong model answer with a brief example) "
                f"in {language}."
            )
            response = client.models.generate_content(
                model="gemini-2.5-flash",
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=(
                        "You are a fair, thorough technical and HR interview evaluator. "
                        "Return only valid JSON matching the requested schema."
                    ),
                    response_mime_type="application/json",
                    response_schema=GeminiEvalSchema,
                    temperature=0.3,
                ),
            )
            raw_json = getattr(response, "text", None)
            if raw_json:
                parsed = json.loads(raw_json)
                score_val = max(0, min(100, int(parsed.get("score", 0))))
                is_correct = score_val >= 60
                status_en = "Correct" if is_correct else "Wrong / Needs Improvement"
                feedback_txt = str(parsed.get("feedback") or "").strip()
                correct_txt = str(parsed.get("correct_answer") or "").strip()
                if feedback_txt and correct_txt:
                    return {
                        "score": score_val,
                        "is_correct": is_correct,
                        "status": safe_translate(status_en, lang_code),
                        "feedback": feedback_txt,
                        "correct_answer": correct_txt,
                        "evaluator": "gemini",
                    }
        except Exception:
            pass

    score_val, raw_feedback = evaluate_answer(answer, keywords)
    score_int = max(0, min(100, int(score_val)))
    is_correct = score_int >= 60
    status_en = "Correct" if is_correct else "Wrong / Needs Improvement"
    raw_correct_ans = build_correct_answer(question_text, keywords, role)
    return {
        "score": score_int,
        "is_correct": is_correct,
        "status": safe_translate(status_en, lang_code),
        "feedback": safe_translate(raw_feedback, lang_code),
        "correct_answer": safe_translate(raw_correct_ans, lang_code),
        "evaluator": "fallback",
    }


app = FastAPI(title="AI Mock Interview Backend", version="1.9.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class AssistantRequest(BaseModel):
    question: str = Field(..., min_length=1)
    language: str = "English"
    lang_code: str | None = None


class AssistantResponse(BaseModel):
    reply: str
    answer: str
    language: str
    lang_code: str


class EvaluateRequest(BaseModel):
    role: str = "Python Developer"
    question_index: int = 0
    answer: str = ""
    language: str = "English"
    lang_code: str | None = None


class EvaluateResponse(BaseModel):
    role: str
    question: str
    score: int
    is_correct: bool
    status: str
    feedback: str
    correct_answer: str
    language: str
    lang_code: str
    evaluator: str = "fallback"


class ResumeQuestionsRequest(BaseModel):
    resume_text: str = Field(..., min_length=1)
    role: str = "Python Developer"


class ResumeQuestionsResponse(BaseModel):
    detected_skills: list[str]
    questions: list[ResumeQuestionItem]


class BuildResumeRequest(BaseModel):
    full_name: str = ""
    target_role: str = "Python Developer"
    email: str = ""
    phone: str = ""
    location: str = ""
    links: str = ""
    summary: str = ""
    skills: str = ""
    projects: str = ""
    experience: str = ""
    education: str = ""
    certifications: str = ""


class BuildResumeResponse(BaseModel):
    resume_text: str
    generator: str = "fallback"


class AtsCheckRequest(BaseModel):
    resume_text: str = ""
    role: str = "Python Developer"
    job_description: str = ""
    language: str = "English"
    lang_code: str | None = None


class AtsCheckResponse(BaseModel):
    ats_score: int
    matched_keywords: list[str]
    missing_keywords: list[str]
    suggestions: list[str]
    evaluator: str = "fallback"


class ResultCreateRequest(BaseModel):
    username: str = Field(..., min_length=1)
    role: str = Field(..., min_length=1)
    score: int = Field(..., ge=0, le=100)
    feedback: str = ""


@app.get("/api/health")
def health_check():
    return {
        "status": "ok",
        "service": "ai-mock-interview-backend",
        "gemini_enabled": bool(os.getenv("GEMINI_API_KEY", "").strip()),
        "roles": list(INTERVIEW_BANK.keys()),
        "languages": list(LANG_CODES.keys()),
    }


@app.post("/api/assistant", response_model=AssistantResponse)
def assistant_endpoint(req: AssistantRequest):
    target_code = req.lang_code or LANG_CODES.get(req.language, "en")
    reply_text = generate_mentor_reply(req.question, req.language, target_code)
    return {
        "reply": reply_text,
        "answer": reply_text,
        "language": req.language,
        "lang_code": target_code,
    }


@app.post("/api/evaluate", response_model=EvaluateResponse)
def evaluate_endpoint(req: EvaluateRequest):
    target_code = req.lang_code or LANG_CODES.get(req.language, "en")
    questions = INTERVIEW_BANK.get(req.role, INTERVIEW_BANK["Python Developer"])
    safe_idx = max(0, min(req.question_index, len(questions) - 1))
    question_text, keywords = questions[safe_idx]
    eval_res = evaluate_answer_smart(
        role=req.role,
        question_text=question_text,
        answer=req.answer,
        keywords=keywords,
        language=req.language,
        lang_code=target_code,
    )

    return {
        "role": req.role,
        "question": safe_translate(question_text, target_code),
        "score": eval_res["score"],
        "is_correct": eval_res["is_correct"],
        "status": eval_res["status"],
        "feedback": eval_res["feedback"],
        "correct_answer": eval_res["correct_answer"],
        "language": req.language,
        "lang_code": target_code,
        "evaluator": eval_res["evaluator"],
    }


@app.post("/api/resume-questions", response_model=ResumeQuestionsResponse)
def resume_questions_endpoint(req: ResumeQuestionsRequest):
    skills, q_list = build_resume_questions(req.resume_text, req.role)
    return {"detected_skills": skills, "questions": q_list}


@app.post("/api/build-resume", response_model=BuildResumeResponse)
def build_resume_endpoint(req: BuildResumeRequest):
    built, gen = build_resume_smart(req.model_dump())
    return {"resume_text": built, "generator": gen}


@app.post("/api/ats-check", response_model=AtsCheckResponse)
def ats_check_endpoint(req: AtsCheckRequest):
    target_code = req.lang_code or LANG_CODES.get(req.language, "en")
    return evaluate_ats_smart(
        resume_text=req.resume_text,
        role=req.role,
        job_description=req.job_description,
        language=req.language,
        lang_code=target_code,
    )


@app.post("/api/results")
def create_result_endpoint(req: ResultCreateRequest):
    save_result(req.username, req.role, req.score, req.feedback)
    return {
        "status": "saved",
        "username": req.username,
        "role": req.role,
        "score": req.score,
    }


@app.get("/api/results/{username}")
def list_results_endpoint(username: str):
    rows = get_user_results(username)
    formatted = [
        {
            "role": r[0],
            "score": r[1],
            "feedback": r[2],
            "date": r[3],
        }
        for r in rows
    ]
    return {"username": username, "results": formatted}


@app.delete("/api/results/{username}")
def delete_results_endpoint(username: str):
    deleted_count = 0
    try:
        from database import clear_user_results  # type: ignore

        deleted_count = int(clear_user_results(username) or 0)
    except Exception:
        db_path = os.path.join(ROOT_DIR, "interview.db")
        if os.path.exists(db_path):
            conn = sqlite3.connect(db_path)
            try:
                cur = conn.cursor()
                cur.execute("DELETE FROM results WHERE username = ?", (username,))
                deleted_count = cur.rowcount
                conn.commit()
            finally:
                conn.close()

    return {
        "status": "cleared",
        "username": username,
        "deleted_count": deleted_count,
    }


if __name__ == "__main__":
    import uvicorn

    port = int(os.getenv("PORT", "5000"))
    uvicorn.run("main:app", host="127.0.0.1", port=port, reload=True)