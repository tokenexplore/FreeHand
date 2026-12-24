'use strict'

function anchorLink(key, detailed = false) {
  const [path, name, line] = anchors[key]
  return external(studyURL(path, line), esc(detailed ? path + (line ? ' · L' + line : '') : name))
}

function featureTags(module) {
  return module.features.split('｜').map(feature => `<span>${feature}</span>`).join('')
}

function moduleCount() {
  return modules.filter(mod => state.engineering.done.includes(mod.id)).length
}

function unitDone(unit) {
  return (unit.foundation ? state.done : state.engineering.done).includes(unit.id)
}

function unitPosition(href) {
  return learningUnits.findIndex(unit => unit.href === href)
}

function learningContext(href) {
  const position = unitPosition(href)
  const current = learningUnits[position]
  const previous = learningUnits[position - 1]
  const stage = learningStages[current.stageIndex]
  return `<div class="learning-context">
    <a href="#home">第 ${current.stageIndex + 1} 阶段 · ${stage.title} ${icon('right', 14)}</a>
    <small>第 ${position + 1} 步 / 共 ${learningUnits.length} 步</small>
    ${previous ? `<a class="previous-unit" href="#${previous.href}">
      ${icon('back', 14)} 上一步 · ${previous.title}</a>` : ''}
  </div>`
}

function nextUnitLink(href) {
  const next = learningUnits[unitPosition(href) + 1]
  return `<a class="subtle next-unit" href="#${next ? next.href : 'home'}">
    ${next ? '下一步 · ' + next.title : '返回学习路线'} ${icon('go', 16)}</a>`
}

function engineerHome() {
  const next = learningUnits.find(unit => !unitDone(unit))
  const count = learningUnits.filter(unitDone).length
  const current = next || learningUnits[0]
  const started = Boolean(count || state.engineering.last || Object.keys(state.answers).length)
  return `<section class="engineering">
    <div class="engineer-hero">
      <div class="engineer-head">
        <a class="study-version" href="#branches">中文学习营 <span>${studyRevision.slice(0, 7)}</span></a>
        <h1>从一次请求<br>读懂 Freehand</h1>
        <p>先在浏览器里看懂一次工具调用，再跟着中文讲解读源码、做实验，
          最后完成一份能复现、能验证的开源贡献。</p>
        <div class="hero-actions">
          <a class="primary" href="#${current.href}">${!next ? '从头复习' : started ? '继续学习' : '从第一课开始'}
            ${icon('go')}</a>
          <a class="secondary" href="#modules">${icon('code')} 工程模块目录</a>
        </div>
        <p class="hero-next">${next ? '接下来学习 · ' + next.title : '你已完成全部学习单元。可从页脚导出笔记。'}</p>
      </div>
    </div>
    <div class="depth-links" aria-label="工程实践入口">
      <a class="panel" href="#flows">
        ${icon('map', 22)}<span><strong>核心流程</strong><small>按实际执行顺序查看方法与关键分支</small></span>
        ${icon('right', 16)}</a>
      <a class="panel" href="#deep/run-turn">
        ${icon('code', 22)}<span><strong>源码精读</strong><small>从 Agent.run_turn 拆开一轮请求和工具执行</small></span>
        ${icon('right', 16)}</a>
      <a class="panel" href="#build">
        ${icon('terminal', 22)}<span><strong>动手复刻</strong><small>自己写一个运行框架，用八步验收逐层扩展</small></span>
        ${icon('right', 16)}</a>
    </div>
    <div class="quick-links">
      <a href="#foundation"><span>基础课程</span><small>浏览 18 节入门课</small>${icon('right', 16)}</a>
      <a href="#terms"><span>中文术语表</span><small>中文释义与源码原名</small>${icon('right', 16)}</a>
      <a href="#features"><span>功能索引</span><small>从功能查入口与实践</small>${icon('right', 16)}</a>
      <a href="#branches"><span>分支与提交</span><small>从初版、注释到调试笔记</small>${icon('right', 16)}</a>
    </div>
    <div class="study-heading">
      <div><h2>循序渐进的学习路线</h2><p>${learningStages.length} 个阶段 · ${lessons.length} 节基础课与
        ${modules.length} 个工程模块交替安排</p></div>
      <div class="study-progress"><strong>${count} / ${learningUnits.length}</strong> 单元已完成
        <progress max="${learningUnits.length}" value="${count}" aria-label="整条路线的完成进度"></progress></div>
    </div>
    <div class="learning-stages">${learningStages.map((stage, i) => {
      const units = learningUnits.filter(unit => unit.stageIndex === i)
      const done = units.filter(unitDone).length
      return `<details class="panel learning-stage tone${stage.tone}" ${current.stageIndex === i ? 'open' : ''}>
        <summary>${sprite(stage.tone)}
          <span><small>第 ${i + 1} 阶段</small><strong>${stage.title}</strong><span>${stage.outcome}</span></span>
          <small class="stage-progress" aria-label="已完成 ${done} 个，共 ${units.length} 个">${done} / ${units.length}</small>
          ${icon('right', 17)}
        </summary>
        <ol class="study-modules">${units.map(unit => `<li><a href="#${unit.href}"
          ${unit === next ? 'aria-current="step"' : ''}>
          <span class="module-index" aria-label="${unitDone(unit) ? '已完成' : '未完成'}">
            ${unitDone(unit) ? icon('check', 16) : pad(unitPosition(unit.href) + 1)}</span>
          <span><strong>${unit.title}</strong><small>${unit.foundation ? '基础课' : '工程模块'}</small></span>
          <small class="time-estimate">${unit.minutes} 分钟</small>${icon('right', 15)}
        </a></li>`).join('')}</ol>
        <div class="stage-evidence"><b>完成标准</b><p>${stage.evidence}</p></div>
      </details>`
    }).join('')}</div>
  </section>`
}

