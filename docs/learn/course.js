'use strict'

const repo = 'https://github.com/microsoft/FreeHand'
const revision = '3a712af82a5a0f3f7097563b7dceae0489e2ed9e'
const chapters = [
  '认识智能体运行框架', '拆解核心循环', '管理上下文', '连接模型与界面', '编写与验证测试', '参与开源贡献',
]
const runtime = 'src/freehand/runtime/agent.py'
const tests = 'tests/test_runtime.py'
const python = 'src/freehand/'
const ghDocs = 'https://docs.github.com/zh/pull-requests/collaborating-with-pull-requests/'
const links = {
  agents: ['Anthropic · 工作流与智能体', 'https://www.anthropic.com/engineering/building-effective-agents'],
  uv: ['uv 官方安装指南', 'https://docs.astral.sh/uv/getting-started/installation/'],
  pytest: ['pytest · 选择与运行测试', 'https://docs.pytest.org/en/stable/how-to/usage.html'],
  mcp: ['MCP 官方架构图', 'https://modelcontextprotocol.io/docs/learn/architecture'],
  github: ['GitHub · 从 Fork 发起 PR', ghDocs + 'proposing-changes-to-your-work-with-pull-requests/' +
    'creating-a-pull-request-from-a-fork'],
  issues: ['上游 Issues', repo + '/issues'],
  cla: ['Microsoft CLA', 'https://cla.opensource.microsoft.com/'],
}

// Ordered by the path a new contributor might follow, with ranges pinned to the course revision.
const sources = {
  design: ['设计动机与实验结果', 'README.zh-CN.md', '对照理念、结果两节。先确认比较的是哪组模型。'],
  rules: ['项目约定', 'AGENTS.md', '从 Commands 找验证命令，从 Rules 判断改动范围。'],
  prompt: ['系统提示词', python + 'prompt.md', '找出工具名、可以编辑的文件、结束条件。'],
  first: ['context_block', python + 'session.py', '首条消息中的环境、指令、技能与 MCP 信息。', 1060],
  start: ['Agent.run_turn', runtime, '从循环顶部沿着预算检查、历史加载读到 call_model。', 1811, 1852],
  reply: ['处理模型响应', runtime, 'digest 拆出新增条目、工具调用、文本。留意空回复。', 1927, 1954],
  execute: ['工具分派与结果配对', runtime, '检查参数，执行命令，用 call_id 连接请求和结果。', 1955, 1981],
  bash: ['Agent.tool_bash', runtime, '跟踪输出文件、超时、退出码与回传给模型的文本。', 1533, 1613],
  cut: ['truncate_middle', runtime, '计算超出长度时保留的首尾字符数。', 549, 556],
  end: ['保存与结束判断', runtime, '检查工具调用与 incomplete，决定是否再请求一次。', 1985, 1994],
  status: ['status_line 与 finish', runtime, '区分上下文大小、累计用量、会话状态与结果文件。', 1703, 1720],
  files: ['会话目录', runtime, '分清 transcript.json、journal.jsonl、meta.json 的读者。', 2, 19],
  edit: ['load_transcript_if_edited', runtime, '比较哈希，校验 items，用 tail 保留新结果。', 1029, 1057],
  repair: ['repair_tool_pairs', runtime, '中断后将缺少结果的调用补上错误结果。', 983, 992],
  revert: ['上下文恢复路径', runtime, '区分溢出、编辑被拒和调用不配对。', 1857, 1876],
  providers: ['Provider 接口', python + 'runtime/providers.py', '从文件开头读 send、digest、tool_result 的契约。', 1, 21],
  switcher: ['跨 API 切换', runtime, '会话切换时刷新 provider，并记录格式转换。', 943, 971],
  cli: ['命令行入口', python + 'cli.py', '从 main 查找子命令与无界面运行的入口。'],
  ui: ['终端交互', python + 'ui.py', '沿着提交、显示和恢复会话读，区分输入区与运行时。'],
  control: ['Controller', python + 'control.py', '由程序驱动会话，关注 history 和事件。'],
  server: ['本地 Web 服务', python + 'server.py', '静态资源、JSON API、事件流与访问边界。', 1, 14],
  web: ['浏览器界面', 'docs/web-ui.md', '对照立即引导、排队和停止的交互。'],
  desktop: ['桌面外壳', 'desktop/README.md', 'Electron 构建和应用启动路径。'],
  client: ['MCP 客户端', python + 'mcp.py', '对照 tools 与 call 两种命令，区分发现和调用。'],
  acp: ['编辑器接入', 'docs/acp.md', '通过标准输入输出交换 JSON-RPC 消息。'],
  usage: ['命令速查', 'docs/usage.md', '找 -p、-c、doctor 和 mcp 的用法。'],
  config: ['配置与压缩', 'docs/config.md', '读 Optional context compaction，试算触发阈值。'],
  safety: ['权限与信任', 'docs/security.md', '重点看环境变量、可信目录、快照和会话文件。'],
  isolate: ['容器运行指南', 'docs/container.md', '准备真实运行前，检查挂载范围和凭据。'],
  fake: ['FakeResponses', 'tests/fakes.py', '脚本定义服务端下一步会返回的响应。', 69],
  loop: ['主循环集成测试', tests, '把第二个请求与文件系统、最终计数器对照。', 48, 79],
  limit: ['轮数上限测试', tests, '比较每次提交的预算与会话总轮数。', 81, 118],
  setup: ['首个请求的测试', tests, '核对提示词占位符与 tools 数组。', 120, 136],
  history: ['改写历史测试', tests, '检查第 4 次请求保留和移除了哪些条目。', 221, 269],
  timeout: ['命令超时测试', tests, '看超时如何出现在模型收到的输出里。', 393, 401],
  fault: ['工具错误与恢复测试', tests, '对照普通异常、参数错误和进程中断。', 420, 455],
  bench: ['基准测试设置', 'docs/benchmarks.md', '哪些设置被固定？逐项思考原因。'],
  harbor: ['Harbor 适配器', python + 'integrations/harbor.py', '分清主机和任务容器的职责。', 1, 9],
  guide: ['贡献指南', 'CONTRIBUTING.md', '确认要不要先提 Issue，以及测试和披露要求。'],
  ci: ['CI 检查与排错', 'docs/ci.md', '区分 core、browser 和最终 CI result。'],
  pr: ['PR 模板', '.github/pull_request_template.md', '核对改动、可视化证据、自测与 AI 披露。'],
  security: ['私密报告安全问题', 'SECURITY.md', '按项目要求报告，避免在公开 Issue 中披露细节。'],
}

