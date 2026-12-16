import io
import json
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel

from melo.api import TTS


app = FastAPI(title="MeloTTS 中文女声")


def _load_model():
    model_root = os.getenv("MELO_MODEL_ROOT")
    if not model_root:
        return TTS(language="ZH", device="auto")
    root = Path(model_root).expanduser().resolve()
    snapshot = next((root / "snapshots").glob("*/"))
    config_path = root / "nas-config.json"
    config = json.loads((snapshot / "config.json").read_text(encoding="utf-8"))
    # Chinese narration does not need the optional multilingual BERT branch.
    config.setdefault("data", {})["disable_bert"] = True
    config_path.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
    return TTS(language="ZH", device="cpu", config_path=str(config_path), ckpt_path=str(snapshot / "checkpoint.pth"))


model = _load_model()
speakers = dict(model.hps.data.spk2id.items())
SPEAKER_LABELS = {
    "ZH": "中文女声（MeloTTS·ZH）",
}


class SynthesisRequest(BaseModel):
    text: str
    speaker: str = "ZH"
    speed: float = 1.0


@app.get("/health")
def health():
    return {"status": "ok", "engine": "MeloTTS", "speakers": list(SPEAKER_LABELS)}


@app.get("/voices")
def voices():
    return {"voices": list(SPEAKER_LABELS), "labels": SPEAKER_LABELS}


@app.get("/", response_class=HTMLResponse)
def index():
    voice_options = "".join(
        f'<option value="{voice}">{label}</option>'
        for voice, label in SPEAKER_LABELS.items()
    )
    return f"""<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>MeloTTS 中文女声</title>
<style>
body{{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;max-width:780px;margin:40px auto;padding:0 20px;color:#202124}}
h1{{font-size:28px}} textarea{{width:100%;min-height:150px;padding:12px;font-size:16px;box-sizing:border-box}}
select,input,button{{font-size:16px;padding:9px;margin-top:10px}} select{{min-width:180px}}
button{{cursor:pointer;margin-left:8px}} audio{{display:block;margin-top:20px;width:100%}} .muted{{color:#5f6368}}
</style>
<h1>MeloTTS 中文女声生成</h1>
<p class="muted">当前统一使用 MeloTTS 中文女声，适合小说旁白和视频配音。</p>
<label>音色：<select id="speaker">{voice_options}</select></label>
<label>语速：<input id="speed" type="number" min="0.5" max="2" step="0.1" value="1"></label>
<textarea id="text">这是一段中文小说朗读测试。</textarea>
<button id="go">生成并播放</button>
<p id="status" class="muted"></p><audio id="audio" controls></audio>
<script>
const button=document.getElementById('go'), status=document.getElementById('status'), audio=document.getElementById('audio');
button.onclick=async()=>{{const text=document.getElementById('text').value.trim();if(!text)return;button.disabled=true;const speaker=document.getElementById('speaker').value;status.textContent=speaker==='COSYVOICE_ZH_MALE'?'正在生成男声，CPU 合成约需 1–2 分钟，请保持页面打开...':'正在生成...';const controller=new AbortController();const timer=setTimeout(()=>controller.abort(),180000);try{{const r=await fetch('/synthesize',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{text,speaker,speed:Number(document.getElementById('speed').value)}}),signal:controller.signal}});if(!r.ok)throw new Error(await r.text());const blob=await r.blob();audio.src=URL.createObjectURL(blob);audio.controls=true;status.textContent='生成完成，请点击播放器播放';}}catch(e){{status.textContent=e.name==='AbortError'?'生成超时，请缩短文本后重试':'生成失败：'+e.message;}}finally{{clearTimeout(timer);button.disabled=false;}}}};
</script>
"""


@app.post("/synthesize")
def synthesize(request: SynthesisRequest):
    text = request.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="文本不能为空")
    if request.speaker not in SPEAKER_LABELS:
        raise HTTPException(status_code=400, detail="音色不存在")
    if not 0.5 <= request.speed <= 2:
        raise HTTPException(status_code=400, detail="语速必须在 0.5 到 2 之间")
    output = io.BytesIO()
    model.tts_to_file(
        text,
        speakers[request.speaker],
        output,
        speed=request.speed,
        format="wav",
    )
    output.seek(0)
    return StreamingResponse(output, media_type="audio/wav")
