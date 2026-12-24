'use strict'

const $ = selector => document.querySelector(selector)
const main = $('#main')
const dialog = $('dialog')
const pad = n => String(n).padStart(2, '0')
const esc = str => String(str).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;')
const rich = str => esc(str).replace(/\|([^|]+)\|/g, '<code>$1</code>')
const key = 'freehand.learn.v1'
const state = {
  done: [], notes: {}, answers: {}, draft: {}, last: 1, list: false,
  engineering: { done: [], notes: {}, answers: {}, last: null },
}
const navigation = { home: ['map', '学习路线'], flows: ['code', '核心流程'], build: ['terminal', '动手复刻'],
  lab: ['lab', '实验室'], architecture: ['list', '源码索引'] }
const secondaryPages = ['foundation', 'branches', 'source', 'terms', 'features', 'modules', 'deep']

function warn() {
  $('#warning').textContent = '浏览器存储不可用，学习记录仅在当前页面有效。离开前可导出记录。'
  $('#storage').textContent = '仅临时保存'
}
try {
  Object.assign(state, JSON.parse(localStorage.getItem(key)))
} catch { warn() }
function save() {
  try { localStorage.setItem(key, JSON.stringify(state)) } catch { warn() }
}

function external(url, text) {
  return `<a href="${url}" target="_blank" rel="noopener noreferrer">${text} ${icon('exit', 14)}</a>`
}

function sourceURL(id) {
  const [, file, , from, to] = sources[id]
  return repo + '/blob/' + revision + '/' + file + (from ? '#L' + from + (to ? '-L' + to : '') : '')
}

function pageHead(glyph, title, text) {
  return `<h1 class="page-title">${icon(glyph, 30)}${title}</h1><p class="lead">${text}</p>`
}

function bar() {
  return `<div class="progress" aria-label="已完成 ${state.done.length} 课">
    <span>已完成 <strong>${state.done.length}</strong> / ${lessons.length} 课</span>
    <progress max="${lessons.length}" value="${state.done.length}"></progress></div>`
}

function courseLinks(chapter, current = 0) {
  return lessons.slice(chapter * 3, chapter * 3 + 3).map(({ title, minutes }, index) => {
    const id = chapter * 3 + index + 1
    const done = state.done.includes(id)
    return `<a class="course-link ${id === current ? 'current' : ''}" href="#lesson/${id}">
      <span class="dot ${done ? 'done' : ''}" aria-label="${done ? '已完成' : '未完成'}">
        ${done ? icon('check', 13) : ''}</span>
      <span>${title}</span><small>${minutes} 分钟</small>${icon('right', 15)}</a>`
  }).join('')
}

function nextLesson(id) {
  for (let step = 1; step <= lessons.length; step++) {
    const candidate = (id + step - 1) % lessons.length + 1
    if (!state.done.includes(candidate)) return candidate
  }
  return 0
}

function foundation() {
  const total = lessons.reduce((sum, l) => sum + l.minutes, 0)
  const next = nextLesson(state.last - 1)
  const started = state.last !== 1 || state.done.length || Object.keys(state.answers).length
  return `<section class="hero">
    <div class="eyebrow">${icon('terminal', 19)} Freehand <span>/</span> 基础课程</div>
    <h1>智能体运行框架入门</h1>
    <p>从模拟运行、工具结果和会话开始。<br>按学习路线把这些概念接入工程模块。</p>
    <div class="hero-actions">
      <a class="primary" href="#lesson/${next || 1}">${!next ? '重新阅读' : started ? '继续学习' : '开始学习'}
        ${icon('go', 19)}</a>
      <a class="secondary" href="#lab/sim">${icon('lab')} 循环模拟器</a>
    </div>
  </section>
  <div class="route-head">
    <h2>学习路线</h2><span class="totals">${chapters.length} 章 <i>·</i> ${lessons.length} 课
      <i>·</i> 约 ${Math.round(total / 60)} 小时</span>
    ${bar()}
    <div class="view">
      ${['grid', 'list'].map((type, i) => `<button aria-label="${i ? '列表' : '卡片'}视图" data-view="${type}"
        aria-pressed="${Boolean(i) === state.list}">${icon(type, 17)}</button>`).join('')}
    </div>
  </div>
  ${next ? '' : '<div class="task">全部课程已完成！导出学习记录后，可以带着验证证据去参与项目讨论。</div>'}
  <div class="chapters ${state.list ? 'list' : ''}">
    ${chapters.map((title, i) => `<section class="panel chapter tone${i}">
      <a class="chapter-head" href="#lesson/${i * 3 + 1}">
        ${sprite(i)}
        <div><small>第 ${pad(i + 1)} 章</small><h3>${title}</h3></div>
      </a>
      <div class="course-links">${courseLinks(i)}</div>
    </section>`).join('')}
  </div>`
}

