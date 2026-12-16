(() => {
  'use strict';
  const params = new URLSearchParams(location.search);
  const featureId = params.get('featureId') || '';
  const workspaceId = params.get('workspaceId') || '';
  const ideaId = params.get('ideaId') || '';
  const integratedMode = Boolean(ideaId);
  const integratedBase = ideaId ? `/api/ideas/${encodeURIComponent(ideaId)}/governance` : '';
  const state = { data:null, preflight:null, components:[], skills:[], trash:null, audit:[], context:null, tab:'pending', view:'overview', busy:false, pendingDeletion:null };
  const $ = (selector) => document.querySelector(selector);
  const CHECK_LABELS = {
    requirements:'Requirements', ui_impact:'UI Impact', design_profile:'Design Profile',
    design_intent:'Design Intent', design_decision:'Design Decision',
    existing_components:'Existing Components', ux_states:'UX States', responsive:'Responsive',
    theme:'Theme', accessibility:'Accessibility', qa:'QA'
  };

  function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>'"]/g, (character) => ({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'})[character]);
  }
  function summarize(payload) {
    const entries = Object.entries(payload || {});
    if (!entries.length) return '无内容';
    return entries.slice(0, 3).map(([key, value]) => key + ': ' + (typeof value === 'string' ? value : JSON.stringify(value))).join(' · ');
  }
  async function api(path, options = {}) {
    const writeHeaders = options.method === 'POST' ? {'Idempotency-Key':crypto.randomUUID()} : {};
    const workspaceHeaders = integratedMode ? {} : {'X-Workspace-Id':workspaceId};
    const response = await fetch(path, {...options, headers:{'Content-Type':'application/json',...workspaceHeaders,...writeHeaders,...(options.headers || {})}});
    const body = await response.json().catch(() => ({}));
    if (!response.ok) {
      const error = new Error(body.message || body.error || 'request_failed');
      error.status = response.status;
      throw error;
    }
    return body;
  }
  function suggestedItems() {
    if (!state.data) return [];
    return [
      ...state.data.profiles.filter((item) => item.status === 'suggested').map((item) => ({...item,resourceType:'profiles',kind:item.profileType + ' profile',meta:item.scopeType + ' · Revision ' + item.revisionNumber,summary:summarize(item.payload)})),
      ...state.data.memoryCandidates.filter((item) => item.status === 'suggested').map((item) => ({...item,resourceType:'candidates',kind:item.memoryType,meta:item.sourceType + ' · expires ' + new Date(item.expiresAt).toLocaleDateString('zh-CN'),summary:summarize(item.content)}))
    ];
  }
  function renderMetrics() {
    const profiles = state.data?.profiles || [];
    const candidates = state.data?.memoryCandidates || [];
    const all = [...profiles, ...candidates];
    $('#pendingCount').textContent = all.filter((item) => item.status === 'suggested').length;
    $('#confirmedCount').textContent = all.filter((item) => item.status === 'confirmed').length;
    $('#rejectedCount').textContent = all.filter((item) => item.status === 'rejected').length;
    $('#revisionCount').textContent = profiles.length;
  }
  function renderPending() {
    const items = suggestedItems();
    $('#queueSummary').textContent = items.length + ' 条建议';
    $('#governanceList').innerHTML = items.length ? items.map((item) => `
      <article class="governance-row" data-resource="${item.resourceType}" data-id="${item.id}">
        <div class="item-kind"><strong>${escapeHtml(item.kind)}</strong>${escapeHtml(item.meta)}</div>
        <div class="item-copy"><p>${escapeHtml(item.summary)}</p><span>${escapeHtml(item.createdBy)} · ${new Date(item.createdAt).toLocaleString('zh-CN')}</span></div>
        <div class="actions"><button class="reject" data-decision="rejected" type="button">拒绝</button><button class="confirm" data-decision="confirmed" type="button">确认</button></div>
      </article>`).join('') : '<div class="empty">当前没有待治理内容</div>';
  }
  function revisionLabel(item) { return item.profileType + ' / ' + item.scopeType + ' / R' + item.revisionNumber + ' / ' + item.status; }
  function renderHistory() {
    const profiles = state.data?.profiles || [];
    $('#historySummary').textContent = profiles.length + ' 个 Revision';
    const previousLeft = $('#leftRevision').value;
    const previousRight = $('#rightRevision').value;
    const options = profiles.map((item) => `<option value="${item.id}">${escapeHtml(revisionLabel(item))}</option>`).join('');
    $('#leftRevision').innerHTML = options;
    $('#rightRevision').innerHTML = options;
    $('#leftRevision').value = profiles.some((item) => item.id === previousLeft) ? previousLeft : profiles[1]?.id || profiles[0]?.id || '';
    $('#rightRevision').value = profiles.some((item) => item.id === previousRight) ? previousRight : profiles[0]?.id || '';
    $('#historyList').innerHTML = profiles.length ? profiles.map((item) => `<div class="history-row"><strong>R${item.revisionNumber}</strong><span class="status ${item.status}">${item.status}</span><span>${escapeHtml(item.profileType)} · ${escapeHtml(item.scopeType)}</span><span>${new Date(item.createdAt).toLocaleString('zh-CN')}</span></div>`).join('') : '<div class="empty">还没有 Profile Revision</div>';
    renderComparison();
  }
  function renderComparison() {
    const profiles = state.data?.profiles || [];
    const left = profiles.find((item) => item.id === $('#leftRevision').value);
    const right = profiles.find((item) => item.id === $('#rightRevision').value);
    if (!left || !right) { $('#comparison').innerHTML = '<div class="empty">至少需要两个 Revision 才能比较</div>'; return; }
    const keys = [...new Set([...Object.keys(left.payload), ...Object.keys(right.payload)])].sort();
    $('#comparison').innerHTML = keys.map((key) => {
      const before = JSON.stringify(left.payload[key] ?? null, null, 2);
      const after = JSON.stringify(right.payload[key] ?? null, null, 2);
      const changed = before !== after ? ' is-changed' : '';
      return `<div class="diff-row"><div class="diff-key">${escapeHtml(key)}</div><div class="diff-value${changed}">${escapeHtml(before)}</div><div class="diff-value${changed}">${escapeHtml(after)}</div></div>`;
    }).join('');
  }
  function requiredChecks() { return new Set(state.preflight?.minimumChecks?.[$('#uiImpact').value] || []); }
  function renderCheckGrid() {
    const required = requiredChecks();
    const available = {...(state.preflight?.autoEvidence || {}),...(state.preflight?.evidence || {})};
    $('#checkGrid').innerHTML = Object.entries(CHECK_LABELS).map(([key, label]) => {
      const checked = key === 'ui_impact' || Boolean(available[key]);
      const hint = available[key] ? '已从项目记录识别' : required.has(key) ? '当前流程必需' : '建议补充';
      return `<label class="check-row"><input type="checkbox" data-check="${key}" ${checked ? 'checked' : ''} ${key === 'ui_impact' ? 'disabled' : ''} /><span><strong>${label}</strong><span>${hint}</span></span>${required.has(key) ? '<span class="required-mark">REQUIRED</span>' : ''}</label>`;
    }).join('');
  }
  function renderPreflight() {
    const runs = state.preflight?.runs || [];
    if (state.preflight?.uiImpact) $('#uiImpact').value = state.preflight.uiImpact;
    renderCheckGrid();
    $('#preflightSummary').textContent = runs.length ? '最近结果 ' + runs[0].effectiveOutcome.toUpperCase() : '尚未运行';
    $('#preflightHistory').innerHTML = runs.length ? runs.map((run) => `<div class="preflight-run"><span class="outcome ${run.effectiveOutcome}">${run.effectiveOutcome}</span><span>${run.uiImpact.toUpperCase()} · ${run.checks.filter((item) => item.outcome === 'blocked').length} 个阻断${run.override ? ' · 已 Override' : ''}</span>${run.outcome === 'blocked' && !run.override ? `<button class="primary-command" data-override-run="${run.id}" type="button">Override</button>` : `<time>${new Date(run.createdAt).toLocaleString('zh-CN')}</time>`}</div>`).join('') : '<div class="empty">还没有 Preflight 记录</div>';
  }
  function renderComponents() {
    $('#componentSummary').textContent = state.components.length + ' 个组件';
    $('#componentList').innerHTML = state.components.length ? state.components.map((item) => {
      const version = item.latestVersion || {};
      const screenshot = version.screenshot_urls?.[0];
      return `<article class="registry-row"><div><strong>${escapeHtml(item.name)}</strong><span>${escapeHtml(item.source)} · ${escapeHtml(item.status)} · ${escapeHtml(version.version || '-')}</span></div><div><span>${escapeHtml(item.purpose)}</span><div class="capability-list">${item.capabilities.map((value) => `<span>${escapeHtml(value)}</span>`).join('')}</div></div><div>${screenshot ? `<a href="${escapeHtml(screenshot)}" target="_blank" rel="noreferrer">截图预览</a>` : ''}<span>${escapeHtml(version.code_path || '')}</span></div></article>`;
    }).join('') : '<div class="empty">没有匹配的组件</div>';
  }
  function renderSkills() {
    $('#skillSummary').textContent = state.skills.length + ' 个已授权 Skill';
    $('#skillList').innerHTML = state.skills.length ? state.skills.map((item) => `<article class="registry-row"><div><strong>${escapeHtml(item.name)}</strong><span>${escapeHtml(item.source)} · ${escapeHtml(item.latestVersion.version)}</span></div><div class="capability-list">${item.capabilities.map((value) => `<span>${escapeHtml(value)}</span>`).join('')}</div><div><span>${item.latestVersion.tool_permissions.map(escapeHtml).join(' · ')}</span><span>${escapeHtml(item.latestVersion.last_reviewed_at)}</span></div></article>`).join('') : '<div class="empty">没有匹配的已授权 Skill</div>';
  }
  function renderTrash() {
    const items = [...(state.trash?.projects || []).map((item) => ({...item,kind:'Project'})),...(state.trash?.features || []).map((item) => ({...item,kind:'Feature'}))];
    $('#trashList').innerHTML = items.length ? items.map((item) => `<article class="registry-row"><div><strong>${escapeHtml(item.title)}</strong><span>${escapeHtml(item.kind)} · ${escapeHtml(item.displayCode)}</span></div><div><span>删除于 ${new Date(item.deletedAt).toLocaleString('zh-CN')}</span><span>${escapeHtml(item.deletedBy)}</span></div><div><span>清理时间 ${new Date(item.purgeAfter).toLocaleDateString('zh-CN')}</span><span>${escapeHtml(item.deletionBatchId)}</span></div>${item.kind === 'Feature' ? `<button class="primary-command" data-restore-batch="${item.deletionBatchId}" type="button">恢复</button>` : ''}</article>`).join('') : '<div class="empty">垃圾箱为空</div>';
  }
  function renderAudit() {
    $('#auditSummary').textContent = state.audit.length + ' 条事件';
    $('#auditList').innerHTML = state.audit.length ? state.audit.map((item) => `<div class="audit-row"><div><strong>${escapeHtml(item.action)}</strong><span>${escapeHtml(item.source)}</span></div><span>${escapeHtml(item.entityType)} · ${escapeHtml(item.entityId)}</span><time>${new Date(item.at).toLocaleString('zh-CN')}</time></div>`).join('') : '<div class="empty">还没有审计记录</div>';
  }
  function render() {
    $('#featureTitle').textContent = state.data.feature.title;
    $('#featureCode').textContent = state.data.feature.displayCode;
    renderMetrics(); renderPending(); renderHistory(); renderPreflight(); renderComponents(); renderSkills(); renderTrash(); renderAudit();
    window.lucide?.createIcons();
  }
  function showResult(title, value) {
    $('#actionResultTitle').textContent = title;
    $('#actionResultBody').textContent = typeof value === 'string' ? value : JSON.stringify(value, null, 2);
    $('#actionResult').hidden = false;
    $('#closeResultButton').focus();
    window.lucide?.createIcons();
  }
  function setBusy(value) {
    state.busy = value;
    document.querySelectorAll('.action-bar button,.primary-command').forEach((button) => { button.disabled = value; });
  }
  async function decide(row, status) {
    if (state.busy) return;
    setBusy(true);
    const collection = row.dataset.resource === 'profiles' ? state.data.profiles : state.data.memoryCandidates;
    const item = collection.find((value) => value.id === row.dataset.id);
    try {
      if (integratedMode) {
        await api(`${integratedBase}/decision`, {method:'POST',body:JSON.stringify({resourceType:row.dataset.resource,itemId:item.id,status,expectedVersion:item.version})});
      } else {
        await api(`/api/v2/features/${encodeURIComponent(featureId)}/governance/${row.dataset.resource}/${encodeURIComponent(item.id)}/decision`, {method:'POST',body:JSON.stringify({status,expectedVersion:item.version})});
      }
      await load();
    } catch (error) { showError(error.message); } finally { setBusy(false); }
  }
  async function loadRegistry() {
    if (integratedMode) {
      const componentQuery = $('#componentQuery').value.trim().toLocaleLowerCase('zh-CN');
      const componentPurpose = $('#componentPurpose').value.trim().toLocaleLowerCase('zh-CN');
      const skillQuery = $('#skillQuery').value.trim().toLocaleLowerCase('zh-CN');
      const capabilityQuery = $('#skillCapability').value.trim().toLocaleLowerCase('zh-CN');
      state.components = (state.data?.components || []).filter((item) => (!componentQuery || item.name.toLocaleLowerCase('zh-CN').includes(componentQuery)) && (!componentPurpose || item.purpose.toLocaleLowerCase('zh-CN').includes(componentPurpose)));
      state.skills = (state.data?.skills || []).filter((item) => (!skillQuery || item.name.toLocaleLowerCase('zh-CN').includes(skillQuery)) && (!capabilityQuery || item.capabilities.some((value) => value.toLocaleLowerCase('zh-CN').includes(capabilityQuery))));
      renderComponents(); renderSkills();
      return;
    }
    const componentQuery = new URLSearchParams({q:$('#componentQuery').value,purpose:$('#componentPurpose').value});
    const skillQuery = new URLSearchParams({q:$('#skillQuery').value});
    const capabilities = $('#skillCapability').value.trim();
    if (capabilities) skillQuery.set('capability', capabilities);
    const [components, skills] = await Promise.all([
      api(`/api/v2/workspaces/${encodeURIComponent(workspaceId)}/registry/components?${componentQuery}`),
      api(`/api/v2/workspaces/${encodeURIComponent(workspaceId)}/registry/skills?${skillQuery}`)
    ]);
    state.components = components.items; state.skills = skills.items; renderComponents(); renderSkills();
  }
  async function runPreflight() {
    if (state.busy) return;
    setBusy(true);
    const evidence = {};
    document.querySelectorAll('[data-check]:checked').forEach((input) => { if (input.dataset.check !== 'ui_impact') evidence[input.dataset.check] = ['workspace-user confirmed']; });
    try {
      if (integratedMode) {
        await api(`${integratedBase}/preflight`, {method:'POST',body:JSON.stringify({uiImpact:$('#uiImpact').value,evidence})});
        await load();
      } else {
        await api(`/api/v2/features/${encodeURIComponent(featureId)}/preflight`, {method:'POST',body:JSON.stringify({uiImpact:$('#uiImpact').value,evidence})});
        state.preflight = await api(`/api/v2/features/${encodeURIComponent(featureId)}/preflight`);
        state.audit = (await api(`/api/v2/workspaces/${encodeURIComponent(workspaceId)}/audit`)).items;
        renderPreflight(); renderAudit();
      }
    } catch (error) { showError(error.message); } finally { setBusy(false); }
  }
  async function overridePreflight(runId) {
    const reason = window.prompt('请输入 Override 原因（至少 10 个字符）');
    if (!reason) return;
    setBusy(true);
    try {
      if (integratedMode) {
        await api(`${integratedBase}/preflight/${encodeURIComponent(runId)}/override`, {method:'POST',body:JSON.stringify({reason})});
        await load();
      } else {
        await api(`/api/v2/features/${encodeURIComponent(featureId)}/preflight/${encodeURIComponent(runId)}/override`, {method:'POST',body:JSON.stringify({reason})});
        state.preflight = await api(`/api/v2/features/${encodeURIComponent(featureId)}/preflight`);
        state.audit = (await api(`/api/v2/workspaces/${encodeURIComponent(workspaceId)}/audit`)).items;
        renderPreflight(); renderAudit();
      }
    } catch (error) { showError(error.message); } finally { setBusy(false); }
  }
  async function restoreBatch(batchId, expectedVersions) {
    await api(`/api/v2/workspaces/${encodeURIComponent(workspaceId)}/trash/${encodeURIComponent(batchId)}/restore`, {method:'POST',body:JSON.stringify({expectedVersions})});
    state.trash = await api(`/api/v2/workspaces/${encodeURIComponent(workspaceId)}/trash`);
    state.audit = (await api(`/api/v2/workspaces/${encodeURIComponent(workspaceId)}/audit`)).items;
    renderTrash(); renderAudit();
  }
  async function deleteFeature() {
    if (integratedMode || state.busy || !state.data) return;
    setBusy(true);
    try {
      const deletion = await api(`/api/v2/features/${encodeURIComponent(featureId)}/delete`, {method:'POST',body:JSON.stringify({expectedVersion:state.data.feature.version})});
      state.pendingDeletion = deletion;
      $('#undoSnackbar').hidden = false;
      $('#undoDeleteButton').focus();
      state.pendingDeletion.timer = setTimeout(() => {
        state.pendingDeletion = null;
        $('#undoSnackbar').hidden = true;
        location.assign('/#/dashboard');
      }, deletion.undoWindowSeconds * 1000);
    } catch (error) { showError(error.message); } finally { setBusy(false); }
  }
  async function undoFeatureDelete() {
    const pending = state.pendingDeletion;
    if (!pending) return;
    clearTimeout(pending.timer);
    try {
      await restoreBatch(pending.deletionBatchId,Object.fromEntries(pending.items.map((item) => [item.id,item.version])));
      state.pendingDeletion = null;
      $('#undoSnackbar').hidden = true;
      await load();
    } catch (error) { showError(error.message); }
  }
  async function analyze() {
    state.context = await api(integratedMode ? `${integratedBase}/context` : `/api/v2/features/${encodeURIComponent(featureId)}/context`);
    showResult(integratedMode ? '项目上下文分析' : 'AI 分析',{contextHash:state.context.contextHash,contextSnapshotId:state.context.contextSnapshotId,sourceRevisionIds:state.context.sourceRevisionIds,sections:Object.keys(state.context.context || {})});
  }
  function generateSpec() {
    showResult('UX / Design Spec',{confirmedProfiles:state.data.profiles.filter((item) => item.status === 'confirmed').map((item) => ({type:item.profileType,revision:item.revisionNumber,payload:item.payload})),designDecisions:state.data.designDecisions,states:['loading','empty','error','disabled','hover','focus','active','offline','conflict'],viewports:['1440x900','1024x768','390x844'],themes:['light','dark','system']});
  }
  function exploreDesign() {
    const profiles = state.data.profiles.filter((item) => item.profileType === 'design');
    showResult('设计探索',{decisions:state.data.designDecisions,designProfiles:profiles,comparisonReady:profiles.length > 1});
  }
  async function generateBrief() {
    if (!state.context) state.context = await api(integratedMode ? `${integratedBase}/context` : `/api/v2/features/${encodeURIComponent(featureId)}/context`);
    const result = await api(integratedMode ? `${integratedBase}/briefs` : `/api/v2/features/${encodeURIComponent(featureId)}/briefs`,{method:'POST',headers:{'Idempotency-Key':crypto.randomUUID()},body:JSON.stringify({contextHash:state.context.contextHash})});
    showResult(integratedMode ? '开发 Brief' : 'AI Brief',result.brief);
  }
  async function previewReport() {
    const briefs = await api(integratedMode ? `${integratedBase}/briefs` : `/api/v2/features/${encodeURIComponent(featureId)}/briefs`);
    const latest = briefs.items.at(-1) || null;
    showResult('Agent Report',{featureId:integratedMode ? ideaId : featureId,briefId:latest?.id || null,briefVersion:latest?.briefVersion || null,contextHash:latest?.contextHash || state.context?.contextHash || null,files:state.components.map((item) => item.latestVersion?.code_path).filter(Boolean),components:[],skills:state.skills.map((item) => item.name),tests:state.preflight?.runs?.[0]?.checks || [],visualReview:null,knownIssues:state.preflight?.runs?.[0]?.checks?.filter((item) => item.outcome === 'blocked').map((item) => item.label) || [],memoryCandidates:state.data.memoryCandidates.filter((item) => item.status === 'confirmed'),nextActions:latest?.brief?.nextActions || []});
  }
  function showError(message) {
    $('#errorMessage').textContent = message;
    $('#errorState').hidden = false;
    $('#connection').classList.remove('is-ready');
    $('#connection').lastChild.textContent = navigator.onLine ? '需要处理' : '离线';
    window.lucide?.createIcons();
  }
  async function load() {
    if (!integratedMode && (!featureId || !workspaceId)) { showError('缺少 Feature 或 Workspace 标识'); return; }
    setBusy(true);
    try {
      if (integratedMode) {
        state.data = await api(`${integratedBase}/bootstrap`,{method:'POST',body:'{}'});
        state.preflight = state.data.preflight;
        state.trash = {projects:[],features:[]};
        state.audit = state.data.audit;
      } else {
        state.data = await api(`/api/v2/features/${encodeURIComponent(featureId)}/governance`);
        const [preflight, trash, audit] = await Promise.all([
          api(`/api/v2/features/${encodeURIComponent(featureId)}/preflight`),
          api(`/api/v2/workspaces/${encodeURIComponent(workspaceId)}/trash`),
          api(`/api/v2/workspaces/${encodeURIComponent(workspaceId)}/audit`)
        ]);
        state.preflight = preflight; state.trash = trash; state.audit = audit.items;
      }
      await loadRegistry();
      $('#errorState').hidden = true;
      $('#connection').classList.add('is-ready');
      $('#connection').lastChild.textContent = '已同步';
      render();
    } catch (error) { showError(error.message); } finally { setBusy(false); }
  }
  function switchView(view) {
    state.view = view;
    $('#actionResult').hidden = true;
    document.querySelectorAll('.workspace-tab').forEach((button) => { const active = button.dataset.view === view; button.classList.toggle('is-active',active); button.setAttribute('aria-selected',String(active)); });
    document.querySelectorAll('[data-panel]').forEach((panel) => { panel.hidden = panel.dataset.panel !== view; });
  }
  function applyTheme(value) {
    localStorage.setItem('ideas-theme',value);
    if (value === 'system') delete document.documentElement.dataset.theme;
    else document.documentElement.dataset.theme = value;
    document.querySelectorAll('[data-theme-value]').forEach((button) => { const active = button.dataset.themeValue === value; button.classList.toggle('is-active',active); button.setAttribute('aria-pressed',String(active)); });
    const dark = value === 'dark' || (value === 'system' && matchMedia('(prefers-color-scheme: dark)').matches);
    document.querySelector('meta[name="theme-color"]').content = dark ? '#121714' : '#f5f6f4';
  }
  function configureIntegratedMode() {
    if (!integratedMode) return;
    $('#deleteFeatureButton').hidden = true;
    document.querySelector('[data-view="trash"]').hidden = true;
    $('#backToIdea').href = `/#/idea/${encodeURIComponent(ideaId)}`;
    $('#backToIdea').title = '返回项目详情';
    $('#backToIdea').setAttribute('aria-label','返回项目详情');
    document.querySelector('[data-view="components"] span').textContent = '资料';
    document.querySelector('[data-view="skills"] span').textContent = '流程';
    document.querySelector('[data-panel="components"] h2').textContent = '项目资料';
    document.querySelector('[data-panel="skills"] h2').textContent = '流程能力';
    $('#analyzeButton').innerHTML = '<i data-lucide="scan-search"></i>上下文分析';
    $('#briefButton').innerHTML = '<i data-lucide="sparkles"></i>生成开发 Brief';
  }
  document.addEventListener('click',(event) => {
    const workspaceTab = event.target.closest('.workspace-tab'); if (workspaceTab) switchView(workspaceTab.dataset.view);
    const governanceTab = event.target.closest('.tab');
    if (governanceTab) {
      state.tab = governanceTab.id === 'historyTab' ? 'history' : 'pending';
      document.querySelectorAll('.tab').forEach((item) => { const active = item === governanceTab; item.classList.toggle('is-active',active); item.setAttribute('aria-selected',String(active)); });
      $('#pendingPanel').hidden = state.tab !== 'pending'; $('#historyPanel').hidden = state.tab !== 'history';
    }
    const decision = event.target.closest('[data-decision]'); if (decision) decide(decision.closest('.governance-row'),decision.dataset.decision);
    const override = event.target.closest('[data-override-run]'); if (override) overridePreflight(override.dataset.overrideRun);
    const restore = event.target.closest('[data-restore-batch]');
    if (restore) {
      const batchId = restore.dataset.restoreBatch;
      const expectedVersions = Object.fromEntries((state.trash?.features || []).filter((item) => item.deletionBatchId === batchId).map((item) => [item.id,item.version]));
      restoreBatch(batchId,expectedVersions).catch((error) => showError(error.message));
    }
    const theme = event.target.closest('[data-theme-value]'); if (theme) applyTheme(theme.dataset.themeValue);
  });
  $('#leftRevision').addEventListener('change',renderComparison);
  $('#rightRevision').addEventListener('change',renderComparison);
  $('#uiImpact').addEventListener('change',renderCheckGrid);
  let registryTimer = 0;
  ['#componentQuery','#componentPurpose','#skillQuery','#skillCapability'].forEach((selector) => $(selector).addEventListener('input',() => { clearTimeout(registryTimer); registryTimer = setTimeout(() => loadRegistry().catch((error) => showError(error.message)),180); }));
  $('#runPreflightButton').addEventListener('click',runPreflight);
  $('#deleteFeatureButton').addEventListener('click',deleteFeature);
  $('#undoDeleteButton').addEventListener('click',undoFeatureDelete);
  $('#retryButton').addEventListener('click',load);
  $('#analyzeButton').addEventListener('click',() => analyze().catch((error) => showError(error.message)));
  $('#specButton').addEventListener('click',generateSpec);
  $('#exploreButton').addEventListener('click',exploreDesign);
  $('#briefButton').addEventListener('click',() => generateBrief().catch((error) => showError(error.message)));
  $('#reportButton').addEventListener('click',() => previewReport().catch((error) => showError(error.message)));
  $('#refreshButton').addEventListener('click',load);
  $('#closeResultButton').addEventListener('click',() => { $('#actionResult').hidden = true; });
  window.addEventListener('online',load);
  window.addEventListener('load',() => window.lucide?.createIcons(),{once:true});
  window.addEventListener('offline',() => { $('#connection').classList.remove('is-ready'); $('#connection').lastChild.textContent = '离线'; });
  const savedTheme = localStorage.getItem('ideas-theme');
  applyTheme(['light','dark','system'].includes(savedTheme) ? savedTheme : 'system');
  configureIntegratedMode();
  load();
})();
