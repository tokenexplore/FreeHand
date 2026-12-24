'use strict'

// 模块路径只用于定位文件；导读不绑定会随注释变化的行号。
const moduleNotes = [
  {
    "path": "__init__.py",
    "title": "包与版本",
    "role": "导出 Freehand 的包版本，供命令行、打包系统和界面查询。",
    "flow": "安装工具读取 __version__；运行时通过导入包获得同一版本信息。",
    "why": "版本还出现在独立运行时和桌面包中；注释不能顺手修改版本，否则会让诊断与发布信息不一致。"
  },
  {
    "path": "__main__.py",
    "title": "Python 启动入口",
    "role": "让 python -m freehand 与安装后的 freehand 命令进入同一条启动路径。",
    "flow": "Python 执行包入口 → 导入 cli.main → 交给命令行分派。",
    "why": "入口保持薄，只做委托，避免两种启动方法逐渐出现不同的行为。"
  },
  {
    "path": "cli.py",
    "title": "命令行总入口",
    "role": "解析命令行参数，组织登录、会话选择、无界面任务和 web、acp、mcp 等子命令。",
    "flow": "main 解析参数 → 合并覆盖配置 → 选择子命令 → 创建或恢复会话 → 进入对应界面。",
    "why": "参数解析不承担模型决策；运行逻辑放在 Agent 和 Controller，使终端、网页和脚本可以共用。"
  },
  {
    "path": "session.py",
    "title": "会话与用户配置",
    "role": "管理会话目录、设置、项目可信状态、模型目录和首条消息的环境信息。",
    "flow": "读取用户配置 → 解析服务商与模型能力 → 创建或查找会话 → 写入运行文件 → 构造首条上下文。",
    "why": "磁盘目录让任务能够恢复；配置使用锁和原子写避免并发覆盖。context_block 的返回值会直接进入模型输入，学习注释必须放在字符串外。"
  },
  {
    "path": "connections.py",
    "title": "模型连接管理",
    "role": "把用户命名的连接映射到运行时使用的扁平配置，并处理模型发现与连接切换。",
    "flow": "读取保存的连接 → 验证服务商、地址和认证 → 激活连接 → 查询或缓存模型列表。",
    "why": "界面的多连接表示与旧命令行配置保持兼容；凭据引用和显示信息分开，减少密钥在界面中流转。"
  },
  {
    "path": "control.py",
    "title": "会话控制层",
    "role": "把 Agent 包装成程序可调用的会话，供网页和桌面界面发消息、停止、引导、编辑与读取历史。",
    "flow": "Controller 加载会话 → 后台运行提交 → 观察运行时事件 → 更新历史索引与状态 → 由服务端推送给界面。",
    "why": "界面事件与模型消息分别管理；HistoryIndex 复用已读记录，避免每次刷新都扫描整个 journal。"
  },
  {
    "path": "server.py",
    "title": "本机 HTTP 服务",
    "role": "提供静态网页、会话 JSON API、事件流、文件访问和工作台操作。",
    "flow": "make_server 创建 Hub 与 Handler → 验证请求来源和认证 → 路由到 Controller 或 Workbench → 返回 JSON 或事件流。",
    "why": "浏览器只是客户端；文件路径和资源票据仍在服务端校验。HTML 预览使用另一个 origin，避免项目页面获得应用权限。"
  },
  {
    "path": "workbench.py",
    "title": "文件与 Git 工作台",
    "role": "实现人操作的文件浏览、Git 状态、脚本、工作树和设置接口。",
    "flow": "解析项目根目录 → 校验路径或参数 → 执行文件或 Git 操作 → 返回结构化结果给网页面板。",
    "why": "人操作的工作台不向 Agent 增加工具；路径约束、锁和 Git 过滤器检查集中处理，避免各界面各自实现一遍。"
  },
  {
    "path": "workbench_state.py",
    "title": "界面持久状态",
    "role": "把草稿、折叠状态等浏览器偏好保存在本机 SQLite 中。",
    "flow": "连接数据库 → 建表 → 校验补丁 → 按客户端序号合并键值 → 在事务内提交。",
    "why": "端口变化不会丢草稿；字典按会话逐项合并，多标签页保存不同草稿时不会互相覆盖。这些数据不进入模型历史。"
  },
  {
    "path": "daemon.py",
    "title": "桌面后台服务",
    "role": "让桌面壳找到已启动的本地网页服务，必要时启动新实例。",
    "flow": "读取服务状态文件 → 用本地请求探活 → 比较构建标识 → 复用或启动后台服务。",
    "why": "进程状态文件可能过期，必须通过探活确认；后台服务生命周期与单个窗口分离，关闭窗口不会等同于取消任务。"
  },
  {
    "path": "acp.py",
    "title": "编辑器 ACP 接口",
    "role": "通过标准输入输出实现 ACP JSON-RPC，把编辑器操作转换成会话操作。",
    "flow": "Stdio 读取一行 JSON → Server 分派方法 → Conversation 管理会话 → 将事件编码为协议通知。",
    "why": "stdout 是协议通道，不能混入调试文本；协议适配器复用 Agent，不重写工具循环。"
  },
  {
    "path": "acp_mcp.py",
    "title": "编辑器私有 MCP 连接",
    "role": "管理编辑器传入、只在本次 ACP 生命周期内存在的 MCP 服务配置和后台代理。",
    "flow": "校验客户端配置 → 建立私有绑定 → Broker 分配连接槽位 → worker 转发调用 → 生命周期结束时释放。",
    "why": "客户端注入的 MCP 设置不能永久污染用户全局配置；进程隔离让运行时继续保持 Python 3.9 和标准库边界。"
  },
  {
    "path": "mcp.py",
    "title": "命令行 MCP 客户端",
    "role": "发现并调用 MCP 服务工具，支持标准输入输出和 HTTP 传输。",
    "flow": "读取命名服务 → 展开环境引用 → initialize 握手 → list_tools 或 call_tool → 把结果整理成命令输出。",
    "why": "模型通过 bash 调用 freehand mcp；MCP 工具没有直接加入模型 tools。持久连接避免每条命令都重启服务并丢失状态。"
  },
  {
    "path": "copilot_bridge.py",
    "title": "Copilot SDK 桥",
    "role": "在独立解释器中运行可选的官方 Copilot SDK，适配登录、请求与流式事件。",
    "flow": "读取桥接请求 → 验证策略与存储选择 → 创建 SDK 会话 → 发送历史 → 把增量事件与结果写回父进程。",
    "why": "SDK 的 Python 版本与依赖不影响标准库运行时；桥两侧传结构化消息，使取消和错误仍可回传。"
  },
  {
    "path": "attachments.py",
    "title": "用户图片预算",
    "role": "读取并准备用户附带的图片，限制单图和整次提交的大小。",
    "flow": "读取附件字节 → 验证图片 → 按预算处理尺寸与编码 → 交给消息构造逻辑。",
    "why": "用户附件预算独立于文件预览和工具输出，避免一个入口的限制意外改变另一个入口的行为。"
  },
  {
    "path": "inputs.py",
    "title": "终端输入辅助",
    "role": "处理斜杠命令、文件补全、图片路径和用户主动执行的感叹号命令。",
    "flow": "索引项目文件 → 根据光标提供候选 → 提取消息里的图片 → 必要时启动用户 shell 并收集输出。",
    "why": "补全和图片识别不替用户提交内容；进程停止以进程组为单位，避免只结束外壳却留下子进程。"
  },
  {
    "path": "usercommands.py",
    "title": "消息型自定义命令",
    "role": "把用户 Markdown 命令、技能名称和内置消息快捷方式展开成文本。",
    "flow": "扫描命令目录 → 读取名称与正文 → 移除 front matter → 替换调用参数 → 返回消息文本。",
    "why": "扩展发生在用户消息入口；命令文本与真正的运行时工具保持不同职责。"
  },
  {
    "path": "hooks.py",
    "title": "用户生命周期钩子",
    "role": "在指定生命周期执行用户全局设置里的外部命令。",
    "flow": "读取允许的事件配置 → 构造事件载荷 → 启动钩子 → 将退出状态交回调用方。",
    "why": "只接受用户目录配置，防止打开仓库就执行仓库提供的钩子；钩子不应把凭据或完整私密历史写进诊断信息。"
  },
  {
    "path": "export.py",
    "title": "历史重放与导出",
    "role": "从追加式 journal 重建适合人阅读的时间线，生成终端回放和 HTML 导出。",
    "flow": "读取事件 → 关联工具调用与结果 → 恢复图片引用 → 转义 Markdown 和差异 → 生成展示内容。",
    "why": "journal 服务审计和显示，transcript 服务模型输入；编辑 transcript 不等于删除已发生的 journal 事件。"
  },
  {
    "path": "snapshots.py",
    "title": "逐轮文件快照",
    "role": "记录工作目录在用户提交前后的状态，为撤销和差异展示提供依据。",
    "flow": "建立独立快照存储 → 记录文件树 → 比较旧新状态 → 检查冲突 → 恢复选定内容。",
    "why": "快照存储与用户 Git 仓库分离；恢复前检查后续改动，避免撤销任务时覆盖用户刚写的新内容。"
  },
  {
    "path": "safepath.py",
    "title": "受约束的路径操作",
    "role": "把写入和删除限制在受信任的根目录内部。",
    "flow": "从可信根开始逐段检查路径 → 拒绝越界和符号链接 → 建立目录或执行文件操作。",
    "why": "仅做字符串前缀比较无法防住 ../ 和符号链接；逐段校验让实际访问的位置和校验的位置保持一致。"
  },
  {
    "path": "gitflow.py",
    "title": "用户发起的 Git 流程",
    "role": "封装提交、推送、PR 和工作树操作，供界面明确操作时调用。",
    "flow": "读取仓库和远端状态 → 构造操作计划 → 核对预期目标 → 执行 Git 或 gh → 返回新的状态。",
    "why": "先计算目标再执行能识别界面过期造成的目标变化；分支和远端名被当作参数传递，避免被解释为额外命令。"
  },
  {
    "path": "html_preview.py",
    "title": "隔离的 HTML 预览",
    "role": "在单独的回环地址上只读展示项目 HTML 文档。",
    "flow": "创建预览映射 → 校验请求路径 → 返回文档资源 → 不携带主应用认证上下文。",
    "why": "项目 HTML 可以执行 JavaScript；分离 origin 可阻断它直接访问带认证的主应用接口。"
  },
  {
    "path": "terminal_child.py",
    "title": "PTY 子进程入口",
    "role": "在全新解释器中创建控制终端，再替换为用户 shell。",
    "flow": "启动独立进程 → 建立会话与控制终端 → exec 用户 shell。",
    "why": "线程化 Web 服务里使用 preexec_fn 容易死锁，独立解释器把 fork 后的终端配置移到安全位置。"
  },
  {
    "path": "terminals.py",
    "title": "用户终端会话",
    "role": "管理伪终端进程、输入输出、窗口尺寸和关闭操作。",
    "flow": "创建 PTY → 启动 terminal_child → 读取字节输出 → 接收用户键盘输入 → 调整大小或结束进程。",
    "why": "这是用户直接操作的终端；它的命令和输出不会自动加入 Agent 上下文。"
  },
  {
    "path": "terminal_theme.py",
    "title": "终端颜色探测",
    "role": "从终端输入流中识别主题查询响应，避免把控制序列当作用户输入。",
    "flow": "发送颜色探测 → 增量解析响应 → 更新主题 → 将普通键盘数据继续交给输入层。",
    "why": "探测与键盘共用输入通道，解析器必须支持分片和超时，不能吞掉用户真正输入的字符。"
  },
  {
    "path": "style.py",
    "title": "终端主题",
    "role": "为 rich 滚动输出与 prompt_toolkit 输入区域提供统一的颜色角色。",
    "flow": "探测终端背景 → 选择主题 → 映射语义角色 → 分别生成 rich 和 prompt_toolkit 样式。",
    "why": "用角色名表达标题、警告和正文，避免两套渲染库各自维护一组互不相符的颜色。"
  },
  {
    "path": "brand.py",
    "title": "终端品牌图形",
    "role": "以终端颜色和字符绘制标识、名称与标语。",
    "flow": "根据主题调色 → 拼出标识和文字 → 交给终端布局层显示。",
    "why": "图形保持为终端片段，能随着宽度和主题变化，不需要终端加载图片协议。"
  },
  {
    "path": "meter.py",
    "title": "上下文用量动画",
    "role": "绘制上下文比例条、渐变颜色和精简上下文后的视觉反馈。",
    "flow": "计算比例与宽度 → 生成颜色和字符单元 → 结合动画时间 → 输出终端片段。",
    "why": "绘图只消费已有统计，不修改历史；颜色空间插值让过渡比直接混合 RGB 更均匀。"
  },
  {
    "path": "tui.py",
    "title": "终端布局与输入控件",
    "role": "实现滚动日志、底部输入区、选择器、复制和终端布局。",
    "flow": "prompt_toolkit 接管输入 → 控件处理按键与光标 → 屏幕日志管理输出 → 请求重绘。",
    "why": "布局控件与 Agent 分离；宽字符和选择范围按终端显示列处理，避免中文或 emoji 导致光标错位。"
  },
  {
    "path": "ui.py",
    "title": "终端会话界面",
    "role": "把用户输入、运行时事件、Markdown 输出和会话操作组合为终端交互。",
    "flow": "Interactive 接收消息 → 调度 Agent → Renderer 消费流式事件 → 更新日志与页脚 → 等待下一次输入。",
    "why": "Renderer 处理展示，Agent 处理执行；无界面模式复用事件输出，减少两种运行路径的差异。"
  },
  {
    "path": "suggestions.py",
    "title": "下一条输入建议",
    "role": "在 Agent 历史之外预测用户可能要输入的下一条消息。",
    "flow": "提取有限的显示上下文 → 后台启动一次预测 → 清理结果 → 在输入区展示可选建议。",
    "why": "建议是可选的用户辅助请求，有自己的状态与生命周期；未接受的建议不进入主会话 transcript。"
  },
  {
    "path": "limits.py",
    "title": "服务额度查询",
    "role": "通过服务方支持的途径读取剩余配额，供界面显示。",
    "flow": "寻找可用辅助程序 → 发出受限状态查询 → 归一化额度窗口 → 缓存并显示结果。",
    "why": "额度查询与 Agent 的 token 计数不同；本地累计消耗不能直接推算服务端套餐的剩余额度。"
  },
  {
    "path": "stats.py",
    "title": "历史消耗统计",
    "role": "读取本机 Freehand、Codex 与 Claude Code 日志，汇总时间范围内的 token 和费用。",
    "flow": "按服务扫描日志 → 解析时间与用量 → 按日期、模型和来源聚合 → 输出报告。",
    "why": "费用可能是估算值；缓存读取、缓存写入和普通输入的单价分开计算，防止把总输入全部按原价计费。"
  },
  {
    "path": "modelmetadata.py",
    "title": "离线模型能力",
    "role": "整理模型上下文窗口、能力和支持的推理强度，供配置和界面查询。",
    "flow": "清理目录数据 → 构建紧凑索引 → 按服务商和模型查找 → 返回可用 effort 选项。",
    "why": "服务商可能对相同模型暴露不同参数；模型元数据帮助界面收窄候选，但最终仍由 API 校验。"
  },
  {
    "path": "modelicons.py",
    "title": "模型品牌图标索引",
    "role": "根据模型名和目录信息选择品牌图标，在浏览器模型列表中展示。",
    "flow": "规范化名称 → 结合目录投票建立索引 → 查找最可能的品牌 → 返回内置 SVG。",
    "why": "图标是界面装饰，不参与请求路由；离线索引减少打开模型选择器时的网络依赖。"
  },
  {
    "path": "runtime/__init__.py",
    "title": "独立运行时包",
    "role": "标明能被复制到任务容器执行的运行时边界。",
    "flow": "应用可以按包导入；容器也可以直接执行 agent.py。",
    "why": "运行时主体保持标准库和 Python 3.9 可导入；可选 SDK 在实际使用时才加载。"
  },
  {
    "path": "runtime/agent.py",
    "title": "Agent 核心循环",
    "role": "组织模型请求、bash 执行、可编辑历史、恢复、取消和费用计数。",
    "flow": "run_turn 检查预算 → 接收历史编辑和待发消息 → call_model → provider.digest → 执行工具 → 保存 → 有工具则继续。",
    "why": "transcript 是下一次请求的工作上下文，journal 是事件记录；last_good 让无效编辑可以回退。参数错误如 effort 校验失败不能靠删历史修复。"
  },
  {
    "path": "runtime/providers.py",
    "title": "模型协议适配",
    "role": "在 Responses、Chat、Anthropic 和 Copilot 协议间封装请求、流式响应与历史格式。",
    "flow": "Agent 调用 send → 组装认证和请求体 → 读取 SSE 或 WebSocket → 归一化响应 → digest 分出历史、工具和文本。",
    "why": "主循环依赖统一接口而保留服务商原生历史；缓存键和断点帮助复用前缀，但不能保证编辑旧历史后仍命中。"
  },
  {
    "path": "runtime/auth.py",
    "title": "认证与凭据",
    "role": "处理 ChatGPT 登录、令牌刷新、账户存储和可选 Google 凭据。",
    "flow": "读取账户 → 判断凭据有效期 → 按需刷新 → 只向匹配服务发送认证信息 → 把更新安全写回。",
    "why": "令牌刷新需要并发协调；身份令牌会检查预期字段。JWT 载荷解码本身不等于完整签名验证，不能据此信任任意令牌。"
  },
  {
    "path": "runtime/calltrace.py",
    "title": "请求级跟踪",
    "role": "保存模型真正收到的请求与返回事件，并提供读取工具。",
    "flow": "调用开始时写请求 → 追加流式事件 → 保存结束信息 → Reader 按编号重建记录。",
    "why": "调用跟踪位于模型上下文之外，既可查缓存和协议问题，也不会因为展示诊断而不断膨胀模型输入。"
  },
  {
    "path": "runtime/compaction.py",
    "title": "可选上下文摘要",
    "role": "实现显式启用的滚动摘要，保留近期原生消息并计算安全切分位置。",
    "flow": "读取 compaction 设置 → 估算或校准用量 → 选择不拆散工具配对的边界 → 发摘要请求 → 将摘要与保留尾部合并。",
    "why": "主动压缩由配置启用；当前 Agent 还在模型窗口边缘尝试兜底摘要。摘要输入隔离而取消和计费共享；切分保住工具配对，改写前缀会影响缓存。"
  },
  {
    "path": "runtime/copilot.py",
    "title": "标准库 Copilot 传输",
    "role": "从运行时启动独立的 Copilot 桥进程，交换登录、状态和模型调用消息。",
    "flow": "检查桥接环境 → 启动 Bridge → 写入请求 → 读取事件 → 归还结果或传播错误与取消。",
    "why": "可选 SDK 留在进程外，运行时不必跟随 SDK 升级 Python；结构化边界也方便测试替身。"
  },
  {
    "path": "runtime/imagefiles.py",
    "title": "图片冻结与出站展开",
    "role": "把历史中的本地图片固定为会话资产，在请求时转换成服务商接受的图片格式。",
    "flow": "识别本地路径或 data URL → 校验大小和类型 → 内容寻址保存 → 历史保留引用 → 发送时展开字节。",
    "why": "同一个路径的文件可能被改动；冻结可确保恢复后看到的仍是当时那张图，也避免 transcript 堆积重复的 base64 数据。"
  },
  {
    "path": "runtime/progress.py",
    "title": "可选进度提醒",
    "role": "按时间和次数产生轻量提示，让已启用此选项的会话报告进度。",
    "flow": "创建 Reminder → 在已有循环中检查时间 → 必要时追加提醒 → 不单独发起模型请求。",
    "why": "提醒搭载现有请求，避免为了催进度多进行一次模型调用；提示字符串是模型可见内容，注释不能写进其中。"
  },
  {
    "path": "runtime/pylaunch.py",
    "title": "辅助 Python 启动",
    "role": "构造可靠的模块启动命令与子进程环境。",
    "flow": "定位解释器 → 以 -c 运行启动片段 → 从 sys.path 移除当前目录 → runpy 加载目标模块。",
    "why": "直接用 -m 启动会把工作目录放进模块搜索路径，项目中的 json.py 或 freehand 目录可能遮蔽真实模块；启动片段先清理路径，子进程环境也只保留绝对 PYTHONPATH 项。"
  },
  {
    "path": "runtime/shellenv.py",
    "title": "工具环境过滤",
    "role": "根据 shell_environment_policy 筛选 bash 子进程继承的环境变量。",
    "flow": "读取策略 → 按继承模式选择变量 → 应用排除、保留和显式设置 → 返回新的环境字典。",
    "why": "返回副本而不修改父进程环境；网络认证环境与工具环境可以有不同的暴露范围。"
  },
  {
    "path": "runtime/wsclient.py",
    "title": "标准库 WebSocket",
    "role": "实现 Responses WebSocket 需要的握手、帧收发、掩码、代理连接和关闭。",
    "flow": "解析地址与代理 → 建立 TCP 或 TLS → 校验升级响应 → 收发帧并处理控制消息 → 关闭连接。",
    "why": "不引入 WebSocket 依赖以维持容器运行时可移植性；客户端帧掩码和分片重组由本模块负责。"
  },
  {
    "path": "runtime/run.sh",
    "title": "容器运行脚本",
    "role": "切换到会话目录，准备日志位置，并启动独立的 agent.py。",
    "flow": "解析 FREEHAND_SESSION → 切目录 → 创建 log 与 .state → exec Python。",
    "why": "exec 用 Python 替换外壳进程，信号能直接送到运行时；标准错误追加到日志，保留诊断线索。"
  },
  {
    "path": "integrations/__init__.py",
    "title": "基准适配器包",
    "role": "收纳外部评测框架的接入实现。",
    "flow": "评测工具按需要导入适配器，再由适配器准备运行环境。",
    "why": "评测依赖不放进主循环，日常安装与容器运行时可以保持精简。"
  },
  {
    "path": "integrations/harbor.py",
    "title": "Harbor 容器适配",
    "role": "把会话配置、运行时代码和任务传入 Harbor 的任务容器。",
    "flow": "框架创建适配器 → 准备容器目录 → 上传运行时与配置 → 容器内执行 → 收集结果。",
    "why": "命令实际运行在任务容器，不在宿主机；配置类型转换和结果收集由适配层处理，核心循环不用了解 Harbor。"
  },
  {
    "path": "web/app.js",
    "title": "浏览器会话主界面",
    "role": "组织项目列表、会话消息、模型选择、发送、停止、历史编辑和流式展示。",
    "flow": "读取 DOM 和偏好 → 请求会话状态 → 建立事件流 → 将增量事件更新到消息节点 → 处理用户动作。",
    "why": "页面状态 view 与服务器会话状态分开；请求序号防止切换会话后旧响应覆盖新页面，草稿保留用于断线恢复。"
  },
  {
    "path": "web/workbench.js",
    "title": "浏览器文件工作台",
    "role": "实现文件树、编辑预览、Git 面板、应用设置和连接管理的交互。",
    "flow": "确定当前项目 → 请求工作台 API → 构建面板 → 收集用户操作 → 校验输入并提交 → 刷新局部状态。",
    "why": "工作台操作调用人侧接口；异步加载与版本号绑定，避免较慢的旧请求把较新的编辑内容覆盖。"
  },
  {
    "path": "web/panels.js",
    "title": "侧边面板与终端容器",
    "role": "组合工作区菜单、脚本、终端停靠区域和预览入口。",
    "flow": "根据打开的会话确定操作位置 → 绘制工作区菜单 → 连接工作台或 PTY → 更新面板状态。",
    "why": "项目工具集中到侧栏，聊天区域仍可持续显示；这些按钮不向模型上下文注入工具。"
  },
  {
    "path": "web/terminal.js",
    "title": "浏览器终端屏幕模型",
    "role": "用网格单元模拟终端颜色、光标、滚动区和 ANSI 控制序列。",
    "flow": "输入字节转字符 → 状态机解析控制序列 → 修改屏幕网格 → render 将网格绘制成 DOM。",
    "why": "屏幕模型不依赖 DOM，便于独立验证；显示列数单独处理中文等宽字符，不能直接当作字符串长度。"
  },
  {
    "path": "web/md.js",
    "title": "Markdown 与代码展示",
    "role": "将模型文本、代码和差异转成页面可显示的安全标记。",
    "flow": "先转义文本 → 识别允许的 Markdown 和链接 → 高亮代码与差异 → 生成复制及文件操作入口。",
    "why": "先转义再添加有限标签，防止模型输出变成任意 HTML；本地文件链接仍需服务端做路径检查。"
  },
  {
    "path": "web/auth.js",
    "title": "浏览器请求认证",
    "role": "从页面启动信息提取本地服务访问凭据，为后续请求提供认证头。",
    "flow": "启动时读取认证信息 → 清理地址中的敏感片段 → 封装请求头函数 → 供 api 和状态同步使用。",
    "why": "认证信息不应长期停留在可复制的 URL；资源票据和普通 API 认证各有范围，不能任意混用。"
  },
  {
    "path": "web/state.js",
    "title": "浏览器偏好同步",
    "role": "把选定 localStorage 键同步到本机服务，支持桌面恢复和多标签页草稿。",
    "flow": "包装 Storage 方法 → 收集待同步差量 → 防抖发送 → 按递增序号确认 → 失败时合并重试。",
    "why": "请求可能乱序返回；seq 让旧失败不能复活过期草稿，按字典项合并减少不同会话之间的覆盖。"
  },
  {
    "path": "web/timeline.js",
    "title": "会话时间线导航",
    "role": "在聊天记录旁绘制轮次标记，支持悬停预览、跳转和历史分段加载。",
    "flow": "根据消息建立轮次索引 → 绘制标记 → 预览摘要 → 按需加载较早消息 → 滚动到目标。",
    "why": "导航轨道放在聊天记录之外，折叠工具输出时点击目标不会跟着移动；跳转前先加载目标历史，避免定位到尚不存在的节点。"
  },
  {
    "path": "web/suggestions.js",
    "title": "输入建议界面",
    "role": "展示服务器预测的下一条消息，处理接受、隐藏和状态复位。",
    "flow": "监听建议或输入变化 → 确认仍对应当前会话和草稿 → 显示候选 → 用户接受后写入输入框。",
    "why": "建议不能盖掉用户已写内容；是否采纳由用户决定，展示本身不会提交消息。"
  },
  {
    "path": "web/i18n.js",
    "title": "界面语言适配",
    "role": "为界面文本和动态 DOM 提供中文翻译。",
    "flow": "建立翻译表 → 识别静态与动态节点 → 按当前语言替换 → 保留代码及用户内容。",
    "why": "界面翻译不能改变模型消息和代码内容；集中词表比在每个组件里散写翻译更容易核对。"
  },
  {
    "path": "web/pen.js",
    "title": "笔画动画",
    "role": "计算并绘制品牌笔画的几何轨迹。",
    "flow": "接收路径和动画进度 → 计算采样位置与笔宽 → 绘制当前笔画。",
    "why": "几何计算独立于欢迎页调度，多个动画可以共用同一条品牌笔画而不重复路径数据。"
  },
  {
    "path": "web/splash.js",
    "title": "启动画面",
    "role": "在主界面准备期间绘制品牌启动动画，并在就绪后收尾。",
    "flow": "建立动画元素 → 按帧推进绘图 → 监听应用就绪 → 停止计时与清理画面。",
    "why": "启动动画只是加载反馈；结束时释放动画资源，避免隐藏后继续占用渲染时间。"
  },
  {
    "path": "web/welcome-motion.js",
    "title": "欢迎页动效",
    "role": "控制新会话页面的品牌与欢迎动画。",
    "flow": "读取页面元素和动效偏好 → 计算时间进度 → 更新图形样式 → 页面切换时停止。",
    "why": "尊重减少动态效果的系统偏好；动效生命周期与页面可见状态绑定，避免离开页面后仍在后台运算。"
  },
  {
    "path": "web/file-icons.js",
    "title": "文件图标数据",
    "role": "提供生成的文件名、扩展名到 SVG 标记的映射表。",
    "flow": "md.js 的 fileIcon 先匹配文件名 → 再尝试最长扩展名 → 找不到时使用默认图标。",
    "why": "这是由脚本生成并带有第三方许可的数据；集中说明表结构，不逐条改写 SVG 路径，避免下次生成时丢失手工修改。"
  },
  {
    "path": "web/index.html",
    "title": "网页入口与结构",
    "role": "声明页面骨架、样式和脚本加载顺序。",
    "flow": "浏览器读取 HTML → 加载主题样式与工具脚本 → 建立会话和侧栏节点 → app.js 接管交互。",
    "why": "纯静态入口无需前端构建；脚本顺序体现全局函数依赖，调整加载顺序前要检查消费者。"
  },
  {
    "path": "web/app.css",
    "title": "主界面样式",
    "role": "定义主题变量、聊天布局、消息块、输入区与响应式规则。",
    "flow": "先定义颜色和尺寸变量 → 组织基础布局 → 应用组件样式 → 根据屏幕宽度覆盖。",
    "why": "通过 CSS 变量共享主题，媒体查询处理窄屏；选择器影响范围比单个属性更值得先看清。"
  },
  {
    "path": "web/panels.css",
    "title": "侧栏与终端样式",
    "role": "定义工作区菜单、终端停靠区、预览和侧边面板布局。",
    "flow": "主布局提供容器 → 面板控制可见性与尺寸 → 窄屏覆盖停靠方式。",
    "why": "侧栏样式独立于消息组件，减少工作台扩展时对对话排版的影响。"
  },
  {
    "path": "web/workbench.css",
    "title": "文件与设置样式",
    "role": "定义文件树、编辑器、Git 状态和配置表单的视觉规则。",
    "flow": "组件类名匹配 workbench.js 节点 → 继承主题变量 → 根据状态类控制选中、错误和禁用样式。",
    "why": "视觉状态由类名表达，不需要在每次交互时拼接一大段内联样式。"
  },
  {
    "path": "web/file-icons.css",
    "title": "文件图标配色",
    "role": "把图标 token 映射到文件类型颜色，与 SVG 形状数据分离。",
    "flow": "文件图标节点携带 fi-* 类 → 对应规则设置前景色 → SVG 的 currentColor 使用该颜色。",
    "why": "形状和配色分开，主题调整无需改写路径；该表由图标生成流程维护。"
  }
]

