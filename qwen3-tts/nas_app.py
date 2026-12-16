from __future__ import annotations

import html
import json
import os
import re
import sqlite3
import threading
import time
import uuid
import wave
import gc
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field


ROOT = Path(__file__).resolve().parent
DATA_ROOT = Path(os.environ.get("TTS_DATA_ROOT", ROOT / "data")).expanduser().resolve()
AUDIO_ROOT = DATA_ROOT / "audio"
DATABASE_URL = os.environ.get("TTS_DATABASE_URL", "").strip()
DATABASE_SCHEMA = os.environ.get("TTS_DATABASE_SCHEMA", "tts_service")
MAX_HISTORY = int(os.environ.get("TTS_MAX_HISTORY", "5000"))
MODEL_IDS = {
    "0.6B": "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice",
    "1.7B": "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
}
VOICES = {
    "Serena": "温柔女声",
    "Vivian": "明亮女声",
    "Uncle_Fu": "成熟男声",
    "Ryan": "英文男声",
    "Aiden": "美式男声",
    "Ono_Anna": "日语女声",
    "Sohee": "韩语女声",
    "Eric": "四川男声",
    "Dylan": "北京男声",
}
LANGUAGES = ["Auto", "Chinese", "English", "Japanese", "Korean", "German", "French", "Russian", "Portuguese", "Spanish", "Italian"]

DATA_ROOT.mkdir(parents=True, exist_ok=True)
AUDIO_ROOT.mkdir(parents=True, exist_ok=True)
MODEL_LOCK = threading.Lock()
INFERENCE_LOCK = threading.Lock()
MODEL_CACHE: dict[str, Any] = {}
ACTIVE_MODEL_ID: str | None = None


class SynthesisRequest(BaseModel):
    text: str = Field(min_length=1, max_length=20_000)
    model: str = "0.6B"
    speaker: str = "Serena"
    voice: str | None = None
    language: str = "Auto"
    instruct: str = Field(default="", max_length=500)
    speed: float = Field(default=1.0, ge=0.5, le=2.0)


