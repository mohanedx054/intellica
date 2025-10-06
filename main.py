import os
import io
import uuid
import shutil
from typing import List, Optional
from fastapi import FastAPI, UploadFile, File, Form
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from dotenv import load_dotenv
import requests
from docx import Document
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from pdfminer.high_level import extract_text

load_dotenv()

app = FastAPI(title="Intellica Backend")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_ENDPOINT = os.getenv("GEMINI_ENDPOINT")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")

TMP_DIR = "tmp_intellica"
os.makedirs(TMP_DIR, exist_ok=True)

class GenerateResponse(BaseModel):
    id: str
    text: str
    sources: List[str] = []

def extract_text_from_pdf(path):
    try:
        text = extract_text(path)
        return text
    except Exception as e:
        print("pdf extract error:", e)
        return ""

def extract_text_from_docx(path):
    try:
        doc = Document(path)
        full = []
        for p in doc.paragraphs:
            full.append(p.text)
        return "\n".join(full)
    except Exception as e:
        print("docx extract error:", e)
        return ""

def save_upload(upload: UploadFile, dest_folder=TMP_DIR):
    fname = f"{uuid.uuid4().hex}_{upload.filename}"
    fpath = os.path.join(dest_folder, fname)
    with open(fpath, "wb") as f:
        shutil.copyfileobj(upload.file, f)
    return fpath

def call_model(prompt: str, system_prompt: Optional[str]=None, model="gpt-3.5") -> str:
    if GEMINI_API_KEY and GEMINI_ENDPOINT:
        try:
            payload = {
                "prompt": (system_prompt + "\n\n" + prompt) if system_prompt else prompt,
                "max_tokens": 1200,
                "temperature": 0.2,
            }
            headers = {"Authorization": f"Bearer {GEMINI_API_KEY}", "Content-Type": "application/json"}
            resp = requests.post(GEMINI_ENDPOINT, json=payload, headers=headers, timeout=60)
            resp.raise_for_status()
            data = resp.json()
            return data.get("content") or data.get("result") or data.get("text") or str(data)
        except Exception as e:
            print("Gemini call failed:", e)

    if OPENAI_API_KEY:
        try:
            headers = {"Authorization": f"Bearer {OPENAI_API_KEY}", "Content-Type": "application/json"}
            body = {
                "model": "gpt-3.5-turbo",
                "messages": [
                    {"role":"system","content": system_prompt or "You are a helpful assistant."},
                    {"role":"user","content": prompt}
                ],
                "max_tokens": 1500,
                "temperature": 0.2,
            }
            resp = requests.post("https://api.openai.com/v1/chat/completions", json=body, headers=headers, timeout=60)
            resp.raise_for_status()
            j = resp.json()
            return j["choices"][0]["message"]["content"]
        except Exception as e:
            print("OpenAI call failed:", e)

    return "No model provider configured. Set GEMINI_API_KEY and/or OPENAI_API_KEY in environment."

def humanize_text(text: str) -> str:
    prompt = (
        "Paraphrase the following text into a more natural human-like tone while preserving meaning. Do not add new facts.\n\n"
        f"Text:\n{text}"
    )
    out = call_model(prompt, system_prompt="You are a helpful copy editor.")
    if out and "No model" not in out:
        return out
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    import random
    random.shuffle(lines)
    return "\n\n".join(lines[:len(lines)])

def anti_plagiarism_rewrite(text: str) -> str:
    prompt = (
        "Rewrite the following text to avoid direct copying from sources while retaining meaning. Mark direct quotes if any.\n\n"
        f"Text:\n{text}"
    )
    out = call_model(prompt, system_prompt="You are an academic paraphraser.")
    if out and "No model" not in out:
        return out
    return text

