'use strict'

const workflowFor = id => coreFlows.find(flow => flow.id === id)
const workflowIncludes = (flow, id) => flow.steps.some(([method]) => method === id) ||
  flow.branches.some(([, method]) => method === id)

function workflowLink(flow, title = flow.title) {
  return `<a href="#flows/${flow.id}">${esc(title)} ${icon('right', 14)}</a>`
}

function workflowMethodLink(id, flow) {
  const item = readingFor(id)
  return `<a href="#deep/${id}/1/${flow.id}"><code>${esc(item.symbol)}</code> ${icon('right', 14)}</a>`
}

function flowGroups() {
  return stages.map(([title], index) => [title, coreFlows.filter(flow =>
    modules.find(module => module.id === flow.module).stage === index)])
}

function flowCatalog() {
  const methodCount = readings.reduce((count, item) => count + item.blocks.length, 0)
  const capabilityCount = capabilities.reduce((count, group) => count + group.rows.length, 0)
  return `<section class="engineering flow-catalog">
    ${pageHead('map', 'Freehand 核心流程', '从一个实际操作出发，顺着输入、方法、失败分支和可观察结果读源码。')}
    <div class="flow-catalog-intro panel">
      <p>${modules.length} 个工程模块 · ${capabilityCount} 项功能 · ${coreFlows.length} 条流程 ·
        ${readings.length} 个方法与入口 · ${methodCount} 个代码块</p>
      <div class="refs"><a href="#flows/launch">从启动流程开始 ${icon('go', 16)}</a>
        <a href="#deep/run-turn">按方法精读 ${icon('code', 15)}</a>
        <a href="#features">按功能查找 ${icon('list', 15)}</a></div>
    </div>
    ${flowGroups().map(([title, group]) => `<section>
      <h2>${esc(title)}</h2>
      <ul class="flow-grid">${group.map(flow => `<li><a class="panel" href="#flows/${flow.id}">
        <span><strong>${esc(flow.title)}</strong><small>${esc(flow.input)}</small></span>${icon('right', 17)}
      </a></li>`).join('')}</ul>
    </section>`).join('')}
  </section>`
}

function workflowPage(id) {
  const flow = workflowFor(id)
  if (!flow) return flowCatalog()
  const module = modules.find(item => item.id === flow.module)
  const step = buildSteps.find(item => item.id === flow.build)
  const [file, test, dependency] = flow.test
  const testCommand = `uv run${dependency ? ' --with ' + dependency : ''} pytest -q ${file}::${test}`
  const related = coreFlows.filter(item => item !== flow && item.module === flow.module)
  return `<div class="engineering reading-layout">
    <aside class="reading-outline">
      <a class="crumb" href="#flows">${icon('back', 16)} 核心流程总览</a>
      <details class="reading-menu">
        <summary>流程目录 ${icon('list', 16)}</summary>
        <nav aria-label="核心流程">${flowGroups().map(([title, group]) => `<section>
          <h2>${esc(title)}</h2>
          ${group.map(item => `<a href="#flows/${item.id}" ${item === flow ? 'aria-current="page"' : ''}>
            ${esc(item.title)}</a>`).join('')}
        </section>`).join('')}</nav>
      </details>
    </aside>
    <article class="panel reading-article workflow" data-workflow="${flow.id}">
      <div class="reading-meta"><a href="#module/${module.id}">${esc(module.title)} ${icon('right', 15)}</a>
        <small>源码快照 <code>${studyRevision.slice(0, 7)}</code></small></div>
      <h1>${esc(flow.title)}</h1><p class="lead">${rich(flow.input)}</p>
      <h2>主路径与交接</h2>
      <ol class="workflow-steps">${flow.steps.map(([method, text]) => `<li>
        <h3>${workflowMethodLink(method, flow)}
          <small>${esc(readingFor(method).file.split('/').at(-1))}</small></h3>
        <p>${rich(text)}</p></li>`).join('')}</ol>
      <h2>关键分支</h2>
      <div class="workflow-branches">${flow.branches.map(([title, method, text]) => `<section>
        <h3>${esc(title)}</h3><p>${rich(text)}</p>${workflowMethodLink(method, flow)}</section>`).join('')}</div>
      <section class="workflow-check">
        <h2>复现与验收</h2>
        <p>${rich(flow.result)}</p>
        ${codeBlock(testCommand, '在 Freehand 仓库根目录运行')}
        <div class="refs">
          <a href="#build/${step.id}">对应复刻步骤 · ${esc(step.title)} ${icon('go', 15)}</a>
          ${external(studyURL(file, workflowTestLines[flow.id]), esc(file))}
        </div>
      </section>
      ${related.length ? `<h2>同一模块的流程</h2><div class="refs">${related.map(item =>
        workflowLink(item)).join('')}</div>` : ''}
    </article>
  </div>`
}

function readingWorkflow(item, flow) {
  if (!flow) return ''
  const index = flow.steps.findIndex(([method]) => method === item.id)
  const next = index >= 0 ? flow.steps[index + 1] : null
  return `<div class="reading-flow-strip">
    <span>${index >= 0 ? `第 ${index + 1} 步 / 共 ${flow.steps.length} 步` : '关键分支'}</span>
    ${workflowLink(flow, '返回流程 · ' + flow.title)}
    ${next ? workflowMethodLink(next[0], flow) : ''}</div>`
}
