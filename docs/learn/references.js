'use strict'

const studyRepo = 'https://github.com/tokenexplore/FreeHand'
const studyRevision = '54f5506df2f1f4bf42f6023163c79ec137fb2423'
const pkg = 'src/freehand/'
const rt = pkg + 'runtime/'
const web = pkg + 'web/'

function studyURL(path, line) {
  return studyRepo + '/blob/' + studyRevision + '/' + path + (line ? '#L' + line : '')
}

// Each anchor locates a concrete breakpoint on the annotated study snapshot.
const anchors = {
  cli: [pkg + 'cli.py', 'main', 2298],
  settings: [pkg + 'session.py', 'load_settings', 241],
  first: [pkg + 'session.py', 'context_block', 1884],
  prompt: [pkg + 'prompt.md', '系统提示词'],
  loop: [rt + 'agent.py', 'Agent.run_turn', 3317],
  call: [rt + 'agent.py', 'Agent.call_model', 2247],
  send: [rt + 'providers.py', 'Responses.send', 596],
  tool: [rt + 'agent.py', 'Agent.tool_bash', 2775],
  interrupt: [rt + 'agent.py', 'Agent.cancel', 1363],
  filter: [rt + 'shellenv.py', 'filter_env', 26],
  start: [rt + 'agent.py', 'Agent.start', 3151],
  submit: [rt + 'agent.py', 'Agent.submit', 3237],
  save: [rt + 'agent.py', 'Agent.save_transcript', 1757],
  edit: [rt + 'agent.py', 'Agent.load_transcript_if_edited', 1783],
  repair: [rt + 'agent.py', 'Agent.repair_tool_pairs', 1696],
  summarize: [rt + 'agent.py', 'Agent.compact_context', 2582],
  threshold: [rt + 'compaction.py', 'threshold', 172],
  cache: [rt + 'providers.py', 'Anthropic.keepalive', 3049],
  trace: [rt + 'calltrace.py', 'Trace', 99],
  export: [pkg + 'export.py', 'export_html', 491],
  provider: [rt + 'providers.py', 'Provider 的接口', 9],
  convert: [rt + 'providers.py', 'convert', 3657],
  keys: [rt + 'providers.py', 'key_env', 3690],
  auth: [rt + 'auth.py', 'Store.access_token', 381],
  activate: [pkg + 'connections.py', 'activate', 113],
  term: [pkg + 'ui.py', '终端交互入口'],
  toolkit: [pkg + 'tui.py', '终端布局与输入'],
  controller: [pkg + 'control.py', 'Controller.send', 1188],
  history: [pkg + 'control.py', 'HistoryIndex', 165],
  observe: [pkg + 'control.py', 'Controller.observe', 1000],
  server: [pkg + 'server.py', 'Handler', 1436],
  frontend: [web + 'app.js', '浏览器应用'],
  boot: ['desktop/main.js', 'findFreehand', 30],
  service: ['desktop/main.js', 'startServer', 91],
  restart: ['desktop/main.js', 'restartService', 363],
  updates: ['desktop/updates.js', 'createUpdates', 68],
  desktop: ['desktop/README.md', '桌面开发说明'],
  bench: [pkg + 'workbench.py', 'Workbench', 715],
  state: [pkg + 'workbench_state.py', 'patch', 64],
  checkpoint: [pkg + 'snapshots.py', 'Snapshots.checkpoint_async', 435],
  undo: [pkg + 'snapshots.py', 'Snapshots.undo', 830],
  push: [pkg + 'gitflow.py', 'push_plan', 314],
  preview: [pkg + 'html_preview.py', '隔离预览'],
  trust: [pkg + 'session.py', 'set_trust', 1700],
  mcp: [pkg + 'mcp.py', 'Client.call', 526],
  persistent: [pkg + 'mcp.py', 'PersistentClient', 822],
  acp: [pkg + 'acp.py', 'Server', 437],
  acpMcp: [pkg + 'acp_mcp.py', '会话级 MCP 接入'],
  copilot: [rt + 'providers.py', 'Copilot.send', 3179],
  harbor: [pkg + 'integrations/harbor.py', 'FreehandAgent.run', 250],
  test: ['tests/test_runtime.py', '测试实际工具闭环', 48],
  ci: ['.github/workflows/ci.yml', 'GitHub CI'],
  packaging: ['pyproject.toml', 'Python 包入口与依赖'],
  release: ['.github/workflows/release.yml', 'CLI 发布'],
}