class GenerationStore:
    def __init__(self) -> None:
        if DATABASE_URL:
            import psycopg
            from psycopg.rows import dict_row

            self.psycopg = psycopg
            self.dict_row = dict_row
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", DATABASE_SCHEMA):
                raise ValueError("TTS_DATABASE_SCHEMA must be a simple SQL identifier")
            with self.connection() as connection:
                with connection.cursor() as cursor:
                    cursor.execute(f'CREATE SCHEMA IF NOT EXISTS "{DATABASE_SCHEMA}"')
                    cursor.execute(
                        f'''CREATE TABLE IF NOT EXISTS "{DATABASE_SCHEMA}".generations (
                            id TEXT PRIMARY KEY,
                            text TEXT NOT NULL,
                            model TEXT NOT NULL,
                            speaker TEXT NOT NULL,
                            language TEXT NOT NULL,
                            instruct TEXT NOT NULL DEFAULT '',
                            audio_path TEXT NOT NULL,
                            duration DOUBLE PRECISION NOT NULL,
                            sample_rate INTEGER NOT NULL,
                            created_at DOUBLE PRECISION NOT NULL
                        )'''
                    )
                    cursor.execute(
                        f'''CREATE INDEX IF NOT EXISTS generations_created_idx
                            ON "{DATABASE_SCHEMA}".generations (created_at DESC)'''
                    )
            self.kind = "postgresql"
        else:
            self.sqlite_path = DATA_ROOT / "history.sqlite3"
            with self.connection() as connection:
                connection.execute(
                    """CREATE TABLE IF NOT EXISTS generations (
                        id TEXT PRIMARY KEY,
                        text TEXT NOT NULL,
                        model TEXT NOT NULL,
                        speaker TEXT NOT NULL,
                        language TEXT NOT NULL,
                        instruct TEXT NOT NULL DEFAULT '',
                        audio_path TEXT NOT NULL,
                        duration REAL NOT NULL,
                        sample_rate INTEGER NOT NULL,
                        created_at REAL NOT NULL
                    )"""
                )
                connection.execute("CREATE INDEX IF NOT EXISTS generations_created_idx ON generations(created_at DESC)")
            self.kind = "sqlite"

    @contextmanager
    def connection(self):
        if DATABASE_URL:
            with self.psycopg.connect(DATABASE_URL, row_factory=self.dict_row) as connection:
                yield connection
        else:
            connection = sqlite3.connect(self.sqlite_path)
            connection.row_factory = sqlite3.Row
            try:
                yield connection
                connection.commit()
            finally:
                connection.close()

    def insert(self, item: dict[str, Any]) -> None:
        if DATABASE_URL:
            with self.connection() as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        f'''INSERT INTO "{DATABASE_SCHEMA}".generations
                            (id,text,model,speaker,language,instruct,audio_path,duration,sample_rate,created_at)
                            VALUES (%(id)s,%(text)s,%(model)s,%(speaker)s,%(language)s,%(instruct)s,
                            %(audio_path)s,%(duration)s,%(sample_rate)s,%(created_at)s)''', item
                    )
        else:
            with self.connection() as connection:
                connection.execute(
                    """INSERT INTO generations
                    (id,text,model,speaker,language,instruct,audio_path,duration,sample_rate,created_at)
                    VALUES (:id,:text,:model,:speaker,:language,:instruct,:audio_path,:duration,:sample_rate,:created_at)""",
                    item,
                )

    def list(self, limit: int, offset: int) -> list[dict[str, Any]]:
        if DATABASE_URL:
            with self.connection() as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        f'''SELECT id,text,model,speaker,language,instruct,duration,sample_rate,created_at
                            FROM "{DATABASE_SCHEMA}".generations ORDER BY created_at DESC LIMIT %s OFFSET %s''',
                        (limit, offset),
                    )
                    return [dict(row) for row in cursor.fetchall()]
        with self.connection() as connection:
            rows = connection.execute(
                "SELECT id,text,model,speaker,language,instruct,duration,sample_rate,created_at FROM generations ORDER BY created_at DESC LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
            return [dict(row) for row in rows]

    def get(self, item_id: str) -> dict[str, Any] | None:
        if DATABASE_URL:
            with self.connection() as connection:
                with connection.cursor() as cursor:
                    cursor.execute(f'SELECT * FROM "{DATABASE_SCHEMA}".generations WHERE id = %s', (item_id,))
                    row = cursor.fetchone()
                    return dict(row) if row else None
        with self.connection() as connection:
            row = connection.execute("SELECT * FROM generations WHERE id = ?", (item_id,)).fetchone()
            return dict(row) if row else None

    def delete(self, item_id: str) -> dict[str, Any] | None:
        item = self.get(item_id)
        if not item:
            return None
        if DATABASE_URL:
            with self.connection() as connection:
                with connection.cursor() as cursor:
                    cursor.execute(f'DELETE FROM "{DATABASE_SCHEMA}".generations WHERE id = %s', (item_id,))
        else:
            with self.connection() as connection:
                connection.execute("DELETE FROM generations WHERE id = ?", (item_id,))
        return item


store = GenerationStore()
app = FastAPI(title="NAS Qwen3-TTS Shared Service", version="1.0.0")


def load_model(model_key: str):
    global ACTIVE_MODEL_ID, MODEL_CACHE
    if model_key not in MODEL_IDS:
        raise HTTPException(status_code=400, detail="model must be 0.6B or 1.7B")
    model_id = MODEL_IDS[model_key]
    with MODEL_LOCK:
        if ACTIVE_MODEL_ID == model_id and model_key in MODEL_CACHE:
            return MODEL_CACHE[model_key]
        MODEL_CACHE.clear()
        gc.collect()
        try:
            import torch
            from huggingface_hub import snapshot_download
            from qwen_tts import Qwen3TTSModel

            torch.set_num_threads(max(1, int(os.environ.get("OMP_NUM_THREADS", "8"))))
            model_path = snapshot_download(
                repo_id=model_id,
                cache_dir=os.environ.get("HF_HUB_CACHE"),
                local_files_only=True,
            )
            model = Qwen3TTSModel.from_pretrained(
                model_path,
                device_map="cpu",
                dtype=torch.float32,
                attn_implementation="eager",
                local_files_only=True,
                cache_dir=os.environ.get("HF_HUB_CACHE"),
            )
            MODEL_CACHE[model_key] = model
            ACTIVE_MODEL_ID = model_id
            return model
        except Exception as exc:
            ACTIVE_MODEL_ID = None
            MODEL_CACHE.clear()
            gc.collect()
            raise HTTPException(status_code=503, detail=f"模型加载失败：{exc}") from exc


def public_item(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": item["id"],
        "text": item["text"],
        "model": item["model"],
        "speaker": item["speaker"],
        "language": item["language"],
        "instruct": item["instruct"],
        "duration": float(item["duration"]),
        "sampleRate": int(item["sample_rate"]),
        "createdAt": float(item["created_at"]),
        "audioUrl": f"/api/history/{item['id']}/audio",
    }


@app.get("/healthz")
def healthz():
    return {"status": "ok", "engine": "Qwen3-TTS", "models": list(MODEL_IDS), "database": store.kind}


@app.get("/api/models")
def models():
    return {"models": [{"id": key, "name": key, "modelId": value} for key, value in MODEL_IDS.items()]}


@app.get("/api/voices")
def voices():
    return {"voices": [{"id": key, "name": key, "description": label} for key, label in VOICES.items()], "languages": LANGUAGES}


def create_generation(request: SynthesisRequest) -> dict[str, Any]:
    text = request.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="text cannot be empty")
    if request.model not in MODEL_IDS:
        raise HTTPException(status_code=400, detail="model must be 0.6B or 1.7B")
    speaker = request.voice or request.speaker
    speaker = next((name for name in VOICES if name.lower() == speaker.lower()), speaker)
    if speaker not in VOICES:
        raise HTTPException(status_code=400, detail="unsupported speaker")
    requested_language = request.language or "Auto"
    if requested_language not in LANGUAGES:
        raise HTTPException(status_code=400, detail="unsupported language")
    with INFERENCE_LOCK:
        model = load_model(request.model)
        try:
            language = None if requested_language == "Auto" else requested_language
            wavs, sample_rate = model.generate_custom_voice(
                text=text,
                speaker=speaker,
                language=language,
                instruct=request.instruct or None,
            )
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"语音生成失败：{exc}") from exc
    samples = np.asarray(wavs[0], dtype=np.float32)
    if request.speed != 1.0 and samples.size > 1:
        target_size = max(1, round(samples.size / request.speed))
        samples = np.interp(
            np.linspace(0, samples.size - 1, target_size),
            np.arange(samples.size),
            samples,
        ).astype(np.float32)
    generation_id = str(uuid.uuid4())
    relative_path = Path("audio") / f"{generation_id}.wav"
    audio_path = DATA_ROOT / relative_path
    sf.write(str(audio_path), samples, sample_rate, format="WAV", subtype="PCM_16")
    with wave.open(str(audio_path), "rb") as stream:
        duration = stream.getnframes() / stream.getframerate()
    item = {
        "id": generation_id,
        "text": text,
        "model": request.model,
        "speaker": speaker,
        "language": requested_language,
        "instruct": request.instruct.strip(),
        "audio_path": str(relative_path),
        "duration": duration,
        "sample_rate": int(sample_rate),
        "created_at": time.time(),
    }
    try:
        store.insert(item)
    except Exception:
        audio_path.unlink(missing_ok=True)
        raise
    return item


