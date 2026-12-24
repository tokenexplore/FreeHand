'use strict'

function readingFor(id) {
  return readings.find(item => item.id === id) || readings[0]
}

function readingLink(id, label) {
  const item = readingFor(id)
  return `<a href="#deep/${item.id}">${esc(label || item.symbol)} ${icon('right', 14)}</a>`
}

function methodLinks(module) {
  const linked = readings.filter(item => item.module === module.id)
  return `<div class="method-links">
    <h2>精读这个模块的方法</h2>
    ${linked.map(item => `<a href="#deep/${item.id}">
      <span><strong>${item.title}</strong><code>${esc(item.symbol)}</code></span>
      <small>${item.blocks.length} 个代码块</small>${icon('right', 15)}
    </a>`).join('')}
  </div>`
}

function readingDirectory(item) {
  return `<aside class="reading-outline">
    <a class="crumb" href="#flows">${icon('back', 16)} 核心流程总览</a>
    <details class="reading-menu">
      <summary>方法索引 ${icon('list', 16)}</summary>
      <nav aria-label="源码方法">
        ${modules.map(m => `<section>
          <h2>${esc(m.title)}</h2>
          ${readings.filter(r => r.module === m.id).map(r => `<a href="#deep/${r.id}"
            ${item === r ? 'aria-current="page"' : ''}><code>${esc(r.symbol)}</code></a>`).join('')}
        </section>`).join('')}
      </nav>
    </details>
  </aside>`
}

function sourceExcerpt(item, blockNo) {
  const [first, last] = item.blocks[blockNo]
  const rows = readingCode[item.id][blockNo]
  const indent = Math.min(...rows.map(([, code]) => code.match(/^\s*/)[0].length))
  const url = studyURL(item.file) + `#L${first}-L${last}`
  return `<div class="source-excerpt">
    <header>
      ${external(url, esc(item.file.split('/').pop()) + ` · L${first}–${last}`)}
      <button type="button" data-copy>${icon('copy', 15)} 复制代码</button>
    </header>
    <pre tabindex="0"><code>${rows.map(([line, code]) =>
      `<span class="source-line" data-line="${line}"><span>${esc(code.slice(indent))}</span></span>`)
        .join('\n')}</code></pre>
  </div>`
}

function readingBlock(item, blockNo, inline = false) {
  const [,,title, behavior, design, observation] = item.blocks[blockNo]
  const heading = inline ? 'h4' : 'h2'
  return `<div class="block-title"><${heading}>${title}</${heading}>
    <span>代码块 ${blockNo + 1} / ${item.blocks.length}</span></div>
    <div class="code-study">
      ${sourceExcerpt(item, blockNo)}
      <dl class="block-explanation">
        <div><dt>这段做了什么</dt><dd>${rich(behavior)}</dd></div>
        <div><dt>为什么这样写</dt><dd>${rich(design)}</dd></div>
        <div><dt>怎么验证</dt><dd>${rich(observation)}</dd></div>
      </dl>
    </div>
    <div class="block-nav">
      <button class="secondary" data-reading-block="${blockNo - 1}" ${blockNo === 0 ? 'disabled' : ''}>
        ${icon('back', 16)} 上一个代码块</button>
      <button class="primary" data-reading-block="${blockNo + 1}"
        ${blockNo === item.blocks.length - 1 ? 'disabled' : ''}>下一个代码块 ${icon('go', 16)}</button>
    </div>`
}

function readingInspector(item, blockNo, inline = false) {
  return `<dl class="reading-contract">
      <div><dt>输入</dt><dd>${rich(item.input)}</dd></div>
      <div><dt>输出与副作用</dt><dd>${rich(item.output)}</dd></div>
      <div><dt>实现须保证</dt><dd>${rich(item.contract)}</dd></div>
    </dl>
    <div class="reading-tabs" aria-label="选择代码块">
      ${item.blocks.map(([,,name], i) => `<button type="button" data-reading-block="${i}"
        aria-pressed="${i === blockNo}"><small>${pad(i + 1)}</small>${name}</button>`).join('')}
    </div>
    <section class="reading-block" aria-live="polite">${readingBlock(item, blockNo, inline)}</section>`
}

