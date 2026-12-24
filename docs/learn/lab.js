'use strict'

// A deterministic, browser-only trace. Shell strings here are display data.
const scenarios = { ok: '写入文件', bad: '参数错误', crash: '进程中断' }
const runtimeStatus = { done: '正常结束', stopped_max_turns: '达到轮数上限' }
let labStep = 0
let limit = 2
let scenario = 'ok'
let returnLesson = 4

function trace(mode, budget) {
  const bad = mode === 'bad'
  const crash = mode === 'crash'
  const events = []
  let state = { turn: 0, tools: 0, bash: 0, file: '未创建', status: '准备中' }
  function add(node, title, explanation, data, ref, patch = {}) {
    state = { ...state, ...patch }
    events.push({ node, title, explanation, data, ref, ...state })
  }
  add(0, '用户提交任务', '先预测文件在哪一步出现。现在只有需求，尚未向模型发送请求。',
    'user  →  在 hello.txt 写入 hello 并检查内容。', 'first')
  add(1, '组织第一次请求', '系统提示词、用户输入和工具说明将一起送给模型。这里用脚本代替真实服务。',
    'turn = 1\ntools = ["bash"]\ninput = [用户消息]', 'start', { turn: 1, status: '运行中' })
  const command = 'echo hello > hello.txt && cat hello.txt && ls'
  add(2, '模型返回工具调用', bad ? '模型给出了字符串类型的超时时间。你觉得 bash 会启动吗？' :
    '模型生成了一个结构化请求，还没有执行命令。后续用 call_id 将这次调用与对应结果配对。',
    JSON.stringify({ type: 'function_call', name: 'bash', call_id: 'call_bash_1',
      arguments: JSON.stringify(bad ? { command, timeout_s: 'soon' } : { command }) }, null, 2), 'reply')
  if (bad) {
    add(3, '参数校验失败', 'timeout_s 必须是数值。运行时拒绝错误参数，工具请求已计数，命令执行数仍为 0。',
      'timeout_s must be a number', 'execute', { tools: 1 })
  } else if (crash) {
    add(3, '进程中断', '模拟已保存调用、尚未记录结果的中断。这时无法从记录断定文件是否写入。',
      'function_call  →  ?\n最后一条记录没有配对结果', 'fault',
      { tools: 1, status: '中断', file: '未知' })
    add(6, '恢复时补齐调用', '重新启动时，运行时补上一条错误结果。这里不会擅自重放可能有副作用的命令。',
      'pair_calls(items, NO_RESULT)\n补齐 1 条缺失结果', 'repair', { status: '恢复中' })
  } else {
    add(3, '执行 bash 命令', '模拟命令先创建文件，再显示内容和目录。exit 0 表示命令成功，任务还没有最终回复。',
      '$ ' + command + '\nhello\nhello.txt\n[exit 0, 0.1s]', 'bash',
      { tools: 1, bash: 1, file: 'hello' })
  }
  const output = bad ? 'timeout_s must be a number' : crash ? '[harness] this tool call has no result…' :
    'hello\nhello.txt\n[exit 0, 0.1s]'
  add(4, '把结果写回上下文', '用同一个调用标识把结果放回历史。成功输出和错误信息都能成为下一次决策的依据。',
    JSON.stringify({ type: 'function_call_output', call_id: 'call_bash_1', output }, null, 2), 'execute')
  if (budget === 1 && !crash) {
    add(5, '本次运行到达轮数上限', '在请求下一轮前触发 max_turns。尝试设为 2，观察能否收到回复。',
      'turn - start_turn = 1\nmax_turns = 1\nreturn stopped_max_turns', 'start', { status: 'stopped_max_turns' })
    return events
  }
  add(1, '发出第二次请求', crash ? '恢复后是一次新的运行，单次预算重新计算，会话轮号继续累加。' :
    '预算允许继续。模型现在能看到上一次调用结果。若要排查反馈遗漏，可以检查测试里的 srv.requests[1]。',
    'turn = 2\ninput  ⊃  [用户消息, 调用, 调用结果]\noutput  =  ' + output,
    'loop', { turn: 2, status: '运行中' })
  add(2, '收到纯文字回复', '这是预设模型选择的一种回答。真实模型也可能继续调用工具，例如修正参数再试一次。',
    'calls = []\nreply = ' + (bad ? '参数有误，文件未创建。' : crash ?
      '执行结果缺失，尚不能确认文件状态。' : 'hello.txt written'), 'end')
  add(5, '本次循环结束', '完整文字回复且无工具调用，触发无界面模式的正常结束。done 描述循环状态，' +
    '判断用户目标是否达成还要检查文件。', 'status = done\nlog/result.md  ←  最终摘要', 'status', { status: 'done' })
  return events
}