@app.post("/api/synthesize")
def synthesize(request: SynthesisRequest):
    return public_item(create_generation(request))


@app.post("/synthesize")
def synthesize_audio(request: SynthesisRequest):
    item = create_generation(request)
    path = (DATA_ROOT / item["audio_path"]).resolve()
    return FileResponse(
        path,
        media_type="audio/wav",
        filename=f"qwen3-tts-{item['id']}.wav",
        headers={"X-TTS-Generation-Id": item["id"]},
    )


@app.get("/api/history")
def history(limit: int = Query(default=50, ge=1, le=200), offset: int = Query(default=0, ge=0)):
    return {"items": [public_item(item) for item in store.list(limit, offset)], "limit": limit, "offset": offset}


@app.get("/api/history/{item_id}/audio")
def audio(item_id: str):
    item = store.get(item_id)
    if not item:
        raise HTTPException(status_code=404, detail="generation not found")
    path = (DATA_ROOT / item["audio_path"]).resolve()
    if not path.is_relative_to(AUDIO_ROOT):
        raise HTTPException(status_code=404, detail="audio not found")
    if not path.is_file():
        raise HTTPException(status_code=404, detail="audio file missing")
    return FileResponse(path, media_type="audio/wav", filename=f"qwen3-tts-{item_id}.wav")