function codeBlock(code, lang) {
  return `<div class="block"><div><small>${lang}</small>
    <button data-copy>${icon('copy', 15)} 复制</button></div><pre><code>${esc(code)}</code></pre></div>`
}

function excerpt(key) {
  if (!excerpts[key]) return ''
  const [from, code, note] = excerpts[key]
  return `<div class="excerpt">${codeBlock(code, sources[key][1].split('/').pop() + ' · L' + from)}
    <p>${note}</p></div>`
}

function references(refs) {
  return refs.map(id => links[id] ? external(links[id][1], links[id][0]) :
    `<a href="#source/${id}">${sources[id][0]} ${icon('right', 14)}</a>`).join('')
}

function quiz(id) {
  const [question, options, correct, reason] = lessons[id - 1].quiz
  const selected = state.answers[id]
  const passed = selected === correct
  return `<h3>${question}</h3>
    ${options.map((s, i) => `<button data-answer="${i}" aria-pressed="${selected === i}"
      class="option ${selected === i ? passed ? 'correct' : 'wrong' : ''}">
      <b>${'ABC'[i]}</b> ${s} ${selected === i && passed ? icon('check') : ''}</button>`).join('')}
    <p class="feedback" role="status">${selected === undefined ? '答对后即可完成本课。' :
      (passed ? '答对了！' : '再试一次。') + reason}</p>`
}

const fields = [
  ['issue', '关联的问题或小修复理由'], ['before', '改动前的行为'], ['after', '改动后的行为'],
  ['visual', '界面对比证据（涉及界面变更时填写）'], ['verify', '运行的命令与实际结果'],
  ['ai', '是否使用 AI，如何亲自验证'],
]

function draftText() {
  const data = id => state.draft[id]?.trim() || '待填写'
  return `## 关联问题或小修复理由
${data('issue')}

## 改动前后
- 改动前  ${data('before')}
- 改动后  ${data('after')}

## 界面对比证据
${data('visual')}

## 验证方法与结果
${data('verify')}

## AI 使用说明与提交检查
${data('ai')}

- [ ] pyflakes 无输出，相关测试通过
- [ ] 未改动 CHANGELOG.md
- [ ] 模型输入无变化，或已附基准证据
- [ ] runtime 保持标准库和 Python 3.9 导入兼容`
}

function draft() {
  return `<div class="draft"><h3>合并请求草稿</h3>
    ${fields.map(([id, title]) => `<label>${title}
      <textarea data-field="${id}" rows="2">${esc(state.draft[id] || '')}</textarea></label>`).join('')}
    <div id="draft-block">${codeBlock(draftText(), 'Markdown')}</div></div>`
}

function finish(id) {
  const lesson = lessons[id - 1]
  const done = state.done.includes(id)
  const disabled = !done && state.answers[id] !== lesson.quiz[2]
  return `<button class="${done ? 'secondary' : 'primary'}" id="finish" ${disabled ? 'disabled' : ''}>
    ${icon('check')} ${done ? '已完成 · 撤销' : '标记完成'}</button>
    ${nextUnitLink('lesson/' + id)}`
}

