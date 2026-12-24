'use strict'

const stages = [
  ['启动与执行', '从工作目录、系统提示词和第一次请求看清运行边界。', 0],
  ['状态与模型', '掌握上下文、磁盘事实、协议适配和连接配置。', 2],
  ['使用者与系统接口', '跟着一条消息走过终端、浏览器、桌面、编辑器和 MCP。', 3],
  ['验证与贡献', '用证据复现问题，读懂评估和发布，完成一次可评审的改动。', 5],
]

const modules = [
  {
    id: 'entry', stage: 0, title: '入口、安装和首条请求', minutes: 22,
    lead: '给定一条命令，能指出哪个进程启动、去哪取配置、模型第一次拿到什么。',
    features: '安装和版本｜CLI 与 Python 入口｜终端、脚本、Web、ACP｜会话创建｜首条消息｜VS Code 调试',
    flow: [
      ['启动', 'cli', 'pyproject.toml 把 freehand 命令映射到 cli.main，python -m freehand 也进入同一个入口。'],
      ['选择配置', 'settings', '用户设置决定默认服务与模型。新建会话写入自己的配置，继续会话遵循已有配置和本次显式覆盖。'],
      ['添加上下文', 'first', '首条用户消息可以携带 cwd、可信项目说明、技能索引和已配置的 MCP 服务名。'],
      ['进入循环', 'start', '无界面、终端、Controller 和容器入口最终初始化同一个 Agent。'],
    ],
    sections: [
      ['从三个进程看架构',
        '模型 API 负责生成文字、推理摘要和结构化调用。Agent 负责把状态变成请求并处理回复。真正的命令在任务工作目录中的子进程执行。' +
        'Web 与 Electron 是人使用这套能力的入口，调试时可以从无界面路径入手。',
        'Python 应用需要 3.10+，运行时的标准库导入兼容边界是 3.9。Anthropic SDK 在需要时导入，' +
        'Copilot 通过额外环境里的桥接进程接入。安装包名是 |freehand-ai|，可执行文件和 Python 包名是 |freehand|。'],
      ['会话目录是一次运行的依赖集合',
        '|session.py| 负责准备提示词、配置与会话身份。|prompt.md| 的两个占位符启动时会被替换，' +
        '分别指向实际历史文件和当前协议的图片格式。首条消息的 |context_block| 是另一条入口，生命周期只在会话起点。',
        '可信项目才能注入项目指令和技能索引。恢复对话时历史里可能已经有当时的首条消息。' +
        '比较配置效果时，先区分新建会话的默认值和已有会话的独立配置。'],
      ['先把工具链跑起来',
        '|-p| 走无界面路径，适合 F5 和脚本。|--json| 切换到逐行事件。' +
        '|freehand web| 启动实际应用的本机服务。学习站运行在另一个地址，使用仓库的离线夹具。',
        'VS Code 中选择项目的 |.venv| 解释器，再选「离线 07」。它每次都会复现两次请求和一次 bash，' +
        '适合在 |run_turn| 和 |tool_bash| 上设断点。'],
    ],
    files: ['pyproject.toml', 'install.sh', pkg + 'cli.py', pkg + 'session.py', '.vscode/launch.json',
      'docs/debugging.zh-CN.md'],
    beginner: 3, demo: 'agent',
    exercise: {
      task: '在可信仓库根目录准备解释器，运行离线用例。设一个断点追踪 session 路径和首次 input 的第一项。',
      command: 'uv sync --locked --extra dev\nuv run freehand --version\n' +
        'uv run pytest -q tests/test_runtime.py -k loop_runs_bash_then_finishes',
      checks: ['最终有 1 个用例通过。FakeResponses 启动的回环接口接收两次请求。', '在 input 中找到用户消息与回传的工具结果。'],
    },
    quiz: ['要看清第一次送进模型的是哪些消息，最直接的观测点在哪？',
      ['桌面窗口创建时', 'Provider 发出请求之前', 'bash 结束之后'], 1, 'Provider 构造的请求体已经带上上下文和工具。'],
  },
  {
    id: 'loop', stage: 0, title: '一次提交怎样变成多轮智能体循环', minutes: 28,
    lead: '围绕 Agent.run_turn 建立精确的状态机，弄清各个计数器、结束条件和恢复分支。',
    features: '请求预处理｜流式响应｜模型调工具｜运行预算｜用户取消｜空响应｜中断与错误',
    flow: [
      ['接收提交', 'submit', '交互提交追加用户输入，协调会话锁与运行状态。一个提交可以包含多次模型请求。'],
      ['准备请求', 'loop', '检查轮数、会话累计费用和取消。装载历史、稳定图片、接收待处理的输入，处理压缩。'],
      ['调用模型', 'call', '当前连接决定认证和传输。连接、HTTP 和流式错误分别处理。'],
      ['写回状态', 'save', '模型输出并入历史。工具依次执行，结果按调用标识追加，再写状态和日志。'],
    ],
    sections: [
      ['按源码读 while True',
        '|run_turn| 先记录累计轮号 |start_turn|。循环顶部比较当前轮号与它的差值，再检查费用和取消信号。' +
        '一次循环内的网络请求可能重试，所以统计网络尝试数要查 trace。',
        '请求前读取磁盘历史、捕获图片、刷新说明并接收下一步输入。可选摘要也能产生用量，所以源码在请求前再次检查预算。'],
      ['三种证据分别看',
        '|digest| 交回新增历史、工具调用和回复文本。一条响应可以一边说“我去看”，一边要求 bash。同轮多个调用顺序分派。' +
        '普通工具异常形成结果文本，取消向外传递。反馈、状态行和改过的历史可能进入下一次请求。',
        '界面接收 |tool_start|、|tool_end| 等事件，模型请求用 |self.items|。调试一个显示缺漏时，先判断模型是否已收到反馈。'],
      ['停止时看状态和文件',
        '有效文字且无工具调用的完整响应正常结束，交互返回 |replied|，无界面返回 |done|。' +
        '若 |incomplete| 源于输出截断，仍可继续请求。完整空响应有限次重试，服务商拒绝时本轮响应中的调用不会执行。',
        '轮数或费用上限可提前结束。|done| 描述循环已正常返回，验收还要看文件和测试。' +
        '重新提交时轮数预算重计，费用依旧按会话累计检查。'],
    ],
    files: [rt + 'agent.py', rt + 'providers.py', rt + 'progress.py', 'tests/test_empty_replies.py',
      'tests/test_limits.py'],
    beginner: 4, demo: 'agent',
    exercise: {
      task: '先运行「写入文件」，再选「上限为 1」。从模型请求、调用结果和 result.md 各找一条证据。',
      command: 'uv run pytest -q tests/test_runtime.py -k "loop_runs_bash_then_finishes or ' +
        'max_turns_limits_each_headless_run"',
      checks: ['两次都写出 hello.txt。上限场景只有一次模型请求，返回 stopped_max_turns。', '区分 HTTP 请求、tool_calls 和 bash_calls。'],
    },
    quiz: ['模型同时返回一段文字和一个有效工具调用，下一步是什么？',
      ['把文字当最终结果', '分派工具并按 call_id 写回结果', '清空历史'], 1, '后续决策需要工具反馈。'],
  },
  {
    id: 'shell', stage: 0, title: 'bash 从参数到进程，再到工具结果', minutes: 24,
    lead: '分辨未启动、非零退出、超时和取消四种现象。顺着输出看清运行边界。',
    features: '工具 schema｜工作目录｜环境策略｜pre/post hooks｜快照门闸｜输出截断｜进程组',
    flow: [
      ['解码调用', 'loop', '解析 arguments 里的 JSON，检查工具名和参数。'],
      ['组装进程', 'tool', '等待快照门闸，解析秒数，准备 cwd、输出文件和环境。'],
      ['等待或取消', 'interrupt', '运行中支持超时和取消。进程组负责 shell 和通常由它派生的子进程。'],
      ['返回反馈', 'save', '完整 stdout 和 stderr 写入工具日志，模型收到受长度限制的文本和退出状态。'],
    ],
    sections: [
      ['一个入口可以组合许多工具',
        '模型能通过 bash 调用 git、文件读写、测试脚本或 |freehand mcp|。|timeout_s| 可选，缺省时取会话默认值。' +
        '校验失败会产生对应的错误结果，|bash_calls| 仍为 0。',
        '终端的 |!|、Web 工作台 PTY 和 Agent bash 有各自的入口。判断模型能否看到某个输出，要追到写入历史的地方。'],
      ['副作用、取消以及快照门闸',
        '文件基线快照和第一次模型请求可以并行。首个 bash 等待快照就绪。' +
        '用户配置的 |pre_bash| 可以拒绝执行，|post_bash| 可以观察结束状态。|filter_env| 按策略筛选传给 shell 的变量。',
        '命令用工作目录和当前身份运行。取消协调子进程与网络读取，已经发生的文件改动仍需查证。'],
      ['检查三处输出',
        '先看 |tool_call| 的参数，再看 |tool_result.exit_code| 或超时标记，然后再读 |log/outputs/|。' +
        '模型看到的长输出保留首尾，中间提示引用完整路径。|truncate_middle| 的限制只计算保留的字符，返回值还带诊断文字。',
        '较长命令还可能触发 Anthropic 缓存保活。它的请求在计费日志里有独立记录，不写入新回复。'],
    ],
    files: [rt + 'shellenv.py', pkg + 'hooks.py', rt + 'agent.py', 'tests/test_runtime.py',
      'tests/test_cache_keepalive.py'],
    beginner: 5, demo: 'agent/timeout',
    exercise: {
      task: '依次运行「参数错误」「非零退出」「超时」。记下是否启动进程、模型看见的反馈和循环状态。',
      command: 'uv run pytest -q tests/test_runtime.py -k "bash_timeout or tool_that_raises or truncate_middle"',
      checks: ['校验失败未执行。exit 3 和超时都发生在启动之后。', '输出截断实验把限制设为 5，解释尾部为何比头部多一位。'],
    },
    quiz: ['工具请求已记入 journal，bash_calls 仍为 0。可能发生了什么？',
      ['参数校验失败，命令未启动', '命令输出太短', '模型没收到任何反馈'], 0, '校验失败同样会生成工具结果。'],
  },
  {
    id: 'records', stage: 1, title: '会话存储、恢复和观测证据', minutes: 27,
    lead: '看到会话目录就能判断该读哪个文件，分别解释模型记忆、人类时间线和实际请求。',
    features: 'transcript 与 journal｜meta.json｜session.json｜调用 trace｜继续、分叉、导出｜Trash 与用量',
    flow: [
      ['启动与锁', 'start', 'Agent 读取配置、历史和计数，处理上次遗留的未配对调用。'],
      ['请求证据', 'trace', '每次实际请求与结果是可追踪对象，失败和重试也有记录。'],
      ['界面重放', 'history', 'Controller 从 journal 重建时间线，利用增量索引提取分页。'],
      ['导出', 'export', '历史事件和工具输出渲染为 HTML，附件沿自己的存储路径处理。'],
    ],
    sections: [
      ['磁盘文件分别解答什么',
        '|transcript.json| 是待发的原生历史。|log/journal.jsonl| 是追加事件，一行一条，可重建用户、回复、工具、错误。' +
        '|.state/meta.json| 有状态、累计轮次和用量。它们更新时机略有不同。',
        '|session.json| 是应用侧元数据，例如工作目录。|log/outputs/| 保留完整工具输出，|log/result.md| 保存最终状态与摘要。' +
        '要看某内容是否真的发给模型，再查看独立 call trace 中转换后的请求。'],
      ['继续、分叉与撤销',
        '继续会话会装载已有状态并补缺结果。|--fork| 和 |/fork| 复制会话以便继续探索。' +
        'Git 的分支与 worktree 属于项目文件层，能配合会话分叉使用。',
        '撤销是文件恢复。rewind 同时涉及回到选中的消息和后续历史。用户可以预览差异，遇到冲突会停止。' +
        '被忽略、大文件和工作目录外的副作用不属于快照覆盖范围。'],
      ['时间线为何还能显示被移除的内容',
        '编辑 transcript 影响下一次发送。journal 仍可重建这段过程，导出 HTML 呈现面向人的时间线。' +
        'Call trace 归档请求，有助于比较缓存前缀和编辑前后的差异。',
        '|sessions| 和 |stats| 可查找会话、清理与聚合本地用量。删除会话有垃圾箱和恢复选项，工作区文件另有生命周期。'],
    ],
    files: [pkg + 'session.py', rt + 'calltrace.py', pkg + 'export.py', pkg + 'stats.py', 'docs/usage.md'],
    beginner: 8, demo: 'history',
    exercise: {
      task: '从循环实验找出工具结果、最后状态和第二个请求，再运行恢复测试。',
      command: 'uv run pytest -q tests/test_runtime.py -k "left_without_a_result or invalid_transcript_json"',
      checks: ['中断恢复补一条错误结果，保留调用标识。', '坏 JSON 留下诊断，已加载历史仍可用。'],
    },
    quiz: ['模型已从上下文移除长输出，界面仍显示。应先核对哪些证据？',
      ['项目许可证', 'transcript、journal 和实际请求', 'Git 提交日期'], 1, '可编辑历史和追加日志拥有不同生命周期。'],
  },
  {
    id: 'memory', stage: 1, title: '上下文编辑、压缩与缓存', minutes: 32,
    lead: '理解模型怎样写自己的历史，框架怎样处理配对、恢复与容量限制。',
    features: '可编辑历史｜轮中 tail｜API 拒绝回退｜摘要归档｜模型窗口｜估算｜图像稳定｜缓存保活',
    flow: [
      ['载入编辑', 'edit', '用哈希检测磁盘变化。校验 items，将磁盘内容和保存后追加的 tail 拼起来。'],
      ['检查配对', 'repair', '重启时为缺失的工具结果补错误说明。拒绝过的编辑可以从 last_good 回退。'],
      ['判断容量', 'threshold', '常规摘要看设置。窗口扣预留后得到上限，还可加固定阈值。'],
      ['压缩与观测', 'summarize', '摘要保留近期历史及协议边界。缓存命中和摘要成本应分别观察。'],
    ],
    sections: [
      ['磁盘和内存有先后关系',
        '会话曾保存 8 项。本轮追加了调用与结果两项。命令把磁盘上的 8 项改为 3 项，' +
        '|load_transcript_if_edited| 会拼上 |self.items[self.saved_len:]| 得到 5 项，再追加说明和状态。',
        '结构校验识别坏 JSON。合法 JSON 也可能因 block 或配对被 API 拒绝，满足错误与备份条件时回到最后接受版本。' +
        '恢复时补上的“无结果”可修复调用协议。原命令可能已有副作用，需要检查实际状态。'],
      ['摘要开关与窗口兜底',
        '常规自动摘要默认关闭。启用时，阈值取固定值和窗口减预留的较小有效值；没有已知窗口也可明确指定阈值。' +
        '估算超过阈值时摘要才触发。老消息被浓缩保留，最近消息再拼回去。',
        '选择截断位置必须保持工具配对和推理结构完整。还有有界的窗口溢出兜底。' +
        '运行时优先用近期成功请求的用量校准估算，历史编辑和模型切换都会影响估算。'],
      ['缓存是另一套指标',
        '改写靠前的条目可能缩短输入，也可能破坏缓存前缀。观察 input、cached、cache_write 和实际费用。' +
        'cached 包含在累计输入中。Anthropic 长命令保活会产生独立请求，受价格、预算和次数限制。',
        '本地图片首次发送会冻结数据，避免文件变化导致会话重放语义漂移。' +
        '发送预算、图像预览限制和上下文窗口用于不同入口。'],
    ],
    files: [rt + 'compaction.py', rt + 'imagefiles.py', rt + 'calltrace.py', 'tests/test_compaction.py',
      'docs/config.md'],
    beginner: 9, demo: 'history',
    exercise: {
      task: '在历史实验切换「缩短历史」「坏 JSON」「漏配对」，再到窗口实验预测阈值。最后读测试断言。',
      command: 'uv run pytest -q tests/test_compaction.py -k "defaults_and_thresholds or exact_threshold or ' +
        'overflow_recovery"',
      checks: ['缩短历史时保留两条当前轮记录。坏 JSON 不覆盖内存。漏配对时出现缺失说明。', '等于阈值时没有超过。'],
    },
    quiz: ['窗口 64,000，预留 16,000，固定阈值 50,000。触发阈值是多少？',
      ['48,000', '50,000', '64,000'], 0, '窗口减预留得到 48,000，取较小值。'],
  },
  {
    id: 'providers', stage: 1, title: '模型协议与网络故障', minutes: 31,
    lead: '调试同一工具在不同服务的编码，判断失败源自认证、HTTP、流还是编辑后的历史。',
    features: 'Responses｜Chat Completions｜Anthropic Messages｜WebSocket 与 SSE｜请求增量｜分类重试｜跨协议历史',
    flow: [
      ['协议接口', 'provider', 'Provider 定义 send、digest、user、tool_result 等行为。使用量归到统一字段。'],
      ['请求上线', 'send', '构建请求头与请求体，选择 SSE、普通 JSON 或 WebSocket。'],
      ['处理错误', 'call', '连接、HTTP、超时及流被截断各有分支。推理强度校验需检查连接与模型设置。'],
      ['换模型', 'convert', '通过 Responses 形状转换历史，把工具结果变成目标协议接受的条目。'],
    ],
    sections: [
      ['同一个调用结果的三种形状',
        'Responses 用 |function_call_output| 和 |call_id|，Chat 用 |role: "tool"| 与 |tool_call_id|，' +
        'Anthropic 用 user message 内的 |tool_result| block 和 |tool_use_id|。历史用各自原生格式保存。',
        '切换服务时刷新提示词中的图片格式。签名或加密推理的可移植性有限。转换测试需区分可见消息、工具 ID 和推理项。'],
      ['客户端怎么知道流已完成',
        'HTTP 200 说明响应已建立。SSE 要等有效的完成事件，工具参数可能分段。流中报错、EOF、空回复、拒绝和输出上限各有处理。',
        '网络故障使用各自的重试限制和等待设置，可能遵守 Retry-After。WebSocket 路径耗尽可切到 HTTP。' +
        '取消需要解除阻塞。推理强度的 400 错误适合从请求字段和模型能力着手。'],
      ['适配层影响费用与上下文',
        '三个服务商透传或换算缓存用量。服务等级、模型窗口和 gateway 报价会影响状态展示。' +
        '未知价格应显示为未知，费用预算依赖可靠的计数。',
        '一个协议才复现的现象，优先读 |providers.py|、|modelmetadata.py| 和供应商测试。' +
        '多个后端都复现时再看它们共享的路径。'],
    ],
    files: [rt + 'providers.py', rt + 'wsclient.py', 'tests/test_provider_conformance.py', 'tests/test_retry.py',
      'tests/test_stream_stall.py'],
    beginner: 10, demo: 'formats',
    exercise: {
      task: '用格式实验比较 Anthropic 和 Chat 的结果，再转回 Responses。检查调用 ID 和初始加密推理条目的不同去留。',
      command: 'uv run pytest -q tests/test_provider_conformance.py -k "split_tool_args or truncated_eof or thinking"',
      checks: ['在 Anthropic 里找到 tool_use_id，在 Chat 里找到 tool_call_id。', '工具结果往返后仍能关联调用。'],
    },
    quiz: ['SSE 收到几段文本但缺完成事件。该从哪里定位？',
      ['流式解析与请求完成条件', '会话垃圾箱', 'bash 超时'], 0, '该问题发生在模型响应传输层。'],
  },
  {
    id: 'connections', stage: 1, title: '连接、模型目录与计费', minutes: 25,
    lead: '从界面选中的模型追到它的 API 地址、认证参考、能力表和本地费用。',
    features: 'ChatGPT 登录｜API key｜命名连接｜模型发现｜Gateway｜Azure、Vertex、Bedrock｜Copilot｜用量',
    flow: [
      ['连接覆盖', 'activate', '将命名连接的设置展开成新会话能用的运行参数。'],
      ['匹配凭据', 'keys', '默认密钥只在服务商自身地址使用。自定义网关需要显式绑定密钥来源。'],
      ['使用或刷新', 'auth', '认证层读取可用账户并按需刷新。请求使用的接口和登录方式分别配置。'],
      ['转换与应用', 'convert', '会话内切换模型时，必要时重新编码原生历史。'],
    ],
    sections: [
      ['连接、模型与服务地址',
        '连接包含 provider、API 地址、认证来源和运行选项。模型 ID 选择该连接中的能力，|/model| 或模型选择器可以切换。' +
        '界面显示连接名便于区分两个网关上重名的模型。',
        '模型目录的实时发现、磁盘保存列表与内建元数据各有用途。|models --sync| 是显式刷新能力表的入口。' +
        '超时查看查询连接的状态，参数错误查询实际 provider、模型与 endpoint。保留可复现的 HTTP 状态或诊断，不收集凭据。'],
      ['四条常见接入路径',
        'Responses 支持 ChatGPT 登录和 API key。Anthropic 使用 Messages 协议和对应 API key。' +
        'Chat Completions 适配兼容网关，本机服务也可接入。Azure、Vertex、Bedrock 的认证和请求形式按网关和配置文档核对。',
        'Copilot SDK 在独立桥进程中运行。每次导入当前历史到临时 SDK 会话，拿到一次响应后关闭；' +
        'Freehand 继续掌管 bash 和历史。可用模型、订阅权益与策略由该连接约束。'],
      ['窗口、价格与是否继续',
        '模型元数据含窗口、费率和推理选项。计费可用服务返回或对应价格表，缓存读取、写入与输出计在不同分量。' +
        '用量面板汇总本地日志。了解实际账单时应查看服务商自己的数据。',
        '费用上限作用在会话累计。若过往费用不可核算，或者从损坏元数据恢复后无法确定花费，预算检查需要保守处理。' +
        '调整 |effort|、处理级别和 |request_extra| 前核对目标服务支持的字段。'],
    ],
    files: [pkg + 'connections.py', pkg + 'modelmetadata.py', pkg + 'modelicons.py', 'docs/config.md',
      'docs/gateway.md',
      'docs/copilot.md', 'tests/test_key_stays_with_its_service.py'],
    beginner: 10, demo: 'formats/openai-chat',
    exercise: {
      task: '用测试追踪一个默认服务商地址和一个自定义网关。画出连接、服务协议、模型和凭据引用之间的四项关系。',
      command: 'uv run pytest -q tests/test_key_stays_with_its_service.py tests/test_model_efforts.py',
      checks: ['自定义 API 地址走它的配置。', '模型切换或设置更新的作用域能够在界面与 session config 中区分。'],
    },
    quiz: ['两个连接展示同名模型，一个走主服务，一个走网关。排查 400 时首先核对什么？',
      ['项目的 .gitignore', '当前连接的地址、协议和模型设置', 'Markdown 渲染'], 1, '同名模型在不同端点能接受的选项可能不同。'],
  },
  {
    id: 'terminal', stage: 2, title: '终端交互与无界面脚本', minutes: 24,
    lead: '知道命令行、终端布局和会话控制如何分工，能在终端追踪一句输入的生命周期。',
    features: 'CLI 命令｜TUI 输入与选择器｜Markdown 流式渲染｜引导与取消｜斜杠命令｜文件与图片｜JSONL',
    flow: [
      ['命令解析', 'cli', '解析 -p、-c、--resume、--fork 与子命令，进入交互或 headless。'],
      ['读取输入', 'toolkit', 'prompt_toolkit 处理输入区、选择与布局。按显示列处理宽字符。'],
      ['处理消息', 'term', 'ui.py 接收输入、扩展消息命令、准备附件并驱动 Agent。'],
      ['显示事件', 'submit', '交互提交和观察事件连接运行时与渲染层，等待时仍可中断。'],
    ],
    sections: [
      ['从键盘到模型的三条路径',
        '普通文字提交为用户消息。|@| 给输入提供文件候选，是否读文件由实际模型行动决定。' +
        '图片会整理到消息部件；附件预算与显示分开。',
        '斜杠命令有界面操作（例如 |/model|、|/context|、|/undo|、|/export|），也有展开成消息的用户命令、' +
        '技能和 |/review|。|!| 运行人输入的命令并可共享输出，|!!| 仅显示给人。'],
      ['发送、引导与停止',
        '工作中输入可在下一模型步骤送达。支持的服务有更及时的 steering 路径。队列条目送达前可以撤回。' +
        '等待取消须同时处理工具进程和流读取。暂停、重画和离开终端分别由交互层处理。',
        'Renderer 将流式文字、工具过程、差异和用量展示为滚动日志。|tui.py|、|style.py| 和 |terminal_theme.py|' +
        ' 处理选择器、主题、宽度、折行和按键。换主题不改变模型输入。'],
      ['把 CLI 当稳定的程序入口',
        '|-p -| 从 stdin 读任务，|-c -p| 继续本目录会话。默认过程走 stderr，摘要走 stdout。' +
        '|--json| 输出带 schema 和 type 的事件流，用 |result| 识别结束。进程返回码用于脚本判断完成、错误、未启动或中断。',
        '维护命令还有 |doctor|、|status|、|sessions|、|trace|、|stats|、|gc| 和 |update|。' +
        '诊断可先从不发模型请求的 |doctor| 开始，历史回放则查会话和 trace。'],
    ],
    files: [pkg + 'inputs.py', pkg + 'usercommands.py', pkg + 'tui.py', pkg + 'ui.py', 'docs/usage.md',
      'tests/repl_driver.py', 'tests/test_steering.py'],
    beginner: 11, demo: 'agent',
    exercise: {
      task: '打开终端帮助，按入口分出脚本任务、会话操作和诊断。再在离线测试里找当前轮引导和排队的断言。',
      command: 'uv run freehand --help\nuv run pytest -q tests/test_steering.py tests/test_queue_withdrawal.py',
      checks: ['能解释已送达与等待中的消息如何观察。', 'JSONL 消费者按 type 路由事件，遇到未知类型可跳过。'],
    },
    quiz: ['脚本要消费逐步过程和最终结果，应优先选择哪个方式？',
      ['解析终端颜色控制码', '读 --json 输出中的 type 与 result', '读取桌面窗口截屏'], 1, '逐行事件是为脚本消费设计的。'],
  },
  {
    id: 'web', stage: 2, title: '浏览器控制层与流式时间线', minutes: 33,
    lead: '从网页点击发送追到 Controller、Agent 事件、SSE 和历史重放，复现异步界面的典型问题。',
    features: 'Hub 与会话 API｜Controller｜SSE 与增量 Markdown｜多标签页｜附件｜Activity｜事件重放｜鉴权',
    flow: [
      ['HTTP 进入', 'server', 'Handler 校验后把会话和资源请求分派给 Hub 与 Controller。'],
      ['调度运行', 'controller', '发送、引导、排队及停止拥有自己的控制路径，长任务在线程中运行。'],
      ['发布事件', 'observe', '运行时回调被转换为可展示事件，经 SSE 和历史接口消费。'],
      ['前端合并', 'frontend', '当前会话、请求序号和历史锚点决定哪一批事件能更新页面。'],
    ],
    sections: [
      ['Controller 不等于一个模型服务',
        'HTTP API 提供会话列表、发送、历史、工作台操作与静态资源。|Controller| 持有 Agent 并协调一轮任务。' +
        '浏览器提交文本后可以接收单向 SSE，点停止走单独控制请求，不必等待模型请求结束。',
        '观察 |observe|、前端收到的事件和 DOM 三处，能区分运行时漏事件、没送到当前标签、渲染丢弃。' +
        '加载旧事件走 journal 与 |HistoryIndex|，实时推送用增量。'],
      ['长会话切换中的竞争',
        '假设你打开 A 随即切到 B，A 的历史页晚到。前端需要比对会话 ID 和本次加载标识。' +
        '后端用增量读取和按页历史减少扫描，前端底部流动与顶部翻页也有独立的滚动位置。',
        '捕获重连时序时记录当前会话、请求发出与抵达顺序、最后可见事件和是否保留草稿。' +
        '只截图能证明显示异常，事件记录能帮助定位来源。'],
      ['工作区数据和访问控制',
        '设置、Activity、归档、搜索、通知、文件面板、图片上传和 Markdown 显示都经过对应的浏览器状态层。' +
        '|Enter| 工作时通常用于引导，|Cmd/Ctrl-Enter| 可以排队为完成后的新消息。',
        '应用服务绑定回环地址。普通 API 与启动令牌、资源短期票据相配合，来源和 Host 也会校验。' +
        '图片、PDF 和 SSE 等浏览器直接加载的资源有对应范围。'],
    ],
    files: [pkg + 'control.py', pkg + 'server.py', web + 'app.js', web + 'timeline.js',
      web + 'state.js', 'docs/web-ui.md',
      'tests/test_web_e2e.py'],
    beginner: 11, demo: 'drafts/late',
    exercise: {
      task: '先用草稿实验制造一次旧请求晚到。在真实应用读代码时，用浏览器网络面板对照历史请求与 SSE。',
      command: 'uv run pytest -q tests/test_web_e2e.py -k two_tabs_on_one_session --require-browser',
      checks: ['给同一会话的两个标签页找到对应状态变化。', '迟到请求的正确处理依赖 ID 和修订号等状态字段。'],
    },
    quiz: ['历史接口有工具结果，重连后的页面没有。最短排查链是什么？',
      ['重设模型密钥', '对照历史页、SSE 与前端当前会话状态', '查看安装包签名'], 1, '同一事件可能从重放或实时两条路径进入。'],
  },
  {
    id: 'workbench', stage: 2, title: '工作台、Git 与可恢复的文件操作', minutes: 35,
    lead: '理解人操作的文件与 Git 功能，能判断哪些变化属于快照、工作树和界面持久状态。',
    features: '文件树、预览与附件｜差异审阅｜Git 状态与远端｜分支、stash、worktree、PR｜撤销｜PTY｜SQLite 草稿',
    flow: [
      ['定位工作区', 'bench', '文件、Git 和终端操作先解析会话所属工作目录，再作文件或命令检查。'],
      ['保存基线', 'checkpoint', 'Agent 的首次请求可与快照并行，工具等门闸。'],
      ['检查与恢复', 'undo', '比较该轮前后和当前文件。恢复前检查后来用户改动、范围和路径。'],
      ['保持界面状态', 'state', 'SQLite 中按客户端序号和草稿子键合并，忽略旧补丁，事务内保存。'],
    ],
    sections: [
      ['人可审阅文件、差异和预览',
        '工作台提供文件树、Markdown 源文或渲染、图片、CSV、PDF、复制路径、外部编辑器和下载。' +
        '在差异里选行可放进草稿。应用也能预览用户自己启动的本地站点；仓库 HTML 在独立来源的预览有额外边界。',
        '集成终端是用户的 PTY，可多标签、输入、调整大小和停止。它通过新进程设置控制终端。' +
        '终端输入输出与模型历史独立，想让模型阅读须明确提交。'],
      ['Git 与 worktree 各解决什么',
        'Git 面板覆盖工作区、暂存与提交差异，逐文件 stage、提交历史、分支、远端、fetch、快进 pull、push 和 stash。' +
        '推送前记录的计划包含目标分支与远端，并在动作执行时再核对。',
        'Git worktree 提供独立工作目录和 index，可共享提交对象。在不同 worktree 跑会话能减少文件冲突。' +
        '打开 PR 可走 gh 或 GitHub compare。No project 工作区独立保存，移动文件到项目不会重写既有对话。'],
      ['撤销和界面草稿是两种存储',
        'Snapshots 使用私有仓库保存逐轮文件基线。借用项目 Git 对象时依旧保持应用的快照索引独立。' +
        '还原时拒绝会覆盖用户后续修改的文件。边界、gitignore、大文件限制和失败重试都值得形成回归用例。',
        '草稿、附件选择和折叠状态会镜像到本地 SQLite。按子键合并才能同时保存两个标签不同会话的草稿；' +
        '客户端序号避免旧请求覆盖同一字段，删除也要参与版本比较。'],
    ],
    files: [pkg + 'workbench.py', pkg + 'gitflow.py', pkg + 'snapshots.py', pkg + 'terminals.py',
      pkg + 'html_preview.py',
      pkg + 'workbench_state.py', 'docs/workbench.md'],
    beginner: 11, demo: 'drafts',
    exercise: {
      task: '比较「不同会话合并」「乱序请求」「删除后迟到写」。再证明一次撤销既拒绝误覆盖，也能保留其他文件的改动。',
      command: 'uv run pytest -q tests/test_workbench.py -k "out_of_order or safe_undo_preserves_other_files"',
      checks: ['两个标签保存不同键时都保留。', '旧 seq 不能复活已删除草稿。需要保留由用户后来修改的文件。'],
    },
    quiz: ['A 标签清掉草稿后，A 更早的一次请求才抵达。哪个机制可以阻止旧草稿回来？',
      ['客户端及子键上的单调 seq', 'Agent 的 max_turns', '刷新模型目录'], 0, '删除同样写入修订记录，迟到的旧请求不再生效。'],
  },
  {
    id: 'desktop', stage: 2, title: '桌面进程、恢复与更新', minutes: 25,
    lead: '会区分 Electron 主进程、窗口桥接和 Python 服务的故障，知道桌面产物怎么构建。',
    features: 'Electron｜CLI 探测｜守护进程｜IPC 与 preload｜菜单和通知｜草稿恢复｜更新渠道｜签名与打包',
    flow: [
      ['查找 CLI', 'boot', '开发版可用工作区或选定 CLI，打包版能携带内置 CLI。'],
      ['启动服务', 'service', '与本机服务协商地址和版本，将同一个 Web 界面加载到窗口。'],
      ['恢复会话', 'restart', '重连或重启服务时保留会话，恢复本机草稿与选择。'],
      ['更新检查', 'updates', '按渠道、平台与架构选择安装产物，在界面呈现用户可选的操作。'],
    ],
    sections: [
      ['一个窗口背后有两个入口',
        'Electron 主进程负责窗口生命周期、系统菜单、目录选择、通知和本地服务管理。' +
        '|preload.js| 将少量接口桥接给应用窗口。渲染页面的大部分逻辑依旧在 |src/freehand/web/|。',
        'Python 子服务也能独立运行。排查“窗口打不开”先区分找不到 CLI、后端未启动、启动地址后认证或渲染出错。' +
        'daemon 状态文件和探活用于发现可复用服务。'],
      ['异常恢复中的数据',
        '草稿有 SQLite 持久状态，桌面还管理写出、重放、确认的恢复文件。只重启窗口时，应区分磁盘会话、未发送草稿和实时请求。' +
        '启动失败能从恢复界面重试、选择 CLI 或读取诊断，配置损坏有备份后重置的路径。',
        '更新逻辑判断签名、平台、架构、包类型和版本。开发模式无需执行正式安装更新。' +
        '发布版里的 CLI 与桌面版本要一致，避免因某端旧产物导致启动失败。'],
      ['开发与分发边界',
        '桌面开发需要 Node 与可运行的 Python CLI。发布流程包括打包 CLI、应用资源、平台目标以及安装验收。' +
        '检查 |desktop/README.md| 和 |docs/releasing.md|，用当前签名与构建设置定位具体流程。',
        '修改应用更新、启动或本地服务要验证对应 JS 合约和 Python 侧集成，视觉行为补前后对比。'],
    ],
    files: ['desktop/main.js', 'desktop/preload.js', 'desktop/recovery.js', 'desktop/updates.js', 'desktop/README.md',
      'desktop/scripts/bundle-cli.sh', 'docs/releasing.md'],
    beginner: 11,
    exercise: {
      task: '读 startServer、restartService 和 createWindow。列出白屏故障中能定位受影响进程的三个观测点。',
      command: 'cd desktop\npython3 ../.github/scripts/npm_audit.py\nnpm run test:build-deps\nnpm run test:updates',
      checks: ['可从进程退出、服务探活和渲染窗口状态确认故障边界。', '本地打包前先看版本、依赖、签名要求。'],
    },
    quiz: ['同一个显示问题同时出现在浏览器和桌面里。优先定位哪个共同部分？',
      ['Electron 更新渠道', 'Web 页面及 Controller 的事件路径', 'macOS 签名'], 1, '两端复用网页和 Python 控制层。'],
  },
  {
    id: 'protocols', stage: 2, title: 'MCP、ACP 与外部工具链', minutes: 29,
    lead: '能沿着编辑器到 Freehand 再到 MCP 服务的完整链路定位工具发现、权限与生命周期问题。',
    features: 'MCP 工具发现｜stdio 与 HTTP｜持久 MCP｜环境与参数｜ACP 的 JSON-RPC｜临时服务桥接｜Copilot 桥',
    flow: [
      ['编辑器提交', 'acp', '编辑器进程通过标准输入输出发送初始化、会话、任务与取消请求。'],
      ['加载临时服务', 'acpMcp', '连接随编辑器会话绑定，关闭后清理。'],
      ['模型调用', 'mcp', 'shell 运行 freehand mcp tools 和 call，客户端自己发 JSON-RPC。'],
      ['管理进程', 'persistent', '普通调用可临时启动。显式选择持久 stdio 时复用进程并处理连接故障。'],
    ],
    sections: [
      ['发现与调用是两步',
        '用户可配置 MCP 服务名称、启动方式、HTTP 地址与 headers 或环境引用。首条上下文只告知可用名称和命令用法。' +
        '模型想知道该服务有什么能力时再列工具，调用按 schema 传 JSON 参数。',
        '|mcp.py| 的 Client 处理初始化、分页、调用和结果组织。stdio 读取协议输出，HTTP 能处理 JSON 和事件流。' +
        '工具结果可带图像等内容，保存后供该命令输出定位。服务自身的 sampling、roots 等请求有明确支持范围。'],
      ['ACP 从相反方向接入',
        'ACP 让编辑器启动 |freehand acp| 并通过逐行 JSON-RPC 驱动会话。stdout 专供协议，诊断使用 stderr。' +
        '用户更新、工具起止、取消与历史重放映射到协议事件。',
        '编辑器提供的 MCP 配置可作用于当前会话。|acp_mcp.py| 桥接这些服务，和用户长久保存的 MCP 配置分开。' +
        '如果工具发现正常而编辑器看不到工具结果，分别检查 MCP 客户端输出、Agent 工具结果和 ACP 更新映射。'],
      ['另外一条桥是 Copilot SDK',
        'Copilot 桥负责一轮模型请求与历史导入。官方 SDK 会话拿到工具定义但不承接 Freehand 的 bash 执行。' +
        '这种隔离使可选 SDK 依赖不影响最小运行时。MCP 工具调用仍要沿 Agent 的 shell 路径观察。'],
    ],
    files: [pkg + 'mcp.py', pkg + 'acp.py', pkg + 'acp_mcp.py', pkg + 'copilot_bridge.py',
      'docs/acp.md', 'docs/copilot.md',
      'tests/test_mcp.py', 'tests/test_acp.py'],
    beginner: 12, demo: 'formats',
    exercise: {
      task: '运行已配置本地假进程的工具测试。画清编辑器请求、Agent 流程、bash、MCP JSON-RPC 和结果回路。',
      command: 'uv run pytest -q tests/test_mcp.py -k "listed_and_called_over_standard or ' +
        'reaches_a_server_with_a_command"',
      checks: ['一次模型工具调用仍叫 bash，MCP 协议在它启动的命令中发生。', '可以明确哪个进程的 stdout 必须保留给协议。'],
    },
    quiz: ['ACP 和 MCP 在 Freehand 中的连接方向分别是什么？',
      ['编辑器发任务给 Freehand；Freehand 发工具请求给外部服务',
        '两者都只负责登录', '两者自动向模型添加新工具'], 0, 'ACP 是外部客户端驱动，MCP 是 Freehand 访问工具服务。'],
  },
  {
    id: 'boundaries', stage: 3, title: '权限、可信输入与失败边界', minutes: 24,
    lead: '给一次任务画出执行身份、数据流和隔离边界，读懂 Freehand 为什么在这些地方做校验。',
    features: '工作区信任｜命令身份｜环境过滤｜路径校验｜回环和访问校验｜隔离容器｜脱敏与安全反馈',
    flow: [
      ['信任项目', 'trust', '信任影响首条会话纳入的项目指令与技能索引。'],
      ['准备环境', 'filter', '按用户设置传递或过滤环境变量。实际文件权限依旧由进程身份和操作系统决定。'],
      ['约束本机操作', 'server', '服务校验访问来源和资源范围。人操作的 Git、文件、Undo 还有自己的校验。'],
      ['隔离预览', 'preview', '预览文档使用单独的来源，使项目 HTML 与主应用会话权限分离。'],
    ],
    sections: [
      ['执行权限由哪里给出',
        '自由构造 bash 命令时，Freehand 真实运行时拥有启动用户的本机权限。工作区信任不限制 shell 文件访问。' +
        '陌生任务可放进容器或 VM，控制宿主目录挂载、网络、凭据和系统身份。',
        '用户配置可筛选敏感环境变量或设置 pre_bash hooks。这两种配置作用于指定环境和命令入口。分析保护效果时逐项说明覆盖范围。'],
      ['区分展示输入和可执行输入',
        '模型回复、命令输出和仓库文件都是需要检查的输入。Markdown 渲染、路径解析、资源票据与独立 HTML 预览，' +
        '分别处理文字、文件、浏览器资源和项目页面。遵循这些层的信任约定，UI 上的显示变化可保持本地权限边界。',
        'Git 读取路径应无副作用。涉及用户确认的提交、推送或同步时，校验计划的目标仍然匹配。' +
        '撤销与清理按路径与所有权检查，排除越界、符号链接和仍被会话引用的目录。'],
      ['最小化诊断材料',
        '报告问题时收集版本、OS、连接类型、复现步骤与小样本。上下文和 trace 可能包含用户文件、命令或环境中的私密信息。' +
        '分享前只保留必要字段。项目维护者的安全报告入口见 |SECURITY.md|。',
        '学习站用独立进程、固定用例和临时目录，真实应用的授权边界请以项目安全文档为准。'],
    ],
    files: ['docs/security.md', 'docs/container.md', pkg + 'safepath.py', pkg + 'html_preview.py',
      'tests/test_local_action_boundaries.py', 'tests/test_key_stays_with_its_service.py', 'SECURITY.md'],
    beginner: 2, demo: 'agent/invalid',
    exercise: {
      task: '在纸上画出应用本身、一个不受信任的项目文件、模型服务和 MCP 进程。标明输出会进入哪里以及谁有写权限。',
      command: 'uv run freehand doctor\nuv run pytest -q tests/test_key_stays_with_its_service.py',
      checks: ['能指出默认应用的操作系统权限边界。', '能解释预览资源、Agent 工作目录和学习站临时目录各自的范围。'],
    },
    quiz: ['未将一个目录设为可信时，直接影响什么？',
      ['项目级指令和技能是否进入首条消息', '操作系统自动创建只读容器', 'git push 自动被禁用'], 0, '项目的信任设置控制首轮上下文纳入。'],
  },
  {
    id: 'testing', stage: 3, title: '测试分层与 VS Code 实战', minutes: 32,
    lead: '从可稳定复现的现象倒推测试层，学会写一个让别人直接接手的回归测试。',
    features: 'pytest 单测｜本地假接口｜模型流与工具｜PTY｜CDP 与 Chrome｜分片 CI｜断点、条件和观察表达式',
    flow: [
      ['准备假响应', 'test', '夹具规定每次 API 响应，可以验证运行时真的发出预期请求。'],
      ['捕捉失败位置', 'loop', '在 run_turn 的出请求前后观察 items、calls、reply、resp.status。'],
      ['断言过程', 'tool', '用文件、退出码、输入回传、状态计数同时断言用户可见结果和协议契约。'],
      ['复现 CI', 'ci', '根据 core、browser、runtime/install/dependency 或 packaging 找到最小命令。'],
    ],
    sections: [
      ['如何选测试边界',
        '纯逻辑优先写函数测试，例如输出截断与阈值。需要真实流程时用 |FakeResponses| 提供本地脚本回复，' +
        'HTTP、运行时、bash 和磁盘仍然真实。跨协议用 |fake_providers.py| 与专门的协议合约覆盖。',
        '终端测试用 PTY 检查输入、光标和输出，浏览器验证 DOM、交互、可见状态与 API 路径。Chrome 驱动经 CDP 连接。' +
        '使用浏览器 fixture 的测试应归入 browser。桌面 JS 合约也有 Node 测试。'],
      ['用断点定位一次确定的失败',
        '先用 VS Code「离线 06」步进 |truncate_middle|。再用「离线 07」观察两次请求和一次 bash。' +
        '在 |run_turn| 用 |m["turn"] == 2| 的条件断点观察工具反馈，校验第二次请求的 input。',
        '「离线 08」观察推理强度校验出错时，设置与旧推理历史如何保留。' +
        '需要查真实服务时再选择 live 配置，并用可信目录和短任务控制成本。'],
      ['把证据和命令一起留给评审者',
        '先运行直接受影响的文件。|CI result| 是汇总检查，core 与 browser 分片不重叠，CI 还覆盖运行时 3.9 导入、安装和依赖。' +
        '文档快速路径和源码完整路径的可用检查组不同。',
        '复现 CI 失败要保留准确 node ID、平台与 shard。真实模型健康检查走单独的 nightly 工作流，测试夹具无需模型账号。'],
    ],
    files: ['tests/fakes.py', 'tests/fake_providers.py', 'tests/test_runtime.py', 'tests/test_web_e2e.py',
      '.vscode/launch.json', 'docs/debugging.zh-CN.md', 'docs/ci.md'],
    beginner: 14, demo: 'truncate',
    exercise: {
      task: '实现一个奇数长度的截断用例。第一次故意预期多一个尾字符，从失败输出定位；再按算法修正断言。',
      command: 'uv run pytest -q tests/test_runtime.py -k truncate_middle --suite=core\n' +
        'uv run pyflakes src tests .github/scripts',
      checks: ['用 limit=5 举例说明保留 2+3 个字符，指出省略标记不计入限制。', '静态检查无输出，新增用例可在临时目录复现。'],
    },
    quiz: ['验证第二次模型请求确实带上第一次工具输出。哪类测试最直接？',
      ['只测 JavaScript 布局', '用假模型脚本记录请求并运行真实 Agent', '只断言助理文本包含 success'], 1,
      '入站请求记录、实际文件与 meta 一起覆盖闭环。'],
  },
  {
    id: 'delivery', stage: 3, title: '基准评估、持续集成和发布', minutes: 26,
    lead: '读得懂项目报告的评测条件，也知道 Python 和桌面分发要通过什么检查。',
    features: 'Harbor｜容器运行时｜评估成本与延迟｜版本同步｜安装脚本｜PyPI｜Electron 安装包与更新',
    flow: [
      ['准备容器', 'harbor', 'Host 端上传运行时代码与单任务配置，容器运行 src/run.sh，然后汇集 meta 和产物。'],
      ['固定变量', 'provider', '比较 harness 时固定模型、任务、请求设置、平台和预算，对照任务通过率和成本。'],
      ['构建验证', 'ci', '检查静态语法、依赖、平台矩阵、Python 3.9 导入、安装冒烟与打包。'],
      ['发布', 'release', '发布复用目标提交的 CI，按项目约定产生版本化 Python 和桌面产物。'],
    ],
    sections: [
      ['同一份运行时为何需要标准库兼容',
        'Harbor adapter 把 |runtime/|、任务、配置和 prompt 送进任务容器，直接用容器的 Python 启动。' +
        '主机收集结果，运行时在容器里执行。任务依赖、文件权限和代理端点应作为实验条件记录。',
        '项目基准路线固定非流式请求、计价方式和认证来源，保证同组任务可比较。' +
        '在这条路径上不要额外加入界面依赖，也不要用个人账户配置影响实验。'],
      ['如何读论文与表格',
        'README 的比较绑定了特定模型、任务集和 harness 版本。换模型后结果可能反转。' +
        '把任务通过率、每题成本、耗时和失败类别分开，整个迁移的证据比“某一次更快”可靠。',
        '如果学习分支的 prompt 多了中文段落，入口语义和缓存可能变化。要做基准时记录提示词版本、初始上下文、模型和连接参数，' +
        '管理变量才能把差异归因给想研究的改动。'],
      ['版本与分发',
        'Python 发行包的版本、运行时 VERSION、桌面 package.json 和 lock 文件需要一致。' +
        '普通 PR 保留 CHANGELOG 给发布维护；发布流程负责版本说明、跨平台产物、安装与更新验收。',
        '项目有 CLI 的 PyPI 分发、桌面各平台打包和 GitHub Release 元数据。构建成功后还要区分打包、签名、上传和安装的结果。'],
    ],
    files: [pkg + 'integrations/harbor.py', rt + 'run.sh', 'docs/benchmarks.md', 'docs/releasing.md',
      '.github/workflows/desktop-release.yml', 'tests/test_packaging.py', 'tests/test_release_workflows.py'],
    beginner: 15,
    exercise: {
      task: '为一个工具说明改动写小实验设计，列出必须固定的变量。用本地测试检查版本和发布工作流结构。',
      command: 'uv run pytest -q tests/test_packaging.py -k versions_match\nuv run pytest -q ' +
        'tests/test_release_workflows.py',
      checks: ['能追踪到四个版本值与对应产物。', '能解释学习分支的提示词需要记录在哪一项基准条件中。'],
    },
    quiz: ['A/B 测试同时改了提示词、服务地址和任务集。怎样判断差异来自提示词？',
      ['固定其他条件，重跑可对比的任务', '看截图上哪个更快', '检查 pyflakes 通过即可'], 0, '基准评估需要控制影响结果的其他变量。'],
  },
  {
    id: 'contribute', stage: 3, title: '从问题复现到可评审的改动', minutes: 35,
    lead: '用一个真实大小的任务检验整条学习路线，从复现、定位，到写出可审阅的说明。',
    features: '上游 Issues｜从实现追测试｜小步改动｜提交与 Fork｜AI 披露和 CLA｜回归与 PR 评审',
    flow: [
      ['读分支变化', 'prompt', '检查文件是否参与模型输入。对照 study 快照与上游基线。'],
      ['最小复现', 'test', '在测试临时目录和脚本模型中固定条件，让失败能稳定重现。'],
      ['定位归属', 'observe', '先判定可观察效果属于运行时、服务商适配、会话还是界面。'],
      ['提交证据', 'ci', '圈定文件、测试、视觉证据和实际输出。上游 CI 通过后再结合评审修正。'],
    ],
    sections: [
      ['开始前先有一个具体症状',
        '在 Issues 检查是否已讨论。小修复保持单一行为，大改先提意图。报告要有版本、OS、连接类型、可复现操作、预期和实际。' +
        '先给出一条能验证的断言，然后才决定是否修改实现。',
        '练习任务可以从三条选一。维护奇数截断边界；验证 HTTP 流缺少结束事件的行为；复现删除草稿后迟到写。' +
        '先解释现行行为在什么边界已经被测试，再找真正缺失的一条可观测规则。'],
      ['控制一个差异的范围',
        '项目原则是给模型尽量小的执行框架，为使用者提供完整操控。工作台显示、导出或调试可以在界面层改。' +
        '若触及 prompt、工具说明、状态行或首条上下文，需要先沟通并准备基准证据。',
        '在自己的 Fork 创建功能分支。暂存具体文件，查看 |git diff --cached|，从未跟踪文件列表确认测试已包含。' +
        '普通 PR 按 AGENTS.md 跑相关测试；运行时还查 3.9 导入，桌面补对应审计和更新验证。'],
      ['交给评审者的是证据',
        'PR 中关联 Issue 或说明小修复理由，写改动前后、验证命令与实际输出。视觉行为附脱敏对比。' +
        '如果用过 AI，按模板披露并自己做验证。首次提交时可能收到 CLA 的提示。',
        '以评审问题能否复现为验收。说明失败从哪里来、修复为何放在这个模块、为什么断言能防回归。' +
        '用入门第 18 课填写草稿，导出后先审查再决定是否提交上游。'],
    ],
    files: ['AGENTS.md', 'CONTRIBUTING.md', '.github/pull_request_template.md', 'docs/ci.md',
      'tests/test_workbench.py'],
    beginner: 18, demo: 'drafts/delete',
    exercise: {
      task: '任选一条练习，写出复现、入口、内核不变量、测试名和 PR 草稿。能让另一位工程师只用你的草稿复现即算完成。',
      command: 'git status --short\ngit diff --check\nuv run pyflakes src tests .github/scripts',
      checks: ['本地差异只有本次相关文件。', '推导能从一条测试证据定位到一个模块，清楚说明影响和验证结果。'],
    },
    quiz: ['一个工作台显示修复顺手改了发给模型的工具描述。怎样更好地组织贡献？',
      ['把可独立验证的工作台变化单独提交，模型输入变化单独讨论',
        '只在 PR 里说两个改动都很小', '把改动都塞进 CHANGELOG'], 0, '界面证据和基准证据的验证口径不同。'],
  },
]