const runTest = selector => 'uv run pytest -q tests/test_runtime.py -k ' + selector
const lint = 'uv run pyflakes src tests .github/scripts'
const loopTest = runTest('loop_runs_bash_then_finishes')
const env = `git status --short
uv --version
uv sync --locked --extra dev
uv run freehand --version
${loopTest}`
const exercise = `from fakes import load_runtime


def test_truncate_odd_limit(tmp_path):
    agent = load_runtime(tmp_path / "s")
    result = agent.truncate_middle("abcdefghi", 5, None)
    assert result.startswith("ab")
    assert result.endswith("ghi")
    assert "4 chars truncated" in result`

const lessons = [
  {
    title: '什么是智能体运行框架？', minutes: 6,
    lead: '让模型把 hello 写进文件。它能写出命令，可谁会在电脑上执行？',
    sections: [
      ['先分清三个角色',
        '模型收到消息，生成文字，或者发来一份带工具名和参数的请求。这种请求叫工具调用（Tool call）。' +
        '环境是命令真正运行的地方，里面有文件、进程和权限。',
        '中间负责组织输入、执行工具、把结果送回模型的程序，叫智能体运行框架（Agent Harness）。' +
        '模型根据结果继续行动，连同框架和工具一起组成智能体（Agent）。'],
      ['用一个文件看清分工',
        '用户说“把 hello 写入 hello.txt”。模型选择 |bash|（一种命令解释器），给出参数 |echo hello > hello.txt|。' +
        'Freehand 接到请求后检查参数，在工作目录启动命令，取得输出和退出码。',
        '下一次请求带上执行结果，模型才能据此回答。假如它只在文字里贴了命令，框架就没有收到工具调用，' +
        '文件也不会凭空出现。验证任务时要找文件内容等独立证据。'],
    ],
    refs: ['prompt', 'loop', 'agents'], lab: 'ok',
    task: '直接打开循环模拟器。先猜文件何时出现，再按「下一步」，分别找到工具调用、执行输出和最终回复。',
    expect: '出现 2 次模型请求、1 次 bash 调用。第二次请求才带有命令的结果。',
    quiz: ['模型回复中只有一段命令示例，没有工具调用。谁创建了文件？',
      ['模型已写入', '没有发生写入', '浏览器会自动写入'], 1, '只有结构化调用进入执行分支。普通文字按回复处理。'],
  },
  {
    title: 'Freehand 的设计取舍', minutes: 7,
    lead: '只提供一个 bash 工具，怎样完成搜索、改文件和跑测试？',
    sections: [
      ['把行动选择交给模型',
        '常见工作流预先写好“搜索 → 编辑 → 测试”。Freehand 允许模型决定顺序。读文件可以用 |cat|，' +
        '检索可以用 |git grep|，验证可以用 |pytest|。它们都通过一个 shell 入口执行，实际可用命令取决于环境。',
        '工具描述少，初始上下文更短。代价是模型得自己选命令、判断输出、管理历史。' +
        '项目 README 在不同能力的模型上观察到不同结果，比较方案时要固定任务和模型。'],
      ['面向使用者的能力',
        '交互界面仍提供查看进度、恢复会话、撤销和导出。' +
        '判断一个功能的影响时，先问它改变了人看到的界面，还是改变了下一次模型请求。',
        '真实 Freehand 没有内置沙箱或逐条审批。命令继承你的权限，可能接触网络和环境变量。' +
        '陌生项目请用隔离的容器或虚拟机，控制挂载和凭据。本课程无需登录或真实模型。'],
    ],
    refs: ['design', 'guide', 'safety', 'isolate'],
    task: '尝试给三个提议分类。① 界面显示耗时。② 每轮强制模型列计划。③ 改写工具描述。',
    expect: '① 服务使用者。② 替模型安排策略，超出项目范围。③ 影响模型输入，需要先讨论并提供基准证据。',
    quiz: ['哪项最符合本项目的设计规则？',
      ['新增强制规划步骤', '每轮自动添加行动建议', '让用户复制已有输出'], 2, '复制已有输出只改变人的操作方式。'],
  },
  {
    title: '搭建本地开发环境', minutes: 10,
    lead: '在自己的终端完成第一次离线测试。准备环境时可能需要联网下载依赖，测试本身不调用真实模型。',
    sections: [
      ['定位项目根目录',
        '推荐 macOS、Linux 或 WSL2。准备 Git 和 uv（Python 项目管理器，安装指南见下方）。' +
        '已有仓库时，用终端进入同时包含 |pyproject.toml|、|src| 和 |tests| 的目录。' +
        '若还没有，先在 GitHub 上 Fork 项目，再用 |git clone 你的副本地址| 下载，执行 |cd FreeHand|。',
        '只运行你信任的副本。开发包要求 Python 3.10+。uv 用锁文件选择依赖，创建 |.venv|，' +
        '|--extra dev| 会安装 pytest 和 pyflakes。|uv run| 在项目环境里执行后面的命令。'],
      ['如何读测试输出',
        '|pytest| 会查找测试，|-q| 减少输出，|-k| 按名字筛选。' +
        '|passed| 表示选中的用例通过，|deselected| 是被筛掉的。看到连接到 127.0.0.1 的代码时，' +
        '留意它是测试自己启动的本地模型替身。',
        '若提示找不到 uv，按安装指南设置 PATH 并重开终端。找不到 pyproject.toml 时先检查 |pwd|。' +
        '若本机策略禁止监听回环地址，先用 |-k truncate_middle| 检查不需要端口的用例。'],
    ],
    refs: ['uv', 'rules', 'loop', 'pytest'], command: env,
    task: '在可信仓库根目录逐行运行。第一条只检查改动，若有未保存的工作，先留好自己的副本。',
    expect: '版本在课程快照中为 0.1.5。最后应有 1 passed，测试里的 hello.txt 只写在临时工作目录。',
    quiz: ['为什么成功运行这条测试不需要付费模型账号？',
      ['FakeResponses 在本地按脚本回复', 'pytest 跳过了所有请求', '模型权重装在了 .venv'], 0,
      '模型响应有脚本控制，HTTP 交互、主循环和文件操作仍然真实发生。'],
  },
  {
    title: '追踪一次智能体循环', minutes: 9,
    lead: '从 run_turn 的 while True 开始，找出一次任务为什么可以访问模型多次。',
    sections: [
      ['一次提交里可以有多轮请求',
        '智能体循环（Agent Loop）会根据上一次工具结果继续请求模型。|Agent.run_turn| 记录起始轮次，检查费用与取消信号。' +
        '读取可能被编辑的历史，' +
        '合并等待中的消息，再递增 |turn|。准备好上下文后，|call_model()| 请求模型。',
        '服务商适配器用 |digest| 返回三个值。|new_items| 加到历史，|calls| 交给工具执行，' +
        '|reply| 是回复文字。同一轮可能同时有文字和调用，不能只看有没有文字。'],
      ['从回复回到输入',
        '循环依次处理调用，把结果追加到 |self.items|，同步改过的历史、提示和状态行，' +
        '然后保存历史和计数。如果还有调用，就带着更新后的记录回到循环顶部。',
        '这就是常说的观察、行动、再观察。调试时不用猜模型内部推理，可以直接看请求内容、命令、结果和下一步动作。'],
    ],
    refs: ['start', 'reply', 'execute', 'end', 'loop'], lab: 'ok', command: loopTest,
    task: '读主循环集成测试的 srv.requests[1]，再在实验室找到相应一步。Python 列表从 0 开始编号。',
    expect: '第二次 input 含首轮行动及反馈。测试还确认了本地保存的部分 id 不会随请求原样发回。',
    quiz: ['一轮回复同时有“我来检查”和一个 bash 调用，接下来做什么？',
      ['把这句话当最终答案', '处理调用并写回结果', '丢掉这条回复'], 1, '结束判断需要检查 calls 是否为空。'],
  },
  {
    title: 'bash 工具如何执行', minutes: 9,
    lead: '从一个带参数的请求，跟到模型下一次能读到的退出码。',
    sections: [
      ['调用和执行要分开数',
        '循环解析 |arguments| 中的 JSON，校验工具名和参数。|timeout_s| 应为数值。' +
        '参数错误也能形成一条错误结果，因此 |tool_calls| 和真正执行的 |bash_calls| 可能不同。',
        '同一轮可以返回多个调用，运行时按顺序执行。每条结果经 |provider.tool_result| 带上对应的 |call_id|。' +
        '这能区分两条输出相同的命令。'],
      ['读懂输出末尾',
        '正常运行时末尾类似 |[exit 0, 0.1s]|，0 通常表示命令成功。超时会得到超时标记。' +
        '即使进程退出码为 0，仍需验证输出符合用户目标。',
        '完整输出保留在会话的 |log/outputs/|。长结果经 |truncate_middle| 保留首尾并提示省略量和文件路径。' +
        '调试长日志时，缺失的关键行可能在文件中间。'],
    ],
    refs: ['execute', 'bash', 'cut', 'timeout'], lab: 'bad', command: runTest('bash_timeout_kills_process_group'),
    task: '在实验室切换到「参数错误」。比较工具请求数与 bash 执行数。再运行超时测试，判断命令是否启动。',
    expect: '错误参数在启动前被拦下。超时用例已经开始执行，约 1 秒后得到 killed 标记。',
    quiz: ['模型连续发出两次 bash 请求，靠什么把结果分给对应调用？',
      ['显示文字', '退出码', 'call_id'], 2, '即使两条命令都返回 exit 0，调用标识也可以区分它们。'],
  },
  {
    title: '循环何时停止？', minutes: 8,
    lead: '一次命令成功和一次任务正常结束，是两个分别判断的事件。',
    sections: [
      ['模型的结束信号',
        '在正常完成的响应里，有有效文字且无工具调用就结束。无界面运行返回 |done|，' +
        '交互提交返回 |replied| 后会话可以继续。输出被截断（|incomplete|）时即使没有调用，也会继续请求。',
        '连续三次完整响应都没有文字和调用时，运行时报告错误。工具普通异常会转为结果给模型处理，' +
        '而取消信号会继续向外传递。'],
      ['预算与恢复',
        '|max_turns| 用当前累计轮数减去本次起始轮数。每次新提交有自己的轮数预算。' +
        '|max_cost_usd| 对照累计费用检查，达到上限会返回 |stopped_max_cost|。',
        '因此一个刚刚写好文件的任务，可能在再次请求模型之前被预算拦住。' +
        '排查时先看 |meta.json| 的 status 和日志，再判断能否安全地继续。'],
    ],
    refs: ['start', 'end', 'limit', 'status'], lab: 'ok', command: runTest('max_turns_limits_each_headless_run'),
    task: '实验室中将 max_turns 改为 1，运行到末尾。再设为 2，比较两次的文件状态和退出状态。',
    expect: '两次文件都已写入。上限为 1 时停在 stopped_max_turns，上限为 2 时能够返回 done。',
    quiz: ['回复只有半句且状态是 incomplete，没有调用，预算充足。会怎样？',
      ['继续请求模型', '视为已完成', '重新执行上一条命令'], 0, '截断并非模型主动结束的信号。'],
  },
  {
    title: '第一条消息里有什么？', minutes: 6,
    lead: '从空白会话到第一次请求，模型已经拿到了哪些信息？',
    sections: [
      ['分开读两种输入',
        '|prompt.md| 说明运行机制。启动时填入当前会话的历史路径和服务商对应的图像格式。' +
        '|session.context_block| 则为首条用户消息补充工作环境、可用指令等信息。',
        '在可信目录中，项目的 AGENTS.md 和技能信息可以随首条消息进入上下文。' +
        '若目录未获信任，项目级说明会被排除。模型仍可能主动读取文件，因此信任开关不能代替隔离。'],
      ['上下文也有成本',
        '上下文是本次请求可见的信息。模型按 token（文本等输入被切分后的计量单位）处理，' +
        '窗口有容量上限。重复发送无关的长日志会占用容量，可能增加费用。',
        '状态行报告当前上下文大小、累计输入、其中缓存命中的部分、累计输出和耗时等。' +
        '输入已含缓存部分，不要重复相加。价格未知时可能看不到金额。'],
    ],
    refs: ['first', 'prompt', 'setup', 'status'], command: runTest('prompt_names_the_real_transcript_path'),
    task: '对照测试里的 instructions 和 tools。检查历史路径占位符是否已被替换，数一下工具名称。',
    expect: '发送的是实际 transcript.json 路径。模型工具列表只有 bash，结束无需 finish 工具。',
    quiz: ['状态行显示 total in 1000 (cached 900)，总输入是多少？',
      ['1900', '100', '1000'], 2, '其中 900 是缓存输入，另外 100 是非缓存输入。'],
  },
  {
    title: '读写会话历史', minutes: 10, practice: memoryPractice,
    lead: '如果模型想丢掉一段冗长的中间过程，怎样留下刚刚得到的新结果？',
    sections: [
      ['分清工作历史和日志',
        '会话目录中的 |transcript.json| 保存可编辑的请求历史。|log/journal.jsonl| 按行记录事件，' +
        '|.state/meta.json| 保存计数和状态。更改历史不会删除磁盘日志，也不能撤回已发出的数据。',
        '以 Responses 为例，历史里有 user 消息、function_call 和 function_call_output 等条目。' +
        '删除旧调用时应连同配对结果一起处理，保留用户约束、文件位置和验证结论。'],
      ['轮中编辑为何没有吞掉新结果',
        '运行时比较文件哈希。发现改动后，先提取上次保存之后新追加的 |tail|，校验磁盘里的 items，' +
        '再用 |self.items = items + tail| 组合。这样，执行改写命令本身的调用和结果仍然存在。',
        '例如磁盘原有 8 条，运行时追加了 2 条。模型把旧 8 条浓缩为 3 条。' +
        '在追加提示与状态行之前，合并后为 5 条。'],
    ],
    refs: ['files', 'edit', 'history'], command: runTest('context_suffix_edit_preserves_prefix'),
    task: '只读测试中的第 4 个请求。比较 call_bash_2 和 call_bash_3 的去留，无需编辑真实会话。',
    expect: '第二阶段细节被摘要代替。第三次调用的结果还在，且每个调用都有结果。完整第二次输出仍在 log/outputs。',
    quiz: ['磁盘上的 12 条历史改为 4 条，saved_len 之后追加了 3 条。合并时得到几条？',
      ['7', '4', '15'], 0, '新历史 4 条加上运行时尚未写入的 3 条。'],
  },
  {
    title: '压缩、回退与中断恢复', minutes: 10,
    lead: '历史不合法、窗口装不下、命令中途崩溃，三种问题需要不同的处理。',
    sections: [
      ['先看历史是否能交给模型',
        '损坏的 JSON 会触发提示并沿用之前的内存历史。若文件能解析，但服务商因编辑后结构不合法而拒绝，' +
        '运行时会在满足回退条件且有备份时恢复 |transcript.last_good.json| 并记录原因。',
        '进程可能在保存调用之后、收到结果之前退出。恢复时 |repair_tool_pairs| 为缺失的结果补一条错误说明。' +
        '命令可能已经产生了副作用，再次执行前应先核实文件状态。'],
      ['容量与自动压缩',
        '默认由模型管理历史，常规自动摘要默认关闭。窗口溢出有兜底压缩路径，若仍装不下可返回 |context_full|。',
        '选择启用自动摘要时，已知窗口下取“固定阈值”和“窗口减去预留量”中较小的可用值。' +
        '估算量超过阈值才触发。窗口 120000、预留 20000、固定阈值 110000，有效阈值就是 100000。' +
        '近期消息保留原文，较早内容可能损失细节。'],
    ],
    refs: ['edit', 'revert', 'repair', 'fault', 'config'], lab: 'crash',
    command: runTest('"invalid_transcript_json or left_without_a_result"'),
    task: '在实验室中模拟进程中断，查看修复结果。运行两条测试，分别定位解析失败和结果缺失的分支。',
    expect: '测试均通过。修复时补的是“没有结果”的说明，无法据此确认原命令成功或失败。',
    quiz: ['历史里只剩一条没有结果的写操作。恢复时最稳妥的动作是什么？',
      ['立即再执行一次', '补齐缺失说明，再核实实际状态', '伪造 exit 0'], 1, '补齐协议所需的结构后，仍需查证实际副作用。'],
  },
  {
    title: '模型服务适配层怎样工作', minutes: 8,
    lead: '模型服务的消息格式不同，为什么同一套循环能继续使用？',
    sections: [
      ['用接口隔开差异',
        '模型服务适配层（Provider）统一服务接口。|send| 发出请求，|digest| 拆出新条目、调用和文字，' +
        '|tool_result| 将工具结果装回该服务能读懂的格式。运行时只需操作这组约定。',
        'Responses 用 function_call_output 记录结果，Chat Completions 可用 tool 角色，' +
        'Anthropic Messages 有 tool_result 内容块。每个 Provider 保存自己接口的原生历史格式。'],
      ['不能盲目复制历史',
        '跨 API 切换模型时，需要转换历史并刷新提示词中的图片说明。旧的推理项可能无法带过去。' +
        '会话能继续，并不保证不同服务收到逐字相同的请求。',
        '排查问题时，先看原始响应是否完整，再看适配后 calls 是否正确，最后看运行时的执行分支。' +
        '只在某个服务复现的问题，值得先用对应的假服务编写测试。'],
    ],
    refs: ['providers', 'switcher', 'reply', 'loop'], command: loopTest,
    task: '读测试中的 items 和 req2。找出一个本地存在、下一次请求不带的字段，以及仍保留的推理内容。',
    expect: '该 Responses 用例在本地保留 id，下一次 input 不带这些 id，但加密推理内容被带回。',
    quiz: ['某服务响应里明明有工具调用，统一循环却收到了空 calls。首先检查哪里？',
      ['Provider.digest', '桌面图标', '会话文件名'], 0, 'digest 负责从响应里提取调用。'],
  },
  {
    title: '终端、浏览器与桌面端', minutes: 8,
    lead: '用户看到的同一条命令，可以从终端、浏览器或桌面应用呈现出来。',
    sections: [
      ['入口不同，运行时共享',
        '命令行从 |cli.py| 进入。普通交互会话由 ui.py 等模块处理，|-p| 用于无界面任务。' +
        '默认无界面模式将过程写到 stderr，最终摘要写到 stdout，方便脚本分开处理。',
        '|freehand web| 启动本地 HTTP 服务，server.py 提供静态页面和 JSON API。' +
        '|control.py| 中的控制器（Controller）在线程里驱动智能体，向监听者报告事件。' +
        '浏览器通过服务端发送事件（SSE）接收单向事件流。桌面应用用 Electron 加载同一界面。'],
      ['从一个显示故障反推位置',
        '刷新后旧命令消失，先看日志是否存在、history 是否重建对应事件。若重放正确而实时显示缺失，' +
        '再检查事件流和前端渲染。没有必要一开始就修改主循环。',
        'Web 服务的访问地址携带凭据，持有者可能以你的权限执行命令。不要分享它。' +
        '本学习网站的模拟器在浏览器中运行，真实代码实验则由独立的本机学习服务调用。'],
    ],
    refs: ['cli', 'ui', 'server', 'control', 'web', 'desktop'],
    command: 'uv run freehand --help\nuv run freehand web --help',
    task: '只查看帮助，列出继续上次会话、无界面输入、浏览器界面的入口。',
    expect: '依次为 freehand -c、freehand -p 和 freehand web。这里只查参数，无需启动真实会话。',
    quiz: ['浏览器和桌面都显示错误，终端与日志正常。优先排查哪条共用路径？',
      ['模型权重', '打包图标', 'Controller、事件流和 web/ 渲染'], 2, '桌面外壳与浏览器共享 Web 路径。'],
  },
  {
    title: '连接外部工具和编辑器', minutes: 7,
    lead: '一个协议让 Freehand 调外部能力，另一个让编辑器驱动 Freehand。',
    sections: [
      ['从 bash 访问 MCP',
        'MCP（模型上下文协议）把工具等能力暴露给客户端。Freehand 的客户端通过命令行访问已配置的服务。' +
        '首条消息可以告诉模型服务名及用法，模型需要时用 |freehand mcp tools 服务名| 发现工具。',
        '随后执行 |freehand mcp call 服务名 工具名 参数JSON|。这条命令仍由 bash 运行。' +
        '服务可能是本地进程或 HTTP 端点，结果会进入会话，使用前要核对权限和敏感信息。'],
      ['在编辑器里使用 ACP',
        '智能体客户端协议（ACP）让编辑器启动 |freehand acp|，通过标准输入和输出交换逐行的 JSON-RPC 消息。' +
        'stdout 留给协议，诊断写 stderr。客户端可提供本次会话的 MCP 连接。',
        '两个方向可以连起来。编辑器发来任务，Agent 决定行动，bash 运行 MCP 命令，' +
        '返回结果进入历史，最后经 ACP 把响应交给编辑器。'],
    ],
    refs: ['client', 'acp', 'usage', 'mcp', 'safety'],
    command: 'uv run freehand mcp --help\nuv run freehand acp --help',
    task: '仅查看帮助，把“编辑器提交问题”和“列出文档服务工具”分别匹配到子命令。',
    expect: '编辑器驱动 acp，列工具使用 mcp tools。不要为了练习启动陌生服务。',
    quiz: ['配置一个含 10 个工具的 MCP 服务后，默认模型原生工具列表如何变化？',
      ['增加 10 项', '仍然只有 bash', 'bash 被替换为 mcp'], 1, '工具发现与调用发生在 shell 命令这一层。'],
  },
  {
    title: '用假服务跑真实循环', minutes: 10,
    lead: '给模型写好两次回复，观察 Freehand 如何执行它们。结果稳定，才能复现问题。',
    sections: [
      ['拆开一个 pytest 用例',
        '|tmp_path| 是 pytest 提供给每个测试的临时目录。|FakeResponses| 是本机 HTTP 服务，' +
        '列表的每一项指定一次请求的回应。|say| 构造文字，|call| 构造工具请求。',
        '|make_session| 准备会话并把 API 地址指向本地服务。|load_runtime| 加载运行时。' +
        '|Agent(h).run()| 执行整个任务，|finally| 确保即使断言失败也关闭服务。'],
      ['选择能发现错误的断言',
        '只检查返回码可能漏掉错误。已有集成测试同时检查文件内容、两次请求的路径、结果回传、' +
        '状态行和最终计数。|assert| 后面的条件一旦为假，pytest 就指出失败位置。',
        '再看异常测试。故意让工作目录无效，并在第二个调用里给 timeout_s 一个字符串。' +
        '前者执行时抛错，后者参数校验失败，二者都形成模型可见的错误结果。'],
    ],
    refs: ['fake', 'loop', 'fault', 'pytest'], command: runTest('a_tool_that_raises'), lab: 'bad',
    task: '先预测工具报错后会话是否崩溃。运行用例，再读结尾关于 status、crashes 和 outs 的断言。',
    expect: '两条错误分别写回，脚本中的模型下一次回答 ok。status 为 done 且 crashes 为 0。',
    quiz: ['要验证模型下一次真的收到错误，哪项证据最直接？',
      ['进程退出码为 0', 'srv.requests[1] 中有错误结果', '目录已经创建'], 1, '接收方记录的请求能证明错误确实被发送。'],
  },
  {
    title: '亲手补一个边界测试', minutes: 15, practice: cutPractice,
    lead: '练习处理奇数长度的输出截断，完整经历一次失败、定位和通过。',
    sections: [
      ['先做一次手算',
        '|truncate_middle| 收到文本 abcdefghi，限制 5 个字符。头部用整除 |5 // 2| 得 2，' +
        '尾部拿剩下的 3。保留 ab 和 ghi，中间 cdef 四个字符换成提示。' +
        '提示本身不计入限制，因此最终字符串长度可以大于 5。',
        '项目已有偶数长度和短文本用例。练习前请先检查当前分支是否已有同类覆盖。' +
        '在干净的练习分支进行，例如 |git switch -c practice/odd-limit|。'],
      ['先看失败，再校正预期',
        '将下方代码放入新文件 |tests/test_learn_odd.py|。若同名文件已存在，请换一个未使用的名字。' +
        '第一次故意把 |endswith("ghi")| 改成 |endswith("fghi")| 并运行，观察哪个断言失败。',
        '还原正确期望，再跑一次。这一步检验你读懂了当前契约。' +
        '如果产品本身有缺陷，应该保留正确预期、修改实现，然后重跑同一用例。'],
    ],
    refs: ['cut', 'fake', 'pytest'], example: exercise,
    command: 'uv run pytest -q tests/test_learn_odd.py\n' + runTest('truncate_middle') + '\n' + lint,
    task: '先保存测试文件，再分两次运行。对照失败信息解释多出来的 f 原本在哪里。',
    expect: '第一次尾部断言失败。恢复 ghi 后新测试和原有用例都通过，pyflakes 无输出。练习分支无需提交到上游。',
    quiz: ['按照同一规则，限制为 7 个字符时首尾各留多少？',
      ['4 和 3', '3 和 3', '3 和 4'], 2, '头部向下取整，尾部获得余下的 4 个字符。'],
  },
  {
    title: '读懂基准与持续集成结果', minutes: 9,
    lead: '测试能说明行为符合预期。如果修改工具描述，怎样判断它对完成任务有没有帮助？',
    sections: [
      ['行为正确与效果改善',
        'core 覆盖非浏览器测试，browser 需要真实 Chrome。CI 还检查 Python 3.9 运行时导入、安装和依赖。' +
        '在 PR 的 CI result 查看失败分组，再打开对应 job，找到首个失败断言和产物。文档改动可能走快速路径。',
        '影响模型所见的变更还要评估任务完成情况。控制模型版本、任务集、机器、预算和接口设置，' +
        '对照前后成功率、每题成本、耗时与失败类型。记录重复次数和波动，一个案例不足以证明普遍改善。'],
      ['读 Harbor 适配器',
        '主机上传会话目录，任务容器用 |src/run.sh| 启动同一份运行时。主机读取 meta.json，' +
        '结束后下载产物。runtime 需要在仅有 Python 3.9 标准库的环境里导入，原因就在这里。',
        '基准模式固定非流式请求和计价口径等条件。比较成本时要区分实验计价和真实账单。' +
        '真实基准可能需要付费访问，本课只读已有材料。'],
    ],
    refs: ['ci', 'design', 'bench', 'harbor'],
    command: 'uv run pytest -q tests/test_runtime.py -k truncate_middle --suite=core',
    task: '运行一个 core 用例。再查 README 的 Terminal-Bench 4 结果，对比高能力模型与较弱模型的结论。',
    expect: '该用例通过只能证明这一行为。README 中更换模型后排名可能反转，报告必须注明模型与任务集。',
    quiz: ['更换模型和任务集后成功率提高，能单独归因于工具描述吗？',
      ['不能，应固定其他变量比较', '能，只比较排名即可', '能，只要 CI 通过'], 0, '同时改变多个条件无法分辨改善来自哪里。'],
  },
  {
    title: '从一个开源问题入手', minutes: 8,
    lead: '找到一个能明确复现、能用测试说明结果、范围适合一次评审的问题。',
    sections: [
      ['从已有讨论开始',
        '在上游 Issues 搜索症状和相关文件，检查是否已有对应 PR。阅读最近回复，确认问题仍存在。' +
        '超过小修复的改动先开 Issue 描述意图，已有讨论可先沟通范围。',
        '适合起步的方向有文档示例、可复现的显示问题、小范围测试缺口。' +
        '安全漏洞按 SECURITY.md 私下报告，不要在公开 Issue 粘贴日志或凭据。'],
      ['用可观察行为界定范围',
        '练习情境（虚构）是“很长的输出只剩头和尾”。先读 truncate_middle，找出设计预期。' +
        '如果省略提示和完整路径都在，这是正常行为。若只有图形界面丢了提示，再对照原始输出和渲染。',
        '报告时写环境、版本、服务商与模型（若相关）、最短复现、预期、实际、影响和可验证的修复条件。' +
        '用无敏感信息的最小样例。'],
    ],
    refs: ['issues', 'guide', 'security', 'cut'],
    command: 'git status --short\ngit remote -v\nuv run freehand --version',
    task: '找一个未关闭的问题，在学习记录写一份复现计划。若问题已修复，记录验证它的版本和证据。',
    expect: '能说出要读的一个模块、一条能验证的断言和明确不改的范围。无需发布练习 Issue。',
    quiz: ['想改变所有请求携带的工具说明，第一步应该做什么？',
      ['顺手放进显示修复', '先讨论并设计对照基准', '只改 CHANGELOG'], 1, '这类变更直接影响模型行为，需要更强的证据。'],
  },
  {
    title: '从分支到本地验证', minutes: 12,
    lead: '把一次练习整理成可以独立评审的改动。',
    sections: [
      ['确认远端和工作区',
        'Fork 是你在 GitHub 上的副本，分支是独立的提交线。' +
        '新克隆的副本通常以 origin 指向自己的 Fork。用 |git remote -v| 核对，若指向上游，不要直接推送。',
        '从最新且干净的主分支创建工作分支。若沿用第 14 课的练习分支，直接检查当前状态即可。' +
        '先写复现或测试，再改一个行为。避免混入无关格式化、临时截图、凭据和 CHANGELOG.md。'],
      ['按改动范围追加验证',
        '先运行相关文件和静态检查。修改 runtime 时按 AGENTS.md 补 Python 3.9 隔离导入验证，' +
        '不加入新的运行时依赖。改 desktop 时运行仓库规定的审计、构建依赖和更新测试。' +
        '涉及界面时准备前后对比，完整跨平台套件交给 CI。',
        '确认后用 |git add -- 具体文件名| 逐个暂存，检查 |git diff --cached| 和 |git diff --cached --check|，' +
        '再用 |git commit -m "描述本次变化"| 创建本地提交。新文件在暂存前不会出现在普通 git diff 中。'],
    ],
    refs: ['rules', 'ci', 'guide', 'github'],
    command: 'git branch --show-current\ngit status --short\ngit diff --check\n' +
      lint + '\n' + runTest('truncate_middle'),
    task: '回到奇数长度练习，检查新文件和测试结果。仅在准备保留该练习时，把自己的测试单独暂存并检查差异。',
    expect: '你能解释差异中的每一行。新文件名和内容正确，检查无空白错误，没有夹带其他修改。',
    quiz: ['新测试显示为 ??，普通 git diff 为空，是什么原因？',
      ['测试被自动提交', 'Git 已经忽略它', '这是尚未跟踪的文件'], 2, '用 git status 检查新文件，暂存后用 git diff --cached 查看。'],
  },
  {
    title: '准备第一次合并请求', minutes: 12,
    lead: '把问题、证据和验证方法交给评审者。用下方工作区写出一份可复制的 PR 草稿。',
    sections: [
      ['提交之前',
        'PR（Pull Request）向上游提出合并请求。先确认真的解决了问题，检查 |git log -1 --stat|。' +
        '只对准备公开的改动，在确认 origin 是自己的 Fork 后，执行 |git push -u origin HEAD|。',
        '在 GitHub 选择自己的分支为来源、上游 main 为目标。照项目模板关联 Issue 或解释为何属于小修复，' +
        '说明改动前后、验证过程和结果。视觉变化附脱敏对比材料。如实披露 AI 辅助，亲自测试。'],
      ['发出后跟进',
        '按 CLA 机器人的提示处理贡献者许可。查看 CI result，失败时定位具体平台、测试和断言。' +
        '在同一分支追加修复提交并更新 PR，回复评审意见时说明改动和重新验证的结果。',
        '项目建议同时保持 2–3 个以内的开放 PR。先集中完成一个小改动。' +
        '遇到新的提交冲突，先在本地整合上游更新，再检查差异并重测。'],
    ],
    refs: ['pr', 'guide', 'github', 'cla', 'ci'], draft: true,
    task: '用第 14 课的练习起草一份说明。仅记录自己确实运行过的验证，练习草稿无需发布。',
    expect: '另一位贡献者能照说明复现并验证，知道行为有没有改变。下方内容仅存于本机，不会自动发送。',
    quiz: ['Web 界面修复已经通过测试，还要在 PR 中提供哪项材料？',
      ['可脱敏的前后截图或录屏', '带凭据的会话地址', '完整个人配置'], 0, '视觉证据便于复核交互变化，截图前检查隐私。'],
  },
]