function reader(id) {
  state.last = id
  save()
  const lesson = lessons[id - 1]
  const chapter = Math.floor((id - 1) / 3)
  const code = lesson.refs.find(ref => excerpts[ref])
  return `<div class="reader">
    <aside><a class="subtle" href="#foundation">${icon('back')} 基础课程</a>${bar()}
      <details class="contents"><summary>全部课程 ${icon('menu')}</summary>
        ${chapters.map((s, i) => `<h3>${pad(i + 1)}　${s}</h3>${courseLinks(i, id)}`).join('')}
      </details>
    </aside>
    <article class="panel tone${chapter}">
      <div class="article-head">${sprite(chapter)}
        <small>第 ${pad(chapter + 1)} 章　/　课程 ${pad(id)}</small>
        <span>${icon('clock', 15)} ${lesson.minutes} 分钟</span>
      </div>
      <h1>${lesson.title}</h1><p class="lead">${lesson.lead}</p>
      ${learningContext('lesson/' + id)}
      ${lesson.sections.map(([heading, ...paragraphs]) => `<h2>${heading}</h2>
        ${paragraphs.map(s => `<p>${rich(s)}</p>`).join('')}`).join('')}
      <h2>动手练习</h2>
      <div class="task">${rich(lesson.task)}
        ${lesson.lab ? `<a class="subtle" href="#lab/${lesson.lab}/${id}">${icon('lab')} 打开循环实验室
          ${icon('go')}</a>` : ''}
      </div>
      ${lesson.practice ? lesson.practice() : ''}
      ${lesson.example ? codeBlock(lesson.example, 'Python') : ''}
      ${lesson.command ? codeBlock(lesson.command, '终端 · 项目根目录') : ''}
      <details class="reveal"><summary>查看预期结果</summary><p>${rich(lesson.expect)}</p></details>
      ${lesson.draft ? draft() : ''}
      <label class="notes">我的练习记录 <small>仅本机保存，请勿填写密钥或私密数据</small>
        <textarea rows="3" id="note" placeholder="写下观察到的结果、疑问或下一步…">${esc(state.notes[id] || '')}</textarea>
      </label>
      <h2>随堂自测</h2>
      <div id="quiz">${quiz(id)}</div>
      <details class="reveal lesson-sources"><summary>练习后阅读源码与资料</summary>
        ${code ? excerpt(code) : ''}<div class="refs">${references(lesson.refs)}</div>
      </details>
      <div id="finish-bar">${finish(id)}</div>
    </article>
  </div>`
}

const groups = [
  ['进入会话', 'design rules prompt first files usage safety isolate'],
  ['跟踪循环', 'start reply execute bash cut end status'],
  ['记忆与恢复', 'edit repair revert config history'],
  ['模型与交互', 'providers switcher cli ui control server web desktop client acp'],
  ['测试与贡献', 'fake loop limit setup timeout fault bench harbor guide ci pr security'],
]

function sourceMap(ref) {
  const [title, file, note, from, to] = sources[ref]
  const group = groups.find(([, ids]) => ids.split(' ').includes(ref))
  return `<section class="page">
    ${pageHead('code', '源码地图', '从入口跟到回归测试。源码链接固定到课程版本 ' + revision.slice(0, 7) + '。')}
    <div class="groups">${groups.map(([name, ids]) => `<a href="#source/${ids.split(' ')[0]}"
      class="${group[0] === name ? 'active' : ''}">${name}</a>`).join('')}</div>
    <div class="source-map">
      <div class="files panel">${group[1].split(' ').map(key =>
        `<a href="#source/${key}" class="${key === ref ? 'active' : ''}">${sources[key][0]}
          ${icon('right', 16)}</a>`).join('')}</div>
      <article class="panel">
        <small>${group[0]}</small>
        <h2>${title}</h2>
        ${external(sourceURL(ref), file + (from ? ' #L' + from : '') + (to ? '–' + to : ''))}
        <p>${note}</p>
        ${excerpt(ref)}
        <h3>相关课程</h3>
        <div class="refs">${lessons.map((lesson, i) => lesson.refs.includes(ref) ?
          `<a href="#lesson/${i + 1}">${lesson.title} ${icon('go', 14)}</a>` : '').join('')}</div>
      </article>
    </div>
    <h2>延伸阅读</h2><div class="refs">${references(Object.keys(links))}</div>
  </section>`
}

