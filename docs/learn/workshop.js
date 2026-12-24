'use strict'

const experiments = {
  agent: {
    title: '运行真实的智能体循环', summary: '模型由本机假服务扮演。观察程序实际执行的命令、文件和退出状态。',
    anchor: 'loop', module: 'loop',
    question: '把上限设为 1，再选非零退出。两次文件、运行状态和最终结果有什么不同？',
    cases: {
      ok: '写入文件', budget: '上限为 1', invalid: '参数错误', nonzero: '非零退出', timeout: '命令超时',
    },
    outcome: '从「模型请求」找 input，从「调用与结果」找 call_id。上限只阻止下一次请求，前一条命令可能已经生效。',
  },
  history: {
    title: '编辑历史与补齐工具对', summary: '调用真实的 load_transcript_if_edited 和 repair_tool_pairs。',
    anchor: 'edit', module: 'memory',
    question: '保留请求却移除工具结果时会怎样？试试坏 JSON，再比较结果。',
    cases: { edit: '缩短历史', invalid: '坏 JSON', orphan: '漏配对' },
    outcome: '最后一次工具调用和结果仍在。坏 JSON 留下说明；本实验在发现缺配对时显式调用恢复方法。',
  },
  window: {
    title: '计算上下文压缩阈值', summary: '将模型窗口、预留量、固定阈值交给真实计算函数。',
    anchor: 'threshold', module: 'memory',
    question: '先用默认值，随后把当前估算从 100,001 改为 100,000。',
    fields: [
      ['window', '模型窗口', 120000, 1024, 1000000], ['reserve', '预留量', 20000, 1, 1000000],
      ['fixed', '固定阈值（0 表示未配置）', 110000, 0, 1000000],
      ['estimate', '当前估算', 100001, 0, 1000000],
    ],
    outcome: '对照固定值与窗口扣预留后的值。这里计算阈值和是否超过，实际摘要还要检查开关、历史边界等条件。',
  },
  formats: {
    title: '转换 Provider 的工具历史', summary: '运行真实 convert，观察调用标识的往返与推理项去留。',
    anchor: 'convert', module: 'providers',
    question: '用相同的原始历史分别转为三种协议。对照结果条目的标识字段。',
    cases: { anthropic: 'Anthropic Messages', 'openai-chat': 'Chat Completions', 'openai-responses': 'Responses' },
    outcome: '看三种格式的工具请求怎样对应同一个结果。转换经过 Responses 形状，部分协议专属信息无法往返。',
  },
  drafts: {
    title: '重放 SQLite 草稿冲突', summary: '让真实 workbench_state.patch 接收两个客户端的补丁。',
    anchor: 'state', module: 'workbench',
    question: '先看两个客户端保存不同会话，再观察同一客户端的旧 seq 晚到。',
    cases: { merge: '不同会话合并', late: '乱序请求', delete: '删除后迟到写' },
    outcome: '每个标签显示一次数据库提交后的完整草稿字典。最后一轮比较较旧补丁是否改变了状态。',
  },
  truncate: {
    title: '用真实算法截取长输出', summary: '试算首尾字符、指向完整日志的省略提示和边界条件。',
    anchor: 'tool', module: 'shell',
    question: '将限制设为 5、4 和 0。预测每次保留的字符。',
    fields: [['text', '输入文本', 'abcdefghi'], ['limit', '保留字符数', 5, 0, 400]],
    outcome: '奇数时尾部多一个字符。限制为 0 或输入已够短时返回原文本。',
  },
}

function labDirectory() {
  return `<section class="engineering workshop-page">
    ${pageHead('lab', '实验室', '操作真实代码，或者先用模拟器观察一次模型调用的每一步。')}
    <div class="simulation-entry panel">
      <div><h2>循环模拟器</h2><p>逐步重放成功、参数校验失败和恢复。可以跳到任意步骤，比较单次轮数上限。</p></div>
      <a class="primary" href="#lab/sim">打开模拟器 ${icon('go')}</a>
    </div>
    <div class="experiment-index">
      ${Object.entries(experiments).map(([id, demo]) => `<a class="panel experiment-card" href="#lab/${id}">
        ${icon('terminal', 22)}<h3>${demo.title}</h3><p>${demo.summary}</p><span>打开实验 ${icon('go', 16)}</span>
      </a>`).join('')}
    </div>
  </section>`
}

function labField(field) {
  const [name, label, val, min, max] = field
  return `<label>${label}${typeof val === 'number' ?
    `<input required type="number" name="${name}" value="${val}" min="${min}" max="${max}">` :
    `<textarea name="${name}" maxlength="400" rows="3">${esc(val)}</textarea>`}</label>`
}

function experimentPage(id, picked) {
  const demo = experiments[id]
  return `<section class="engineering workshop-page">
    <a class="crumb" href="#lab">${icon('back', 16)} 实验室</a>
    ${pageHead('terminal', demo.title, demo.summary)}
    ${experimentPanel(id, picked)}
    <details class="reveal launch-help"><summary>在另一台机器运行本机实验</summary>${serviceHelp()}</details>
  </section>`
}

