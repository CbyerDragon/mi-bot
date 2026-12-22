from __future__ import annotations

import base64
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.services.deepseek_chat import ask_deepseek
from app.services.volc_asr import transcribe_audio_bytes
from app.services.volc_tts import synthesize_to_audio_base64

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

app = FastAPI(title="ASR -> DeepSeek -> TTS Demo")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class TextChatRequest(BaseModel):
    text: str


@app.get("/")
async def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.post("/api/voice-chat")
async def voice_chat(audio: UploadFile = File(...)):
    try:
        audio_bytes = await audio.read()
        user_text = await transcribe_audio_bytes(audio_bytes)
        reply = await ask_deepseek(user_text)
        audio_b64, audio_mime, tts_status = await synthesize_to_audio_base64(reply)
        return {
            "user_text": user_text,
            "reply": reply,
            "audio_base64": audio_b64,
            "audio_mime": audio_mime,
            "tts_status": tts_status,
        }
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/text-chat")
async def text_chat(req: TextChatRequest):
    try:
        reply = await ask_deepseek(req.text)
        audio_b64, audio_mime, tts_status = await synthesize_to_audio_base64(reply)
        return {
            "user_text": req.text,
            "reply": reply,
            "audio_base64": audio_b64,
            "audio_mime": audio_mime,
            "tts_status": tts_status,
        }
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