function termPage(index) {
  return `<section class="page">
    ${pageHead('book', '中文术语表', '先读中文含义，再用英文名称定位源码。')}
    <div class="terms">${terms.map(([name, cn, desc, lesson], i) =>
      `<a id="term-${i}" class="panel ${String(i) === index ? 'selected' : ''}" href="#lesson/${lesson}">
        <h3>${cn}<small>${name}</small></h3><p>${desc}</p>
        <span>课程 ${pad(lesson)} ${icon('go', 16)}</span>
      </a>`).join('')}</div>
  </section>`
}

const searchItems = [
  ...coreFlows.map(flow => ['核心流程', flow.title, 'flows/' + flow.id,
    [flow.input, ...flow.steps.flat(), ...flow.branches.flat(), ...flow.test,
      ...flow.steps.map(([id]) => readingFor(id).symbol)].join(' ')]),
  ...readings.map(item => ['方法精读', item.symbol + ' · ' + item.title, 'deep/' + item.id,
    [item.file, item.input, item.output, ...item.blocks.flat()].join(' ')]),
  ...buildSteps.map(step => ['复刻练习', step.title, 'build/' + step.id,
    [step.target, ...step.original.flat()].join(' ')]),
  ...capabilities.flatMap(g => g.rows.map(([title, desc, anchor, mod]) =>
    ['功能', title, 'features/' + g.id, [desc, anchor, mod, g.title].join(' ')])),
  ...modules.map(m => ['工程研读', m.title, 'module/' + m.id,
    [m.lead, m.features, ...m.sections.flat(), ...m.files, ...m.flow.flat()].join(' ')]),
  ...Object.entries(experiments).map(([id, item]) => ['Python 实验', item.title, 'lab/' + id, item.summary]),
  ...studyCommits.map(([hash, date, title, summary]) => ['提交', hash + ' · ' + title, 'branches', date + ' ' + summary]),
  ['分支', 'study · main · list', 'branches', 'Git 提交时间线 调试 VS Code 注释'],
  ...lessons.map((l, i) => ['课程', l.title, `lesson/${i + 1}`,
    [l.lead, ...l.sections.flat(), l.task, l.command, chapters[Math.floor(i / 3)]].join(' ')]),
  ...Object.entries(sources).map(([id, [name, path, desc]]) => ['源码', name + ' · ' + path, 'source/' + id, desc]),
  ...terms.map(([name, cn, desc], i) => ['术语', name + ' · ' + cn, 'terms/' + i, desc]),
  ...Object.entries(scenarios).map(([id, name]) => ['实验', name, 'lab/' + id, 'bash']),
  ...architectureGuides.map(g => ['设计导读', g.title, 'architecture/' + g.id,
    [g.lead, ...g.sections.flat(), ...g.files].join(' ')]),
  ...moduleNotes.map(m => ['模块', m.title + ' · ' + m.path, 'architecture/' + moduleID(m.path),
    [m.role, m.flow, m.why].join(' ')]),
]

function search(value) {
  const q = value.trim().toLowerCase()
  const rank = ([, name, , desc]) => name.toLowerCase().includes(q) ? 2 : desc.toLowerCase().includes(q) ? 1 : 0
  const matches = q ? searchItems.filter(rank).sort((a, b) => rank(b) - rank(a)) :
    learningUnits.slice(0, 6).map(unit => [unit.foundation ? '基础课' : '工程模块', unit.title, unit.href])
  $('#results').innerHTML = `<small>${q ? matches.length + ' 条结果' : '从基础开始'}</small>` +
    matches.map(([type, name, url]) =>
      `<a href="#${url}"><small>${type}</small> ${esc(name)} ${icon('right', 15)}</a>`).join('') +
    (matches.length ? '' : '<p>换个关键词试试，例如 bash、模型或测试。</p>')
}