// 本页只讲主流程与模块边界；行级细节留在 src 的中文注释里。
const architectureGuides = [
  {
    id: 'overview', title: '从入口到模型：先建立全局地图',
    lead: '把 Freehand 看成几层各司其职的代码，先追踪一条消息，再去读每个辅助函数。',
    sections: [
      ['入口层决定如何使用',
        '|cli.py| 的 main 是命令分派处。|python -m freehand| 通过 |__main__.py| 进入它。' +
        '终端会话进入 |ui.py|，浏览器入口启动 |server.py|，编辑器通过 |acp.py| 接入。' +
        '这些入口决定交互方式、工作目录和配置，任务的模型调用最终仍交给运行时。'],
      ['控制层连接人和执行器',
        '|session.py| 负责磁盘会话、用户设置和首条环境信息。浏览器使用 |Controller| 管理提交、取消、' +
        '历史与事件订阅。|Hub| 管理会话控制器，HTTP Handler 将请求分派给它们。' +
        '这样刷新页面不需要重新创造一套 Agent，也不用把浏览器的每次重绘都写入模型历史。'],
      ['执行层与协议层分别演进',
        '|runtime/agent.py| 组织循环和工具；|runtime/providers.py| 理解不同模型 API 的消息格式。' +
        '循环只需要请求模型、拆出工具调用、执行命令、保存结果。认证、SSE、WebSocket 和历史转换由专门模块承担。' +
        '新增一种展示方式通常不需要改协议解析；修复某个 API 的流式事件也不需要重写终端控件。'],
      ['先辨认哪些内容会进入模型',
        '|prompt.md|、工具描述、首条环境区块和运行说明会影响请求。网页折叠状态、终端动画、文件面板等服务于使用者。' +
        '读代码时沿着“它最终是否加入 Agent.items 或请求 body”追踪数据，就能判断改动会影响界面、模型还是两者。'],
    ],
    flow: ['CLI / ACP / 浏览器', 'session 与 Controller', 'Agent.run_turn', 'provider.send / digest', 'bash 与下一轮'],
    files: ['cli.py', 'session.py', 'control.py', 'runtime/agent.py', 'runtime/providers.py'],
  },
  {
    id: 'loop', title: '一次提交为什么会调用模型很多次',
    lead: '用户提交一次任务，不等于只请求一次 API。一次 run_turn 可以包含多次模型请求与工具执行。',
    sections: [
      ['第一段：把下一次请求准备好',
        '|run_turn| 记住本次提交开始时的累计轮次，按差值检查本次预算。接着检查费用与取消信号、' +
        '接纳有效历史编辑、冻结本地图片、合并排队消息。模型看到的是这次准备后的上下文。' +
        '会话累计计数和本次提交预算分开，恢复旧会话也不会误用掉新提交的全部轮数。'],
      ['第二段：协议响应转为三种用途',
        '|call_model| 负责请求；|digest| 将响应分成新增历史、工具调用、回复文字。' +
        '工具调用必须有结构化名称、参数和标识。回复里展示一段 shell 命令只是文字，不会自动执行。' +
        '同一个响应可以同时有说明文字与工具调用，所以不能凭“已有文字”就判断任务结束。'],
      ['第三段：工具反馈形成闭环',
        '|tool_bash| 启动子进程，记录输出与退出码，过长输出保留首尾并提供完整输出文件。' +
        '执行结果用 |call_id| 与调用配对后加入历史。存在调用时，循环带着反馈再请求模型；' +
        '没有调用且回复完整时才走正常结束路径。输出被截断、连续空响应和预算触顶各有不同处理。'],
      ['异常与取消也属于主流程',
        '网络失败可按类别重试，未配对工具可补齐，编辑被 API 拒绝时可恢复 last_good。' +
        'HTTP 400 中的 effort 参数错误会直接报告，因为删历史修不了不受支持的推理强度参数。' +
        '取消必须同时解除网络等待与结束子进程组，只设置一个布尔值无法唤醒阻塞的 I/O。'],
    ],
    flow: ['检查预算与取消', '加载编辑和待发消息', '请求与解析响应', '执行工具并配对结果', '保存，继续或结束'],
    files: ['runtime/agent.py', 'runtime/providers.py', 'runtime/shellenv.py', 'runtime/imagefiles.py'],
  },
  {
    id: 'memory', title: '历史、日志、缓存和摘要的关系',
    lead: '同一会话会留下几种文件，它们的使用者不同。分清职责才能理解“删历史”到底删掉了什么。',
    sections: [
      ['transcript 是工作上下文',
        '|transcript.json| 保存服务商原生格式的 items，是下一次请求的输入基础。框架保存哈希和已保存条目数，' +
        '检测外部编辑。若模型在工具运行期间改写文件，保存之后新产生的尾部仍会合并回来。' +
        '恢复失败编辑时使用已被 API 接受的历史备份，而不是把错误历史无限发送下去。'],
      ['journal 和 trace 回答不同问题',
        '|journal.jsonl| 追加发生过的事件，供界面回放和导出。修改 transcript 不会自动抹掉这些事件。' +
        '|calltrace.py| 记录具体一次请求实际发送了什么、收到了什么，用于协议与缓存排查。' +
        '元数据保存状态和累计用量；它既不等于消息正文，也不能单独还原每条工具输出。'],
      ['缓存复用依赖相同前缀',
        '对话只往尾部追加时，旧前缀最容易复用。改动越靠前，可复用前缀通常越短。' +
        'Responses 的会话缓存键和路由亲和性有助于请求落到同一缓存；Anthropic 的近期请求边界断点有助于保留早期前缀。' +
        '这些设计改善命中机会，不能让已经改写的内容继续当成相同输入。缓存还受到模型、服务端策略和有效期影响。'],
      ['上下文压缩有收益也有成本',
        '|compaction.py| 选择安全切点，压缩较早历史并保留近期原生消息。工具调用和结果不能被切成两半，' +
        '一次 assistant 输出中的推理、文字与调用也应保持合理分组。摘要通过独立请求对象隔离输入，同时共享取消与计费。' +
        '当前工作区的主动阈值压缩由配置启用；Agent 在模型窗口边缘还保留兜底尝试。' +
        '摘要本身要付调用成本、会改变前缀并可能损失细节，因此需要结合剩余任务长度判断实际收益。'],
      ['图片也需要稳定历史',
        '历史若只引用原文件路径，后续文件被覆盖时，同一会话就可能看到不同图片。' +
        '|imagefiles.py| 将图片冻结为会话资产，transcript 保留引用，发送时再展开为所需格式。' +
        '这同时减少重复 base64 堆积，并使恢复、导出和跨 API 转换有稳定的数据来源。'],
    ],
    flow: ['磁盘编辑与新消息', 'transcript 工作历史', '请求前缀与缓存', '模型响应与工具结果', 'journal / trace / meta'],
    files: ['runtime/agent.py', 'runtime/compaction.py', 'runtime/calltrace.py', 'runtime/imagefiles.py', 'export.py'],
  },
  {
    id: 'providers', title: '统一接口如何兼容不同模型 API',
    lead: '统一的是循环需要的操作契约；历史仍然保存为服务商接受的原生格式。',
    sections: [
      ['主循环只认协议接口',
        '|user| 构造用户消息，|tool_result| 包装工具结果，|send| 请求模型，|digest| 拆解响应。' +
        '统一后的 usage 区分普通输入、缓存读取、缓存写入与输出，使预算和费用展示不必为每种协议写一套。' +
        '保持原生历史能够保留工具标识、加密推理和协议专属块，减少每轮请求前来回转换的损失。'],
      ['HTTP 成功不等于生成成功',
        'SSE 连接建立后可能一直返回 HTTP 200，但中途发出 error 事件，也可能没有最终完成事件就断开。' +
        '流读取器需要识别这些情况，不能把收到过几个字当成完整成功。网络还可能持续发心跳而没有实际内容，' +
        '因此连接超时、总等待和内容停滞需要分开考虑。'],
      ['切模型时要转换历史而非只改名称',
        'Responses、Chat 与 Anthropic 的工具调用和结果包装不同。切换 API 需要重新组织条目与标识。' +
        '某个模型产生的签名或加密推理通常只能由对应服务验证，不能随便复制给另一个模型。' +
        '推理强度也必须以当前服务商支持的选项为准，同名模型经不同网关时可能接受不同参数。'],
      ['认证和依赖各自有边界',
        '|auth.py| 管令牌读取、刷新与账户持久化，连接配置决定实际目标。ChatGPT 令牌不应因为用户换了网关就被发过去。' +
        '标准库运行时可以在 Python 3.9 容器中导入；Anthropic SDK 按需加载，Copilot SDK 则留在独立桥进程。' +
        '这让可选服务的依赖变化不会拖动所有部署环境一起升级。'],
    ],
    flow: ['运行配置与认证', 'provider.send', 'HTTP / SSE / WebSocket / 桥进程', '归一化用量和完成状态', 'digest 返回循环'],
    files: ['runtime/providers.py', 'runtime/auth.py', 'runtime/wsclient.py', 'runtime/copilot.py', 'copilot_bridge.py',
      'modelmetadata.py', 'connections.py'],
  },
  {
    id: 'interfaces', title: '终端、网页和编辑器怎样共用同一个内核',
    lead: '界面负责输入和显示，控制器与运行时负责长任务的生命周期。',
    sections: [
      ['终端分成布局和会话协调',
        '|tui.py| 管输入区、滚动日志和选择器，|ui.py| 管用户提交和运行事件展示。' +
        '主题与宽字符处理在 |style.py|、|terminal_theme.py| 等模块中复用。中文和 emoji 的显示宽度不一定等于字符数量，' +
        '光标与文本选择必须按终端列计算。动画只消费统计，不修改模型历史。'],
      ['网页由后端状态驱动',
        '|server.py| 把会话 API 与事件流交给 |Controller|；|web/app.js| 将返回状态映射到 DOM。' +
        '用户快速切换会话时，旧请求可能晚返回。前端用会话标识和请求序号确认结果仍属于当前页面，' +
        '避免上一会话的响应覆盖当前消息。连接中断时保留草稿，也比要求用户重写消息更可靠。'],
      ['界面偏好为何不只存 localStorage',
        '浏览器存储按 origin 区分，本地服务换端口后就是另一个 origin。|state.js| 把允许的键镜像到本机服务，' +
        '|workbench_state.py| 在 SQLite 事务内保存。字典按会话键合并，客户端递增 seq 用来丢弃旧修订。' +
        '旧请求失败也不能把已删除的草稿重新塞回来；这属于异步状态一致性，而不只是“保存一个字符串”。'],
      ['工作台与用户终端有独立职责',
        '|workbench.py|、|gitflow.py| 与浏览器侧模块处理文件、Git、预览和人操作的 PTY。' +
        '用户在集成终端敲的命令不会自动变成模型工具调用。|terminal.js| 将 ANSI 输出解析为屏幕网格，' +
        '再绘制 DOM；屏幕状态与绘制分开，能独立验证控制序列行为。'],
      ['编辑器与 MCP 的两条链路',
        '|acp.py| 通过标准输入输出交换 JSON-RPC，不能往 stdout 随意打印日志。' +
        '|mcp.py| 提供命令行工具发现与调用，模型从 bash 使用它。编辑器传入的临时 MCP 配置由 |acp_mcp.py| 绑定生命周期，' +
        '避免一个编辑器会话改变用户全局设置。'],
    ],
    flow: ['用户输入', '终端 / ACP / HTTP', '会话控制与 Agent', '结构化事件', '界面增量显示'],
    files: ['ui.py', 'tui.py', 'control.py', 'server.py', 'acp.py', 'mcp.py', 'web/app.js', 'web/state.js',
      'web/terminal.js', 'workbench_state.py'],
  },
  {
    id: 'boundaries', title: '文件、进程和页面之间的边界',
    lead: '这里关注代码为何采用这些边界，帮助你在修改功能时找到正确的落点。',
    sections: [
      ['路径校验必须对应真实访问',
        '只判断字符串是否以项目目录开头并不可靠，例如相似目录前缀、../ 和符号链接都可能改变实际位置。' +
        '|safepath.py| 从可信根逐段检查，工作台与链接文件接口也在服务端解析和检查目标。' +
        '浏览器隐藏一个按钮只能改变显示，不能替代后端对请求参数的检查。'],
      ['项目 HTML 使用单独 origin',
        '项目页面可能包含 JavaScript。|html_preview.py| 将只读预览放在另一个回环 origin，' +
        '使文档脚本不能直接复用主应用的认证权限。|md.js| 则先转义模型文本，再加入有限的显示标记。' +
        '这两个设计分别处理完整项目页面和聊天内容，不能互相替代。'],
      ['令牌与短期资源票据用途不同',
        '普通 API 请求显式携带认证头。图片、PDF 和 EventSource 等浏览器原生加载入口使用有路径范围和有效期的票据。' +
        '|auth.js| 清理启动地址中的令牌；票据续期需要考虑已生成 URL 仍在使用旧票据的情况。' +
        '把认证值直接拼进所有资源 URL 会扩大传播范围，因此实现上保留两套用途明确的凭据。'],
      ['快照不等于随意重置用户仓库',
        '|snapshots.py| 使用自己的存储记录每轮文件状态。撤销前比较后续文件变化，发现冲突时停止覆盖。' +
        '|gitflow.py| 在用户动作前计算分支与远端目标，并核对预期状态。' +
        '这些检查让“展示时看到的操作”与“执行时真正作用的位置”保持一致。'],
      ['环境筛选与进程隔离解决不同问题',
        '|shellenv.py| 生成子进程环境副本，按配置保留或排除变量；它不会创建沙箱。' +
        '终端子进程在新解释器里取得 PTY，避免线程化服务器中 preexec_fn 带来的锁问题。' +
        'Harbor 适配器再把运行时整体放到任务容器内，执行地点由适配层控制。'],
    ],
    flow: ['外部输入', '校验路径、参数与认证', '隔离预览 / 进程 / 适配器', '执行与结果', '记录和恢复'],
    files: ['safepath.py', 'html_preview.py', 'server.py', 'web/auth.js', 'web/md.js', 'snapshots.py',
      'gitflow.py', 'terminal_child.py', 'runtime/shellenv.py', 'integrations/harbor.py'],
  },
  {
    id: 'reading', title: '带着问题阅读，而不是从第一行背到最后一行',
    lead: '源码注释解释局部含义，本页提供定位问题的路线；两者结合才能理解设计。',
    sections: [
      ['跟踪一条真实的数据链',
        '先找入口函数接收的数据，再找它调用的下层函数。追踪用户文本怎样变成 provider.user、怎样进入 items，' +
        '以及 tool_result 怎样回到下一次请求。遇到生词时先记录“输入、输出、共享状态”，' +
        '不需要立刻钻进每个网络或渲染细节。'],
      ['读首次定义，也读谁会更新它',
        '函数参数由调用方传入，局部变量服务本次调用，self.* 字段跨方法保存状态，常量集中表达约定。' +
        '循环变量每次被重新绑定；推导式和回调也有自己的参数。' +
        '理解一个变量时，再搜索它的赋值和读取点，尤其留意锁、序号、取消标记和缓存指纹。'],
      ['把设计问题交给边界案例',
        '为什么有 last_good？看无效历史编辑。为什么有 call_id？看工具中断恢复。为什么有 seq？看两个保存请求乱序返回。' +
        '为什么窗口预算要减输出预留？看长上下文下的下一次生成。边界案例能说明写法的原因，比只记住语法更有用。'],
      ['让离线验证回答是否改坏了行为',
        '纯注释改动可以比较 Python / JavaScript 语法树，确认表达式、字符串和执行顺序保持一致。' +
        '行为变化则用本地模型替身和受影响的测试验证，避免在测试里调用真实模型。' +
        '运行时还需要 Python 3.9 的隔离导入检查。学习网站用真实浏览器检查导航、搜索、窄屏和控制台错误。'],
      ['资源文件按格式理解',
        '|model-metadata.json| 与 |model-icons.json| 是数据，JSON 不支持注释；不要往里面塞 //。' +
        'SVG、生成的图标映射和许可证也有各自维护方式。下方模块目录解释其消费者和生成关系，' +
        '源码里的注释放在入口、结构和使用位置，避免破坏资源格式或第三方声明。'],
    ],
    flow: ['入口问题', '输入与输出', '状态与边界', '失败路径', '验证与反馈'],
    files: ['runtime/agent.py', 'runtime/providers.py', 'session.py', 'control.py', 'web/state.js'],
  },
]