const terms = [
  ['Agent', '智能体', '让模型依据观察选择动作、从执行结果继续工作的系统。', 1],
  ['Agent Harness', '智能体运行框架', '组织模型请求、执行工具、维护状态和反馈的程序。Freehand 就是一个实例。', 1],
  ['Shell / bash', '命令解释器', '接收命令并运行程序。Freehand 将其作为模型的工具入口。', 5],
  ['Agent Loop', '智能体循环', '请求模型、执行调用、追加结果、再请求的过程。', 4],
  ['Tool call', '工具调用', '带名称、参数和标识的结构化请求。出现文字命令不代表发生了调用。', 5],
  ['call_id', '调用标识', '在历史中将工具调用与结果一一关联。', 5],
  ['Turn', '轮次', '运行时循环的计数单位，一次用户提交可经过多轮。', 6],
  ['Context', '上下文', '模型这一次能看到的信息，包括指令、消息和工具反馈等。', 7],
  ['Token', '词元', '用于计算模型输入输出长度的片段。一个词元可能包含一个字、几个字符或一个词。', 7],
  ['Transcript', '可编辑历史', '保存在 transcript.json 中的条目，可影响下一次模型请求。', 8],
  ['Compaction', '上下文压缩', '把较早信息浓缩成摘要，留出窗口容量，同时可能丢失细节。', 9],
  ['Provider', '模型服务适配层', '把不同模型 API 的消息与工具格式接入同一主循环。', 10],
  ['CLI / TUI', '命令行和终端界面', '前者解析命令参数，后者在终端提供交互式操作。', 11],
  ['SSE', '服务端发送事件', '浏览器通过一条持续连接接收服务端推送的事件。', 11],
  ['MCP', '模型上下文协议', '用于连接外部服务能力，Freehand 通过命令行调用 MCP 工具。', 12],
  ['ACP', '智能体客户端协议', '让编辑器等客户端与 Freehand 交换任务和事件。', 12],
  ['Fixture', '测试夹具', '测试框架为用例准备的资源，例如 tmp_path 临时目录。', 13],
  ['FakeResponses', '模拟服务', '本机按预设脚本回复模型 API 请求，支持检查收到的请求。', 13],
  ['CI', '持续集成', '自动运行多组检查，尽早发现变更造成的回归。', 15],
  ['Issue', '问题讨论', '用于报告缺陷、澄清需求或沟通设计的讨论记录。', 16],
  ['Fork', '仓库副本', '在自己的 GitHub 账号下保留可独立提交的项目副本。', 17],
  ['PR', '合并请求', '提交给项目维护者的变更提案，包含差异、说明和验证证据。', 18],
  ['CLA', '贡献者许可协议', '确认你有权授予项目使用贡献所需的权利。按机器人提示处理。', 18],
  ['Controller', '会话控制器', '控制会话的发送、停止和历史读取，向浏览器报告运行事件。', 11],
  ['PTY', '伪终端', '让程序像在终端里一样接收键盘输入并输出字符。工作台用它连接交互式终端。', 11],
  ['JSON-RPC', 'JSON 远程调用协议', '用方法名、参数与请求标识交换消息。ACP 用它传递任务和会话更新。', 12],
  ['Context window', '上下文窗口', '模型一次可容纳的上下文范围。达到上限时需要减少历史或留下摘要。', 9],
  ['Worktree', '工作树', '用另一个目录检出分支。多个工作树共享 Git 提交历史，各有工作目录和暂存区。', 17],
]