const appendices = [
  ['上手操作', ['README.zh-CN.md', 'docs/usage.md', 'docs/config.md', 'docs/debugging.zh-CN.md', '.vscode/launch.json']],
  ['服务商与协议', ['docs/gateway.md', 'docs/copilot.md', 'docs/acp.md', 'docs/container.md']],
  ['人在界面中操作', ['docs/web-ui.md', 'docs/workbench.md', 'desktop/README.md', 'docs/security.md']],
  ['开发与发布', ['CONTRIBUTING.md', 'AGENTS.md', 'docs/ci.md', 'docs/benchmarks.md', 'docs/releasing.md',
    'CHANGELOG.md', 'SECURITY.md', 'SUPPORT.md', 'CODE_OF_CONDUCT.md', '.github/pull_request_template.md']],
]

const extensionIndex = [
  ['桌面与本地服务', 'Electron 启动、窗口权限、草稿恢复、更新与各平台打包。', [
    ['desktop/main.js', '入口、IPC 与进程'], ['desktop/preload.js', '受限窗口桥接'],
    ['desktop/development.js', '开发模式路径'], ['desktop/recovery.js', '草稿恢复协议'],
    ['desktop/updates.js', '候选发布与安装'], ['desktop/notice.js', '桌面提醒界面'],
    ['desktop/notice-preload.js', '提醒窗口能力'], ['desktop/notice-sound.js', '已有提示音逻辑'],
    ['desktop/notice.html', '提醒窗口资源'], ['desktop/bundle_entry.py', '打包入口与 CA 配置'],
    ['desktop/scripts/bundle-cli.sh', '构建随应用分发的 CLI'],
    ['desktop/scripts/release-updates.js', '分发更新索引'], ['desktop/scripts/dev-app.js', '本地开发启动'],
    ['desktop/scripts/render-icons.py', '图标构建'], ['desktop/package.json', '构建目标与 Electron 依赖'],
  ]],
  ['安装、构建与发布', 'Python 包、桌面安装包与 CI 流水线。', [
    ['install.sh', '安装入口'], ['pyproject.toml', '依赖与 CLI 映射'], ['uv.lock', 'Python 依赖锁定'],
    ['.github/workflows/ci.yml', '按变更与平台调度检查'], ['.github/workflows/nightly-live.yml', '真实服务定时巡检'],
    ['.github/workflows/desktop-release.yml', '桌面产物和更新渠道'],
    ['.github/workflows/release.yml', 'PyPI 发布'], ['.github/workflows/pr-hygiene.yml', 'PR 检查'],
    ['.github/scripts/ci.py', '分类与分片'], ['.github/scripts/npm_audit.py', '桌面依赖检查'],
  ]],
  ['验证夹具', '从模拟接口和终端驱动走到浏览器与跨平台测试。', [
    ['tests/fakes.py', 'Responses API 场景与会话样本'], ['tests/fake_providers.py', '跨协议假响应'],
    ['tests/fake_ws.py', 'WebSocket 夹具'], ['tests/test_runtime.py', '工具、回退和恢复'],
    ['tests/test_providers.py', '服务商行为'], ['tests/test_interactive.py', '真实终端交互'],
    ['tests/repl_driver.py', 'PTY 驱动终端'], ['tests/test_web_e2e.py', 'Chrome + CDP 驱动网页'],
    ['tests/test_workbench.py', '工作台 API 合约'], ['tests/test_learn.py', '课程浏览器行为'],
  ]],
  ['元数据与素材生成', '模型能力、价格、品牌、文件图标和静态资源。', [
    [pkg + 'prompt.md', '模型系统提示词'], [pkg + 'model-metadata.json', '内建模型窗口和费率'],
    [pkg + 'model-icons.json', '模型图标映射'], ['scripts/model-icons.py', '模型图标生成'],
    ['scripts/model-metadata.py', '模型元数据生成'], ['scripts/file-icons.mjs', '文件图标生成'],
    ['docs/assets/src/readme-header-benchmarks.html', '静态基准图设计'],
    [web + 'file-icons.LICENSE', '第三方资源许可'], ['THIRD_PARTY_NOTICES.md', '第三方声明'],
  ]],
]