const learningStages = [
  {
    title: '看懂一个工具调用', tone: 0,
    outcome: '分清模型、运行框架和本机环境。先在浏览器里模拟一次，不需要准备开发环境。',
    evidence: '能指出 hello.txt 是在哪一步写出来的，并解释为什么模型只贴一段命令不会创建文件。',
    units: [1, 2],
  },
  {
    title: '跟完一次真实运行', tone: 1,
    outcome: '先跑通项目的离线用例，再打开源码，跟着一次请求观察工具执行和停止条件。',
    evidence: '对同一任务比较正常结束和只允许一轮。分别记录请求次数、退出状态和文件内容。',
    units: [3, 4, 5, 6, 'entry', 'loop', 'shell'],
  },
  {
    title: '追踪会话和模型协议', tone: 2,
    outcome: '先读第一条消息和历史文件，再理解压缩、缓存、模型协议及连接配置。',
    evidence: '能指出修改历史后下次请求会保留什么，并在两种协议里找到对应工具调用的标识。',
    units: [7, 8, 'records', 9, 'memory', 10, 'providers', 'connections'],
  },
  {
    title: '把功能放回系统架构', tone: 3,
    outcome: '从终端和浏览器追踪同一个会话，再读工作台、桌面、编辑器和外部工具。',
    evidence: '能把一个显示或草稿故障定位到事件、前端或存储，并解释该操作怎样与模型隔离。',
    units: [11, 'terminal', 'web', 'workbench', 'desktop', 12, 'protocols', 'boundaries'],
  },
  {
    title: '独立复现与验证', tone: 4,
    outcome: '用假模型服务复现故障，写出一个能捕捉回归的测试，再读懂持续集成和评估结果。',
    evidence: '亲手观察一次失败与通过，保存能让同事复现的命令、断言和输出。',
    units: [13, 14, 'testing', 15, 'delivery'],
  },
  {
    title: '准备第一次开源贡献', tone: 5,
    outcome: '从一个小问题开始，定位实现、留存测试证据，最后整理成可提交给维护者的说明。',
    evidence: '完成一份合并请求草稿。另一位工程师可以照你的步骤复现问题和验证改动。',
    units: [16, 17, 'contribute', 18],
  },
]

const learningUnits = learningStages.flatMap((stage, stageIndex) => stage.units.map(id => {
  const foundation = typeof id === 'number'
  const content = foundation ? lessons[id - 1] : modules.find(module => module.id === id)
  return { id, stageIndex, foundation, href: (foundation ? 'lesson/' : 'module/') + id,
    title: content.title, minutes: content.minutes }
}))
