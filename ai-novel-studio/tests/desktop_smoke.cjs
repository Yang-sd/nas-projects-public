const { chromium } = require('playwright'), assert = require('node:assert/strict');
const port = Number(process.argv[2]);
assert(port > 0 && port < 65536);
const origin = `http://127.0.0.1:${port}`;
const dir = 'output/playwright/desktop';
require('node:fs').mkdirSync(dir, { recursive: true });
async function dragText(page, quote, backwards = false, duringDrag) {
    const [first, last] = await page.locator('.editor-annotation-content').evaluate((mirror, text) => {
        const start = mirror.textContent.indexOf(text);
        const range = new Range();
        range.setStart(mirror.firstChild, start);
        range.setEnd(mirror.firstChild, start + text.length);
        const lines = Array.from(range.getClientRects()).filter(r=>r.width > 0);
        return [lines[0].toJSON(), lines.at(-1).toJSON()];
    }, quote);
    const left = [first.x+2, first.y+first.height/2], right = [last.right-2, last.y+last.height/2];
    await page.mouse.move(...(backwards ? right : left));
    await page.mouse.down();
    await page.mouse.move(...(backwards ? left : right), {steps:8});
    if (duringDrag) await duringDrag();
    await page.mouse.up();
    assert.equal(await page.locator('#chapter-content').evaluate(t=>t.value.slice(t.selectionStart,t.selectionEnd)),quote);
}
(async () => {
    const browser = await chromium.launch({ channel: process.env.NOVEL_TEST_BROWSER || 'chrome' });
    const errors = [], hits = new Map(), passed = [];
    const audit = process.env.NOVEL_PC_AUDIT;
    const filter = process.env.NOVEL_PC_CASES?.split(',');
    const test = async (name, fn) => {
        if (filter && !filter.includes(name)) return;
        const page = await browser.newPage({ viewport: { width: 1280, height: 720 }, deviceScaleFactor: ['selection','corners'].includes(name) ? 2 : 1 });
        const track = async page => {
            if (!audit) return;
            page.on('console', message => {
                if (!message.text().startsWith('pc-hit ')) return;
                const id = Number(message.text().slice(7));
                if (!hits.has(id)) hits.set(id, new Set());
                hits.get(id).add(name);
            });
            await page.addInitScript(() => {
                for (const type of ['click', 'input', 'change']) document.addEventListener(type, event => {
                    const el = event.target.closest?.('[data-pc-id]');
                    if (!el || (type === 'click') === el.matches('input,select,textarea')) return;
                    console.debug('pc-hit ' + el.dataset.pcId);
                }, true);
            });
        };
        await track(page);
        page.setDefaultTimeout(4500);
        page.on('pageerror', e => errors.push(name + e.message));
        const el = s => page.locator(s), btn = t => page.getByRole('button', { name: t, exact: true }), click = t => btn(t).click(), step = i => el('.step-button').nth(i).click(), chap = i => el('.chapter-nav-item').nth(i - 1).click(), editor = el('#chapter-content'), wait = async (s) => page.waitForSelector(s), book = t => el('.project-item').filter({ hasText: t }).click(), save = () => click('保存人工修改'), ready = () => page.waitForFunction(() => document.querySelector('.save-label')?.textContent === '已保存' && !document.querySelector('#chapter-content')?.readOnly);
        const make = async (title) => {
            await el('.sidebar .button-full').click();
            assert(await btn('创建项目').isDisabled());
            await el('#project-title').fill(title);
            await el('#project-premise').fill('测试灵感');
            await click('创建项目');
            await page.waitForFunction(t => document.querySelector('.breadcrumb strong')?.textContent === t, title);
            await wait('#creative-idea');
        };
        try {
            await page.goto(origin);
            await wait('.project-item');
            await book('长篇交互测试');
            await page.waitForFunction(() => document.querySelector('.breadcrumb strong')?.textContent === '长篇交互测试');
            await wait('.stepper');
            await fn({ page, el, btn, click, step, chap, editor, wait, book, save, ready, make, track });
            passed.push(name);
            console.log('PASS', name);
        }
        catch (e) {
            console.log('FAIL', name, e.message.slice(0, 440), e.stack.split('\n').filter(s => s.includes('desktop_smoke.cjs')).slice(0, 3), await el('[role=alert]').allTextContents());
            await page.screenshot({ path: dir + '/' + name + '.png' });
            errors.push(name);
        }
        finally {
            await page.close();
        }
    };
    try {
        await test('editor', async ({ page, el, click, step, chap, editor, wait, save, ready, book }) => {
            await step(4);
            await wait('#chapter-content');
            for (const width of [1024, 1280, 1366, 1440, 1920]) {
                await page.setViewportSize({ width, height: 720 });
                const bounds = await editor.boundingBox();
                const foot = await el('.editor-footer').boundingBox();
                assert(bounds.width > 250 && bounds.height > 160 && bounds.x >= 0 && bounds.x + bounds.width <= width);
                assert(bounds.y + bounds.height <= foot.y + 1 && foot.y + foot.height <= 721);
            }
            await page.setViewportSize({ width: 1280, height: 720 });
            const initial = await editor.inputValue();
            assert(initial.length > 3000);
            await editor.evaluate(e => { e.scrollTop = e.scrollHeight; });
            await page.waitForFunction(() => document.querySelector('.editor-annotation-layer').scrollTop > 0);
            const end = await page.evaluate(() => ['#chapter-content', '.editor-annotation-layer'].map(s => { const e = document.querySelector(s); return [e.clientHeight, e.scrollHeight - e.scrollTop - e.clientHeight]; }));
            assert(Math.abs(end[1][1]) <= 2);
            await editor.fill('修改还没有保存');
            await el('.revision-history-trigger').click();
            await el('.revision-history-item').last().click();
            assert.equal(await editor.inputValue(), '已存档的第一版。');
            assert(!await editor.isEditable());
            await click('返回当前稿');
            assert.equal(await editor.inputValue(), '修改还没有保存');
            await chap(2);
            await wait('[role=alert]');
            await el('[role=alert] button').click();
            assert(await el('[role=alert]').isHidden());
            await book('空白测试');
            assert.equal(await editor.inputValue(), '修改还没有保存');
            page.once('dialog', d => d.accept());
            await click('撤销未保存修改');
            assert.equal(await editor.inputValue(), initial);
            await chap(4);
            await ready();
            const text = '连续重复的句子必须被看到。'.repeat(2);
            await editor.fill(text);
            await save();
            await ready();
            await click('运行一致性检查');
            await wait('.quality-result');
            assert.match(await el('.quality-result').innerText(), /重复/);
            await el('.quality-result button').click();
            assert(await el('.quality-result').isHidden());
            await click('锁定当前稿');
            await wait('.is-locked.chapter-lock-button');
            assert(!await editor.isEditable());
            await click('解锁当前稿');
            await ready();
            await chap(5);
            await ready();
            await chap(4);
            await ready();
            assert.equal(await editor.inputValue(), text);
            await el('.revision-history-trigger').click();
            await wait('.revision-history-item');
            assert((await el('.revision-history-item').count()) >= 2);
        });
        await test('race', async ({ page, el, click, step, chap, editor, wait, save, ready }) => {
            await step(4);
            await wait('#chapter-content');
            let release;
            const blocked = new Promise(r => release = r);
            const route = /\/chapters\/[^/?]+$/;
            await page.route(route, async (r) => {
                await blocked;
                await r.continue();
            }, { times: 1 });
            await chap(2);
            assert(!await editor.count());
            await chap(3);
            await ready();
            release();
            await page.waitForLoadState('networkidle');
            assert.equal(await editor.inputValue(), '测试章节3的独立正文。');
            await page.route(route, r => r.fulfill({ status: 503, json: { message: '读取失败测试' } }), { times: 1 });
            await chap(6);
            await click('重新读取');
            await ready();
            assert.equal(await editor.inputValue(), '测试章节6的独立正文。');
            const other = await browser.newPage();
            other.setDefaultTimeout(4200);
            await other.goto(origin);
            await other.locator('.project-item').filter({ hasText: '长篇交互测试' }).click();
            await other.locator('.step-button').nth(4).click();
            await other.locator('.chapter-nav-item').nth(5).click();
            await other.waitForFunction(() => document.querySelector('#chapter-content')?.value.includes('章节6'));
            await other.fill('#chapter-content', '另一个窗口写好的第六章');
            await other.getByText('保存人工修改', { exact: true }).click();
            await other.waitForFunction(() => document.querySelector('.save-label')?.textContent === '已保存');
            await other.close();
            await editor.fill('第一个窗口保留的修改');
            await save();
            await wait('[role=alert]');
            assert.match(await el('[role=alert]').innerText(), /新版本/);
            assert.equal(await editor.inputValue(), '第一个窗口保留的修改');
        });
        await test('selection', async ({ page, el, btn, click, step, editor, wait, ready }) => {
            await page.setViewportSize({ width: 1512, height: 827 });
            await step(4);
            await wait('#chapter-content');
            await el('.theme-toggle').click();
            const original = await editor.inputValue();
            const toolbar = el('.selection-note-toolbar');
            const modal = el('.note-composer-backdrop');
            const marker = el('.editor-note-marker-inline');
            const checkDismissed = async () => {
                await toolbar.waitFor({state:'hidden'});
                assert(await modal.isHidden());
                assert(await editor.evaluate(e=>e.selectionStart===e.selectionEnd && e===document.activeElement));
                assert.equal(await editor.inputValue(), original);
            };
            await dragText(page, '她又往前走');
            assert.match(await toolbar.innerText(),/已选 5 字/);
            await click('取消选区备注');
            await page.keyboard.press('Shift');
            await checkDismissed();
            await page.keyboard.insertText('甲');
            assert.equal(await editor.inputValue(), original.replace('她又往前走', '她又往前走甲'));
            page.once('dialog',d=>d.accept());
            await click('撤销未保存修改');
            await ready();
            await dragText(page,'林岚',true);
            await page.keyboard.press('Escape');
            await checkDismissed();
            assert([original.indexOf('林岚'), original.indexOf('林岚') + 2].includes(await editor.evaluate(e=>e.selectionStart)));
            for (const method of ['关闭添加批注窗口','取消','backdrop','Escape','保存批注']) {
                await dragText(page,'林岚');
                await click('添加备注');
                await wait('#note-composer-input');
                assert(await el('.quality-loop-trigger').isHidden());
                assert(await el('#note-composer-input').evaluate(t=>t===document.activeElement));
                assert(await btn('保存批注').isDisabled());
                assert.equal(await el('.note-composer-quote blockquote').innerText(),'“林岚”');
                if(method==='backdrop') await modal.click({position:{x:10,y:10}});
                else if (method==='Escape') await page.keyboard.press('Escape');
                else if (method==='保存批注') {
                    await page.screenshot({path:dir+'/composer.png'});
                    await el('#note-composer-input').fill('确认人物');
                    await page.route('**/chapters/*/notes',route=>route.fulfill({status:503,json:{message:'暂时无法保存'}}),{times:1});
                    await click(method);
                    await wait('.note-composer-card [role=alert]');
                    assert.equal(await el('#note-composer-input').inputValue(),'确认人物');
                    assert.equal(await marker.count(),0);
                    await click(method);
                    await ready();
                } else await click(method);
                await checkDismissed();
            }
            await wait('.editor-note-marker-inline');
            const rect = await editor.boundingBox();
            const badge = await marker.locator('span').boundingBox();
            const wave = await el('.editor-note-underline').boundingBox();
            assert(badge.width <= 13 && badge.height <= 13 && badge.y >= rect.y);
            assert(Math.abs(badge.x + badge.width/2 - (wave.x + wave.width)) <= 3);
            assert(badge.y + badge.height <= wave.y - 17);
            await dragText(page,'她又往前走',false,async()=>{
                assert(await el('.editor-annotation-content').isHidden());
                assert(await editor.evaluate(e=>getComputedStyle(e,'::selection').color===getComputedStyle(e).color));
                await page.screenshot({path:dir+'/drag.png',clip:{...rect,height:160}});
            });
            await page.screenshot({path:dir+'/selected.png',clip:{...rect,height:160}});
            await click('取消选区备注');
            await checkDismissed();
            await page.screenshot({path:dir+'/dismissed.png',clip:{...rect,height:160}});
            // Two quotes ending at the same character share a single picker.
            await dragText(page,'岚');
            await click('添加备注');
            await el('#note-composer-input').fill('核对名字');
            await click('保存批注');
            await ready();
            await page.reload();
            await wait('.editor-note-marker-inline');
            assert.equal(await marker.innerText(),'2');
            await marker.click();
            await el('.note-quote-picker select').selectOption({index:1});
            assert.match(await el('.editor-note-popover').innerText(),/核对名字/);
            await click('编辑');
            await el('.note-popover-edit-input').fill('不应该保存');
            await click('取消');
            assert.match(await el('.editor-note-popover').innerText(),/核对名字/);
            await click('关闭批注详情');
            assert(await el('.editor-note-popover').isHidden());
            await marker.click();
            await click('删除');
            await click('关闭删除确认');
            assert(await el('.editor-note-popover').isVisible());
            assert.equal(await marker.innerText(),'2');
            await el('.notes-toggle').click();
            await wait('.chapter-note-card');
            await btn('删除备注').last().click();
            await click('取消');
            assert.equal(await el('.chapter-note-card').count(),2);
            for (const n of [1,0]) {
                await btn('删除备注').last().click();
                await click('确认删除');
                await page.waitForFunction(n=>document.querySelectorAll('.chapter-note-card').length===n,n);
            }
            await el('.notes-toggle').click();
            assert(await marker.isHidden());
            await editor.evaluate(e=>e.scrollTop=e.scrollHeight);
            await page.waitForFunction(()=>document.querySelector('.editor-annotation-layer').scrollTop>0);
            const before = await editor.evaluate(e=>e.scrollTop);
            await dragText(page,'最后一行');
            await click('取消选区备注');
            await checkDismissed();
            assert.equal(await editor.evaluate(e=>e.scrollTop),before);
        });
        await test('corners', async ({ page, el, click, step, chap, editor, wait, save, ready }) => {
            await page.setViewportSize({ width: 1512, height: 827 });
            await step(4);
            await wait('#chapter-content');
            await chap(12);
            await ready();
            const sample = [
                '旧图上，支线从县城西南出发，沿着山外围的等高线蜿蜒向上。',
                '在旧图的中期版本里，同一条道路向北偏移了将近两公里。',
                '而在最新的补测版上，那条路彻底消失了。',
            ];
            const text = sample.join('\n') + '\n' + '山间飘起了雾。\n'.repeat(50);
            await editor.fill(text);
            await save();
            await ready();
            await editor.evaluate(e=>e.scrollTop=0);
            await page.waitForFunction(()=>document.querySelector('.editor-annotation-layer').scrollTop===0);
            const markers = el('.editor-note-marker-inline');
            const add = async quote => {
                await dragText(page, quote);
                await click('添加备注');
                await el('#note-composer-input').fill('核对' + quote);
                await click('保存批注');
                await ready();
            };
            const quotes = ['县城西南', '等高线', '中期版本', '向北偏移了将近两公里。\n而在最新的补测版上'];
            for (const quote of quotes) await add(quote);
            await markers.nth(3).waitFor();
            assert.equal(await markers.count(), quotes.length);
            await page.mouse.move(0,0);
            const rect = await editor.boundingBox();
            for (const theme of ['light','dark']) {
                if (theme === 'dark') await el('.theme-toggle').click();
                await page.screenshot({path:`${dir}/annotation-corners-${theme}.png`, clip:{...rect, height:128}});
            }
            const upperWave = await el('.editor-note-underline').first().boundingBox();
            const lowerBadge = await markers.nth(2).locator('span').boundingBox();
            assert(lowerBadge.x >= upperWave.x && lowerBadge.x < upperWave.x + upperWave.width);
            assert(lowerBadge.y >= upperWave.y + upperWave.height, 'badge touches the previous underline');
            for (const [i,quote] of quotes.entries()) {
                await markers.nth(i).click();
                assert.equal(await el('.editor-note-popover-quote').textContent().then(s=>s.trim()), `“${quote}”`);
                await click('关闭批注详情');
            }
            await dragText(page, '蜿蜒向上', true);
            await click('取消选区备注');
            assert.equal(await editor.inputValue(), text);
            for (const width of [1512, 1152, 1366]) {
                await page.setViewportSize({ width, height: 827 });
                await editor.evaluate(e=>e.scrollTop=12);
                await page.waitForFunction(()=>document.querySelector('.editor-annotation-layer').scrollTop===12);
                await page.waitForFunction((quotes)=>{
                    const content = document.querySelector('.editor-annotation-content').firstChild;
                    const badges = Array.from(document.querySelectorAll('.editor-note-marker-inline span'), e=>e.getBoundingClientRect());
                    return quotes.every(quote=>{
                        const range = new Range();
                        const end = content.textContent.indexOf(quote)+quote.length;
                        range.setStart(content, end-1);
                        range.setEnd(content, end);
                        const last = range.getBoundingClientRect();
                        const center = (last.top + last.bottom)/2;
                        return badges.some(b=>Math.abs(b.left + b.width/2 - last.right)<=3 && b.bottom <= center-8 && b.top >= center-24);
                    });
                },quotes);
            }
        });
        await test('menus', async ({ page, el, click, step, editor, wait }) => {
            await step(4);
            await wait('#chapter-content');
            const trigger=el('.quality-loop-trigger'), menu=el('.quality-loop-popover');
            for (const width of [1024,1280,1512,1920]) {
                await page.setViewportSize({width,height:827});
                await trigger.click();
                await el('#chapter-instruction').fill('保留细节');
                assert(await menu.isVisible());
                const bounds = await menu.boundingBox();
                assert(bounds.x >= 0 && bounds.x+bounds.width <= width && bounds.y+bounds.height<=827);
                await el('.breadcrumb').click();
                assert(await menu.isHidden());
                await trigger.click();
                assert.equal(await el('#chapter-instruction').inputValue(),'保留细节');
                await page.keyboard.press('Escape');
                assert(await menu.isHidden());
                await trigger.click();
                const box = await editor.boundingBox();
                await editor.click({position:{x:box.width-55,y:box.height-20}});
                assert(await menu.isHidden());
                await trigger.click();
                await el('.revision-history-trigger').click();
                await wait('.revision-history-menu');
                assert(await menu.isHidden());
                await trigger.click();
                assert(await el('.revision-history-menu').isHidden());
                await trigger.click();
                assert(await menu.isHidden());
            }
            await trigger.click();
            await click('回看故事框架');
            await wait('#outline-instruction');
            await click('进入章节');
            await wait('#chapter-content');
            assert(await menu.isHidden());
        });
        await test('notes', async ({ page, el, click, step, editor, wait, ready }) => {
            await step(4);
            await wait('#chapter-content');
            await dragText(page,'林岚');
            await click('添加备注');
            await el('#note-composer-input').fill('明确角色');
            await click('保存批注');
            await wait('.editor-note-marker-inline');
            assert(await el('.editor-note-underline').first().isVisible());
            await el('.editor-note-marker-inline').first().click();
            await click('编辑');
            await el('.note-popover-edit-input').fill('测试修改批注');
            await click('保存');
            await ready();
            await click('AI 修改这一段');
            await wait('.editor-note-ai-preview');
            await click('暂不采用');
            assert.match(await editor.inputValue(), /林岚打开/);
            await click('AI 修改这一段');
            await wait('.editor-note-ai-preview');
            await click('替换原文');
            await page.waitForFunction(() => document.querySelector('#chapter-content').value.includes('档案员打开'));
            assert.match(await editor.inputValue(), /黑的。档案员打开/);
        });
        await test('startup', async ({page,click,wait,el})=>{
            await page.route('**/v1/projects?archived=false', r=>r.fulfill({status:503,json:{message:'暂时无法加载'}}),{times:1});
            await page.reload();
            await click('重新加载创作空间');
            await wait('.stepper');
            await page.route('**/v1/projects?archived=false', r=>r.fulfill({json:{items:[]}}),{times:1});
            await page.reload();
            await click('创建第一个项目');
            await wait('#project-title');
            await el('.modal-heading button').click();
            assert(await el('.modal-card').isHidden());
        });
        await test('settings', async ({page,el,click,wait})=>{
            await page.route('**/v1/ai/providers', r=>r.fulfill({json:{providers:['codex','claude'].map(id=>({id,label:id,models:['first','second'],efforts:['low','high']}))}}));
            await page.reload();
            await wait('.stepper');
            await el('#provider-select').selectOption('codex');
            await el('#provider-select').selectOption('claude');
            await click('模型设置');
            await el('.modal-heading button').click();
            assert(await el('.modal-card').isHidden());
            await click('模型设置');
            await el('#model-select').selectOption('second');
            await el('#effort-select').selectOption('high');
            await click('应用');
            await page.reload();
            await wait('.stepper');
            assert.equal(await el('#provider-select').inputValue(),'claude');
            await click('模型设置');
            assert.equal(await el('#model-select').inputValue(),'second');
            assert.equal(await el('#effort-select').inputValue(),'high');
            await page.keyboard.press('Escape');
            assert(await el('.modal-card').isHidden());
            await el('.sidebar-footer-actions button').first().click();
            assert.equal(await el('html').getAttribute('data-theme'),'dark');
            await el('.sidebar-footer-actions button').last().click();
            await wait('#chapter-content');
            await el('.notes-toggle').click();
            await wait('.chapter-notes-dock');
            await el('.notes-toggle').click();
            await el('.focus-mode-toggle').click();
            await wait('.stepper');
            await el('.sidebar-collapse-button').click();
            await click('展开项目导航');
            await wait('#project-search');
        });
        await test('wizard', async ({page,el,click,wait})=>{
            await click('新建小说项目');
            await click('取消');
            assert(await el('.modal-card').isHidden());
            await click('新建小说项目');
            await el('#project-title').fill('完整表单测试');
            await el('#project-premise').fill('档案员发现一张老地图');
            await el('#project-genre').selectOption('悬疑');
            await el('#project-tone').fill('克制');
            await el('.choice-pill').first().click();
            assert(await el('.choice-pill input').first().isChecked());
            for (const [id,value] of Object.entries({'creative-type':'traditional', pacing:'slow', viewpoint:'第一人称','target-words':'150000','chapter-words':'3000'})) await el('#project-'+id).selectOption(value);
            assert.match(await el('.chapter-estimate').innerText(),/50/);
            await el('.wizard-advanced summary').click();
            await el('#project-ai-mode').selectOption('deep-custom');
            await el('#project-pov-rule').selectOption('multi-pov');
            await el('#project-language-style').selectOption('简洁克制');
            await el('#project-custom-requirements').fill('结局需收束');
            const submitted = page.waitForRequest(r=>r.method()==='POST'&&r.url().endsWith('/v1/projects'));
            await click('创建项目');
            const body = (await submitted).postData();
            for(const value of ['第一人称','传统小说|traditional','克制','150000','3000','慢热','深度自定义','多 POV','简洁克制','结局需收束']) assert.match(body,new RegExp(value));
            await wait('#creative-idea');
            await wait('.breadcrumb:has-text("完整表单测试")');
            assert.equal(await el('#creative-idea').inputValue(),'档案员发现一张老地图');
            await click('查看提案区');
            await el('#enrich-instruction').fill('保留老地图');
            await click('重新丰富');
            await wait('.candidate-card');
            await click('放弃候选');
            await el('.candidate-card').waitFor({state:'hidden'});
            await click('去搭建大纲');
            await wait('#outline-node-title');
            await el('#outline-volume-count').selectOption('4');
            await el('#outline-chapter-count').selectOption('16');
            await el('#outline-instruction').fill('保留结局');
            assert.equal(await el('#outline-volume-count').inputValue(),'4');
            assert.equal(await el('#outline-chapter-count').inputValue(),'16');
            await el('.quality-loop-actions button').first().click();
            await wait('.outline-tree-row');
            assert((await el('.outline-tree-row').count())>1);
        });
        await test('states', async ({page,step,el,click,wait})=>{
            for(const stepIndex of [0,4]) {
                for (const category of ['人物','地点','物品','事件','伏笔']) {
                    await step(stepIndex);
                    await el('.state-summary-item').filter({hasText:category}).click();
                    await wait('.memory-hero');
                    assert.match(await el('.state-category h3').innerText(),new RegExp(category));
                }
            }
            await click('刷新记忆');
            await wait('.memory-graph-card');
            for (const [field,value] of [['哀牢山','老地图'],['网页或资料标题','档案资料'],['https://',origin+'/healthz'],['机构、作者','本地样本'],['只记录与创作','记录一'],['只填写来源','资料一\n资料二']]) await page.getByPlaceholder(field).fill(value);
            await el('.research-form select').selectOption('high');
            await click('记录候选来源');
            const source=el('.research-source-item').first();
            await source.waitFor();
            assert.match(await source.innerText(),/本地样本.*待确认.*high/);
            const popup = page.waitForEvent('popup');
            await source.locator('a').click();
            const tab = await popup;
            assert.equal(tab.url(),origin+'/healthz');
            await tab.close();
            await source.getByText('拒绝',{exact:true}).click();
            await wait('.research-source-item:has-text("已拒绝")');
            await source.getByText('确认',{exact:true}).click();
            await wait('.research-source-item:has-text("已确认")');
        });
        await test('graph',async ({page,el,step,click,wait})=>{
            await page.setViewportSize({width:1512,height:940});
            await step(3);
            const nodes=[{id:'a',label:'林岚',isProtagonist:true,skills:['归档']},{id:'b',label:'陈平',age:28},{id:'c',label:'李安',personality:'乐观'}];
            await page.route('**/memory-graph',r=>r.fulfill({json:{memory:{nodes,edges:[{id:'e',source:'a',target:'b',label:'同事'}],counts:{characters:3},changes:[],protagonistId:'a'}}}));
            await click('刷新记忆');
            await wait('.vue-flow__node-character');
            const canvas=el('.memory-graph-canvas');
            await canvas.scrollIntoViewIfNeeded();
            const viewport=el('.vue-flow__transformationpane');
            const transform=()=>viewport.evaluate(e=>e.style.transform);
            const changed=async old=>page.waitForFunction(old=>document.querySelector('.vue-flow__transformationpane').style.transform!==old,old);
            const first=el('.vue-flow__node-character').filter({hasText:'陈平'});
            await first.hover();
            await wait('.story-memory-flow-node.is-highlighted');
            await first.click();
            assert.equal(await el('.memory-node-detail h4').innerText(),'陈平');
            const detail = await el('.memory-node-detail').boundingBox();
            const board = await canvas.boundingBox();
            assert(detail.y >= board.y + board.height - 1);
            await canvas.screenshot({path:dir+'/graph-canvas.png'});
            for(const action of ['zoomout','zoomin','zoomout','fitview']) {
                const old=await transform();
                await el('.vue-flow__controls-'+action).click();
                await changed(old);
            }
            const bounds=await canvas.boundingBox();
            const x=bounds.x+70,y=bounds.y+60;
            assert(await page.evaluate(({x,y})=>document.elementFromPoint(x,y).matches('.vue-flow__pane'),{x,y}));
            await page.mouse.move(x,y);
            let old=await transform();
            await page.mouse.down();
            await page.mouse.move(x+45,y+25,{steps:5});
            await page.mouse.up();
            await changed(old);
            old=await transform();
            await page.mouse.wheel(0,112);
            await changed(old);
            const mini=await el('.vue-flow__minimap').boundingBox();
            old=await transform();
            await page.mouse.move(mini.x+mini.width/2,mini.y+mini.height/2);
            await page.mouse.down();
            await page.mouse.move(mini.x+mini.width/2-16,mini.y+mini.height/2+12,{steps:5});
            await page.mouse.up();
            await changed(old);
        });
        await test('templates',async ({el,make,step,click,wait})=>{
            for(const [name,beat] of [['三幕式','升级与转折'], ['英雄旅程','跨越门槛'],['起承转合','转'],['网文节奏','章末悬念']]) {
                await make(name+'样本');
                await step(2);
                await click('使用'+name+'模板');
                await wait('.outline-tree-row');
                assert.match(await el('.outline-tree-list').innerText(),new RegExp(beat));
            }
        });
        await test('books', async ({ page, el, click, step, wait, make, book, ready }) => {
            await make('独立项目' + Date.now());
            await el('#creative-idea').fill('修改后的灵感');
            page.once('dialog', d => d.dismiss());
            await book('空白测试');
            assert.equal(await el('#creative-idea').inputValue(), '修改后的灵感');
            await click('保存灵感');
            await ready();
            await step(3);
            await el('input[placeholder="网页或资料标题"]').fill('本地资料');
            await click('记录候选来源');
            await click('确认');
            await ready();
            await step(2);
            await el('#outline-node-title').fill('测试书');
            await click('新增节点');
            await wait('.outline-tree-row');
            await click('编辑');
            await el('[id^=outline-edit-title]').fill('取消此改动');
            await click('取消');
            assert.doesNotMatch(await el('.outline-tree-row').innerText(),/取消此改动/);
            await click('编辑');
            await el('[id^=outline-edit-title]').fill('已修改的书');
            for(const field of ['goal','conflict','hook']) await el(`[id^=outline-edit-${field}]`).fill('测试'+field);
            await click('保存节点');
            await wait('.outline-tree-row:not(.is-editing)');
            assert.match(await el('.outline-tree-row').innerText(), /已修改/);
            await el('#outline-node-type').selectOption('volume');
            await el('#outline-node-parent').selectOption({ index: 1 });
            await el('#outline-node-title').fill('分卷一');
            await click('新增节点');
            await wait('.outline-tree-row:nth-child(2)');
            await el('#outline-node-parent').selectOption({index:1});
            await el('#outline-node-title').fill('分卷二');
            await el('#outline-node-title').press('Enter');
            await wait('.outline-tree-row:nth-child(3)');
            await click('上移');
            await wait('.outline-tree-row:nth-child(2):has-text("分卷二")');
            await click('下移');
            await wait('.outline-tree-row:nth-child(3):has-text("分卷二")');
            page.once('dialog',d=>d.accept());
            await el('.outline-tree-row').last().getByText('删除').click();
            await page.waitForFunction(()=>document.querySelectorAll('.outline-tree-row').length===2);
            await el('.outline-tree-status').last().selectOption('done');
            await ready();
            await el('.outline-tree-status').last().selectOption('planned');
            await ready();
            page.once('dialog', d => d.accept());
            await el('.outline-tree-row').last().getByText('删除').click();
            await page.waitForFunction(() => document.querySelectorAll('.outline-tree-row').length === 1);
            await step(0);
            assert.equal(await el('#creative-idea').inputValue(), '修改后的灵感');
            await el('.theme-toggle').click();
            assert.equal(await el('html').getAttribute('data-theme'), 'dark');
            await el('.focus-mode-toggle').click();
            await wait('.empty-chapter');
            await el('.focus-mode-toggle').click();
            await wait('.step-button');
            await el('#project-search').fill('空白测试');
            assert.equal(await el('.project-item').count(), 1);
            await book('空白测试');
            await wait('.empty-chapter');
        });
        await test('generation', async ({ page, el, click, step, wait, make, ready, editor }) => {
            const title = '生成测试' + Date.now();
            await make(title);
            await click('让 AI 丰富小说');
            await wait('.candidate-card');
            await click('接受并保存');
            await wait('#enrich-instruction');
            await step(2);
            await click('生成大纲与世界观');
            await wait('.candidate-card');
            await click('接受并保存');
            await wait('.outline-tree-row');
            await step(3);
            await wait('.vue-flow__node');
            await step(4);
            await click('写第一章');
            await wait('.candidate-card');
            assert.equal(await editor.count(), 0);
            await page.reload();
            await wait('.candidate-card');
            await click('接受并保存');
            await wait('#chapter-content');
            const original = await editor.inputValue();
            await click('AI 审查本章');
            await wait('.prose-review-issue');
            await click('接受并保存');
            await ready();
            await click('逻辑/感官校验');
            await wait('.candidate-card');
            await click('放弃候选');
            await ready();
            assert.equal(await editor.inputValue(), original);
            await click('锁定当前稿');
            await click('关闭状态变更确认');
            assert(await editor.isEditable());
            await click('锁定当前稿');
            await click('确认并写入记忆');
            await wait('.chapter-lock-button.is-locked');
            await click('写第2章');
            await wait('.candidate-card');
            assert.equal(await el('.chapter-nav-item').count(), 1);
            await click('接受并保存');
            await wait('.chapter-nav-item-wrap:nth-child(2)');
            assert.equal(await el('.chapter-nav-item').count(), 2);
            assert(await editor.isEditable());
            await el('.quality-loop-trigger').click();
            await click('生成下一版候选');
            await wait('.candidate-card');
            await click('放弃候选');
            await ready();
            assert.equal(await el('.chapter-nav-item').count(), 2);
        });
        await test('recovery',async ({page,el,step,wait,click,editor,track})=>{
            await step(4);
            await wait('#chapter-content');
            const original = await editor.inputValue();
            await click('AI 审查本章');
            await wait('.candidate-card');
            // A new browser context has no locally remembered job ID.
            for (const index of [0,4]) {
                const other = await browser.newPage({viewport:{width:1512,height:827}});
                try {
                    await track(other);
                    other.setDefaultTimeout(5200);
                    await other.goto(origin);
                    await other.locator('.project-item').filter({hasText:'长篇交互测试'}).click();
                    await other.waitForFunction(()=>document.querySelector('.breadcrumb strong')?.textContent==='长篇交互测试');
                    await other.locator('.step-button').nth(index).click();
                    await other.locator('.runs-card button').first().click();
                    await other.locator('.prose-review-issue').first().waitFor();
                    if(index===4) assert.equal(await other.locator('#chapter-content').inputValue(),original);
                } finally { await other.close(); }
            }
            await click('放弃候选');
            await el('.candidate-card').waitFor({state:'hidden'});
            assert.equal(await editor.inputValue(),original);
        });
        await test('audio', async ({ page, step, chap, click, wait, el, editor, ready }) => {
            await step(4);
            await chap(32);
            await page.waitForFunction(() => document.querySelector('#chapter-content')?.value.includes('章节32'));
            await page.reload();
            await wait('#chapter-content');
            assert.match(await editor.inputValue(), /章节32/);
            const job = { id: 'test', status: 'completed', sourceRevision: 1, manifest: { segments: [{ audioUrl: '/test/one.wav' }, { audioUrl: '/test/two.wav' }] } };
            const urls = [];
            const wav = Buffer.alloc(8044, 0);
            wav.write('RIFF');
            wav.writeUInt32LE(8036, 4);
            wav.write('WAVEfmt ', 8);
            wav.writeUInt32LE(16, 16);
            wav.writeUInt16LE(1, 20);
            wav.writeUInt16LE(1, 22);
            wav.writeUInt32LE(8000, 24);
            wav.writeUInt32LE(16000, 28);
            wav.writeUInt16LE(2, 32);
            wav.writeUInt16LE(16, 34);
            wav.write('data', 36);
            wav.writeUInt32LE(8000, 40);
            await page.route('**/test/*.wav', r => { urls.push(r.request().url().split('/').pop()); return r.fulfill({ body: wav, contentType: 'audio/wav' }); });
            await page.route('**/tts', r => r.fulfill({ json: r.request().method() === 'POST' ? { job: { ...job, status: 'queued' } } : { items: [job] } }));
            await page.route('**/tts/jobs/test', r => r.fulfill({ json: { job } }));
            await click('生成女声语音');
            await click('播放本章');
            await page.getByText('停止朗读', { exact: true }).waitFor();
            await page.getByText('播放本章', { exact: true }).waitFor();
            assert.deepEqual(urls, ['one.wav', 'two.wav']);
            await click('播放本章');
            await click('停止朗读');
            await chap(31);
            await ready();
            await click('播放本章');
            await chap(30);
            await ready();
            assert.equal(await el('text=停止朗读').count(), 0);
        });
        await test('failure', async ({ page, step, chap, click, wait, el, editor, save, ready }) => {
            await step(4);
            await chap(8);
            await ready();
            await el('.quality-loop-trigger').click();
            await el('#chapter-instruction').fill('模拟模型错误');
            await click('生成下一版候选');
            await el('[role=alert]').waitFor({ timeout: 20000 });
            assert.equal(await el('.candidate-card').count(), 0);
            await editor.fill('失败后仍可以保存。');
            await save();
            await ready();
            await page.reload();
            await wait('#chapter-content');
            assert.equal(await editor.inputValue(), '失败后仍可以保存。');
            assert.equal(await el('[role=alert]').count(), 0);
        });
        await test('export', async ({ page, el, step, wait }) => {
            await step(4);
            await wait('#chapter-content');
            const exports = await el('.publication-export-button, .sidebar-footer-actions a').all();
            assert.equal(exports.length,4);
            for (const a of exports) {
                const pending = page.waitForEvent('download');
                await a.click();
                const download = await pending;
                assert.equal(await download.failure(),null);
                const body = require('node:fs').readFileSync(await download.path());
                assert(body.length>100);
                if (download.suggestedFilename().endsWith('.zip')) {
                    require('node:child_process').execFileSync('unzip',['-tq',await download.path()]);
                } else assert.match(body.toString(),/天仍然是黑的/);
                await download.delete();
            }
            await el('.theme-toggle').click();
            await el('.sidebar-collapse-button').click();
            await el('.focus-mode-toggle').click();
            await page.waitForFunction(() => document.getAnimations().every(a => a.playState !== 'running'));
            await page.screenshot({ path: dir + '/dark.png' });
            await page.reload();
            await wait('#chapter-content');
            assert.equal(await el('html').getAttribute('data-theme'), 'dark');
            await el('.focus-mode-toggle').click();
            await wait('.stepper');
        });
    }
    finally {
        await browser.close();
    }
    if (audit && !filter) {
        const fs = require('node:fs');
        const items = JSON.parse(fs.readFileSync(dir+'/controls.json')).filter(c=>!c.mobile);
        const missed = items.filter(c=>!hits.has(c.id));
        console.log('COVERAGE', items.length - missed.length, '/', items.length);
        for (const c of missed) console.log('UNTESTED', c.id, c.label, c.action);
        if (missed.length) errors.push('uncovered controls');
        fs.writeFileSync(dir+'/results.json', JSON.stringify({passed, errors, items:items.map(c=>({...c, cases:[...(hits.get(c.id)||[])]}))}, null, 2));
    }
    if (errors.length) {
        console.log(errors);
        process.exitCode = 1;
    }
})();