const protocolReading = [
  ['MDN · Server-Sent Events',
    'https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events/Using_server-sent_events'],
  ['Git · worktree', 'https://git-scm.com/docs/git-worktree'],
  ['ACP · 协议概览', 'https://agentclientprotocol.com/protocol/v1/overview'],
  ['MCP · 架构概览', 'https://modelcontextprotocol.io/docs/learn/architecture'],
]

const studyCommits = [
  ['07df3dc', '2026-12-18', '第一版离线学习营',
    '新增 18 节课、循环实验室、源码链接和 PR 草稿。课程链接固定到上游 3a712af。', ['#foundation', '#lab/sim']],
  ['9904e5a', '2026-12-19', '中文源码注释与模块导读',
    '为 70 个代码文件补中文说明。新增 7 篇架构导读、模块目录、站内搜索和对应的浏览器测试。', ['#architecture']],
  ['e5a5160', '2026-12-19', 'VS Code 调试学习路线',
    '新增中文调试手册和 8 个 F5 启动配置。5 个连接真实模型，3 个通过 pytest 进行离线复现。', ['#module/entry']],
  ['54f5506', '2026-12-21', '运行时研读笔记与提示词',
    'Agent 初始化、计数和错误分支补了笔记及 docstring 换行。prompt.md 的中文段落会进入后续新会话的模型请求。',
    ['#module/loop', '#module/memory']],
]