function readingPage(id, block, flowId) {
  const item = readingFor(id)
  const flows = coreFlows.filter(flow => workflowIncludes(flow, item.id))
  const openedFrom = flows.find(flow => flow.id === flowId)
  const stage = buildSteps.find(step => step.id === openedFrom?.build) ||
    buildSteps.find(step => step.sources.includes(item.id)) || buildSteps.find(step => step.id === flows[0]?.build)
  const m = modules.find(mod => mod.id === item.module)
  const wanted = Number(block) - 1
  const blockNo = Number.isInteger(wanted) && wanted >= 0 && wanted < item.blocks.length ? wanted : 0
  const count = readings.reduce((sum, doc) => sum + doc.blocks.length, 0)
  return `<div class="engineering reading-layout">
    ${readingDirectory(item)}
    <article class="panel reading-article" data-reading="${item.id}" data-reading-flow="${openedFrom?.id || ''}">
      <div class="reading-meta"><a href="#module/${item.module}">${esc(m.title)} ${icon('right', 15)}</a>
        <small>${readings.length} 个方法与入口 · ${count} 个代码块</small></div>
      <h1>${item.title}</h1><p class="reading-symbol"><code>${esc(item.symbol)}</code>
        ${external(studyURL(item.file, item.line), '查看完整定义')}</p>
      ${readingWorkflow(item, openedFrom)}
      ${readingInspector(item, blockNo)}
      <p class="source-version"><code>${esc(item.file)}</code> · ${studyRevision.slice(0, 7)}。
        节选省略空行和整行注释，保留原行号和相对缩进。</p>
      <div class="refs">
        ${stage ? `<a href="#build/${stage.id}">复刻并验收 · ${stage.title} ${icon('go', 16)}</a>` : ''}
        ${flows.filter(flow => flow !== openedFrom).map(flow => workflowLink(flow)).join('')}
      </div>
    </article>
  </div>`
}

function updateReadingBlock(button) {
  const reader = button.closest('[data-reading]')
  const { reading, readingFlow } = reader.dataset
  const item = readingFor(reading)
  const index = Number(button.dataset.readingBlock)
  if (!item.blocks[index]) return
  reader.querySelectorAll('.reading-tabs button').forEach(tab =>
    tab.setAttribute('aria-pressed', Number(tab.dataset.readingBlock) === index))
  const inline = reader.hasAttribute('data-inline-reader')
  reader.querySelector('.reading-block').innerHTML = readingBlock(item, index, inline)
  if (!inline) {
    const suffix = readingFlow ? '/' + readingFlow : ''
    history.replaceState(null, '', `#deep/${item.id}/${index + 1}${suffix}`)
  }
  reader.querySelector(`.reading-tabs [data-reading-block="${index}"]`).focus({ preventScroll: true })
}

function rebuildDirectory() {
  return `<section class="engineering rebuild-directory">
    ${pageHead('terminal', '动手复刻 Freehand 的实现', '从建一个空目录开始。先写契约，再接一条执行路径，每步用独立验收判断做到哪里。')}
    <div class="rebuild-intro panel">
      <h2>准备一个空项目</h2>
      <p>在 macOS、Linux 或 WSL 中准备 Python 3.10+ 与 Bash。先下载验收脚本到空目录，再按接口实现对应文件。
        也可以从参考实现起步，
        删除一个方法重写后再跑验收。</p>
      <div class="refs"><button type="button" data-rebuild-file="checks.py">下载验收脚本 ${icon('copy', 15)}</button>
        <a href="#build/loop">开始第一步 ${icon('go', 16)}</a></div>
    </div>
    <ol class="build-plan">${buildSteps.map((step, i) => `<li><a class="panel" href="#build/${step.id}">
      <span class="build-index">${pad(i + 1)}</span>
      <span><strong>${step.title}</strong><small>${step.target}</small></span>
      ${icon('right', 17)}
    </a></li>`).join('')}</ol>
    <div class="task">练习实现包含本机命令闭环、可编辑历史、三种请求形状、可续读事件流、撤销基线、草稿修订
      和两个协议的教学对接。完整 Freehand 的真实服务连接、终端、桌面和评测适配按各步的深化说明与源码实现继续扩展。</div>
  </section>`
}