function simulationPanel(inCourse = false) {
  const steps = trace(scenario, limit)
  const current = steps[labStep]
  const last = labStep === steps.length - 1
  const nodes = ['任务', '请求模型', '响应', '工具', '历史', '停止', '修复']
  const counts = [
    ['模型请求', current.turn], ['工具请求', current.tools], ['bash 执行', current.bash],
    ['hello.txt', current.file], ['运行状态', current.status],
  ]
  return `<div class="lab panel" ${inCourse ? 'data-course-simulation' : ''}>
      <div class="toolbar">
        <div class="modes">${Object.entries(scenarios).map(([key, name]) => `<button data-mode="${key}"
          aria-pressed="${scenario === key}">${name}</button>`).join('')}</div>
        <label>轮数上限 <code>max_turns</code> <select id="budget" aria-label="单次运行最大轮数">
          ${[1, 2].map(n => `<option ${n === limit ? 'selected' : ''}>${n}</option>`).join('')}
        </select></label>
      </div>
      <div class="flow">${steps.map((step, i) =>
        `<button data-jump="${i}" aria-label="第 ${i + 1} 步 · ${step.title}" title="${step.title}"
          aria-current="${labStep === i ? 'step' : 'false'}"
          class="${labStep === i ? 'active' : ''}">${nodes[step.node]}</button>`).join('')}</div>
      <div class="stats">${counts.map(([key, value]) =>
        `<div>${key}<strong>${value}</strong>
          ${key === '运行状态' && Object.hasOwn(runtimeStatus, value) ? `<small>${runtimeStatus[value]}</small>` : ''}
        </div>`).join('')}</div>
      <div class="frame" aria-live="polite">
        <div><small>第 ${labStep + 1} 步 / 共 ${steps.length} 步</small>
          <h2>${current.title}</h2><p>${current.explanation}</p>
          ${inCourse ? `<button class="secondary" data-unit-section="unit-implementation">${icon('code')}
            在本课查看源码</button>` :
            `<a href="#source/${current.ref}">${icon('code')} ${sources[current.ref][0]} ${icon('go', 16)}</a>`}
        </div>
        <pre><code>${esc(current.data)}</code></pre>
      </div>
      <div class="lab-controls">
        <button data-step="reset">${icon('reset')} 重置</button>
        <button data-step="prev" ${labStep ? '' : 'disabled'}>上一步</button>
        <button class="primary" data-step="${last ? 'reset' : 'next'}">
          ${last ? '再来一次' : '下一步'} ${icon('go')}</button>
      </div>
    </div>`
}

function lab() {
  return `<section class="page">
    <a class="crumb" href="#lab">${icon('back', 16)} 全部实验</a>
    ${pageHead('lab', '循环模拟器', '用浏览器里的模拟数据练习。先猜文件在哪一步出现，再按「下一步」验证。')}
    ${simulationPanel()}
    <div class="task"><b>试试看</b>　先把 max_turns 改为 1，再分别运行「写入文件」和「进程中断」。
      比较恢复后的轮次。修改场景或上限会重置演示，计数器只统计已记录的事件。</div>
    <div class="refs">
      <a href="#lab/agent">${icon('terminal')} 对照真实运行</a>
      ${returnLesson ? `<a href="#lesson/${returnLesson}">${icon('book')}
        ${lessons[returnLesson - 1].title} ${icon('go')}</a>` :
        `<a href="#flows/tool">${icon('book')} 回到闭环课程 ${icon('go')}</a>`}
    </div>
  </section>`
}

