'use strict'

const unitForFlow = id => learningUnits.find(unit => unit.id === id)
const unitForConcept = id => learningUnits.find(unit => unit.concepts.includes(id))
const unitForModule = id => learningUnits.find(unit => unit.flow.module === id)
const unitDone = unit => state.study.done.includes(unit.id)

function learningContext(unit) {
  const position = learningUnits.indexOf(unit)
  const previous = learningUnits[position - 1]
  const stage = learningStages[unit.stageIndex]
  return `<div class="learning-context">
    <a href="#home">第 ${unit.stageIndex + 1} 阶段 · ${stage.title} ${icon('right', 14)}</a>
    <small>第 ${position + 1} 课 / 共 ${learningUnits.length} 课</small>
    ${previous ? `<a class="previous-unit" href="#flows/${previous.id}">
      ${icon('back', 14)} 上一课 · ${esc(previous.flow.title)}</a>` : ''}
  </div>`
}

function returnToUnit(unit) {
  return `<a class="subtle next-unit" href="#flows/${unit.id}">
    回到主课 · ${esc(unit.flow.title)} ${icon('go', 16)}</a>`
}

function unitContents() {
  return `<nav class="unit-contents" aria-label="课内章节">
    ${[['concepts', '原理'], ['implementation', '源码'], ['practice', '验证'], ['review', '自测']].map(([id, title]) =>
      `<button type="button" data-unit-section="unit-${id}">${title}</button>`).join('')}
  </nav>`
}

function studyConcepts(unit, module) {
  const firstModuleLesson = unitForModule(module.id) === unit
  const moduleNote = firstModuleLesson && state.engineering.notes[module.id]
  return `<section class="unit-section" aria-labelledby="unit-concepts">
    <h2 id="unit-concepts" tabindex="-1">原理与任务</h2>
    <p>${rich(unit.focus)}</p>
    ${unit.concepts.map((id, index) => {
      const concept = lessons[id - 1]
      const note = state.notes[id]
      return `<details class="unit-concept" ${index === 0 ? 'open' : ''}>
        <summary>${esc(concept.title)}</summary>
        <div class="unit-concept-body">
          <p>${rich(concept.lead)}</p>
          ${concept.sections.map(([heading, ...parts]) => `<h3>${esc(heading)}</h3>
            ${parts.map(part => `<p>${rich(part)}</p>`).join('')}`).join('')}
          ${id === 3 && concept.command ? codeBlock(concept.command, '本机环境 · 仓库根目录') : ''}
          ${note ? `<p class="prior-note">${esc(note)}</p>` : ''}
          <a class="unit-reference" href="#lesson/${id}">查看概念练习 ${icon('right', 14)}</a>
        </div>
      </details>`
    }).join('')}
    ${firstModuleLesson ? `<details class="unit-concept">
      <summary>工程背景 · ${esc(module.title)}</summary>
      <div class="unit-concept-body">${module.sections.map(([heading, ...parts]) => `<h3>${esc(heading)}</h3>
        ${parts.map(part => `<p>${rich(part)}</p>`).join('')}`).join('')}
        ${moduleNote ? `<p class="prior-note">${esc(moduleNote)}</p>` : ''}
      </div>
    </details>` : ''}
    ${unit.id === 'tool' ? `<section class="unit-simulation"><h3>先预测文件在哪一步出现</h3>
      <p>推进事件或修改轮数上限，再到下面的源码里找出真实程序中的判断。</p>
      ${simulationPanel(true)}</section>` : ''}
  </section>`
}

function inlineMethod(id, initial = false) {
  const item = readingFor(id)
  return `<details class="unit-method" data-inline-method="${id}" ${initial ? 'open' : ''}>
    <summary>课内精读 <span>${item.blocks.length} 个代码块</span></summary>
    <div class="unit-code-reader" data-reading="${id}" data-inline-reader>${initial ?
      readingInspector(item, 0, true) : ''}</div>
  </details>`
}

function expandInlineMethod(details) {
  const panel = details.querySelector('[data-inline-reader]')
  if (!panel.hasChildNodes()) panel.innerHTML = readingInspector(readingFor(details.dataset.inlineMethod), 0, true)
}

