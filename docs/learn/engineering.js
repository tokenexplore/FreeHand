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

function engineerHome() {
  const { last, done } = state.engineering
  const active = modules.find(m => m.id === last && !done.includes(m.id)) ||
    modules.find(m => !done.includes(m.id)) || modules[0]
  const started = Boolean(last || done.length)
  const duration = Math.round(modules.reduce((sum, mod) => sum + mod.minutes, 0) / 60)
  return `<section class="engineering">
    <div class="engineer-hero">
      <div class="engineer-head">
        <a class="study-version" href="#branches">FREEHAND STUDY <span>${studyRevision.slice(0, 7)}</span></a>
        <h1>从一次请求<br>读懂 Freehand</h1>
        <p>沿 Git 提交、Python 源码和真实运行证据研读 Agent Harness。<br class="desktop-break">
          从工具闭环一路走到可复现的开源贡献。</p>
        <div class="hero-actions">
          <a class="primary" href="#module/${active.id}">${started ? '继续研读' : '开始研读'} ${icon('go')}</a>
          <a class="secondary" href="#lab">${icon('lab')} 运行实验</a>
        </div>
      </div>
    </div>
    <div class="quick-links">
      <a href="#foundation"><span>基础课程</span><small>原有 18 课和学习记录</small>${icon('right', 16)}</a>
      <a href="#features"><span>功能索引</span><small>从功能查入口与实践</small>${icon('right', 16)}</a>
      <a href="#branches"><span>分支与提交</span><small>从初版、注释到调试笔记</small>${icon('right', 16)}</a>
    </div>
    <div class="study-heading">
      <div><h2>工程研读路线</h2><p>${modules.length} 个模块 · 约 ${duration} 小时 · 每个模块都有源码链和实践</p></div>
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
    <div><p>${rich(explanation)}</p>${anchorLink(anchor)}</div>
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
  const next = modules[modules.indexOf(m) + 1]
  return `<button type="button" data-module-finish class="${done ? 'secondary' : 'primary'}"
      ${done || state.engineering.answers[m.id] === m.quiz[2] ? '' : 'disabled'}>
      ${icon('check')}${done ? '已完成 · 撤销' : '标记完成'}</button>
    <a class="subtle" href="#${next ? 'module/' + next.id : 'home'}">
      ${next ? next.title : '返回研读路线'} ${icon('go', 16)}</a>`
}

function modulePage(m) {
  state.engineering.last = m.id
  save()
  return `<div class="engineering module-layout">
    <aside class="module-outline">
      <a class="crumb" href="#home">${icon('back', 16)} 研读路线</a>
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
      <div class="feature-tags" aria-label="覆盖功能">${featureTags(m)}</div>
      <section class="flow-panel">
        <h2>跟着调用链读</h2>
        <div class="flow-steps" aria-label="选择调用步骤">${m.flow.map(([label], i) => `<button
          data-flow-step="${i}" aria-pressed="${i === 0}"><small>${pad(i + 1)}</small>${label}</button>`)
          .join('')}</div>
        <div id="flow-detail" aria-live="polite">${flowDetail(m, 0)}</div>
      </section>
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
