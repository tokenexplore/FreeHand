'use strict'

// Each capability points to a breakpoint, module, and end-to-end workflow.
const capabilities = [
  {
    id: 'run', title: '启动与会话', rows: [
      ['入口与安装', 'freehand、python -m freehand、uv tool 安装和源码开发入口。', 'cli', 'entry', 'launch', 'entry-print'],
      ['脚本模式', '-p、-p -、--json，分别处理任务参数、标准输入和逐行事件。', 'cli', 'terminal', 'script', 'headless-entry'],
      ['恢复和分叉', '-c、--resume、--fork。检查同一目录的会话选择与复制边界。', 'start', 'records', 'record', 'fork-session'],
      ['会话列表、清理和导出', 'sessions、gc、HTML export、Trash、归档和恢复。', 'export', 'records', 'record', 'export-session'],
      ['环境自检和本地统计', 'doctor、status、trace、stats。定位配置、历史请求和费用记录。', 'trace', 'records', 'usage', 'doctor-command'],
      ['更新 CLI', 'update 根据安装方式执行相应升级路径。', 'cli', 'delivery', 'harbor-release', 'cli-update'],
      ['用户指令与项目说明', 'AGENTS.md、skills、用户消息型命令和信任状态。', 'first', 'entry', 'launch', 'context'],
    ],
  },
  {
    id: 'runtime', title: '执行与上下文', rows: [
      ['Agent 循环', '单次提交中迭代调用模型、分派工具、追加结果，直到回复或停止。', 'loop', 'loop', 'tool', 'run-turn'],
      ['bash 参数与超时', '校验 command 和 timeout_s。检查进程组、cwd、stderr/stdout 与退出码。', 'tool', 'shell', 'shell', 'bash'],
      ['环境变量和 hooks', '过滤传给本地命令的环境，可运行用户设置中的 pre_bash 和 post_bash。', 'filter', 'shell', 'trust', 'hook-event'],
      ['工具日志与截断', '完整输出落盘。模型拿到保留首尾的文本、路径和运行状态。', 'tool', 'shell', 'shell', 'truncate-output'],
      ['等待、引导和取消', '排队、下一步交付或支持协议下的引导。停止协调网络和命令取消。', 'interrupt', 'loop', 'stop', 'queue-input'],
      ['工具结果修复', '进程中断后补齐缺失结果。恢复不会擅自重放工具。', 'repair', 'records', 'record', 'repair-pairs'],
      ['编辑工作历史', '用哈希识别编辑。校验结构、合并当前 tail、符合条件时回到 last_good。', 'edit', 'memory', 'history-edit', 'edit-history'],
      ['摘要与窗口兜底', '解析阈值和预留，将较早历史摘要，保存最近的足够上下文。', 'threshold', 'memory', 'context-limit', 'compact-apply'],
      ['附图与路径冻结', '读取本地图片，稳定发送历史中引用的内容，控制发送体积。', 'loop', 'memory', 'attachments', 'image-freeze'],
      ['用量、状态和预算', '轮次、输入、缓存、输出、费用和耗时。预算决定任务是否继续。', 'loop', 'records', 'usage', 'account-usage'],
      ['缓存保活', '长时间 Anthropic 命令期间，受预算控制的缓存刷新。', 'cache', 'memory', 'context-limit', 'cache-wait'],
    ],
  },
  {
    id: 'models', title: '模型、连接与协议', rows: [
      ['Provider 原生格式', 'Responses、Chat、Anthropic 的消息、工具和推理块。', 'provider', 'providers', 'responses', 'digest'],
      ['流与重试', 'SSE、WebSocket、JSON，分类处理限流、断流、等待与校验错误。', 'send', 'providers', 'responses', 'model-retry'],
      ['模型切换', '重新解析模型能力，转换会话历史和图片说明。', 'convert', 'providers', 'connections', 'session-model'],
      ['登录和凭据', 'login、logout、status 连接 ChatGPT、API key 或可选 Copilot。',
        'auth', 'connections', 'signin', 'browser-signin'],
      ['命名连接和目录', 'models、--sync，连接元数据、窗口、模型标签和连接健康检查 check。',
        'activate', 'connections', 'connections', 'model-catalog'],
      ['兼容网关与云接口', 'API 地址、请求额外字段、服务层级、代理及对应的认证方式。', 'keys', 'connections', 'connections', 'gateway-route'],
      ['Copilot 桥', '启动可选 SDK 进程，为本次推理导入历史与声明式工具。', 'copilot', 'connections', 'copilot', 'copilot-send'],
      ['MCP 发现和调用', '从 bash 使用 mcp tools / call。支持 stdio、HTTP 或显式持久进程。', 'mcp', 'protocols', 'mcp', 'mcp-client'],
      ['ACP 编辑器驱动', '经 stdio JSON-RPC 跑新任务、加载会话、通知工具事件和处理中断。', 'acp', 'protocols', 'acp', 'acp-turn'],
    ],
  },
  {
    id: 'surface', title: '终端、Web 和桌面', rows: [
      ['交互式终端', '输入补全、历史搜索、Markdown、折行、主题、鼠标和编辑器往返。', 'toolkit', 'terminal', 'terminal', 'terminal-input'],
      ['终端斜杠命令', '调整模型和 effort，编辑上下文，查看差异、切换会话、管理 MCP 和登录。', 'term', 'terminal', 'terminal', 'terminal-handle'],
      ['本地 Web API', '会话、文件、工作台和设置请求。启动令牌和有范围的资源票据。', 'server', 'web', 'web-open', 'web-authorize'],
      ['异步消息与停止', '发送、steer、queue、undo 和停止。当任务运行时仍能接收界面操作。', 'controller', 'web', 'stop', 'web-stop'],
      ['历史分页和同步', 'journal 重放、SSE、长会话增量历史与多标签页同步。', 'history', 'web', 'web-stream', 'history-page'],
      ['附件、显示与帮助提示', '消息附图、文件卡片、Markdown、代码块与可选后续问题建议。', 'frontend', 'web', 'attachments', 'client-attachments'],
      ['活动、搜索与个性化', '未读与失败会话、重新打开项目、国际化、主题、密度和快捷键设置。', 'frontend', 'web', 'drafts', 'client-display'],
      ['窗口、本地服务与恢复', 'Electron 启动、CLI 查找、IPC、桌面草稿、通知和恢复。', 'restart', 'desktop', 'desktop', 'desktop-window'],
      ['桌面更新', '检查可用版本和对应包，选择渠道并处理安装要求。', 'updates', 'desktop', 'update', 'desktop-updates'],
    ],
  },
  {
    id: 'files', title: '工作台、文件与边界', rows: [
      ['项目与无项目会话', '关联会话与目录，迁移文件，保留或清理不再引用的工作区。', 'bench', 'workbench', 'files', 'workspace-promote'],
      ['文件树与附件预览', '浏览文件，查看图像、文本、Markdown、PDF、CSV，复制路径和下载。', 'bench', 'workbench', 'files', 'workspace-files'],
      ['差异与编辑器联动', '按轮或按文件查看变更，选行加到草稿，定位外部编辑器文件及行号。', 'bench', 'workbench', 'files', 'workspace-control'],
      ['分支、远端、暂存和提交', '状态读取、切换、新建、合并、stash、fetch、快进 pull、push 与 PR 入口。', 'push', 'workbench', 'git', 'git-actions'],
      ['worktree 隔离', '创建分支与独立工作目录，验证清理前的工作树状态。', 'bench', 'workbench', 'git', 'worktree-create'],
      ['逐轮快照与 rewind', '建立基线和完成快照，预览变化，保护后来修改。', 'undo', 'workbench', 'undo', 'rewind-session'],
      ['集成终端', '专属 PTY 的输入、尺寸、终止及标签页。每个进程与自己的工作区绑定。', 'bench', 'workbench', 'pty', 'workspace-terminal'],
      ['独立预览', '对用户启动的站点或文档预览，检查隔离来源和文件访问范围。', 'preview', 'boundaries', 'files', 'preview-origin'],
      ['草稿与界面偏好', 'SQLite 键值持久化、事务、客户端 seq 和子键合并。', 'state', 'workbench', 'drafts', 'draft-patch'],
      ['信任与隔离运行', '信任决定注入内容。可信用户设置、容器和本机权限各有明确作用域。', 'trust', 'boundaries', 'trust', 'trust-write'],
    ],
  },
  {
    id: 'maintain', title: '开发、验证与分发', rows: [
      ['离线运行时测试', '脚本假服务固定响应，实跑进程与磁盘，检查实际请求。', 'test', 'testing', 'regression', 'headless-test'],
      ['VS Code 调试', '使用 study 分支增加的八个启动场景，复现首轮、工具、恢复与错误。', 'loop', 'testing', 'regression', 'fake-service'],
      ['集成测试与 CI', 'PTY、CDP、浏览器、平台分片、Python 运行时导入和 Electron 合约。', 'ci', 'testing', 'regression', 'ci-shards'],
      ['Harbor 基准', '在任务容器运行同一运行时，采集任务完成、用量和产物。', 'harbor', 'delivery', 'harbor-release', 'harbor-run'],
      ['版本、安装与更新', 'Python 打包、安装脚本、桌面包、版本对齐和发布工作流。', 'packaging', 'delivery', 'harbor-release', 'release-package'],
      ['开源贡献', 'Issue、复现、改动范围、回归证据、AI 披露与 CLA。', 'ci', 'contribute', 'contribute', 'ci-scope'],
    ],
  },
]

