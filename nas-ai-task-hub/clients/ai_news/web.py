from __future__ import annotations

import hashlib
import hmac
import json
import logging
import sqlite3
import threading
import time
import traceback
import uuid
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from .search import ArticleQuery
from .service import NewsService
from .security import SlidingWindowRateLimiter, anonymized_key
from .store import utc_now
from .unified_auth import enabled as unified_auth_enabled
from .unified_auth import login_redirect as unified_login_redirect
from .unified_auth import principal as unified_principal


logger = logging.getLogger(__name__)


FALLBACK_PAGE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>全球新闻观察台</title>
<style>
:root{color-scheme:light;background:#f5f6f7;color:#1f2933;font:14px system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
*{box-sizing:border-box}body{margin:0;min-width:320px}button,input,select{font:inherit}button{cursor:pointer}
header{height:58px;background:#202a34;color:#fff;display:flex;align-items:center;justify-content:space-between;padding:0 22px;position:sticky;top:0;z-index:4}
h1{font-size:18px;margin:0;letter-spacing:0}.connection{font-size:12px;color:#cbd5df}
main{max-width:1440px;margin:auto;padding:18px 22px 32px}.toolbar{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-bottom:16px}
button{border:1px solid #b9c3cc;background:#fff;color:#263746;border-radius:5px;height:34px;padding:0 12px}
button:hover{background:#eef2f5}button.primary{background:#176b5b;border-color:#176b5b;color:#fff}button.primary:hover{background:#125648}
button:disabled{cursor:not-allowed;opacity:.55}.toolbar .spacer{flex:1}.toggle{display:flex;align-items:center;gap:7px;color:#485866}
.rollout{display:flex;align-items:center;gap:8px}.rollout input{width:130px}.rollout output{min-width:36px;text-align:right}
.filter{height:34px;border:1px solid #b9c3cc;border-radius:5px;background:#fff;padding:0 9px;color:#263746}.search{width:220px}
.metrics{display:grid;grid-template-columns:repeat(6,minmax(110px,1fr));gap:10px;margin-bottom:18px}
.metric{background:#fff;border:1px solid #d9e0e5;border-radius:6px;padding:12px;min-height:76px}.metric span{display:block;color:#697985;font-size:12px}.metric strong{display:block;margin-top:7px;font-size:21px;font-weight:650}
.tabs{display:flex;border-bottom:1px solid #cdd6dc;gap:2px}.tab{border:0;border-radius:0;background:transparent;height:40px;padding:0 16px;color:#586875}.tab.active{color:#125e50;border-bottom:2px solid #176b5b;font-weight:650}
.view{display:none;padding-top:14px}.view.active{display:block}.section-head{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:10px}.section-head h2{font-size:15px;margin:0}
.table-wrap{overflow:auto;max-height:calc(100vh - 330px);min-height:320px;border:1px solid #d9e0e5;background:#fff;border-radius:6px}table{width:100%;border-collapse:collapse;min-width:960px}th,td{text-align:left;padding:9px 10px;border-bottom:1px solid #e6ebef;vertical-align:top}th{font-size:12px;color:#61717e;background:#f8fafb;position:sticky;top:0;z-index:2}tr:last-child td{border-bottom:0}
.title{font-weight:650;max-width:310px}.title a{color:#1f475f;text-decoration:none}.title a:hover{text-decoration:underline}.summary{max-width:410px;color:#43515c;line-height:1.45;display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:5;overflow:hidden}.meta{font-size:12px;color:#75838d;margin-top:4px}
.status{display:inline-flex;align-items:center;white-space:nowrap;border-radius:999px;padding:3px 8px;font-size:11px;background:#edf1f4;color:#53626e}.status.completed,.status.succeeded{background:#e3f3ec;color:#126345}.status.deferred,.status.failed,.status.timed_out{background:#fbe8e5;color:#a02b20}.status.queued,.status.running{background:#fff2d8;color:#8a5900}.status.control{background:#eaf0f7;color:#375d80}
.engine{display:inline-flex;white-space:nowrap;border-radius:4px;padding:3px 7px;font-size:11px;font-weight:650;background:#edf1f4;color:#53626e}.engine.local{background:#e3f3ec;color:#126345}.engine.cloud{background:#e8eef8;color:#315c94}
.empty{padding:38px;text-align:center;color:#75838d}.report{background:#fff;border:1px solid #d9e0e5;border-radius:6px;padding:16px;display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px}.report h3{font-size:13px;margin:0 0 8px}.check{display:flex;justify-content:space-between;padding:5px 0;border-bottom:1px solid #edf0f2}.yes{color:#13734f}.no{color:#a02b20}
dialog{border:0;border-radius:6px;padding:0;box-shadow:0 18px 60px #0004;max-width:560px;width:calc(100% - 32px)}dialog::backdrop{background:#0007}.dialog-body{padding:18px}.dialog-body h2{font-size:16px;margin:0 0 12px}.dialog-actions{display:flex;justify-content:flex-end;gap:8px;margin-top:16px}.score{display:flex;gap:8px}.score label{display:flex;align-items:center;gap:4px}.note{width:100%;min-height:76px;margin-top:12px;border:1px solid #b9c3cc;border-radius:5px;padding:8px;resize:vertical}
.notice{position:fixed;right:18px;bottom:18px;background:#202a34;color:#fff;padding:10px 14px;border-radius:5px;max-width:360px;display:none;z-index:8}.notice.show{display:block}
@media(max-width:1000px){.metrics{grid-template-columns:repeat(3,minmax(0,1fr))}.report{grid-template-columns:1fr 1fr}}
@media(max-width:640px){header{padding:0 14px}main{padding:14px}.metrics{grid-template-columns:repeat(2,minmax(0,1fr))}.toolbar .spacer{display:none}.report{grid-template-columns:1fr}.connection{display:none}}
</style>
</head>
<body>
<header><h1>全球新闻观察台</h1><span class="connection" id="connection">正在连接</span></header>
<main>
<div class="toolbar">
  <button class="primary" id="run">立即采集</button>
  <button id="research" disabled>Codex 深度解读所选</button>
  <input class="filter search" id="search" type="search" placeholder="搜索标题或来源" aria-label="搜索标题或来源">
  <select class="filter" id="category" aria-label="筛选分类"><option value="">全部分类</option><option value="world">国际</option><option value="politics">政治</option><option value="business">商业</option><option value="technology">科技</option><option value="science">科学</option><option value="health">健康</option><option value="culture">文化</option><option value="sports">体育</option><option value="other">其他</option></select>
  <span class="spacer"></span>
  <label class="toggle"><input type="checkbox" id="enabled"> AI 通道</label>
  <label class="rollout">灰度比例 <input type="range" id="rollout" min="0" max="100" step="5"><output id="rolloutValue">0%</output></label>
  <button id="saveConfig">保存</button>
</div>
<div class="metrics">
  <div class="metric"><span>文章总数</span><strong id="mTotal">-</strong></div>
  <div class="metric"><span>AI 已完成</span><strong id="mCompleted">-</strong></div>
  <div class="metric"><span>待补跑</span><strong id="mDeferred">-</strong></div>
  <div class="metric"><span>Token</span><strong id="mTokens">-</strong></div>
  <div class="metric"><span>人工评分</span><strong id="mReview">-</strong></div>
  <div class="metric"><span>灰度天数</span><strong id="mDays">-</strong></div>
</div>
<nav class="tabs" aria-label="页面视图">
  <button class="tab active" data-view="articles">文章</button>
  <button class="tab" data-view="researchView">深度解读</button>
  <button class="tab" data-view="acceptance">验收</button>
</nav>
<section class="view active" id="articles">
  <div class="section-head"><h2>最近文章</h2><span class="meta" id="lastRun"></span></div>
  <div class="table-wrap"><table><thead><tr><th></th><th>文章</th><th>状态</th><th>摘要 / 回退内容</th><th>分类</th><th>AI 引擎</th><th>耗时</th><th>操作</th><th>评分</th></tr></thead><tbody id="articleRows"></tbody></table></div>
</section>
<section class="view" id="researchView">
  <div class="section-head"><h2>深度解读任务</h2><button id="refreshResearch">刷新状态</button></div>
  <div class="table-wrap"><table><thead><tr><th>创建时间</th><th>任务</th><th>文章数</th><th>AI 引擎</th><th>状态</th><th>报告</th></tr></thead><tbody id="researchRows"></tbody></table></div>
</section>
<section class="view" id="acceptance"><div class="section-head"><h2>真实批次与灰度验收</h2><button id="refreshReport">刷新报告</button></div><div class="report" id="report"></div></section>
</main>
<dialog id="reviewDialog"><form method="dialog" class="dialog-body"><h2>人工质量评分</h2><div class="score" id="scoreOptions"></div><textarea class="note" id="reviewNote" placeholder="可选：记录准确性、遗漏或表达问题"></textarea><div class="dialog-actions"><button value="cancel">取消</button><button class="primary" value="default" id="submitReview">保存评分</button></div></form></dialog>
<div class="notice" id="notice"></div>
<script>
const state={articles:[],selected:new Set(),reviewId:null};
const el=id=>document.getElementById(id);const text=(id,value)=>el(id).textContent=value;
const escapeStatus=value=>String(value||'unknown').replace(/[^a-z_]/g,'');
function notice(message){const node=el('notice');node.textContent=message;node.classList.add('show');setTimeout(()=>node.classList.remove('show'),3200)}
async function api(path,options={}){const response=await fetch(path,{cache:'no-store',headers:{'Content-Type':'application/json'},...options});const body=await response.json();if(!response.ok)throw new Error(body.error?.message||response.statusText);return body}
function statusBadge(status){const span=document.createElement('span');span.className='status '+escapeStatus(status);span.textContent=status;return span}
function engineBadge(engine,model){const wrap=document.createElement('div');if(!engine){wrap.textContent='-';return wrap}const badge=document.createElement('span');badge.className='engine '+engine;badge.textContent=engine==='local'?'本地 4B':'Codex';wrap.append(badge);if(model){const meta=document.createElement('div');meta.className='meta';meta.textContent=model;wrap.append(meta)}return wrap}
function visibleArticles(){const query=el('search').value.trim().toLowerCase();const category=el('category').value;return state.articles.filter(item=>{const haystack=(item.title+' '+item.source+' '+(item.summary?.summary||item.legacy_summary)).toLowerCase();return(!query||haystack.includes(query))&&(!category||item.classification?.category===category)})}
function renderArticles(){const body=el('articleRows');body.replaceChildren();const items=visibleArticles();for(const item of items){const tr=document.createElement('tr');const select=document.createElement('input');select.type='checkbox';select.checked=state.selected.has(item.id);select.addEventListener('change',()=>{select.checked?state.selected.add(item.id):state.selected.delete(item.id);el('research').disabled=!state.selected.size});const selectCell=document.createElement('td');selectCell.append(select);const titleCell=document.createElement('td');titleCell.className='title';const link=document.createElement('a');link.href=item.url;link.target='_blank';link.rel='noopener noreferrer';link.textContent=item.title;titleCell.append(link);const meta=document.createElement('div');meta.className='meta';meta.textContent=item.source+' · '+(item.published_at||'时间未知');titleCell.append(meta);const statusCell=document.createElement('td');statusCell.append(statusBadge(item.ai_status));if(item.error_code){const error=document.createElement('div');error.className='meta';error.textContent=item.error_code;statusCell.append(error)}const summaryCell=document.createElement('td');const summaryValue=item.summary?.summary||item.legacy_summary;const summaryText=document.createElement('div');summaryText.className='summary';summaryText.textContent=summaryValue;summaryText.title=summaryValue;summaryCell.append(summaryText);const classificationCell=document.createElement('td');classificationCell.textContent=item.classification?item.classification.category+' '+Math.round((item.classification.confidence||0)*100)+'%':'-';const engineCell=document.createElement('td');engineCell.append(engineBadge(item.ai_engine,item.ai_model));const durationCell=document.createElement('td');durationCell.textContent=item.ai_duration_ms?item.ai_duration_ms+' ms':'-';const actionCell=document.createElement('td');const analyze=document.createElement('button');analyze.textContent=item.ai_status==='completed'?'已解读':item.ai_status==='queued'?'处理中':'4B 快速解读';analyze.disabled=['completed','queued'].includes(item.ai_status);analyze.addEventListener('click',()=>analyzeArticle(item.id));actionCell.append(analyze);const reviewCell=document.createElement('td');const review=document.createElement('button');review.textContent=item.review_score?item.review_score+' / 5':'评分';review.disabled=item.ai_status!=='completed';review.addEventListener('click',()=>openReview(item));reviewCell.append(review);tr.append(selectCell,titleCell,statusCell,summaryCell,classificationCell,engineCell,durationCell,actionCell,reviewCell);body.append(tr)}if(!items.length){const tr=document.createElement('tr');const td=document.createElement('td');td.colSpan=9;td.className='empty';td.textContent=state.articles.length?'没有匹配的文章。':'尚无文章，点击“立即采集”开始。';tr.append(td);body.append(tr)}}
function renderResearch(items){const body=el('researchRows');body.replaceChildren();for(const item of items){const tr=document.createElement('tr');const values=[new Date(item.created_at).toLocaleString(),item.id,String(item.articleIds.length)];for(const value of values){const td=document.createElement('td');td.textContent=value;tr.append(td)}const engineCell=document.createElement('td');engineCell.append(engineBadge(item.engine,item.model));tr.append(engineCell);const statusCell=document.createElement('td');statusCell.append(statusBadge(item.status));tr.append(statusCell);const reportCell=document.createElement('td');const reportValue=item.result?.summary||item.error_code||'-';const reportText=document.createElement('div');reportText.className='summary';reportText.textContent=reportValue;reportText.title=reportValue;reportCell.append(reportText);tr.append(reportCell);body.append(tr)}if(!items.length){const tr=document.createElement('tr');const td=document.createElement('td');td.colSpan=6;td.className='empty';td.textContent='尚无深度解读任务。';tr.append(td);body.append(tr)}}
function renderReport(report){const node=el('report');node.replaceChildren();const groups=[['批次',['attempted','completed','deferred','sources']],['质量',['reviewed','averageScore']],['性能',['successRate','p95Milliseconds']]];for(const [title,keys] of groups){const section=document.createElement('section');const heading=document.createElement('h3');heading.textContent=title;section.append(heading);for(const key of keys){const row=document.createElement('div');row.className='check';const name=document.createElement('span');name.textContent=key;const value=document.createElement('strong');const source=title==='批次'?report.batch:title==='质量'?report.quality:report.performance;value.textContent=source[key];row.append(name,value);section.append(row)}node.append(section)}const checks=document.createElement('section');const heading=document.createElement('h3');heading.textContent=report.ready?'已满足全部验收门槛':'验收检查';checks.append(heading);for(const [key,value] of Object.entries(report.checks)){const row=document.createElement('div');row.className='check';const name=document.createElement('span');name.textContent=key;const result=document.createElement('strong');result.className=value?'yes':'no';result.textContent=value?'通过':'未通过';row.append(name,result);checks.append(row)}node.append(checks)}
async function refresh(){const [status,articles,research,report]=await Promise.all([api('/api/status'),api('/api/articles'),api('/api/research'),api('/api/evaluation')]);state.articles=articles.items;text('mTotal',status.articles.total||0);text('mCompleted',status.articles.completed||0);text('mDeferred',status.articles.deferred||0);text('mTokens',status.usage.totalTokens||0);text('mReview',status.review.count?status.review.average+'/5':'-');text('mDays',status.observation.days+'/'+report.requirementDays);el('enabled').checked=status.config.aiEnabled;el('rollout').value=status.config.rolloutPercent;text('rolloutValue',status.config.rolloutPercent+'%');text('connection',status.runActive?'正在采集':'运行正常');text('lastRun',status.lastRun?'上次 '+new Date(status.lastRun.finished_at).toLocaleString()+' · '+status.lastRun.status:'尚未运行');renderArticles();renderResearch(research.items);renderReport(report);}
async function analyzeArticle(articleId){try{await api('/api/articles/analyze',{method:'POST',body:JSON.stringify({articleId})});notice('已提交到本地 4B 模型');await refresh()}catch(error){notice(error.message)}}
function openReview(item){state.reviewId=item.id;el('reviewNote').value=item.review_note||'';el('scoreOptions').replaceChildren();for(let score=1;score<=5;score++){const label=document.createElement('label');const input=document.createElement('input');input.type='radio';input.name='score';input.value=score;input.checked=(item.review_score||5)===score;label.append(input,document.createTextNode(String(score)));el('scoreOptions').append(label)}el('reviewDialog').showModal()}
document.querySelectorAll('.tab').forEach(tab=>tab.addEventListener('click',()=>{document.querySelectorAll('.tab,.view').forEach(node=>node.classList.remove('active'));tab.classList.add('active');el(tab.dataset.view).classList.add('active')}));
el('rollout').addEventListener('input',event=>text('rolloutValue',event.target.value+'%'));
el('search').addEventListener('input',renderArticles);el('category').addEventListener('change',renderArticles);
el('run').addEventListener('click',async()=>{try{await api('/api/run',{method:'POST',body:'{}'});notice('采集任务已启动');setTimeout(refresh,1200)}catch(error){notice(error.message)}});
el('saveConfig').addEventListener('click',async()=>{try{await api('/api/config',{method:'POST',body:JSON.stringify({aiEnabled:el('enabled').checked,rolloutPercent:Number(el('rollout').value)})});notice('灰度配置已保存');await refresh()}catch(error){notice(error.message)}});
el('research').addEventListener('click',async()=>{try{await api('/api/research',{method:'POST',body:JSON.stringify({articleIds:[...state.selected]})});state.selected.clear();notice('深度解读任务已提交');await refresh()}catch(error){notice(error.message)}});
el('refreshResearch').addEventListener('click',async()=>{try{await api('/api/research/poll',{method:'POST',body:'{}'});await refresh()}catch(error){notice(error.message)}});el('refreshReport').addEventListener('click',refresh);
el('submitReview').addEventListener('click',async event=>{event.preventDefault();const score=Number(document.querySelector('input[name=score]:checked')?.value);try{await api('/api/review',{method:'POST',body:JSON.stringify({articleId:state.reviewId,score,note:el('reviewNote').value})});el('reviewDialog').close();await refresh()}catch(error){notice(error.message)}});
refresh().catch(error=>{text('connection','不可用');notice(error.message)});setInterval(()=>refresh().catch(()=>{}),30000);
</script>
</body></html>"""

PAGE_FILE = Path(__file__).with_name("page.html")
PAGE = PAGE_FILE.read_text(encoding="utf-8") if PAGE_FILE.exists() else FALLBACK_PAGE
ADMIN_PAGE_FILE = Path(__file__).with_name("admin.html")
ADMIN_PAGE = ADMIN_PAGE_FILE.read_text(encoding="utf-8")
ACCOUNT_PAGE_FILE = Path(__file__).with_name("account.html")
ACCOUNT_PAGE = ACCOUNT_PAGE_FILE.read_text(encoding="utf-8")


class NewsApplication:
    def __init__(self, service: NewsService):
        self.service = service
        self.rate_limiter = SlidingWindowRateLimiter()
        self.stop_event = threading.Event()
        self.analysis_lock = threading.Lock()
        self.active_analyses: set[str] = set()
        self.content_lock = threading.Lock()
        self.active_content_fetches: set[str] = set()
        self.translation_lock = threading.Lock()
        self.active_translations: set[str] = set()
        self.research_translation_lock = threading.Lock()
        self.active_research_translations: set[str] = set()
        self.collection_state_lock = threading.Lock()
        self.collection_active = False
        self.collection_status = "idle"
        self.collection_attempt = 0
        self.collection_total_attempts = max(
            1, self.service.settings.collection_retry_attempts
        )
        self.collection_last_error = ""
        self.collection_started_at: str | None = None
        self.collection_finished_at: str | None = None
        self.background_condition = threading.Condition()
        self.background_threads: set[threading.Thread] = set()
        self.scheduler = threading.Thread(
            target=self._scheduler_loop, name="ai-news-scheduler", daemon=True
        )
        self.maintenance = threading.Thread(
            target=self._maintenance_loop, name="ai-news-maintenance", daemon=True
        )

    def start(self) -> None:
        self.scheduler.start()
        self.maintenance.start()

    def stop(self) -> None:
        self.stop_event.set()
        if self.scheduler.is_alive():
            self.scheduler.join(timeout=3)
        if self.maintenance.is_alive():
            self.maintenance.join(timeout=3)
        self.wait_for_idle(timeout=10)

    def wait_for_idle(self, *, timeout: float = 10) -> bool:
        deadline = time.monotonic() + max(0, timeout)
        with self.background_condition:
            while self.background_threads:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self.background_condition.wait(remaining)
        return True

    def _start_background(
        self,
        target: Any,
        *,
        args: tuple[Any, ...] = (),
        kwargs: dict[str, Any] | None = None,
        name: str,
    ) -> None:
        def run() -> None:
            try:
                target(*args, **(kwargs or {}))
            finally:
                with self.background_condition:
                    self.background_threads.discard(threading.current_thread())
                    self.background_condition.notify_all()

        thread = threading.Thread(target=run, name=name, daemon=True)
        with self.background_condition:
            self.background_threads.add(thread)
        try:
            thread.start()
        except Exception:
            with self.background_condition:
                self.background_threads.discard(thread)
                self.background_condition.notify_all()
            raise

    def trigger_run(self, *, force_ai: bool = False, force_fetch: bool = True) -> bool:
        # Check and claim in one critical section so two browser clicks cannot
        # enqueue duplicate collection workers before run_once acquires its lock.
        with self.collection_state_lock:
            if self.collection_active or self.service.run_lock.locked():
                return False
            self.collection_active = True
            self.collection_status = "queued"
            self.collection_attempt = 0
            self.collection_total_attempts = max(
                1, self.service.settings.collection_retry_attempts
            )
            self.collection_last_error = ""
            self.collection_started_at = utc_now()
            self.collection_finished_at = None
        try:
            self._start_background(
                self._run_safely,
                kwargs={"force_ai": force_ai, "force_fetch": force_fetch},
                name="ai-news-manual-run",
            )
        except Exception:
            with self.collection_state_lock:
                self.collection_active = False
                self.collection_status = "failed"
                self.collection_last_error = "failed_to_start"
                self.collection_finished_at = utc_now()
            raise
        return True

    def collection_state(self) -> dict[str, Any]:
        with self.collection_state_lock:
            return {
                "active": self.collection_active,
                "status": self.collection_status,
                "attempt": self.collection_attempt,
                "totalAttempts": self.collection_total_attempts,
                "retryAttempts": max(0, self.collection_attempt - 1),
                "maxRetries": max(0, self.collection_total_attempts - 1),
                "lastError": self.collection_last_error or None,
                "startedAt": self.collection_started_at,
                "finishedAt": self.collection_finished_at,
            }

    def status(self) -> dict[str, Any]:
        payload = self.service.status()
        collection = self.collection_state()
        payload["collection"] = collection
        payload["runActive"] = bool(payload.get("runActive")) or collection["active"]
        return payload

    def trigger_analysis(self, article_id: str) -> bool:
        with self.analysis_lock:
            if article_id in self.active_analyses:
                return False
            if not self.service.queue_analysis(article_id):
                return False
            self.active_analyses.add(article_id)
        self._start_background(
            self._analyze_safely,
            args=(article_id,),
            name=f"ai-news-analysis-{article_id[:8]}",
        )
        return True

    def trigger_content(self, article_id: str) -> bool:
        article = self.service.public_article(article_id)
        if (
            not article
            or not article["contentPolicy"]["archiveAllowed"]
            or article["contentPolicy"]["fullTextAvailable"]
        ):
            return False
        with self.content_lock:
            if article_id in self.active_content_fetches:
                return True
            self.active_content_fetches.add(article_id)
        self._start_background(
            self._content_safely,
            args=(article_id,),
            name=f"ai-news-content-{article_id[:8]}",
        )
        return True

    def trigger_translation(self, article_id: str) -> bool:
        with self.translation_lock:
            if article_id in self.active_translations:
                return True
            if not self.service.queue_translation(article_id):
                return False
            self.active_translations.add(article_id)
        self._start_background(
            self._translation_safely,
            args=(article_id,),
            name=f"ai-news-translation-{article_id[:8]}",
        )
        return True

    def trigger_research_translation(self, research_id: str) -> bool:
        with self.research_translation_lock:
            if research_id in self.active_research_translations:
                return True
            if not self.service.queue_research_translation(research_id):
                return False
            self.active_research_translations.add(research_id)
        self._start_background(
            self._research_translation_safely,
            args=(research_id,),
            name=f"ai-news-research-translation-{research_id[:8]}",
        )
        return True

    def _run_safely(
        self, *, force_ai: bool = False, force_fetch: bool = False
    ) -> None:
        # Manual runs retry the complete collection so transient feed failures
        # are visible and recover without requiring another browser click.
        managed = force_fetch
        attempts = max(1, self.service.settings.collection_retry_attempts) if managed else 1
        last_result: dict[str, Any] | None = None
        last_error = ""
        try:
            for attempt in range(1, attempts + 1):
                if managed:
                    with self.collection_state_lock:
                        self.collection_status = "running" if attempt == 1 else "retrying"
                        self.collection_attempt = attempt
                try:
                    result = self.service.run_once(
                        force_ai=force_ai,
                        force_fetch=force_fetch,
                    )
                    last_result = result
                    status = str(result.get("status", "failed"))
                    if status == "ok":
                        last_error = ""
                        break
                    last_error = str(result.get("error") or status)
                except Exception as error:
                    last_error = f"{type(error).__name__}: {error}".strip()
                    self.service.last_error = last_error[:500]
                    logger.error(
                        "news collection failed: %s\n%s",
                        last_error,
                        traceback.format_exc(),
                    )
                if attempt < attempts and self.service.settings.collection_retry_delay_seconds:
                    self.stop_event.wait(
                        self.service.settings.collection_retry_delay_seconds * attempt
                    )
        finally:
            if managed:
                with self.collection_state_lock:
                    self.collection_active = False
                    self.collection_status = (
                        "succeeded"
                        if last_result and last_result.get("status") == "ok"
                        else "failed"
                    )
                    self.collection_last_error = last_error[:500]
                    self.collection_finished_at = utc_now()

    def _analyze_safely(self, article_id: str) -> None:
        try:
            self.service.analyze_article(article_id)
        finally:
            with self.analysis_lock:
                self.active_analyses.discard(article_id)

    def _content_safely(self, article_id: str) -> None:
        try:
            self.service.archive_article_body(article_id)
        finally:
            with self.content_lock:
                self.active_content_fetches.discard(article_id)

    def _translation_safely(self, article_id: str) -> None:
        try:
            self.service.translate_article(article_id)
        finally:
            with self.translation_lock:
                self.active_translations.discard(article_id)

    def _research_translation_safely(self, research_id: str) -> None:
        try:
            self.service.translate_research(research_id)
        finally:
            with self.research_translation_lock:
                self.active_research_translations.discard(research_id)

    def _maintenance_idle(self) -> bool:
        if self.service.run_lock.locked():
            return False
        with self.analysis_lock:
            if self.active_analyses:
                return False
        with self.content_lock:
            if self.active_content_fetches:
                return False
        with self.translation_lock:
            translations_idle = not self.active_translations
        with self.research_translation_lock:
            return translations_idle and not self.active_research_translations

    def _maintenance_tick(self, *, run_retention: bool = False) -> dict[str, Any]:
        result: dict[str, Any] = {
            "retention": None,
            "translationsQueued": 0,
        }
        if not self._maintenance_idle():
            return result
        if run_retention:
            result["retention"] = self.service.run_retention_cleanup()
            if result["retention"]["status"] != "completed":
                return result
        if not self.service.settings.auto_translate:
            return result
        for article_id in self.service.auto_translation_candidates():
            if self.trigger_translation(article_id):
                result["translationsQueued"] += 1
        return result

    def _maintenance_loop(self) -> None:
        if self.stop_event.wait(10):
            return
        next_retention = 0.0
        while not self.stop_event.is_set():
            now = time.monotonic()
            retention_due = now >= next_retention
            result = self._maintenance_tick(run_retention=retention_due)
            retention = result.get("retention")
            if retention and retention.get("status") == "completed":
                next_retention = now + self.service.settings.retention_interval_seconds
            interval = (
                self.service.settings.auto_translate_interval_seconds
                if self.service.settings.auto_translate
                else 60
            )
            self.stop_event.wait(interval)

    def _scheduler_loop(self) -> None:
        if not self.service.settings.auto_collect:
            self.stop_event.wait()
            return
        if self.stop_event.wait(5):
            return
        while not self.stop_event.is_set():
            self._run_safely(force_fetch=False)
            self.stop_event.wait(self.service.settings.feed_interval_seconds)


class NewsHttpServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], app: NewsApplication):
        self.app = app
        super().__init__(address, NewsRequestHandler)


class NewsRequestHandler(BaseHTTPRequestHandler):
    server: NewsHttpServer

    def log_message(self, _format: str, *_arguments: object) -> None:
        return

    def handle_one_request(self) -> None:
        self.request_started = time.monotonic()
        self.request_id = uuid.uuid4().hex
        self.metric_recorded = False
        super().handle_one_request()

    def _require_unified_auth(self) -> bool:
        path = urlsplit(self.path).path
        if path == "/healthz" or not unified_auth_enabled():
            return True
        # Keep the NAS-local monitor endpoint usable without a browser session.
        # Cloudflare requests retain the public Host header, so this cannot be
        # used to bypass the public news page or its APIs.
        local_host = str(self.headers.get("Host", "")).split(":", 1)[0].lower()
        if path in {"/api/status", "/api/evaluation"} and local_host in {"127.0.0.1", "localhost"}:
            return True
        if unified_principal(self.headers):
            return True
        login_url = unified_login_redirect(self.headers, self.path)
        if self.command in {"GET", "HEAD"} and not path.startswith("/api/"):
            self.send_response(HTTPStatus.FOUND)
            self.send_header("Location", login_url)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return False
        self._error(
            HTTPStatus.UNAUTHORIZED,
            "unified_auth_required",
            "请先登录统一账号",
        )
        return False

    def do_GET(self) -> None:
        if not self._require_unified_auth():
            return
        parsed = urlsplit(self.path)
        path = parsed.path
        if not self._rate_limit(path):
            return
        params = parse_qs(parsed.query, keep_blank_values=True)
        if path == "/":
            self._raw(PAGE.encode(), "text/html; charset=utf-8", cache_seconds=30)
            return
        if path == "/admin":
            self._raw(ADMIN_PAGE.encode(), "text/html; charset=utf-8", cache_seconds=30)
            return
        if path == "/account":
            self._raw(ACCOUNT_PAGE.encode(), "text/html; charset=utf-8", cache_seconds=30)
            return
        if path == "/healthz":
            self._json(HTTPStatus.OK, {"status": "ok"})
            return
        if path == "/api/status":
            self._json(HTTPStatus.OK, self.server.app.status())
            return
        if path in {"/api/me", "/api/me/export"}:
            user_id = self._user_id()
            if not user_id:
                return
            payload = (
                self.server.app.service.users.profile(user_id)
                if path == "/api/me"
                else self.server.app.service.users.export(user_id)
            )
            self._json(HTTPStatus.OK, payload)
            return
        if path.startswith("/api/admin/"):
            actor = self._admin_actor()
            if not actor:
                return
            if path == "/api/admin/dashboard":
                self._json(HTTPStatus.OK, self.server.app.service.admin_dashboard())
                return
            if path == "/api/admin/sources":
                self._json(
                    HTTPStatus.OK,
                    {"items": self.server.app.service.admin_sources()},
                )
                return
            parts = [unquote(item) for item in path.split("/") if item]
            if (
                len(parts) == 5
                and parts[:3] == ["api", "admin", "sources"]
                and parts[4] == "license-reviews"
            ):
                self._json(
                    HTTPStatus.OK,
                    {
                        "items": self.server.app.service.admin_source_license_reviews(
                            parts[3]
                        )
                    },
                )
                return
            if path == "/api/admin/jobs":
                self._json(
                    HTTPStatus.OK,
                    {
                        "runs": self.server.app.service.store.recent_runs(),
                        "failed": self.server.app.service.store.failed_work(),
                    },
                )
                return
            if path == "/api/admin/audit":
                self._json(
                    HTTPStatus.OK,
                    {"items": self.server.app.service.store.audit_log()},
                )
                return
            if path == "/api/admin/feedback":
                self._json(
                    HTTPStatus.OK,
                    {"items": self.server.app.service.users.feedback_queue()},
                )
                return
            if path == "/api/admin/complaints":
                self._json(
                    HTTPStatus.OK,
                    {"items": self.server.app.service.store.copyright_complaints()},
                )
                return
            if path == "/api/admin/security-events":
                self._json(
                    HTTPStatus.OK,
                    {"items": self.server.app.service.store.security_events()},
                )
                return
            if path == "/api/admin/slo":
                self._json(HTTPStatus.OK, self.server.app.service.store.slo_report())
                return
        if path == "/api/articles":
            try:
                result = self.server.app.service.query_articles(
                    ArticleQuery.from_params(params)
                )
            except ValueError as error:
                self._error(HTTPStatus.UNPROCESSABLE_ENTITY, "invalid_query", str(error))
                return
            for item in result["items"]:
                item["content"] = str(item["content"])[:800]
            self._json(HTTPStatus.OK, result, cache_seconds=20)
            return
        if path == "/api/events":
            try:
                limit = int(params.get("limit", ["50"])[-1])
            except ValueError:
                self._error(HTTPStatus.UNPROCESSABLE_ENTITY, "invalid_query", "limit must be an integer")
                return
            self._json(
                HTTPStatus.OK,
                {"items": self.server.app.service.public_events(limit=limit)},
                cache_seconds=30,
            )
            return
        if path.startswith("/api/event-analyses/"):
            analysis_id = unquote(path[len("/api/event-analyses/"):])
            analysis = self.server.app.service.public_event_analysis(analysis_id)
            if not analysis:
                self._error(HTTPStatus.NOT_FOUND, "analysis_not_found", "Analysis not found")
                return
            self._json(HTTPStatus.OK, analysis, cache_seconds=5)
            return
        if path.startswith("/api/events/") and path.endswith("/analyses"):
            cluster_id = unquote(path[len("/api/events/"): -len("/analyses")])
            if self.server.app.service.settings.full_text_only:
                items = self.server.app.service.public_event_analyses(cluster_id)
                if not self.server.app.service.public_event(cluster_id):
                    self._error(
                        HTTPStatus.NOT_FOUND,
                        "event_not_found",
                        "Event not found",
                    )
                    return
                self._json(HTTPStatus.OK, {"items": items}, cache_seconds=5)
                return
            self._json(
                HTTPStatus.OK,
                {"items": self.server.app.service.store.analyses_for_cluster(cluster_id)},
                cache_seconds=5,
            )
            return
        if path.startswith("/api/events/"):
            cluster_id = unquote(path[len("/api/events/"):])
            event = self.server.app.service.public_event(cluster_id)
            if not event:
                self._error(HTTPStatus.NOT_FOUND, "event_not_found", "Event not found")
                return
            self._json(HTTPStatus.OK, event, cache_seconds=30)
            return
        if path == "/api/sources":
            self._json(
                HTTPStatus.OK,
                {"items": self.server.app.service.public_catalog()["sources"]},
                cache_seconds=60,
            )
            return
        if path == "/api/countries":
            self._json(
                HTTPStatus.OK,
                {"items": self.server.app.service.public_catalog()["countries"]},
                cache_seconds=60,
            )
            return
        if path == "/api/categories":
            catalog = self.server.app.service.public_catalog()
            self._json(
                HTTPStatus.OK,
                {"items": catalog["categories"], "languages": catalog["languages"]},
                cache_seconds=60,
            )
            return
        if path.startswith("/api/analyses/"):
            article_id = unquote(path[len("/api/analyses/"):])
            article = self.server.app.service.public_article(article_id)
            if not article:
                self._error(HTTPStatus.NOT_FOUND, "analysis_not_found", "Analysis not found")
                return
            self._json(
                HTTPStatus.OK,
                {
                    "articleId": article_id,
                    "status": article["ai_status"],
                    "summary": article.get("summary"),
                    "classification": article.get("classification"),
                    "citations": article["citations"],
                    "engine": article.get("ai_engine"),
                    "model": article.get("ai_model"),
                },
                cache_seconds=20,
            )
            return
        if path.startswith("/api/articles/"):
            article_id = unquote(path[len("/api/articles/"):])
            if not article_id or "/" in article_id:
                self._error(HTTPStatus.NOT_FOUND, "article_not_found", "Article not found")
                return
            article = self.server.app.service.public_article(article_id)
            if not article:
                self._error(HTTPStatus.NOT_FOUND, "article_not_found", "Article not found")
                return
            self._json(HTTPStatus.OK, article, cache_seconds=20)
            return
        if path == "/api/research":
            self._json(
                HTTPStatus.OK,
                {"items": self.server.app.service.public_research_jobs()},
            )
            return
        if path == "/api/evaluation":
            try:
                report = self.server.app.service.evaluation_report()
            except sqlite3.Error:
                self._error(
                    HTTPStatus.SERVICE_UNAVAILABLE,
                    "evaluation_unavailable",
                    "Evaluation report is temporarily unavailable",
                )
                return
            report["requirementDays"] = self.server.app.service.settings.minimum_gray_days
            self._json(HTTPStatus.OK, report)
            return
        self._error(HTTPStatus.NOT_FOUND, "not_found", "Route not found")

    def do_POST(self) -> None:
        if not self._require_unified_auth():
            return
        path = urlsplit(self.path).path
        if not self._rate_limit(path):
            return
        try:
            payload = self._payload()
            if path == "/api/copyright/complaints":
                complaint = self.server.app.service.submit_copyright_complaint(payload)
                self._json(
                    HTTPStatus.CREATED,
                    {"complaint": {"id": complaint["id"], "status": complaint["status"]}},
                )
                return
            if path == "/api/account/register":
                username, password = payload.get("username"), payload.get("password")
                if not isinstance(username, str) or not isinstance(password, str):
                    raise ValueError("username and password are required")
                self._json(
                    HTTPStatus.CREATED,
                    {"user": self.server.app.service.users.register(username, password)},
                )
                return
            if path == "/api/account/login":
                username, password = payload.get("username"), payload.get("password")
                if not isinstance(username, str) or not isinstance(password, str):
                    raise ValueError("username and password are required")
                self._json(
                    HTTPStatus.OK,
                    self.server.app.service.users.login(username, password),
                )
                return
            if path.startswith("/api/me/"):
                user_id = self._user_id(mutate=True)
                if not user_id:
                    return
                users = self.server.app.service.users
                if path == "/api/me/logout":
                    users.logout(self._session_token())
                    self._json(HTTPStatus.OK, {"status": "logged_out"})
                    return
                if path == "/api/me/privacy":
                    fields = (payload.get("email"), payload.get("digestChannel", "in_app"), payload.get("marketingOptIn", False), payload.get("historyEnabled", True))
                    if not isinstance(fields[1], str) or not isinstance(fields[2], bool) or not isinstance(fields[3], bool):
                        raise ValueError("privacy fields are invalid")
                    self._json(HTTPStatus.OK, users.privacy(user_id, email=fields[0], digest_channel=fields[1], marketing_opt_in=fields[2], history_enabled=fields[3]))
                    return
                if path == "/api/me/bookmarks":
                    article_id, enabled = payload.get("articleId"), payload.get("enabled", True)
                    if not isinstance(article_id, str) or not isinstance(enabled, bool):
                        raise ValueError("articleId and enabled are required")
                    users.toggle("user_bookmarks", user_id, "article_id", article_id, enabled)
                    self._json(HTTPStatus.OK, {"status": "saved"})
                    return
                if path == "/api/me/history":
                    article_id = payload.get("articleId")
                    if not isinstance(article_id, str):
                        raise ValueError("articleId is required")
                    users.record_history(user_id, article_id)
                    self._json(HTTPStatus.OK, {"status": "recorded"})
                    return
                if path == "/api/me/event-follows":
                    cluster_id, enabled = payload.get("eventId"), payload.get("enabled", True)
                    if not isinstance(cluster_id, str) or not isinstance(enabled, bool):
                        raise ValueError("eventId and enabled are required")
                    users.toggle("user_event_follows", user_id, "cluster_id", cluster_id, enabled)
                    self._json(HTTPStatus.OK, {"status": "saved"})
                    return
                if path == "/api/me/subscriptions":
                    kind, value = payload.get("type"), payload.get("value")
                    if not isinstance(kind, str) or not isinstance(value, str):
                        raise ValueError("subscription type and value are required")
                    self._json(HTTPStatus.CREATED, {"subscription": users.subscribe(user_id, kind, value)})
                    return
                if path == "/api/me/feedback":
                    analysis_id, kind, detail = payload.get("analysisId"), payload.get("type"), payload.get("detail")
                    if not all(isinstance(item, str) for item in (analysis_id, kind, detail)):
                        raise ValueError("analysisId, type, and detail are required")
                    self._json(HTTPStatus.CREATED, {"feedback": users.feedback(user_id, analysis_id, kind, detail)})
                    return
                if path == "/api/me/digest":
                    self._json(
                        HTTPStatus.CREATED,
                        {
                            "notification": users.create_digest(
                                user_id,
                                full_text_source_ids=(
                                    self.server.app.service._full_text_archive_source_ids()
                                    if self.server.app.service.settings.full_text_only
                                    else None
                                ),
                            )
                        },
                    )
                    return
            if path.startswith("/api/admin/"):
                actor = self._admin_actor()
                if not actor:
                    return
                self._handle_admin_post(path, payload, actor)
                return
            if path.startswith("/api/events/") and path.endswith("/analyze"):
                cluster_id = unquote(
                    path[len("/api/events/"): -len("/analyze")]
                )
                user_id = self.headers.get("X-News-User", "anonymous")[:120]
                force = payload.get("force", False)
                if not isinstance(force, bool):
                    raise ValueError("force must be a boolean")
                analysis, created = self.server.app.service.submit_event_analysis(
                    cluster_id, user_id=user_id, force=force
                )
                self._json(
                    HTTPStatus.ACCEPTED if created else HTTPStatus.OK,
                    {"analysis": analysis, "created": created},
                )
                return
            if path == "/api/run":
                # Collection is an authenticated private-site action. Keep
                # configuration and destructive admin routes token-protected,
                # while allowing an already authenticated unified-account user
                # to use the page's manual refresh button.
                if not (unified_principal(self.headers) or self._legacy_admin_allowed()):
                    return
                if not self.server.app.trigger_run(force_ai=bool(payload.get("forceAi"))):
                    self._error(HTTPStatus.CONFLICT, "run_active", "A run is already active")
                    return
                self._json(HTTPStatus.ACCEPTED, {"status": "started"})
                return
            if path == "/api/config":
                if not self._legacy_admin_allowed():
                    return
                rollout = payload.get("rolloutPercent")
                source_rollout = payload.get("sourceRolloutPercent")
                enabled = payload.get("aiEnabled")
                if not isinstance(enabled, bool) or isinstance(rollout, bool) or not isinstance(rollout, int):
                    raise ValueError("aiEnabled and integer rolloutPercent are required")
                if source_rollout is not None and (
                    isinstance(source_rollout, bool) or not isinstance(source_rollout, int)
                ):
                    raise ValueError("sourceRolloutPercent must be an integer")
                self.server.app.service.configure(
                    ai_enabled=enabled,
                    rollout_percent=rollout,
                    source_rollout_percent=source_rollout,
                )
                self._json(HTTPStatus.OK, self.server.app.status())
                return
            if path == "/api/metrics/events":
                if self.headers.get("DNT", "") == "1":
                    self._json(HTTPStatus.OK, {"recorded": False, "reason": "do_not_track"})
                    return
                event_type = payload.get("eventType")
                article_id = payload.get("articleId", "")
                if not isinstance(event_type, str) or not isinstance(article_id, str):
                    raise ValueError("eventType and articleId must be strings")
                session_token = self._session_token()
                if session_token:
                    user_id = self.server.app.service.users.authenticate(
                        session_token,
                        self.headers.get("X-CSRF-Token", ""),
                        mutate=True,
                    )
                    actor_key = anonymized_key("user:" + user_id)
                else:
                    visitor = self.headers.get("X-News-Visitor", "")
                    if not 16 <= len(visitor) <= 128 or any(
                        character not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-"
                        for character in visitor
                    ):
                        raise ValueError("anonymous visitor identifier is invalid")
                    actor_key = anonymized_key("visitor:" + visitor)
                recorded = self.server.app.service.store.record_product_event(
                    event_type,
                    actor_key,
                    article_id=article_id,
                )
                self._json(HTTPStatus.ACCEPTED, {"recorded": recorded})
                return
            if path == "/api/articles/analyze":
                article_id = payload.get("articleId")
                if not isinstance(article_id, str) or not article_id:
                    raise ValueError("articleId is required")
                if not self.server.app.trigger_analysis(article_id):
                    self._error(
                        HTTPStatus.CONFLICT,
                        "analysis_unavailable",
                        "Article is missing, already complete, or already queued",
                    )
                    return
                self._json(HTTPStatus.ACCEPTED, {"status": "queued"})
                return
            if path == "/api/articles/content":
                article_id = payload.get("articleId")
                if not isinstance(article_id, str) or not article_id:
                    raise ValueError("articleId is required")
                if not self.server.app.trigger_content(article_id):
                    self._error(
                        HTTPStatus.CONFLICT,
                        "content_unavailable",
                        "Article is missing, already archived, or not licensed for full text",
                    )
                    return
                self._json(HTTPStatus.ACCEPTED, {"status": "fetching"})
                return
            if path == "/api/articles/translate":
                article_id = payload.get("articleId")
                if not isinstance(article_id, str) or not article_id:
                    raise ValueError("articleId is required")
                if not self.server.app.trigger_translation(article_id):
                    self._error(
                        HTTPStatus.CONFLICT,
                        "translation_unavailable",
                        "Article is missing, already translated, or has no visible content",
                    )
                    return
                self._json(HTTPStatus.ACCEPTED, {"status": "queued"})
                return
            if path == "/api/research":
                article_ids = payload.get("articleIds")
                if not isinstance(article_ids, list) or not all(
                    isinstance(item, str) for item in article_ids
                ):
                    raise ValueError("articleIds must be a list of IDs")
                result = self.server.app.service.submit_research(article_ids)
                self._json(HTTPStatus.ACCEPTED, {"job": result})
                return
            if path == "/api/research/translate":
                research_id = payload.get("researchId")
                if not isinstance(research_id, str) or not research_id:
                    raise ValueError("researchId is required")
                if not self.server.app.trigger_research_translation(research_id):
                    self._error(
                        HTTPStatus.CONFLICT,
                        "translation_unavailable",
                        "Research report is missing, incomplete, or already translated",
                    )
                    return
                self._json(HTTPStatus.ACCEPTED, {"status": "queued"})
                return
            if path == "/api/research/poll":
                updated = self.server.app.service.poll_research_jobs()
                self._json(HTTPStatus.OK, {"updated": updated})
                return
            if path == "/api/review":
                article_id = payload.get("articleId")
                score = payload.get("score")
                note = payload.get("note", "")
                if not isinstance(article_id, str) or isinstance(score, bool) or not isinstance(score, int) or not isinstance(note, str):
                    raise ValueError("articleId, integer score, and note are required")
                if not self.server.app.service.review(article_id, score, note):
                    self._error(HTTPStatus.NOT_FOUND, "article_not_found", "Completed article not found")
                    return
                self._json(HTTPStatus.OK, {"status": "saved"})
                return
        except ValueError as error:
            self._error(HTTPStatus.UNPROCESSABLE_ENTITY, "invalid_request", str(error))
            return
        except Exception as error:
            self._error(HTTPStatus.BAD_GATEWAY, "upstream_error", type(error).__name__)
            return
        self._error(HTTPStatus.NOT_FOUND, "not_found", "Route not found")

    def do_DELETE(self) -> None:
        if not self._require_unified_auth():
            return
        if not self._rate_limit(urlsplit(self.path).path):
            return
        if urlsplit(self.path).path != "/api/me":
            self._error(HTTPStatus.NOT_FOUND, "not_found", "Route not found")
            return
        user_id = self._user_id(mutate=True)
        if not user_id:
            return
        self.server.app.service.users.delete(user_id)
        self._json(HTTPStatus.OK, {"status": "deleted"})

    def _handle_admin_post(
        self, path: str, payload: dict[str, Any], actor: str
    ) -> None:
        service = self.server.app.service
        if path == "/api/admin/config":
            enabled = payload.get("aiEnabled")
            rollout = payload.get("rolloutPercent")
            source_rollout = payload.get("sourceRolloutPercent")
            if (
                not isinstance(enabled, bool)
                or isinstance(rollout, bool)
                or not isinstance(rollout, int)
                or isinstance(source_rollout, bool)
                or not isinstance(source_rollout, int)
            ):
                raise ValueError(
                    "aiEnabled, rolloutPercent, and sourceRolloutPercent are required"
                )
            service.configure(
                ai_enabled=enabled,
                rollout_percent=rollout,
                source_rollout_percent=source_rollout,
            )
            detail = {
                "aiEnabled": enabled,
                "rolloutPercent": max(0, min(100, rollout)),
                "sourceRolloutPercent": max(0, min(100, source_rollout)),
            }
            self._audit(actor, "rollout.configure", "service", "ai-news", detail)
            self._json(HTTPStatus.OK, service.status())
            return
        if path == "/api/admin/run":
            self._confirm("run:collection")
            if not self.server.app.trigger_run(force_ai=bool(payload.get("forceAi"))):
                self._error(HTTPStatus.CONFLICT, "run_active", "A run is already active")
                return
            self._audit(actor, "collection.run", "service", "ai-news", payload)
            self._json(HTTPStatus.ACCEPTED, {"status": "started"})
            return
        if path == "/api/admin/sources":
            source_id = payload.get("sourceId")
            fields = payload.get("fields")
            if not isinstance(source_id, str) or not isinstance(fields, dict):
                raise ValueError("sourceId and fields are required")
            source = service.save_admin_source(source_id, fields, actor=actor)
            self._audit(actor, "source.save", "source", source_id, fields)
            self._json(HTTPStatus.OK, {"source": source})
            return
        parts = [unquote(item) for item in path.split("/") if item]
        if (
            len(parts) == 5
            and parts[:3] == ["api", "admin", "sources"]
            and parts[4] == "license-reviews"
        ):
            source_id = parts[3]
            self._confirm(f"license-review:{source_id}")
            source, review = service.record_admin_source_license_review(
                source_id, payload, actor=actor
            )
            self._audit(
                actor,
                "source.license-review",
                "source",
                source_id,
                {"reviewId": review["id"], "reviewState": review["review_state"]},
            )
            self._json(HTTPStatus.CREATED, {"source": source, "review": review})
            return
        if len(parts) == 5 and parts[:3] == ["api", "admin", "complaints"] and parts[4] == "review":
            complaint_id = parts[3]
            status, resolution = payload.get("status"), payload.get("resolution", "")
            if not isinstance(status, str) or not isinstance(resolution, str):
                raise ValueError("status and resolution are required")
            if status == "accepted":
                self._confirm(f"complaint:{complaint_id}")
            complaint = service.review_copyright_complaint(
                complaint_id, status=status, resolution=resolution, reviewer=actor
            )
            self._audit(actor, "complaint.review", "complaint", complaint_id, {"status": status})
            self._json(HTTPStatus.OK, {"complaint": complaint})
            return
        if len(parts) == 5 and parts[:3] == ["api", "admin", "feedback"] and parts[4] == "review":
            feedback_id = parts[3]
            status, resolution = payload.get("status"), payload.get("resolution", "")
            if not isinstance(status, str) or not isinstance(resolution, str):
                raise ValueError("status and resolution are required")
            if status == "withdrawn":
                self._confirm(f"withdraw:{feedback_id}")
            feedback = service.users.review_feedback(
                feedback_id, status=status, resolution=resolution, reviewer=actor
            )
            revision = None
            if status == "withdrawn":
                service.store.update_analysis(
                    str(feedback["analysis_id"]),
                    state="withdrawn",
                    error_code="withdrawn_after_feedback",
                )
            elif status == "revision_requested":
                previous = service.store.analysis(str(feedback["analysis_id"]))
                if previous and previous.get("cluster_id"):
                    revision, _ = service.submit_event_analysis(
                        str(previous["cluster_id"]), user_id=f"admin:{actor}", force=True
                    )
            self._audit(actor, "feedback.review", "feedback", feedback_id, {"status": status})
            self._json(HTTPStatus.OK, {"feedback": feedback, "revision": revision})
            return
        if len(parts) == 5 and parts[:3] == ["api", "admin", "sources"] and parts[4] == "pause":
            source_id = parts[3]
            paused = payload.get("paused")
            reason = payload.get("reason", "")
            if not isinstance(paused, bool) or not isinstance(reason, str):
                raise ValueError("paused and reason are required")
            if paused:
                self._confirm(f"pause:{source_id}")
            service.store.set_source_paused(source_id, paused, reason)
            self._audit(actor, "source.pause" if paused else "source.resume", "source", source_id, {"reason": reason})
            self._json(HTTPStatus.OK, {"status": "paused" if paused else "active"})
            return
        if len(parts) == 5 and parts[:3] == ["api", "admin", "articles"]:
            article_id = parts[3]
            action = parts[4]
            if action == "retry":
                self._confirm(f"retry:{article_id}")
                if not service.store.retry_article(article_id):
                    self._error(HTTPStatus.CONFLICT, "retry_unavailable", "Article is not retryable")
                    return
                queued = self.server.app.trigger_analysis(article_id)
                self._audit(actor, "article.retry", "article", article_id, {"queued": queued})
                self._json(HTTPStatus.ACCEPTED, {"status": "queued" if queued else "pending"})
                return
            if action == "reparse":
                self._confirm(f"reparse:{article_id}")
                title = payload.get("title", "")
                body = payload.get("body", "")
                reason = payload.get("reason", "")
                if not all(isinstance(item, str) for item in (title, body, reason)):
                    raise ValueError("title, body, and reason must be strings")
                if not service.store.apply_parse_override(
                    article_id,
                    title=title,
                    body=body,
                    reason=reason,
                    updated_by=actor,
                ):
                    self._error(HTTPStatus.NOT_FOUND, "article_not_found", "Article not found")
                    return
                self._audit(actor, "article.reparse", "article", article_id, {"reason": reason, "titleChanged": bool(title), "bodyChanged": bool(body)})
                self._json(HTTPStatus.OK, {"status": "reparsed"})
                return
            if action == "remove":
                self._confirm(f"remove:{article_id}")
                reason = payload.get("reason", "")
                complaint_id = payload.get("complaintId")
                if not isinstance(reason, str) or (
                    complaint_id is not None and not isinstance(complaint_id, str)
                ):
                    raise ValueError("reason and complaintId are invalid")
                if not service.remove_article(
                    article_id, reason=reason, complaint_id=complaint_id
                ):
                    self._error(HTTPStatus.NOT_FOUND, "article_not_found", "Article not found")
                    return
                self._audit(
                    actor,
                    "article.remove",
                    "article",
                    article_id,
                    {"reason": reason, "complaintId": complaint_id},
                )
                self._json(HTTPStatus.OK, {"status": "removed"})
                return
        self._error(HTTPStatus.NOT_FOUND, "not_found", "Route not found")

    def _legacy_admin_allowed(self) -> bool:
        token_file = self.server.app.service.settings.admin_token_file
        if token_file and token_file.is_file():
            return bool(self._admin_actor())
        return True

    def _session_token(self) -> str:
        value = self.headers.get("Authorization", "")
        return value[len("Session "):].strip() if value.startswith("Session ") else ""

    def _user_id(self, *, mutate: bool = False) -> str | None:
        central = unified_principal(self.headers) if unified_auth_enabled() else None
        if central:
            username = central.get("username")
            if isinstance(username, str) and username.strip():
                return self.server.app.service.users.ensure_external(username)
        try:
            return self.server.app.service.users.authenticate(
                self._session_token(),
                self.headers.get("X-CSRF-Token", ""),
                mutate=mutate,
            )
        except PermissionError:
            self._error(HTTPStatus.UNAUTHORIZED, "session_invalid", "User session is invalid")
            return None

    def _admin_actor(self) -> str | None:
        token_file = self.server.app.service.settings.admin_token_file
        if not token_file or not token_file.is_file():
            self._security_event("admin_auth_unconfigured", "high")
            self._error(
                HTTPStatus.SERVICE_UNAVAILABLE,
                "admin_auth_unconfigured",
                "Administrator authentication is not configured",
            )
            return None
        expected = token_file.read_text(encoding="utf-8").strip()
        authorization = self.headers.get("Authorization", "")
        supplied = (
            authorization[len("Bearer "):].strip()
            if authorization.startswith("Bearer ")
            else ""
        )
        if not expected or not supplied or not hmac.compare_digest(expected, supplied):
            self._security_event("admin_auth_failed", "high")
            self._error(HTTPStatus.UNAUTHORIZED, "admin_unauthorized", "Administrator token is invalid")
            return None
        actor = self.headers.get("X-Admin-Actor", "admin").strip()[:80]
        return actor or "admin"

    def _confirm(self, expected: str) -> None:
        if self.headers.get("X-Confirm-Action", "") != expected:
            raise ValueError(f"High-risk action requires confirmation: {expected}")

    def _audit(
        self,
        actor: str,
        action: str,
        target_type: str,
        target_id: str,
        detail: dict[str, Any],
    ) -> None:
        self.server.app.service.store.record_audit(
            request_id=self.request_id,
            actor=actor,
            action=action,
            target_type=target_type,
            target_id=target_id,
            detail=detail,
            remote_address=anonymized_key(self.client_address[0]),
        )

    def _payload(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as error:
            raise ValueError("Invalid Content-Length") from error
        if length > 65_536:
            self._security_event("oversized_request", "medium", {"contentLength": length})
            raise ValueError("Request body is too large")
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as error:
            raise ValueError("Request body must be JSON") from error
        if not isinstance(payload, dict):
            raise ValueError("Request body must be an object")
        return payload

    def _error(self, status: HTTPStatus, code: str, message: str) -> None:
        self._json(status, {"error": {"code": code, "message": message}})

    def _json(
        self,
        status: HTTPStatus,
        payload: Any,
        *,
        cache_seconds: int = 0,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self._raw(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode(),
            "application/json; charset=utf-8",
            status,
            cache_seconds=cache_seconds,
            extra_headers=extra_headers,
        )

    def _raw(
        self,
        body: bytes,
        content_type: str,
        status: HTTPStatus = HTTPStatus.OK,
        *,
        cache_seconds: int = 0,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        # Authenticated responses must never be stored in a shared proxy cache.
        # Otherwise an edge can replay a logged-in response to an anonymous user
        # without giving the origin a chance to run the session check.
        cacheable = bool(cache_seconds) and not unified_auth_enabled()
        etag = '"' + hashlib.sha256(body).hexdigest()[:32] + '"'
        if cacheable and self.headers.get("If-None-Match") == etag:
            self.send_response(HTTPStatus.NOT_MODIFIED)
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", f"public, max-age={cache_seconds}")
            self.send_header("X-Request-ID", self.request_id)
            self.end_headers()
            self._record_metric(int(HTTPStatus.NOT_MODIFIED))
            return
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header(
            "Cache-Control",
            f"public, max-age={cache_seconds}"
            if cacheable
            else ("private, no-store" if unified_auth_enabled() else "no-store"),
        )
        if cacheable:
            self.send_header("ETag", etag)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Request-ID", self.request_id)
        for name, value in (extra_headers or {}).items():
            self.send_header(name, value)
        if content_type.startswith("text/html"):
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; img-src 'self' https: data:; "
                "style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                "connect-src 'self'; base-uri 'none'; form-action 'self'; "
                "frame-ancestors 'none'",
            )
        self.end_headers()
        self.wfile.write(body)
        self._record_metric(int(status))

    def _rate_limit(self, path: str) -> bool:
        if path == "/healthz":
            return True
        if path.startswith("/api/admin/"):
            category = "admin"
        elif path.startswith("/api/account/") or path == "/api/copyright/complaints":
            category = "account"
        elif path.startswith("/api/me/") or path == "/api/me":
            category = "user"
        else:
            category = "public"
        identity = self.client_address[0]
        if category == "user" and self._session_token():
            identity += ":" + anonymized_key(self._session_token())
        decision = self.server.app.rate_limiter.check(category, identity)
        if decision.allowed:
            return True
        self._security_event(
            "rate_limit_exceeded",
            "medium",
            {"category": category, "retryAfter": decision.retry_after},
        )
        self._json(
            HTTPStatus.TOO_MANY_REQUESTS,
            {"error": {"code": "rate_limited", "message": "Request rate limit exceeded"}},
            extra_headers={"Retry-After": str(decision.retry_after)},
        )
        return False

    def _security_event(
        self, event_type: str, severity: str, detail: dict[str, Any] | None = None
    ) -> None:
        self.server.app.service.store.record_security_event(
            event_type,
            severity=severity,
            actor_key=anonymized_key(self.client_address[0]),
            path=urlsplit(self.path).path,
            detail=detail,
        )

    def _record_metric(self, status_code: int) -> None:
        if self.metric_recorded:
            return
        self.metric_recorded = True
        path = urlsplit(self.path).path
        category = "search" if path == "/api/articles" else "api"
        self.server.app.service.store.record_api_metric(
            category,
            path,
            status_code=status_code,
            duration_ms=round((time.monotonic() - self.request_started) * 1000),
        )


def create_server(service: NewsService) -> tuple[NewsApplication, NewsHttpServer]:
    app = NewsApplication(service)
    server = NewsHttpServer((service.settings.host, service.settings.port), app)
    return app, server