@app.delete("/api/history/{item_id}")
def delete_history(item_id: str):
    item = store.delete(item_id)
    if not item:
        raise HTTPException(status_code=404, detail="generation not found")
    path = (DATA_ROOT / item["audio_path"]).resolve()
    if path.is_relative_to(AUDIO_ROOT):
        path.unlink(missing_ok=True)
    return {"deleted": item_id}


@app.get("/", response_class=HTMLResponse)
def demo():
    return HTMLResponse(PAGE)


PAGE = r'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Qwen3-TTS 语音服务</title>
<style>
:root{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;color:#202a36;background:#f4f6f8;font-synthesis:none}*{box-sizing:border-box}body{margin:0;height:100vh;overflow:hidden}button,select,textarea,input{font:inherit}button{cursor:pointer}.app{height:100vh;display:grid;grid-template-columns:340px minmax(0,1fr)}.history{background:#fff;border-right:1px solid #d8dee6;display:flex;flex-direction:column;min-height:0}.history-head{padding:22px 18px 14px;border-bottom:1px solid #e4e8ed}.history-head h1{font-size:18px;margin:0 0 4px}.history-head p{font-size:12px;color:#6d7784;margin:0}.history-list{overflow:auto;overscroll-behavior:contain;padding:8px}.history-item{padding:12px;border-bottom:1px solid #edf0f3;cursor:pointer}.history-item:hover,.history-item.active{background:#f1f6fb}.history-item p{font-size:13px;line-height:1.5;margin:0 0 8px;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden;overflow-wrap:anywhere}.meta{color:#737e8b;font-size:11px;display:flex;gap:8px;flex-wrap:wrap}.history-item audio{width:100%;height:34px;margin-top:8px}.empty{padding:24px 12px;color:#737e8b;font-size:13px;text-align:center}.more{margin:8px 12px 14px;padding:8px;background:white;border:1px solid #ccd4de;border-radius:6px}.main{padding:28px 34px;overflow:auto;min-width:0}.content{max-width:900px;margin:0 auto}.title{display:flex;align-items:baseline;gap:12px;border-bottom:1px solid #dce2e9;padding-bottom:18px;margin-bottom:22px}.title h2{font-size:21px;margin:0}.title span{font-size:12px;color:#697584}.field{margin-bottom:17px}.field label{display:block;font-size:13px;font-weight:600;margin-bottom:7px}.field textarea{display:block;width:100%;min-height:195px;resize:vertical;border:1px solid #c7d0da;border-radius:6px;padding:12px;line-height:1.6;background:white}.controls{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px}.field select,.field input{width:100%;padding:10px;border:1px solid #c7d0da;border-radius:6px;background:white}.actions{display:flex;gap:10px;align-items:center}.primary{border:0;border-radius:6px;background:#2463a6;color:white;padding:11px 18px}.primary:disabled{opacity:.55;cursor:wait}.status{font-size:13px;color:#647182}.result{margin-top:24px;border-top:1px solid #dce2e9;padding-top:18px}.result h3{font-size:14px;margin:0 0 10px}.result audio{width:min(100%,680px)}.result a{margin-left:10px;font-size:13px;color:#205f9f}.error{color:#b42318}.instruct{display:none}.instruct.show{display:block}@media(max-width:760px){body{height:auto;min-height:100vh;overflow:auto}.app{height:auto;min-height:100vh;display:flex;flex-direction:column}.history{order:2;min-height:300px;border-right:0;border-top:1px solid #d8dee6}.history-list{max-height:420px}.main{padding:20px 16px;order:1}.controls{grid-template-columns:1fr}.title{align-items:flex-start;flex-direction:column;gap:5px}}
</style></head><body><div class="app"><aside class="history"><div class="history-head"><h1>生成记录</h1><p id="count">载入中</p></div><div id="history" class="history-list"></div><button id="more" class="more" hidden>加载更多</button></aside><main class="main"><section class="content"><div class="title"><h2>Qwen3-TTS</h2><span>群晖 NAS 本地推理 · 共享语音服务</span></div><div class="field"><label for="text">合成文本</label><textarea id="text" maxlength="20000">你好，欢迎使用 NAS 上统一部署的 Qwen3-TTS 语音生成服务。</textarea></div><div class="controls"><div class="field"><label for="model">模型</label><select id="model"><option value="0.6B">Qwen3-TTS 0.6B</option><option value="1.7B">Qwen3-TTS 1.7B</option></select></div><div class="field"><label for="speaker">音色</label><select id="speaker"></select></div><div class="field"><label for="language">语言</label><select id="language"></select></div></div><div class="field"><label for="instruct">语气指令</label><input id="instruct" maxlength="500" placeholder="可选，例如：用温柔、平静的语气朗读"></div><div class="actions"><button id="generate" class="primary">生成语音</button><span id="status" class="status">两个模型会按选择加载；切换时会释放上一模型。</span></div><section class="result" id="result" hidden><h3>最近生成</h3><audio id="audio" controls></audio><a id="download" download>下载 WAV</a></section></section></main></div>
<script>
let offset=0,activeId=null;const limit=50;const $=s=>document.querySelector(s);const historyBox=$('#history'),status=$('#status');
async function request(url,options){const r=await fetch(url,options);if(!r.ok){const body=await r.json().catch(()=>({}));throw new Error(body.detail||r.statusText)}return r.json()}
async function loadOptions(){const data=await request('/api/voices');$('#speaker').innerHTML=data.voices.map(v=>`<option value="${v.id}">${v.name} · ${v.description}</option>`).join('');$('#language').innerHTML=data.languages.map(v=>`<option value="${v}">${v==='Auto'?'自动识别':v}</option>`).join('')}
function dateLabel(ts){return new Date(ts*1000).toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'})}
function card(item){const node=document.createElement('article');node.className='history-item'+(item.id===activeId?' active':'');node.dataset.id=item.id;const text=document.createElement('p');text.textContent=item.text;const meta=document.createElement('div');meta.className='meta';meta.textContent=`${item.model} · ${item.speaker} · ${item.duration.toFixed(1)} 秒 · ${dateLabel(item.createdAt)}`;const player=document.createElement('audio');player.controls=true;player.preload='none';player.src=item.audioUrl;player.addEventListener('click',e=>e.stopPropagation());const actions=document.createElement('div');actions.className='meta';const del=document.createElement('button');del.type='button';del.textContent='删除';del.style.cssText='margin-top:8px;border:0;background:none;color:#8b3030;padding:0;font-size:12px';del.onclick=async e=>{e.stopPropagation();if(!confirm('删除这条语音记录和音频文件？'))return;await request(`/api/history/${item.id}`,{method:'DELETE'});node.remove();$('#count').textContent='历史记录';};node.onclick=()=>{activeId=item.id;document.querySelectorAll('.history-item').forEach(x=>x.classList.toggle('active',x===node));$('#audio').src=item.audioUrl;$('#download').href=item.audioUrl;$('#result').hidden=false};node.append(text,meta,player,del);return node}
async function loadHistory(reset=false){if(reset){offset=0;historyBox.replaceChildren()}const data=await request(`/api/history?limit=${limit}&offset=${offset}`);data.items.forEach(x=>historyBox.append(card(x)));offset+=data.items.length;$('#more').hidden=data.items.length<limit;$('#count').textContent=`${offset} 条记录` ;if(!offset)historyBox.innerHTML='<div class="empty">还没有生成记录</div>'}
$('#more').onclick=()=>loadHistory();$('#generate').onclick=async()=>{const button=$('#generate');button.disabled=true;status.classList.remove('error');status.textContent='正在加载模型并生成，请稍候…';try{const item=await request('/api/synthesize',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({text:$('#text').value,model:$('#model').value,speaker:$('#speaker').value,language:$('#language').value,instruct:$('#instruct').value})});activeId=item.id;$('#audio').src=item.audioUrl;$('#download').href=item.audioUrl;$('#result').hidden=false;status.textContent=`生成完成，音频 ${item.duration.toFixed(1)} 秒`;await loadHistory(true)}catch(e){status.textContent=e.message;status.classList.add('error')}finally{button.disabled=false}};
loadOptions().then(()=>loadHistory(true)).catch(e=>{status.textContent=e.message;status.classList.add('error')});
</script></body></html>'''


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=os.environ.get("HOST", "0.0.0.0"), port=int(os.environ.get("PORT", "7862")))