function capabilityPage(id) {
  const group = capabilities.find(section => section.id === id) || capabilities[0]
  const total = capabilities.reduce((n, section) => n + section.rows.length, 0)
  return `<section class="engineering capability-page">
    ${pageHead('list', '功能索引', '按使用场景查找 ' + total + ' 项能力，进入实现入口或对应的工程模块。')}
    <div class="refs"><a href="#architecture">按源码文件浏览 ${icon('right', 14)}</a>
      <a href="#terms">术语表 ${icon('right', 14)}</a></div>
    <div class="groups">${capabilities.map(section => `<a href="#features/${section.id}"
      class="${group === section ? 'active' : ''}" aria-current="${group === section ? 'page' : 'false'}">
      ${section.title}</a>`).join('')}</div>
    <div class="panel capability-list">
      ${group.rows.map(([name, description, key, moduleId, flowId, methodId]) => `<article>
        <h2>${name}</h2><p>${description}</p>
        <div>${anchorLink(key)}
          <a href="#deep/${methodId}/1/${flowId}">精读实现 ${icon('code', 14)}</a>
          ${workflowLink(workflowFor(flowId), '查看完整流程')}
          <a href="#module/${moduleId}">研读与实践 ${icon('go', 14)}</a></div>
      </article>`).join('')}
    </div>
  </section>`
}