function experimentPanel(id, picked, current = '') {
  const demo = experiments[id]
  const ready = location.protocol === 'http:' || location.protocol === 'https:'
  return `<div class="experiment-grid">
      <aside class="panel experiment-input">
        ${current ? `<h3>${demo.title}</h3>` : '<h2>选择输入</h2>'}<p>${demo.question}</p>
        <form id="demo-run" data-demo="${id}" data-experiment-path="${current}">
          ${demo.cases ? `<label>场景<select name="case" id="demo-case">
            ${Object.entries(demo.cases).map(([key, name]) => `<option value="${key}"
              ${key === picked ? 'selected' : ''}>${name}</option>`).join('')}
          </select></label>` : demo.fields.map(labField).join('')}
          <button class="primary" ${ready ? '' : 'disabled'}>${icon('terminal', 18)} 运行实验</button>
          <div class="run-status" id="run-status" role="status">${ready ? '' : '运行 Python 实验需要启动本机服务。'}</div>
        </form>
        ${current ? '' : `<div class="refs">${anchorLink(demo.anchor)}
          <a href="#module/${demo.module}">阅读所在模块 ${icon('right', 14)}</a></div>`}
      </aside>
      <div class="panel evidence" id="evidence">
        <h2>执行结果</h2>
        ${ready ? `<p>运行后在这里检查状态和输出。${demo.outcome}</p>` : serviceHelp(current)}
      </div>
    </div>`
}

function serviceHelp(current = '') {
  return `<p>在仓库根目录启动学习站，再打开 <a href="http://127.0.0.1:18765/#${esc(current || 'lab')}">
    ${current ? '本机同一课' : '本机实验室'} ${icon('exit', 14)}</a>。
    使用 Python 3.10+。</p>${codeBlock('python3 docs/learn/serve.py --port 18765', '终端 · 项目根目录')}`
}

function showEvidence(container, result, scene = '', index = 0) {
  container.innerHTML = `<h2>执行结果</h2><div class="run-metrics">
    ${scene ? `<div><small>选定场景</small><strong>${esc(scene)}</strong></div>` : ''}
    ${result.metrics.map(([label, value]) => {
      const hint = label === 'status' && Object.hasOwn(runtimeStatus, value) ? runtimeStatus[value] : ''
      return `<div><small>${label === 'status' ? '运行状态' : esc(label)}</small><strong>${esc(value)}</strong>
        ${hint ? `<small>${hint}</small>` : ''}</div>`
    }).join('')}
    </div><div class="evidence-views" aria-label="查看结果内容">
    ${result.evidence.map(({ name }, i) => `<button data-evidence="${i}" aria-pressed="${i === index}">
      ${esc(name)}</button>`).join('')}</div>
    ${codeBlock(pretty(result.evidence[index].value), '实际运行结果')}`
  container.onclick = event => {
    const tab = event.target.closest('[data-evidence]')
    if (!tab) return
    showEvidence(container, result, scene, Number(tab.dataset.evidence))
    container.querySelector(`[data-evidence="${tab.dataset.evidence}"]`).focus({ preventScroll: true })
  }
}

function pretty(value) {
  return typeof value === 'string' ? value : JSON.stringify(value, null, 2)
}

async function runExperiment(form) {
  const status = form.querySelector('#run-status')
  const button = form.querySelector('button')
  const container = $('#evidence')
  const id = form.dataset.demo
  if (button.disabled) return
  const inputs = Object.fromEntries(new FormData(form))
  const scene = experiments[id]?.cases?.[inputs.case]
  for (const input of form.querySelectorAll('input[type="number"]')) inputs[input.name] = input.valueAsNumber
  button.disabled = true
  status.textContent = '正在运行…'
  container.setAttribute('aria-busy', 'true')
  container.innerHTML = '<h2>执行结果</h2><p>正在本机执行实验。</p>'
  const ctl = new AbortController()
  const timer = setTimeout(() => ctl.abort(), 17000)
  const now = performance.now()
  try {
    const res = await fetch('api/run', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ demo: id, ...inputs }), signal: ctl.signal,
    })
    if ([404, 405, 501].includes(res.status)) {
      container.innerHTML = serviceHelp(form.dataset.experimentPath)
      throw new Error('此地址提供静态课程。启用实验请使用本机学习服务。')
    }
    const result = await res.json()
    if (!res.ok) throw new Error(result.error || '实验请求失败。')
    showEvidence(container, result, scene)
    status.textContent = `已完成 · ${Math.round(performance.now() - now)} ms`
  } catch (error) {
    const message = error.name === 'AbortError' ? '等待超过 17 秒，请重试。' :
      error instanceof SyntaxError || error instanceof TypeError ? '无法连接实验服务。' : error.message
    status.textContent = message
    const errorText = container.querySelector('p')
    if (errorText && !container.querySelector('.block')) errorText.textContent = message
  } finally {
    clearTimeout(timer)
    button.disabled = false
    container.removeAttribute('aria-busy')
  }
}

function pickLab(param, back) {
  if (param === 'sim' || Object.hasOwn(scenarios, param)) return lab()
  return Object.hasOwn(experiments, param) ? experimentPage(param, back) : labDirectory()
}