function showSearch() {
  const input = $('dialog input')
  input.value = ''
  search('')
  dialog.showModal()
  input.focus()
}

function exportNotes() {
  const lines = []
  for (const [i, stage] of learningStages.entries()) {
    lines.push(`## 第 ${i + 1} 阶段 · ${stage.title}`)
    for (const unit of learningUnits.filter(unit => unit.stageIndex === i)) {
      const notes = unit.foundation ? state.notes : state.engineering.notes
      lines.push(`### ${unit.title} · ${unitDone(unit) ? '已完成' : '未完成'}

${notes[unit.id] || '暂无记录'}`)
    }
  }
  if (Object.keys(state.draft).length) lines.push('# 合并请求草稿\n\n' + draftText())
  const blob = new Blob(['# Freehand 学习记录\n\n' + lines.join('\n\n')], { type: 'text/markdown' })
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = 'Freehand-notes.md'
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 1000)
}

let route = ''
let currentId = 0
const wide = matchMedia('(min-width: 961px)')
function setContents() {
  const toc = $('.reading-menu')
  if (toc) {
    toc.open = wide.matches
    const nav = toc.querySelector('nav')
    const current = nav.querySelector('[aria-current]')
    if (toc.open && current) {
      nav.scrollTop += current.getBoundingClientRect().top - nav.getBoundingClientRect().top - nav.clientHeight / 3
    }
  }
  const menu = $('.contents')
  if (!menu) return
  menu.open = wide.matches
  if (wide.matches) {
    const item = $('.current')
    menu.scrollTop = Math.max(0, item.offsetTop - menu.offsetTop - 180)
  }
}

function render() {
  const [name, param, back, fromFlow] = location.hash.slice(1).split('/')
  const previous = route
  currentId = Number(param)
  const selectedModule = modules.find(m => m.id === param)
  if (Object.hasOwn(navigation, name) || secondaryPages.includes(name)) route = name
  else if (name === 'lesson' && Number.isInteger(currentId) && lessons[currentId - 1]) route = 'lesson'
  else if (name === 'module' && selectedModule) route = 'module'
  else route = 'home'
  if (route === 'lab' && Object.hasOwn(scenarios, param)) {
    scenario = param
    returnLesson = Number.isInteger(+back) && lessons[+back - 1] ? +back : 4
    labStep = 0
    limit = 2
  }
  $('nav').innerHTML = Object.entries(navigation).map(([key, [glyph, label]]) => {
    const parent = { lesson: 'home', module: 'home', modules: 'home', foundation: 'home',
      branches: 'home', deep: 'flows', source: 'architecture', terms: 'architecture', features: 'architecture' }
    const active = key === (parent[route] || route)
    return `<a href="#${key}" ${active ? 'aria-current="page"' : ''}>${icon(glyph)}${label}</a>`
  }).join('')
  const routes = {
    home: engineerHome, modules: engineerCatalog, foundation, lesson: () => reader(currentId),
    module: () => modulePage(selectedModule),
    lab: () => pickLab(param, back), branches: branchesPage, terms: () => termPage(param),
    flows: () => workflowPage(param), deep: () => readingPage(param, back, fromFlow), build: () => rebuildPage(param),
    features: () => capabilityPage(param),
    source: () => sourceMap(Object.hasOwn(sources, param) ? param : 'start'),
    architecture: () => architecturePage(param),
  }
  main.innerHTML = routes[route]()
  document.title = $('main h1').textContent + ' · Freehand 学习营'
  setContents()
  if (previous) main.focus({ preventScroll: true })
  const term = route === 'terms' && Number.isInteger(currentId) && terms[currentId]
  if (term) $('#term-' + currentId).scrollIntoView({ block: 'center' })
  else if (route !== 'source' || previous !== route) window.scrollTo(0, 0)
}