// Selected lines from the study snapshot, with full-line comments omitted.
const pinnedExcerpts = {
  first: [1891, 1904, [
    "parts = [f\"<environment>\\n{environment(cwd)}\\n</environment>\"]",
    "mine = user_file()",
    "for f, tag in ([(mine, \"user_instructions\")] if mine else []) + [",
    "        (f, \"project_instructions\") for f in (project_files(cwd) if project else [])]:",
    "    text = f.read_text(encoding=\"utf-8\", errors=\"replace\")",
    "    if len(text) > max_chars:",
  ].join('\n')],
  loop: [3343, 3358, [
    "m = self.meta",
    "",
    "if m[\"turn\"] - start_turn >= int(self.cfg.get(\"max_turns\") or 10**9):",
    "    return \"stopped_max_turns\", f\"max_turns={self.cfg.get('max_turns')} reached\"",
    "",
    "if self.cfg.get(\"max_cost_usd\") and m[\"cost_usd\"] >= float(self.cfg[\"max_cost_usd\"]):",
    "    return \"stopped_max_cost\", f\"max_cost_usd={self.cfg.get('max_cost_usd')} reached\"",
  ].join('\n')],
  tool: [2777, 2798, [
    "gate = self.tools_gate",
    "while gate is not None and not gate.wait(0.2):   # no command before the snapshot it could be undone to",
    "    self._check_cancel()",
    "cmd = str(args.get(\"command\") or \"\")",
    "raw_timeout = args.get(\"timeout_s\") if args.get(\"timeout_s\") is not None else (",
    "    self.cfg.get(\"bash_timeout_s\") or 120)",
    "try:",
    "    timeout = int(float(raw_timeout))",
    "except (TypeError, ValueError):",
    "    return f\"bash: timeout_s must be a number of seconds, got {json.dumps(raw_timeout)[:200]}; " +
      "the command was not run\"",
    "if timeout < 1 or timeout > 86400:",
    "    return f\"bash: timeout_s must be between 1 and 86400 seconds, got {timeout}; the command was not run\"",
  ].join('\n')],
  save: [1765, 1778, [
    "raw = write_json(self.h / \"transcript.json\", {\"items\": self.items})",
    "self.saved_bytes = len(raw)",
    "self.transcript_sha = sha(raw)",
    "self.saved_len = len(self.items)",
    "self.meta[\"transcript_sha\"] = self.transcript_sha",
    "if good and not self.edited_pending:",
    "    shutil.copyfile(self.h / \"transcript.json\", self.state_dir / \"transcript.last_good.json\")",
  ].join('\n')],
  edit: [1824, 1838, [
    "old = self.items[:before]",
    "self.trace.edit(self.meta[\"turn\"], when, old, items)",
    "self.items = items + tail",
    "self.transcript_sha = sha(raw)",
    "self.edited_pending = True",
    "self.meta[\"transcript_edits\"] += 1",
    "kept = f\"; the {len(tail)} items of the current turn were appended after them\" if tail else \"\"",
  ].join('\n')],
  repair: [1699, 1710, [
    "added = self.provider.pair_calls(self.items, NO_RESULT)",
    "if added:",
    "    self.notes.append(f\"[harness] {added} tool call(s) had no result because the agent process stopped \"",
    "                      \"before they returned; each got an error result. Re-run them if still needed.\")",
    "    self.journal(\"tool_result_repair\", added=added)",
    "    self.save_transcript()",
    "    self.save_meta()",
  ].join('\n')],
  threshold: [174, 185, [
    "fixed = resolved[\"threshold_tokens\"]",
    "window = cfg.get(\"context_window\")",
    "if isinstance(window, int) and window > 0:",
    "    limit = max(1, window - resolved[\"reserve_tokens\"])",
    "    return min(fixed, limit) if fixed is not None else limit",
    "return fixed",
  ].join('\n')],
  summarize: [2585, 2601, [
    "before = _compaction.context_tokens(self)",
    "limit = _compaction.threshold(self.cfg, opts if opts[\"enabled\"] else {**opts, \"threshold_tokens\": None})",
    "if not force and (limit is None or before <= limit):",
    "    return False",
    "prepared = _compaction.prepare(self.items, opts[\"keep_recent_tokens\"])",
    "if prepared is None:",
    "    return False",
  ].join('\n')],
  provider: [428, 430, [
    "def tool_result(self, call_id: str, output: str) -> dict[str, Any]:",
    "    return {\"type\": \"function_call_output\", \"call_id\": call_id, \"output\": output}",
  ].join('\n')],
  convert: [3665, 3672, [
    "to_resp = {RESPONSES: lambda x: x, ANTHROPIC: to_responses,",
    "           CHAT: chat_to_responses, COPILOT: chat_to_responses}.get(src)",
    "from_resp = {RESPONSES: lambda x: x, ANTHROPIC: to_anthropic,",
    "             CHAT: responses_to_chat, COPILOT: responses_to_chat}.get(dst)",
    "return from_resp(to_resp(items)) if to_resp and from_resp else None",
  ].join('\n')],
  keys: [3696, 3703, [
    "if named:",
    "    return str(named)",
    "own = str(provider.api_base or \"\").rstrip(\"/\")",
    "return provider.api_key_env if own and str(cfg.get(\"api_base\") or own).rstrip(\"/\") == own else None",
  ].join('\n')],
  controller: [1574, 1584, [
    "try:",
    "    status, summary = self.agent.submit(text, [p for p in parts if p], clear_cancel=False, on_cancel=stopped)",
    "except (Cancelled, KeyboardInterrupt):",
    "    self._said = \"\"",
  ].join('\n')],
  state: [123, 138, [
    "for name, item in value.items():",
    "    if not newer(key + \"\\x1f\" + name):",
    "        continue",
    "    if item is None:",
    "        merged.pop(name, None)",
    "    else:",
    "        merged[name] = item",
    "value = json.dumps(merged, ensure_ascii=False)",
  ].join('\n')],
  mcp: [526, 528, [
    "def call(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:",
    "    return self.request(\"tools/call\", {\"name\": tool, \"arguments\": arguments})",
  ].join('\n')],
  test: [48, 54, [
    "def test_loop_runs_bash_then_finishes_and_carries_reasoning(tmp_path):",
    "    srv = FakeResponses([",
    "        [say(\"Let me create the file.\"), call(\"bash\", 1, command=\"echo hello > hello.txt && cat " +
      "hello.txt && ls\")],",
    "        [say(\"hello.txt written\")],",
    "    ])",
    "    try:",
    "        h = make_session(tmp_path, srv.url + \"/v1\")",
  ].join('\n')],
}