function engineerCatalog() {
  const done = state.engineering.done
  const duration = Math.round(modules.reduce((sum, mod) => sum + mod.minutes, 0) / 60)
  return `<section class="engineering">
    <a class="crumb" href="#home">${icon('back', 16)} 学习路线</a>
    ${pageHead('code', '工程模块目录', '按系统职责直接查阅源码链、实践方法和验证证据。')}
    <div class="study-heading">
      <div><h2>按模块查阅</h2><p>${modules.length} 个模块 · 约 ${duration} 小时</p></div>
      <div class="study-progress"><strong>${moduleCount()} / ${modules.length}</strong> 模块已完成
        <progress max="${modules.length}" value="${moduleCount()}" aria-label="工程研读进度"></progress></div>
    </div>
    <div class="stage-list">${stages.map(([name, desc, tone], index) => `<section class="study-stage tone${tone}">
      <header class="stage-head">
        ${sprite(tone)}<h3>${name}</h3><p>${desc}</p>
      </header>
      <div class="study-modules">${modules.filter(m => m.stage === index).map(m => `<a href="#module/${m.id}">
        <span class="module-index">${done.includes(m.id) ? icon('check', 17) : pad(modules.indexOf(m) + 1)}</span>
        <span><strong>${m.title}</strong><small>${m.features.split('｜').slice(0, 3).join(' · ')}</small></span>
        <small class="time-estimate">${m.minutes} 分钟</small>${icon('right', 15)}
      </a>`).join('')}</div>
    </section>`).join('')}</div>
  </section>`
}

function moduleOutline(selected) {
  return stages.map(([name], i) => `<details ${selected.stage === i ? 'open' : ''}>
    <summary>${name}</summary>
    ${modules.filter(m => m.stage === i).map(m => `<a href="#module/${m.id}"
      ${selected === m ? 'aria-current="page"' : ''}>
      <span class="dot ${state.engineering.done.includes(m.id) ? 'done' : ''}"></span>${m.title}</a>`).join('')}
    </details>`).join('')
}

function flowDetail(m, index) {
  const [, anchor, explanation] = m.flow[index]
  const [path, name, line] = anchors[anchor]
  const excerpt = pinnedExcerpts[anchor]
  return `<div><span class="step-number">${pad(index + 1)}</span>
    <h3>${esc(name)}</h3><code>${esc(path)}${line ? ' · L' + line : ''}</code></div>
    <div><p>${rich(explanation)}</p>${anchorLink(anchor)}
      ${readingLink(anchorReadings[anchor], '精读实现')}</div>
    ${excerpt ? `<details class="flow-excerpt">
      <summary>展开源码节选 · L${excerpt[0]}–${excerpt[1]}</summary>
      ${codeBlock(excerpt[2], path.split('/').pop())}
      <small>节选中省略了独立注释行。</small>
    </details>` : ''}`
}

function moduleQuiz(m) {
  const [question, options, right, explanation] = m.quiz
  const selected = state.engineering.answers[m.id]
  return `<h3>${question}</h3>
    ${options.map((label, i) => `<button type="button" class="option${selected === i ?
      i === right ? ' correct' : ' wrong' : ''}" data-module-answer="${i}" aria-pressed="${selected === i}">
      <b>${'ABC'[i]}</b>${label}</button>`).join('')}
    <p class="feedback" role="status">${selected === undefined ? '选择答案后查看解析。' :
      (selected === right ? '答对了。' : '再试一次。') + explanation}</p>`
}