function unitPractice(unit, testCommand) {
  const [demo, picked] = unit.demo.split('/')
  const flow = unit.flow
  const [file] = flow.test
  const step = buildSteps.find(item => item.id === flow.build)
  const miniPractice = unit.concepts.map(id => lessons[id - 1].practice?.() || '').join('')
  const current = 'flows/' + unit.id
  return `<section class="workflow-check unit-section" aria-labelledby="unit-practice">
    <h2 id="unit-practice" tabindex="-1">动手验证</h2>
    <p>${rich(flow.result)}</p>
    ${miniPractice}
    ${demo === 'rebuild' ? rebuildCheck(step, current) :
      experiments[demo] ? experimentPanel(demo, picked, current) : ''}
    <details class="unit-concept original-flow-test" ${demo ? '' : 'open'}>
      <summary>运行原项目用例</summary>
      <div class="unit-concept-body">${codeBlock(testCommand, '在 Freehand 仓库根目录运行')}
        <div class="refs">
          ${external(studyURL(file, workflowTestLines[flow.id]), esc(file))}
          <a href="#build/${step.id}/${unit.id}">打开复刻步骤 · ${esc(step.title)} ${icon('go', 15)}</a>
        </div>
      </div>
    </details>
    ${unit.concepts.some(id => lessons[id - 1].draft) ? draft() : ''}
  </section>`
}

function unitQuiz(unit) {
  const [question, options, right, reasoning] = unit.quiz
  const chosen = state.study.answers[unit.id]
  return `<h3>${esc(question)}</h3>
    ${options.map((label, i) => `<button type="button" class="option${chosen === i ?
      i === right ? ' correct' : ' wrong' : ''}" data-unit-answer="${i}" aria-pressed="${chosen === i}">
      <b>${'ABC'[i]}</b>${esc(label)}</button>`).join('')}
    <p class="feedback" role="status">${chosen === undefined ? '作答后查看解释。' :
      chosen === right ? '答对了。' + esc(reasoning) : '再核对一次源码或实验结果。'}</p>`
}

function unitFooter(unit) {
  const next = learningUnits[learningUnits.indexOf(unit) + 1]
  const done = unitDone(unit)
  const ready = state.study.answers[unit.id] === unit.quiz[2]
  return `<button type="button" class="${done ? 'secondary' : 'primary'}" data-unit-finish
    ${done || ready ? '' : 'disabled'}>${icon('check', 16)} ${done ? '已完成 · 撤销' : '完成本课'}</button>
    <a class="${done ? 'primary' : 'subtle'} next-unit" href="#${next ? 'flows/' + next.id : 'home'}">
      ${next ? '下一课 · ' + esc(next.flow.title) : '回到完整学习路线'} ${icon('go', 16)}</a>`
}

function unitReview(unit) {
  const stage = learningStages[unit.stageIndex]
  return `<section class="unit-section" aria-labelledby="unit-review">
    <h2 id="unit-review" tabindex="-1">用证据检验理解</h2>
    <div id="unit-quiz">${unitQuiz(unit)}</div>
    ${stage.flows.at(-1) === unit.id ? `<div class="stage-evidence unit-stage-evidence">
      <b>阶段验收</b><p>${esc(stage.evidence)}</p></div>` : ''}
    <label class="notes">本课笔记
      <textarea id="unit-note" rows="3"
        placeholder="记录看到的调用、关键行号或测试结果…">${esc(state.study.notes[unit.id] || '')}</textarea>
    </label>
    <div class="module-footer" id="unit-footer">${unitFooter(unit)}</div>
  </section>`
}

function updateStudyUnit(button) {
  const article = button.closest('[data-workflow]')
  const unit = unitForFlow(article.dataset.workflow)
  const answer = button.dataset.unitAnswer
  if (answer !== undefined) {
    state.study.answers[unit.id] = Number(answer)
    $('#unit-quiz').innerHTML = unitQuiz(unit)
    article.querySelector(`[data-unit-answer="${answer}"]`).focus({ preventScroll: true })
  } else if (unitDone(unit)) {
    state.study.done = state.study.done.filter(id => id !== unit.id)
  } else if (state.study.answers[unit.id] === unit.quiz[2]) {
    state.study.done.push(unit.id)
  }
  save()
  $('#unit-footer').innerHTML = unitFooter(unit)
  if (answer === undefined) $('#unit-footer [data-unit-finish]').focus({ preventScroll: true })
}
