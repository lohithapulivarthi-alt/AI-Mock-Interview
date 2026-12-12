import datetime
import io
import streamlit as st

LANG_CODES = {
    "English": "en",
    "Telugu": "te",
    "Hindi": "hi",
    "Tamil": "ta",
    "Kannada": "kn",
    "Malayalam": "ml",
    "Spanish": "es",
    "French": "fr",
}

SPEECH_LOCALES = {
    "English": "en-IN",
    "Telugu": "te-IN",
    "Hindi": "hi-IN",
    "Tamil": "ta-IN",
    "Kannada": "kn-IN",
    "Malayalam": "ml-IN",
    "Spanish": "es-ES",
    "French": "fr-FR",
}

INTERVIEW_BANK = {
    "Python Developer": [
        ("Tell me about yourself and your Python experience.", ["python", "project", "experience", "build", "developer"]),
        ("What is the difference between a list and a tuple in Python?", ["mutable", "immutable", "memory", "faster", "change"]),
        ("How do decorators work in Python?", ["function", "wrapper", "argument", "modify", "return"]),
        ("Explain exception handling in Python.", ["try", "except", "finally", "error", "raise"]),
        ("Describe a challenging bug you fixed in a project.", ["bug", "debug", "issue", "solution", "fixed"]),
    ],
    "Data Analyst": [
        ("Introduce yourself and your analytics skills.", ["data", "sql", "python", "excel", "analysis"]),
        ("What is the difference between WHERE and HAVING in SQL?", ["group", "aggregate", "filter", "row", "clause"]),
        ("How do you handle missing or dirty data?", ["null", "clean", "mean", "median", "drop"]),
        ("Explain INNER JOIN vs LEFT JOIN.", ["matching", "table", "all", "null", "rows"]),
        ("Tell me about a dashboard or report you built.", ["dashboard", "insight", "chart", "kpi", "business"]),
    ],
    "HR & Behavioral Round": [
        ("Walk me through your resume and background.", ["degree", "skills", "project", "role", "passionate"]),
        ("What is your greatest strength with an example?", ["strength", "example", "project", "team", "problem"]),
        ("What is one weakness you are working to improve?", ["weakness", "improve", "learning", "practice", "better"]),
        ("Why should we hire you for this role?", ["skills", "learn", "value", "team", "dedicated"]),
        ("Where do you see yourself in 3 years?", ["grow", "lead", "skills", "contribute", "career"]),
    ],
}


@st.cache_data(show_spinner=False)
def translate_text(text: str, target_code: str) -> str:
    if target_code == "en" or not text.strip():
        return text
    try:
        from deep_translator import GoogleTranslator
        return GoogleTranslator(source="auto", target=target_code).translate(text)
    except Exception:
        return text


@st.cache_data(show_spinner=False)
def to_english(text: str) -> str:
    if not text.strip():
        return text
    try:
        from deep_translator import GoogleTranslator
        return GoogleTranslator(source="auto", target="en").translate(text)
    except Exception:
        return text


def speech_to_text(audio_bytes: bytes, locale: str) -> str:
    if not audio_bytes:
        return ""
    try:
        import speech_recognition as sr
        recognizer = sr.Recognizer()
        with sr.AudioFile(io.BytesIO(audio_bytes)) as source:
            audio_data = recognizer.record(source)
        return recognizer.recognize_google(audio_data, language=locale)
    except Exception:
        return ""


@st.cache_data(show_spinner=False)
def text_to_speech(text: str, lang_code: str) -> bytes | None:
    try:
        from gtts import gTTS
        tts = gTTS(text=text, lang=lang_code)
        mp3_fp = io.BytesIO()
        tts.write_to_fp(mp3_fp)
        mp3_fp.seek(0)
        return mp3_fp.read()
    except Exception:
        return None


def evaluate_answer(answer: str, keywords: list[str]) -> tuple[int, str]:
    en_ans = answer.lower().strip() if answer.isascii() else to_english(answer).lower().strip()
    if len(en_ans.split()) < 4:
        return 30, "Too short — try explaining with a clear example."
    hits = sum(1 for kw in keywords if kw in en_ans)
    length_bonus = 20 if len(en_ans.split()) >= 15 else 10
    score = min(100, int((hits / len(keywords)) * 80) + length_bonus)
    if score >= 80:
        tip = "Strong, well-structured answer!"
    elif score >= 55:
        tip = f"Good start! Try including concepts like: {', '.join(keywords[:3])}."
    else:
        tip = f"Needs more technical depth. Key points to mention: {', '.join(keywords[:3])}."
    return score, tip


@st.cache_data(show_spinner=False)
def search_wikipedia(english_query: str) -> str | None:
    clean_query = english_query.lower()
    for word in ["who is", "what is", "tell me about", "explain", "define", "about"]:
        clean_query = clean_query.replace(word, "")
    clean_query = clean_query.strip(" ?.")
    if not clean_query:
        return None
    try:
        import wikipedia
        wikipedia.set_lang("en")
        return wikipedia.summary(clean_query, sentences=3, auto_suggest=True)
    except Exception:
        return None


def get_assistant_reply(user_text: str, target_code: str) -> str:
    english_text = user_text.lower().strip() if user_text.isascii() else to_english(user_text).lower().strip()

    if any(w in english_text for w in ["hi", "hello", "hey", "namaste"]):
        base = "Hello! Ask me any interview doubt, resume tip, or technical concept in your language!"
    elif "self intro" in english_text or "introduce yourself" in english_text:
        base = (
            "Self-Intro Formula:\n"
            "1. Greeting + Name + Qualification.\n"
            "2. Core skills & 1-2 best projects.\n"
            "3. Why you are excited about this company/role."
        )
    elif "resume" in english_text or "cv" in english_text:
        base = (
            "Resume Checklist:\n"
            "1. Keep it 1 page for freshers.\n"
            "2. Add GitHub/Live links for top 2 projects.\n"
            "3. Quantify impact (e.g., improved speed by 30%)."
        )
    elif "hr" in english_text or "weakness" in english_text or "strength" in english_text:
        base = (
            "HR Tips:\n"
            "- Strength: Back it up with a real project story.\n"
            "- Weakness: Share a genuine area + how you are fixing it."
        )
    elif "time" in english_text:
        base = f"Current time: {datetime.datetime.now().strftime('%I:%M %p')}."
    elif "date" in english_text:
        base = f"Today's date: {datetime.date.today().strftime('%B %d, %Y')}."
    else:
        wiki = search_wikipedia(english_text)
        base = wiki or (
            f"I couldn't find an exact match for '{user_text}'. "
            "Try asking about self-intro, resume, HR questions, or Python/SQL concepts!"
        )

    return translate_text(base, target_code)