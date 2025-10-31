from fastapi import FastAPI, File, UploadFile, Form, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from typing import List, Optional
import re
import docx2txt
from PyPDF2 import PdfReader

SKILL_KEYWORDS = [
    "python", "java", "c", "c++", "javascript", "react", "html", "css",
    "nlp", "machine learning", "deep learning", "data analysis",
    "sql", "mongodb", "django", "flask", "spring", "git", "docker"
]

SUGGESTION_TEMPLATES = [
    "Consider adding measurable achievements related to {}.",
    "If you have experience with {}, highlight it with real-world projects.",
    "Add tools or frameworks related to {} to strengthen your resume.",
    "Include examples showing your ability to use {} in practical work."
]

def extract_text(file: UploadFile) -> str:
    ext = file.filename.split(".")[-1].lower()
    content = ""
    try:
        file.file.seek(0)
    except Exception:
        pass

    if ext == "pdf":
        try:
            reader = PdfReader(file.file)
            for page in reader.pages:
                page_text = page.extract_text() or ""
                content += page_text + " "
        except Exception as e:
            raise ValueError(f"PDF parsing error for {file.filename}: {e}")
    elif ext == "docx":
        try:
            file.file.seek(0)
            content = docx2txt.process(file.file)
        except Exception as e:
            try:
                file.file.seek(0)
                raw = file.file.read()
                content = raw.decode(errors="ignore")
            except Exception:
                raise ValueError(f"DOCX parsing error for {file.filename}: {e}")
    else:
        try:
            file.file.seek(0)
            content = file.file.read().decode(errors="ignore")
        except Exception as e:
            raise ValueError(f"Text file read error for {file.filename}: {e}")

    content = (content or "").strip()
    if not content:
        raise ValueError(f"No text extracted from file: {file.filename}")
    return content.lower()

def extract_skills_text(text: str) -> List[str]:
    text_clean = re.sub(r'[^a-zA-Z0-9\s\+\#\.\-]', ' ', text.lower())
    skills_found = set()
    for skill in SKILL_KEYWORDS:
        pattern = r'\b' + re.escape(skill.lower()) + r'\b'
        if re.search(pattern, text_clean):
            skills_found.add(skill.lower())
    return sorted(list(skills_found))

def extract_experience(text: str) -> int:
    text = text.lower()
    number_map = {'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5,
                  'six': 6, 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10}
    years = []
    matches = re.findall(r'(\d+)\s*\+?\s*years?', text)
    for m in matches:
        try:
            years.append(int(m))
        except:
            pass
    matches_words = re.findall(r'\b(one|two|three|four|five|six|seven|eight|nine|ten)\b\s*years?', text)
    for w in matches_words:
        if w in number_map:
            years.append(number_map[w])
    range_matches = re.findall(r'(\d+)\s*-\s*(\d+)\s*years?', text)
    for a, b in range_matches:
        try:
            years.append(int(b))
        except:
            pass
    return max(years) if years else 0

def compute_scores(resume_text: str, job_description: str, candidate_experience: Optional[float] = None):
    resume_skills = set(extract_skills_text(resume_text))
    jd_skills = set(extract_skills_text(job_description))
    matching = sorted(list(resume_skills.intersection(jd_skills)))
    missing = sorted(list(jd_skills.difference(resume_skills)))
    skills_score = (len(matching) / len(jd_skills)) if jd_skills else 0

    resume_exp = candidate_experience if candidate_experience is not None else extract_experience(resume_text)
    jd_exp = extract_experience(job_description)

    if jd_exp == 0:
        experience_score = None
        final_score = round(skills_score * 100, 2)
    else:
        exp_pct = min(100.0, round((resume_exp / jd_exp) * 100, 2)) if jd_exp > 0 else 100.0
        experience_score = exp_pct
        final_score = round((skills_score * 100.0 * 0.8) + (experience_score * 0.2), 2)

    suggestions = []
    for skill in missing:
        for t in SUGGESTION_TEMPLATES:
            suggestions.append(t.format(skill))
    suggestions = suggestions[:8]

    return {
        "fit_score": final_score,
        "skills_score": round(skills_score * 100, 2),
        "experience_score": round(experience_score, 2) if experience_score is not None else "N/A",
        "matching_skills": matching,
        "missing_skills": missing,
        "tailoring_suggestions": suggestions,
        "experience": resume_exp
    }

app = FastAPI()
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"]
)

@app.get("/")
def root():
    return {"message": "Smart Resume Analyzer Backend is Running!"}

@app.post("/candidate_mode/")
async def candidate_mode(
    resume: UploadFile = File(...),
    job_description: str = Form(...),
    candidate_experience: Optional[float] = Form(None)
):
    try:
        resume_text = extract_text(resume)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    result = compute_scores(resume_text, job_description, candidate_experience)
    return result

@app.post("/recruiter_mode/")
async def recruiter_mode(
    resumes: List[UploadFile] = File(...),
    job_description: str = Form(...),
    min_fit_score: Optional[float] = Form(0),
    min_experience: Optional[float] = Form(0),
    required_skills: Optional[str] = Form("")
):
    required_skills_list = [s.strip().lower() for s in required_skills.split(",") if s.strip()]
    processed = []
    errors = []

    for file in resumes:
        try:
            text = extract_text(file)
        except ValueError as e:
            errors.append({"filename": file.filename, "error": str(e)})
            continue

        score_data = compute_scores(text, job_description)
        try:
            if min_fit_score is not None and float(score_data["fit_score"]) < float(min_fit_score):
                continue
        except Exception:
            pass

        try:
            if min_experience is not None and float(score_data.get("experience", 0)) < float(min_experience):
                continue
        except Exception:
            pass

        if required_skills_list:
            matching_lower = [s.lower() for s in score_data["matching_skills"]]
            if not all(req.lower() in matching_lower for req in required_skills_list):
                continue

        processed.append({
            "filename": file.filename,
            **score_data
        })

    processed_sorted = sorted(processed, key=lambda x: x.get("fit_score", 0), reverse=True)
    return {
        "total_uploaded": len(resumes),
        "processed_count": len(processed_sorted),
        "errors": errors,
        "results": processed_sorted
    }