async function copy(button) {
  const code = button.parentElement.nextElementSibling
  try {
    await navigator.clipboard.writeText(code.textContent)
    button.textContent = '已复制'
  } catch {
    const range = document.createRange()
    range.selectNodeContents(code)
    getSelection().removeAllRanges()
    getSelection().addRange(range)
    button.textContent = '已选中，请手动复制'
  }
  setTimeout(() => { button.innerHTML = icon('copy', 15) + ' 复制' }, 2200)
}

main.addEventListener('click', event => {
  const button = event.target.closest('button')
  if (!button) return
  const data = button.dataset
  if (data.view) {
    state.list = data.view === 'list'
    save()
    main.innerHTML = foundation()
    $(`[data-view="${data.view}"]`).focus({ preventScroll: true })
  }
  if (data.step || data.mode || data.jump) updateLab(button)
  if (data.flowStep !== undefined || data.moduleAnswer !== undefined || 'moduleFinish' in data) updateModule(button)
  if ('readingBlock' in data) updateReadingBlock(button)
  if (data.rebuildFile) downloadRebuildFile(data.rebuildFile)
  if ('copy' in data) copy(button)
  if ('answer' in data) {
    state.answers[currentId] = Number(data.answer)
    $('#quiz').innerHTML = quiz(currentId)
    $('#finish-bar').innerHTML = finish(currentId)
    $(`[data-answer="${data.answer}"]`).focus({ preventScroll: true })
    save()
  }
  if (button.id === 'finish') {
    const added = !state.done.includes(currentId)
    if (added) state.done.push(currentId)
    else state.done = state.done.filter(id => id !== currentId)
    save()
    $('.progress').outerHTML = bar()
    $('.current .dot').outerHTML = added ?
      `<span class="dot done" aria-label="已完成">${icon('check', 13)}</span>` :
      '<span class="dot" aria-label="未完成"></span>'
    $('#finish-bar').innerHTML = finish(currentId)
    $('#finish').focus({ preventScroll: true })
  }
})

main.addEventListener('input', ({ target }) => {
  if (target.id === 'note') state.notes[currentId] = target.value
  if (target.id === 'module-note') {
    state.engineering.notes[target.closest('[data-module]').dataset.module] = target.value
  }
  if (target.dataset.field) {
    state.draft[target.dataset.field] = target.value
    $('#draft-block code').textContent = draftText()
  }
  save()
})
main.addEventListener('change', ({ target }) => {
  if (target.id === 'module-select') location.hash = '#module/' + target.value
  if (target.id === 'budget') updateLab(target)
  if (target.hasAttribute('data-item')) checkMemory()
  if (target.id === 'length') {
    $('#cut input').value = ''
    $('#cut output').textContent = '再预测一次，然后检查结果。'
  }
})
main.addEventListener('submit', event => {
  if (event.target.id === 'demo-run') {
    event.preventDefault()
    runExperiment(event.target)
    return
  }
  if (event.target.id !== 'cut') return
  event.preventDefault()
  checkCut()
})
$('#export').onclick = exportNotes
$('#search').innerHTML = icon('search', 19) + '<span>搜索内容…</span><kbd>⌘ K</kbd>'
$('#search').onclick = showSearch
$('.skip').onclick = event => {
  event.preventDefault()
  main.focus()
}
$('dialog input').oninput = event => search(event.target.value)
dialog.onclick = event => {
  if (event.target === dialog || event.target.closest('a')) dialog.close()
}
document.addEventListener('keydown', event => {
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
    event.preventDefault()
    showSearch()
  }
  if (!dialog.open) return
  if (event.key === 'Enter' && event.target === $('dialog input')) {
    event.preventDefault()
    $('#results a')?.click()
  }
  if (event.key.startsWith('Arrow') && ['ArrowDown', 'ArrowUp'].includes(event.key)) {
    event.preventDefault()
    const items = [$('dialog input'), ...document.querySelectorAll('#results a')]
    const index = items.indexOf(event.target) + (event.key === 'ArrowDown' ? 1 : -1)
    items.at(index % items.length).focus()
  }
})
wide.onchange = setContents
window.addEventListener('hashchange', render)
render()