function rebuildCheck(step, current = '') {
  const ready = location.protocol === 'http:' || location.protocol === 'https:'
  return `<section class="rebuild-check panel">
    <form id="demo-run" data-demo="rebuild" data-experiment-path="${current}">
      <h2>运行参考验收</h2>
      <p>对照预期检查真实输出。写自己的实现时，可以把同一脚本放进你的目录验证。</p>
      <input type="hidden" name="case" value="${step.id}">
      <button class="primary" ${ready ? '' : 'disabled'}>${icon('terminal', 16)} 运行本步验收</button>
      <p id="run-status" role="status">${ready ? '' : '启动本机学习服务后可直接在浏览器验收。'}</p>
    </form>
    <div id="evidence" class="evidence">
      <h2>验收结果</h2>
      ${ready || !current ? '<p>运行后可查看本阶段的请求、状态与产生的证据。</p>' : serviceHelp(current)}
    </div>
  </section>`
}

function originalChecks(step) {
  return `<section class="original-checks">
    <h2>按原项目的行为继续实现</h2>
    <p>先在 Freehand 仓库根目录运行这些用例，读懂测试构造的输入和断言，再把同样的条件补进你的项目。</p>
    <ol class="implementation-tasks">${step.original.map(([name, why, file, filter]) => `<li>
      <h3>${name}</h3><p>${rich(why)}</p>
      ${codeBlock(`uv run pytest -q ${file} -k '${filter}'`, '在 Freehand 仓库根目录验证')}
      <p>${external(studyURL(file), file)}</p>
    </li>`).join('')}</ol>
  </section>`
}

function rebuildPage(id, fromFlow) {
  const step = buildSteps.find(item => item.id === id)
  if (!step) return rebuildDirectory()
  const i = buildSteps.indexOf(step)
  const next = buildSteps[i + 1]
  return `<div class="engineering reading-layout build-layout">
    <aside class="reading-outline">
      <a class="crumb" href="#build">${icon('back', 16)} 八步复刻</a>
      <details class="reading-menu"><summary>复刻步骤 ${icon('list', 16)}</summary>
        <nav aria-label="复刻步骤">${buildSteps.map((item, index) => `<a href="#build/${item.id}"
          ${item === step ? 'aria-current="step"' : ''}>${pad(index + 1)} · ${item.title}</a>`).join('')}</nav>
      </details>
    </aside>
    <article class="panel reading-article">
      <small>第 ${i + 1} 步 / 共 ${buildSteps.length} 步</small>
      <h1>${step.title}</h1><p class="lead">${step.target}</p>
      ${fromFlow && workflowFor(fromFlow)?.build === step.id ? returnToUnit(unitForFlow(fromFlow)) : ''}
      <h2>按这个顺序实现</h2>
      <ol class="implementation-tasks">${step.pieces.map(([name, explanation]) => `<li>
        <h3>${name}</h3><p>${rich(explanation)}</p></li>`).join('')}</ol>
      ${codeBlock(step.interface, '接口与约定')}
      <h2>查看真实工程对应的代码</h2><div class="refs">${step.sources.map(id => readingLink(id)).join('')}</div>
      <h2>沿完整流程核对实现</h2>
      <div class="refs">
        ${coreFlows.filter(flow => flow.build === step.id).map(flow => workflowLink(flow)).join('')}
      </div>
      <h2>验收标准</h2>
      <ul class="build-expect">${step.expected.map(expect => `<li>${expect}</li>`).join('')}</ul>
      ${codeBlock('python3 checks.py ' + step.id, '在你的练习目录运行')}
      ${rebuildCheck(step)}
      <h2>参考实现文件</h2>
      <p>把文件保存在同一目录，可从任意一步开始对照。完整示例需同时保存各步引用的 Python 文件。</p>
      <div class="rebuild-files">${step.files.map(file => `<details>
        <summary>${esc(file)}</summary>
        <button type="button" class="secondary" data-rebuild-file="${file}">下载 ${esc(file)}</button>
        ${codeBlock(rebuildFiles[file].join('\n'), file)}
      </details>`).join('')}</div>
      ${originalChecks(step)}
      <div class="module-footer">
        <a class="subtle" href="#build">${icon('back', 16)} 全部复刻步骤</a>
        ${next ? `<a class="primary" href="#build/${next.id}">下一步 · ${next.title} ${icon('go', 16)}</a>` : ''}
      </div>
    </article>
  </div>`
}

function downloadRebuildFile(file) {
  const lines = rebuildFiles[file]
  const url = URL.createObjectURL(new Blob([lines.join('\n')], { type: 'text/x-python' }))
  const a = document.createElement('a')
  a.href = url
  a.download = file
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