def format_text(text: str, style: str = "chatgpt") -> str:
    if style == "apa":
        prompt = (
            "Format the following content into an academic paper structure using APA style headings and a references list at the end.\n\n"
            f"Content:\n{text}"
        )
        out = call_model(prompt, system_prompt="You are an academic formatter following APA style.")
        if out:
            return out
        else:
            return text
    else:
        try:
            prompt = "Format the following content as a short research paper with sections: Introduction, Literature Review, Methodology, Results, Conclusion.\n\n" + text
            out = call_model(prompt, system_prompt="You are a helpful formatter.")
            if out:
                return out
        except:
            pass
        return text

def create_docx_from_text(text: str) -> bytes:
    doc = Document()
    for line in text.splitlines():
        if line.strip() == "":
            doc.add_paragraph("")
        else:
            doc.add_paragraph(line)
    bio = io.BytesIO()
    doc.save(bio)
    bio.seek(0)
    return bio.read()

def create_pdf_from_text(text: str) -> bytes:
    bio = io.BytesIO()
    c = canvas.Canvas(bio, pagesize=A4)
    width, height = A4
    margin = 40
    y = height - margin
    lines = text.splitlines()
    textobject = c.beginText(margin, y)
    textobject.setFont("Helvetica", 11)
    for line in lines:
        if textobject.getY() < 50:
            c.drawText(textobject)
            c.showPage()
            textobject = c.beginText(margin, height - margin)
            textobject.setFont("Helvetica", 11)
        textobject.textLine(line)
    c.drawText(textobject)
    c.save()
    bio.seek(0)
    return bio.read()

@app.post("/generate", response_model=GenerateResponse)
async def generate(
    idea: str = Form(...),
    source_mode: str = Form(...),
    format_style: str = Form(...),
    files: Optional[List[UploadFile]] = File(None),
):
    extracted_text = ""
    sources = []
    if source_mode == "attached" and files:
        for f in files:
            path = save_upload(f)
            text = ""
            if f.filename.lower().endswith(".pdf"):
                text = extract_text_from_pdf(path)
            elif f.filename.lower().endswith((".doc", ".docx")):
                text = extract_text_from_docx(path)
            else:
                try:
                    text = open(path, "r", encoding="utf-8", errors="ignore").read()
                except:
                    text = ""
            if text:
                extracted_text += "\n\n" + text
                sources.append(f.filename)

    if source_mode == "external":
        prompt = (
            f"Write an academic research paper about the following topic: {idea}\n\n"
            "Use reliable online sources (do not use Wikipedia). Write an introduction, literature review, methodology, results, conclusion, and add a references list at the end. Be concise and direct."
        )
    else:
        prompt = (
            f"Write an academic research paper about the following topic: {idea}\n\n"
            "The available references are attached in the uploaded files. Use only those files as references and do not fetch external web sources."
        )
        if extracted_text:
            prompt += "\n\nExtracted content from files:\n" + extracted_text[:2000]

    base = call_model(prompt)
    rewritten = anti_plagiarism_rewrite(base)
    humanized = humanize_text(rewritten)
    final_text = format_text(humanized, style=format_style)

    resp_id = uuid.uuid4().hex
    if source_mode == "attached":
        final_sources = sources if sources else []
    else:
        final_sources = ["(web sources will be listed here in the final version)"]

    return GenerateResponse(id=resp_id, text=final_text, sources=final_sources)

from fastapi.responses import Response

@app.post("/export/docx")
async def export_docx(payload: dict):
    text = payload.get("text", "")
    if not text:
        return {"error": "no text"}
    docb = create_docx_from_text(text)
    return Response(content=docb, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document", headers={
        "Content-Disposition": "attachment; filename=Intellica_research.docx"
    })

@app.post("/export/pdf")
async def export_pdf(payload: dict):
    text = payload.get("text", "")
    if not text:
        return {"error": "no text"}
    pdfb = create_pdf_from_text(text)
    return Response(content=pdfb, media_type="application/pdf", headers={
        "Content-Disposition": "attachment; filename=Intellica_research.pdf"
    })
