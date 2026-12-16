"""Run the PC browser suite against an isolated fixture server.

Build web-vue first. Run with the project's Python and Node Playwright on NODE_PATH:
    .venv-fastapi/bin/python tests/desktop_smoke.py
"""
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'src'))
os.environ.pop('NOVEL_DATABASE_URL', None)
os.environ.pop('NOVEL_UNIFIED_AUTH_ENABLED', None)

from ai_novel_studio.service import NovelService
from ai_novel_studio.fastapi_api import create_app
from test_ai_generation import StubProvider, CHAPTER, ENRICH, OUTLINE, REVIEW_LOW, LOGIC_CHECK
import uvicorn, json
class Provider(StubProvider):
    def generate(self, prompt, **options):
        from ai_novel_studio import ProviderResult
        if '模拟模型错误' in prompt:
            raise ValueError('test model failure')
        data = next((value for start,value in [
            ('把用户的灵感扩写',ENRICH), ('根据灵感与现有设定',OUTLINE),
            ('根据作者批注修改',{'replacement':'档案员','rationale':'明确身份'}),
            ('审阅项目资料', REVIEW_LOW), ('只审查 chapterContext',LOGIC_CHECK)]
            if '任务：'+start in prompt),dict(CHAPTER, statePatch={'characters':[{'id':'c1','name':'林岚','status':'alive'}]}))
        return ProviderResult(json.dumps(data,ensure_ascii=False), self.model, 7)
fake = Provider(json.dumps(CHAPTER, ensure_ascii=False))
s = NovelService(ai_providers={'claude':fake,'codex':fake})
s.create_project({'title':'空白测试','premise':'另一部小说'})
p=s.create_project({'title':'长篇交互测试','premise':'仅用于本地验证'})
a=s.add_chapter(p.id,dict(CHAPTER,content='已存档的第一版。'))
s.revise_chapter(p.id,a.id,{'content': '🌙 天仍然是黑的。林岚打开档案柜。\n'+('她又往前走了一步。星光微弱。\n'*200)+'这是最后一行。'})
for i in range(2,33):
    s.add_chapter(p.id,dict(CHAPTER,title=f'测试章节{i}',content=f'测试章节{i}的独立正文。'))
bundle = root / 'web-vue/dist'
if os.getenv('NOVEL_PC_AUDIT'):
    subprocess.run(['node', 'tests/desktop_controls.cjs'], cwd=root, check=True)
    bundle = root / 'output/playwright/desktop/audit-dist'
app = create_app(s, web_root=bundle)
app.state.runtime.ai_retry_delay_seconds = 0.02
server = uvicorn.Server(uvicorn.Config(app, log_level='error'))
with socket.socket() as sock:
    sock.bind(('127.0.0.1', 0))
    worker = threading.Thread(target=server.run, kwargs={'sockets': [sock]}, daemon=True)
    worker.start()
    try:
        for _ in range(150):
            if server.started:
                break
            time.sleep(0.05)
        if not server.started:
            raise RuntimeError('Fixture server failed to start')
        subprocess.run(['node', 'tests/desktop_smoke.cjs', str(sock.getsockname()[1])], cwd=root, check=True)
    finally:
        server.should_exit = True
        worker.join(timeout=5)
