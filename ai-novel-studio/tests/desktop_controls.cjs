// Build a separate test bundle. Normal dist and the deployed UI never get audit attributes.
const { createRequire } = require('node:module');
const path = require('node:path');
const fs = require('node:fs');
const root = path.resolve('web-vue');
const output = path.resolve('output/playwright/desktop');
const fromApp = createRequire(path.join(root, 'package.json'));
const { parse } = fromApp('vue/compiler-sfc');
const controls = [];
function tagControls(code, file) {
    if (file !== path.join(root, 'src/App.vue')) return;
    const { descriptor } = parse(code);
    const insertions = [];
    function visit(node) {
        if (node.type === 1 && ['a', 'input', 'button', 'summary', 'select', 'textarea'].includes(node.tag)) {
            const { offset, line } = node.loc.start;
            const source = node.loc.source;
            const label = source.match(/(?:aria-label|id|placeholder)="([^"`]+)"/)?.[1] ||
                source.replace(/<[^>]+>/g,' ').trim().replace(/\s+/g, ' ').slice(0, 46);
            const action = source.match(/(?:@click|v-model(?:\.number)?|@change|:href)="([^"]+)"/)?.[1] || '展开或收起';
            const mobile = /class="[^"]*(?:project-shade|mobile-projects|chapter-jump)/.test(source);
            const id = controls.length + 1;
            controls.push({id, line, type:node.tag, label, action, mobile});
            insertions.push([offset + node.tag.length + 1, ` data-pc-id="${id}"`]);
        }
        node.children?.forEach(visit);
    }
    visit(descriptor.template.ast);
    for (const [i, value] of insertions.reverse()) code = code.slice(0,i) + value + code.slice(i);
    return code;
}
(async () => {
    const { build } = await import(fromApp.resolve('vite'));
    await build({ root, logLevel: 'error', plugins: [{ name: 'pc-coverage', enforce:'pre', transform:tagControls }],
        build: { outDir:path.join(output, 'audit-dist'), emptyOutDir:true } });
    if (!controls.length) throw Error('No controls found');
    fs.writeFileSync(path.join(output, 'controls.json'), JSON.stringify(controls,null,2));
    console.log('PC controls',controls.filter(c=>!c.mobile).length);
})();