// Short excerpts for offline reading. Keys index sources, numbers are original line numbers.
const excerpts = {
  start: [1820, `while True:
    m = self.meta
    if m["turn"] - start_turn >= int(self.cfg.get("max_turns") or 10**9):
        return "stopped_max_turns", f"max_turns={self.cfg.get('max_turns')} reached"`,
    '每次准备请求时先算本次已用的轮数。start_turn 在进入循环之前记录。'],
  reply: [1927, `new_items, calls, reply = self.provider.digest(resp, bool(self.cfg.get("keep_reasoning_items", True)))
if not calls and not reply.strip() and resp.get("status") != "incomplete":`,
    '同时检查调用、文字与截断状态。这个分支专门处理空响应。'],
  execute: [1980, `self.items.append(self.provider.tool_result(call.get("call_id"), result))
self.observe("tool_end", name=name, args=args, result=result)`,
    '第一行把结果写入模型历史，第二行通知观察者。界面和模型有各自的信息通道。'],
  bash: [1611,
    String.raw`shown = truncate_middle(text, int(self.cfg.get("tool_output_max_chars") or 40000), str(outfile))
tail = f"[killed after {timeout}s timeout]" if killed else f"[exit {rc}, {dur:.1f}s]"
return (shown.rstrip("\n") + "\n" if shown.strip() else "") + tail`,
    '命令没有标准输出时，最后的状态标记仍会返回。'],
  cut: [550, `if limit <= 0 or len(text) <= limit:
    return text
head = limit // 2
tail = limit - head
removed = len(text) - head - tail`, '两个提前返回条件可以分别转成测试。注意奇数时尾部更长。'],
  end: [1993, `if not calls and resp.get("status") != "incomplete":
    return ("replied" if interactive else "done"), reply`,
    '只有走到这里才做最后判断。空回复、服务异常等已有各自的分支。'],
  edit: [1051, `self.trace.edit(self.meta["turn"], when, old, items)
self.items = items + tail
self.transcript_sha = sha(raw)
self.edited_pending = True`, 'tail 来自 self.items[self.saved_len:]。新追加的结果接在编辑后的历史末尾。'],
  repair: [985, `added = self.provider.pair_calls(self.items, NO_RESULT)`,
    'NO_RESULT 是解释发生中断的占位结果。配对修复没有重新执行原命令。'],
  revert: [1857, `if _compaction.overflow(exc):
    if not overflow_compacted and self.compact_context(force=True):
        overflow_compacted = True
        continue`, '当窗口溢出时，这个标记阻止连续强制压缩。'],
  loop: [49, `srv = FakeResponses([
    [say("Let me create the file."), call("bash", 1, command="echo hello > hello.txt && cat hello.txt && ls")],
    [say("hello.txt written")],
])`, '外层列表的每一项代表一次模型响应。第一次同时包含文字和调用。'],
  timeout: [401, `assert "[killed after 1s timeout]" in outs[0]`, '验证模型收到的那条结果。'],
  fault: [434, `assert meta(h)["status"] == "done" and meta(h)["crashes"] == 0`,
    '两次工具出错，运行时仍然正常结束。'],
  history: [253, `assert not any(i.get("call_id") == "call_bash_2" for i in sent)
assert any(i.get("type") == "function_call_output" and i.get("call_id") == "call_bash_3" for i in sent)`,
    '通过检查实际发出去的条目，证明压缩旧历史并未丢掉新结果。'],
}
