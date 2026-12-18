// 中文导读｜浏览器文件工作台：实现文件树、编辑预览、Git 面板、应用设置和连接管理的交互。
// 主流程：确定当前项目 → 请求工作台 API → 构建面板 → 收集用户操作 → 校验输入并提交 → 刷新局部状态。
// 设计原因：工作台操作调用人侧接口；异步加载与版本号绑定，避免较慢的旧请求把较新的编辑内容覆盖。
// Human-operated workbench. Nothing here runs an agent turn or silently adds text to the model's context.
"use strict";
// 立即执行的初始化函数：建立独立作用域，避免临时变量污染全局。
(() => {
  // sections：sections；此处为 有序数组。
  const sections = [["files", "Files", "文件"], ["git", "Git", "Git"], ["terminal", "Terminal", "终端"],
    ["preview", "Web preview", "网页预览"], ["tasks", "Activity", "活动"], ["workspaces", "Workspaces", "工作空间"],
    ["usage", "Usage", "用量"], ["trash", "Trash", "废纸篓"],
    ["skills", "Skills", "技能管理"], ["appearance", "Appearance", "外观"],
    ["health", "About", "关于"], ["compaction", "Context", "上下文"], ["shortcuts", "Shortcuts", "快捷键"]];
  // prefs：prefs；此处为 调用 recall 的结果。
  const prefs = recall("freehand.appearance", { language: "en", font: "system", size: 14, density: "comfortable" });
  // The active language may change after the startup preferences were loaded.
  // tr：按界面语言选择文本的函数；此处为 可重复调用的函数，函数体在调用时才执行。
  // tr：在调用或事件触发时处理下方逻辑。 参数：en＝en；zh＝检查当前页面是否为中文的函数。
  const tr = (en, zh) => document.documentElement.lang === "zh-CN" ? zh || en : en;
  // label：用于显示的简短标签；此处为 可重复调用的函数，函数体在调用时才执行。
  // 标签：在调用或事件触发时处理下方逻辑。 参数：key＝查找键。
  // s：当前字符串或状态对象；此处为 调用 sections.find 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：s＝当前字符串或状态对象。
  // 返回 调用 tr 的结果，本次函数调用到此结束。
  const label = (key) => { const s = sections.find((s) => s[0] === key); return tr(s[1], s[2]); };
  // defaultKeys：默认键；此处为 按字段组织的对象。
  const defaultKeys = { new: "Mod+N", switcher: "Mod+K", settings: "Mod+,", sidebar: "Mod+B",
    files: "Alt+1", git: "Alt+2", terminal: "Mod+J", tasks: "Alt+4", health: "Alt+5", panel: "Mod+Alt+B" };
  // recordingKey：recording键；此处为 false。
  let recordingKey = false;
  // syncKeys：sync键；此处为 可重复调用的函数，函数体在调用时才执行。
  // sync键：在调用或事件触发时处理下方逻辑。
  const syncKeys = () => {
    // keys：键集合；此处为 按字段组织的对象。
    const keys = { ...defaultKeys, ...recall("freehand.keybindings", {}) };
    // 回调：在调用或事件触发时处理下方逻辑。
    desktop?.setShortcuts?.(keys).catch(() => toast("Native shortcut settings could not be updated."));
    // hint：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 $("new").querySelector 的结果。
    const hint = $("new").querySelector("kbd");
    // 按条件 hint 选择处理路径；不满足时继续后续分支。
    // 更新 hint.textContent；采用 调用 keys.new.replace 的结果。
    if (hint) hint.textContent = keys.new.replace("Mod+", MOD);
  };
  // selected：已选；此处为 文本 "files"。
  let selected = "files";
  // a commit message being written outlives the Git panel being drawn again (a stage, an unstage, a refresh), one per
  // repository; it is let go once committed
  // commitDrafts：提交Drafts；此处为 创建 Map 实例。
  const commitDrafts = new Map();
  // filesAt：文件位置；此处为 创建 Map 实例。
  const filesAt = new Map();                          // the Files list's folder and options, per conversation
  // pages of the settings window (the workbench draws them there) and the settings tab each is on
  // settingsTab：设置Tab；此处为 按字段组织的对象。
  const settingsTab = { workspaces: "workspaces", usage: "usage", trash: "trash",
    skills: "skills", appearance: "appearance", health: "about", compaction: "context", shortcuts: "shortcuts" };
  // button：button；此处为 可重复调用的函数，函数体在调用时才执行。
  // button：在调用或事件触发时处理下方逻辑。 参数：text＝当前文本；run＝运行；cls＝当前类，供类方法创建或访问同类对象。
  const button = (text, run, cls = "") => {
    // node：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const node = el("button", "btn " + cls, text);
    // 更新 node.type；采用 文本 "button"。
    node.type = "button";
    // node.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    node.addEventListener("click", guard(async () => {
      // 更新 node.disabled；采用 true。
      node.disabled = true;
      // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
      // 更新 node.disabled；采用 false。
      try { await run(); } finally { node.disabled = false; }
    }));
    // 返回 node，本次函数调用到此结束。
    return node;
  };
  // text：当前文本；此处为 可重复调用的函数，函数体在调用时才执行。
  // 文本：在调用或事件触发时处理下方逻辑。 参数：value＝当前待处理的值；cls＝当前类，供类方法创建或访问同类对象。
  const text = (value, cls = "lede") => el("p", cls, value);
  // a settings page's pieces: a heading with tools beside it, a box, a box with its unit, a value read out
  // heading：heading；此处为 可重复调用的函数，函数体在调用时才执行。
  // heading：在调用或事件触发时处理下方逻辑。 参数：title＝界面标题；tools＝模型可调用的工具描述。
  const heading = (title, ...tools) => {
    // node：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。 box：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const node = el("div", "section-head"), box = el("span", "section-tools");
    // box.append：把子节点加入当前容器。
    box.append(...tools);
    // node.append：把子节点加入当前容器。
    node.append(el("h3", "", title), box);
    // 返回 node，本次函数调用到此结束。
    return node;
  };
  // textBox：文本容器；此处为 可重复调用的函数，函数体在调用时才执行。
  // 文本容器：在调用或事件触发时处理下方逻辑。 参数：value＝当前待处理的值；type＝type；placeholder＝placeholder。
  const textBox = (value = "", type = "text", placeholder = "") => {
    // node：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const node = el("input");
    // 更新 node.type；采用 type。
    node.type = type;
    // 更新 node.value；采用 value ?? ""。
    node.value = value ?? "";
    // 更新 node.placeholder；采用 placeholder。
    node.placeholder = placeholder;
    // 更新 node.spellcheck；采用 false。
    node.spellcheck = false;
    // 返回 node，本次函数调用到此结束。
    return node;
  };
  // iconButton：图标Button；此处为 可重复调用的函数，函数体在调用时才执行。
  // 图标Button：在调用或事件触发时处理下方逻辑。 参数：glyph＝glyph；title＝界面标题；run＝运行；cls＝当前类，供类方法创建或访问同类对象。
  const iconButton = (glyph, title, run, cls = "") => {
    // node：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const node = el("button", `icon ${cls}`.trim());
    // 更新 node.type；采用 文本 "button"。
    node.type = "button";
    // node.append：把子节点加入当前容器。
    node.append(icon(glyph));
    // 更新 node.title；采用 title。
    node.title = title;
    // node.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    node.setAttribute("aria-label", title);
    // node.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    node.addEventListener("click", guard(async () => {
      // 更新 node.disabled；采用 true。
      node.disabled = true;
      // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
      // 更新 node.disabled；采用 false。
      try { await run(); } finally { node.disabled = false; }
    }));
    // 返回 node，本次函数调用到此结束。
    return node;
  };
  // unit：单位；此处为 可重复调用的函数，函数体在调用时才执行。
  // 单位：在调用或事件触发时处理下方逻辑。 参数：node＝当前 DOM 节点；word＝当前单词。
  // box：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  // box.append：把子节点加入当前容器。
  // 返回 box，本次函数调用到此结束。
  const unit = (node, word) => { const box = el("span", "unit"); box.append(node, word); return box; };
  // value：当前待处理的值；此处为 可重复调用的函数，函数体在调用时才执行。
  // value：在调用或事件触发时处理下方逻辑。 参数：words＝单词集合。
  const value = (words) => el("span", "value", words);
  // actions：操作；此处为 可重复调用的函数，函数体在调用时才执行。
  // 操作：在调用或事件触发时处理下方逻辑。 参数：note＝补充说明；buttons＝buttons。
  const actions = (note, ...buttons) => {
    // box：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const box = el("div", "settings-actions");
    // 按条件 note 选择处理路径；不满足时继续后续分支。
    // box.append：把子节点加入当前容器。
    if (note) box.append(el("span", "note", note));
    // box.append：把子节点加入当前容器。
    box.append(...buttons);
    // 返回 box，本次函数调用到此结束。
    return box;
  };
  // disclosure：disclosure；此处为 可重复调用的函数，函数体在调用时才执行。
  // disclosure：在调用或事件触发时处理下方逻辑。 参数：title＝界面标题；content＝消息或文件内容。
  const disclosure = (title, ...content) => {
    // box：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。 summary：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const box = el("details", "more-settings"), summary = el("summary");
    // summary.append：把子节点加入当前容器。
    summary.append(icon("chev"), title);
    // box.append：把子节点加入当前容器。
    box.append(summary, ...content);
    // 返回 box，本次函数调用到此结束。
    return box;
  };
  // a shortcut as the system writes it: ⌥⌘B on a Mac, Ctrl+Alt+B elsewhere
  // pretty：pretty；此处为 可重复调用的函数，函数体在调用时才执行。
  // pretty：在调用或事件触发时处理下方逻辑。 参数：combo＝combo。
  const pretty = (combo) => {
    // parts：拆分后的内容片段；此处为 调用 combo.split 的结果。 key：查找键；此处为 调用 parts.pop 的结果。
    const parts = combo.split("+"), key = parts.pop();
    // 按条件 MOD !== "⌘" 选择处理路径；不满足时继续后续分支。
    // 返回 调用 [...parts.map((p) => (p === "Mod" ? "Ctrl" : p)), key].join 的结果，本次函数调用到此结束。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
    if (MOD !== "⌘") return [...parts.map((p) => (p === "Mod" ? "Ctrl" : p)), key].join("+");
    // 返回 ["Alt", "Shift", "Mod"].filter((m) => parts.includes(m)) .map((m) => ({ Alt: "⌥", S，本次函数调用到此结束。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：m＝当前元数据或正则匹配结果。
    return ["Alt", "Shift", "Mod"].filter((m) => parts.includes(m))
      .map((m) => ({ Alt: "⌥", Shift: "⇧", Mod: "⌘" })[m]).join("") + key;
  };
  // row：当前行；此处为 可重复调用的函数，函数体在调用时才执行。
  // 行：在调用或事件触发时处理下方逻辑。 参数：nodes＝nodes。
  // n：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  // n.append：把子节点加入当前容器。
  // 返回 n，本次函数调用到此结束。
  const row = (...nodes) => { const n = el("div", "wb-row"); n.append(...nodes); return n; };
  // field：字段；此处为 可重复调用的函数，函数体在调用时才执行。
  // 字段：在调用或事件触发时处理下方逻辑。 参数：title＝界面标题；value＝当前待处理的值；type＝type。
  const field = (title, value = "", type = "text") => {
    // wrap：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const wrap = el("label", "wb-field");
    // input：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const input = el(type === "textarea" ? "textarea" : "input");
    // 按条件 type !== "textarea" 选择处理路径；不满足时继续后续分支。
    // 更新 input.type；采用 type。
    if (type !== "textarea") input.type = type;
    // 更新 input.value；采用 value。
    input.value = value;
    // 更新 input.spellcheck；采用 false。
    input.spellcheck = false;
    // wrap.append：把子节点加入当前容器。
    wrap.append(el("span", "", title), input);
    // 返回 按字段组织的对象，本次函数调用到此结束。
    return { wrap, input };
  };
  // select：选择；此处为 可重复调用的函数，函数体在调用时才执行。
  // 选择：在调用或事件触发时处理下方逻辑。 参数：options＝选项集合；value＝当前待处理的值；change＝change。
  const select = (options, value, change) => {
    // node：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const node = el("select");
    // 逐项遍历 options；读取成员值。
    // v：遍历时对应的值；此处为 undefined（没有显式提供值）。 name：当前名称；此处为 undefined（没有显式提供值）。
    // opt：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    // 更新 opt.value；采用 v。
    // node.append：把子节点加入当前容器。
    for (const [v, name] of options) { const opt = el("option", "", name); opt.value = v; node.append(opt); }
    // 更新 node.value；采用 value。
    node.value = value;
    // 按条件 change 选择处理路径；不满足时继续后续分支。
    // node.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    if (change) node.addEventListener("change", () => change(node.value));
    // 返回 node，本次函数调用到此结束。
    return node;
  };
  // request：请求数据；此处为 可重复调用的函数，函数体在调用时才执行。
  // 请求：在调用或事件触发时处理下方逻辑。 参数：name＝当前名称；data＝本次读写的数据；sid＝会话编号。
  const request = (name, data = {}, sid = view.session) => {
    // query：查询参数或搜索文本；此处为 创建 URLSearchParams 实例。
    const query = new URLSearchParams({ ...(sid ? { session: sid } : {}), ...data });
    // 返回 调用 api 的结果，本次函数调用到此结束。
    return api(`/api/workbench/${name}?${query}`);
  };
  // post：后置；此处为 可重复调用的函数，函数体在调用时才执行。
  // 后置：在调用或事件触发时处理下方逻辑。 参数：name＝当前名称；data＝本次读写的数据；sid＝会话编号。
  const post = async (name, data = {}, sid = view.session) => {
    // result：处理结果；此处为 等待 api(`/api/workbench/${name}`, { session: sid, ...data }) 完成后的结果。
    const result = await api(`/api/workbench/${name}`, { session: sid, ...data });
    // Saving stays independent of the network, whichever editor submitted the connection.
    // 按条件 name === "connection" && result.check_required 选择处理路径；不满足时继续后续分支。
    // checkConnection：调用检查连接操作。
    if (name === "connection" && result.check_required) checkConnection(result.id, sid, true);
    // 按条件 name === "connection" && data.operation === "delete" 选择处理路径；不满足时继续后续分支。
    // connectionChecks.delete：移除失效条目。
    if (name === "connection" && data.operation === "delete") connectionChecks.delete(data.id);
    // 返回 result，本次函数调用到此结束。
    return result;
  };
  // connectionChecks：连接Checks；此处为 创建 Map 实例。
  const connectionChecks = new Map();
  // the saved model list a connection is being edited to: ticking a checklist row edits only this map, so the
  // page is not redrawn (focus and scroll stay) and drafts of other connections are never touched
  // modelListDrafts：模型列表Drafts；此处为 创建 Map 实例。
  const modelListDrafts = new Map();
  // updateConnectionChecks：更新连接Checks；此处为 可重复调用的函数，函数体在调用时才执行。
  // 更新连接Checks：在调用或事件触发时处理下方逻辑。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：node＝当前 DOM 节点。
  const updateConnectionChecks = () => document.querySelectorAll("[data-connection-check]")
    .forEach((node) => node.updateCheck());
  // discoveryMessage：discovery消息；此处为 可重复调用的函数，函数体在调用时才执行。
  // discovery消息：在调用或事件触发时处理下方逻辑。 参数：error＝捕获的错误或错误数据。
  const discoveryMessage = (error) => {
    // messages：消息列表；此处为 按字段组织的对象。
    const messages = {
      discovery_unauthorized: "认证失败（HTTP 401），请检查 API 密钥或重新登录。",
      discovery_forbidden: "访问被拒绝（HTTP 403），请检查凭据权限。",
      discovery_unsupported: "未找到模型列表接口或接口不受支持，请检查地址；仍可手动填写模型 ID。",
      discovery_timeout: "连接检查超时，可稍后重试。",
      discovery_credentials: "凭据不可用，请检查密钥变量或重新登录。",
      discovery_signin: "无法刷新登录，请检查网络或重新登录。",
      discovery_network: "无法访问服务，请检查地址、网络和 TLS 证书。",
      discovery_unknown: "无法加载模型列表，服务可能不支持此功能；仍可手动填写模型 ID。",
    };
    // 返回 调用 tr 的结果，本次函数调用到此结束。
    return tr(error.message, messages[error.code]);
  };
  // checkConnection：检查连接；此处为 可重复调用的函数，函数体在调用时才执行。
  // 检查连接：在调用或事件触发时处理下方逻辑。 参数：id＝id；sid＝会话编号；force＝是否强制尝试此操作。
  const checkConnection = (id, sid, force = false) => {
    // previous：上一次的值；此处为 调用 connectionChecks.get 的结果。
    const previous = connectionChecks.get(id);
    // 按条件 previous && !force 选择处理路径；不满足时继续后续分支。
    // 返回 previous.promise，本次函数调用到此结束。
    if (previous && !force) return previous.promise;
    // check：检查；此处为 按字段组织的对象。
    const check = { pending: true, models: null, error: null };
    // connectionChecks.set：更新映射或指定状态。
    connectionChecks.set(id, check);
    // 更新 check.promise；采用 调用 async () => { let timer; try { // Bound what the person waits for even during DNS r 的
    // 结果。
    // 立即执行的初始化函数：建立独立作用域，避免临时变量污染全局。
    check.promise = (async () => {
      // timer：延后执行的定时器句柄；此处为 undefined（没有显式提供值）。
      let timer;
      // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
      // 捕获异常；error 保留本次失败原因。
      // 更新 check.error；采用 error。
      try {
        // Bound what the person waits for even during DNS resolution or a sign-in refresh.
        // got：已取得；此处为 等待 Promise.race([post("connection-models", { id }, sid), new Promise((resolve, reject) 完成后的结
        // 果。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：resolve＝解析出；reject＝拒绝。
        const got = await Promise.race([post("connection-models", { id }, sid), new Promise((resolve, reject) => {
          // 更新 timer；采用 调用 setTimeout 的结果。
          // 回调：在调用或事件触发时处理下方逻辑。
          timer = setTimeout(() => reject(Object.assign(new Error("Connection check timed out. Try again later."),
            { code: "discovery_timeout" })), 5000);
        })]);
        // 更新 check.models；采用 got.models。
        check.models = got.models;
        // 更新 check.metadata；采用 got.metadata。
        check.metadata = got.metadata;
      } catch (error) { check.error = error; }
      finally {
        // clearTimeout：撤销旧定时任务，避免过期回调再执行。
        clearTimeout(timer);
        // 更新 check.pending；采用 false。
        check.pending = false;
        // A newer save owns the status; late results from an older address or key must not repaint it.
        // 按条件 connectionChecks.get(id) === check 选择处理路径；不满足时继续后续分支。
        // updateConnectionChecks：调用更新连接Checks操作。
        if (connectionChecks.get(id) === check) updateConnectionChecks();
      }
      // 返回 check，本次函数调用到此结束。
      return check;
    })();
    // updateConnectionChecks：调用更新连接Checks操作。
    updateConnectionChecks();
    // 返回 check.promise，本次函数调用到此结束。
    return check.promise;
  };
  // connectionCheckCard：连接检查Card；此处为 可重复调用的函数，函数体在调用时才执行。
  // 连接检查Card：在调用或事件触发时处理下方逻辑。 参数：id＝id；sid＝会话编号；current＝判断异步结果是否仍属于当前页面的函数或当前值；changed＝是否发生变化。
  // 回调：在调用或事件触发时处理下方逻辑。
  const connectionCheckCard = (id, sid, current = () => true, changed = () => {}) => {
    // status：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const status = el("span", "connection-check-status");
    // status.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    status.setAttribute("role", "status");
    // retry：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。
    const retry = button(tr("Check again", "重新检查"), () => checkConnection(id, sid, true));
    // node：当前 DOM 节点；此处为 调用 card 的结果。
    const node = card(tr("Connection check", "连接检查"), "", retry);
    // node.classList.add：把成员加入去重集合。
    node.classList.add("connection-check");
    // 更新 node.dataset.connectionCheck；采用 id。
    node.dataset.connectionCheck = id;
    // node.querySelector(".what").append：把子节点加入当前容器。
    node.querySelector(".what").append(status);
    // rendered：rendered；此处为 null。 pending：尚未提交的变更或待处理数据；此处为 undefined（没有显式提供值）。
    let rendered = null, pending;
    // 更新 node.updateCheck；采用 可重复调用的函数，函数体在调用时才执行。
    // 回调：在调用或事件触发时处理下方逻辑。
    node.updateCheck = () => {
      // 更新 node.hidden；采用 !current()。
      node.hidden = !current();
      // 按条件 node.hidden 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (node.hidden) return;
      // check：检查；此处为 调用 connectionChecks.get 的结果。
      const check = connectionChecks.get(id);
      // 更新 retry.disabled；采用 调用 Boolean 的结果。
      retry.disabled = Boolean(check?.pending);
      // 更新 retry.textContent；采用 按 check 选择候选值。
      retry.textContent = check ? tr("Check again", "重新检查") : tr("Check connection", "检查连接");
      // 更新 status.textContent；采用 按 !check 选择候选值。
      status.textContent = !check ? tr("Lists models using the saved address and credentials.",
        "使用已保存的地址和凭据获取模型列表。") : tr("Saved · ", "已保存 · ") + (check.pending
        ? tr("Checking connection…", "正在检查连接…") : check.error ? discoveryMessage(check.error)
          : check.models?.length ? tr(`${check.models.length} models found.`, `已获取 ${check.models.length} 个模型。`)
            : tr("No models listed; a model ID can still be entered manually.", "未返回模型，仍可手动填写模型 ID。"));
      // 按条件 active(node) && (rendered !== check || pending !== check?.pending) 选择处理路径；不满足时继续后续分支。
      // 更新 pending；采用 check?.pending。
      // changed：调用已变更操作。
      if (active(node) && (rendered !== check || pending !== check?.pending)) {
        // 更新 rendered；采用 check。
        rendered = check; pending = check?.pending; changed(check);
      }
    };
    // node.updateCheck：调用更新检查操作。
    node.updateCheck();
    // queueMicrotask：调用队列Microtask操作。
    // 回调：在调用或事件触发时处理下方逻辑。
    // 按条件 active(node) 选择处理路径；不满足时继续后续分支。
    // node.updateCheck：调用更新检查操作。
    queueMicrotask(() => { if (active(node)) node.updateCheck(); });
    // 返回 node，本次函数调用到此结束。
    return node;
  };
  // danger：danger；此处为 可重复调用的函数，函数体在调用时才执行。
  // danger：在调用或事件触发时处理下方逻辑。 参数：title＝界面标题；detail＝详细信息；action＝操作。
  const danger = (title, detail, action = "Continue") => confirmDialog(title, detail, action, { danger: true });
  // Settings overlays a still-usable drawer; each surface owns its attached body independently.
  // active：活跃；此处为 可重复调用的函数，函数体在调用时才执行。
  // 活跃：在调用或事件触发时处理下方逻辑。 参数：body＝请求、响应或文档正文。
  const active = (body) => body.isConnected
    && (!body.closest("dialog") || body.closest("dialog").open)
    && (!body.closest("#drawer") || !$("drawer").hidden);
  // size：当前大小；此处为 可重复调用的函数，函数体在调用时才执行。
  // 大小：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
  const size = (n) => n >= 1e9 ? `${(n / 1e9).toFixed(2)} GB` : fileSize(n || 0);
  // newSession：新建会话；此处为 可重复调用的函数，函数体在调用时才执行。
  // 新建会话：在调用或事件触发时处理下方逻辑。
  // 返回 调用 Boolean 的结果，本次函数调用到此结束。
  const newSession = async () => { await ensureSession(); return Boolean(view.session); };
  // explainFolder：explainFolder；此处为 可重复调用的函数，函数体在调用时才执行。
  // explainFolder：在调用或事件触发时处理下方逻辑。 参数：body＝请求、响应或文档正文。
  const explainFolder = (body) => body.append(panelEmpty("folder", tr("No conversation yet", "还没有会话"), tr(
    "A conversation's files, Git and preview show here. Starting one does not call a model.",
    "会话的文件、Git 与预览会显示在这里。新建会话不会调用模型。"), button(tr("Start a conversation", "新建会话"),
    // 回调：在调用或事件触发时处理下方逻辑。
    // 按条件 await newSession() 选择处理路径；不满足时继续后续分支。
    // open：调用打开操作。
    async () => { if (await newSession()) open(selected); }, "ink")));
  // feedback：在调用或事件触发时处理下方逻辑。 参数：path＝文件或资源路径；lines＝文本行集合；line＝当前一行文本。
  function feedback(path, lines = "", line = "") {
    // guard(async () => { const quote = (line || window.getSelection()?.toString() || "")：调用辅助操作。
    // 回调：在调用或事件触发时处理下方逻辑。
    // saveDrafts：调用保存Drafts操作。
    // input.focus：把键盘焦点移到目标控件。
    guard(async () => {
      // quote：quote；此处为 调用 (line || window.getSelection()?.toString() || "").slice 的结果。
      const quote = (line || window.getSelection()?.toString() || "").slice(0, 4000);
      // note：补充说明；此处为 等待 askText(tr("Review feedback", "评审反馈"), tr( "Describe the change you want. It will b 完成后的结
      // 果。
      const note = await askText(tr("Review feedback", "评审反馈"), tr(
        "Describe the change you want. It will be added to your draft, not sent automatically.",
        "描述需要修改的内容。反馈会加入草稿，不会自动发送给模型。"));
      // 按条件 !note 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!note) return;
      // reference：reference；此处为 按变量插值得到的文本。
      const reference = `${path}${lines ? ":" + lines : ""}`;
      // putInInput：调用put内部输入操作。
      putInInput(`Review: ${reference}\n${quote ? "```\n" + quote + "\n```\n" : ""}${note}`);
      // keepDraft：调用保留Draft操作。
      keepDraft(); saveDrafts(); input.focus();
      // toast：调用toast操作。
      toast(tr("Feedback added to draft", "反馈已加入草稿"));
    })();
  }
  // 编辑器：在调用或事件触发时处理下方逻辑。 参数：path＝文件或资源路径；line＝当前一行文本；sid＝会话编号。
  async function editor(path = ".", line = 1, sid = view.session) {
    await post("editor", { path, line, editor: recall("freehand.editor", "code") }, sid);
  }
  // 保存As：在调用或事件触发时处理下方逻辑。 参数：path＝文件或资源路径；sid＝会话编号。
  async function saveAs(path, sid) {
    // name：当前名称；此处为 调用 path.split("/").pop 的结果。
    const name = path.split("/").pop();
    // destination：destination；此处为 按 desktop?.saveAs 选择候选值。
    const destination = desktop?.saveAs ? await desktop.saveAs(name) : await askText("Save a copy",
      "Absolute destination path, including the new name. Existing files are never overwritten.");
    // 按条件 destination 选择处理路径；不满足时继续后续分支。
    // toast：调用toast操作。
    if (destination) { await post("save-as", { path, destination }, sid); toast("Copy saved"); }
  }
  // where Models is: a connection open, adding one, or one's advanced settings; forgotten when Settings opens
  // modelsView：模型View；此处为 按字段组织的对象。
  const modelsView = {};
  // settingsHost：设置主机；此处为 null。 settingsKey：设置键；此处为 文本 ""。
  let settingsHost = null, settingsKey = "";
  // A page of the settings window, drawn into *host*; open() of the same page later draws it there again.
  // 渲染：在调用或事件触发时处理下方逻辑。 参数：key＝查找键；host＝目标主机名；options＝选项集合。
  // 更新 settingsKey；采用 key。
  async function render(key, host, options = {}) {
    // 更新 settingsHost；采用 host。
    settingsHost = host; settingsKey = key;
    // body：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const body = el("div", "workbench");
    // 更新 body.dataset.section；采用 key。
    body.dataset.section = key;
    // host.replaceChildren：替换容器内容，避免旧节点残留。
    host.replaceChildren(body);
    // body.append：把子节点加入当前容器。
    body.append(text(tr("Loading…", "加载中…")));
    // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
    // 捕获异常；error 保留本次失败原因。
    try {
      await panels[key](body, view.session, options);
    } catch (error) {
      // 按条件 active(body) 选择处理路径；不满足时继续后续分支。
      // body.replaceChildren：替换容器内容，避免旧节点残留。
      if (active(body)) body.replaceChildren(text(error.message, "wb-error"),
        // 回调：在调用或事件触发时处理下方逻辑。
        button(tr("Try again", "重试"), () => render(key, host, options)));
    }
  }
  // 打开：在调用或事件触发时处理下方逻辑。 参数：key＝查找键。
  async function open(key = selected) {
    // 按条件 key === "terminal" 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (key === "terminal") { window.freehandPanels?.terminal.show(); return; }
    // 按条件 settingsTab[key] 选择处理路径；不满足时继续后续分支。
    if (settingsTab[key]) {
      // 按条件 settingsHost?.isConnected && settingsHost.closest("dialog")?.open && settingsKey == 选择处理路径；不满足时继续后续分支。
      if (settingsHost?.isConnected && settingsHost.closest("dialog")?.open && settingsKey === key) {
        // 返回 调用 render 的结果，本次函数调用到此结束。
        return render(key, settingsHost);
      }
      // openSettings：调用打开设置操作。
      openSettings(settingsTab[key]);                 // not awaited: it settles when the window closes
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      return;
    }
    // 按条件 !sections.some((s) => s[0] === key) 选择处理路径；不满足时继续后续分支。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：s＝当前字符串或状态对象。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (!sections.some((s) => s[0] === key)) return;
    // 更新 selected；采用 key。
    selected = key;
    // sid：会话编号；此处为 view.session。
    const sid = view.session;
    // body：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const body = el("div", "workbench");
    // 更新 body.dataset.section；采用 key。
    body.dataset.section = key;
    // openDrawer：调用打开Drawer操作。
    // 回调：在调用或事件触发时处理下方逻辑。
    openDrawer("workbench", label(key), [iconButton("refresh", tr("Refresh", "刷新"), () => open(key), "refresh")],
      [body]);
    // 按条件 ["files", "git", "preview"].includes(key) && !sid 选择处理路径；不满足时继续后续分支。
    // explainFolder：调用explainFolder操作。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (["files", "git", "preview"].includes(key) && !sid) { explainFolder(body); return; }
    // body.append：把子节点加入当前容器。
    body.append(text(tr("Loading…", "加载中…")));
    // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
    // 捕获异常；error 保留本次失败原因。
    try {
      await panels[key](body, sid);
    } catch (error) {
      // 按条件 active(body) 选择处理路径；不满足时继续后续分支。
      // body.replaceChildren：替换容器内容，避免旧节点残留。
      if (active(body)) body.replaceChildren(text(error.message, "wb-error"),
        // 回调：在调用或事件触发时处理下方逻辑。
        button(tr("Try again", "重试"), () => open(key)));
    }
  }
  // Spending through the period as one rising line: what was spent by each day, each session counted whole on the
  // day it was last used (by month for all time). A shape of the spending, not an invoice.
  // money：money；此处为 可重复调用的函数，函数体在调用时才执行。
  // money：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
  const money = (n) => n > 0 && n < 0.01 ? "<$0.01"
    : `$${n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  // 用量Buckets：在调用或事件触发时处理下方逻辑。 参数：found＝查询或匹配结果；period＝period。
  function usageBuckets(found, period) {
    // byMonth：依据Month；此处为 period === "year"。
    const byMonth = period === "year";
    // key：查找键；此处为 可重复调用的函数，函数体在调用时才执行。
    // 键：在调用或事件触发时处理下方逻辑。 参数：t＝当前文本片段或时间值。
    // d：当前目录或记录；此处为 创建 Date 实例。
    const key = (t) => { const d = new Date(t * 1000);
      // 返回 按 byMonth 选择候选值，本次函数调用到此结束。
      return byMonth ? `${d.getFullYear()}-${d.getMonth()}` : d.toDateString(); };
    // buckets：buckets；此处为 空数组。 now：当前时刻；此处为 创建 Date 实例。
    const buckets = [], now = new Date();
    // name：当前名称；此处为 可重复调用的函数，函数体在调用时才执行。
    // 名称：在调用或事件触发时处理下方逻辑。 参数：d＝当前目录或记录。
    const name = (d) => d.toLocaleDateString(undefined, byMonth ? { month: "short" }
      : { month: "short", day: "numeric" });
    // 按条件 byMonth 选择处理路径；不满足时继续后续分支。
    if (byMonth) {                                  // the whole year, the months still to come drawn empty
      // 按初始化、条件、递增顺序循环：m < 12；逐次推进到边界。
      // m：当前元数据或正则匹配结果；此处为 0。
      // d：当前目录或记录；此处为 创建 Date 实例。
      for (let m = 0; m < 12; m++) { const d = new Date(now.getFullYear(), m, 1);
        // buckets.push：按顺序保存新项。
        buckets.push({ key: key(d / 1000), label: name(d), cost: 0 }); }
    } else {
      // days：days；此处为 按 period === "week" 选择候选值。
      const days = period === "week" ? 7 : now.getDate();
      // 按初始化、条件、递增顺序循环：i >= 0；逐次推进到边界。
      // i：当前遍历位置；此处为 days - 1。
      // d：当前目录或记录；此处为 创建 Date 实例。
      // d.setDate：调用设置Date操作。
      for (let i = days - 1; i >= 0; i--) { const d = new Date(now); d.setDate(now.getDate() - i);
        // buckets.push：按顺序保存新项。
        buckets.push({ key: key(d / 1000), label: name(d), cost: 0 }); }
    }
    // at：当前处理位置或索引；此处为 创建 Map 实例。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：b＝第二个操作数或当前对象。
    const at = new Map(buckets.map((b) => [b.key, b]));
    // 逐项遍历 found；读取成员值。
    // s：当前字符串或状态对象；此处为 undefined（没有显式提供值）。
    for (const s of found) {
      // b：第二个操作数或当前对象；此处为 调用 at.get 的结果。
      const b = at.get(key(s.updated));
      // 按条件 b 选择处理路径；不满足时继续后续分支。
      // 更新 b.cost；采用 s.cost || 0。
      if (b) b.cost += s.cost || 0;
    }
    // sum：sum；此处为 0。
    let sum = 0;
    // 逐项遍历 buckets；读取成员值。
    // b：第二个操作数或当前对象；此处为 undefined（没有显式提供值）。
    // 更新 sum；采用 b.cost。
    // 更新 b.total；采用 sum。
    for (const b of buckets) { sum += b.cost; b.total = sum; }
    // 返回 buckets，本次函数调用到此结束。
    return buckets;
  }
  // a bar for each day (each month, for the year), each painted as the bars of the README's benchmark chart; the
  // hovered one says what was spent then and by then
  // How much of each plan is left, for the services that report it (/api/workbench/limits). Every service is drawn
  // the same way from the same shape; one that needs a program this machine lacks says which.
  // plan额度：在调用或事件触发时处理下方逻辑。 参数：items＝待处理条目列表；again＝again。
  function planLimits(items, again) {
    // box：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const box = el("div", "usage-limits");
    // until：终点；此处为 可重复调用的函数，函数体在调用时才执行。
    // 终点：在调用或事件触发时处理下方逻辑。 参数：t＝当前文本片段或时间值。
    const until = (t) => {
      // mins：mins；此处为 调用 Math.max 的结果。 d：当前目录或记录；此处为 调用 Math.floor 的结果。
      const mins = Math.max(0, Math.round((t * 1000 - Date.now()) / 60000)), d = Math.floor(mins / 1440);
      // h：会话根目录或当前句柄；此处为 调用 Math.floor 的结果。 m：当前元数据或正则匹配结果；此处为 mins % 60。
      const h = Math.floor(mins % 1440 / 60), m = mins % 60;
      // span：span；此处为 按 d 选择候选值。
      const span = d ? `${d}d ${h}h` : h ? `${h}h ${m}m` : `${m}m`;
      // 返回 调用 tr 的结果，本次函数调用到此结束。
      return tr(`Resets in ${span}`, `${span} 后重置`);
    };
    // name：当前名称；此处为 可重复调用的函数，函数体在调用时才执行。
    // 名称：在调用或事件触发时处理下方逻辑。 参数：w＝当前宽度或等待对象。
    const name = (w) => w.minutes >= 10080 ? tr("Weekly limit", "每周限额")
      : w.minutes >= 1440 ? tr(`${Math.round(w.minutes / 1440)}-day limit`, `${Math.round(w.minutes / 1440)} 天限额`)
        : w.minutes ? tr(`${Math.round(w.minutes / 60)}h limit`, `${Math.round(w.minutes / 60)} 小时限额`)
          : tr("Limit", "限额");
    // 逐项遍历 items；读取成员值。
    // item：当前条目；此处为 undefined（没有显式提供值）。
    for (const item of items) {
      // group：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。 head：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const group = el("div", "usage-limit-group"), head = el("div", "usage-limit-head");
      // head.append：把子节点加入当前容器。
      head.append(el("b", "", item.name));
      // 按条件 item.plan 选择处理路径；不满足时继续后续分支。
      // head.append：把子节点加入当前容器。
      if (item.plan) head.append(el("span", "plan", item.plan));
      // group.append：把子节点加入当前容器。
      group.append(head);
      // 按条件 item.state === "ok" 选择处理路径；不满足时继续后续分支。
      if (item.state === "ok") {
        // 逐项遍历 item.windows；读取成员值。
        // w：当前宽度或等待对象；此处为 undefined（没有显式提供值）。
        for (const w of item.windows) {
          // left：左侧内容或剩余量；此处为 调用 Math.round 的结果。 row：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。 what：创建的 DOM 展示节点，类名
          // 和文本由右侧参数确定；此处为 调用 el 的结果。
          const left = Math.round(100 - w.used_percent), row = el("div", "usage-limit"), what = el("div", "what");
          // what.append：把子节点加入当前容器。
          what.append(el("b", "", name(w)), el("span", "", w.resets_at ? until(w.resets_at) : ""));
          // ring：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
          const ring = el("span", "ring" + (left <= 10 ? " low" : ""));
          // ring.style.setProperty：调用设置Property操作。
          ring.style.setProperty("--left", String(left));
          // ring.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
          ring.setAttribute("aria-hidden", "true");
          // row.append：把子节点加入当前容器。
          row.append(what, el("span", "left", tr(`${left}% left`, `剩余 ${left}%`)), ring);
          // group.append：把子节点加入当前容器。
          group.append(row);
        }
      } else {
        // missing：缺失项；此处为 item.state === "missing"。 hint：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const missing = item.state === "missing", hint = el("div", "usage-limit-hint");
        // hint.append：把子节点加入当前容器。
        hint.append(text(missing ? tr(`${item.name} reports what is left of a plan only through the ${item.source}, `
          + "which is not installed on this computer. Install it and sign in to see your limits here.",
          `${item.name} 只通过 ${item.source} 提供订阅的剩余额度，而这台电脑尚未安装。安装并登录后即可在这里查看。`)
          : item.state === "signed_out" ? tr(`The ${item.source} is installed but not signed in.`,
            `${item.source} 已安装但尚未登录。`)
            : tr(`The ${item.source} could not report your limits.`, `${item.source} 未能返回额度。`)
              + (item.detail ? ` ${item.detail}` : "")));
        // steps：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const steps = el("div", "steps");
        // 逐项遍历 missing ? [item.install, item.login] : [item.login]；读取成员值。
        // command：要执行的命令；此处为 undefined（没有显式提供值）。
        for (const command of missing ? [item.install, item.login] : [item.login]) {
          // 按条件 command 选择处理路径；不满足时继续后续分支。
          // steps.append：把子节点加入当前容器。
          if (command) steps.append(el("code", "", command));
        }
        // 按条件 missing && item.can_install 选择处理路径；不满足时继续后续分支。
        if (missing && item.can_install) {
          // steps.append：把子节点加入当前容器。
          // 回调：在调用或事件触发时处理下方逻辑。
          steps.append(button(tr("Install Codex CLI…", "安装 Codex CLI…"), async () => {
            // the button only asks; what will run is spelled out, and nothing runs until the person agrees
            // yes：yes；此处为 等待 confirmDialog(tr("Install the Codex CLI?", "安装 Codex CLI？"), tr(`Freehand will run  完
            // 成后的结果。
            const yes = await confirmDialog(tr("Install the Codex CLI?", "安装 Codex CLI？"),
              tr(`Freehand will run “${item.install}” on this computer. That downloads OpenAI's Codex command-line `
                + "program from the npm registry and installs it for your user account, next to your other global "
                + "npm programs. Nothing else is changed, and Freehand does not read Codex's sign-in. Afterwards, "
                + `run “${item.login}” in a terminal to sign in. You can remove it later with `
                + "“npm uninstall -g @openai/codex”.",
              `Freehand 将在这台电脑上运行“${item.install}”：从 npm 仓库下载 OpenAI 的 Codex 命令行程序，并安装到`
                + "你的用户账号下（与其他全局 npm 程序放在一起）。不会改动其他内容，Freehand 也不会读取 Codex 的登录"
                + `信息。安装后请在终端运行“${item.login}”登录。之后可用“npm uninstall -g @openai/codex”卸载。`),
              tr("Install", "安装"));
            // 按条件 !yes 选择处理路径；不满足时继续后续分支。
            // 返回 undefined（没有显式提供值），本次函数调用到此结束。
            if (!yes) return;
            // done：是否完成或已完成对象；此处为 等待 post("limits-install", { service: item.id, confirm: true }) 完成后的结果。
            const done = await post("limits-install", { service: item.id, confirm: true });
            // 按条件 !done.ok 选择处理路径；不满足时继续后续分支。
            // toast：调用toast操作。
            if (!done.ok) toast(tr("Codex CLI was not installed.", "Codex CLI 未能安装。")
              + (done.detail ? ` ${done.detail}` : ""));
            await again();
          }, "ink"));
        }
        // steps.append：把子节点加入当前容器。
        steps.append(button(tr("Check again", "重新检查"), again));
        // hint.append：把子节点加入当前容器。
        hint.append(steps);
        // group.append：把子节点加入当前容器。
        group.append(hint);
      }
      // foot：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const foot = el("p", "lede fine-print", item.state === "ok"
        ? tr(`Reported by the ${item.source} for the account it is signed in to. `,
          `由 ${item.source} 按其登录的账号报告。`) : "");
      // 按条件 item.manage 选择处理路径；不满足时继续后续分支。
      // 更新 link.target；采用 文本 "_blank"。
      // 更新 link.rel；采用 文本 "noopener noreferrer"。
      if (item.manage) {
        // link：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const link = el("a", "", tr("Manage usage ↗", "管理用量 ↗"));
        // 更新 link.href；采用 item.manage。
        link.href = item.manage; link.target = "_blank"; link.rel = "noopener noreferrer";
        // foot.append：把子节点加入当前容器。
        foot.append(link);
      }
      // group.append：把子节点加入当前容器。
      group.append(foot);
      // box.append：把子节点加入当前容器。
      box.append(group);
    }
    // 返回 box，本次函数调用到此结束。
    return box;
  }

  // 用量Chart：在调用或事件触发时处理下方逻辑。 参数：found＝查询或匹配结果；period＝period。
  function usageChart(found, period) {
    // buckets：buckets；此处为 调用 usageBuckets 的结果。 n：数量或长度；此处为 buckets.length。
    const buckets = usageBuckets(found, period), n = buckets.length;
    // top：top；此处为 调用 Math.max 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：b＝第二个操作数或当前对象。
    const top = Math.max(...buckets.map((b) => b.cost), 0.01);
    // chart：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const chart = el("div", "usage-chart");
    // chart.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    chart.setAttribute("role", "img");
    // chart.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    chart.setAttribute("aria-label", tr("Estimated cost over time", "预估费用随时间变化"));
    // plot：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。 hits：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。 tip：创建的 DOM 展示节点
    // ，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const plot = el("div", "plot"), hits = el("div", "hits"), tip = el("div", "usage-tip");
    // centre：centre；此处为 可重复调用的函数，函数体在调用时才执行。
    // centre：在调用或事件触发时处理下方逻辑。 参数：i＝当前遍历位置。
    const centre = (i) => (i + 0.5) / n * 100;
    // heights：heights；此处为 调用 buckets.map 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：b＝第二个操作数或当前对象。
    const heights = buckets.map((b) => b.cost > 0 ? b.cost / top * 100 : 0);
    // show：显示；此处为 可重复调用的函数，函数体在调用时才执行。
    // 显示：在调用或事件触发时处理下方逻辑。 参数：i＝当前遍历位置。
    const show = (i) => {
      // [...hits.children].forEach：调用用于Each操作。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：slot＝连接槽；k＝遍历时的键或位置。
      [...hits.children].forEach((slot, k) => slot.classList.toggle("on", k === i));
      // at：当前处理位置或索引；此处为 调用 centre 的结果。 label：用于显示的简短标签；此处为 buckets[i]。 total：累计总量；此处为 buckets[i]。
      const at = centre(i), { label, total } = buckets[i];
      // 更新 tip.style.left；采用 按变量插值得到的文本。
      tip.style.left = `${at}%`;
      // 更新 tip.style.bottom；采用 按变量插值得到的文本。
      tip.style.bottom = `calc(${heights[i]}% + 12px)`;
      // 更新 tip.style.transform；采用 按变量插值得到的文本。
      tip.style.transform = `translateX(${-at}%)`;                  // the first and last stay inside the card
      // tip.replaceChildren：替换容器内容，避免旧节点残留。
      tip.replaceChildren(el("span", "", label), el("b", "", money(buckets[i].cost)),
        el("span", "", tr(`${money(total)} to date`, `累计 ${money(total)}`)));
      // chart.classList.add：把成员加入去重集合。
      chart.classList.add("reading");
    };
    // buckets.forEach：调用用于Each操作。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：b＝第二个操作数或当前对象；i＝当前遍历位置。
    buckets.forEach((b, i) => {
      // slot：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。 bar：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const slot = el("div"), bar = el("div", "bar");
      // 按条件 heights[i] 选择处理路径；不满足时继续后续分支。
      // 更新 bar.style.height；采用 按变量插值得到的文本。
      // slot.append：把子节点加入当前容器。
      // slot.classList.add：把成员加入去重集合。
      if (heights[i]) { bar.style.height = `${heights[i]}%`; slot.append(bar); } else slot.classList.add("none");
      // 更新 bar.style.animationDelay；采用 按变量插值得到的文本。
      bar.style.animationDelay = `${Math.min(i * 12, 300)}ms`;
      // slot.addEventListener：注册事件处理器，事件发生时才运行回调。
      // 回调：在调用或事件触发时处理下方逻辑。
      slot.addEventListener("mouseenter", () => show(i));
      // hits.append：把子节点加入当前容器。
      hits.append(slot);
    });
    // hits.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    hits.addEventListener("mouseleave", () => {
      // chart.classList.remove：调用移除操作。
      chart.classList.remove("reading");
      // 逐项遍历 hits.children；读取成员值。
      // slot：连接槽；此处为 undefined（没有显式提供值）。
      // slot.classList.remove：调用移除操作。
      for (const slot of hits.children) slot.classList.remove("on");
    });
    // plot.append：把子节点加入当前容器。
    plot.append(hits, tip);
    // axis：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const axis = el("div", "axis");
    // 逐项遍历 n > 2 ? [0, Math.floor((n - 1) / 2), n - 1] : [...buckets.keys()]；读取成员值。
    // i：当前遍历位置；此处为 undefined（没有显式提供值）。
    for (const i of n > 2 ? [0, Math.floor((n - 1) / 2), n - 1] : [...buckets.keys()]) {
      // label：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const label = el("span", "", buckets[i].label);
      // 更新 label.style.left；采用 按变量插值得到的文本。
      label.style.left = `${centre(i)}%`;
      // 更新 label.style.transform；采用 按变量插值得到的文本。
      label.style.transform = `translateX(${-centre(i)}%)`;
      // axis.append：把子节点加入当前容器。
      axis.append(label);
    }
    // chart.append：把子节点加入当前容器。
    chart.append(plot, axis);
    // 返回 chart，本次函数调用到此结束。
    return chart;
  }
  // each model's share of the cost as a stretch of one ring, the ring itself the logo's colours all the way round
  // (yellow at the top, through orange, red, pink and violet, to blue and cyan), parted by a thin gap between
  // models; the total in its middle, a legend beside it, and pointing at either picks out both
  // SPECTRUM：SPECTRUM；此处为 有序数组。
  const SPECTRUM = ["#ffc42e", "#ff8a2a", "#ff4a4a", "#ff4d8d", "#d43dd0", "#7a4dff", "#3a78ff", "#22c3f3"];
  // hue：hue；此处为 可重复调用的函数，函数体在调用时才执行。
  // hue：在调用或事件触发时处理下方逻辑。 参数：t＝当前文本片段或时间值。
  const hue = (t) => {
    // x：当前输入值或横坐标；此处为 Math.min(Math.max(t, 0), 1) * (SPECTRUM.length - 1)。 i：当前遍历位置；此处为 调用 Math.min 的结果。
    const x = Math.min(Math.max(t, 0), 1) * (SPECTRUM.length - 1), i = Math.min(Math.floor(x), SPECTRUM.length - 2);
    // rgb：rgb；此处为 可重复调用的函数，函数体在调用时才执行。
    // rgb：在调用或事件触发时处理下方逻辑。 参数：c＝当前字符或组件。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：k＝遍历时的键或位置。
    const rgb = (c) => [1, 3, 5].map((k) => parseInt(c.slice(k, k + 2), 16));
    // from：来自；此处为 有序数组。 to：转为；此处为 有序数组。
    const [from, to] = [rgb(SPECTRUM[i]), rgb(SPECTRUM[i + 1])];
    // 返回 按变量插值得到的文本，本次函数调用到此结束。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：v＝遍历时对应的值；k＝遍历时的键或位置。
    return `rgb(${from.map((v, k) => Math.round(v + (to[k] - v) * (x - i))).join(" ")})`;
  };
  // 模型Ring：在调用或事件触发时处理下方逻辑。 参数：models＝模型列表；cost＝本次计算的费用。
  function modelRing(models, cost) {
    // box：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。 figure：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。 legend：创建的 DOM
    // 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const box = el("div", "usage-models"), figure = el("div", "usage-ring"), legend = el("div", "usage-legend");
    // paint：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。 ranked：ranked；此处为 调用 [...models].sort 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：a＝第一个操作数或当前对象；b＝第二个操作数或当前对象。
    const paint = el("div", "paint"), ranked = [...models].sort((a, b) => b[1].cost - a[1].cost);
    // middle：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。 centre：centre；此处为 可重复调用的函数，函数体在调用时才执行。
    // centre：在调用或事件触发时处理下方逻辑。 参数：big＝big；small＝small。
    const middle = el("div", "middle"), centre = (big, small) => middle.replaceChildren(el("b", "", big),
      el("span", "", small));
    // whole：完整内容；此处为 可重复调用的函数，函数体在调用时才执行。
    // 完整内容：在调用或事件触发时处理下方逻辑。
    const whole = () => centre(money(cost), tr(`${ranked.length} model${ranked.length === 1 ? "" : "s"}`,
      `${ranked.length} 个模型`));
    // where each priced model's stretch starts and ends, as fractions of the way round
    // spans：spans；此处为 空数组。
    const spans = [];
    // at：当前处理位置或索引；此处为 0。
    let at = 0;
    // 逐项遍历 ranked；读取成员值。
    // m：当前元数据或正则匹配结果；此处为 undefined（没有显式提供值）。
    for (const [, m] of ranked) {
      // part：当前内容片段；此处为 按 cost > 0 选择候选值。
      const part = cost > 0 ? m.cost / cost : 0;
      // spans.push：按顺序保存新项。
      spans.push(part > 0 ? [at, at + part] : null);
      // 更新 at；采用 part。
      at += part;
    }
    // parts：拆分后的内容片段；此处为 spans.filter(Boolean).length。 gap：gap；此处为 按 parts > 1 选择候选值。
    const parts = spans.filter(Boolean).length, gap = parts > 1 ? 2.5 : 0;
    // draw：绘制；此处为 可重复调用的函数，函数体在调用时才执行。
    // 绘制：在调用或事件触发时处理下方逻辑。 参数：k＝遍历时的键或位置。
    const draw = (k) => {
      // stops：渐变控制点；此处为 空数组。
      const stops = [];
      // spans.forEach：调用用于Each操作。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：span＝span；i＝当前遍历位置。
      spans.forEach((span, i) => {
        // 按条件 !span 选择处理路径；不满足时继续后续分支。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        if (!span) return;
        // start：起始位置或起始状态；此处为 调用 span.map 的结果。 end：结束位置；此处为 调用 span.map 的结果。 from：来自；此处为 start + gap / 2。 to：转为；此处
        // 为 调用 Math.max 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：t＝当前文本片段或时间值。
        const [start, end] = span.map((t) => t * 360), from = start + gap / 2, to = Math.max(end - gap / 2, from);
        // shade：shade；此处为 可重复调用的函数，函数体在调用时才执行。
        // shade：在调用或事件触发时处理下方逻辑。 参数：c＝当前字符或组件。
        const shade = (c) => k === null || k === i ? c : `color-mix(in srgb, ${c} 22%, transparent)`;
        // stops.push：按顺序保存新项。
        stops.push(`transparent ${start}deg ${from}deg`);
        // 按初始化、条件、递增顺序循环：d < to；逐次推进到边界。
        // d：当前目录或记录；此处为 from。
        // stops.push：按顺序保存新项。
        for (let d = from; d < to; d += 12) stops.push(`${shade(hue(d / 360))} ${d}deg`);
        // stops.push：按顺序保存新项。
        stops.push(`${shade(hue(to / 360))} ${to}deg`, `transparent ${to}deg ${end}deg`);
      });
      // 更新 paint.style.background；采用 按 stops.length 选择候选值。
      paint.style.background = stops.length ? `conic-gradient(${stops.join(", ")})` : "var(--fill)";
    };
    // two services can offer a model of the same name: then each says which it is
    // names：名称集合；此处为 调用 ranked.map 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：m＝当前元数据或正则匹配结果。
    const names = ranked.map(([m]) => modelLabel(m) || "Unknown model");
    // lines：文本行集合；此处为 空数组。
    const lines = [];
    // ranked.forEach：调用用于Each操作。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：name＝当前名称；m＝当前元数据或正则匹配结果；i＝当前遍历位置。
    ranked.forEach(([name, m], i) => {
      // shown：最终展示内容；此处为 modelLabel(name) || tr("Unknown model", "未知模型")。
      const shown = modelLabel(name) || tr("Unknown model", "未知模型");
      // twin：twin；此处为 names.filter((n) => n === shown).length > 1。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
      const twin = names.filter((n) => n === shown).length > 1;
      // share：占比；此处为 按 cost > 0 && m.cost > 0 选择候选值。
      const share = cost > 0 && m.cost > 0 ? Math.max(1, Math.round(m.cost / cost * 100)) : 0;
      // line：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。 what：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。 dot：创建的 DOM 展示
      // 节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const line = el("div", "usage-model"), what = el("div", "what"), dot = el("span", "dot");
      // 更新 dot.style.background；采用 按 spans[i] 选择候选值。
      dot.style.background = spans[i] ? hue((spans[i][0] + spans[i][1]) / 2) : "var(--fill-strong)";
      // what.append：把子节点加入当前容器。
      what.append(el("b", "", shown), el("span", "", [twin ? name : "",
        tr(`${m.count} conversation${m.count === 1 ? "" : "s"}`, `${m.count} 个会话`)].filter(Boolean).join(" · ")));
      // line.append：把子节点加入当前容器。
      line.append(dot, what, el("span", "share", share ? `${share}%` : ""),
        el("span", "amount", m.cost > 0 || m.priced ? money(m.cost) : tr("No price", "无价格")));
      // 更新 line.title；采用 name || ""。
      line.title = name || "";
      // line.addEventListener：注册事件处理器，事件发生时才运行回调。
      // 回调：在调用或事件触发时处理下方逻辑。
      line.addEventListener("mouseenter", () => pick(i));
      // legend.append：把子节点加入当前容器。
      legend.append(line);
      // lines.push：按顺序保存新项。
      lines.push([line, share, shown]);
    });
    // picked：picked；此处为 null。
    let picked = null;
    // pick：当前选择的候选项；此处为 可重复调用的函数，函数体在调用时才执行。
    // 选择：在调用或事件触发时处理下方逻辑。 参数：k＝遍历时的键或位置。
    const pick = (k) => {
      // 按条件 k === picked 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (k === picked) return;
      // 更新 picked；采用 k。
      picked = k;
      // box.classList.toggle：调用toggle操作。
      box.classList.toggle("reading", k !== null);
      // lines.forEach：调用用于Each操作。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：line＝当前一行文本；i＝当前遍历位置。
      lines.forEach(([line], i) => line.classList.toggle("on", i === k));
      // draw：调用绘制操作。
      draw(k);
      // 按条件 k === null || !lines[k][1] 选择处理路径；不满足时继续后续分支。
      // whole：调用完整内容操作。
      // centre：调用centre操作。
      if (k === null || !lines[k][1]) whole(); else centre(`${lines[k][1]}%`, lines[k][2]);
    };
    // the ring is one painted circle: which stretch the pointer is on is read from its angle
    // figure.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
    figure.addEventListener("mousemove", (event) => {
      // r：当前记录或红色通道；此处为 调用 figure.getBoundingClientRect 的结果。 x：当前输入值或横坐标；此处为 event.clientX - r.left - r.width / 2。
      const r = figure.getBoundingClientRect(), x = event.clientX - r.left - r.width / 2;
      // y：纵坐标或当前行号；此处为 event.clientY - r.top - r.height / 2。 far：far；此处为 Math.hypot(x, y) / (r.width / 2)。
      const y = event.clientY - r.top - r.height / 2, far = Math.hypot(x, y) / (r.width / 2);
      // t：当前文本片段或时间值；此处为 ((Math.atan2(x, -y) / (2 * Math.PI)) + 1) % 1。
      const t = ((Math.atan2(x, -y) / (2 * Math.PI)) + 1) % 1;
      // k：遍历时的键或位置；此处为 按 far > 0.72 && far <= 1 选择候选值。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：span＝span。
      const k = far > 0.72 && far <= 1 ? spans.findIndex((span) => span && t >= span[0] && t < span[1]) : -1;
      // pick：调用选择操作。
      pick(k < 0 ? null : k);
    });
    // box.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    box.addEventListener("mouseleave", () => pick(null));
    // draw：调用绘制操作。
    draw(null);
    // whole：调用完整内容操作。
    whole();
    // figure.append：把子节点加入当前容器。
    figure.append(paint, middle);
    // box.append：把子节点加入当前容器。
    box.append(figure, legend);
    // 返回 box，本次函数调用到此结束。
    return box;
  }
  // panels：panels；此处为 按字段组织的对象。
  const panels = {
    // 文件：在调用或事件触发时处理下方逻辑。 参数：body＝请求、响应或文档正文；sid＝会话编号。
    async files(body, sid) {
      // where the list was, per conversation: back from a file, or the tab opened again, it is there still
      // folder：项目目录；此处为 filesAt.get(sid) || { folder: ".", root: "work", order: "name", mode: "all" }。 root：根目录或入口
      // 节点；此处为 filesAt.get(sid) || { folder: ".", root: "work", order: "name", mode: "all" }。 order：order；此处为 file
      // sAt.get(sid) || { folder: ".", root: "work", order: "name", mode: "all" }。 mode：当前处理模式；此处为 filesAt.get(sid
      // ) || { folder: ".", root: "work", order: "name", mode: "all" }。
      let { folder, root, order, mode } = filesAt.get(sid) || { folder: ".", root: "work", order: "name", mode: "all" };
      // tree：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。 bread：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const tree = el("div", "file-tree"), bread = el("div", "wb-breadcrumb");
      // the filter says what it is in the field itself, as a search field does
      // search：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const search = el("input", "wb-filter");
      // 更新 search.type；采用 文本 "search"。
      search.type = "search";
      // 更新 search.placeholder；采用 调用 tr 的结果。
      search.placeholder = tr("Filter this folder", "筛选当前文件夹");
      // search.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      search.setAttribute("aria-label", search.placeholder);
      // 更新 search.autocomplete；采用 文本 "off"。
      search.autocomplete = "off";
      // 更新 search.spellcheck；采用 false。
      search.spellcheck = false;
      // items：待处理条目列表；此处为 空数组。
      let items = [];
      // select1：select1；此处为 可重复调用的函数，函数体在调用时才执行。
      // select1：在调用或事件触发时处理下方逻辑。 参数：row＝当前行。
      const select1 = (row) => {
        // tree.querySelectorAll(".file-row.selected").forEach：调用用于Each操作。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：r＝当前记录或红色通道。
        tree.querySelectorAll(".file-row.selected").forEach((r) => r.classList.remove("selected"));
        // row.classList.add：把成员加入去重集合。
        row.classList.add("selected");
      };
      // a row's other actions are in its menu, under the pointer, instead of a row of buttons above the list
      // rowMenu：行Menu；此处为 可重复调用的函数，函数体在调用时才执行。
      // 行Menu：在调用或事件触发时处理下方逻辑。 参数：anchor＝当前预览依附的标记节点；item＝当前条目；f＝当前文件句柄或回调。
      const rowMenu = (anchor, item, f) => {
        // select1：调用select1操作。
        select1(item);
        // 按条件 f.directory 选择处理路径；不满足时继续后续分支。
        if (f.directory) {
          // popMenu：调用popMenu操作。
          // 回调：在调用或事件触发时处理下方逻辑。
          // 更新 folder；采用 f.path。
          // guard(load)：调用辅助操作。
          popMenu(anchor, [f.name, ["Open", () => { folder = f.path; guard(load)(); }],
            // 回调：在调用或事件触发时处理下方逻辑。
            ["Open in editor", () => editor(f.path, 1, sid)], "-", ["Copy path", () => copy(f.path, "path copied")]]);
        } else {
          // extra：附加；此处为 有序数组。
          // 回调：在调用或事件触发时处理下方逻辑。
          const extra = [["Save as…", () => saveAs(f.path, sid)], ["Feedback", () => feedback(f.path)]];
          void fileMenu(anchor, sid, f.path, extra);
        }
      };
      // render：渲染；此处为 可重复调用的函数，函数体在调用时才执行。
      // 渲染：在调用或事件触发时处理下方逻辑。
      const render = () => {
        // tree.replaceChildren：替换容器内容，避免旧节点残留。
        tree.replaceChildren();
        // found：查询或匹配结果；此处为 调用 items.filter 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：f＝当前文件句柄或回调。
        const found = items.filter((f) => f.name.toLowerCase().includes(search.value.toLowerCase()));
        // found.sort：调用排序操作。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：a＝第一个操作数或当前对象；b＝第二个操作数或当前对象。
        found.sort((a, b) => Number(b.directory) - Number(a.directory)
          || (order === "modified" ? b.modified - a.modified : a.name.localeCompare(b.name)));
        // 逐项遍历 found；读取成员值。
        // f：当前文件句柄或回调；此处为 undefined（没有显式提供值）。
        for (const f of found) {
          // item：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
          const item = el("div", "file-row");
          // name：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
          // 回调：在调用或事件触发时处理下方逻辑。
          const name = button("", async () => {
            // select1：调用select1操作。
            select1(item);
            // 按条件 f.directory 选择处理路径；不满足时继续后续分支。
            // 更新 folder；采用 f.path。
            // previewFile：调用预览文件操作。
            if (f.directory) { folder = f.path; await load(); } else previewFile(sid, f.path);
          }, f.directory ? "file-name folder" : "file-name");
          // name.replaceChildren：替换容器内容，避免旧节点残留。
          name.replaceChildren(icon(f.directory ? "folder" : "file"), el("span", "", f.name));
          // 更新 name.title；采用 f.path。
          name.title = f.path;
          // name.addEventListener：注册事件处理器，事件发生时才运行回调。
          // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
          // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
          // rowMenu：调用行Menu操作。
          name.addEventListener("contextmenu", (event) => { event.preventDefault(); rowMenu(name, item, f); });
          // more：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
          const more = el("button", "icon row-more");
          // 更新 more.type；采用 文本 "button"。
          more.type = "button";
          // more.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
          more.setAttribute("aria-label", `More for ${f.name}`);
          // more.append：把子节点加入当前容器。
          more.append(icon("more"));
          // more.addEventListener：注册事件处理器，事件发生时才运行回调。
          // 回调：在调用或事件触发时处理下方逻辑。
          more.addEventListener("click", () => rowMenu(more, item, f));
          // item.append：把子节点加入当前容器。
          item.append(name, el("span", "sub", f.directory ? "" : size(f.bytes)), more);
          // tree.append：把子节点加入当前容器。
          tree.append(item);
        }
        // 按条件 !found.length 选择处理路径；不满足时继续后续分支。
        if (!found.length) {
          // tree.append：把子节点加入当前容器。
          tree.append(text(search.value ? tr("Nothing here matches.", "没有匹配的文件。")
            : tr("This folder is empty.", "此文件夹为空。"), "lede empty"));
        }
      };
      // load：加载；此处为 可重复调用的函数，函数体在调用时才执行。
      // 加载：在调用或事件触发时处理下方逻辑。
      const load = async () => {
        // data：本次读写的数据；此处为 等待 request("files", { root, path: folder }, sid) 完成后的结果。
        const data = await request("files", { root, path: folder }, sid);
        // 按条件 !active(body) 选择处理路径；不满足时继续后续分支。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        if (!active(body)) return;
        // 更新 folder；采用 data.folder。
        folder = data.folder;
        // filesAt.set：更新映射或指定状态。
        filesAt.set(sid, { folder, root, order, mode });
        // 更新 items；采用 data.items。
        items = data.items;
        // 按条件 mode === "changed" 选择处理路径；不满足时继续后续分支。
        if (mode === "changed") {
          // changes：待应用的变更；此处为 等待 api(`/api/sessions/${sid}/changes`) 完成后的结果。
          const changes = await api(`/api/sessions/${sid}/changes`);
          // paths：待处理路径集合；此处为 创建 Set 实例。
          // 回调：在调用或事件触发时处理下方逻辑。 参数：f＝当前文件句柄或回调。
          const paths = new Set(changes.files.map((f) => data.root + "/" + f.path));
          // 更新 items；采用 调用 items.filter 的结果。
          // 回调：在调用或事件触发时处理下方逻辑。 参数：f＝当前文件句柄或回调。
          items = items.filter((f) => f.directory || paths.has(f.path));
        }
        // the folder as the steps from the top one, each a way back up
        // steps：步骤；此处为 空数组。
        const steps = [];
        // inside：inside；此处为 按 folder.startsWith(data.root) 选择候选值。
        const inside = folder.startsWith(data.root) ? folder.slice(data.root.length).split("/").filter(Boolean) : [];
        // top：top；此处为 按 root === "session" 选择候选值。
        const top = root === "session" ? tr("Conversation data", "会话数据") : baseName(data.root) || data.root;
        // [top, ...inside].forEach：调用用于Each操作。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：name＝当前名称；i＝当前遍历位置。
        [top, ...inside].forEach((name, i) => {
          // target：目标位置或对象；此处为 调用 [data.root, ...inside.slice(0, i)].join 的结果。
          const target = [data.root, ...inside.slice(0, i)].join("/");
          // 按条件 i 选择处理路径；不满足时继续后续分支。
          // steps.push：按顺序保存新项。
          if (i) steps.push(el("span", "crumb-sep", "/"));
          // step：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
          // 回调：在调用或事件触发时处理下方逻辑。
          // 更新 folder；采用 target。
          // 返回 调用 load 的结果，本次函数调用到此结束。
          const step = button(name, () => { folder = target; return load(); }, "crumb");
          // 更新 step.title；采用 target。
          step.title = target;
          // 更新 step.disabled；采用 i === inside.length。
          step.disabled = i === inside.length;
          // steps.push：按顺序保存新项。
          steps.push(step);
        });
        // bread.replaceChildren：替换容器内容，避免旧节点残留。
        bread.replaceChildren(...steps);
        // 更新 bread.title；采用 folder。
        bread.title = folder;
        // render：按最新状态绘制界面。
        render();
      };
      // search.addEventListener：注册事件处理器，事件发生时才运行回调。
      search.addEventListener("input", render);
      // promote：promote；此处为 可重复调用的函数，函数体在调用时才执行。
      // promote：在调用或事件触发时处理下方逻辑。
      const promote = async () => {
        // destination：destination；此处为 等待 askText("Move to project", "Choose a new absolute project folder. Files w
        // ill be " + 完成后的结果。
        const destination = await askText("Move to project", "Choose a new absolute project folder. Files will be "
          + "copied or moved there. You will choose how to preserve the original files next.");
        // 按条件 !destination 选择处理路径；不满足时继续后续分支。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        if (!destination) return;
        // mode：当前处理模式；此处为 等待 openDialog((box, done) => { box.append(el("h2", "", "Copy or move working files?"), 完
        // 成后的结果。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：box＝容器；done＝是否完成或已完成对象。
        const mode = await openDialog((box, done) => {
          // box.append：把子节点加入当前容器。
          // 回调：在调用或事件触发时处理下方逻辑。
          box.append(el("h2", "", "Copy or move working files?"), text("The original conversation and its context "
            + "stay in place. Moving leaves its working folder empty and old file links may no longer work. "
            + "Shared workspaces can only be copied."), row(button("Cancel", () => done(null)),
            // 回调：在调用或事件触发时处理下方逻辑。
            button("Copy (keep original)", () => done("copy")), button("Move files", () => done("move"))));
        });
        // 按条件 !mode 选择处理路径；不满足时继续后续分支。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        if (!mode) return;
        // done：是否完成或已完成对象；此处为 等待 post("promote", { destination, move: mode === "move", confirm: true }, sid) 完成后的结
        // 果。
        const done = await post("promote", { destination, move: mode === "move", confirm: true }, sid);
        await addProject(done.path);
        // toast：调用toast操作。
        toast("Project ready. Start a new conversation there; the original conversation history is preserved.");
      };
      // tools：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const tools = el("button", "icon");
      // 更新 tools.type；采用 文本 "button"。
      tools.type = "button";
      // 更新 tools.title；采用 调用 tr 的结果。
      tools.title = tr("View options and actions", "显示选项与操作");
      // tools.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      tools.setAttribute("aria-label", tr("Folder actions", "文件夹操作"));
      // tools.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      tools.setAttribute("aria-haspopup", "menu");
      // tools.append：把子节点加入当前容器。
      tools.append(icon("more"));
      // tick：tick；此处为 可重复调用的函数，函数体在调用时才执行。
      // tick：在调用或事件触发时处理下方逻辑。 参数：on＝响应；words＝单词集合。
      const tick = (on, words) => `${on ? "✓ " : ""}${words}`;
      // tools.addEventListener：注册事件处理器，事件发生时才运行回调。
      // 回调：在调用或事件触发时处理下方逻辑。
      tools.addEventListener("click", () => popMenu(tools, [
        tr("Show", "显示"),
        // 回调：在调用或事件触发时处理下方逻辑。
        // 更新 mode；采用 文本 "all"。
        // 更新 folder；采用 文本 "."。
        // guard(load)：调用辅助操作。
        [tick(root === "work" && mode === "all", tr("All files", "全部文件")), () => {
          // 更新 root；采用 文本 "work"。
          root = "work"; mode = "all"; folder = "."; guard(load)(); }],
        // 回调：在调用或事件触发时处理下方逻辑。
        // 更新 mode；采用 文本 "changed"。
        // 更新 folder；采用 文本 "."。
        // guard(load)：调用辅助操作。
        [tick(root === "work" && mode === "changed", tr("Changed files", "改动的文件")), () => {
          // 更新 root；采用 文本 "work"。
          root = "work"; mode = "changed"; folder = "."; guard(load)(); }],
        // 回调：在调用或事件触发时处理下方逻辑。
        // 更新 mode；采用 文本 "all"。
        // 更新 folder；采用 文本 "."。
        // guard(load)：调用辅助操作。
        [tick(root === "session", tr("Conversation data", "会话数据")), () => {
          // 更新 root；采用 文本 "session"。
          root = "session"; mode = "all"; folder = "."; guard(load)(); }],
        "-",
        tr("Sort by", "排序"),
        // 回调：在调用或事件触发时处理下方逻辑。
        // 更新 order；采用 文本 "name"。
        // filesAt.set：更新映射或指定状态。
        // render：按最新状态绘制界面。
        [tick(order === "name", tr("Name", "名称")), () => { order = "name"; filesAt.set(sid, { folder, root, order,
          mode }); render(); }],
        // 回调：在调用或事件触发时处理下方逻辑。
        // 更新 order；采用 文本 "modified"。
        // render：按最新状态绘制界面。
        [tick(order === "modified", tr("Recently modified", "最近修改")), () => { order = "modified";
          // filesAt.set：更新映射或指定状态。
          filesAt.set(sid, { folder, root, order, mode }); render(); }],
        "-",
        // 回调：在调用或事件触发时处理下方逻辑。
        [tr("Open working folder", "打开工作文件夹"), () => post("open-folder", {}, sid)],
        // 回调：在调用或事件触发时处理下方逻辑。
        [tr("Open in editor", "在编辑器中打开"), () => editor(".", 1, sid)],
        [tr("Move to project…", "迁移到项目…"), guard(promote)],
      ]));
      // bar：进度条；此处为 调用 row 的结果。
      const bar = row(bread, tools);
      // bar.classList.add：把成员加入去重集合。
      bar.classList.add("files-bar");
      // body.replaceChildren：替换容器内容，避免旧节点残留。
      body.replaceChildren(bar, search, tree);
      await load();
    },
    // Git：在调用或事件触发时处理下方逻辑。 参数：body＝请求、响应或文档正文；sid＝会话编号。
    // views.Changes：调用变更操作。
    async git(body, sid) {
      // data：本次读写的数据；此处为 等待 request("git", {}, sid) 完成后的结果。
      const data = await request("git", {}, sid);
      // 按条件 !active(body) 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!active(body)) return;
      // content：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。 tabs：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const content = el("div", "git-content"), tabs = el("div", "wb-tabs");
      // refresh：刷新；此处为 可重复调用的函数，函数体在调用时才执行。
      // 刷新：在调用或事件触发时处理下方逻辑。
      const refresh = () => open("git");
      // op：操作码；此处为 可重复调用的函数，函数体在调用时才执行。
      // 操作码：在调用或事件触发时处理下方逻辑。 参数：action＝操作；extra＝附加。
      const op = async (action, extra = {}) => {
        // result：处理结果；此处为 等待 post("git", { action, ...extra }, sid) 完成后的结果。
        const result = await post("git", { action, ...extra }, sid);
        // 按条件 result.output 选择处理路径；不满足时继续后续分支。
        // toast：调用toast操作。
        if (result.output) toast(result.output.slice(-300));
        // 按条件 result.path 选择处理路径；不满足时继续后续分支。
        if (result.path) {
          await addProject(result.path);
          // toast：调用toast操作。
          toast("Worktree created. New conversations here have an isolated working folder.");
        } else await refresh();
      };
      // remote：Git 远端；此处为 可重复调用的函数，函数体在调用时才执行。
      // 远端：在调用或事件触发时处理下方逻辑。 参数：action＝操作。
      const remote = async (action) => {
        // where：目标位置；此处为 按 action === "push" && data.push_to 选择候选值。
        const where = action === "push" && data.push_to ? ` Push goes to ${data.push_to}.` : "";
        // 按条件 await danger(cap(action), "Use this branch's configured remote? Git credentials and 选择处理路径；不满足时继续后续分
        // 支。
        if (await danger(cap(action), "Use this branch's configured remote? Git credentials and hooks are used. "
          + "Pull is fast-forward only; push never force-pushes." + where, cap(action))) {
          // upstream：上游；此处为 文本 ""。
          let upstream = "";
          // 按条件 action === "push" && !data.upstream 选择处理路径；不满足时继续后续分支。
          if (action === "push" && !data.upstream) {
            // 更新 upstream；采用 等待 askText("Set upstream", "Remote name for this branch", data.remotes[0] || "origin"
            // ) 完成后的结果。
            upstream = await askText("Set upstream", "Remote name for this branch", data.remotes[0] || "origin");
            // 按条件 !upstream 选择处理路径；不满足时继续后续分支。
            // 返回 undefined（没有显式提供值），本次函数调用到此结束。
            if (!upstream) return;
          }
          await op(action, { confirm: true, upstream,
            ...(action === "push" && data.push_to && !upstream ? { expect: data.push_to } : {}) });
        }
      };
      // summary：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const summary = el("span", "git-branch");
      // summary.append：把子节点加入当前容器。
      summary.append(icon("gitbranch"), el("b", "", data.branch || tr("Detached HEAD", "游离 HEAD")));
      // sync：sync；此处为 按 data.ahead || data.behind 选择候选值。
      const sync = data.ahead || data.behind ? `↑${data.ahead} ↓${data.behind}`
        : data.upstream ? tr("Up to date", "已同步") : tr("No upstream", "未设置上游");
      // summary.append：把子节点加入当前容器。
      summary.append(el("span", "git-sync", sync));
      // 更新 summary.title；采用 调用 [data.root, data.upstream || tr("No upstream", "未设置上游")].join 的结果。
      summary.title = [data.root, data.upstream || tr("No upstream", "未设置上游")].join("\n");
      // more：其余；此处为 调用 iconButton 的结果。
      // 回调：在调用或事件触发时处理下方逻辑。
      const more = iconButton("more", tr("Git actions", "Git 操作"), () => popMenu(more, [
        // 回调：在调用或事件触发时处理下方逻辑。 参数：action＝操作。
        // 回调：在调用或事件触发时处理下方逻辑。
        ...["fetch", "pull", "push"].map((action) => [tr(cap(action)), () => guard(remote)(action)]),
        // 回调：在调用或事件触发时处理下方逻辑。
        [tr("Open in editor", "在编辑器中打开"), () => guard(() => editor(".", 1, sid))()],
        "-",
        // 回调：在调用或事件触发时处理下方逻辑。
        [tr("Stash (including untracked)", "贮藏（含未跟踪文件）"), () => guard(op)("stash")],
        // 回调：在调用或事件触发时处理下方逻辑。
        [tr("Pop stash", "恢复最近的贮藏"), () => guard(op)("stash-pop")],
      ]), "git-options");
      // more.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      more.setAttribute("aria-haspopup", "menu");
      // heading：heading；此处为 调用 row 的结果。
      const heading = row(summary, more);
      // heading.classList.add：把成员加入去重集合。
      heading.classList.add("git-heading");
      // body.replaceChildren：替换容器内容，避免旧节点残留。
      body.replaceChildren(heading, tabs, content);
      // views：views；此处为 按字段组织的对象。
      const views = {
        // 变更：在调用或事件触发时处理下方逻辑。
        Changes() {
          // chosen：已选值；此处为 创建 Set 实例。 list：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。 patch：创建的 DOM 展示节点，类名和文本由右侧参数确
          // 定；此处为 调用 el 的结果。
          const chosen = new Set(), list = el("div", "git-files"), patch = el("div", "git-patch diff");
          // selection：selection；此处为 调用 row 的结果。
          const selection = row();
          // 更新 selection.hidden；采用 true。
          selection.hidden = true;
          // selection.classList.add：把成员加入去重集合。
          selection.classList.add("git-selection");
          // 更新 patch.tabIndex；采用 0。
          patch.tabIndex = 0;
          // detail：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。 selected：已选；此处为 按字段组织的对象。
          const detail = el("div", "wb-review"), selected = { path: "", staged: false };
          // show：显示；此处为 可重复调用的函数，函数体在调用时才执行。
          // 显示：在调用或事件触发时处理下方逻辑。 参数：file＝当前文件；staged＝staged。
          // 更新 selected.staged；采用 staged。
          const show = async (file, staged) => {
            // 更新 selected.path；采用 file.path。
            selected.path = file.path; selected.staged = staged;
            // diff：文件差异；此处为 等待 request("git-diff", { path: file.path, staged: staged ? "1" : "0", untracked: file.
            //  完成后的结果。
            const diff = await request("git-diff", { path: file.path, staged: staged ? "1" : "0",
              untracked: file.index === "?" ? "1" : "0" }, sid);
            // 按条件 !active(body) 选择处理路径；不满足时继续后续分支。
            // 返回 undefined（没有显式提供值），本次函数调用到此结束。
            if (!active(body)) return;
            // coloured as the conversation's diffs are, and opened with the file rather than below the fold
            // 更新 patch.innerHTML；采用 按 diff.patch 选择候选值。
            patch.innerHTML = diff.patch ? diffHtml(diff.patch) : "";
            // 按条件 !diff.patch 选择处理路径；不满足时继续后续分支。
            // 更新 patch.textContent；采用 调用 tr 的结果。
            if (!diff.patch) patch.textContent = tr("No textual difference.", "没有文本差异。");
            // 按条件 diff.cut 选择处理路径；不满足时继续后续分支。
            // patch.append：把子节点加入当前容器。
            if (diff.cut) patch.append(text(tr("Diff truncated", "差异已截断")));
            // list.querySelectorAll(".wb-row").forEach：调用用于Each操作。
            // 回调：在调用或事件触发时处理下方逻辑。 参数：r＝当前记录或红色通道。
            list.querySelectorAll(".wb-row").forEach((r) => r.classList.toggle("on", r.dataset.path === file.path));
            // detail.replaceChildren：替换容器内容，避免旧节点残留。
            detail.replaceChildren(row(text(tr(staged ? "Staged" : "Working tree", staged ? "已暂存" : "工作目录")),
              // 回调：在调用或事件触发时处理下方逻辑。
              button("Preview", () => previewFile(sid, data.root + "/" + file.path)),
              // 回调：在调用或事件触发时处理下方逻辑。
              button("Feedback", () => feedback(file.path)),
              // 回调：在调用或事件触发时处理下方逻辑。
              button("Editor", () => editor(data.root + "/" + file.path, 1, sid))), patch);
          };
          // 逐项遍历 data.files；读取成员值。
          // f：当前文件句柄或回调；此处为 undefined（没有显式提供值）。
          // 更新 check.type；采用 文本 "checkbox"。
          // check.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
          for (const f of data.files) {
            // check：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
            const check = el("input"); check.type = "checkbox"; check.setAttribute("aria-label", `Select ${f.path}`);
            // check.addEventListener：注册事件处理器，事件发生时才运行回调。
            // 回调：在调用或事件触发时处理下方逻辑。
            check.addEventListener("change", () => {
              // 按条件 check.checked 选择处理路径；不满足时继续后续分支。
              // chosen.add：把成员加入去重集合。
              // chosen.delete：移除失效条目。
              if (check.checked) chosen.add(f.path); else chosen.delete(f.path);
              // 更新 selection.hidden；采用 !chosen.size。
              selection.hidden = !chosen.size;
            });
            // name：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
            // 回调：在调用或事件触发时处理下方逻辑。
            const name = button("", () => show(f, false), "file-name");
            // code：状态码、代码文本或错误代号；此处为 `${f.index}${f.worktree}`.trim() || "M"。
            const code = `${f.index}${f.worktree}`.trim() || "M";
            // name.replaceChildren：替换容器内容，避免旧节点残留。
            name.replaceChildren(el("span", `git-st st-${code[0] === "?" ? "U" : code[0]}`, code), el("span", "",
              f.path));
            // line：当前一行文本；此处为 调用 row 的结果。
            const line = row(check, name);
            // 按条件 f.unchecked 选择处理路径；不满足时继续后续分支。
            if (f.unchecked) {
              // 更新 line.title；采用 调用 tr 的结果。
              line.title = tr("A content filter this repository configures was not run, so this file may not have "
                + "changed", "此仓库配置的内容过滤器未运行，该文件可能并未改动");
              // line.append：把子节点加入当前容器。
              line.append(el("span", "git-unchecked", tr("not checked", "未计算")));
            }
            // 更新 line.dataset.path；采用 f.path。
            line.dataset.path = f.path;
            // 按条件 f.index !== " " && f.index !== "?" 选择处理路径；不满足时继续后续分支。
            // line.append：把子节点加入当前容器。
            // 回调：在调用或事件触发时处理下方逻辑。
            if (f.index !== " " && f.index !== "?") line.append(button("Staged", () => show(f, true)));
            // list.append：把子节点加入当前容器。
            list.append(line);
          }
          // 按条件 !data.files.length 选择处理路径；不满足时继续后续分支。
          // list.append：把子节点加入当前容器。
          if (!data.files.length) list.append(panelEmpty("checkCircle", tr("Nothing to commit", "没有可提交的内容"),
            tr("Working tree clean", "工作区干净")));
          // message：消息文本或消息对象；此处为 调用 field 的结果。
          const message = field("Commit message");
          // 更新 message.input.value；采用 commitDrafts.get(data.root) || ""。
          message.input.value = commitDrafts.get(data.root) || "";
          // message.input.addEventListener：注册事件处理器，事件发生时才运行回调。
          // 回调：在调用或事件触发时处理下方逻辑。
          message.input.addEventListener("input", () => commitDrafts.set(data.root, message.input.value));
          // selectedPaths：已选路径；此处为 可重复调用的函数，函数体在调用时才执行。
          // 已选路径：在调用或事件触发时处理下方逻辑。
          const selectedPaths = () => {
            // 按条件 !chosen.size 选择处理路径；不满足时继续后续分支。
            // 抛出 new Error("Select files first.")，交给调用方的错误路径处理。
            if (!chosen.size) throw new Error("Select files first.");
            // 返回 有序数组，本次函数调用到此结束。
            return [...chosen];
          };
          // selection.append：把子节点加入当前容器。
          // 回调：在调用或事件触发时处理下方逻辑。
          selection.append(button("Stage selected", () => op("stage", { paths: selectedPaths() })),
            // 回调：在调用或事件触发时处理下方逻辑。
            button("Unstage", () => op("unstage", { paths: selectedPaths() })),
            // 回调：在调用或事件触发时处理下方逻辑。
            button("Discard unstaged…", async () => {
              // paths：待处理路径集合；此处为 调用 selectedPaths 的结果。
              const paths = selectedPaths();
              // 按条件 await danger("Discard unstaged changes?", paths.join("\n"), "Discard") 选择处理路径；不满足时继续后续分支。
              if (await danger("Discard unstaged changes?", paths.join("\n"), "Discard"))
                await op("discard", { paths, confirm: true });
            }, "danger"));
          // content.replaceChildren：替换容器内容，避免旧节点残留。
          content.replaceChildren(list, selection, detail);
          // 按条件 data.files.length 选择处理路径；不满足时继续后续分支。
          // content.append：把子节点加入当前容器。
          if (data.files.length) content.append(message.wrap,
            // 回调：在调用或事件触发时处理下方逻辑。
            button("Commit staged", async () => {
              // 按条件 await confirmDialog("Commit staged files?", "Git hooks and signing run as configure 选择处理路径；不满足
              // 时继续后续分支。
              if (await confirmDialog("Commit staged files?", "Git hooks and signing run as configured. "
                + "Only the index is committed.", "Commit")) {
                // said：已输出；此处为 message.input.value。
                const said = message.input.value;
                // commitDrafts.delete：移除失效条目。
                commitDrafts.delete(data.root);             // before the panel is drawn again around the commit
                // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
                try { await op("commit", { message: said }); }
                // 捕获异常；err 保留本次失败原因。
                // commitDrafts.set：更新映射或指定状态。
                // 抛出 err，交给调用方的错误路径处理。
                catch (err) { commitDrafts.set(data.root, said); throw err; }
              }
            }));
          // 按条件 data.files.some((f) => `${f.index}${f.worktree}`.includes("U") || ["AA", "DD"].incl 选择处理路径；不满足时继续后
          // 续分支。
          // 回调：在调用或事件触发时处理下方逻辑。 参数：f＝当前文件句柄或回调。
          if (data.files.some((f) => `${f.index}${f.worktree}`.includes("U")
            || ["AA", "DD"].includes(`${f.index}${f.worktree}`))) {
            // content.append：把子节点加入当前容器。
            content.append(text("Resolve conflicting files in your editor, then stage."));
          }
          // 按条件 data.files.length 选择处理路径；不满足时继续后续分支。
          // show(data.files[0], false).catch：调用catch操作。
          // 回调：在调用或事件触发时处理下方逻辑。
          if (data.files.length) show(data.files[0], false).catch(() => {});
        },
        // 历史：在调用或事件触发时处理下方逻辑。
        History() {
          // content.replaceChildren：替换容器内容，避免旧节点残留。
          content.replaceChildren();
          // detail：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
          const detail = el("pre", "git-patch");
          // 逐项遍历 data.log.split("\n").filter(Boolean)；读取成员值。
          // line：当前一行文本；此处为 undefined（没有显式提供值）。
          for (const line of data.log.split("\n").filter(Boolean)) {
            // content.append：把子节点加入当前容器。
            // 回调：在调用或事件触发时处理下方逻辑。
            content.append(button(line, async () => {
              // found：查询或匹配结果；此处为 等待 request("git-commit", { commit: line.split("\t")[0] }, sid) 完成后的结果。
              const found = await request("git-commit", { commit: line.split("\t")[0] }, sid);
              // 更新 detail.textContent；采用 found.patch + (found.cut ? "\n[Truncated]" : "")。
              detail.textContent = found.patch + (found.cut ? "\n[Truncated]" : "");
            }, "commit-row"));
          }
          // content.append：把子节点加入当前容器。
          content.append(detail, el("h3", "", "Stashes"), el("pre", "", data.stashes.join("\n") || "No stashes"));
        },
        // 分支：在调用或事件触发时处理下方逻辑。
        Branches() {
          // content.replaceChildren：替换容器内容，避免旧节点残留。
          content.replaceChildren();
          // 逐项遍历 data.branches；读取成员值。
          // branch：Git 分支名；此处为 undefined（没有显式提供值）。
          // content.append：把子节点加入当前容器。
          // 回调：在调用或事件触发时处理下方逻辑。
          for (const branch of data.branches) content.append(row(el("code", "file-name", branch),
            // 回调：在调用或事件触发时处理下方逻辑。
            button("Switch", () => op("switch", { branch })), button("Delete…", async () => {
              // 按条件 await danger("Delete branch?", "Only merged branches can be deleted here. Worktrees 选择处理路径；不满足
              // 时继续后续分支。
              if (await danger("Delete branch?", "Only merged branches can be deleted here. Worktrees are kept.",
                "Delete"))
                await op("branch-delete", { branch, confirm: true });
            }), button("Merge…", async () => {
              // 按条件 await danger("Merge branch?", `Merge ${branch} into ${data.branch}?`, "Merge") 选择处理路径；不满足时继续后续
              // 分支。
              if (await danger("Merge branch?", `Merge ${branch} into ${data.branch}?`, "Merge"))
                await op("merge", { branch });
            })));
          // content.append：把子节点加入当前容器。
          // 回调：在调用或事件触发时处理下方逻辑。
          content.append(button("Create & switch branch…", async () => {
            // branch：Git 分支名；此处为 等待 askText("New branch", "Branch name") 完成后的结果。
            const branch = await askText("New branch", "Branch name");
            // 按条件 branch 选择处理路径；不满足时继续后续分支。
            if (branch) await op("branch", { branch });
          }));
        },
        // 远端：在调用或事件触发时处理下方逻辑。
        Remotes() {
          // content.replaceChildren：替换容器内容，避免旧节点残留。
          content.replaceChildren(text("Git uses its own credentials. Do not put passwords in remote URLs."));
          // 逐项遍历 data.remotes；读取成员值。
          // name：当前名称；此处为 undefined（没有显式提供值）。
          // content.append：把子节点加入当前容器。
          // 回调：在调用或事件触发时处理下方逻辑。
          for (const name of data.remotes) content.append(card(name, "", button("Remove…", async () => {
            // 按条件 await danger("Remove remote?", "Local branches and commits are kept.", "Remove") 选择处理路径；不满足时继续后续
            // 分支。
            if (await danger("Remove remote?", "Local branches and commits are kept.", "Remove"))
              await op("remote-remove", { name, confirm: true });
          })));
          // content.append：把子节点加入当前容器。
          // 回调：在调用或事件触发时处理下方逻辑。
          content.append(button("Add remote…", async () => {
            // name：当前名称；此处为 等待 askText("Remote name", "For example: origin") 完成后的结果。
            const name = await askText("Remote name", "For example: origin");
            // 按条件 !name 选择处理路径；不满足时继续后续分支。
            // 返回 undefined（没有显式提供值），本次函数调用到此结束。
            if (!name) return;
            // url：目标 URL；此处为 等待 askText("Remote URL", "HTTPS or git@host:repository; no embedded passwords.") 完成后的
            // 结果。
            const url = await askText("Remote URL", "HTTPS or git@host:repository; no embedded passwords.");
            // 按条件 url 选择处理路径；不满足时继续后续分支。
            if (url) await op("remote-add", { name, url, confirm: true });
          }));
        },
        // Worktrees：在调用或事件触发时处理下方逻辑。
        Worktrees() {
          // content.replaceChildren：替换容器内容，避免旧节点残留。
          content.replaceChildren(text("Parallel conversations sharing a folder can overlap. A worktree isolates "
            + "files and the Git index while sharing repository history."));
          // 逐项遍历 data.worktrees；读取成员值。
          // w：当前宽度或等待对象；此处为 undefined（没有显式提供值）。
          // content.append：把子节点加入当前容器。
          // 回调：在调用或事件触发时处理下方逻辑。
          for (const w of data.worktrees) content.append(card(w.branch || "Detached HEAD", w.worktree,
            // 回调：在调用或事件触发时处理下方逻辑。
            button("Open project", () => addProject(w.worktree)), button("Remove…", async () => {
              // 按条件 await danger("Remove worktree?", "Only a clean worktree without active conversation 选择处理路径；不满足
              // 时继续后续分支。
              if (await danger("Remove worktree?", "Only a clean worktree without active conversations can be removed. "
                + "Git refuses dirty trees. The branch and history are kept.", "Remove"))
                await op("worktree-remove", { path: w.worktree, confirm: true });
            }, "danger")));
          // content.append：把子节点加入当前容器。
          // 回调：在调用或事件触发时处理下方逻辑。
          content.append(button("New isolated worktree…", async () => {
            // branch：Git 分支名；此处为 等待 askText("New worktree", "New branch name. The folder is managed under Freehand
            // /work 完成后的结果。
            const branch = await askText("New worktree",
              "New branch name. The folder is managed under Freehand/worktrees.");
            // 按条件 branch 选择处理路径；不满足时继续后续分支。
            if (branch) await op("worktree-add", { branch });
          }));
        },
      };
      // 逐项遍历 Object.entries(views)；读取成员值。
      // name：当前名称；此处为 undefined（没有显式提供值）。 draw：绘制；此处为 undefined（没有显式提供值）。
      // tabs.append：把子节点加入当前容器。
      for (const [name, draw] of Object.entries(views)) {
        // tab：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。
        // draw：调用绘制操作。
        const tab = button(name, () => {
          // tabs.querySelectorAll("button").forEach：调用用于Each操作。
          // 回调：在调用或事件触发时处理下方逻辑。 参数：b＝第二个操作数或当前对象。
          tabs.querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.name === name)); draw();
        });
        // 更新 tab.dataset.name；采用 name。
        tab.dataset.name = name; tabs.append(tab);
      }
      // tabs.firstChild.classList.add：把成员加入去重集合。
      tabs.firstChild.classList.add("on"); views.Changes();
    },
    // 预览：在调用或事件触发时处理下方逻辑。 参数：body＝请求、响应或文档正文；sid＝会话编号。
    // 更新 frame.title；采用 文本 "Local development server"。
    async preview(body, sid) {
      // saved：保存的状态或已匹配的候选记录；此处为 调用 recall 的结果。
      const saved = recall("freehand.previewURLs", {});
      // frame：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const frame = el("iframe", "dev-preview"); frame.title = "Local development server";
      // frame.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      frame.setAttribute("sandbox", "allow-scripts allow-forms allow-same-origin allow-modals allow-downloads");
      // 更新 frame.referrerPolicy；采用 文本 "no-referrer"。
      frame.referrerPolicy = "no-referrer";
      // tool：工具；此处为 iconButton。
      const tool = iconButton;
      // address：地址；此处为 调用 textBox 的结果。
      const address = textBox(saved[sid] || "", "text", "localhost:3000");
      // 更新 address.className；采用 文本 "preview-address"。
      address.className = "preview-address";
      // address.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      address.setAttribute("aria-label", tr("Development server URL", "开发服务器地址"));
      // stage：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const stage = el("div", "preview-stage");
      // problem：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const problem = el("p", "preview-problem");
      // a page as wide as the panel, or as a phone is
      // phone：phone；此处为 调用 recall 的结果。
      let phone = recall("freehand.previewPhone", false);
      // fit：适配；此处为 可重复调用的函数，函数体在调用时才执行。
      // 适配：在调用或事件触发时处理下方逻辑。
      const fit = () => {
        // stage.classList.toggle：调用toggle操作。
        stage.classList.toggle("phone", phone);
        // 逐项遍历 [[wide, !phone], [narrow, phone]]；读取成员值。
        // node：当前 DOM 节点；此处为 undefined（没有显式提供值）。 on：响应；此处为 undefined（没有显式提供值）。
        // node.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
        for (const [node, on] of [[wide, !phone], [narrow, phone]]) node.setAttribute("aria-pressed", String(on));
      };
      // load：加载；此处为 可重复调用的函数，函数体在调用时才执行。
      // 加载：在调用或事件触发时处理下方逻辑。
      // keep：调用保留操作。
      const load = () => {
        // typed：typed；此处为 address.value.trim() || "localhost:3000"。
        const typed = address.value.trim() || "localhost:3000";
        // u：当前用量或归一化进度；此处为 创建 URL 实例。
        const u = new URL(/^[a-z]+:\/\//i.test(typed) ? typed : `http://${typed}`);
        // 按条件 !["http:", "https:"].includes(u.protocol) || !["127.0.0.1", "localhost"].includes(u 选择处理路径；不满足时继续后续分
        // 支。
        // 抛出 new Error("Use a different local " + "development port, not Freehand's own service.，交给调用方的错误路径处理。
        if (!["http:", "https:"].includes(u.protocol) || !["127.0.0.1", "localhost"].includes(u.hostname)
          || !u.port || u.username || u.password || u.port === location.port) throw new Error("Use a different local "
            + "development port, not Freehand's own service. Example: http://localhost:3000");
        // 更新 address.value；采用 typed。
        address.value = typed;
        // Cookies are host-scoped, not port-scoped. Never disclose this app's cookie to a development server.
        // 更新 u.hostname；采用 按 location.hostname === "localhost" 选择候选值。
        u.hostname = location.hostname === "localhost" ? "127.0.0.1" : "localhost";
        // 更新 frame.src；采用 u.href。
        frame.src = u.href;
        // 更新 saved[sid]；采用 typed。
        saved[sid] = typed; keep("freehand.previewURLs", saved);
        // stage.replaceChildren：替换容器内容，避免旧节点残留。
        stage.replaceChildren(frame);
        // 更新 problem.textContent；采用 调用 tr 的结果。
        problem.textContent = tr("A blank page? The server may refuse to be framed: open it in your browser.",
          "页面空白？服务器可能禁止嵌入，请在浏览器中打开。");
      };
      // connect：连接；此处为 可重复调用的函数，函数体在调用时才执行。
      // 连接：在调用或事件触发时处理下方逻辑。
      // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
      // load：调用加载操作。
      // 捕获异常；error 保留本次失败原因。
      // 更新 problem.textContent；采用 error.message。
      const connect = () => { try { load(); } catch (error) { problem.textContent = error.message; } };
      // form：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const form = el("form", "preview-bar");
      // wide：wide；此处为 调用 tool 的结果。
      // 回调：在调用或事件触发时处理下方逻辑。
      // 更新 phone；采用 false。
      // fit：调用适配操作。
      const wide = tool("monitor", tr("As wide as the panel", "与面板同宽"), () => { phone = false;
        // keep：调用保留操作。
        keep("freehand.previewPhone", false); fit(); }, "toggle");
      // narrow：narrow；此处为 调用 tool 的结果。
      // 回调：在调用或事件触发时处理下方逻辑。
      // 更新 phone；采用 true。
      // fit：调用适配操作。
      const narrow = tool("phone", tr("As wide as a phone", "手机宽度"), () => { phone = true;
        // keep：调用保留操作。
        keep("freehand.previewPhone", true); fit(); }, "toggle");
      // devices：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const devices = el("span", "preview-devices");
      // devices.append：把子节点加入当前容器。
      devices.append(wide, narrow);
      // form.append：把子节点加入当前容器。
      form.append(tool("refresh", tr("Load again", "重新加载"), connect), address, devices,
        // 回调：在调用或事件触发时处理下方逻辑。
        // 按条件 frame.src 选择处理路径；不满足时继续后续分支。
        // window.open：调用打开操作。
        tool("external", tr("Open in your browser", "在浏览器中打开"), () => {
          // connect：调用连接操作。
          connect(); if (frame.src) window.open(frame.src, "_blank", "noopener,noreferrer");
        }));
      // form.addEventListener：注册事件处理器，事件发生时才运行回调。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
      // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
      // connect：调用连接操作。
      form.addEventListener("submit", (event) => { event.preventDefault(); connect(); });
      // terminal：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
      // 回调：在调用或事件触发时处理下方逻辑。
      const terminal = button(tr("Open a terminal", "打开终端"), () => window.freehandPanels?.terminal.show());
      // go：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
      const go = button(tr("Open", "打开"), connect, "ink");
      // stage.append：把子节点加入当前容器。
      stage.append(panelEmpty("globe", tr("Preview a local site", "预览本地网站"), tr("Start your dev server in a "
        + "terminal, then type its address above. Only addresses on this computer open here.", "先在终端里启动开发"
        + "服务器，再在上方输入它的地址。这里只能打开本机地址。"), terminal, go));
      // fit：调用适配操作。
      fit();
      // body.replaceChildren：替换容器内容，避免旧节点残留。
      body.replaceChildren(form, stage, problem);
      // 按条件 saved[sid] 选择处理路径；不满足时继续后续分支。
      // connect：调用连接操作。
      if (saved[sid]) connect();
    },
    // 任务：在调用或事件触发时处理下方逻辑。 参数：body＝请求、响应或文档正文。
    async tasks(body) {
      // Cards are kept by conversation and changed in place as the list is fetched again, so a clock keeps
      // running, a button pressed keeps its state, and a card that leaves the tab folds away instead of vanishing.
      // filter：筛选；此处为 文本 "running"。 first：首项或首次处理标记；此处为 true。 items：待处理条目列表；此处为 空数组。
      let filter = "running", first = true, items = [];
      // cards：cards；此处为 创建 Map 实例。 list：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。 tabs：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处
      // 为 调用 el 的结果。
      const cards = new Map(), list = el("div", "act-list"), tabs = el("div", "wb-tabs act-tabs");
      // bar：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。 all：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const bar = el("div", "act-bar"), all = el("button", "btn act-all", tr("Mark all reviewed", "全部标为已查看"));
      // 更新 all.type；采用 文本 "button"。
      all.type = "button";
      // bar.append：把子节点加入当前容器。
      bar.append(tabs, all);
      // body.replaceChildren：替换容器内容，避免旧节点残留。
      body.replaceChildren(bar, list);
      // reviewedAt：reviewed位置；此处为 可重复调用的函数，函数体在调用时才执行。
      // reviewed位置：在调用或事件触发时处理下方逻辑。 参数：s＝当前字符串或状态对象。
      const reviewedAt = (s) => (s.id in seen ? seen[s.id] : s.seen || 0);
      // unread：unread；此处为 可重复调用的函数，函数体在调用时才执行。
      // unread：在调用或事件触发时处理下方逻辑。 参数：s＝当前字符串或状态对象。
      const unread = (s) => !s.busy && s.updated > reviewedAt(s) + 1;
      // failed：failed；此处为 可重复调用的函数，函数体在调用时才执行。
      // failed：在调用或事件触发时处理下方逻辑。 参数：s＝当前字符串或状态对象。
      const failed = (s) => !s.busy && ["error", "failed", "interrupted"].includes(s.status);
      // failed ones wait here until looked at, as the unread do: reviewed, they leave, and All still lists them
      // tests：tests；此处为 按字段组织的对象。
      // running：在调用或事件触发时处理下方逻辑。 参数：s＝当前字符串或状态对象。
      // failed：在调用或事件触发时处理下方逻辑。 参数：s＝当前字符串或状态对象。
      // 全部：在调用或事件触发时处理下方逻辑。
      const tests = { running: (s) => s.busy, failed: (s) => failed(s) && unread(s), unread, all: () => true };
      // ago：距今；此处为 可重复调用的函数，函数体在调用时才执行。
      // 距今：在调用或事件触发时处理下方逻辑。 参数：ts＝ts。
      const ago = (ts) => {
        // m：当前元数据或正则匹配结果；此处为 调用 Math.round 的结果。
        const m = Math.round(Math.max(Date.now() / 1000 - ts, 0) / 60);
        // 返回 按 m < 1 选择候选值，本次函数调用到此结束。
        return m < 1 ? tr("just now", "刚刚") : m < 60 ? tr(`${m} min ago`, `${m} 分钟前`)
          : m < 1440 ? tr(`${Math.round(m / 60)} h ago`, `${Math.round(m / 60)} 小时前`)
            : tr(`${Math.round(m / 1440)} d ago`, `${Math.round(m / 1440)} 天前`);
      };
      // clock：可替换的计时函数，测试时可以注入可控时钟；此处为 可重复调用的函数，函数体在调用时才执行。
      // 时钟：在调用或事件触发时处理下方逻辑。 参数：since＝上次进度更新或提醒的时间。
      const clock = (since) => {
        // t：当前文本片段或时间值；此处为 调用 Math.max 的结果。
        const t = Math.max(0, Math.floor(Date.now() / 1000 - since));
        // pad：pad；此处为 可重复调用的函数，函数体在调用时才执行。
        // pad：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
        const pad = (n) => String(n).padStart(2, "0");
        // 返回 按 t < 60 选择候选值，本次函数调用到此结束。
        return t < 60 ? `${t}s` : t < 3600 ? `${Math.floor(t / 60)}:${pad(t % 60)}`
          : `${Math.floor(t / 3600)}:${pad(Math.floor(t / 60) % 60)}:${pad(t % 60)}`;
      };
      // doingText：当前活动文本；此处为 可重复调用的函数，函数体在调用时才执行。
      // 当前活动文本：在调用或事件触发时处理下方逻辑。 参数：d＝当前目录或记录。
      const doingText = (d) => !d ? tr("Working in another window", "在另一个窗口中运行")
        : { thinking: tr("Working", "工作中"), writing: tr("Writing a reply", "正在写回复"),
          retrying: tr("Retrying…", "正在重试…"), compacting: tr("Compacting the context…", "正在压缩上下文…"),
          tool: tr(`Using ${d.text}…`, `正在使用 ${d.text}…`) }[d.kind] || d.text || tr("Working…", "运行中…");
      // statusText：状态文本；此处为 可重复调用的函数，函数体在调用时才执行。
      // 状态文本：在调用或事件触发时处理下方逻辑。 参数：s＝当前字符串或状态对象。
      const statusText = (s) => ({ replied: tr("Done", "已完成"), error: tr("Failed", "失败"),
        failed: tr("Failed", "失败"), interrupted: tr("Interrupted", "已中断") })[s.status]
        || (s.status ? s.status.replace(/_/g, " ") : tr("Idle", "空闲"));
      // leave：leave；此处为 可重复调用的函数，函数体在调用时才执行。
      // leave：在调用或事件触发时处理下方逻辑。 参数：card＝card。
      const leave = (card) => {                       // fold away, then go; the list says so when it is empty
        // 按条件 card.classList.contains("leaving") 选择处理路径；不满足时继续后续分支。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        if (card.classList.contains("leaving")) return;
        // 更新 card.style.height；采用 按变量插值得到的文本。
        card.style.height = `${card.offsetHeight}px`;
        // card.classList.add：把成员加入去重集合。
        card.classList.add("leaving");
        // requestAnimationFrame：把下一次绘制安排到浏览器帧周期。
        // 回调：在调用或事件触发时处理下方逻辑。
        // 更新 card.style.height；采用 文本 "0px"。
        requestAnimationFrame(() => { card.style.height = "0px"; });
        // setTimeout：调用设置超时操作。
        // 回调：在调用或事件触发时处理下方逻辑。
        // card.remove：调用移除操作。
        // drawEmpty：调用绘制空操作。
        setTimeout(() => { card.remove(); drawEmpty(); }, 260);
      };
      // review：review；此处为 可重复调用的函数，函数体在调用时才执行。
      // review：在调用或事件触发时处理下方逻辑。 参数：ids＝ids。
      const review = (ids) => {
        // before：变更前的状态；此处为 调用 ids.map 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：id＝id。
        const before = ids.map((id) => [id, seen[id]]);
        // 逐项遍历 ids；读取成员值。
        // id：id；此处为 undefined（没有显式提供值）。
        // markSeen：调用标记Seen操作。
        for (const id of ids) markSeen(id);
        // drawSessions：调用绘制会话操作。
        drawSessions();
        // 逐项遍历 ids；读取成员值。
        // 按条件 cards.get(id) && !tests[filter](items.find((s) => s.id === id) || {}) 选择处理路径；不满足时继续后续分支。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：s＝当前字符串或状态对象。
        // cards.delete：移除失效条目。
        for (const id of ids) if (cards.get(id) && !tests[filter](items.find((s) => s.id === id) || {})) {
          // leave：调用leave操作。
          leave(cards.get(id)); cards.delete(id);
        }
        // drawTabs：调用绘制Tabs操作。
        drawTabs();
        // toast：调用toast操作。
        // 回调：在调用或事件触发时处理下方逻辑。
        toast(ids.length === 1 ? tr("Marked as reviewed", "已标为已查看")
          : tr(`${ids.length} marked as reviewed`, `已将 ${ids.length} 个标为已查看`), [tr("Undo", "撤销"), () => {
          // 逐项遍历 before；读取成员值。
          // id：id；此处为 undefined（没有显式提供值）。 at：当前处理位置或索引；此处为 undefined（没有显式提供值）。
          // unmarkSeen：调用unmarkSeen操作。
          for (const [id, at] of before) unmarkSeen(id, at);
          // drawSessions：调用绘制会话操作。
          drawSessions();
          // load().catch：调用catch操作。
          // 回调：在调用或事件触发时处理下方逻辑。
          load().catch(() => {});
        }]);
      };
      // make：构建；此处为 可重复调用的函数，函数体在调用时才执行。
      // 构建：在调用或事件触发时处理下方逻辑。 参数：s＝当前字符串或状态对象。
      const make = (s) => {
        // card：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const card = el("div", "act-card");
        // 更新 card.tabIndex；采用 0。
        card.tabIndex = 0;
        // card.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
        card.setAttribute("role", "button");
        // 更新 card.dataset.id；采用 s.id。
        card.dataset.id = s.id;
        // dot：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。 main：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。 side：创建的 DOM
        // 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const dot = el("span", "act-dot"), main = el("div", "act-main"), side = el("div", "act-side");
        // title：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。 sub：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。 now：创建的 DOM
        // 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const title = el("div", "act-title"), sub = el("div", "act-sub"), now = el("div", "act-now");
        // actions：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const actions = el("div", "act-actions");
        // main.append：把子节点加入当前容器。
        main.append(title, sub, now);
        // card.append：把子节点加入当前容器。
        card.append(dot, main, side, actions);
        // go：go；此处为 可重复调用的函数，函数体在调用时才执行。
        // go：在调用或事件触发时处理下方逻辑。
        const go = () => openSession(s.id);
        // card.addEventListener：注册事件处理器，事件发生时才运行回调。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
        // 按条件 !event.target.closest("button") 选择处理路径；不满足时继续后续分支。
        // go：调用go操作。
        card.addEventListener("click", (event) => { if (!event.target.closest("button")) go(); });
        // card.addEventListener：注册事件处理器，事件发生时才运行回调。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
        card.addEventListener("keydown", (event) => {
          // 按条件 event.key === "Enter" && event.target === card 选择处理路径；不满足时继续后续分支。
          // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
          // go：调用go操作。
          if (event.key === "Enter" && event.target === card) { event.preventDefault(); go(); }
        });
        // 返回 card，本次函数调用到此结束。
        return card;
      };
      // fill：填充；此处为 可重复调用的函数，函数体在调用时才执行。
      // 填充：在调用或事件触发时处理下方逻辑。 参数：card＝card；s＝当前字符串或状态对象。
      const fill = (card, s) => {
        // dot：dot；此处为 card.children。 main：主入口；此处为 card.children。 side：side；此处为 card.children。 actions：操作；此处为 card.
        // children。
        const [dot, main, side, actions] = card.children;
        // title：界面标题；此处为 main.children。 sub：sub；此处为 main.children。 now：当前时刻；此处为 main.children。
        const [title, sub, now] = main.children;
        // kind：条目或事件类型；此处为 按 s.busy 选择候选值。
        const kind = s.busy ? "working" : failed(s) ? "failed" : unread(s) ? "unread" : "idle";
        // 按条件 card.dataset.kind !== kind 选择处理路径；不满足时继续后续分支。
        if (card.dataset.kind !== kind) {
          // 更新 card.dataset.kind；采用 kind。
          card.dataset.kind = kind;
          // 更新 dot.className；采用 按变量插值得到的文本。
          dot.className = `act-dot ${kind}`;
          // 按条件 kind === "working" 选择处理路径；不满足时继续后续分支。
          // 更新 dot.style.animationDelay；采用 按变量插值得到的文本。
          if (kind === "working") dot.style.animationDelay = `-${(Date.now() % 5200) / 1000}s`;
          // actions.replaceChildren：替换容器内容，避免旧节点残留。
          actions.replaceChildren();
          // 按条件 s.busy 选择处理路径；不满足时继续后续分支。
          // 按条件 kind !== "idle" 选择处理路径；不满足时继续后续分支。
          if (s.busy) {
            // a small round stop, there while the row is pointed at or reached by keyboard
            // stop：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
            const stop = el("button", "icon act-stop");
            // 更新 stop.type；采用 文本 "button"。
            stop.type = "button";
            // 更新 stop.title；采用 调用 tr 的结果。
            stop.title = tr("Stop", "停止");
            // stop.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
            stop.setAttribute("aria-label", tr("Stop", "停止"));
            // stop.append：把子节点加入当前容器。
            stop.append(icon("stop"));
            // stop.addEventListener：注册事件处理器，事件发生时才运行回调。
            // 回调：在调用或事件触发时处理下方逻辑。
            stop.addEventListener("click", guard(async () => {
              // 更新 stop.disabled；采用 true。
              stop.disabled = true;
              // 更新 stop.title；采用 调用 tr 的结果。
              stop.title = tr("Stopping…", "正在停止…");
              await api(`/api/sessions/${s.id}/interrupt`, {});
            }));
            // actions.append：把子节点加入当前容器。
            actions.append(stop);
          } else if (kind !== "idle") {
            // done：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
            const done = el("button", "icon act-review");
            // 更新 done.type；采用 文本 "button"。
            done.type = "button";
            // 更新 done.title；采用 调用 tr 的结果。
            done.title = tr("Mark reviewed", "标为已查看");
            // done.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
            done.setAttribute("aria-label", done.title);
            // done.append：把子节点加入当前容器。
            done.append(icon("check"));
            // done.addEventListener：注册事件处理器，事件发生时才运行回调。
            // 回调：在调用或事件触发时处理下方逻辑。
            done.addEventListener("click", () => review([s.id]));
            // actions.append：把子节点加入当前容器。
            actions.append(done);
          }
        }
        // 更新 title.textContent；采用 s.title || tr("(no title)", "（无标题）")。
        title.textContent = s.title || tr("(no title)", "（无标题）");
        // where, with what, and how far it has got: one quiet line
        // project：当前项目；此处为 按 s.project === "No project" 选择候选值。
        const project = s.project === "No project" ? tr("Conversation", "对话") : s.project;
        // progress：可选进度提醒器；此处为 按 s.busy 选择候选值。
        const progress = s.busy ? [s.steps ? tr(`${s.steps} steps`, `${s.steps} 步`) : "",
          s.commands ? tr(`${s.commands} commands`, `${s.commands} 条命令`) : ""] : [];
        // 更新 sub.textContent；采用 调用 [project, s.branch, modelLabel(s.model), ...progress].filter(Boolean).join 的结果。
        sub.textContent = [project, s.branch, modelLabel(s.model), ...progress].filter(Boolean).join(" · ");
        // 按条件 s.busy 选择处理路径；不满足时继续后续分支。
        if (s.busy) {
          // what the conversation's own live line says: its latest step's description, kept while the model
          // thinks between steps; a command only when its step has none, as the conversation shows it
          // d：当前目录或记录；此处为 s.doing。 raw：尚未解析或规范化的原始输入；此处为 d?.kind === "command" && !d.label。
          const d = s.doing, raw = d?.kind === "command" && !d.label;
          // 更新 now.className；采用 "act-now" + (raw ? " cmd" : "")。
          now.className = "act-now" + (raw ? " cmd" : "");
          // now.replaceChildren：替换容器内容，避免旧节点残留。
          now.replaceChildren(...(raw ? [icon("prompt"), el("code", "", d.text)]
            : [el("span", "shimmer", d?.label || doingText(d))]));
          // 更新 now.title；采用 按 raw 选择候选值。
          now.title = raw ? d.text : d?.label || "";
          // 更新 card.dataset.since；采用 调用 String 的结果。
          card.dataset.since = String(s.since || s.updated);
          // side.replaceChildren：替换容器内容，避免旧节点残留。
          side.replaceChildren(el("span", "act-clock", clock(Number(card.dataset.since))));
        } else {
          // 更新 now.className；采用 "act-now" + (failed(s) ? " bad" : "")。
          now.className = "act-now" + (failed(s) ? " bad" : "");
          // 更新 now.title；采用 s.summary || ""。
          now.title = s.summary || "";
          // 更新 now.textContent；采用 按 failed(s) && s.summary 选择候选值。
          now.textContent = failed(s) && s.summary ? `${statusText(s)}: ${s.summary}` : statusText(s);
          // side.replaceChildren：替换容器内容，避免旧节点残留。
          side.replaceChildren(el("span", "act-ago", ago(s.updated)));
        }
      };
      // empty：空；此处为 可重复调用的函数，函数体在调用时才执行。
      // 空：在调用或事件触发时处理下方逻辑。
      const empty = () => panelEmpty("activity", { running: tr("Nothing running", "没有运行中的会话"),
        failed: tr("Nothing failed", "没有失败的会话"), unread: tr("All caught up", "都看过了"),
        all: tr("No conversations", "没有会话") }[filter], {
        running: tr("Conversations that are working appear here, with what they are doing.",
          "正在运行的会话会显示在这里，以及它们此刻在做什么。"),
        all: "" }[filter] ?? tr("Reviewed ones leave this list; All still has them.",
        "标为已查看后会离开这个列表，“全部”里仍然能找到。"));
      // drawEmpty：绘制空；此处为 可重复调用的函数，函数体在调用时才执行。
      // 绘制空：在调用或事件触发时处理下方逻辑。
      const drawEmpty = () => {
        // none：none；此处为 !list.querySelector(".act-card:not(.leaving)")。 shown：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 lis
        // t.querySelector 的结果。
        const none = !list.querySelector(".act-card:not(.leaving)"), shown = list.querySelector(".act-empty");
        // 按条件 none && !shown 选择处理路径；不满足时继续后续分支。
        // e：当前事件或异常；此处为 调用 empty 的结果。
        // e.classList.add：把成员加入去重集合。
        // list.append：把子节点加入当前容器。
        if (none && !shown) { const e = empty(); e.classList.add("act-empty"); list.append(e); }
        // 按条件 !none && shown 选择处理路径；不满足时继续后续分支。
        // shown.remove：调用移除操作。
        if (!none && shown) shown.remove();
        // 更新 all.hidden；采用 !(filter === "failed" || filter === "unread") || none。
        all.hidden = !(filter === "failed" || filter === "unread") || none;
      };
      // drawTabs：绘制Tabs；此处为 可重复调用的函数，函数体在调用时才执行。
      // 绘制Tabs：在调用或事件触发时处理下方逻辑。
      const drawTabs = () => {
        // 逐项遍历 tabs.children；读取成员值。
        // tab：tab；此处为 undefined（没有显式提供值）。
        for (const tab of tabs.children) {
          // n：数量或长度；此处为 按 tab.dataset.filter === "all" 选择候选值。
          const n = tab.dataset.filter === "all" ? 0 : items.filter(tests[tab.dataset.filter]).length;
          // tab.classList.toggle：调用toggle操作。
          tab.classList.toggle("on", tab.dataset.filter === filter);
          // 更新 tab.querySelector(".count").textContent；采用 按 n 选择候选值。
          tab.querySelector(".count").textContent = n ? String(n) : "";
        }
      };
      // load：加载；此处为 可重复调用的函数，函数体在调用时才执行。
      // 加载：在调用或事件触发时处理下方逻辑。
      const load = async () => {
        // data：本次读写的数据；此处为 等待 request("tasks") 完成后的结果。
        const data = await request("tasks");
        // 按条件 !active(body) 选择处理路径；不满足时继续后续分支。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        if (!active(body)) return;
        // 更新 items；采用 data.items。
        items = data.items;
        // opened with nothing running, it shows what finished since it was looked at: what its badge counted
        // 按条件 first && !items.some((s) => s.busy) && items.some(unread) 选择处理路径；不满足时继续后续分支。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：s＝当前字符串或状态对象。
        // 更新 filter；采用 文本 "unread"。
        if (first && !items.some((s) => s.busy) && items.some(unread)) filter = "unread";
        // 更新 first；采用 false。
        first = false;
        // shown：最终展示内容；此处为 调用 items.filter 的结果。
        const shown = items.filter(tests[filter]);
        // ids：ids；此处为 创建 Set 实例。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：s＝当前字符串或状态对象。
        const ids = new Set(shown.map((s) => s.id));
        // 逐项遍历 cards；读取成员值。
        // id：id；此处为 undefined（没有显式提供值）。 card：card；此处为 undefined（没有显式提供值）。
        // 按条件 !ids.has(id) 选择处理路径；不满足时继续后续分支。
        // leave：调用leave操作。
        // cards.delete：移除失效条目。
        for (const [id, card] of cards) if (!ids.has(id)) { leave(card); cards.delete(id); }
        // at：当前处理位置或索引；此处为 null。
        let at = null;                                  // in the order of the list, new ones in their place
        // 逐项遍历 shown；读取成员值。
        // s：当前字符串或状态对象；此处为 undefined（没有显式提供值）。
        for (const s of shown) {
          // card：card；此处为 调用 cards.get 的结果。
          let card = cards.get(s.id);
          // 按条件 !card 选择处理路径；不满足时继续后续分支。
          // 更新 card；采用 调用 make 的结果。
          // cards.set：更新映射或指定状态。
          // card.classList.add：把成员加入去重集合。
          if (!card) { card = make(s); cards.set(s.id, card); card.classList.add("entering"); }
          // fill：调用填充操作。
          fill(card, s);
          // next：下一项；此处为 按 at 选择候选值。
          const next = at ? at.nextElementSibling : list.firstElementChild;
          // 按条件 next !== card 选择处理路径；不满足时继续后续分支。
          // list.insertBefore：调用插入之前操作。
          if (next !== card) list.insertBefore(card, next);
          // 更新 at；采用 card。
          at = card;
        }
        // drawTabs：调用绘制Tabs操作。
        drawTabs();
        // drawEmpty：调用绘制空操作。
        drawEmpty();
      };
      // 逐项遍历 [["running", "Running", "运行中"], ["failed", "Failed", "失败"], ["unread", "Needs revie；读取成员值。
      // key：查找键；此处为 undefined（没有显式提供值）。 en：en；此处为 undefined（没有显式提供值）。 zh：检查当前页面是否为中文的函数；此处为 undefined（没有显式提供值）。
      for (const [key, en, zh] of [["running", "Running", "运行中"], ["failed", "Failed", "失败"],
        ["unread", "Needs review", "待查看"], ["all", "All", "全部"]]) {
        // tab：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const tab = el("button", "btn", tr(en, zh));
        // 更新 tab.type；采用 文本 "button"。
        tab.type = "button";
        // 更新 tab.dataset.filter；采用 key。
        tab.dataset.filter = key;
        // tab.append：把子节点加入当前容器。
        tab.append(el("span", "count"));
        // tab.addEventListener：注册事件处理器，事件发生时才运行回调。
        // 回调：在调用或事件触发时处理下方逻辑。
        tab.addEventListener("click", () => {
          // 按条件 filter === key 选择处理路径；不满足时继续后续分支。
          // 返回 undefined（没有显式提供值），本次函数调用到此结束。
          if (filter === key) return;
          // 更新 filter；采用 key。
          filter = key;
          // 逐项遍历 cards.values()；读取成员值。
          // card：card；此处为 undefined（没有显式提供值）。
          // card.remove：调用移除操作。
          for (const card of cards.values()) card.remove();
          // cards.clear：清空已处理状态。
          cards.clear();
          // list.replaceChildren：替换容器内容，避免旧节点残留。
          list.replaceChildren();
          // load().catch：调用catch操作。
          // 回调：在调用或事件触发时处理下方逻辑。
          load().catch(() => {});
        });
        // tabs.append：把子节点加入当前容器。
        tabs.append(tab);
      }
      // all.addEventListener：注册事件处理器，事件发生时才运行回调。
      // 回调：在调用或事件触发时处理下方逻辑。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：s＝当前字符串或状态对象。
      all.addEventListener("click", () => review(items.filter(tests[filter]).map((s) => s.id)));
      await load();
      // 按条件 !active(body) 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!active(body)) return;
      // tick：tick；此处为 0。
      let tick = 0;
      // timer：延后执行的定时器句柄；此处为 调用 setInterval 的结果。
      // 回调：在调用或事件触发时处理下方逻辑。
      const timer = setInterval(() => {
        // 按条件 !active(body) 选择处理路径；不满足时继续后续分支。
        // clearInterval：调用清空Interval操作。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        if (!active(body)) { clearInterval(timer); return; }
        // 逐项遍历 cards.values()；读取成员值。
        // card：card；此处为 undefined（没有显式提供值）。
        for (const card of cards.values()) {
          // clockNode：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 card.querySelector 的结果。
          const clockNode = card.querySelector(".act-clock");
          // 按条件 clockNode 选择处理路径；不满足时继续后续分支。
          // 更新 clockNode.textContent；采用 调用 clock 的结果。
          if (clockNode) clockNode.textContent = clock(Number(card.dataset.since));
        }
        // 按条件 ++tick % 3 === 0 选择处理路径；不满足时继续后续分支。
        // load().catch：调用catch操作。
        // 回调：在调用或事件触发时处理下方逻辑。
        if (++tick % 3 === 0) load().catch(() => {});
      }, 1000);
    },
    // workspaces：在调用或事件触发时处理下方逻辑。 参数：body＝请求、响应或文档正文。
    async workspaces(body) {
      // data：本次读写的数据；此处为 等待 request("workspaces") 完成后的结果。
      const data = await request("workspaces");
      // 按条件 !active(body) 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!active(body)) return;
      // total：累计总量；此处为 调用 data.items.reduce 的结果。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度；w＝当前宽度或等待对象。
      const total = data.items.reduce((n, w) => n + w.bytes, 0);
      // body.replaceChildren：替换容器内容，避免旧节点残留。
      body.replaceChildren(card(tr("Space used", "已用空间"), tr(`${size(data.free)} free on this disk`,
        `磁盘剩余 ${size(data.free)}`), value(size(total))), el("h3", "", tr("Folders", "目录")));
      // 逐项遍历 data.items；读取成员值。
      // w：当前宽度或等待对象；此处为 undefined（没有显式提供值）。
      for (const w of data.items) {
        // owners：owners；此处为 调用 w.owners.map 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：o＝当前对象。
        const owners = w.owners.map((o) => o.title || o.id);
        // files：文件集合；此处为 按变量插值得到的文本。
        const files = `${w.files}${w.partial ? "+" : ""} ${tr(w.files === 1 ? "file" : "files", "个文件")}`;
        // row：当前行；此处为 调用 card 的结果。
        const row = card(owners.length ? owners.join(", ") : tr("Not used by a conversation", "未被会话使用"),
          `${short(w.path)} · ${files}`, value(size(w.bytes)));
        row.querySelector(".what span")?.classList.add("mono");
        // live：存活状态；此处为 调用 w.owners.filter 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：o＝当前对象。
        const live = w.owners.filter((o) => !o.trash);
        // 按条件 live.length === 1 选择处理路径；不满足时继续后续分支。
        // row.append：把子节点加入当前容器。
        // 回调：在调用或事件触发时处理下方逻辑。
        if (live.length === 1) row.append(button(tr("Open", "打开"), () => openSession(live[0].id)));
        // 按条件 !w.owners.length 选择处理路径；不满足时继续后续分支。
        // row.append：把子节点加入当前容器。
        // 回调：在调用或事件触发时处理下方逻辑。
        if (!w.owners.length) row.append(button(tr("Clean up…", "清理…"), async () => {
          // confirm：确认；此处为 等待 askText(tr("Permanently remove workspace", "永久删除工作空间"), tr(`Type ${w.id} to ` + "de
          // 完成后的结果。
          const confirm = await askText(tr("Permanently remove workspace", "永久删除工作空间"), tr(`Type ${w.id} to `
            + "delete these files. This cannot be undone. Export anything important first.",
          `输入 ${w.id} 以删除这些文件。此操作无法撤销，请先导出重要内容。`));
          // 按条件 confirm 选择处理路径；不满足时继续后续分支。
          if (confirm) { await post("cleanup", { id: w.id, confirm }); await open("workspaces"); }
        }, "danger"));
        // body.append：把子节点加入当前容器。
        body.append(row);
      }
      // 按条件 !data.items.length 选择处理路径；不满足时继续后续分支。
      // body.append：把子节点加入当前容器。
      if (!data.items.length) body.append(el("div", "card empty", tr("No workspaces yet.", "还没有工作空间。")));
      // body.append：把子节点加入当前容器。
      body.append(text(tr("A project folder is yours and is never cleaned up here. A workspace of a conversation in "
        + "the Trash stays until that conversation is deleted for good.", "项目目录属于你，这里不会清理。废纸篓中会话"
        + "的工作空间会保留，直到该会话被永久删除。")));
    },
    // 用量：在调用或事件触发时处理下方逻辑。 参数：body＝请求、响应或文档正文。
    async usage(body) {
      // data：本次读写的数据；此处为 等待 request("usage") 完成后的结果。
      const data = await request("usage");
      // 按条件 !active(body) 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!active(body)) return;
      // period：period；此处为 文本 "week"。
      let period = "week";
      // The page is about one service at a time: what a plan covered is not money spent with a key. It opens on the
      // service of the conversation in view (or the one a new conversation would use).
      // Rows that do not say their service (a server from before they did) are all shown: none can be told apart.
      // known：已经掌握的映射或集合；此处为 调用 data.items.some 的结果。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：s＝当前字符串或状态对象。
      const known = data.items.some((s) => s.service);
      // current：判断异步结果是否仍属于当前页面的函数或当前值；此处为 按 known 选择候选值。
      const current = known ? (view.state || view.overview || {}).service || "" : "";
      // services：services；此处为 有序数组。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：s＝当前字符串或状态对象。
      const services = [...new Set([current, ...data.items.map((s) => s.service)].filter(Boolean))];
      // service：服务；此处为 current。 limitItems：上限条目；此处为 空数组。
      let service = current, limitItems = [];
      // mine：本方内容；此处为 可重复调用的函数，函数体在调用时才执行。
      // 本方内容：在调用或事件触发时处理下方逻辑。 参数：s＝当前字符串或状态对象。
      const mine = (s) => !service || s.service === service;
      // onPlan：响应Plan；此处为 可重复调用的函数，函数体在调用时才执行。
      // 响应Plan：在调用或事件触发时处理下方逻辑。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：s＝当前字符串或状态对象。
      const onPlan = () => Boolean(service) && data.items.some((s) => s.service === service && s.plan);
      // PERIODS：PERIODS；此处为 有序数组。
      const PERIODS = [["week", tr("7 days", "7 天")], ["month", tr("This month", "本月")],
        ["year", tr("This year", "本年")]];
      // periods：periods；此处为 调用 seg 的结果。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：v＝遍历时对应的值。
      // 更新 period；采用 v。
      // draw：调用绘制操作。
      const periods = seg(PERIODS, period, (v) => { period = v; draw(); });
      // periods.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      periods.setAttribute("role", "group");
      // periods.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      periods.setAttribute("aria-label", tr("Period", "时间范围"));
      // tokens：token；此处为 可重复调用的函数，函数体在调用时才执行。
      // token：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
      const tokens = (n) => n >= 1e9 ? `${(n / 1e9).toFixed(1)}B` : n >= 1e6 ? `${(n / 1e6).toFixed(1)}M`
        : n >= 1e3 ? `${Math.round(n / 1e3)}K` : String(n);
      // since：上次进度更新或提醒的时间；此处为 可重复调用的函数，函数体在调用时才执行。
      // 起点：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象；back＝back。
      const since = (p, back = 0) => {
        // d：当前目录或记录；此处为 创建 Date 实例。
        const d = new Date();
        // 按条件 p === "year" 选择处理路径；不满足时继续后续分支。
        // d.setFullYear：调用设置完整Year操作。
        // 按条件 p === "month" 选择处理路径；不满足时继续后续分支。
        // d.setMonth：调用设置Month操作。
        // d.setDate：调用设置Date操作。
        if (p === "year") d.setFullYear(d.getFullYear() - back, 0, 1);
        else if (p === "month") d.setMonth(d.getMonth() - back, 1);
        else d.setDate(d.getDate() - 7 * (back + 1));
        // d.setHours：调用设置Hours操作。
        d.setHours(0, 0, 0, 0);
        // 返回 d.getTime() / 1000，本次函数调用到此结束。
        return d.getTime() / 1000;
      };
      // result：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。 draw：绘制；此处为 可重复调用的函数，函数体在调用时才执行。
      // 绘制：在调用或事件触发时处理下方逻辑。
      const result = el("div", "usage-result"), draw = () => {
        // periods.querySelectorAll("button").forEach：调用用于Each操作。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：b＝第二个操作数或当前对象；i＝当前遍历位置。
        periods.querySelectorAll("button").forEach((b, i) => b.classList.toggle("on", PERIODS[i][0] === period));
        // from：来自；此处为 调用 since 的结果。
        const from = since(period);
        // found：查询或匹配结果；此处为 调用 data.items.filter 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：s＝当前字符串或状态对象。
        const found = data.items.filter((s) => s.updated >= from && mine(s));
        // cost：本次计算的费用；此处为 调用 found.reduce 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度；s＝当前字符串或状态对象。
        const cost = found.reduce((n, s) => n + (s.cost || 0), 0);
        // the same stretch of the period before, so "up 30%" compares like with like
        // change：change；此处为 null。
        let change = null;
        {
          // start：起始位置或起始状态；此处为 调用 since 的结果。 stop：停止；此处为 按 period === "week" 选择候选值。
          const start = since(period, 1), stop = period === "week" ? from : start + (Date.now() / 1000 - from);
          // earlier：早期；此处为 调用 data.items.filter((s) => s.updated >= start && s.updated < stop && mine(s)) .reduce
          // 的结果。
          // 回调：在调用或事件触发时处理下方逻辑。 参数：s＝当前字符串或状态对象。
          // 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度；s＝当前字符串或状态对象。
          const earlier = data.items.filter((s) => s.updated >= start && s.updated < stop && mine(s))
            .reduce((n, s) => n + (s.cost || 0), 0);
          // 按条件 earlier > 0 选择处理路径；不满足时继续后续分支。
          // 更新 change；采用 cost / earlier - 1。
          if (earlier > 0) change = cost / earlier - 1;
        }

        // overview：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。 head：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。 total：创建
        // 的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const overview = el("div", "usage-overview"), head = el("div", "usage-head"), total = el("div", "usage-total");
        // whole：完整内容；此处为 调用 money 的结果。 cents：cents；此处为 按 /^\$[\d,]+\.\d\d$/.test(whole) 选择候选值。
        const whole = money(cost), cents = /^\$[\d,]+\.\d\d$/.test(whole) ? whole.slice(-3) : "";
        // figure：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const figure = el("b", "", cents ? whole.slice(0, -3) : whole);
        // 按条件 cents 选择处理路径；不满足时继续后续分支。
        // figure.append：把子节点加入当前容器。
        if (cents) figure.append(el("small", "", cents));
        // caption：caption；此处为 按 onPlan() 选择候选值。
        const caption = onPlan() ? { month: tr("Covered by your plan this month, at API prices",
          "本月由订阅承担（按 API 价格折算）"), week: tr("Covered by your plan in the last 7 days, at API prices",
          "最近 7 天由订阅承担（按 API 价格折算）"), year: tr("Covered by your plan this year, at API prices",
          "今年由订阅承担（按 API 价格折算）") }[period]
          : { month: tr("Spent this month", "本月花费"), week: tr("Spent in the last 7 days",
            "最近 7 天花费"), year: tr("Spent this year", "今年花费") }[period];
        // total.append：把子节点加入当前容器。
        total.append(el("span", "label", caption), figure);
        // 按条件 change !== null 选择处理路径；不满足时继续后续分支。
        if (change !== null) {
          // was：was；此处为 { month: tr("the same days last month", "上月同期"), week: tr("the 7 days before", "前 7。
          const was = { month: tr("the same days last month", "上月同期"), week: tr("the 7 days before",
            "前 7 天"), year: tr("the same days last year", "去年同期") }[period];
          // pct：占比；此处为 按变量插值得到的文本。
          const pct = `${Math.abs(Math.round(change * 100))}%`;
          // total.append：把子节点加入当前容器。
          total.append(el("span", "change", change >= 0
            ? tr(`↑ ${pct} on ${was}`, `较${was}上升 ${pct}`) : tr(`↓ ${pct} on ${was}`, `较${was}下降 ${pct}`)));
        }
        // head.append：把子节点加入当前容器。
        head.append(total, periods);
        // overview.append：把子节点加入当前容器。
        overview.append(head);
        // nothing spent in the period: a sentence that says so, not an empty chart that looks broken
        // overview.append：把子节点加入当前容器。
        overview.append(cost > 0 ? usageChart(found, period)
          : el("div", "usage-empty", onPlan() ? tr("Nothing used on this plan in this period.",
            "这段时间没有使用该订阅。") : tr("Nothing spent in this period.", "这段时间没有花费。")));
        // figures：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const figures = el("div", "usage-figures");
        // stat：stat；此处为 可重复调用的函数，函数体在调用时才执行。
        // stat：在调用或事件触发时处理下方逻辑。 参数：label＝用于显示的简短标签；n＝数量或长度。
        // box：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        // 返回 box，本次函数调用到此结束。
        const stat = (label, n) => { const box = el("div", "usage-stat");
          // box.append：把子节点加入当前容器。
          box.append(el("span", "", label), el("b", "", n)); return box; };
        // figures.append：把子节点加入当前容器。
        figures.append(stat(tr("Conversations", "会话"), found.length.toLocaleString()),
          stat(tr("Per conversation", "平均每个会话"), found.length ? money(cost / found.length) : "—"),
          // 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度；s＝当前字符串或状态对象。
          stat(tr("Input tokens", "输入 tokens"), tokens(found.reduce((n, s) => n + (s.input || 0), 0))),
          // 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度；s＝当前字符串或状态对象。
          stat(tr("Output tokens", "输出 tokens"), tokens(found.reduce((n, s) => n + (s.output || 0), 0))));
        // overview.append：把子节点加入当前容器。
        overview.append(figures);
        // result.replaceChildren：替换容器内容，避免旧节点残留。
        result.replaceChildren(overview);

        // models：模型列表；此处为 创建 Map 实例。
        const models = new Map();
        // 逐项遍历 found；读取成员值。
        // s：当前字符串或状态对象；此处为 undefined（没有显式提供值）。
        // 更新 m.count；采用 1。
        // 更新 m.priced；采用 m.priced || s.cost_known !== false。
        for (const s of found) {
          // m：当前元数据或正则匹配结果；此处为 models.get(s.model) || { cost: 0, priced: false, count: 0 }。
          const m = models.get(s.model) || { cost: 0, priced: false, count: 0 };
          // 更新 m.cost；采用 s.cost || 0。
          m.cost += s.cost || 0; m.count += 1; m.priced = m.priced || s.cost_known !== false;
          // models.set：更新映射或指定状态。
          models.set(s.model, m);
        }
        // 按条件 !models.size 选择处理路径；不满足时继续后续分支。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        if (!models.size) return;
        // result.append：把子节点加入当前容器。
        result.append(el("h3", "", tr("By model", "按模型")), modelRing(models, cost));
        // 按条件 found.some((s) => s.cost_known === false) 选择处理路径；不满足时继续后续分支。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：s＝当前字符串或状态对象。
        if (found.some((s) => s.cost_known === false)) {
          // result.append：把子节点加入当前容器。
          result.append(text(tr("Some models have no known price, so the totals leave them out.",
            "部分模型没有已知价格，总计未包含它们。")));
        }
      };
      // asked apart from the totals: a service may take seconds to answer, and the page should not wait for it
      // limitsBox：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const limitsBox = el("div", "usage-limits-slot");
      // drawLimits：绘制额度；此处为 可重复调用的函数，函数体在调用时才执行。
      // 绘制额度：在调用或事件触发时处理下方逻辑。
      const drawLimits = () => {
        // shown：最终展示内容；此处为 调用 limitItems.filter 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：item＝当前条目。
        const shown = limitItems.filter((item) => !service || item.service === service);
        // limitsBox.replaceChildren：替换容器内容，避免旧节点残留。
        limitsBox.replaceChildren(...(shown.length ? [el("h3", "", tr("Plan limits", "订阅额度")),
          // 回调：在调用或事件触发时处理下方逻辑。
          planLimits(shown, () => loadLimits(true))] : []));
      };
      // loadLimits：加载额度；此处为 可重复调用的函数，函数体在调用时才执行。
      // 加载额度：在调用或事件触发时处理下方逻辑。 参数：fresh＝强制刷新。
      const loadLimits = async (fresh) => {
        // found：查询或匹配结果；此处为 等待 request("limits", fresh ? { fresh: 1 } : {}).catch(() => ({ items: [] })) 完成后的结果。
        // 回调：在调用或事件触发时处理下方逻辑。
        const found = await request("limits", fresh ? { fresh: 1 } : {}).catch(() => ({ items: [] }));
        // 按条件 !active(body) 选择处理路径；不满足时继续后续分支。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        if (!active(body)) return;
        // 更新 limitItems；采用 found.items。
        limitItems = found.items;
        // drawLimits：调用绘制额度操作。
        drawLimits();
      };
      // loadLimits：调用加载额度操作。
      loadLimits(false);
      // filter：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const filter = el("label", "usage-filter");
      // filter.append：把子节点加入当前容器。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：value＝当前待处理的值。
      // 更新 service；采用 value。
      // drawLimits：调用绘制额度操作。
      // draw：调用绘制操作。
      filter.append(el("span", "", tr("Service", "服务")), select([["", tr("All services", "全部服务")],
        // 回调：在调用或事件触发时处理下方逻辑。 参数：name＝当前名称。
        ...services.map((name) => [name, name])], service, (value) => { service = value; drawLimits(); draw(); }));
      // 更新 filter.hidden；采用 !services.length。
      filter.hidden = !services.length;
      // body.replaceChildren：替换容器内容，避免旧节点残留。
      body.replaceChildren(filter, limitsBox, result,
        text(data.note, "lede fine-print"),
        text(tr("A conversation counts in the period it was last used in, whole; this is not an invoice. Not every "
          + "service reports its quota, and none is made up here.", "会话按最后使用时间整体计入；这不是账单。并非所有服务"
          + "都会报告额度，这里不会编造。"), "lede fine-print"));
      // draw：调用绘制操作。
      draw();
    },
    // 移入回收站：在调用或事件触发时处理下方逻辑。 参数：body＝请求、响应或文档正文。
    async trash(body) {
      // data：本次读写的数据；此处为 等待 request("trash") 完成后的结果。
      const data = await request("trash");
      // 按条件 !active(body) 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!active(body)) return;
      // body.replaceChildren：替换容器内容，避免旧节点残留。
      body.replaceChildren();
      // 逐项遍历 data.items；读取成员值。
      // s：当前字符串或状态对象；此处为 undefined（没有显式提供值）。
      for (const s of data.items) {
        // forget：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。
        const forget = button(tr("Delete…", "删除…"), async () => {
          // 按条件 !await danger(tr("Delete for good?", "永久删除？"), tr(`“${s.title || s.id}” and its his 选择处理路径；不满足时继续后
          // 续分支。
          // 返回 undefined（没有显式提供值），本次函数调用到此结束。
          if (!await danger(tr("Delete for good?", "永久删除？"), tr(`“${s.title || s.id}” and its history cannot `
            + "be brought back. The files it changed stay as they are.", `“${s.title || s.id}”及其记录将无法恢复。`
            + "它改动过的文件保持不变。"), tr("Delete", "删除"))) return;
          await post("purge", { id: s.id, confirm: s.id }); await open("trash");
        }, "danger");
        // 更新 forget.title；采用 调用 tr 的结果。
        forget.title = tr("Delete permanently", "永久删除");
        // body.append：把子节点加入当前容器。
        body.append(card(s.title || s.id, s.cwd ? short(s.cwd) : tr("No project", "无项目"),
          // 回调：在调用或事件触发时处理下方逻辑。
          button(tr("Restore", "恢复"), async () => {
            // done：是否完成或已完成对象；此处为 等待 post("restore", { id: s.id }) 完成后的结果。
            const done = await post("restore", { id: s.id }); await loadOverview(); await openSession(done.id);
          }), forget));
      }
      // 按条件 !data.items.length 选择处理路径；不满足时继续后续分支。
      // body.append：把子节点加入当前容器。
      if (!data.items.length) body.append(el("div", "card empty", tr("Trash is empty.", "废纸篓是空的。")));
      // body.append：把子节点加入当前容器。
      body.append(text(tr("Restoring brings back the history, attachments and snapshots. Deleting for good does not "
        + "touch the files a conversation changed.", "恢复会带回记录、附件与快照。永久删除不会改动会话改过的文件。")));
    },
    // 上下文压缩：在调用或事件触发时处理下方逻辑。 参数：body＝请求、响应或文档正文。
    async compaction(body) {
      // data：本次读写的数据；此处为 等待 request("advanced") 完成后的结果。
      const data = await request("advanced");
      // 按条件 !active(body) 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!active(body)) return;
      // sid：会话编号；此处为 view.session。
      const sid = view.session;
      // defaults：默认值；此处为 data.values.compaction || {}。
      let defaults = data.values.compaction || {};
      // scope：资源票据可访问的路径范围；此处为 按 sid 选择候选值。
      let scope = sid ? "current" : "defaults";
      // draw：绘制；此处为 可重复调用的函数，函数体在调用时才执行。
      // 绘制：在调用或事件触发时处理下方逻辑。
      const draw = () => {
        // current：判断异步结果是否仍属于当前页面的函数或当前值；此处为 scope === "current"。
        const current = scope === "current";
        // saved：保存的状态或已匹配的候选记录；此处为 按 current 选择候选值。
        const saved = current ? view.state.compaction || {} : defaults;
        // enabled：已启用；此处为 调用 Boolean 的结果。
        let enabled = Boolean(saved.enabled);
        // threshold：阈值；此处为 调用 textBox 的结果。
        const threshold = textBox(saved.threshold_tokens ?? "", "number", tr("Auto", "自动"));
        // reserve：reserve；此处为 调用 textBox 的结果。
        const reserve = textBox(saved.reserve_tokens ?? 16384, "number");
        // recent：近期；此处为 调用 textBox 的结果。
        const recent = textBox(saved.keep_recent_tokens ?? 20000, "number");
        // 更新 threshold.min；采用 文本 "1"。
        threshold.min = "1";
        // 更新 reserve.min；采用 recent.min = "0"。
        reserve.min = recent.min = "0";
        // threshold.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
        threshold.setAttribute("aria-label", tr("Start at (tokens)", "触发阈值（tokens）"));
        // reserve.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
        reserve.setAttribute("aria-label", tr("Headroom (tokens)", "预留空间（tokens）"));
        // recent.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
        recent.setAttribute("aria-label", tr("Keep recent (tokens)", "保留最近（tokens）"));
        // overrides：本次调用覆盖默认配置的键值；此处为 调用 field 的结果。
        const overrides = field(tr("Per-model overrides (JSON)", "按模型覆盖（JSON）"),
          saved.model_overrides ? JSON.stringify(saved.model_overrides, null, 2) : "", "textarea");
        // 更新 overrides.input.placeholder；采用 文本 '{ "model-name": { "threshold_tokens": 150000。
        overrides.input.placeholder = '{ "model-name": { "threshold_tokens": 150000 } }';
        // tuning：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const tuning = el("div", "settings-block");
        // tuning.append：把子节点加入当前容器。
        tuning.append(el("h3", "", tr("When to summarize", "何时压缩")),
          card(tr("Start at", "触发阈值"), tr("Tokens in context. Empty: the window, less the headroom",
            "上下文中的 tokens。留空：窗口减去预留空间"), unit(threshold, "tokens")),
          card(tr("Headroom", "预留空间"), tr("Kept free for the model's reply", "为模型回复预留"),
            unit(reserve, "tokens")),
          card(tr("Keep recent", "保留最近"), tr("The newest messages, kept word for word", "最新消息原样保留"),
            unit(recent, "tokens")),
          disclosure(tr("Per-model overrides", "按模型覆盖"), overrides.wrap));
        // 更新 tuning.hidden；采用 !enabled。
        tuning.hidden = !enabled;
        // target：目标位置或对象；此处为 调用 select 的结果。
        const target = select([["defaults", tr("New conversations", "新会话")],
          ...(sid ? [["current", tr("This conversation and new ones", "当前会话及新会话")]] : [])], scope,
        // 回调：在调用或事件触发时处理下方逻辑。 参数：v＝遍历时对应的值。
        // 更新 scope；采用 v。
        // draw：调用绘制操作。
        (v) => { scope = v; draw(); });
        // target.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
        target.setAttribute("aria-label", tr("Apply to", "应用于"));
        // save：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。
        const save = button(tr("Save", "保存"), async () => {
          // next：下一项；此处为 按字段组织的对象。
          const next = { enabled, threshold_tokens: threshold.value.trim() ? Number(threshold.value) : null,
            reserve_tokens: Number(reserve.value), keep_recent_tokens: Number(recent.value) };
          // 按条件 overrides.input.value.trim() 选择处理路径；不满足时继续后续分支。
          // 更新 next.model_overrides；采用 调用 JSON.parse 的结果。
          if (overrides.input.value.trim()) next.model_overrides = JSON.parse(overrides.input.value);
          // 按条件 current 选择处理路径；不满足时继续后续分支。
          if (current) {
            // result：处理结果；此处为 等待 api(`/api/sessions/${sid}/config`, { key: "compaction", value: next }) 完成后的结果。
            const result = await api(`/api/sessions/${sid}/config`, { key: "compaction", value: next });
            // 按条件 view.session === sid 选择处理路径；不满足时继续后续分支。
            // setState：调用设置状态操作。
            if (view.session === sid) setState(result.state);
            // toast：调用toast操作。
            toast(result.state.busy ? tr("Applies after the current turn", "将在当前轮次结束后生效")
              : tr("Context settings saved", "上下文设置已保存"));
          } else {
            await post("advanced", { values: { compaction: next } });
            // 更新 defaults；采用 next。
            defaults = next;
            // toast：调用toast操作。
            toast(tr("Defaults saved for new conversations", "已保存新会话默认值"));
          }
        }, "ink");
        // body.replaceChildren：替换容器内容，避免旧节点残留。
        body.replaceChildren(
          // 回调：在调用或事件触发时处理下方逻辑。 参数：on＝响应。
          // 更新 tuning.hidden；采用 !on。
          card(tr("Summarize automatically", "自动压缩"), tr("Off: the model manages its own context. On: older "
            + "messages are summarized once the context fills up, and the original is archived.", "关闭：模型自主管理"
            + "上下文。开启：上下文将满时总结较早消息，并归档原文。"), toggle(enabled, (on) => {
            // 更新 enabled；采用 on。
            enabled = on; tuning.hidden = !on;
          }, tr("Summarize automatically", "自动压缩"))),
          ...(sid ? [card(tr("Apply to", "应用于"), "", target)] : []),
          tuning,
          actions("", save),
          text(tr("A summary loses detail and costs tokens of its own. A start above the window, less the headroom, "
            + "is capped there.", "摘要会丢失细节，并产生额外用量。超过“窗口减预留”的阈值会被截到该值。")));
      };
      // draw：调用绘制操作。
      draw();
    },
    // Models, as a newcomer meets it: what new conversations will use and whether it works, the connections as
    // rows that open in place (model from a list, effort from three steps, the key pasted where it is missing),
    // and adding one as two steps: pick a service, then sign in or paste its key. Everything else about a
    // connection (protocol, endpoint, gateway, limits) is under its Advanced settings, the full editor.
    // 模型：在调用或事件触发时处理下方逻辑。 参数：body＝请求、响应或文档正文；sid＝会话编号；options＝选项集合。
    async models(body, sid, options = {}) {
      // 按条件 modelsView.advanced === "active" 选择处理路径；不满足时继续后续分支。
      if (modelsView.advanced === "active") {
        // 更新 modelsView.advanced；采用 (await request("connections")).active。
        modelsView.advanced = (await request("connections")).active;
        // 按条件 !active(body) 选择处理路径；不满足时继续后续分支。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        if (!active(body)) return;
      }
      // 按条件 modelsView.advanced 选择处理路径；不满足时继续后续分支。
      if (modelsView.advanced) {
        // back：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。
        // panels.models：调用模型操作。
        const back = button(tr("Back to Models", "返回模型"), () => {
          // 更新 modelsView.advanced；采用 null。
          modelsView.advanced = null; panels.models(body, sid, options);
        }, "quiet-btn back-link");
        // back.prepend：调用prepend操作。
        back.prepend(icon("back"));
        // inner：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const inner = el("div", "workbench");
        // 更新 inner.dataset.section；采用 文本 "models"。
        inner.dataset.section = "models";
        // body.replaceChildren：替换容器内容，避免旧节点残留。
        body.replaceChildren(back, inner);
        await panels.connections(inner, sid, { ...options, connectionId: modelsView.advanced,
          // 已选：在调用或事件触发时处理下方逻辑。 参数：id＝id。
          // 更新 modelsView.advanced；采用 id。
          selected: (id) => { modelsView.advanced = id; options.selected?.(id); } });
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        return;
      }
      // data：本次读写的数据；此处为 等待 request("connections") 完成后的结果。
      let data = await request("connections");
      // 按条件 !active(body) 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!active(body)) return;
      // body.classList.add：把成员加入去重集合。
      body.classList.add("models-simple");
      // ordered：ordered；此处为 有序数组。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
      const ordered = [...data.presets.filter((p) => p.id === "chatgpt"),
        // 回调：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
        ...data.presets.filter((p) => !["chatgpt", "custom", "ollama", "lmstudio"].includes(p.id)),
        // 回调：在调用或事件触发时处理下方逻辑。 参数：id＝id。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
        ...["ollama", "lmstudio", "custom"].map((id) => data.presets.find((p) => p.id === id)).filter(Boolean)];
      // the service a connection is to; none for a gateway, which routes each model where its name says, whatever
      // the endpoint left beside it
      // serviceOf：服务所属；此处为 可重复调用的函数，函数体在调用时才执行。
      // 服务所属：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：x＝当前输入值或横坐标。
      const serviceOf = (p) => p.config.gateway ? null : data.presets.find((x) => x.name === p.name)
        || data.presets.find((x) => x.id !== "custom" && (x.config.api_base || "") === (p.config.api_base || "")
          && x.config.provider === p.config.provider
          && (x.config.auth === "chatgpt") === (p.config.auth === "chatgpt"));
      // mark：显示标记；此处为 可重复调用的函数，函数体在调用时才执行。
      // 标记：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
      const mark = (p) => {
        // initial：initial；此处为 调用 ((p.name || "?").trim() || "?").slice(0, 1).toUpperCase 的结果。 service：服务；此处为 调用 se
        // rviceOf 的结果。
        const initial = ((p.name || "?").trim() || "?").slice(0, 1).toUpperCase(), service = serviceOf(p);
        // 按条件 p.config.gateway 选择处理路径；不满足时继续后续分支。
        // 返回 调用 brandTile 的结果，本次函数调用到此结束。
        if (p.config.gateway) return brandTile([], initial);
        // 返回 按 service 选择候选值，本次函数调用到此结束。
        return service ? serviceTile(service.id, initial) : brandTile([p.config.model || p.default_model], initial);
      };
      // a model as people say it (Claude Opus 5.5), with the gateway's word for where it comes from (acme);
      // the exact ID stays in the tooltip and in what is saved
      // modelOf：模型所属；此处为 可重复调用的函数，函数体在调用时才执行。
      // 模型所属：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
      const modelOf = (p) => p.config.model || p.default_model || "";
      // nameOf：名称所属；此处为 可重复调用的函数，函数体在调用时才执行。
      // 名称所属：在调用或事件触发时处理下方逻辑。 参数：id＝id。
      const nameOf = (id) => id ? [modelLabel(id), modelSource(id)].filter(Boolean).join(" · ") : "";
      // signs：signs；此处为 可重复调用的函数，函数体在调用时才执行。
      // signs：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
      const signs = (p) => p.config.provider === "copilot" || p.config.auth === "chatgpt"
        || (serviceOf(p)?.id === "chatgpt");
      // state：当前状态；此处为 可重复调用的函数，函数体在调用时才执行。
      // 状态：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
      const state = (p) => p.credential?.ready ? ["ok", tr("Ready", "可以使用")]
        : signs(p) || p.config.auth === "google" ? ["warn", tr("Needs you to sign in", "需要登录")]
          : ["warn", tr("Needs an API key", "需要 API 密钥")];
      // save：保存；此处为 可重复调用的函数，函数体在调用时才执行。
      // 保存：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象；change＝change；key＝查找键。
      const save = async (p, change, key = null) => {
        await post("connection", { id: p.id, name: p.name, config: { ...p.config, ...change }, key });
        await loadOverview();
        // 按条件 !view.session 选择处理路径；不满足时继续后续分支。
        // 更新 view.models；采用 null。
        // drawModel：调用绘制模型操作。
        if (!view.session) { view.models = null; drawModel(); }
        // 更新 data；采用 等待 request("connections") 完成后的结果。
        data = await request("connections");
        // 按条件 active(body) 选择处理路径；不满足时继续后续分支。
        // draw：调用绘制操作。
        if (active(body)) draw();
      };
      // draw：绘制；此处为 可重复调用的函数，函数体在调用时才执行。
      // 绘制：在调用或事件触发时处理下方逻辑。
      const draw = () => {
        // current：判断异步结果是否仍属于当前页面的函数或当前值；此处为 调用 data.items.find 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
        const current = data.items.find((p) => p.id === data.active);
        // 按条件 modelsView.open === undefined 选择处理路径；不满足时继续后续分支。
        if (modelsView.open === undefined) {
          // first：首项或首次处理标记；此处为 按 current?.credential?.ready 选择候选值。
          const first = current?.credential?.ready ? null : (current || null);
          // 更新 modelsView.open；采用 按 first 选择候选值。
          modelsView.open = first ? first.id : null;
          // 按条件 !data.items.some((p) => p.credential?.ready) 选择处理路径；不满足时继续后续分支。
          // 回调：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
          // 更新 modelsView.adding；采用 modelsView.adding || "pick"。
          if (!data.items.some((p) => p.credential?.ready)) modelsView.adding = modelsView.adding || "pick";
        }
        // nodes：nodes；此处为 空数组。
        const nodes = [];
        // what new conversations use, and whether it works yet
        // hero：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const hero = el("div", "models-hero");
        // 按条件 current 选择处理路径；不满足时继续后续分支。
        if (current) {
          // tone：tone；此处为 调用 state 的结果。 said：已输出；此处为 调用 state 的结果。
          const [tone, said] = state(current);
          // words：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
          const words = el("div", "what");
          // id：id；此处为 调用 modelOf 的结果。 title：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
          const id = modelOf(current), title = el("b", "raw", id ? modelLabel(id) : current.name);
          // 更新 title.title；采用 id。
          title.title = id;
          // words.append：把子节点加入当前容器。
          words.append(el("span", "eyebrow", tr("New conversations use", "新会话将使用")), title,
            el("span", `status ${tone}`, [current.name, modelSource(id), said].filter(Boolean).join(" · ")));
          // the model's brand in the large tile: what new conversations use is a model, not a route
          // tile：tile；此处为 调用 brandTile 的结果。
          const tile = brandTile([id], ((current.name || "?").trim() || "?").slice(0, 1).toUpperCase());
          // tile.classList.add：把成员加入去重集合。
          tile.classList.add("large");
          // hero.append：把子节点加入当前容器。
          hero.append(tile, words);
        } else {
          // hero.append：把子节点加入当前容器。
          hero.append(el("div", "what", tr("No model is set up yet. Pick a service below to start.",
            "还没有可用的模型。在下面选择一个服务开始。")));
        }
        // nodes.push：按顺序保存新项。
        nodes.push(hero);
        // 按条件 modelsView.adding 选择处理路径；不满足时继续后续分支。
        // nodes.push：按顺序保存新项。
        if (modelsView.adding) nodes.push(...adding());
        else {
          // add：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
          // 回调：在调用或事件触发时处理下方逻辑。
          // 更新 modelsView.adding；采用 文本 "pick"。
          // draw：调用绘制操作。
          const add = button(tr("Add connection", "添加连接"), () => { modelsView.adding = "pick"; draw(); }, "quiet-btn");
          // add.prepend：调用prepend操作。
          add.prepend(icon("plus"));
          // nodes.push：按顺序保存新项。
          nodes.push(heading(tr("Your connections", "你的连接"), add));
          // 逐项遍历 data.items；读取成员值。
          // p：当前路径或处理对象；此处为 undefined（没有显式提供值）。
          // nodes.push：按顺序保存新项。
          for (const p of data.items) nodes.push(...row(p, p.id === data.active));
        }
        // body.replaceChildren：替换容器内容，避免旧节点残留。
        body.replaceChildren(...nodes);
      };
      // row：当前行；此处为 可重复调用的函数，函数体在调用时才执行。
      // 行：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象；isDefault＝判断是否默认。
      const row = (p, isDefault) => {
        // open：打开；此处为 modelsView.open === p.id。
        const open = modelsView.open === p.id;
        // line：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const line = el("div", "card svc model-conn");
        // 更新 line.dataset.connection；采用 p.id。
        line.dataset.connection = p.id;
        // 更新 line.tabIndex；采用 0。
        line.tabIndex = 0;
        // line.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
        line.setAttribute("role", "button");
        // line.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
        line.setAttribute("aria-expanded", String(open));
        // tone：tone；此处为 调用 state 的结果。 said：已输出；此处为 调用 state 的结果。 what：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。 sub
        // ：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const [tone, said] = state(p), what = el("div", "what"), sub = el("span", "svc-line");
        // what.append：把子节点加入当前容器。
        what.append(el("b", "raw", p.name));
        // shown：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const shown = el("span", "svc-detail", nameOf(modelOf(p)));
        // 更新 shown.title；采用 调用 modelOf 的结果。
        shown.title = modelOf(p);
        // sub.append：把子节点加入当前容器。
        sub.append(shown, el("span", `state ${tone}`, said));
        // what.append：把子节点加入当前容器。
        what.append(sub);
        // line.append：把子节点加入当前容器。
        line.append(mark(p), what);
        // 按条件 isDefault 选择处理路径；不满足时继续后续分支。
        if (isDefault) {
          // badge：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
          const badge = el("span", "svc-default");
          // badge.append：把子节点加入当前容器。
          badge.append(icon("check"), el("span", "", tr("Default", "默认")));
          // 更新 badge.title；采用 调用 tr 的结果。
          badge.title = tr("New conversations use this connection", "新会话使用这个连接");
          // line.append：把子节点加入当前容器。
          line.append(badge);
        } else {
          // use：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
          // 回调：在调用或事件触发时处理下方逻辑。
          const use = button(tr("Make default", "设为默认"), async () => {
            await post("connection", { id: p.id, operation: "activate" });
            await loadOverview();
            // 更新 data；采用 等待 request("connections") 完成后的结果。
            data = await request("connections");
            // 按条件 active(body) 选择处理路径；不满足时继续后续分支。
            // draw：调用绘制操作。
            if (active(body)) draw();
            // toast：调用toast操作。
            toast(tr(`New conversations will use ${p.name}`, `新会话将使用 ${p.name}`));
          });
          // use.classList.add：把成员加入去重集合。
          use.classList.add("reveal");
          // line.append：把子节点加入当前容器。
          line.append(use);
        }
        // chevron：chevron；此处为 调用 icon 的结果。
        const chevron = icon("down");
        // chevron.classList.add：把成员加入去重集合。
        chevron.classList.add("chevron");
        // line.append：把子节点加入当前容器。
        line.append(chevron);
        // toggleOpen：toggle打开；此处为 可重复调用的函数，函数体在调用时才执行。
        // toggle打开：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
        // 更新 modelsView.replacing；采用 false。
        // draw：调用绘制操作。
        const toggleOpen = (event) => {
          // 按条件 event.target.closest("button") 选择处理路径；不满足时继续后续分支。
          // 返回 undefined（没有显式提供值），本次函数调用到此结束。
          if (event.target.closest("button")) return;
          // 更新 modelsView.open；采用 按 open 选择候选值。
          modelsView.open = open ? null : p.id; modelsView.replacing = false; draw();
        };
        // line.addEventListener：注册事件处理器，事件发生时才运行回调。
        line.addEventListener("click", toggleOpen);
        // line.addEventListener：注册事件处理器，事件发生时才运行回调。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
        line.addEventListener("keydown", (event) => {
          // 按条件 event.target === line && (event.key === "Enter" || event.key === " ") 选择处理路径；不满足时继续后续分支。
          // toggleOpen：调用toggle打开操作。
          if (event.target === line && (event.key === "Enter" || event.key === " ")) {
            // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
            event.preventDefault(); toggleOpen(event);
          }
        });
        // 按条件 !open 选择处理路径；不满足时继续后续分支。
        // 返回 有序数组，本次函数调用到此结束。
        if (!open) return [line];
        // line.classList.add：把成员加入去重集合。
        line.classList.add("open");
        // 返回 有序数组，本次函数调用到此结束。
        return [line, ...details(p, isDefault)];
      };
      // details：细节；此处为 可重复调用的函数，函数体在调用时才执行。
      // 细节：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象；isDefault＝判断是否默认。
      const details = (p, isDefault) => {
        // rows：屏幕行数或展示行集合；此处为 空数组。
        const rows = [];
        // sub：sub；此处为 可重复调用的函数，函数体在调用时才执行。
        // sub：在调用或事件触发时处理下方逻辑。 参数：title＝界面标题；detail＝详细信息；controls＝controls。
        // c：当前字符或组件；此处为 调用 card 的结果。
        // 返回 c，本次函数调用到此结束。
        const sub = (title, detail, ...controls) => { const c = card(title, detail, ...controls);
          // c.classList.add：把成员加入去重集合。
          c.classList.add("conn-sub"); return c; };
        // the key first when it is missing: nothing else works without it
        // keyRow：键行；此处为 可重复调用的函数，函数体在调用时才执行。
        // 键行：在调用或事件触发时处理下方逻辑。
        const keyRow = () => {
          // 按条件 p.config.auth === "none" 选择处理路径；不满足时继续后续分支。
          // 返回 调用 sub 的结果，本次函数调用到此结束。
          if (p.config.auth === "none") return sub(tr("Key", "密钥"), tr("Not needed for this service.", "这个服务不需要密钥。"));
          // 按条件 p.config.provider === "copilot" 选择处理路径；不满足时继续后续分支。
          if (p.config.provider === "copilot") {
            // 返回 调用 sub 的结果，本次函数调用到此结束。
            return sub("GitHub Copilot", p.credential?.ready
              ? tr("Signed in with your Copilot subscription.", "已用你的 Copilot 订阅登录。")
              : tr("Requires the optional official SDK; uses your Copilot subscription.",
                "需要安装可选的官方 SDK；使用你的 Copilot 订阅。"),
            // 回调：在调用或事件触发时处理下方逻辑。
            // 回调：在调用或事件触发时处理下方逻辑。 参数：d＝当前目录或记录。
            // 更新 data；采用 d。
            // 按条件 active(body) 选择处理路径；不满足时继续后续分支。
            // draw：调用绘制操作。
            button(tr("Sign in with GitHub", "使用 GitHub 登录"), () => signIn(() => request("connections")
              .then((d) => { data = d; if (active(body)) draw(); }), "copilot"), "ink"));
          }
          // 按条件 signs(p) 选择处理路径；不满足时继续后续分支。
          if (signs(p)) {
            // 按条件 p.credential?.ready 选择处理路径；不满足时继续后续分支。
            // 返回 调用 sub 的结果，本次函数调用到此结束。
            if (p.credential?.ready) return sub(tr("ChatGPT", "ChatGPT"), tr("Signed in with your ChatGPT plan.",
              "已用你的 ChatGPT 订阅登录。"));
            // 返回 调用 sub 的结果，本次函数调用到此结束。
            return sub(tr("ChatGPT", "ChatGPT"), tr("Sign in with your ChatGPT plan to use it.",
              "用你的 ChatGPT 订阅登录后即可使用。"), button(tr("Sign in with ChatGPT", "使用 ChatGPT 登录"),
              // 回调：在调用或事件触发时处理下方逻辑。
              // 回调：在调用或事件触发时处理下方逻辑。 参数：d＝当前目录或记录。
              // 更新 data；采用 d。
              // 按条件 active(body) 选择处理路径；不满足时继续后续分支。
              // draw：调用绘制操作。
              () => signIn(() => request("connections").then((d) => { data = d; if (active(body)) draw(); })), "ink"));
          }
          // Vertex AI: Google's own tools keep the sign-in; there is no key to paste here
          // 按条件 p.config.auth === "google" 选择处理路径；不满足时继续后续分支。
          // 返回 调用 sub 的结果，本次函数调用到此结束。
          if (p.config.auth === "google") return sub(tr("Google Cloud sign-in", "Google Cloud 登录"),
            p.credential?.ready ? tr("Found on this computer.", "已在本机找到。")
              : tr("Run `gcloud auth application-default login`, and install freehand-ai[vertex].",
                "请运行 `gcloud auth application-default login`，并安装 freehand-ai[vertex]。"));
          // box：容器；此处为 调用 textBox 的结果。
          const box = textBox("", "password", tr("Paste your API key", "粘贴 API 密钥"));
          // 更新 box.autocomplete；采用 文本 "new-password"。
          box.autocomplete = "new-password";
          // box.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
          box.setAttribute("aria-label", "API key");
          // keep：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
          // 回调：在调用或事件触发时处理下方逻辑。
          const keep = button(tr("Save key", "保存密钥"), async () => {
            // 按条件 !box.value.trim() 选择处理路径；不满足时继续后续分支。
            // box.focus：把键盘焦点移到目标控件。
            // 返回 undefined（没有显式提供值），本次函数调用到此结束。
            if (!box.value.trim()) { box.focus(); return; }
            await save(p, {}, box.value.trim());
            // toast：调用toast操作。
            toast(tr("Key saved", "密钥已保存"));
          }, "ink");
          // where：目标位置；此处为 { environment: tr("From your environment.", "来自环境变量。"), saved: tr("Saved on this co。
          const where = { environment: tr("From your environment.", "来自环境变量。"),
            saved: tr("Saved on this computer.", "已保存在本机。") }[p.credential?.source];
          // 按条件 where && !modelsView.replacing 选择处理路径；不满足时继续后续分支。
          if (where && !modelsView.replacing) {
            // change：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
            // 回调：在调用或事件触发时处理下方逻辑。
            // 更新 modelsView.replacing；采用 true。
            // draw：调用绘制操作。
            const change = button(tr("Replace", "更换"), () => { modelsView.replacing = true; draw(); });
            // 返回 调用 sub 的结果，本次函数调用到此结束。
            return sub(tr("API key", "API 密钥"), where, change);
          }
          // r：当前记录或红色通道；此处为 调用 sub 的结果。
          const r = sub(tr("API key", "API 密钥"), where || tr("Paste the key from your account with this service.",
            "粘贴你在这个服务上的账户密钥。"), box, keep);
          // r.classList.add：把成员加入去重集合。
          r.classList.add("key-entry");
          // box.addEventListener：注册事件处理器，事件发生时才运行回调。
          // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
          // 按条件 event.key === "Enter" 选择处理路径；不满足时继续后续分支。
          // keep.click：调用click操作。
          box.addEventListener("keydown", (event) => { if (event.key === "Enter") keep.click(); });
          // 按条件 !where 选择处理路径；不满足时继续后续分支。
          // setTimeout：调用设置超时操作。
          // 回调：在调用或事件触发时处理下方逻辑。
          if (!where) setTimeout(() => box.isConnected && box.focus());
          // 返回 r，本次函数调用到此结束。
          return r;
        };
        // editingKey：editing键；此处为 false。
        let editingKey = false;
        // keyCard：键Card；此处为 调用 keyRow 的结果。
        const keyCard = keyRow();
        // keyCard.addEventListener：注册事件处理器，事件发生时才运行回调。
        // 回调：在调用或事件触发时处理下方逻辑。
        // 更新 editingKey；采用 true。
        // checkCard.updateCheck：调用更新检查操作。
        keyCard.addEventListener("input", () => { editingKey = true; checkCard.updateCheck(); });
        // rows.push：按顺序保存新项。
        rows.push(keyCard);
        // the model, from what the service lists; any other ID can still be typed
        // currentModel：当前模型；此处为 p.config.model || ""。
        const currentModel = p.config.model || "";
        // listed：已列出；此处为 connectionChecks.get(p.id)?.models。
        let listed = connectionChecks.get(p.id)?.models;
        // picker：选择器；此处为 调用 select 的结果。
        const picker = select([], "");
        // picker.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
        picker.setAttribute("aria-label", tr("Model", "模型"));
        // fillPicker：填充选择器；此处为 可重复调用的函数，函数体在调用时才执行。
        // 填充选择器：在调用或事件触发时处理下方逻辑。
        const fillPicker = () => {
          // names：名称集合；此处为 有序数组。
          const names = [...new Set([currentModel, ...(p.models || listed || [])].filter(Boolean))];
          // picker.replaceChildren：替换容器内容，避免旧节点残留。
          picker.replaceChildren();
          // option：option；此处为 可重复调用的函数，函数体在调用时才执行。
          // option：在调用或事件触发时处理下方逻辑。 参数：value＝当前待处理的值；label＝用于显示的简短标签。
          // o：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
          // 更新 o.value；采用 value。
          // 更新 o.title；采用 value。
          const option = (value, label) => { const o = el("option", "", label); o.value = value; o.title = value;
            // picker.append：把子节点加入当前容器。
            picker.append(o); };
          // fallback：读取失败或缺失时的备用值；此处为 按 p.default_model 选择候选值。
          const fallback = p.default_model ? nameOf(p.default_model) : "";
          // option：调用option操作。
          option("", fallback ? tr(`Service default (${fallback})`, `服务默认（${fallback}）`)
            : tr("Service default", "服务默认"));
          // names.forEach：调用用于Each操作。
          // 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
          names.forEach((n) => option(n, nameOf(n)));
          // option：调用option操作。
          option("\u0000other", tr("Other model…", "其他模型…"));
          // 更新 picker.value；采用 currentModel。
          picker.value = currentModel;
        };
        // fillPicker：调用填充选择器操作。
        fillPicker();
        // custom：custom；此处为 调用 textBox 的结果。
        const custom = textBox(currentModel, "text", tr("Model ID", "模型 ID"));
        // custom.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
        custom.setAttribute("aria-label", tr("Model ID", "模型 ID"));
        // 更新 custom.hidden；采用 true。
        custom.hidden = true;
        // choose：choose；此处为 可重复调用的函数，函数体在调用时才执行。
        // choose：在调用或事件触发时处理下方逻辑。 参数：model＝模型标识。
        const choose = async (model) => {
          await save(p, { model });
          // 按条件 model && modelsView.pendingDefault === p.id 选择处理路径；不满足时继续后续分支。
          // toast：调用toast操作。
          if (model && modelsView.pendingDefault === p.id) {
            // 更新 modelsView.pendingDefault；采用 null。
            modelsView.pendingDefault = null;
            await post("connection", { id: p.id, operation: "activate" });
            await loadOverview();
            // 按条件 !view.session 选择处理路径；不满足时继续后续分支。
            // 更新 view.models；采用 null。
            // drawModel：调用绘制模型操作。
            if (!view.session) { view.models = null; drawModel(); }
            // 更新 data；采用 等待 request("connections") 完成后的结果。
            data = await request("connections");
            // 按条件 active(body) 选择处理路径；不满足时继续后续分支。
            // draw：调用绘制操作。
            if (active(body)) draw();
            // toast：调用toast操作。
            toast(tr(`New conversations will use ${modelLabel(model)}; another can be chosen here`,
              `新会话将使用 ${modelLabel(model)}，可在这里更换`));
          } else toast(tr("Model saved", "模型已保存"));
        };
        // picker.addEventListener：注册事件处理器，事件发生时才运行回调。
        // 回调：在调用或事件触发时处理下方逻辑。
        picker.addEventListener("change", guard(async () => {
          // 按条件 picker.value === "\u0000other" 选择处理路径；不满足时继续后续分支。
          // 更新 custom.hidden；采用 false。
          // custom.focus：把键盘焦点移到目标控件。
          // 返回 undefined（没有显式提供值），本次函数调用到此结束。
          if (picker.value === "\u0000other") { custom.hidden = false; custom.focus(); return; }
          await choose(picker.value || null);
        }));
        // custom.addEventListener：注册事件处理器，事件发生时才运行回调。
        // 回调：在调用或事件触发时处理下方逻辑。
        custom.addEventListener("change", guard(async () => {
          // 按条件 custom.value.trim() === currentModel 选择处理路径；不满足时继续后续分支。
          // 返回 undefined（没有显式提供值），本次函数调用到此结束。
          if (custom.value.trim() === currentModel) return;
          await choose(custom.value.trim() || null);
        }));
        // modelCard：模型Card；此处为 调用 sub 的结果。
        const modelCard = sub(tr("Model", "模型"), "", picker, custom);
        // modelDetail：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const modelDetail = el("span");
        // modelCard.querySelector(".what").append：把子节点加入当前容器。
        modelCard.querySelector(".what").append(modelDetail);
        // rows.push：按顺序保存新项。
        rows.push(modelCard);
        // Models: the list this connection's pickers offer. Saved names and names the last check found are shown
        // (plus names typed below); ticking only edits a per-connection draft, so nothing is fetched or redrawn.
        // modelsCard：模型Card；此处为 调用 sub 的结果。
        const modelsCard = sub(tr("Model list", "模型列表"), "");
        // modelsCard.classList.add：把成员加入去重集合。
        modelsCard.classList.add("model-list-card");
        // modelStatus：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const modelStatus = el("span", "model-list-status");
        // modelStatus.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
        modelStatus.setAttribute("role", "status");
        // modelsCard.querySelector(".what").append：把子节点加入当前容器。
        modelsCard.querySelector(".what").append(modelStatus);
        // modelFilter：模型筛选；此处为 调用 textBox 的结果。
        const modelFilter = textBox("", "search", tr("Filter models", "筛选模型"));
        // modelFilter.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
        modelFilter.setAttribute("aria-label", tr("Filter models", "筛选模型"));
        // 更新 modelFilter.hidden；采用 true。
        modelFilter.hidden = true;
        // addBox：加入容器；此处为 调用 textBox 的结果。
        const addBox = textBox("", "text", tr("Add model ID", "添加模型 ID"));
        // addBox.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
        addBox.setAttribute("aria-label", tr("Add model ID", "添加模型 ID"));
        // checklist：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const checklist = el("div", "model-checklist");
        // modelListDraft：模型列表Draft；此处为 可重复调用的函数，函数体在调用时才执行。
        // 模型列表Draft：在调用或事件触发时处理下方逻辑。
        const modelListDraft = () => {
          // draft：draft；此处为 调用 modelListDrafts.get 的结果。
          let draft = modelListDrafts.get(p.id);
          // 按条件 !draft 选择处理路径；不满足时继续后续分支。
          if (!draft) {
            // 更新 draft；采用 按字段组织的对象。
            draft = { checked: new Set(p.models || []), added: [] };
            // modelListDrafts.set：更新映射或指定状态。
            modelListDrafts.set(p.id, draft);
          }
          // 返回 draft，本次函数调用到此结束。
          return draft;
        };
        // the candidates in the checklist's own order (default, saved, discovered, typed), independent of the
        // filter: saving and the limit checks use the same order the rows are shown in
        // candidateNames：candidate名称；此处为 可重复调用的函数，函数体在调用时才执行。
        // candidate名称：在调用或事件触发时处理下方逻辑。
        const candidateNames = () => [...new Set([...(currentModel ? [currentModel] : []), ...(p.models || []),
          ...(listed || []), ...(modelListDrafts.get(p.id)?.added || [])])];
        // saveList：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。
        const saveList = button(tr("Save list", "保存列表"), async () => {
          // draft：draft；此处为 调用 modelListDrafts.get 的结果。
          const draft = modelListDrafts.get(p.id);
          // checked：checked；此处为 按 draft 选择候选值。
          const checked = draft ? draft.checked : new Set(p.models || []);
          // names：名称集合；此处为 调用 candidateNames().filter 的结果。
          // 回调：在调用或事件触发时处理下方逻辑。 参数：name＝当前名称。
          const names = candidateNames().filter((name) => name === currentModel || checked.has(name));
          await post("connection", { operation: "models", id: p.id, models: names });
          await loadOverview();
          // 更新 view.models；采用 null。
          view.models = null;              // the composer's next open starts from the new list, not the old one
          // 按条件 !view.session 选择处理路径；不满足时继续后续分支。
          // drawModel：调用绘制模型操作。
          if (!view.session) drawModel();
          // 更新 data；采用 等待 request("connections") 完成后的结果。
          data = await request("connections");
          // modelListDrafts.delete：移除失效条目。
          modelListDrafts.delete(p.id);
          // 按条件 active(body) 选择处理路径；不满足时继续后续分支。
          // draw：调用绘制操作。
          if (active(body)) draw();
          // toast：调用toast操作。
          toast(tr("Model list saved", "模型列表已保存"));
        }, "ink");
        // useService：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。
        const useService = button(tr("Use the service's list", "使用服务列表"), async () => {
          await post("connection", { operation: "models", id: p.id, models: [] });
          await loadOverview();
          // 更新 view.models；采用 null。
          view.models = null;
          // 按条件 !view.session 选择处理路径；不满足时继续后续分支。
          // drawModel：调用绘制模型操作。
          if (!view.session) drawModel();
          // 更新 data；采用 等待 request("connections") 完成后的结果。
          data = await request("connections");
          // modelListDrafts.delete：移除失效条目。
          modelListDrafts.delete(p.id);
          // 按条件 active(body) 选择处理路径；不满足时继续后续分支。
          // draw：调用绘制操作。
          if (active(body)) draw();
          // toast：调用toast操作。
          toast(tr("Saved list removed; pickers ask the service again",
            "已移除保存列表；选择器将重新询问服务"));
        });
        // updateSaveButton：更新保存Button；此处为 可重复调用的函数，函数体在调用时才执行。
        // 更新保存Button：在调用或事件触发时处理下方逻辑。
        const updateSaveButton = () => {
          // draft：draft；此处为 调用 modelListDrafts.get 的结果。
          const draft = modelListDrafts.get(p.id);
          // checked：checked；此处为 按 draft 选择候选值。
          const checked = draft ? draft.checked : new Set(p.models || []);
          // names：名称集合；此处为 调用 candidateNames().filter 的结果。
          // 回调：在调用或事件触发时处理下方逻辑。 参数：name＝当前名称。
          const names = candidateNames().filter((name) => name === currentModel || checked.has(name));
          // reason：状态或错误原因；此处为 文本 ""。
          let reason = "";
          // 按条件 !names.length 选择处理路径；不满足时继续后续分支。
          // 按条件 names.length > 1000 选择处理路径；不满足时继续后续分支。
          // 按条件 names.some((name) => name.length > 1000) 选择处理路径；不满足时继续后续分支。
          // 回调：在调用或事件触发时处理下方逻辑。 参数：name＝当前名称。
          // 按条件 JSON.stringify(names).length > 100000 选择处理路径；不满足时继续后续分支。
          if (!names.length) {
            // 更新 reason；采用 调用 tr 的结果。
            reason = tr("Tick the models to offer — up to 1000.",
              "勾选要提供的模型 —— 最多 1000 个。");
          } else if (names.length > 1000) {
            // 更新 reason；采用 调用 tr 的结果。
            reason = tr(`At most 1000 models; ${names.length} are ticked.`,
              `最多 1000 个模型；已勾选 ${names.length} 个。`);
          } else if (names.some((name) => name.length > 1000)) {
            // 更新 reason；采用 调用 tr 的结果。
            reason = tr("Each model ID is at most 1000 characters.", "每个模型 ID 最多 1000 个字符。");
          } else if (JSON.stringify(names).length > 100000) {
            // 更新 reason；采用 调用 tr 的结果。
            reason = tr("The list is too large to save.", "列表过大，无法保存。");
          }
          // 更新 saveList.disabled；采用 调用 Boolean 的结果。
          saveList.disabled = Boolean(reason);
          // 更新 saveList.title；采用 reason。
          saveList.title = reason;
          // button() re-enables its node after a run, so this must run on every draw, not before a click
          // 更新 useService.disabled；采用 !p.models?.length。
          useService.disabled = !p.models?.length;
          // 更新 useService.title；采用 按 p.models?.length 选择候选值。
          useService.title = p.models?.length ? ""
            : tr("No saved list to remove", "没有可移除的已保存列表");
        };
        // drawModelsList：绘制模型列表；此处为 可重复调用的函数，函数体在调用时才执行。
        // 绘制模型列表：在调用或事件触发时处理下方逻辑。
        const drawModelsList = () => {
          // discovered：discovered；此处为 创建 Set 实例。
          const discovered = new Set(listed || []);
          // saved：保存的状态或已匹配的候选记录；此处为 创建 Set 实例。
          const saved = new Set(p.models || []);
          // draft：draft；此处为 调用 modelListDrafts.get 的结果。
          const draft = modelListDrafts.get(p.id);
          // typed：typed；此处为 按 draft 选择候选值。
          const typed = draft ? [...draft.added] : [];
          // all：全部；此处为 调用 candidateNames 的结果。
          const all = candidateNames();
          // query：查询参数或搜索文本；此处为 调用 modelFilter.value.trim().toLowerCase 的结果。
          const query = modelFilter.value.trim().toLowerCase();
          // a check that finishes while the person ticks must not drop their place
          // focusedName：focused名称；此处为 按 checklist.contains(document.activeElement) 选择候选值。
          const focusedName = checklist.contains(document.activeElement)
            ? document.activeElement.closest(".model-checklist-row")?.querySelector("input")?.dataset.name : null;
          // checklistScroll：checklistScroll；此处为 checklist.scrollTop。
          const checklistScroll = checklist.scrollTop;
          // checklist.replaceChildren：替换容器内容，避免旧节点残留。
          checklist.replaceChildren();
          // 逐项遍历 all.filter((n) => !query || n.toLowerCase().includes(query))；读取成员值。
          // name：当前名称；此处为 undefined（没有显式提供值）。
          // 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
          for (const name of all.filter((n) => !query || n.toLowerCase().includes(query))) {
            // row：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
            const row = el("label", "model-checklist-row");
            // box：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
            const box = el("input");
            // 更新 box.type；采用 文本 "checkbox"。
            box.type = "checkbox";
            // 更新 box.dataset.name；采用 name。
            box.dataset.name = name;
            // isDefault：判断是否默认；此处为 name === currentModel。
            const isDefault = name === currentModel;
            // 更新 box.checked；采用 isDefault || (draft ? draft.checked.has(name) : saved.has(name))。
            box.checked = isDefault || (draft ? draft.checked.has(name) : saved.has(name));
            // 更新 box.disabled；采用 isDefault。
            box.disabled = isDefault;    // the composer shows the in-use model only when the list has it
            // box.addEventListener：注册事件处理器，事件发生时才运行回调。
            // 回调：在调用或事件触发时处理下方逻辑。
            box.addEventListener("change", () => {
              // d：当前目录或记录；此处为 调用 modelListDraft 的结果。
              const d = modelListDraft();
              // 按条件 box.checked 选择处理路径；不满足时继续后续分支。
              // d.checked.add：把成员加入去重集合。
              // d.checked.delete：移除失效条目。
              if (box.checked) d.checked.add(name); else d.checked.delete(name);
              // updateSaveButton：调用更新保存Button操作。
              updateSaveButton();
            });
            // row.append：把子节点加入当前容器。
            row.append(box, el("span", "model-checklist-name", name));
            // 按条件 saved.has(name) 选择处理路径；不满足时继续后续分支。
            // row.append：把子节点加入当前容器。
            if (saved.has(name)) row.append(el("span", "model-checklist-mark", tr("saved", "已保存")));
            // 按条件 listed && !discovered.has(name) && !typed.includes(name) 选择处理路径；不满足时继续后续分支。
            if (listed && !discovered.has(name) && !typed.includes(name)) {
              // row.append：把子节点加入当前容器。
              row.append(el("span", "model-checklist-mark", tr("not listed by the service", "服务未列出")));
            }
            // checklist.append：把子节点加入当前容器。
            checklist.append(row);
          }
          // 按条件 focusedName 选择处理路径；不满足时继续后续分支。
          if (focusedName) {
            // 回调：在调用或事件触发时处理下方逻辑。 参数：b＝第二个操作数或当前对象。
            [...checklist.querySelectorAll(".model-checklist-row input")]
              .find((b) => b.dataset.name === focusedName)?.focus();
            // 更新 checklist.scrollTop；采用 checklistScroll。
            checklist.scrollTop = checklistScroll;
          }
          // 更新 modelFilter.hidden；采用 all.length <= 10。
          modelFilter.hidden = all.length <= 10;
          // 更新 modelStatus.textContent；采用 按 saved.size 选择候选值。
          modelStatus.textContent = saved.size
            ? tr(`Saved list: ${saved.size} models — pickers use it without asking the service`,
              `已保存列表：${saved.size} 个模型 —— 选择器无需询问服务即可使用`)
            : tr("No saved list — pickers ask the service", "没有已保存列表 —— 选择器会询问服务");
          // updateSaveButton：调用更新保存Button操作。
          updateSaveButton();
        };
        // addName：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。
        const addName = button(tr("Add", "添加"), () => {
          // name：当前名称；此处为 调用 addBox.value.trim 的结果。
          const name = addBox.value.trim();
          // 按条件 !name 选择处理路径；不满足时继续后续分支。
          // 返回 undefined（没有显式提供值），本次函数调用到此结束。
          if (!name) return;
          // draft：draft；此处为 调用 modelListDraft 的结果。
          const draft = modelListDraft();
          // 按条件 !draft.added.includes(name) 选择处理路径；不满足时继续后续分支。
          // draft.added.push：按顺序保存新项。
          // draft.checked.add：把成员加入去重集合。
          if (!draft.added.includes(name)) { draft.added.push(name); draft.checked.add(name); }
          // 更新 addBox.value；采用 文本 ""。
          addBox.value = "";
          // drawModelsList：调用绘制模型列表操作。
          drawModelsList();
        });
        // modelFilter.addEventListener：注册事件处理器，事件发生时才运行回调。
        modelFilter.addEventListener("input", drawModelsList);
        // addBox.addEventListener：注册事件处理器，事件发生时才运行回调。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
        addBox.addEventListener("keydown", (event) => {
          // 按条件 event.key === "Enter" 选择处理路径；不满足时继续后续分支。
          // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
          // addName.click：调用click操作。
          if (event.key === "Enter") { event.preventDefault(); addName.click(); }
        });
        // modelTools：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const modelTools = el("div", "model-list-tools");
        // modelTools.append：把子节点加入当前容器。
        modelTools.append(modelFilter, addBox, addName, saveList, useService);
        // modelsCard.append：把子节点加入当前容器。
        modelsCard.append(modelTools, checklist);
        // drawModelsList：调用绘制模型列表操作。
        drawModelsList();
        // updateModels：更新模型；此处为 可重复调用的函数，函数体在调用时才执行。
        // 更新模型：在调用或事件触发时处理下方逻辑。 参数：check＝检查。
        const updateModels = (check) => {
          // 更新 listed；采用 check?.models。
          listed = check?.models;
          // selected：已选；此处为 picker.value。
          const selected = picker.value;
          // fillPicker：调用填充选择器操作。
          fillPicker();
          // 按条件 [...picker.options].some((o) => o.value === selected) 选择处理路径；不满足时继续后续分支。
          // 回调：在调用或事件触发时处理下方逻辑。 参数：o＝当前对象。
          // 更新 picker.value；采用 selected。
          if ([...picker.options].some((o) => o.value === selected)) picker.value = selected;
          // offered：当前服务或界面允许选择的候选值；此处为 按 p.models?.length 选择候选值。
          const offered = p.models?.length ? p.models : listed;
          // detail：详细信息；此处为 按 modelsView.pendingDefault === p.id && !offered?.length 选择候选值。
          const detail = modelsView.pendingDefault === p.id && !offered?.length
            ? tr("Choose a model to start using this connection.", "选择一个模型后即可开始使用这个连接。")
            : check?.pending ? tr("Loading the models this service offers…", "正在读取这个服务提供的模型…")
              : !offered?.length
                ? tr("Choose Other model to type a model ID.", "可选“其他模型…”手动填写模型 ID。")
                : tr("Pick one, or choose Other model to type one.", "选择一个，或选“其他模型…”手动填写。");
          // 更新 modelDetail.textContent；采用 detail。
          modelDetail.textContent = detail;
          // 按条件 offered?.length && modelsView.pendingDefault === p.id && !p.config.model && selecte 选择处理路径；不满足时继续后
          // 续分支。
          if (offered?.length && modelsView.pendingDefault === p.id && !p.config.model && selected !== "\u0000other") {
            // guard(() => choose(offered[0]))：调用辅助操作。
            // 回调：在调用或事件触发时处理下方逻辑。
            guard(() => choose(offered[0]))();
          }
          // 按条件 !check?.pending 选择处理路径；不满足时继续后续分支。
          // drawModelsList：调用绘制模型列表操作。
          if (!check?.pending) drawModelsList();   // a pending re-check must not rebuild under a ticking finger
        };
        // checkCard：检查Card；此处为 调用 connectionCheckCard 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。
        const checkCard = connectionCheckCard(p.id, sid, () => !editingKey, updateModels);
        // checkCard.classList.add：把成员加入去重集合。
        checkCard.classList.add("conn-sub");
        // rows.push：按顺序保存新项。
        rows.push(checkCard);
        // rows.push：按顺序保存新项。
        rows.push(modelsCard);
        // 按条件 p.credential?.ready && !connectionChecks.has(p.id) 选择处理路径；不满足时继续后续分支。
        // checkConnection：调用检查连接操作。
        if (p.credential?.ready && !connectionChecks.has(p.id)) checkConnection(p.id, sid);
        // effort in three steps, with the model's own default first
        // efforts：推理强度；此处为 有序数组。
        const efforts = [["", tr("Default", "默认")], ["low", tr("Low", "低")], ["medium", tr("Medium", "中")],
          ["high", tr("High", "高")]];
        // effortNow：推理强度当前时刻；此处为 p.config.reasoning_effort || ""。
        const effortNow = p.config.reasoning_effort || "";
        // 按条件 effortNow && !efforts.some(([v]) => v === effortNow) 选择处理路径；不满足时继续后续分支。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：v＝遍历时对应的值。
        // efforts.push：按顺序保存新项。
        if (effortNow && !efforts.some(([v]) => v === effortNow)) efforts.push([effortNow, effortNow]);
        // rows.push：按顺序保存新项。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：v＝遍历时对应的值。
        rows.push(sub(tr("Thinking", "思考强度"), tr("How hard the model thinks before it answers.",
          "模型回答前思考的深度。"), seg(efforts, effortNow, guard(async (v) => {
          await save(p, { reasoning_effort: v || null });
          // toast：调用toast操作。
          toast(tr("Saved", "已保存"));
        }))));
        // more：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const more = el("div", "card conn-sub conn-links");
        // advanced：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。
        // panels.models：调用模型操作。
        const advanced = button(tr("Advanced settings", "高级设置"), () => {
          // 更新 modelsView.advanced；采用 p.id。
          modelsView.advanced = p.id; panels.models(body, sid, options);
        }, "quiet-btn");
        // more.append：把子节点加入当前容器。
        more.append(advanced);
        // 按条件 !isDefault 选择处理路径；不满足时继续后续分支。
        if (!isDefault) {
          // more.append：把子节点加入当前容器。
          // 回调：在调用或事件触发时处理下方逻辑。
          more.append(button(tr("Delete connection", "删除连接"), async () => {
            // 按条件 !await danger(tr("Delete connection?", "删除连接？"), tr( "Only this saved connection is 选择处理路径；不满足时继
            // 续后续分支。
            // 返回 undefined（没有显式提供值），本次函数调用到此结束。
            if (!await danger(tr("Delete connection?", "删除连接？"), tr(
              "Only this saved connection is removed. Existing conversations and saved keys are kept.",
              "仅删除此连接配置；已有会话和已保存的密钥会保留。"), tr("Delete connection", "删除连接"))) return;
            await post("connection", { operation: "delete", id: p.id, confirm: true });
            // 更新 data；采用 等待 request("connections") 完成后的结果。
            data = await request("connections");
            // 按条件 active(body) 选择处理路径；不满足时继续后续分支。
            // draw：调用绘制操作。
            if (active(body)) draw();
          }, "quiet-btn danger"));
        }
        // rows.push：按顺序保存新项。
        rows.push(more);
        // 返回 rows，本次函数调用到此结束。
        return rows;
      };
      // adding a connection: the service first, then how to reach it
      // adding：adding；此处为 可重复调用的函数，函数体在调用时才执行。
      // adding：在调用或事件触发时处理下方逻辑。
      const adding = () => {
        // nodes：nodes；此处为 空数组。
        const nodes = [];
        // cancel：取消；此处为 按 data.items.length 选择候选值。
        // 回调：在调用或事件触发时处理下方逻辑。
        // 更新 modelsView.adding；采用 null。
        // draw：调用绘制操作。
        const cancel = data.items.length ? button(tr("Cancel", "取消"), () => { modelsView.adding = null; draw(); },
          "quiet-btn") : null;
        // 按条件 modelsView.adding === "pick" 选择处理路径；不满足时继续后续分支。
        if (modelsView.adding === "pick") {
          // nodes.push：按顺序保存新项。
          nodes.push(heading(tr("Add a connection", "添加连接"), ...(cancel ? [cancel] : [])),
            text(tr("Choose the service you have an account with.", "选择你有账户的服务。")));
          // grid：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
          const grid = el("div", "service-grid");
          // 逐项遍历 ordered；读取成员值。
          // preset：预设；此处为 undefined（没有显式提供值）。
          for (const preset of ordered) {
            // tile：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
            const tile = el("button", "service-tile");
            // 更新 tile.type；采用 文本 "button"。
            tile.type = "button";
            // 更新 tile.dataset.service；采用 preset.id。
            tile.dataset.service = preset.id;
            // hint：用户提示；此处为 按 preset.id === "copilot" 选择候选值。
            const hint = preset.id === "copilot" ? tr("Your Copilot subscription, official SDK", "Copilot 订阅，官方 SDK")
              : preset.id === "chatgpt" ? tr("Your ChatGPT plan, no key", "用 ChatGPT 订阅，无需密钥")
              : ["ollama", "lmstudio"].includes(preset.id) ? tr("Runs on this computer", "在本机运行")
                : preset.id === "custom" ? tr("Any compatible endpoint", "任意兼容接口")
                  : preset.config.auth === "google" ? tr("Google Cloud sign-in, no key", "Google Cloud 登录，无需密钥")
                    : tr("API key", "API 密钥");
            // words：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
            const words = el("span", "words");
            // words.append：把子节点加入当前容器。
            words.append(el("b", "", preset.id === "chatgpt" ? "ChatGPT" : preset.name.replace(/ \(local\)$/, "")),
              el("span", "", hint));
            // tile.append：把子节点加入当前容器。
            tile.append(preset.id === "custom" ? brandTile([], preset.name.slice(0, 1))
              : serviceTile(preset.id, preset.name.slice(0, 1)), words);
            // tile.addEventListener：注册事件处理器，事件发生时才运行回调。
            // 回调：在调用或事件触发时处理下方逻辑。
            // 更新 modelsView.adding；采用 preset.id。
            // draw：调用绘制操作。
            tile.addEventListener("click", () => { modelsView.adding = preset.id; draw(); });
            // grid.append：把子节点加入当前容器。
            grid.append(tile);
          }
          // nodes.push：按顺序保存新项。
          nodes.push(grid);
          // 返回 nodes，本次函数调用到此结束。
          return nodes;
        }
        // preset：预设；此处为 调用 data.presets.find 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
        const preset = data.presets.find((p) => p.id === modelsView.adding);
        // back：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。
        // 更新 modelsView.adding；采用 文本 "pick"。
        // draw：调用绘制操作。
        const back = button(tr("Other services", "选择其他服务"), () => { modelsView.adding = "pick"; draw(); },
          "quiet-btn back-link");
        // back.prepend：调用prepend操作。
        back.prepend(icon("back"));
        // name：当前名称；此处为 按 preset.id === "chatgpt" 选择候选值。
        const name = preset.id === "chatgpt" ? "ChatGPT" : preset.id === "custom" ? "" : preset.name;
        // nodes.push：按顺序保存新项。
        nodes.push(back, heading(tr(`Connect ${name || "a compatible service"}`,
          `连接 ${name || "兼容服务"}`), ...(cancel ? [cancel] : [])));
        // rows：屏幕行数或展示行集合；此处为 空数组。
        const rows = [];
        // config：配置对象；此处为 按字段组织的对象。
        const config = { ...preset.config };
        // fieldsOf：字段所属；此处为 按字段组织的对象。
        const fieldsOf = {};
        // named：命名项；此处为 调用 textBox 的结果。
        const named = textBox(name, "text", tr("e.g. Work gateway", "例如：工作网关"));
        // named.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
        named.setAttribute("aria-label", tr("Name", "名称"));
        // 按条件 preset.id === "custom" 选择处理路径；不满足时继续后续分支。
        // 按条件 config.auth === "none" 选择处理路径；不满足时继续后续分支。
        if (preset.id === "custom") {
          // rows.push：按顺序保存新项。
          rows.push(card(tr("Name", "名称"), tr("How it is listed here.", "在列表中显示的名称。"), named));
          // 更新 fieldsOf.api_base；采用 调用 textBox 的结果。
          fieldsOf.api_base = textBox("", "url", "https://…/v1");
          // fieldsOf.api_base.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
          fieldsOf.api_base.setAttribute("aria-label", tr("Address", "地址"));
          // rows.push：按顺序保存新项。
          rows.push(card(tr("Address", "地址"), tr("The service's API address, usually ending in /v1.",
            "服务的 API 地址，通常以 /v1 结尾。"), fieldsOf.api_base));
          // speaks：speaks；此处为 调用 seg 的结果。
          // 回调：在调用或事件触发时处理下方逻辑。 参数：v＝遍历时对应的值。
          const speaks = seg([["openai-chat", tr("OpenAI compatible", "OpenAI 兼容")], ["anthropic", "Anthropic"]],
            config.provider, (v) => {
              // 更新 config.provider；采用 v。
              config.provider = v;
              // speaks.querySelectorAll("button").forEach：调用用于Each操作。
              // 回调：在调用或事件触发时处理下方逻辑。 参数：b＝第二个操作数或当前对象。
              speaks.querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.value === v));
            });
          // speaks.querySelectorAll("button").forEach：调用用于Each操作。
          // 回调：在调用或事件触发时处理下方逻辑。 参数：b＝第二个操作数或当前对象；i＝当前遍历位置。
          // 更新 b.dataset.value；采用 ["openai-chat", "anthropic"][i]。
          speaks.querySelectorAll("button").forEach((b, i) => { b.dataset.value = ["openai-chat", "anthropic"][i]; });
          // rows.push：按顺序保存新项。
          rows.push(card(tr("Speaks", "接口类型"), "", speaks));
        } else if (config.auth === "none") {
          // 更新 fieldsOf.api_base；采用 调用 textBox 的结果。
          fieldsOf.api_base = textBox(config.api_base || "", "url", "http://localhost…");
          // fieldsOf.api_base.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
          fieldsOf.api_base.setAttribute("aria-label", tr("Address", "地址"));
          // rows.push：按顺序保存新项。
          rows.push(card(tr("Address", "地址"), tr("Where it runs on this computer.", "它在本机运行的地址。"),
            fieldsOf.api_base));
        }
        // what a service's address leaves open (Amazon Bedrock's region, an Azure resource), and the name Azure
        // calls a model by: asked here and filled in when the connection is added
        // placeNames：位置名称；此处为 按字段组织的对象。
        const placeNames = { region: [tr("Region", "区域"), tr("Where your account's models are enabled, like us-east-1.",
          "账户中模型已启用的区域，例如 us-east-1。")], resource: [tr("Resource", "资源名"),
          tr("Your resource's name, as it appears in its endpoint address.", "资源名称，即端点地址中的那一段。")],
          project: [tr("Project", "项目"), tr("Your Google Cloud project's ID, as `gcloud config get project` shows it.",
            "Google Cloud 项目 ID，即 `gcloud config get project` 显示的值。")] };
        // places：部署参数；此处为 调用 Object.entries(preset.places || {}).map 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：place＝位置；spec＝协议配置。
        const places = Object.entries(preset.places || {}).map(([place, spec]) => {
          // title：界面标题；此处为 placeNames[place] || [place, ""]。 hint：用户提示；此处为 placeNames[place] || [place, ""]。
          const [title, hint] = placeNames[place] || [place, ""];
          // box：容器；此处为 调用 textBox 的结果。
          const box = textBox(spec.value || "", "text", { region: "us-east-1", project: "my-project" }[place]
            || "my-resource");
          // box.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
          box.setAttribute("aria-label", title);
          // rows.push：按顺序保存新项。
          rows.push(card(title, hint, box));
          // 返回 按字段组织的对象，本次函数调用到此结束。
          return { place, spec, title, box };
        });
        // deployment：部署；此处为 按 preset.deployment 选择候选值。
        const deployment = preset.deployment ? textBox(config.model || "", "text", config.model || "") : null;
        // 按条件 deployment 选择处理路径；不满足时继续后续分支。
        if (deployment) {
          // deployment.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
          deployment.setAttribute("aria-label", tr("Deployment", "部署名"));
          // rows.push：按顺序保存新项。
          rows.push(card(tr("Deployment", "部署名"), tr("The name the model was given when it was deployed.",
            "部署模型时为它起的名称。"), deployment));
        }
        // key：查找键；此处为 调用 textBox 的结果。
        const key = textBox("", "password", tr("Paste your API key", "粘贴 API 密钥"));
        // 更新 key.autocomplete；采用 文本 "new-password"。
        key.autocomplete = "new-password";
        // key.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
        key.setAttribute("aria-label", "API key");
        // 按条件 config.auth === "api_key" 选择处理路径；不满足时继续后续分支。
        if (config.auth === "api_key") {
          // known：已经掌握的映射或集合；此处为 调用 data.items.find 的结果。
          // 回调：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
          const known = data.items.find((p) => p.config.api_key_env && p.config.api_key_env === config.api_key_env
            && p.credential?.ready);
          // rows.push：按顺序保存新项。
          rows.push(card(tr("API key", "API 密钥"), known ? tr("Already on this computer; leave empty to use it.",
            "本机已有这个服务的密钥，留空即可使用。") : tr(`From your ${name || "service"} account.`,
            `在你的 ${name || "服务"} 账户中获取。`), key));
        }
        // Vertex AI: no key; requests are signed with the Google Cloud sign-in Google's own tools keep
        // 按条件 config.auth === "google" 选择处理路径；不满足时继续后续分支。
        // rows.push：按顺序保存新项。
        if (config.auth === "google") rows.push(card(tr("Google Cloud sign-in", "Google Cloud 登录"),
          preset.signin || tr("Found on this computer; requests are signed with it.", "已在本机找到，请求将用它签名。")));
        // asDefault：as默认；此处为 true。
        let asDefault = true;
        // rows.push：按顺序保存新项。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：on＝响应。
        // 更新 asDefault；采用 on。
        rows.push(card(tr("Use for new conversations", "用于新会话"), "", toggle(true, (on) => { asDefault = on; },
          tr("Use for new conversations", "用于新会话"))));
        // nodes.push：按顺序保存新项。
        nodes.push(...rows);
        // unique：unique；此处为 可重复调用的函数，函数体在调用时才执行。
        // unique：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
        const unique = (n) => {
          // taken：已占用项；此处为 创建 Set 实例。
          // 回调：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
          const taken = new Set(data.items.map((p) => p.name));
          // 按条件 !taken.has(n) 选择处理路径；不满足时继续后续分支。
          // 返回 n，本次函数调用到此结束。
          if (!taken.has(n)) return n;
          // 按初始化、条件、递增顺序循环：undefined；逐次推进到边界。
          // i：当前遍历位置；此处为 2。
          // 按条件 !taken.has(`${n} ${i}`) 选择处理路径；不满足时继续后续分支。
          // 返回 按变量插值得到的文本，本次函数调用到此结束。
          for (let i = 2; ; i++) if (!taken.has(`${n} ${i}`)) return `${n} ${i}`;
        };
        // create：创建；此处为 可重复调用的函数，函数体在调用时才执行。
        // 创建：在调用或事件触发时处理下方逻辑。
        const create = async () => {
          // 逐项遍历 Object.entries(fieldsOf)；读取成员值。
          // k：遍历时的键或位置；此处为 undefined（没有显式提供值）。 node：当前 DOM 节点；此处为 undefined（没有显式提供值）。
          // 更新 config[k]；采用 node.value.trim() || config[k] || null。
          for (const [k, node] of Object.entries(fieldsOf)) config[k] = node.value.trim() || config[k] || null;
          // 按条件 places.length 选择处理路径；不满足时继续后续分支。
          if (places.length) {
            // address：地址；此处为 preset.address。
            let address = preset.address;
            // 逐项遍历 places；读取成员值。
            // place：位置；此处为 undefined（没有显式提供值）。 spec：协议配置；此处为 undefined（没有显式提供值）。 title：界面标题；此处为 undefined（没有显式提供值）
            // 。 box：容器；此处为 undefined（没有显式提供值）。
            for (const { place, spec, title, box } of places) {
              // value：当前待处理的值；此处为 调用 box.value.trim 的结果。
              const value = box.value.trim();
              // 按条件 !new RegExp(`^(?:${spec.pattern})$`).test(value) 选择处理路径；不满足时继续后续分支。
              // 抛出 new Error(tr(`Enter ${spec.what}.`, `请填写有效的${title}。`))，交给调用方的错误路径处理。
              if (!new RegExp(`^(?:${spec.pattern})$`).test(value)) throw new Error(tr(`Enter ${spec.what}.`,
                `请填写有效的${title}。`));
              // 更新 address；采用 调用 address.replace 的结果。
              address = address.replace(`{${place}}`, value);
            }
            // 更新 config.api_base；采用 address。
            config.api_base = address;
          }
          // 按条件 deployment 选择处理路径；不满足时继续后续分支。
          if (deployment) {
            // 按条件 !deployment.value.trim() 选择处理路径；不满足时继续后续分支。
            // 抛出 new Error(tr("Enter the deployment's name.", "请填写部署名。"))，交给调用方的错误路径处理。
            if (!deployment.value.trim()) throw new Error(tr("Enter the deployment's name.", "请填写部署名。"));
            // 更新 config.model；采用 调用 deployment.value.trim 的结果。
            config.model = deployment.value.trim();
          }
          // 按条件 preset.id === "custom" && !config.api_base 选择处理路径；不满足时继续后续分支。
          // 抛出 new Error(tr("Enter the service's address.", "请填写服务地址。"))，交给调用方的错误路径处理。
          if (preset.id === "custom" && !config.api_base) throw new Error(tr("Enter the service's address.",
            "请填写服务地址。"));
          // 按条件 preset.id === "custom" 选择处理路径；不满足时继续后续分支。
          // 更新 config.auth；采用 按 key.value.trim() 选择候选值。
          if (preset.id === "custom") config.auth = key.value.trim() ? "api_key" : "none";
          // a connection to this service that never worked (a new install's own) is finished, not doubled
          // unfinished：unfinished；此处为 preset.id !== "custom" && data.items.find((p) => serviceOf(p)?.id === preset
          // .id && 。
          // 回调：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
          const unfinished = preset.id !== "custom" && data.items.find((p) => serviceOf(p)?.id === preset.id
            && !p.credential?.ready);
          // a local server or a custom endpoint has no model anyone could name in advance: it is saved first, and
          // made the default once a model is chosen from what it lists
          // later：稍后；此处为 asDefault && !config.model && ["ollama", "lmstudio", "custom"].includes(preset.id)。
          const later = asDefault && !config.model && ["ollama", "lmstudio", "custom"].includes(preset.id);
          // result：处理结果；此处为 等待 post("connection", unfinished ? { id: unfinished.id, name: unfinished.name, config:
          //  完成后的结果。
          const result = await post("connection", unfinished
            ? { id: unfinished.id, name: unfinished.name, config: { ...unfinished.config, ...config },
              key: key.value.trim() || null, default: asDefault && !later }
            : { name: unique(named.value.trim() || name || "Custom"), config, key: key.value.trim() || null,
              default: asDefault && !later });
          // 按条件 later 选择处理路径；不满足时继续后续分支。
          // 更新 modelsView.pendingDefault；采用 result?.id。
          if (later) modelsView.pendingDefault = result?.id;
          await loadOverview();
          // 按条件 !view.session 选择处理路径；不满足时继续后续分支。
          // 更新 view.models；采用 null。
          // drawModel：调用绘制模型操作。
          if (!view.session) { view.models = null; drawModel(); }
          // 更新 data；采用 等待 request("connections") 完成后的结果。
          data = await request("connections");
          // 更新 modelsView.adding；采用 null。
          modelsView.adding = null;
          // 更新 modelsView.open；采用 result?.id || null。
          modelsView.open = result?.id || null;
          // 按条件 active(body) 选择处理路径；不满足时继续后续分支。
          // draw：调用绘制操作。
          if (active(body)) draw();
          // toast：调用toast操作。
          toast(tr("Connection added", "连接已添加"));
        };
        // 按条件 preset.id === "copilot" 选择处理路径；不满足时继续后续分支。
        // 按条件 preset.id === "chatgpt" 选择处理路径；不满足时继续后续分支。
        // nodes.push：按顺序保存新项。
        if (preset.id === "copilot") {
          // ready：是否已就绪；此处为 调用 data.items.some 的结果。
          // 回调：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
          const ready = data.items.some((p) => p.config.provider === "copilot" && p.credential?.ready);
          // nodes.push：按顺序保存新项。
          nodes.push(actions(tr("Authorize with a GitHub device code. Requires freehand-ai[copilot].",
            "通过 GitHub 设备码授权。需要安装 freehand-ai[copilot]。"),
          button(ready ? tr("Add", "添加") : tr("Sign in with GitHub", "使用 GitHub 登录"),
            // 回调：在调用或事件触发时处理下方逻辑。
            () => ready ? create() : signIn(create, "copilot"), "ink")));
        } else if (preset.id === "chatgpt") {
          // ready：是否已就绪；此处为 调用 data.items.some 的结果。
          // 回调：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
          const ready = data.items.some((p) => serviceOf(p)?.id === "chatgpt" && p.credential?.ready);
          // nodes.push：按顺序保存新项。
          nodes.push(actions(tr("Opens ChatGPT in your browser to sign in.", "将在浏览器中打开 ChatGPT 登录。"),
            button(ready ? tr("Add", "添加") : tr("Sign in with ChatGPT", "使用 ChatGPT 登录"),
              // 回调：在调用或事件触发时处理下方逻辑。
              () => ready ? create() : signIn(create), "ink")));
        } else nodes.push(actions("", button(tr("Add connection", "添加连接"), create, "ink")));
        // 返回 nodes，本次函数调用到此结束。
        return nodes;
      };
      // SDK startup can take time on first use; keep polling until the device code is ready.
      // signIn：sign内部；此处为 可重复调用的函数，函数体在调用时才执行。
      // sign内部：在调用或事件触发时处理下方逻辑。 参数：then＝then；service＝服务；agreed＝agreed。
      const signIn = async (then, service = "chatgpt", agreed = false) => {
        // signin：signin；此处为 等待 api("/api/login", agreed ? { service, allow_plaintext: true } : { service }) 完成后的结果
        // 。
        let { signin } = await api("/api/login", agreed ? { service, allow_plaintext: true } : { service });
        // 按条件 signin?.consent 选择处理路径；不满足时继续后续分支。
        if (signin?.consent) {
          // Copilot's runtime runs with its keychain off: the person agrees to a credential file before any device
          // code is issued, instead of authorizing on GitHub and being refused afterwards.
          // ask：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
          const ask = el("div", "card signin-consent", tr("Freehand runs the official Copilot runtime with its "
            + "system keychain turned off, so your GitHub sign-in is kept in a file under "
            + `${signin.consent} instead of the keychain.`,
            "Freehand 运行官方 Copilot 运行时时关闭了系统钥匙串，因此你的 GitHub 登录信息会保存在 "
            + `${signin.consent} 下的文件中，而不是钥匙串里。`));
          // ask.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
          ask.setAttribute("role", "group");
          // ask.append：把子节点加入当前容器。
          // 回调：在调用或事件触发时处理下方逻辑。
          ask.append(actions("", button(tr("Cancel", "取消"), () => ask.remove()),
            // 回调：在调用或事件触发时处理下方逻辑。
            // ask.remove：调用移除操作。
            // 返回 调用 signIn 的结果，本次函数调用到此结束。
            button(tr("Continue", "继续"), () => { ask.remove(); return signIn(then, service, true); }, "ink")));
          body.querySelector(".signin-consent")?.remove();
          // body.prepend：调用prepend操作。
          body.prepend(ask);
          // 返回 undefined（没有显式提供值），本次函数调用到此结束。
          return;
        }
        // opened：opened；此处为 false。
        let opened = false;
        // notice：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const notice = el("div", "card", tr("Starting sign-in…", "正在启动登录…"));
        // notice.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
        notice.setAttribute("role", "status");
        // body.prepend：调用prepend操作。
        body.prepend(notice);
        // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
        // notice.remove：调用移除操作。
        try {
          // 按初始化、条件、递增顺序循环：i < 400 && active(body)；逐次推进到边界。
          // i：当前遍历位置；此处为 0。
          for (let i = 0; i < 400 && active(body); i++) {
            // 按条件 signin?.error 选择处理路径；不满足时继续后续分支。
            // 抛出 new Error(signin.error)，交给调用方的错误路径处理。
            if (signin?.error) throw new Error(signin.error);
            // 按条件 signin?.url && !opened 选择处理路径；不满足时继续后续分支。
            // 更新 link.target；采用 文本 "_blank"。
            // 更新 link.rel；采用 文本 "noopener noreferrer"。
            if (signin?.url && !opened) {
              // 更新 opened；采用 true。
              opened = true;
              // window.open：调用打开操作。
              window.open(signin.url, "_blank", "noopener");
              // link：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
              const link = el("a", "", tr("Open sign-in page", "打开登录页面"));
              // 更新 link.href；采用 signin.url。
              link.href = signin.url; link.target = "_blank"; link.rel = "noopener noreferrer";
              // notice.replaceChildren：替换容器内容，避免旧节点残留。
              notice.replaceChildren(text(signin.code
                ? tr(`Enter code ${signin.code} on GitHub.`, `在 GitHub 上输入设备码 ${signin.code}。`)
                : tr("Finish signing in in your browser.", "请在浏览器中完成登录。")), link);
            }
            // 按条件 signin?.done 选择处理路径；不满足时继续后续分支。
            // 返回 undefined（没有显式提供值），本次函数调用到此结束。
            if (signin?.done) { await then(); return; }
            // 回调：在调用或事件触发时处理下方逻辑。 参数：r＝当前记录或红色通道。
            await new Promise((r) => setTimeout(r, 1500));
            // next：下一项；此处为 等待 api(withCwd("/api/settings")).catch(() => null) 完成后的结果。
            // 回调：在调用或事件触发时处理下方逻辑。
            const next = await api(withCwd("/api/settings")).catch(() => null);
            // 按条件 next?.signin 选择处理路径；不满足时继续后续分支。
            // 更新 signin；采用 next.signin。
            if (next?.signin) signin = next.signin;
          }
          // 按条件 active(body) 选择处理路径；不满足时继续后续分支。
          // 抛出 new Error(tr("Sign-in timed out. Try again.", "登录超时，请重试。"))，交给调用方的错误路径处理。
          if (active(body)) throw new Error(tr("Sign-in timed out. Try again.", "登录超时，请重试。"));
        } finally { notice.remove(); }
      };
      // draw：调用绘制操作。
      draw();
    },
    // how commands and requests behave, whatever the model: folded at the foot of General
    // 额度：在调用或事件触发时处理下方逻辑。 参数：body＝请求、响应或文档正文。
    async limits(body) {
      // data：本次读写的数据；此处为 等待 request("advanced") 完成后的结果。
      const data = await request("advanced");
      // 按条件 !active(body) 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!active(body)) return;
      // values：当前页面持有的存储值副本；此处为 data.values。 nodes：nodes；此处为 按字段组织的对象。
      const values = data.values, nodes = {};
      // defaults：默认值；此处为 按字段组织的对象。
      const defaults = { request_max_retries: 4, stream_max_retries: 5, stream_idle_timeout_ms: 300000 };
      // number：编号；此处为 可重复调用的函数，函数体在调用时才执行。
      // 编号：在调用或事件触发时处理下方逻辑。 参数：key＝查找键；title＝界面标题；detail＝详细信息；word＝当前单词。
      const number = (key, title, detail, word = "") => {
        // node：当前 DOM 节点；此处为 调用 textBox 的结果。
        const node = textBox(values[key] ?? defaults[key] ?? "", "number", "");
        // node.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
        node.setAttribute("aria-label", title);
        // 更新 nodes[key]；采用 node。
        nodes[key] = node;
        // 返回 调用 card 的结果，本次函数调用到此结束。
        return card(title, detail, word ? unit(node, word) : node);
      };
      // network：network；此处为 values.unbounded_connection_retries ?? true。
      let network = values.unbounded_connection_retries ?? true;
      // policy：策略；此处为 调用 field 的结果。
      const policy = field(tr("Shell environment policy", "Shell 环境策略"), values.shell_environment_policy
        ? JSON.stringify(values.shell_environment_policy, null, 2) : "", "textarea");
      // policy.input.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      policy.input.setAttribute("aria-label", tr("Shell environment policy", "Shell 环境策略"));
      // policy.wrap.querySelector("span").append：把子节点加入当前容器。
      policy.wrap.querySelector("span").append(el("small", "", tr("Which variables commands see (JSON)",
        "命令可以读取哪些环境变量（JSON）")));
      // save：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
      // 回调：在调用或事件触发时处理下方逻辑。
      const save = button(tr("Save", "保存"), async () => {
        // next：下一项；此处为 按字段组织的对象。
        const next = { unbounded_connection_retries: network };
        // 逐项遍历 Object.entries(nodes)；读取成员值。
        // key：查找键；此处为 undefined（没有显式提供值）。 node：当前 DOM 节点；此处为 undefined（没有显式提供值）。
        // 更新 next[key]；采用 按 node.value.trim() 选择候选值。
        for (const [key, node] of Object.entries(nodes)) next[key] = node.value.trim() ? Number(node.value) : null;
        // typed：typed；此处为 调用 policy.input.value.trim 的结果。
        const typed = policy.input.value.trim();
        // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
        // 更新 next.shell_environment_policy；采用 按 typed 选择候选值。
        try { next.shell_environment_policy = typed ? JSON.parse(typed) : null; }
        // 抛出 new Error(tr("The shell environment policy must be JSON.", "Shell 环境策略必须是 JSON。"))，交给调用方的错误路径处理。
        catch { throw new Error(tr("The shell environment policy must be JSON.", "Shell 环境策略必须是 JSON。")); }
        await post("advanced", { values: next });
        // toast：调用toast操作。
        toast(tr("Saved for new conversations", "已保存，新会话生效"));
      }, "ink");
      // body.replaceChildren：替换容器内容，避免旧节点残留。
      body.replaceChildren(disclosure(tr("Commands and network", "命令与网络"),
        number("bash_timeout_s", tr("Command timeout", "命令超时"), tr("How long one shell command may run",
          "单条 shell 命令的最长运行时间"), "s"),
        number("request_max_retries", tr("Request retries", "请求重试"), tr("When a request fails", "请求失败时")),
        number("stream_max_retries", tr("Reconnects", "重连次数"), tr("When a reply's stream breaks", "回复流中断时")),
        number("stream_idle_timeout_ms", tr("Silence before reconnecting", "重连前的静默时长"), "", "ms"),
        number("retry_budget_s", tr("Retry wait budget", "累计重试等待上限"), tr("Optional; excludes request time",
          "可选；不含请求本身的耗时"), "s"),
        // 回调：在调用或事件触发时处理下方逻辑。 参数：on＝响应。
        // 更新 network；采用 on。
        card(tr("Wait for the network", "等待网络恢复"), tr("Keep retrying while the connection is down",
          "断网时持续重试"), toggle(network, (on) => { network = on; }, tr("Wait for the network", "等待网络恢复"))),
        policy.wrap,
        actions(tr("New conversations use these.", "新会话使用这些设置。"), save)));
    },
    // 连接：在调用或事件触发时处理下方逻辑。 参数：body＝请求、响应或文档正文；sid＝会话编号；options＝选项集合。
    async connections(body, sid, options = {}) {
      // data：本次读写的数据；此处为 等待 request("connections") 完成后的结果。
      let data = await request("connections");
      // 按条件 !active(body) 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!active(body)) return;
      // selected：已选；此处为 data.items.find((p) => p.id === options.connectionId) || data.items.find((p) => p.i。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
      let selected = data.items.find((p) => p.id === options.connectionId)
        || data.items.find((p) => p.id === data.active);
      // dirty：是否需要重新计算显示状态；此处为 false。
      let dirty = false;
      // discard：discard；此处为 可重复调用的函数，函数体在调用时才执行。
      // discard：在调用或事件触发时处理下方逻辑。
      const discard = async () => !dirty || await confirmDialog(tr("Discard unsaved changes?", "放弃未保存的修改？"),
        tr("The saved connection will not change.", "不会修改已保存的连接。"), tr("Discard changes", "放弃修改"));
      // reload：reload；此处为 可重复调用的函数，函数体在调用时才执行。
      // reload：在调用或事件触发时处理下方逻辑。 参数：id＝id。
      const reload = async (id) => {
        options.selected?.(id);
        // 按条件 options.saved 选择处理路径；不满足时继续后续分支。
        if (options.saved) await options.saved();
        else {
          // 更新 data；采用 等待 request("connections") 完成后的结果。
          data = await request("connections");
          // 按条件 active(body) 选择处理路径；不满足时继续后续分支。
          // 回调：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
          if (active(body)) await redraw(data.items.find((p) => p.id === id)
            || data.items.find((p) => p.id === data.active));
        }
      };
      // what a row says under its name: the model, then whether it can be used yet
      // status：操作状态；此处为 可重复调用的函数，函数体在调用时才执行。
      // 状态：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
      const status = (p) => {
        // source：原始来源；此处为 p.credential?.source。 signs：signs；此处为 p.config.auth === "chatgpt" || p.config.provider =
        // == "copilot"。
        const source = p.credential?.source, signs = p.config.auth === "chatgpt" || p.config.provider === "copilot";
        // said：已输出；此处为 { environment: tr("Key from environment", "密钥来自环境变量"), saved: tr("Key saved", "密钥已保。
        const said = { environment: tr("Key from environment", "密钥来自环境变量"), saved: tr("Key saved", "密钥已保存"),
          "sign-in": tr("Signed in", "已登录"), none: tr("No key needed", "无需密钥") }[source];
        // 返回 有序数组，本次函数调用到此结束。
        return [p.config.model || p.default_model || tr("Service default", "服务默认"),
          said || (signs ? tr("Sign in below", "请在下方登录") : tr("Needs a key", "需要密钥")), !said];
      };
      // a connection's mark: its service's brand, or for a gateway or a custom endpoint the brand of its model
      // brands：brands；此处为 可重复调用的函数，函数体在调用时才执行。
      // brands：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
      const brands = (p) => {
        // preset：预设；此处为 调用 data.presets.find 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：x＝当前输入值或横坐标。
        const preset = data.presets.find((x) => x.id === p.preset || x.name === p.name);
        // 返回 有序数组，本次函数调用到此结束。
        return [preset && serviceBrand(preset.id), p.config?.model || p.default_model];
      };
      // redraw：重绘；此处为 可重复调用的函数，函数体在调用时才执行。
      // 重绘：在调用或事件触发时处理下方逻辑。 参数：profile＝配置档。
      // 更新 dirty；采用 false。
      const redraw = async (profile) => {
        // 更新 selected；采用 profile。
        selected = profile; dirty = false;
        options.selected?.(profile.id);
        // body.classList.add：把成员加入去重集合。
        body.classList.add("connections-panel");
        // Every saved connection in sight, one row each: which is the default and which still needs a key is read
        // at a glance, and the one being edited is the one lit.
        // list：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const list = el("div", "connection-list");
        // list.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
        list.setAttribute("role", "list");
        // list.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
        list.setAttribute("aria-label", "Saved connections");
        // pick：当前选择的候选项；此处为 可重复调用的函数，函数体在调用时才执行。
        // 选择：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
        const pick = async (p) => {
          // 按条件 p.id === selected.id 选择处理路径；不满足时继续后续分支。
          // 返回 undefined（没有显式提供值），本次函数调用到此结束。
          if (p.id === selected.id) return;
          // 按条件 await discard() 选择处理路径；不满足时继续后续分支。
          if (await discard()) await redraw(p);
        };
        // rowOf：行所属；此处为 可重复调用的函数，函数体在调用时才执行。
        // 行所属：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
        const rowOf = (p) => {
          // row：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
          const row = el("div", "card svc connection-row");
          // row.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
          row.setAttribute("role", "listitem");
          // 更新 row.dataset.connection；采用 p.id || ""。
          row.dataset.connection = p.id || "";
          // isDefault：判断是否默认；此处为 p.id && p.id === data.active。 editing：editing；此处为 p === profile || (p.id && p.id
          // === profile.id)。
          const isDefault = p.id && p.id === data.active, editing = p === profile || (p.id && p.id === profile.id);
          // 按条件 isDefault 选择处理路径；不满足时继续后续分支。
          // row.classList.add：把成员加入去重集合。
          if (isDefault) row.classList.add("svc-current");
          // 按条件 editing 选择处理路径；不满足时继续后续分支。
          // row.classList.add：把成员加入去重集合。
          // row.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
          if (editing) { row.classList.add("selected"); row.setAttribute("aria-current", "true"); }
          // tile：tile；此处为 调用 brandTile 的结果。
          const tile = brandTile(brands(p), ((p.name || "+").trim() || "+").slice(0, 1).toUpperCase());
          // what：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
          const what = el("div", "what");
          // a name the person gave is theirs: "Gateway" stays Gateway in Chinese too
          // what.append：把子节点加入当前容器。
          what.append(el("b", p.name ? "raw" : "", p.name || tr("New connection", "新连接")));
          // 按条件 p.id 选择处理路径；不满足时继续后续分支。
          // what.append：把子节点加入当前容器。
          if (p.id) {
            // model：模型标识；此处为 调用 status 的结果。 state：当前状态；此处为 调用 status 的结果。 missing：缺失项；此处为 调用 status 的结果。
            const [model, state, missing] = status(p);
            // line：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
            const line = el("span", "svc-line");
            // line.append：把子节点加入当前容器。
            line.append(el("span", "svc-detail mono", model), el("span", missing ? "state warn" : "state", state));
            // what.append：把子节点加入当前容器。
            what.append(line);
          } else what.append(el("span", "", tr("Not saved yet", "尚未保存")));
          // row.append：把子节点加入当前容器。
          row.append(tile, what);
          // 按条件 isDefault 选择处理路径；不满足时继续后续分支。
          // 按条件 p.id 选择处理路径；不满足时继续后续分支。
          if (isDefault) {
            // badge：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
            const badge = el("span", "svc-default");
            // badge.append：把子节点加入当前容器。
            badge.append(icon("check"), el("span", "", tr("Default", "默认")));
            // 更新 badge.title；采用 调用 tr 的结果。
            badge.title = tr("New conversations use this connection", "新会话使用这个连接");
            // row.append：把子节点加入当前容器。
            row.append(badge);
          } else if (p.id) {
            // makeDefault：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
            // 回调：在调用或事件触发时处理下方逻辑。
            const makeDefault = button(tr("Make default", "设为默认"), async () => {
              // 按条件 dirty 选择处理路径；不满足时继续后续分支。
              // 抛出 new Error(tr("Save or cancel your changes first.", "请先保存或取消修改。"))，交给调用方的错误路径处理。
              if (dirty) throw new Error(tr("Save or cancel your changes first.", "请先保存或取消修改。"));
              await post("connection", { id: p.id, operation: "activate" });
              await loadOverview();
              await reload(p.id);
              // toast：调用toast操作。
              toast(tr(`New conversations will use ${p.name}`, `新会话将使用 ${p.name}`));
            });
            // makeDefault.classList.add：把成员加入去重集合。
            makeDefault.classList.add("reveal");
            // row.append：把子节点加入当前容器。
            row.append(makeDefault);
          }
          // 按条件 p.id && !editing 选择处理路径；不满足时继续后续分支。
          if (p.id && !editing) {
            // 更新 row.tabIndex；采用 0。
            row.tabIndex = 0;
            // 更新 row.title；采用 调用 tr 的结果。
            row.title = tr("Edit this connection", "编辑这个连接");
            // row.addEventListener：注册事件处理器，事件发生时才运行回调。
            // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
            row.addEventListener("click", guard(async (event) => {
              // 按条件 !event.target.closest("button") 选择处理路径；不满足时继续后续分支。
              if (!event.target.closest("button")) await pick(p);
            }));
            // row.addEventListener：注册事件处理器，事件发生时才运行回调。
            // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
            row.addEventListener("keydown", guard(async (event) => {
              // 按条件 event.target === row && (event.key === "Enter" || event.key === " ") 选择处理路径；不满足时继续后续分支。
              if (event.target === row && (event.key === "Enter" || event.key === " ")) {
                // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
                event.preventDefault(); await pick(p);
              }
            }));
          }
          // 返回 row，本次函数调用到此结束。
          return row;
        };
        // 逐项遍历 data.items；读取成员值。
        // p：当前路径或处理对象；此处为 undefined（没有显式提供值）。
        // list.append：把子节点加入当前容器。
        for (const p of data.items) list.append(rowOf(p));
        // 按条件 !profile.id 选择处理路径；不满足时继续后续分支。
        // list.append：把子节点加入当前容器。
        if (!profile.id) list.append(rowOf(profile));
        // add：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。
        const add = button(tr("Add connection", "添加连接"), async () => {
          // 按条件 !await discard() 选择处理路径；不满足时继续后续分支。
          // 返回 undefined（没有显式提供值），本次函数调用到此结束。
          if (!await discard()) return;
          // preset：预设；此处为 data.presets[0]。
          const preset = data.presets[0];
          await redraw({ name: "", config: { ...preset.config }, preset: preset.id });
        }, "quiet-btn");
        // add.prepend：调用prepend操作。
        add.prepend(icon("plus"));
        // 更新 add.disabled；采用 !profile.id。
        add.disabled = !profile.id;
        // editor：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const editor = el("div", "connection-editor");
        // title：界面标题；此处为 按 profile.id 选择候选值。
        const title = profile.id ? tr(`Edit ${profile.name}`, `编辑 ${profile.name}`)
          : tr("New connection", "新连接");
        // body.replaceChildren：替换容器内容，避免旧节点残留。
        body.replaceChildren(heading(tr("Connections", "连接"), add), list, heading(title), editor);
        // footer：页脚；此处为 空数组。
        const footer = [];
        // 按条件 profile.id && profile.id !== data.active 选择处理路径；不满足时继续后续分支。
        // footer.push：按顺序保存新项。
        if (profile.id && profile.id !== data.active) footer.push(button(tr("Delete connection", "删除连接"),
          // 回调：在调用或事件触发时处理下方逻辑。
          async () => {
            // 按条件 !await danger(tr("Delete connection?", "删除连接？"), tr( "Only this saved connection is 选择处理路径；不满足时继
            // 续后续分支。
            // 返回 undefined（没有显式提供值），本次函数调用到此结束。
            if (!await danger(tr("Delete connection?", "删除连接？"), tr(
              "Only this saved connection is removed. Existing conversations and saved keys are kept.",
              "仅删除此连接配置；已有会话和已保存的密钥会保留。"), tr("Delete connection", "删除连接"))) return;
            await post("connection", { operation: "delete", id: profile.id, confirm: true });
            await reload(data.active);
          }, "danger quiet-btn delete"));
        // footer.push：按顺序保存新项。
        // 回调：在调用或事件触发时处理下方逻辑。
        footer.push(button(profile.id ? tr("Cancel changes", "取消修改") : tr("Cancel", "取消"), async () => {
          // 按条件 await discard() 选择处理路径；不满足时继续后续分支。
          // 回调：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
          if (await discard()) await redraw(data.items.find((p) => p.id === (profile.id || data.active)));
        }));
        // 选择预设：在调用或事件触发时处理下方逻辑。 参数：id＝id。
        // 已保存：在调用或事件触发时处理下方逻辑。 参数：result＝处理结果。
        await panels.modelConfiguration(editor, true, { ...options, connection: profile, footer,
          presets: profile.id ? null : data.presets, pickPreset: async (id) => {
            // preset：预设；此处为 调用 data.presets.find 的结果。
            // 回调：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
            const preset = data.presets.find((p) => p.id === id);
            // 按条件 !await discard() 选择处理路径；不满足时继续后续分支。
            // 返回 false，本次函数调用到此结束。
            if (!await discard()) return false;
            await redraw({ name: preset.id === "custom" ? "" : preset.name, config: { ...preset.config },
              preset: preset.id });
            // 返回 true，本次函数调用到此结束。
            return true;
          },
          isDefault: profile.id === data.active, saved: async (result) => {
            // 更新 dirty；采用 false。
            dirty = false;
            await reload(result?.id || profile.id);
          } });
        // 按条件 !active(editor) 选择处理路径；不满足时继续后续分支。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        if (!active(editor)) return;
        // editor.addEventListener：注册事件处理器，事件发生时才运行回调。
        // 回调：在调用或事件触发时处理下方逻辑。
        // 更新 dirty；采用 true。
        editor.addEventListener("input", () => { dirty = true; });
        // editor.addEventListener：注册事件处理器，事件发生时才运行回调。
        // 回调：在调用或事件触发时处理下方逻辑。
        // 更新 dirty；采用 true。
        editor.addEventListener("change", () => { dirty = true; });
        // editor.addEventListener：注册事件处理器，事件发生时才运行回调。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
        editor.addEventListener("click", (event) => {
          // 按条件 event.target.closest('[role="switch"]') 选择处理路径；不满足时继续后续分支。
          // 更新 dirty；采用 true。
          if (event.target.closest('[role="switch"]')) dirty = true;
        });
      };
      await redraw(selected);
    },
    // 模型Configuration：在调用或事件触发时处理下方逻辑。 参数：body＝请求、响应或文档正文；modelOnly＝模型仅保留；options＝选项集合。
    async modelConfiguration(body, modelOnly, options = {}) {
      // data：本次读写的数据；此处为 等待 request("advanced") 完成后的结果。
      const data = await request("advanced");
      // 按条件 !active(body) 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!active(body)) return;
      // profile：配置档；此处为 options.connection。
      const profile = options.connection;
      // values：当前页面持有的存储值副本；此处为 按 profile 选择候选值。
      const values = profile ? profile.config : data.values;
      // profileName：配置档名称；此处为 调用 textBox 的结果。
      const profileName = textBox(profile?.name || "", "text", tr("e.g. Work gateway", "例如：工作网关"));
      // profileName.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      profileName.setAttribute("aria-label", "Connection name");
      // makeDefault：构建默认；此处为 false。 removeKey：移除键；此处为 false。
      let makeDefault = false, removeKey = false;
      // protocols：protocols；此处为 按字段组织的对象。
      const protocols = { "openai-responses": "OpenAI Responses", "openai-chat": "OpenAI Chat Completions",
        anthropic: "Anthropic Messages", copilot: "GitHub Copilot (official SDK)" };
      // provider：模型协议适配器；此处为 调用 select 的结果。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
      const provider = select(data.providers.map((p) => [p, protocols[p] || p]), values.provider || "openai-responses");
      // provider.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      provider.setAttribute("aria-label", "Protocol");
      // authentication：authentication；此处为 调用 select 的结果。
      const authentication = select([["auto", tr("Automatic", "自动")], ["api_key", tr("API key", "API 密钥")],
        ["chatgpt", tr("ChatGPT sign-in", "ChatGPT 登录")], ["google", tr("Google Cloud sign-in", "Google Cloud 登录")],
        ["none", tr("No authentication", "无需认证")]],
      values.auth || "auto");
      // authentication.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      authentication.setAttribute("aria-label", "Authentication");
      // fields：附加字段字典；此处为 按字段组织的对象。
      const fields = {};
      // numbers：numbers；此处为 创建 Set 实例。
      const numbers = new Set(["bash_timeout_s", "retry_budget_s", "request_max_retries", "stream_max_retries",
        "stream_idle_timeout_ms", "context_window", "max_output_tokens"]);
      // defaults：默认值；此处为 按字段组织的对象。
      const defaults = { request_max_retries: 4, stream_max_retries: 5, stream_idle_timeout_ms: 300000 };
      // network：network；此处为 values.unbounded_connection_retries ?? true。
      let network = values.unbounded_connection_retries ?? true;
      // entry：当前记录；此处为 可重复调用的函数，函数体在调用时才执行。
      // entry：在调用或事件触发时处理下方逻辑。 参数：key＝查找键；title＝界面标题；detail＝详细信息；placeholder＝placeholder；word＝当前单词。
      const entry = (key, title, detail, placeholder = "", word = "") => {
        // node：当前 DOM 节点；此处为 调用 textBox 的结果。
        const node = textBox(values[key] ?? defaults[key] ?? "", numbers.has(key) ? "number" : "text", placeholder);
        // node.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
        node.setAttribute("aria-label", title);
        // 更新 fields[key]；采用 node。
        fields[key] = node;
        // 返回 调用 card 的结果，本次函数调用到此结束。
        return card(title, detail, word ? unit(node, word) : node);
      };
      // ready：是否已就绪；此处为 profile?.credential?.ready。
      const ready = profile?.credential?.ready;
      // key：查找键；此处为 调用 textBox 的结果。
      const key = textBox("", "password", profile && !ready ? tr("Paste your API key", "粘贴 API 密钥")
        : tr("Leave empty to keep the saved key", "留空保留已保存的密钥"));
      // 更新 key.autocomplete；采用 文本 "new-password"。
      key.autocomplete = "new-password";
      // key.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      key.setAttribute("aria-label", profile ? "API key" : "Endpoint key");
      // jsonField：JSON字段；此处为 可重复调用的函数，函数体在调用时才执行。
      // JSON字段：在调用或事件触发时处理下方逻辑。 参数：name＝当前名称；title＝界面标题；detail＝详细信息。
      const jsonField = (name, title, detail) => {
        // f：当前文件句柄或回调；此处为 调用 field 的结果。
        const f = field(title, values[name] ? JSON.stringify(values[name], null, 2) : "", "textarea");
        // f.input.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
        f.input.setAttribute("aria-label", title);
        // f.wrap.querySelector("span").append：把子节点加入当前容器。
        f.wrap.querySelector("span").append(el("small", "", detail));
        // 更新 fields[name]；采用 f.input。
        fields[name] = f.input;
        // 返回 f.wrap，本次函数调用到此结束。
        return f.wrap;
      };
      // signInHint：sign内部提示；此处为 调用 text 的结果。
      const signInHint = text(tr("Use Continue with ChatGPT in Accounts and keys below to sign in. "
        + "Signing in and choosing a default connection are separate steps.",
      "请使用下方“账号和密钥”中的“使用 ChatGPT 继续”完成登录；登录与选择默认连接是两个独立操作。"));
      // showSignIn：显示Sign内部；此处为 可重复调用的函数，函数体在调用时才执行。
      // 显示Sign内部：在调用或事件触发时处理下方逻辑。
      // 更新 signInHint.hidden；采用 authentication.value !== "chatgpt"。
      const showSignIn = () => { signInHint.hidden = authentication.value !== "chatgpt"; };
      // authentication.addEventListener：注册事件处理器，事件发生时才运行回调。
      authentication.addEventListener("change", showSignIn);
      // showSignIn：调用显示Sign内部操作。
      showSignIn();
      // model：模型标识；此处为 调用 entry 的结果。
      const model = entry("model", profile ? tr("Model", "模型") : tr("Default model", "默认模型"),
        profile ? tr("Any model ID the service offers; empty uses its default.",
          "服务支持的任意模型 ID；留空使用服务默认值。")
          : tr("Exact model ID. Custom IDs are welcome; empty uses the service default.",
            "填写完整模型 ID，也支持自定义模型；留空使用服务默认值。"), data.defaults?.models?.[provider.value] || "");
      // model.classList.add：把成员加入去重集合。
      model.classList.add("model-row");
      // fields.model.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      fields.model.setAttribute("aria-label", tr("Default model", "默认模型"));
      // provider.addEventListener：注册事件处理器，事件发生时才运行回调。
      // 回调：在调用或事件触发时处理下方逻辑。
      provider.addEventListener("change", () => {
        // 更新 fields.model.placeholder；采用 data.defaults?.models?.[provider.value] || ""。
        fields.model.placeholder = data.defaults?.models?.[provider.value] || "";
      });
      // effort：推理强度；此处为 调用 entry 的结果。
      const effort = entry("reasoning_effort", tr("Reasoning effort", "推理强度"),
        tr("A level your model supports, such as low, medium or high.",
          "填写模型支持的级别，例如 low、medium 或 high。"), data.defaults?.reasoning_effort || "high");
      // tierSelect：tier选择；此处为 可重复调用的函数，函数体在调用时才执行。
      // tier选择：在调用或事件触发时处理下方逻辑。 参数：value＝当前待处理的值；inherited＝inherited。
      const tierSelect = (value, inherited = false) => {
        // choices：choices；此处为 有序数组。
        const choices = [["", inherited ? tr("Inherit connection", "继承连接设置")
          : tr("Unspecified (server default)", "未指定（跟随服务端）")],
        ["default", tr("Standard (default)", "标准（default）")],
        ["priority", tr("Priority (fast mode)", "优先（priority）")],
        ["auto", tr("Automatic (auto)", "自动（auto）")], ["flex", "Flex (flex)"],
        ["fast", "Fast (fast)"], ["ultrafast", "Ultrafast (ultrafast)"], ["scale", "Scale (scale)"]];
        // Preserve explicit values from newer APIs or compatible services when editing other settings.
        // 按条件 value && !choices.some(([key]) => key === value) 选择处理路径；不满足时继续后续分支。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：key＝查找键。
        // choices.push：按顺序保存新项。
        if (value && !choices.some(([key]) => key === value)) choices.push([value, value]);
        // 返回 调用 select 的结果，本次函数调用到此结束。
        return select(choices, value || "");
      };
      // tier：tier；此处为 调用 tierSelect 的结果。
      const tier = tierSelect(values.service_tier);
      // tier.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      tier.setAttribute("aria-label", tr("Processing tier", "处理档位"));
      // 更新 fields.service_tier；采用 tier。
      fields.service_tier = tier;
      // tierCard：tierCard；此处为 调用 card 的结果。
      const tierCard = card(tr("Processing tier", "处理档位"), tr(
        "Unspecified sends no tier. Model and effort stay unchanged. Availability and pricing depend on the service; "
          + "Priority/Fast can cost more. ChatGPT plan support is not confirmed. Applies to new conversations only.",
        "未指定时不发送档位，不改变模型和推理强度。支持情况和计费由服务决定，优先处理可能费用更高；"
          + "ChatGPT 订阅支持情况尚未确认。保存后仅影响新会话。"), tier);
      // tierRows：tier行；此处为 有序数组。
      const tierRows = [tierCard];
      // showTiers：显示Tiers；此处为 可重复调用的函数，函数体在调用时才执行。
      // 显示Tiers：在调用或事件触发时处理下方逻辑。
      const showTiers = () => {
        // 逐项遍历 tierRows；读取成员值。
        // row：当前行；此处为 undefined（没有显式提供值）。
        // 更新 row.hidden；采用 provider.value !== "openai-responses"。
        for (const row of tierRows) row.hidden = provider.value !== "openai-responses";
      };
      // provider.addEventListener：注册事件处理器，事件发生时才运行回调。
      provider.addEventListener("change", showTiers);
      // showTiers：调用显示Tiers操作。
      showTiers();
      // connection：连接；此处为 有序数组。
      const connection = [
        card(tr("Protocol", "协议"), tr("How Freehand talks to the service", "Freehand 与服务通信的方式"), provider),
        entry("api_base", tr("Endpoint", "接口地址"), tr("Empty: the service's own. OpenAI APIs usually include /v1.",
          "留空使用服务默认地址。OpenAI 兼容接口通常需要包含 /v1。"), "https://…"),
        card(tr("Authentication", "认证方式"), tr("Automatic prefers ChatGPT on OpenAI's own endpoint. "
          + "Use API key for compatible services, or no authentication for a local server.",
        "自动模式在 OpenAI 官方接口优先使用 ChatGPT 登录；兼容服务选择 API 密钥，本地服务可选择无需认证。"), authentication),
        entry("api_key_env", tr("Key variable", "密钥变量"), tr("Environment first, then saved credentials. "
          + "Use a separate variable for a custom service to avoid reusing another service's key.",
        "优先读取环境变量，其次读取已保存的凭据。自定义服务请使用独立变量名，避免误用其他服务的密钥。"),
        "CUSTOM_API_KEY"),
      ];
      // keyState：键状态；此处为 按字段组织的对象。
      const keyState = { environment: tr("From the environment variable", "来自环境变量"),
        saved: tr("Saved on this computer. Paste a new one to replace it.", "已保存在本机。粘贴新密钥即可替换。") };
      // keyCard：键Card；此处为 按 profile 选择候选值。
      const keyCard = profile
        ? card(tr("API key", "API 密钥"), keyState[profile.credential?.source]
          || tr("Needed before this connection can be used.", "设置后才能使用这个连接。"), key)
        : card(tr("Endpoint key", "接口密钥"), tr("Optional replacement. Stored in auth.json, not config.json. "
          + "A key from the environment takes priority.",
        "可选，用于保存或替换密钥。仅保存在 auth.json，不写入 config.json；环境变量中的密钥优先。"), key);
      // 按条件 profile && !ready && profile.id 选择处理路径；不满足时继续后续分支。
      // keyCard.classList.add：把成员加入去重集合。
      if (profile && !ready && profile.id) keyCard.classList.add("needs");
      // 按条件 !profile 选择处理路径；不满足时继续后续分支。
      // connection.push：按顺序保存新项。
      if (!profile) connection.push(keyCard);
      // 按条件 profile?.credential?.saved 选择处理路径；不满足时继续后续分支。
      // connection.push：按顺序保存新项。
      if (profile?.credential?.saved) connection.push(card(tr("Remove saved key", "移除已保存的密钥"), tr(
        "Applied when saving. Shared key variables affect other connections too; environment variables stay unchanged.",
        "保存时生效。不会删除环境变量；使用同一密钥变量的其他连接也会受影响。"),
      // 回调：在调用或事件触发时处理下方逻辑。 参数：on＝响应。
      // 更新 removeKey；采用 on。
      // forgetChoices：调用forgetChoices操作。
      toggle(false, (on) => { removeKey = on; forgetChoices(); }, tr("Remove saved key", "移除已保存的密钥"))));
      // budgets：budgets；此处为 有序数组。
      const budgets = [
        entry("context_window", tr("Context window", "上下文窗口"), tr(
          "Tokens available for context. Your entry overrides the connection's catalog defaults.",
          "上下文可用 Token 数；手动填写可覆盖目录建议值。"), "", "tokens"),
        entry("max_output_tokens", tr("Output token limit", "输出 Token 上限"), tr(
          "Maximum tokens per reply. ChatGPT sign-in ignores this setting.",
          "每次回复的 Token 上限；ChatGPT 登录模式不使用此项。"), "", "tokens"),
      ];
      // limitNote：上限说明；此处为 调用 text 的结果。
      const limitNote = text("", "model-limit-note");
      // limitNote.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      limitNote.setAttribute("role", "status");
      // automaticLimits：automatic额度；此处为 创建 Map 实例。 manualLimits：manual额度；此处为 创建 Set 实例。 scopedLimits：scoped额度；此处为
      // 创建 Set 实例。
      const automaticLimits = new Map(), manualLimits = new Set(), scopedLimits = new Set();
      // removedModelLimits：removed模型额度；此处为 创建 Set 实例。
      const removedModelLimits = new Set();
      // metadata：元数据；此处为 创建 Map 实例。
      const metadata = new Map();
      // limitsRevision：额度Revision；此处为 0。 limitsTimer：额度Timer；此处为 undefined（没有显式提供值）。
      let limitsRevision = 0, limitsTimer;
      // 逐项遍历 ["context_window", "max_output_tokens"]；读取成员值。
      // name：当前名称；此处为 undefined（没有显式提供值）。
      for (const name of ["context_window", "max_output_tokens"]) {
        // 按条件 fields[name].value 选择处理路径；不满足时继续后续分支。
        // manualLimits.add：把成员加入去重集合。
        if (fields[name].value) manualLimits.add(name);
        // fields[name].addEventListener：注册事件处理器，事件发生时才运行回调。
        // 回调：在调用或事件触发时处理下方逻辑。
        fields[name].addEventListener("input", () => {
          // manualLimits.add：把成员加入去重集合。
          manualLimits.add(name);
          // automaticLimits.delete：移除失效条目。
          automaticLimits.delete(name);
          // fields[name].removeAttribute：移除不再适用的节点属性。
          fields[name].removeAttribute("data-catalog");
          // row：当前行；此处为 调用 modelRows.find 的结果。
          // 回调：在调用或事件触发时处理下方逻辑。 参数：row＝当前行。
          const row = modelRows.find((row) => row.box.isConnected && row.id.value.trim() === fields.model.value.trim());
          // 按条件 scopedLimits.has(name) && row 选择处理路径；不满足时继续后续分支。
          // 更新 row.inputs[name].value；采用 fields[name].value。
          if (scopedLimits.has(name) && row) row.inputs[name].value = fields[name].value;
        });
      }
      // refreshLimits：刷新额度；此处为 可重复调用的函数，函数体在调用时才执行。
      // 刷新额度：在调用或事件触发时处理下方逻辑。
      const refreshLimits = async () => {
        // clearTimeout：撤销旧定时任务，避免过期回调再执行。
        clearTimeout(limitsTimer);
        // revision：revision；此处为 ++limitsRevision。 id：id；此处为 调用 fields.model.value.trim 的结果。
        const revision = ++limitsRevision, id = fields.model.value.trim();
        // info：当前对象的说明信息；此处为 调用 metadata.get 的结果。 failed：failed；此处为 false。
        let info = metadata.get(id), failed = false;
        // 按条件 id && !info 选择处理路径；不满足时继续后续分支。
        if (id && !info) {
          // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
          // 更新 failed；采用 true。
          try {
            // 更新 info；采用 (await request("model-metadata", { model: id }, null)).metadata || {}。
            info = (await request("model-metadata", { model: id }, null)).metadata || {};
            // metadata.set：更新映射或指定状态。
            metadata.set(id, info);
          } catch { failed = true; }
        }
        // 按条件 !active(body) || revision !== limitsRevision || fields.model.value.trim() !== id 选择处理路径；不满足时继续后续分支。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        if (!active(body) || revision !== limitsRevision || fields.model.value.trim() !== id) return;
        // saved：保存的状态或已匹配的候选记录；此处为 modelRows.find((row) => row.box.isConnected && row.id.value.trim() === id)?.inp
        // uts 。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：row＝当前行。
        const saved = modelRows.find((row) => row.box.isConnected && row.id.value.trim() === id)?.inputs || {};
        // found：查询或匹配结果；此处为 false。 filled：filled；此处为 false。
        let found = false, filled = false;
        // 逐项遍历 ["context_window", "max_output_tokens"]；读取成员值。
        // name：当前名称；此处为 undefined（没有显式提供值）。
        for (const name of ["context_window", "max_output_tokens"]) {
          // An empty explicit model override inherits the connection; do not silently pin a catalog value.
          // suggested：suggested；此处为 按 saved[name] 选择候选值。
          const suggested = saved[name] ? saved[name].value : (!removedModelLimits.has(id) && info?.[name]);
          // 更新 found；采用 调用 Boolean 的结果。
          found ||= Boolean(suggested);
          // Even an intentionally cleared field must survive a late lookup or a subsequent model pick.
          // 按条件 manualLimits.has(name) 选择处理路径；不满足时继续后续分支。
          // 跳过本次剩余处理，进入下一次循环。
          if (manualLimits.has(name)) continue;
          // value：当前待处理的值；此处为 按 suggested 选择候选值。
          const value = suggested ? String(suggested) : "";
          // 更新 fields[name].value；采用 value。
          fields[name].value = value;
          // automaticLimits.set：更新映射或指定状态。
          automaticLimits.set(name, value);
          // 按条件 saved[name] 选择处理路径；不满足时继续后续分支。
          // scopedLimits.add：把成员加入去重集合。
          if (saved[name]) scopedLimits.add(name);
          // 按条件 value 选择处理路径；不满足时继续后续分支。
          // fields[name].removeAttribute：移除不再适用的节点属性。
          if (value) {
            // 更新 fields[name].dataset.catalog；采用 文本 "true"。
            fields[name].dataset.catalog = "true";
            // scopedLimits.add：把成员加入去重集合。
            scopedLimits.add(name);
            // 更新 filled；采用 true。
            filled = true;
          } else fields[name].removeAttribute("data-catalog");
        }
        // 更新 limitNote.textContent；采用 按 filled 选择候选值。
        limitNote.textContent = filled ? tr(
          "Model limits filled in · Saved for this model only. Your entries are kept; service limits may differ.",
          "已自动填入模型限额 · 自动值仅为此模型保存，保留手动填写值；服务实际限额可能不同。")
          : Object.keys(saved).length && !manualLimits.size ? tr(
            "This model inherits connection defaults. Empty output uses the runtime default.",
            "此模型沿用连接默认限额，输出上限留空时使用运行时默认值。")
          : found ? tr("Your manual limits are kept. You can also set limits for individual models below.",
            "已保留手动限额，也可在下方为单个模型设置限额。")
          : failed ? tr("Could not read the local catalog. You can still enter limits manually.",
            "暂时无法读取本地目录，仍可手动填写限额。")
          : id ? tr("No limits in the local catalog. Enter your service's limits, or leave empty for defaults.",
            "本地目录暂无此模型的限额。可按服务说明填写，或留空使用默认值。")
          : tr("Choose or type a model ID to fill limits from the local catalog. No network lookup is needed.",
            "选择或输入模型 ID，即可从本地目录填入限额，无需联网查询。");
      };
      // fields.model.addEventListener：注册事件处理器，事件发生时才运行回调。
      // 回调：在调用或事件触发时处理下方逻辑。
      fields.model.addEventListener("input", () => {
        // 推进 limitsRevision 的计数，使后续判断使用最新状态。
        ++limitsRevision;
        // clearTimeout：撤销旧定时任务，避免过期回调再执行。
        clearTimeout(limitsTimer);
        // 更新 limitsTimer；采用 调用 setTimeout 的结果。
        limitsTimer = setTimeout(refreshLimits, 150);
      });
      // fields.model.addEventListener：注册事件处理器，事件发生时才运行回调。
      // 回调：在调用或事件触发时处理下方逻辑。
      fields.model.addEventListener("change", () => { void refreshLimits(); });
      // requestFields：请求字段；此处为 有序数组。
      const requestFields = [
        jsonField("gateway", tr("Gateway (JSON)", "网关（JSON）"), tr(
          "Uses api_base, api_key_env, accounts and optional anthropic_api_base. Overrides the endpoint; "
            + "routes by model name.",
          "包含 api_base、api_key_env、accounts，可另设 anthropic_api_base。覆盖上面的地址，并按模型名称路由。")),
        jsonField("request_extra", tr("Extra request parameters (JSON)", "额外请求参数（JSON）"), tr(
          "Chat Completions only. For example: {\"temperature\": 0.7}. Not applied to Responses or Anthropic.",
          "仅用于 Chat Completions，例如 {\"temperature\": 0.7}；不作用于 Responses 或 Anthropic。")),
      ];
      // modelOptions：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const modelOptions = el("div", "model-overrides");
      // modelOptions.append：把子节点加入当前容器。
      modelOptions.append(el("h4", "", tr("Per-model overrides", "单模型覆盖")), text(tr(
        "Settings for one model ID of this connection. Empty fields use the connection's own.",
        "按完整模型 ID 单独设置；留空沿用连接的设置。")));
      // modelRows：模型行；此处为 空数组。
      const modelRows = [];
      // addModel：加入模型；此处为 可重复调用的函数，函数体在调用时才执行。
      // 加入模型：在调用或事件触发时处理下方逻辑。 参数：id＝id；values＝当前页面持有的存储值副本。
      const addModel = (id = "", values = {}) => {
        // box：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const box = el("div", "connection-model-row");
        // idField：id字段；此处为 调用 field 的结果。
        const idField = field(tr("Model ID", "模型 ID"), id);
        // idField.input.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
        idField.input.setAttribute("aria-label", "Override model ID");
        // inputs：inputs；此处为 按字段组织的对象。
        const inputs = {};
        // 逐项遍历 [["reasoning_effort", tr("Reasoning effort", "推理强度")], ["context_window", tr("Conte；读取成员值。
        // key：查找键；此处为 undefined（没有显式提供值）。 title：界面标题；此处为 undefined（没有显式提供值）。
        for (const [key, title] of [["reasoning_effort", tr("Reasoning effort", "推理强度")],
          ["context_window", tr("Context window", "上下文窗口")],
          ["max_output_tokens", tr("Output token limit", "输出 Token 上限")]]) {
          // f：当前文件句柄或回调；此处为 调用 field 的结果。
          const f = field(title, values[key] ?? "", key === "reasoning_effort" ? "text" : "number");
          // f.input.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
          f.input.setAttribute("aria-label", `Override ${key}`);
          // 更新 inputs[key]；采用 f.input。
          inputs[key] = f.input;
          // f.input.addEventListener：注册事件处理器，事件发生时才运行回调。
          // 回调：在调用或事件触发时处理下方逻辑。
          f.input.addEventListener("input", () => {
            // 按条件 idField.input.value.trim() !== fields.model.value.trim() || !scopedLimits.has(key) 选择处理路径；不满足时继续
            // 后续分支。
            // 返回 undefined（没有显式提供值），本次函数调用到此结束。
            if (idField.input.value.trim() !== fields.model.value.trim() || !scopedLimits.has(key)) return;
            // 更新 fields[key].value；采用 f.input.value。
            fields[key].value = f.input.value;
            // manualLimits.delete：移除失效条目。
            manualLimits.delete(key);
            // automaticLimits.set：更新映射或指定状态。
            automaticLimits.set(key, f.input.value);
          });
          // box.append：把子节点加入当前容器。
          box.append(f.wrap);
        }
        // modelTier：模型Tier；此处为 调用 tierSelect 的结果。
        const modelTier = tierSelect(values.service_tier, true);
        // modelTier.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
        modelTier.setAttribute("aria-label", "Override service_tier");
        // 更新 inputs.service_tier；采用 modelTier。
        inputs.service_tier = modelTier;
        // tierRow：tier行；此处为 调用 field 的结果。
        const tierRow = field(tr("Processing tier", "处理档位"), "");
        // tierRow.input.replaceWith：调用替换附带操作。
        tierRow.input.replaceWith(modelTier);
        // tierRows.push：按顺序保存新项。
        tierRows.push(tierRow.wrap);
        // box.append：把子节点加入当前容器。
        box.append(tierRow.wrap);
        // showTiers：调用显示Tiers操作。
        showTiers();
        // Request bodies remain opt-in raw JSON; they are never implied to work for every protocol.
        // extra：附加；此处为 调用 field 的结果。
        const extra = field(tr("Extra parameters (Chat only, JSON)", "额外参数（仅 Chat，JSON）"),
          values.request_extra ? JSON.stringify(values.request_extra, null, 2) : "", "textarea");
        // extra.input.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
        extra.input.setAttribute("aria-label", "Override request_extra");
        // 更新 inputs.request_extra；采用 extra.input。
        inputs.request_extra = extra.input;
        // box.prepend：调用prepend操作。
        box.prepend(idField.wrap);
        // box.append：把子节点加入当前容器。
        // 回调：在调用或事件触发时处理下方逻辑。
        box.append(extra.wrap, button(tr("Remove model override", "移除模型覆盖"), () => {
          // removedModelLimits.add：把成员加入去重集合。
          removedModelLimits.add(idField.input.value.trim());
          // box.remove：调用移除操作。
          box.remove();
          void refreshLimits();
          // box.dispatchEvent：广播自定义事件，让其他组件更新各自状态。
          box.dispatchEvent(new Event("input", { bubbles: true }));
          // modelOptions.dispatchEvent：广播自定义事件，让其他组件更新各自状态。
          modelOptions.dispatchEvent(new Event("input", { bubbles: true }));
        }));
        // modelRows.push：按顺序保存新项。
        modelRows.push({ box, id: idField.input, inputs });
        // modelOptions.insertBefore：调用插入之前操作。
        modelOptions.insertBefore(box, addOverride);
      };
      // addOverride：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const addOverride = el("div", "override-add");
      // addOverride.append：把子节点加入当前容器。
      // 回调：在调用或事件触发时处理下方逻辑。
      // modelOptions.dispatchEvent：广播自定义事件，让其他组件更新各自状态。
      addOverride.append(button(tr("Add model override", "添加模型覆盖"), () => {
        // addModel：调用加入模型操作。
        addModel(); modelOptions.dispatchEvent(new Event("input", { bubbles: true }));
      }));
      // modelOptions.append：把子节点加入当前容器。
      modelOptions.append(addOverride);
      // 逐项遍历 Object.entries(values.model_options || {})；读取成员值。
      // id：id；此处为 undefined（没有显式提供值）。 config：配置对象；此处为 undefined（没有显式提供值）。
      // addModel：调用加入模型操作。
      for (const [id, config] of Object.entries(values.model_options || {})) addModel(id, config);
      // connectionState：连接状态；此处为 可重复调用的函数，函数体在调用时才执行。
      // 连接状态：在调用或事件触发时处理下方逻辑。
      const connectionState = () => JSON.stringify([provider.value, authentication.value, fields.api_base.value,
        fields.api_key_env.value, fields.gateway.value, key.value, removeKey]);
      // savedConnection：已保存连接；此处为 调用 connectionState 的结果。 saving：saving；此处为 false。
      let savedConnection = connectionState(), saving = false;
      // choices：choices；此处为 调用 select 的结果。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：picked＝picked。
      const choices = select([["", tr("Choose a model…", "选择模型…")]], "", (picked) => {
        // 按条件 picked 选择处理路径；不满足时继续后续分支。
        if (picked) {
          // 更新 fields.model.value；采用 picked。
          fields.model.value = picked;
          // fields.model.dispatchEvent：广播自定义事件，让其他组件更新各自状态。
          fields.model.dispatchEvent(new Event("input", { bubbles: true }));
          void refreshLimits();
        }
      });
      // choices.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      choices.setAttribute("aria-label", "Available models");
      // available：可用；此处为 调用 card 的结果。
      const available = card(tr("Available models", "可用模型"),
        tr("From this saved connection. You can also type a custom ID below.", "来自当前编辑的已保存连接，也可以在下方填写自定义 ID。"),
        choices);
      // checkCard：检查Card；此处为 按 profile?.id 选择候选值。
      const checkCard = profile?.id ? connectionCheckCard(profile.id, view.session,
        // 回调：在调用或事件触发时处理下方逻辑。
        () => !saving && connectionState() === savedConnection) : null;
      // forgetChoices：forgetChoices；此处为 可重复调用的函数，函数体在调用时才执行。
      // forgetChoices：在调用或事件触发时处理下方逻辑。
      // available.remove：调用移除操作。
      const forgetChoices = () => { available.remove(); checkCard?.updateCheck(); };
      // 逐项遍历 [provider, authentication, fields.api_base, fields.api_key_env, fields.gateway, key；读取成员值。
      // node：当前 DOM 节点；此处为 undefined（没有显式提供值）。
      for (const node of [provider, authentication, fields.api_base, fields.api_key_env, fields.gateway, key]) {
        // node.addEventListener：注册事件处理器，事件发生时才运行回调。
        node.addEventListener("input", forgetChoices);
        // node.addEventListener：注册事件处理器，事件发生时才运行回调。
        node.addEventListener("change", forgetChoices);
      }
      // browse：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
      // 回调：在调用或事件触发时处理下方逻辑。
      const browse = button(tr("Load models", "加载模型列表"), async () => {
        // 按条件 connectionState() !== savedConnection 选择处理路径；不满足时继续后续分支。
        if (connectionState() !== savedConnection) {
          // toast：调用toast操作。
          toast(tr("Save connection changes before loading models.", "请先保存连接配置，再加载模型列表。"));
          // 返回 undefined（没有显式提供值），本次函数调用到此结束。
          return;
        }
        // connection：连接；此处为 savedConnection。
        const connection = savedConnection;
        // 按条件 profile && !profile.id 选择处理路径；不满足时继续后续分支。
        if (profile && !profile.id) {
          // toast：调用toast操作。
          toast(tr("Save this connection before loading models.", "请先保存连接，再加载模型列表。"));
          // 返回 undefined（没有显式提供值），本次函数调用到此结束。
          return;
        }
        // got：已取得；此处为 按 profile 选择候选值。
        const got = profile ? await checkConnection(profile.id, view.session) : await api(withCwd("/api/models"));
        // 按条件 !active(body) || saving || connectionState() !== connection 选择处理路径；不满足时继续后续分支。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        if (!active(body) || saving || connectionState() !== connection) return;
        // 按条件 got.error 选择处理路径；不满足时继续后续分支。
        // 抛出 got.error，交给调用方的错误路径处理。
        if (got.error) throw got.error;
        // 逐项遍历 Object.entries(got.metadata || {})；读取成员值。
        // id：id；此处为 undefined（没有显式提供值）。 info：当前对象的说明信息；此处为 undefined（没有显式提供值）。
        // metadata.set：更新映射或指定状态。
        for (const [id, info] of Object.entries(got.metadata || {})) metadata.set(id, info);
        // choices.replaceChildren：替换容器内容，避免旧节点残留。
        choices.replaceChildren();
        // 逐项遍历 [["", tr("Choose a model…", "选择模型…")], ...got.models.map((id) => [id, id])]；读取成员值。
        // label：用于显示的简短标签；此处为 undefined（没有显式提供值）。
        // 更新 option.value；采用 id。
        // choices.append：把子节点加入当前容器。
        for (const [id, label] of [["", tr("Choose a model…", "选择模型…")],
          // 回调：在调用或事件触发时处理下方逻辑。 参数：id＝id。
          ...got.models.map((id) => [id, id])]) {
          // option：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
          const option = el("option", "", label); option.value = id; choices.append(option);
        }
        // 按条件 got.models.length 选择处理路径；不满足时继续后续分支。
        // model.before：调用之前操作。
        if (got.models.length) model.before(available);
        else {
          // available.remove：调用移除操作。
          available.remove();
          // toast：调用toast操作。
          toast(tr("No models listed. You can still enter a custom ID.", "服务未返回模型列表，仍可手动填写模型 ID。"));
        }
      });
      // a link under the field it fills, so the box lines up with every other box
      // 更新 browse.className；采用 文本 "link-btn load-models"。
      browse.className = "link-btn load-models";
      // model.querySelector(".what").append：把子节点加入当前容器。
      model.querySelector(".what").append(browse);
      // save：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
      // 回调：在调用或事件触发时处理下方逻辑。
      const save = button(profile ? tr("Save", "保存") : tr("Save defaults", "保存默认配置"), async () => {
        // selectedModel：已选模型；此处为 调用 fields.model.value.trim 的结果。
        const selectedModel = fields.model.value.trim();
        await refreshLimits();
        // 按条件 fields.model.value.trim() !== selectedModel 选择处理路径；不满足时继续后续分支。
        // 抛出 new Error(tr( "The selected model changed. Review its limits and save again.", "所选模，交给调用方的错误路径处理。
        if (fields.model.value.trim() !== selectedModel) throw new Error(tr(
          "The selected model changed. Review its limits and save again.", "所选模型已更改，请确认限额后重新保存。"));
        // next：下一项；此处为 按字段组织的对象。
        const next = { provider: provider.value, auth: authentication.value };
        // Preserve advanced image budgets that have no dedicated form field.
        // 按条件 values.image_max_bytes 选择处理路径；不满足时继续后续分支。
        // 更新 next.image_max_bytes；采用 values.image_max_bytes。
        if (values.image_max_bytes) next.image_max_bytes = values.image_max_bytes;
        // 按条件 !modelOnly 选择处理路径；不满足时继续后续分支。
        // 更新 next.unbounded_connection_retries；采用 network。
        if (!modelOnly) next.unbounded_connection_retries = network;
        // overrides：本次调用覆盖默认配置的键值；此处为 调用 Object.create 的结果。
        const overrides = Object.create(null);
        // 逐项遍历 modelRows.filter((r) => r.box.isConnected)；读取成员值。
        // entry：当前记录；此处为 undefined（没有显式提供值）。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：r＝当前记录或红色通道。
        for (const entry of modelRows.filter((r) => r.box.isConnected)) {
          // id：id；此处为 调用 entry.id.value.trim 的结果。
          const id = entry.id.value.trim();
          // 按条件 !id || Object.hasOwn(overrides, id) 选择处理路径；不满足时继续后续分支。
          // 抛出 new Error(tr( "Each override needs a unique model ID.", "每项覆盖需要填写不重复的模型 ID。"))，交给调用方的错误路径处理。
          if (!id || Object.hasOwn(overrides, id)) throw new Error(tr(
            "Each override needs a unique model ID.", "每项覆盖需要填写不重复的模型 ID。"));
          // 更新 overrides[id]；采用 按字段组织的对象。
          overrides[id] = {};
          // bytes：字节；此处为 values.model_options?.[id]?.image_max_bytes。
          const bytes = values.model_options?.[id]?.image_max_bytes;
          // 按条件 bytes 选择处理路径；不满足时继续后续分支。
          // 更新 overrides[id].image_max_bytes；采用 bytes。
          if (bytes) overrides[id].image_max_bytes = bytes;
          // 逐项遍历 Object.entries(entry.inputs)；读取成员值。
          // key：查找键；此处为 undefined（没有显式提供值）。 input：输入；此处为 undefined（没有显式提供值）。
          for (const [key, input] of Object.entries(entry.inputs)) {
            // value：当前待处理的值；此处为 调用 input.value.trim 的结果。
            const value = input.value.trim();
            // 按条件 !value || (key === "service_tier" && provider.value !== "openai-responses") 选择处理路径；不满足时继续后续分支。
            // 跳过本次剩余处理，进入下一次循环。
            if (!value || (key === "service_tier" && provider.value !== "openai-responses")) continue;
            // 按条件 key === "request_extra" 选择处理路径；不满足时继续后续分支。
            // 更新 overrides[id][key]；采用 按 ["reasoning_effort", "service_tier"].includes(key) 选择候选值。
            if (key === "request_extra") {
              // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
              // 更新 overrides[id][key]；采用 调用 JSON.parse 的结果。
              try { overrides[id][key] = JSON.parse(value); }
              // 抛出 new Error(tr("Extra parameters must be valid JSON.", "额外参数必须是有效 JSON。"))，交给调用方的错误路径处理。
              catch { throw new Error(tr("Extra parameters must be valid JSON.", "额外参数必须是有效 JSON。")); }
            } else overrides[id][key] = ["reasoning_effort", "service_tier"].includes(key) ? value : Number(value);
          }
        }
        // 逐项遍历 Object.entries(fields)；读取成员值。
        // name：当前名称；此处为 undefined（没有显式提供值）。 node：当前 DOM 节点；此处为 undefined（没有显式提供值）。
        for (const [name, node] of Object.entries(fields)) {
          // typed：typed；此处为 按 name === "service_tier" && provider.value !== "openai-responses" 选择候选值。
          const typed = name === "service_tier" && provider.value !== "openai-responses" ? "" : node.value.trim();
          // automatic：automatic；此处为 automaticLimits.has(name) && typed === automaticLimits.get(name)。
          const automatic = automaticLimits.has(name) && typed === automaticLimits.get(name);
          // 按条件 automatic || scopedLimits.has(name) && selectedModel 选择处理路径；不满足时继续后续分支。
          // 按条件 ["gateway", "request_extra", "shell_environment_policy"].includes(name) && typed 选择处理路径；不满足时继续后续分支
          // 。
          // 更新 next[name]；采用 按 !typed 选择候选值。
          if (automatic || scopedLimits.has(name) && selectedModel) {
            // Edits to a suggested limit must change that model's value, not a lower-priority connection default.
            // 按条件 selectedModel && typed 选择处理路径；不满足时继续后续分支。
            // 按条件 selectedModel && overrides[selectedModel] && !automatic 选择处理路径；不满足时继续后续分支。
            if (selectedModel && typed) {
              // 更新 overrides[selectedModel]；采用 按字段组织的对象。
              overrides[selectedModel] ||= {};
              // 按条件 automatic 选择处理路径；不满足时继续后续分支。
              // 更新 overrides[selectedModel][name]；采用 调用 Number 的结果。
              if (automatic) overrides[selectedModel][name] ??= Number(typed);
              else overrides[selectedModel][name] = Number(typed);
            } else if (selectedModel && overrides[selectedModel] && !automatic) {
              delete overrides[selectedModel][name];
              // 按条件 !Object.keys(overrides[selectedModel]).length 选择处理路径；不满足时继续后续分支。
              if (!Object.keys(overrides[selectedModel]).length) delete overrides[selectedModel];
            }
            // 更新 next[name]；采用 null。
            next[name] = null;
          } else if (["gateway", "request_extra", "shell_environment_policy"].includes(name) && typed) {
            // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
            // 抛出 new Error(tr(`${name} must be a JSON object.`, `${name} 必须是 JSON 对象。`))，交给调用方的错误路径处理。
            try {
              // 更新 next[name]；采用 调用 JSON.parse 的结果。
              next[name] = JSON.parse(typed);
              // 按条件 !next[name] || Array.isArray(next[name]) || typeof next[name] !== "object" 选择处理路径；不满足时继续后续分支。
              // 抛出 new Error()，交给调用方的错误路径处理。
              if (!next[name] || Array.isArray(next[name]) || typeof next[name] !== "object") throw new Error();
            } catch { throw new Error(tr(`${name} must be a JSON object.`, `${name} 必须是 JSON 对象。`)); }
          } else next[name] = !typed ? null : numbers.has(name) ? Number(typed) : typed;
        }
        // 更新 next.model_options；采用 按 Object.keys(overrides).length 选择候选值。
        next.model_options = Object.keys(overrides).length ? overrides : null;
        const name = next.gateway?.api_key_env || next.api_key_env
          || (next.provider === "anthropic" ? "ANTHROPIC_API_KEY" : "OPENAI_API_KEY");
        // 按条件 key.value && !/^[A-Z_][A-Z0-9_]{0,100}$/.test(name) 选择处理路径；不满足时继续后续分支。
        if (key.value && !/^[A-Z_][A-Z0-9_]{0,100}$/.test(name)) {
          // 抛出 new Error(tr("Use an uppercase key variable, such as CUSTOM_API_KEY.", "请使用大写密钥变量名，，交给调用方的错误路径处理。
          throw new Error(tr("Use an uppercase key variable, such as CUSTOM_API_KEY.",
            "请使用大写密钥变量名，例如 CUSTOM_API_KEY。"));
        }
        // 按条件 authentication.value === "chatgpt" && (next.provider !== "openai-responses" || next 选择处理路径；不满足时继续后续分
        // 支。
        if (authentication.value === "chatgpt" && (next.provider !== "openai-responses" || next.gateway
            || next.api_base && next.api_base.replace(/\/+$/, "") !== "https://api.openai.com/v1")) {
          // 抛出 new Error(tr("ChatGPT sign-in is only for the official OpenAI Responses endpoint.",，交给调用方的错误路径处理。
          throw new Error(tr("ChatGPT sign-in is only for the official OpenAI Responses endpoint.",
            "ChatGPT 登录仅用于 OpenAI 官方 Responses 接口。"));
        }
        // Lock the submitted draft so a late refresh cannot discard edits made during the save.
        // the whole page, Models' way back included, not only the form
        // lock：互斥锁；此处为 body.closest(".connections-panel") || body。
        let lock = body.closest(".connections-panel") || body;
        // 更新 lock；采用 lock.parentElement?.closest("[data-section]") || lock。
        lock = lock.parentElement?.closest("[data-section]") || lock;
        // controls：controls；此处为 调用 [...lock.querySelectorAll("input, select, textarea, button")] .map 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：node＝当前 DOM 节点。
        const controls = [...lock.querySelectorAll("input, select, textarea, button")]
          .map((node) => [node, node.disabled]);
        // 逐项遍历 controls；读取成员值。
        // 更新 node.disabled；采用 true。
        for (const [node] of controls) node.disabled = true;
        // 更新 saving；采用 true。
        saving = true;
        // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
        try {
          // result：处理结果；此处为 undefined（没有显式提供值）。
          let result;
          // 按条件 profile 选择处理路径；不满足时继续后续分支。
          if (profile) {
            // 更新 result；采用 等待 post("connection", { id: profile.id || null, name: profileName.value, config: next,
            // 完成后的结果。
            result = await post("connection", { id: profile.id || null, name: profileName.value,
              config: next, key: key.value || null, remove_key: removeKey, default: makeDefault });
            // 更新 key.value；采用 文本 ""。
            key.value = "";
          } else await post("advanced", { values: next });
          // 按条件 !profile && key.value 选择处理路径；不满足时继续后续分支。
          if (!profile && key.value) {
            // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
            try { await post("endpoint-key", { name, key: key.value }); }
            // 捕获异常；error 保留本次失败原因。
            // 抛出 new Error(tr("Defaults saved, but the key was not saved: ", "默认配置已保存，但密钥保存失败：") + e，交给调用方的错误路径处理。
            catch (error) { throw new Error(tr("Defaults saved, but the key was not saved: ",
              "默认配置已保存，但密钥保存失败：") + error.message); }
            // 更新 key.value；采用 文本 ""。
            key.value = "";
          }
          // 更新 savedConnection；采用 调用 connectionState 的结果。
          savedConnection = connectionState();
          await loadOverview();
          // 按条件 !view.session 选择处理路径；不满足时继续后续分支。
          // 更新 view.models；采用 null。
          // drawModel：调用绘制模型操作。
          // log.replaceChildren：替换容器内容，避免旧节点残留。
          if (!view.session) { view.models = null; drawModel(); log.replaceChildren(welcome()); }
          // 按条件 options.saved 选择处理路径；不满足时继续后续分支。
          if (options.saved) await options.saved(result);
          // toast：调用toast操作。
          toast(profile && !options.isDefault && !makeDefault ? tr("Connection saved", "连接已保存")
            : tr("Defaults saved for new conversations", "已保存新会话默认值"));
        } finally {
          // 更新 saving；采用 false。
          saving = false;
          // 逐项遍历 controls；读取成员值。
          // node：当前 DOM 节点；此处为 undefined（没有显式提供值）。 disabled：已禁用；此处为 undefined（没有显式提供值）。
          // 更新 node.disabled；采用 disabled。
          for (const [node, disabled] of controls) node.disabled = disabled;
        }
      }, "ink");
      // identity：身份标识；此处为 空数组。
      const identity = [];
      // 按条件 options.presets 选择处理路径；不满足时继续后续分支。
      if (options.presets) {
        // presets：presets；此处为 调用 select 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
        const presets = select(options.presets.map((p) => [p.id, p.name]), profile.preset || "custom");
        // presets.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
        presets.setAttribute("aria-label", "Service preset");
        // presets.addEventListener：注册事件处理器，事件发生时才运行回调。
        // 回调：在调用或事件触发时处理下方逻辑。
        presets.addEventListener("change", guard(async () => {
          // 按条件 !await options.pickPreset(presets.value) 选择处理路径；不满足时继续后续分支。
          // 更新 presets.value；采用 profile.preset || "custom"。
          if (!await options.pickPreset(presets.value)) presets.value = profile.preset || "custom";
        }));
        // identity.push：按顺序保存新项。
        identity.push(card(tr("Service", "服务"), tr("A known service, or any compatible endpoint.",
          "选择已知服务，或任意兼容接口。"), presets));
      }
      // 按条件 profile 选择处理路径；不满足时继续后续分支。
      // identity.push：按顺序保存新项。
      if (profile) identity.push(card(tr("Name", "名称"), "", profileName));
      // forNew：用于新建；此处为 按 profile && !profile.id 选择候选值。
      const forNew = profile && !profile.id ? [card(tr("Use for new conversations", "用于新会话"), "",
        // 回调：在调用或事件触发时处理下方逻辑。 参数：on＝响应。
        // 更新 makeDefault；采用 on。
        toggle(false, (on) => { makeDefault = on; }, tr("Use for new conversations", "用于新会话")))] : [];
      // A key means nothing to a ChatGPT sign-in or to a local server without authentication.
      // showKey：显示键；此处为 可重复调用的函数，函数体在调用时才执行。
      // 显示键：在调用或事件触发时处理下方逻辑。
      const showKey = () => {
        // 更新 keyCard.hidden；采用 provider.value === "copilot" || (Boolean(profile) && ["chatgpt", "none"].includes(a
        // 。
        keyCard.hidden = provider.value === "copilot" || (Boolean(profile)
          && ["chatgpt", "none"].includes(authentication.value));
      };
      // authentication.addEventListener：注册事件处理器，事件发生时才运行回调。
      authentication.addEventListener("change", showKey);
      // showKey：调用显示键操作。
      showKey();
      // 按条件 modelOnly 选择处理路径；不满足时继续后续分支。
      if (modelOnly) {
        // body.replaceChildren：替换容器内容，避免旧节点残留。
        body.replaceChildren(...identity, ...(checkCard ? [checkCard] : []), model, ...budgets, limitNote,
          effort, tierCard, keyCard, ...forNew, signInHint,
          disclosure(tr("Endpoint and authentication", "接口与认证"), ...connection, ...requestFields),
          disclosure(tr("Per-model overrides", "单模型覆盖"), modelOptions),
          actions("", ...(options.footer || []), save));
      }
      // 按条件 profile && !profile.id && profile.preset === "custom" 选择处理路径；不满足时继续后续分支。
      // 更新 body.querySelector("details").open；采用 true。
      if (profile && !profile.id && profile.preset === "custom") body.querySelector("details").open = true;
      void refreshLimits();
    },
    // skills：在调用或事件触发时处理下方逻辑。 参数：body＝请求、响应或文档正文。
    // 更新 upload.type；采用 文本 "file"。
    // 更新 upload.accept；采用 文本 ".md,text/markdown"。
    // 更新 upload.hidden；采用 true。
    async skills(body) {
      // data：本次读写的数据；此处为 等待 request("skills") 完成后的结果。
      const data = await request("skills");
      // 按条件 !active(body) 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!active(body)) return;
      // a skill's own words for what it is for, from the description line of its front matter
      // about：说明；此处为 可重复调用的函数，函数体在调用时才执行。
      // 说明：在调用或事件触发时处理下方逻辑。 参数：words＝单词集合。
      const about = (words) => ((words || "").match(/^description:\s*["']?(.+?)["']?\s*$/m) || [])[1] || "";
      // name：当前名称；此处为 调用 textBox 的结果。 content：消息或文件内容；此处为 调用 field 的结果。
      const name = textBox("", "text", "release-notes"), content = field("SKILL.md", "", "textarea");
      // name.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      name.setAttribute("aria-label", tr("Skill name", "技能名称"));
      // 更新 content.input.rows；采用 14。
      content.input.rows = 14;
      // 更新 content.input.placeholder；采用 文本 "---\nname: release-notes\ndescription: Write。
      content.input.placeholder = "---\nname: release-notes\ndescription: Write release notes from the git log\n---\n";
      // editing：editing；此处为 false。
      let editing = false;
      // sheet：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const sheet = el("div", "settings-block skill-editor");
      // 更新 sheet.hidden；采用 true。
      sheet.hidden = true;
      // edit：编辑；此处为 可重复调用的函数，函数体在调用时才执行。
      // 编辑：在调用或事件触发时处理下方逻辑。 参数：skill＝skill。
      // 更新 content.input.value；采用 按 skill 选择候选值。
      // 更新 editing；采用 调用 Boolean 的结果。
      const edit = (skill) => {
        // 更新 name.value；采用 按 skill 选择候选值。
        name.value = skill ? skill.name : ""; content.input.value = skill ? skill.text : ""; editing = Boolean(skill);
        // 更新 sheet.hidden；采用 false。
        sheet.hidden = false;
        // (skill ? content.input : name).focus：把键盘焦点移到目标控件。
        (skill ? content.input : name).focus();
      };
      // upload：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const upload = el("input"); upload.type = "file"; upload.accept = ".md,text/markdown"; upload.hidden = true;
      // upload.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      upload.setAttribute("aria-label", "Import SKILL.md");
      // upload.addEventListener：注册事件处理器，事件发生时才运行回调。
      // 回调：在调用或事件触发时处理下方逻辑。
      // 按条件 !file 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      upload.addEventListener("change", guard(async () => {
        // file：当前文件；此处为 upload.files[0]。
        const file = upload.files[0]; if (!file) return;
        // 按条件 file.size > 1e6 选择处理路径；不满足时继续后续分支。
        // 抛出 new Error("Skill files are limited to 1 MB.")，交给调用方的错误路径处理。
        if (file.size > 1e6) throw new Error("Skill files are limited to 1 MB.");
        // edit：调用编辑操作。
        edit(null);
        // 更新 content.input.value；采用 等待 file.text() 完成后的结果。
        content.input.value = await file.text();
        // 更新 name.value；采用 (about(content.input.value) && (content.input.value.match(/^name:\s*(.+)$/m) || [])。
        name.value = (about(content.input.value) && (content.input.value.match(/^name:\s*(.+)$/m) || [])[1]?.trim())
          || file.name.replace(/\.md$/i, "").replace(/^SKILL$/i, "");
        // 更新 upload.value；采用 文本 ""。
        upload.value = "";
      }));
      // rows：屏幕行数或展示行集合；此处为 调用 data.items.map 的结果。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：skill＝skill。
      const rows = data.items.map((skill) => card(skill.name, about(skill.text) || short(skill.path),
        // 回调：在调用或事件触发时处理下方逻辑。
        button(tr("Edit", "编辑"), () => edit(skill)),
        // 回调：在调用或事件触发时处理下方逻辑。
        button(tr("Remove…", "移除…"), async () => {
          // 按条件 await danger("Remove skill?", skill.name, "Remove") 选择处理路径；不满足时继续后续分支。
          if (await danger("Remove skill?", skill.name, "Remove")) {
            await post("skill", { name: skill.name, remove: true, confirm: true }); await open("skills");
          }
        }, "danger")));
      // nameRow：名称行；此处为 调用 card 的结果。
      const nameRow = card(tr("Name", "名称"), tr("Letters, digits and dashes", "字母、数字和连字符"), name);
      // sheet.append：把子节点加入当前容器。
      sheet.append(el("h3", "", tr("Write a skill", "编写技能")), nameRow, content.wrap,
        actions(tr("Review a skill before you save it: conversations follow it.", "保存前请检查：会话会照做。"),
          // 回调：在调用或事件触发时处理下方逻辑。
          // 更新 sheet.hidden；采用 true。
          button(tr("Cancel", "取消"), () => { sheet.hidden = true; }, "quiet-btn"),
          // 回调：在调用或事件触发时处理下方逻辑。
          // toast：调用toast操作。
          button(tr("Save skill", "保存技能"), async () => {
            // exists：exists；此处为 调用 data.items.some 的结果。
            // 回调：在调用或事件触发时处理下方逻辑。 参数：s＝当前字符串或状态对象。
            const exists = data.items.some((s) => s.name === name.value.trim());
            // 按条件 exists && !editing && !await danger("Replace skill?", "New conversations can discov 选择处理路径；不满足时继
            // 续后续分支。
            // 返回 undefined（没有显式提供值），本次函数调用到此结束。
            if (exists && !editing && !await danger("Replace skill?", "New conversations can discover these "
              + "instructions.", "Replace")) return;
            await post("skill", { name: name.value.trim(), text: content.input.value, replace: editing || exists });
            await open("skills"); toast("Skill saved");
          }, "ink")));
      // body.replaceChildren：替换容器内容，避免旧节点残留。
      // 回调：在调用或事件触发时处理下方逻辑。
      body.replaceChildren(heading(tr("Your skills", "你的技能"),
        // 回调：在调用或事件触发时处理下方逻辑。
        button(tr("Import…", "导入…"), () => upload.click()), button(tr("New skill", "新建技能"), () => edit(null))),
      ...rows, ...(rows.length ? [] : [el("div", "card empty", tr("No skills yet. Write one, or import a SKILL.md.",
        "还没有技能。新建一个，或导入 SKILL.md。"))]), upload, sheet);
    },
    // appearance：在调用或事件触发时处理下方逻辑。 参数：body＝请求、响应或文档正文。
    // fontSize.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    async appearance(body) {
      // body.replaceChildren：替换容器内容，避免旧节点残留。
      body.replaceChildren();
      // the theme is kept by the server (every page and window shares it); the rest below is this browser's
      // themeNow：主题当前时刻；此处为 按 ["light", "dark"].includes(document.documentElement.dataset.theme) 选择候选值。
      const themeNow = ["light", "dark"].includes(document.documentElement.dataset.theme)
        ? document.documentElement.dataset.theme : "system";
      // change：change；此处为 可重复调用的函数，函数体在调用时才执行。
      // change：在调用或事件触发时处理下方逻辑。 参数：key＝查找键；v＝遍历时对应的值。
      // 更新 prefs[key]；采用 v。
      // keep：调用保留操作。
      // applyAppearance：调用applyAppearance操作。
      const change = (key, v) => { prefs[key] = v; keep("freehand.appearance", prefs); applyAppearance(); };
      // font：font；此处为 调用 select 的结果。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：v＝遍历时对应的值。
      const font = select([["system", tr("System", "系统")], ["serif", tr("Serif", "衬线")],
        ["mono", tr("Monospace", "等宽")]], prefs.font, (v) => change("font", v));
      // a size to pick from a list, as in the system's own settings, not a number to type and check
      // px：px；此处为 调用 Math.min 的结果。
      const px = Math.min(22, Math.max(12, Number(prefs.size) || 14));
      // sizes：sizes；此处为 调用 [...new Set([12, 13, 14, 15, 16, 17, 18, 20, 22, px])].sort 的结果。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：a＝第一个操作数或当前对象；b＝第二个操作数或当前对象。
      const sizes = [...new Set([12, 13, 14, 15, 16, 17, 18, 20, 22, px])].sort((a, b) => a - b);
      // fontSize：font大小；此处为 调用 select 的结果。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：v＝遍历时对应的值。
      const fontSize = select(sizes.map((n) => [String(n), `${n} px`]), String(px), (v) => change("size", Number(v)));
      // language：language；此处为 调用 select 的结果。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：v＝遍历时对应的值。
      const language = select([["en", "English"], ["zh", "简体中文"]], prefs.language, (v) => change("language", v));
      // font.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      font.setAttribute("aria-label", "Font"); fontSize.setAttribute("aria-label", "Font size");
      // language.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      language.setAttribute("aria-label", "Language");
      // body.append：把子节点加入当前容器。
      body.append(el("h3", "", tr("Appearance", "外观")),
        // 回调：在调用或事件触发时处理下方逻辑。 参数：choice＝选项。
        card(tr("Theme", "主题"), tr("System follows your computer's light or dark setting",
          "“系统”跟随电脑的浅色或深色设置"), seg([["system", tr("System", "系统"), "monitor"],
          ["light", tr("Light", "浅色"), "sun"], ["dark", tr("Dark", "深色"), "moon"]], themeNow, async (choice) => {
          // applyTheme：调用apply主题操作。
          applyTheme(choice);                           // at once, before the server has it
          // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
          try { await api("/api/settings", { key: "web_theme", value: choice, ...locationBody() }); }
          // 捕获异常；err 保留本次失败原因。
          // toast：调用toast操作。
          catch (err) { toast(err.message); }
          // 按条件 active(body) 选择处理路径；不满足时继续后续分支。
          // open：调用打开操作。
          if (active(body)) open("appearance");
        })),
        card(tr("Density", "密度"), tr("Room between lines of lists and messages", "列表与消息的间距"),
          seg([["comfortable", tr("Comfortable", "舒适")], ["compact", tr("Compact", "紧凑")]], prefs.density,
            // 回调：在调用或事件触发时处理下方逻辑。 参数：v＝遍历时对应的值。
            // change：调用change操作。
            // open：调用打开操作。
            (v) => { change("density", v); open("appearance"); })),
        el("h3", "", tr("Text", "文字")),
        card(tr("Font", "字体"), tr("Of conversations and the message box", "用于对话与输入框"), font),
        card(tr("Font size", "字号"), "", fontSize),
        el("h3", "", tr("Language", "语言")),
        card(tr("Language", "语言"), tr("Of Freehand's own words; the model answers in yours", "界面语言；模型会用你的语言回答"),
          language));
    },
    // shortcuts：在调用或事件触发时处理下方逻辑。 参数：body＝请求、响应或文档正文。
    async shortcuts(body) {
      // body.replaceChildren：替换容器内容，避免旧节点残留。
      body.replaceChildren();
      // bindings：bindings；此处为 调用 recall 的结果。
      const bindings = recall("freehand.keybindings", {});
      // 逐项遍历 Object.entries(defaultKeys)；读取成员值。
      // id：id；此处为 undefined（没有显式提供值）。 fallback：读取失败或缺失时的备用值；此处为 undefined（没有显式提供值）。
      for (const [id, fallback] of Object.entries(defaultKeys)) {
        // title：界面标题；此处为 { new: tr("New conversation", "新建会话"), switcher: tr("Go anywhere", "快速跳转"), setting。
        const title = { new: tr("New conversation", "新建会话"), switcher: tr("Go anywhere", "快速跳转"),
          settings: tr("Settings", "设置"), sidebar: tr("Show or hide the sidebar", "显示或隐藏侧边栏"),
          terminal: tr("Terminal", "终端"), panel: tr("Side panel", "侧边面板"), files: tr("Files", "文件"),
          git: "Git", tasks: tr("Activity", "活动"), health: tr("About", "关于") }[id] || label(id);
        // bind：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。
        const bind = button(pretty(bindings[id] || fallback), () => {
          // 更新 bind.textContent；采用 调用 tr 的结果。
          bind.textContent = tr("Press keys…", "请按键…");
          // bind.classList.add：把成员加入去重集合。
          bind.classList.add("recording");
          // 更新 recordingKey；采用 true。
          recordingKey = true;
          // capture：冻结；此处为 可重复调用的函数，函数体在调用时才执行。
          // 冻结：在调用或事件触发时处理下方逻辑。 参数：e＝当前事件或异常。
          // e.stopImmediatePropagation：调用停止ImmediatePropagation操作。
          // keep：调用保留操作。
          // 更新 bind.textContent；采用 调用 pretty 的结果。
          // syncKeys：调用sync键操作。
          const capture = (e) => {
            // e.preventDefault：阻止浏览器默认行为，由当前处理器接管。
            e.preventDefault(); e.stopImmediatePropagation();
            // 按条件 ["Meta", "Control", "Alt", "Shift"].includes(e.key) 选择处理路径；不满足时继续后续分支。
            // 返回 undefined（没有显式提供值），本次函数调用到此结束。
            if (["Meta", "Control", "Alt", "Shift"].includes(e.key)) return;
            // document.removeEventListener：移除事件处理器，避免重复响应或资源泄漏。
            document.removeEventListener("keydown", capture, true);
            // 更新 recordingKey；采用 false。
            recordingKey = false;
            // bind.classList.remove：调用移除操作。
            bind.classList.remove("recording");
            // 按条件 !active(body) 选择处理路径；不满足时继续后续分支。
            // 返回 undefined（没有显式提供值），本次函数调用到此结束。
            if (!active(body)) return;
            // 按条件 e.key === "Escape" 选择处理路径；不满足时继续后续分支。
            // 更新 bind.textContent；采用 调用 pretty 的结果。
            // 返回 undefined（没有显式提供值），本次函数调用到此结束。
            if (e.key === "Escape") { bind.textContent = pretty(bindings[id] || fallback); return; }
            // combo：combo；此处为 调用 chord 的结果。
            const combo = chord(e);
            // 按条件 !(e.altKey || e.ctrlKey || e.metaKey) || e.key.length !== 1 || ["Mod+Q", "Mod+W", " 选择处理路径；不满足时继
            // 续后续分支。
            // 回调：在调用或事件触发时处理下方逻辑。 参数：k＝遍历时的键或位置；v＝遍历时对应的值。
            // 返回 undefined（没有显式提供值），本次函数调用到此结束。
            if (!(e.altKey || e.ctrlKey || e.metaKey) || e.key.length !== 1
              || ["Mod+Q", "Mod+W", "Mod+R", "Mod+L", "Mod+T", "Mod+C", "Mod+V", "Mod+X", "Mod+Z", "Mod+A"]
                .includes(combo)
              || Object.entries({ ...defaultKeys, ...bindings }).some(([k, v]) => k !== id && v === combo)) {
              // toast：调用toast操作。
              toast("Choose a unique modified shortcut. Editing and system shortcuts are reserved.");
              // 更新 bind.textContent；采用 调用 pretty 的结果。
              bind.textContent = pretty(bindings[id] || fallback); return;
            }
            // 更新 bindings[id]；采用 combo。
            bindings[id] = combo; keep("freehand.keybindings", bindings); bind.textContent = pretty(combo); syncKeys();
          };
          // document.addEventListener：注册事件处理器，事件发生时才运行回调。
          document.addEventListener("keydown", capture, true);
        }, "keys-button");
        // 更新 bind.dataset.combo；采用 bindings[id] || fallback。
        bind.dataset.combo = bindings[id] || fallback;
        // 更新 bind.title；采用 调用 tr 的结果。
        bind.title = tr("Choose, then press the new keys. Esc keeps this one.", "点击后按下新的组合键，Esc 保持不变。");
        // body.append：把子节点加入当前容器。
        body.append(card(title, "", bind));
      }
      // body.append：把子节点加入当前容器。
      // 回调：在调用或事件触发时处理下方逻辑。
      // keep：调用保留操作。
      // open：调用打开操作。
      body.append(actions("", button(tr("Restore defaults", "恢复默认"), () => { keep("freehand.keybindings", {});
        // syncKeys：调用sync键操作。
        syncKeys(); open("shortcuts"); }, "quiet-btn")));
    },
    // health：在调用或事件触发时处理下方逻辑。 参数：body＝请求、响应或文档正文。
    async health(body) {
      // data：本次读写的数据；此处为 等待 request("health") 完成后的结果。
      const data = await request("health");
      // 按条件 !active(body) 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!active(body)) return;
      // draftError：draft错误；此处为 window.freehandStorage?.error。
      const draftError = window.freehandStorage?.error;
      // help：help；此处为 空数组。
      const help = [];
      // help.push：按顺序保存新项。
      help.push(card(tr("Diagnostics", "诊断信息"), tr("The service's state for a bug report, without your files or "
        + "keys", "用于反馈问题的服务状态，不含文件与密钥"), button(tr("Copy diagnostics", "复制诊断信息"),
        // 回调：在调用或事件触发时处理下方逻辑。
        () => copy(JSON.stringify({ ...data, home: "[local user directory]", origin: location.origin,
          draft_error: window.freehandStorage?.error || null }, null, 2)))));
      // help.push：按顺序保存新项。
      // 回调：在调用或事件触发时处理下方逻辑。
      // saveDrafts：调用保存Drafts操作。
      // toast：调用toast操作。
      // 更新 link.href；采用 调用 URL.createObjectURL 的结果。
      // 更新 link.download；采用 文本 "freehand-draft.json"。
      // setTimeout：调用设置超时操作。
      help.push(card(tr("The message box", "输入框"), tr("What you are writing is saved as you type",
        "输入的内容会随时保存"), button(tr("Flush drafts", "立即保存草稿"), async () => {
        // keepDraft：调用保留Draft操作。
        keepDraft(); saveDrafts(); await window.freehandStorage.flush(); toast(tr("Drafts saved", "草稿已保存"));
      }), button(tr("Export current draft", "导出当前草稿"), () => {
        // blob：blob；此处为 创建 Blob 实例。
        const blob = new Blob([JSON.stringify({ text: input.value, files: view.files, images: view.images },
          null, 2)], { type: "application/json" });
        // link：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const link = el("a"); link.href = URL.createObjectURL(blob); link.download = "freehand-draft.json";
        // link.click：调用click操作。
        link.click(); setTimeout(() => URL.revokeObjectURL(link.href), 5000);
      })));
      // 按条件 desktop?.restartService 选择处理路径；不满足时继续后续分支。
      // help.push：按顺序保存新项。
      // 回调：在调用或事件触发时处理下方逻辑。
      if (desktop?.restartService) help.push(card(tr("Restart the service", "重启服务"), tr("Running turns stop a "
        + "restart. Terminals close; conversations and drafts are kept.", "运行中的任务会阻止重启。终端会关闭，会话与草稿"
        + "会保留。"), button(tr("Restart service…", "重启服务…"), async () => {
        // 按条件 await danger("Restart local service?", "Running agent tasks block restart. Local te 选择处理路径；不满足时继续后续分
        // 支。
        // saveDrafts：调用保存Drafts操作。
        if (await danger("Restart local service?", "Running agent tasks block restart. Local terminals will be "
          + "closed. Conversations and saved drafts are kept.", "Restart")) {
          // keepDraft：调用保留Draft操作。
          keepDraft(); saveDrafts(); await window.freehandStorage.flush(); await desktop.restartService();
        }
      })));
      // 按条件 desktop?.checkUpdates 选择处理路径；不满足时继续后续分支。
      // help.push：按顺序保存新项。
      if (desktop?.checkUpdates) help.push(card(tr("Updates", "更新"), "", button(tr("Check for updates", "检查更新"),
        // 回调：在调用或事件触发时处理下方逻辑。
        // result：处理结果；此处为 等待 desktop.checkUpdates() 完成后的结果。
        // toast：调用toast操作。
        async () => { const result = await desktop.checkUpdates(); toast(result.message); })));
      // config：配置对象；此处为 调用 card 的结果。
      const config = card(tr("Configuration", "配置"), data.config_ok ? "" : data.config_error,
        value(data.config_ok ? tr("Valid", "有效") : tr("Invalid", "无效")));
      // 按条件 !data.config_ok 选择处理路径；不满足时继续后续分支。
      // config.append：把子节点加入当前容器。
      // 回调：在调用或事件触发时处理下方逻辑。
      if (!data.config_ok) config.append(button(tr("Back up and reset…", "备份并重置…"), async () => {
        // 按条件 await danger("Reset invalid configuration?", "The original file is backed up, never 选择处理路径；不满足时继续后续分
        // 支。
        // toast：调用toast操作。
        // open：调用打开操作。
        if (await danger("Reset invalid configuration?", "The original file is backed up, never discarded.",
          "Back up & reset")) {
          // done：是否完成或已完成对象；此处为 等待 post("repair-config", { confirm: true }) 完成后的结果。
          const done = await post("repair-config", { confirm: true }); toast(`Backup: ${done.backup}`); open("health");
        }
      }, "danger"));
      // body.replaceChildren：替换容器内容，避免旧节点残留。
      body.replaceChildren(el("h3", "", tr("Local service", "本机服务")),
        card(tr("Status", "状态"), tr(`Started ${new Date(data.started * 1000).toLocaleString()}`,
          `启动于 ${new Date(data.started * 1000).toLocaleString()}`), value(data.busy ? tr("Working", "运行中")
          : tr("Healthy · idle", "正常 · 空闲"))),
        card(tr("Process", "进程"), "", value(`PID ${data.pid}`)),
        card("Git", "", value(data.git ? tr("Available", "可用") : tr("Not found", "未找到"))),
        card(tr("Storage", "存储"), tr(`${size(data.ui_bytes)} of interface data · ${data.terminals} terminals`,
          `界面数据 ${size(data.ui_bytes)} · ${data.terminals} 个终端`), value(tr(`${size(data.disk_free)} free`,
          `剩余 ${size(data.disk_free)}`))),
        config,
        ...(draftError ? [text(draftError, "lede warn")] : []),
        el("h3", "", tr("Help", "帮助")), ...help);
    },
  };

  // chord：在调用或事件触发时处理下方逻辑。 参数：e＝当前事件或异常。
  function chord(e) {
    // key：查找键；此处为 按 /^Key[A-Z]$/.test(e.code || "") 选择候选值。
    const key = /^Key[A-Z]$/.test(e.code || "") ? e.code.slice(3)
      : /^Digit[0-9]$/.test(e.code || "") ? e.code.slice(5) : e.key.toUpperCase();
    // 返回 调用 [(e.ctrlKey || e.metaKey) ? "Mod" : "", e.altKey ? "Alt" : "", e.shiftKey ? "Shift" 的结果，本次函数调用到此结束。
    return [(e.ctrlKey || e.metaKey) ? "Mod" : "", e.altKey ? "Alt" : "", e.shiftKey ? "Shift" : "", key]
      .filter(Boolean).join("+");
  }
  // document.addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
  document.addEventListener("keydown", (event) => {
    // 按条件 recordingKey || event.isComposing || dialog.open 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (recordingKey || event.isComposing || dialog.open) return;
    // bindings：bindings；此处为 按字段组织的对象。
    const bindings = { ...defaultKeys, ...recall("freehand.keybindings", {}) };
    // combo：combo；此处为 调用 chord 的结果。 found：查询或匹配结果；此处为 调用 Object.entries(bindings).find 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：key＝查找键。
    const combo = chord(event), found = Object.entries(bindings).find(([, key]) => key === combo);
    // in the terminal every key is the shell's, but the ones that hide it or the panel
    // 按条件 event.target.closest?.(".termdock") && !(found && ["terminal", "panel"].includes(fo 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (event.target.closest?.(".termdock") && !(found && ["terminal", "panel"].includes(found[0]))) return;
    // 按条件 found 选择处理路径；不满足时继续后续分支。
    // event.stopImmediatePropagation：调用停止ImmediatePropagation操作。
    // 按条件 Object.values(defaultKeys).includes(combo) 选择处理路径；不满足时继续后续分支。
    if (found) {
      // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
      event.preventDefault(); event.stopImmediatePropagation();
      // actions：操作；此处为 按字段组织的对象。
      // panel：在调用或事件触发时处理下方逻辑。
      const actions = { new: clearSession, switcher: commandPalette, settings: openSettings, sidebar: toggleSide,
        // 终端：在调用或事件触发时处理下方逻辑。
        terminal: () => window.freehandPanels?.terminal.toggle(), panel: () => window.freehandPanels?.togglePanel() };
      // 按条件 actions[found[0]] 选择处理路径；不满足时继续后续分支。
      // actions[found[0]]：调用辅助操作。
      // open：调用打开操作。
      if (actions[found[0]]) actions[found[0]](); else open(found[0]);
    } else if (Object.values(defaultKeys).includes(combo)) {
      // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
      event.preventDefault(); event.stopImmediatePropagation();
    }
  }, true);
  // applyAppearance：在调用或事件触发时处理下方逻辑。
  function applyAppearance() {
    // 更新 document.documentElement.lang；采用 按 prefs.language === "zh" 选择候选值。
    document.documentElement.lang = prefs.language === "zh" ? "zh-CN" : "en";
    // 更新 document.documentElement.dataset.density；采用 prefs.density。
    document.documentElement.dataset.density = prefs.density;
    // 更新 document.documentElement.dataset.font；采用 prefs.font。
    document.documentElement.dataset.font = prefs.font;
    // document.documentElement.style.setProperty：调用设置Property操作。
    document.documentElement.style.setProperty("--user-font-size", `${prefs.size || 14}px`);
    // translations：translations；此处为 按字段组织的对象。
    const translations = { "#new span": ["New conversation", "新建会话"], "#settings span": ["Settings", "设置"],
      "#conversations-heading": ["Conversations", "会话"], "#projects-heading": ["Projects", "项目"] };
    // 逐项遍历 Object.entries(translations)；读取成员值。
    // selector：selector；此处为 undefined（没有显式提供值）。 labels：labels；此处为 undefined（没有显式提供值）。
    // 按条件 node 选择处理路径；不满足时继续后续分支。
    // 更新 node.textContent；采用 调用 tr 的结果。
    for (const [selector, labels] of Object.entries(translations)) {
      // node：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 document.querySelector 的结果。
      const node = document.querySelector(selector); if (node) node.textContent = tr(...labels);
    }
    // 更新 input.placeholder；采用 调用 tr 的结果。
    input.placeholder = tr("Ask anything, or describe a task", "问个问题，或描述你想完成的任务");
    // 按条件 !view.state?.title && !$("title").isContentEditable 选择处理路径；不满足时继续后续分支。
    // 更新 $("title").textContent；采用 调用 tr 的结果。
    if (!view.state?.title && !$("title").isContentEditable) $("title").textContent = tr("New conversation", "新建会话");
    window.freehandLanguage?.(prefs.language);
  }
  // inbox：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 $ 的结果。
  const inbox = $("inbox");
  // inbox.prepend：调用prepend操作。
  inbox.prepend(activityGlyph());
  // inbox.addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。
  inbox.addEventListener("click", () => open("tasks"));
  // storageStatus：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const storageStatus = el("button", "draft-storage-status");
  // 更新 storageStatus.textContent；采用 window.freehandStorage?.error || ""。
  storageStatus.textContent = window.freehandStorage?.error || "";
  // 更新 storageStatus.hidden；采用 !storageStatus.textContent。
  storageStatus.hidden = !storageStatus.textContent;
  // storageStatus.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  storageStatus.setAttribute("role", "status");
  // storageStatus.addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。
  storageStatus.addEventListener("click", async () => {
    // 按条件 await window.freehandStorage.flush() 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (await window.freehandStorage.flush()) return;
    // open：调用打开操作。
    open("health");
  });
  // $("dock").prepend：调用prepend操作。
  $("dock").prepend(storageStatus);
  // addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
  // 更新 storageStatus.hidden；采用 !event.detail。
  addEventListener("freehand-storage", (event) => {
    // 更新 storageStatus.textContent；采用 event.detail。
    storageStatus.textContent = event.detail; storageStatus.hidden = !event.detail;
  });
  // Settings opening anew: Models starts from its overview, or from adding *adding* when a page asked for that
  // resetModels：重置模型；此处为 可重复调用的函数，函数体在调用时才执行。
  // 重置模型：在调用或事件触发时处理下方逻辑。 参数：adding＝adding。
  const resetModels = (adding = null) => {
    // 逐项遍历 Object.keys(modelsView)；读取成员值。
    // key：查找键；此处为 undefined（没有显式提供值）。
    for (const key of Object.keys(modelsView)) delete modelsView[key];
    // 按条件 adding === "advanced" 选择处理路径；不满足时继续后续分支。
    // 更新 modelsView.advanced；采用 文本 "active"。
    // 按条件 adding 选择处理路径；不满足时继续后续分支。
    // 更新 modelsView.adding；采用 adding。
    if (adding === "advanced") modelsView.advanced = "active";     // the default connection's full editor
    else if (adding) modelsView.adding = adding;
  };
  // 更新 window.freehandWorkbench；采用 按字段组织的对象。
  // 已选：在调用或事件触发时处理下方逻辑。
  window.freehandWorkbench = { open, render, feedback, editor, resetModels, selected: () => selected,
    // 操作：在调用或事件触发时处理下方逻辑。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：s＝当前字符串或状态对象。
    actions: () => sections.map((s) => ({
      label: label(s[0]), detail: settingsTab[s[0]] ? tr("Settings", "设置") : tr("Side panel", "侧边面板"),
      // 运行：在调用或事件触发时处理下方逻辑。
      run: () => open(s[0]),
    })) };
  // applyAppearance：调用applyAppearance操作。
  applyAppearance();
  // syncKeys：调用sync键操作。
  syncKeys();
})();
