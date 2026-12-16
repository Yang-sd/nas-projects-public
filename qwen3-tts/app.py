import io
import os
import threading
import wave
from html import escape
from pathlib import Path

import mlx.core as mx
import numpy as np
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, StreamingResponse
from mlx_audio.tts.utils import load_model
from pydantic import BaseModel, Field

for line in (Path(__file__).parent / ".env").read_text(encoding="utf-8").splitlines() if (Path(__file__).parent / ".env").exists() else []:
    key, separator, value = line.partition("=")
    if separator and key.strip() and not key.lstrip().startswith("#"):
        os.environ.setdefault(key.strip(), value.strip().strip("\"'"))

MODEL_ID = os.environ.get("QWEN3_TTS_MODEL", "mlx-community/Qwen3-TTS-12Hz-1.7B-CustomVoice-bf16")
SAMPLE_RATE = 24000
MODEL = None
MODEL_LOCK = threading.Lock()
INFERENCE_LOCK = threading.Lock()
VOICE_OPTIONS = {"Serena / 苏瑶": "serena", "Vivian / 十三": "vivian", "Uncle Fu / 傅叔": "uncle_fu", "Ryan / 甜茶": "ryan", "Aiden / 艾登": "aiden", "Ono Anna / 小野杏": "ono_anna", "Sohee / 素熙": "sohee", "Eric / 四川-程川": "eric", "Dylan / 北京-晓东": "dylan"}
LANGUAGE_MAP = {"Auto / 自动": None, "auto": None, "English / 英文": "English", "Chinese / 中文": "Chinese", "German / 德语": "German", "Italian / 意大利语": "Italian", "Portuguese / 葡萄牙语": "Portuguese", "Spanish / 西班牙语": "Spanish", "Japanese / 日语": "Japanese", "Korean / 韩语": "Korean", "French / 法语": "French", "Russian / 俄语": "Russian"}

def get_model():
    global MODEL
    if MODEL is None:
        with MODEL_LOCK:
            if MODEL is None:
                MODEL = load_model(MODEL_ID)
    return MODEL

def wav_bytes(audio, speed=1.0):
    audio = np.asarray(audio.tolist() if hasattr(audio, "tolist") else audio, dtype=np.float32)
    audio = np.clip(audio, -1.0, 1.0)
    if speed != 1.0:
        indices = np.arange(0, len(audio), speed, dtype=np.float32)
        audio = np.interp(indices, np.arange(len(audio), dtype=np.float32), audio).astype(np.float32)
    output = io.BytesIO()
    with wave.open(output, "wb") as stream:
        stream.setnchannels(1); stream.setsampwidth(2); stream.setframerate(SAMPLE_RATE)
        stream.writeframes((audio * 32767).astype(np.int16).tobytes())
    return output.getvalue()

class SynthesisRequest(BaseModel):
    text: str = Field(min_length=1, max_length=20_000)
    voice: str | None = None
    speaker: str | None = None
    language: str | None = None
    speed: float = Field(default=1.0, ge=0.5, le=2.0)

def resolve_voice(request):
    value = request.voice or request.speaker or "serena"
    if value == "ZH": value = "serena"
    value = VOICE_OPTIONS.get(value, value)
    if value not in VOICE_OPTIONS.values(): raise HTTPException(status_code=400, detail=f"未知音色：{value}")
    return value

def generate_audio(request):
    text = request.text.strip()
    if not text: raise HTTPException(status_code=400, detail="文本不能为空")
    kwargs = {"text": text, "speaker": resolve_voice(request)}
    language = LANGUAGE_MAP.get(request.language, request.language)
    if language: kwargs["language"] = language
    try:
        with INFERENCE_LOCK:
            result = next(iter(get_model().generate_custom_voice(**kwargs)))
            mx.eval(result.audio)
            return wav_bytes(result.audio, request.speed)
    except HTTPException: raise
    except Exception as exc: raise HTTPException(status_code=500, detail=f"本地模型生成失败：{exc}") from exc

app = FastAPI(title="Qwen3-TTS Local Service", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=[item.strip() for item in os.environ.get("TTS_CORS_ORIGINS", "*").split(",")], allow_methods=["GET", "POST"], allow_headers=["*"])

@app.get("/healthz")
def healthz(): return {"status": "ok", "engine": "Qwen3-TTS", "model": MODEL_ID, "local": True}

@app.get("/voices")
def voices(): return {"voices": list(VOICE_OPTIONS.values()), "labels": VOICE_OPTIONS}

@app.post("/synthesize")
def synthesize(request: SynthesisRequest): return StreamingResponse(io.BytesIO(generate_audio(request)), media_type="audio/wav")

@app.get("/", response_class=HTMLResponse)
def demo():
    options = "".join(f'<option value="{escape(value)}">{escape(label)}</option>' for label, value in VOICE_OPTIONS.items())
    return f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Qwen3-TTS 本地语音服务</title><style>body{{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;max-width:860px;margin:0 auto;padding:42px 20px;color:#18212f;background:#f6f8fb}}main{{background:#fff;border:1px solid #dfe5ec;border-radius:12px;padding:28px;box-shadow:0 12px 35px #1d35570d}}h1{{margin:0 0 8px;font-size:28px}}p{{color:#586579}}textarea{{width:100%;min-height:150px;box-sizing:border-box;padding:13px;border:1px solid #cbd5e1;border-radius:8px;resize:vertical;font:inherit}}.row{{display:flex;gap:12px;align-items:end;margin:14px 0}}label{{display:flex;flex-direction:column;gap:6px;flex:1;color:#425169}}select,button{{font:inherit;padding:10px;border-radius:8px}}select{{border:1px solid #cbd5e1;background:#fff}}button{{border:0;background:#1463e7;color:#fff;cursor:pointer}}button:disabled{{opacity:.6;cursor:wait}}audio{{width:100%;margin-top:20px}}code{{background:#eef2f7;padding:2px 5px;border-radius:4px}}</style><main><h1>Qwen3-TTS 本地语音服务</h1><p>Apple Silicon 本地运行 · 1.7B 模型 · Demo 公网免密访问。</p><textarea id="text">你好，我是本地运行的 Qwen3-TTS。生成过程不会调用云端语音 API。</textarea><div class="row"><label>音色<select id="voice">{options}</select></label><label>语言<select id="language"><option value="">自动识别</option><option>Chinese</option><option>English</option><option>Japanese</option><option>Korean</option></select></label><button id="go">生成语音</button></div><p id="status">模型首次加载可能需要一些时间。</p><audio id="audio" controls></audio></main><script>const go=document.querySelector('#go'),status=document.querySelector('#status'),audio=document.querySelector('#audio');go.onclick=async()=>{{const text=document.querySelector('#text').value.trim();if(!text)return;go.disabled=true;status.textContent='正在本地生成，请稍候…';try{{const r=await fetch('/synthesize',{{method:'POST',headers:{{'content-type':'application/json'}},body:JSON.stringify({{text,voice:document.querySelector('#voice').value,language:document.querySelector('#language').value}})}});if(!r.ok)throw new Error((await r.json()).detail||r.statusText);audio.src=URL.createObjectURL(await r.blob());status.textContent='生成完成';}}catch(e){{status.textContent='生成失败：'+e.message}}finally{{go.disabled=false}}}};</script></html>'''

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "7860")))