const moduleLayers = [
  ['runtime', '执行与模型协议', module => module.path.startsWith('runtime/')],
  ['browser', '浏览器页面与资源', module => module.path.startsWith('web/')],
  ['entry', '入口、会话与连接', module => ['__init__.py', '__main__.py', 'cli.py', 'session.py', 'connections.py',
    'control.py', 'server.py', 'daemon.py', 'acp.py', 'acp_mcp.py', 'mcp.py', 'copilot_bridge.py']
    .includes(module.path)],
  ['terminal', '终端输入与展示', module => ['ui.py', 'tui.py', 'inputs.py', 'brand.py', 'style.py', 'meter.py',
    'terminal_theme.py', 'suggestions.py', 'usercommands.py', 'attachments.py'].includes(module.path)],
  ['support', '工作台、存储与辅助能力', module => !module.path.startsWith('runtime/') && !module.path.startsWith('web/')
    && !['__init__.py', '__main__.py', 'cli.py', 'session.py', 'connections.py', 'control.py', 'server.py', 'daemon.py',
      'acp.py', 'acp_mcp.py', 'mcp.py', 'copilot_bridge.py', 'ui.py', 'tui.py', 'inputs.py', 'brand.py', 'style.py',
      'meter.py', 'terminal_theme.py', 'suggestions.py', 'usercommands.py', 'attachments.py'].includes(module.path)],
]