function moduleFooter(m) {
  const done = state.engineering.done.includes(m.id)
  return `<button type="button" data-module-finish class="${done ? 'secondary' : 'primary'}"
      ${done || state.engineering.answers[m.id] === m.quiz[2] ? '' : 'disabled'}>
      ${icon('check')}${done ? '已完成 · 撤销' : '标记完成'}</button>
    ${nextUnitLink('module/' + m.id)}`
}

function modulePage(m) {
  state.engineering.last = m.id
  save()
  const related = coreFlows.filter(flow => flow.module === m.id)
  return `<div class="engineering module-layout">
    <aside class="module-outline">
      <a class="crumb" href="#modules">${icon('back', 16)} 工程模块目录</a>
      <small class="outline-progress">已完成 ${moduleCount()} / ${modules.length} 个模块</small>
      <select id="module-select" aria-label="切换研读模块">
        ${stages.map(([name], i) => `<optgroup label="${name}">
          ${modules.filter(item => item.stage === i).map(item => `<option value="${item.id}"
            ${item === m ? 'selected' : ''}>${item.title}</option>`).join('')}
        </optgroup>`).join('')}
      </select>
      <div class="outline-items">${moduleOutline(m)}</div>
    </aside>
    <article class="module-article panel" data-module="${m.id}">
      <div class="module-meta"><span>${stages[m.stage][0]} <i>/</i> ${pad(modules.indexOf(m) + 1)}</span>
        <span>${icon('clock', 16)} ${m.minutes} 分钟</span></div>
      <h1>${m.title}</h1><p class="lead">${m.lead}</p>
      ${learningContext('module/' + m.id)}
      <div class="feature-tags" aria-label="覆盖功能">${featureTags(m)}</div>
      <section class="flow-panel">
        <h2>跟着调用链读</h2>
        <div class="flow-steps" aria-label="选择调用步骤">${m.flow.map(([label], i) => `<button
          data-flow-step="${i}" aria-pressed="${i === 0}"><small>${pad(i + 1)}</small>${label}</button>`)
          .join('')}</div>
        <div id="flow-detail" aria-live="polite">${flowDetail(m, 0)}</div>
        <div class="refs">${related.map(flow => workflowLink(flow)).join('')}</div>
      </section>
      ${methodLinks(m)}
      ${m.sections.map(([title, ...paras]) => `<section class="module-text"><h2>${title}</h2>
        ${paras.map(para => `<p>${rich(para)}</p>`).join('')}</section>`).join('')}
      <h2>源码与参照资料</h2>
      <div class="source-file-links">${m.files.map(path => external(studyURL(path), esc(path))).join('')}</div>
      <h2>动手验证</h2>
      <div class="task">${rich(m.exercise.task)}
        ${m.demo ? `<a class="subtle" href="#lab/${m.demo}">${icon('lab')} 打开关联实验 ${icon('go', 16)}</a>` : ''}
        <a class="subtle" href="#lesson/${m.beginner}">${icon('book', 16)} 对应基础课 ${icon('go', 16)}</a>
      </div>
      ${codeBlock(m.exercise.command, '终端 · 项目根目录')}
      <details class="reveal"><summary>用这些证据验收</summary>
        <ul>${m.exercise.checks.map(text => `<li>${rich(text)}</li>`).join('')}</ul></details>
      <label class="notes">源码与验证笔记<textarea id="module-note" rows="3"
        placeholder="记录调用路径、测试证据或未解决的问题…">${esc(state.engineering.notes[m.id] || '')}</textarea></label>
      <h2>检验理解</h2>
      <div id="module-quiz">${moduleQuiz(m)}</div>
      <div class="module-footer" id="module-footer">${moduleFooter(m)}</div>
    </article>
  </div>`
}

