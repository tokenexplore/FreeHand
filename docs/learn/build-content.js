'use strict'

const buildSteps = [
  {
    id: 'loop', title: '从零接起最小工具循环', files: ['harness.py', 'checks.py'],
    target: '给模型脚本一条用户消息。模型先请求写文件，再读取工具结果并结束。',
    sources: ['run-turn', 'submit', 'digest', 'headless-test'],
    pieces: [
      ['约定输入、动作和结果',
        '用 dict 表示消息与工具结果，用 Call 保存 call_id 与命令，用 Reply 表示文字、调用列表和是否完成。' +
        'ScriptedProvider 的 ask 在拿出一条预设回复前，深拷贝这次输入到 requests，供验收回放。'],
      ['连起来执行一次',
        'Harness.run 先追加用户条目。每圈调用 Provider，先保存回复文字，然后按顺序执行工具。' +
        '对每个工具写入 call 和 result，二者使用同一个 call_id。收到完整的纯文字后返回 Outcome。'],
      ['接上最小工具和观测',
        'fixture_harness(root) 组装两条固定回复，在 root/work 内执行写文件样例。' +
        '最初可以内存保存 items 和事件。每个事件有递增 seq，journal.after() 能取出它们。'],
    ],
    interface: `Call(call_id: str, command: str)
Reply(text: str, calls: tuple[Call, ...], complete: bool)
Provider.ask(items: list[dict]) -> Reply
Harness.run(task: str, max_turns: int = 5) -> Outcome
fixture_harness(root: Path) -> Harness`,
    expected: ['第一次请求只有用户消息。', '第二次请求带着 call 和 result，标识均为 c1。',
      '工作区实际存在 hello.txt，内容为 hello，状态为 done。'],
    original: [
      ['保留协议专有条目', '先让适配器拆出文本、工具调用和需要继续附带的推理条目。录两次请求，确认三类数据流向。',
        'tests/test_runtime.py', 'loop_runs_bash_then_finishes_and_carries_reasoning'],
      ['让一个会话接收连续提交', '把每次提交的额度与会话累计轮号拆开。提交两次，每次都应有新的额度，轮号仍继续累加。',
        'tests/test_runtime.py', 'max_turns_resets_for_each_submission_without_restarting'],
    ],
  },
  {
    id: 'tools', title: '实现命令执行、停止与诊断', files: ['harness.py', 'checks.py'],
    target: '让参数错误、非零退出、超时和达到轮数上限走四条可区分的路径。',
    sources: ['bash', 'snapshot-gate', 'shell-environment', 'model-retry'],
    pieces: [
      ['参数与执行入口',
        'FixtureTools.run 接收 Call，先从固定样例表查找命令。查不到时返回工具错误。' +
        'Popen 只运行查表得到的程序，设置已准备的 cwd、环境以及自己的进程组。'],
      ['回传完整状态',
        '把标准输出和标准错误合并，超时时终止进程组并等待退出。记录完整文件，给模型返回短文本和状态尾缀。' +
        '调用请求与进程执行分别计数，参数错不会增加 FixtureTools.started。'],
      ['限制后续请求',
        '将检查放在 ask 之前。循环用完一轮才再次比较预算。工具结果仍需先写入历史，' +
        '因此 max_turns=1 时可以看到已生成的文件，也能看到未完成下一次模型请求。'],
    ],
    interface: `FixtureTools(workdir: Path, timeout: float = 0.5)
FixtureTools.run(call: Call) -> str
FixtureTools.started: int
Outcome(status: str, turns: int, answer: str)`,
    expected: ['非法指令的执行计数为 0。', '非零退出和超时有各自的反馈。', '预算停止时保持已执行文件的证据。'],
    original: [
      ['把进程生命周期纳入取消', '为真命令增加超时、进程组回收和取消锁。用会派生子进程的命令确认两级进程都退出。',
        'tests/test_runtime.py', 'bash_timeout_kills_process_group'],
      ['让上游始终拿到工具结果', '将工具实现的异常转成可回传的文本。模型下一次请求仍应收到原 call_id 对应的结果。',
        'tests/test_runtime.py', 'a_tool_that_raises_answers_the_model_instead_of_crashing'],
      ['把完整输出留在会话里', '正文按头尾截取以控制输入成本，完整输出另存。用较短上限检查保留的字符与输出路径。',
        'tests/test_runtime.py', 'truncate_middle_keeps_head_and_tail'],
    ],
  },
  {
    id: 'history', title: '让历史可保存、可编辑、可恢复', files: ['harness.py', 'checks.py'],
    target: '重启后继续同一会话，允许缩短旧历史，同时保住当次新增的工具反馈。',
    sources: ['save-history', 'edit-history', 'repair-pairs', 'compaction-plan', 'compact-apply'],
    pieces: [
      ['把内存历史写到文件',
        '用 Transcript 保存 items。先在同一目录写临时文件，再替换正式文件。写完记录哈希和 saved_len。' +
        'Journal 按行追加事件，用它重放人类时间线。'],
      ['把文件编辑合并回内存',
        '检测字节哈希。只在变化且解析成功时替换旧前缀，加回 items[saved_len:]。' +
        'pending_edit 表示服务商尚未接纳，等下一次成功请求再更新 last_good。'],
      ['修复缺失结果并处理回退',
        '启动时检查工具配对。对缺失结果补说明，不重跑命令。服务商拒收编辑后恢复已接受的版本，' +
        '记录回退事件并重试。测试要同时断言日志和实际副作用。'],
    ],
    interface: `Transcript(root: Path)
Transcript.save(accepted: bool = False) -> None
Transcript.adopt_edit() -> str
Transcript.repair() -> int
Transcript.restore() -> bool`,
    expected: ['坏 JSON 留下旧内存历史。', '缩短前缀后，新调用与新结果仍保留。',
      '重启补齐缺结果的调用，服务商拒收会回退，已执行命令只有一次。'],
    original: [
      ['让摘要请求独立于任务提交', '先验证分割处的工具配对和推理条目，再接同一 Provider 的摘要请求与归档。',
        'tests/test_compaction.py', 'split_keeps_tool_pairs_and_native_reasoning or summary_and_continuation'],
      ['用版本条件应用摘要', '摘要在途时仍允许手工改历史。比较请求开始时的历史版本，版本变化时采用用户的新编辑。',
        'tests/test_compaction.py', 'concurrent_transcript_edit_wins'],
      ['结合真实拒绝分支回退', '在 Provider 返回无效历史错误后，找回最后接纳版本并继续。覆盖运行期间和恢复后两种场景。',
        'tests/test_runtime.py', 'api_rejected_transcript_edit_restores_last_accepted_context'],
    ],
  },
  {
    id: 'wire', title: '让运行循环适配三种模型协议', files: ['protocols.py', 'harness.py', 'checks.py'],
    target: '根据同一个工具结果构建 Responses、Chat Completions 和 Anthropic Messages 的历史。',
    sources: ['responses-send', 'digest', 'convert-provider', 'access-token'],
    pieces: [
      ['定义适配层的两个方向',
        'wire 将参考工程的历史转换成服务商格式；digest_responses 把响应拆成文本、动作和完成状态。' +
        '每个请求和结果保留同一个逻辑标识，各协议字段名可以不同。'],
      ['拿一个历史样本手算',
        'user → call(c1) → result(c1, hello)。分别写成 Responses 的 function_call_output、' +
        'Chat 的 role=tool、Messages 的 tool_result 内容块。'],
      ['用固定响应校验错误边界',
        '用截断响应测试 Reply.complete。用包含多个内容块的消息测试只聚合可见文字。' +
        '阶段验收对实际映射作断言，接入网络协议时再补流式完成条件与错误分类。'],
    ],
    interface: `wire(items: list[dict], dialect: str) -> list[dict]
digest_responses(response: dict) -> Reply`,
    expected: ['三类协议都能在输出中定位 c1。', '收到 incomplete 时保留完成状态供循环判断。'],
    original: [
      ['处理被切开的流式工具参数', '缓存同一工具调用的参数片段，只有读到完整完成事件才交给循环。断流时交给重试层。',
        'tests/test_provider_conformance.py',
        'chat_stream_handles_split_tool_args or chat_stream_raises_on_mid_stream'],
      ['用各协议原生形状保存历史', '按当前 Provider 直接保存精确历史，切换服务时再转换。先核对请求中的模型与关键选项。',
        'tests/test_provider_conformance.py', 'preserves_the_selected_effort'],
      ['单独测试认证状态轮换', '在请求层之外保存凭据。使用假认证服务替换凭据，断言新值成对落盘，终止刷新错误保留注册。',
        'tests/test_auth.py', 'refresh_rotates_tokens or terminal_refresh_error'],
    ],
  },
  {
    id: 'browser', title: '让浏览器看到同一条时间线', files: ['surfaces.py', 'protocols.py', 'checks.py'],
    target: '用本机 HTTP 启动一个固定任务，让浏览器先接事件，再续读断开的连接。',
    sources: ['controller-send', 'sse-events', 'history-page', 'open-session-web'],
    pieces: [
      ['用 Controller 隔开请求与执行',
        'Controller.start 先检查工作线程，再记下最后事件游标，让 Agent 在独立线程运行。' +
        '接口返回游标与状态，网页无需等待模型结束。'],
      ['把事件流变成明确的帧',
        '逐行读取 seq 大于游标的事件。SSE 帧由 id、event、data 和空行组成。重连使用 Last-Event-ID。' +
        '参考工程在任务结束时关闭连接，Freehand 实际使用长连接、发布队列、历史分页与重放缓存。'],
      ['浏览器只消费约定的事件',
        'POST /run 启动，GET /events?after=游标接收事件。视图更新用 textContent。' +
        '收到 finish 后关闭连接，允许下一次运行。'],
    ],
    interface: `Controller.start() -> int | None
Controller.events(cursor: int) -> Iterable[dict]
make_server(root: Path, port: int = 0) -> ThreadingHTTPServer`,
    expected: ['事件包含两次 model_call 和中间一组 tool_start / tool_end。',
      '以倒数第二条事件为游标重连，只收到 finish。'],
    original: [
      ['把状态绑定到具体会话', '增加会话 id 和启动、发送、读回入口。先测试完整往返，再让界面按请求身份丢弃过时响应。',
        'tests/test_server.py', 'session_is_created_run_and_read_back_through_the_api'],
      ['把浏览器授权与文件资源授权分开', '普通 API 检查本机服务令牌。附件用受限资源票据，验证票据只在资源路由有效。',
        'tests/test_server.py',
        'only_the_page_that_holds_the_token or short_lived_ticket_authorizes_only_asset_routes'],
      ['处理中断期间的新输入', '会话停止与排队发生重叠时，把来不及投递的用户输入交回界面。用同一端到端样例检查。',
        'tests/test_server.py', 'turn_is_stopped_and_a_message_sent_meanwhile_is_given_back'],
    ],
  },
  {
    id: 'workspace', title: '用三份文件状态实现撤销', files: ['workspace.py', 'checks.py'],
    target: '既能撤销 Agent 写入，也能保护用户后来写的文件和草稿。',
    sources: ['snapshot-gate', 'snapshot-undo', 'draft-patch', 'git-push-plan'],
    pieces: [
      ['保留轮前与轮后的快照',
        'Workspace.snapshot 读取教学范围的文件。before 和 after 中值不同的文件是本轮影响范围，' +
        '当前值与 after 不同时先报告冲突。确认没有冲突后再恢复 before。'],
      ['让修改/删除参与同一个版本规则',
        '把草稿存进 SQLite，以 client 和 session 记录 seq。在一个事务内验证旧值、更新修订和保存或删除草稿。' +
        '删除也留住修订记录，旧请求不能重建数据。'],
      ['复现一个冲突与一个独立改动',
        '在 undo 之前修改同一个文件，应拒绝。改另一个文件，应允许恢复 Agent 改动且保留这份输入。' +
        '两个标签写不同等待草稿时都应保留。'],
    ],
    interface: `Workspace.snapshot() -> dict[str, str | None]
Workspace.undo(before: dict, after: dict) -> dict
Drafts.patch(client: str, session: str, seq: int, text: str | None) -> bool`,
    expected: ['用户改过同一个文件时可看到冲突证据。',
      '较旧的补丁晚到时不会恢复已删除的草稿。'],
    original: [
      ['以工作树差异记录文件变更', '为新增、删除、修改和嵌套仓库保留各自基线。撤销时先核对本轮归属，再处理局部冲突。',
        'tests/test_snapshots.py', 'undo_restores_modified_deleted_and_removes_added_files or undo_keeps_a_later_edit'],
      ['让草稿所有标签都使用同一存储', '把草稿放在服务端，切端口时仍读同一数据。分别测试两标签各写一份、晚到的退出写入。',
        'tests/test_workbench.py', 'state_survives_server_ports or out_of_order_unload_writes'],
      ['把显式 Git 操作接入页面', '先生成明确目标的变更计划，再对隔离工作树和本地临时远端测试操作结果。',
        'tests/test_workbench.py', 'git_operations_and_isolated_worktree'],
    ],
  },
  {
    id: 'protocols', title: '接上外部工具与编辑器会话', files: ['protocols.py', 'harness.py', 'checks.py'],
    target: '分别做一条工具发现及调用，以及一条编辑器到智能体的会话链路。',
    sources: ['mcp-client', 'acp-dispatch', 'context', 'controller-send'],
    pieces: [
      ['先写通用 JSON-RPC 封包',
        '校验 jsonrpc、method 和 params。成功或失败都带回应的 id，通知没有 id，调用方不等待对应回应。'],
      ['给 MCP 一个可发现的工具',
        '固定工具名单通过 tools/list 提供。tools/call 传 name 和 arguments，返回结构化内容。' +
        '参考工程用本地对象验证协议，生产实现再接 stdio 或 HTTP 并补初始化、分页、连接生命周期。'],
      ['给 ACP 一个可确认的会话',
        'session/new 生成独立会话。session/prompt 选择 sessionId、运行固定任务、发送 session/update，' +
        '最后用对应的请求 id 返回停止原因。重复提交的工具调用标识不能冲突。'],
    ],
    interface: `dispatch_rpc(request: dict, dispatch) -> dict | None
DemoMCP.handle(method: str, params: dict) -> dict
DemoACP.handle(method: str, params: dict) -> dict`,
    expected: ['工具列表可发现 greet，并能通过调用 id 取得问候结果。',
      '同一教学会话可完成两次提交，通知与最终响应各属自己的身份。'],
    original: [
      ['让 MCP 真的通过外部进程传输', '实现 initialize、工具发现和调用的顺序。用进程夹具检查输入输出，再换 HTTP 测相同动作。',
        'tests/test_mcp.py', 'tools_are_listed_and_called'],
      ['让模型通过命令使用 MCP', '给会话说明命令和可用服务，在历史中检查实际由 shell 运行的 MCP 命令和结果。',
        'tests/test_mcp.py', 'model_reaches_a_server_with_a_command'],
      ['给 ACP 补保存、重开和取消', '沿编辑器请求 id 打开透传事件、取消正在执行的命令和重新加载会话。',
        'tests/test_acp.py', 'prompt_bash_stream_and_reload or cancel_running_command_and_continue'],
    ],
  },
  {
    id: 'assemble', title: '组装入口、保存产物并接入测试', files: ['checks.py', 'harness.py', 'surfaces.py'],
    target: '拿你自己的工程跑全套验收，定位一次可发布实现所需要的附件和后续扩展。',
    sources: ['entry-print', 'create-session', 'terminal-entry', 'start-desktop', 'desktop-restart',
      'harbor-run', 'ci-scope'],
    pieces: [
      ['从一个入口生成会话和证据',
        '给命令行和浏览器准备共用的会话目录，保留 transcript、journal、最后可接纳的历史和工具输出。' +
        '命令完成后重开目录，核对历史还能读回并且工具调用有配对。'],
      ['开一个真正的本机页面',
        '运行 python3 surfaces.py --port 18766。点击运行，在浏览器里观察同一个参考 Harness 发布的事件。' +
        '此入口使用临时目录。要学习桌面层，接下来沿原项目用 Electron 查找并启动同一个 Web 服务。'],
      ['为后续扩展守住接口',
        '运行全部验收。后续接真实模型、启动终端、独立工作树、桌面更新或容器评测时，' +
        '保留相同的输入、配对、退出语义和可回放日志，再增加对应的集成测试。'],
    ],
    interface: `python3 checks.py all
python3 surfaces.py --port 18766`,
    expected: ['全部阶段可在无账号的环境运行。', '临时目录中有历史、运行事件和真实工具生成的 hello.txt。',
      '重开有效会话无需补结果，浏览器能收到最终事件。'],
    original: [
      ['为终端保留一条独立输入通道', '让界面先处理斜杠命令，普通文本才提交给同一个会话。用测试驱动器模拟打错命令。',
        'tests/test_terminal.py', 'mistyped_command_is_not_sent_to_the_model'],
      ['让桌面壳管理 Web 服务进程', '解析后端启动输出，把地址交给窗口。让测试中的后端失联，验证停止旧进程并重新连接。',
        'tests/test_desktop_workbench.py', 'desktop_source_ui_and_cli_selection or desktop_service_recovery'],
      ['固定评测容器的最小运行包', '复用运行时和提示词，让容器只依赖会话配置和启动脚本。用包路径断言锁定实际上传入口。',
        'tests/test_runtime.py', 'harbor_adapter_points_at_the_packaged_runtime'],
      ['让合入检查结论可解释', '使用路径范围决定检查矩阵。只有在每个预期检查都有合格结果时给出通过结论。',
        'tests/test_ci.py', 'docs_only_changes_skip_heavy_checks or full_ci_fails_closed'],
    ],
  },
]