const moduleID = path => 'module-' + path.replaceAll('/', '-').replaceAll('.', '-')

function architecturePage(id) {
  const module = moduleNotes.find(item => moduleID(item.path) === id)
  const guide = architectureGuides.find(item => item.id === id)
  const link = path => {
    const item = moduleNotes.find(module => module.path === path)
    return `<a href="#architecture/${moduleID(path)}">${esc(item.title)} ${icon('right', 14)}</a>`
  }
  const header = pageHead('map', '架构与模块导读',
    '从主流程、状态和设计原因理解 src。文件链接对应 study 快照，基础课仍可查看上游版本的摘录。')
  const nav = `<div class="guide-top"><a href="#architecture">${icon('back', 16)}全部导读</a>
    <a href="#features">按功能查找 ${icon('right', 16)}</a></div>`
  if (module) return `<section class="page architecture">${header}${nav}
    <article class="panel guide-article">
      <small>模块导读</small><h2>${esc(module.title)}</h2>
      ${external(studyURL(pkg + module.path), '<code>src/freehand/' + esc(module.path) + '</code>')}
      <h3>它负责什么</h3><p>${rich(module.role)}</p>
      <h3>主要处理流程</h3><p>${rich(module.flow)}</p>
      <h3>为什么这样组织</h3><p>${rich(module.why)}</p>
      <h3>放回架构中理解</h3><div class="refs">${architectureGuides.filter(g => g.files.includes(module.path))
        .map(g => `<a href="#architecture/${g.id}">${esc(g.title)} ${icon('right', 14)}</a>`).join('')
        || '<a href="#architecture/overview">从入口到模型</a>'}</div>
      <h3>工程研读</h3><div class="refs">${modules.filter(item => item.files.includes(pkg + module.path))
        .map(item => `<a href="#module/${item.id}">${item.title} ${icon('right', 14)}</a>`).join('')
        || '<a href="#home">查看工程研读路线</a>'}</div>
    </article></section>`
  if (guide) return `<section class="page architecture">${header}${nav}
    <article class="panel guide-article">
      <small>设计与主流程</small><h2>${esc(guide.title)}</h2><p class="lead">${rich(guide.lead)}</p>
      <ol class="architecture-flow" aria-label="处理流程">${guide.flow.map((step, i) =>
        `<li><small>${pad(i + 1)}</small><span>${esc(step)}</span></li>`).join('')}</ol>
      ${guide.sections.map(([title, ...paragraphs]) => `<h3>${esc(title)}</h3>`
        + paragraphs.map(p => `<p>${rich(p)}</p>`).join('')).join('')}
      <h3>沿着这些模块继续读</h3><div class="refs">${guide.files.map(link).join('')}</div>
    </article></section>`
  return `<section class="page architecture">${header}
    <div class="guide-intro panel"><h2>先看一条链，再看完整目录</h2>
      <p>推荐从“全局地图”开始，随后读核心循环与历史管理。每个主题都可以跳到相关模块，站内搜索也支持文件名和设计关键词。</p>
      <a class="primary" href="#architecture/overview">阅读全局地图 ${icon('go', 16)}</a></div>
    <div class="guide-grid">${architectureGuides.map((guide, i) => `<a class="panel guide-card"
      href="#architecture/${guide.id}"><small>设计导读 ${pad(i + 1)}</small><h2>${esc(guide.title)}</h2>
      <p>${esc(guide.lead)}</p><span>开始阅读 ${icon('go', 16)}</span></a>`).join('')}</div>
    <h2 class="module-heading">src 模块目录 <small>${moduleNotes.length} 个代码文件</small></h2>
    <p>按职责分组。点击模块查看“负责什么、主要流程、设计原因”，无需先理解每一行语法。</p>
    <div class="module-directory">${moduleLayers.map(([id, title, belongs]) => `<details class="panel" open>
      <summary>${esc(title)}<small>${moduleNotes.filter(belongs).length} 个</small></summary>
      <div class="module-list">${moduleNotes.filter(belongs).map(module =>
        `<a href="#architecture/${moduleID(module.path)}">
        <span><strong>${esc(module.title)}</strong><code>${esc(module.path)}</code></span>${icon('right', 15)}</a>`)
        .join('')}</div></details>`).join('')}</div>
    <aside class="panel guide-resources"><h2>数据与静态资源</h2>
      <p><code>model-metadata.json</code> 由模型能力模块读取，<code>model-icons.json</code> 由品牌图标模块读取。
      <code>web/*.svg</code> 提供标识、启动图与欢迎页图形；图标许可保存在 LICENSE 文件中。
      <code>prompt.md</code> 是实际发给模型的提示词模板，历史路径占位符在运行时替换。</p>
      <p>JSON 不支持注释；图形路径与许可保持资源格式。它们的作用在消费者的代码注释及本页说明中讲解。</p>
    </aside>${engineeringIndex()}
  </section>`
}