function updateModule(button) {
  const id = button.closest('[data-module]').dataset.module
  const m = modules.find(item => item.id === id)
  const step = button.dataset.flowStep
  if (step !== undefined) {
    main.querySelectorAll('[data-flow-step]').forEach(b => b.setAttribute('aria-pressed', b === button))
    $('#flow-detail').innerHTML = flowDetail(m, Number(step))
  }
  const answer = button.dataset.moduleAnswer
  if (answer !== undefined) {
    state.engineering.answers[id] = Number(answer)
    save()
    $('#module-quiz').innerHTML = moduleQuiz(m)
    $('#module-footer').innerHTML = moduleFooter(m)
    $(`[data-module-answer="${answer}"]`).focus({ preventScroll: true })
  }
  if (button.hasAttribute('data-module-finish')) {
    const done = state.engineering.done
    state.engineering.done = done.includes(id) ? done.filter(key => key !== id) : [...done, id]
    save()
    $('.outline-items').innerHTML = moduleOutline(m)
    $('.outline-progress').textContent = `已完成 ${moduleCount()} / ${modules.length} 个模块`
    $('#module-footer').innerHTML = moduleFooter(m)
    $('[data-module-finish]').focus({ preventScroll: true })
  }
}

function engineeringIndex() {
  return `<div class="engineering extra-index">
    <h2>应用之外的仓库内容</h2>
    <div class="extra-grid">${extensionIndex.map(([title, description, files]) => `<details class="panel">
      <summary>${title}<small>${files.length} 个入口</small></summary>
      <p>${description}</p><div class="source-file-links">${files.map(([path, label]) =>
        external(studyURL(path), esc(label))).join('')}</div>
    </details>`).join('')}</div>
    <h2>说明与协议文档</h2><div class="extra-grid">${appendices.map(([name, paths]) => `<article class="panel">
      <h3>${name}</h3><div class="source-file-links">
        ${paths.map(path => external(studyURL(path), esc(path))).join('')}</div>
    </article>`).join('')}</div>
    <div class="refs">${protocolReading.map(([name, url]) => external(url, esc(name))).join('')}
      <a href="#features">功能索引 ${icon('go', 16)}</a>
      <a href="#source">上游课程源码摘录 ${icon('go', 16)}</a>
      <a href="#terms">术语表 ${icon('go', 16)}</a>
    </div>
  </div>`
}

function branchesPage() {
  const names = { foundation: '18 节基础课', architecture: '源码索引', 'module/entry': '入口与 F5',
    'module/loop': '运行循环', 'module/memory': '上下文管理', 'lab/sim': '循环模拟器' }
  return `<section class="engineering branch-page">
    ${pageHead('map', '分支与学习历史', '以 2026-12-24 的远端查询与本地提交为准，课程源码链接固定到 54f5506。')}
    <div class="branch-grid">
      <article class="panel">
        <h2>分支关系</h2>
        <div class="branch-track">
          <div><code>3a712af</code><strong>上游快照</strong><span>origin/main</span></div>
          <div><code>07df3dc</code><strong>第一版学习营</strong><span>本地 main / list</span></div>
          <div><code>9904e5a</code><strong>中文源码注释</strong></div>
          <div><code>e5a5160</code><strong>调试手册</strong></div>
          <div><code>54f5506</code><strong>运行时研读笔记</strong><span>study / origin/study</span></div>
        </div>
        <p>本地 <code>list</code> 从 <code>main</code> 创建，两者在历史快照中指向同一提交。GitHub 远端默认分支为
          <code>main</code>，可见的分支是 <code>main</code> 和 <code>study</code>。</p>
        ${external(studyRepo + '/compare/3a712af...54f5506', '对照上游快照与 study')}
      </article>
      <article class="panel">
        <h2>读注释时注意它出现的位置</h2>
        <p><code>9904e5a</code> 主要给代码补读法，Python 文件的语法树保持等价。
          <code>54f5506</code> 的 Python 改动是说明和排版，<code>run_turn</code> 的 docstring 也重新换行。</p>
        <p>同一提交还在 <code>prompt.md</code> 添加中文内容。运行时会加载这个文件并替换占位符，
          所以使用该模板创建的新会话会把这些文字发送给模型。</p>
        <p>读第一个请求时区分系统提示词、首条用户上下文和工具 schema。做性能对比时把提示词版本和初始长度记到实验条件里。</p>
        <div class="refs">${anchorLink('prompt')}${anchorLink('first')}
          <a href="#lab/agent">检视请求证据 ${icon('go', 16)}</a></div>
      </article>
    </div>
    <h2>study 上的四个学习里程碑</h2>
    <div class="commits">${studyCommits.map(([hash, date, title, detail, paths]) => `<article class="panel">
      <div>${external(studyRepo + '/commit/' + hash, hash)} <time datetime="${date}">${date}</time></div>
      <h3>${title}</h3><p>${detail}</p>
      <div class="refs">${paths.map(path => `<a href="${path}">${names[path.slice(1)]} ${icon('right', 13)}</a>`)
        .join('')}</div>
    </article>`).join('')}</div>
  </section>`
}
