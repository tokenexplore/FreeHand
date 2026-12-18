// 中文导读｜侧边面板与终端容器：组合工作区菜单、脚本、终端停靠区域和预览入口。
// 主流程：根据打开的会话确定操作位置 → 绘制工作区菜单 → 连接工作台或 PTY → 更新面板状态。
// 设计原因：项目工具集中到侧栏，聊天区域仍可持续显示；这些按钮不向模型上下文注入工具。
// Project tools stay together so the conversation has room even when a side panel is open.
// These are the person's actions: none runs a model or adds a tool to its context.
// 立即执行的初始化函数：建立独立作用域，避免临时变量污染全局。
// 更新 keys.spellcheck；采用 false。
// keys.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
(() => {
  // T：终端模块引用或动画分阶段时间表；具体结构由此处初值确定；此处为 window.FreehandTerminal。
  const T = window.FreehandTerminal;
  // zh：检查当前页面是否为中文的函数；此处为 可重复调用的函数，函数体在调用时才执行。
  // zh：在调用或事件触发时处理下方逻辑。
  const zh = () => document.documentElement.lang === "zh-CN";
  // tr：按界面语言选择文本的函数；此处为 可重复调用的函数，函数体在调用时才执行。
  // tr：在调用或事件触发时处理下方逻辑。 参数：en＝en；cn＝cn。
  const tr = (en, cn) => (zh() && cn ? cn : en);
  // summary：摘要或简要状态；此处为 null。 summaryFor：摘要用于；此处为 文本 ""。 summaryReq：摘要Req；此处为 0。 scripts：scripts；此处为 空数组。 scriptsF
  // or：scripts用于；此处为 文本 ""。
  let summary = null, summaryFor = "", summaryReq = 0, scripts = [], scriptsFor = "";
  // scriptsRevision：scriptsRevision；此处为 0。
  let scriptsRevision = 0;

  // ---- where the controls act: the open conversation, else the project chosen on the new-session page ----------
  // place：位置；此处为 可重复调用的函数，函数体在调用时才执行。
  // 位置：在调用或事件触发时处理下方逻辑。
  const place = () => (view.session ? { session: view.session }
    : view.cwd ? { folder: view.cwd } : null);
  // placeKey：位置键；此处为 可重复调用的函数，函数体在调用时才执行。
  // 位置键：在调用或事件触发时处理下方逻辑。
  const placeKey = () => (view.session ? `s:${view.session}` : view.cwd ? `f:${view.cwd}` : "");
  // get：获取；此处为 可重复调用的函数，函数体在调用时才执行。
  // 获取：在调用或事件触发时处理下方逻辑。 参数：name＝当前名称；data＝本次读写的数据。
  const get = (name, data = {}) => {
    // where：目标位置；此处为 调用 place 的结果。
    const where = place();
    // 按条件 !where 选择处理路径；不满足时继续后续分支。
    // 返回 调用 Promise.reject 的结果，本次函数调用到此结束。
    if (!where) return Promise.reject(new Error(tr("Choose a project first.", "请先选择项目。")));
    // 返回 调用 api 的结果，本次函数调用到此结束。
    return api(`/api/workbench/${name}?${new URLSearchParams({ ...where, ...data })}`);
  };
  // post：后置；此处为 可重复调用的函数，函数体在调用时才执行。
  // 后置：在调用或事件触发时处理下方逻辑。 参数：name＝当前名称；data＝本次读写的数据。
  const post = (name, data = {}) => api(`/api/workbench/${name}`, { ...place(), ...data });
  // button：button；此处为 可重复调用的函数，函数体在调用时才执行。
  // button：在调用或事件触发时处理下方逻辑。 参数：cls＝当前类，供类方法创建或访问同类对象；title＝界面标题；children＝children。
  const button = (cls, title, ...children) => {
    // b：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const b = el("button", cls);
    // 更新 b.type；采用 文本 "button"。
    b.type = "button";
    // 按条件 title 选择处理路径；不满足时继续后续分支。
    // 更新 b.title；采用 title。
    // b.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    if (title) { b.title = title; b.setAttribute("aria-label", title); }
    // b.append：把子节点加入当前容器。
    b.append(...children);
    // 返回 b，本次函数调用到此结束。
    return b;
  };
  // openUrl：打开URL；此处为 可重复调用的函数，函数体在调用时才执行。
  // 打开URL：在调用或事件触发时处理下方逻辑。 参数：url＝目标 URL。
  // 按条件 url 选择处理路径；不满足时继续后续分支。
  // window.open：调用打开操作。
  const openUrl = (url) => { if (url) window.open(url, "_blank", "noopener"); };

  // ---- header ---------------------------------------------------------------------------------------------------
  // workspaceButton：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
  const workspaceButton = button("icon workspace-menu", "Workspace overview", icon("overview"));
  // workspaceButton.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  workspaceButton.setAttribute("aria-haspopup", "menu");
  // 更新 workspaceButton.dataset.menu；采用 文本 "workspace"。
  workspaceButton.dataset.menu = "workspace";
  // panelToggle：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
  const panelToggle = button("icon panel-toggle", "", icon("panel"));
  // $("more").after：调用之后操作。
  $("more").after(workspaceButton, panelToggle);

  // 绘制Header：在调用或事件触发时处理下方逻辑。
  function drawHeader() {
    // hasPlace：是否包含位置；此处为 调用 Boolean 的结果。
    const hasPlace = Boolean(place());
    // 更新 workspaceButton.disabled；采用 !hasPlace。
    workspaceButton.disabled = !hasPlace;
    // panelOpen：panel打开；此处为 !$("drawer").hidden。
    const panelOpen = !$("drawer").hidden;
    // 更新 panelToggle.disabled；采用 false。
    panelToggle.disabled = false;
    // 更新 panelToggle.title；采用 按变量插值得到的文本。
    panelToggle.title = `${panelOpen ? tr("Hide the side panel", "隐藏侧边面板")
      : tr("Show the side panel: changes, files, Git, preview", "显示侧边面板：改动、文件、Git、预览")} (${MOD}${ALT}B)`;
    // panelToggle.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    panelToggle.setAttribute("aria-label", panelToggle.title);
    // panelToggle.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    panelToggle.setAttribute("aria-pressed", String(panelOpen));
    // terminalLabel：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 document.querySelector 的结果。
    const terminalLabel = document.querySelector(".workspace-overview .overview-terminal .menu-label");
    // 按条件 terminalLabel 选择处理路径；不满足时继续后续分支。
    // 更新 terminalLabel.textContent；采用 调用 tr 的结果。
    if (terminalLabel) terminalLabel.textContent = tr(dock.hidden ? "Terminal" : "Hide terminal",
      dock.hidden ? "终端" : "隐藏终端");
  }
  // overviewRow：overview行；此处为 可重复调用的函数，函数体在调用时才执行。
  // overview行：在调用或事件触发时处理下方逻辑。 参数：label＝用于显示的简短标签；action＝操作；glyph＝glyph；hint＝用户提示；cls＝当前类，供类方法创建或访问同类对象。
  const overviewRow = (label, action, glyph, hint = "", cls = "") => {
    // row：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const row = el("span", "overview-row");
    // row.append：把子节点加入当前容器。
    row.append(typeof glyph === "string" ? icon(glyph) : glyph, el("span", "menu-label", label),
      el("span", "overview-hint", hint));
    // 返回 有序数组，本次函数调用到此结束。
    return [row, action, cls];
  };
  // 绘制Change数量：在调用或事件触发时处理下方逻辑。
  function drawChangeCount() {
    // row：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 document.querySelector 的结果。
    const row = document.querySelector(".workspace-overview .overview-changes");
    // 按条件 !row 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (!row) return;
    // count：已处理数量；此处为 view.changes?.files.length || 0。
    const count = view.changes?.files.length || 0;
    // 更新 row.querySelector(".overview-hint").textContent；采用 按 count 选择候选值。
    row.querySelector(".overview-hint").textContent = count ? tr(plural(count, "file"), `${count} 个文件`) : "";
    // label：用于显示的简短标签；此处为 view.changes?.label。
    const label = view.changes?.label;
    // 更新 row.title；采用 调用 tr 的结果。
    row.title = tr(`What the files changed ${since(label)}`,
      label ? `自“${label}”以来的文件改动` : "自上一条消息以来的文件改动");
  }
  // addEventListener：注册事件处理器，事件发生时才运行回调。
  addEventListener("freehand-changes", drawChangeCount);
  // The editor chosen in Settings, by name and, for VS Code, by its own blue mark.
  // EDITORS：EDITORS；此处为 按字段组织的对象。
  const EDITORS = { code: "VS Code", cursor: "Cursor", windsurf: "Windsurf", zed: "Zed" };
  // 编辑器行：在调用或事件触发时处理下方逻辑。
  function editorRow() {
    // id：id；此处为 调用 recall 的结果。 name：当前名称；此处为 EDITORS[id]。
    const id = recall("freehand.editor", "code"), name = EDITORS[id];
    // glyph：glyph；此处为 文本 "code"。
    let glyph = "code";
    // 按条件 id === "code" && typeof FILE_ICONS !== "undefined" 选择处理路径；不满足时继续后续分支。
    if (id === "code" && typeof FILE_ICONS !== "undefined") {
      // svg：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 document.createElementNS 的结果。
      const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      // svg.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      svg.setAttribute("class", "i file-type fi-vscode");
      // svg.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      svg.setAttribute("viewBox", "0 0 16 16");
      // svg.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      svg.setAttribute("aria-hidden", "true");
      // 更新 svg.innerHTML；采用 FILE_ICONS.symbols.vscode。
      svg.innerHTML = FILE_ICONS.symbols.vscode;
      // 更新 glyph；采用 svg。
      glyph = svg;
    }
    // 返回 调用 overviewRow 的结果，本次函数调用到此结束。
    return overviewRow(name ? tr(`Open in ${name}`, `在 ${name} 中打开`) : tr("Open in editor", "在编辑器中打开"),
      // 回调：在调用或事件触发时处理下方逻辑。
      () => guard(() => window.freehandWorkbench.editor("."))(), glyph, "", "overview-editor");
  }
  // Everything is in this one list, short as it is; the web preview is a tab of the side panel.
  // workspaceButton.addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。
  workspaceButton.addEventListener("click", () => {
    // project：当前项目；此处为 按 view.session 选择候选值。
    const project = view.session ? view.state?.project : view.cwd;
    // quick：quick；此处为 summary?.quick。
    const quick = summary?.quick;
    // popMenu：调用popMenu操作。
    popMenu(workspaceButton, [
      // 回调：在调用或事件触发时处理下方逻辑。
      overviewRow(tr("Files", "文件"), () => openPanel("files"), "file"),
      // 回调：在调用或事件触发时处理下方逻辑。
      ...(view.session ? [overviewRow(tr("Changes", "改动"), () => openPanel("changes"), "pencil", "",
        "overview-changes")] : []),
      overviewRow(tr(dock.hidden ? "Terminal" : "Hide terminal", dock.hidden ? "终端" : "隐藏终端"),
        // 回调：在调用或事件触发时处理下方逻辑。
        () => terminal.toggle(), "terminal", `${MOD}J`, "overview-terminal"),
      ...(view.session ? ["-", editorRow()] : []),
      ...(summary?.repo && view.session ? ["-",
        ...(quick?.action ? [overviewRow(tr(quick.label, QUICK_ZH[quick.label]),
          // 回调：在调用或事件触发时处理下方逻辑。
          () => guard(runGit)(quick.action), "git", "", "git-action")] : []),
        overviewRow(tr("Git actions…", "Git 操作…"), showGitMenu, "more")] : []),
      ...(project ? ["-", overviewRow(tr("Project scripts…", "项目脚本…"), showScriptsMenu, "terminal")] : []),
    ], "workspace-overview");
    // drawChangeCount：调用绘制Change数量操作。
    drawChangeCount();
    // quickButton：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 document.querySelector 的结果。
    const quickButton = document.querySelector(".workspace-overview .git-action");
    // 按条件 quickButton 选择处理路径；不满足时继续后续分支。
    // 更新 quickButton.title；采用 调用 describe 的结果。
    if (quickButton) quickButton.title = describe(quick.action);
  });
  // 显示ScriptsMenu：在调用或事件触发时处理下方逻辑。
  function showScriptsMenu() {
    // popMenu：调用popMenu操作。
    popMenu(workspaceButton, [
      // 回调：在调用或事件触发时处理下方逻辑。 参数：s＝当前字符串或状态对象。
      // 回调：在调用或事件触发时处理下方逻辑。
      ...scripts.map((s) => [s.name, () => guard(runScript)(s)]),
      ...(scripts.length ? ["-"] : []),
      [tr(scripts.length ? "Edit scripts…" : "Add script…", scripts.length ? "编辑脚本…" : "添加脚本…"),
        // 回调：在调用或事件触发时处理下方逻辑。
        () => guard(editScripts)()],
    ], "workspace-scripts");
  }
  // ALT：按操作系统选择的辅助快捷键名称；此处为 按 /Mac/.test(navigator.platform) 选择候选值。
  const ALT = /Mac/.test(navigator.platform) ? "⌥" : "Alt+";
  // QUICK_ZH：QUICKZH；此处为 按字段组织的对象。
  const QUICK_ZH = { "Commit": "提交", "Commit & push": "提交并推送", "Commit, push & PR": "提交、推送并开 PR",
    "Push": "推送", "Push & create PR": "推送并创建 PR", "Pull": "拉取", "View PR": "查看 PR", "Create PR": "创建 PR",
    "Sync": "同步", "Up to date": "已是最新" };
  // describe：在调用或事件触发时处理下方逻辑。 参数：action＝操作。
  function describe(action) {
    // s：当前字符串或状态对象；此处为 summary || {}。
    const s = summary || {};
    // to：转为；此处为 s.push_to || s.upstream || (s.remote ? `${s.remote}/${s.branch}` : "")。
    const to = s.push_to || s.upstream || (s.remote ? `${s.remote}/${s.branch}` : "");
    // 返回 { commit: tr(`Commit all ${s.changes} changed files on ${s.branch}`, `提交 ${s.branch，本次函数调用到此结束。
    return {
      commit: tr(`Commit all ${s.changes} changed files on ${s.branch}`, `提交 ${s.branch} 上全部 ${s.changes} 个改动文件`),
      "commit-push": tr(`Commit all changes and push to ${to}`, `提交全部改动并推送到 ${to}`),
      "commit-push-pr": tr(`Commit, push to ${to} and open a pull request into ${s.default}`,
        `提交、推送到 ${to}，并向 ${s.default} 发起 PR`),
      push: tr(`Push ${s.ahead} commits to ${to}`, `推送 ${s.ahead} 个提交到 ${to}`),
      "push-pr": tr(`Push and open a pull request into ${s.default}`, `推送并向 ${s.default} 发起 PR`),
      pr: tr(`Open a pull request into ${s.default}`, `向 ${s.default} 发起 PR`),
      pull: tr(`Pull ${s.behind} commits from ${to}`, `从 ${to} 拉取 ${s.behind} 个提交`),
      "view-pr": s.pr?.url || "",
    }[action] || "";
  }

  // 刷新：在调用或事件触发时处理下方逻辑。 参数：pr＝拉取请求。
  async function refresh({ pr = true } = {}) {
    // key：查找键；此处为 调用 placeKey 的结果。
    const key = placeKey();
    // id：id；此处为 ++summaryReq。 revision：revision；此处为 scriptsRevision。
    const id = ++summaryReq, revision = scriptsRevision;
    // 按条件 !key 选择处理路径；不满足时继续后续分支。
    // 更新 summary；采用 null。
    // 更新 scripts；采用 空数组。
    // drawAll：调用绘制全部操作。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (!key) { summary = null; scripts = []; drawAll(); return; }
    // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
    // 更新 summaryFor；采用 key。
    try {
      // s：当前字符串或状态对象；此处为 等待 Promise.all([get("git-summary", pr ? {} : { pr: "0" }), scriptsFor === key ? Promis 完成
      // 后的结果。 sc：sc；此处为 等待 Promise.all([get("git-summary", pr ? {} : { pr: "0" }), scriptsFor === key ? Promis 完成后
      // 的结果。
      const [s, sc] = await Promise.all([get("git-summary", pr ? {} : { pr: "0" }),
        scriptsFor === key ? Promise.resolve({ items: scripts }) : get("scripts")]);
      // 按条件 id !== summaryReq 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (id !== summaryReq) return;
      // 更新 summary；采用 s。
      summary = s; summaryFor = key;
      // A background refresh must not replace scripts just saved through the workspace menu.
      // 按条件 revision === scriptsRevision 选择处理路径；不满足时继续后续分支。
      // 更新 scripts；采用 sc.items || []。
      // 更新 scriptsFor；采用 key。
      if (revision === scriptsRevision) { scripts = sc.items || []; scriptsFor = key; }
    } catch {
      // 按条件 id !== summaryReq 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (id !== summaryReq) return;
      // 更新 summary；采用 null。
      summary = null;
    }
    // drawAll：调用绘制全部操作。
    drawAll();
  }
  // refreshTimer：刷新Timer；此处为 0。
  let refreshTimer = 0;
  // soon：soon；此处为 可重复调用的函数，函数体在调用时才执行。
  // soon：在调用或事件触发时处理下方逻辑。 参数：delay＝重试前的等待间隔。
  // clearTimeout：撤销旧定时任务，避免过期回调再执行。
  // 更新 refreshTimer；采用 调用 setTimeout 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。
  const soon = (delay = 250) => { clearTimeout(refreshTimer); refreshTimer = setTimeout(() => refresh(), delay); };
  // 绘制全部：在调用或事件触发时处理下方逻辑。
  // drawHeader：调用绘制Header操作。
  // drawBranch：调用绘制分支操作。
  function drawAll() { drawHeader(); drawBranch(); }

  // ---- the Git action ----------------------------------------------------------------------------------------------
  // 提交消息：在调用或事件触发时处理下方逻辑。
  async function commitMessage() {
    // a start the person edits: the conversation's title, or the files it touches (no model writes it)
    // names：名称集合；此处为 调用 (summary?.changed || []).map 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
    const names = (summary?.changed || []).map((p) => p.split("/").pop());
    // title：界面标题；此处为 view.state?.title || (names.length ? `Update ${names.slice(0, 3).join(", ")}` + (su。
    const title = view.state?.title || (names.length ? `Update ${names.slice(0, 3).join(", ")}`
      + (summary.changes > 3 ? ` and ${summary.changes - 3} more` : "") : "");
    // 返回 调用 askText 的结果，本次函数调用到此结束。
    return askText(tr("Commit message", "提交说明"), describe(summary?.quick?.action) || "", title,
      { action: tr("Continue", "继续") });
  }
  // 运行Git：在调用或事件触发时处理下方逻辑。 参数：action＝操作。
  async function runGit(action) {
    // s：当前字符串或状态对象；此处为 summary。
    const s = summary;
    // 按条件 !s?.repo 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (!s?.repo) return;
    // to：转为；此处为 s.push_to || s.upstream || `${s.remote}/${s.branch}`。
    const to = s.push_to || s.upstream || `${s.remote}/${s.branch}`;
    // The target the person confirms is sent back: the server pushes only if it is still where the branch goes.
    // expect：预期值；此处为 s.push_to || undefined。
    const expect = s.push_to || undefined;
    // sure：sure；此处为 可重复调用的函数，函数体在调用时才执行。
    // sure：在调用或事件触发时处理下方逻辑。 参数：title＝界面标题；detail＝详细信息；act＝act。
    const sure = (title, detail, act) => confirmDialog(title, detail, act);
    // result：处理结果；此处为 null。
    let result = null;
    // 按条件 action === "commit" 选择处理路径；不满足时继续后续分支。
    // 按条件 !message 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    // 按条件 action === "commit-push" 选择处理路径；不满足时继续后续分支。
    // 按条件 action === "commit-push-pr" || action === "push-pr" || action === "pr" 选择处理路径；不满足时继续后续分支。
    // 按条件 action === "push" 选择处理路径；不满足时继续后续分支。
    // 按条件 action === "pull" 选择处理路径；不满足时继续后续分支。
    // 按条件 action === "view-pr" 选择处理路径；不满足时继续后续分支。
    // 按条件 action === "merge-back" 选择处理路径；不满足时继续后续分支。
    if (action === "commit") {
      // message：消息文本或消息对象；此处为 等待 commitMessage() 完成后的结果。
      const message = await commitMessage(); if (!message) return;
      // 更新 result；采用 等待 post("git", { action: "commit-all", message }) 完成后的结果。
      result = await post("git", { action: "commit-all", message });
      // toast：调用toast操作。
      toast(tr("Committed", "已提交"));
    } else if (action === "commit-push") {
      // message：消息文本或消息对象；此处为 等待 commitMessage() 完成后的结果。
      const message = await commitMessage(); if (!message) return;
      // 按条件 !await sure(tr("Commit and push?", "提交并推送？"), tr(`All changes are committed on ${s. 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!await sure(tr("Commit and push?", "提交并推送？"), tr(`All changes are committed on ${s.branch} and `
        + `pushed to ${to}.`, `全部改动将提交到 ${s.branch} 并推送到 ${to}。`), tr("Commit & push", "提交并推送"))) return;
      // 更新 result；采用 等待 post("git", { action: "commit-push", message, confirm: true, expect }) 完成后的结果。
      result = await post("git", { action: "commit-push", message, confirm: true, expect });
      // toast：调用toast操作。
      toast(tr("Committed and pushed", "已提交并推送"));
    } else if (action === "commit-push-pr" || action === "push-pr" || action === "pr") {
      // message：消息文本或消息对象；此处为 按 action === "commit-push-pr" 选择候选值。
      const message = action === "commit-push-pr" ? await commitMessage() : "";
      // 按条件 action === "commit-push-pr" && !message 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (action === "commit-push-pr" && !message) return;
      // how：处理方式；此处为 按 s.gh 选择候选值。
      const how = s.gh ? tr("with the GitHub CLI (gh)", "使用 GitHub CLI（gh）")
        : tr("on the repository's web page, where you write it", "在仓库网页上，由你填写");
      // 按条件 !await sure(tr("Open a pull request?", "发起 PR？"), tr(`${s.branch} is pushed to ${s. 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!await sure(tr("Open a pull request?", "发起 PR？"), tr(`${s.branch} is pushed to ${s.remote} and a pull `
        + `request into ${s.default} is opened ${how}.`, `${s.branch} 将推送到 ${s.remote}，并${how}向 ${s.default} `
        + "发起 PR。"), tr("Continue", "继续"))) return;
      // 更新 result；采用 等待 post("git", { action: "create-pr", message, confirm: true, expect }) 完成后的结果。
      result = await post("git", { action: "create-pr", message, confirm: true, expect });
      // 按条件 result.url 选择处理路径；不满足时继续后续分支。
      // openUrl：调用打开URL操作。
      if (result.url) openUrl(result.url);
      // toast：调用toast操作。
      toast(result.created ? tr("Pull request opened", "PR 已创建") : tr("Opened the pull request page",
        "已打开 PR 页面"));
    } else if (action === "push") {
      // 按条件 !await sure(tr("Push?", "推送？"), tr(`${s.ahead} commits on ${s.branch} go to ${to}.` 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!await sure(tr("Push?", "推送？"), tr(`${s.ahead} commits on ${s.branch} go to ${to}.`,
        `${s.branch} 上的 ${s.ahead} 个提交将推送到 ${to}。`), tr("Push", "推送"))) return;
      // 更新 result；采用 等待 post("git", { action: "push-auto", confirm: true, expect }) 完成后的结果。
      result = await post("git", { action: "push-auto", confirm: true, expect });
      // toast：调用toast操作。
      toast(tr("Pushed", "已推送"));
    } else if (action === "pull") {
      // 按条件 !await sure(tr("Pull?", "拉取？"), tr(`Fast-forward ${s.branch} to ${to}.`, `将 ${s.bra 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!await sure(tr("Pull?", "拉取？"), tr(`Fast-forward ${s.branch} to ${to}.`, `将 ${s.branch} 快进到 ${to}。`),
        tr("Pull", "拉取"))) return;
      // 更新 result；采用 等待 post("git", { action: "pull", confirm: true }) 完成后的结果。
      result = await post("git", { action: "pull", confirm: true });
      // toast：调用toast操作。
      toast(tr("Pulled", "已拉取"));
    } else if (action === "view-pr") {
      // openUrl：调用打开URL操作。
      openUrl(s.pr?.url);
    } else if (action === "merge-back") {
      // main：主入口；此处为 summary.main。
      const main = summary.main;
      // 按条件 !await sure(tr("Merge into the main folder?", "合并回主目录？"), tr(`The commits of ${s.br 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!await sure(tr("Merge into the main folder?", "合并回主目录？"), tr(`The commits of ${s.branch} are merged `
        + `into the branch checked out in ${short(main)}. A merge that conflicts is undone.`, `${s.branch} 的提交将合并到 `
        + `${short(main)} 当前检出的分支。若有冲突，将撤销合并。`), tr("Merge", "合并"))) return;
      // 更新 result；采用 等待 post("git", { action: "merge-back", confirm: true }) 完成后的结果。
      result = await post("git", { action: "merge-back", confirm: true });
      // toast：调用toast操作。
      toast(tr(`Merged into ${result.into}`, `已合并到 ${result.into}`));
    }
    await refresh();
    // 返回 result，本次函数调用到此结束。
    return result;
  }
  // 显示GitMenu：在调用或事件触发时处理下方逻辑。
  function showGitMenu() {
    // s：当前字符串或状态对象；此处为 summary。
    const s = summary;
    // 按条件 !s?.repo 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (!s?.repo) return;
    // can：判断能否；此处为 可重复调用的函数，函数体在调用时才执行。
    // 判断能否：在调用或事件触发时处理下方逻辑。 参数：cond＝cond；row＝当前行。
    const can = (cond, row) => (cond ? [row] : []);
    // popMenu：调用popMenu操作。
    popMenu(workspaceButton, [
      `${s.branch || "HEAD"}${s.upstream ? ` → ${s.upstream}` : ""}`,
      // 回调：在调用或事件触发时处理下方逻辑。
      ...can(s.changes, [tr("Commit all changes…", "提交全部改动…"), () => guard(runGit)("commit")]),
      // 回调：在调用或事件触发时处理下方逻辑。
      ...can(s.remote && (s.ahead || !s.upstream), [tr("Push", "推送"), () => guard(runGit)("push")]),
      // 回调：在调用或事件触发时处理下方逻辑。
      ...can(s.remote && s.behind, [tr("Pull", "拉取"), () => guard(runGit)("pull")]),
      // 回调：在调用或事件触发时处理下方逻辑。
      ...(s.pr?.url ? [[tr("View pull request", "查看 PR"), () => openUrl(s.pr.url)]]
        : s.remote && s.branch && s.branch !== s.default ? [[tr("Create pull request…", "创建 PR…"),
          // 回调：在调用或事件触发时处理下方逻辑。
          () => guard(runGit)("pr")]] : []),
      // 回调：在调用或事件触发时处理下方逻辑。
      ...can(s.worktree, [tr(`Merge into the main folder…`, "合并回主目录…"), () => guard(runGit)("merge-back")]),
      "-",
      // 回调：在调用或事件触发时处理下方逻辑。
      [tr("Open the Git panel", "打开 Git 面板"), () => openPanel("git")],
    ]);
  }

  // ---- project scripts ----------------------------------------------------------------------------------------------
  // 编辑Scripts：在调用或事件触发时处理下方逻辑。
  async function editScripts() {
    // items：待处理条目列表；此处为 调用 scripts.map 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：s＝当前字符串或状态对象。
    let items = scripts.map((s) => ({ ...s }));
    // saved：保存的状态或已匹配的候选记录；此处为 等待 openDialog((box, done) => { const list = el("div", "script-list"); const draw =
    // ()  完成后的结果。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：box＝容器；done＝是否完成或已完成对象。
    // 更新 cancel.type；采用 文本 "button"。
    // 更新 save.type；采用 文本 "button"。
    const saved = await openDialog((box, done) => {
      // list：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const list = el("div", "script-list");
      // draw：绘制；此处为 可重复调用的函数，函数体在调用时才执行。
      // 绘制：在调用或事件触发时处理下方逻辑。
      const draw = () => {
        // list.replaceChildren：替换容器内容，避免旧节点残留。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：item＝当前条目；i＝当前遍历位置。
        // 更新 name.value；采用 item.name。
        // 更新 name.placeholder；采用 调用 tr 的结果。
        // 更新 command.value；采用 item.command。
        // 更新 command.placeholder；采用 文本 "npm run dev"。
        // 更新 name.spellcheck；采用 false。
        // 更新 box2.type；采用 文本 "checkbox"。
        // 更新 box2.checked；采用 item.setup。
        list.replaceChildren(...items.map((item, i) => {
          // row：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
          const row = el("div", "script-row");
          // name：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
          const name = el("input"); name.value = item.name; name.placeholder = tr("Name (Dev server)", "名称（开发服务器）");
          // command：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
          const command = el("input"); command.value = item.command; command.placeholder = "npm run dev";
          // 更新 command.spellcheck；采用 false。
          command.spellcheck = false; name.spellcheck = false;
          // name.addEventListener：注册事件处理器，事件发生时才运行回调。
          // 回调：在调用或事件触发时处理下方逻辑。
          // 更新 item.name；采用 name.value。
          name.addEventListener("input", () => { item.name = name.value; });
          // command.addEventListener：注册事件处理器，事件发生时才运行回调。
          // 回调：在调用或事件触发时处理下方逻辑。
          // 更新 item.command；采用 command.value。
          command.addEventListener("input", () => { item.command = command.value; });
          // setup：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
          const setup = el("label", "setup");
          // box2：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
          const box2 = el("input"); box2.type = "checkbox"; box2.checked = item.setup;
          // box2.addEventListener：注册事件处理器，事件发生时才运行回调。
          // 回调：在调用或事件触发时处理下方逻辑。
          // 更新 item.setup；采用 box2.checked。
          box2.addEventListener("change", () => { item.setup = box2.checked; });
          // setup.append：把子节点加入当前容器。
          setup.append(box2, tr("Run in new worktrees", "新工作树中自动运行"));
          // remove：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
          const remove = button("icon", tr("Remove", "移除"), icon("close"));
          // remove.addEventListener：注册事件处理器，事件发生时才运行回调。
          // 回调：在调用或事件触发时处理下方逻辑。
          // items.splice：调用splice操作。
          // draw：调用绘制操作。
          remove.addEventListener("click", () => { items.splice(i, 1); draw(); });
          // row.append：把子节点加入当前容器。
          row.append(name, command, setup, remove);
          // 返回 row，本次函数调用到此结束。
          return row;
        }));
      };
      // add：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const add = el("button", "btn", tr("Add a script", "添加脚本"));
      // 更新 add.type；采用 文本 "button"。
      add.type = "button";
      // add.addEventListener：注册事件处理器，事件发生时才运行回调。
      // 回调：在调用或事件触发时处理下方逻辑。
      // items.push：按顺序保存新项。
      // draw：调用绘制操作。
      add.addEventListener("click", () => { items.push({ name: "", command: "", setup: false }); draw();
        list.lastElementChild?.querySelector("input")?.focus(); });
      // row：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const row = el("div", "row");
      // cancel：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const cancel = el("button", "quiet", tr("Cancel", "取消")); cancel.type = "button";
      // cancel.addEventListener：注册事件处理器，事件发生时才运行回调。
      // 回调：在调用或事件触发时处理下方逻辑。
      cancel.addEventListener("click", () => done(null));
      // save：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const save = el("button", "primary", tr("Save", "保存")); save.type = "button";
      // save.addEventListener：注册事件处理器，事件发生时才运行回调。
      // 回调：在调用或事件触发时处理下方逻辑。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：i＝当前遍历位置。
      save.addEventListener("click", () => done(items.filter((i) => i.name.trim() || i.command.trim())));
      // row.append：把子节点加入当前容器。
      row.append(cancel, save);
      // box.append：把子节点加入当前容器。
      box.append(el("h2", "", tr("Project scripts", "项目脚本")), el("p", "", tr("Commands you run often in this "
        + "project. Run starts one in a terminal of the conversation's folder; nothing is sent to the model. They are "
        + "kept in your Freehand settings, not in the repository.", "此项目中常用的命令。点击“运行”会在会话目录的终端中启动，"
        + "不会发送给模型。保存在你的 Freehand 设置中，而不是仓库里。")), list, add, row);
      // 按条件 !items.length 选择处理路径；不满足时继续后续分支。
      // items.push：按顺序保存新项。
      if (!items.length) items.push({ name: "", command: "", setup: false });
      // draw：调用绘制操作。
      draw();
    }, "wide scripts");
    // 按条件 !saved 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (!saved) return;
    // 更新 scripts；采用 (await post("scripts", { items: saved })).items。
    scripts = (await post("scripts", { items: saved })).items;
    // 推进 scriptsRevision 的计数，使后续判断使用最新状态。
    scriptsRevision++;
    // 更新 scriptsFor；采用 调用 placeKey 的结果。
    scriptsFor = placeKey();
    // drawHeader：调用绘制Header操作。
    drawHeader();
    // toast：调用toast操作。
    toast(tr("Scripts saved", "脚本已保存"));
  }
  // 运行Script：在调用或事件触发时处理下方逻辑。 参数：item＝当前条目。
  async function runScript(item) {
    // 按条件 !view.session && !(await ensureSession()) 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (!view.session && !(await ensureSession())) return;
    await terminal.start(item.command, item.name);
  }

  // ---- the branch, under the message --------------------------------------------------------------------------------
  // branchChip：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
  const branchChip = button("chip branch", "");
  // branchChip.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  branchChip.setAttribute("aria-haspopup", "dialog");
  // $("attach").after：调用之后操作。
  $("attach").after(branchChip);
  // 绘制分支：在调用或事件触发时处理下方逻辑。
  function drawBranch() {
    // s：当前字符串或状态对象；此处为 summary。
    const s = summary;
    // next：下一项；此处为 按 view.session 选择候选值。
    const next = view.session ? null : view.nextWorktree;
    // 更新 branchChip.hidden；采用 !s?.repo || (!view.session && !view.cwd)。
    branchChip.hidden = !s?.repo || (!view.session && !view.cwd);
    // 按条件 branchChip.hidden 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (branchChip.hidden) return;
    // label：用于显示的简短标签；此处为 按 next 选择候选值。
    const label = next ? `${tr("New worktree", "新工作树")} · ${next.branch}`
      : `${s.branch || tr("detached", "游离 HEAD")}${s.worktree ? ` · ${tr("worktree", "工作树")}` : ""}`;
    // branchChip.replaceChildren：替换容器内容，避免旧节点残留。
    branchChip.replaceChildren(icon("gitbranch"), el("span", "", label), icon("down"));
    // branchChip.classList.toggle：调用toggle操作。
    branchChip.classList.toggle("worktree", Boolean(next || s.worktree));
    // 更新 branchChip.title；采用 按 next 选择候选值。
    branchChip.title = next ? tr(`The conversation starts in a new folder on branch ${next.branch}, from `
      + `${next.base || s.branch}`, `会话将在新目录中开始，分支 ${next.branch}，基于 ${next.base || s.branch}`)
      : s.worktree ? tr(`A worktree of ${short(s.main)}`, `${short(s.main)} 的工作树`)
        : tr("The branch the work is on", "当前工作所在分支");
  }
  // suggestBranch：suggest分支；此处为 可重复调用的函数，函数体在调用时才执行。
  // suggest分支：在调用或事件触发时处理下方逻辑。
  const suggestBranch = () => {
    // words：单词集合；此处为 (input.value || "").toLowerCase().match(/[a-z0-9]+/g) || []。
    const words = (input.value || "").toLowerCase().match(/[a-z0-9]+/g) || [];
    // slug：规范化名称；此处为 调用 words.slice(0, 5).join("-").slice 的结果。
    const slug = words.slice(0, 5).join("-").slice(0, 40);
    // 返回 按变量插值得到的文本，本次函数调用到此结束。
    return `freehand/${slug || new Date().toISOString().slice(0, 10)}`;
  };
  // choose工作树：在调用或事件触发时处理下方逻辑。 参数：base＝基准路径或基准状态。
  async function chooseWorktree(base) {
    // branch：Git 分支名；此处为 等待 askText(tr("New worktree", "新工作树"), tr(`The conversation gets a folder of its own o 完成
    // 后的结果。
    const branch = await askText(tr("New worktree", "新工作树"), tr(`The conversation gets a folder of its own on a new `
      + `branch from ${base}, so it can work beside others without touching your checkout. Name the branch:`,
    `会话将获得独立目录，基于 ${base} 新建分支，可与其他会话并行而不影响当前检出。分支名：`), suggestBranch(),
    { action: tr("Use worktree", "使用工作树") });
    // 按条件 !branch 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (!branch) return;
    // 更新 view.nextWorktree；采用 按字段组织的对象。
    view.nextWorktree = { branch: branch.trim(), base };
    // drawBranch：调用绘制分支操作。
    drawBranch();
  }
  // 分支Menu：在调用或事件触发时处理下方逻辑。 参数：before＝变更前的状态；branches＝分支；select＝选择；after＝变更后的状态。
  function branchMenu(before, branches, select, after = []) {
    // 按条件 toggleMenuClosed(branchChip) 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (toggleMenuClosed(branchChip)) return;
    // closeMenus：调用关闭Menus操作。
    closeMenus();
    // 更新 view.menuFrom；采用 branchChip。
    view.menuFrom = branchChip;
    // branchChip.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    branchChip.setAttribute("aria-expanded", "true");
    // switching：switching；此处为 调用 Boolean 的结果。
    const switching = Boolean(view.session);
    // pop：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const pop = el("div", "pop branches-menu");
    // pop.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    pop.setAttribute("role", "dialog");
    // pop.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    pop.setAttribute("aria-label", tr("Choose a branch", "选择分支"));
    // actions：操作；此处为 可重复调用的函数，函数体在调用时才执行。
    // 操作：在调用或事件触发时处理下方逻辑。 参数：rows＝屏幕行数或展示行集合；cls＝当前类，供类方法创建或访问同类对象。
    const actions = (rows, cls) => {
      // box：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const box = el("div", cls);
      // 逐项遍历 rows；读取成员值。
      // row：当前行；此处为 undefined（没有显式提供值）。
      for (const row of rows) {
        // 按条件 row === "-" 选择处理路径；不满足时继续后续分支。
        // box.append：把子节点加入当前容器。
        // 跳过本次剩余处理，进入下一次循环。
        if (row === "-") { box.append(el("hr")); continue; }
        // 按条件 typeof row === "string" 选择处理路径；不满足时继续后续分支。
        // box.append：把子节点加入当前容器。
        // 跳过本次剩余处理，进入下一次循环。
        if (typeof row === "string") { box.append(el("div", "sub", row)); continue; }
        // label：用于显示的简短标签；此处为 row。 action：操作；此处为 row。
        const [label, action] = row;
        // b：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
        const b = button("", "", label);
        // b.addEventListener：注册事件处理器，事件发生时才运行回调。
        // 回调：在调用或事件触发时处理下方逻辑。
        // closeMenus：调用关闭Menus操作。
        // action：调用操作操作。
        b.addEventListener("click", () => { closeMenus(); action(); });
        // box.append：把子节点加入当前容器。
        box.append(b);
      }
      // 返回 box，本次函数调用到此结束。
      return box;
    };
    // search：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const search = el("input");
    // 更新 search.type；采用 文本 "search"。
    search.type = "search";
    // 更新 search.placeholder；采用 调用 tr 的结果。
    search.placeholder = tr("Search branches", "搜索分支");
    // search.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    search.setAttribute("aria-label", search.placeholder);
    // search.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    search.setAttribute("aria-controls", "branch-list");
    // 更新 search.autocomplete；采用 文本 "off"。
    search.autocomplete = "off";
    // list：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const list = el("div", "branch-list");
    // 更新 list.id；采用 文本 "branch-list"。
    list.id = "branch-list";
    // list.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    list.setAttribute("role", "menu");
    // list.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    list.setAttribute("aria-label", tr("Branches", "分支"));
    // draw：绘制；此处为 可重复调用的函数，函数体在调用时才执行。
    // 绘制：在调用或事件触发时处理下方逻辑。
    const draw = () => {
      // q：当前查询或队列；此处为 调用 search.value.trim().toLowerCase 的结果。
      const q = search.value.trim().toLowerCase();
      // list.replaceChildren：替换容器内容，避免旧节点残留。
      list.replaceChildren();
      // 逐项遍历 branches.filter((b) => b.toLowerCase().includes(q))；读取成员值。
      // name：当前名称；此处为 undefined（没有显式提供值）。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：b＝第二个操作数或当前对象。
      for (const name of branches.filter((b) => b.toLowerCase().includes(q))) {
        // b：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
        const b = button("", "", switching ? tr(`Switch to ${name}`, `切换到 ${name}`) : name);
        // 更新 b.title；采用 name。
        b.title = name;
        // 更新 b.tabIndex；采用 -1。
        b.tabIndex = -1;
        // b.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
        b.setAttribute("role", "menuitem");
        // b.addEventListener：注册事件处理器，事件发生时才运行回调。
        // 回调：在调用或事件触发时处理下方逻辑。
        // closeMenus：调用关闭Menus操作。
        // select：调用选择操作。
        b.addEventListener("click", () => { closeMenus(); select(name); });
        // list.append：把子节点加入当前容器。
        list.append(b);
      }
      // 按条件 !list.childElementCount 选择处理路径；不满足时继续后续分支。
      // list.append：把子节点加入当前容器。
      if (!list.childElementCount) list.append(el("p", "empty", q ? tr("No branches match", "没有匹配的分支")
        : tr("No other branches", "没有其他分支")));
    };
    // pop.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
    pop.addEventListener("keydown", (event) => {
      // 按条件 composing(event) || event.ctrlKey || event.metaKey || event.altKey 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (composing(event) || event.ctrlKey || event.metaKey || event.altKey) return;
      // 按条件 event.target !== search && !list.contains(event.target) 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (event.target !== search && !list.contains(event.target)) return;
      // items：待处理条目列表；此处为 有序数组。 at：当前处理位置或索引；此处为 调用 items.indexOf 的结果。
      const items = [...list.querySelectorAll("button")], at = items.indexOf(document.activeElement);
      // 按条件 event.key === "Enter" && event.target === search 选择处理路径；不满足时继续后续分支。
      // 按条件 ["ArrowDown", "ArrowUp"].includes(event.key) || (at >= 0 && ["Home", "End"].include 选择处理路径；不满足时继续后续分支。
      if (event.key === "Enter" && event.target === search) {
        // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
        event.preventDefault();
        items[0]?.click();
      } else if (["ArrowDown", "ArrowUp"].includes(event.key)
          || (at >= 0 && ["Home", "End"].includes(event.key))) {
        // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
        event.preventDefault();
        // next：下一项；此处为 按 event.key === "Home" 选择候选值。
        const next = event.key === "Home" ? 0 : event.key === "End" ? items.length - 1
          : (at + (event.key === "ArrowDown" ? 1 : items.length - 1)
             + (at < 0 && event.key === "ArrowUp" ? 1 : 0)) % items.length;
        items[next]?.focus();
      }
    });
    // pop.append：把子节点加入当前容器。
    pop.append(actions(before, "branch-before"), search, list);
    // 按条件 after.length 选择处理路径；不满足时继续后续分支。
    // pop.append：把子节点加入当前容器。
    if (after.length) pop.append(actions(after, "branch-after"));
    // draw：调用绘制操作。
    draw();
    // document.body.append：把子节点加入当前容器。
    document.body.append(pop);
    // box：容器；此处为 调用 branchChip.getBoundingClientRect 的结果。
    const box = branchChip.getBoundingClientRect();
    // belowRoom：below可用空间；此处为 innerHeight - box.bottom - 16。 aboveRoom：above可用空间；此处为 box.top - 16。
    const belowRoom = innerHeight - box.bottom - 16, aboveRoom = box.top - 16;
    // below：below；此处为 belowRoom >= pop.offsetHeight || belowRoom >= aboveRoom。
    const below = belowRoom >= pop.offsetHeight || belowRoom >= aboveRoom;
    // chrome：chrome；此处为 pop.offsetHeight - list.offsetHeight。
    const chrome = pop.offsetHeight - list.offsetHeight;
    // 更新 list.style.maxHeight；采用 按变量插值得到的文本。
    list.style.maxHeight = `${Math.max(0, Math.min(320, (below ? belowRoom : aboveRoom) - chrome))}px`;
    // place：位置；此处为 可重复调用的函数，函数体在调用时才执行。
    // 位置：在调用或事件触发时处理下方逻辑。
    const place = () => {
      // left：左侧内容或剩余量；此处为 调用 Math.min 的结果。
      const left = Math.min(Math.max(box.right - pop.offsetWidth, 8), innerWidth - pop.offsetWidth - 8);
      // 更新 pop.style.left；采用 按变量插值得到的文本。
      pop.style.left = `${left}px`;
      // 更新 pop.style.top；采用 按变量插值得到的文本。
      pop.style.top = `${below ? box.bottom + 6 : Math.max(box.top - pop.offsetHeight - 6, 8)}px`;
      // growFrom：调用grow来自操作。
      growFrom(pop, box, left, below);
    };
    // Filtering keeps the popup attached to the chip, on the same side as the unfiltered list.
    // search.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    // draw：调用绘制操作。
    // place：调用位置操作。
    search.addEventListener("input", () => { draw(); place(); });
    // place：调用位置操作。
    place();
    // search.focus：把键盘焦点移到目标控件。
    search.focus({ preventScroll: true });
    // watchMenu：调用监视器Menu操作。
    watchMenu(pop, branchChip);
  }
  // branchChip.addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。
  branchChip.addEventListener("click", () => {
    // s：当前字符串或状态对象；此处为 summary。
    const s = summary;
    // 按条件 !s?.repo 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (!s?.repo) return;
    // others：其余条目；此处为 调用 (s.branches || []).filter 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：b＝第二个操作数或当前对象。
    const others = (s.branches || []).filter((b) => b !== s.branch);
    // 按条件 !view.session 选择处理路径；不满足时继续后续分支。
    if (!view.session) {
      // branchMenu：调用分支Menu操作。
      branchMenu([
        tr("Where the conversation works", "会话工作位置"),
        // 回调：在调用或事件触发时处理下方逻辑。
        // drawBranch：调用绘制分支操作。
        [`${view.nextWorktree ? "" : "✓ "}${tr("Local", "本地")} · ${s.branch || "HEAD"}`, () => {
          // 更新 view.nextWorktree；采用 null。
          view.nextWorktree = null; drawBranch(); }],
        [tr(`New worktree from ${s.branch || "HEAD"}…`, `基于 ${s.branch || "HEAD"} 新建工作树…`),
          // 回调：在调用或事件触发时处理下方逻辑。
          () => guard(chooseWorktree)(s.branch || "HEAD")],
        ...(others.length ? ["-", tr("New worktree from another branch", "基于其他分支新建工作树")] : []),
      ], others, guard(chooseWorktree));
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      return;
    }
    // branchMenu：调用分支Menu操作。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：branch＝Git 分支名。
    branchMenu([
      `${tr("On", "当前")} ${s.branch || "HEAD"}${s.changes ? ` · ${s.changes} ${tr("changed", "个改动")}` : ""}`,
    ], others, guard(async (branch) => {
      await post("git", { action: "switch", branch });
      // toast：调用toast操作。
      toast(tr(`On ${branch}`, `已切换到 ${branch}`));
      await refresh();
    }), [
      "-",
      // 回调：在调用或事件触发时处理下方逻辑。
      [tr("New branch…", "新建分支…"), () => guard(async () => {
        // name：当前名称；此处为 等待 askText(tr("New branch", "新建分支"), tr(`From ${s.branch || "HEAD"}; your changes come 完成后
        // 的结果。
        const name = await askText(tr("New branch", "新建分支"), tr(`From ${s.branch || "HEAD"}; your changes come along.`,
          `基于 ${s.branch || "HEAD"}；未提交的改动会一起带过去。`), suggestBranch(), { action: tr("Create", "创建") });
        // 按条件 !name 选择处理路径；不满足时继续后续分支。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        if (!name) return;
        await post("git", { action: "branch", branch: name.trim() }); await refresh();
      })()],
      "-",
      // 回调：在调用或事件触发时处理下方逻辑。
      [tr("Open the Git panel", "打开 Git 面板"), () => openPanel("git")],
    ]);
  });
  // what a new conversation is created with: its worktree, then the person's setup scripts in it
  // 更新 window.freehandNewSession；采用 可重复调用的函数，函数体在调用时才执行。
  // 回调：在调用或事件触发时处理下方逻辑。
  window.freehandNewSession = () => (view.nextWorktree && view.cwd ? { worktree: view.nextWorktree } : {});
  // addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
  addEventListener("freehand-session-created", (event) => {
    // 按条件 !event.detail.worktree 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (!event.detail.worktree) return;
    // 更新 view.nextWorktree；采用 null。
    view.nextWorktree = null;
    // setup：setup；此处为 调用 scripts.filter 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：s＝当前字符串或状态对象。
    const setup = scripts.filter((s) => s.setup);
    // setTimeout：调用设置超时操作。
    // 回调：在调用或事件触发时处理下方逻辑。
    // 逐项遍历 setup；读取成员值。
    // s：当前字符串或状态对象；此处为 undefined（没有显式提供值）。
    setTimeout(() => guard(async () => { for (const s of setup) await terminal.start(s.command, s.name); })(), 300);
  });

  // ---- the side panel's tabs ----------------------------------------------------------------------------------------
  // TABS：TABS；此处为 有序数组。
  const TABS = [["changes", "Changes", "改动"], ["files", "Files", "文件"], ["git", "Git", "Git"],
    ["preview", "Preview", "预览"]];
  // in the panel's header, in its title's place: the tab says what the panel shows
  // tabs：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const tabs = el("nav", "drawer-tabs");
  // tabs.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  tabs.setAttribute("aria-label", tr("Side panel", "侧边面板"));
  // $("drawer-title").before：调用之前操作。
  $("drawer-title").before(tabs);
  // a file opened from the list (or a link) goes back to the list, as a folder does in Finder
  // back：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
  const back = button("icon drawer-back", tr("Files", "文件"), icon("back"));
  // 更新 back.hidden；采用 true。
  back.hidden = true;
  // back.addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。
  back.addEventListener("click", () => openPanel("files"));
  // tabs.before：调用之前操作。
  tabs.before(back);
  // 打开Panel：在调用或事件触发时处理下方逻辑。 参数：key＝查找键。
  function openPanel(key) {
    // 按条件 !TABS.some(([tab]) => tab === key) || (key === "changes" && !view.session) 选择处理路径；不满足时继续后续分支。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：tab＝tab。
    // 更新 key；采用 文本 "files"。
    if (!TABS.some(([tab]) => tab === key) || (key === "changes" && !view.session)) key = "files";
    // keep：调用保留操作。
    keep("freehand.panelTab", key);
    // 按条件 key === "changes" 选择处理路径；不满足时继续后续分支。
    // 返回 调用 guard(showChanges) 的结果，本次函数调用到此结束。
    if (key === "changes") return guard(showChanges)();
    // 返回 调用 window.freehandWorkbench.open 的结果，本次函数调用到此结束。
    return window.freehandWorkbench.open(key);
  }
  // 绘制Tabs：在调用或事件触发时处理下方逻辑。 参数：kind＝条目或事件类型。
  function drawTabs(kind) {
    // focused：focused；此处为 按 tabs.contains(document.activeElement) 选择候选值。
    const focused = tabs.contains(document.activeElement) ? document.activeElement.dataset.panel : null;
    // a document open from the list is not the list: the panel goes back to it instead
    // active：活跃；此处为 按 kind === "workbench" 选择候选值。
    const active = kind === "workbench" ? window.freehandWorkbench?.selected() : kind === "files" ? null : kind;
    // 更新 tabs.hidden；采用 !TABS.some(([key]) => key === active)。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：key＝查找键。
    tabs.hidden = !TABS.some(([key]) => key === active);
    // 更新 back.hidden；采用 kind !== "files"。
    back.hidden = kind !== "files";
    // $("drawer").classList.toggle：调用toggle操作。
    $("drawer").classList.toggle("tabbed", !tabs.hidden);
    // 按条件 active === "tasks" 选择处理路径；不满足时继续后续分支。
    // $("inbox").setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    // $("inbox").removeAttribute：移除不再适用的节点属性。
    if (active === "tasks") $("inbox").setAttribute("aria-current", "page");
    else $("inbox").removeAttribute("aria-current");
    // tabs.replaceChildren：替换容器内容，避免旧节点残留。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：key＝查找键；en＝en；cn＝cn。
    tabs.replaceChildren(...TABS.map(([key, en, cn]) => {
      // b：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
      const b = button(key === active ? "on" : "", "", tr(en, cn));
      // 更新 b.dataset.panel；采用 key。
      b.dataset.panel = key;
      // b.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      b.setAttribute("aria-current", String(key === active));
      // b.addEventListener：注册事件处理器，事件发生时才运行回调。
      // 回调：在调用或事件触发时处理下方逻辑。
      b.addEventListener("click", () => openPanel(key));
      // 返回 b，本次函数调用到此结束。
      return b;
    }));
    // 按条件 focused && !tabs.hidden 选择处理路径；不满足时继续后续分支。
    if (focused && !tabs.hidden) tabs.querySelector(`[data-panel="${focused}"]`)?.focus({ preventScroll: true });
    // drawHeader：调用绘制Header操作。
    drawHeader();
  }
  // togglePanel：在调用或事件触发时处理下方逻辑。
  function togglePanel() {
    // 按条件 !$("drawer").hidden 选择处理路径；不满足时继续后续分支。
    // closeDrawer：调用关闭Drawer操作。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (!$("drawer").hidden) { closeDrawer(); return; }
    // what was looked at last, while it still has something to show: a preview only where a site was opened, and
    // changes only in a conversation; else what this conversation changed, if anything, or its files
    // sid：会话编号；此处为 view.session。 saved：保存的状态或已匹配的候选记录；此处为 调用 recall 的结果。
    const sid = view.session, saved = recall("freehand.panelTab", null);
    // shows：shows；此处为 按字段组织的对象。
    const shows = { changes: Boolean(sid), files: true, git: Boolean(summary?.repo),
      preview: Boolean(sid && recall("freehand.previewURLs", {})[sid]) };
    // openPanel：调用打开Panel操作。
    openPanel(saved && shows[saved] ? saved : sid && view.changes?.files?.length ? "changes" : "files");
  }
  // panelToggle.addEventListener：注册事件处理器，事件发生时才运行回调。
  panelToggle.addEventListener("click", togglePanel);

  // ---- the terminal drawer ------------------------------------------------------------------------------------------
  // dock：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const dock = el("section", "termdock");
  // 更新 dock.id；采用 文本 "termdock"。
  dock.id = "termdock";
  // 更新 dock.hidden；采用 true。
  dock.hidden = true;
  // dock.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  dock.setAttribute("aria-label", tr("Terminal", "终端"));
  // grip：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const grip = el("div", "term-grip");
  // bar：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。 termTabs：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const bar = el("div", "term-bar"), termTabs = el("div", "term-tabs");
  // add：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
  const add = button("icon", tr("New terminal", "新建终端"), icon("plus"));
  // interrupt：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
  const interrupt = button("quiet", tr("Send Ctrl-C", "发送 Ctrl-C"), "^C");
  // clear：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
  const clear = button("quiet", tr("Clear the screen", "清屏"), tr("Clear", "清屏"));
  // hide：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
  const hide = button("icon", tr("Hide the terminal", "隐藏终端"), icon("down"));
  // bar.append：把子节点加入当前容器。
  bar.append(termTabs, add, el("span", "grow"), interrupt, clear, hide);
  // screenNode：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const screenNode = el("div", "terminal-screen");
  // keys：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const keys = el("textarea", "term-input");
  // keys.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  keys.setAttribute("aria-label", tr("Terminal input", "终端输入"));
  // 更新 keys.autocapitalize；采用 文本 "off"。
  keys.autocapitalize = "off"; keys.spellcheck = false; keys.setAttribute("autocorrect", "off");
  // status：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const status = el("div", "term-status");
  // dock.append：把子节点加入当前容器。
  dock.append(grip, bar, screenNode, keys, status);
  // $("dock").after：调用之后操作。
  $("dock").after(dock);

  // terminal：终端；此处为 调用 () => { let list = [], current = null, cursor = 0, polling = null, timer = 0, owner 的结果。
  // 立即执行的初始化函数：建立独立作用域，避免临时变量污染全局。
  const terminal = (() => {
    // list：列表；此处为 空数组。 current：判断异步结果是否仍属于当前页面的函数或当前值；此处为 null。 cursor：光标；此处为 0。 polling：polling；此处为 null。 timer：延
    // 后执行的定时器句柄；此处为 0。 owner：owner；此处为 文本 ""。 lastOutput：上次输出；此处为 0。
    let list = [], current = null, cursor = 0, polling = null, timer = 0, owner = "", lastOutput = 0;
    // revision：revision；此处为 0。 loading：正在加载的请求或加载标记；此处为 null。 creating：creating；此处为 null。
    let revision = 0, loading = null, creating = null;
    // starting：starting；此处为 创建 Map 实例。
    const starting = new Map();
    // live：存活状态；此处为 可重复调用的函数，函数体在调用时才执行。
    // 存活状态：在调用或事件触发时处理下方逻辑。 参数：version＝版本；sid＝会话编号。
    const live = (version, sid) => version === revision && sid === view.session && !dock.hidden;
    // screen：屏幕；此处为 创建 T.Screen 实例。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：reply＝模型回复或服务响应。
    const screen = new T.Screen(24, 80, (reply) => send(reply));
    // send：发送；此处为 可重复调用的函数，函数体在调用时才执行。
    // 发送：在调用或事件触发时处理下方逻辑。 参数：text＝当前文本。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：err＝错误信息。
    // 更新 status.textContent；采用 err.message。
    const send = (text) => current && owner === view.session
      && post("terminal", { action: "input", session: owner, id: current.id, text })
      .catch((err) => { status.textContent = err.message; });
    // name：当前名称；此处为 可重复调用的函数，函数体在调用时才执行。
    // 名称：在调用或事件触发时处理下方逻辑。 参数：t＝当前文本片段或时间值；i＝当前遍历位置。
    const name = (t, i) => t.name || `${tr("Terminal", "终端")} ${i + 1}`;
    // 绘制终端Tabs：在调用或事件触发时处理下方逻辑。
    function drawTermTabs() {
      // termTabs.replaceChildren：替换容器内容，避免旧节点残留。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：t＝当前文本片段或时间值；i＝当前遍历位置。
      termTabs.replaceChildren(...list.map((t, i) => {
        // tab：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const tab = el("span", `term-tab${t.id === current?.id ? " on" : ""}`);
        // pick：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
        const pick = button("", "", name(t, i));
        // pick.addEventListener：注册事件处理器，事件发生时才运行回调。
        // 回调：在调用或事件触发时处理下方逻辑。
        pick.addEventListener("click", () => choose(t));
        // close：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
        const close = button("icon", tr("Close this terminal", "关闭此终端"), icon("close"));
        // close.addEventListener：注册事件处理器，事件发生时才运行回调。
        // 回调：在调用或事件触发时处理下方逻辑。
        close.addEventListener("click", () => guard(closeTerminal)(t));
        // tab.append：把子节点加入当前容器。
        tab.append(pick, close);
        // 返回 tab，本次函数调用到此结束。
        return tab;
      }));
    }
    // 绘制：在调用或事件触发时处理下方逻辑。
    // T.render：按最新状态绘制界面。
    function draw() { T.render(screen, screenNode); }
    // choose：在调用或事件触发时处理下方逻辑。 参数：t＝当前文本片段或时间值。
    // 更新 cursor；采用 0。
    // screen.reset：调用重置操作。
    // draw：调用绘制操作。
    // drawTermTabs：调用绘制终端Tabs操作。
    // fit：调用适配操作。
    // poll：调用poll操作。
    function choose(t) {
      // 更新 current；采用 t。
      current = t; cursor = 0; screen.reset(); draw(); drawTermTabs(); fit(true); poll();
      // 按条件 !dock.hidden && !dialog.open 选择处理路径；不满足时继续后续分支。
      // keys.focus：把键盘焦点移到目标控件。
      if (!dock.hidden && !dialog.open) keys.focus();
    }
    // poll：在调用或事件触发时处理下方逻辑。
    async function poll() {
      // 按条件 !current || dock.hidden 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!current || dock.hidden) return;
      // id：id；此处为 current.id。 sid：会话编号；此处为 owner。 version：版本；此处为 revision。
      const id = current.id, sid = owner, version = revision;
      // request：请求数据；此处为 按变量插值得到的文本。
      const request = `${version}:${id}`;
      // 按条件 polling === request 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (polling === request) return;
      // 更新 polling；采用 request。
      polling = request;
      // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
      // 捕获异常；err 保留本次失败原因。
      // 按条件 live(version, sid) 选择处理路径；不满足时继续后续分支。
      // 更新 status.textContent；采用 err.message。
      // 按条件 polling === request 选择处理路径；不满足时继续后续分支。
      // 更新 polling；采用 null。
      try {
        // found：查询或匹配结果；此处为 (await get("terminals", { session: sid, id, after: cursor })).items[0]。
        const found = (await get("terminals", { session: sid, id, after: cursor })).items[0];
        // 按条件 !found || !live(version, sid) || current?.id !== id 选择处理路径；不满足时继续后续分支。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        if (!found || !live(version, sid) || current?.id !== id) return;
        // 按条件 found.reset 选择处理路径；不满足时继续后续分支。
        // screen.reset：调用重置操作。
        if (found.reset) screen.reset();
        // 按条件 found.output 选择处理路径；不满足时继续后续分支。
        // screen.write：调用写入操作。
        // 更新 lastOutput；采用 调用 Date.now 的结果。
        // draw：调用绘制操作。
        if (found.output) { screen.write(found.output); lastOutput = Date.now(); draw(); }
        // 更新 cursor；采用 found.cursor。
        cursor = found.cursor;
        // 更新 status.textContent；采用 按 found.exit === null || found.exit === undefined 选择候选值。
        status.textContent = found.exit === null || found.exit === undefined ? short(found.cwd)
          : `${tr("Exited", "已退出")} (${found.exit}) · ${short(found.cwd)}`;
      } catch (err) { if (live(version, sid)) status.textContent = err.message; }
      finally { if (polling === request) polling = null; }
    }
    // tick：tick；此处为 可重复调用的函数，函数体在调用时才执行。
    // tick：在调用或事件触发时处理下方逻辑。
    const tick = () => {
      // clearTimeout：撤销旧定时任务，避免过期回调再执行。
      clearTimeout(timer);
      // 按条件 dock.hidden 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (dock.hidden) return;
      // version：版本；此处为 revision。
      const version = revision;
      // poll().finally：调用finally操作。
      // 回调：在调用或事件触发时处理下方逻辑。
      poll().finally(() => {
        // 按条件 version === revision && !dock.hidden 选择处理路径；不满足时继续后续分支。
        if (version === revision && !dock.hidden) {
          // 更新 timer；采用 调用 setTimeout 的结果。
          timer = setTimeout(tick, Date.now() - lastOutput < 2000 ? 60 : 250);
        }
      });
    };
    // cell：显示单元；此处为 null。
    let cell = null;
    // 适配：在调用或事件触发时处理下方逻辑。 参数：force＝是否强制尝试此操作。
    function fit(force = false) {
      // 按条件 dock.hidden 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (dock.hidden) return;
      // 按条件 !cell 选择处理路径；不满足时继续后续分支。
      if (!cell) {
        // probe：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const probe = el("div", "", "W".repeat(10));        // a line as lines are drawn: its height is theirs
        // 更新 probe.style.cssText；采用 文本 "position:absolute;visibility:hidden;width:ma。
        probe.style.cssText = "position:absolute;visibility:hidden;width:max-content";
        // screenNode.append：把子节点加入当前容器。
        screenNode.append(probe);
        // box：容器；此处为 调用 probe.getBoundingClientRect 的结果。
        const box = probe.getBoundingClientRect();
        // 更新 cell；采用 按字段组织的对象。
        cell = { w: box.width / 10 || 8, h: box.height || 17 };
        // probe.remove：调用移除操作。
        probe.remove();
      }
      // style：样式定义；此处为 调用 getComputedStyle 的结果。
      const style = getComputedStyle(screenNode);
      // width：可用显示宽度；此处为 screenNode.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRi。
      const width = screenNode.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
      // height：显示高度；此处为 screenNode.clientHeight - parseFloat(style.paddingTop) - parseFloat(style.paddingBo。
      const height = screenNode.clientHeight - parseFloat(style.paddingTop) - parseFloat(style.paddingBottom);
      // rows：屏幕行数或展示行集合；此处为 调用 Math.max 的结果。 cols：屏幕列数；此处为 调用 Math.max 的结果。
      const rows = Math.max(4, Math.floor(height / cell.h)), cols = Math.max(20, Math.floor(width / cell.w));
      // 按条件 !force && rows === screen.rows && cols === screen.cols 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!force && rows === screen.rows && cols === screen.cols) return;
      // screen.resize：调用resize操作。
      screen.resize(rows, cols);
      // draw：调用绘制操作。
      draw();
      // 按条件 current && owner === view.session 选择处理路径；不满足时继续后续分支。
      if (current && owner === view.session) {
        // post("terminal", { action: "resize", session: owner, id: current.id, rows, cols }).：调用catch操作。
        // 回调：在调用或事件触发时处理下方逻辑。
        post("terminal", { action: "resize", session: owner, id: current.id, rows, cols }).catch(() => {});
      }
    }
    // new ResizeObserver(() => fit()).observe：调用通知观察器操作。
    // 回调：在调用或事件触发时处理下方逻辑。
    new ResizeObserver(() => fit()).observe(screenNode);
    // 加载：在调用或事件触发时处理下方逻辑。 参数：version＝版本。
    async function load(version) {
      // a terminal belongs to a conversation: opened on the new-session page, it makes one (no model call)
      // 按条件 !view.session && view.cwd !== undefined 选择处理路径；不满足时继续后续分支。
      if (!view.session && view.cwd !== undefined) {
        // 按条件 !creating 选择处理路径；不满足时继续后续分支。
        // 更新 creating；采用 调用 ensureSession().finally 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。
        // 更新 creating；采用 null。
        if (!creating) creating = ensureSession().finally(() => { creating = null; });
        await creating;
      }
      // sid：会话编号；此处为 view.session。
      const sid = view.session;
      // 按条件 !live(version, sid) 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!live(version, sid)) return;
      // 按条件 !view.session 选择处理路径；不满足时继续后续分支。
      // 更新 current；采用 null。
      // 更新 owner；采用 文本 ""。
      // drawTermTabs：调用绘制终端Tabs操作。
      // screen.reset：调用重置操作。
      // draw：调用绘制操作。
      if (!view.session) {
        // 更新 list；采用 空数组。
        list = []; current = null; owner = ""; drawTermTabs(); screen.reset(); draw();
        // 更新 status.textContent；采用 调用 tr 的结果。
        status.textContent = tr("A terminal belongs to a conversation. Send a first message, or create one.",
          "终端属于某个会话。请先发送一条消息，或新建会话。");
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        return;
      }
      // 按条件 owner !== sid 选择处理路径；不满足时继续后续分支。
      // 更新 owner；采用 sid。
      // 更新 current；采用 null。
      if (owner !== sid) { owner = sid; current = null; }
      // found：查询或匹配结果；此处为 等待 get("terminals", { session: sid }) 完成后的结果。
      const found = await get("terminals", { session: sid });
      // 按条件 !live(version, sid) 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!live(version, sid)) return;
      // 更新 list；采用 found.items。
      list = found.items;
      // 按条件 !list.length 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!list.length) { await start(null, null, version); return; }
      // 按条件 !current || !list.some((t) => t.id === current.id) 选择处理路径；不满足时继续后续分支。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：t＝当前文本片段或时间值。
      // choose：调用choose操作。
      // drawTermTabs：调用绘制终端Tabs操作。
      if (!current || !list.some((t) => t.id === current.id)) choose(list[0]); else drawTermTabs();
    }
    // 开始：在调用或事件触发时处理下方逻辑。 参数：command＝要执行的命令；label＝用于显示的简短标签；version＝版本。
    async function start(command, label, version = revision) {
      // 按条件 !view.session 选择处理路径；不满足时继续后续分支。
      // 返回 调用 show 的结果，本次函数调用到此结束。
      if (!view.session) { return show(); }
      // sid：会话编号；此处为 view.session。
      const sid = view.session;
      // 按条件 dock.hidden 选择处理路径；不满足时继续后续分支。
      // 更新 dock.hidden；采用 false。
      // layout：调用layout操作。
      if (dock.hidden) { dock.hidden = false; layout(); }
      // pending：尚未提交的变更或待处理数据；此处为 按 command 选择候选值。
      let pending = command ? null : starting.get(sid);
      // 按条件 !pending 选择处理路径；不满足时继续后续分支。
      if (!pending) {
        // 更新 pending；采用 调用 post 的结果。
        pending = post("terminal", { action: "start", session: sid,
          ...(command ? { command, name: label || "" } : {}) });
        // 按条件 !command 选择处理路径；不满足时继续后续分支。
        if (!command) {
          // starting.set：更新映射或指定状态。
          starting.set(sid, pending);
          // clear：清空；此处为 可重复调用的函数，函数体在调用时才执行。
          // 清空：在调用或事件触发时处理下方逻辑。
          // 按条件 starting.get(sid) === pending 选择处理路径；不满足时继续后续分支。
          // starting.delete：移除失效条目。
          const clear = () => { if (starting.get(sid) === pending) starting.delete(sid); };
          // pending.then：调用then操作。
          pending.then(clear, clear);
        }
      }
      // t：当前文本片段或时间值；此处为 等待 pending 完成后的结果。
      const t = await pending;
      // 按条件 !live(version, sid) 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!live(version, sid)) return;
      // 更新 owner；采用 sid。
      owner = sid;
      // 更新 list；采用 调用 list.filter((x) => x.id !== t.id).concat 的结果。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：x＝当前输入值或横坐标。
      list = list.filter((x) => x.id !== t.id).concat(t);
      // choose：调用choose操作。
      choose(t);
      // tick：调用tick操作。
      tick();
    }
    // 关闭终端：在调用或事件触发时处理下方逻辑。 参数：t＝当前文本片段或时间值。
    async function closeTerminal(t) {
      // sid：会话编号；此处为 owner。 version：版本；此处为 revision。
      const sid = owner, version = revision;
      await post("terminal", { action: "close", session: sid, id: t.id });
      // 按条件 !live(version, sid) 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!live(version, sid)) return;
      // 更新 list；采用 调用 list.filter 的结果。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：x＝当前输入值或横坐标。
      list = list.filter((x) => x.id !== t.id);
      // 按条件 current?.id === t.id 选择处理路径；不满足时继续后续分支。
      // 更新 current；采用 null。
      // 按条件 list.length 选择处理路径；不满足时继续后续分支。
      // choose：调用choose操作。
      // screen.reset：调用重置操作。
      // draw：调用绘制操作。
      if (current?.id === t.id) { current = null; if (list.length) choose(list[0]); else { screen.reset(); draw(); } }
      // drawTermTabs：调用绘制终端Tabs操作。
      drawTermTabs();
      // 按条件 !list.length 选择处理路径；不满足时继续后续分支。
      // hideDock：调用隐藏Dock操作。
      if (!list.length) hideDock();
    }
    // 显示：在调用或事件触发时处理下方逻辑。
    function show() {
      // 更新 dock.hidden；采用 false。
      dock.hidden = false;
      // layout：调用layout操作。
      layout();
      // 按条件 loading?.version === revision 选择处理路径；不满足时继续后续分支。
      // 返回 loading.promise，本次函数调用到此结束。
      if (loading?.version === revision) return loading.promise;
      // version：版本；此处为 revision。
      const version = revision;
      // 更新 status.textContent；采用 调用 tr 的结果。
      status.textContent = tr("Loading…", "加载中…");
      // promise：promise；此处为 调用 load(version).catch((err) => { if (version !== revision || dock.hidden) return; con
      //  的结果。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：err＝错误信息。
      // 回调：在调用或事件触发时处理下方逻辑。
      // 按条件 loading?.version === version 选择处理路径；不满足时继续后续分支。
      // 更新 loading；采用 null。
      const promise = load(version).catch((err) => {
        // 按条件 version !== revision || dock.hidden 选择处理路径；不满足时继续后续分支。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        if (version !== revision || dock.hidden) return;
        // retry：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
        const retry = button("quiet", "", tr("Try again", "重试"));
        // retry.addEventListener：注册事件处理器，事件发生时才运行回调。
        retry.addEventListener("click", show);
        // status.replaceChildren：替换容器内容，避免旧节点残留。
        status.replaceChildren(document.createTextNode(err.message + " "), retry);
      }).finally(() => { if (loading?.version === version) loading = null; });
      // 更新 loading；采用 按字段组织的对象。
      loading = { version, promise };
      // tick：调用tick操作。
      tick();
      // 返回 promise，本次函数调用到此结束。
      return promise;
    }
    // 隐藏Dock：在调用或事件触发时处理下方逻辑。
    // layout：调用layout操作。
    // clearTimeout：撤销旧定时任务，避免过期回调再执行。
    // input.focus：把键盘焦点移到目标控件。
    function hideDock() {
      // 更新 revision；采用 1。
      revision += 1;
      // 更新 dock.hidden；采用 true。
      dock.hidden = true; layout(); clearTimeout(timer); input.focus();
    }
    // layout：在调用或事件触发时处理下方逻辑。
    function layout() {
      // app.classList.toggle：调用toggle操作。
      app.classList.toggle("term", !dock.hidden);
      // drawHeader：调用绘制Header操作。
      drawHeader();
      // requestAnimationFrame：把下一次绘制安排到浏览器帧周期。
      // 回调：在调用或事件触发时处理下方逻辑。
      requestAnimationFrame(() => fit(true));
    }
    // keys.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
    keys.addEventListener("keydown", (event) => {
      // 按条件 event.isComposing 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (event.isComposing) return;
      // 按条件 (event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "c" && window.getSe 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "c" &&
        window.getSelection()?.toString()) return;
      // 按条件 event.metaKey && event.key.toLowerCase() === "v" 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (event.metaKey && event.key.toLowerCase() === "v") return;          // the paste event sends it
      // 按条件 event.key.length === 1 && !event.ctrlKey && !event.altKey && !event.metaKey 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (event.key.length === 1 && !event.ctrlKey && !event.altKey && !event.metaKey) return;   // the input event
      // value：当前待处理的值；此处为 调用 T.keyInput 的结果。
      const value = T.keyInput(event, screen);
      // 按条件 value 选择处理路径；不满足时继续后续分支。
      // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
      // event.stopPropagation：阻止事件继续向外层冒泡，避免一次操作触发两套逻辑。
      // send：调用发送操作。
      if (value) { event.preventDefault(); event.stopPropagation(); send(value); }
    });
    // keys.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
    keys.addEventListener("input", (event) => {
      // 按条件 event.isComposing 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (event.isComposing) return;
      // 按条件 keys.value 选择处理路径；不满足时继续后续分支。
      // send：调用发送操作。
      // 更新 keys.value；采用 文本 ""。
      if (keys.value) { send(keys.value); keys.value = ""; }
    });
    // keys.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    // 按条件 keys.value 选择处理路径；不满足时继续后续分支。
    // send：调用发送操作。
    // 更新 keys.value；采用 文本 ""。
    keys.addEventListener("compositionend", () => { if (keys.value) { send(keys.value); keys.value = ""; } });
    // keys.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
    keys.addEventListener("paste", (event) => {
      // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
      event.preventDefault();
      // text：当前文本；此处为 调用 event.clipboardData.getData 的结果。
      const text = event.clipboardData.getData("text");
      // send：调用发送操作。
      send(screen.bracketedPaste ? `\x1b[200~${text}\x1b[201~` : text);
    });
    // screenNode.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    // 按条件 !window.getSelection()?.toString() 选择处理路径；不满足时继续后续分支。
    // keys.focus：把键盘焦点移到目标控件。
    screenNode.addEventListener("mouseup", () => { if (!window.getSelection()?.toString()) keys.focus(); });
    // add.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    add.addEventListener("click", () => guard(async () => {
      // 更新 add.disabled；采用 true。
      add.disabled = true;
      // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
      // 更新 add.disabled；采用 false。
      try { await start(); } finally { add.disabled = false; }
    })());
    // interrupt.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    // send：调用发送操作。
    // keys.focus：把键盘焦点移到目标控件。
    interrupt.addEventListener("click", () => { send("\x03"); keys.focus(); });
    // clear.addEventListener：注册事件处理器，事件发生时才运行回调。
    clear.addEventListener("click",
      // 回调：在调用或事件触发时处理下方逻辑。
      // screen.write：调用写入操作。
      // draw：调用绘制操作。
      // send：调用发送操作。
      // keys.focus：把键盘焦点移到目标控件。
      () => { screen.write("\x1b[H\x1b[2J\x1b[3J"); draw(); send("\x0c"); keys.focus(); });
    // hide.addEventListener：注册事件处理器，事件发生时才运行回调。
    hide.addEventListener("click", hideDock);
    // the drawer's height, dragged at its top edge and kept
    // height：显示高度；此处为 调用 recall 的结果。
    const height = recall("freehand.termHeight", 260);
    // document.documentElement.style.setProperty：调用设置Property操作。
    document.documentElement.style.setProperty("--term-height", `${height}px`);
    // grip.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
    // addEventListener：注册事件处理器，事件发生时才运行回调。
    grip.addEventListener("pointerdown", (event) => {
      // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
      event.preventDefault();
      // startY：开始Y；此处为 event.clientY。 from：来自；此处为 dock.getBoundingClientRect().height。
      const startY = event.clientY, from = dock.getBoundingClientRect().height;
      // move：move；此处为 可重复调用的函数，函数体在调用时才执行。
      // move：在调用或事件触发时处理下方逻辑。 参数：e＝当前事件或异常。
      const move = (e) => {
        // h：会话根目录或当前句柄；此处为 调用 Math.max 的结果。
        const h = Math.max(120, Math.min(innerHeight - 200, from + startY - e.clientY));
        // document.documentElement.style.setProperty：调用设置Property操作。
        document.documentElement.style.setProperty("--term-height", `${h}px`);
      };
      // up：up；此处为 可重复调用的函数，函数体在调用时才执行。
      // up：在调用或事件触发时处理下方逻辑。 参数：e＝当前事件或异常。
      // removeEventListener：移除事件处理器，避免重复响应或资源泄漏。
      const up = (e) => {
        // removeEventListener：移除事件处理器，避免重复响应或资源泄漏。
        removeEventListener("pointermove", move); removeEventListener("pointerup", up);
        // keep：调用保留操作。
        keep("freehand.termHeight", Math.max(120, Math.min(innerHeight - 200, from + startY - e.clientY)));
        // fit：调用适配操作。
        fit();
      };
      // addEventListener：注册事件处理器，事件发生时才运行回调。
      addEventListener("pointermove", move); addEventListener("pointerup", up);
    });
    // 返回 按字段组织的对象，本次函数调用到此结束。
    // toggle：在调用或事件触发时处理下方逻辑。
    return { show, hide: hideDock, toggle: () => (dock.hidden ? show() : hideDock()), start,
      // 会话已变更：在调用或事件触发时处理下方逻辑。
      // 更新 current；采用 null。
      // 更新 owner；采用 文本 ""。
      // drawTermTabs：调用绘制终端Tabs操作。
      // screen.reset：调用重置操作。
      // draw：调用绘制操作。
      sessionChanged: () => {
        // 更新 revision；采用 1。
        revision += 1;
        // 更新 list；采用 空数组。
        list = []; current = null; owner = ""; drawTermTabs(); screen.reset(); draw();
        // 按条件 !dock.hidden 选择处理路径；不满足时继续后续分支。
        // show：调用显示操作。
        if (!dock.hidden) show();
      }, screen };
  })();

  // ---- following the page -------------------------------------------------------------------------------------------
  // lastKey：上次键；此处为 文本 ""。 wasBusy：wasBusy；此处为 false。
  let lastKey = "", wasBusy = false;
  // addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。
  addEventListener("freehand-state", () => {
    // key：查找键；此处为 调用 placeKey 的结果。
    const key = placeKey();
    // busy：busy；此处为 调用 Boolean 的结果。
    const busy = Boolean(view.state?.busy);
    // 按条件 key !== lastKey 选择处理路径；不满足时继续后续分支。
    // 更新 summary；采用 null。
    // 更新 scriptsFor；采用 文本 ""。
    // 更新 scripts；采用 空数组。
    // soon：调用soon操作。
    // terminal.sessionChanged：调用会话已变更操作。
    // 按条件 wasBusy && !busy 选择处理路径；不满足时继续后续分支。
    if (key !== lastKey) {
      // 更新 lastKey；采用 key。
      lastKey = key; summary = null; scriptsFor = ""; scripts = [];
      // 按条件 !view.session || key.startsWith("s:") 选择处理路径；不满足时继续后续分支。
      // 更新 view.nextWorktree；采用 按 view.session 选择候选值。
      if (!view.session || key.startsWith("s:")) view.nextWorktree = view.session ? null : view.nextWorktree;
      // drawAll：调用绘制全部操作。
      drawAll(); soon(0); terminal.sessionChanged();
    } else if (wasBusy && !busy) soon(400);                 // a turn has ended: what it changed shows
    // 更新 wasBusy；采用 busy。
    wasBusy = busy;
    // drawHeader：调用绘制Header操作。
    drawHeader();
  });
  // addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。
  addEventListener("focus", () => soon(100));
  // 更新 window.freehandPanels；采用 按字段组织的对象。
  // 摘要：在调用或事件触发时处理下方逻辑。
  window.freehandPanels = { drawTabs, openPanel, togglePanel, terminal, refresh, summary: () => summary };
  // drawAll：调用绘制全部操作。
  drawAll();
})();