function updateLab(button) {
  const panel = button.closest('.lab')
  if (button.id === 'budget') limit = Number(button.value)
  if (button.dataset.mode) scenario = button.dataset.mode
  const action = button.dataset.step
  labStep = action === 'next' ? labStep + 1 : action === 'prev' ? labStep - 1 : Number(button.dataset.jump || 0)
  const focused = button.dataset.jump ? `[data-jump="${labStep}"]` :
    button.id ? '#' + button.id : button.dataset.mode ?
    `[data-mode="${scenario}"]` : action === 'prev' && labStep ? '[data-step="prev"]' : '.lab-controls .primary'
  const parent = panel.parentElement
  panel.outerHTML = simulationPanel(panel.hasAttribute('data-course-simulation'))
  parent.querySelector('.lab').querySelector(focused).focus({ preventScroll: true })
}

function memoryPractice() {
  const items = [
    'user · 保留 hello.txt，并验证内容',
    '调用 A · 读取目录',
    '结果 A · 很长的文件列表',
    '调用 B · 读取 hello.txt',
    '结果 B · hello',
  ]
  return `<div class="practice" id="memory">
    <h3>试着精简一次历史</h3>
    <p>取消勾选两项，去掉过时的目录信息，保留用户要求和验证证据。当前轮的两条新记录会自动追加。</p>
    ${items.map((s, i) => `<label>
      <input type="checkbox" data-item="${i}" checked>${s}</label>`).join('')}
    <output aria-live="polite">5 条旧记录 + 2 条新记录 = 7 条。试着先移除目录列表。</output>
  </div>`
}

function checkMemory() {
  const kept = [...document.querySelectorAll('[data-item]')].map(item => item.checked)
  const count = kept.filter(Boolean).length
  let info
  if (kept[1] !== kept[2] || kept[3] !== kept[4]) info = '调用与结果不配对，服务商可能拒收。请按标识成对处理。'
  else if (!kept[0]) info = '丢失用户约束，模型下一步可能忘记目标。'
  else if (!kept[3]) info = '缺少 B 的验证证据，需要再读一次文件。'
  else if (kept[1]) info = '还有不相关的目录列表，可以移除整组 A。'
  else info = '精简成功！配对完整，目标与证据都还在。'
  $('#memory output').textContent = `${count} 条旧记录 + 2 条新记录 = ${count + 2} 条。${info}`
}

function cutPractice() {
  return `<form class="practice" id="cut">
    <h3>先预测保留的尾部</h3>
    <p>用 abcdefghi 作为输入，改变长度限制，填入预计保留的全部尾部字符。这里用相同的计算规则模拟 Python。</p>
    <label>limit
      <select id="length">${[3, 4, 5, 6, 7, 8].map(n =>
        `<option ${n === 7 ? 'selected' : ''}>${n}</option>`).join('')}</select>
    </label>
    <label>尾部 <input type="text" required maxlength="9" placeholder="输入字母" autocomplete="off"></label>
    <button class="primary">检查预测</button>
    <output aria-live="polite">试一试奇数和偶数的差别。</output>
  </form>`
}

function checkCut() {
  const n = Number($('#length').value)
  const text = 'abcdefghi'
  const head = Math.floor(n / 2)
  const tail = text.slice(head - n)
  const result = $('#cut input').value.trim() === tail ? '预测正确！' : '再算一下。'
  $('#cut output').textContent = result + `头部保留 ${head} 个字符，尾部保留 ${n - head} 个。
    ${text.slice(0, head)} …[省略 ${text.length - n} 个字符]… ${tail}`
}
