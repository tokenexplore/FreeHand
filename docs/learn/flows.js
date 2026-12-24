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
      <div class="refs"><a href="#home">按完整学习路线学习 ${icon('go', 16)}</a>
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
  const unit = unitForFlow(id)
  if (!unit) return flowCatalog()
  const { flow } = unit
  state.study.last = id
  save()
  const module = modules.find(item => item.id === flow.module)
  const [file, test, dependency] = flow.test
  const testCommand = `uv run${dependency ? ' --with ' + dependency : ''} pytest -q ${file}::${test}`
  return `<div class="engineering reading-layout">
    <aside class="reading-outline">
      <a class="crumb" href="#home">${icon('back', 16)} 学习路线</a>
      <details class="reading-menu">
        <summary>课程目录 ${icon('list', 16)}</summary>
        <nav aria-label="课程目录">${learningStages.map(stage => `<section>
          <h2>${esc(stage.title)}</h2>
          ${stage.flows.map(id => `<a href="#flows/${id}" ${id === flow.id ? 'aria-current="page"' : ''}>
            ${unitDone(unitForFlow(id)) ? icon('check', 12) : ''}${esc(workflowFor(id).title)}</a>`).join('')}
        </section>`).join('')}</nav>
      </details>
    </aside>
    <article class="panel reading-article workflow" data-workflow="${flow.id}">
      <div class="reading-meta"><a href="#module/${module.id}">${esc(module.title)} ${icon('right', 15)}</a>
        <small>源码快照 <code>${studyRevision.slice(0, 7)}</code></small></div>
      <h1>${esc(flow.title)}</h1><p class="lead">${rich(flow.input)}</p>
      ${learningContext(unit)}
      ${unitContents()}
      ${studyConcepts(unit, module)}
      <section class="unit-section" aria-labelledby="unit-implementation">
      <h2 id="unit-implementation" tabindex="-1">沿真实调用链读源码</h2>
      <ol class="workflow-steps">${flow.steps.map(([method, text], index) => `<li>
        <h3>${workflowMethodLink(method, flow)}
          <small>${esc(readingFor(method).file.split('/').at(-1))}</small></h3>
        <p>${rich(text)}</p>${inlineMethod(method, index === 0)}</li>`).join('')}</ol>
      <h3>关键分支</h3>
      <div class="workflow-branches">${flow.branches.map(([title, method, text]) => `<section>
        <h4>${esc(title)}</h4><p>${rich(text)}</p>
        ${workflowMethodLink(method, flow)}${inlineMethod(method)}</section>`).join('')}</div>
      </section>
      ${unitPractice(unit, testCommand)}
      ${unitReview(unit)}
    </article>
  </div>`
}

function readingWorkflow(item, flow) {
  if (!flow) return ''
  const index = flow.steps.findIndex(([method]) => method === item.id)
  const next = index >= 0 ? flow.steps[index + 1] : null
  return `<div class="reading-flow-strip">
    <span>${index >= 0 ? `第 ${index + 1} 步 / 共 ${flow.steps.length} 步` : '关键分支'}</span>
    ${workflowLink(flow, '回到本课 · ' + flow.title)}
    ${next ? workflowMethodLink(next[0], flow) : ''}</div>`
}
