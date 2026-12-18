// 中文导读｜浏览器会话主界面：组织项目列表、会话消息、模型选择、发送、停止、历史编辑和流式展示。
// 主流程：读取 DOM 和偏好 → 请求会话状态 → 建立事件流 → 将增量事件更新到消息节点 → 处理用户动作。
// 设计原因：页面状态 view 与服务器会话状态分开；请求序号防止切换会话后旧响应覆盖新页面，草稿保留用于断线恢复。
// The page of `freehand web` and of the desktop app. No dependencies: it talks to server.py with fetch and one
// EventSource per open session, and draws what control.py reports. md.js turns text into markup.
"use strict";

// $：按选择器查找 DOM 节点的辅助函数；此处为 可重复调用的函数，函数体在调用时才执行。
// $：在调用或事件触发时处理下方逻辑。 参数：id＝id。
const $ = (id) => document.getElementById(id);
// el：用于创建 DOM 节点的辅助函数；此处为 可重复调用的函数，函数体在调用时才执行。
// 创建带类名和文本的 DOM 节点，供各组件复用。 参数：tag＝节点标签；cls＝当前类，供类方法创建或访问同类对象；text＝当前文本。
const el = (tag, cls, text) => {
  // node：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 document.createElement 的结果。
  const node = document.createElement(tag);
  // 按条件 cls 选择处理路径；不满足时继续后续分支。
  // 更新 node.className；采用 cls。
  if (cls) node.className = cls;
  // 按条件 text !== undefined 选择处理路径；不满足时继续后续分支。
  // 更新 node.textContent；采用 text。
  if (text !== undefined) node.textContent = text;
  // 返回 node，本次函数调用到此结束。
  return node;
};
// ICONS：图标；此处为 按字段组织的对象。
const ICONS = {
  menu: "M4 7h16M4 12h16M4 17h16", more: "M5 12h.01M12 12h.01M19 12h.01", send: "M12 19V5M5 12l7-7 7 7",
  moreVertical: "M12 5h.01M12 12h.01M12 19h.01", overview: "M5 4h14v16H5zM8 8h8M8 12h8M8 16h5",
  stop: "M8.5 8.5h7v7h-7z", close: "M6 6l12 12M18 6L6 18", check: "M5 12.5l4.5 4.5L19 7.5",
  plus: "M12 5v14M5 12h14", search: "M17.5 11a6.5 6.5 0 1 1-13 0 6.5 6.5 0 0 1 13 0zM20 20l-4.4-4.4",
  chev: "M9 6l6 6-6 6", down: "M7 10l5 5 5-5", up: "M7 14l5-5 5 5", back: "M15 6l-6 6 6 6",
  external: "M14 4h6v6M20 4l-9 9M18 14v6H4V6h6",
  phone: "M8.5 3h7A1.5 1.5 0 0 1 17 4.5v15a1.5 1.5 0 0 1-1.5 1.5h-7A1.5 1.5 0 0 1 7 19.5v-15A1.5 1.5 0 0 1 8.5 3z"
    + "M11 18h2",
  monitor: "M4 5h16v11H4zM9 20h6M12 16v4",
  sun: "M12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM12 2.5v2M12 19.5v2M4.6 4.6L6 6M18 18l1.4 1.4M2.5 12h2M19.5 12h2"
    + "M4.6 19.4L6 18M18 6l1.4-1.4",
  moon: "M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z",
  globe: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM3.5 9h17M3.5 15h17M12 3c2.4 2.5 3.6 5.5 3.6 9s-1.2 6.5-3.6 9"
    + "c-2.4-2.5-3.6-5.5-3.6-9S9.6 5.5 12 3z",
  trash: "M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3",
  pencil: "M4 20l4.5-1 10-10a2.1 2.1 0 0 0-3-3l-10 10L4 20zM14 7l3 3",
  copy: "M9 9h10v10H9zM5 15V5h10",
  download: "M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5",
  rewind: "M4.5 9.5A8 8 0 1 1 6 16.5M4 4.5v5h5",
  branch: "M6 4v10M6 20a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5zM18 9.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5zM18 9.5c0 5-6 4-11 7",
  pin: "M9 4h6M10 4v5.5L7 13h10l-3-3.5V4M12 13v7",
  side: "M4 5h16v14H4zM9.5 5v14",
  file: "M7 3h7l4 4v14H7zM14 3v4h4",
  folder: "M3 7V5h6l2 2h10v13H3z", folderOpen: "M3 20V5h6l2 2h8v3M3 20l3-10h15l-3 10z", refresh: "M20 5v5h-5M20 10a8 8 0 1 0-1 7",
  terminal: "M3 5h18v14H3zM6 9l3 3-3 3M12 15h5",
  play: "M8 5.5v13l10.5-6.5z", panel: "M4 5h16v14H4zM14.5 5v14", code: "M8.5 7.5L4 12l4.5 4.5M15.5 7.5L20 12l-4.5 4.5",
  gitbranch: "M6.5 3.5v10.5M6.5 20.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5zM17.5 8.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5z"
    + "M17.5 8.5a8.5 8.5 0 0 1-8.6 8.4",
  gear: "M10.2 5.3L10.6 2.9h2.8l.4 2.4L15.5 6l1.9-1.4 2 2L18 8.5l.7 1.7 2.4.4v2.8l-2.4.4-.7 1.7 1.4 1.9-2 2L15.5 18"
    + "l-1.7.7-.4 2.4h-2.8l-.4-2.4L8.5 18l-1.9 1.4-2-2L6 15.5l-.7-1.7-2.4-.4v-2.8l2.4-.4.7-1.7-1.4-1.9 2-2L8.5 6z"
    + "M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0z",
  star: "M12 3.8l2.5 5.1 5.6.8-4.05 3.95.95 5.6L12 16.6l-5 2.65.95-5.6L3.9 9.7l5.6-.8z",
  git: "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM3 12h6M15 12h6",
  inbox: "M4 13h4.5l1.5 2.5h4l1.5-2.5H20M4 13l2.5-8h11L20 13v6H4z",
  activity: "M3 12h4l3-7 4 14 3-7h4",
  prompt: "M5 7.5l4.5 4.5L5 16.5M12 17h7", columns: "M4 5h16v14H4zM12 5v14",
  wrap: "M4 6h16M4 12h12.5a3 3 0 0 1 0 6H13M15 16l-2 2 2 2M4 18h5",
  checkCircle: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM8.5 12.5l2.5 2.5 4.5-5",
};
// icon：图标；此处为 可重复调用的函数，函数体在调用时才执行。
// 图标：在调用或事件触发时处理下方逻辑。 参数：name＝当前名称。
const icon = (name) => {
  // svg：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 document.createElementNS 的结果。
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  // svg.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  svg.setAttribute("viewBox", "0 0 24 24");
  // svg.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  svg.setAttribute("class", "i");
  // svg.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  svg.setAttribute("aria-hidden", "true");
  // path：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 document.createElementNS 的结果。
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  // path.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  path.setAttribute("d", ICONS[name]);
  // 按条件 name === "more" || name === "moreVertical" 选择处理路径；不满足时继续后续分支。
  // path.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  if (name === "more" || name === "moreVertical") path.setAttribute("stroke-width", "2.6");
  // svg.append：把子节点加入当前容器。
  svg.append(path);
  // 返回 svg，本次函数调用到此结束。
  return svg;
};
// Activity's trace, and the logo's colours it takes while something works: drawn twice over its width, mirrored,
// and slid along by that much so the loop has no seam
// activityGlyph：activityGlyph；此处为 可重复调用的函数，函数体在调用时才执行。
// activityGlyph：在调用或事件触发时处理下方逻辑。
const activityGlyph = () => {
  // ns：ns；此处为 文本 "http://www.w3.org/2000/svg"。 svg：svg；此处为 调用 icon 的结果。
  const ns = "http://www.w3.org/2000/svg", svg = icon("activity");
  // node：当前 DOM 节点；此处为 可重复调用的函数，函数体在调用时才执行。
  // node：在调用或事件触发时处理下方逻辑。 参数：name＝当前名称；attrs＝属性。
  const node = (name, attrs) => {
    // n：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 document.createElementNS 的结果。
    const n = document.createElementNS(ns, name);
    // 逐项遍历 Object.entries(attrs)；读取成员值。
    // k：遍历时的键或位置；此处为 undefined（没有显式提供值）。 v：遍历时对应的值；此处为 undefined（没有显式提供值）。
    // n.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
    // 返回 n，本次函数调用到此结束。
    return n;
  };
  // grad：grad；此处为 调用 node 的结果。
  const grad = node("linearGradient", { id: "activity-flow", gradientUnits: "userSpaceOnUse", spreadMethod: "reflect",
                                        x1: "3", y1: "0", x2: "21", y2: "0" });
  // colors：colors；此处为 有序数组。
  const colors = ["#ffc42e", "#ff8a2a", "#ff4a4a", "#ff4d8d", "#d43dd0", "#7a4dff", "#3a78ff", "#22c3f3"];
  // colors.forEach：调用用于Each操作。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：c＝当前字符或组件；n＝数量或长度。
  colors.forEach((c, n) => grad.append(node("stop", { offset: String(n / (colors.length - 1)), "stop-color": c })));
  // 按条件 !matchMedia("(prefers-reduced-motion: reduce)").matches 选择处理路径；不满足时继续后续分支。
  if (!matchMedia("(prefers-reduced-motion: reduce)").matches) {
    // grad.append：把子节点加入当前容器。
    grad.append(node("animateTransform", { attributeName: "gradientTransform", type: "translate", from: "0 0",
                                           to: "36 0", dur: "4s", repeatCount: "indefinite" }));
  }
  // defs：defs；此处为 调用 node 的结果。
  const defs = node("defs", {});
  // defs.append：把子节点加入当前容器。
  defs.append(grad);
  // svg.prepend：调用prepend操作。
  svg.prepend(defs);
  // 返回 svg，本次函数调用到此结束。
  return svg;
};
// desktop：desktop；此处为 window.freehandDesktop || null。
const desktop = window.freehandDesktop || null;
// MOD：按操作系统选择的主快捷键名称；此处为 按 /Mac|iPhone|iPad/.test(navigator.platform) 选择候选值。
const MOD = /Mac|iPhone|iPad/.test(navigator.platform) ? "⌘" : "Ctrl+";
// view：浏览器当前会话与交互状态；此处为 按字段组织的对象。
const view = {
  cwd: undefined, overview: null, session: null, state: null, stream: null, text: null, tool: null,
  group: null, working: null, pendingRender: false, paced: new Set(), waiting: [], images: [], turnStart: 0,
  label: "", workDescription: "", filter: "",
  editing: null, popupItems: [], popupAt: 0, popupPick: null, drawer: null,
  userMessages: new Set(), sending: false, diag: [], sent: [], files: [], commands: [], projectsShown: 0,
  busyIds: null, changes: null, retry: null, retryTimer: null, callNodes: new Set(), assetTicket: "",
  assetTimer: null,
};
// What only this browser needs to remember (which projects are folded): gone in a private window, and that is fine.
// recall：带异常回退的浏览器偏好读取函数；此处为 可重复调用的函数，函数体在调用时才执行。
// recall：在调用或事件触发时处理下方逻辑。 参数：key＝查找键；fallback＝读取失败或缺失时的备用值。
const recall = (key, fallback) => {
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  // 返回 JSON.parse(localStorage.getItem(key)) ?? fallback，本次函数调用到此结束。
  // 返回 fallback，本次函数调用到此结束。
  try { return JSON.parse(localStorage.getItem(key)) ?? fallback; } catch { return fallback; }
};
// keep：带异常保护的浏览器偏好保存函数；此处为 可重复调用的函数，函数体在调用时才执行。
// 保留：在调用或事件触发时处理下方逻辑。 参数：key＝查找键；value＝当前待处理的值。
// 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
// localStorage.setItem：写入当前 origin 的浏览器存储。
const keep = (key, value) => { try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* not kept */ } };
// 更新 view.folded；采用 创建 Set 实例。
view.folded = new Set(recall("folded", []));
// 更新 view.sectionsFolded；采用 创建 Set 实例。
view.sectionsFolded = new Set(recall("sectionsFolded", []));   // Pinned, Conversations or Projects, folded
// 更新 view.unfolded；采用 创建 Set 实例。
view.unfolded = new Set();                            // projects showing every session, not only the latest few
// 更新 view.next；采用 调用 recall 的结果。
view.next = recall("next", null);                     // the model and effort picked before there is a session

// One fetch's answer, as api() and the group fetches both read one: a 401/403 is the page outliving its server
// (STALE), anything else not-ok raises the server's message. The group fetches share this so they cannot show
// "The request failed." where api() would say the page is stale. Not named "answer": tests assign that global.
// readResponse：读取响应；此处为 可重复调用的函数，函数体在调用时才执行。
// 统一解析 JSON 与认证错误，让不同请求入口显示一致的恢复提示。 参数：response＝服务端响应。
const readResponse = async (response) => {
  // data：本次读写的数据；此处为 等待 response.json().catch(() => ({ error: `The server answered ${response.status}.` })) 完成后的结果
  // 。
  // 回调：在调用或事件触发时处理下方逻辑。
  const data = await response.json().catch(() => ({ error: `The server answered ${response.status}.` }));
  // 按条件 response.status === 401 || response.status === 403 选择处理路径；不满足时继续后续分支。
  // 抛出 Object.assign(new Error(STALE), { code: "stale" })，交给调用方的错误路径处理。
  if (response.status === 401 || response.status === 403) throw Object.assign(new Error(STALE), { code: "stale" });
  // 按条件 !response.ok 选择处理路径；不满足时继续后续分支。
  if (!response.ok) {
    // 抛出 Object.assign(new Error(data.error || "The request failed."), data, { httpStatus: r，交给调用方的错误路径处理。
    throw Object.assign(new Error(data.error || "The request failed."), data, { httpStatus: response.status });
  }
  // 返回 data，本次函数调用到此结束。
  return data;
};

// 统一发送经过认证的本地 API 请求并处理失败。 参数：path＝文件或资源路径；body＝请求、响应或文档正文。
async function api(path, body) {
  // headers：HTTP 请求或响应头；此处为 按字段组织的对象。
  const headers = { ...window.freehandAuthHeaders() };
  // 按条件 body !== undefined 选择处理路径；不满足时继续后续分支。
  // 更新 headers["Content-Type"]；采用 文本 "application/json"。
  if (body !== undefined) headers["Content-Type"] = "application/json";
  // options：选项集合；此处为 按 body === undefined 选择候选值。
  const options = body === undefined ? { headers } : { method: "POST", headers, body: JSON.stringify(body) };
  // response：服务端响应；此处为 undefined（没有显式提供值）。
  let response;
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  try {
    // 更新 response；采用 等待 fetch(path, options) 完成后的结果。
    response = await fetch(path, options);
  } catch {                                           // the browser's "Failed to fetch" says nothing to act on
    // 抛出 Object.assign(new Error(GONE), { code: "gone" })，交给调用方的错误路径处理。
    throw Object.assign(new Error(GONE), { code: "gone" });
  }
  // 返回 调用 readResponse 的结果，本次函数调用到此结束。
  return readResponse(response);
}
// GONE：本地服务不可达时展示的提示；此处为 文本 "Freehand's server cannot be reached. Is `fre。
const GONE = "Freehand's server cannot be reached. Is `freehand web` still running? What you typed is kept.";
// STALE：页面认证已过期时展示的恢复提示；此处为 "This page is from a server that has since restarted. Open the address `freehand we。
const STALE = "This page is from a server that has since restarted. Open the address `freehand web` printed "
  + "(running it again prints it); what you typed is kept.";
// at：当前处理位置或索引；此处为 可重复调用的函数，函数体在调用时才执行。
// 位置：在调用或事件触发时处理下方逻辑。 参数：path＝文件或资源路径。
const at = (path) => `/api/sessions/${view.session}/${path}`;
// withTicket：附带短期资源票据；此处为 可重复调用的函数，函数体在调用时才执行。
// 附带短期资源票据：在调用或事件触发时处理下方逻辑。 参数：path＝文件或资源路径；ticket＝限定路径与有效期的资源访问票据。
const withTicket = (path, ticket) => `${path}${path.includes("?") ? "&" : "?"}ticket=${encodeURIComponent(ticket)}`;
// authURL：认证URL；此处为 可重复调用的函数，函数体在调用时才执行。
// 认证URL：在调用或事件触发时处理下方逻辑。 参数：path＝文件或资源路径。
const authURL = (path) => {
  // 按条件 !view.assetTicket 选择处理路径；不满足时继续后续分支。
  // 抛出 new Error("This conversation has no asset ticket; reopen it.")，交给调用方的错误路径处理。
  if (!view.assetTicket) throw new Error("This conversation has no asset ticket; reopen it.");
  // 返回 调用 withTicket 的结果，本次函数调用到此结束。
  return withTicket(path, view.assetTicket);
};
// scheduleAssetTicket：scheduleAsset短期资源票据；此处为 可重复调用的函数，函数体在调用时才执行。
// 提前安排票据续期，避免图片和事件流在使用中突然失效。 参数：id＝id；expiresIn＝票据剩余有效期，单位为秒。
const scheduleAssetTicket = (id, expiresIn) => {
  // clearTimeout：撤销旧定时任务，避免过期回调再执行。
  clearTimeout(view.assetTimer);
  // 更新 view.assetTimer；采用 null。
  view.assetTimer = null;
  // 按条件 !(Number(expiresIn) > 0) 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!(Number(expiresIn) > 0)) return;
  // 更新 view.assetTimer；采用 调用 setTimeout 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。
  // 按条件 view.session === id 选择处理路径；不满足时继续后续分支。
  view.assetTimer = setTimeout(() => { if (view.session === id) void refreshAssetTicket(id); },
                               Math.max(250, Number(expiresIn) * 500));
};
// The ticket the page holds is given more time, not replaced: the URLs already built with it (an image not loaded
// yet, the event stream when it reconnects) carry it, and a new one would leave them refused once the old ran out.
// refreshAssetTicket：刷新Asset短期资源票据；此处为 可重复调用的函数，函数体在调用时才执行。
// 延长资源票据的有效期；结合会话序号丢弃过期异步结果。 参数：id＝id。
const refreshAssetTicket = async (id) => {
  // held：当前持有的资源票据；此处为 view.assetTicket。 load：加载；此处为 sessionLoad。
  const held = view.assetTicket, load = sessionLoad;
  // current：判断异步结果是否仍属于当前页面的函数或当前值；此处为 可重复调用的函数，函数体在调用时才执行。
  // 当前：在调用或事件触发时处理下方逻辑。
  const current = () => view.session === id && load === sessionLoad;
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  try {
    // scope：资源票据可访问的路径范围；此处为 调用 encodeURIComponent 的结果。
    const scope = encodeURIComponent(`/api/sessions/${id}/`);
    // data：本次读写的数据；此处为 等待 api(`/api/ticket?scope=${scope}&held=${encodeURIComponent(held)}`) 完成后的结果。
    const data = await api(`/api/ticket?scope=${scope}&held=${encodeURIComponent(held)}`);
    // 按条件 !current() 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (!current()) return;
    // 更新 view.assetTicket；采用 data.ticket。
    view.assetTicket = data.ticket;
    // scheduleAssetTicket：调用scheduleAsset短期资源票据操作。
    scheduleAssetTicket(id, data.expires_in);
    // It had run out all the same (the computer slept past it): what the page built with it is refused now, so
    // the session is loaded again, as it is after a lost connection.
    // 按条件 data.ticket !== held 选择处理路径；不满足时继续后续分支。
    // guard(openSession)：调用辅助操作。
    if (data.ticket !== held) guard(openSession)(id);
  } catch {
    // 按条件 current() 选择处理路径；不满足时继续后续分支。
    // 更新 view.assetTimer；采用 调用 setTimeout 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。
    if (current()) view.assetTimer = setTimeout(() => { void refreshAssetTicket(id); }, 30000);
  }
};
// exportSession：export会话；此处为 可重复调用的函数，函数体在调用时才执行。
// export会话：在调用或事件触发时处理下方逻辑。 参数：id＝id；format＝格式化。
const exportSession = async (id, format = "") => {
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  // 捕获异常；err 保留本次失败原因。
  try {
    // blob：blob；此处为 等待 fetchBlob(`/api/sessions/${id}/export${format ? `?format=${format}` : ""}`) 完成后的结果。
    const blob = await fetchBlob(`/api/sessions/${id}/export${format ? `?format=${format}` : ""}`);
    // saveBlob：调用保存Blob操作。
    saveBlob(blob, `freehand-${id}.${format || "html"}`);
  } catch (err) {
    // notice：调用notice操作。
    notice(err.message);
  }
};
// downloadFile：download文件；此处为 可重复调用的函数，函数体在调用时才执行。
// download文件：在调用或事件触发时处理下方逻辑。 参数：sid＝会话编号；path＝文件或资源路径；name＝当前名称。
const downloadFile = async (sid, path, name) => {
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  // 捕获异常；err 保留本次失败原因。
  try {
    // saveBlob：调用保存Blob操作。
    saveBlob(await fetchBlob(`/api/sessions/${sid}/download?path=${encodeURIComponent(path)}`), name);
  } catch (err) {
    // notice：调用notice操作。
    notice(err.message);
  }
};
// fetchBlob：获取Blob；此处为 可重复调用的函数，函数体在调用时才执行。
// 获取Blob：在调用或事件触发时处理下方逻辑。 参数：path＝文件或资源路径。
const fetchBlob = async (path) => {
  // response：服务端响应；此处为 undefined（没有显式提供值）。
  let response;
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  try {
    // 更新 response；采用 等待 fetch(path, { headers: window.freehandAuthHeaders() }) 完成后的结果。
    response = await fetch(path, { headers: window.freehandAuthHeaders() });
  } catch {
    // 抛出 Object.assign(new Error(GONE), { code: "gone" })，交给调用方的错误路径处理。
    throw Object.assign(new Error(GONE), { code: "gone" });
  }
  // 按条件 !response.ok 选择处理路径；不满足时继续后续分支。
  if (!response.ok) {
    // data：本次读写的数据；此处为 等待 response.json().catch(() => ({})) 完成后的结果。
    // 回调：在调用或事件触发时处理下方逻辑。
    const data = await response.json().catch(() => ({}));
    // 抛出 Object.assign(new Error(data.error || `The server answered ${response.status}.`), d，交给调用方的错误路径处理。
    throw Object.assign(new Error(data.error || `The server answered ${response.status}.`), data,
                          { httpStatus: response.status });
  }
  // 返回 调用 response.blob 的结果，本次函数调用到此结束。
  return response.blob();
};
// saveURL：保存URL；此处为 可重复调用的函数，函数体在调用时才执行。
// 保存URL：在调用或事件触发时处理下方逻辑。 参数：url＝目标 URL；name＝当前名称。
const saveURL = (url, name) => {
  // a：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const a = el("a");
  // 更新 a.href；采用 url。
  a.href = url;
  // 更新 a.download；采用 name。
  a.download = name;
  // document.body.append：把子节点加入当前容器。
  document.body.append(a);
  // a.click：调用click操作。
  a.click();
  // a.remove：调用移除操作。
  a.remove();
};
// saveBlob：保存Blob；此处为 可重复调用的函数，函数体在调用时才执行。
// 保存Blob：在调用或事件触发时处理下方逻辑。 参数：blob＝blob；name＝当前名称。
const saveBlob = (blob, name) => {
  // url：目标 URL；此处为 调用 URL.createObjectURL 的结果。
  const url = URL.createObjectURL(blob);
  // saveURL：调用保存URL操作。
  saveURL(url, name);
  // setTimeout：调用设置超时操作。
  // 回调：在调用或事件触发时处理下方逻辑。
  setTimeout(() => URL.revokeObjectURL(url), 60000);
};
// locationBody：location正文；此处为 可重复调用的函数，函数体在调用时才执行。
// location正文：在调用或事件触发时处理下方逻辑。
const locationBody = () => view.cwd === null ? { project: null } : { cwd: view.cwd };
// withCwd：附带Cwd；此处为 可重复调用的函数，函数体在调用时才执行。
// 附带Cwd：在调用或事件触发时处理下方逻辑。 参数：path＝文件或资源路径。
const withCwd = (path) => view.cwd === undefined ? path
  : `${path}${path.includes("?") ? "&" : "?"}${view.cwd === null ? "no_project=1"
    : `cwd=${encodeURIComponent(view.cwd)}`}`;
// The other saved connections' model lists are fetched with fetch rather than api(): the panel's group requests
// must not be mistaken for the default list's (an upstream picker test holds every /api/models request it sees).
// Errors surface as the server's message, shown inline in the connection's group.
// fetchConnectionModels：获取连接模型；此处为 可重复调用的函数，函数体在调用时才执行。
// 获取连接模型：在调用或事件触发时处理下方逻辑。 参数：id＝id。
const fetchConnectionModels = async (id) => {
  // response：服务端响应；此处为 undefined（没有显式提供值）。
  let response;
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  try {
    // 更新 response；采用 等待 fetch(withCwd(`/api/models?connection=${encodeURIComponent(id)}`), { headers: windo 完成后的结果
    // 。
    response = await fetch(withCwd(`/api/models?connection=${encodeURIComponent(id)}`),
                           { headers: window.freehandAuthHeaders() });
  } catch {
    // 抛出 Object.assign(new Error(GONE), { code: "gone" })，交给调用方的错误路径处理。
    throw Object.assign(new Error(GONE), { code: "gone" });
  }
  // 返回 调用 readResponse 的结果，本次函数调用到此结束。
  return readResponse(response);
};

// ---- small things -------------------------------------------------------------------------------------------------
// cap：本次允许的最大输出 token 数；此处为 可重复调用的函数，函数体在调用时才执行。
// 上限：在调用或事件触发时处理下方逻辑。 参数：text＝当前文本。
const cap = (text) => text.charAt(0).toUpperCase() + text.slice(1);

// A popover shares the browser's top layer with modal dialogs; z-index alone cannot put a notice above them.
// toastHost：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 $ 的结果。
const toastHost = $("toasts");
// toastObserver：toast观察器；此处为 null。
let toastObserver = null;
// 位置Toasts：在调用或事件触发时处理下方逻辑。
function placeToasts() {
  // host：目标主机名；此处为 toastHost。
  const host = toastHost;
  // parent：父级；此处为 按 host.childElementCount 选择候选值。
  const parent = host.childElementCount
    ? [...document.querySelectorAll("dialog[open]")].at(-1) || document.body : document.body;
  // popover：popover；此处为 typeof host.showPopover === "function"。
  const popover = typeof host.showPopover === "function";
  // 按条件 popover 选择处理路径；不满足时继续后续分支。
  // host.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  if (popover) host.setAttribute("popover", "manual");
  // 按条件 host.parentElement !== parent || !host.childElementCount 选择处理路径；不满足时继续后续分支。
  if (host.parentElement !== parent || !host.childElementCount) {
    // 按条件 popover && host.matches(":popover-open") 选择处理路径；不满足时继续后续分支。
    // host.hidePopover：调用隐藏Popover操作。
    if (popover && host.matches(":popover-open")) host.hidePopover();
    // 按条件 host.parentElement !== parent 选择处理路径；不满足时继续后续分支。
    // parent.append：把子节点加入当前容器。
    if (host.parentElement !== parent) parent.append(host);
  }
  // Keeping the host inside the active dialog also keeps Undo buttons out of the modal's inert subtree.
  // 按条件 popover && host.childElementCount && !host.matches(":popover-open") 选择处理路径；不满足时继续后续分支。
  // host.showPopover：调用显示Popover操作。
  if (popover && host.childElementCount && !host.matches(":popover-open")) host.showPopover();
}

// *mark* "done": a finished session's notice, led by the same check as its notification
// toast：在调用或事件触发时处理下方逻辑。 参数：text＝当前文本；action＝操作；mark＝显示标记。
function toast(text, action = null, mark = null) {
  // host：目标主机名；此处为 toastHost。 node：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const host = toastHost, node = el("div", "toast");
  // 按条件 mark === "done" 选择处理路径；不满足时继续后续分支。
  if (mark === "done") {
    // badge：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const badge = el("span", "toast-mark");
    // badge.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    badge.setAttribute("aria-hidden", "true");
    // badge.append：把子节点加入当前容器。
    badge.append(icon("check"));
    // node.append：把子节点加入当前容器。
    node.append(badge);
  }
  // node.append：把子节点加入当前容器。
  node.append(el("span", "toast-message", cap(text)));
  // timer：延后执行的定时器句柄；此处为 undefined（没有显式提供值）。
  let timer;
  // pause：pause；此处为 可重复调用的函数，函数体在调用时才执行。
  // pause：在调用或事件触发时处理下方逻辑。
  const pause = () => clearTimeout(timer);
  // leave：leave；此处为 可重复调用的函数，函数体在调用时才执行。
  // leave：在调用或事件触发时处理下方逻辑。
  const leave = () => {
    // 按条件 !node.isConnected 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (!node.isConnected) return;
    // node.classList.add：把成员加入去重集合。
    node.classList.add("out");
    // setTimeout：调用设置超时操作。
    // 回调：在调用或事件触发时处理下方逻辑。
    setTimeout(() => node.remove(), 200);
  };
  // arm：arm；此处为 可重复调用的函数，函数体在调用时才执行。
  // arm：在调用或事件触发时处理下方逻辑。
  // pause：调用pause操作。
  // 更新 timer；采用 调用 setTimeout 的结果。
  const arm = () => { pause(); timer = setTimeout(leave, action ? 6000 : 3000); };
  // node.addEventListener：注册事件处理器，事件发生时才运行回调。
  node.addEventListener("pointerenter", pause);
  // node.addEventListener：注册事件处理器，事件发生时才运行回调。
  node.addEventListener("pointerleave", arm);
  // node.addEventListener：注册事件处理器，事件发生时才运行回调。
  node.addEventListener("focusin", pause);
  // node.addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
  // 按条件 !node.contains(event.relatedTarget) 选择处理路径；不满足时继续后续分支。
  // arm：调用arm操作。
  node.addEventListener("focusout", (event) => { if (!node.contains(event.relatedTarget)) arm(); });
  // 按条件 action 选择处理路径；不满足时继续后续分支。
  if (action) {
    // button：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const button = el("button", "", action[0]);
    // 更新 button.type；采用 文本 "button"。
    button.type = "button";
    // button.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    // pause：调用pause操作。
    // node.remove：调用移除操作。
    // action[1]：调用辅助操作。
    button.addEventListener("click", () => { pause(); node.remove(); action[1](); });
    // node.append：把子节点加入当前容器。
    node.append(button);
  }
  // 按条件 !toastObserver 选择处理路径；不满足时继续后续分支。
  if (!toastObserver) {
    // 更新 toastObserver；采用 创建 MutationObserver 实例。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：records＝持久记录集合。
    toastObserver = new MutationObserver((records) => {
      // 按条件 records.some((r) => r.target === host || r.target instanceof HTMLDialogElement || [ 选择处理路径；不满足时继续后续分支。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：r＝当前记录或红色通道。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
      // placeToasts：调用位置Toasts操作。
      if (records.some((r) => r.target === host || r.target instanceof HTMLDialogElement
        || [...r.addedNodes, ...r.removedNodes].some((n) => n instanceof HTMLDialogElement))) placeToasts();
    });
    // toastObserver.observe：调用通知观察器操作。
    toastObserver.observe(document.body, { childList: true, subtree: true, attributes: true,
      attributeFilter: ["open"] });
  }
  // host.append：把子节点加入当前容器。
  host.append(node);
  // placeToasts：调用位置Toasts操作。
  placeToasts();
  // arm：调用arm操作。
  arm();
  // 返回 node，本次函数调用到此结束。
  return node;
}

// For a screen reader: said once, politely (the conversation itself is not a live region, or every word of a
// streaming reply would be read out as it comes).
// announce：在调用或事件触发时处理下方逻辑。 参数：text＝当前文本。
function announce(text) {
  // box：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 $ 的结果。
  const box = $("announce");
  // 更新 box.textContent；采用 文本 ""。
  box.textContent = "";
  // setTimeout：调用设置超时操作。
  // 回调：在调用或事件触发时处理下方逻辑。
  // 更新 box.textContent；采用 text。
  setTimeout(() => { box.textContent = text; }, 50);
}

// recordDiag：在调用或事件触发时处理下方逻辑。 参数：where＝目标位置；detail＝详细信息。
function recordDiag(where, detail) {
  // view.diag.push：按顺序保存新项。
  view.diag.push({ at: new Date().toISOString(), where, detail: String(detail || "").slice(0, 500) });
  // 按条件 view.diag.length > 30 选择处理路径；不满足时继续后续分支。
  // view.diag.shift：调用shift操作。
  if (view.diag.length > 30) view.diag.shift();
}

// notice：在调用或事件触发时处理下方逻辑。 参数：text＝当前文本；copyDiag＝复制Diag。
function notice(text, { copyDiag = false } = {}) {
  // box：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 $ 的结果。
  const box = $("notice");
  // box.replaceChildren：替换容器内容，避免旧节点残留。
  box.replaceChildren();
  // 按条件 !text 选择处理路径；不满足时继续后续分支。
  // 更新 box.hidden；采用 true。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!text) { box.hidden = true; return; }
  // box.append：把子节点加入当前容器。
  box.append(el("span", "", text));
  // close：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const close = el("button", "icon close", "✕");
  // 更新 close.type；采用 文本 "button"。
  close.type = "button";
  // close.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  close.setAttribute("aria-label", "Dismiss");
  // close.addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。
  // notice：调用notice操作。
  // input.focus：把键盘焦点移到目标控件。
  close.addEventListener("click", () => { notice(""); input.focus(); });
  // 按条件 copyDiag && view.diag.length 选择处理路径；不满足时继续后续分支。
  if (copyDiag && view.diag.length) {
    // btn：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const btn = el("button", "btn", "Copy diagnostics");
    // 更新 btn.type；采用 文本 "button"。
    btn.type = "button";
    // 更新 btn.style.marginLeft；采用 文本 "10px"。
    btn.style.marginLeft = "10px";
    // btn.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    btn.addEventListener("click", () => {
      // payload：传输或事件载荷；此处为 按字段组织的对象。
      const payload = { version: view.overview?.version, platform: desktop?.platform || "web",
                        session: view.session, errors: view.diag };
      // copy：调用复制操作。
      copy(JSON.stringify(payload, null, 2), "diagnostics copied");
    });
    // box.append：把子节点加入当前容器。
    box.append(btn);
  }
  // box.append：把子节点加入当前容器。
  box.append(close);
  // 更新 box.hidden；采用 false。
  box.hidden = false;
}

// guard：guard；此处为 可重复调用的函数，函数体在调用时才执行。
// guard：在调用或事件触发时处理下方逻辑。 参数：fn＝待调用函数；scoped＝scoped。
// 回调：在调用或事件触发时处理下方逻辑。 参数：args＝解析后的参数。
const guard = (fn, scoped = false) => async (...args) => {
  // load：加载；此处为 sessionLoad。
  const load = sessionLoad;
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  // 捕获异常；err 保留本次失败原因。
  try {
    // 返回 等待 fn(...args) 完成后的结果，本次函数调用到此结束。
    return await fn(...args);
  } catch (err) {
    // recordDiag：调用recordDiag操作。
    recordDiag("ui", err?.stack || err?.message || err);
    // 按条件 !scoped || load === sessionLoad 选择处理路径；不满足时继续后续分支。
    if (!scoped || load === sessionLoad) {
      // notice：调用notice操作。
      notice(err?.message || "Something went wrong.", { copyDiag: !(err && err.code) });
    }
    // 返回 undefined，本次函数调用到此结束。
    return undefined;
  }
};

// window.addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
window.addEventListener("error", (event) => {
  // recordDiag：调用recordDiag操作。
  recordDiag("error", event.error?.stack || event.message);
  // notice：调用notice操作。
  notice(`Unexpected interface error: ${event.message || "unknown"}`, { copyDiag: true });
});
// A site icon that does not load (offline, blocked, no icon) becomes the local globe, now and in later renders.
// document.addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
document.addEventListener("error", (event) => {
  // img：img；此处为 event.target。
  const img = event.target;
  // 按条件 !(img instanceof HTMLImageElement) || !img.classList.contains("web-favicon") 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!(img instanceof HTMLImageElement) || !img.classList.contains("web-favicon")) return;
  // faviconFailed.add：把成员加入去重集合。
  faviconFailed.add(img.dataset.host);
  // 更新 img.outerHTML；采用 调用 glyph 的结果。
  img.outerHTML = glyph("globe", "i web-icon");
}, true);
// window.addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
window.addEventListener("unhandledrejection", (event) => {
  // msg：当前消息；此处为 event.reason?.message || String(event.reason || "unhandled promise rejection")。
  const msg = event.reason?.message || String(event.reason || "unhandled promise rejection");
  // recordDiag：调用recordDiag操作。
  recordDiag("rejection", event.reason?.stack || msg);
  // notice：调用notice操作。
  notice(`Unexpected error: ${msg}`, { copyDiag: true });
});

// 复制：在调用或事件触发时处理下方逻辑。 参数：text＝当前文本；said＝已输出；button＝button。
async function copy(text, said = "copied", button = null) {
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  try {
    await navigator.clipboard.writeText(text);
    // 按条件 button 选择处理路径；不满足时继续后续分支。
    // toast：调用toast操作。
    if (button) {
      // 按条件 !button._copyOriginal 选择处理路径；不满足时继续后续分支。
      // 更新 button._copyOriginal；采用 有序数组。
      if (!button._copyOriginal) button._copyOriginal = [button.innerHTML, button.title,
                                                        button.getAttribute("aria-label")];
      // clearTimeout：撤销旧定时任务，避免过期回调再执行。
      clearTimeout(button._copyTimer);
      // button.replaceChildren：替换容器内容，避免旧节点残留。
      button.replaceChildren(icon("check"));
      // button.classList.add：把成员加入去重集合。
      button.classList.add("copied");
      // 更新 button.title；采用 文本 "Copied"。
      button.title = "Copied";
      // button.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      button.setAttribute("aria-label", "Copied");
      // 更新 button._copyTimer；采用 调用 setTimeout 的结果。
      // 回调：在调用或事件触发时处理下方逻辑。
      button._copyTimer = setTimeout(() => {
        // html：HTML；此处为 button._copyOriginal。 title：界面标题；此处为 button._copyOriginal。 label：用于显示的简短标签；此处为 button._cop
        // yOriginal。
        const [html, title, label] = button._copyOriginal;
        // 更新 button.innerHTML；采用 html。
        button.innerHTML = html;
        // 更新 button.title；采用 title。
        button.title = title;
        // 按条件 label === null 选择处理路径；不满足时继续后续分支。
        // button.removeAttribute：移除不再适用的节点属性。
        // button.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
        if (label === null) button.removeAttribute("aria-label"); else button.setAttribute("aria-label", label);
        // button.classList.remove：调用移除操作。
        button.classList.remove("copied");
        // 更新 button._copyOriginal；采用 null。
        button._copyOriginal = null;
      }, 1600);
      // announce：调用announce操作。
      announce(said);
    } else toast(said);
  } catch {
    // toast：调用toast操作。
    toast("could not reach the clipboard");
  }
}

// tokens：token；此处为 可重复调用的函数，函数体在调用时才执行。
// token：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
const tokens = (n) => n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1000 ? `${(n / 1000).toFixed(n >= 1e5 ? 0 : 1)}K`
  : String(n || 0);
// short：简短；此处为 可重复调用的函数，函数体在调用时才执行。
// 简短：在调用或事件触发时处理下方逻辑。 参数：path＝文件或资源路径。
const short = (path) => path === null ? "No project" : view.overview && path.startsWith(view.overview.home)
  ? "~" + path.slice(view.overview.home.length) : path;
// plural：plural；此处为 可重复调用的函数，函数体在调用时才执行。
// plural：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度；word＝当前单词。
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

// 时长：在调用或事件触发时处理下方逻辑。 参数：s＝当前字符串或状态对象。
function duration(s) {
  // 更新 s；采用 调用 Math.round 的结果。
  s = Math.round(s);
  // 返回 按 s >= 3600 选择候选值，本次函数调用到此结束。
  return s >= 3600 ? `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`
    : s >= 60 ? `${Math.floor(s / 60)}m ${s % 60}s` : `${s}s`;
}

// when：发生时机；此处为 可重复调用的函数，函数体在调用时才执行。
// 发生时机：在调用或事件触发时处理下方逻辑。 参数：ts＝ts。
const when = (ts) => {
  // s：当前字符串或状态对象；此处为 调用 Math.max 的结果。
  const s = Math.max(Date.now() / 1000 - ts, 0);
  // 返回 按 s < 90 选择候选值，本次函数调用到此结束。
  return s < 90 ? "now" : s < 3600 ? `${Math.round(s / 60)}m` : s < 86400 ? `${Math.round(s / 3600)}h`
    : s < 7 * 86400 ? `${Math.round(s / 86400)}d`
      : new Date(ts * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric" });
};
// baseName：基础名称；此处为 可重复调用的函数，函数体在调用时才执行。
// 基础名称：在调用或事件触发时处理下方逻辑。 参数：path＝文件或资源路径。
const baseName = (path) => path.split("/").filter(Boolean).pop() || "/";
// "none" is thinking off; a model that only turns thinking on or off is offered ["none", "high"]: off and on.
// effortName：推理强度名称；此处为 可重复调用的函数，函数体在调用时才执行。
// 推理强度名称：在调用或事件触发时处理下方逻辑。 参数：effort＝推理强度；offered＝当前服务或界面允许选择的候选值。
const effortName = (effort, offered) => (effort === "none" ? "Off"
  : effort === "high" && offered?.length === 2 && offered[0] === "none" ? "On"
  : ({ xhigh: "Extra high" })[effort] || cap(effort));
// The levels in order, as the server has them (session.fit_effort): the nearest offered one, a higher one on a tie,
// and thinking is never turned off in place of a level.
// LEVELS：级别；此处为 有序数组。
const LEVELS = ["none", "low", "medium", "high", "xhigh", "max"];
// 适配推理强度：在调用或事件触发时处理下方逻辑。 参数：effort＝推理强度；offered＝当前服务或界面允许选择的候选值。
function fitEffort(effort, offered) {
  // 按条件 !offered?.length || offered.includes(effort) 选择处理路径；不满足时继续后续分支。
  // 返回 effort，本次函数调用到此结束。
  if (!offered?.length || offered.includes(effort)) return effort;
  // at：当前处理位置或索引；此处为 按 LEVELS.includes(effort) 选择候选值。
  const at = LEVELS.includes(effort) ? LEVELS.indexOf(effort) : LEVELS.indexOf("high");
  // on：响应；此处为 调用 offered.filter 的结果。 choices：choices；此处为 按 on.length 选择候选值。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：e＝当前事件或异常。
  const on = offered.filter((e) => e !== "none"), choices = on.length ? on : offered;
  // far：far；此处为 可重复调用的函数，函数体在调用时才执行。
  // far：在调用或事件触发时处理下方逻辑。 参数：e＝当前事件或异常。
  const far = (e) => Math.abs(LEVELS.indexOf(e) - at);
  // 返回 调用 choices.reduce 的结果，本次函数调用到此结束。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：best＝best；e＝当前事件或异常。
  return choices.reduce((best, e) => (far(e) < far(best) || (far(e) === far(best)
    && LEVELS.indexOf(e) > LEVELS.indexOf(best)) ? e : best));
}

// apply主题：在调用或事件触发时处理下方逻辑。 参数：theme＝当前主题。
function applyTheme(theme = "dark") {
  // 按条件 theme === "light" || theme === "dark" 选择处理路径；不满足时继续后续分支。
  // 更新 document.documentElement.dataset.theme；采用 theme。
  if (theme === "light" || theme === "dark") document.documentElement.dataset.theme = theme;
  else delete document.documentElement.dataset.theme;
}

// Menu rows: [label, action, cls, shortcut], "-" for a rule, a bare string for a heading.
// 关闭Menus：在调用或事件触发时处理下方逻辑。
function closeMenus() {
  // document.querySelectorAll(".pop").forEach：调用用于Each操作。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
  // 按条件 p._cleanup 选择处理路径；不满足时继续后续分支。
  // p._cleanup：调用清理操作。
  // p.remove：调用移除操作。
  document.querySelectorAll(".pop").forEach((p) => { if (p._cleanup) p._cleanup(); p.remove(); });
  // document.querySelectorAll("[data-menu].open").forEach：调用用于Each操作。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：b＝第二个操作数或当前对象。
  document.querySelectorAll("[data-menu].open").forEach((b) => b.classList.remove("open"));
  view.menuFrom?.setAttribute("aria-expanded", "false");
  // 更新 view.menuFrom；采用 null。
  view.menuFrom = null;
}

// sameMenu：在调用或事件触发时处理下方逻辑。 参数：anchor＝当前预览依附的标记节点。
function sameMenu(anchor) {
  // 返回 view.menuFrom === anchor || Boolean(anchor.dataset.menu && anchor.dataset.menu === ，本次函数调用到此结束。
  return view.menuFrom === anchor
    || Boolean(anchor.dataset.menu && anchor.dataset.menu === view.menuFrom?.dataset.menu);
}

// toggleMenuClosed：在调用或事件触发时处理下方逻辑。 参数：anchor＝当前预览依附的标记节点。
function toggleMenuClosed(anchor) {
  // 按条件 !document.querySelector(".pop") || !sameMenu(anchor) 选择处理路径；不满足时继续后续分支。
  // 返回 false，本次函数调用到此结束。
  if (!document.querySelector(".pop") || !sameMenu(anchor)) return false;
  // leaveMenu：调用leaveMenu操作。
  leaveMenu();
  // 返回 true，本次函数调用到此结束。
  return true;
}

// Esc out of a menu: back to the button that opened it (or the one drawn in its place since), else the input.
// leaveMenu：在调用或事件触发时处理下方逻辑。
function leaveMenu() {
  // from：来自；此处为 view.menuFrom。
  const from = view.menuFrom;
  // closeMenus：调用关闭Menus操作。
  closeMenus();
  // again：again；此处为 按 from && !from.isConnected && from.dataset.menu 选择候选值。
  const again = from && !from.isConnected && from.dataset.menu
    ? document.querySelector(`[data-menu="${CSS.escape(from.dataset.menu)}"]`) : from;
  // a row's button shows only while the row is hovered or focused: shown for the focus to land, then kept by it
  // 按条件 again && again.isConnected 选择处理路径；不满足时继续后续分支。
  // again.classList.add：把成员加入去重集合。
  if (again && again.isConnected) again.classList.add("open");
  // 按条件 again && again.isConnected && again.offsetParent !== null 选择处理路径；不满足时继续后续分支。
  // again.focus：把键盘焦点移到目标控件。
  // input.focus：把键盘焦点移到目标控件。
  if (again && again.isConnected && again.offsetParent !== null) again.focus(); else input.focus();
  // 按条件 again 选择处理路径；不满足时继续后续分支。
  // again.classList.remove：调用移除操作。
  if (again) again.classList.remove("open");
}

// 监视器Menu：在调用或事件触发时处理下方逻辑。 参数：pop＝pop；anchor＝当前预览依附的标记节点。
function watchMenu(pop, anchor) {
  // away：away；此处为 可重复调用的函数，函数体在调用时才执行。
  // away：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
  const away = (event) => {
    // trigger：trigger；此处为 event.target.closest?.("[data-menu]")。
    const trigger = event.target.closest?.("[data-menu]");
    // 按条件 pop.contains(event.target) || anchor?.contains(event.target) || (trigger && sameMen 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (pop.contains(event.target) || anchor?.contains(event.target) || (trigger && sameMenu(trigger))) return;
    // closeMenus：调用关闭Menus操作。
    closeMenus();
  };
  // resized：resized；此处为 可重复调用的函数，函数体在调用时才执行。
  // resized：在调用或事件触发时处理下方逻辑。
  const resized = () => {
    // 按条件 pop.contains(document.activeElement) 选择处理路径；不满足时继续后续分支。
    // leaveMenu：调用leaveMenu操作。
    // closeMenus：调用关闭Menus操作。
    if (pop.contains(document.activeElement)) leaveMenu(); else closeMenus();
  };
  // 更新 pop._cleanup；采用 可重复调用的函数，函数体在调用时才执行。
  // 回调：在调用或事件触发时处理下方逻辑。
  pop._cleanup = () => {
    // document.removeEventListener：移除事件处理器，避免重复响应或资源泄漏。
    document.removeEventListener("pointerdown", away, true);
    // document.removeEventListener：移除事件处理器，避免重复响应或资源泄漏。
    document.removeEventListener("focusin", away);
    // removeEventListener：移除事件处理器，避免重复响应或资源泄漏。
    removeEventListener("resize", resized);
  };
  // document.addEventListener：注册事件处理器，事件发生时才运行回调。
  document.addEventListener("pointerdown", away, true);
  // document.addEventListener：注册事件处理器，事件发生时才运行回调。
  document.addEventListener("focusin", away);
  // addEventListener：注册事件处理器，事件发生时才运行回调。
  addEventListener("resize", resized);
}

// A menu grows out of its control: from the side it opened on, at the control's middle.
// grow来自：在调用或事件触发时处理下方逻辑。 参数：pop＝pop；box＝容器；left＝左侧内容或剩余量；below＝below。
function growFrom(pop, box, left, below) {
  // x：当前输入值或横坐标；此处为 调用 Math.min 的结果。
  const x = Math.min(Math.max(box.left + box.width / 2 - left, 0), pop.offsetWidth);
  // 更新 pop.style.transformOrigin；采用 按变量插值得到的文本。
  pop.style.transformOrigin = `${Math.round(x)}px ${below ? "top" : "bottom"}`;
}

// popMenu：在调用或事件触发时处理下方逻辑。 参数：anchor＝当前预览依附的标记节点；rows＝屏幕行数或展示行集合；cls＝当前类，供类方法创建或访问同类对象；point＝point。
function popMenu(anchor, rows, cls = "", point = null) {
  // 按条件 !point && toggleMenuClosed(anchor) 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!point && toggleMenuClosed(anchor)) return;
  // closeMenus：调用关闭Menus操作。
  closeMenus();
  // 更新 view.menuFrom；采用 anchor。
  view.menuFrom = anchor;
  // anchor.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  anchor.setAttribute("aria-expanded", "true");
  // 按条件 anchor.dataset.menu 选择处理路径；不满足时继续后续分支。
  // anchor.classList.add：把成员加入去重集合。
  if (anchor.dataset.menu) anchor.classList.add("open");      // its row's button stays in sight while it is open
  // pop：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const pop = el("div", `pop ${cls}`.trim());
  // 逐项遍历 rows；读取成员值。
  // row：当前行；此处为 undefined（没有显式提供值）。
  for (const row of rows) {
    // 按条件 row === "-" 选择处理路径；不满足时继续后续分支。
    // pop.append：把子节点加入当前容器。
    // 跳过本次剩余处理，进入下一次循环。
    if (row === "-") { pop.append(el("hr")); continue; }
    // 按条件 typeof row === "string" 选择处理路径；不满足时继续后续分支。
    // pop.append：把子节点加入当前容器。
    // 跳过本次剩余处理，进入下一次循环。
    if (typeof row === "string") { pop.append(el("div", "sub", row)); continue; }
    // label：用于显示的简短标签；此处为 row。 action：操作；此处为 row。 cls：当前类，供类方法创建或访问同类对象；此处为 row。 shortcut：shortcut；此处为 row。
    const [label, action, cls, shortcut] = row;
    // button：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const button = el("button", cls || "");
    // button.append：把子节点加入当前容器。
    button.append(label);
    // 按条件 shortcut 选择处理路径；不满足时继续后续分支。
    // button.append：把子节点加入当前容器。
    if (shortcut) button.append(el("kbd", "", shortcut));
    // 更新 button.type；采用 文本 "button"。
    button.type = "button";
    // button.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    button.addEventListener("click", () => {
      // 按条件 point 选择处理路径；不满足时继续后续分支。
      // leaveMenu：调用leaveMenu操作。
      // closeMenus：调用关闭Menus操作。
      if (point) leaveMenu(); else closeMenus();
      // action：调用操作操作。
      action();
    });
    // pop.append：把子节点加入当前容器。
    pop.append(button);
  }
  // 更新 pop.tabIndex；采用 -1。
  pop.tabIndex = -1;
  // pop.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  pop.setAttribute("role", "menu");
  // pop.querySelectorAll("button").forEach：调用用于Each操作。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：b＝第二个操作数或当前对象。
  pop.querySelectorAll("button").forEach((b) => b.setAttribute("role", "menuitem"));
  // prefix：前缀；此处为 文本 ""。 typedAt：typed位置；此处为 0。
  let prefix = "", typedAt = 0;
  // pop.addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
  pop.addEventListener("keydown", (event) => {
    // 按条件 composing(event) || event.ctrlKey || event.metaKey || event.altKey 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (composing(event) || event.ctrlKey || event.metaKey || event.altKey) return;
    // Let the browser move from the trigger to its next/previous control after dismissing the menu.
    // 按条件 event.key === "Tab" 选择处理路径；不满足时继续后续分支。
    // leaveMenu：调用leaveMenu操作。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (event.key === "Tab") { leaveMenu(); return; }
    // items：待处理条目列表；此处为 有序数组。
    const items = [...pop.querySelectorAll('button:not(:disabled)')];
    // at：当前处理位置或索引；此处为 调用 items.indexOf 的结果。
    const at = items.indexOf(document.activeElement);
    // 按条件 event.key.length === 1 && event.key.trim() 选择处理路径；不满足时继续后续分支。
    // 按条件 ["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key) 选择处理路径；不满足时继续后续分支。
    if (event.key.length === 1 && event.key.trim()) {
      // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
      event.preventDefault();
      // letter：letter；此处为 调用 event.key.toLocaleLowerCase 的结果。 now：当前时刻；此处为 调用 Date.now 的结果。
      const letter = event.key.toLocaleLowerCase(), now = Date.now();
      // 更新 prefix；采用 按 now - typedAt < 700 选择候选值。
      prefix = now - typedAt < 700 ? prefix + letter : letter;
      // 更新 typedAt；采用 now。
      typedAt = now;
      // 按条件 [...prefix].every((c) => c === letter) 选择处理路径；不满足时继续后续分支。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：c＝当前字符或组件。
      // 更新 prefix；采用 letter。
      if ([...prefix].every((c) => c === letter)) prefix = letter;
      // 回调：在调用或事件触发时处理下方逻辑。 参数：b＝第二个操作数或当前对象。
      [...items.slice(at + 1), ...items.slice(0, at + 1)].find((b) =>
        (b.querySelector(".menu-label") || b).textContent.trim().toLocaleLowerCase().startsWith(prefix))?.focus();
    } else if (["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) {
      // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
      event.preventDefault();
      // next：下一项；此处为 按 event.key === "Home" 选择候选值。
      const next = event.key === "Home" ? 0 : event.key === "End" ? items.length - 1
        : (at + (event.key === "ArrowDown" ? 1 : items.length - 1)
           + (at < 0 && event.key === "ArrowUp" ? 1 : 0)) % items.length;
      items[next]?.focus();
    }
  });
  // A context menu must live inside its modal; the rest of the page is inert.
  // parent：父级；此处为 point && anchor.closest("dialog")。
  const parent = point && anchor.closest("dialog");
  // (parent || document.body).append：把子节点加入当前容器。
  (parent || document.body).append(pop);
  // setTimeout：调用设置超时操作。
  // 回调：在调用或事件触发时处理下方逻辑。
  // 按条件 pop.isConnected 选择处理路径；不满足时继续后续分支。
  // pop.focus：把键盘焦点移到目标控件。
  setTimeout(() => { if (pop.isConnected) pop.focus({ preventScroll: true }); });
  // watchMenu：调用监视器Menu操作。
  watchMenu(pop, point ? null : anchor);
  // 按条件 point 选择处理路径；不满足时继续后续分支。
  if (point) {
    // 更新 pop.style.left；采用 按变量插值得到的文本。
    pop.style.left = `${Math.max(8, Math.min(point.clientX, innerWidth - pop.offsetWidth - 8))}px`;
    // 更新 pop.style.top；采用 按变量插值得到的文本。
    pop.style.top = `${Math.max(8, Math.min(point.clientY, innerHeight - pop.offsetHeight - 8))}px`;
    // 更新 pop.style.transformOrigin；采用 文本 "top left"。
    pop.style.transformOrigin = "top left";
    // 返回 pop，本次函数调用到此结束。
    return pop;
  }
  // box：容器；此处为 调用 anchor.getBoundingClientRect 的结果。
  const box = anchor.getBoundingClientRect();
  // left：左侧内容或剩余量；此处为 调用 Math.min 的结果。
  const left = Math.min(Math.max(box.right - pop.offsetWidth, 8), innerWidth - pop.offsetWidth - 8);
  // below：below；此处为 box.bottom + 6 + pop.offsetHeight < innerHeight。
  const below = box.bottom + 6 + pop.offsetHeight < innerHeight;
  // 更新 pop.style.left；采用 按变量插值得到的文本。
  pop.style.left = `${left}px`;
  // 更新 pop.style.top；采用 按变量插值得到的文本。
  pop.style.top = `${below ? box.bottom + 6 : Math.max(box.top - pop.offsetHeight - 6, 8)}px`;
  // growFrom：调用grow来自操作。
  growFrom(pop, box, left, below);
  // 返回 pop，本次函数调用到此结束。
  return pop;
}

// ---- dialogs ------------------------------------------------------------------------------------------------------
// dialog：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 $ 的结果。
const dialog = $("dialog");
// dialogResolve：dialog解析出；此处为 null。
let dialogResolve = null;
// A dismissal is a click on the backdrop, not a drag that happens to end there.
// dismiss响应Outside：在调用或事件触发时处理下方逻辑。 参数：box＝容器；done＝是否完成或已完成对象。
function dismissOnOutside(box, done) {
  // down：down；此处为 null。
  let down = null;
  // outside：outside；此处为 可重复调用的函数，函数体在调用时才执行。
  // outside：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
  const outside = (event) => {
    // 按条件 !box.open || [...document.querySelectorAll("dialog[open]")].at(-1) !== box 选择处理路径；不满足时继续后续分支。
    // 返回 false，本次函数调用到此结束。
    if (!box.open || [...document.querySelectorAll("dialog[open]")].at(-1) !== box) return false;
    // 按条件 box.classList.contains("picture") 选择处理路径；不满足时继续后续分支。
    if (box.classList.contains("picture")) {
      // 返回 !event.target.closest("img,button,a,input,select,textarea,.picture-controls,.pop")，本次函数调用到此结束。
      return !event.target.closest("img,button,a,input,select,textarea,.picture-controls,.pop");
    }
    // 按条件 event.target !== box 选择处理路径；不满足时继续后续分支。
    // 返回 false，本次函数调用到此结束。
    if (event.target !== box) return false;
    // r：当前记录或红色通道；此处为 调用 box.getBoundingClientRect 的结果。
    const r = box.getBoundingClientRect();
    // 返回 event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event，本次函数调用到此结束。
    return event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom;
  };
  // start：起始位置或起始状态；此处为 可重复调用的函数，函数体在调用时才执行。
  // 开始：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
  const start = (event) => {
    // 更新 down；采用 按 event.button === 0 && outside(event) 选择候选值。
    down = event.button === 0 && outside(event) ? { id: event.pointerId, x: event.clientX, y: event.clientY } : null;
  };
  // finish：收尾；此处为 可重复调用的函数，函数体在调用时才执行。
  // 收尾：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
  const finish = (event) => {
    // dismiss：dismiss；此处为 down && down.id === event.pointerId && outside(event) && Math.hypot(event.clientX -。
    const dismiss = down && down.id === event.pointerId && outside(event)
      && Math.hypot(event.clientX - down.x, event.clientY - down.y) < 6;
    // 更新 down；采用 null。
    down = null;
    // 按条件 dismiss 选择处理路径；不满足时继续后续分支。
    // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
    // event.stopPropagation：阻止事件继续向外层冒泡，避免一次操作触发两套逻辑。
    // done：调用完成操作。
    if (dismiss) { event.preventDefault(); event.stopPropagation(); done(null); }
  };
  // cancel：取消；此处为 可重复调用的函数，函数体在调用时才执行。
  // 取消：在调用或事件触发时处理下方逻辑。
  // 更新 down；采用 null。
  const cancel = () => { down = null; };
  // box.addEventListener：注册事件处理器，事件发生时才运行回调。
  box.addEventListener("pointerdown", start);
  // box.addEventListener：注册事件处理器，事件发生时才运行回调。
  box.addEventListener("pointerup", finish);
  // box.addEventListener：注册事件处理器，事件发生时才运行回调。
  box.addEventListener("pointercancel", cancel);
  // 返回 可重复调用的函数，函数体在调用时才执行，本次函数调用到此结束。
  // 回调：在调用或事件触发时处理下方逻辑。
  return () => {
    // box.removeEventListener：移除事件处理器，避免重复响应或资源泄漏。
    box.removeEventListener("pointerdown", start);
    // box.removeEventListener：移除事件处理器，避免重复响应或资源泄漏。
    box.removeEventListener("pointerup", finish);
    // box.removeEventListener：移除事件处理器，避免重复响应或资源泄漏。
    box.removeEventListener("pointercancel", cancel);
  };
}

// 打开Dialog：在调用或事件触发时处理下方逻辑。 参数：build＝构建；cls＝当前类，供类方法创建或访问同类对象。
function openDialog(build, cls = "") {
  // 按条件 document.querySelector(".pop") 选择处理路径；不满足时继续后续分支。
  // leaveMenu：调用leaveMenu操作。
  if (document.querySelector(".pop")) leaveMenu();
  // Settings stays open under a question it asks (remove this? which name?): that one gets a dialog of its own,
  // on top, and the settings page is there as it was when it is answered.
  // 按条件 dialog.open && dialog.classList.contains("settings") && !cls.includes("settings") 选择处理路径；不满足时继续后续分支。
  if (dialog.open && dialog.classList.contains("settings") && !cls.includes("settings")) {
    // 返回 调用 stackedDialog 的结果，本次函数调用到此结束。
    return stackedDialog(build, cls);
  }
  // 按条件 dialog.open 选择处理路径；不满足时继续后续分支。
  if (dialog.open) {                                  // never throw InvalidStateError on nested/repeated open
    // prev：前值；此处为 dialogResolve。
    const prev = dialogResolve;
    // 更新 dialogResolve；采用 null。
    dialogResolve = null;
    // dialog.close：调用关闭操作。
    dialog.close();
    // 按条件 prev 选择处理路径；不满足时继续后续分支。
    // prev：调用前值操作。
    if (prev) prev(null);
  }
  // 返回 创建 Promise 实例，本次函数调用到此结束。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：resolve＝解析出。
  return new Promise((resolve) => {
    // 更新 dialog.className；采用 cls。
    dialog.className = cls;
    // 更新 dialog.onkeydown；采用 null。
    dialog.onkeydown = null;
    // dialog.removeAttribute：移除不再适用的节点属性。
    dialog.removeAttribute("aria-label");
    // dialog.removeAttribute：移除不再适用的节点属性。
    dialog.removeAttribute("aria-labelledby");
    // dialog.replaceChildren：替换容器内容，避免旧节点残留。
    dialog.replaceChildren();
    // settled：settled；此处为 false。 cleanOutside：清理Outside；此处为 可重复调用的函数，函数体在调用时才执行。
    // 清理Outside：在调用或事件触发时处理下方逻辑。
    let settled = false, cleanOutside = () => {};
    // done：是否完成或已完成对象；此处为 可重复调用的函数，函数体在调用时才执行。
    // 完成：在调用或事件触发时处理下方逻辑。 参数：value＝当前待处理的值。
    const done = (value) => {
      // 按条件 settled 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (settled) return;
      // 更新 settled；采用 true。
      settled = true;
      // cleanOutside：调用清理Outside操作。
      cleanOutside();
      // dialog.removeEventListener：移除事件处理器，避免重复响应或资源泄漏。
      dialog.removeEventListener("close", closed);
      // 按条件 dialogResolve === done 选择处理路径；不满足时继续后续分支。
      // 更新 dialogResolve；采用 null。
      if (dialogResolve === done) dialogResolve = null;
      // document.querySelectorAll("dialog.stacked[open]").forEach：调用用于Each操作。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：box＝容器。
      document.querySelectorAll("dialog.stacked[open]").forEach(box => box.close());
      // 按条件 dialog.open 选择处理路径；不满足时继续后续分支。
      // dialog.close：调用关闭操作。
      if (dialog.open) dialog.close();
      // resolve：调用解析出操作。
      resolve(value);
      // setTimeout：调用设置超时操作。
      // 回调：在调用或事件触发时处理下方逻辑。
      setTimeout(() => {                              // back to the message, unless what was chosen moved it
        // 按条件 !dialog.open && (!document.activeElement || document.activeElement === document.bod 选择处理路径；不满足时继续后续分
        // 支。
        // input.focus：把键盘焦点移到目标控件。
        if (!dialog.open && (!document.activeElement || document.activeElement === document.body)) input.focus();
      });
    };
    // Native menu commands and callers can close the element without using this dialog's buttons.
    // closed：closed；此处为 可重复调用的函数，函数体在调用时才执行。
    // closed：在调用或事件触发时处理下方逻辑。
    // 按条件 !dialog.open 选择处理路径；不满足时继续后续分支。
    // done：调用完成操作。
    const closed = () => { if (!dialog.open) done(null); };
    // dialog.addEventListener：注册事件处理器，事件发生时才运行回调。
    dialog.addEventListener("close", closed);
    // 更新 dialogResolve；采用 done。
    dialogResolve = done;
    // build：调用构建操作。
    build(dialog, done);
    // 更新 dialog.oncancel；采用 调用 cancelling 的结果。
    dialog.oncancel = cancelling(dialog, done);
    // 更新 cleanOutside；采用 调用 dismissOnOutside 的结果。
    cleanOutside = dismissOnOutside(dialog, done);
    // dialog.showModal：调用显示Modal操作。
    dialog.showModal();
    // dialog.focus：把键盘焦点移到目标控件。
    dialog.focus();                                   // not its first button: nothing is chosen until the person does
  });
}

// cancelling：在调用或事件触发时处理下方逻辑。 参数：box＝容器；done＝是否完成或已完成对象。
function cancelling(box, done) {
  // 返回 可重复调用的函数，函数体在调用时才执行，本次函数调用到此结束。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
  return (event) => {
    // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
    event.preventDefault();
    // field：字段；此处为 document.activeElement。
    const field = document.activeElement;
    // a key half pasted into a field: Esc leaves the field, a second Esc the dialog
    // 按条件 field && box.contains(field) && field.tagName === "INPUT" && field.value && ["text" 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (field && box.contains(field) && field.tagName === "INPUT" && field.value
        && ["text", "password", "search", "email", "url", "tel", "number"].includes(field.type)) {
      // field.blur：调用blur操作。
      field.blur(); return;
    }
    // done：调用完成操作。
    done(null);
  };
}

// stackedDialog：在调用或事件触发时处理下方逻辑。 参数：build＝构建；cls＝当前类，供类方法创建或访问同类对象。
function stackedDialog(build, cls) {
  document.querySelector("dialog.stacked")?.close();
  // box：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const box = el("dialog", `${cls} stacked`.trim());
  // 更新 box.tabIndex；采用 -1。
  box.tabIndex = -1;
  // document.body.append：把子节点加入当前容器。
  document.body.append(box);
  // 返回 创建 Promise 实例，本次函数调用到此结束。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：resolve＝解析出。
  return new Promise((resolve) => {
    // settled：settled；此处为 false。 cleanOutside：清理Outside；此处为 可重复调用的函数，函数体在调用时才执行。
    // 清理Outside：在调用或事件触发时处理下方逻辑。
    let settled = false, cleanOutside = () => {};
    // done：是否完成或已完成对象；此处为 可重复调用的函数，函数体在调用时才执行。
    // 完成：在调用或事件触发时处理下方逻辑。 参数：value＝当前待处理的值。
    const done = (value) => {
      // 按条件 settled 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (settled) return;
      // 更新 settled；采用 true。
      settled = true;
      // cleanOutside：调用清理Outside操作。
      cleanOutside();
      // 按条件 box.open 选择处理路径；不满足时继续后续分支。
      // box.close：调用关闭操作。
      if (box.open) box.close();
      // box.remove：调用移除操作。
      box.remove();
      // resolve：调用解析出操作。
      resolve(value);
    };
    // box.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    box.addEventListener("close", () => done(null));
    // build：调用构建操作。
    build(box, done);
    // 更新 box.oncancel；采用 调用 cancelling 的结果。
    box.oncancel = cancelling(box, done);
    // 更新 cleanOutside；采用 调用 dismissOnOutside 的结果。
    cleanOutside = dismissOnOutside(box, done);
    // box.showModal：调用显示Modal操作。
    box.showModal();
    // box.focus：把键盘焦点移到目标控件。
    box.focus();
  });
}

// choose：在调用或事件触发时处理下方逻辑。 参数：title＝界面标题；text＝当前文本；options＝选项集合。
function choose(title, text, options) {
  // 返回 调用 openDialog 的结果，本次函数调用到此结束。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：box＝容器；done＝是否完成或已完成对象。
  return openDialog((box, done) => {
    // box.append：把子节点加入当前容器。
    box.append(el("h2", "", title));
    // 按条件 text 选择处理路径；不满足时继续后续分支。
    // box.append：把子节点加入当前容器。
    if (text) box.append(typeof text === "string" ? el("p", "", text) : text);
    // list：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const list = el("div", "choices");
    // 逐项遍历 options；读取成员值。
    // option：option；此处为 undefined（没有显式提供值）。
    for (const option of options) {
      // button：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const button = el("button", option.current ? "current" : "", option.label);
      // 更新 button.type；采用 文本 "button"。
      button.type = "button";
      // 按条件 option.detail 选择处理路径；不满足时继续后续分支。
      // button.append：把子节点加入当前容器。
      if (option.detail) button.append(el("small", "", option.detail));
      // button.addEventListener：注册事件处理器，事件发生时才运行回调。
      // 回调：在调用或事件触发时处理下方逻辑。
      button.addEventListener("click", () => done(option.value));
      // list.append：把子节点加入当前容器。
      list.append(button);
    }
    // box.append：把子节点加入当前容器。
    box.append(list);
  });
}

// 询问文本：在调用或事件触发时处理下方逻辑。 参数：title＝界面标题；text＝当前文本；value＝当前待处理的值；secret＝私密输入；action＝操作。
function askText(title, text, value = "", { secret = false, action = "OK" } = {}) {
  // 返回 调用 openDialog 的结果，本次函数调用到此结束。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：box＝容器；done＝是否完成或已完成对象。
  return openDialog((box, done) => {
    // form：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const form = el("form");
    // input：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const input = el("input");
    // 更新 input.type；采用 按 secret 选择候选值。
    input.type = secret ? "password" : "text";
    // 更新 input.value；采用 value。
    input.value = value;
    // 更新 input.autocomplete；采用 文本 "off"。
    input.autocomplete = "off";
    // 更新 input.spellcheck；采用 false。
    input.spellcheck = false;
    // row：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const row = el("div", "row");
    // cancel：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。 ok：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const cancel = el("button", "btn", "Cancel"), ok = el("button", "btn ink", action);
    // 更新 cancel.type；采用 文本 "button"。
    cancel.type = "button";
    // cancel.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    cancel.addEventListener("click", () => done(null));
    // row.append：把子节点加入当前容器。
    row.append(cancel, ok);
    // form.append：把子节点加入当前容器。
    form.append(el("h2", "", title), el("p", "", text), input, row);
    // form.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
    // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
    // done：调用完成操作。
    form.addEventListener("submit", (event) => { event.preventDefault(); done(input.value.trim() || null); });
    // box.append：把子节点加入当前容器。
    box.append(form);
    // setTimeout：调用设置超时操作。
    // 回调：在调用或事件触发时处理下方逻辑。
    setTimeout(() => input.select());
  });
}

// 确认Dialog：在调用或事件触发时处理下方逻辑。 参数：title＝界面标题；text＝当前文本；action＝操作；danger＝danger；extra＝附加。
function confirmDialog(title, text, action, { danger = false, extra = null } = {}) {
  // 返回 调用 openDialog 的结果，本次函数调用到此结束。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：box＝容器；done＝是否完成或已完成对象。
  return openDialog((box, done) => {
    // box.append：把子节点加入当前容器。
    box.append(el("h2", "", title), el("p", "", text));
    // 按条件 extra 选择处理路径；不满足时继续后续分支。
    // box.append：把子节点加入当前容器。
    if (extra) box.append(extra);
    // row：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const row = el("div", "row");
    // cancel：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。 ok：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const cancel = el("button", "btn", "Cancel"), ok = el("button", danger ? "btn danger" : "btn ink", action);
    // cancel.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    cancel.addEventListener("click", () => done(false));
    // ok.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    ok.addEventListener("click", () => done(true));
    // row.append：把子节点加入当前容器。
    row.append(cancel, ok);
    // box.append：把子节点加入当前容器。
    box.append(row);
  });
}

// ---- the conversation ---------------------------------------------------------------------------------------------
// log：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 $ 的结果。
const log = $("log");
// Following the newest lines until the person scrolls up, by any amount; back at the bottom, following again.
// fromBottom：来自Bottom；此处为 可重复调用的函数，函数体在调用时才执行。
// 来自Bottom：在调用或事件触发时处理下方逻辑。
const fromBottom = () => log.scrollHeight - log.scrollTop - log.clientHeight;
// nearBottom：nearBottom；此处为 可重复调用的函数，函数体在调用时才执行。
// nearBottom：在调用或事件触发时处理下方逻辑。
const nearBottom = () => view.stuck !== false;
// syncLatest：syncLatest；此处为 可重复调用的函数，函数体在调用时才执行。
// syncLatest：在调用或事件触发时处理下方逻辑。
const syncLatest = () => {
  // b：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 $ 的结果。
  const b = $("latest");
  // 按条件 b 选择处理路径；不满足时继续后续分支。
  if (b) {
    // 更新 b.hidden；采用 (nearBottom() && fromBottom() < 140) || !view.session。
    b.hidden = (nearBottom() && fromBottom() < 140) || !view.session;
    // 更新 b.textContent；采用 按 view.unseenContent 选择候选值。
    b.textContent = view.unseenContent ? "New content · Back to latest ↓" : "Back to latest ↓";
  }
};
// lastScrollTop：上次ScrollTop；此处为 0。
let lastScrollTop = 0;                                // where the page last put it, or the person did
// toBottom：转为Bottom；此处为 可重复调用的函数，函数体在调用时才执行。
// 转为Bottom：在调用或事件触发时处理下方逻辑。
const toBottom = () => {
  // 按条件 view.replaying 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (view.replaying) return;                       // measuring every appended step forces layout of the growing log
  // 更新 view.stuck；采用 true。
  view.stuck = true;
  // 更新 view.unseenContent；采用 false。
  view.unseenContent = false;
  // 更新 log.scrollTop；采用 log.scrollHeight。
  log.scrollTop = log.scrollHeight;
  // 更新 lastScrollTop；采用 log.scrollTop。
  lastScrollTop = log.scrollTop;
  // syncLatest：调用syncLatest操作。
  syncLatest();
};
// followScroll：在调用或事件触发时处理下方逻辑。
function followScroll() {
  // 按条件 log.scrollTop < lastScrollTop && log.scrollTop < 100 选择处理路径；不满足时继续后续分支。
  if (log.scrollTop < lastScrollTop && log.scrollTop < 100) log.querySelector(".earlier")?.loadPage();
  // 按条件 log.scrollTop < lastScrollTop - 1 选择处理路径；不满足时继续后续分支。
  // 更新 view.stuck；采用 fromBottom() < 8。
  // 按条件 fromBottom() < 24 选择处理路径；不满足时继续后续分支。
  // 更新 view.stuck；采用 true。
  // 更新 view.unseenContent；采用 false。
  if (log.scrollTop < lastScrollTop - 1) view.stuck = fromBottom() < 8;      // up: let go, unless at the bottom
  else if (fromBottom() < 24) { view.stuck = true; view.unseenContent = false; }
  // 更新 lastScrollTop；采用 log.scrollTop。
  lastScrollTop = log.scrollTop;
  // syncLatest：调用syncLatest操作。
  syncLatest();
}

// 加入：在调用或事件触发时处理下方逻辑。 参数：node＝当前 DOM 节点；where＝目标位置。
function add(node, where) {
  // 按条件 !node.dataset.seq 选择处理路径；不满足时继续后续分支。
  // 更新 node.dataset.seq；采用 调用 String 的结果。
  if (!node.dataset.seq) node.dataset.seq = String(view.seq = (view.seq || 0) + 1);   // the order things came in
  // stick：stick；此处为 调用 nearBottom 的结果。
  const stick = nearBottom();
  // parent：父级；此处为 where || view.replayRoot || log。
  const parent = where || view.replayRoot || log;
  // while the model works its line stays last, at the foot of the turn: what comes in goes in above it
  // line：当前一行文本；此处为 按 parent === log 选择候选值。
  const line = parent === log ? view.working || (log.lastElementChild?.matches(".turn.live") ? log.lastElementChild
    : null) : null;
  // 按条件 line && line !== node 选择处理路径；不满足时继续后续分支。
  // log.insertBefore：调用插入之前操作。
  // parent.appendChild：将子节点加入 DOM 树。
  if (line && line !== node) log.insertBefore(node, line); else parent.appendChild(node);
  // 按条件 !view.replaying 选择处理路径；不满足时继续后续分支。
  if (!view.replaying) {
    // 按条件 stick 选择处理路径；不满足时继续后续分支。
    // toBottom：调用转为Bottom操作。
    // syncLatest：调用syncLatest操作。
    if (stick) toBottom(); else syncLatest();
  }
  // 返回 node，本次函数调用到此结束。
  return node;
}

// A first line as a title, as the server makes one (session.clip_title): ended at a word, with an ellipsis, instead
// of cut in the middle of one until the server's comes.
// 截断标题：在调用或事件触发时处理下方逻辑。 参数：text＝当前文本；limit＝本次操作上限。
function clipTitle(text, limit = 80) {
  // line：当前一行文本；此处为 String(text || "").trim().split("\n")[0]。
  const line = String(text || "").trim().split("\n")[0];
  // 按条件 line.length <= limit 选择处理路径；不满足时继续后续分支。
  // 返回 line，本次函数调用到此结束。
  if (line.length <= limit) return line;
  // cut：截断或切分位置；此处为 调用 line.slice 的结果。 space：space；此处为 调用 cut.lastIndexOf 的结果。
  const cut = line.slice(0, limit - 1), space = cut.lastIndexOf(" ");
  // 返回 (space > limit / 2 ? cut.slice(0, space) : cut).replace(/[\s,.;:!?-]+$/, "") + "…"，本次函数调用到此结束。
  return (space > limit / 2 ? cut.slice(0, space) : cut).replace(/[\s,.;:!?-]+$/, "") + "…";
}

// calm：calm；此处为 可重复调用的函数，函数体在调用时才执行。
// calm：在调用或事件触发时处理下方逻辑。
const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

// what just came in settles into place, once; history read back is simply there
// freshly：在调用或事件触发时处理下方逻辑。 参数：node＝当前 DOM 节点。
function freshly(node) {
  // node.classList.add：把成员加入去重集合。
  node.classList.add("fresh");
  // setTimeout：调用设置超时操作。
  // 回调：在调用或事件触发时处理下方逻辑。
  setTimeout(() => node.classList.remove("fresh"), 450);
}

// schedule渲染：在调用或事件触发时处理下方逻辑。
function scheduleRender() {
  // 按条件 view.pendingRender 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (view.pendingRender) return;
  // 更新 view.pendingRender；采用 true。
  view.pendingRender = true;
  // requestAnimationFrame：把下一次绘制安排到浏览器帧周期。
  // 回调：在调用或事件触发时处理下方逻辑。
  requestAnimationFrame(() => {
    // 更新 view.pendingRender；采用 false。
    view.pendingRender = false;
    // stick：stick；此处为 调用 nearBottom 的结果。
    const stick = nearBottom();
    // 按条件 stick 选择处理路径；不满足时继续后续分支。
    // toBottom：调用转为Bottom操作。
    // syncLatest：调用syncLatest操作。
    if (stick) toBottom(); else syncLatest();
  });
}

/* What the model writes is shown at a pace a person can read, not in the bursts it arrives in: a steady flow of a
   few characters a frame, a little behind the stream. The further behind, the faster it goes (it catches up in about
   PACE.catchup seconds), within a floor and a ceiling, so a long burst neither crawls nor lands all at once. A block
   that has ended keeps flowing to its end before it is finished off. Read back, or with reduced motion, it is simply
   there. */
// PACE：PACE；此处为 按字段组织的对象。
const PACE = { min: 45, max: 900, catchup: 1.2 };     // characters a second; seconds
// pacer：pacer；此处为 0。 pacedAt：paced位置；此处为 0。
let pacer = 0, pacedAt = 0;

// paced：在调用或事件触发时处理下方逻辑。 参数：node＝当前 DOM 节点；draw＝绘制；end＝结束位置。
function paced(node, draw, end) {
  // p：当前路径或处理对象；此处为 按字段组织的对象。
  const p = { node, draw, end, raw: "", shown: 0, drawn: 0, budget: 0, closed: false };
  // view.paced.add：把成员加入去重集合。
  view.paced.add(p);
  // 返回 p，本次函数调用到此结束。
  return p;
}

// feed：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象；delta＝delta。
function feed(p, delta) {
  // 更新 p.closed；采用 false。
  p.closed = false;
  // view.paced.add：把成员加入去重集合。
  view.paced.add(p);
  // 更新 p.raw；采用 delta。
  p.raw += delta;
  // 按条件 view.replaying || calm() 选择处理路径；不满足时继续后续分支。
  // 更新 p.shown；采用 p.raw.length。
  if (view.replaying || calm()) p.shown = p.raw.length;
  // pace：调用pace操作。
  pace();
}

// *now*: shown in full at once, as when a reply is stopped
// 关闭Paced：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象；now＝当前时刻。
function closePaced(p, now = false) {
  // 更新 p.closed；采用 true。
  p.closed = true;
  // 按条件 now || view.replaying || calm() 选择处理路径；不满足时继续后续分支。
  // pace：调用pace操作。
  if (now || view.replaying || calm()) {
    // view.paced.delete：移除失效条目。
    view.paced.delete(p);
    // 更新 p.shown；采用 p.drawn = p.raw.length。
    p.shown = p.drawn = p.raw.length;
    // p.end：调用结束操作。
    p.end();
  } else pace();
}

// pace：在调用或事件触发时处理下方逻辑。
function pace() {
  // 按条件 !pacer 选择处理路径；不满足时继续后续分支。
  // 更新 pacer；采用 调用 requestAnimationFrame 的结果。
  if (!pacer) pacer = requestAnimationFrame(paceFrame);
}

// pace帧：在调用或事件触发时处理下方逻辑。 参数：now＝当前时刻。
function paceFrame(now) {
  // 更新 pacer；采用 0。
  pacer = 0;
  // a frame long in coming (a tab in the background) does not turn into a burst
  // dt：dt；此处为 按 pacedAt 选择候选值。
  const dt = pacedAt ? Math.min(now - pacedAt, 100) : 1000 / 60;
  // 更新 pacedAt；采用 now。
  pacedAt = now;
  // stick：stick；此处为 调用 nearBottom 的结果。
  const stick = nearBottom();
  // picked：picked；此处为 调用 getSelection 的结果。
  const picked = getSelection();
  // more：其余；此处为 false。
  let more = false;
  // 逐项遍历 [...view.paced]；读取成员值。
  // p：当前路径或处理对象；此处为 undefined（没有显式提供值）。
  for (const p of [...view.paced]) {
    // 按条件 !p.node.isConnected 选择处理路径；不满足时继续后续分支。
    // view.paced.delete：移除失效条目。
    // 跳过本次剩余处理，进入下一次循环。
    if (!p.node.isConnected) { view.paced.delete(p); continue; }
    // behind：落后提交数；此处为 p.raw.length - p.shown。
    const behind = p.raw.length - p.shown;
    // 按条件 !picked.isCollapsed && p.node.contains(picked.anchorNode) 选择处理路径；不满足时继续后续分支。
    // 更新 more；采用 behind > 0 || p.closed。
    // 跳过本次剩余处理，进入下一次循环。
    if (!picked.isCollapsed && p.node.contains(picked.anchorNode)) { more ||= behind > 0 || p.closed; continue; }
    // 按条件 behind > 0 && (view.replaying || calm() || p.node.closest("details:not([open])")) 选择处理路径；不满足时继续后续分支。
    // 更新 p.shown；采用 p.raw.length。
    // 按条件 behind > 0 选择处理路径；不满足时继续后续分支。
    if (behind > 0 && (view.replaying || calm() || p.node.closest("details:not([open])"))) p.shown = p.raw.length;
    else if (behind > 0) {
      // 更新 p.budget；采用 Math.min(PACE.max, Math.max(PACE.min, behind / PACE.catchup)) * dt / 1000。
      p.budget += Math.min(PACE.max, Math.max(PACE.min, behind / PACE.catchup)) * dt / 1000;
      // step：步长；此处为 调用 Math.floor 的结果。
      const step = Math.floor(p.budget);
      // 更新 p.budget；采用 step。
      p.budget -= step;
      // next：下一项；此处为 调用 Math.min 的结果。
      let next = Math.min(p.shown + step, p.raw.length);
      // 按条件 next < p.raw.length && /[\uD800-\uDBFF]/.test(p.raw[next - 1]) 选择处理路径；不满足时继续后续分支。
      // 更新 next；采用 1。
      if (next < p.raw.length && /[\uD800-\uDBFF]/.test(p.raw[next - 1])) next += 1;   // not half a character
      // 更新 p.shown；采用 next。
      p.shown = next;
    }
    // 按条件 p.shown >= p.raw.length && p.closed 选择处理路径；不满足时继续后续分支。
    if (p.shown >= p.raw.length && p.closed) {
      // view.paced.delete：移除失效条目。
      view.paced.delete(p);
      // 更新 p.drawn；采用 p.shown。
      p.drawn = p.shown;
      // p.end：调用结束操作。
      p.end();
      // 跳过本次剩余处理，进入下一次循环。
      continue;
    }
    // 按条件 p.shown !== p.drawn 选择处理路径；不满足时继续后续分支。
    // 更新 p.drawn；采用 p.shown。
    // p.draw：调用绘制操作。
    if (p.shown !== p.drawn) { p.drawn = p.shown; p.draw(p.raw.slice(0, p.shown)); }
    // 更新 more；采用 p.shown < p.raw.length。
    more ||= p.shown < p.raw.length;
  }
  // 按条件 stick 选择处理路径；不满足时继续后续分支。
  // toBottom：调用转为Bottom操作。
  // syncLatest：调用syncLatest操作。
  if (stick) toBottom(); else syncLatest();
  // 按条件 more 选择处理路径；不满足时继续后续分支。
  // pace：调用pace操作。
  // 更新 pacedAt；采用 0。
  if (more) pace(); else pacedAt = 0;
}

// 关闭内容块：在调用或事件触发时处理下方逻辑。 参数：now＝当前时刻。
function closeBlocks(now = false) {
  // 按条件 view.text 选择处理路径；不满足时继续后续分支。
  if (view.text) {
    // 更新 view.text.node.dataset.raw；采用 view.text.raw。
    view.text.node.dataset.raw = view.text.raw;       // its copy button has it all while the rest flows in
    // closePaced：调用关闭Paced操作。
    closePaced(view.text, now);
  }
  // 更新 view.text；采用 null。
  view.text = null;
}

// Group related commands for the work thread, without another disclosure row between the turn and its steps.
// 分组：在调用或事件触发时处理下方逻辑。
function group() {
  // 按条件 !view.group 选择处理路径；不满足时继续后续分支。
  if (!view.group) {
    // box：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const box = el("details", "work live");
    // 更新 box.open；采用 true。
    box.open = true;
    // box.append：把子节点加入当前容器。
    box.append(el("summary"));
    // 更新 view.group；采用 调用 add 的结果。
    view.group = add(box);
  }
  // 返回 view.group，本次函数调用到此结束。
  return view.group;
}

// 结束分组：在调用或事件触发时处理下方逻辑。
function endGroup() {
  // box：容器；此处为 view.group。
  const box = view.group;
  // 更新 view.group；采用 null。
  view.group = null;
  // 按条件 !box 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!box) return;
  // box.classList.remove：调用移除操作。
  box.classList.remove("live");
  // plain：纯文本；此处为 !box.classList.contains("cmds") || box.classList.contains("mine")。
  const plain = !box.classList.contains("cmds") || box.classList.contains("mine");
  // box.classList.toggle：调用toggle操作。
  box.classList.toggle("plain", plain);
  // 按条件 plain 选择处理路径；不满足时继续后续分支。
  // 更新 box.open；采用 true。
  if (plain) box.open = true;                         // else it stays as the person left it
}

// 步长：在调用或事件触发时处理下方逻辑。 参数：kind＝条目或事件类型；cls＝当前类，供类方法创建或访问同类对象。
function step(kind, cls) {
  // box：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const box = el("details", `step ${cls || ""}`);
  // 更新 box.dataset.kind；采用 kind。
  box.dataset.kind = kind;
  // 返回 调用 add 的结果，本次函数调用到此结束。
  return add(box, group());
}

// 工具Description：在调用或事件触发时处理下方逻辑。 参数：args＝解析后的参数。
function toolDescription(args) {
  // 返回 按 typeof args?.description === "string" 选择候选值，本次函数调用到此结束。
  return typeof args?.description === "string" ? args.description.replace(/\s+/g, " ").trim().slice(0, 120) : "";
}

// 存活状态Description：在调用或事件触发时处理下方逻辑。
function liveDescription() {
  // 返回 toolDescription(view.tool?.args) || view.workDescription，本次函数调用到此结束。
  return toolDescription(view.tool?.args) || view.workDescription;
}

// 存活状态标签：在调用或事件触发时处理下方逻辑。
function liveLabel() {
  // 返回 按 view.state?.stopping 选择候选值，本次函数调用到此结束。
  return view.state?.stopping ? "Stopping…" : liveDescription() || "Working";
}

// 加入工具：在调用或事件触发时处理下方逻辑。 参数：name＝当前名称；args＝解析后的参数。
function addTool(name, args) {
  // box：容器；此处为 调用 step 的结果。
  const box = step("tool", "running");
  // run：运行；此处为 box.parentNode。
  const run = box.parentNode;
  // 按条件 !run.classList.contains("cmds") 选择处理路径；不满足时继续后续分支。
  if (!run.classList.contains("cmds")) {
    // run.classList.add：把成员加入去重集合。
    run.classList.add("cmds");
    // 更新 run.open；采用 true。
    run.open = true;
  }
  // summary：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const summary = el("summary");
  // description：description；此处为 按 name === "bash" 选择候选值。
  const description = name === "bash" ? toolDescription(args) : "";
  // cmd：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const cmd = el("span", description ? "cmd description" : "cmd");
  // 按条件 description 选择处理路径；不满足时继续后续分支。
  // 更新 cmd.textContent；采用 description。
  // 按条件 name === "bash" 选择处理路径；不满足时继续后续分支。
  // cmd.append：把子节点加入当前容器。
  // 更新 cmd.textContent；采用 按变量插值得到的文本。
  if (description) cmd.textContent = description;
  else if (name === "bash") cmd.append(icon("prompt"), String(args.command ?? ""));
  else cmd.textContent = `${name} ${JSON.stringify(args)}`;
  // status：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const status = el("span", "status", "running");
  // summary.append：把子节点加入当前容器。
  summary.append(cmd, status);
  // box.append：把子节点加入当前容器。
  box.append(summary);
  // 按条件 description 选择处理路径；不满足时继续后续分支。
  if (description) {
    // 更新 box.dataset.description；采用 description。
    box.dataset.description = description;
    // 更新 summary.title；采用 description。
    summary.title = description;
    // Keep the executed source separate from its human-facing title, never replace or abbreviate it.
    // source：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const source = el("pre", "raw-command", String(args.command ?? ""));
    // 更新 source.tabIndex；采用 0。
    source.tabIndex = 0;
    // source.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    source.setAttribute("aria-label", "Bash command");
    // box.append：把子节点加入当前容器。
    box.append(source);
  }
  // output：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const output = el("pre", "tool-output");
  // 更新 output.tabIndex；采用 0。
  output.tabIndex = 0;
  // output.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  output.setAttribute("aria-label", "Command output");
  // box.append：把子节点加入当前容器。
  box.append(output);
  // 更新 box.open；采用 !description。
  box.open = !description;
  // 返回 按字段组织的对象，本次函数调用到此结束。
  return { box, output, status, args, command: String(args.command ?? name), started: Date.now(), live: "" };
}

// 结束工具：在调用或事件触发时处理下方逻辑。 参数：tool＝工具；data＝本次读写的数据。
function endTool(tool, data) {
  // tool.box.classList.remove：调用移除操作。
  tool.box.classList.remove("running");
  // stopped：stopped；此处为 data.status === "stopped"。
  const stopped = data.status === "stopped";
  // tool.box.classList.toggle：调用toggle操作。
  tool.box.classList.toggle("stopped", stopped);
  // tool.box.classList.toggle：调用toggle操作。
  tool.box.classList.toggle("failed", data.ok === false && !stopped);
  // 更新 tool.status.textContent；采用 data.status || ""。
  tool.status.textContent = data.status || "";
  // 更新 tool.output.textContent；采用 data.output || (data.done === false ? "" : "(no output)")。
  tool.output.textContent = data.output || (data.done === false ? "" : "(no output)");
  // 更新 tool.box.open；采用 data.ok === false。
  tool.box.open = data.ok === false;
}

// A turn that is over keeps its answer in sight. Its commands and context edits fold into one line above the
// answer, which opens on a click. A message the person sent while
// the model worked stays in sight too, so the turn folds in a stretch on each side of it.
// WORK：后台任务；此处为 文本 ".work.cmds:not(.mine), .ctx.own, .ctx.live, 。
const WORK = ".work.cmds:not(.mine), .ctx.own, .ctx.live, .note.viewed, .note.logline";

// *live*: the turn is still going. Its work (commands, context edits) folds into the Working line as it
// comes; what the model says on the way stays in sight above that line, and what it writes after its last command
// below it (it may be the answer). Once the turn is over, everything before the answer folds, in the order it came.
// Notes and questions for the person stay out of the fold.
// seqOf：修订号所属；此处为 可重复调用的函数，函数体在调用时才执行。
// 修订号所属：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
const seqOf = (n) => Number(n.dataset.seq || Number.MAX_SAFE_INTEGER);

// 后台任务正文：在调用或事件触发时处理下方逻辑。
function workBody() {
  // body：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const body = el("div", "body");
  // 更新 body.tabIndex；采用 0。
  body.tabIndex = 0;
  // body.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  body.setAttribute("role", "region");
  // body.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  body.setAttribute("aria-label", "Work details");
  // 返回 body，本次函数调用到此结束。
  return body;
}

// fold运行：在调用或事件触发时处理下方逻辑。 参数：nodes＝nodes；took＝took；live＝存活状态。
function foldRun(nodes, took, live = false) {
  // box：容器；此处为 nodes.find((n) => n.matches(".turn.live")) || null。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
  let box = nodes.find((n) => n.matches(".turn.live")) || null;
  // all：全部；此处为 调用 [...(box ? box.lastChild.children : []), ...nodes.filter((n) => n !== box)] .sort 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：a＝第一个操作数或当前对象；b＝第二个操作数或当前对象。
  const all = [...(box ? box.lastChild.children : []), ...nodes.filter((n) => n !== box)]
    .sort((a, b) => seqOf(a) - seqOf(b));
  // lastOf：上次所属；此处为 可重复调用的函数，函数体在调用时才执行。
  // 上次所属：在调用或事件触发时处理下方逻辑。 参数：selector＝selector。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：at＝当前处理位置或索引；node＝当前 DOM 节点；i＝当前遍历位置。
  const lastOf = (selector) => all.reduce((at, node, i) => (node.matches(selector) ? i : at), -1);
  // work：后台任务；此处为 调用 lastOf 的结果。
  const work = lastOf(WORK);
  // answer：回答；此处为 调用 lastOf 的结果。
  const answer = lastOf(".say:not(.think)");
  // inside：inside；此处为 按 live 选择候选值。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
  const inside = live ? all.filter((n) => n.matches(WORK))
    : work < 0 ? [] : all.slice(0, answer > work ? answer : work + 1)
      .filter((n) => !n.matches(".note:not(.viewed):not(.logline)"));
  // 按条件 !live && !inside.length 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!live && !inside.length) { box?.remove(); return; }   // a reply and nothing else
  // 按条件 !box 选择处理路径；不满足时继续后续分支。
  if (!box) {
    // 更新 box；采用 调用 el 的结果。
    box = el("details", "turn");
    // box.append：把子节点加入当前容器。
    box.append(el("summary"), workBody());
  }
  // While the model works, its line stays at the foot of the turn, and what the model says goes in above it as it
  // comes (add). The line used to move below each thing said once a command followed it: a sentence came in under
  // "Working" and a moment later jumped above it. Once the turn is over the line heads it, over its answer.
  // first：首项或首次处理标记；此处为 调用 nodes.find 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
  const first = nodes.find((n) => n !== box);
  // 按条件 live 选择处理路径；不满足时继续后续分支。
  // 按条件 !box.isConnected || box.nextElementSibling 选择处理路径；不满足时继续后续分支。
  // log.append：把子节点加入当前容器。
  // 按条件 first && first !== box 选择处理路径；不满足时继续后续分支。
  // first.before：调用之前操作。
  if (live) { if (!box.isConnected || box.nextElementSibling) log.append(box); }
  else if (first && first !== box) first.before(box);
  // 按条件 inside.some((node, i) => box.lastChild.children[i] !== node) 选择处理路径；不满足时继续后续分支。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：node＝当前 DOM 节点；i＝当前遍历位置。
  // box.lastChild.append：把子节点加入当前容器。
  if (inside.some((node, i) => box.lastChild.children[i] !== node)) box.lastChild.append(...inside);
  // The turn is the only group disclosure; its steps remain individually inspectable.
  // 逐项遍历 box.lastChild.children；读取成员值。
  // run：运行；此处为 undefined（没有显式提供值）。
  // 按条件 run.matches(".work.cmds") 选择处理路径；不满足时继续后续分支。
  // 更新 run.open；采用 true。
  for (const run of box.lastChild.children) if (run.matches(".work.cmds")) run.open = true;
  // box.classList.toggle：调用toggle操作。
  box.classList.toggle("live", live);
  // head：保留的头部；此处为 box.firstChild。
  const head = box.firstChild;
  // label：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const label = el("span", live ? "shimmer" : "", live ? liveLabel()
    : took >= 1 ? `Worked for ${duration(took)}` : "Worked");
  // 按条件 live 选择处理路径；不满足时继续后续分支。
  if (live) {
    // 更新 label.dataset.label；采用 调用 liveLabel 的结果。
    label.dataset.label = liveLabel();
    // label.classList.toggle：调用toggle操作。
    label.classList.toggle("model-status", Boolean(liveDescription() && !view.state?.stopping));
  }
  // head.replaceChildren：替换容器内容，避免旧节点残留。
  head.replaceChildren(label);
  // failed：failed；此处为 box.querySelectorAll('[data-kind="tool"].failed').length。
  const failed = box.querySelectorAll('[data-kind="tool"].failed').length;
  // stopped：stopped；此处为 box.querySelectorAll('[data-kind="tool"].stopped').length。
  const stopped = box.querySelectorAll('[data-kind="tool"].stopped').length;
  // Failed checks are steps along the way: keep the aggregate quiet until the turn is over.
  // 按条件 failed && !live 选择处理路径；不满足时继续后续分支。
  // head.append：把子节点加入当前容器。
  if (failed && !live) head.append(el("span", "n", `${failed} failed`));
  // 按条件 stopped 选择处理路径；不满足时继续后续分支。
  // head.append：把子节点加入当前容器。
  if (stopped) head.append(el("span", "n", `${stopped} stopped`));
  // 按条件 live 选择处理路径；不满足时继续后续分支。
  // head.append：把子节点加入当前容器。
  if (live) head.append(el("span", "took", view.turnStart ? duration((Date.now() - view.turnStart) / 1000) : ""));
  // 按条件 live 选择处理路径；不满足时继续后续分支。
  // drawRetry：调用绘制重试操作。
  if (live) drawRetry();
}

// While the model works: the stretch since the person's latest message folds as it grows.
// fold存活状态：在调用或事件触发时处理下方逻辑。
function foldLive() {
  // 按条件 view.replaying 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (view.replaying) return;
  // nodes：nodes；此处为 空数组。
  const nodes = [];
  // 按初始化、条件、递增顺序循环：n && !n.matches(".you")；逐次推进到边界。
  // n：数量或长度；此处为 log.lastElementChild。
  for (let n = log.lastElementChild; n && !n.matches(".you"); n = n.previousElementSibling) {
    // 按条件 n.matches(".turn:not(.live)") 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (n.matches(".turn:not(.live)")) return;
    // 按条件 n !== view.working 选择处理路径；不满足时继续后续分支。
    // nodes.unshift：调用unshift操作。
    if (n !== view.working) nodes.unshift(n);
  }
  // stick：stick；此处为 调用 nearBottom 的结果。
  const stick = nearBottom();
  // foldRun：调用fold运行操作。
  foldRun(nodes, 0, true);
  // 按条件 stick 选择处理路径；不满足时继续后续分支。
  // toBottom：调用转为Bottom操作。
  if (stick) toBottom();
}

// The line a turn's work folds into, there from the moment the model starts: it says the model is working and for
// how long, so nothing else needs to.
// 确保存活状态：在调用或事件触发时处理下方逻辑。
function ensureLive() {
  // 按条件 view.replaying 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (view.replaying) return;
  // 按初始化、条件、递增顺序循环：n && !n.matches(".you")；逐次推进到边界。
  // n：数量或长度；此处为 log.lastElementChild。
  for (let n = log.lastElementChild; n && !n.matches(".you"); n = n.previousElementSibling) {
    // 按条件 n.matches(".turn") 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (n.matches(".turn")) return;                   // there already, or the turn is over
  }
  // box：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const box = el("details", "turn live");
  // box.append：把子节点加入当前容器。
  box.append(el("summary"), workBody());
  // log.appendChild：将子节点加入 DOM 树。
  log.appendChild(box);
  // foldRun：调用fold运行操作。
  foldRun([box], 0, true);
}

// Keep diagnostics outside the folded work so an outage never looks like silent thinking.
// 绘制重试：在调用或事件触发时处理下方逻辑。
function drawRetry() {
  // clearTimeout：撤销旧定时任务，避免过期回调再执行。
  clearTimeout(view.retryTimer);
  // heads：从页面匹配得到的节点集合；此处为 调用 log.querySelectorAll 的结果。
  const heads = log.querySelectorAll(".turn.live > summary");
  // head：保留的头部；此处为 heads[heads.length - 1]。
  const head = heads[heads.length - 1];
  head?.querySelector(".retry")?.remove();
  // box：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 log.querySelector 的结果。
  let box = log.querySelector(".retry-status");
  // 按条件 !view.retry 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!view.retry) { box?.remove(); return; }
  // r：当前记录或红色通道；此处为 view.retry。
  const r = view.retry;
  // left：左侧内容或剩余量；此处为 调用 Math.max 的结果。
  const left = Math.max(0, Math.ceil((r.until - Date.now()) / 1000));
  // label：用于显示的简短标签；此处为 按 r.waiting_for_network 选择候选值。
  const label = r.waiting_for_network ? "Waiting for network" : r.layer === "request" ? "Retrying request"
    : r.layer === "empty" ? "Retrying empty reply" : "Reconnecting";
  // count：已处理数量；此处为 按 r.max_retries == null 选择候选值。
  const count = r.max_retries == null ? "" : ` ${r.attempt}/${r.max_retries}`;
  // 按条件 head 选择处理路径；不满足时继续后续分支。
  // head.append：把子节点加入当前容器。
  if (head) head.append(el("span", "retry", label + count));
  // 按条件 !box 选择处理路径；不满足时继续后续分支。
  if (!box) {
    // 更新 box；采用 调用 el 的结果。
    box = el("div", "retry-status");
    // title：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const title = el("div", "retry-title");
    // label：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const label = el("span", "retry-label");
    // label.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    label.setAttribute("role", "status");
    // title.append：把子节点加入当前容器。
    title.append(label, el("span", "retry-count"), el("span", "retry-countdown"));
    // stopButton：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const stopButton = el("button", "link", "Stop");
    // 更新 stopButton.type；采用 文本 "button"。
    stopButton.type = "button";
    // stopButton.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    stopButton.addEventListener("click", () => stop());
    // title.append：把子节点加入当前容器。
    title.append(stopButton);
    // box.append：把子节点加入当前容器。
    box.append(title, el("div", "diagnostic"));
    // add：把成员加入去重集合。
    add(box);
  }
  // name：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 box.querySelector 的结果。
  const name = box.querySelector(".retry-label");
  // 按条件 name.textContent !== label 选择处理路径；不满足时继续后续分支。
  // 更新 name.textContent；采用 label。
  if (name.textContent !== label) name.textContent = label;
  // 更新 box.querySelector(".retry-count").textContent；采用 count。
  box.querySelector(".retry-count").textContent = count;
  // 更新 box.querySelector(".retry-countdown").textContent；采用 按 left 选择候选值。
  box.querySelector(".retry-countdown").textContent = left ? `Retrying in ${left}s` : "Retrying now";
  // reason：状态或错误原因；此处为 按 r.status 选择候选值。
  const reason = r.status ? `HTTP ${r.status}` : r.reason || "";
  // 更新 box.querySelector(".diagnostic").textContent；采用 reason + (r.detail && r.detail !== reason ? `: ${r.detail}`
  //  : "")。
  box.querySelector(".diagnostic").textContent = reason + (r.detail && r.detail !== reason ? `: ${r.detail}` : "");
  // 按条件 left 选择处理路径；不满足时继续后续分支。
  // 更新 view.retryTimer；采用 调用 setTimeout 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。
  // 按条件 view.retry === r 选择处理路径；不满足时继续后续分支。
  // drawRetry：调用绘制重试操作。
  if (left) view.retryTimer = setTimeout(() => { if (view.retry === r) drawRetry(); }, 1000);
}

// rollback调用：在调用或事件触发时处理下方逻辑。
function rollbackCall() {
  // Nodes may already be closed and moved into a folded turn; retain their identities until the call succeeds.
  // 逐项遍历 view.callNodes || []；读取成员值。
  // node：当前 DOM 节点；此处为 undefined（没有显式提供值）。
  // clearTimeout：撤销旧定时任务，避免过期回调再执行。
  // node.remove：调用移除操作。
  for (const node of view.callNodes || []) { clearTimeout(node._renderTimer); node.remove(); }
  // 更新 view.callNodes；采用 创建 Set 实例。
  view.callNodes = new Set();
  // 按条件 view.text 选择处理路径；不满足时继续后续分支。
  // view.text.node.remove：调用移除操作。
  if (view.text) view.text.node.remove();
  // 更新 view.text；采用 null。
  view.text = null;
}

// 重试状态：在调用或事件触发时处理下方逻辑。 参数：ev＝当前事件。
function retryState(ev) {
  // 更新 view.retry；采用 按字段组织的对象。
  view.retry = { ...ev, attempt: ev.attempt || 1,
    until: ev.retry_at ? ev.retry_at * 1000 : Date.now() + (ev.wait_s || 0) * 1000 };
  // ensureLive：调用确保存活状态操作。
  ensureLive();
  // drawRetry：调用绘制重试操作。
  drawRetry();
}

// transportNotice：在调用或事件触发时处理下方逻辑。 参数：ev＝当前事件。
function transportNotice(ev) {
  // 按条件 !log.querySelector(".transport-warning") 选择处理路径；不满足时继续后续分支。
  if (!log.querySelector(".transport-warning")) {
    // note：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const note = el("div", "note transport-warning");
    // note.append：把子节点加入当前容器。
    note.append(el("span", "", ev.message), el("div", "diagnostic", ev.detail || ""));
    // add：把成员加入去重集合。
    add(note);
  }
}



// A turn that ends settles instead of jumping: what the model said on the way folds into the turn's line, and what
// stays in sight (the answer, a note under it) glides up to where it now is. Positions are taken before the change
// and after it, and each is moved from the old to the new (the FLIP way).
// settle：在调用或事件触发时处理下方逻辑。 参数：change＝change。
function settle(change) {
  // 按条件 view.replaying || document.hidden || calm() 选择处理路径；不满足时继续后续分支。
  if (view.replaying || document.hidden || calm()) {
    // change：调用change操作。
    change();
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    return;
  }
  // kept：保留下来的条目；此处为 调用 [...log.children].slice(-12).filter 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
  const kept = [...log.children].slice(-12).filter((n) => !n.matches(".you"));
  // before：变更前的状态；此处为 创建 Map 实例。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
  const before = new Map(kept.map((n) => [n, n.getBoundingClientRect().top]));
  // change：调用change操作。
  change();
  // 逐项遍历 before；读取成员值。
  // node：当前 DOM 节点；此处为 undefined（没有显式提供值）。 top：top；此处为 undefined（没有显式提供值）。
  for (const [node, top] of before) {
    // 按条件 node.parentNode !== log 选择处理路径；不满足时继续后续分支。
    // 跳过本次剩余处理，进入下一次循环。
    if (node.parentNode !== log) continue;            // folded away into the turn's line
    // dy：dy；此处为 top - node.getBoundingClientRect().top。
    const dy = top - node.getBoundingClientRect().top;
    // 按条件 Math.abs(dy) < 1 选择处理路径；不满足时继续后续分支。
    // 跳过本次剩余处理，进入下一次循环。
    if (Math.abs(dy) < 1) continue;
    // the turn's line goes from the foot of the turn to its head: it fades in there, instead of sliding up past the
    // answer; what stays in sight moves to its place
    // 按条件 node.matches(".turn") 选择处理路径；不满足时继续后续分支。
    // node.animate：调用animate操作。
    if (node.matches(".turn")) node.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 260, easing: "ease-out" });
    else node.animate([{ transform: `translateY(${dy}px)` }, { transform: "none" }],
                      { duration: 340, easing: "cubic-bezier(.2, .8, .2, 1)" });
  }
}

// *end*: when the turn's last event happened.
// fold轮次：在调用或事件触发时处理下方逻辑。 参数：end＝结束位置。
function foldTurn(end = view.clock) {
  // root：根目录或入口节点；此处为 view.replayRoot || log。
  const root = view.replayRoot || log;
  // stick：stick；此处为 调用 nearBottom 的结果。
  const stick = nearBottom();
  // anchor：当前预览依附的标记节点；此处为 按 view.replaying 选择候选值。
  const anchor = view.replaying ? null : root.lastElementChild;
  // top：top；此处为 按 anchor 选择候选值。
  const top = anchor ? anchor.getBoundingClientRect().top : 0;
  // finished：finished；此处为 end。
  const finished = end;
  // nodes：nodes；此处为 空数组。
  let nodes = [];
  // last：最后一项或上次状态；此处为 null。
  let last = null;                                    // the nodes after the turn's last message from the person
  // start：起始位置或起始状态；此处为 null。
  let start = null;                                   // the message that started the turn
  // 按初始化、条件、递增顺序循环：n && !n.matches(".turn:not(.live)")；逐次推进到边界。
  // n：数量或长度；此处为 root.lastElementChild。
  for (let n = root.lastElementChild; n && !n.matches(".turn:not(.live)"); n = n.previousElementSibling) {
    // 按条件 n === view.working 选择处理路径；不满足时继续后续分支。
    // 跳过本次剩余处理，进入下一次循环。
    if (n === view.working) continue;
    // 按条件 !n.matches(".you") 选择处理路径；不满足时继续后续分支。
    // nodes.unshift：调用unshift操作。
    // 跳过本次剩余处理，进入下一次循环。
    if (!n.matches(".you")) { nodes.unshift(n); continue; }
    // 更新 last；采用 last || nodes。
    last = last || nodes;
    // foldRun：调用fold运行操作。
    foldRun(nodes, (end - Number(n.dataset.at)) / 1000);
    // 按条件 !n.matches(".queued") 选择处理路径；不满足时继续后续分支。
    // 更新 start；采用 n。
    // 结束当前循环或 switch 分支。
    if (!n.matches(".queued")) { start = n; break; }
    // 更新 end；采用 调用 Number 的结果。
    end = Number(n.dataset.at);
    // 更新 nodes；采用 空数组。
    nodes = [];
  }
  // the turn's answer is what it said last, if nothing came after it (not folded away with the work)
  // answer：回答；此处为 start && last && [...last].reverse() .find((x) => x.parentNode === root && x.matche。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：x＝当前输入值或横坐标。
  const answer = start && last && [...last].reverse()
    .find((x) => x.parentNode === root && x.matches(".say:not(.think)"));
  // 按条件 answer && !answer.querySelector(".foot") 选择处理路径；不满足时继续后续分支。
  if (answer && !answer.querySelector(".foot")) {
    // answerFoot：调用回答Foot操作。
    answerFoot(answer, Number(start.dataset.n), finished);
    // what the turn changed is part of its answer: above the answer's copy and time, not under them
    // changed：是否发生变化；此处为 answer.nextElementSibling。
    const changed = answer.nextElementSibling;
    // 按条件 changed?.matches(".note") && changed.querySelector(":scope > .chip.files") 选择处理路径；不满足时继续后续分支。
    if (changed?.matches(".note") && changed.querySelector(":scope > .chip.files")) {
      // changed.classList.add：把成员加入去重集合。
      changed.classList.add("changed");
      // answer.querySelector(":scope > .foot").before：调用之前操作。
      answer.querySelector(":scope > .foot").before(changed);
    }
  }
  // 按条件 stick 选择处理路径；不满足时继续后续分支。
  // toBottom：调用转为Bottom操作。
  // 按条件 anchor 选择处理路径；不满足时继续后续分支。
  // 更新 log.scrollTop；采用 anchor.getBoundingClientRect().top - top。
  if (stick) toBottom();                              // else what the person is reading stays where it is
  else if (anchor) log.scrollTop += anchor.getBoundingClientRect().top - top;
}

// 设置Working：在调用或事件触发时处理下方逻辑。 参数：on＝响应。
function setWorking(on) {
  // 按条件 on 选择处理路径；不满足时继续后续分支。
  // 更新 view.turnStart；采用 view.turnStart || Date.now()。
  // 更新 view.turnStart；采用 0。
  if (on) view.turnStart = view.turnStart || Date.now();
  else view.turnStart = 0;
  // tick：调用tick操作。
  tick();
}

// tick：在调用或事件触发时处理下方逻辑。
function tick() {
  // titles：从页面匹配得到的节点集合；此处为 调用 log.querySelectorAll 的结果。
  const titles = log.querySelectorAll(".turn.live > summary > .shimmer");
  // title：界面标题；此处为 titles[titles.length - 1]。
  const title = titles[titles.length - 1];
  // 按条件 title && title.dataset.label !== liveLabel() 选择处理路径；不满足时继续后续分支。
  if (title && title.dataset.label !== liveLabel()) {
    // 更新 title.dataset.label；采用 调用 liveLabel 的结果。
    title.dataset.label = liveLabel();
    // title.classList.toggle：调用toggle操作。
    title.classList.toggle("model-status", Boolean(liveDescription() && !view.state?.stopping));
    // 更新 title.textContent；采用 调用 liveLabel 的结果。
    title.textContent = liveLabel();
  }
  // boxes：从页面匹配得到的节点集合；此处为 调用 log.querySelectorAll 的结果。
  const boxes = log.querySelectorAll(".turn.live > summary > .took");
  // took：took；此处为 boxes[boxes.length - 1]。
  const took = boxes[boxes.length - 1];
  // 按条件 took && view.turnStart 选择处理路径；不满足时继续后续分支。
  // 更新 took.textContent；采用 调用 duration 的结果。
  if (took && view.turnStart) took.textContent = duration((Date.now() - view.turnStart) / 1000);
  // 按条件 view.tool 选择处理路径；不满足时继续后续分支。
  // 更新 view.tool.status.textContent；采用 按变量插值得到的文本。
  if (view.tool) view.tool.status.textContent = `running · ${duration((Date.now() - view.tool.started) / 1000)}`;
}
// setInterval：调用设置Interval操作。
setInterval(tick, 1000);
// working：working；此处为 可重复调用的函数，函数体在调用时才执行。
// working：在调用或事件触发时处理下方逻辑。 参数：label＝用于显示的简短标签。
// 更新 view.label；采用 label。
// tick：调用tick操作。
const working = (label) => { view.label = label; tick(); };

// ENDINGS：ENDINGS；此处为 按字段组织的对象。
const ENDINGS = {
  interrupted: "Stopped",
  stopped_refusal: "The provider's safety classifier stopped this response; nothing from it was kept.",
  context_full: "The conversation no longer fits the model's context window.",
  stopped_usage_limit: "Usage limit reached.",
  stopped_max_turns: "Stopped at the limit of model calls for one turn.",
  stopped_max_cost: "Stopped at this session's cost limit.",
};

// 文件Chip：在调用或事件触发时处理下方逻辑。 参数：ev＝当前事件。
function filesChip(ev) {
  // added：新加入的内容；此处为 调用 ev.files.reduce 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度；f＝当前文件句柄或回调。
  const added = ev.files.reduce((n, f) => n + (f.added || 0), 0);
  // deleted：已删除；此处为 调用 ev.files.reduce 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度；f＝当前文件句柄或回调。
  const deleted = ev.files.reduce((n, f) => n + (f.deleted || 0), 0);
  // chip：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const chip = el("button", "chip files");
  // 更新 chip.type；采用 文本 "button"。
  chip.type = "button";
  // chip.append：把子节点加入当前容器。
  chip.append(icon("pencil"), el("span", "", plural(ev.files.length, "file") + " changed"),
              el("span", "plus", `+${added}`), el("span", "minus", `−${deleted}`));
  // chip.addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。
  chip.addEventListener("click", () => showChanges(ev.commit, ev.to));
  // 返回 chip，本次函数调用到此结束。
  return chip;
}

// Recognize the standalone references already stored in conversations, so old messages and other windows
// render identically without changing the model transcript. Prose, commands and code blocks stay verbatim.
// 消息文件：在调用或事件触发时处理下方逻辑。 参数：token＝当前认证令牌或协议标记。
function messageFile(token) {
  // path：文件或资源路径；此处为 token。
  let path = token;
  // 按条件 token.startsWith('"') 选择处理路径；不满足时继续后续分支。
  // 按条件 /[\s"'`|<>;$]/.test(token) 选择处理路径；不满足时继续后续分支。
  // 返回 null，本次函数调用到此结束。
  if (token.startsWith('"')) {
    // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
    // 更新 path；采用 调用 JSON.parse 的结果。
    // 返回 null，本次函数调用到此结束。
    try { path = JSON.parse(token); } catch { return null; }
  } else if (/[\s"'`|<>;$]/.test(token)) return null;
  // 按条件 typeof path !== "string" || /[\x00-\x1f\x7f]/.test(path) || !/^(?:\/(?!\/)|[a-z]:[\ 选择处理路径；不满足时继续后续分支。
  // 返回 null，本次函数调用到此结束。
  if (typeof path !== "string" || /[\x00-\x1f\x7f]/.test(path)
    || !/^(?:\/(?!\/)|[a-z]:[\\/]|\\\\[^\\]+\\[^\\]+\\)/i.test(path)) return null;
  // name：当前名称；此处为 按 path.startsWith("/") 选择候选值。
  const name = path.startsWith("/") ? path.split("/").pop() : path.split(/[\\/]/).pop();
  // 按条件 !name || !/\.[a-z0-9]{1,12}$/i.test(name) 选择处理路径；不满足时继续后续分支。
  // 返回 null，本次函数调用到此结束。
  if (!name || !/\.[a-z0-9]{1,12}$/i.test(name)) return null;
  // 返回 按字段组织的对象，本次函数调用到此结束。
  return { name, path };
}
// 拆分消息文件：在调用或事件触发时处理下方逻辑。 参数：text＝当前文本。
function splitMessageFiles(text) {
  // chunks：已收到的数据片段；此处为 调用 String(text || "").split 的结果。 files：文件集合；此处为 空数组。
  const chunks = String(text || "").split(/(\r?\n[ \t]*\r?\n)/), files = [];
  // fence：fence；此处为 null。
  let fence = null;
  // 按初始化、条件、递增顺序循环：i < chunks.length；逐次推进到边界。
  // i：当前遍历位置；此处为 0。
  for (let i = 0; i < chunks.length; i += 2) {
    // block：当前内容块；此处为 chunks[i]。 inCode：内部代码；此处为 调用 Boolean 的结果。
    const block = chunks[i], inCode = Boolean(fence);
    // 逐项遍历 block.split(/\r?\n/)；读取成员值。
    // line：当前一行文本；此处为 undefined（没有显式提供值）。
    for (const line of block.split(/\r?\n/)) {
      // m：当前元数据或正则匹配结果；此处为 调用 line.match 的结果。
      const m = line.match(/^ {0,3}(`{3,}|~{3,})(.*)$/);
      // 按条件 !m 选择处理路径；不满足时继续后续分支。
      // 跳过本次剩余处理，进入下一次循环。
      if (!m) continue;
      // 按条件 !fence 选择处理路径；不满足时继续后续分支。
      // 更新 fence；采用 m[1]。
      // 按条件 m[1][0] === fence[0] && m[1].length >= fence.length && !m[2].trim() 选择处理路径；不满足时继续后续分支。
      // 更新 fence；采用 null。
      if (!fence) fence = m[1];
      else if (m[1][0] === fence[0] && m[1].length >= fence.length && !m[2].trim()) fence = null;
    }
    // 按条件 inCode || fence || /^(?: {4}|\t)/m.test(block) 选择处理路径；不满足时继续后续分支。
    // 跳过本次剩余处理，进入下一次循环。
    if (inCode || fence || /^(?: {4}|\t)/m.test(block)) continue;
    // source：原始来源；此处为 调用 block.trim 的结果。 tokens：token；此处为 空数组。
    const source = block.trim(), tokens = [];
    // Sticky matching requires whitespace between complete tokens, without touching spaces inside JSON quotes.
    // token：当前认证令牌或协议标记；此处为 /(?:"(?:[^"\\]|\\.)*"|[^\s"]+)(?:\s+|$)/gy。
    const token = /(?:"(?:[^"\\]|\\.)*"|[^\s"]+)(?:\s+|$)/gy;
    // match：正则匹配结果；此处为 undefined（没有显式提供值）。 end：结束位置；此处为 0。
    let match, end = 0;
    // 在 match = token.exec(source) 成立期间持续处理；循环体负责推进状态。
    // tokens.push：按顺序保存新项。
    // 更新 end；采用 token.lastIndex。
    while ((match = token.exec(source))) { tokens.push(match[0].trim()); end = token.lastIndex; }
    // 按条件 !tokens.length || end !== source.length 选择处理路径；不满足时继续后续分支。
    // 跳过本次剩余处理，进入下一次循环。
    if (!tokens.length || end !== source.length) continue;
    // refs：refs；此处为 调用 tokens.map 的结果。
    const refs = tokens.map(messageFile);
    // 按条件 refs.some((f) => !f) 选择处理路径；不满足时继续后续分支。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：f＝当前文件句柄或回调。
    // 跳过本次剩余处理，进入下一次循环。
    if (refs.some((f) => !f)) continue;
    // files.push：按顺序保存新项。
    files.push(...refs);
    // 更新 chunks[i]；采用 文本 ""。
    chunks[i] = "";
    // 按条件 i 选择处理路径；不满足时继续后续分支。
    // 更新 chunks[i - 1]；采用 文本 ""。
    // 按条件 i + 1 < chunks.length 选择处理路径；不满足时继续后续分支。
    // 更新 chunks[i + 1]；采用 文本 ""。
    if (i) chunks[i - 1] = "";
    else if (i + 1 < chunks.length) chunks[i + 1] = "";
  }
  // 返回 按字段组织的对象，本次函数调用到此结束。
  return { text: files.length ? chunks.join("").trim() : String(text || ""), files };
}
// 已发送文件列表：在调用或事件触发时处理下方逻辑。 参数：files＝文件集合；remove＝移除。
function sentFileList(files, remove) {
  // list：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const list = el("div", "sent-files");
  // list.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  list.setAttribute("role", "group");
  // list.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  list.setAttribute("aria-label", "Attached files");
  // 逐项遍历 files.entries()；读取成员值。
  // i：当前遍历位置；此处为 undefined（没有显式提供值）。 file：当前文件；此处为 undefined（没有显式提供值）。
  for (const [i, file] of files.entries()) {
    // pill：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const pill = el(remove ? "span" : "button", "sent-file");
    // 按条件 !remove 选择处理路径；不满足时继续后续分支。
    // 更新 pill.type；采用 文本 "button"。
    // 更新 pill.dataset.file；采用 file.path。
    if (!remove) { pill.type = "button"; pill.dataset.file = file.path; }
    // 更新 pill.title；采用 file.path。
    pill.title = file.path;
    // type：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const type = el("span", "sent-file-type");
    // 更新 type.innerHTML；采用 调用 fileIcon 的结果。
    type.innerHTML = fileIcon(file.name);
    // pill.append：把子节点加入当前容器。
    pill.append(type, el("span", "sent-file-name file-name", file.name));
    // 按条件 remove 选择处理路径；不满足时继续后续分支。
    if (remove) {
      // button：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const button = el("button", "icon sent-file-remove");
      // 更新 button.type；采用 文本 "button"。
      button.type = "button";
      // 更新 button.title；采用 文本 "Remove"。
      button.title = "Remove";
      // button.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      button.setAttribute("aria-label", `Remove ${file.name}`);
      // button.append：把子节点加入当前容器。
      button.append(icon("close"));
      // button.addEventListener：注册事件处理器，事件发生时才运行回调。
      // 回调：在调用或事件触发时处理下方逻辑。
      button.addEventListener("click", () => remove(i));
      // pill.append：把子节点加入当前容器。
      pill.append(button);
    }
    // list.append：把子节点加入当前容器。
    list.append(pill);
  }
  // 返回 list，本次函数调用到此结束。
  return list;
}
// The server supplies this text for the model when only images were sent.
// IMAGE_ONLY_TEXT：图片仅保留文本；此处为 文本 "(see the image)"。
const IMAGE_ONLY_TEXT = "(see the image)";
// 用户Node：在调用或事件触发时处理下方逻辑。 参数：ev＝当前事件。
function userNode(ev) {
  // node：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const node = el("div", "you" + (ev.queued ? " queued" : ""));
  // 按条件 ev.queued 选择处理路径；不满足时继续后续分支。
  // node.append：把子节点加入当前容器。
  if (ev.queued) node.append(el("span", "tag", "Sent while the model worked"));
  // message：消息文本或消息对象；此处为 调用 splitMessageFiles 的结果。
  const message = splitMessageFiles(ev.text);
  // hasImages：是否包含图片；此处为 ev.pics?.length || ev.pictures?.length || ev.images。
  const hasImages = ev.pics?.length || ev.pictures?.length || ev.images;
  // 按条件 message.files.length || hasImages 选择处理路径；不满足时继续后续分支。
  // node.classList.add：把成员加入去重集合。
  if (message.files.length || hasImages) node.classList.add("has-attachments");
  // 按条件 ev.pics && ev.pics.length 选择处理路径；不满足时继续后续分支。
  // 按条件 ev.pictures && ev.pictures.length && view.session 选择处理路径；不满足时继续后续分支。
  // 按条件 ev.images 选择处理路径；不满足时继续后续分支。
  if (ev.pics && ev.pics.length) {
    // pics：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const pics = el("div", "pics");
    // 逐项遍历 ev.pics；读取成员值。
    // url：目标 URL；此处为 undefined（没有显式提供值）。
    // img：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    // 更新 img.src；采用 url。
    // 更新 img.alt；采用 文本 "attached image"。
    // pics.append：把子节点加入当前容器。
    for (const url of ev.pics) { const img = el("img"); img.src = url; img.alt = "attached image"; pics.append(img); }
    // pics.addEventListener：注册事件处理器，事件发生时才运行回调。
    pics.addEventListener("click", viewPicture);
    // node.append：把子节点加入当前容器。
    node.append(pics);
  } else if (ev.pictures && ev.pictures.length && view.session) {
    // pics：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const pics = el("div", "pics");
    // 逐项遍历 ev.pictures；读取成员值。
    // name：当前名称；此处为 undefined（没有显式提供值）。
    for (const name of ev.pictures) {
      // img：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const img = el("img");
      // 更新 img.src；采用 调用 authURL 的结果。
      img.src = authURL(`/api/sessions/${view.session}/images/${name}`);
      // 更新 img.alt；采用 文本 "attached image"。
      img.alt = "attached image";
      // 更新 img.loading；采用 文本 "lazy"。
      img.loading = "lazy";
      // pics.append：把子节点加入当前容器。
      pics.append(img);
    }
    // pics.addEventListener：注册事件处理器，事件发生时才运行回调。
    pics.addEventListener("click", viewPicture);
    // node.append：把子节点加入当前容器。
    node.append(pics);
  } else if (ev.images) {
    // node.append：把子节点加入当前容器。
    node.append(el("span", "tag", cap(plural(ev.images, "image")) + " attached"));
  }
  // 按条件 message.files.length 选择处理路径；不满足时继续后续分支。
  // node.append：把子节点加入当前容器。
  if (message.files.length) node.append(sentFileList(message.files));
  // 按条件 message.text && !(hasImages && ev.text === IMAGE_ONLY_TEXT) 选择处理路径；不满足时继续后续分支。
  if (message.text && !(hasImages && ev.text === IMAGE_ONLY_TEXT)) {
    // node.append：把子节点加入当前容器。
    node.append(el("span", "text", message.text));
  }
  // under the message, when the pointer is over it: copy it, or rewind to before it
  // actions：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const actions = el("div", "acts");
  // action：操作；此处为 可重复调用的函数，函数体在调用时才执行。
  // 操作：在调用或事件触发时处理下方逻辑。 参数：name＝当前名称；title＝界面标题；act＝act；cls＝当前类，供类方法创建或访问同类对象。
  const action = (name, title, act, cls = "") => {
    // b：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const b = el("button", "act " + cls);
    // 更新 b.type；采用 文本 "button"。
    b.type = "button";
    // 更新 b.title；采用 title。
    b.title = title;
    // b.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    b.setAttribute("aria-label", title);
    // b.append：把子节点加入当前容器。
    b.append(icon(name));
    // b.addEventListener：注册事件处理器，事件发生时才运行回调。
    b.addEventListener("click", act);
    // actions.append：把子节点加入当前容器。
    actions.append(b);
  };
  // action：调用操作操作。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：e＝当前事件或异常。
  action("copy", "Copy", (e) => copy(ev.text, "message copied", e.currentTarget));
  // 按条件 ev.n !== undefined 选择处理路径；不满足时继续后续分支。
  if (ev.n !== undefined) {
    // 更新 node.dataset.n；采用 ev.n。
    node.dataset.n = ev.n;
    // action：调用操作操作。
    // 回调：在调用或事件触发时处理下方逻辑。
    action("rewind", "Go back to before this message", () => rewind(ev.n, ev.text), "back");
  }
  // node.append：把子节点加入当前容器。
  node.append(actions);
  // 返回 node，本次函数调用到此结束。
  return node;
}

// Keep the session with the click: opening a menu or waiting for the OS must not follow a later session switch.
// 文件操作：在调用或事件触发时处理下方逻辑。 参数：sid＝会话编号；path＝文件或资源路径；action＝操作。
async function fileAction(sid, path, action) {
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  try {
    await api(`/api/sessions/${sid}/file-action`, { path, action,
      ...(action === "editor" ? { editor: recall("freehand.editor", "code") } : {}) });
  }
  // 捕获异常；err 保留本次失败原因。
  // toast：调用toast操作。
  catch (err) { toast(err.message); }
}

// 文件Menu：在调用或事件触发时处理下方逻辑。 参数：anchor＝当前预览依附的标记节点；sid＝会话编号；path＝文件或资源路径；extra＝附加。
async function fileMenu(anchor, sid, path, extra = []) {
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  // 捕获异常；err 保留本次失败原因。
  // toast：调用toast操作。
  try {
    // info：当前对象的说明信息；此处为 等待 api(`/api/sessions/${sid}/file-info?path=${encodeURIComponent(path)}`) 完成后的结果。
    const info = await api(`/api/sessions/${sid}/file-info?path=${encodeURIComponent(path)}`);
    // 按条件 view.session !== sid || !anchor.isConnected 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (view.session !== sid || !anchor.isConnected) return;
    // popMenu：调用popMenu操作。
    popMenu(anchor, [
      info.name,
      // 回调：在调用或事件触发时处理下方逻辑。
      [isImagePath(info.name) || anchor.matches("img.md-img") ? "Preview image" : "Preview in sidebar", () => {
        // 按条件 anchor.matches("img.md-img") 选择处理路径；不满足时继续后续分支。
        // viewPicture：调用viewPicture操作。
        // previewFile：调用预览文件操作。
        if (anchor.matches("img.md-img")) viewPicture({ target: anchor });
        else previewFile(sid, path);
      }],
      // 回调：在调用或事件触发时处理下方逻辑。
      ...(info.can_browse ? [["Open in browser", () => fileAction(sid, path, "browser")]] : []),
      // 回调：在调用或事件触发时处理下方逻辑。
      ...(info.can_edit ? [["Open in editor", () => fileAction(sid, path, "editor")]] : []),
      // 回调：在调用或事件触发时处理下方逻辑。
      ...(info.can_open ? [["Open with default app", () => fileAction(sid, path, "open")]] : []),
      // 回调：在调用或事件触发时处理下方逻辑。
      ...(info.can_preview ? [["Open in Preview", () => fileAction(sid, path, "preview")]] : []),
      // 回调：在调用或事件触发时处理下方逻辑。
      [info.reveal_label, () => fileAction(sid, path, "reveal")],
      ...extra,
      "-",
      // 回调：在调用或事件触发时处理下方逻辑。
      ["Download", () => { void downloadFile(sid, path, info.name); }],
      // 回调：在调用或事件触发时处理下方逻辑。
      ["Copy path", () => copy(info.path, "file path copied")],
    ]);
  } catch (err) { toast(err.message); }
}

// 文件Click：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
function fileClick(event) {
  // target：目标位置或对象；此处为 调用 event.target.closest 的结果。
  const target = event.target.closest("[data-file], img.md-img[data-path]");
  // 按条件 !target 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!target) return;
  // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
  event.preventDefault();
  // 按条件 !view.session 选择处理路径；不满足时继续后续分支。
  // toast：调用toast操作。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!view.session) { toast("Open a session to use this file."); return; }
  // sid：会话编号；此处为 view.session。 path：文件或资源路径；此处为 target.dataset.file || target.dataset.path。
  const sid = view.session, path = target.dataset.file || target.dataset.path;
  // 按条件 event.type === "contextmenu" || target.classList.contains("file-more") 选择处理路径；不满足时继续后续分支。
  // 按条件 target.matches("img.md-img") 选择处理路径；不满足时继续后续分支。
  // viewPicture：调用viewPicture操作。
  // previewFile：调用预览文件操作。
  if (event.type === "contextmenu" || target.classList.contains("file-more")) void fileMenu(target, sid, path);
  else if (target.matches("img.md-img")) viewPicture({ target });
  else previewFile(sid, path);
}

// Every image entry point shares the same fitted, zoomable viewer; documents keep their side-panel tabs.
// isImagePath：判断是否图片路径；此处为 可重复调用的函数，函数体在调用时才执行。
// 判断是否图片路径：在调用或事件触发时处理下方逻辑。 参数：path＝文件或资源路径。
const isImagePath = (path) => /\.(png|jpe?g|gif|webp)$/i.test(path);
// Pictures shown together are stepped through together: one message's attachments, the composer's, one reply's.
// PICTURES：图片；此处为 文本 ".pics > img, .image-preview > img, img.md-im。
const PICTURES = ".pics > img, .image-preview > img, img.md-img[src]";
// viewPicture：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
function viewPicture(event) {
  // source：原始来源；此处为 event.target.closest(".image-preview")?.querySelector("img") || (event.target.tagNa。
  const source = event.target.closest(".image-preview")?.querySelector("img")
    || (event.target.tagName === "IMG" ? event.target : null);
  // 按条件 !source 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!source) return;
  // shown：最终展示内容；此处为 有序数组。
  let shown = [...(source.closest(".pics, #thumbs, .say")?.querySelectorAll(PICTURES) || [])];
  // 按条件 !shown.includes(source) 选择处理路径；不满足时继续后续分支。
  // 更新 shown；采用 有序数组。
  if (!shown.includes(source)) shown = [source];
  // showPictures：调用显示图片操作。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：img＝img。
  showPictures(shown.map((img) => ({ url: img.currentSrc || img.src, title: img.alt, path: img.dataset.path })),
               shown.indexOf(source));
}

// 复制Picture：在调用或事件触发时处理下方逻辑。 参数：img＝img。
async function copyPicture(img) {
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  // toast：调用toast操作。
  try {
    // Use the decoded image, not its scaled or cropped viewport. ClipboardItem accepts PNG across browsers.
    // canvas：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const canvas = el("canvas");
    // 更新 canvas.width；采用 img.naturalWidth。
    canvas.width = img.naturalWidth;
    // 更新 canvas.height；采用 img.naturalHeight。
    canvas.height = img.naturalHeight;
    // canvas.getContext("2d").drawImage：调用绘制图片操作。
    canvas.getContext("2d").drawImage(img, 0, 0);
    // png：png；此处为 创建 Promise 实例。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：resolve＝解析出。
    const png = new Promise((resolve) => canvas.toBlob(resolve, "image/png"));
    await navigator.clipboard.write([new ClipboardItem({ "image/png": png })]);
    // toast：调用toast操作。
    toast("Image copied");
  } catch { toast("Could not reach the clipboard"); }
}

// 保存Picture：在调用或事件触发时处理下方逻辑。 参数：url＝目标 URL；title＝界面标题；path＝文件或资源路径。
async function savePicture({ url, title, path }) {
  // name：当前名称；此处为 按 path 选择候选值。
  const name = path ? path.split(/[\\/]/).pop() : title;
  // filename：filename；此处为 按 isImagePath(name) 选择候选值。
  const filename = isImagePath(name) ? name : "image";
  // Attachments already have a download URL. Keep session tickets out of the download history.
  // 按条件 /^(blob|data):/.test(url) 选择处理路径；不满足时继续后续分支。
  // saveURL：调用保存URL操作。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (/^(blob|data):/.test(url)) { saveURL(url, filename); return; }
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  // saveBlob：调用保存Blob操作。
  try { saveBlob(await fetchBlob(url), filename); }
  // toast：调用toast操作。
  catch { toast("Could not save this image."); }
}

// showPicture：显示Picture；此处为 可重复调用的函数，函数体在调用时才执行。
// 显示Picture：在调用或事件触发时处理下方逻辑。 参数：url＝目标 URL；title＝界面标题；path＝文件或资源路径。
const showPicture = (url, title, path) => showPictures([{ url, title, path }], 0);
// 显示图片：在调用或事件触发时处理下方逻辑。 参数：pictures＝图片；at＝当前处理位置或索引。
function showPictures(pictures, at) {
  // cleanup：清理；此处为 可重复调用的函数，函数体在调用时才执行。
  // 清理：在调用或事件触发时处理下方逻辑。
  let cleanup = () => {};
  // sid：会话编号；此处为 view.session。
  const sid = view.session;
  // 返回 调用 openDialog((box, done) => { box.setAttribute("aria-label", "Image preview"); const  的结果，本次函数调用到此结束。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：box＝容器；done＝是否完成或已完成对象。
  // 回调：在调用或事件触发时处理下方逻辑。
  return openDialog((box, done) => {
    // box.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    box.setAttribute("aria-label", "Image preview");
    // header：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const header = el("div", "picture-header");
    // heading：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const heading = el("div", "picture-title");
    // name：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const name = el("span", "picture-name file-name");
    // count：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const count = el("span", "picture-count");
    // heading.append：把子节点加入当前容器。
    heading.append(name);
    // controls：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const controls = el("div", "picture-controls");
    // button：button；此处为 可重复调用的函数，函数体在调用时才执行。
    // button：在调用或事件触发时处理下方逻辑。 参数：cls＝当前类，供类方法创建或访问同类对象；text＝当前文本；label＝用于显示的简短标签；action＝操作。
    const button = (cls, text, label, action) => {
      // b：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const b = el("button", `picture-control ${cls}`, text);
      // 更新 b.type；采用 文本 "button"。
      b.type = "button";
      // 更新 b.title；采用 label。
      b.title = label;
      // b.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      b.setAttribute("aria-label", label);
      // b.addEventListener：注册事件处理器，事件发生时才运行回调。
      b.addEventListener("click", action);
      // 返回 b，本次函数调用到此结束。
      return b;
    };
    // less：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。
    const less = button("picture-zoom-out", "−", "Zoom out", () => zoom(scale / 1.25));
    // more：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。
    const more = button("picture-zoom-in", "+", "Zoom in", () => zoom(scale * 1.25));
    // percent：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const percent = el("span", "picture-scale", "—");
    // percent.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    percent.setAttribute("aria-label", "Zoom level");
    // actual：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。
    const actual = button("picture-actual", "100%", "Actual size", () => zoom(1));
    // fit：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。
    // 更新 fitted；采用 true。
    // 更新 x；采用 y = 0。
    // paint：调用paint操作。
    const fit = button("picture-fit", "Fit", "Fit to window", () => { fitted = true; x = y = 0; paint(); });
    // controls.append：把子节点加入当前容器。
    controls.append(less, percent, more, actual, fit);
    // actions：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const actions = el("div", "picture-actions");
    // copyImage：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。
    const copyImage = button("icon picture-copy", "", "Copy image", () => copyPicture(img));
    // save：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。
    const save = button("icon picture-save", "", "Download image", () => savePicture(pictures[at]));
    // copyImage.append：把子节点加入当前容器。
    copyImage.append(icon("copy"));
    // save.append：把子节点加入当前容器。
    save.append(icon("download"));
    // actions.append：把子节点加入当前容器。
    actions.append(copyImage, save);
    // close：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。
    const close = button("icon picture-close", "", "Close", () => done(null));
    // close.append：把子节点加入当前容器。
    close.append(icon("close"));
    // header.append：把子节点加入当前容器。
    header.append(heading, controls, actions, close);
    // stage：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const stage = el("div", "picture-stage");
    // 更新 stage.title；采用 文本 "Scroll to zoom · Drag to pan · Double-click 。
    stage.title = "Scroll to zoom · Drag to pan · Double-click to fit";
    // box.append：把子节点加入当前容器。
    box.append(header, stage);
    // step：步长；此处为 可重复调用的函数，函数体在调用时才执行。
    // 步长：在调用或事件触发时处理下方逻辑。 参数：cls＝当前类，供类方法创建或访问同类对象；glyph＝glyph；label＝用于显示的简短标签；by＝依据。
    const step = (cls, glyph, label, by) => {
      // b：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 button 的结果。
      // 回调：在调用或事件触发时处理下方逻辑。
      const b = button(`icon picture-step ${cls}`, "", label, () => show(at + by));
      // b.append：把子节点加入当前容器。
      b.append(icon(glyph));
      // 返回 b，本次函数调用到此结束。
      return b;
    };
    // earlier：早期；此处为 调用 step 的结果。
    const earlier = step("picture-previous", "back", "Previous image", -1);
    // later：稍后；此处为 调用 step 的结果。
    const later = step("picture-next", "chev", "Next image", 1);
    // 按条件 pictures.length > 1 选择处理路径；不满足时继续后续分支。
    // heading.append：把子节点加入当前容器。
    // box.append：把子节点加入当前容器。
    if (pictures.length > 1) { heading.append(count); box.append(earlier, later); }

    // img：img；此处为 null。
    let img = null;
    // scale：scale；此处为 1。 x：当前输入值或横坐标；此处为 0。 y：纵坐标或当前行号；此处为 0。 fitted：fitted；此处为 true。 loaded：loaded；此处为 false。 ali
    // ve：存活；此处为 true。 pinched：pinched；此处为 false。 swipe：swipe；此处为 null。
    let scale = 1, x = 0, y = 0, fitted = true, loaded = false, alive = true, pinched = false, swipe = null;
    // pointers：pointers；此处为 创建 Map 实例。
    const pointers = new Map();
    // The picture follows the finger toward a neighbour; past either end there is none, so it only gives a little.
    // pull：拉取；此处为 可重复调用的函数，函数体在调用时才执行。
    // 拉取：在调用或事件触发时处理下方逻辑。
    const pull = () => !swipe ? 0 : pictures[at - Math.sign(swipe.dx)] ? swipe.dx : swipe.dx / 3;
    // fitScale：适配Scale；此处为 可重复调用的函数，函数体在调用时才执行。
    // 适配Scale：在调用或事件触发时处理下方逻辑。
    const fitScale = () => Math.min(1, stage.clientWidth / img.naturalWidth, stage.clientHeight / img.naturalHeight);
    // minScale：最小Scale；此处为 可重复调用的函数，函数体在调用时才执行。
    // 最小Scale：在调用或事件触发时处理下方逻辑。
    const minScale = () => Math.min(.05, fitScale());
    // clamp：clamp；此处为 可重复调用的函数，函数体在调用时才执行。
    // clamp：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度；low＝low；high＝high。
    const clamp = (n, low, high) => Math.min(high, Math.max(low, n));
    // paint：paint；此处为 可重复调用的函数，函数体在调用时才执行。
    // paint：在调用或事件触发时处理下方逻辑。
    // 更新 y；采用 调用 clamp 的结果。
    const paint = () => {
      // 逐项遍历 [less, more, actual, fit, copyImage, save]；读取成员值。
      // b：第二个操作数或当前对象；此处为 undefined（没有显式提供值）。
      // 更新 b.disabled；采用 !loaded。
      for (const b of [less, more, actual, fit, copyImage, save]) b.disabled = !loaded;
      // 按条件 !loaded || !alive || !stage.clientWidth || !stage.clientHeight 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!loaded || !alive || !stage.clientWidth || !stage.clientHeight) return;
      // 按条件 fitted 选择处理路径；不满足时继续后续分支。
      // 更新 scale；采用 调用 fitScale 的结果。
      if (fitted) scale = fitScale();
      // width：可用显示宽度；此处为 img.naturalWidth * scale。 height：显示高度；此处为 img.naturalHeight * scale。
      const width = img.naturalWidth * scale, height = img.naturalHeight * scale;
      // maxX：最大X；此处为 调用 Math.max 的结果。
      const maxX = Math.max(0, (width - stage.clientWidth) / 2);
      // maxY：最大Y；此处为 调用 Math.max 的结果。
      const maxY = Math.max(0, (height - stage.clientHeight) / 2);
      // 更新 x；采用 调用 clamp 的结果。
      x = clamp(x, -maxX, maxX); y = clamp(y, -maxY, maxY);
      // 更新 img.style.maxWidth；采用 img.style.maxHeight = "none"。
      img.style.maxWidth = img.style.maxHeight = "none";
      // 更新 img.style.width；采用 按变量插值得到的文本。
      img.style.width = `${width}px`;
      // 更新 img.style.height；采用 按变量插值得到的文本。
      img.style.height = `${height}px`;
      // 更新 img.style.transform；采用 按变量插值得到的文本。
      img.style.transform = `translate(${x + pull()}px, ${y}px)`;
      // stage.classList.toggle：调用toggle操作。
      stage.classList.toggle("pannable", maxX > 0 || maxY > 0);
      // 更新 percent.textContent；采用 按变量插值得到的文本。
      percent.textContent = `${Math.max(1, Math.round(scale * 100))}%`;
      // 更新 less.disabled；采用 scale <= minScale()。
      less.disabled = scale <= minScale();
      // 更新 more.disabled；采用 scale >= 8。
      more.disabled = scale >= 8;
    };
    // Keep the image point under the pointer fixed, including a moving two-finger pinch centre.
    // zoom：zoom；此处为 可重复调用的函数，函数体在调用时才执行。
    // zoom：在调用或事件触发时处理下方逻辑。 参数：next＝下一项；cx＝cx；cy＝cy；dx＝dx；dy＝dy。
    // 更新 fitted；采用 false。
    const zoom = (next, cx, cy, dx = 0, dy = 0) => {
      // 按条件 !loaded 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!loaded) return;
      // r：当前记录或红色通道；此处为 调用 stage.getBoundingClientRect 的结果。
      const r = stage.getBoundingClientRect();
      // px：px；此处为 按 cx === undefined 选择候选值。
      const px = cx === undefined ? 0 : cx - r.left - r.width / 2;
      // py：py；此处为 按 cy === undefined 选择候选值。
      const py = cy === undefined ? 0 : cy - r.top - r.height / 2;
      // 更新 next；采用 调用 clamp 的结果。
      next = clamp(next, minScale(), 8);
      // 更新 x；采用 px - (px - x) * next / scale + dx。
      x = px - (px - x) * next / scale + dx;
      // 更新 y；采用 py - (py - y) * next / scale + dy。
      y = py - (py - y) * next / scale + dy;
      // 更新 scale；采用 next。
      scale = next; fitted = false;
      // paint：调用paint操作。
      paint();
    };
    // stage.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
    stage.addEventListener("wheel", (event) => {
      // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
      event.preventDefault();
      // unit：单位；此处为 按 event.deltaMode === 1 选择候选值。
      const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? stage.clientHeight : 1;
      // delta：delta；此处为 调用 clamp 的结果。
      const delta = clamp(event.deltaY * unit, -300, 300);
      // zoom：调用zoom操作。
      zoom(scale * Math.exp(-delta * (event.ctrlKey ? .01 : .002)), event.clientX, event.clientY);
    }, { passive: false });
    // stage.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
    stage.addEventListener("dblclick", (event) => {
      // 按条件 event.target !== img && !stage.classList.contains("pannable") 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (event.target !== img && !stage.classList.contains("pannable")) return;
      // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
      event.preventDefault();
      // 按条件 fitted 选择处理路径；不满足时继续后续分支。
      // zoom：调用zoom操作。
      // 更新 fitted；采用 true。
      // 更新 x；采用 y = 0。
      // paint：调用paint操作。
      if (fitted) zoom(Math.max(1, scale * 2), event.clientX, event.clientY);
      else { fitted = true; x = y = 0; paint(); }
    });
    // gesture：gesture；此处为 可重复调用的函数，函数体在调用时才执行。
    // gesture：在调用或事件触发时处理下方逻辑。
    const gesture = () => {
      // a：第一个操作数或当前对象；此处为 有序数组。 b：第二个操作数或当前对象；此处为 有序数组。
      const [a, b = a] = [...pointers.values()];
      // 返回 按字段组织的对象，本次函数调用到此结束。
      return { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, distance: Math.hypot(a.x - b.x, a.y - b.y) };
    };
    // stage.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
    stage.addEventListener("pointerdown", (event) => {
      // touch：touch；此处为 event.pointerType === "touch"。 pannable：pannable；此处为 调用 stage.classList.contains 的结果。
      const touch = event.pointerType === "touch", pannable = stage.classList.contains("pannable");
      // A finger can still swipe past a picture that is loading or failed to; a mouse has the keys and buttons.
      // 按条件 event.button !== 0 || (touch ? !loaded && pictures.length < 2 : !pannable) 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (event.button !== 0 || (touch ? !loaded && pictures.length < 2 : !pannable)) return;
      // pointers.set：更新映射或指定状态。
      pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
      // One finger on a picture that fits has nothing to pan, so it steps instead. A second finger makes it a pinch.
      // swiping：swiping；此处为 touch && pointers.size === 1 && pictures.length > 1 && !pannable。
      const swiping = touch && pointers.size === 1 && pictures.length > 1 && !pannable;
      // 按条件 swipe && !swiping 选择处理路径；不满足时继续后续分支。
      // 更新 swipe；采用 null。
      // paint：调用paint操作。
      if (swipe && !swiping) { swipe = null; paint(); }
      // 按条件 swiping 选择处理路径；不满足时继续后续分支。
      // 更新 swipe；采用 按字段组织的对象。
      if (swiping) swipe = { x: event.clientX, y: event.clientY, dx: 0, dy: 0 };
      // stage.setPointerCapture：调用设置Pointer冻结操作。
      stage.setPointerCapture(event.pointerId);
      // stage.classList.add：把成员加入去重集合。
      stage.classList.add("dragging");
      // 按条件 pointers.size > 1 选择处理路径；不满足时继续后续分支。
      // 更新 pinched；采用 true。
      // event.stopPropagation：阻止事件继续向外层冒泡，避免一次操作触发两套逻辑。
      if (pointers.size > 1) { pinched = true; event.stopPropagation(); }
    });
    // stage.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
    stage.addEventListener("pointermove", (event) => {
      // 按条件 !pointers.has(event.pointerId) 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!pointers.has(event.pointerId)) return;
      // before：变更前的状态；此处为 调用 gesture 的结果。
      const before = gesture();
      // pointers.set：更新映射或指定状态。
      pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
      // after：变更后的状态；此处为 调用 gesture 的结果。 dx：dx；此处为 after.x - before.x。 dy：dy；此处为 after.y - before.y。
      const after = gesture(), dx = after.x - before.x, dy = after.y - before.y;
      // 按条件 pointers.size > 1 && before.distance > 0 选择处理路径；不满足时继续后续分支。
      // 按条件 swipe 选择处理路径；不满足时继续后续分支。
      // 更新 swipe.dy；采用 event.clientY - swipe.y。
      // 更新 x；采用 dx。
      // 更新 y；采用 dy。
      // paint：调用paint操作。
      if (pointers.size > 1 && before.distance > 0) {
        // zoom：调用zoom操作。
        zoom(scale * after.distance / before.distance, before.x, before.y, dx, dy);
      } else if (swipe) {
        // 更新 swipe.dx；采用 event.clientX - swipe.x。
        swipe.dx = event.clientX - swipe.x; swipe.dy = event.clientY - swipe.y;
        // paint：调用paint操作。
        paint();
      } else { x += dx; y += dy; paint(); }
    });
    // release：release；此处为 可重复调用的函数，函数体在调用时才执行。
    // release：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
    const release = (event) => {
      // 按条件 !pointers.delete(event.pointerId) 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!pointers.delete(event.pointerId)) return;
      // 按条件 pinched 选择处理路径；不满足时继续后续分支。
      // event.stopPropagation：阻止事件继续向外层冒泡，避免一次操作触发两套逻辑。
      if (pinched) event.stopPropagation();
      // 按条件 !pointers.size 选择处理路径；不满足时继续后续分支。
      // stage.classList.remove：调用移除操作。
      // 更新 pinched；采用 false。
      if (!pointers.size) { stage.classList.remove("dragging"); pinched = false; }
      // swiped：swiped；此处为 swipe。
      const swiped = swipe;
      // 更新 swipe；采用 null。
      swipe = null;
      // 按条件 !swiped 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!swiped) return;
      // A swipe is a deliberate sideways stroke that ends on the screen; a cancelled or short one springs back.
      // by：依据；此处为 按 event.type === "pointerup" && Math.abs(swiped.dx) >= 48 && Math.abs(swiped.dx) > Ma 选择候选值。
      const by = event.type === "pointerup" && Math.abs(swiped.dx) >= 48 && Math.abs(swiped.dx) > Math.abs(swiped.dy)
        ? -Math.sign(swiped.dx) : 0;
      // 按条件 by && pictures[at + by] 选择处理路径；不满足时继续后续分支。
      // show：调用显示操作。
      // paint：调用paint操作。
      if (by && pictures[at + by]) show(at + by);
      else paint();
    };
    // 逐项遍历 ["pointerup", "pointercancel", "lostpointercapture"]；读取成员值。
    // type：type；此处为 undefined（没有显式提供值）。
    // stage.addEventListener：注册事件处理器，事件发生时才运行回调。
    for (const type of ["pointerup", "pointercancel", "lostpointercapture"]) stage.addEventListener(type, release);
    // Browsers already offer an image menu. Electron leaves the right-click to the page.
    // 按条件 desktop 选择处理路径；不满足时继续后续分支。
    // stage.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
    if (desktop) stage.addEventListener("contextmenu", async (event) => {
      // 按条件 !loaded || event.target !== img 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!loaded || event.target !== img) return;
      // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
      event.preventDefault();
      // picture：picture；此处为 img。 current：判断异步结果是否仍属于当前页面的函数或当前值；此处为 pictures[at]。 path：文件或资源路径；此处为 current。
      const picture = img, current = pictures[at], { path } = current;
      // rows：屏幕行数或展示行集合；此处为 有序数组。
      const rows = [
        // 回调：在调用或事件触发时处理下方逻辑。
        ["Copy image", () => copyPicture(picture), "", `${MOD}C`],
        // 回调：在调用或事件触发时处理下方逻辑。
        ["Save image as…", () => savePicture(current), "", `${MOD}S`],
      ];
      // 按条件 sid && path 选择处理路径；不满足时继续后续分支。
      if (sid && path) {
        // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
        try {
          // info：当前对象的说明信息；此处为 等待 api(`/api/sessions/${sid}/file-info?path=${encodeURIComponent(path)}`) 完成后的结果。
          const info = await api(`/api/sessions/${sid}/file-info?path=${encodeURIComponent(path)}`);
          // rows.push：按顺序保存新项。
          rows.push("-");
          // 按条件 info.can_preview 选择处理路径；不满足时继续后续分支。
          // rows.push：按顺序保存新项。
          // 回调：在调用或事件触发时处理下方逻辑。
          // 按条件 info.can_open 选择处理路径；不满足时继续后续分支。
          if (info.can_preview) rows.push(["Open in Preview", () => fileAction(sid, path, "preview")]);
          else if (info.can_open) rows.push(["Open with default app", () => fileAction(sid, path, "open")]);
          // rows.push：按顺序保存新项。
          // 回调：在调用或事件触发时处理下方逻辑。
          rows.push([info.reveal_label, () => fileAction(sid, path, "reveal")],
                    // 回调：在调用或事件触发时处理下方逻辑。
                    ["Copy path", () => copy(info.path, "file path copied")]);
        } catch { /* The displayed pixels are still copyable if the file is gone. */ }
      }
      // 按条件 alive && img === picture 选择处理路径；不满足时继续后续分支。
      if (alive && img === picture) {
        // 更新 picture.tabIndex；采用 -1。
        picture.tabIndex = -1;
        // popMenu：调用popMenu操作。
        popMenu(picture, rows, "picture-menu", event);
      }
    });
    // show：显示；此处为 可重复调用的函数，函数体在调用时才执行。
    // 显示：在调用或事件触发时处理下方逻辑。 参数：next＝下一项。
    // 更新 fitted；采用 true。
    // 更新 scale；采用 1。
    // 更新 x；采用 y = 0。
    // 更新 swipe；采用 null。
    const show = (next) => {
      // 按条件 next < 0 || next >= pictures.length 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (next < 0 || next >= pictures.length) return;
      // 按条件 box.querySelector(".picture-menu") 选择处理路径；不满足时继续后续分支。
      // closeMenus：调用关闭Menus操作。
      if (box.querySelector(".picture-menu")) closeMenus();
      // 更新 at；采用 next。
      at = next;
      // url：目标 URL；此处为 pictures[at]。 title：界面标题；此处为 pictures[at]。 held：当前持有的资源票据；此处为 document.activeElement。
      const { url, title } = pictures[at], held = document.activeElement;
      // 更新 name.textContent；采用 name.title = title。
      name.textContent = name.title = title;
      // 更新 count.textContent；采用 按变量插值得到的文本。
      count.textContent = `${at + 1} / ${pictures.length}`;
      // 更新 earlier.disabled；采用 at === 0。
      earlier.disabled = at === 0;
      // 更新 later.disabled；采用 at === pictures.length - 1。
      later.disabled = at === pictures.length - 1;
      // A disabled button swallows the keys pressed on it, so focus moves to the one that still steps.
      // 按条件 held === earlier && earlier.disabled 选择处理路径；不满足时继续后续分支。
      // later.focus：把键盘焦点移到目标控件。
      if (held === earlier && earlier.disabled) later.focus();
      // 按条件 held === later && later.disabled 选择处理路径；不满足时继续后续分支。
      // earlier.focus：把键盘焦点移到目标控件。
      if (held === later && later.disabled) earlier.focus();
      // 更新 loaded；采用 false。
      loaded = false; fitted = true; scale = 1; x = y = 0; swipe = null;
      // pointers.clear：清空已处理状态。
      pointers.clear();
      // stage.classList.remove：调用移除操作。
      stage.classList.remove("pannable", "dragging");
      // 更新 percent.textContent；采用 文本 "—"。
      percent.textContent = "—";
      // picture：picture；此处为 img = el("img")。
      const picture = img = el("img");
      // 更新 picture.alt；采用 title。
      picture.alt = title;
      // 更新 picture.draggable；采用 false。
      picture.draggable = false;
      // A picture stepped past must not answer for the one now shown.
      // picture.addEventListener：注册事件处理器，事件发生时才运行回调。
      // 回调：在调用或事件触发时处理下方逻辑。
      // paint：调用paint操作。
      picture.addEventListener("load", () => {
        // 按条件 !alive || img !== picture 选择处理路径；不满足时继续后续分支。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        if (!alive || img !== picture) return;
        // 更新 loaded；采用 true。
        loaded = true; paint();
      }, { once: true });
      // picture.addEventListener：注册事件处理器，事件发生时才运行回调。
      // 回调：在调用或事件触发时处理下方逻辑。
      picture.addEventListener("error", () => {
        // 按条件 alive && img === picture 选择处理路径；不满足时继续后续分支。
        // stage.replaceChildren：替换容器内容，避免旧节点残留。
        if (alive && img === picture) stage.replaceChildren(el("p", "picture-error", "Could not load this image."));
      }, { once: true });
      // stage.replaceChildren：替换容器内容，避免旧节点残留。
      stage.replaceChildren(picture);
      // paint：调用paint操作。
      paint();
      // 更新 picture.src；采用 url。
      picture.src = url;
    };
    // 更新 box.onkeydown；采用 可重复调用的函数，函数体在调用时才执行。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
    // event.stopPropagation：阻止事件继续向外层冒泡，避免一次操作触发两套逻辑。
    box.onkeydown = (event) => {
      // 按条件 composing(event) || event.altKey || event.defaultPrevented 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (composing(event) || event.altKey || event.defaultPrevented) return;
      // 按条件 event.ctrlKey || event.metaKey 选择处理路径；不满足时继续后续分支。
      if (event.ctrlKey || event.metaKey) {
        // key：查找键；此处为 调用 event.key.toLowerCase 的结果。
        const key = event.key.toLowerCase();
        // 按条件 !event.shiftKey && (key === "c" || key === "s") 选择处理路径；不满足时继续后续分支。
        // event.stopPropagation：阻止事件继续向外层冒泡，避免一次操作触发两套逻辑。
        if (!event.shiftKey && (key === "c" || key === "s")) {
          // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
          event.preventDefault(); event.stopPropagation();
          // 按条件 box.querySelector(".picture-menu") 选择处理路径；不满足时继续后续分支。
          // leaveMenu：调用leaveMenu操作。
          if (box.querySelector(".picture-menu")) leaveMenu();
          // 按条件 loaded && !event.repeat 选择处理路径；不满足时继续后续分支。
          // (key === "c" ? copyImage : save).click：调用click操作。
          if (loaded && !event.repeat) (key === "c" ? copyImage : save).click();
        }
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        return;
      }
      // 按条件 box.querySelector(".picture-menu") 选择处理路径；不满足时继续后续分支。
      if (box.querySelector(".picture-menu")) {
        // 按条件 event.key === "Escape" 选择处理路径；不满足时继续后续分支。
        // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
        // leaveMenu：调用leaveMenu操作。
        if (event.key === "Escape") { event.preventDefault(); leaveMenu(); }
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        return;
      }
      // sideways：sideways；此处为 按 event.key === "ArrowLeft" 选择候选值。
      const sideways = event.key === "ArrowLeft" ? -1 : event.key === "ArrowRight" ? 1 : 0;
      // Left and right pan a picture larger than the window; one that fits has nowhere to go but its neighbours,
      // and those stay reachable past a picture that is still loading or failed to.
      // 按条件 sideways && pictures.length > 1 && !stage.classList.contains("pannable") 选择处理路径；不满足时继续后续分支。
      // show：调用显示操作。
      // 按条件 !loaded 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      // 按条件 ["+", "="].includes(event.key) 选择处理路径；不满足时继续后续分支。
      // zoom：调用zoom操作。
      // 按条件 event.key === "-" 选择处理路径；不满足时继续后续分支。
      // 按条件 event.key === "0" 选择处理路径；不满足时继续后续分支。
      // 更新 fitted；采用 true。
      // 更新 x；采用 y = 0。
      // paint：调用paint操作。
      // 按条件 event.key === "1" 选择处理路径；不满足时继续后续分支。
      // 按条件 event.key.startsWith("Arrow") && stage.classList.contains("pannable") 选择处理路径；不满足时继续后续分支。
      if (sideways && pictures.length > 1 && !stage.classList.contains("pannable")) show(at + sideways);
      else if (!loaded) return;
      else if (["+", "="].includes(event.key)) zoom(scale * 1.25);
      else if (event.key === "-") zoom(scale / 1.25);
      else if (event.key === "0") { fitted = true; x = y = 0; paint(); }
      else if (event.key === "1") zoom(1);
      else if (event.key.startsWith("Arrow") && stage.classList.contains("pannable")) {
        // 更新 x；采用 按 event.key === "ArrowLeft" 选择候选值。
        x += event.key === "ArrowLeft" ? 40 : event.key === "ArrowRight" ? -40 : 0;
        // 更新 y；采用 按 event.key === "ArrowUp" 选择候选值。
        y += event.key === "ArrowUp" ? 40 : event.key === "ArrowDown" ? -40 : 0;
        // paint：调用paint操作。
        paint();
      } else return;
      // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
      event.preventDefault(); event.stopPropagation();
    };
    // resize：resize；此处为 创建 ResizeObserver 实例。
    const resize = new ResizeObserver(paint);
    // resize.observe：调用通知观察器操作。
    resize.observe(stage);
    // 更新 cleanup；采用 可重复调用的函数，函数体在调用时才执行。
    // 回调：在调用或事件触发时处理下方逻辑。
    // resize.disconnect：调用disconnect操作。
    // pointers.clear：清空已处理状态。
    cleanup = () => {
      // 更新 alive；采用 false。
      alive = false; resize.disconnect(); pointers.clear();
      // 按条件 box.querySelector(".picture-menu") 选择处理路径；不满足时继续后续分支。
      // closeMenus：调用关闭Menus操作。
      if (box.querySelector(".picture-menu")) closeMenus();
    };
    // show：调用显示操作。
    show(at);
  }, "picture").finally(() => cleanup());
}

// bind回复图片：在调用或事件触发时处理下方逻辑。 参数：node＝当前 DOM 节点。
function bindReplyImages(node) {
  // 逐项遍历 node.querySelectorAll("img.md-img:not([src])")；读取成员值。
  // img：img；此处为 undefined（没有显式提供值）。
  for (const img of node.querySelectorAll("img.md-img:not([src])")) {
    // 按条件 !view.session 选择处理路径；不满足时继续后续分支。
    // img.replaceWith：调用替换附带操作。
    // 跳过本次剩余处理，进入下一次循环。
    if (!view.session) { img.replaceWith(img.alt || img.dataset.path); continue; }
    // 更新 img.loading；采用 文本 "lazy"。
    img.loading = "lazy";
    // 更新 img.title；采用 img.dataset.path。
    img.title = img.dataset.path;
    // 更新 img.tabIndex；采用 0。
    img.tabIndex = 0;
    // img.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    img.setAttribute("role", "button");
    // img.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    img.setAttribute("aria-label", `Preview ${img.alt || baseName(img.dataset.path)}`);
    // img.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
    img.addEventListener("keydown", (event) => {
      // 按条件 event.key === "Enter" || event.key === " " 选择处理路径；不满足时继续后续分支。
      // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
      // img.click：调用click操作。
      if (event.key === "Enter" || event.key === " ") { event.preventDefault(); img.click(); }
    });
    // img.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    img.addEventListener("error", () => {
      // fallback：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const fallback = el("code", "md-img-error", img.dataset.path);
      // 更新 fallback.dataset.path；采用 img.dataset.path。
      fallback.dataset.path = img.dataset.path;
      // 更新 fallback.dataset.alt；采用 img.alt。
      fallback.dataset.alt = img.alt;
      // img.replaceWith：调用替换附带操作。
      img.replaceWith(fallback);
    }, { once: true });
    // 更新 img.src；采用 调用 authURL 的结果。
    img.src = authURL(`/api/sessions/${view.session}/file?path=${encodeURIComponent(img.dataset.path)}`);
  }
}

// 填充Say：在调用或事件触发时处理下方逻辑。 参数：node＝当前 DOM 节点；text＝当前文本。
function fillSay(node, text) {
  // renderMarkdown：调用渲染Markdown操作。
  renderMarkdown(node, text);
  // 更新 node.dataset.raw；采用 text。
  node.dataset.raw = text;
  node.querySelector(":scope > .copy-all")?.remove();
  // button：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const button = el("button", "copy-all act");
  // 更新 button.type；采用 文本 "button"。
  button.type = "button";
  // 更新 button.title；采用 文本 "Copy reply"。
  button.title = "Copy reply";
  // button.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  button.setAttribute("aria-label", "Copy reply");
  // button.append：把子节点加入当前容器。
  button.append(icon("copy"));
  // button.addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。
  button.addEventListener("click", () => copy(text, "reply copied", button));
  // node.prepend：调用prepend操作。
  node.prepend(button);
  // 返回 node，本次函数调用到此结束。
  return node;
}
// sayNode：sayNode；此处为 可重复调用的函数，函数体在调用时才执行。
// sayNode：在调用或事件触发时处理下方逻辑。 参数：text＝当前文本；cls＝当前类，供类方法创建或访问同类对象。
const sayNode = (text, cls = "say") => fillSay(el("div", cls), text);

// 时钟时间：在调用或事件触发时处理下方逻辑。 参数：ms＝ms。
function clockTime(ms) {
  // d：当前目录或记录；此处为 创建 Date 实例。
  const d = new Date(ms);
  // options：选项集合；此处为 按字段组织的对象。
  const options = { hour: "2-digit", minute: "2-digit" };
  // 返回 按 d.toDateString() === new Date().toDateString() 选择候选值，本次函数调用到此结束。
  return d.toDateString() === new Date().toDateString() ? d.toLocaleTimeString([], options)
    : d.toLocaleString([], { month: "short", day: "numeric", ...options });
}

// Under a turn's answer: copy it, branch the conversation from here into a new chat, and when the turn ended.
// 回答Foot：在调用或事件触发时处理下方逻辑。 参数：node＝当前 DOM 节点；n＝数量或长度；ended＝结束状态。
function answerFoot(node, n, ended) {
  // node.classList.add：把成员加入去重集合。
  node.classList.add("final");
  // foot：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const foot = el("div", "foot");
  // button：button；此处为 可重复调用的函数，函数体在调用时才执行。
  // button：在调用或事件触发时处理下方逻辑。 参数：name＝当前名称；title＝界面标题；act＝act。
  const button = (name, title, act) => {
    // b：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const b = el("button", "act");
    // 更新 b.type；采用 文本 "button"。
    b.type = "button";
    // 更新 b.title；采用 title。
    b.title = title;
    // b.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    b.setAttribute("aria-label", title);
    // b.append：把子节点加入当前容器。
    b.append(icon(name));
    // b.addEventListener：注册事件处理器，事件发生时才运行回调。
    b.addEventListener("click", act);
    // foot.append：把子节点加入当前容器。
    foot.append(b);
  };
  // button：调用button操作。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：e＝当前事件或异常。
  button("copy", "Copy", (e) => copy(node.dataset.raw || "", "reply copied", e.currentTarget));
  // 按条件 Number.isInteger(n) && n >= 0 选择处理路径；不满足时继续后续分支。
  // button：调用button操作。
  // 回调：在调用或事件触发时处理下方逻辑。
  if (Number.isInteger(n) && n >= 0) button("branch", "Branch in new chat", () => branch(n));
  // 按条件 ended > 0 选择处理路径；不满足时继续后续分支。
  if (ended > 0) {
    // time：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const time = el("time", "", clockTime(ended));
    // 更新 time.dateTime；采用 调用 new Date(ended).toISOString 的结果。
    time.dateTime = new Date(ended).toISOString();
    // 更新 time.title；采用 调用 new Date(ended).toLocaleString 的结果。
    time.title = new Date(ended).toLocaleString();
    // foot.append：把子节点加入当前容器。
    foot.append(time);
  }
  // node.append：把子节点加入当前容器。
  node.append(foot);
}

// 上下文行：在调用或事件触发时处理下方逻辑。 参数：what＝处理内容；note＝补充说明；cls＝当前类，供类方法创建或访问同类对象。
function contextLine(what, note, cls = "") {
  // live：存活状态；此处为 cls === "live"。
  const live = cls === "live";
  // line：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const line = el("div", `ctx ${cls}`);
  // words：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const words = el("span", "what");
  // words.append：把子节点加入当前容器。
  words.append(el("span", live ? "shimmer" : "", what));
  // 按条件 note 选择处理路径；不满足时继续后续分支。
  // words.append：把子节点加入当前容器。
  if (note) words.append(el("span", "n", note));
  // line.append：把子节点加入当前容器。
  line.append(words);
  // 返回 line，本次函数调用到此结束。
  return line;
}

// Whether the model works on this session: here, or in another Freehand process (the terminal, another window).
// atWork：位置后台任务；此处为 可重复调用的函数，函数体在调用时才执行。
// 位置后台任务：在调用或事件触发时处理下方逻辑。 参数：state＝当前状态。
const atWork = (state) => Boolean(state && (state.busy || state.elsewhere));

// FOLDS_LIVE：FOLDS存活状态；此处为 创建 Set 实例。
const FOLDS_LIVE = new Set(["model_call", "tool_start", "tool_end", "context_edit"]);

// CALL_THROUGH：调用THROUGH；此处为 创建 Set 实例。
const CALL_THROUGH = new Set(["reasoning", "text", "tool_start", "assistant", "context_edit", "turn_end", "interrupt",
  "retry_end", "transport_fallback"]);

// 显示：在调用或事件触发时处理下方逻辑。 参数：ev＝当前事件。
function show(ev) {
  // 按条件 ev.type === "user" 选择处理路径；不满足时继续后续分支。
  if (ev.type === "user") {
    // History and a live echo can name the same message; identical text in another turn is still a new one.
    // key：查找键；此处为 按 !ev.queued && Number.isSafeInteger(ev.n) 选择候选值。
    const key = !ev.queued && Number.isSafeInteger(ev.n) ? `turn:${ev.n}`
      : Number.isSafeInteger(ev.seq) ? `event:${ev.seq}` : null;
    // 按条件 key !== null 选择处理路径；不满足时继续后续分支。
    if (key !== null) {
      // 按条件 view.userMessages.has(key) 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (view.userMessages.has(key)) return;
      // view.userMessages.add：把成员加入去重集合。
      view.userMessages.add(key);
    }
  }
  // 按条件 !view.replaying && !nearBottom() && (ev.delta || ev.text || ev.type.startsWith("too 选择处理路径；不满足时继续后续分支。
  if (!view.replaying && !nearBottom() && (ev.delta || ev.text || ev.type.startsWith("tool_"))
      && ["text", "assistant", "user", "tool_start", "tool_end", "tool_output", "reasoning"].includes(ev.type)) {
    // 更新 view.unseenContent；采用 true。
    view.unseenContent = true;
    // syncLatest：调用syncLatest操作。
    syncLatest();
  }
  // 按条件 view.retry && CALL_THROUGH.has(ev.type) 选择处理路径；不满足时继续后续分支。
  // 更新 view.retry；采用 null。
  // drawRetry：调用绘制重试操作。
  if (view.retry && CALL_THROUGH.has(ev.type)) { view.retry = null; drawRetry(); }
  // showEvent：调用显示事件操作。
  showEvent(ev);
  // busy：busy；此处为 调用 atWork 的结果。
  const busy = atWork(view.state);
  // 按条件 (ev.type === "user" || ev.type === "model_call") && (busy || ev.type === "model_cal 选择处理路径；不满足时继续后续分支。
  // ensureLive：调用确保存活状态操作。
  if ((ev.type === "user" || ev.type === "model_call") && (busy || ev.type === "model_call")) ensureLive();
  // 按条件 FOLDS_LIVE.has(ev.type) && busy 选择处理路径；不满足时继续后续分支。
  // foldLive：调用fold存活状态操作。
  if (FOLDS_LIVE.has(ev.type) && busy) foldLive();
}

// 显示事件：在调用或事件触发时处理下方逻辑。 参数：ev＝当前事件。
function showEvent(ev) {
  // 按条件 view.editing && !["tool_output", "tool_end", "context_edit"].includes(ev.type) 选择处理路径；不满足时继续后续分支。
  if (view.editing && !["tool_output", "tool_end", "context_edit"].includes(ev.type)) {
    // view.editing.remove：调用移除操作。
    view.editing.remove();                            // the command did not edit the context after all
    // 更新 view.editing；采用 null。
    view.editing = null;
  }
  // before：变更前的状态；此处为 view.clock。
  const before = view.clock;                        // when the turn before a message from the person ended
  // when this happened: now, or, for a session read back from its journal, when the journal says
  // 按条件 ev.at 选择处理路径；不满足时继续后续分支。
  // 更新 view.clock；采用 ev.at * 1000。
  // 按条件 !view.replaying 选择处理路径；不满足时继续后续分支。
  // 更新 view.clock；采用 调用 Date.now 的结果。
  if (ev.at) view.clock = ev.at * 1000; else if (!view.replaying) view.clock = Date.now();
  // 根据 ev.type 分派不同协议标记或操作类型。
  switch (ev.type) {
    case "deleted":                                   // in another tab or window
      // 按条件 view.deleting === view.session 选择处理路径；不满足时继续后续分支。
      // 结束当前循环或 switch 分支。
      if (view.deleting === view.session) break;
      // toast：调用toast操作。
      toast("this session was deleted (moved to Freehand's trash folder)");
      // clearSession：调用清空会话操作。
      clearSession();
      // loadOverview().catch：调用catch操作。
      // 回调：在调用或事件触发时处理下方逻辑。
      loadOverview().catch(() => {});
      // 结束当前循环或 switch 分支。
      break;
    case "suggestion":
      // 按条件 !view.replaying 选择处理路径；不满足时继续后续分支。
      if (!view.replaying) window.freehandSuggestions?.display(ev);
      // 结束当前循环或 switch 分支。
      break;
    case "hello":
    case "idle":
      // setState：调用设置状态操作。
      setState(ev.state);
      // 按条件 !ev.state?.retry 选择处理路径；不满足时继续后续分支。
      // 更新 view.retry；采用 null。
      // drawRetry：调用绘制重试操作。
      if (!ev.state?.retry) { view.retry = null; drawRetry(); }
      // 按条件 ev.state?.retry && atWork(ev.state) 选择处理路径；不满足时继续后续分支。
      // retryState：调用重试状态操作。
      if (ev.state?.retry && atWork(ev.state)) retryState(ev.state.retry);
      // 按条件 ev.state?.transport_notice && atWork(ev.state) 选择处理路径；不满足时继续后续分支。
      // transportNotice：调用transportNotice操作。
      if (ev.state?.transport_notice && atWork(ev.state)) transportNotice(ev.state.transport_notice);
      // 按条件 ev.type === "idle" 选择处理路径；不满足时继续后续分支。
      // loadOverview().catch：调用catch操作。
      // 回调：在调用或事件触发时处理下方逻辑。
      // refreshChanged：调用刷新已变更操作。
      if (ev.type === "idle") { loadOverview().catch(() => {}); refreshChanged(); }
      // 按条件 ev.problem 选择处理路径；不满足时继续后续分支。
      // notice：调用notice操作。
      if (ev.problem) notice(ev.problem);           // a model chosen mid-turn that could not be set
      // 结束当前循环或 switch 分支。
      break;
    case "user":
      // 按条件 !view.replaying 选择处理路径；不满足时继续后续分支。
      if (!view.replaying) log.querySelector(".welcome")?.remove();
      // closeBlocks：调用关闭内容块操作。
      closeBlocks();
      // endGroup：调用结束分组操作。
      endGroup();
      // 按条件 !view.replaying 选择处理路径；不满足时继续后续分支。
      // removeWaiting：调用移除Waiting操作。
      if (!view.replaying) removeWaiting(ev);
      // 按条件 view.sentPics && !ev.queued && !ev.pics 选择处理路径；不满足时继续后续分支。
      // 更新 ev；采用 按字段组织的对象。
      // 更新 view.sentPics；采用 null。
      if (view.sentPics && !ev.queued && !ev.pics) { ev = { ...ev, pics: view.sentPics }; view.sentPics = null; }
      // 按条件 !ev.queued 选择处理路径；不满足时继续后续分支。
      if (!ev.queued) {
        // foldTurn：调用fold轮次操作。
        foldTurn(before);
        // 更新 view.workDescription；采用 文本 ""。
        view.workDescription = "";
      }
      // 按条件 !ev.queued && !view.replaying && view.state && !view.state.busy 选择处理路径；不满足时继续后续分支。
      if (!ev.queued && !view.replaying && view.state && !view.state.busy) {   // sent from another tab
        // 更新 view.turnStart；采用 调用 Date.now 的结果。
        view.turnStart = Date.now();
        // setState：调用设置状态操作。
        setState({ ...view.state, busy: true, stopping: false });
      }
      // 按条件 !ev.queued 选择处理路径；不满足时继续后续分支。
      if (!ev.queued) {                               // the one "Try again" sends, and only the newest failure has it
        // 更新 view.asked；采用 按字段组织的对象。
        view.asked = { n: ev.n, text: ev.text };
        // (view.replayRoot || log).querySelectorAll(".again").forEach：调用用于Each操作。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：b＝第二个操作数或当前对象。
        (view.replayRoot || log).querySelectorAll(".again").forEach((b) => b.remove());
        // 按条件 !view.replaying 选择处理路径；不满足时继续后续分支。
        // setChanges：调用设置变更操作。
        if (!view.replaying) setChanges(null);        // a new message: nothing has changed since it yet
      }
      // view.sent.push：按顺序保存新项。
      view.sent.push(ev.text);
      // mine：本方内容；此处为 调用 add 的结果。
      const mine = add(userNode(ev));
      // 更新 mine.dataset.at；采用 view.clock。
      mine.dataset.at = view.clock;
      // 按条件 !view.replaying 选择处理路径；不满足时继续后续分支。
      if (!view.replaying) {                          // just sent: it settles into place; history is simply there
        // mine.classList.add：把成员加入去重集合。
        mine.classList.add("fresh");
        // setTimeout：调用设置超时操作。
        // 回调：在调用或事件触发时处理下方逻辑。
        setTimeout(() => mine.classList.remove("fresh"), 400);
      }
      // 按条件 view.state && !view.state.title && !$("title").isContentEditable 选择处理路径；不满足时继续后续分支。
      if (view.state && !view.state.title && !$("title").isContentEditable) {
        // 更新 $("title").textContent；采用 调用 clipTitle 的结果。
        $("title").textContent = clipTitle(ev.text);
      }
      // toBottom：调用转为Bottom操作。
      toBottom();
      // 结束当前循环或 switch 分支。
      break;
    case "returned": {
      // 按条件 view.replaying 选择处理路径；不满足时继续后续分支。
      // 结束当前循环或 switch 分支。
      if (view.replaying) break;
      // restoreUserMessage：调用恢复用户消息操作。
      restoreUserMessage(ev.texts.join("\n\n"));
      // view.images.push：按顺序保存新项。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：image＝当前图片。
      view.images.push(...(ev.images || []).map((image) => ({
        ...image, url: image.url || `data:image/png;base64,${image.data}`,
      })));
      // drawThumbs：调用绘制Thumbs操作。
      drawThumbs();
      // 逐项遍历 ev.texts；读取成员值。
      // text：当前文本；此处为 undefined（没有显式提供值）。
      for (const text of ev.texts) {
        // i：当前遍历位置；此处为 调用 view.waiting.findIndex 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
        const i = view.waiting.findIndex((n) => n.dataset.text === text);
        // 按条件 i !== -1 选择处理路径；不满足时继续后续分支。
        // view.waiting.splice(i, 1)[0].remove：调用移除操作。
        if (i !== -1) view.waiting.splice(i, 1)[0].remove();
      }
      // syncOutbox：调用syncOutbox操作。
      syncOutbox();
      // notice：调用notice操作。
      notice("Queued messages were not sent; they are back in the input.");
      // 结束当前循环或 switch 分支。
      break;
    }
    case "queue_changed":
      // 按条件 !view.replaying 选择处理路径；不满足时继续后续分支。
      // setState：调用设置状态操作。
      if (!view.replaying) setState(ev.state);
      // 结束当前循环或 switch 分支。
      break;
    case "unqueued":
      // 按条件 ev.state 选择处理路径；不满足时继续后续分支。
      // setState：调用设置状态操作。
      // removeWaiting：调用移除Waiting操作。
      if (ev.state) setState(ev.state); else removeWaiting(ev);
      // 结束当前循环或 switch 分支。
      break;
    case "shared":
      // closeBlocks：调用关闭内容块操作。
      closeBlocks();
      // endGroup：调用结束分组操作。
      endGroup();
      // add：把成员加入去重集合。
      add(el("div", "note", "Shared with the model: " + (ev.text.split("\n")[1] || ev.text.split("\n")[0])));
      // 结束当前循环或 switch 分支。
      break;
    case "title":                                     // named after its first exchange
      // 按条件 document.activeElement !== $("title") 选择处理路径；不满足时继续后续分支。
      // setState：调用设置状态操作。
      if (document.activeElement !== $("title")) setState({ ...view.state, title: ev.title });
      // loadOverview().catch：调用catch操作。
      // 回调：在调用或事件触发时处理下方逻辑。
      loadOverview().catch(() => {});
      // 结束当前循环或 switch 分支。
      break;
    case "shell_start":
      // 按条件 view.replaying 选择处理路径；不满足时继续后续分支。
      // 结束当前循环或 switch 分支。
      if (view.replaying) break;
      // 更新 view.shelling；采用 ev.command。
      view.shelling = ev.command;
      // notice：调用notice操作。
      notice(`Running ${ev.command.split("\n")[0].slice(0, 80)} in your shell · Esc stops it`);
      // 结束当前循环或 switch 分支。
      break;
    case "shell": {
      // 按条件 view.shelling 选择处理路径；不满足时继续后续分支。
      // 更新 view.shelling；采用 null。
      // notice：调用notice操作。
      if (view.shelling) { view.shelling = null; notice(""); }
      // closeBlocks：调用关闭内容块操作。
      closeBlocks();
      // tool：工具；此处为 调用 addTool 的结果。
      const tool = addTool("bash", { command: ev.command });
      // tool.box.classList.add：把成员加入去重集合。
      tool.box.classList.add("shell");
      // endTool：调用结束工具操作。
      endTool(tool, { ok: ev.rc === 0, status: ev.rc === 0 ? "you ran this" : `you ran this · exit ${ev.rc}`,
                      output: ev.output });
      // 更新 tool.box.open；采用 true。
      tool.box.open = true;
      // tool.box.append：把子节点加入当前容器。
      tool.box.append(el("div", "shared", ev.shared ? "The model sees this with your next message"
        : "Not shared with the model"));
      // view.group.classList.add：把成员加入去重集合。
      view.group.classList.add("mine");               // the person's own command: no summary line over it
      // endGroup：调用结束分组操作。
      endGroup();
      // toBottom：调用转为Bottom操作。
      toBottom();
      // 结束当前循环或 switch 分支。
      break;
    }
    case "model_call":
      // 更新 view.callNodes；采用 创建 Set 实例。
      view.callNodes = new Set();
      // 更新 view.retry；采用 null。
      view.retry = null;
      // drawRetry：调用绘制重试操作。
      drawRetry();
      // the message is on disk by now (the request is being made), so the sidebar can list and order it
      // 按条件 view.relist 选择处理路径；不满足时继续后续分支。
      // 更新 view.relist；采用 false。
      // loadOverview().catch：调用catch操作。
      // 回调：在调用或事件触发时处理下方逻辑。
      if (view.relist) { view.relist = false; loadOverview().catch(() => {}); }
      // closeBlocks：调用关闭内容块操作。
      closeBlocks();
      // working：调用working操作。
      working("thinking");
      // 结束当前循环或 switch 分支。
      break;
    case "text":
      // 按条件 !view.text 选择处理路径；不满足时继续后续分支。
      if (!view.text) {
        // endGroup：调用结束分组操作。
        endGroup();
        // node：当前 DOM 节点；此处为 调用 add 的结果。
        const node = add(el("div", "say"));
        // 更新 view.text；采用 调用 paced 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：raw＝尚未解析或规范化的原始输入。
        // 回调：在调用或事件触发时处理下方逻辑。
        view.text = paced(node, (raw) => renderMarkdown(node, raw), () => fillSay(node, node.dataset.raw));
        view.callNodes?.add(node);
        // 按条件 !view.replaying 选择处理路径；不满足时继续后续分支。
        // freshly：调用freshly操作。
        if (!view.replaying) freshly(node);           // it comes in softly, then grows as it is written
      }
      // feed：调用feed操作。
      feed(view.text, ev.delta);
      // working：调用working操作。
      working("writing");
      // 结束当前循环或 switch 分支。
      break;
    case "assistant":
      // closeBlocks：调用关闭内容块操作。
      closeBlocks();
      // endGroup：调用结束分组操作。
      endGroup();
      // add：把成员加入去重集合。
      add(sayNode(ev.text, ev.cut ? "say cut" : "say"));
      // 结束当前循环或 switch 分支。
      break;
    case "reasoning":
    case "thought":
      // Work is described by tool titles; keep reasoning in session data, not in the conversation UI.
      // 结束当前循环或 switch 分支。
      break;
    case "block_end":
      // Providers can split one reply across text items, even inside a Markdown fence.
      // Finish the pacing, but let the next text item resume the same Markdown source and node.
      // 按条件 view.text 选择处理路径；不满足时继续后续分支。
      if (view.text) {
        // 更新 view.text.node.dataset.raw；采用 view.text.raw。
        view.text.node.dataset.raw = view.text.raw;
        // closePaced：调用关闭Paced操作。
        closePaced(view.text);
      }
      // 结束当前循环或 switch 分支。
      break;
    case "tool_start":
      // 更新 view.callNodes；采用 创建 Set 实例。
      view.callNodes = new Set();
      // closeBlocks：调用关闭内容块操作。
      closeBlocks();
      // 更新 view.tool；采用 调用 addTool 的结果。
      view.tool = addTool(ev.name, ev.args);
      // Fast commands finish before the next status tick; keep their purpose through the following model call.
      // 更新 view.workDescription；采用 toolDescription(ev.args) || view.workDescription。
      view.workDescription = toolDescription(ev.args) || view.workDescription;
      // working：调用working操作。
      working(toolDescription(ev.args) || "working");
      // The model edits its context with a command like any other, and the edit is only known once the command
      // has ended. A command that names the transcript is the best sign of one under way; if it was only a look,
      // the line goes away again.
      // 按条件 /transcript\.json/.test(view.tool.command) 选择处理路径；不满足时继续后续分支。
      if (/transcript\.json/.test(view.tool.command)) {
        // endGroup：调用结束分组操作。
        endGroup();
        // 更新 view.editing；采用 调用 add 的结果。
        view.editing = add(contextLine("The model is editing its context", "", "live"));
      }
      // 结束当前循环或 switch 分支。
      break;
    case "tool_output":
      // 按条件 view.tool 选择处理路径；不满足时继续后续分支。
      if (view.tool) {
        // output：输出内容；此处为 view.tool.output。
        const output = view.tool.output;
        // follow：follow；此处为 output.scrollHeight - output.clientHeight - output.scrollTop < 24。
        const follow = output.scrollHeight - output.clientHeight - output.scrollTop < 24;
        // 更新 view.tool.live；采用 调用 (view.tool.live + ev.delta).slice 的结果。
        view.tool.live = (view.tool.live + ev.delta).slice(-6000);
        // 更新 output.textContent；采用 view.tool.live。
        output.textContent = view.tool.live;
        // 按条件 follow 选择处理路径；不满足时继续后续分支。
        // 更新 output.scrollTop；采用 output.scrollHeight。
        if (follow) output.scrollTop = output.scrollHeight;
      }
      // 结束当前循环或 switch 分支。
      break;
    case "tool_end":
      // 按条件 view.tool 选择处理路径；不满足时继续后续分支。
      // endTool：调用结束工具操作。
      if (view.tool) endTool(view.tool, ev);
      // 更新 view.tool；采用 null。
      view.tool = null;
      // working：调用working操作。
      working("thinking");
      // 按条件 !view.replaying 选择处理路径；不满足时继续后续分支。
      // refreshChangedSoon：调用刷新已变更Soon操作。
      if (!view.replaying) refreshChangedSoon();      // workspace overview follows files changed by commands
      // 结束当前循环或 switch 分支。
      break;
    case "tool":
      // closeBlocks：调用关闭内容块操作。
      closeBlocks();
      // 更新 view.workDescription；采用 toolDescription(ev.args) || view.workDescription。
      view.workDescription = toolDescription(ev.args) || view.workDescription;
      // endTool：调用结束工具操作。
      endTool(addTool(ev.name, ev.args), ev);
      // 结束当前循环或 switch 分支。
      break;
    case "compaction_start":
      // closeBlocks：调用关闭内容块操作。
      closeBlocks();
      // add：把成员加入去重集合。
      add(el("div", "note", "Compacting context…"));
      // 结束当前循环或 switch 分支。
      break;
    case "compaction":
      // closeBlocks：调用关闭内容块操作。
      closeBlocks();
      // endGroup：调用结束分组操作。
      endGroup();
      // add：把成员加入去重集合。
      add(el("div", "note", ev.note));
      // 按条件 ev.state 选择处理路径；不满足时继续后续分支。
      // setState：调用设置状态操作。
      if (ev.state) setState(ev.state);
      // 结束当前循环或 switch 分支。
      break;
    case "context_edit": {
      // closeBlocks：调用关闭内容块操作。
      closeBlocks();
      // endGroup：调用结束分组操作。
      endGroup();
      // 按条件 ev.viewed 选择处理路径；不满足时继续后续分支。
      if (ev.viewed) {
        // add：把成员加入去重集合。
        add(el("div", "note viewed", `The model looked at ${ev.note}`));
      } else {
        // line：当前一行文本；此处为 按 ev.you 选择候选值。
        const line = ev.you ? contextLine("You edited the context", ev.note)
          : contextLine("The model edited its context", ev.note, "own");
        // 按条件 view.editing 选择处理路径；不满足时继续后续分支。
        // add：把成员加入去重集合。
        if (view.editing) {                           // in its place, and in its place in the order of things
          // 更新 line.dataset.seq；采用 view.editing.dataset.seq。
          line.dataset.seq = view.editing.dataset.seq;
          // view.editing.replaceWith：调用替换附带操作。
          view.editing.replaceWith(line);
        } else add(line);
      }
      // 按条件 view.editing 选择处理路径；不满足时继续后续分支。
      // view.editing.remove：调用移除操作。
      if (view.editing) view.editing.remove();
      // 更新 view.editing；采用 null。
      view.editing = null;
      // 按条件 ev.state 选择处理路径；不满足时继续后续分支。
      // setState：调用设置状态操作。
      if (ev.state) setState(ev.state);
      // 结束当前循环或 switch 分支。
      break;
    }
    case "finish":
      // closeBlocks：调用关闭内容块操作。
      closeBlocks();
      // endGroup：调用结束分组操作。
      endGroup();
      // 按条件 ev.summary.trim() 选择处理路径；不满足时继续后续分支。
      // add：把成员加入去重集合。
      if (ev.summary.trim()) add(sayNode(ev.summary, "say finish"));
      // 结束当前循环或 switch 分支。
      break;
    case "changes":
      // closeBlocks：调用关闭内容块操作。
      closeBlocks();
      // endGroup：调用结束分组操作。
      endGroup();
      // add(el("div", "note")).append：把子节点加入当前容器。
      add(el("div", "note")).append(filesChip(ev));
      // 按条件 !view.replaying 选择处理路径；不满足时继续后续分支。
      // refreshChanged：调用刷新已变更操作。
      if (!view.replaying) refreshChanged();
      // 结束当前循环或 switch 分支。
      break;
    case "external": {                                // another Freehand process works on this session
      // 按条件 view.replaying 选择处理路径；不满足时继续后续分支。
      // 结束当前循环或 switch 分支。
      if (view.replaying) break;
      // top：top；此处为 log.scrollTop。 stick：stick；此处为 调用 nearBottom 的结果。
      const top = log.scrollTop, stick = nearBottom();
      // drawHistory：调用绘制历史操作。
      drawHistory(ev.history, atWork(ev.state));
      // setState：调用设置状态操作。
      setState(ev.state);
      // 按条件 !stick 选择处理路径；不满足时继续后续分支。
      // 更新 view.stuck；采用 false。
      // 更新 log.scrollTop；采用 top。
      // syncLatest：调用syncLatest操作。
      if (!stick) { view.stuck = false; log.scrollTop = top; syncLatest(); }   // where the person was reading
      // "send it once that turn is done": it is done, and the note would stay to say otherwise
      // 按条件 !ev.state.elsewhere && $("notice").textContent.includes("another Freehand window or 选择处理路径；不满足时继续后续分支。
      // notice：调用notice操作。
      if (!ev.state.elsewhere && $("notice").textContent.includes("another Freehand window or terminal")) notice("");
      // refreshChanged：调用刷新已变更操作。
      refreshChanged();
      // loadOverview().catch：调用catch操作。
      // 回调：在调用或事件触发时处理下方逻辑。
      loadOverview().catch(() => {});
      // 按条件 ev.done 选择处理路径；不满足时继续后续分支。
      if (ev.done) {
        // announce：调用announce操作。
        announce("The model is done.");
        // ended：调用结束状态操作。
        ended(view.session, view.state && view.state.title, "The model is done.");
      }
      // 结束当前循环或 switch 分支。
      break;
    }
    case "flags":                                     // pinned or archived in another tab
      // setState：调用设置状态操作。
      setState(ev.state);
      // 结束当前循环或 switch 分支。
      break;
    case "interrupt":
      // closeBlocks：调用关闭内容块操作。
      closeBlocks();
      // endGroup：调用结束分组操作。
      endGroup();
      // add：把成员加入去重集合。
      add(el("div", "receipt", "Stopped"));
      // 结束当前循环或 switch 分支。
      break;
    case "stopping":
      // setStopping：调用设置Stopping操作。
      setStopping(true);
      // 结束当前循环或 switch 分支。
      break;
    case "retry":
      // rollbackCall：调用rollback调用操作。
      rollbackCall();
      // retryState：调用重试状态操作。
      retryState(ev);
      // working：调用working操作。
      working("thinking");
      // 结束当前循环或 switch 分支。
      break;
    case "retry_end":
      // 结束当前循环或 switch 分支。
      break;
    case "transport_fallback":
      // rollbackCall：调用rollback调用操作。
      rollbackCall();
      // transportNotice：调用transportNotice操作。
      transportNotice(ev);
      // working：调用working操作。
      working("thinking");
      // 结束当前循环或 switch 分支。
      break;
    case "turn_end": {
      // 按条件 ev.state && !view.replaying 选择处理路径；不满足时继续后续分支。
      // setState：调用设置状态操作。
      if (ev.state && !view.replaying) setState(ev.state);
      // 按条件 ["error", "stopped_usage_limit", "stopped_refusal", "context_full"].includes(ev.sta 选择处理路径；不满足时继续后续分支。
      // rollbackCall：调用rollback调用操作。
      if (["error", "stopped_usage_limit", "stopped_refusal", "context_full"].includes(ev.status)) rollbackCall();
      // 更新 view.callNodes；采用 创建 Set 实例。
      view.callNodes = new Set();
      // cut：截断或切分位置；此处为 按 ev.status === "interrupted" && view.text && !view.replaying 选择候选值。
      const cut = ev.status === "interrupted" && view.text && !view.replaying ? view.text.node : null;
      // closeBlocks：调用关闭内容块操作。
      closeBlocks(Boolean(cut));                      // stopped: what it had is there at once, not still flowing
      // 按条件 cut 选择处理路径；不满足时继续后续分支。
      if (cut) {                                      // what it had written stays in the conversation, for it too
        // cut.classList.add：把成员加入去重集合。
        cut.classList.add("cut");
        // cut.after：调用之后操作。
        cut.after(el("div", "note", ev.kept ? "Stopped mid-reply: the model has what it wrote so far."
          : "Stopped mid-reply: the model does not keep this part, and it is gone on a reload."));
      }
      // 按条件 view.tool 选择处理路径；不满足时继续后续分支。
      // endTool：调用结束工具操作。
      // 更新 view.tool；采用 null。
      if (view.tool) { endTool(view.tool, { ok: false, status: "stopped", output: view.tool.live }); view.tool = null; }
      // endGroup：调用结束分组操作。
      endGroup();
      // good：good；此处为 ev.status === "replied" || ev.status === "done"。
      const good = ev.status === "replied" || ev.status === "done";
      // 按条件 !view.replaying && !Array.isArray(view.state?.queued_messages) 选择处理路径；不满足时继续后续分支。
      if (!view.replaying && !Array.isArray(view.state?.queued_messages)) {
        // 更新 view.waiting；采用 调用 view.waiting.filter 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：note＝补充说明。
        view.waiting = view.waiting.filter((note) => {
          // 按条件 good && note.dataset.mode === "queue" 选择处理路径；不满足时继续后续分支。
          // 返回 true，本次函数调用到此结束。
          if (good && note.dataset.mode === "queue") return true;
          // note.remove：调用移除操作。
          note.remove();
          // 返回 false，本次函数调用到此结束。
          return false;
        });
      }
      // 按条件 !view.replaying 选择处理路径；不满足时继续后续分支。
      // syncOutbox：调用syncOutbox操作。
      if (!view.replaying) syncOutbox();
      // settle：调用settle操作。
      settle(foldTurn);
      // 更新 view.workDescription；采用 文本 ""。
      view.workDescription = "";
      // text：当前文本；此处为 按 good 选择候选值。
      const text = good ? "" : ev.summary || ENDINGS[ev.status] || "The turn failed.";
      // 按条件 text 选择处理路径；不满足时继续后续分支。
      if (text) {
        // receipt：receipt；此处为 调用 add 的结果。
        const receipt = add(withLinks(el("div", "receipt " + (ev.status === "interrupted" ? "" : "err")), text));
        // 按条件 ev.status === "error" && view.asked 选择处理路径；不满足时继续后续分支。
        if (ev.status === "error" && view.asked) {      // as ChatGPT has it: the same message once more
          // again：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
          const again = el("button", "link again", "Try again");
          // 更新 again.type；采用 文本 "button"。
          again.type = "button";
          // 更新 again.title；采用 文本 "Rewind the conversation to before your last 。
          again.title = "Rewind the conversation to before your last message and send it again";
          // n：数量或长度；此处为 view.asked。 asked：用户请求；此处为 view.asked。
          const { n, text: asked } = view.asked;
          // again.addEventListener：注册事件处理器，事件发生时才运行回调。
          // 回调：在调用或事件触发时处理下方逻辑。
          again.addEventListener("click", () => tryAgain(n, asked));
          // receipt.append：把子节点加入当前容器。
          receipt.append(again);
        }
      }
      // 按条件 ev.not_sent && ev.not_sent.length 选择处理路径；不满足时继续后续分支。
      if (ev.not_sent && ev.not_sent.length) {
        // back：back；此处为 !view.replaying && ev.give_back && ev.give_back.length。
        const back = !view.replaying && ev.give_back && ev.give_back.length;
        // add：把成员加入去重集合。
        add(el("div", "note", "Not sent: " + ev.not_sent.join(" / ") + (back ? " · back in the input" : "")));
        // 按条件 back 选择处理路径；不满足时继续后续分支。
        if (back) {
          // restoreUserMessage：调用恢复用户消息操作。
          restoreUserMessage(ev.give_back.join("\n\n"));
          // view.images.push：按顺序保存新项。
          view.images.push(...(ev.returned_images || []));
          // drawThumbs：调用绘制Thumbs操作。
          drawThumbs();
        }
      }
      // 按条件 !view.replaying 选择处理路径；不满足时继续后续分支。
      if (!view.replaying) {
        // announce：调用announce操作。
        announce(good ? "The model is done." : text);
        // ended：调用结束状态操作。
        ended(view.session, view.state && view.state.title, good ? "The model is done." : text);
      }
      // 结束当前循环或 switch 分支。
      break;
    }
    default:
      // 结束当前循环或 switch 分支。
      break;
  }
}

// A turn ended in session *id*: while the person is elsewhere the Dock (or taskbar) says so, and with notifications
// on, the system does; a click on it brings the window up on that session.
// 结束状态：在调用或事件触发时处理下方逻辑。 参数：id＝id；title＝界面标题；body＝请求、响应或文档正文。
function ended(id, title, body) {
  // away：away；此处为 document.hidden || !document.hasFocus()。
  const away = document.hidden || !document.hasFocus();
  // 按条件 away && desktop && desktop.attention 选择处理路径；不满足时继续后续分支。
  // desktop.attention：调用attention操作。
  if (away && desktop && desktop.attention) desktop.attention();
  // 按条件 view.notify !== "system" 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (view.notify !== "system") return;
  // 按条件 !away 选择处理路径；不满足时继续后续分支。
  if (!away) {                                        // in sight: only one the person is not looking at is said
    // 按条件 id !== view.session 选择处理路径；不满足时继续后续分支。
    if (id !== view.session) {
      // toast：调用toast操作。
      // 回调：在调用或事件触发时处理下方逻辑。
      toast(`“${title || "a session"}” is done`, ["Open", () => guard(openSession)(id)], "done");
    }
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    return;
  }
  // 按条件 desktop && desktop.notify 选择处理路径；不满足时继续后续分支。
  if (desktop && desktop.notify) {                    // the app's own card (desktop/notice.js), in the page's look
    // desktop.notify：调用通知操作。
    desktop.notify(title || "Freehand", body, id, { ok: body === "The model is done.",
      dark: getComputedStyle(document.documentElement).colorScheme === "dark", lang: document.documentElement.lang });
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    return;
  }
  // 按条件 !window.Notification || Notification.permission !== "granted" 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!window.Notification || Notification.permission !== "granted") return;
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  try {
    // note：补充说明；此处为 创建 Notification 实例。
    const note = new Notification(title || "Freehand", { body, tag: `freehand-${id}` });
    // 更新 note.onclick；采用 可重复调用的函数，函数体在调用时才执行。
    // 回调：在调用或事件触发时处理下方逻辑。
    note.onclick = () => {
      // window.focus：把键盘焦点移到目标控件。
      window.focus();
      // 按条件 desktop && desktop.focus 选择处理路径；不满足时继续后续分支。
      // desktop.focus：把键盘焦点移到目标控件。
      if (desktop && desktop.focus) desktop.focus();
      // note.close：调用关闭操作。
      note.close();
      // 按条件 id && id !== view.session 选择处理路径；不满足时继续后续分支。
      // guard(openSession)：调用辅助操作。
      if (id && id !== view.session) guard(openSession)(id);
    };
  } catch { /* a browser that only shows them from a service worker */ }
}

// An error often names the page that fixes it (credits, keys, status): its links can be followed.
// 附带Links：在调用或事件触发时处理下方逻辑。 参数：node＝当前 DOM 节点；text＝当前文本。
function withLinks(node, text) {
  // 逐项遍历 text.split(/(https?:\/\/[^\s<>"']+[^\s<>"'.,;:!?)])/).entries()；读取成员值。
  // i：当前遍历位置；此处为 undefined（没有显式提供值）。 part：当前内容片段；此处为 undefined（没有显式提供值）。
  for (const [i, part] of text.split(/(https?:\/\/[^\s<>"']+[^\s<>"'.,;:!?)])/).entries()) {
    // 按条件 i % 2 === 0 选择处理路径；不满足时继续后续分支。
    // 按条件 part 选择处理路径；不满足时继续后续分支。
    // node.append：把子节点加入当前容器。
    // 跳过本次剩余处理，进入下一次循环。
    if (i % 2 === 0) { if (part) node.append(part); continue; }
    // a：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const a = el("a", "", part);
    // 更新 a.href；采用 part。
    a.href = part;
    // 更新 a.target；采用 文本 "_blank"。
    a.target = "_blank";
    // 更新 a.rel；采用 文本 "noopener noreferrer"。
    a.rel = "noopener noreferrer";
    // node.append：把子节点加入当前容器。
    node.append(a);
  }
  // 返回 node，本次函数调用到此结束。
  return node;
}

// replay：在调用或事件触发时处理下方逻辑。 参数：history＝历史；busy＝busy；root＝根目录或入口节点。
function replay(history, busy, root) {
  // Object.assign：调用assign操作。
  Object.assign(view, { replayRoot: root, replaying: true, retry: null, callNodes: new Set(), text: null,
    tool: null, group: null, editing: null, workDescription: "", paced: new Set(), userMessages: new Set(),
    sent: [], asked: null, clock: 0 });
  // last：最后一项或上次状态；此处为 调用 history.at 的结果。
  const last = history.at(-1);
  // running：running；此处为 busy && last?.type === "tool" && !last.done。
  const running = busy && last?.type === "tool" && !last.done;   // opened mid-turn: this command is still going
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  try {
    // 逐项遍历 running ? history.slice(0, -1) : history；读取成员值。
    // ev：当前事件；此处为 undefined（没有显式提供值）。
    // show：调用显示操作。
    for (const ev of running ? history.slice(0, -1) : history) show(ev);
    // closeBlocks：调用关闭内容块操作。
    closeBlocks();
    // 按条件 running 选择处理路径；不满足时继续后续分支。
    // 更新 view.tool；采用 调用 addTool 的结果。
    if (running) view.tool = addTool(last.name, last.args);
    // 按条件 !busy 选择处理路径；不满足时继续后续分支。
    // endGroup：调用结束分组操作。
    // foldTurn：调用fold轮次操作。
    if (!busy) { endGroup(); foldTurn(); }
  } finally {
    // 更新 view.replaying；采用 false。
    view.replaying = false;
    // 更新 view.replayRoot；采用 null。
    view.replayRoot = null;
  }
}

// 早期Button：在调用或事件触发时处理下方逻辑。 参数：cursor＝光标；previews＝previews。
function earlierButton(cursor, previews) {
  // button：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const button = el("button", "earlier", "Load earlier messages");
  // 更新 button.type；采用 文本 "button"。
  button.type = "button";
  // 更新 button.previews；采用 previews。
  button.previews = previews;
  // 更新 button.cursor；采用 cursor。
  button.cursor = cursor;
  // button.addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。
  button.addEventListener("click", () => button.loadPage());
  // pending：尚未提交的变更或待处理数据；此处为 undefined（没有显式提供值）。
  let pending;
  // load：加载；此处为 sessionLoad。
  const load = sessionLoad;
  // current：判断异步结果是否仍属于当前页面的函数或当前值；此处为 可重复调用的函数，函数体在调用时才执行。
  // 当前：在调用或事件触发时处理下方逻辑。
  const current = () => load === sessionLoad && button.isConnected;
  // 更新 button.loadPage；采用 可重复调用的函数，函数体在调用时才执行。
  // 回调：在调用或事件触发时处理下方逻辑。
  button.loadPage = () => current() && (pending ||= fetchPage());
  // 获取页面：在调用或事件触发时处理下方逻辑。
  async function fetchPage() {
    // 更新 button.disabled；采用 true。
    button.disabled = true;
    // 更新 button.textContent；采用 文本 "Loading…"。
    button.textContent = "Loading…";
    // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
    // 捕获异常；err 保留本次失败原因。
    try {
      // page：页面；此处为 等待 api(`/api/sessions/${view.session}?history=recent&before=${encodeURIComponent(curso 完成后的结果。
      const page = await api(`/api/sessions/${view.session}?history=recent&before=${encodeURIComponent(cursor)}`);
      // 按条件 !current() 选择处理路径；不满足时继续后续分支。
      // 返回 false，本次函数调用到此结束。
      if (!current()) return false;
      // fragment：fragment；此处为 调用 olderFragment 的结果。
      const fragment = olderFragment(page.history);
      // 按条件 page.older 选择处理路径；不满足时继续后续分支。
      // fragment.prepend：调用prepend操作。
      if (page.older) fragment.prepend(earlierButton(page.older, previews.slice(0, page.history[0].n)));
      // anchor：当前预览依附的标记节点；此处为 button.nextElementSibling。 top：top；此处为 anchor.getBoundingClientRect().top。
      const anchor = button.nextElementSibling, top = anchor.getBoundingClientRect().top;
      // button.replaceWith：调用替换附带操作。
      button.replaceWith(fragment);
      // shift：shift；此处为 anchor.getBoundingClientRect().top - top。
      const shift = anchor.getBoundingClientRect().top - top;
      // 更新 log.scrollTop；采用 shift。
      log.scrollTop += shift;
      // 更新 lastScrollTop；采用 log.scrollTop。
      lastScrollTop = log.scrollTop;
      // 更新 view.stuck；采用 fromBottom() < 8。
      view.stuck = fromBottom() < 8;
      // syncLatest：调用syncLatest操作。
      syncLatest();
      // 返回 true，本次函数调用到此结束。
      return true;
    } catch (err) {
      // 按条件 current() 选择处理路径；不满足时继续后续分支。
      if (current()) {
        // 更新 pending；采用 null。
        pending = null;
        // 更新 button.disabled；采用 false。
        button.disabled = false;
        // 更新 button.textContent；采用 文本 "Load earlier messages"。
        button.textContent = "Load earlier messages";
        // toast：调用toast操作。
        toast(err.message);
      }
      // 返回 false，本次函数调用到此结束。
      return false;
    }
  }
  // 返回 button，本次函数调用到此结束。
  return button;
}

// A stream may still be writing into the last turn. Replay only the older turns offscreen, without replacing
// live nodes, their selection, images, expanded details, or the pending reply's state.
// olderFragment：在调用或事件触发时处理下方逻辑。 参数：history＝历史。
function olderFragment(history) {
  // fragment：fragment；此处为 调用 document.createDocumentFragment 的结果。 live：存活状态；此处为 按字段组织的对象。
  const fragment = document.createDocumentFragment(), live = { ...view };
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  try {
    // 更新 view.state；采用 view.sentPics = null。
    view.state = view.sentPics = null;
    // replay：调用replay操作。
    replay(history, false, fragment);
    // fragment.querySelectorAll(".again").forEach：调用用于Each操作。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：b＝第二个操作数或当前对象。
    fragment.querySelectorAll(".again").forEach((b) => b.remove());
    // 更新 live.sent；采用 调用 view.sent.concat 的结果。
    live.sent = view.sent.concat(live.sent);
    // 逐项遍历 view.userMessages；读取成员值。
    // key：查找键；此处为 undefined（没有显式提供值）。
    // live.userMessages.add：把成员加入去重集合。
    for (const key of view.userMessages) live.userMessages.add(key);
  } finally {
    // Object.assign：调用assign操作。
    Object.assign(view, live);
  }
  // 返回 fragment，本次函数调用到此结束。
  return fragment;
}

// Search and rail jumps can need more than one page. Share an in-flight scroll request, even on repeated clicks.
// 加载Through：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度；wanted＝期望值。
// 回调：在调用或事件触发时处理下方逻辑。
async function loadThrough(n, wanted = () => true) {
  // load：加载；此处为 sessionLoad。
  const load = sessionLoad;
  // 在 load === sessionLoad && wanted() 成立期间持续处理；循环体负责推进状态。
  while (load === sessionLoad && wanted()) {
    // earlier：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 log.querySelector 的结果。
    const earlier = log.querySelector(".earlier");
    // 按条件 !earlier || earlier.previews.length <= n 选择处理路径；不满足时继续后续分支。
    // 返回 true，本次函数调用到此结束。
    if (!earlier || earlier.previews.length <= n) return true;
    // 按条件 !await earlier.loadPage() 选择处理路径；不满足时继续后续分支。
    // 结束当前循环或 switch 分支。
    if (!await earlier.loadPage()) break;
  }
  // 返回 false，本次函数调用到此结束。
  return false;
}

// 绘制历史：在调用或事件触发时处理下方逻辑。 参数：history＝历史；busy＝busy；older＝older；previews＝previews。
function drawHistory(history, busy = false, older = null, previews = []) {
  // 更新 backlog.at；采用 -1。
  backlog.at = -1;
  // clearTimeout：撤销旧定时任务，避免过期回调再执行。
  clearTimeout(view.retryTimer);
  // 更新 view.waiting；采用 空数组。
  view.waiting = [];
  // syncOutbox：调用syncOutbox操作。
  syncOutbox();
  // setWorking：调用设置Working操作。
  setWorking(false);
  // fragment：fragment；此处为 调用 document.createDocumentFragment 的结果。
  const fragment = document.createDocumentFragment();
  // replay：调用replay操作。
  replay(history, busy, fragment);
  // 按条件 older 选择处理路径；不满足时继续后续分支。
  // fragment.prepend：调用prepend操作。
  if (older) fragment.prepend(earlierButton(older, previews));
  // log.replaceChildren：替换容器内容，避免旧节点残留。
  log.replaceChildren(fragment);
  // 按条件 !history.length 选择处理路径；不满足时继续后续分支。
  // log.append：把子节点加入当前容器。
  // toBottom：调用转为Bottom操作。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!history.length) { log.append(welcome()); toBottom(); return; }
  // 按条件 busy 选择处理路径；不满足时继续后续分支。
  // ensureLive：调用确保存活状态操作。
  // foldLive：调用fold存活状态操作。
  if (busy) { ensureLive(); foldLive(); }             // opened while the model works
  // 按条件 busy 选择处理路径；不满足时继续后续分支。
  // 更新 view.clock；采用 调用 Date.now 的结果。
  if (busy) view.clock = Date.now();
  // toBottom：调用转为Bottom操作。
  toBottom();
  // log.classList.add：把成员加入去重集合。
  log.classList.add("arriving");
  // clearTimeout：撤销旧定时任务，避免过期回调再执行。
  clearTimeout(view.arriving);
  // 更新 view.arriving；采用 调用 setTimeout 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。
  view.arriving = setTimeout(() => log.classList.remove("arriving"), 260);
}

// Toolbars and images have state of their own: keep focus, loaded pixels and pending requests as tokens arrive.
// 渲染Markdown：在调用或事件触发时处理下方逻辑。 参数：node＝当前 DOM 节点；text＝当前文本。
function renderMarkdown(node, text) {
  // selected：已选；此处为 调用 getSelection 的结果。
  const selected = getSelection();
  // 按条件 !selected.isCollapsed && node.contains(selected.anchorNode) 选择处理路径；不满足时继续后续分支。
  if (!selected.isCollapsed && node.contains(selected.anchorNode)) {
    // clearTimeout：撤销旧定时任务，避免过期回调再执行。
    clearTimeout(node._renderTimer);
    // 更新 node._renderTimer；采用 调用 setTimeout 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。
    // 按条件 node.isConnected 选择处理路径；不满足时继续后续分支。
    // renderMarkdown：调用渲染Markdown操作。
    node._renderTimer = setTimeout(() => { if (node.isConnected) renderMarkdown(node, text); }, 200);
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    return;
  }
  // clearTimeout：撤销旧定时任务，避免过期回调再执行。
  clearTimeout(node._renderTimer);
  // template：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 document.createElement 的结果。
  const template = document.createElement("template");
  // 更新 template.innerHTML；采用 调用 markdown 的结果。
  template.innerHTML = markdown(text);
  // Moving a live image into a template's inert document restarts its load, even if its src is unchanged.
  // content：消息或文件内容；此处为 调用 document.adoptNode 的结果。
  const content = document.adoptNode(template.content);
  // focus：focus；此处为 按 node.contains(document.activeElement) 选择候选值。
  const focus = node.contains(document.activeElement) ? document.activeElement : null;
  // old：旧值或旧状态；此处为 有序数组。
  const old = [...node.querySelectorAll(".code")];
  // scrolls：scrolls；此处为 调用 old.map 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：block＝当前内容块。
  const scrolls = old.map((block) => block.querySelector("pre").scrollLeft);
  // content.querySelectorAll(".code").forEach：调用用于Each操作。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：block＝当前内容块；i＝当前遍历位置。
  content.querySelectorAll(".code").forEach((block, i) => {
    // previous：上一次的值；此处为 old[i]。
    const previous = old[i];
    // 按条件 !previous 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (!previous) return;
    // code：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 previous.querySelector 的结果。 next：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 bloc
    // k.querySelector 的结果。
    const code = previous.querySelector("code"), next = block.querySelector("code");
    // 按条件 code.innerHTML !== next.innerHTML 选择处理路径；不满足时继续后续分支。
    // 更新 code.innerHTML；采用 next.innerHTML。
    if (code.innerHTML !== next.innerHTML) code.innerHTML = next.innerHTML;
    // 更新 previous.querySelector(".code-bar > span").textContent；采用 block.querySelector(".code-bar > span").textCon
    // tent。
    previous.querySelector(".code-bar > span").textContent = block.querySelector(".code-bar > span").textContent;
    // block.replaceWith：调用替换附带操作。
    block.replaceWith(previous);
  });
  // images：随消息携带的图片；此处为 创建 Map 实例。
  const images = new Map();
  // imageKey：图片键；此处为 可重复调用的函数，函数体在调用时才执行。
  // 图片键：在调用或事件触发时处理下方逻辑。 参数：img＝img。
  const imageKey = (img) => JSON.stringify([img.dataset.path, img.alt ?? img.dataset.alt]);
  // 逐项遍历 node.querySelectorAll("img.md-img, code.md-img-error")；读取成员值。
  // img：img；此处为 undefined（没有显式提供值）。
  for (const img of node.querySelectorAll("img.md-img, code.md-img-error")) {
    // key：查找键；此处为 调用 imageKey 的结果。 matches：匹配集合；此处为 images.get(key) || []。
    const key = imageKey(img), matches = images.get(key) || [];
    // matches.push：按顺序保存新项。
    matches.push(img);
    // images.set：更新映射或指定状态。
    images.set(key, matches);
  }
  // content.querySelectorAll("img.md-img").forEach：调用用于Each操作。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：img＝img。
  content.querySelectorAll("img.md-img").forEach((img) => {
    // Each occurrence owns a node, including failed loads so each token cannot start another failing request.
    // previous：上一次的值；此处为 images.get(imageKey(img))?.shift()。
    const previous = images.get(imageKey(img))?.shift();
    // 按条件 previous 选择处理路径；不满足时继续后续分支。
    // img.replaceWith：调用替换附带操作。
    if (previous) img.replaceWith(previous);
  });
  // foot：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 node.querySelector 的结果。 copyButton：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 node
  // .querySelector 的结果。
  const foot = node.querySelector(":scope > .foot"), copyButton = node.querySelector(":scope > .copy-all");
  // changed：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 node.querySelector 的结果。
  const changed = node.querySelector(":scope > .note.changed");   // folded in by foldTurn while it still flowed
  // node.replaceChildren：替换容器内容，避免旧节点残留。
  node.replaceChildren(content);
  // old.forEach：调用用于Each操作。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：block＝当前内容块；i＝当前遍历位置。
  // 更新 block.querySelector("pre").scrollLeft；采用 scrolls[i]。
  old.forEach((block, i) => { block.querySelector("pre").scrollLeft = scrolls[i]; });
  // 按条件 copyButton 选择处理路径；不满足时继续后续分支。
  // node.prepend：调用prepend操作。
  if (copyButton) node.prepend(copyButton);
  // 按条件 changed 选择处理路径；不满足时继续后续分支。
  // node.append：把子节点加入当前容器。
  if (changed) node.append(changed);
  // 按条件 foot 选择处理路径；不满足时继续后续分支。
  // node.append：把子节点加入当前容器。
  if (foot) node.append(foot);
  // 按条件 focus?.isConnected 选择处理路径；不满足时继续后续分支。
  // focus.focus：把键盘焦点移到目标控件。
  if (focus?.isConnected) focus.focus({ preventScroll: true });
  // bindReplyImages：调用bind回复图片操作。
  bindReplyImages(node);
}

// Keep a character at the same screen height when wrapping changes, not merely the old scrollTop in pixels.
// reading位置：在调用或事件触发时处理下方逻辑。
function readingPosition() {
  // 按条件 nearBottom() 选择处理路径；不满足时继续后续分支。
  // 返回 按字段组织的对象，本次函数调用到此结束。
  if (nearBottom()) return { bottom: true };
  // bounds：bounds；此处为 调用 log.getBoundingClientRect 的结果。
  const bounds = log.getBoundingClientRect();
  // x：当前输入值或横坐标；此处为 调用 Math.min 的结果。
  const x = Math.min(bounds.right - 28, bounds.left + Math.max(50, bounds.width * .4));
  // y：纵坐标或当前行号；此处为 bounds.top + 32。
  const y = bounds.top + 32;
  // range：range；此处为 document.caretRangeFromPoint?.(x, y)。
  const range = document.caretRangeFromPoint?.(x, y);
  // 按条件 range && log.contains(range.startContainer) && range.startContainer.nodeType === No 选择处理路径；不满足时继续后续分支。
  if (range && log.contains(range.startContainer) && range.startContainer.nodeType === Node.TEXT_NODE) {
    // count：已处理数量；此处为 range.startContainer.length。
    const count = range.startContainer.length;
    // 按条件 count 选择处理路径；不满足时继续后续分支。
    if (count) {
      // at：当前处理位置或索引；此处为 调用 Math.min 的结果。
      const at = Math.min(range.startOffset, count - 1);
      // range.setStart：调用设置开始操作。
      range.setStart(range.startContainer, at);
      // range.setEnd：调用设置结束操作。
      range.setEnd(range.startContainer, at + 1);
      // 返回 按字段组织的对象，本次函数调用到此结束。
      return { range, top: range.getBoundingClientRect().top };
    }
  }
  // element：element；此处为 调用 [...log.children].find 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
  const element = [...log.children].find((n) => n.getBoundingClientRect().bottom > bounds.top + 4);
  // 返回 按 element 选择候选值，本次函数调用到此结束。
  return element ? { element, top: element.getBoundingClientRect().top } : null;
}
// 恢复Reading：在调用或事件触发时处理下方逻辑。 参数：position＝位置。
function restoreReading(position) {
  // 按条件 !position 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!position) return;
  // 按条件 position.bottom 选择处理路径；不满足时继续后续分支。
  // 按条件 nearBottom() 选择处理路径；不满足时继续后续分支。
  // toBottom：调用转为Bottom操作。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (position.bottom) { if (nearBottom()) toBottom(); return; }
  // target：目标位置或对象；此处为 position.range || position.element。
  const target = position.range || position.element;
  // connected：connected；此处为 按 position.range 选择候选值。
  const connected = position.range ? log.contains(position.range.startContainer) : position.element.isConnected;
  // 按条件 !connected 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!connected) return;
  // rect：rect；此处为 调用 target.getBoundingClientRect 的结果。
  const rect = target.getBoundingClientRect();
  // 按条件 !rect.height 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!rect.height) return;                           // its fold was intentionally closed
  // 更新 log.scrollTop；采用 rect.top - position.top。
  log.scrollTop += rect.top - position.top;
  // 更新 lastScrollTop；采用 log.scrollTop。
  lastScrollTop = log.scrollTop;
}

// drawerRequest：drawer请求；此处为 0。
let drawerRequest = 0;
// fileTabs：文件Tabs；此处为 空数组。
const fileTabs = [];
// activeFile：活跃文件；此处为 null。 fileTabSequence：文件TabSequence；此处为 0。
let activeFile = null, fileTabSequence = 0;
// savePreviewScroll：保存预览Scroll；此处为 可重复调用的函数，函数体在调用时才执行。
// 保存预览Scroll：在调用或事件触发时处理下方逻辑。
const savePreviewScroll = () => {
  // 按条件 activeFile?.panel && !activeFile.panelLoading && !activeFile.panel.hidden 选择处理路径；不满足时继续后续分支。
  if (activeFile?.panel && !activeFile.panelLoading && !activeFile.panel.hidden) {
    // 更新 activeFile.scroll；采用 activeFile.panel.scrollTop。
    activeFile.scroll = activeFile.panel.scrollTop;
  }
};
// 刷新文件：在调用或事件触发时处理下方逻辑。 参数：tab＝tab。
function refreshFile(tab) {
  // 按条件 tab.sid !== view.session 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (tab.sid !== view.session) return;
  // 按条件 activeFile === tab 选择处理路径；不满足时继续后续分支。
  // savePreviewScroll：调用保存预览Scroll操作。
  if (activeFile === tab) savePreviewScroll();
  tab.panel?.remove();
  // 更新 tab.panel；采用 null。
  tab.panel = null;
  delete tab.data;
  delete tab.error;
  // 更新 tab.requested；采用 false。
  tab.requested = false;
  // 更新 tab.loading；采用 true。
  tab.loading = true;
  // previewFile：调用预览文件操作。
  previewFile(tab.sid, tab.path);
}
// 预览图标：在调用或事件触发时处理下方逻辑。 参数：name＝当前名称；label＝用于显示的简短标签；action＝操作。
function previewIcon(name, label, action) {
  // button：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const button = el("button", "icon");
  // 更新 button.type；采用 文本 "button"。
  button.type = "button";
  // 更新 button.title；采用 label。
  button.title = label;
  // button.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  button.setAttribute("aria-label", label);
  // button.append：把子节点加入当前容器。
  button.append(icon(name));
  // button.addEventListener：注册事件处理器，事件发生时才运行回调。
  button.addEventListener("click", action);
  // 返回 button，本次函数调用到此结束。
  return button;
}
// 预览文件：在调用或事件触发时处理下方逻辑。 参数：sid＝会话编号；path＝文件或资源路径。
function previewFile(sid, path) {
  // 按条件 sid !== view.session 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (sid !== view.session) return;
  // 按条件 isImagePath(path) 选择处理路径；不满足时继续后续分支。
  if (isImagePath(path)) {
    void showPicture(authURL(`/api/sessions/${sid}/file?path=${encodeURIComponent(path)}`), baseName(path), path);
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    return;
  }
  // 推进 drawerRequest 的计数，使后续判断使用最新状态。
  drawerRequest++;
  // tab：tab；此处为 调用 fileTabs.find 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：t＝当前文本片段或时间值。
  let tab = fileTabs.find((t) => t.sid === sid && t.path === path);
  // 按条件 !tab 选择处理路径；不满足时继续后续分支。
  if (!tab) {
    // 更新 tab；采用 按字段组织的对象。
    tab = { sid, path, loading: true, source: false, scroll: 0, id: ++fileTabSequence };
    // fileTabs.push：按顺序保存新项。
    fileTabs.push(tab);
    // 按条件 fileTabs.length > 12 选择处理路径；不满足时继续后续分支。
    if (fileTabs.length > 12) fileTabs.shift().panel?.remove();
  }
  // 按条件 activeFile === tab && view.drawer === "files" && tab.panel?.isConnected && !tab.loa 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (activeFile === tab && view.drawer === "files" && tab.panel?.isConnected && !tab.loading) return;
  // 按条件 view.drawer === "files" 选择处理路径；不满足时继续后续分支。
  // savePreviewScroll：调用保存预览Scroll操作。
  if (view.drawer === "files") savePreviewScroll();
  // 更新 activeFile；采用 tab。
  activeFile = tab;
  // drawFilePreview：调用绘制文件预览操作。
  drawFilePreview();
  // 按条件 tab.data || tab.error || tab.requested 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (tab.data || tab.error || tab.requested) return;
  // 更新 tab.requested；采用 true。
  tab.requested = true;
  // api(`/api/sessions/${sid}/file-preview?path=${encodeURIComponent(path)}`).then((dat：调用finally操作。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：data＝本次读写的数据。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：err＝错误信息。
  // 更新 tab.error；采用 err.message。
  // 更新 tab.info；采用 err.file。
  // 回调：在调用或事件触发时处理下方逻辑。
  api(`/api/sessions/${sid}/file-preview?path=${encodeURIComponent(path)}`).then((data) => {
    // 更新 tab.data；采用 tab.info = data。
    tab.data = tab.info = data;
  }).catch((err) => { tab.error = err.message; tab.info = err.file; }).finally(() => {
    // 更新 tab.loading；采用 false。
    tab.loading = false;
    // 按条件 view.session === sid && view.drawer === "files" && activeFile === tab 选择处理路径；不满足时继续后续分支。
    // drawFilePreview：调用绘制文件预览操作。
    if (view.session === sid && view.drawer === "files" && activeFile === tab) drawFilePreview();
  });
}
// 绘制文件预览：在调用或事件触发时处理下方逻辑。
function drawFilePreview() {
  // tab：tab；此处为 activeFile。
  const tab = activeFile;
  // 按条件 !tab || tab.sid !== view.session 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!tab || tab.sid !== view.session) return;
  // A document-looking symlink can resolve to an image; the server's classification takes precedence.
  // 按条件 tab.data?.kind === "image" 选择处理路径；不满足时继续后续分支。
  if (tab.data?.kind === "image") {
    // fileTabs.splice：调用splice操作。
    fileTabs.splice(fileTabs.indexOf(tab), 1);
    tab.panel?.remove();
    // 更新 activeFile；采用 fileTabs.filter((t) => t.sid === tab.sid).at(-1) || null。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：t＝当前文本片段或时间值。
    activeFile = fileTabs.filter((t) => t.sid === tab.sid).at(-1) || null;
    // 按条件 activeFile 选择处理路径；不满足时继续后续分支。
    // drawFilePreview：调用绘制文件预览操作。
    // closeDrawer：调用关闭Drawer操作。
    if (activeFile) drawFilePreview(); else closeDrawer();
    // path：文件或资源路径；此处为 tab.data。 name：当前名称；此处为 tab.data。
    const { path, name } = tab.data;
    void showPicture(authURL(`/api/sessions/${tab.sid}/file?path=${encodeURIComponent(path)}`), name, path);
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    return;
  }
  // focusTabs：focusTabs；此处为 调用 $("drawer-tools").contains 的结果。
  const focusTabs = $("drawer-tools").contains(document.activeElement);
  // previewKey：预览键；此处为 按变量插值得到的文本。
  const previewKey = `${tab.sid}:${tab.path}`;
  // 按条件 view.drawer === "files" && $("drawer-body").dataset.previewKey === previewKey 选择处理路径；不满足时继续后续分支。
  if (view.drawer === "files" && $("drawer-body").dataset.previewKey === previewKey) {
    // savePreviewScroll：调用保存预览Scroll操作。
    savePreviewScroll();
  }
  // tabs：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const tabs = el("div", "file-tabs");
  // tabs.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  tabs.setAttribute("role", "tablist");
  // tabs.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  tabs.setAttribute("aria-label", "Previewed files");
  // available：可用；此处为 调用 fileTabs.filter 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：t＝当前文本片段或时间值。
  const available = fileTabs.filter((t) => t.sid === tab.sid);
  // available.forEach：调用用于Each操作。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：t＝当前文本片段或时间值；i＝当前遍历位置。
  available.forEach((t, i) => {
    // item：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const item = el("span", "file-tab" + (t === tab ? " current" : ""));
    // select：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const select = el("button", "tab-name");
    // 更新 select.innerHTML；采用 调用 fileIcon 的结果。
    select.innerHTML = fileIcon(t.path);
    // select.append：把子节点加入当前容器。
    select.append(el("span", "file-name", baseName(t.path)));
    // 更新 select.type；采用 文本 "button"。
    select.type = "button";
    // 更新 select.title；采用 t.path。
    select.title = t.path;
    // select.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    select.setAttribute("role", "tab");
    // 更新 select.id；采用 按变量插值得到的文本。
    select.id = `file-tab-${t.id}`;
    // select.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    select.setAttribute("aria-controls", `file-preview-panel-${t.id}`);
    // select.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    select.setAttribute("aria-selected", String(t === tab));
    // 更新 select.tabIndex；采用 按 t === tab 选择候选值。
    select.tabIndex = t === tab ? 0 : -1;
    // select.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    select.addEventListener("click", () => previewFile(t.sid, t.path));
    // select.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
    select.addEventListener("contextmenu", (event) => {
      // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
      event.preventDefault(); void fileMenu(select, t.sid, t.path);
    });
    // select.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
    select.addEventListener("keydown", (event) => {
      // 按条件 !["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key) 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
      // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
      event.preventDefault();
      // n：数量或长度；此处为 按 event.key === "Home" 选择候选值。
      const n = event.key === "Home" ? 0 : event.key === "End" ? available.length - 1
        : (i + (event.key === "ArrowLeft" ? available.length - 1 : 1)) % available.length;
      // previewFile：调用预览文件操作。
      previewFile(available[n].sid, available[n].path);
      $("drawer-tools").querySelector('[role="tab"][aria-selected="true"]')?.focus();
    });
    // close：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const close = el("button", "icon", "×");
    // 更新 close.type；采用 文本 "button"。
    close.type = "button";
    // close.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    close.setAttribute("aria-label", `Close ${baseName(t.path)}`);
    // close.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    close.addEventListener("click", () => {
      // savePreviewScroll：调用保存预览Scroll操作。
      savePreviewScroll();
      // fileTabs.splice：调用splice操作。
      fileTabs.splice(fileTabs.indexOf(t), 1);
      t.panel?.remove();
      // 按条件 t === activeFile 选择处理路径；不满足时继续后续分支。
      // 更新 activeFile；采用 available[i + 1] || available[i - 1] || null。
      if (t === activeFile) activeFile = available[i + 1] || available[i - 1] || null;
      // 按条件 activeFile 选择处理路径；不满足时继续后续分支。
      // closeDrawer：调用关闭Drawer操作。
      if (activeFile) {
        // drawFilePreview：调用绘制文件预览操作。
        drawFilePreview();
        $("drawer-tools").querySelector('[role="tab"][aria-selected="true"]')?.focus();
      } else closeDrawer();
    });
    // item.append：把子节点加入当前容器。
    item.append(select, close);
    // tabs.append：把子节点加入当前容器。
    tabs.append(item);
  });
  // toolbar：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const toolbar = el("div", "preview-toolbar");
  // files：文件集合；此处为 调用 previewIcon 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。
  const files = previewIcon("folder", "Browse files", () => window.freehandWorkbench?.open("files"));
  // breadcrumb：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const breadcrumb = el("div", "preview-breadcrumb");
  // fullPath：完整路径；此处为 tab.info?.path || tab.path。
  const fullPath = tab.info?.path || tab.path;
  // 更新 breadcrumb.title；采用 fullPath。
  breadcrumb.title = fullPath;
  // parent：父级；此处为 调用 baseName 的结果。
  const parent = baseName(fullPath.replaceAll("\\", "/").split("/").slice(0, -1).join("/"));
  // 按条件 parent && parent !== "/" 选择处理路径；不满足时继续后续分支。
  // breadcrumb.append：把子节点加入当前容器。
  if (parent && parent !== "/") breadcrumb.append(el("span", "preview-parent file-name", parent),
    el("span", "preview-separator", "›"));
  // filename：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const filename = el("span", "preview-filename file-name", baseName(tab.path));
  // breadcrumb.append：把子节点加入当前容器。
  breadcrumb.append(filename);
  // breadcrumb.addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
  breadcrumb.addEventListener("contextmenu", (event) => {
    // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
    event.preventDefault(); void fileMenu(breadcrumb, tab.sid, tab.path);
  });
  // tools：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const tools = el("div", "preview-tools");
  // refresh：刷新；此处为 调用 previewIcon 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。
  const refresh = previewIcon("refresh", "Refresh", () => refreshFile(tab));
  // 更新 refresh.disabled；采用 tab.loading。
  refresh.disabled = tab.loading;
  // more：其余；此处为 调用 previewIcon 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。
  const more = previewIcon("more", "File actions", () => {
    // extra：附加；此处为 按 tab.data?.kind === "pdf" 选择候选值。
    // 回调：在调用或事件触发时处理下方逻辑。
    const extra = tab.data?.kind === "pdf" ? ["-", [tab.pdfControls ? "Hide PDF controls" : "Show PDF controls", () => {
      // 更新 tab.pdfControls；采用 !tab.pdfControls。
      tab.pdfControls = !tab.pdfControls;
      tab.panel?.remove();
      // 更新 tab.panel；采用 null。
      tab.panel = null;
      // drawFilePreview：调用绘制文件预览操作。
      drawFilePreview();
    }]] : [];
    void fileMenu(more, tab.sid, tab.path, extra);
  });
  // more.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  more.setAttribute("aria-haspopup", "menu");
  // 按条件 tab.info?.can_browse 选择处理路径；不满足时继续后续分支。
  if (tab.info?.can_browse) {
    // tools.append：把子节点加入当前容器。
    // 回调：在调用或事件触发时处理下方逻辑。
    tools.append(previewIcon("external", "Open in browser", () => fileAction(tab.sid, tab.path, "browser")));
  }
  // tools.append：把子节点加入当前容器。
  tools.append(refresh, more);
  // toolbar.append：把子节点加入当前容器。
  toolbar.append(files, breadcrumb, tools);
  // 按条件 !tab.panel || tab.panelLoading !== tab.loading 选择处理路径；不满足时继续后续分支。
  if (!tab.panel || tab.panelLoading !== tab.loading) {
    // 更新 tab.panelLoading；采用 tab.loading。
    tab.panelLoading = tab.loading;
    tab.panel?.remove();
    // panel：panel；此处为 tab.panel = el("div", "file-preview")。
    const panel = tab.panel = el("div", "file-preview");
    // 更新 panel.id；采用 按变量插值得到的文本。
    panel.id = `file-preview-panel-${tab.id}`;
    // panel.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    panel.setAttribute("aria-labelledby", `file-tab-${tab.id}`);
    // panel.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    panel.setAttribute("role", "tabpanel");
    // 更新 panel.tabIndex；采用 0。
    panel.tabIndex = 0;
    // panel.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    panel.setAttribute("aria-label", baseName(tab.path));
    // panel.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    panel.setAttribute("aria-busy", String(tab.loading));
    // 按条件 tab.loading 选择处理路径；不满足时继续后续分支。
    // panel.append：把子节点加入当前容器。
    // 按条件 tab.error 选择处理路径；不满足时继续后续分支。
    // 按条件 tab.data.kind === "html" && !tab.source 选择处理路径；不满足时继续后续分支。
    // 按条件 tab.data.kind === "pdf" 选择处理路径；不满足时继续后续分支。
    // 按条件 tab.data.kind === "csv" 选择处理路径；不满足时继续后续分支。
    if (tab.loading) panel.append(el("p", "lede", "Loading file…"));
    else if (tab.error) {
      // empty：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const empty = el("div", "preview-unavailable");
      // type：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const type = el("span", "preview-file-icon");
      // 更新 type.innerHTML；采用 调用 fileIcon 的结果。
      type.innerHTML = fileIcon(tab.path);
      // empty.append：把子节点加入当前容器。
      empty.append(type, el("h3", "", "Preview unavailable"), el("p", "preview-error", tab.error));
      // actions：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const actions = el("div", "preview-fallback-actions");
      // 按条件 tab.info?.can_open || tab.info?.can_browse 选择处理路径；不满足时继续后续分支。
      if (tab.info?.can_open || tab.info?.can_browse) {
        // open：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const open = el("button", "btn", tab.info.can_browse ? "Open in browser" : "Open with default app");
        // 更新 open.type；采用 文本 "button"。
        open.type = "button";
        // open.addEventListener：注册事件处理器，事件发生时才运行回调。
        // 回调：在调用或事件触发时处理下方逻辑。
        open.addEventListener("click", () => fileAction(tab.sid, tab.path, tab.info.can_browse ? "browser" : "open"));
        // actions.append：把子节点加入当前容器。
        actions.append(open);
      }
      // 按条件 tab.info 选择处理路径；不满足时继续后续分支。
      if (tab.info) {
        // download：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const download = el("button", "btn", "Download");
        // 更新 download.type；采用 文本 "button"。
        download.type = "button";
        // download.addEventListener：注册事件处理器，事件发生时才运行回调。
        // 回调：在调用或事件触发时处理下方逻辑。
        download.addEventListener("click", () => { void downloadFile(tab.sid, tab.path, tab.info.name); });
        // actions.append：把子节点加入当前容器。
        actions.append(download);
      }
      // empty.append：把子节点加入当前容器。
      empty.append(actions);
      // panel.append：把子节点加入当前容器。
      panel.append(empty);
    } else if (tab.data.kind === "html" && !tab.source) {
      // frame：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const frame = el("iframe", "preview-html");
      // 更新 frame.title；采用 tab.data.name。
      frame.title = tab.data.name;
      // frame.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      frame.setAttribute("sandbox", "allow-scripts");
      // 更新 frame.referrerPolicy；采用 文本 "no-referrer"。
      frame.referrerPolicy = "no-referrer";
      // 更新 frame.src；采用 tab.data.preview_url。
      frame.src = tab.data.preview_url;
      // panel.classList.add：把成员加入去重集合。
      panel.classList.add("html-document");
      // panel.append：把子节点加入当前容器。
      panel.append(frame);
    } else if (tab.data.kind === "pdf") {
      // frame：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const frame = el("iframe", "preview-pdf");
      // 更新 frame.title；采用 tab.data.name。
      frame.title = tab.data.name;
      // Keep Chromium's native, selectable PDF renderer; its navigation chrome is opt-in, not another nested app.
      // 更新 frame.src；采用 authURL(`/api/sessions/${tab.sid}/pdf?path=${encodeURIComponent(tab.path)}`) + `#to。
      frame.src = authURL(`/api/sessions/${tab.sid}/pdf?path=${encodeURIComponent(tab.path)}`)
        + `#toolbar=${tab.pdfControls ? 1 : 0}&navpanes=0&pagemode=none&view=FitH`;
      // panel.classList.add：把成员加入去重集合。
      panel.classList.add("pdf-document");
      // panel.append：把子节点加入当前容器。
      panel.append(frame);
    } else if (tab.data.kind === "csv") {
      // table：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const table = el("table", "data-table");
      // 逐项遍历 tab.data.rows.entries()；读取成员值。
      // i：当前遍历位置；此处为 undefined（没有显式提供值）。 row：当前行；此处为 undefined（没有显式提供值）。
      for (const [i, row] of tab.data.rows.entries()) {
        // tr：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const tr = el("tr");
        // tr.append：把子节点加入当前容器。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：cell＝显示单元。
        tr.append(el("th", "", i + 1), ...row.map((cell) => el(i === 0 ? "th" : "td", "", cell)));
        // table.append：把子节点加入当前容器。
        table.append(tr);
      }
      // panel.append：把子节点加入当前容器。
      panel.append(el("p", "lede", "Read only · first 1,000 rows / 100 columns"), table);
      // 按条件 tab.data.cut 选择处理路径；不满足时继续后续分支。
      // panel.append：把子节点加入当前容器。
      if (tab.data.cut) panel.append(el("p", "lede", "More rows available in the downloaded file."));
    } else {
      // md：Markdown；此处为 调用 /\.(md|markdown)$/i.test 的结果。
      const md = /\.(md|markdown)$/i.test(tab.data.name);
      // body：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const body = el("div", md && !tab.source ? "say preview-markdown" : "preview-source");
      // 按条件 md && !tab.source 选择处理路径；不满足时继续后续分支。
      // 更新 body.innerHTML；采用 调用 codeBlock 的结果。
      if (md && !tab.source) {
        // 更新 body.innerHTML；采用 调用 markdown 的结果。
        body.innerHTML = markdown(tab.data.text);
        // bindReplyImages：调用bind回复图片操作。
        bindReplyImages(body);
      } else body.innerHTML = codeBlock(tab.data.text, tab.data.name.split(".").pop());
      // panel.append：把子节点加入当前容器。
      panel.append(el("p", "lede", `Read only · ${fileSize(tab.data.size)}`), body);
    }
  }
  // 按条件 tab.data?.kind === "html" || (tab.data?.kind === "text" && /\.(md|markdown)$/i.test 选择处理路径；不满足时继续后续分支。
  if (tab.data?.kind === "html" || (tab.data?.kind === "text" && /\.(md|markdown)$/i.test(tab.data.name))) {
    // mode：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const mode = el("button", "preview-mode", tab.source ? "Rendered" : "Source");
    // 更新 mode.type；采用 文本 "button"。
    mode.type = "button";
    // language：language；此处为 按 tab.data.kind === "html" 选择候选值。
    const language = tab.data.kind === "html" ? "HTML" : "Markdown";
    // mode.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    mode.setAttribute("aria-label", tab.source ? `Show rendered ${language}` : `Show ${language} source`);
    // mode.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    mode.addEventListener("click", () => {
      // savePreviewScroll：调用保存预览Scroll操作。
      savePreviewScroll();
      // 更新 tab.source；采用 !tab.source。
      tab.source = !tab.source;
      tab.panel?.remove();
      // 更新 tab.panel；采用 null。
      tab.panel = null;
      // drawFilePreview：调用绘制文件预览操作。
      drawFilePreview();
    });
    // tools.prepend：调用prepend操作。
    tools.prepend(mode);
  }
  // Inactive documents stay mounted: detaching a PDF iframe loses its page, selection and zoom.
  // host：目标主机名；此处为 $("drawer-body").querySelector(".preview-content") || el("div", "preview-content")。
  const host = $("drawer-body").querySelector(".preview-content") || el("div", "preview-content");
  // 逐项遍历 fileTabs；读取成员值。
  // t：当前文本片段或时间值；此处为 undefined（没有显式提供值）。
  for (const t of fileTabs) {
    // 按条件 !t.panel || t.sid !== tab.sid 选择处理路径；不满足时继续后续分支。
    // 跳过本次剩余处理，进入下一次循环。
    if (!t.panel || t.sid !== tab.sid) { t.panel?.remove(); continue; }
    // 按条件 t.panel.parentNode !== host 选择处理路径；不满足时继续后续分支。
    // host.append：把子节点加入当前容器。
    if (t.panel.parentNode !== host) host.append(t.panel);
    // 更新 t.panel.hidden；采用 t !== tab。
    t.panel.hidden = t !== tab;
  }
  // openDrawer：调用打开Drawer操作。
  openDrawer("files", "File preview", [tabs], [toolbar, host]);
  // 更新 tab.panel.scrollTop；采用 tab.scroll。
  tab.panel.scrollTop = tab.scroll;
  // 更新 $("drawer-body").dataset.previewKey；采用 previewKey。
  $("drawer-body").dataset.previewKey = previewKey;
  // selectedTab：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 tabs.querySelector 的结果。
  const selectedTab = tabs.querySelector('[aria-selected="true"]');
  // 按条件 focusTabs 选择处理路径；不满足时继续后续分支。
  if (focusTabs) selectedTab?.focus({ preventScroll: true });
  selectedTab?.scrollIntoView({ block: "nearest", inline: "nearest" });
}

// The line a search found, cut so the match is in view however long the line, and the match marked. *before* is
// how much leads up to the match: less in the narrow sidebar than in Go anywhere.
// 命中行：在调用或事件触发时处理下方逻辑。 参数：line＝当前一行文本；q＝当前查询或队列；before＝变更前的状态。
function hitLine(line, q, before = 24) {
  // at：当前处理位置或索引；此处为 按 q 选择候选值。
  let at = q ? line.toLowerCase().indexOf(q) : -1;
  // 按条件 at > before 选择处理路径；不满足时继续后续分支。
  // 更新 line；采用 "…" + line.slice(at - before)。
  // 更新 at；采用 before + 1。
  if (at > before) { line = "…" + line.slice(at - before); at = before + 1; }
  // node：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const node = el("span", "line");
  // 按条件 at < 0 选择处理路径；不满足时继续后续分支。
  // 更新 node.textContent；采用 line。
  // 返回 node，本次函数调用到此结束。
  if (at < 0) { node.textContent = line; return node; }
  // node.append：把子节点加入当前容器。
  node.append(line.slice(0, at), el("mark", "", line.slice(at, at + q.length)), line.slice(at + q.length));
  // 返回 node，本次函数调用到此结束。
  return node;
}

// 命令调色板：在调用或事件触发时处理下方逻辑。
function commandPalette() {
  // closeMenus：调用关闭Menus操作。
  closeMenus();
  // openDialog：调用打开Dialog操作。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：box＝容器；done＝是否完成或已完成对象。
  openDialog((box, done) => {
    // box.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    box.setAttribute("aria-label", "Quick switcher");
    // box.append：把子节点加入当前容器。
    box.append(el("h2", "", "Go anywhere"));
    // search：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const search = el("input", "palette-search");
    // 更新 search.type；采用 文本 "search"。
    search.type = "search";
    // 更新 search.placeholder；采用 文本 "Search sessions, projects and actions…"。
    search.placeholder = "Search sessions, projects and actions…";
    // search.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    search.setAttribute("aria-label", search.placeholder);
    // search.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    search.setAttribute("role", "combobox");
    // search.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    search.setAttribute("aria-expanded", "true");
    // search.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    search.setAttribute("aria-autocomplete", "list");
    // search.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    search.setAttribute("aria-controls", "palette-results");
    // 更新 search.autocomplete；采用 文本 "off"。
    search.autocomplete = "off";
    // results：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const results = el("div", "palette-results");
    // 更新 results.id；采用 文本 "palette-results"。
    results.id = "palette-results";
    // results.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    results.setAttribute("role", "listbox");
    // results.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    results.setAttribute("aria-label", "Quick switcher results");
    // status：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const status = el("p", "lede");
    // status.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    status.setAttribute("role", "status");
    // choices：choices；此处为 空数组。 at：当前处理位置或索引；此处为 0。 generation：generation；此处为 0。 timer：延后执行的定时器句柄；此处为 undefined（没有显
    // 式提供值）。
    let choices = [], at = 0, generation = 0, timer;
    // pressing：pressing；此处为 false。 redraw：重绘；此处为 false。 pendingFound：待处理Found；此处为 null。
    let pressing = false, redraw = false, pendingFound = null;
    // results.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    // 更新 pressing；采用 true。
    results.addEventListener("pointerdown", () => { pressing = true; });
    // release：release；此处为 可重复调用的函数，函数体在调用时才执行。
    // release：在调用或事件触发时处理下方逻辑。
    const release = () => {
      // 更新 pressing；采用 false。
      pressing = false;
      // Preserve the pressed row until its click fires, even if a search finishes between down and up.
      // setTimeout：调用设置超时操作。
      // 回调：在调用或事件触发时处理下方逻辑。
      // 更新 pendingFound；采用 null。
      setTimeout(() => {
        // 按条件 redraw && box.open && search.isConnected 选择处理路径；不满足时继续后续分支。
        // draw：调用绘制操作。
        if (redraw && box.open && search.isConnected) draw(pendingFound);
        // 更新 redraw；采用 false。
        redraw = false; pendingFound = null;
      });
    };
    // box.addEventListener：注册事件处理器，事件发生时才运行回调。
    box.addEventListener("pointerup", release);
    // box.addEventListener：注册事件处理器，事件发生时才运行回调。
    box.addEventListener("pointercancel", release);
    // run：运行；此处为 可重复调用的函数，函数体在调用时才执行。
    // 运行：在调用或事件触发时处理下方逻辑。 参数：item＝当前条目。
    // done：调用完成操作。
    // item.run：调用运行操作。
    const run = (item) => { done(null); item.run(); };
    // mark：显示标记；此处为 可重复调用的函数，函数体在调用时才执行。
    // 标记：在调用或事件触发时处理下方逻辑。
    const mark = () => {
      // results.querySelectorAll('[role="option"]').forEach：调用用于Each操作。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：row＝当前行；i＝当前遍历位置。
      results.querySelectorAll('[role="option"]').forEach((row, i) => {
        // row.classList.toggle：调用toggle操作。
        row.classList.toggle("on", i === at);
        // row.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
        row.setAttribute("aria-selected", String(i === at));
        // 按条件 i === at 选择处理路径；不满足时继续后续分支。
        if (i === at) {
          // search.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
          search.setAttribute("aria-activedescendant", row.id);
          // row.scrollIntoView：滚动使目标节点可见。
          row.scrollIntoView({ block: "nearest" });
        }
      });
      // 按条件 !choices.length 选择处理路径；不满足时继续后续分支。
      // search.removeAttribute：移除不再适用的节点属性。
      if (!choices.length) search.removeAttribute("aria-activedescendant");
    };
    // draw：绘制；此处为 可重复调用的函数，函数体在调用时才执行。
    // 绘制：在调用或事件触发时处理下方逻辑。 参数：found＝查询或匹配结果。
    const draw = (found = null) => {
      // 按条件 pressing 选择处理路径；不满足时继续后续分支。
      // 更新 redraw；采用 true。
      // 更新 pendingFound；采用 found。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (pressing) { redraw = true; pendingFound = found; return; }
      // q：当前查询或队列；此处为 调用 search.value.trim().toLowerCase 的结果。
      const q = search.value.trim().toLowerCase();
      // matches：匹配集合；此处为 可重复调用的函数，函数体在调用时才执行。
      // 匹配集合：在调用或事件触发时处理下方逻辑。 参数：text＝当前文本。
      const matches = (text) => text.toLowerCase().includes(q);
      // projects：项目；此处为 view.overview?.projects || []。
      const projects = view.overview?.projects || [];
      // sessions：会话；此处为 按 found 选择候选值。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：a＝第一个操作数或当前对象；b＝第二个操作数或当前对象。
      const sessions = found ? found.hits : sessionGroups(view.overview).flatMap((p) => p.sessions || [])
        .sort((a, b) => (b.updated || 0) - (a.updated || 0));
      // groups：分组；此处为 有序数组。
      const groups = [
        // 回调：在调用或事件触发时处理下方逻辑。 参数：s＝当前字符串或状态对象。
        ["Sessions", sessions.filter((s) => found || matches(s.title || "")).slice(0, 40).map((s) => ({
          label: s.title || "(no title)", detail: s.project || "No project", line: found ? s.line : "",
          // 运行：在调用或事件触发时处理下方逻辑。
          run: () => guard(openSession)(s.id),
        }))],
        // 回调：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
        // 运行：在调用或事件触发时处理下方逻辑。
        ["Projects", (found ? found.projects : projects.filter((p) => matches(p.name))).filter((p) => !p.missing)
          .slice(0, 20).map((p) => ({ label: p.name, detail: short(p.path), run: () => guard(openFolder)(p.path) }))],
        ["Actions", [
          ...(matches("Filter sessions") ? [{ label: "Filter sessions", detail: "Search in the sidebar",
            run: filterSessions }] : []),
          ...(view.overview?.no_project?.archived && matches("Archived conversations")
            ? [{ label: "Archived conversations", detail: String(view.overview.no_project.archived),
              // 运行：在调用或事件触发时处理下方逻辑。
              run: () => showArchived(view.overview.no_project) }] : []),
          // 运行：在调用或事件触发时处理下方逻辑。
          ...(matches("New conversation Start without a project") ? [{ label: "New conversation",
            detail: "Start without a project", run: () => newConversation() }] : []),
          // 回调：在调用或事件触发时处理下方逻辑。 参数：a＝第一个操作数或当前对象。
          ...(window.freehandWorkbench?.actions() || []).filter((a) => matches(a.label + " " + a.detail)),
          // 回调：在调用或事件触发时处理下方逻辑。 参数：name＝当前名称；desc＝desc。
          // 回调：在调用或事件触发时处理下方逻辑。 参数：name＝当前名称；detail＝详细信息。
          // 运行：在调用或事件触发时处理下方逻辑。
          ...COMMANDS.filter(([name, desc]) => matches(name + " " + desc)).map(([name, detail]) => ({
            label: name, detail, hint: name === "/new" ? `${MOD}N` : "", run: () => runCommand(name),
          })),
        ]],
      ];
      // 更新 choices；采用 空数组。
      choices = [];
      // results.replaceChildren：替换容器内容，避免旧节点残留。
      results.replaceChildren();
      // 逐项遍历 groups；读取成员值。
      // title：界面标题；此处为 undefined（没有显式提供值）。 items：待处理条目列表；此处为 undefined（没有显式提供值）。
      for (const [title, items] of groups) {
        // 按条件 !items.length 选择处理路径；不满足时继续后续分支。
        // 跳过本次剩余处理，进入下一次循环。
        if (!items.length) continue;
        // results.append：把子节点加入当前容器。
        results.append(el("h3", "model-heading", title));
        // 逐项遍历 items；读取成员值。
        // item：当前条目；此处为 undefined（没有显式提供值）。
        for (const item of items) {
          // i：当前遍历位置；此处为 choices.length。
          const i = choices.length;
          // choices.push：按顺序保存新项。
          choices.push(item);
          // button：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
          const button = el("button", "palette-option");
          // 更新 button.type；采用 文本 "button"。
          button.type = "button";
          // 更新 button.tabIndex；采用 -1。
          button.tabIndex = -1;
          // 更新 button.id；采用 按变量插值得到的文本。
          button.id = `palette-option-${i}`;
          // button.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
          button.setAttribute("role", "option");
          // a row's own shortcut is always shown; the Enter mark only on the row Enter would open
          // name：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
          const name = el("span", "name", item.label);
          // found in the conversation, not the title: the line it is in tells two sessions with like titles apart
          // main：主入口；此处为 按 item.line 选择候选值。
          const main = item.line ? el("span", "main") : name;
          // 按条件 item.line 选择处理路径；不满足时继续后续分支。
          // button.classList.add：把成员加入去重集合。
          // main.append：把子节点加入当前容器。
          if (item.line) { button.classList.add("hit"); main.append(name, hitLine(item.line, q)); }
          // button.append：把子节点加入当前容器。
          button.append(main, el("small", "", item.detail), el("kbd", item.hint ? "" : "enter", item.hint || "↵"));
          // button.addEventListener：注册事件处理器，事件发生时才运行回调。
          // 回调：在调用或事件触发时处理下方逻辑。
          button.addEventListener("click", () => run(item));
          // button.addEventListener：注册事件处理器，事件发生时才运行回调。
          // 回调：在调用或事件触发时处理下方逻辑。
          // 更新 at；采用 i。
          // mark：调用标记操作。
          button.addEventListener("pointermove", () => { at = i; mark(); });
          // results.append：把子节点加入当前容器。
          results.append(button);
        }
      }
      // 更新 at；采用 0。
      at = 0;
      // 更新 status.textContent；采用 按 choices.length 选择候选值。
      status.textContent = choices.length ? "↑ ↓ to choose · Enter to open · Esc to close" : "No matches";
      // mark：调用标记操作。
      mark();
    };
    // search.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    search.addEventListener("input", () => {
      // mine：本方内容；此处为 ++generation。 q：当前查询或队列；此处为 调用 search.value.trim 的结果。
      const mine = ++generation, q = search.value.trim();
      // clearTimeout：撤销旧定时任务，避免过期回调再执行。
      clearTimeout(timer);
      // draw：调用绘制操作。
      draw();
      // 按条件 !q 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!q) return;
      // 更新 status.textContent；采用 文本 "Searching conversations…"。
      status.textContent = "Searching conversations…";
      // 更新 timer；采用 调用 setTimeout 的结果。
      // 回调：在调用或事件触发时处理下方逻辑。
      timer = setTimeout(async () => {
        // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
        // 捕获异常；err 保留本次失败原因。
        // 按条件 mine === generation && search.isConnected 选择处理路径；不满足时继续后续分支。
        // 更新 status.textContent；采用 err.message。
        try {
          // found：查询或匹配结果；此处为 等待 api(withCwd(`/api/search?q=${encodeURIComponent(q)}`)) 完成后的结果。
          const found = await api(withCwd(`/api/search?q=${encodeURIComponent(q)}`));
          // 按条件 mine === generation && box.open && search.isConnected 选择处理路径；不满足时继续后续分支。
          // draw：调用绘制操作。
          if (mine === generation && box.open && search.isConnected) draw(found);
        } catch (err) { if (mine === generation && search.isConnected) status.textContent = err.message; }
      }, 160);
    });
    // search.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
    search.addEventListener("keydown", (event) => {
      // 按条件 event.isComposing 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (event.isComposing) return;
      // 按条件 ["ArrowDown", "ArrowUp"].includes(event.key) 选择处理路径；不满足时继续后续分支。
      // 按条件 event.key === "Enter" 选择处理路径；不满足时继续后续分支。
      // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
      // 按条件 choices[at] 选择处理路径；不满足时继续后续分支。
      // run：调用运行操作。
      // 按条件 event.key === "Escape" 选择处理路径；不满足时继续后续分支。
      // done：调用完成操作。
      if (["ArrowDown", "ArrowUp"].includes(event.key)) {
        // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
        event.preventDefault();
        // 更新 at；采用 (at + (event.key === "ArrowDown" ? 1 : choices.length - 1)) % Math.max(1, choices.l。
        at = (at + (event.key === "ArrowDown" ? 1 : choices.length - 1)) % Math.max(1, choices.length);
        // mark：调用标记操作。
        mark();
      } else if (event.key === "Enter") { event.preventDefault(); if (choices[at]) run(choices[at]); }
      else if (event.key === "Escape") { event.preventDefault(); done(null); }
    });
    // box.append：把子节点加入当前容器。
    box.append(search, results, status);
    // draw：调用绘制操作。
    draw();
    // setTimeout：调用设置超时操作。
    // 回调：在调用或事件触发时处理下方逻辑。
    setTimeout(() => search.focus());
  }, "palette");
}

// initPanelResize：在调用或事件触发时处理下方逻辑。
function initPanelResize() {
  // 逐项遍历 [ ["side", "--sidebar-width", 210, 420, 1], ["drawer", "--drawer-width", 340, 900, ；读取成员值。
  // id：id；此处为 undefined（没有显式提供值）。 prop：prop；此处为 undefined（没有显式提供值）。 min：最小；此处为 undefined（没有显式提供值）。 max：最大；此处为 unde
  // fined（没有显式提供值）。 direction：direction；此处为 undefined（没有显式提供值）。
  for (const [id, prop, min, max, direction] of [
    ["side", "--sidebar-width", 210, 420, 1], ["drawer", "--drawer-width", 340, 900, -1],
  ]) {
    // panel：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 $ 的结果。 handle：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const panel = $(id), handle = el("div", `resize-handle resize-${id}`);
    // 更新 handle.tabIndex；采用 0。
    handle.tabIndex = 0;
    // handle.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    handle.setAttribute("role", "separator");
    // handle.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    handle.setAttribute("aria-label", `Resize ${id === "side" ? "sessions sidebar" : "details panel"}`);
    // handle.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    handle.setAttribute("aria-orientation", "vertical");
    // set：设置；此处为 可重复调用的函数，函数体在调用时才执行。
    // 设置：在调用或事件触发时处理下方逻辑。 参数：size＝当前大小；save＝保存。
    const set = (size, save = true) => {
      // reading：reading；此处为 调用 readingPosition 的结果。
      const reading = readingPosition();
      // limit：本次操作上限；此处为 按 id === "drawer" 选择候选值。
      const limit = id === "drawer" ? Math.min(max, innerWidth - 350) : max;
      // 更新 size；采用 调用 Math.round 的结果。
      size = Math.round(Math.max(min, Math.min(limit, size)));
      // $("app").style.setProperty：调用设置Property操作。
      $("app").style.setProperty(prop, `${size}px`);
      // handle.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      handle.setAttribute("aria-valuemin", String(min));
      // handle.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      handle.setAttribute("aria-valuemax", String(Math.max(min, limit)));
      // handle.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      handle.setAttribute("aria-valuenow", String(size));
      // 按条件 save 选择处理路径；不满足时继续后续分支。
      // keep：调用保留操作。
      if (save) keep(`freehand.${id}Width`, size);
      // restoreReading：调用恢复Reading操作。
      restoreReading(reading);
    };
    // stored：读取已存值的函数或已存数据；此处为 调用 recall 的结果。
    const stored = recall(`freehand.${id}Width`, null);
    // 按条件 typeof stored === "number" 选择处理路径；不满足时继续后续分支。
    // set：更新映射或指定状态。
    if (typeof stored === "number") set(stored, false);
    else {
      // handle.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      handle.setAttribute("aria-valuemin", String(min));
      // handle.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      handle.setAttribute("aria-valuemax", String(max));
      // handle.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      handle.setAttribute("aria-valuenow", String(id === "side" ? 264 : 500));
    }
    // handle.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
    handle.addEventListener("pointerdown", (event) => {
      // 按条件 event.button !== 0 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (event.button !== 0) return;
      // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
      event.preventDefault();
      // start：起始位置或起始状态；此处为 event.clientX。 width：可用显示宽度；此处为 panel.getBoundingClientRect().width。
      const start = event.clientX, width = panel.getBoundingClientRect().width;
      // handle.setPointerCapture：调用设置Pointer冻结操作。
      handle.setPointerCapture(event.pointerId);
      // document.body.classList.add：把成员加入去重集合。
      document.body.classList.add("resizing");
      // move：move；此处为 可重复调用的函数，函数体在调用时才执行。
      // move：在调用或事件触发时处理下方逻辑。 参数：e＝当前事件或异常。
      const move = (e) => set(width + direction * (e.clientX - start));
      // end：结束位置；此处为 可重复调用的函数，函数体在调用时才执行。
      // 结束：在调用或事件触发时处理下方逻辑。
      const end = () => {
        // document.body.classList.remove：调用移除操作。
        document.body.classList.remove("resizing");
        // handle.removeEventListener：移除事件处理器，避免重复响应或资源泄漏。
        handle.removeEventListener("pointermove", move);
        // handle.removeEventListener：移除事件处理器，避免重复响应或资源泄漏。
        handle.removeEventListener("lostpointercapture", end);
      };
      // handle.addEventListener：注册事件处理器，事件发生时才运行回调。
      handle.addEventListener("pointermove", move);
      // handle.addEventListener：注册事件处理器，事件发生时才运行回调。
      handle.addEventListener("lostpointercapture", end);
    });
    // handle.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
    handle.addEventListener("keydown", (event) => {
      // 按条件 !["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key) 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
      // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
      event.preventDefault();
      // set：更新映射或指定状态。
      set(event.key === "Home" ? min : event.key === "End" ? max
        : panel.getBoundingClientRect().width + (event.key === "ArrowLeft" ? -20 : 20) * direction);
    });
    // handle.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    handle.addEventListener("dblclick", () => {
      // reading：reading；此处为 调用 readingPosition 的结果。
      const reading = readingPosition();
      // $("app").style.removeProperty：调用移除Property操作。
      $("app").style.removeProperty(prop);
      // keep：调用保留操作。
      keep(`freehand.${id}Width`, null);
      // handle.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      handle.setAttribute("aria-valuenow", String(Math.round(panel.getBoundingClientRect().width)));
      // restoreReading：调用恢复Reading操作。
      restoreReading(reading);
    });
    // panel.append：把子节点加入当前容器。
    panel.append(handle);
  }
  // reading：reading；此处为 null。
  let reading = null;
  // log.addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。
  // 更新 reading；采用 调用 readingPosition 的结果。
  log.addEventListener("scroll", () => { reading = readingPosition(); }, { passive: true });
  // log.addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。
  log.addEventListener("load", () => restoreReading(reading), true);
  // log.addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
  log.addEventListener("click", (event) => {
    // summary：摘要或简要状态；此处为 调用 event.target.closest 的结果。
    const summary = event.target.closest("summary");
    // 按条件 summary 选择处理路径；不满足时继续后续分支。
    if (summary) {
      // before：变更前的状态；此处为 调用 readingPosition 的结果。 fold：fold；此处为 summary.parentElement。
      const before = readingPosition(), fold = summary.parentElement;
      // requestAnimationFrame：把下一次绘制安排到浏览器帧周期。
      // 回调：在调用或事件触发时处理下方逻辑。
      // 更新 reading；采用 调用 readingPosition 的结果。
      requestAnimationFrame(() => {
        // restoreReading：调用恢复Reading操作。
        restoreReading(before); reading = readingPosition();
        // 按条件 fold.open 选择处理路径；不满足时继续后续分支。
        if (fold.open) {                              // only what the person opened: live work is never animated
          // fold.classList.add：把成员加入去重集合。
          fold.classList.add("unfolding");
          // setTimeout：调用设置超时操作。
          // 回调：在调用或事件触发时处理下方逻辑。
          setTimeout(() => fold.classList.remove("unfolding"), 260);
        }
      });
    }
  }, true);
  // resized：resized；此处为 创建 ResizeObserver 实例。
  // 回调：在调用或事件触发时处理下方逻辑。
  // restoreReading：调用恢复Reading操作。
  // 更新 reading；采用 调用 readingPosition 的结果。
  const resized = new ResizeObserver(() => { restoreReading(reading); reading = readingPosition(); });
  // resized.observe：调用通知观察器操作。
  resized.observe(log);
}

// ---- state: the header, the composer's bar ------------------------------------------------------------------------
// One button: send; while the model works and the input is empty, stop. With something typed it sends that to the
// model as it works (steering it where the service can, else for its next step).
// 绘制发送Button：在调用或事件触发时处理下方逻辑。
function drawSendButton() {
  // busy：busy；此处为 调用 Boolean 的结果。
  const busy = Boolean(view.state && view.state.busy);
  // stopping：stopping；此处为 调用 Boolean 的结果。
  const stopping = Boolean(busy && view.state && view.state.stopping);
  // typed：typed；此处为 调用 Boolean 的结果。
  const typed = Boolean($("input").value.trim() || view.images.length || view.files.length
                        || pendingAttachments().length);
  // stop：停止；此处为 busy && !typed。
  const stop = busy && !typed;
  // send：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 $ 的结果。
  const send = $("send");
  // 更新 send.disabled；采用 (stop && stopping) || Boolean(pendingAttachments().length)。
  send.disabled = (stop && stopping) || Boolean(pendingAttachments().length);
  // send.classList.toggle：调用toggle操作。
  send.classList.toggle("stopping", stop && stopping);
  // send.classList.toggle：调用toggle操作。
  send.classList.toggle("empty", !busy && !typed);
  // 按条件 send.classList.contains("stop") !== stop || !send.firstChild 选择处理路径；不满足时继续后续分支。
  if (send.classList.contains("stop") !== stop || !send.firstChild) {
    // send.classList.toggle：调用toggle操作。
    send.classList.toggle("stop", stop);
    // send.replaceChildren：替换容器内容，避免旧节点残留。
    send.replaceChildren(icon(stop ? "stop" : "send"));
  }
  // 更新 send.title；采用 按 stop 选择候选值。
  send.title = stop ? (stopping ? "Stopping…" : "Stop (Esc)")
    : busy ? "Steer (Enter)"
      : view.state && view.state.elsewhere ? "The model works on this session elsewhere; send once it is done"
        : "Send (Enter)";
  // send.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  send.setAttribute("aria-label", stop ? (stopping ? "Stopping…" : "Stop") : "Send");
}
// 绘制Stopping：在调用或事件触发时处理下方逻辑。
function drawStopping() {
  // State refreshes must use the same label path as tool events, not overwrite a model-provided description.
  // tick：调用tick操作。
  tick();
  // drawSendButton：调用绘制发送Button操作。
  drawSendButton();
  // hint：调用提示操作。
  hint();
}
// 设置Stopping：在调用或事件触发时处理下方逻辑。 参数：on＝响应。
function setStopping(on) {
  // 按条件 !view.state 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!view.state) return;
  // 更新 view.state；采用 按字段组织的对象。
  view.state = { ...view.state, stopping: Boolean(on && view.state.busy) };
  // drawStopping：调用绘制Stopping操作。
  drawStopping();
}
// 设置状态：在调用或事件触发时处理下方逻辑。 参数：state＝当前状态。
function setState(state) {
  // 更新 view.state；采用 state。
  view.state = state;
  // 按条件 syncModels() && state 选择处理路径；不满足时继续后续分支。
  // prefetchModels：调用prefetch模型操作。
  if (syncModels() && state) prefetchModels();
  // syncWaiting：调用syncWaiting操作。
  syncWaiting(state);
  // queueMicrotask：调用队列Microtask操作。
  // 回调：在调用或事件触发时处理下方逻辑。
  queueMicrotask(() => dispatchEvent(new Event("freehand-state")));   // workspace tools follow the current session
  // busy：busy；此处为 调用 atWork 的结果。
  const busy = atWork(state);
  // 按条件 !$("title").isContentEditable 选择处理路径；不满足时继续后续分支。
  if (!$("title").isContentEditable) {                // being renamed: what the person types stays
    // 更新 $("title").textContent；采用 state?.title || (document.documentElement.lang === "zh-CN" ? "新建会话" : "New conv
    // ersa。
    $("title").textContent = state?.title || (document.documentElement.lang === "zh-CN" ? "新建会话" : "New conversation");
  }
  // $("title").classList.toggle：调用toggle操作。
  $("title").classList.toggle("archived", Boolean(state && state.archived));
  // drawTitle：调用绘制标题操作。
  drawTitle();
  // drawStopping：调用绘制Stopping操作。
  drawStopping();
  // how long the turn has run, from when it started (the server knows; a page opened mid-turn does not)
  // 按条件 busy && state.since 选择处理路径；不满足时继续后续分支。
  // 更新 view.turnStart；采用 state.since * 1000。
  if (busy && state.since) view.turnStart = state.since * 1000;
  // setWorking：调用设置Working操作。
  setWorking(busy);
  // $("composer").classList.toggle：调用toggle操作。
  $("composer").classList.toggle("busy", busy);
  // 更新 $("crumb").textContent；采用 按 state 选择候选值。
  $("crumb").textContent = state ? (state.project === null ? "No project" : baseName(state.project || state.cwd)) : "";
  // 更新 $("crumb").title；采用 state?.cwd || ""。
  $("crumb").title = state?.cwd || "";
  // drawModel：调用绘制模型操作。
  drawModel();
  // 更新 $("more").disabled；采用 !state。
  $("more").disabled = !state;
  // 按条件 state 选择处理路径；不满足时继续后续分支。
  // $("new").removeAttribute：移除不再适用的节点属性。
  // $("new").setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  if (state) $("new").removeAttribute("aria-current"); else $("new").setAttribute("aria-current", "page");
  // 按条件 !state 选择处理路径；不满足时继续后续分支。
  // setChanges：调用设置变更操作。
  // hint：调用提示操作。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!state) { setChanges(null); hint(); return; }
  // hint：调用提示操作。
  hint();
}

// The tab's title: the session's, after a mark while a session works (● ) or one finished unseen (✓ ).
// 绘制标题：在调用或事件触发时处理下方逻辑。
function drawTitle() {
  // st：当前状态；此处为 view.state。
  const st = view.state;
  // rows：屏幕行数或展示行集合；此处为 调用 sessionGroups(view.overview).flatMap 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
  const rows = sessionGroups(view.overview).flatMap((p) => p.sessions);
  // looking：looking；此处为 可重复调用的函数，函数体在调用时才执行。
  // looking：在调用或事件触发时处理下方逻辑。 参数：id＝id。
  const looking = (id) => id === view.session && !document.hidden;
  // the open session by its live state: its row is only as fresh as the last overview
  // busy：busy；此处为 atWork(st) || rows.some((r) => r.busy && r.id !== view.session)。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：r＝当前记录或红色通道。
  const busy = atWork(st) || rows.some((r) => r.busy && r.id !== view.session);
  // unseen：unseen；此处为 调用 rows.some 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：r＝当前记录或红色通道。
  const unseen = rows.some((r) => !r.busy && r.id in seen && r.updated > seen[r.id] + 1 && !looking(r.id));
  // 更新 document.title；采用 (busy ? "● " : unseen ? "✓ " : "") + (st && st.title ? `${st.title} · Freehand` : "。
  document.title = (busy ? "● " : unseen ? "✓ " : "") + (st && st.title ? `${st.title} · Freehand` : "Freehand");
}

// The model and the effort of this session. Before there is one: those a session started here would get, or those
// chosen for it (kept here, and set once the first message makes the session).
// A model's name as people say it: "claude-opus-5-5" is Claude Opus 5.5, a gateway's prefix ("acme-dev-anthropic-")
// and a date suffix dropped. The full name stays in the chip's tooltip and in the picker.
// 模型标签：在调用或事件触发时处理下方逻辑。 参数：id＝id。
function modelLabel(id) {
  // name：当前名称；此处为 调用 String(id || "").split("/").pop 的结果。
  let name = String(id || "").split("/").pop();
  // 按条件 /^o\d/i.test(name) 选择处理路径；不满足时继续后续分支。
  // 返回 name，本次函数调用到此结束。
  if (/^o\d/i.test(name)) return name;                                   // o3, o4-mini: their own spelling
  // family：系列；此处为 调用 name.match 的结果。
  const family = name.match(/(claude|gpt|gemini|deepseek|qwen|kimi|grok|llama|mistral|glm|o\d)(?=[-.\d]|$)/i);
  // 按条件 family 选择处理路径；不满足时继续后续分支。
  // 更新 name；采用 调用 name.slice 的结果。
  if (family) name = name.slice(family.index);
  // 更新 name；采用 调用 name.replace 的结果。
  name = name.replace(/-(\d{8}|\d{4}-\d{2}-\d{2}|latest|preview)$/i, "");
  // words：单词集合；此处为 调用 name.split("-").filter 的结果。
  const words = name.split("-").filter(Boolean);
  // out：逐步构建的输出；此处为 空数组。
  const out = [];
  // 逐项遍历 words；读取成员值。
  // word：当前单词；此处为 undefined（没有显式提供值）。
  for (const word of words) {
    // prev：前值；此处为 out[out.length - 1]。
    const prev = out[out.length - 1];
    // 按条件 /^\d{1,2}$/.test(word) && prev && /(^|\D)\d{1,2}$/.test(prev) && !/^gpt$/i.test(pre 选择处理路径；不满足时继续后续分支。
    // out.push：按顺序保存新项。
    if (/^\d{1,2}$/.test(word) && prev && /(^|\D)\d{1,2}$/.test(prev) && !/^gpt$/i.test(prev)) {
      // 更新 out[out.length - 1]；采用 "." + word。
      out[out.length - 1] += "." + word;                                   // opus-4-1 is 4.1, k2-0905 a date
    } else out.push(word);
  }
  // brand：品牌；此处为 按字段组织的对象。
  const brand = { gpt: "GPT", glm: "GLM", deepseek: "DeepSeek", qwen: "Qwen" };
  // label：用于显示的简短标签；此处为 调用 out.map((w, i) => i === 0 && /^o\d/i.test(w) ? w.toLowerCase() : i === 0 && brand[w 的结果
  // 。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：w＝当前宽度或等待对象；i＝当前遍历位置。
  const label = out.map((w, i) => i === 0 && /^o\d/i.test(w) ? w.toLowerCase()
    : i === 0 && brand[w.toLowerCase()] ? brand[w.toLowerCase()]
    : /^gpt$/i.test(out[i - 1] || "") && /^\d/.test(w) ? w : w.charAt(0).toUpperCase() + w.slice(1)).join(" ")
    .replace(/^GPT (\d)/, "GPT-$1");
  // 返回 label || String(id || "")，本次函数调用到此结束。
  return label || String(id || "");
}

// where a model's name comes from, when a gateway puts its own word before it: "acme" for
// acme-gpt-6.1-sol. Two services offering a model of one name are told apart by it.
// 模型来源：在调用或事件触发时处理下方逻辑。 参数：id＝id。
function modelSource(id) {
  // name：当前名称；此处为 调用 String(id || "").split("/").pop 的结果。
  const name = String(id || "").split("/").pop();
  // family：系列；此处为 调用 name.match 的结果。
  const family = name.match(/(claude|gpt|gemini|deepseek|qwen|kimi|grok|llama|mistral|glm|o\d)(?=[-.\d]|$)/i);
  // prefix：前缀；此处为 按 family 选择候选值。
  const prefix = family ? name.slice(0, family.index).replace(/[-_.]+$/, "") : "";
  // 返回 prefix.split(/[-_.]/)[0] || (id.includes("/") ? id.split("/")[0] : "")，本次函数调用到此结束。
  return prefix.split(/[-_.]/)[0] || (id.includes("/") ? id.split("/")[0] : "");
}

// Discovery replaces the list as a whole. Count once per list, never on a filtered subset of its rows.
// multipleSources：multipleSources；此处为 创建 WeakMap 实例。
const multipleSources = new WeakMap();
// 是否包含MultipleSources：在调用或事件触发时处理下方逻辑。 参数：models＝模型列表。
function hasMultipleSources(models) {
  // 按条件 !models?.length 选择处理路径；不满足时继续后续分支。
  // 返回 false，本次函数调用到此结束。
  if (!models?.length) return false;
  // 按条件 !multipleSources.has(models) 选择处理路径；不满足时继续后续分支。
  if (!multipleSources.has(models)) {
    // sources：sources；此处为 创建 Set 实例。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：id＝id。
    const sources = new Set(models.map((id) => modelSource(id).toLowerCase()).filter(Boolean));
    // multipleSources.set：更新映射或指定状态。
    multipleSources.set(models, sources.size > 1);
  }
  // 返回 调用 multipleSources.get 的结果，本次函数调用到此结束。
  return multipleSources.get(models);
}

// Search the full origin even when a single source makes the prefix redundant on screen.
// 模型来源：在调用或事件触发时处理下方逻辑。 参数：id＝id；connection＝连接；showPrefix＝显示前缀。
function modelOrigin(id, connection, showPrefix = true) {
  // prefix：前缀；此处为 按 showPrefix 选择候选值。
  const prefix = showPrefix ? modelSource(id) : "";
  // 返回 按 prefix && connection && prefix.toLowerCase() !== connection.toLowerCase() 选择候选值，本次函数调用到此结束。
  return prefix && connection && prefix.toLowerCase() !== connection.toLowerCase()
    ? `${connection} › ${prefix}` : connection || prefix;
}

// A model's brand icon before its name: Claude's spark, OpenAI's mark. The server works out which (modelicons.py,
// from public catalogs, not a list here); names are asked for in one batch and kept for the page's life.
// modelIcons：模型图标；此处为 创建 Map 实例。
const modelIcons = new Map();                         // name -> icon ("" for none), once answered
// iconsWanted：图标期望值；此处为 创建 Set 实例。 iconWaiters：图标Waiters；此处为 创建 Set 实例。
const iconsWanted = new Set(), iconWaiters = new Set();
// iconsAsking：图标Asking；此处为 false。
let iconsAsking = false;
// want图标：在调用或事件触发时处理下方逻辑。 参数：names＝名称集合；redraw＝重绘。
function wantIcons(names, redraw) {
  // names.forEach：调用用于Each操作。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
  // 按条件 n && !modelIcons.has(n) 选择处理路径；不满足时继续后续分支。
  // iconsWanted.add：把成员加入去重集合。
  names.forEach((n) => { if (n && !modelIcons.has(n)) iconsWanted.add(n); });
  // 按条件 !iconsWanted.size 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!iconsWanted.size) return;
  // 按条件 redraw 选择处理路径；不满足时继续后续分支。
  // iconWaiters.add：把成员加入去重集合。
  if (redraw) iconWaiters.add(redraw);
  // 按条件 iconsAsking 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (iconsAsking) return;
  // 更新 iconsAsking；采用 true。
  iconsAsking = true;
  // queueMicrotask：调用队列Microtask操作。
  // 回调：在调用或事件触发时处理下方逻辑。
  queueMicrotask(async () => {
    // asked：用户请求；此处为 有序数组。
    const asked = [...iconsWanted];
    // iconsWanted.clear：清空已处理状态。
    iconsWanted.clear();
    // data：本次读写的数据；此处为 等待 api("/api/model-icons", { models: asked }).catch(() => ({})) 完成后的结果。
    // 回调：在调用或事件触发时处理下方逻辑。
    const data = await api("/api/model-icons", { models: asked }).catch(() => ({}));
    // asked.forEach：调用用于Each操作。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
    asked.forEach((n) => modelIcons.set(n, (data.icons && data.icons[n]) || ""));
    // 更新 iconsAsking；采用 false。
    iconsAsking = false;
    // waiting：waiting；此处为 有序数组。
    const waiting = [...iconWaiters];
    // iconWaiters.clear：清空已处理状态。
    iconWaiters.clear();
    // waiting.forEach：调用用于Each操作。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：f＝当前文件句柄或回调。
    waiting.forEach((f) => f());
    // wantIcons：调用want图标操作。
    wantIcons([]);                                    // what was asked for meanwhile
  });
}

// 模型Logo：在调用或事件触发时处理下方逻辑。 参数：name＝当前名称；redraw＝重绘。
function modelLogo(name, redraw) {
  // 按条件 !modelIcons.has(name) 选择处理路径；不满足时继续后续分支。
  // wantIcons：调用want图标操作。
  // 返回 null，本次函数调用到此结束。
  if (!modelIcons.has(name)) { wantIcons([name], redraw); return null; }
  // slug：规范化名称；此处为 调用 modelIcons.get 的结果。
  const slug = modelIcons.get(name);
  // 按条件 !slug 选择处理路径；不满足时继续后续分支。
  // 返回 null，本次函数调用到此结束。
  if (!slug) return null;
  // a one-colour mark takes the text's colour (light and dark themes); a coloured one keeps its own
  // logo：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const logo = el("span", slug.endsWith("-color") ? "model-logo" : "model-logo mono");
  // logo.style.setProperty：调用设置Property操作。
  logo.style.setProperty("--logo", `url("/api/model-icons/${encodeURIComponent(slug)}.svg")`);
  // logo.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  logo.setAttribute("aria-hidden", "true");
  // 返回 logo，本次函数调用到此结束。
  return logo;
}

// 模型名称：在调用或事件触发时处理下方逻辑。 参数：name＝当前名称；text＝当前文本。
function modelName(name, text) {
  // span：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const span = el("span", "name");
  // logo：logo；此处为 按 name 选择候选值。
  // 回调：在调用或事件触发时处理下方逻辑。
  // 按条件 span.isConnected 选择处理路径；不满足时继续后续分支。
  // span.prepend：调用prepend操作。
  const logo = name ? modelLogo(name, () => { if (span.isConnected) span.prepend(modelLogo(name) || ""); }) : null;
  // 按条件 logo 选择处理路径；不满足时继续后续分支。
  // span.append：把子节点加入当前容器。
  if (logo) span.append(logo);
  // span.append：把子节点加入当前容器。
  span.append(text);
  // 返回 span，本次函数调用到此结束。
  return span;
}

// The service beside Settings. Where it reports what is left of a plan (/api/workbench/limits), a ring shows its
// shortest limit and hovering lists them all; a service that reports nothing is a name only.
// serviceLimits：服务额度；此处为 按字段组织的对象。
const serviceLimits = { name: null, item: null, at: 0, asking: false, drawn: "" };
// 上限名称：在调用或事件触发时处理下方逻辑。 参数：w＝当前宽度或等待对象。
function limitName(w) {
  // 返回 按 w.minutes >= 10080 选择候选值，本次函数调用到此结束。
  return w.minutes >= 10080 ? "Weekly limit" : w.minutes >= 1440 ? `${Math.round(w.minutes / 1440)}-day limit`
    : w.minutes ? `${Math.round(w.minutes / 60)}h limit` : "Limit";
}
// resets内部：在调用或事件触发时处理下方逻辑。 参数：t＝当前文本片段或时间值。
function resetsIn(t) {
  // mins：mins；此处为 调用 Math.max 的结果。 d：当前目录或记录；此处为 调用 Math.floor 的结果。
  const mins = Math.max(0, Math.round((t * 1000 - Date.now()) / 60000)), d = Math.floor(mins / 1440);
  // h：会话根目录或当前句柄；此处为 调用 Math.floor 的结果。 m：当前元数据或正则匹配结果；此处为 mins % 60。
  const h = Math.floor(mins % 1440 / 60), m = mins % 60;
  // 返回 按变量插值得到的文本，本次函数调用到此结束。
  return `Resets in ${d ? `${d}d ${h}h` : h ? `${h}h ${m}m` : `${m}m`}`;
}
// paint服务：在调用或事件触发时处理下方逻辑。
function paintService() {
  // name：当前名称；此处为 serviceLimits.name。 item：当前条目；此处为 serviceLimits.item。 node：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 $ 的结
  // 果。 card：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 $ 的结果。
  const name = serviceLimits.name, item = serviceLimits.item, node = $("service"), card = $("service-card");
  // windows：windows；此处为 按 item && item.state === "ok" 选择候选值。
  const windows = item && item.state === "ok" ? item.windows : [];
  // left：左侧内容或剩余量；此处为 可重复调用的函数，函数体在调用时才执行。
  // left：在调用或事件触发时处理下方逻辑。 参数：w＝当前宽度或等待对象。
  const left = (w) => Math.round(100 - w.used_percent);
  // ring：ring；此处为 可重复调用的函数，函数体在调用时才执行。
  // ring：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
  const ring = (n) => {
    // mark：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const mark = el("span", "quota-ring" + (n <= 10 ? " low" : ""));
    // mark.style.setProperty：调用设置Property操作。
    mark.style.setProperty("--left", String(n));
    // 返回 mark，本次函数调用到此结束。
    return mark;
  };
  // the button is rebuilt only when what it shows changed: one rebuilt under the pointer loses the click in progress
  // drawn：drawn；此处为 调用 JSON.stringify 的结果。
  const drawn = JSON.stringify([name, windows.map(left)]);
  // 按条件 drawn !== serviceLimits.drawn 选择处理路径；不满足时继续后续分支。
  if (drawn !== serviceLimits.drawn) {
    // 更新 serviceLimits.drawn；采用 drawn。
    serviceLimits.drawn = drawn;
    // 更新 $("service-wrap").hidden；采用 !name。
    $("service-wrap").hidden = !name;
    // node.replaceChildren：替换容器内容，避免旧节点残留。
    node.replaceChildren(el("span", "name", name || ""));
    // 更新 node.title；采用 按 windows.length 选择候选值。
    node.title = windows.length ? "" : "The service this conversation uses";
    // the shortest window is the one a long task runs into first: of five hours and a week, the five hours
    // first：首项或首次处理标记；此处为 [...windows].sort((a, b) => (a.minutes || Infinity) - (b.minutes || Infinity))[0]。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：a＝第一个操作数或当前对象；b＝第二个操作数或当前对象。
    const first = [...windows].sort((a, b) => (a.minutes || Infinity) - (b.minutes || Infinity))[0];
    // 按条件 first 选择处理路径；不满足时继续后续分支。
    // node.prepend：调用prepend操作。
    if (first) node.prepend(ring(left(first)));
  }
  // 更新 card.hidden；采用 !windows.length。
  card.hidden = !windows.length;
  // 按条件 !windows.length 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!windows.length) return;
  // card.replaceChildren：替换容器内容，避免旧节点残留。
  card.replaceChildren(el("b", "", item.plan ? `${name} · ${item.plan}` : name));
  // 逐项遍历 windows；读取成员值。
  // w：当前宽度或等待对象；此处为 undefined（没有显式提供值）。
  for (const w of windows) {
    // row：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const row = el("span", "row");
    // row.append：把子节点加入当前容器。
    row.append(ring(left(w)), el("span", "what", limitName(w)), el("span", "left", `${left(w)}% left`));
    // card.append：把子节点加入当前容器。
    card.append(row);
    // 按条件 w.resets_at 选择处理路径；不满足时继续后续分支。
    // card.append：把子节点加入当前容器。
    if (w.resets_at) card.append(el("span", "when", resetsIn(w.resets_at)));
  }
}
// 绘制服务：在调用或事件触发时处理下方逻辑。 参数：name＝当前名称；fresh＝强制刷新。
async function drawService(name, fresh = false) {
  // changed：是否发生变化；此处为 name !== serviceLimits.name。
  const changed = name !== serviceLimits.name;
  // 按条件 changed 选择处理路径；不满足时继续后续分支。
  // Object.assign：调用assign操作。
  if (changed) Object.assign(serviceLimits, { name, item: null, at: 0 });
  // paintService：调用paint服务操作。
  paintService();
  // asked when the service changes and again when looked at, at most once a minute (the server keeps it that long)
  // 按条件 !name || serviceLimits.asking || !(changed || (fresh && Date.now() - serviceLimits. 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!name || serviceLimits.asking || !(changed || (fresh && Date.now() - serviceLimits.at > 60000))) return;
  // 更新 serviceLimits.asking；采用 true。
  serviceLimits.asking = true;
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  // 更新 serviceLimits.asking；采用 false。
  try {
    // found：查询或匹配结果；此处为 等待 api("/api/workbench/limits") 完成后的结果。
    const found = await api("/api/workbench/limits");
    // 按条件 name !== serviceLimits.name 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (name !== serviceLimits.name) return;
    // 更新 serviceLimits.item；采用 (found.items || []).find((item) => item.service === name) || null。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：item＝当前条目。
    serviceLimits.item = (found.items || []).find((item) => item.service === name) || null;
    // 更新 serviceLimits.at；采用 调用 Date.now 的结果。
    serviceLimits.at = Date.now();
    // paintService：调用paint服务操作。
    paintService();
  } catch { /* the name stays; a ring that cannot be read is not drawn */ } finally { serviceLimits.asking = false; }
}

// 绘制模型：在调用或事件触发时处理下方逻辑。
function drawModel() {
  // from：来自；此处为 view.state || (view.overview && view.overview.ready ? view.overview : {})。
  const from = view.state || (view.overview && view.overview.ready ? view.overview : {});
  // chip：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 $ 的结果。
  const chip = $("model");
  // what was chosen while the model works shows as what the next message gets
  // next：下一项；此处为 (view.state ? view.state.pending : view.next) || {}。
  const next = (view.state ? view.state.pending : view.next) || {};
  // model：模型标识；此处为 next.model || from.model || ""。 effort：推理强度；此处为 next.reasoning_effort || from.reasoning_effort。
  const model = next.model || from.model || "", effort = next.reasoning_effort || from.reasoning_effort;
  // chip.replaceChildren：替换容器内容，避免旧节点残留。
  chip.replaceChildren(modelName(model, modelLabel(model)));
  // source：原始来源；此处为 调用 modelOrigin 的结果。
  const source = modelOrigin(model, pickerName(), hasMultipleSources(view.models));
  // 按条件 source 选择处理路径；不满足时继续后续分支。
  // chip.append：把子节点加入当前容器。
  if (source) chip.append(el("span", "source raw", source));
  // offered：当前服务或界面允许选择的候选值；此处为 调用 effortsFor 的结果。
  const offered = effortsFor(model);
  // 按条件 effort && offered.length 选择处理路径；不满足时继续后续分支。
  // chip.append：把子节点加入当前容器。
  if (effort && offered.length) chip.append(el("span", "effort", effortName(effort, offered)));
  // 更新 chip.title；采用 调用 [model, source, !(next.model || next.reasoning_effort) ? "Model and reasoning effor 的结果。
  chip.title = [model, source, !(next.model || next.reasoning_effort) ? "Model and reasoning effort"
    : view.state ? "Set when the model is done, for your next message" : "For the session your message starts",
  view.state?.account || ""].filter(Boolean).join("\n");          // which key and endpoint: asked, not always said
  // chip.append：把子节点加入当前容器。
  chip.append(icon("down"));
  // whose plan or key the open conversation uses (or a new one would), beside Settings where it is changed
  // drawService：调用绘制服务操作。
  drawService(from.service || "");
  // 更新 chip.hidden；采用 !from.model。
  chip.hidden = !from.model;
}

// 提示：在调用或事件触发时处理下方逻辑。
function hint() {
  // busy：busy；此处为 view.state && view.state.busy。
  const busy = view.state && view.state.busy;
  // stopping：stopping；此处为 busy && view.state && view.state.stopping。
  const stopping = busy && view.state && view.state.stopping;
  // left：左侧内容或剩余量；此处为 按 stopping 选择候选值。
  const left = stopping ? "Stopping…"
    : busy ? (view.state && view.state.steer ? `Enter steers · ${MOD}Enter queues · Esc stops`
      : `Enter sends for the next step · ${MOD}Enter queues · Esc stops`)
    : view.state && view.state.elsewhere ? "Working in another Freehand window or terminal: followed here as it goes"
      : `Enter sends · ${MOD}Enter queues · Shift+Enter new line`;
  // $("hint").replaceChildren：替换容器内容，避免旧节点残留。
  $("hint").replaceChildren(el("span", "", left));
}

// ---- the sidebar --------------------------------------------------------------------------------------------------
// Projects past the first few dozen, and the sessions of a project past its first few dozen, are asked for when the
// person asks to see them ("Show more"): the list is complete, and what is polled stays small.
// 加载Overview：在调用或事件触发时处理下方逻辑。 参数：cwd＝命令执行的工作目录；current＝判断异步结果是否仍属于当前页面的函数或当前值。
// 回调：在调用或事件触发时处理下方逻辑。
async function loadOverview(cwd, current = () => true) {
  // req：当前请求；此处为 loadOverview.req = (loadOverview.req || 0) + 1。
  const req = (loadOverview.req = (loadOverview.req || 0) + 1);
  // where：目标位置；此处为 按 cwd === undefined 选择候选值。
  const where = cwd === undefined ? view.cwd : cwd;
  // query：查询参数或搜索文本；此处为 创建 URLSearchParams 实例。
  const query = new URLSearchParams();
  // 按条件 where === null 选择处理路径；不满足时继续后续分支。
  // query.set：更新映射或指定状态。
  // 按条件 where 选择处理路径；不满足时继续后续分支。
  if (where === null) query.set("no_project", "1");
  else if (where) query.set("cwd", where);
  // 按条件 view.projectsShown 选择处理路径；不满足时继续后续分支。
  // query.set：更新映射或指定状态。
  if (view.projectsShown) query.set("projects", String(view.projectsShown));
  // 按条件 view.unfolded.size 选择处理路径；不满足时继续后续分支。
  // query.set：更新映射或指定状态。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
  if (view.unfolded.size) query.set("all", [...view.unfolded].filter((p) => p !== null).join("\n"));
  // 按条件 view.unfolded.has(null) 选择处理路径；不满足时继续后续分支。
  // query.set：更新映射或指定状态。
  if (view.unfolded.has(null)) query.set("all_no_project", "1");
  // data：本次读写的数据；此处为 等待 api("/api/state" + (String(query) ? `?${query}` : "")) 完成后的结果。
  const data = await api("/api/state" + (String(query) ? `?${query}` : ""));
  // 按条件 req !== loadOverview.req || !current() 选择处理路径；不满足时继续后续分支。
  // 返回 data，本次函数调用到此结束。
  if (req !== loadOverview.req || !current()) return data;
  // noticeFinished：调用noticeFinished操作。
  noticeFinished(data);
  // 按条件 view.cwd !== data.cwd 选择处理路径；不满足时继续后续分支。
  // loadCommands：调用加载命令操作。
  if (view.cwd !== data.cwd) loadCommands(data.cwd);
  // previousName：上次名称；此处为 调用 pickerName 的结果。
  const previousName = pickerName();
  // 更新 view.overview；采用 data。
  view.overview = data;
  // 按条件 view.next?.model && view.next.models_scope !== data.models_scope 选择处理路径；不满足时继续后续分支。
  if (view.next?.model && view.next.models_scope !== data.models_scope) {
    delete view.next.model;                          // a draft's model belongs to the connection it was picked on
    delete view.next.models_scope;
    // keep：调用保留操作。
    keep("next", view.next);
  }
  // syncModels：调用sync模型操作。
  syncModels();
  // moved：moved；此处为 view.cwd !== data.cwd。
  const moved = view.cwd !== data.cwd;
  // 更新 view.cwd；采用 data.cwd。
  view.cwd = data.cwd;
  // 按条件 moved 选择处理路径；不满足时继续后续分支。
  // queueMicrotask：调用队列Microtask操作。
  // 回调：在调用或事件触发时处理下方逻辑。
  if (moved) queueMicrotask(() => dispatchEvent(new Event("freehand-state")));
  // 按条件 !view.models 选择处理路径；不满足时继续后续分支。
  // prefetchModels：调用prefetch模型操作。
  if (!view.models) prefetchModels();               // so the model picker opens with its list
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  // localStorage.setItem：写入当前 origin 的浏览器存储。
  try { localStorage.setItem("freehand.cwd", data.cwd); } catch { /* not kept */ }
  // applyTheme：调用apply主题操作。
  applyTheme(data.theme);
  // 按条件 !view.state || pickerName() !== previousName 选择处理路径；不满足时继续后续分支。
  // drawModel：调用绘制模型操作。
  if (!view.state || pickerName() !== previousName) drawModel();
  // 更新 $("about").textContent；采用 文本 ""。
  $("about").textContent = "";                        // the version is in Settings, About
  // drawSessions：调用绘制会话操作。
  drawSessions();
  // 返回 data，本次函数调用到此结束。
  return data;
}

// 会话分组：在调用或事件触发时处理下方逻辑。 参数：data＝本次读写的数据。
function sessionGroups(data) {
  // 返回 有序数组，本次函数调用到此结束。
  return [...(data?.no_project ? [data.no_project] : []), ...(data?.projects || [])];
}

// Sessions that worked when the sidebar was last drawn and do not now: finished, here or elsewhere. The open one
// says so itself (its turn_end); the others, with notifications on, through the system.
// noticeFinished：在调用或事件触发时处理下方逻辑。 参数：data＝本次读写的数据。
function noticeFinished(data) {
  // rows：屏幕行数或展示行集合；此处为 调用 sessionGroups(data).flatMap 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
  const rows = sessionGroups(data).flatMap((p) => p.sessions);
  // busy：busy；此处为 创建 Set 实例。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：r＝当前记录或红色通道。
  const busy = new Set(rows.filter((r) => r.busy).map((r) => r.id));
  // before：变更前的状态；此处为 view.busyIds。
  const before = view.busyIds;
  // 更新 view.busyIds；采用 busy。
  view.busyIds = busy;
  // 按条件 !before 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!before) return;
  // 逐项遍历 before；读取成员值。
  // id：id；此处为 undefined（没有显式提供值）。
  for (const id of before) {
    // row：当前行；此处为 调用 rows.find 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：r＝当前记录或红色通道。
    const row = rows.find((r) => r.id === id);
    // 按条件 !busy.has(id) && row && id !== view.session 选择处理路径；不满足时继续后续分支。
    // ended：调用结束状态操作。
    if (!busy.has(id) && row && id !== view.session) ended(id, row.title, "The model is done.");
  }
}

// The slash commands that are messages (the person's own, the project's, the skills), for the / menu.
// 加载命令：在调用或事件触发时处理下方逻辑。 参数：cwd＝命令执行的工作目录。
async function loadCommands(cwd = view.cwd) {
  // query：查询参数或搜索文本；此处为 创建 URLSearchParams 实例。
  const query = new URLSearchParams(cwd === null ? { no_project: "1" } : { cwd: cwd || "" });
  // 按条件 view.session 选择处理路径；不满足时继续后续分支。
  // query.set：更新映射或指定状态。
  if (view.session) query.set("session", view.session);
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  try {
    // 更新 view.commands；采用 (await api(`/api/commands?${query}`)).commands || []。
    view.commands = (await api(`/api/commands?${query}`)).commands || [];
  } catch {
    // 更新 view.commands；采用 空数组。
    view.commands = [];
  }
}

// SHOWN：已显示；此处为 6。
const SHOWN = 6;                                      // leave room for both conversations and projects

// Which sessions the person has seen finished, kept in this browser: a session that ends while they are elsewhere
// gets a green dot until they open it. One met for the first time counts as seen as it is.
// seen：已经遇到的标识集合；此处为 调用 () => { try { return JSON.parse(localStorage.getItem("freehand.seen") || "{}"); } c 的结果。
// 立即执行的初始化函数：建立独立作用域，避免临时变量污染全局。
// 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
// 返回 调用 JSON.parse 的结果，本次函数调用到此结束。
// 返回 按字段组织的对象，本次函数调用到此结束。
const seen = (() => { try { return JSON.parse(localStorage.getItem("freehand.seen") || "{}"); } catch { return {}; } })();
// 标记Seen：在调用或事件触发时处理下方逻辑。 参数：id＝id；at＝当前处理位置或索引。
function markSeen(id, at) {
  // 更新 seen[id]；采用 调用 Math.max 的结果。
  seen[id] = Math.max(seen[id] || 0, at || Date.now() / 1000);
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  // localStorage.setItem：写入当前 origin 的浏览器存储。
  try { localStorage.setItem("freehand.seen", JSON.stringify(seen)); } catch { /* private mode: in memory only */ }
}

// Undoing "Mark reviewed" in Activity: the time it was seen goes back to what it was (0, never, makes it unread).
// unmarkSeen：在调用或事件触发时处理下方逻辑。 参数：id＝id；at＝当前处理位置或索引。
function unmarkSeen(id, at) {
  // 更新 seen[id]；采用 at || 0。
  seen[id] = at || 0;
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  // localStorage.setItem：写入当前 origin 的浏览器存储。
  try { localStorage.setItem("freehand.seen", JSON.stringify(seen)); } catch { /* private mode: in memory only */ }
}

// what sessionRow is about to show: a session met for the first time, or open in sight, counts as seen
// unreadRow：unread行；此处为 可重复调用的函数，函数体在调用时才执行。
// unread行：在调用或事件触发时处理下方逻辑。 参数：s＝当前字符串或状态对象。
const unreadRow = (s) => !s.busy && s.id in seen && s.updated > seen[s.id] + 1
  && !(s.id === view.session && !document.hidden);

// Something left in a session's input, kept in this browser (the server does not know of it)
// 是否包含Draft：在调用或事件触发时处理下方逻辑。 参数：id＝id。
function hasDraft(id) {
  // 返回 调用 Boolean 的结果，本次函数调用到此结束。
  return Boolean((drafts[id] || "").trim() || draftImages[id]?.length || draftFiles[id]?.length);
}

// Status takes precedence over recency, so a finished or reviewed session cannot split the working ones.
// Within each status, keep pinned sessions first and otherwise retain the server's order.
// order会话：在调用或事件触发时处理下方逻辑。 参数：sessions＝会话。
function orderSessions(sessions) {
  // rank：rank；此处为 可重复调用的函数，函数体在调用时才执行。
  // rank：在调用或事件触发时处理下方逻辑。 参数：s＝当前字符串或状态对象。
  const rank = (s) => s.busy ? 0 : unreadRow(s) ? 1 : hasDraft(s.id) ? 2 : 3;
  // 返回 调用 [...sessions].sort 的结果，本次函数调用到此结束。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：a＝第一个操作数或当前对象；b＝第二个操作数或当前对象。
  return [...sessions].sort((a, b) => rank(a) - rank(b) || Number(Boolean(b.pinned)) - Number(Boolean(a.pinned)));
}

// 会话行：在调用或事件触发时处理下方逻辑。 参数：s＝当前字符串或状态对象；meta＝会话统计与状态元数据。
function sessionRow(s, meta) {
  // 按条件 !(s.id in seen) || (s.id === view.session && !document.hidden) 选择处理路径；不满足时继续后续分支。
  // markSeen：调用标记Seen操作。
  if (!(s.id in seen) || (s.id === view.session && !document.hidden)) markSeen(s.id, s.updated);
  // unread：unread；此处为 !s.busy && s.updated > seen[s.id] + 1。
  const unread = !s.busy && s.updated > seen[s.id] + 1;
  // drafted：drafted；此处为 !s.busy && !unread && hasDraft(s.id)。
  const drafted = !s.busy && !unread && hasDraft(s.id);
  // row：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const row = el("div", "row" + (s.id === view.session ? " current" : "") + (s.busy ? " busy" : "")
    + (s.pinned ? " pinned" : ""));
  // row.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  row.setAttribute("role", "button");
  // 按条件 s.id === view.session 选择处理路径；不满足时继续后续分支。
  // row.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  if (s.id === view.session) row.setAttribute("aria-current", "page");
  // row.classList.toggle：调用toggle操作。
  row.classList.toggle("unread", unread);
  // 更新 row.tabIndex；采用 0。
  row.tabIndex = 0;
  // 按条件 s.busy || unread 选择处理路径；不满足时继续后续分支。
  // 按条件 drafted 选择处理路径；不满足时继续后续分支。
  if (s.busy || unread) {
    // dot：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const dot = el("span", "dot " + (s.busy ? "working" : "unread"));
    // the sidebar is drawn again every few seconds: the flow keeps its phase from the clock, so it never jumps
    // 按条件 s.busy 选择处理路径；不满足时继续后续分支。
    // 更新 dot.style.animationDelay；采用 按变量插值得到的文本。
    if (s.busy) dot.style.animationDelay = `-${(Date.now() % 5200) / 1000}s`;
    // 更新 dot.title；采用 按 s.busy 选择候选值。
    dot.title = s.busy ? "working" : "finished since you last looked";
    // dot.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    dot.setAttribute("role", "img");
    // dot.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    dot.setAttribute("aria-label", dot.title);
    // row.append：把子节点加入当前容器。
    row.append(dot);
  } else if (drafted) {                              // in the dot's place: the dots say more, and win
    // pen：pen；此处为 调用 icon 的结果。
    const pen = icon("pencil");
    // pen.classList.add：把成员加入去重集合。
    pen.classList.add("draft");
    // pen.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    pen.setAttribute("role", "img");
    // pen.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    pen.setAttribute("aria-label", "draft in its input");
    // pen.removeAttribute：移除不再适用的节点属性。
    pen.removeAttribute("aria-hidden");
    // row.append：把子节点加入当前容器。
    row.append(pen);
  }
  // row.classList.toggle：调用toggle操作。
  row.classList.toggle("drafted", drafted);
  // more：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const more = el("button", "icon x");
  // 更新 more.type；采用 文本 "button"。
  more.type = "button";
  // more.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  more.setAttribute("aria-label", `Menu of ${s.title || "this session"}`);
  // 更新 more.dataset.menu；采用 按变量插值得到的文本。
  more.dataset.menu = `session:${s.id}`;
  // 按条件 document.querySelector(".pop") && view.menuFrom?.dataset.menu === more.dataset.menu 选择处理路径；不满足时继续后续分支。
  // more.classList.add：把成员加入去重集合。
  if (document.querySelector(".pop") && view.menuFrom?.dataset.menu === more.dataset.menu) more.classList.add("open");
  // more.append：把子节点加入当前容器。
  more.append(icon("more"));
  // more.addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
  more.addEventListener("click", (event) => {
    // event.stopPropagation：阻止事件继续向外层冒泡，避免一次操作触发两套逻辑。
    event.stopPropagation();
    // popMenu：调用popMenu操作。
    popMenu(more, sessionMenu(s.id, s.title, s, more));
  });
  // name：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const name = el("span", "name", s.title || "(no title)");
  // 按条件 s.pinned 选择处理路径；不满足时继续后续分支。
  if (s.pinned) {
    // pin：pin；此处为 调用 icon 的结果。
    const pin = icon("pin");
    // pin.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    pin.setAttribute("aria-label", "pinned");
    // pin.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    pin.setAttribute("role", "img");
    // name.prepend：调用prepend操作。
    name.prepend(pin);
  }
  // the dot already says a conversation is working: the row keeps its time rather than repeating it in words
  // row.append：把子节点加入当前容器。
  row.append(name, el("span", "meta", s.archived ? `archived · ${meta}` : meta), more);
  // open：打开；此处为 可重复调用的函数，函数体在调用时才执行。
  // 打开：在调用或事件触发时处理下方逻辑。
  const open = async () => {
    // $("app").classList.remove：调用移除操作。
    $("app").classList.remove("nav");
    // drawSideButtons：调用绘制SideButtons操作。
    drawSideButtons();
    // row.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    row.setAttribute("aria-busy", "true");
    // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
    // row.removeAttribute：移除不再适用的节点属性。
    try { await guard(openSession)(s.id); }
    finally { row.removeAttribute("aria-busy"); }
  };
  // row.addEventListener：注册事件处理器，事件发生时才运行回调。
  row.addEventListener("click", open);
  // a right-click (or the keyboard's menu key) opens the row's own menu, where a desktop app has it
  // row.addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
  row.addEventListener("contextmenu", (event) => {
    // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
    event.preventDefault();
    // closeMenus：调用关闭Menus操作。
    closeMenus();
    // popMenu：调用popMenu操作。
    popMenu(more, sessionMenu(s.id, s.title, s, more));
  });
  // 更新 row.title；采用 s.title || ""。
  row.title = s.title || "";                          // the whole name, where the row cuts it
  // row.addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
  row.addEventListener("keydown", (event) => {
    // 按条件 event.target !== row 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (event.target !== row) return;
    // 按条件 event.key === "Enter" || event.key === " " 选择处理路径；不满足时继续后续分支。
    // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
    // open：调用打开操作。
    if (event.key === "Enter" || event.key === " ") { event.preventDefault(); open(); }
    // 按条件 event.key === "ArrowDown" || event.key === "ArrowUp" 选择处理路径；不满足时继续后续分支。
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {    // through the list, as in a menu
      // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
      event.preventDefault();
      // rows：屏幕行数或展示行集合；此处为 有序数组。
      const rows = [...$("sessions").querySelectorAll(".row")];
      // next：下一项；此处为 rows[rows.indexOf(row) + (event.key === "ArrowDown" ? 1 : -1)]。
      const next = rows[rows.indexOf(row) + (event.key === "ArrowDown" ? 1 : -1)];
      // 按条件 next 选择处理路径；不满足时继续后续分支。
      // next.focus：把键盘焦点移到目标控件。
      // 按条件 event.key === "ArrowUp" && !find.parentNode.hidden 选择处理路径；不满足时继续后续分支。
      // find.focus：把键盘焦点移到目标控件。
      if (next) next.focus(); else if (event.key === "ArrowUp" && !find.parentNode.hidden) find.focus();
    }
  });
  // 返回 row，本次函数调用到此结束。
  return row;
}

// When the rows are out of sight, working takes priority over finished but unread, as in Activity.
// 加入FoldedDot：在调用或事件触发时处理下方逻辑。 参数：label＝用于显示的简短标签；sessions＝会话。
function addFoldedDot(label, sessions) {
  // working：working；此处为 sessions.filter((s) => s.busy).length。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：s＝当前字符串或状态对象。
  const working = sessions.filter((s) => s.busy).length;
  // fresh：强制刷新；此处为 sessions.filter((s) => !s.busy && s.id in seen && s.updated > seen[s.id] + 1).lengt。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：s＝当前字符串或状态对象。
  const fresh = sessions.filter((s) => !s.busy && s.id in seen && s.updated > seen[s.id] + 1).length;
  // 按条件 !working && !fresh 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!working && !fresh) return;
  // dot：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const dot = el("span", "dot " + (working ? "working" : "unread"));
  // 按条件 working 选择处理路径；不满足时继续后续分支。
  // 更新 dot.style.animationDelay；采用 按变量插值得到的文本。
  if (working) dot.style.animationDelay = `-${(Date.now() % 5200) / 1000}s`;
  // 更新 dot.title；采用 按 working 选择候选值。
  dot.title = working ? `${plural(working, "conversation")} working`
    : `${plural(fresh, "conversation")} finished since you last looked`;
  // dot.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  dot.setAttribute("role", "img");
  // dot.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  dot.setAttribute("aria-label", dot.title);
  // label.after：调用之后操作。
  label.after(dot);
}

// 绘制ConversationDot：在调用或事件触发时处理下方逻辑。
function drawConversationDot() {
  // label：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 $ 的结果。
  const label = $("conversations-heading");
  label.parentElement.querySelector(".dot")?.remove();
  // 按条件 view.sectionsFolded.has("conversations") 选择处理路径；不满足时继续后续分支。
  // addFoldedDot：调用加入FoldedDot操作。
  if (view.sectionsFolded.has("conversations")) addFoldedDot(label, view.overview?.no_project?.sessions || []);
}

// 项目Head：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象；open＝打开。
function projectHead(p, open) {
  // head：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const head = el("div", "proj-head");
  // head.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  head.setAttribute("role", "button");
  // 更新 head.tabIndex；采用 0。
  head.tabIndex = 0;
  // 更新 head.title；采用 short(p.path) + (p.missing ? " (this folder is gone)" : "")。
  head.title = short(p.path) + (p.missing ? " (this folder is gone)" : "");
  // tools：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const tools = el("span", "tools");
  // tool：工具；此处为 可重复调用的函数，函数体在调用时才执行。
  // 工具：在调用或事件触发时处理下方逻辑。 参数：name＝当前名称；label＝用于显示的简短标签；action＝操作。
  const tool = (name, label, action) => {
    // button：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const button = el("button", "icon");
    // 更新 button.type；采用 文本 "button"。
    button.type = "button";
    // 更新 button.title；采用 label。
    button.title = label;
    // button.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    button.setAttribute("aria-label", label);
    // button.append：把子节点加入当前容器。
    button.append(icon(name));
    // button.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
    // event.stopPropagation：阻止事件继续向外层冒泡，避免一次操作触发两套逻辑。
    // action：调用操作操作。
    button.addEventListener("click", (event) => { event.stopPropagation(); action(button); });
    // tools.append：把子节点加入当前容器。
    tools.append(button);
  };
  // tool：调用工具操作。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：button＝button。
  // 回调：在调用或事件触发时处理下方逻辑。
  tool("more", "Project menu", (button) => popMenu(button, [
    // 回调：在调用或事件触发时处理下方逻辑。
    ...(p.missing ? [] : [["New conversation here", () => openFolder(p.path)]]),
    // 回调：在调用或事件触发时处理下方逻辑。
    ["Copy its path", () => copy(p.path, "path copied")],
    // 回调：在调用或事件触发时处理下方逻辑。
    ...(p.archived ? [[`Archived sessions (${p.archived})…`, () => showArchived(p)]] : []),
    "-", ["Remove from the sidebar", () => removeProject(p)],
  ]));
  // 更新 tools.querySelector("button").dataset.menu；采用 按变量插值得到的文本。
  tools.querySelector("button").dataset.menu = `project:${p.path}`;
  // 按条件 !p.missing 选择处理路径；不满足时继续后续分支。
  // tool：调用工具操作。
  // 回调：在调用或事件触发时处理下方逻辑。
  if (!p.missing) tool("plus", `New conversation in ${p.name}`, () => openFolder(p.path));
  // a closed folder for a folded project, an open one for a project whose conversations show
  // mark：显示标记；此处为 调用 icon 的结果。
  const mark = icon(open ? "folderOpen" : "folder");
  // mark.classList.add：把成员加入去重集合。
  mark.classList.add("fold-mark");
  // head.append：把子节点加入当前容器。
  head.append(mark, el("span", "name", p.name), tools);
  // 按条件 !open 选择处理路径；不满足时继续后续分支。
  // addFoldedDot：调用加入FoldedDot操作。
  if (!open) addFoldedDot(head.querySelector(".name"), p.sessions);
  // fold：fold；此处为 可重复调用的函数，函数体在调用时才执行。
  // fold：在调用或事件触发时处理下方逻辑。
  const fold = () => {
    // 按条件 open 选择处理路径；不满足时继续后续分支。
    // view.folded.add：把成员加入去重集合。
    // view.folded.delete：移除失效条目。
    if (open) view.folded.add(p.path); else view.folded.delete(p.path);
    // keep：调用保留操作。
    keep("folded", [...view.folded]);
    // drawSessions：调用绘制会话操作。
    drawSessions();
  };
  // head.addEventListener：注册事件处理器，事件发生时才运行回调。
  head.addEventListener("click", fold);
  // head.addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
  head.addEventListener("contextmenu", (event) => {
    // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
    event.preventDefault();
    // closeMenus：调用关闭Menus操作。
    closeMenus();
    // tools.querySelector("button").click：调用click操作。
    tools.querySelector("button").click();
  });
  // head.addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
  head.addEventListener("keydown", (event) => {
    // 按条件 (event.key === "Enter" || event.key === " ") && event.target === head 选择处理路径；不满足时继续后续分支。
    // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
    // fold：调用fold操作。
    if ((event.key === "Enter" || event.key === " ") && event.target === head) { event.preventDefault(); fold(); }
  });
  // 返回 head，本次函数调用到此结束。
  return head;
}

// 追加会话：在调用或事件触发时处理下方逻辑。 参数：box＝容器；group＝分组。
function appendSessions(box, group) {
  // sessions：会话；此处为 调用 orderSessions 的结果。
  const sessions = orderSessions(group.sessions);
  // at：当前处理位置或索引；此处为 调用 sessions.findIndex 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：s＝当前字符串或状态对象。
  const at = sessions.findIndex((s) => s.id === view.session);
  // count：已处理数量；此处为 按 view.unfolded.has(group.path) 选择候选值。
  const count = view.unfolded.has(group.path) ? sessions.length : Math.max(SHOWN, at + 1);
  // 逐项遍历 sessions.slice(0, count)；读取成员值。
  // s：当前字符串或状态对象；此处为 undefined（没有显式提供值）。
  // box.append：把子节点加入当前容器。
  for (const s of sessions.slice(0, count)) box.append(sessionRow(s, when(s.updated)));
  // 按条件 !group.sessions.length 选择处理路径；不满足时继续后续分支。
  if (!group.sessions.length) {
    // kind：条目或事件类型；此处为 按 group.path === null 选择候选值。
    const kind = group.path === null ? "conversations" : "sessions";
    // box.append：把子节点加入当前容器。
    box.append(el("div", "none", group.archived ? `Only archived ${kind}` : `No ${kind} yet`));
  }
  // 按条件 group.count > count 选择处理路径；不满足时继续后续分支。
  // 按条件 view.unfolded.has(group.path) && group.count > SHOWN 选择处理路径；不满足时继续后续分支。
  if (group.count > count) {
    // all：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const all = el("button", "all", `Show ${group.count - count} more`);
    // 更新 all.type；采用 文本 "button"。
    all.type = "button";
    // all.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    all.addEventListener("click", guard(async () => {
      // had：had；此处为 调用 view.unfolded.has 的结果。
      const had = view.unfolded.has(group.path);
      // view.unfolded.add：把成员加入去重集合。
      view.unfolded.add(group.path);
      // 按条件 had || group.sessions.length >= group.count 选择处理路径；不满足时继续后续分支。
      // drawSessions：调用绘制会话操作。
      // 更新 all.disabled；采用 true。
      if (had || group.sessions.length >= group.count) drawSessions();
      else { all.disabled = true; await loadOverview(); }      // the rest of them, from the server
    }));
    // box.append：把子节点加入当前容器。
    box.append(all);
  } else if (view.unfolded.has(group.path) && group.count > SHOWN) {
    // fewer：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const fewer = el("button", "all", "Show fewer");
    // 更新 fewer.type；采用 文本 "button"。
    fewer.type = "button";
    // fewer.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    // view.unfolded.delete：移除失效条目。
    // drawSessions：调用绘制会话操作。
    fewer.addEventListener("click", () => { view.unfolded.delete(group.path); drawSessions(); });
    // box.append：把子节点加入当前容器。
    box.append(fewer);
  }
}

// 绘制会话：在调用或事件触发时处理下方逻辑。
function drawSessions() {
  // active：活跃；此处为 document.activeElement。 root：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 $ 的结果。 scroll：scroll；此处为 root.scro
  // llTop。
  const active = document.activeElement, root = $("sessions"), scroll = root.scrollTop;
  // focused：focused；此处为 按 root.contains(active) 选择候选值。
  const focused = root.contains(active) ? active.closest?.(".row") : null;
  // menu：menu；此处为 focused?.querySelector("[data-menu]")?.dataset.menu。
  const menu = focused?.querySelector("[data-menu]")?.dataset.menu;
  // drawSessionLists：调用绘制会话Lists操作。
  drawSessionLists();
  // 按条件 menu 选择处理路径；不满足时继续后续分支。
  if (menu) {
    // button：button；此处为 调用 [...root.querySelectorAll("[data-menu]")].find 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：b＝第二个操作数或当前对象。
    const button = [...root.querySelectorAll("[data-menu]")].find((b) => b.dataset.menu === menu);
    // target：目标位置或对象；此处为 按 active.tagName === "BUTTON" 选择候选值。
    const target = active.tagName === "BUTTON" ? button : button?.closest(".row");
    target?.focus({ preventScroll: true });
    // 更新 root.scrollTop；采用 scroll。
    root.scrollTop = scroll;
  }
}

// 绘制会话Lists：在调用或事件触发时处理下方逻辑。
function drawSessionLists() {
  // conversations：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 $ 的结果。 list：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 $ 的结果。 results：从页面
  // 中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 $ 的结果。
  const conversations = $("conversation-list"), list = $("project-list"), results = $("session-search");
  // pinnedList：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 $ 的结果。
  const pinnedList = $("pinned-list");
  // pinnedList.replaceChildren：替换容器内容，避免旧节点残留。
  pinnedList.replaceChildren();
  // conversations.replaceChildren：替换容器内容，避免旧节点残留。
  conversations.replaceChildren();
  // list.replaceChildren：替换容器内容，避免旧节点残留。
  list.replaceChildren();
  // results.replaceChildren：替换容器内容，避免旧节点残留。
  results.replaceChildren();
  // q：当前查询或队列；此处为 调用 view.filter.trim().toLowerCase 的结果。
  const q = view.filter.trim().toLowerCase();
  // conversations outside a project are listed once there are some: an empty heading is not worth its room
  // loose：宽松匹配；此处为 view.overview?.no_project。
  const loose = view.overview?.no_project;
  // none：none；此处为 !loose || (!loose.sessions.length && !loose.archived)。
  const none = !loose || (!loose.sessions.length && !loose.archived);
  // pinned：pinned；此处为 view.overview?.pinned || []。
  const pinned = view.overview?.pinned || [];
  // 更新 $("pinned").hidden；采用 Boolean(q) || !pinned.length。
  $("pinned").hidden = Boolean(q) || !pinned.length;
  // 更新 $("conversations").hidden；采用 Boolean(q) || none。
  $("conversations").hidden = Boolean(q) || none;
  // 更新 $("projects").hidden；采用 调用 Boolean 的结果。
  $("projects").hidden = Boolean(q);
  // 更新 results.hidden；采用 !q。
  results.hidden = !q;
  // stackHeads：调用stackHeads操作。
  stackHeads();
  // projects：项目；此处为 view.overview?.projects || []。
  const projects = view.overview?.projects || [];
  // 按条件 q 选择处理路径；不满足时继续后续分支。
  if (q) {                                            // search spans both lists, including their archived sessions
    // found：查询或匹配结果；此处为 按 view.found && view.found.q === q 选择候选值。
    const found = view.found && view.found.q === q ? view.found : null;
    // named：命名项；此处为 按 found 选择候选值。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
    const named = found ? found.projects : projects.filter((p) => p.name.toLowerCase().includes(q) && !p.missing);
    // 逐项遍历 named；读取成员值。
    // p：当前路径或处理对象；此处为 undefined（没有显式提供值）。
    for (const p of named) {
      // row：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const row = el("div", "row project");
      // row.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      row.setAttribute("role", "button");
      // 更新 row.tabIndex；采用 0。
      row.tabIndex = 0;
      // 更新 row.title；采用 调用 short 的结果。
      row.title = short(p.path);
      // row.append：把子节点加入当前容器。
      row.append(icon("chev"), el("span", "name", p.name), el("span", "meta", plural(p.count || 0, "session")));
      // go：go；此处为 可重复调用的函数，函数体在调用时才执行。
      // go：在调用或事件触发时处理下方逻辑。
      // search：调用检索操作。
      // openFolder：调用打开Folder操作。
      const go = () => { search(false); openFolder(p.path); };
      // row.addEventListener：注册事件处理器，事件发生时才运行回调。
      row.addEventListener("click", go);
      // row.addEventListener：注册事件处理器，事件发生时才运行回调。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
      // 按条件 event.key === "Enter" 选择处理路径；不满足时继续后续分支。
      // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
      // go：调用go操作。
      row.addEventListener("keydown", (event) => { if (event.key === "Enter") { event.preventDefault(); go(); } });
      // results.append：把子节点加入当前容器。
      results.append(row);
    }
    // hits：命中项；此处为 按 found 选择候选值。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：s＝当前字符串或状态对象。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：a＝第一个操作数或当前对象；b＝第二个操作数或当前对象。
    const hits = found ? found.hits.map((s) => [s, s.project])
      : sessionGroups(view.overview).flatMap((p) => p.sessions.filter((s) => (s.title || "").toLowerCase().includes(q)
        || p.name.toLowerCase().includes(q)).map((s) => [s, p.name])).sort((a, b) => b[0].asked - a[0].asked);
    // 逐项遍历 hits；读取成员值。
    // s：当前字符串或状态对象；此处为 undefined（没有显式提供值）。 name：当前名称；此处为 undefined（没有显式提供值）。
    for (const [s, name] of hits) {
      // row：当前行；此处为 调用 results.appendChild 的结果。
      const row = results.appendChild(sessionRow(s, name));
      // 按条件 s.line 选择处理路径；不满足时继续后续分支。
      // row.classList.add：把成员加入去重集合。
      // row.querySelector(".name").after：调用之后操作。
      if (s.line) { row.classList.add("hit"); row.querySelector(".name").after(hitLine(s.line, q, 12)); }
    }
    // 按条件 !hits.length && !named.length 选择处理路径；不满足时继续后续分支。
    // results.append：把子节点加入当前容器。
    if (!hits.length && !named.length) results.append(el("div", "empty", found ? "No session matches." : "Searching…"));
    // drawActivity：调用绘制Activity操作。
    drawActivity();
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    return;
  }
  // 逐项遍历 orderSessions(pinned)；读取成员值。
  // s：当前字符串或状态对象；此处为 undefined（没有显式提供值）。
  // pinnedList.append：把子节点加入当前容器。
  for (const s of orderSessions(pinned)) pinnedList.append(sessionRow(s, s.project));
  // 按条件 !none 选择处理路径；不满足时继续后续分支。
  // appendSessions：调用追加会话操作。
  if (!none) appendSessions(conversations, loose);
  // drawConversationDot：调用绘制ConversationDot操作。
  drawConversationDot();
  // 逐项遍历 projects；读取成员值。
  // p：当前路径或处理对象；此处为 undefined（没有显式提供值）。
  for (const p of projects) {
    // open：打开；此处为 !view.folded.has(p.path)。
    const open = !view.folded.has(p.path);
    // box：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const box = el("section", "proj" + (open ? " open" : "") + (p.path === view.cwd ? " here" : ""));
    // box.append：把子节点加入当前容器。
    box.append(projectHead(p, open));
    // 按条件 open 选择处理路径；不满足时继续后续分支。
    // appendSessions：调用追加会话操作。
    if (open) appendSessions(box, p);
    // list.append：把子节点加入当前容器。
    list.append(box);
  }
  // 按条件 !projects.length 选择处理路径；不满足时继续后续分支。
  // list.append：把子节点加入当前容器。
  if (!projects.length) list.append(el("div", "none", "No projects yet"));
  // more：其余；此处为 (view.overview?.projects_total || 0) - projects.length。
  const more = (view.overview?.projects_total || 0) - projects.length;
  // 按条件 more > 0 选择处理路径；不满足时继续后续分支。
  if (more > 0) {                                     // the projects past the first ones
    // all：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const all = el("button", "all projects", `Show ${plural(more, "more project")}`);
    // 更新 all.type；采用 文本 "button"。
    all.type = "button";
    // all.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    all.addEventListener("click", guard(async () => {
      // 更新 all.disabled；采用 true。
      all.disabled = true;
      // 更新 view.projectsShown；采用 projects.length + 60。
      view.projectsShown = projects.length + 60;
      await loadOverview();
    }));
    // list.append：把子节点加入当前容器。
    list.append(all);
  }
  // drawActivity：调用绘制Activity操作。
  drawActivity();
  // drawTitle：调用绘制标题操作。
  drawTitle();
  // markStuck：调用标记Stuck操作。
  markStuck();
}

// The sidebar's three headings stay in sight: one whose list is above the fold stacks at the top, one whose list is
// below it at the bottom. Clicked there it scrolls to its list; in its place it folds the list away.
// SECTIONS：SECTIONS；此处为 有序数组。
const SECTIONS = ["pinned", "conversations", "projects"];
// stackHeads：在调用或事件触发时处理下方逻辑。
function stackHeads() {
  // shown：最终展示内容；此处为 调用 SECTIONS.filter 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：id＝id。
  const shown = SECTIONS.filter((id) => !$(id).hidden);
  // 逐项遍历 SECTIONS；读取成员值。
  // id：id；此处为 undefined（没有显式提供值）。
  for (const id of SECTIONS) {
    // head：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 $(id).querySelector 的结果。 at：当前处理位置或索引；此处为 调用 shown.indexOf 的结果。
    const head = $(id).querySelector(".side-head"), at = shown.indexOf(id);
    // head.style.setProperty：调用设置Property操作。
    head.style.setProperty("--above", String(Math.max(at, 0)));
    // head.style.setProperty：调用设置Property操作。
    head.style.setProperty("--below", String(Math.max(shown.length - 1 - at, 0)));
  }
}

// where a heading is now against where it would be without sticking: "top", "bottom" or ""
// stuck：在调用或事件触发时处理下方逻辑。 参数：id＝id。
function stuck(id) {
  // head：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 $(id).querySelector 的结果。 mark：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 $(id).que
  // rySelector 的结果。
  const head = $(id).querySelector(".side-head"), mark = $(id).querySelector(".side-mark");
  // 按条件 !mark || $(id).hidden 选择处理路径；不满足时继续后续分支。
  // 返回 文本 ""，本次函数调用到此结束。
  if (!mark || $(id).hidden) return "";
  // at：当前处理位置或索引；此处为 head.getBoundingClientRect().top。 natural：natural；此处为 mark.getBoundingClientRect().bottom。
  const at = head.getBoundingClientRect().top, natural = mark.getBoundingClientRect().bottom;
  // 返回 按 natural > at + 1 选择候选值，本次函数调用到此结束。
  return natural > at + 1 ? "bottom" : natural < at - 1 ? "top" : "";
}

// 标记Stuck：在调用或事件触发时处理下方逻辑。
function markStuck() {
  // 逐项遍历 SECTIONS；读取成员值。
  // id：id；此处为 undefined（没有显式提供值）。
  for (const id of SECTIONS) {
    // 按条件 $(id).hidden 选择处理路径；不满足时继续后续分支。
    // 跳过本次剩余处理，进入下一次循环。
    if ($(id).hidden) continue;
    // where：目标位置；此处为 调用 stuck 的结果。 head：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 $(id).querySelector 的结果。
    const where = stuck(id), head = $(id).querySelector(".side-head");
    // head.classList.toggle：调用toggle操作。
    head.classList.toggle("stuck-top", where === "top");
    // head.classList.toggle：调用toggle操作。
    head.classList.toggle("stuck-bottom", where === "bottom");
  }
}

// setupSection：在调用或事件触发时处理下方逻辑。 参数：id＝id。
function setupSection(id) {
  // box：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 $ 的结果。 head：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 box.querySelector 的结果。 root：
  // 从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 $ 的结果。
  const box = $(id), head = box.querySelector(".side-head"), root = $("sessions");
  // head.before：调用之前操作。
  head.before(el("div", "side-mark"));
  // head.querySelector("h2").after：调用之后操作。
  head.querySelector("h2").after(icon("chev"));    // after the name, as a hint: the name keeps its place
  // head.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  head.setAttribute("role", "button");
  // 更新 head.tabIndex；采用 0。
  head.tabIndex = 0;
  // fold：fold；此处为 可重复调用的函数，函数体在调用时才执行。
  // fold：在调用或事件触发时处理下方逻辑。 参数：on＝响应。
  const fold = (on) => {
    // box.classList.toggle：调用toggle操作。
    box.classList.toggle("folded", on);
    // head.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    head.setAttribute("aria-expanded", String(!on));
    // 按条件 on 选择处理路径；不满足时继续后续分支。
    // view.sectionsFolded.add：把成员加入去重集合。
    // view.sectionsFolded.delete：移除失效条目。
    if (on) view.sectionsFolded.add(id); else view.sectionsFolded.delete(id);
    // keep：调用保留操作。
    keep("sectionsFolded", [...view.sectionsFolded]);
    // 按条件 id === "conversations" 选择处理路径；不满足时继续后续分支。
    // drawConversationDot：调用绘制ConversationDot操作。
    if (id === "conversations") drawConversationDot();
  };
  // act：act；此处为 可重复调用的函数，函数体在调用时才执行。
  // act：在调用或事件触发时处理下方逻辑。
  const act = () => {
    // where：目标位置；此处为 调用 stuck 的结果。
    const where = stuck(id);
    // 按条件 where 选择处理路径；不满足时继续后续分支。
    // fold：调用fold操作。
    if (where) {                                      // out of its place: bring its list into sight, unfolded
      // 按条件 box.classList.contains("folded") 选择处理路径；不满足时继续后续分支。
      // fold：调用fold操作。
      if (box.classList.contains("folded")) fold(false);
      // above：above；此处为 调用 Number 的结果。
      const above = Number(head.style.getPropertyValue("--above") || 0);
      // offset：偏移；此处为 box.querySelector(".side-mark").getBoundingClientRect().bottom - root.getBoundingCl。
      const offset = box.querySelector(".side-mark").getBoundingClientRect().bottom - root.getBoundingClientRect().top;
      // root.scrollTo：调用scroll转为操作。
      root.scrollTo({ top: root.scrollTop + offset - above * head.offsetHeight, behavior: "smooth" });
    } else fold(!box.classList.contains("folded"));
    // markStuck：调用标记Stuck操作。
    markStuck();
  };
  // head.addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
  // 按条件 !event.target.closest(".side-tools") 选择处理路径；不满足时继续后续分支。
  // act：调用act操作。
  head.addEventListener("click", (event) => { if (!event.target.closest(".side-tools")) act(); });
  // head.addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
  head.addEventListener("keydown", (event) => {
    // 按条件 (event.key === "Enter" || event.key === " ") && event.target === head 选择处理路径；不满足时继续后续分支。
    // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
    // act：调用act操作。
    if ((event.key === "Enter" || event.key === " ") && event.target === head) { event.preventDefault(); act(); }
  });
  // box.classList.toggle：调用toggle操作。
  box.classList.toggle("folded", view.sectionsFolded.has(id));
  // head.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  head.setAttribute("aria-expanded", String(!view.sectionsFolded.has(id)));
}

// Activity, in the navigation, counts what may want a look: conversations working, or finished since they were
// seen. With none it says nothing.
// 绘制Activity：在调用或事件触发时处理下方逻辑。
function drawActivity() {
  // ids：ids；此处为 创建 Set 实例。
  const ids = new Set();
  // busy：busy；此处为 false。
  let busy = false;
  // 逐项遍历 [...sessionGroups(view.overview).flatMap((g) => g.sessions), ...(view.overview?.pin；读取成员值。
  // s：当前字符串或状态对象；此处为 undefined（没有显式提供值）。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：g＝当前分组或绿色通道。
  for (const s of [...sessionGroups(view.overview).flatMap((g) => g.sessions), ...(view.overview?.pinned || [])]) {
    // 按条件 s.busy || (s.id in seen && s.updated > seen[s.id] + 1) 选择处理路径；不满足时继续后续分支。
    // ids.add：把成员加入去重集合。
    if (s.busy || (s.id in seen && s.updated > seen[s.id] + 1)) ids.add(s.id);
    // 更新 busy；采用 调用 Boolean 的结果。
    busy ||= Boolean(s.busy);
  }
  // link：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 $ 的结果。
  const link = $("inbox");
  // badge：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 link.querySelector 的结果。
  let badge = link.querySelector(".badge");
  // 按条件 !badge 选择处理路径；不满足时继续后续分支。
  // 更新 badge；采用 调用 el 的结果。
  // link.append：把子节点加入当前容器。
  if (!badge) { badge = el("span", "badge"); link.append(badge); }
  // 更新 badge.textContent；采用 按 ids.size > 99 选择候选值。
  badge.textContent = ids.size > 99 ? "99+" : String(ids.size || "");
  // 更新 badge.hidden；采用 !ids.size。
  badge.hidden = !ids.size;
  // link.classList.toggle：调用toggle操作。
  link.classList.toggle("quiet-nav", !ids.size);
  // something working: the logo's colours flow along the trace and round the count; only finished ones waiting to
  // be read: green and still, as their dots in the sidebar
  // link.classList.toggle：调用toggle操作。
  link.classList.toggle("live", busy);
  // link.classList.toggle：调用toggle操作。
  link.classList.toggle("unread", !busy && ids.size > 0);
}

// Archived sessions stay out of both lists until restored from their menu.
// showArchived：显示归档项；此处为 调用 guard 的结果。
// 回调：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
const showArchived = guard(async (p) => {
  // hits：命中项；此处为 等待 api(p.path === null ? "/api/archived?no_project=1" : `/api/archived?path=${encodeUR 完成后的结果。
  const { hits } = await api(p.path === null ? "/api/archived?no_project=1"
    : `/api/archived?path=${encodeURIComponent(p.path)}`);
  // title：界面标题；此处为 按 p.path === null 选择候选值。
  const title = p.path === null ? "Archived conversations" : `Archived in ${p.name}`;
  // id：id；此处为 等待 choose(title, "Open one, then Unarchive it from its menu to list it again.", hits.m 完成后的结果。
  const id = await choose(title, "Open one, then Unarchive it from its menu to list it again.",
    // 回调：在调用或事件触发时处理下方逻辑。 参数：s＝当前字符串或状态对象。
    hits.map((s) => ({ value: s.id, label: s.title || "(no title)", detail: when(s.updated) })));
  // 按条件 id 选择处理路径；不满足时继续后续分支。
  if (id) await openSession(id);
});

// 会话Menu：在调用或事件触发时处理下方逻辑。 参数：id＝id；title＝界面标题；flags＝标志位；anchor＝当前预览依附的标记节点；extra＝附加。
function sessionMenu(id, title, flags = {}, anchor = $("more"), extra = []) {
  // 返回 有序数组，本次函数调用到此结束。
  return [
    // 回调：在调用或事件触发时处理下方逻辑。
    ["Rename", () => renameSession(id, title)],
    // 回调：在调用或事件触发时处理下方逻辑。
    ...(flags.archived ? [] : [[flags.pinned ? "Unpin" : "Pin to the top", () => flagSession(id, "pinned",
                                                                                         !flags.pinned)]]),
    // 回调：在调用或事件触发时处理下方逻辑。
    [flags.archived ? "Unarchive" : "Archive", () => flagSession(id, "archived", !flags.archived)],
    // 回调：在调用或事件触发时处理下方逻辑。
    [extra.length ? "More actions…" : "Export…", () => popMenu(anchor, [
      ...extra,
      // 回调：在调用或事件触发时处理下方逻辑。
      ["Export as a web page", () => { void exportSession(id); }],
      // 回调：在调用或事件触发时处理下方逻辑。
      ["Export as Markdown", () => { void exportSession(id, "md"); }],
    ])],
    "-",
    // 回调：在调用或事件触发时处理下方逻辑。
    ["Delete", () => deleteSession(id, title), "danger"],
  ];
}

// flagSession：flag会话；此处为 调用 guard 的结果。
// 回调：在调用或事件触发时处理下方逻辑。 参数：id＝id；name＝当前名称；on＝响应；undone＝undone。
const flagSession = guard(async (id, name, on, undone = false) => {
  // data：本次读写的数据；此处为 等待 api(`/api/sessions/${id}/flag`, { name, on }) 完成后的结果。
  const data = await api(`/api/sessions/${id}/flag`, { name, on });
  // 按条件 id === view.session 选择处理路径；不满足时继续后续分支。
  // setState：调用设置状态操作。
  if (id === view.session) setState(data.state);
  await loadOverview();
  // 按条件 view.found 选择处理路径；不满足时继续后续分支。
  // find.dispatchEvent：广播自定义事件，让其他组件更新各自状态。
  if (view.found) find.dispatchEvent(new Event("input"));     // a search showing it: found again, as it now is
  // archiving takes the session out of sight: one click brings it back, without a search for it
  // toast：调用toast操作。
  toast(name === "pinned" ? (on ? "pinned to the top of the list" : "unpinned")
    : on ? "archived: out of the list, and found by search" : "back in the list",
  // 回调：在调用或事件触发时处理下方逻辑。
  name === "archived" && on && !undone ? ["Undo", () => flagSession(id, name, false, true)] : null);
});

// renameSession：rename会话；此处为 调用 guard 的结果。
// 回调：在调用或事件触发时处理下方逻辑。 参数：id＝id；title＝界面标题。
const renameSession = guard(async (id, title) => {
  // name：当前名称；此处为 等待 askText("Rename", "A title for this session.", title || "", { action: "Rename" }) 完成后的结果。
  const name = await askText("Rename", "A title for this session.", title || "", { action: "Rename" });
  // 按条件 !name 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!name) return;
  // data：本次读写的数据；此处为 等待 api(`/api/sessions/${id}/title`, { title: name }) 完成后的结果。
  const data = await api(`/api/sessions/${id}/title`, { title: name });
  // 按条件 id === view.session 选择处理路径；不满足时继续后续分支。
  // setState：调用设置状态操作。
  if (id === view.session) setState(data.state);
  await loadOverview();
});

// deleteSession：删除会话；此处为 调用 guard 的结果。
// 回调：在调用或事件触发时处理下方逻辑。 参数：id＝id；title＝界面标题。
const deleteSession = guard(async (id, title) => {
  // sure：sure；此处为 等待 confirmDialog("Delete this session?", `“${title || id}”\nIt is moved to the trash f 完成后的结果。
  const sure = await confirmDialog("Delete this session?", `“${title || id}”\nIt is moved to the trash folder in `
    + "Freehand's home, not erased. The files it changed stay as they are.", "Delete", { danger: true });
  // 按条件 !sure 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!sure) return;
  // 更新 view.deleting；采用 id。
  view.deleting = id;                                 // its "deleted" event is this tab's own doing
  await api(`/api/sessions/${id}/delete`, {});
  // wasOpen：was打开；此处为 id === view.session。
  const wasOpen = id === view.session;
  // 按条件 wasOpen 选择处理路径；不满足时继续后续分支。
  // clearSession：调用清空会话操作。
  if (wasOpen) clearSession();
  await loadOverview();
  // toast：调用toast操作。
  // 回调：在调用或事件触发时处理下方逻辑。
  toast("moved to the trash", ["Undo", guard(async () => {
    // back：back；此处为 等待 api("/api/workbench/restore", { session: null, id }) 完成后的结果。
    const back = await api("/api/workbench/restore", { session: null, id });
    await loadOverview();
    // 按条件 wasOpen && !view.session 选择处理路径；不满足时继续后续分支。
    if (wasOpen && !view.session) await openSession(back.id);
    // toast：调用toast操作。
    toast("restored");
  })]);
});

// NEEDS_MODEL：NEEDS模型；此处为 文本 "Connect a model to send this. Your message s。
const NEEDS_MODEL = "Connect a model to send this. Your message stays here until you do.";

// *still*: the same page drawn again in place (after Settings changed), not a new session arriving: it does not write
// itself again
// welcome：在调用或事件触发时处理下方逻辑。 参数：still＝still。
function welcome(still = false) {
  // box：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const box = el("div", "welcome");
  // brand：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const brand = el("div", "welcome-brand");
  // 逐项遍历 ["light", "dark"]；读取成员值。
  // theme：当前主题；此处为 undefined（没有显式提供值）。
  for (const theme of ["light", "dark"]) {
    // logo：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const logo = el("img", `on-${theme}`);
    // 更新 logo.src；采用 按变量插值得到的文本。
    logo.src = `logo-on-${theme}.svg`;
    // 更新 logo.alt；采用 文本 "Freehand"。
    logo.alt = "Freehand";
    // brand.append：把子节点加入当前容器。
    brand.append(logo);
  }
  // box.append：把子节点加入当前容器。
  box.append(brand);
  // ready：是否已就绪；此处为 !view.overview || view.overview.ready。
  const ready = !view.overview || view.overview.ready;
  // 按条件 ready && $("notice").querySelector("[data-needs-model]") 选择处理路径；不满足时继续后续分支。
  // notice：调用notice操作。
  if (ready && $("notice").querySelector("[data-needs-model]")) notice("");   // connected: said and done
  // 按条件 !ready 选择处理路径；不满足时继续后续分支。
  if (!ready) {
    // box.append：把子节点加入当前容器。
    box.append(el("h2", "welcome-title", "Welcome to Freehand"));
    // the services as Models offers them, each with its brand; one opens Models on adding it
    // setup：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const setup = el("div", "setup");
    // setup.append：把子节点加入当前容器。
    setup.append(el("p", "setup-lede", "Pick the service you have an account with to start."));
    // tiles：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const tiles = el("div", "setup-tiles");
    // 逐项遍历 [ ["ChatGPT", "Use your ChatGPT plan", "chatgpt"], ["OpenAI", "API key", "openai"],；读取成员值。
    // name：当前名称；此处为 undefined（没有显式提供值）。 detail：详细信息；此处为 undefined（没有显式提供值）。 tab：tab；此处为 undefined（没有显式提供值）。
    for (const [name, detail, tab] of [
      ["ChatGPT", "Use your ChatGPT plan", "chatgpt"],
      ["OpenAI", "API key", "openai"],
      ["Anthropic", "Claude models", "anthropic"],
      ["More services", "DeepSeek, OpenRouter, Gemini, Kimi, Qwen…", "more"]]) {
      // tile：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const tile = el("button", "setup-tile");
      // 更新 tile.type；采用 文本 "button"。
      tile.type = "button";
      // 更新 tile.dataset.service；采用 tab。
      tile.dataset.service = tab;
      // mark：显示标记；此处为 undefined（没有显式提供值）。
      let mark;
      // 按条件 tab === "more" 选择处理路径；不满足时继续后续分支。
      // 更新 mark；采用 调用 serviceTile 的结果。
      if (tab === "more") {
        // 更新 mark；采用 调用 el 的结果。
        mark = el("span", "svc-mark");
        // mark.append：把子节点加入当前容器。
        mark.append(icon("plus"));
      } else mark = serviceTile(tab, name.slice(0, 1));
      // words：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const words = el("span", "words");
      // words.append：把子节点加入当前容器。
      words.append(el("b", "", name), el("span", "", detail));
      // tile.append：把子节点加入当前容器。
      tile.append(mark, words, icon("chev"));
      // tile.addEventListener：注册事件处理器，事件发生时才运行回调。
      // 回调：在调用或事件触发时处理下方逻辑。
      tile.addEventListener("click", () => connect(tab));
      // tiles.append：把子节点加入当前容器。
      tiles.append(tile);
    }
    // setup.append：把子节点加入当前容器。
    setup.append(tiles, el("p", "setup-note", "Freehand talks to the service directly, with your own account or key."));
    // box.append：把子节点加入当前容器。
    box.append(setup);
    // 返回 box，本次函数调用到此结束。
    return box;
  }
  // title：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const title = el("h2", "welcome-title welcome-tagline");
  // lettering：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const lettering = el("img");
  // 更新 lettering.src；采用 文本 "welcome-tagline.svg"。
  lettering.src = "welcome-tagline.svg";
  // 更新 lettering.alt；采用 文本 "Give the model a freehand!"。
  lettering.alt = "Give the model a freehand!";
  // title.append：把子节点加入当前容器。
  title.append(lettering);
  // box.append：把子节点加入当前容器。
  box.append(title);
  // 按条件 !still 选择处理路径；不满足时继续后续分支。
  if (!still) window.freehandWelcomeMotion?.(box);
  // 按条件 view.overview 选择处理路径；不满足时继续后续分支。
  if (view.overview) {                                // the next session's project, or its own persistent folder
    // where：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const where = el("button", "chip where");
    // 更新 where.type；采用 文本 "button"。
    where.type = "button";
    // 更新 where.title；采用 按 view.cwd === null 选择候选值。
    where.title = view.cwd === null ? "Each conversation has its own local folder" : short(view.cwd);
    // no project is just a conversation, not a place to "work in"
    // 按条件 view.cwd === null 选择处理路径；不满足时继续后续分支。
    // where.append：把子节点加入当前容器。
    if (view.cwd === null) where.append(icon("folder"), el("b", "", "Conversation"), icon("chev"));
    else where.append(icon("folder"), el("span", "", "Work in"), el("b", "", baseName(view.cwd)), icon("chev"));
    // where.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    where.addEventListener("click", () => pickProject(where));
    // box.append：把子节点加入当前容器。
    box.append(where);
  }
  // 返回 box，本次函数调用到此结束。
  return box;
}

// The welcome page's project picker: a panel of its own, as the model picker is, so that a long list scrolls under
// a search while "Add a project…" stays in reach, and it opens on whichever side of the chip has room.
// 选择项目：在调用或事件触发时处理下方逻辑。 参数：anchor＝当前预览依附的标记节点。
function pickProject(anchor) {
  // 按条件 toggleMenuClosed(anchor) 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (toggleMenuClosed(anchor)) return;
  // closeMenus：调用关闭Menus操作。
  closeMenus();
  // 更新 view.menuFrom；采用 anchor。
  view.menuFrom = anchor;
  // anchor.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  anchor.setAttribute("aria-expanded", "true");
  // projects：项目；此处为 调用 sessionGroups(view.overview).filter 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
  const projects = sessionGroups(view.overview).filter((p) => !p.missing);
  // pop：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const pop = el("div", "pop projects-menu");
  // pop.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  pop.setAttribute("role", "dialog");
  // pop.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  pop.setAttribute("aria-label", "Choose a project");
  // 更新 pop.tabIndex；采用 -1。
  pop.tabIndex = -1;
  // search：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const search = el("input");
  // 更新 search.type；采用 文本 "search"。
  search.type = "search";
  // 更新 search.placeholder；采用 文本 "Search projects"。
  search.placeholder = "Search projects";
  // search.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  search.setAttribute("aria-label", "Search projects");
  // 更新 search.autocomplete；采用 文本 "off"。
  search.autocomplete = "off";
  // list：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const list = el("div", "project-list");
  // list.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  list.setAttribute("role", "listbox");
  // list.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  list.setAttribute("aria-label", "Projects");
  // add：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const add = el("button", "project-add");
  // 更新 add.type；采用 文本 "button"。
  add.type = "button";
  // add.append：把子节点加入当前容器。
  add.append(icon("plus"), el("span", "menu-label", "Add a project…"));
  // add.addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。
  // closeMenus：调用关闭Menus操作。
  // addProject：调用加入项目操作。
  add.addEventListener("click", () => { closeMenus(); addProject(); });
  // shown：最终展示内容；此处为 空数组。 at：当前处理位置或索引；此处为 -1。
  let shown = [], at = -1;
  // pick：当前选择的候选项；此处为 可重复调用的函数，函数体在调用时才执行。
  // 选择：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
  // closeMenus：调用关闭Menus操作。
  // openFolder：调用打开Folder操作。
  const pick = (p) => { closeMenus(); openFolder(p.path); };
  // mark：显示标记；此处为 可重复调用的函数，函数体在调用时才执行。
  // 标记：在调用或事件触发时处理下方逻辑。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：b＝第二个操作数或当前对象；i＝当前遍历位置。
  const mark = () => list.querySelectorAll("button").forEach((b, i) => {
    // b.classList.toggle：调用toggle操作。
    b.classList.toggle("on", i === at);
    // 按条件 i === at 选择处理路径；不满足时继续后续分支。
    // b.scrollIntoView：滚动使目标节点可见。
    if (i === at) b.scrollIntoView({ block: "nearest" });
  });
  // draw：绘制；此处为 可重复调用的函数，函数体在调用时才执行。
  // 绘制：在调用或事件触发时处理下方逻辑。
  const draw = () => {
    // q：当前查询或队列；此处为 调用 search.value.trim().toLowerCase 的结果。
    const q = search.value.trim().toLowerCase();
    // 更新 shown；采用 调用 projects.filter 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
    shown = projects.filter((p) => !q || `${p.name} ${p.path || ""}`.toLowerCase().includes(q));
    // list.replaceChildren：替换容器内容，避免旧节点残留。
    list.replaceChildren();
    // shown.forEach：调用用于Each操作。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象；i＝当前遍历位置。
    shown.forEach((p, i) => {
      // current：判断异步结果是否仍属于当前页面的函数或当前值；此处为 p.path === view.cwd。
      const current = p.path === view.cwd;
      // row：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const row = el("button", (current ? "current" : "") + (p.path === null ? " loose" : ""));
      // 更新 row.type；采用 文本 "button"。
      row.type = "button";
      // 更新 row.tabIndex；采用 -1。
      row.tabIndex = -1;
      // row.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      row.setAttribute("role", "option");
      // row.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      row.setAttribute("aria-selected", String(current));
      // 更新 row.title；采用 按 p.path === null 选择候选值。
      row.title = p.path === null ? "Each conversation has its own local folder" : p.path;
      // text：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const text = el("span", "project-text");
      // text.append：把子节点加入当前容器。
      text.append(el("span", "menu-label", p.path === null ? "Conversation" : p.name),
                  el("span", "overview-hint", p.path === null ? "Its own folder" : short(p.path)));
      // row.append：把子节点加入当前容器。
      row.append(icon("folder"), text);
      // 按条件 current 选择处理路径；不满足时继续后续分支。
      // row.append：把子节点加入当前容器。
      if (current) row.append(icon("check"));
      // row.addEventListener：注册事件处理器，事件发生时才运行回调。
      // 回调：在调用或事件触发时处理下方逻辑。
      row.addEventListener("click", () => pick(p));
      // row.addEventListener：注册事件处理器，事件发生时才运行回调。
      // 回调：在调用或事件触发时处理下方逻辑。
      // 按条件 at !== i 选择处理路径；不满足时继续后续分支。
      // 更新 at；采用 i。
      // mark：调用标记操作。
      row.addEventListener("pointermove", () => { if (at !== i) { at = i; mark(); } });
      // list.append：把子节点加入当前容器。
      list.append(row);
    });
    // 按条件 !shown.length 选择处理路径；不满足时继续后续分支。
    // list.append：把子节点加入当前容器。
    if (!shown.length) list.append(el("p", "empty", "No project matches"));
    // 更新 at；采用 按 q 选择候选值。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
    at = q ? (shown.length ? 0 : -1) : shown.findIndex((p) => p.path === view.cwd);
    // mark：调用标记操作。
    mark();
  };
  // keys：键集合；此处为 可重复调用的函数，函数体在调用时才执行。
  // 键：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
  const keys = (event) => {
    // 按条件 event.isComposing 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (event.isComposing) return;
    // 按条件 event.key === "ArrowDown" || event.key === "ArrowUp" 选择处理路径；不满足时继续后续分支。
    // 按条件 event.key === "Enter" && shown[at] && !event.target.closest?.(".project-add") 选择处理路径；不满足时继续后续分支。
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
      event.preventDefault();
      // 按条件 shown.length 选择处理路径；不满足时继续后续分支。
      // 更新 at；采用 (at + (event.key === "ArrowDown" ? 1 : shown.length - 1 + (at < 0 ? 1 : 0))) % show。
      if (shown.length) at = (at + (event.key === "ArrowDown" ? 1 : shown.length - 1 + (at < 0 ? 1 : 0)))
        % shown.length;
      // mark：调用标记操作。
      mark();
    } else if (event.key === "Enter" && shown[at] && !event.target.closest?.(".project-add")) {
      // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
      event.preventDefault();
      // pick：调用选择操作。
      pick(shown[at]);
    }
  };
  // pop.addEventListener：注册事件处理器，事件发生时才运行回调。
  pop.addEventListener("keydown", keys);
  // search.addEventListener：注册事件处理器，事件发生时才运行回调。
  search.addEventListener("input", draw);
  // searchable：searchable；此处为 projects.length > 6。
  const searchable = projects.length > 6;             // a handful is read at a glance; a search would only crowd it
  // 按条件 searchable 选择处理路径；不满足时继续后续分支。
  // pop.append：把子节点加入当前容器。
  if (searchable) pop.append(search);
  // pop.append：把子节点加入当前容器。
  pop.append(list, add);
  // draw：调用绘制操作。
  draw();
  // document.body.append：把子节点加入当前容器。
  document.body.append(pop);
  // box：容器；此处为 调用 anchor.getBoundingClientRect 的结果。
  const box = anchor.getBoundingClientRect();
  // chrome：chrome；此处为 pop.offsetHeight - list.offsetHeight。
  const chrome = pop.offsetHeight - list.offsetHeight;
  // want：want；此处为 调用 Math.min 的结果。
  const want = Math.min(list.scrollHeight, 320);
  // roomBelow：可用空间Below；此处为 innerHeight - box.bottom - 16。 roomAbove：可用空间Above；此处为 box.top - 16。
  const roomBelow = innerHeight - box.bottom - 16, roomAbove = box.top - 16;
  // below the chip, as its chevron says, over the composer, when a fair part of the list fits there: above, it
  // would cover the page's title
  // below：below；此处为 roomBelow >= Math.min(want + chrome, 260) || roomBelow >= roomAbove。
  const below = roomBelow >= Math.min(want + chrome, 260) || roomBelow >= roomAbove;
  // 更新 list.style.maxHeight；采用 按变量插值得到的文本。
  list.style.maxHeight = `${Math.max(96, Math.min(want, (below ? roomBelow : roomAbove) - chrome))}px`;
  // left：左侧内容或剩余量；此处为 调用 Math.min 的结果。
  const left = Math.min(Math.max(box.left + box.width / 2 - pop.offsetWidth / 2, 8), innerWidth - pop.offsetWidth - 8);
  // 更新 pop.style.left；采用 按变量插值得到的文本。
  pop.style.left = `${left}px`;
  // 更新 pop.style.top；采用 按变量插值得到的文本。
  pop.style.top = `${below ? box.bottom + 6 : Math.max(box.top - pop.offsetHeight - 6, 8)}px`;
  // growFrom：调用grow来自操作。
  growFrom(pop, box, left, below);
  // mark：调用标记操作。
  mark();
  // (searchable ? search : pop).focus：把键盘焦点移到目标控件。
  (searchable ? search : pop).focus({ preventScroll: true });
  // watchMenu：调用监视器Menu操作。
  watchMenu(pop, anchor);
  // 返回 pop，本次函数调用到此结束。
  return pop;
}

// ---- sessions -----------------------------------------------------------------------------------------------------
// sessionLoad：会话加载序号，用来丢弃旧请求的迟到响应；此处为 0。
let sessionLoad = 0;
// sessionReady：会话就绪；此处为 null。
let sessionReady = null;

// 停止Listening：在调用或事件触发时处理下方逻辑。
function stopListening() {
  // 更新 sessionLoad；采用 1。
  sessionLoad += 1;                                  // even two loads of the same session can finish out of order
  // clearTimeout：撤销旧定时任务，避免过期回调再执行。
  clearTimeout(view.assetTimer);
  // 更新 view.assetTimer；采用 null。
  view.assetTimer = null;
  // 更新 view.assetTicket；采用 文本 ""。
  view.assetTicket = "";
  // notice：调用notice操作。
  notice("");
  // 按条件 dialog.open && dialog.classList.contains("rewind-dialog") 选择处理路径；不满足时继续后续分支。
  if (dialog.open && dialog.classList.contains("rewind-dialog")) dialogResolve?.(null);
  // 更新 view.reconnecting；采用 false。
  view.reconnecting = false;
  // 按条件 view.stream 选择处理路径；不满足时继续后续分支。
  // view.stream.close：调用关闭操作。
  if (view.stream) view.stream.close();
  // 更新 view.stream；采用 null。
  view.stream = null;
  // 按条件 sessionReady 选择处理路径；不满足时继续后续分支。
  // sessionReady：调用会话就绪操作。
  if (sessionReady) sessionReady();                   // close() does not settle a wait for the first event
  // 返回 sessionLoad，本次函数调用到此结束。
  return sessionLoad;
}

// What is typed (and the images attached) belongs to the session it was typed in, a new session included: switching
// keeps it there and brings back the other one's. The text outlives a reload (localStorage), the images do not.
// drafts：drafts；此处为 调用 () => { try { return JSON.parse(localStorage.getItem("freehand.drafts") || "{}"); } 的结果。
// 立即执行的初始化函数：建立独立作用域，避免临时变量污染全局。
// 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
// 返回 调用 JSON.parse 的结果，本次函数调用到此结束。
// 返回 按字段组织的对象，本次函数调用到此结束。
const drafts = (() => { try { return JSON.parse(localStorage.getItem("freehand.drafts") || "{}"); } catch { return {}; } })();
// draftImages：draft图片；此处为 调用 recall 的结果。 draftFiles：draft文件；此处为 调用 recall 的结果。
const draftImages = recall("freehand.draftImages", {}), draftFiles = recall("freehand.draftFiles", {});
// 逐项遍历 Object.values(draftImages)；读取成员值。
// images：随消息携带的图片；此处为 undefined（没有显式提供值）。
for (const images of Object.values(draftImages)) {
  // 逐项遍历 images；读取成员值。
  // image：当前图片；此处为 undefined（没有显式提供值）。
  for (const image of images) {
    // mime：内容的媒体类型；此处为 image.mime || (/\.png$/i.test(image.name) ? "image/png" : "image/jpeg")。
    const mime = image.mime || (/\.png$/i.test(image.name) ? "image/png" : "image/jpeg");
    // 更新 image.url；采用 按变量插值得到的文本。
    image.url = `data:${mime};base64,${image.data}`;
  }
}
// draftKey：draft键；此处为 可重复调用的函数，函数体在调用时才执行。
// draft键：在调用或事件触发时处理下方逻辑。
const draftKey = () => view.session || `new:${view.cwd || ""}`;
// draftTimer：draftTimer；此处为 0。
let draftTimer = 0;
// draftsTouched：draftsTouched；此处为 创建 Set 实例。
const draftsTouched = new Set();                      // only these are this tab's to write: another tab has its own
// 保存Drafts：在调用或事件触发时处理下方逻辑。
function saveDrafts() {
  // clearTimeout：撤销旧定时任务，避免过期回调再执行。
  clearTimeout(draftTimer);
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  try {
    // stored：读取已存值的函数或已存数据；此处为 调用 JSON.parse 的结果。
    const stored = JSON.parse(localStorage.getItem("freehand.drafts") || "{}");
    // 逐项遍历 draftsTouched；读取成员值。
    // key：查找键；此处为 undefined（没有显式提供值）。
    // 按条件 key in drafts 选择处理路径；不满足时继续后续分支。
    // 更新 stored[key]；采用 drafts[key]。
    for (const key of draftsTouched) { if (key in drafts) stored[key] = drafts[key]; else delete stored[key]; }
    // draftsTouched.clear：清空已处理状态。
    draftsTouched.clear();
    // keys：键集合；此处为 调用 Object.keys 的结果。
    const keys = Object.keys(stored);
    // 逐项遍历 keys.slice(0, Math.max(0, keys.length - 40))；读取成员值。
    for (const key of keys.slice(0, Math.max(0, keys.length - 40))) delete stored[key];   // bounded
    // localStorage.setItem：写入当前 origin 的浏览器存储。
    localStorage.setItem("freehand.drafts", JSON.stringify(stored));
    // keep：调用保留操作。
    keep("freehand.draftImages", draftImages);
    // keep：调用保留操作。
    keep("freehand.draftFiles", draftFiles);
  } catch { /* full or private */ }
}
// addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
addEventListener("storage", (event) => {               // typed in another tab: known here, for a switch to it
  // 按条件 event.key !== "freehand.drafts" 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (event.key !== "freehand.drafts") return;
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  try {
    // stored：读取已存值的函数或已存数据；此处为 调用 JSON.parse 的结果。
    const stored = JSON.parse(event.newValue || "{}");
    // 逐项遍历 Object.keys(drafts)；读取成员值。
    // key：查找键；此处为 undefined（没有显式提供值）。
    // 按条件 !(key in stored) && !draftsTouched.has(key) 选择处理路径；不满足时继续后续分支。
    for (const key of Object.keys(drafts)) if (!(key in stored) && !draftsTouched.has(key)) delete drafts[key];
    // 逐项遍历 Object.entries(stored)；读取成员值。
    // text：当前文本；此处为 undefined（没有显式提供值）。
    for (const [key, text] of Object.entries(stored)) {
      // 按条件 !draftsTouched.has(key) && key !== draftKey() 选择处理路径；不满足时继续后续分支。
      // 更新 drafts[key]；采用 text。
      if (!draftsTouched.has(key) && key !== draftKey()) drafts[key] = text;
    }
    // 按条件 view.overview 选择处理路径；不满足时继续后续分支。
    // drawSessions：调用绘制会话操作。
    if (view.overview) drawSessions();               // a pen may have come or gone
  } catch { /* not ours to read */ }
});
// a reload or a closed window within the wait would lose the last words typed
// addEventListener：注册事件处理器，事件发生时才运行回调。
addEventListener("pagehide", saveDrafts);
// 保留Draft：在调用或事件触发时处理下方逻辑。
function keepDraft() {
  window.freehandSuggestions?.draftChanged();
  // key：查找键；此处为 调用 draftKey 的结果。 had：had；此处为 调用 hasDraft 的结果。
  const key = draftKey(), had = hasDraft(key);
  // 按条件 (drafts[key] || "") !== input.value 选择处理路径；不满足时继续后续分支。
  // draftsTouched.add：把成员加入去重集合。
  if ((drafts[key] || "") !== input.value) draftsTouched.add(key);
  // 按条件 input.value 选择处理路径；不满足时继续后续分支。
  // 更新 drafts[key]；采用 input.value。
  if (input.value) drafts[key] = input.value; else delete drafts[key];
  // 按条件 view.images.length || pendingAttachments().some((r) => r.image) 选择处理路径；不满足时继续后续分支。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：r＝当前记录或红色通道。
  // 更新 draftImages[key]；采用 view.images。
  if (view.images.length || pendingAttachments().some((r) => r.image)) draftImages[key] = view.images;
  else delete draftImages[key];
  // 按条件 view.files.length || pendingAttachments().some((r) => !r.image) 选择处理路径；不满足时继续后续分支。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：r＝当前记录或红色通道。
  // 更新 draftFiles[key]；采用 view.files。
  if (view.files.length || pendingAttachments().some((r) => !r.image)) draftFiles[key] = view.files;
  else delete draftFiles[key];
  // clearTimeout：撤销旧定时任务，避免过期回调再执行。
  clearTimeout(draftTimer);
  // 更新 draftTimer；采用 调用 setTimeout 的结果。
  draftTimer = setTimeout(saveDrafts, 300);
  // the first character typed, or the last one taken out, moves the session in the sidebar and puts its pen on or off
  // 按条件 view.session && view.overview && had !== hasDraft(key) 选择处理路径；不满足时继续后续分支。
  // drawSessions：调用绘制会话操作。
  if (view.session && view.overview && had !== hasDraft(key)) drawSessions();
}
// bringDraft：在调用或事件触发时处理下方逻辑。
function bringDraft() {
  // hidePopup：调用隐藏Popup操作。
  hidePopup();
  // key：查找键；此处为 调用 draftKey 的结果。
  const key = draftKey();
  // 更新 backlog.at；采用 -1。
  backlog.at = -1;
  // 更新 input.value；采用 drafts[key] || ""。
  input.value = drafts[key] || "";
  // 更新 view.images；采用 draftImages[key] || []。
  view.images = draftImages[key] || [];
  // 更新 view.files；采用 draftFiles[key] || []。
  view.files = draftFiles[key] || [];
  // drawThumbs：调用绘制Thumbs操作。
  drawThumbs();
  // grow：调用grow操作。
  grow();
}

// Text that comes back to the input (a rewound message, messages a stop left unsent) goes before what is being
// typed there, never in its place.
// put内部输入：在调用或事件触发时处理下方逻辑。 参数：text＝当前文本。
function putInInput(text) {
  // typed：typed；此处为 input.value。
  const typed = input.value;
  // setInput：调用设置输入操作。
  setInput(text + (typed.trim() ? "\n\n" + typed : ""), text.length);
  // 更新 backlog.at；采用 -1。
  backlog.at = -1;
  // grow：调用grow操作。
  grow();
}

// *loading*: the page has just loaded, and the input is empty because nothing has been brought to it yet, not
// because the draft of the new session was taken out
// 清空会话：在调用或事件触发时处理下方逻辑。 参数：loading＝正在加载的请求或加载标记。
function clearSession(loading = false) {
  window.freehandSuggestions?.leave();
  // 按条件 !loading 选择处理路径；不满足时继续后续分支。
  // keepDraft：调用保留Draft操作。
  if (!loading) keepDraft();
  // keep：调用保留操作。
  keep("freehand.lastSession", "");
  // stopListening：调用停止Listening操作。
  stopListening();
  // clearTimeout：撤销旧定时任务，避免过期回调再执行。
  clearTimeout(view.retryTimer);
  // Object.assign：调用assign操作。
  Object.assign(view, { retry: null, callNodes: new Set(), session: null, stream: null,
    text: null, tool: null, group: null, waiting: [],
                       userMessages: new Set(), sent: [], workDescription: "" });
  // bringDraft：调用bringDraft操作。
  bringDraft();
  // setWorking：调用设置Working操作。
  setWorking(false);
  // closeDrawer：调用关闭Drawer操作。
  closeDrawer();
  // 按条件 location.hash 选择处理路径；不满足时继续后续分支。
  // history.pushState：调用推送状态操作。
  if (location.hash) history.pushState(null, "", location.pathname);
  // log.replaceChildren：替换容器内容，避免旧节点残留。
  log.replaceChildren(welcome());
  // toBottom：调用转为Bottom操作。
  toBottom();
  // setState：调用设置状态操作。
  setState(null);
  window.freehandSuggestions?.resume();
  // 按条件 view.overview 选择处理路径；不满足时继续后续分支。
  // drawSessions：调用绘制会话操作。
  if (view.overview) drawSessions();
  // drawn again under a menu opened meanwhile (a project that has loaded): the menu keeps the focus, and stays open
  // 按条件 !document.querySelector(".pop") 选择处理路径；不满足时继续后续分支。
  // $("input").focus：把键盘焦点移到目标控件。
  if (!document.querySelector(".pop")) $("input").focus();
}

// carry: the session is being made for what is in the input (picking a model, sending): the text and the images
// stay where they are, instead of the input showing the new session's empty draft
// 打开会话：在调用或事件触发时处理下方逻辑。 参数：id＝id；carry＝carry。
async function openSession(id, carry = false) {
  window.freehandSuggestions?.leave();
  // focusStart：focus开始；此处为 按 typeof document === "undefined" 选择候选值。
  const focusStart = typeof document === "undefined" ? null : document.activeElement;
  // load：加载；此处为 调用 stopListening 的结果。
  const load = stopListening();
  // current：判断异步结果是否仍属于当前页面的函数或当前值；此处为 可重复调用的函数，函数体在调用时才执行。
  // 当前：在调用或事件触发时处理下方逻辑。
  const current = () => load === sessionLoad;
  // data：本次读写的数据；此处为 undefined（没有显式提供值）。
  let data;
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  // 捕获异常；err 保留本次失败原因。
  try {
    // 更新 data；采用 等待 api(`/api/sessions/${id}?history=recent`) 完成后的结果。
    data = await api(`/api/sessions/${id}?history=recent`);
  } catch (err) {
    // 按条件 !current() 选择处理路径；不满足时继续后续分支。
    // 返回 false，本次函数调用到此结束。
    if (!current()) return false;
    window.freehandSuggestions?.resume();
    // 抛出 err，交给调用方的错误路径处理。
    throw err;
  }
  // 按条件 !current() 选择处理路径；不满足时继续后续分支。
  // 返回 false，本次函数调用到此结束。
  if (!current()) return false;
  // 按条件 !data.asset_ticket 选择处理路径；不满足时继续后续分支。
  // 抛出 new Error("This page is from a server that does not issue session tickets; reload i，交给调用方的错误路径处理。
  if (!data.asset_ticket) throw new Error("This page is from a server that does not issue session tickets; reload it.");
  // 更新 view.assetTicket；采用 调用 String 的结果。
  view.assetTicket = String(data.asset_ticket);
  // scheduleAssetTicket：调用scheduleAsset短期资源票据操作。
  scheduleAssetTicket(id, data.asset_ticket_expires_in);
  // 按条件 view.session !== id 选择处理路径；不满足时继续后续分支。
  if (view.session !== id) {
    // closeDrawer：调用关闭Drawer操作。
    closeDrawer();
    // 按条件 carry 选择处理路径；不满足时继续后续分支。
    if (carry) {
      // from：来自；此处为 调用 draftKey 的结果。
      const from = draftKey();
      delete drafts[from];
      // draftsTouched.add：把成员加入去重集合。
      draftsTouched.add(from);
      delete draftImages[from];
      delete draftFiles[from];
      // 更新 view.session；采用 id。
      view.session = id;
      // keepDraft：调用保留Draft操作。
      keepDraft();
    } else {
      // keepDraft：调用保留Draft操作。
      keepDraft();
      // 更新 view.session；采用 id。
      view.session = id;
      // bringDraft：调用bringDraft操作。
      bringDraft();
    }
  }
  // markSeen：调用标记Seen操作。
  markSeen(id);
  // keep：调用保留操作。
  keep("freehand.lastSession", id);
  // 按条件 location.hash !== `#${id}` 选择处理路径；不满足时继续后续分支。
  // history.pushState：调用推送状态操作。
  if (location.hash !== `#${id}`) history.pushState(null, "", `#${id}`);    // Back goes to the one before
  // setState：调用设置状态操作。
  setState(null);
  // drawHistory：调用绘制历史操作。
  drawHistory(data.history, atWork(data.state), data.older, data.previews);
  // setState：调用设置状态操作。
  setState(data.state);
  window.freehandSuggestions?.resume();
  // Focus the loaded conversation now, not after the stream handshake: the person may navigate while it connects.
  // 按条件 typeof document === "undefined" || document.activeElement === focusStart || documen 选择处理路径；不满足时继续后续分支。
  // $("input").focus：把键盘焦点移到目标控件。
  if (typeof document === "undefined" || document.activeElement === focusStart
    || document.activeElement === document.body) $("input").focus();
  // project：当前项目；此处为 按 data.state.project === undefined 选择候选值。
  const project = data.state.project === undefined ? data.state.cwd : data.state.project;
  // loadCommands：调用加载命令操作。
  loadCommands(project);
  // a session whose folder is gone still opens: the sidebar then stays where it was
  // 按条件 project !== view.cwd 选择处理路径；不满足时继续后续分支。
  // drawSessions：调用绘制会话操作。
  if (project !== view.cwd) {
    // 回调：在调用或事件触发时处理下方逻辑。
    // 按条件 current() 选择处理路径；不满足时继续后续分支。
    // drawSessions：调用绘制会话操作。
    await loadOverview(project, current).catch(() => { if (current()) drawSessions(); });
  }
  else drawSessions();
  // 按条件 !current() 选择处理路径；不满足时继续后续分支。
  // 返回 false，本次函数调用到此结束。
  if (!current()) return false;
  // refreshChanged：调用刷新已变更操作。
  refreshChanged();
  // 回调：在调用或事件触发时处理下方逻辑。 参数：resolve＝解析出。
  await new Promise((resolve) => {                // the stream is listening before anything is sent to the session
    // stream：流式连接；此处为 创建 EventSource 实例。
    const stream = new EventSource(authURL(`/api/sessions/${id}/events`));
    // 更新 view.stream；采用 stream。
    view.stream = stream;
    // ready：是否已就绪；此处为 可重复调用的函数，函数体在调用时才执行。
    // 就绪：在调用或事件触发时处理下方逻辑。
    const ready = () => {
      // 按条件 sessionReady === ready 选择处理路径；不满足时继续后续分支。
      // 更新 sessionReady；采用 null。
      if (sessionReady === ready) sessionReady = null;
      // resolve：调用解析出操作。
      resolve();
    };
    // 更新 sessionReady；采用 ready。
    sessionReady = ready;
    // greeted：greeted；此处为 false。
    let greeted = false;
    // 更新 stream.onmessage；采用 可重复调用的函数，函数体在调用时才执行。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：message＝消息文本或消息对象。
    stream.onmessage = (message) => {
      // 按条件 !current() || view.session !== id || view.stream !== stream 选择处理路径；不满足时继续后续分支。
      if (!current() || view.session !== id || view.stream !== stream) {
        // stream.close：调用关闭操作。
        stream.close();
        // ready：调用就绪操作。
        ready();
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        return;
      }
      // ev：当前事件；此处为 调用 JSON.parse 的结果。
      const ev = JSON.parse(message.data);
      // 按条件 typeof notice === "function" && view.reconnecting 选择处理路径；不满足时继续后续分支。
      // 更新 view.reconnecting；采用 false。
      // notice：调用notice操作。
      if (typeof notice === "function" && view.reconnecting) { view.reconnecting = false; notice(""); }
      // 按条件 ev.type === "hello" && greeted 选择处理路径；不满足时继续后续分支。
      if (ev.type === "hello" && greeted) {
        // 按条件 ev.resumed 选择处理路径；不满足时继续后续分支。
        if (ev.resumed) {                             // server replayed missed events via Last-Event-ID
          // show：调用显示操作。
          show(ev);
          // ready：调用就绪操作。
          ready();
          // 返回 undefined（没有显式提供值），本次函数调用到此结束。
          return;
        }
        // guard(openSession)：调用辅助操作。
        guard(openSession)(id);                       // gap exceeded buffer: reload history cleanly
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        return;
      }
      // 按条件 ev.type === "hello" 选择处理路径；不满足时继续后续分支。
      // 更新 greeted；采用 true。
      if (ev.type === "hello") greeted = true;
      // show：调用显示操作。
      show(ev);
      // ready：调用就绪操作。
      ready();
    };
    // 更新 stream.onerror；采用 可重复调用的函数，函数体在调用时才执行。
    // 回调：在调用或事件触发时处理下方逻辑。
    stream.onerror = () => {
      // 按条件 greeted && current() && view.stream === stream && typeof notice === "function" 选择处理路径；不满足时继续后续分支。
      if (greeted && current() && view.stream === stream && typeof notice === "function") {
        // 更新 view.reconnecting；采用 true。
        view.reconnecting = true;
        // notice：调用notice操作。
        notice("Connection interrupted — reconnecting…");
        // The browser gives up when the server refuses (it restarted with a new address) and keeps trying while it
        // is gone: either way, ask the server, and say what the person can do, or pick up again once it is back.
        // 按条件 stream.readyState === EventSource.CLOSED 选择处理路径；不满足时继续后续分支。
        // watchServer：调用监视器服务端操作。
        if (stream.readyState === EventSource.CLOSED) watchServer(id, stream);
      }
      // ready：调用就绪操作。
      ready();
    };
  });
  // 按条件 !current() 选择处理路径；不满足时继续后续分支。
  // 返回 false，本次函数调用到此结束。
  if (!current()) return false;
  // 返回 true，本次函数调用到此结束。
  return true;
}

// 监视器服务端：在调用或事件触发时处理下方逻辑。 参数：id＝id；stream＝流式连接。
function watchServer(id, stream) {
  // check：检查；此处为 可重复调用的函数，函数体在调用时才执行。
  // 检查：在调用或事件触发时处理下方逻辑。
  const check = async () => {
    // 按条件 view.stream !== stream || view.session !== id 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (view.stream !== stream || view.session !== id) return;
    // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
    // 捕获异常；err 保留本次失败原因。
    try {
      await api("/api/ping");
      // 按条件 view.stream !== stream || view.session !== id 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (view.stream !== stream || view.session !== id) return;
      // 更新 view.reconnecting；采用 false。
      view.reconnecting = false;
      // notice：调用notice操作。
      notice("");
      // guard(openSession)：调用辅助操作。
      guard(openSession)(id);                         // back: the session again, as it now is
    } catch (err) {
      // 按条件 view.stream !== stream || view.session !== id 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (view.stream !== stream || view.session !== id) return;
      // notice：调用notice操作。
      notice(err.message);
      // 按条件 err.code === "gone" 选择处理路径；不满足时继续后续分支。
      // setTimeout：调用设置超时操作。
      if (err.code === "gone") setTimeout(check, 3000);
    }
  };
  // setTimeout：调用设置超时操作。
  setTimeout(check, 1000);
}

// 创建会话：在调用或事件触发时处理下方逻辑。
async function createSession() {
  // extra：附加；此处为 window.freehandNewSession?.() || {}。
  const extra = window.freehandNewSession?.() || {};      // a worktree of its own, chosen under the message
  // made：已计算的图形缓存或用于生成唯一 SVG 标识的计数；此处为 可重复调用的函数，函数体在调用时才执行。
  // made：在调用或事件触发时处理下方逻辑。 参数：id＝id。
  const made = (id) => {
    // dispatchEvent：广播自定义事件，让其他组件更新各自状态。
    dispatchEvent(new CustomEvent("freehand-session-created", { detail: { id, ...extra } }));
    // 返回 id，本次函数调用到此结束。
    return id;
  };
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  // 捕获异常；err 保留本次失败原因。
  try {
    // 返回 调用 made 的结果，本次函数调用到此结束。
    return made((await api("/api/sessions", { ...locationBody(), ...extra })).id);
  } catch (err) {
    // 按条件 err.code !== "needs_trust" 选择处理路径；不满足时继续后续分支。
    // 抛出 err，交给调用方的错误路径处理。
    if (err.code !== "needs_trust") throw err;
    // the folder on a line of its own, where it can be read, and what trusting it does and does not mean
    // about：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const about = el("div");
    // folder：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const folder = el("div", "trust-folder");
    // 更新 folder.title；采用 err.project。
    folder.title = err.project;
    // folder.append：把子节点加入当前容器。
    folder.append(icon("folder"), el("span", "", short(err.project)));
    // about.append：把子节点加入当前容器。
    about.append(folder, el("p", "", "Either way, commands run with your permissions: Freehand has no sandbox. "
      + "Use a container for code you do not trust."));
    // trusted：可信；此处为 等待 choose("Do you trust the files in this folder?", about, [ { value: true, label: "Ye 完成后的结果
    // 。
    const trusted = await choose("Do you trust the files in this folder?", about, [
      { value: true, label: "Yes, I trust this folder", detail: "Its AGENTS.md and project skills are loaded" },
      { value: false, label: "No", detail: "Its AGENTS.md and project skills are left out" }]);
    // 按条件 trusted === null 选择处理路径；不满足时继续后续分支。
    // 返回 null，本次函数调用到此结束。
    if (trusted === null) return null;
    await api("/api/trust", { cwd: view.cwd, trusted });
    // 返回 调用 made 的结果，本次函数调用到此结束。
    return made((await api("/api/sessions", { ...locationBody(), ...extra })).id);
  }
}

// 确保会话：在调用或事件触发时处理下方逻辑。
async function ensureSession() {
  // 按条件 view.session 选择处理路径；不满足时继续后续分支。
  // 返回 true，本次函数调用到此结束。
  if (view.session) return true;
  // 按条件 view.opening 选择处理路径；不满足时继续后续分支。
  // 回调：在调用或事件触发时处理下方逻辑。
  if (view.opening) await view.opening.catch(() => {});   // the project just chosen, not the one before it
  // 按条件 view.session 选择处理路径；不满足时继续后续分支。
  // 返回 true，本次函数调用到此结束。
  if (view.session) return true;
  // id：id；此处为 等待 createSession() 完成后的结果。
  const id = await createSession();
  // 按条件 !id 选择处理路径；不满足时继续后续分支。
  // 返回 false，本次函数调用到此结束。
  if (!id) return false;
  // 按条件 !(await openSession(id, true)) 选择处理路径；不满足时继续后续分支。
  // 返回 false，本次函数调用到此结束。
  if (!(await openSession(id, true))) return false;
  // chosen：已选值；此处为 view.next || {}。
  const chosen = view.next || {};                     // picked on the new-session page: now the session's
  // 更新 view.next；采用 null。
  view.next = null;
  // keep：调用保留操作。
  keep("next", null);
  // 逐项遍历 ["model", "reasoning_effort"]；读取成员值。
  // key：查找键；此处为 undefined（没有显式提供值）。
  for (const key of ["model", "reasoning_effort"]) {
    // 按条件 chosen[key] && chosen[key] !== view.state[key] && (key !== "model" || chosen.models 选择处理路径；不满足时继续后续分支。
    if (chosen[key] && chosen[key] !== view.state[key]
        && (key !== "model" || chosen.models_scope === view.state.models_scope)) {
      // setState：调用设置状态操作。
      setState((await api(at("config"), { key, value: chosen[key] })).state);
    }
  }
  // 返回 true，本次函数调用到此结束。
  return true;
}

// ---- the composer -------------------------------------------------------------------------------------------------
// input：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 $ 的结果。
const input = $("input");

// ↑ and ↓ go through what you sent, as in a shell and in the terminal: this session's messages first (read back from
// the session, so in any browser), then what this browser sent in other sessions. Past the newest, ↓ brings back
// what you were typing.
// SENT_KEY：已发送键；此处为 文本 "freehand.sent"。
const SENT_KEY = "freehand.sent";
// backlog：backlog；此处为 按字段组织的对象。
let backlog = { at: -1 };
// 已发送Elsewhere：在调用或事件触发时处理下方逻辑。
function sentElsewhere() {
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  try {
    // all：全部；此处为 调用 JSON.parse 的结果。
    const all = JSON.parse(localStorage.getItem(SENT_KEY) || "[]");
    // 返回 按 Array.isArray(all) 选择候选值，本次函数调用到此结束。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：t＝当前文本片段或时间值。
    return Array.isArray(all) ? all.filter((t) => typeof t === "string") : [];
  } catch {
    // 返回 空数组，本次函数调用到此结束。
    return [];
  }
}
// 记录已发送：在调用或事件触发时处理下方逻辑。 参数：text＝当前文本。
function rememberSent(text) {
  // all：全部；此处为 调用 sentElsewhere().filter 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：t＝当前文本片段或时间值。
  const all = sentElsewhere().filter((t) => t !== text);
  // all.push：按顺序保存新项。
  all.push(text);
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  // localStorage.setItem：写入当前 origin 的浏览器存储。
  try { localStorage.setItem(SENT_KEY, JSON.stringify(all.slice(-100))); } catch { /* full or private */ }
}
// Returns whether it moved through the history; when not, the key moves the caret as usual.
// backlog步长：在调用或事件触发时处理下方逻辑。 参数：older＝older。
function backlogStep(older) {
  // before：变更前的状态；此处为 调用 input.value.slice 的结果。 after：变更后的状态；此处为 调用 input.value.slice 的结果。
  const before = input.value.slice(0, input.selectionStart), after = input.value.slice(input.selectionEnd);
  // a draft is left only from its very start (a long line wraps: ↑ first goes up its rows); a recalled message
  // from its first line, as before
  // 按条件 older && backlog.at < 0 && before 选择处理路径；不满足时继续后续分支。
  // 返回 false，本次函数调用到此结束。
  if (older && backlog.at < 0 && before) return false;
  // 按条件 older ? before.includes("\n") : backlog.at < 0 || after.includes("\n") 选择处理路径；不满足时继续后续分支。
  // 返回 false，本次函数调用到此结束。
  if (older ? before.includes("\n") : backlog.at < 0 || after.includes("\n")) return false;
  // 按条件 backlog.at < 0 选择处理路径；不满足时继续后续分支。
  if (backlog.at < 0) {
    // 更新 backlog；采用 按字段组织的对象。
    backlog = { at: -1, draft: input.value, cursor: log.querySelector(".earlier")?.cursor, list: [] };
    // appendSent：调用追加已发送操作。
    appendSent(backlog, view.sent);
  }
  // next：下一项；此处为 backlog.at + (older ? 1 : -1)。
  const next = backlog.at + (older ? 1 : -1);
  // 按条件 next >= backlog.list.length && !backlog.cursor 选择处理路径；不满足时继续后续分支。
  // 返回 false，本次函数调用到此结束。
  if (next >= backlog.list.length && !backlog.cursor) return false;
  // 更新 backlog.at；采用 next。
  backlog.at = next;
  // 按条件 next < backlog.list.length 选择处理路径；不满足时继续后续分支。
  // showBacklog：调用显示Backlog操作。
  // 按条件 !backlog.loading 选择处理路径；不满足时继续后续分支。
  if (next < backlog.list.length) showBacklog();
  else if (!backlog.loading) void olderInputs(backlog);
  // 返回 true，本次函数调用到此结束。
  return true;
}
// 追加已发送：在调用或事件触发时处理下方逻辑。 参数：browse＝browse；sent＝已经发送的次数或序号。
function appendSent(browse, sent) {
  // fallback：读取失败或缺失时的备用值；此处为 按 browse.cursor 选择候选值。
  const fallback = browse.cursor ? [] : sentElsewhere().reverse();
  // 更新 browse.list；采用 有序数组。
  browse.list = [...new Set([...browse.list, ...sent.slice().reverse(), ...fallback])];
}
// 显示Backlog：在调用或事件触发时处理下方逻辑。
function showBacklog() {
  // setInput：调用设置输入操作。
  setInput(backlog.at < 0 ? backlog.draft : backlog.list[backlog.at]);
  // grow：调用grow操作。
  grow();
}
// olderInputs：在调用或事件触发时处理下方逻辑。 参数：browse＝browse。
async function olderInputs(browse) {
  // Repeated arrows move the requested position while one fetch is pending. A new draft or session wins.
  // load：加载；此处为 sessionLoad。
  const load = sessionLoad;
  // current：判断异步结果是否仍属于当前页面的函数或当前值；此处为 可重复调用的函数，函数体在调用时才执行。
  // 当前：在调用或事件触发时处理下方逻辑。
  const current = () => load === sessionLoad && backlog === browse && browse.at >= browse.list.length;
  // 更新 browse.loading；采用 true。
  browse.loading = true;
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  // 捕获异常；err 保留本次失败原因。
  try {
    // 在 browse.cursor && current() 成立期间持续处理；循环体负责推进状态。
    while (browse.cursor && current()) {
      // page：页面；此处为 等待 api(`/api/sessions/${view.session}?history=sent&before=${encodeURIComponent(browse. 完成后的结果。
      const page = await api(`/api/sessions/${view.session}?history=sent&before=${encodeURIComponent(browse.cursor)}`);
      // 按条件 !current() 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!current()) return;
      // 按条件 document.activeElement !== input 选择处理路径；不满足时继续后续分支。
      // 更新 browse.at；采用 -1。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (document.activeElement !== input) { browse.at = -1; return; }
      // 更新 browse.cursor；采用 page.older。
      browse.cursor = page.older;
      // appendSent：调用追加已发送操作。
      appendSent(browse, page.sent);
    }
    // 更新 browse.at；采用 调用 Math.min 的结果。
    browse.at = Math.min(browse.at, browse.list.length - 1);
    // showBacklog：调用显示Backlog操作。
    showBacklog();
  } catch (err) {
    // 按条件 current() 选择处理路径；不满足时继续后续分支。
    // 更新 browse.at；采用 browse.list.length - 1。
    // toast：调用toast操作。
    if (current()) { browse.at = browse.list.length - 1; toast(err.message); }
  } finally {
    // 更新 browse.loading；采用 false。
    browse.loading = false;
  }
}
// What the page puts in the input, through the editing commands, so Cmd+Z takes it back.
// 设置输入：在调用或事件触发时处理下方逻辑。 参数：text＝当前文本；caret＝caret。
function setInput(text, caret = text.length) {
  window.freehandSuggestions?.editing();
  // 更新 view.settingInput；采用 true。
  view.settingInput = true;
  // input.focus：把键盘焦点移到目标控件。
  input.focus();
  // input.setSelectionRange：调用设置SelectionRange操作。
  input.setSelectionRange(0, input.value.length);
  // done：是否完成或已完成对象；此处为 按 text 选择候选值。
  const done = text ? document.execCommand("insertText", false, text) : document.execCommand("delete");
  // 按条件 !done 选择处理路径；不满足时继续后续分支。
  // 更新 input.value；采用 text。
  if (!done) input.value = text;
  // 更新 view.settingInput；采用 false。
  view.settingInput = false;
  // input.setSelectionRange：调用设置SelectionRange操作。
  input.setSelectionRange(caret, caret);
}

// grow：在调用或事件触发时处理下方逻辑。
function grow() {
  // 更新 input.style.height；采用 文本 "auto"。
  input.style.height = "auto";
  // 更新 input.style.height；采用 按变量插值得到的文本。
  input.style.height = `${Math.min(input.scrollHeight, innerHeight * 0.4)}px`;
  // $("composer").classList.toggle：调用toggle操作。
  $("composer").classList.toggle("shell", input.value.startsWith("!"));
  // drawSendButton：调用绘制发送Button操作。
  drawSendButton();
  // keepDraft：调用保留Draft操作。
  keepDraft();
}

// reveal上次行：在调用或事件触发时处理下方逻辑。
function revealLastLine() {
  // Leave the bottom padding visible too, but never pull a mid-draft edit to the end.
  // 按条件 input.selectionStart === input.value.length 选择处理路径；不满足时继续后续分支。
  // 更新 input.scrollTop；采用 input.scrollHeight。
  if (input.selectionStart === input.value.length) input.scrollTop = input.scrollHeight;
}

// Shift+Enter inside a list: the next line starts with the next marker ("1. " -> "2. ", "- " -> "- "), and on an
// item left empty it ends the list instead, as text editors do. Returns null outside a list.
// continue列表：在调用或事件触发时处理下方逻辑。 参数：text＝当前文本；at＝当前处理位置或索引。
function continueList(text, at) {
  // start：起始位置或起始状态；此处为 text.lastIndexOf("\n", at - 1) + 1。
  const start = text.lastIndexOf("\n", at - 1) + 1;
  // end：结束位置；此处为 按 text.indexOf("\n", at) < 0 选择候选值。
  const end = text.indexOf("\n", at) < 0 ? text.length : text.indexOf("\n", at);
  // m：当前元数据或正则匹配结果；此处为 调用 /^(\s*)(?:(\d{1,3})([.)])|([-*•]))( +)/.exec 的结果。
  const m = /^(\s*)(?:(\d{1,3})([.)])|([-*•]))( +)/.exec(text.slice(start, end));
  // 按条件 !m || at < start + m[0].length 选择处理路径；不满足时继续后续分支。
  // 返回 null，本次函数调用到此结束。
  if (!m || at < start + m[0].length) return null;
  // 按条件 !text.slice(start + m[0].length, end).trim() 选择处理路径；不满足时继续后续分支。
  if (!text.slice(start + m[0].length, end).trim()) {
    // 返回 按字段组织的对象，本次函数调用到此结束。
    return { start, end: start + m[0].length, text: "" };
  }
  // marker：标记；此处为 按 m[2] !== undefined 选择候选值。
  const marker = m[2] !== undefined ? `${Number(m[2]) + 1}${m[3]}` : m[4];
  // insert：插入；此处为 按变量插值得到的文本。
  const insert = `\n${m[1]}${marker}${m[5]}`;
  // 返回 按字段组织的对象，本次函数调用到此结束。
  return { start: at, end: at, text: insert };
}

// 绘制Thumbs：在调用或事件触发时处理下方逻辑。
function drawThumbs() {
  // drawSendButton：调用绘制发送Button操作。
  drawSendButton();
  // keepDraft：调用保留Draft操作。
  keepDraft();
  // box：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 $ 的结果。
  const box = $("thumbs");
  // box.replaceChildren：替换容器内容，避免旧节点残留。
  box.replaceChildren();
  // 更新 box.hidden；采用 !view.images.length && !view.files.length && !attachmentReads.some((r) => r.key ===。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：r＝当前记录或红色通道。
  box.hidden = !view.images.length && !view.files.length && !attachmentReads.some((r) => r.key === draftKey());
  // view.files.forEach：调用用于Each操作。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：file＝当前文件；i＝当前遍历位置。
  view.files.forEach((file, i) => {
    // 按条件 file.path 选择处理路径；不满足时继续后续分支。
    // box.append：把子节点加入当前容器。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (file.path) { box.append(localFileCard(file, i)); return; }
    // chip：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const chip = el("span", "file");
    // 更新 chip.title；采用 按变量插值得到的文本。
    chip.title = `${file.name} · ${file.text.length.toLocaleString()} characters, sent with the message`;
    // type：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const type = el("span", "attachment-type");
    // 更新 type.innerHTML；采用 调用 fileIcon 的结果。
    type.innerHTML = fileIcon(file.name);
    // chip.append：把子节点加入当前容器。
    chip.append(type, el("span", "", file.name),
                el("small", "sub", `Contents · ${file.size ? fileSize(file.size) : file.text.length + " chars"}`));
    // remove：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const remove = el("button", "", "×");
    // 更新 remove.type；采用 文本 "button"。
    remove.type = "button";
    // remove.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    remove.setAttribute("aria-label", `Remove ${file.name}`);
    // remove.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    // view.files.splice：调用splice操作。
    // drawThumbs：调用绘制Thumbs操作。
    // input.focus：把键盘焦点移到目标控件。
    remove.addEventListener("click", () => { view.files.splice(i, 1); drawThumbs(); input.focus(); });
    // chip.append：把子节点加入当前容器。
    chip.append(remove);
    // box.append：把子节点加入当前容器。
    box.append(chip);
  });
  // view.images.forEach：调用用于Each操作。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：image＝当前图片；i＝当前遍历位置。
  view.images.forEach((image, i) => {
    // figure：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const figure = el("figure", "image-thumb");
    // preview：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const preview = el("button", "image-preview");
    // 更新 preview.type；采用 文本 "button"。
    preview.type = "button";
    // size：当前大小；此处为 按 image.originalSize > image.size 选择候选值。
    const size = image.originalSize > image.size ? `${fileSize(image.originalSize)} → ${fileSize(image.size)}`
      : image.size ? fileSize(image.size) : "";
    // 更新 preview.title；采用 image.name + (size ? " · " + size : "")。
    preview.title = image.name + (size ? " · " + size : "");
    // preview.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    preview.setAttribute("aria-haspopup", "dialog");
    // img：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const img = el("img");
    // 更新 img.src；采用 image.url。
    img.src = image.url;
    // 更新 img.alt；采用 image.name。
    img.alt = image.name;
    // preview.append：把子节点加入当前容器。
    preview.append(img);
    // preview.addEventListener：注册事件处理器，事件发生时才运行回调。
    preview.addEventListener("click", viewPicture);
    // remove：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const remove = el("button", "icon image-remove");
    // 更新 remove.type；采用 文本 "button"。
    remove.type = "button";
    // 更新 remove.title；采用 文本 "Remove"。
    remove.title = "Remove";
    // remove.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    remove.setAttribute("aria-label", `Remove the image ${image.name}`);
    // remove.append：把子节点加入当前容器。
    remove.append(icon("close"));
    // remove.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    remove.addEventListener("click", () => {
      // gone：移除内容；此处为 调用 view.images.splice 的结果。
      const [gone] = view.images.splice(i, 1);
      // 按条件 gone?.url?.startsWith("blob:") 选择处理路径；不满足时继续后续分支。
      // URL.revokeObjectURL：调用revoke对象URL操作。
      if (gone?.url?.startsWith("blob:")) URL.revokeObjectURL(gone.url);
      // drawThumbs：调用绘制Thumbs操作。
      drawThumbs();
      // input.focus：把键盘焦点移到目标控件。
      input.focus();
    });
    // figure.append：把子节点加入当前容器。
    figure.append(preview, remove);
    // box.append：把子节点加入当前容器。
    box.append(figure);
  });
  // 逐项遍历 attachmentReads.filter((r) => r.key === draftKey())；读取成员值。
  // read：读取；此处为 undefined（没有显式提供值）。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：r＝当前记录或红色通道。
  for (const read of attachmentReads.filter((r) => r.key === draftKey())) {
    // chip：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const chip = el("span", "file" + (read.error ? " bad" : " reading"));
    // chip.append：把子节点加入当前容器。
    chip.append(el("span", "", read.name), el("small", "", read.error || "Reading contents…"));
    // remove：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const remove = el("button", "", "×");
    // 更新 remove.type；采用 文本 "button"。
    remove.type = "button";
    // remove.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    remove.setAttribute("aria-label", `Remove ${read.name}`);
    // remove.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    remove.addEventListener("click", () => {
      // 更新 read.cancelled；采用 true。
      read.cancelled = true;
      // attachmentReads.splice：调用splice操作。
      attachmentReads.splice(attachmentReads.indexOf(read), 1);
      // drawThumbs：调用绘制Thumbs操作。
      drawThumbs();
    });
    // chip.append：把子节点加入当前容器。
    chip.append(remove);
    // box.append：把子节点加入当前容器。
    box.append(chip);
  }
}

// Local file cards keep paths out of the editable message. Only the path goes to the model, not the thumbnail;
// images and text keep their existing content-attachment behavior. Shift-drop explicitly inserts editable paths.
// filePreviews：文件Previews；此处为 创建 WeakMap 实例。
const filePreviews = new WeakMap();
// 本地文件Card：在调用或事件触发时处理下方逻辑。 参数：file＝当前文件；index＝索引或索引表。
function localFileCard(file, index) {
  // card：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const card = el("figure", "file-card");
  // 更新 card.title；采用 file.path。
  card.title = file.path;
  // preview：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const preview = el("img", "file-card-preview");
  // 更新 preview.alt；采用 文本 ""。
  preview.alt = "";
  // 更新 preview.hidden；采用 true。
  preview.hidden = true;
  // showPreview：显示预览；此处为 可重复调用的函数，函数体在调用时才执行。
  // 显示预览：在调用或事件触发时处理下方逻辑。 参数：url＝目标 URL。
  const showPreview = (url) => {
    // 按条件 !/^data:image\/png;base64,/.test(url || "") 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (!/^data:image\/png;base64,/.test(url || "")) return;
    // 更新 preview.onload；采用 可重复调用的函数，函数体在调用时才执行。
    // 回调：在调用或事件触发时处理下方逻辑。
    // 更新 preview.hidden；采用 false。
    preview.onload = () => { preview.hidden = false; };
    // 更新 preview.onerror；采用 可重复调用的函数，函数体在调用时才执行。
    // 回调：在调用或事件触发时处理下方逻辑。
    // 更新 preview.hidden；采用 true。
    preview.onerror = () => { preview.hidden = true; };
    // 更新 preview.src；采用 url。
    preview.src = url;
  };
  // showPreview：调用显示预览操作。
  showPreview(file.preview);
  filePreviews.get(file)?.then(showPreview);
  // caption：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const caption = el("figcaption", "file-card-caption");
  // type：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const type = el("span", "file-card-type");
  // 更新 type.innerHTML；采用 调用 fileIcon 的结果。
  type.innerHTML = fileIcon(file.name);
  // info：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const info = el("div", "file-card-info");
  // ext：扩展名；此处为 (file.name.match(/\.([a-z0-9]{1,10})$/i) || [])[1]。
  const ext = (file.name.match(/\.([a-z0-9]{1,10})$/i) || [])[1];
  // meta：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const meta = el("small", "file-card-meta");
  // details：细节；此处为 调用 [ext?.toUpperCase(), Number.isFinite(file.size) ? fileSize(file.size) : ""].filter 的结果。
  const details = [ext?.toUpperCase(), Number.isFinite(file.size) ? fileSize(file.size) : ""].filter(Boolean);
  // meta.append：把子节点加入当前容器。
  meta.append(el("span", "", "Local file"), document.createTextNode(details.length ? " · " + details.join(" · ") : ""));
  // info.append：把子节点加入当前容器。
  info.append(el("span", "file-card-name file-name", file.name), meta);
  // remove：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const remove = el("button", "icon file-card-remove");
  // 更新 remove.type；采用 文本 "button"。
  remove.type = "button";
  // 更新 remove.title；采用 文本 "Remove"。
  remove.title = "Remove";
  // remove.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  remove.setAttribute("aria-label", `Remove ${file.name}`);
  // remove.append：把子节点加入当前容器。
  remove.append(icon("close"));
  // remove.addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。
  // view.files.splice：调用splice操作。
  // drawThumbs：调用绘制Thumbs操作。
  // input.focus：把键盘焦点移到目标控件。
  remove.addEventListener("click", () => { view.files.splice(index, 1); drawThumbs(); input.focus(); });
  // caption.append：把子节点加入当前容器。
  caption.append(type, info, remove);
  // card.append：把子节点加入当前容器。
  card.append(preview, caption);
  // 返回 card，本次函数调用到此结束。
  return card;
}

// A browser cannot tell the page where a binary file lives. Desktop references never read it as text or upload it.
// TEXT_MAX：文本最大；此处为 200000。
const TEXT_MAX = 200_000;
// TEXTISH：TEXTISH；此处为 创建 RegExp 实例。
const TEXTISH = new RegExp("\\.(txt|md|markdown|rst|log|csv|tsv|json|jsonl|ya?ml|toml|ini|cfg|conf|env|xml|html?|css|"
  + "scss|less|js|mjs|cjs|jsx|ts|tsx|py|rb|go|rs|java|kt|kts|swift|c|h|cc|cpp|hpp|cs|m|mm|php|pl|lua|r|sql|sh|bash|"
  + "zsh|fish|ps1|bat|vue|svelte|tex|bib|diff|patch|proto|graphql|gradle|make|mk|cmake|dockerfile|gitignore|lock)$",
                         "i");
// Match text media types, not substrings: Office ZIP containers also have "openxmlformats" in their MIME type.
// TEXT_MIME：文本媒体类型；此处为 /^application\/(?:(?:[\w.-]+\+)?(?:json|xml)|(?:x-)?(?:yaml|toml|javascript|typescript|sh|s
// ql))(?:;|$)/i。
const TEXT_MIME =
  /^application\/(?:(?:[\w.-]+\+)?(?:json|xml)|(?:x-)?(?:yaml|toml|javascript|typescript|sh|sql))(?:;|$)/i;
// isText：判断是否文本；此处为 可重复调用的函数，函数体在调用时才执行。
// 判断是否文本：在调用或事件触发时处理下方逻辑。 参数：file＝当前文件。
const isText = (file) => /^text\//.test(file.type)
  || TEXT_MIME.test(file.type) || TEXTISH.test(file.name)
  || /^(Makefile|Dockerfile|LICENSE|README|Gemfile|Procfile)$/i.test(file.name);
// pathOf：路径所属；此处为 可重复调用的函数，函数体在调用时才执行。
// 路径所属：在调用或事件触发时处理下方逻辑。 参数：file＝当前文件。
const pathOf = (file) => (desktop && desktop.pathFor ? desktop.pathFor(file) : "");

// quotePath：quote路径；此处为 可重复调用的函数，函数体在调用时才执行。
// quote路径：在调用或事件触发时处理下方逻辑。 参数：path＝文件或资源路径。
const quotePath = (path) => /\s/.test(path) ? JSON.stringify(path) : path;
// 插入路径：在调用或事件触发时处理下方逻辑。 参数：paths＝待处理路径集合。
function insertPaths(paths) {
  // at：当前处理位置或索引；此处为 input.selectionStart。 text：当前文本；此处为 调用 paths.map(quotePath).join 的结果。
  const at = input.selectionStart, text = paths.map(quotePath).join(" ");
  // before：变更前的状态；此处为 调用 input.value.slice 的结果。 after：变更后的状态；此处为 调用 input.value.slice 的结果。
  const before = input.value.slice(0, at), after = input.value.slice(input.selectionEnd);
  // pad：pad；此处为 按 before && !/\s$/.test(before) 选择候选值。
  const pad = before && !/\s$/.test(before) ? " " : "";
  // setInput：调用设置输入操作。
  setInput(before + pad + text + (after.startsWith(" ") ? "" : " ") + after, (before + pad + text).length + 1);
  // grow：调用grow操作。
  grow();
}

// attachmentReads：attachmentReads；此处为 空数组。
const attachmentReads = [];
// pendingAttachments：待处理附件；此处为 可重复调用的函数，函数体在调用时才执行。
// 待处理附件：在调用或事件触发时处理下方逻辑。
// 回调：在调用或事件触发时处理下方逻辑。 参数：r＝当前记录或红色通道。
const pendingAttachments = () => attachmentReads.filter((r) => r.key === draftKey() && !r.error);
// fileSize：文件大小；此处为 可重复调用的函数，函数体在调用时才执行。
// 文件大小：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
const fileSize = (n) => n < 1000 ? `${n} B` : n < 1e6 ? `${(n / 1000).toFixed(1)} KB` : `${(n / 1e6).toFixed(1)} MB`;
// Keep the wire payload small even when several Retina screenshots are dropped together. Decode
// large originals one at a time; the preview, draft and message all use the same prepared bytes.
// imageWork：图片后台任务；此处为 调用 Promise.resolve 的结果。
let imageWork = Promise.resolve();
// 适配图片：在调用或事件触发时处理下方逻辑。 参数：file＝当前文件；budget＝本次操作预算。
async function fitImage(file, budget) {
  // url：目标 URL；此处为 file.url || URL.createObjectURL(file)。 image：当前图片；此处为 创建 Image 实例。 canvas：创建的 DOM 展示节点，类名和文本由右侧
  // 参数确定；此处为 调用 document.createElement 的结果。
  const url = file.url || URL.createObjectURL(file), image = new Image(), canvas = document.createElement("canvas");
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  try {
    // 回调：在调用或事件触发时处理下方逻辑。 参数：resolve＝解析出；reject＝拒绝。
    await new Promise((resolve, reject) => {
      // 更新 image.onload；采用 resolve。
      image.onload = resolve;
      // 更新 image.onerror；采用 可重复调用的函数，函数体在调用时才执行。
      // 回调：在调用或事件触发时处理下方逻辑。
      image.onerror = () => reject(new Error("Could not read this image"));
      // 更新 image.src；采用 url。
      image.src = url;
    });
    // w：当前宽度或等待对象；此处为 image.naturalWidth。 h：会话根目录或当前句柄；此处为 image.naturalHeight。
    const w = image.naturalWidth, h = image.naturalHeight;
    // 按条件 w * h > 40e6 选择处理路径；不满足时继续后续分支。
    // 抛出 new Error("Too many pixels · limit 40 MP")，交给调用方的错误路径处理。
    if (w * h > 40e6) throw new Error("Too many pixels · limit 40 MP");
    // mime：内容的媒体类型；此处为 按 (file.type || file.mime) === "image/jpeg" 选择候选值。
    const mime = (file.type || file.mime) === "image/jpeg" ? "image/jpeg" : "image/png";
    // scale：scale；此处为 调用 Math.min 的结果。
    let scale = Math.min(1, 4096 / Math.max(w, h));
    // 按初始化、条件、递增顺序循环：i < 8；逐次推进到边界。
    // i：当前遍历位置；此处为 0。
    for (let i = 0; i < 8; i++) {
      // 更新 canvas.width；采用 调用 Math.max 的结果。
      canvas.width = Math.max(1, Math.round(w * scale));
      // 更新 canvas.height；采用 调用 Math.max 的结果。
      canvas.height = Math.max(1, Math.round(h * scale));
      // ctx：ctx；此处为 调用 canvas.getContext 的结果。
      const ctx = canvas.getContext("2d");
      // 更新 ctx.imageSmoothingQuality；采用 文本 "high"。
      ctx.imageSmoothingQuality = "high";
      // ctx.drawImage：调用绘制图片操作。
      ctx.drawImage(image, 0, 0, canvas.width, canvas.height);
      // copy：复制；此处为 等待 new Promise(resolve => canvas.toBlob(resolve, mime, 0.9)) 完成后的结果。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：resolve＝解析出。
      const copy = await new Promise(resolve => canvas.toBlob(resolve, mime, 0.9));
      // 按条件 !copy 选择处理路径；不满足时继续后续分支。
      // 抛出 new Error("Could not resize this image")，交给调用方的错误路径处理。
      if (!copy) throw new Error("Could not resize this image");
      // 按条件 copy.size <= budget 选择处理路径；不满足时继续后续分支。
      // 返回 copy，本次函数调用到此结束。
      if (copy.size <= budget) return copy;
      // 更新 scale；采用 调用 Math.min 的结果。
      scale *= Math.min(0.9, Math.sqrt(budget / copy.size) * 0.96);
    }
    // 抛出 new Error("Too large after resizing")，交给调用方的错误路径处理。
    throw new Error("Too large after resizing");
  } finally {
    // 更新 canvas.width；采用 canvas.height = 0。
    canvas.width = canvas.height = 0;
    // 按条件 !file.url 选择处理路径；不满足时继续后续分支。
    // URL.revokeObjectURL：调用revoke对象URL操作。
    if (!file.url) URL.revokeObjectURL(url);
  }
}

// imageBudget：图片预算；此处为 可重复调用的函数，函数体在调用时才执行。
// 图片预算：在调用或事件触发时处理下方逻辑。
const imageBudget = () => view.state?.image_max_bytes || view.overview?.image_max_bytes || 4e6;
// 读取图片：在调用或事件触发时处理下方逻辑。 参数：file＝当前文件；read＝读取；budget＝本次操作预算。
function readImage(file, read, budget = imageBudget()) {
  // Queue the entire read so a small attachment cannot overtake a screenshot being resized.
  // task：任务；此处为 调用 imageWork.then 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。
  const task = imageWork.then(() => read.cancelled ? null : imageCopy(file, read, budget));
  // 更新 imageWork；采用 调用 task.then 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。
  imageWork = task.then(() => {}, () => {});
  // 返回 task，本次函数调用到此结束。
  return task;
}

// 图片复制：在调用或事件触发时处理下方逻辑。 参数：file＝当前文件；read＝读取；budget＝本次操作预算。
async function imageCopy(file, read, budget) {
  // blob：blob；此处为 按 file.size > budget 选择候选值。
  const blob = file.size > budget ? await fitImage(file, budget) : file;
  // 按条件 read.cancelled 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (read.cancelled) return;
  // data：本次读写的数据；此处为 等待 new Promise((resolve, reject) => { const reader = new FileReader(); reader.onload = 完成后的结果
  // 。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：resolve＝解析出；reject＝拒绝。
  const data = await new Promise((resolve, reject) => {
    // reader：读取器；此处为 创建 FileReader 实例。
    const reader = new FileReader();
    // 更新 reader.onload；采用 可重复调用的函数，函数体在调用时才执行。
    // 回调：在调用或事件触发时处理下方逻辑。
    reader.onload = () => resolve(String(reader.result).split(",")[1]);
    // 更新 reader.onerror；采用 可重复调用的函数，函数体在调用时才执行。
    // 回调：在调用或事件触发时处理下方逻辑。
    reader.onerror = () => reject(new Error("Could not read this image"));
    // reader.readAsDataURL：调用读取As数据URL操作。
    reader.readAsDataURL(blob);
  });
  // 按条件 !read.cancelled 选择处理路径；不满足时继续后续分支。
  // 返回 按字段组织的对象，本次函数调用到此结束。
  if (!read.cancelled) return { name: read.name, size: blob.size, originalSize: file.originalSize || file.size,
                                mime: blob.type, data, url: URL.createObjectURL(blob) };
}

// 挂接：在调用或事件触发时处理下方逻辑。 参数：files＝文件集合；asPaths＝as路径。
function attach(files, asPaths = false) {
  // paths：待处理路径集合；此处为 空数组。 key：查找键；此处为 调用 draftKey 的结果。 texts：待合并文本集合；此处为 view.files。 images：随消息携带的图片；此处为 view.ima
  // ges。
  const paths = [], key = draftKey(), texts = view.files, images = view.images;
  // Hold the original draft's arrays, not view: a slow file read must never land in another conversation.
  // 更新 draftFiles[key]；采用 texts。
  draftFiles[key] = texts;
  // 更新 draftImages[key]；采用 images。
  draftImages[key] = images;
  // 逐项遍历 files；读取成员值。
  // file：当前文件；此处为 undefined（没有显式提供值）。
  for (const file of files) {
    // path：文件或资源路径；此处为 调用 pathOf 的结果。
    const path = pathOf(file);
    // 按条件 path && asPaths 选择处理路径；不满足时继续后续分支。
    // paths.push：按顺序保存新项。
    // 跳过本次剩余处理，进入下一次循环。
    if (path && asPaths) { paths.push(path); continue; }
    // image：当前图片；此处为 调用 /^image\/(png|jpeg|gif|webp)$/.test 的结果。
    const image = /^image\/(png|jpeg|gif|webp)$/.test(file.type);
    // text：当前文本；此处为 !/^image\//.test(file.type) && isText(file)。
    const text = !/^image\//.test(file.type) && isText(file);
    // 按条件 !text && !image 选择处理路径；不满足时继续后续分支。
    if (!text && !image) {
      // 按条件 path 选择处理路径；不满足时继续后续分支。
      if (path) {
        // 按条件 texts.some((f) => f.path === path) 选择处理路径；不满足时继续后续分支。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：f＝当前文件句柄或回调。
        // 跳过本次剩余处理，进入下一次循环。
        if (texts.some((f) => f.path === path)) continue;
        // attached：attached；此处为 按字段组织的对象。
        const attached = { name: file.name, size: file.size, path };
        // texts.push：按顺序保存新项。
        texts.push(attached);
        // 按条件 desktop?.thumbnailFor 选择处理路径；不满足时继续后续分支。
        if (desktop?.thumbnailFor) {
          // A slow/unavailable system preview must not block sending, move drafts, or resurrect a removed file.
          // preview：预览；此处为 调用 Promise.resolve().then(() => desktop.thumbnailFor(file)).catch(() => "").then 的结果。
          // 回调：在调用或事件触发时处理下方逻辑。
          // 回调：在调用或事件触发时处理下方逻辑。 参数：url＝目标 URL。
          const preview = Promise.resolve().then(() => desktop.thumbnailFor(file)).catch(() => "").then((url) => {
            // 按条件 texts.includes(attached) && /^data:image\/png;base64,/.test(url || "") 选择处理路径；不满足时继续后续分支。
            if (texts.includes(attached) && /^data:image\/png;base64,/.test(url || "")) {
              // 更新 attached.preview；采用 url。
              attached.preview = url;
              // saveDrafts：调用保存Drafts操作。
              saveDrafts();
            }
            // 返回 url，本次函数调用到此结束。
            return url;
          });
          // filePreviews.set：更新映射或指定状态。
          filePreviews.set(attached, preview);
        }
        // 跳过本次剩余处理，进入下一次循环。
        continue;
      }
      // attachmentReads.push：按顺序保存新项。
      attachmentReads.push({ key, name: file.name, error: "Requires a local file path" });
      // toast：调用toast操作。
      toast(`${file.name}: only images and text files go with a message here. Put it in the project and mention `
        + "it with @, or attach it as a local file in the desktop app");
      // 跳过本次剩余处理，进入下一次循环。
      continue;
    }
    // read：读取；此处为 按字段组织的对象。
    const read = { key, name: file.name || "image", image };
    // attachmentReads.push：按顺序保存新项。
    attachmentReads.push(read);
    // limit：本次操作上限；此处为 按 image 选择候选值。
    const limit = image ? (view.overview?.image_input_max || 20e6) : TEXT_MAX;
    // 按条件 file.size > limit 选择处理路径；不满足时继续后续分支。
    // 更新 read.error；采用 按变量插值得到的文本。
    // 跳过本次剩余处理，进入下一次循环。
    if (file.size > limit) { read.error = `Too large · limit ${fileSize(limit)}`; continue; }
    // 按条件 image && images.length + pendingAttachments().filter((r) => r.image).length > 8 选择处理路径；不满足时继续后续分支。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：r＝当前记录或红色通道。
    if (image && images.length + pendingAttachments().filter((r) => r.image).length > 8) {
      // 更新 read.error；采用 文本 "Eight images at most"。
      read.error = "Eight images at most";
      // 跳过本次剩余处理，进入下一次循环。
      continue;
    }
    // promise：promise；此处为 按 text 选择候选值。
    const promise = text ? file.text() : readImage(file, read);
    // promise.then((data) => { if (read.cancelled) return; if (text && data.includes("\u0：调用finally操作。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：data＝本次读写的数据。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：err＝错误信息。
    // 按条件 !read.cancelled 选择处理路径；不满足时继续后续分支。
    // 更新 read.error；采用 err.message || "Could not read this file"。
    // 回调：在调用或事件触发时处理下方逻辑。
    // saveDrafts：调用保存Drafts操作。
    // 按条件 draftKey() === key 选择处理路径；不满足时继续后续分支。
    // drawThumbs：调用绘制Thumbs操作。
    promise.then((data) => {
      // 按条件 read.cancelled 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (read.cancelled) return;
      // 按条件 text && data.includes("\u0000") 选择处理路径；不满足时继续后续分支。
      // 抛出 new Error("Not a text file")，交给调用方的错误路径处理。
      if (text && data.includes("\u0000")) throw new Error("Not a text file");
      // 按条件 text 选择处理路径；不满足时继续后续分支。
      // texts.push：按顺序保存新项。
      // images.push：按顺序保存新项。
      if (text) texts.push({ name: file.name, size: file.size, text: data });
      else images.push(data);
      // 更新 draftFiles[key]；采用 texts。
      draftFiles[key] = texts;
      // 更新 draftImages[key]；采用 images。
      draftImages[key] = images;
      // attachmentReads.splice：调用splice操作。
      attachmentReads.splice(attachmentReads.indexOf(read), 1);
    }).catch((err) => { if (!read.cancelled) read.error = err.message || "Could not read this file"; })
      .finally(() => { saveDrafts(); if (draftKey() === key) drawThumbs(); });
  }
  // 按条件 paths.length 选择处理路径；不满足时继续后续分支。
  // insertPaths：调用插入路径操作。
  // toast：调用toast操作。
  if (paths.length) { insertPaths(paths); toast("Paths inserted only — file contents are not attached"); }
  // drawThumbs：调用绘制Thumbs操作。
  drawThumbs();
}

// Keep the existing model-facing representation: local paths, or text contents fenced under their name.
// 附带文件：在调用或事件触发时处理下方逻辑。 参数：text＝当前文本；files＝文件集合。
function withFiles(text, files) {
  // blocks：内容块列表；此处为 调用 files.map 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：f＝当前文件句柄或回调。
  const blocks = files.map((f) => {
    // 按条件 f.path 选择处理路径；不满足时继续后续分支。
    // 返回 调用 quotePath 的结果，本次函数调用到此结束。
    if (f.path) return quotePath(f.path);
    // longest：longest；此处为 调用 Math.max 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：m＝当前元数据或正则匹配结果。
    const longest = Math.max(2, ...[...f.text.matchAll(/`+/g)].map((m) => m[0].length));
    // fence：fence；此处为 调用 "`".repeat 的结果。
    const fence = "`".repeat(longest + 1);
    // lang：lang；此处为 (f.name.match(/\.(\w+)$/) || [])[1] || ""。
    const lang = (f.name.match(/\.(\w+)$/) || [])[1] || "";
    // 返回 按变量插值得到的文本，本次函数调用到此结束。
    return `${f.name}:\n${fence}${lang.toLowerCase()}\n${f.text.replace(/\n$/, "")}\n${fence}`;
  });
  // 返回 调用 [text, ...blocks].filter(Boolean).join 的结果，本次函数调用到此结束。
  return [text, ...blocks].filter(Boolean).join("\n\n");
}

// Images kept with the session (a message's, given back by a rewind) into the input again.
// 挂接Stored：在调用或事件触发时处理下方逻辑。 参数：names＝名称集合。
async function attachStored(names) {
  // sid：会话编号；此处为 view.session。 key：查找键；此处为 调用 draftKey 的结果。 images：随消息携带的图片；此处为 view.images。
  const sid = view.session, key = draftKey(), images = view.images;
  // reads：reads；此处为 调用 (names || []).map 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：name＝当前名称。
  const reads = (names || []).map((name) => ({ name, key, image: true }));
  // attachmentReads.push：按顺序保存新项。
  attachmentReads.push(...reads);
  // 更新 draftImages[key]；采用 images。
  draftImages[key] = images;
  // drawThumbs：调用绘制Thumbs操作。
  drawThumbs();
  // 逐项遍历 reads；读取成员值。
  // read：读取；此处为 undefined（没有显式提供值）。
  for (const read of reads) {
    // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
    // 按条件 !read.cancelled 选择处理路径；不满足时继续后续分支。
    // 更新 read.error；采用 文本 "This image could not be read back"。
    try {
      // response：服务端响应；此处为 等待 fetch(`/api/sessions/${sid}/images/${read.name}`, { headers: window.freehandAuthHea
      // 完成后的结果。
      const response = await fetch(`/api/sessions/${sid}/images/${read.name}`,
                                   { headers: window.freehandAuthHeaders() });
      // 按条件 !response.ok 选择处理路径；不满足时继续后续分支。
      // 抛出 new Error("This image could not be read back")，交给调用方的错误路径处理。
      if (!response.ok) throw new Error("This image could not be read back");
      // blob：blob；此处为 等待 response.blob() 完成后的结果。
      const blob = await response.blob();
      // data：本次读写的数据；此处为 等待 new Promise((resolve, reject) => { const reader = new FileReader(); reader.onload = 完成
      // 后的结果。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：resolve＝解析出；reject＝拒绝。
      const data = await new Promise((resolve, reject) => {
        // reader：读取器；此处为 创建 FileReader 实例。
        const reader = new FileReader();
        // 更新 reader.onload；采用 可重复调用的函数，函数体在调用时才执行。
        // 回调：在调用或事件触发时处理下方逻辑。
        reader.onload = () => resolve(String(reader.result).split(",")[1]);
        // 更新 reader.onerror；采用 reject。
        reader.onerror = reject;
        // reader.readAsDataURL：调用读取As数据URL操作。
        reader.readAsDataURL(blob);
      });
      // 按条件 !read.cancelled 选择处理路径；不满足时继续后续分支。
      if (!read.cancelled) {
        // images.push：按顺序保存新项。
        images.push({ name: read.name, data, size: blob.size, url: URL.createObjectURL(blob) });
        // 更新 draftImages[key]；采用 images。
        draftImages[key] = images;
        // attachmentReads.splice：调用splice操作。
        attachmentReads.splice(attachmentReads.indexOf(read), 1);
      }
    } catch { if (!read.cancelled) read.error = "This image could not be read back"; }
    // 按条件 draftKey() === key 选择处理路径；不满足时继续后续分支。
    // drawThumbs：调用绘制Thumbs操作。
    if (draftKey() === key) drawThumbs();
  }
}

// syncOutbox：在调用或事件触发时处理下方逻辑。
function syncOutbox() {
  // box：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 $ 的结果。
  const box = $("outbox");
  // Keep focused controls and expanded details attached across routine state refreshes.
  // 逐项遍历 [...box.children]；读取成员值。
  // node：当前 DOM 节点；此处为 undefined（没有显式提供值）。
  // 按条件 !view.waiting.includes(node) 选择处理路径；不满足时继续后续分支。
  // node.remove：调用移除操作。
  for (const node of [...box.children]) if (!view.waiting.includes(node)) node.remove();
  // view.waiting.forEach：调用用于Each操作。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：node＝当前 DOM 节点；i＝当前遍历位置。
  // 按条件 box.children[i] !== node 选择处理路径；不满足时继续后续分支。
  // box.insertBefore：调用插入之前操作。
  view.waiting.forEach((node, i) => { if (box.children[i] !== node) box.insertBefore(node, box.children[i] || null); });
  // 更新 box.hidden；采用 !view.waiting.length。
  box.hidden = !view.waiting.length;
}

// 移除Waiting：在调用或事件触发时处理下方逻辑。 参数：ev＝当前事件。
function removeWaiting(ev) {
  // i：当前遍历位置；此处为 调用 view.waiting.findIndex 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
  const i = view.waiting.findIndex((n) => ev.queue_id ? n.dataset.id === ev.queue_id
    : n.dataset.text === ev.text && (!ev.queued || n.dataset.mode !== "queue"));
  // 按条件 i !== -1 选择处理路径；不满足时继续后续分支。
  if (i !== -1) {
    // note：补充说明；此处为 view.waiting.splice(i, 1)[0]。
    const note = view.waiting.splice(i, 1)[0];
    // note.remove：调用移除操作。
    note.remove();
    // 按条件 view.state 选择处理路径；不满足时继续后续分支。
    if (view.state) {
      // queued：已排队；此处为 有序数组。 at：当前处理位置或索引；此处为 调用 queued.indexOf 的结果。
      const queued = [...(view.state.queued || [])], at = queued.indexOf(ev.text);
      // 按条件 at !== -1 选择处理路径；不满足时继续后续分支。
      // queued.splice：调用splice操作。
      if (at !== -1) queued.splice(at, 1);
      // 更新 view.state；采用 按字段组织的对象。
      view.state = { ...view.state, queued };
      // 按条件 view.state.queued_messages 选择处理路径；不满足时继续后续分支。
      if (view.state.queued_messages) {
        // 更新 view.state.queued_messages；采用 调用 view.state.queued_messages.filter 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：e＝当前事件或异常。
        view.state.queued_messages = view.state.queued_messages.filter((e) => e.id !== note.dataset.id);
      }
    }
  }
  // syncOutbox：调用syncOutbox操作。
  syncOutbox();
}

// waitingNode：在调用或事件触发时处理下方逻辑。 参数：entry＝当前记录。
function waitingNode(entry) {
  // sid：会话编号；此处为 view.session。
  const sid = view.session;
  // node：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const node = el("div", "note queued");
  // 更新 node.dataset.text；采用 entry.text。
  node.dataset.text = entry.text;
  // 更新 node.dataset.mode；采用 entry.mode || ""。
  node.dataset.mode = entry.mode || "";
  // 按条件 entry.id 选择处理路径；不满足时继续后续分支。
  // 更新 node.dataset.id；采用 entry.id。
  if (entry.id) node.dataset.id = entry.id;
  // details：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。 summary：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const details = el("details"), summary = el("summary");
  // how：处理方式；此处为 按 entry.mode === "queue" 选择候选值。
  const how = entry.mode === "queue" ? "Queued for after this turn" : "Waiting to be sent";
  // message：消息文本或消息对象；此处为 调用 splitMessageFiles 的结果。
  const message = splitMessageFiles(entry.text);
  // preview：预览；此处为 message.text.split("\n")[0] || [...message.files, ...(entry.images || [])].map((fil。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：file＝当前文件。
  const preview = message.text.split("\n")[0]
    || [...message.files, ...(entry.images || [])].map((file) => file.name).join(", ") || "Attached files";
  // summary.append：把子节点加入当前容器。
  summary.append(el("span", "queue-preview", preview));
  // summary.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  summary.setAttribute("aria-label", how + ": " + preview);
  // details.addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。
  details.addEventListener("toggle", () => {
    // summary.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    summary.setAttribute("aria-label", details.open ? "Collapse queued message" : how + ": " + preview);
  });
  // details.append：把子节点加入当前容器。
  details.append(summary);
  // body：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const body = el("div", "queue-body", message.text);
  // 按条件 message.files.length 选择处理路径；不满足时继续后续分支。
  // body.append：把子节点加入当前容器。
  if (message.files.length) body.append(sentFileList(message.files));
  // 按条件 entry.images?.length 选择处理路径；不满足时继续后续分支。
  if (entry.images?.length) {
    // pics：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const pics = el("div", "pics");
    // 逐项遍历 entry.images；读取成员值。
    // image：当前图片；此处为 undefined（没有显式提供值）。
    for (const image of entry.images) {
      // img：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const img = el("img");
      // 更新 img.src；采用 image.url || authURL(`/api/sessions/${sid}/queued-images/${image.picture}`)。
      img.src = image.url || authURL(`/api/sessions/${sid}/queued-images/${image.picture}`);
      // 更新 img.alt；采用 image.name。
      img.alt = image.name;
      // pics.append：把子节点加入当前容器。
      pics.append(img);
    }
    // pics.addEventListener：注册事件处理器，事件发生时才运行回调。
    pics.addEventListener("click", viewPicture);
    // body.append：把子节点加入当前容器。
    body.append(pics);
  }
  // details.append：把子节点加入当前容器。
  details.append(body);
  // back：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const back = el("button", "link", "take back");
  // 更新 back.type；采用 文本 "button"。
  back.type = "button";
  // 更新 back.title；采用 文本 "Back into the input, before the model reads 。
  back.title = "Back into the input, before the model reads it";
  // back.addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。
  back.addEventListener("click", guard(async () => {
    // 更新 back.disabled；采用 true。
    back.disabled = true;
    // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
    // 更新 back.disabled；采用 false。
    try {
      // Read attachments before withdrawing: a failed read must leave the message safely in the queue.
      // images：随消息携带的图片；此处为 等待 Promise.all((entry.images || []).map(async (image) => { if (image.data) return imag
      //  完成后的结果。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：image＝当前图片。
      const images = await Promise.all((entry.images || []).map(async (image) => {
        // 按条件 image.data 选择处理路径；不满足时继续后续分支。
        // 返回 image，本次函数调用到此结束。
        if (image.data) return image;
        // response：服务端响应；此处为 等待 fetch(`/api/sessions/${sid}/queued-images/${image.picture}`, { headers: window.fre
        // e 完成后的结果。
        const response = await fetch(`/api/sessions/${sid}/queued-images/${image.picture}`,
                                     { headers: window.freehandAuthHeaders() });
        // 按条件 !response.ok 选择处理路径；不满足时继续后续分支。
        // 抛出 new Error("This image could not be read back")，交给调用方的错误路径处理。
        if (!response.ok) throw new Error("This image could not be read back");
        // blob：blob；此处为 等待 response.blob() 完成后的结果。
        const blob = await response.blob();
        // url：目标 URL；此处为 等待 new Promise((resolve, reject) => { const reader = new FileReader(); reader.onload = 完成
        // 后的结果。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：resolve＝解析出；reject＝拒绝。
        const url = await new Promise((resolve, reject) => {
          // reader：读取器；此处为 创建 FileReader 实例。
          const reader = new FileReader();
          // 更新 reader.onload；采用 可重复调用的函数，函数体在调用时才执行。
          // 回调：在调用或事件触发时处理下方逻辑。
          reader.onload = () => resolve(String(reader.result));
          // 更新 reader.onerror；采用 reject。
          reader.onerror = reject;
          // reader.readAsDataURL：调用读取As数据URL操作。
          reader.readAsDataURL(blob);
        });
        // 返回 按字段组织的对象，本次函数调用到此结束。
        return { name: image.name, data: url.split(",")[1], url, size: blob.size };
      }));
      // result：处理结果；此处为 等待 api(`/api/sessions/${sid}/unqueue`, { text: entry.text, queue_id: entry.id }) 完成后的结果。
      const result = await api(`/api/sessions/${sid}/unqueue`, { text: entry.text, queue_id: entry.id });
      // 按条件 view.session === sid 选择处理路径；不满足时继续后续分支。
      if (view.session === sid) {
        // 按条件 result.state 选择处理路径；不满足时继续后续分支。
        // setState：调用设置状态操作。
        // removeWaiting：调用移除Waiting操作。
        if (result.state) setState(result.state); else removeWaiting({ text: entry.text, queue_id: entry.id });
        // restoreUserMessage：调用恢复用户消息操作。
        restoreUserMessage(entry.text);
        // view.images.push：按顺序保存新项。
        view.images.push(...images);
        // drawThumbs：调用绘制Thumbs操作。
        drawThumbs();
        // keepDraft：调用保留Draft操作。
        keepDraft();
        // input.focus：把键盘焦点移到目标控件。
        input.focus();
      } else {
        // A navigation during the request must return input to its own conversation, not discard it.
        // 更新 drafts[sid]；采用 message.text + (drafts[sid] ? "\n\n" + drafts[sid] : "")。
        drafts[sid] = message.text + (drafts[sid] ? "\n\n" + drafts[sid] : "");
        // 更新 draftFiles[sid]；采用 有序数组。
        draftFiles[sid] = [...(draftFiles[sid] || []), ...message.files];
        // 更新 draftImages[sid]；采用 有序数组。
        draftImages[sid] = [...(draftImages[sid] || []), ...images];
        // draftsTouched.add：把成员加入去重集合。
        draftsTouched.add(sid);
        // saveDrafts：调用保存Drafts操作。
        saveDrafts();
      }
    } finally { back.disabled = false; }
  }));
  // node.append：把子节点加入当前容器。
  node.append(details, back);
  // 返回 node，本次函数调用到此结束。
  return node;
}

// syncWaiting：在调用或事件触发时处理下方逻辑。 参数：state＝当前状态。
function syncWaiting(state) {
  // 按条件 state && !Array.isArray(state.queued_messages) && !Array.isArray(state.queued) 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (state && !Array.isArray(state.queued_messages) && !Array.isArray(state.queued)) return;
  // entries：记录列表；此处为 state?.queued_messages || (state?.queued || []).map((text) => ({ text }))。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：text＝当前文本。
  const entries = state?.queued_messages || (state?.queued || []).map((text) => ({ text }));
  // previous：上一次的值；此处为 有序数组。
  const previous = [...view.waiting];
  // 更新 view.waiting；采用 调用 entries.map 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：entry＝当前记录。
  view.waiting = entries.map((entry) => {
    // i：当前遍历位置；此处为 调用 previous.findIndex 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
    const i = previous.findIndex((n) => entry.id ? n.dataset.id === entry.id : n.dataset.text === entry.text);
    // 返回 按 i < 0 选择候选值，本次函数调用到此结束。
    return i < 0 ? waitingNode(entry) : previous.splice(i, 1)[0];
  });
  // syncOutbox：调用syncOutbox操作。
  syncOutbox();
}

// 发送：在调用或事件触发时处理下方逻辑。 参数：mode＝当前处理模式。
async function send(mode = "steer") {
  // 按条件 view.sending 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (view.sending) return;                           // prevent duplicate turns on rapid double-Enter
  // 按条件 pendingAttachments().length 选择处理路径；不满足时继续后续分支。
  // toast：调用toast操作。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (pendingAttachments().length) { toast("Wait for the attached files to finish reading"); return; }
  // 按条件 attachmentReads.some((r) => r.key === draftKey() && r.error) 选择处理路径；不满足时继续后续分支。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：r＝当前记录或红色通道。
  if (attachmentReads.some((r) => r.key === draftKey() && r.error)) {
    // notice：调用notice操作。
    notice("Some attachments could not be added. Remove or reattach the failed files before sending.");
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    return;
  }
  // text：当前文本；此处为 调用 input.value.trim 的结果。
  const text = input.value.trim();
  // 按条件 !text && !view.images.length && !view.files.length 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!text && !view.images.length && !view.files.length) return;
  // 按条件 text 选择处理路径；不满足时继续后续分支。
  // rememberSent：调用记录已发送操作。
  if (text) rememberSent(text);
  // 更新 backlog.at；采用 -1。
  backlog.at = -1;
  // notice：调用notice操作。
  notice("");
  // hidePopup：调用隐藏Popup操作。
  hidePopup();
  // 按条件 text.startsWith("!") 选择处理路径；不满足时继续后续分支。
  // 返回 调用 runShell 的结果，本次函数调用到此结束。
  if (text.startsWith("!")) return runShell(text);
  // 按条件 input.value.startsWith("/") 选择处理路径；不满足时继续后续分支。
  if (input.value.startsWith("/")) {                 // " /like this" goes to the model as it is
    // ran：ran；此处为 调用 runCommand 的结果。
    const ran = runCommand(text);
    // 按条件 ran === "ran" 选择处理路径；不满足时继续后续分支。
    // setInput：调用设置输入操作。
    // grow：调用grow操作。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (ran === "ran") { setInput(""); grow(); return; }
    // 按条件 ran === "unknown" 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (ran === "unknown") return;
  }
  // nothing to send it with yet: the way to connect comes first, before any question about the folder, and what
  // was written stays where it is
  // 按条件 !view.session && view.overview && view.overview.ready === false 选择处理路径；不满足时继续后续分支。
  if (!view.session && view.overview && view.overview.ready === false) {
    // notice：调用notice操作。
    notice(NEEDS_MODEL);
    // 更新 $("notice").firstChild.dataset.needsModel；采用 文本 ""。
    $("notice").firstChild.dataset.needsModel = "";  // the language of the page may change its words
    // connect：调用连接操作。
    connect("chatgpt");
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    return;
  }
  // Development windows can load new UI files against an older service that silently ignores mode.
  // 按条件 mode === "queue" && !view.overview?.message_modes?.includes("queue") 选择处理路径；不满足时继续后续分支。
  if (mode === "queue" && !view.overview?.message_modes?.includes("queue")) {
    // notice：调用notice操作。
    notice("This running service cannot queue a separate turn. Your message has not been sent. "
      + "Wait for running tasks to finish, then restart the local service; reloading the window is not enough.");
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    return;
  }
  // A model switch or restored draft may have a tighter budget than the initial attachment.
  // budget：本次操作预算；此处为 调用 imageBudget 的结果。 draft：draft；此处为 view.images。
  const budget = imageBudget(), draft = view.images;
  // 按条件 draft.some(image => image.size > budget) 选择处理路径；不满足时继续后续分支。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：image＝当前图片。
  if (draft.some(image => image.size > budget)) {
    // 更新 view.sending；采用 true。
    view.sending = true;
    // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
    // 捕获异常；error 保留本次失败原因。
    // notice：调用notice操作。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    // 更新 view.sending；采用 false。
    try {
      // 逐项遍历 draft.entries()；读取成员值。
      // i：当前遍历位置；此处为 undefined（没有显式提供值）。 image：当前图片；此处为 undefined（没有显式提供值）。
      for (const [i, image] of draft.entries()) {
        // 按条件 !(image.size > budget) 选择处理路径；不满足时继续后续分支。
        // 跳过本次剩余处理，进入下一次循环。
        if (!(image.size > budget)) continue;
        // copy：复制；此处为 等待 readImage(image, image, budget) 完成后的结果。
        const copy = await readImage(image, image, budget);
        // 按条件 draft !== view.images || draft[i] !== image 选择处理路径；不满足时继续后续分支。
        // URL.revokeObjectURL：调用revoke对象URL操作。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        if (draft !== view.images || draft[i] !== image) { URL.revokeObjectURL(copy.url); return; }
        // 按条件 image.url.startsWith("blob:") 选择处理路径；不满足时继续后续分支。
        // URL.revokeObjectURL：调用revoke对象URL操作。
        if (image.url.startsWith("blob:")) URL.revokeObjectURL(image.url);
        // 更新 draft[i]；采用 copy。
        draft[i] = copy;
        // drawThumbs：调用绘制Thumbs操作。
        drawThumbs();
      }
    } catch (error) { notice(error.message); return; }
    finally { view.sending = false; }
    // 按条件 input.value.trim() !== text || imageBudget() !== budget || attachmentReads.some(r = 选择处理路径；不满足时继续后续分支。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：r＝当前记录或红色通道。
    if (input.value.trim() !== text || imageBudget() !== budget || attachmentReads.some(r => r.key === draftKey())) {
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      return;
    }
  }
  // 更新 view.sending；采用 true。
  view.sending = true;
  // 更新 view.sentAt；采用 调用 Date.now 的结果。
  view.sentAt = Date.now();
  // images：随消息携带的图片；此处为 view.images。 files：文件集合；此处为 view.files。
  const images = view.images, files = view.files;
  // giveBack：giveBack；此处为 可重复调用的函数，函数体在调用时才执行。
  // giveBack：在调用或事件触发时处理下方逻辑。
  // 更新 input.value；采用 text。
  // 更新 view.images；采用 images。
  // 更新 view.files；采用 files。
  // drawThumbs：调用绘制Thumbs操作。
  // grow：调用grow操作。
  const giveBack = () => { input.value = text; view.images = images; view.files = files; drawThumbs(); grow(); };
  // 更新 input.value；采用 文本 ""。
  input.value = "";
  // 更新 view.images；采用 空数组。
  view.images = [];
  // 更新 view.files；采用 空数组。
  view.files = [];
  // drawThumbs：调用绘制Thumbs操作。
  drawThumbs();
  // grow：调用grow操作。
  grow();
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  // 捕获异常；err 保留本次失败原因。
  try {
    // 按条件 !(await ensureSession()) 选择处理路径；不满足时继续后续分支。
    // giveBack：调用giveBack操作。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (!(await ensureSession())) { giveBack(); return; }
    log.querySelector(".welcome")?.remove();
    // 更新 view.sentPics；采用 按 images.length 选择候选值。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：i＝当前遍历位置。
    view.sentPics = images.length ? images.map((i) => i.url) : null;
    // body：请求、响应或文档正文；此处为 按字段组织的对象。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：name＝当前名称；data＝本次读写的数据。
    const body = { mode, text: withFiles(text, files), images: images.map(({ name, data }) => ({ name, data })) };
    // sentSession：已发送会话；此处为 view.session。 sentState：已发送状态；此处为 view.state。
    const sentSession = view.session, sentState = view.state;
    // result：处理结果；此处为 等待 api(at("message"), body) 完成后的结果。
    const { result } = await api(at("message"), body);
    // 按条件 view.session !== sentSession 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (view.session !== sentSession) return;
    // 按条件 result === "queued" 选择处理路径；不满足时继续后续分支。
    if (result === "queued") {
      // 更新 view.sentPics；采用 null。
      view.sentPics = null;
      // New services publish the authoritative queue over SSE, including to other tabs. Never add a
      // receipt from a late HTTP acknowledgement: the model may already have consumed that message.
      // 按条件 !Array.isArray(view.state?.queued_messages) 选择处理路径；不满足时继续后续分支。
      if (!Array.isArray(view.state?.queued_messages)) {
        // entry：当前记录；此处为 按字段组织的对象。
        const entry = { text: body.text || IMAGE_ONLY_TEXT, mode, images };
        // view.waiting.push：按顺序保存新项。
        view.waiting.push(waitingNode(entry));
        // syncOutbox：调用syncOutbox操作。
        syncOutbox();
      }
    } else {
      // 更新 view.turnStart；采用 调用 Date.now 的结果。
      view.turnStart = Date.now();
      // The event stream can finish a fast turn before its HTTP acknowledgement reaches this window.
      // 按条件 view.state === sentState 选择处理路径；不满足时继续后续分支。
      // setState：调用设置状态操作。
      if (view.state === sentState) setState({ ...view.state, busy: true, stopping: false });
      // loadOverview().catch：调用catch操作。
      // 回调：在调用或事件触发时处理下方逻辑。
      loadOverview().catch(() => {});                 // on the sidebar's list from its first message
      // 更新 view.relist；采用 true。
      view.relist = true;                             // and again once it is on disk: see model_call
    }
  } catch (err) {
    // 更新 view.sentPics；采用 null。
    view.sentPics = null;
    // giveBack：调用giveBack操作。
    giveBack();
    // notice：调用notice操作。
    notice(err.message);
    // 按条件 /freehand login/.test(err.message) 选择处理路径；不满足时继续后续分支。
    // connect：调用连接操作。
    if (/freehand login/.test(err.message)) connect("chatgpt");
  } finally {
    // 更新 view.sending；采用 false。
    view.sending = false;
  }
}

// runShell：运行shell；此处为 可重复调用的函数，函数体在调用时才执行。
// 运行shell：在调用或事件触发时处理下方逻辑。 参数：text＝当前文本。
const runShell = async (text) => {
  // share：占比；此处为 !text.startsWith("!!")。
  const share = !text.startsWith("!!");
  // command：要执行的命令；此处为 调用 text.slice(share ? 1 : 2).trim 的结果。
  const command = text.slice(share ? 1 : 2).trim();
  // 按条件 !command 选择处理路径；不满足时继续后续分支。
  if (!command) {
    // notice：调用notice操作。
    notice("Write a command after ! to run it in your shell (!! keeps its output from the model).");
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    return;
  }
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  // 捕获异常；err 保留本次失败原因。
  try {
    // 按条件 !(await ensureSession()) 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (!(await ensureSession())) return;
    // 更新 input.value；采用 文本 ""。
    input.value = "";
    // grow：调用grow操作。
    grow();
    log.querySelector(".welcome")?.remove();
    await api(at("shell"), { command, share });
  } catch (err) {
    // 按条件 !input.value.trim() 选择处理路径；不满足时继续后续分支。
    // putInInput：调用put内部输入操作。
    if (!input.value.trim()) putInInput(text);       // not run: the command back, to try again
    // notice：调用notice操作。
    notice(err.message);
  }
};

// What typing "/" offers. Each does its thing here, in the page; nothing of it goes to the model.
// COMMANDS：命令；此处为 有序数组。
const COMMANDS = [
  // 回调：在调用或事件触发时处理下方逻辑。
  ["/new", "start a new session in this folder", () => clearSession()],
  // 回调：在调用或事件触发时处理下方逻辑。
  ["/model", "switch the model", () => pickModelAndEffort()],
  // 回调：在调用或事件触发时处理下方逻辑。
  ["/effort", "reasoning effort", () => pickEffort($("model"))],
  // 回调：在调用或事件触发时处理下方逻辑。
  ["/diff", "what the files changed since your last message", () => showChanges()],
  // 回调：在调用或事件触发时处理下方逻辑。
  ["/undo", "put the files back as they were before your last message", () => undo()],
  // 回调：在调用或事件触发时处理下方逻辑。
  ["/rewind", "go back to before one of your messages", () => pickRewind()],
  // 回调：在调用或事件触发时处理下方逻辑。
  ["/context", "look inside the model's context", () => showContext()],
  ["/rename", "give this session a title",
   // 回调：在调用或事件触发时处理下方逻辑。
   () => (view.session ? renameSession(view.session, view.state.title) : toast("there is no session yet"))],
  ["/export", "save this session as a web page",
   // 回调：在调用或事件触发时处理下方逻辑。
   () => (view.session ? void exportSession(view.session) : toast("there is no session yet"))],
  // 回调：在调用或事件触发时处理下方逻辑。
  ["/copy", "copy the model's last reply", () => copyLast()],
  ["/pin", "pin this session to the top of its project, or unpin it",
   // 回调：在调用或事件触发时处理下方逻辑。
   () => (view.session ? flagSession(view.session, "pinned", !view.state.pinned) : toast("there is no session yet"))],
  ["/archive", "archive this session (search still finds it)",
   // 回调：在调用或事件触发时处理下方逻辑。
   () => (view.session ? flagSession(view.session, "archived", !view.state.archived)
     : toast("there is no session yet"))],
  // 回调：在调用或事件触发时处理下方逻辑。
  ["/mcp", "MCP servers", () => openSettings("mcp")],
  // 回调：在调用或事件触发时处理下方逻辑。
  ["/skills", "the skills a session here is told about", () => openSettings("skills")],
  // 回调：在调用或事件触发时处理下方逻辑。
  ["/login", "sign in, or add an API key", () => openSettings("account")],
  // 回调：在调用或事件触发时处理下方逻辑。
  ["/settings", "theme, notifications and the rest", () => openSettings("defaults")],
  // 回调：在调用或事件触发时处理下方逻辑。
  ["/help", "keys and commands", () => help()],
];

// "ran", "unknown" (said so, the text stays in the input), or "message": a command that is a message (the server
// puts in its text), or a path such as /usr/local/bin, sent as it is.
// 运行命令：在调用或事件触发时处理下方逻辑。 参数：text＝当前文本。
function runCommand(text) {
  // name：当前名称；此处为 text.split(/\s/)[0]。
  const name = text.split(/\s/)[0];
  // found：查询或匹配结果；此处为 调用 COMMANDS.find 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：c＝当前字符或组件。
  const found = COMMANDS.find((c) => c[0] === name);
  // 按条件 found 选择处理路径；不满足时继续后续分支。
  // found[2]：调用辅助操作。
  // 返回 文本 "ran"，本次函数调用到此结束。
  if (found) { found[2](); return "ran"; }
  // 按条件 view.commands.some((c) => `/${c.name}` === name.toLowerCase()) 选择处理路径；不满足时继续后续分支。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：c＝当前字符或组件。
  // 返回 文本 "message"，本次函数调用到此结束。
  if (view.commands.some((c) => `/${c.name}` === name.toLowerCase())) return "message";
  // 按条件 name.slice(1).includes("/") || name === "/" 选择处理路径；不满足时继续后续分支。
  // 返回 文本 "message"，本次函数调用到此结束。
  if (name.slice(1).includes("/") || name === "/") return "message";
  // near：near；此处为 调用 [...COMMANDS.map((c) => c[0]), ...view.commands.map((c) => `/${c.name}`)] .find 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：c＝当前字符或组件。
  const near = [...COMMANDS.map((c) => c[0]), ...view.commands.map((c) => `/${c.name}`)]
    .find((c) => c.slice(1, 3) === name.slice(1, 3));
  // notice：调用notice操作。
  notice(`${name} is not a command here${near ? ` (${near}?)` : ""}. Type / to see them; `
    + "start with a space to send it to the model as it is.");
  // 返回 文本 "unknown"，本次函数调用到此结束。
  return "unknown";
}

// fileQuery：文件查询；此处为 0。 fileSuggestPending：文件Suggest待处理；此处为 false。
let fileQuery = 0, fileSuggestPending = false;
// 显示Popup：在调用或事件触发时处理下方逻辑。 参数：items＝待处理条目列表；pick＝当前选择的候选项。
function showPopup(items, pick) {
  // 按条件 items.length 选择处理路径；不满足时继续后续分支。
  if (items.length) window.freehandSuggestions?.cancel();
  // popup：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 $ 的结果。
  const popup = $("popup");
  // 更新 view.popupItems；采用 items。
  view.popupItems = items;
  // 更新 view.popupPick；采用 pick。
  view.popupPick = pick;
  // 更新 view.popupAt；采用 调用 Math.min 的结果。
  view.popupAt = Math.min(view.popupAt, Math.max(items.length - 1, 0));
  // popup.replaceChildren：替换容器内容，避免旧节点残留。
  popup.replaceChildren();
  // 更新 popup.hidden；采用 !items.length。
  popup.hidden = !items.length;
  // items.forEach：调用用于Each操作。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：item＝当前条目；i＝当前遍历位置。
  items.forEach((item, i) => {
    // button：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const button = el("button", i === view.popupAt ? "on" : "");
    // 更新 button.type；采用 文本 "button"。
    button.type = "button";
    // button.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    button.setAttribute("role", "option");
    // button.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    button.setAttribute("aria-selected", String(i === view.popupAt));
    // button.append：把子节点加入当前容器。
    button.append(el("span", "k", item.key), el("span", "d", item.detail || ""));
    // button.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
    // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
    // pick：调用选择操作。
    button.addEventListener("mousedown", (event) => { event.preventDefault(); pick(item); });
    // popup.append：把子节点加入当前容器。
    popup.append(button);
  });
  popup.querySelector(".on")?.scrollIntoView({ block: "nearest" });
}

// 隐藏Popup：在调用或事件触发时处理下方逻辑。
function hidePopup() {
  // 更新 fileQuery；采用 1。
  fileQuery += 1;
  // 更新 fileSuggestPending；采用 false。
  fileSuggestPending = false;
  // 更新 $("popup").hidden；采用 true。
  $("popup").hidden = true;
  // 更新 view.popupItems；采用 空数组。
  view.popupItems = [];
  // 更新 view.popupAt；采用 0。
  view.popupAt = 0;
}

// suggest：在调用或事件触发时处理下方逻辑。
async function suggest() {
  // mine：本方内容；此处为 ++fileQuery。 draft：draft；此处为 调用 draftKey 的结果。
  const mine = ++fileQuery, draft = draftKey();
  // 更新 fileSuggestPending；采用 false。
  fileSuggestPending = false;
  // before：变更前的状态；此处为 调用 input.value.slice 的结果。
  const before = input.value.slice(0, input.selectionStart);
  // 按条件 /^\/[\w-]*$/.test(before) 选择处理路径；不满足时继续后续分支。
  if (/^\/[\w-]*$/.test(before)) {
    // word：当前单词；此处为 调用 before.toLowerCase 的结果。
    const word = before.toLowerCase();
    // items：待处理条目列表；此处为 有序数组。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：c＝当前字符或组件。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：key＝查找键；detail＝详细信息；run＝运行。
    const items = [...COMMANDS.filter((c) => c[0].startsWith(word)).map(([key, detail, run]) => ({ key, detail, run })),
                   // 回调：在调用或事件触发时处理下方逻辑。 参数：c＝当前字符或组件。
                   ...view.commands.filter((c) => `/${c.name}`.startsWith(word))
                     .map((c) => ({ key: `/${c.name}`, detail: c.description, message: true }))];
    // showPopup：调用显示Popup操作。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：item＝当前条目。
    showPopup(items, (item) => {
      // hidePopup：调用隐藏Popup操作。
      hidePopup();
      // 按条件 item.message 选择处理路径；不满足时继续后续分支。
      if (item.message) {                             // a command that is a message: written out, for its words
        // rest：剩余待处理内容；此处为 调用 input.value.slice(input.selectionStart).replace 的结果。
        const rest = input.value.slice(input.selectionStart).replace(/^\s+/, "");
        // setInput：调用设置输入操作。
        setInput(`${item.key} ${rest}`, item.key.length + 1);
        // grow：调用grow操作。
        grow();
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        return;
      }
      // the command's word goes; what was written after it stays
      // setInput：调用设置输入操作。
      setInput(input.value.slice(input.selectionStart).replace(/^\s+/, ""), 0);
      // grow：调用grow操作。
      grow();
      // item.run：调用运行操作。
      item.run();
    });
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    return;
  }
  // mention：mention；此处为 调用 before.match 的结果。
  const mention = before.match(/(^|\s)@([^\s@]*)$/);
  // workdir：任务工作目录；此处为 view.state?.cwd || view.cwd。
  const workdir = view.state?.cwd || view.cwd;
  // 按条件 mention && workdir 选择处理路径；不满足时继续后续分支。
  if (mention && workdir) {
    // 更新 fileSuggestPending；采用 true。
    fileSuggestPending = true;
    // files：文件集合；此处为 等待 api(`/api/files?cwd=${encodeURIComponent(workdir)}&q=${encodeURIComponent(mention[2 完成后的结果
    // 。
    // 回调：在调用或事件触发时处理下方逻辑。
    const { files } = await api(`/api/files?cwd=${encodeURIComponent(workdir)}&q=${encodeURIComponent(mention[2])}`)
      .catch(() => ({ files: [] }));
    // 按条件 mine !== fileQuery 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (mine !== fileQuery) return;
    // 更新 fileSuggestPending；采用 false。
    fileSuggestPending = false;
    // 按条件 draft !== draftKey() || document.activeElement !== input || input.value.slice(0, in 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (draft !== draftKey() || document.activeElement !== input
        || input.value.slice(0, input.selectionStart) !== before) return;
    // showPopup：调用显示Popup操作。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：f＝当前文件句柄或回调。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：item＝当前条目。
    showPopup(files.map((f) => ({ key: f })), (item) => {
      // start：起始位置或起始状态；此处为 before.length - mention[2].length - 1。
      const start = before.length - mention[2].length - 1;
      // setInput：调用设置输入操作。
      setInput(input.value.slice(0, start) + item.key + " " + input.value.slice(input.selectionStart),
               start + item.key.length + 1);
      // hidePopup：调用隐藏Popup操作。
      hidePopup();
      // grow：调用grow操作。
      grow();
    });
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    return;
  }
  // hidePopup：调用隐藏Popup操作。
  hidePopup();
}

// 复制上次：在调用或事件触发时处理下方逻辑。
function copyLast() {
  // says：从页面匹配得到的节点集合；此处为 调用 log.querySelectorAll 的结果。
  const says = log.querySelectorAll(".say:not(.think)");
  // 按条件 says.length 选择处理路径；不满足时继续后续分支。
  // copy：调用复制操作。
  // toast：调用toast操作。
  if (says.length) copy(says[says.length - 1].dataset.raw || says[says.length - 1].textContent, "reply copied");
  else toast("nothing to copy yet");
}

// help：在调用或事件触发时处理下方逻辑。
function help() {
  // openDialog：调用打开Dialog操作。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：box＝容器；done＝是否完成或已完成对象。
  openDialog((box, done) => {
    // box.append：把子节点加入当前容器。
    box.append(el("h2", "", "Keys and commands"));
    // list：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const list = el("div", "list");
    // rows：屏幕行数或展示行集合；此处为 有序数组。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：k＝遍历时的键或位置；d＝当前目录或记录。
    const rows = [["Enter", "send; while working, steer"], [`${MOD}Enter`, "queue until the current turn finishes"],
      ["Shift+Enter", "a new line"],
                  ["↑ ↓", "what you sent before"], ["Esc", "stop the model; close a menu or panel"],
                  [NEW_KEY, "new session"], [`${MOD}K`, "sessions, projects and actions"],
                  [`${MOD}B`, "show or hide the sidebar"],
                  [`${MOD},`, "settings"], [`${MOD}/`, "this list"], ["F2", "rename this session"],
                  ...(desktop ? [[`${MOD}F`, "find in this conversation"]] : []),
                  ["@", "mention a file"], ["!command", "run in your own shell and share it"],
                  ["!!command", "run without sharing"], ...COMMANDS.map(([k, d]) => [k, d]),
                  // 回调：在调用或事件触发时处理下方逻辑。 参数：c＝当前字符或组件。
                  ...view.commands.map((c) => [`/${c.name}`, `${c.description} (sent to the model)`])];
    // 逐项遍历 rows；读取成员值。
    // key：查找键；此处为 undefined（没有显式提供值）。 detail：详细信息；此处为 undefined（没有显式提供值）。
    for (const [key, detail] of rows) {
      // row：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const row = el("button");
      // 更新 row.type；采用 文本 "button"。
      row.type = "button";
      // row.append：把子节点加入当前容器。
      row.append(el("span", "k", key), el("span", "d", detail));
      // list.append：把子节点加入当前容器。
      list.append(row);
    }
    // box.append：把子节点加入当前容器。
    box.append(list);
    // row：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const row = el("div", "row");
    // ok：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const ok = el("button", "btn ink", "Close");
    // ok.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    ok.addEventListener("click", () => done(null));
    // row.append：把子节点加入当前容器。
    row.append(ok);
    // box.append：把子节点加入当前容器。
    box.append(row);
  });
}

// ---- model and effort ---------------------------------------------------------------------------------------------
// Before there is a session, what is picked is kept here and set when the first message makes one: picking a model
// does not start a session (nor ask whether the folder is trusted).
// nextModel：下一项模型；此处为 可重复调用的函数，函数体在调用时才执行。
// 下一项模型：在调用或事件触发时处理下方逻辑。
const nextModel = () => ({ model: view.next?.model || view.overview?.model,
                           reasoning_effort: view.next?.reasoning_effort || view.overview?.reasoning_effort });
// chooseNext：choose下一项；此处为 可重复调用的函数，函数体在调用时才执行。
// choose下一项：在调用或事件触发时处理下方逻辑。 参数：key＝查找键；value＝当前待处理的值；scope＝资源票据可访问的路径范围。
const chooseNext = (key, value, scope) => {
  // 更新 view.next；采用 按字段组织的对象。
  view.next = { ...(view.next || {}), [key]: value };
  // 按条件 key === "model" 选择处理路径；不满足时继续后续分支。
  // 更新 view.next.models_scope；采用 scope ?? view.overview?.models_scope。
  if (key === "model") view.next.models_scope = scope ?? view.overview?.models_scope;
  // keep：调用保留操作。
  keep("next", view.next);
  // drawModel：调用绘制模型操作。
  drawModel();
};

// One panel from the chip, as model pickers go: a search, the models, and the reasoning effort under them. It opens
// at once with the list fetched last (the server keeps it too: a gateway's takes seconds), and a fresh list, fetched
// as it opens, takes its place.
// fetchModels：获取模型；此处为 可重复调用的函数，函数体在调用时才执行。
// 获取模型：在调用或事件触发时处理下方逻辑。
// 回调：在调用或事件触发时处理下方逻辑。 参数：got＝已取得。
const fetchModels = () => (view.session ? api(at("models"))
  : api(withCwd("/api/models")).then((got) => ({ ...got, current: nextModel().model })));

// modelsScope：模型作用范围；此处为 可重复调用的函数，函数体在调用时才执行。
// 模型作用范围：在调用或事件触发时处理下方逻辑。
const modelsScope = () => (view.session ? view.state : view.overview)?.models_scope;
// modelsContext：模型上下文；此处为 可重复调用的函数，函数体在调用时才执行。
// 模型上下文：在调用或事件触发时处理下方逻辑。
const modelsContext = () => JSON.stringify([view.session, modelsScope()]);

// sync模型：在调用或事件触发时处理下方逻辑。
function syncModels() {
  // context：上下文；此处为 调用 modelsContext 的结果。
  const context = modelsContext();
  // 按条件 view.modelsContext === context 选择处理路径；不满足时继续后续分支。
  // 返回 false，本次函数调用到此结束。
  if (view.modelsContext === context) return false;
  // 更新 view.modelsContext；采用 context。
  view.modelsContext = context;
  // 更新 view.models；采用 null。
  view.models = null;
  // 更新 view.modelsError；采用 null。
  view.modelsError = null;
  // 更新 view.modelsLoading；采用 null。
  view.modelsLoading = null;
  // 按条件 document.querySelector(".pop.models") 选择处理路径；不满足时继续后续分支。
  // closeMenus：调用关闭Menus操作。
  if (document.querySelector(".pop.models")) closeMenus();
  // 返回 true，本次函数调用到此结束。
  return true;
}

// prefetch模型：在调用或事件触发时处理下方逻辑。
function prefetchModels() {
  // syncModels：调用sync模型操作。
  syncModels();
  // 按条件 view.modelsLoading 选择处理路径；不满足时继续后续分支。
  // 返回 view.modelsLoading，本次函数调用到此结束。
  if (view.modelsLoading) return view.modelsLoading;
  // context：上下文；此处为 view.modelsContext。 scope：资源票据可访问的路径范围；此处为 调用 modelsScope 的结果。
  const context = view.modelsContext, scope = modelsScope();
  // A response can arrive after switching away and back; only this context's latest request may fill its list.
  // current：判断异步结果是否仍属于当前页面的函数或当前值；此处为 可重复调用的函数，函数体在调用时才执行。
  // 当前：在调用或事件触发时处理下方逻辑。
  const current = () => view.modelsLoading === loading && modelsContext() === context;
  // loading：正在加载的请求或加载标记；此处为 调用 fetchModels() .then((got) => { if (!current()) return; if (got.models_scope && got
  // . 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：got＝已取得。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：err＝错误信息。
  // 按条件 current() && !view.models 选择处理路径；不满足时继续后续分支。
  // 更新 view.modelsError；采用 err.message。
  // 回调：在调用或事件触发时处理下方逻辑。
  // 按条件 view.modelsLoading === loading 选择处理路径；不满足时继续后续分支。
  // 更新 view.modelsLoading；采用 null。
  const loading = fetchModels()
    .then((got) => {
      // 按条件 !current() 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!current()) return;
      // 按条件 got.models_scope && got.models_scope !== scope 选择处理路径；不满足时继续后续分支。
      if (got.models_scope && got.models_scope !== scope) {
        // loadOverview().catch：调用catch操作。
        // 回调：在调用或事件触发时处理下方逻辑。
        loadOverview().catch(() => {});              // the default connection changed while discovery was in flight
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        return;
      }
      // 更新 view.models；采用 got.models || []。
      view.models = got.models || [];
      // 更新 view.modelEfforts；采用 got.efforts || {}。
      view.modelEfforts = got.efforts || {};
      // 更新 view.modelsError；采用 null。
      view.modelsError = null;
      // drawModel：调用绘制模型操作。
      drawModel();                                  // the chip can now tell whether its prefix distinguishes a source
    })
    .catch((err) => { if (current() && !view.models) view.modelsError = err.message; })
    .finally(() => { if (view.modelsLoading === loading) view.modelsLoading = null; });
  // 更新 view.modelsLoading；采用 loading。
  view.modelsLoading = loading;
  // 返回 loading，本次函数调用到此结束。
  return loading;
}

// modelNow：模型当前时刻；此处为 可重复调用的函数，函数体在调用时才执行。
// 模型当前时刻：在调用或事件触发时处理下方逻辑。
const modelNow = () => (view.state ? view.state.pending?.model || view.state.model : nextModel().model);

// Recent and favorite models are kept per connection: one model ID on two services is two different choices.
// The lists kept before, one for every connection, are what a connection shows until its own list is first
// written, so nothing starred disappears; from then on each connection's lists are its own.
// MODEL_LISTS：模型LISTS；此处为 按字段组织的对象。
const MODEL_LISTS = { recent: ["freehand.recentByConnection", "freehand.recentModels"],
                      favorites: ["freehand.favoritesByConnection", "freehand.favoriteModels"] };
// pickerConnection：选择器连接；此处为 可重复调用的函数，函数体在调用时才执行。
// 选择器连接：在调用或事件触发时处理下方逻辑。
const pickerConnection = () => (view.state ? view.state.connection : view.overview?.connection) || "current";
// pickerName：选择器名称；此处为 可重复调用的函数，函数体在调用时才执行。
// 选择器名称：在调用或事件触发时处理下方逻辑。
const pickerName = () => view.overview?.connection_names?.[pickerConnection()]
  || (view.state || view.overview)?.service || "";
// modelLists：模型Lists；此处为 可重复调用的函数，函数体在调用时才执行。
// 模型Lists：在调用或事件触发时处理下方逻辑。 参数：kind＝条目或事件类型。
const modelLists = (kind) => {
  // all：全部；此处为 调用 recall 的结果。
  const all = recall(MODEL_LISTS[kind][0], {});
  // 返回 按 all && typeof all === "object" && !Array.isArray(all) 选择候选值，本次函数调用到此结束。
  return all && typeof all === "object" && !Array.isArray(all) ? all : {};
};
// modelList：模型列表；此处为 可重复调用的函数，函数体在调用时才执行。
// 模型列表：在调用或事件触发时处理下方逻辑。 参数：kind＝条目或事件类型；connection＝连接。
const modelList = (kind, connection = pickerConnection()) => {
  // own：自身；此处为 modelLists(kind)[connection]。
  const own = modelLists(kind)[connection];
  // names：名称集合；此处为 按 Array.isArray(own) 选择候选值。
  const names = Array.isArray(own) ? own : recall(MODEL_LISTS[kind][1], []);
  // 返回 按 Array.isArray(names) 选择候选值，本次函数调用到此结束。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：name＝当前名称。
  return Array.isArray(names) ? names.filter((name) => typeof name === "string") : [];
};
// keepModelList：保留模型列表；此处为 可重复调用的函数，函数体在调用时才执行。
// 保留模型列表：在调用或事件触发时处理下方逻辑。 参数：kind＝条目或事件类型；connection＝连接；names＝名称集合。
const keepModelList = (kind, connection, names) => {
  // keep：调用保留操作。
  keep(MODEL_LISTS[kind][0], { ...modelLists(kind), [connection]: names });
};

// rememberModel：记录模型；此处为 可重复调用的函数，函数体在调用时才执行。
// 记录模型：在调用或事件触发时处理下方逻辑。 参数：picked＝picked；connection＝连接。
const rememberModel = (picked, connection = pickerConnection()) => {
  // recent：近期；此处为 调用 modelList("recent", connection).filter 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
  const recent = modelList("recent", connection).filter((n) => n !== picked);
  // keepModelList：调用保留模型列表操作。
  keepModelList("recent", connection, [picked, ...recent].slice(0, 8));
};

// chooseModel：choose模型；此处为 调用 guard 的结果。
// 回调：在调用或事件触发时处理下方逻辑。 参数：picked＝picked。
const chooseModel = guard(async (picked) => {
  // closeMenus：调用关闭Menus操作。
  closeMenus();
  // input.focus：把键盘焦点移到目标控件。
  input.focus();                                      // back to writing the message the model was picked for
  // before：变更前的状态；此处为 调用 effortNow 的结果。
  const before = effortNow();
  // 按条件 !view.session 选择处理路径；不满足时继续后续分支。
  // 按条件 picked !== modelNow() || view.state.pending?.model 选择处理路径；不满足时继续后续分支。
  if (!view.session) {
    // chooseNext：调用choose下一项操作。
    chooseNext("model", picked);
    // fitted：fitted；此处为 调用 fitEffort 的结果。
    const fitted = fitEffort(before, effortsFor(picked));
    // 按条件 fitted !== before 选择处理路径；不满足时继续后续分支。
    // chooseNext：调用choose下一项操作。
    if (fitted !== before) chooseNext("reasoning_effort", fitted);
    // toast：调用toast操作。
    toast(`model: ${picked}, for this new session${effortChange(before, picked)}`);
  } else if (picked !== modelNow() || view.state.pending?.model) {
    // setState：调用设置状态操作。
    setState((await api(at("config"), { key: "model", value: picked })).state);
    // toast：调用toast操作。
    toast((view.state.busy ? `model: ${picked}, from your next message` : `model: ${picked}`)
      + (view.state.busy ? "" : effortChange(before, picked)));
  }
  // rememberModel：调用记录模型操作。
  rememberModel(picked);
});

// Picking another connection's model on the new-session page makes that connection the default, as Settings'
// "Make default" does, and keeps the picked model pending for the first message. A connection that has no default
// model (the server's own rule: its saved model, or the provider's default) is activated with the picked model in
// one request; the server sets only the model on the stored profile, so edits made elsewhere are never overwritten.
// chooseConnectionModel：choose连接模型；此处为 调用 guard 的结果。
// 回调：在调用或事件触发时处理下方逻辑。 参数：connection＝连接；model＝模型标识。
const chooseConnectionModel = guard(async (connection, model) => {
  // hasDefault：是否包含默认；此处为 调用 Boolean 的结果。
  const hasDefault = Boolean(connection.config.model || connection.default_model);
  await api("/api/workbench/connection", { operation: "activate", id: connection.id,
    ...(hasDefault ? {} : { model }) });
  // closeMenus：调用关闭Menus操作。
  closeMenus();
  // data：本次读写的数据；此处为 等待 loadOverview() 完成后的结果。
  const data = await loadOverview();                // the new default's models and scope, before the pick is set
  // chooseNext：调用choose下一项操作。
  chooseNext("model", model, data.models_scope);    // the pick's own answer: a newer reload cannot take it away
  // rememberModel：调用记录模型操作。
  rememberModel(model, connection.id);
  // toast：调用toast操作。
  toast(hasDefault ? `New conversations will use ${connection.name} with ${model}`
    : `Saved ${model} as ${connection.name}'s default; new conversations will use ${connection.name}`);
  // input.focus：把键盘焦点移到目标控件。
  input.focus();
});

// setEffort：设置推理强度；此处为 调用 guard 的结果。
// 回调：在调用或事件触发时处理下方逻辑。 参数：effort＝推理强度。
const setEffort = guard(async (effort) => {
  // 按条件 !view.session 选择处理路径；不满足时继续后续分支。
  // chooseNext：调用choose下一项操作。
  // setState：调用设置状态操作。
  if (!view.session) chooseNext("reasoning_effort", effort);
  else setState((await api(at("config"), { key: "reasoning_effort", value: effort })).state);
  // input.focus：把键盘焦点移到目标控件。
  input.focus();
});
// effortNow：推理强度当前时刻；此处为 可重复调用的函数，函数体在调用时才执行。
// 推理强度当前时刻：在调用或事件触发时处理下方逻辑。
const effortNow = () => (view.state ? view.state.pending?.reasoning_effort || view.state.reasoning_effort
  : nextModel().reasoning_effort);
// The efforts a model takes at this service. The server lists them for the open session's model, the default one
// and every listed model; any other name (typed, or behind a gateway) is offered every level but "none".
// 推理强度用于：在调用或事件触发时处理下方逻辑。 参数：model＝模型标识。
function effortsFor(model) {
  // 按条件 view.state && model === modelNow() && view.state.efforts 选择处理路径；不满足时继续后续分支。
  // 返回 view.state.efforts，本次函数调用到此结束。
  if (view.state && model === modelNow() && view.state.efforts) return view.state.efforts;
  // 按条件 view.modelEfforts?.[model] 选择处理路径；不满足时继续后续分支。
  // 返回 view.modelEfforts[model]，本次函数调用到此结束。
  if (view.modelEfforts?.[model]) return view.modelEfforts[model];
  // 按条件 !view.state && model === view.overview?.model && view.overview?.efforts 选择处理路径；不满足时继续后续分支。
  // 返回 view.overview.efforts，本次函数调用到此结束。
  if (!view.state && model === view.overview?.model && view.overview?.efforts) return view.overview.efforts;
  // 返回 view.overview?.default_efforts || ["low", "medium", "high", "xhigh", "max"]，本次函数调用到此结束。
  return view.overview?.default_efforts || ["low", "medium", "high", "xhigh", "max"];
}
// Said, not done quietly: a model that does not take the effort set gets the nearest one it does.
// 推理强度Change：在调用或事件触发时处理下方逻辑。 参数：before＝变更前的状态；model＝模型标识。
function effortChange(before, model) {
  // after：变更后的状态；此处为 调用 effortNow 的结果。 offered：当前服务或界面允许选择的候选值；此处为 调用 effortsFor 的结果。
  const after = effortNow(), offered = effortsFor(model);
  // 按条件 !before || !after || after === before || !offered.length 选择处理路径；不满足时继续后续分支。
  // 返回 文本 ""，本次函数调用到此结束。
  if (!before || !after || after === before || !offered.length) return "";
  // 返回 ` · reasoning effort ${effortName(before)} → ${effortName(after, offered)} (${model，本次函数调用到此结束。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：e＝当前事件或异常。
  return ` · reasoning effort ${effortName(before)} → ${effortName(after, offered)} (${model} takes `
    + `${offered.map((e) => effortName(e, offered)).join(", ")})`;
}

// 选择模型And推理强度：在调用或事件触发时处理下方逻辑。
function pickModelAndEffort() {
  // syncModels：调用sync模型操作。
  syncModels();
  // anchor：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 $ 的结果。
  const anchor = $("model");
  // 按条件 toggleMenuClosed(anchor) 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (toggleMenuClosed(anchor)) return;
  // closeMenus：调用关闭Menus操作。
  closeMenus();
  // 更新 view.menuFrom；采用 anchor。
  view.menuFrom = anchor;
  // anchor.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  anchor.setAttribute("aria-expanded", "true");
  // pop：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const pop = el("div", "pop models");
  // pop.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  pop.setAttribute("role", "dialog");
  // pop.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  pop.setAttribute("aria-label", "Model and reasoning effort");
  // search：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const search = el("input");
  // 更新 search.type；采用 文本 "search"。
  search.type = "search";
  // 更新 search.placeholder；采用 文本 "Search models, connections or sources"。
  search.placeholder = "Search models, connections or sources";
  // search.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  search.setAttribute("aria-label", search.placeholder);
  // 更新 search.autocomplete；采用 文本 "off"。
  search.autocomplete = "off";
  // a combobox whose options are the rows below: arrowing through them is announced and Enter on a group row
  // switches the default connection, so the active row is named for assistive technology.
  // search.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  search.setAttribute("role", "combobox");
  // search.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  search.setAttribute("aria-expanded", "true");
  // search.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  search.setAttribute("aria-autocomplete", "list");
  // search.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  search.setAttribute("aria-controls", "model-list");
  // list：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const list = el("div", "model-list");
  // 更新 list.id；采用 文本 "model-list"。
  list.id = "model-list";
  // list.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  list.setAttribute("role", "listbox");
  // list.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  list.setAttribute("aria-label", "Models");
  // groups：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const groups = el("div", "model-groups");        // appended (role, label and all) only when there are groups
  // 更新 groups.id；采用 文本 "model-groups"。
  groups.id = "model-groups";
  // shown：最终展示内容；此处为 空数组。 at：当前处理位置或索引；此处为 -1。 lastQuery：上次查询；此处为 null。 seq：本页面递增修订号，防止过期请求覆盖新状态；此处为 0。
  let shown = [], at = -1, lastQuery = null, seq = 0;
  // groupOrder：分组Order；此处为 空数组。
  let groupOrder = [];                                // the other saved connections, in the overview's order
  // mainName：主入口名称；此处为 调用 pickerName 的结果。
  let mainName = pickerName();
  // groupData：分组数据；此处为 创建 Map 实例。
  const groupData = new Map();                        // connection id -> what its group shows, once it answered
  // a star on each model, as bookmarks have it: on the row under the pointer, and kept in sight once starred.
  // From the keyboard, Mod-D stars the highlighted one.
  // Each connection has its own stars: a group row's are that connection's, the list above the one it runs on.
  // starredOn：starred响应；此处为 可重复调用的函数，函数体在调用时才执行。
  // starred响应：在调用或事件触发时处理下方逻辑。 参数：connection＝连接。
  const starredOn = (connection) => new Set(modelList("favorites", connection?.id ?? pickerConnection()));
  // toggleFavorite：toggleFavorite；此处为 可重复调用的函数，函数体在调用时才执行。
  // toggleFavorite：在调用或事件触发时处理下方逻辑。 参数：name＝当前名称；connection＝连接。
  const toggleFavorite = (name, connection = null) => {
    // id：id；此处为 connection?.id ?? pickerConnection()。 favorites：favorites；此处为 调用 starredOn 的结果。
    const id = connection?.id ?? pickerConnection(), favorites = starredOn(connection);
    // 按条件 favorites.has(name) 选择处理路径；不满足时继续后续分支。
    // favorites.delete：移除失效条目。
    // favorites.add：把成员加入去重集合。
    if (favorites.has(name)) favorites.delete(name); else favorites.add(name);
    // keepModelList：调用保留模型列表操作。
    keepModelList("favorites", id, [...favorites]);
    // draw：调用绘制操作。
    draw();
    // back to the row that was clicked, not to another connection's row that lists the same model id
    // 更新 at；采用 调用 shown.findIndex 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：row＝当前行。
    at = shown.findIndex((row) => row.name === name && row.connection === connection);
    // mark：调用标记操作。
    mark();
    // search.focus：把键盘焦点移到目标控件。
    search.focus();
  };
  // A connection's models with its favorites first, then the ones it used last, then the rest in listed order.
  // ordered：ordered；此处为 可重复调用的函数，函数体在调用时才执行。
  // ordered：在调用或事件触发时处理下方逻辑。 参数：connection＝连接；available＝可用。
  const ordered = (connection, available) => {
    // favorites：favorites；此处为 调用 [...starredOn(connection)].filter 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：name＝当前名称。
    const favorites = [...starredOn(connection)].filter((name) => available.has(name));
    // recent：近期；此处为 调用 modelList("recent", connection?.id ?? pickerConnection()).filter 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：name＝当前名称。
    const recent = modelList("recent", connection?.id ?? pickerConnection()).filter((name) => available.has(name));
    // 返回 有序数组，本次函数调用到此结束。
    return [...new Set([...favorites, ...recent, ...available])];
  };
  // mark：显示标记；此处为 可重复调用的函数，函数体在调用时才执行。
  // 标记：在调用或事件触发时处理下方逻辑。
  const mark = () => {
    // buttons：buttons；此处为 有序数组。
    const buttons = [...list.querySelectorAll("button"), ...groups.querySelectorAll("button")];
    // buttons.forEach：调用用于Each操作。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：b＝第二个操作数或当前对象；i＝当前遍历位置。
    buttons.forEach((b, i) => {
      // b.classList.toggle：调用toggle操作。
      b.classList.toggle("on", i === at);
      // 按条件 i === at 选择处理路径；不满足时继续后续分支。
      // b.scrollIntoView：滚动使目标节点可见。
      if (i === at) b.scrollIntoView({ block: "nearest" });
    });
    // active：活跃；此处为 按 at >= 0 选择候选值。
    const active = at >= 0 ? buttons[at] : null;
    // 按条件 active 选择处理路径；不满足时继续后续分支。
    // search.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    // search.removeAttribute：移除不再适用的节点属性。
    if (active) search.setAttribute("aria-activedescendant", active.id);
    else search.removeAttribute("aria-activedescendant");
  };
  // One row shape for the default list and every group, so the search, the stars and the keyboard behave the same
  // across them. A group row carries its connection and is never marked current: exactly one row is.
  // modelRow：模型行；此处为 可重复调用的函数，函数体在调用时才执行。
  // 模型行：在调用或事件触发时处理下方逻辑。 参数：name＝当前名称；listed＝已列出；connection＝连接；index＝索引或索引表。
  const modelRow = (name, listed, connection, index) => {
    // now：当前时刻；此处为 调用 modelNow 的结果。
    const now = modelNow();
    // current：判断异步结果是否仍属于当前页面的函数或当前值；此处为 !connection && name === now。
    const current = !connection && name === now;
    // button：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const button = el("button", current ? "current" : "");
    // 更新 button.id；采用 按变量插值得到的文本。
    button.id = `model-option-${index}`;
    // 更新 button.type；采用 文本 "button"。
    button.type = "button";
    // 更新 button.tabIndex；采用 -1。
    button.tabIndex = -1;
    // button.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    button.setAttribute("role", "option");
    // button.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    button.setAttribute("aria-selected", String(current));
    // 按条件 connection 选择处理路径；不满足时继续后续分支。
    // 更新 button.dataset.connection；采用 connection.id。
    if (connection) button.dataset.connection = connection.id;
    // button.append：把子节点加入当前容器。
    button.append(listed ? modelName(name, modelLabel(name)) : el("span", "name", `Use “${name}”`));
    // 按条件 current 选择处理路径；不满足时继续后续分支。
    // button.append：把子节点加入当前容器。
    if (current) button.append(icon("check"));        // by the name, so the sources stay in one column
    // models：模型列表；此处为 按 connection 选择候选值。
    const models = connection ? groupData.get(connection.id).models : view.models;
    // source：原始来源；此处为 按 listed 选择候选值。
    const source = listed ? modelOrigin(name, connection?.name || mainName, hasMultipleSources(models)) : "";
    // 按条件 source 选择处理路径；不满足时继续后续分支。
    if (source) {
      // label：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const label = el("span", "source raw", source);
      // 更新 label.title；采用 source。
      label.title = source;
      // button.append：把子节点加入当前容器。
      button.append(label);
    }
    // 更新 button.title；采用 name。
    button.title = name;
    // 按条件 listed 选择处理路径；不满足时继续后续分支。
    if (listed) {                                     // a name only typed is not one to keep
      // starred：starred；此处为 调用 starredOn(connection).has 的结果。
      const starred = starredOn(connection).has(name);
      // star：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const star = el("span", starred ? "star on" : "star");
      // 更新 star.title；采用 按变量插值得到的文本。
      star.title = `${starred ? "Remove from favorites" : "Add to favorites"} (${MOD}D)`;
      // star.append：把子节点加入当前容器。
      star.append(icon("star"));
      // button.append：把子节点加入当前容器。
      button.append(star);
    }
    // button.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
    button.addEventListener("click", (event) => {
      // 按条件 event.target.closest(".star") 选择处理路径；不满足时继续后续分支。
      // toggleFavorite：调用toggleFavorite操作。
      // 按条件 connection 选择处理路径；不满足时继续后续分支。
      // chooseConnectionModel：调用choose连接模型操作。
      // chooseModel：调用choose模型操作。
      if (event.target.closest(".star")) toggleFavorite(name, connection);
      else if (connection) chooseConnectionModel(connection, name);
      else chooseModel(name);
    });
    // button.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    button.addEventListener("pointermove", () => {
      // i：当前遍历位置；此处为 调用 [...list.querySelectorAll("button"), ...groups.querySelectorAll("button")].indexOf 的结果。
      const i = [...list.querySelectorAll("button"), ...groups.querySelectorAll("button")].indexOf(button);
      // 按条件 at !== i 选择处理路径；不满足时继续后续分支。
      // 更新 at；采用 i。
      // mark：调用标记操作。
      if (at !== i) { at = i; mark(); }
    });
    // 返回 button，本次函数调用到此结束。
    return button;
  };
  // draw：绘制；此处为 可重复调用的函数，函数体在调用时才执行。
  // 绘制：在调用或事件触发时处理下方逻辑。
  const draw = () => {
    // typed：typed；此处为 调用 search.value.trim 的结果。 q：当前查询或队列；此处为 调用 typed.toLowerCase 的结果。 now：当前时刻；此处为 调用 modelNow 的
    // 结果。
    const typed = search.value.trim(), q = typed.toLowerCase(), now = modelNow();
    // The highlighted row's identity (name and connection) survives a redraw with the same query, so a late
    // group answer cannot move it. On the first draw and whenever the query changed the initial rule runs: an
    // exact id a group lists first (over the default list's first match), otherwise the first match of the
    // query, otherwise the default connection's current model.
    // queryChanged：查询已变更；此处为 lastQuery !== q。
    const queryChanged = lastQuery !== q;
    // prev：前值；此处为 按 !queryChanged && at >= 0 && at < shown.length 选择候选值。
    const prev = !queryChanged && at >= 0 && at < shown.length ? shown[at] : null;
    // matches：匹配集合；此处为 可重复调用的函数，函数体在调用时才执行。
    // 匹配集合：在调用或事件触发时处理下方逻辑。 参数：name＝当前名称；service＝服务。
    const matches = (name, service) => !q || `${name} ${modelLabel(name)}`.toLowerCase().includes(q)
      || modelOrigin(name, service).toLowerCase().includes(q);
    // list.replaceChildren：替换容器内容，避免旧节点残留。
    list.replaceChildren();
    // available：可用；此处为 创建 Set 实例。
    const available = new Set(view.models || []);
    // Where discovery is unavailable, the configured model and explicitly typed names still work, not global history.
    // 按条件 view.models && !view.models.length && now 选择处理路径；不满足时继续后续分支。
    // available.add：把成员加入去重集合。
    if (view.models && !view.models.length && now) available.add(now);
    // favorites：favorites；此处为 调用 starredOn 的结果。
    const favorites = starredOn(null);
    // recent：近期；此处为 调用 modelList("recent").filter 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：name＝当前名称。
    const recent = modelList("recent").filter((name) => available.has(name));
    // With other connections' groups below, this list is one more group: named for its connection and ordered
    // like the others, as Favorites/Recent/All models headings would read as every connection's.
    // grouped：grouped；此处为 groupOrder.length > 0。
    const grouped = groupOrder.length > 0;
    // 更新 shown；采用 调用 ordered(null, available).filter((name) => matches(name, mainName)) .map 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：name＝当前名称。
    shown = ordered(null, available).filter((name) => matches(name, mainName))
      .map((name) => ({ name, connection: null }));
    // Searching another connection or prefix should highlight its models, not offer the source as a custom ID.
    // 按条件 typed && !shown.length 选择处理路径；不满足时继续后续分支。
    if (typed && !shown.length) {
      // sourceMatch：来源匹配；此处为 调用 groupOrder.some 的结果。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：id＝id；name＝当前名称。
      const sourceMatch = groupOrder.some(({ id, name }) => {
        // data：本次读写的数据；此处为 调用 groupData.get 的结果。
        const data = groupData.get(id);
        // 按条件 name.toLowerCase().includes(q) 选择处理路径；不满足时继续后续分支。
        // 返回 true，本次函数调用到此结束。
        if (name.toLowerCase().includes(q)) return true;
        // models：模型列表；此处为 按 data.models?.length 选择候选值。
        const models = data.models?.length ? data.models : data.current ? [data.current] : [];
        // 返回 调用 models.some 的结果，本次函数调用到此结束。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：model＝模型标识。
        return models.some((model) => modelOrigin(model, name).toLowerCase().includes(q));
      });
      // 按条件 !sourceMatch 选择处理路径；不满足时继续后续分支。
      // shown.push：按顺序保存新项。
      if (!sourceMatch) shown.push({ name: typed, connection: null });
    }
    // 按条件 grouped && (shown.length || !q) 选择处理路径；不满足时继续后续分支。
    if (grouped && (shown.length || !q)) {
      // heading：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const heading = el("h3", "model-heading");
      // heading.append：把子节点加入当前容器。
      heading.append(mainName, " · ", el("span", "", "Default"));
      // list.append：把子节点加入当前容器。
      list.append(heading);
    }
    // 按条件 !view.models 选择处理路径；不满足时继续后续分支。
    // list.append：把子节点加入当前容器。
    if (!view.models) list.append(el("p", "empty", view.modelsError || "Loading models…"));
    // section：section；此处为 文本 ""。
    let section = "";
    // shown.forEach：调用用于Each操作。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：row＝当前行；i＝当前遍历位置。
    shown.forEach((row, i) => {
      // name：当前名称；此处为 row.name。 listed：已列出；此处为 调用 available.has 的结果。
      const name = row.name, listed = available.has(name);
      // group：分组；此处为 按 listed && favorites.has(name) 选择候选值。
      const group = listed && favorites.has(name) ? "Favorites" : recent.includes(name) ? "Recent" : "All models";
      // 按条件 !grouped && group !== section 选择处理路径；不满足时继续后续分支。
      // list.append：把子节点加入当前容器。
      // 更新 section；采用 group。
      if (!grouped && group !== section) { list.append(el("h3", "model-heading", group)); section = group; }
      // list.append：把子节点加入当前容器。
      list.append(modelRow(name, listed, null, i));
    });
    // 按条件 view.models && !view.models.length && !typed 选择处理路径；不满足时继续后续分支。
    if (view.models && !view.models.length && !typed) {
      // list.append：把子节点加入当前容器。
      list.append(el("p", "empty", "This service does not list its models. Type a model's name to use it."));
    }
    // The same filter over the other connections' groups, each fetched on its own below. Groups are drawn in the
    // order their answers arrived, the still-loading ones below: a late answer appends its rows, it never inserts
    // them above rows already shown (a click aimed at one row then cannot land on another).
    // groups.replaceChildren：替换容器内容，避免旧节点残留。
    groups.replaceChildren();
    // settled：settled；此处为 调用 groupOrder.filter 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：connection＝连接。
    const settled = groupOrder.filter((connection) => groupData.get(connection.id)?.state !== "loading");
    // settled.sort：调用排序操作。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：x＝当前输入值或横坐标；y＝纵坐标或当前行号。
    settled.sort((x, y) => groupData.get(x.id).seq - groupData.get(y.id).seq);
    // loading：正在加载的请求或加载标记；此处为 调用 groupOrder.filter 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：connection＝连接。
    const loading = groupOrder.filter((connection) => groupData.get(connection.id)?.state === "loading");
    // order：order；此处为 有序数组。
    const order = [...settled, ...loading];
    // order.forEach：调用用于Each操作。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：connection＝连接。
    order.forEach((connection) => {
      // data：本次读写的数据；此处为 调用 groupData.get 的结果。
      const data = groupData.get(connection.id);
      // group：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const group = el("div", "model-group");
      // group.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      group.setAttribute("role", "group");
      // 按条件 data.state === "loading" 选择处理路径；不满足时继续后续分支。
      // 按条件 data.state === "setup" 选择处理路径；不满足时继续后续分支。
      // 按条件 data.state === "error" 选择处理路径；不满足时继续后续分支。
      if (data.state === "loading") {
        // group.append：把子节点加入当前容器。
        group.append(el("p", "empty", "Loading models…"));
      } else if (data.state === "setup") {
        // group.append：把子节点加入当前容器。
        group.append(el("p", "empty", "Add a key or sign in under Settings → Models."));
      } else if (data.state === "error") {
        // group.append：把子节点加入当前容器。
        group.append(el("p", "empty", data.message));   // the server's message, not a silent disappearance
      } else {
        // listed：已列出；此处为 创建 Set 实例。
        const listed = new Set(data.models);
        // 按条件 !listed.size && data.current 选择处理路径；不满足时继续后续分支。
        // listed.add：把成员加入去重集合。
        if (!listed.size && data.current) listed.add(data.current);
        // group.append：把子节点加入当前容器。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：name＝当前名称。
        group.append(...ordered(connection, listed).filter((name) => matches(name, connection.name)).map((name) => {
          // index：索引或索引表；此处为 shown.length。
          const index = shown.length;
          // shown.push：按顺序保存新项。
          shown.push({ name, connection });
          // 返回 调用 modelRow 的结果，本次函数调用到此结束。
          return modelRow(name, listed.has(name), connection, index);
        }));
        // 按条件 !data.models.length && !q 选择处理路径；不满足时继续后续分支。
        // group.append：把子节点加入当前容器。
        if (!data.models.length && !q) group.append(el("p", "empty", "This connection lists no models."));
      }
      // 按条件 !group.childElementCount 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!group.childElementCount) return;              // the search filtered the group out, heading included
      // heading：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const heading = el("h3", "model-heading", connection.name);
      // 更新 heading.id；采用 按变量插值得到的文本。
      heading.id = `model-group-${connection.id}`;      // the group is named by its heading, so a screen reader
      // group.prepend：调用prepend操作。
      group.prepend(heading);                            // tells apart the same model id in different groups
      // group.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      group.setAttribute("aria-labelledby", heading.id);
      // groups.append：把子节点加入当前容器。
      groups.append(group);
    });
    // The highlight is the row it was on (name and connection) across same-query redraws. Otherwise — the query
    // changed, the row is gone, or nothing was highlighted yet — the initial rule: a namesake in another
    // connection's group is never what Enter picks right after opening the panel.
    // 更新 at；采用 按 prev 选择候选值。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：row＝当前行。
    at = prev ? shown.findIndex((row) => row.name === prev.name && row.connection === prev.connection) : -1;
    // 按条件 at < 0 选择处理路径；不满足时继续后续分支。
    if (at < 0) {
      // An exact id the default connection lists keeps main's behaviour (Enter picks it there); only without
      // one does an exact id another connection lists win — still over "Use “id”" and prefix matches.
      // exactMain：exact主入口；此处为 按 q 选择候选值。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：row＝当前行。
      const exactMain = q ? shown.findIndex((row) => !row.connection && available.has(row.name)
        && row.name.toLowerCase() === q) : -1;
      // exactGroup：exact分组；此处为 按 q 选择候选值。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：row＝当前行。
      const exactGroup = q ? shown.findIndex((row) => row.connection && row.name.toLowerCase() === q) : -1;
      // 按条件 exactMain >= 0 选择处理路径；不满足时继续后续分支。
      // 更新 at；采用 exactMain。
      // 按条件 exactGroup >= 0 选择处理路径；不满足时继续后续分支。
      // 更新 at；采用 exactGroup。
      if (exactMain >= 0) at = exactMain;
      else if (exactGroup >= 0) at = exactGroup;
      else {
        // first：首项或首次处理标记；此处为 调用 shown.findIndex 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：row＝当前行。
        const first = shown.findIndex((row) => !row.connection);
        // 更新 at；采用 按 q 选择候选值。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：row＝当前行。
        at = q ? (shown.length ? 0 : -1)
          : Math.max(shown.findIndex((row) => row.name === now && !row.connection), first >= 0 ? first : -1);
      }
    }
    // 更新 lastQuery；采用 q。
    lastQuery = q;
    // mark：调用标记操作。
    mark();
  };
  // search.addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。
  // draw：调用绘制操作。
  // place：调用位置操作。
  search.addEventListener("input", () => { draw(); place(); });
  // search.addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
  search.addEventListener("keydown", (event) => {
    // 按条件 event.isComposing 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (event.isComposing) return;
    // 按条件 event.key === "ArrowDown" || event.key === "ArrowUp" 选择处理路径；不满足时继续后续分支。
    // 按条件 event.key === "Enter" 选择处理路径；不满足时继续后续分支。
    // 按条件 (event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "d" 选择处理路径；不满足时继续后续分支。
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
      event.preventDefault();
      // 按条件 shown.length 选择处理路径；不满足时继续后续分支。
      // 更新 at；采用 (at + (event.key === "ArrowDown" ? 1 : shown.length - 1)) % shown.length。
      if (shown.length) at = (at + (event.key === "ArrowDown" ? 1 : shown.length - 1)) % shown.length;
      // mark：调用标记操作。
      mark();
    } else if (event.key === "Enter") {
      // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
      event.preventDefault();
      // pick：当前选择的候选项；此处为 shown[at]。
      const pick = shown[at];
      // 按条件 pick 选择处理路径；不满足时继续后续分支。
      if (pick) {
        // 按条件 pick.connection 选择处理路径；不满足时继续后续分支。
        // chooseConnectionModel：调用choose连接模型操作。
        // chooseModel：调用choose模型操作。
        if (pick.connection) chooseConnectionModel(pick.connection, pick.name);
        else chooseModel(pick.name);
      }
    } else if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "d") {
      // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
      event.preventDefault();
      // button：button；此处为 [...list.querySelectorAll("button"), ...groups.querySelectorAll("button")][at]。
      const button = [...list.querySelectorAll("button"), ...groups.querySelectorAll("button")][at];
      // 按条件 shown[at] && button?.querySelector(".star") 选择处理路径；不满足时继续后续分支。
      // toggleFavorite：调用toggleFavorite操作。
      if (shown[at] && button?.querySelector(".star")) toggleFavorite(shown[at].name, shown[at].connection);
    }
  });
  // efforts：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const efforts = el("div", "efforts");
  // efforts.append：把子节点加入当前容器。
  efforts.append(el("span", "sub", "Reasoning effort"));
  {
    // row：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const row = el("div", "seg");
    // row.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    row.setAttribute("role", "group");
    // row.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    row.setAttribute("aria-label", "Reasoning effort");
    // offered：当前服务或界面允许选择的候选值；此处为 调用 effortsFor 的结果。
    const offered = effortsFor(modelNow());
    // 按条件 !offered.length 选择处理路径；不满足时继续后续分支。
    // row.append：把子节点加入当前容器。
    if (!offered.length) row.append(el("span", "sub", "Set by the model"));
    // 逐项遍历 offered；读取成员值。
    // effort：推理强度；此处为 undefined（没有显式提供值）。
    for (const effort of offered) {
      // button：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const button = el("button", effort === effortNow() ? "on" : "", effortName(effort, offered));
      // 更新 button.type；采用 文本 "button"。
      button.type = "button";
      // button.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      button.setAttribute("aria-pressed", String(effort === effortNow()));
      // button.addEventListener：注册事件处理器，事件发生时才运行回调。
      // 回调：在调用或事件触发时处理下方逻辑。
      // closeMenus：调用关闭Menus操作。
      // setEffort：调用设置推理强度操作。
      button.addEventListener("click", () => { closeMenus(); setEffort(effort); });
      // row.append：把子节点加入当前容器。
      row.append(button);
    }
    // efforts.append：把子节点加入当前容器。
    efforts.append(row);
  }
  // pop.append：把子节点加入当前容器。
  pop.append(search, list, efforts);
  // place：位置；此处为 可重复调用的函数，函数体在调用时才执行。
  // 位置：在调用或事件触发时处理下方逻辑。
  const place = () => {
    // box：容器；此处为 调用 anchor.getBoundingClientRect 的结果。
    const box = anchor.getBoundingClientRect();
    // room：可用空间；此处为 Math.max(box.top, innerHeight - box.bottom) - 16。
    const room = Math.max(box.top, innerHeight - box.bottom) - 16;
    // 按条件 groupOrder.length 选择处理路径；不满足时继续后续分支。
    if (groupOrder.length) {
      // With groups, both boxes share the room: the list keeps at least 120px and the groups get the rest, up to
      // 220px. Their heights are fixed from here on, so the panel's size and position stay put while the groups
      // load and answers only fill the reserved space.
      // fixed：fixed；此处为 pop.offsetHeight - list.offsetHeight - groups.offsetHeight。
      const fixed = pop.offsetHeight - list.offsetHeight - groups.offsetHeight;
      // budget：本次操作预算；此处为 room - fixed。
      const budget = room - fixed;
      // 更新 groups.style.maxHeight；采用 按变量插值得到的文本。
      groups.style.maxHeight = `${Math.max(0, Math.min(220, budget - 120))}px`;
      // Once discovery has settled a filter need not leave a blank pane below its matches.
      // filtering：filtering；此处为 search.value.trim() && groupOrder.every(({ id }) => groupData.get(id).state !== "l
      // o。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：id＝id。
      const filtering = search.value.trim() && groupOrder.every(({ id }) => groupData.get(id).state !== "loading");
      // 更新 groups.style.height；采用 按 filtering 选择候选值。
      groups.style.height = filtering ? "auto" : groups.style.maxHeight;
      // 更新 list.style.maxHeight；采用 按变量插值得到的文本。
      list.style.maxHeight = `${Math.max(120, Math.min(340, budget - groups.offsetHeight))}px`;
    } else {
      // 更新 list.style.maxHeight；采用 按变量插值得到的文本。
      list.style.maxHeight = `${Math.max(120, Math.min(340, room - (pop.offsetHeight - list.offsetHeight)))}px`;
    }
    // A shorter result list should not jump across the composer while typing.
    // below：below；此处为 innerHeight - box.bottom > box.top && box.bottom + 6 + pop.offsetHeight < innerHeig。
    const below = innerHeight - box.bottom > box.top && box.bottom + 6 + pop.offsetHeight < innerHeight;
    // left：左侧内容或剩余量；此处为 调用 Math.min 的结果。
    const left = Math.min(Math.max(box.right - pop.offsetWidth, 8), innerWidth - pop.offsetWidth - 8);
    // 更新 pop.style.left；采用 按变量插值得到的文本。
    pop.style.left = `${left}px`;
    // 更新 pop.style.top；采用 按变量插值得到的文本。
    pop.style.top = `${below ? box.bottom + 6 : Math.max(box.top - pop.offsetHeight - 6, 8)}px`;
    // growFrom：调用grow来自操作。
    growFrom(pop, box, left, below);
  };
  // draw：调用绘制操作。
  draw();
  // document.body.append：把子节点加入当前容器。
  document.body.append(pop);
  // place：调用位置操作。
  place();
  // search.focus：把键盘焦点移到目标控件。
  search.focus({ preventScroll: true });
  // watchMenu：调用监视器Menu操作。
  watchMenu(pop, anchor);
  // prefetchModels().then：调用then操作。
  // 回调：在调用或事件触发时处理下方逻辑。
  // 按条件 pop.isConnected 选择处理路径；不满足时继续后续分支。
  // draw：调用绘制操作。
  // place：调用位置操作。
  prefetchModels().then(() => { if (pop.isConnected) { draw(); place(); } });
  // 按条件 !view.session 选择处理路径；不满足时继续后续分支。
  if (!view.session) {
    // The other saved connections' models, one request per connection so a slow one does not hold the others
    // back — the default list's own request included. Only this panel's latest answers are drawn (guarded like
    // prefetchModels is), so an answer arriving after the panel was closed or reopened, or after the context
    // changed, is dropped.
    // context：上下文；此处为 调用 modelsContext 的结果。
    const context = modelsContext();
    // loadGroups：加载分组；此处为 可重复调用的函数，函数体在调用时才执行。
    // 加载分组：在调用或事件触发时处理下方逻辑。
    const loadGroups = async () => {
      // current：判断异步结果是否仍属于当前页面的函数或当前值；此处为 可重复调用的函数，函数体在调用时才执行。
      // 当前：在调用或事件触发时处理下方逻辑。
      const current = () => pop.isConnected && modelsContext() === context;
      // appendGroups：追加分组；此处为 可重复调用的函数，函数体在调用时才执行。
      // 追加分组：在调用或事件触发时处理下方逻辑。
      const appendGroups = () => {
        // groups.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
        groups.setAttribute("role", "listbox");
        // groups.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
        groups.setAttribute("aria-label", "Other connections' models");
        // pop.insertBefore：调用插入之前操作。
        pop.insertBefore(groups, efforts);
        // search.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
        search.setAttribute("aria-controls", "model-list model-groups");
      };
      // overview：overview；此处为 undefined（没有显式提供值）。
      let overview;
      // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
      // 捕获异常；err 保留本次失败原因。
      try {
        // 更新 overview；采用 等待 api("/api/workbench/connections") 完成后的结果。
        overview = await api("/api/workbench/connections");
      } catch (err) {
        // 按条件 current() 选择处理路径；不满足时继续后续分支。
        if (current()) {
          // appendGroups：调用追加分组操作。
          appendGroups();
          // groups.append：把子节点加入当前容器。
          groups.append(el("p", "empty", err.message));
          // place：调用位置操作。
          place();
        }
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        return;
      }
      // 按条件 !current() 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!current()) return;
      // Every overview item is a real connection (Settings' "Your connections" lists them all, the legacy
      // "current" profile included); only the active one is already the default list above.
      // others：其余条目；此处为 调用 (overview.items || []).filter 的结果。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：item＝当前条目。
      const others = (overview.items || []).filter((item) => item.id !== overview.active);
      // 按条件 !others.length 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!others.length) return;                     // one connection: the panel is exactly as before
      // 更新 mainName；采用 (overview.items || []).find((item) => item.id === overview.active)?.name || mainNam。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：item＝当前条目。
      mainName = (overview.items || []).find((item) => item.id === overview.active)?.name || mainName;
      // 更新 groupOrder；采用 others。
      groupOrder = others;
      // others.forEach：调用用于Each操作。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：connection＝连接。
      others.forEach((connection) => {
        // Without credentials its list cannot be fetched — except an OpenAI-compatible service, which lists
        // without a key (the same rule ui._fetch_models uses; its route error, if any, shows inline).
        // canList：判断能否列表；此处为 connection.credential?.ready || connection.config.provider === "openai-chat"。
        const canList = connection.credential?.ready || connection.config.provider === "openai-chat";
        // groupData.set：更新映射或指定状态。
        groupData.set(connection.id, canList ? { state: "loading" } : { state: "setup", seq: seq++ });
      });
      // appendGroups：调用追加分组操作。
      appendGroups();
      // draw：调用绘制操作。
      draw();
      // place：调用位置操作。
      place();
      // others.forEach：调用用于Each操作。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：connection＝连接。
      others.forEach((connection) => {
        // 按条件 groupData.get(connection.id).state !== "loading" 选择处理路径；不满足时继续后续分支。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        if (groupData.get(connection.id).state !== "loading") return;
        // own：自身；此处为 可重复调用的函数，函数体在调用时才执行。
        // 自身：在调用或事件触发时处理下方逻辑。
        const own = () => current() && groupData.get(connection.id)?.state === "loading";
        // fetchConnectionModels(connection.id).then((got) => { if (!own()) return; groupData.：调用catch操作。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：got＝已取得。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：err＝错误信息。
        fetchConnectionModels(connection.id).then((got) => {
          // 按条件 !own() 选择处理路径；不满足时继续后续分支。
          // 返回 undefined（没有显式提供值），本次函数调用到此结束。
          if (!own()) return;
          // groupData.set：更新映射或指定状态。
          groupData.set(connection.id, { state: "ready", models: got.models || [], current: got.current,
                                         seq: seq++ });
          // draw：调用绘制操作。
          draw();                                      // the layout is fixed: answers only fill their group's rows
        }).catch((err) => {
          // 按条件 !own() 选择处理路径；不满足时继续后续分支。
          // 返回 undefined（没有显式提供值），本次函数调用到此结束。
          if (!own()) return;
          // groupData.set：更新映射或指定状态。
          groupData.set(connection.id, { state: "error", message: err.message, seq: seq++ });
          // draw：调用绘制操作。
          draw();
        });
      });
    };
    // loadGroups：调用加载分组操作。
    loadGroups();
  }
}

// 选择推理强度：在调用或事件触发时处理下方逻辑。 参数：anchor＝当前预览依附的标记节点。
function pickEffort(anchor) {
  // offered：当前服务或界面允许选择的候选值；此处为 调用 effortsFor 的结果。
  const offered = effortsFor(modelNow());
  // 按条件 !offered.length 选择处理路径；不满足时继续后续分支。
  // toast：调用toast操作。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!offered.length) { toast(`The reasoning effort of ${modelNow()} is set by the model`); return; }
  // popMenu：调用popMenu操作。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：effort＝推理强度。
  // 回调：在调用或事件触发时处理下方逻辑。
  popMenu(anchor, ["reasoning effort", ...offered.map((effort) => [
    effortName(effort, offered).toLowerCase() + (effort === effortNow() ? "  ✓" : ""), () => setEffort(effort)])]);
}

// ---- the drawer: changes, context ---------------------------------------------------------------------------------
// drawerFocusFrom：drawerFocus来自；此处为 null。
let drawerFocusFrom = null;
// 打开Drawer：在调用或事件触发时处理下方逻辑。 参数：kind＝条目或事件类型；title＝界面标题；tools＝模型可调用的工具描述；body＝请求、响应或文档正文。
function openDrawer(kind, title, tools, body) {
  // 按条件 !view.drawer 选择处理路径；不满足时继续后续分支。
  // 更新 drawerFocusFrom；采用 document.activeElement。
  if (!view.drawer) drawerFocusFrom = document.activeElement;
  // reading：reading；此处为 调用 readingPosition 的结果。
  const reading = readingPosition();
  // 按条件 view.drawer === "files" && kind !== "files" 选择处理路径；不满足时继续后续分支。
  // savePreviewScroll：调用保存预览Scroll操作。
  if (view.drawer === "files" && kind !== "files") savePreviewScroll();
  // 按条件 view.drawer !== kind 选择处理路径；不满足时继续后续分支。
  // 推进 drawerRequest 的计数，使后续判断使用最新状态。
  if (view.drawer !== kind) drawerRequest++;
  // 更新 view.drawer；采用 kind。
  view.drawer = kind;
  // 更新 $("drawer-title").textContent；采用 title。
  $("drawer-title").textContent = title;
  // $("drawer-tools").replaceChildren：替换容器内容，避免旧节点残留。
  $("drawer-tools").replaceChildren(...tools);
  // container：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 $ 的结果。
  const container = $("drawer-body");
  // 按条件 kind === "files" 选择处理路径；不满足时继续后续分支。
  // container.replaceChildren：替换容器内容，避免旧节点残留。
  if (kind === "files") {
    // Replace the header without moving the still-connected document host (PDF viewers reload on reparenting).
    // 逐项遍历 [...container.childNodes]；读取成员值。
    // node：当前 DOM 节点；此处为 undefined（没有显式提供值）。
    // 按条件 !body.includes(node) 选择处理路径；不满足时继续后续分支。
    // node.remove：调用移除操作。
    for (const node of [...container.childNodes]) if (!body.includes(node)) node.remove();
    // body.forEach：调用用于Each操作。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：node＝当前 DOM 节点；i＝当前遍历位置。
    // 按条件 container.childNodes[i] !== node 选择处理路径；不满足时继续后续分支。
    // container.insertBefore：调用插入之前操作。
    body.forEach((node, i) => { if (container.childNodes[i] !== node) container.insertBefore(node,
      container.childNodes[i] || null); });
  } else container.replaceChildren(...body);
  // $("drawer").classList.toggle：调用toggle操作。
  $("drawer").classList.toggle("document-preview", kind === "files");
  // 更新 $("drawer-body").scrollTop；采用 0。
  $("drawer-body").scrollTop = 0;
  // 更新 $("drawer").hidden；采用 false。
  $("drawer").hidden = false;
  // $("app").classList.add：把成员加入去重集合。
  $("app").classList.add("drawer");
  window.freehandPanels?.drawTabs(kind);
  // restoreReading：调用恢复Reading操作。
  restoreReading(reading);
  // $("app").classList.remove：调用移除操作。
  $("app").classList.remove("nav");
  // drawSideButtons：调用绘制SideButtons操作。
  drawSideButtons();
}

// an empty panel says what would be there, and how it gets there, in the middle of the space it would fill
// panel空：在调用或事件触发时处理下方逻辑。 参数：glyph＝glyph；title＝界面标题；detail＝详细信息；actions＝操作。
function panelEmpty(glyph, title, detail, ...actions) {
  // box：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const box = el("div", "panel-empty");
  // mark：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const mark = el("span", "mark");
  // mark.append：把子节点加入当前容器。
  mark.append(icon(glyph));
  // box.append：把子节点加入当前容器。
  box.append(mark, el("h3", "", title));
  // 按条件 detail 选择处理路径；不满足时继续后续分支。
  // box.append：把子节点加入当前容器。
  if (detail) box.append(el("p", "", detail));
  // 按条件 actions.length 选择处理路径；不满足时继续后续分支。
  if (actions.length) {
    // row：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const row = el("div", "actions");
    // row.append：把子节点加入当前容器。
    row.append(...actions);
    // box.append：把子节点加入当前容器。
    box.append(row);
  }
  // 返回 box，本次函数调用到此结束。
  return box;
}

// 关闭Drawer：在调用或事件触发时处理下方逻辑。
function closeDrawer() {
  // returnFocus：returnFocus；此处为 调用 $("drawer").contains 的结果。
  const returnFocus = $("drawer").contains(document.activeElement);
  // reading：reading；此处为 调用 readingPosition 的结果。
  const reading = readingPosition();
  // 按条件 view.drawer === "files" 选择处理路径；不满足时继续后续分支。
  // savePreviewScroll：调用保存预览Scroll操作。
  if (view.drawer === "files") savePreviewScroll();
  // 推进 drawerRequest 的计数，使后续判断使用最新状态。
  drawerRequest++;
  // 更新 view.drawer；采用 null。
  view.drawer = null;
  // 更新 view.drawerCommit；采用 null。
  view.drawerCommit = null;
  // 更新 $("drawer").hidden；采用 true。
  $("drawer").hidden = true;
  // $("app").classList.remove：调用移除操作。
  $("app").classList.remove("drawer", "nav");
  window.freehandPanels?.drawTabs(null);
  // restoreReading：调用恢复Reading操作。
  restoreReading(reading);
  // drawSideButtons：调用绘制SideButtons操作。
  drawSideButtons();
  // 按条件 returnFocus 选择处理路径；不满足时继续后续分支。
  if (returnFocus) {
    // target：目标位置或对象；此处为 按 drawerFocusFrom?.isConnected && drawerFocusFrom.checkVisibility() && drawerFocusFro 选择候
    // 选值。
    const target = drawerFocusFrom?.isConnected && drawerFocusFrom.checkVisibility()
      && drawerFocusFrom !== document.body ? drawerFocusFrom : document.querySelector(".panel-toggle");
    target?.focus({ preventScroll: true });
  }
  // 更新 drawerFocusFrom；采用 null。
  drawerFocusFrom = null;
}

// Overview counts use the same checkpoint as Undo and the Changes panel, not the repository's working-tree count.
// since：上次进度更新或提醒的时间；此处为 可重复调用的函数，函数体在调用时才执行。
// 起点：在调用或事件触发时处理下方逻辑。 参数：label＝用于显示的简短标签。
const since = (label) => (label ? `since “${label.length > 60 ? label.slice(0, 59) + "…" : label}”`
  : "since your last message");
// changesRequest：变更请求；此处为 0。
let changesRequest = 0;
// 设置变更：在调用或事件触发时处理下方逻辑。 参数：data＝本次读写的数据。
function setChanges(data) {
  // 更新 changesRequest；采用 1。
  changesRequest += 1;
  // 更新 view.changes；采用 data。
  view.changes = data;
  // dispatchEvent：广播自定义事件，让其他组件更新各自状态。
  dispatchEvent(new Event("freehand-changes"));
}
// refreshChanged：刷新已变更；此处为 调用 guard 的结果。
// 回调：在调用或事件触发时处理下方逻辑。
const refreshChanged = guard(async () => {
  // 按条件 !view.session 选择处理路径；不满足时继续后续分支。
  // setChanges：调用设置变更操作。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!view.session) { setChanges(null); return; }
  // load：加载；此处为 sessionLoad。 request：请求数据；此处为 ++changesRequest。
  const load = sessionLoad, request = ++changesRequest;
  // data：本次读写的数据；此处为 等待 api(at("changes")).catch(() => ({ files: [] })) 完成后的结果。
  // 回调：在调用或事件触发时处理下方逻辑。
  const data = await api(at("changes")).catch(() => ({ files: [] }));
  // 按条件 load !== sessionLoad || request !== changesRequest 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (load !== sessionLoad || request !== changesRequest) return;
  // setChanges：调用设置变更操作。
  setChanges({ files: data.files, label: data.label });
  // 按条件 view.drawer === "changes" && !view.drawerCommit 选择处理路径；不满足时继续后续分支。
  // showChanges：调用显示变更操作。
  if (view.drawer === "changes" && !view.drawerCommit) showChanges(null, null, true);
});
// changedTimer：已变更Timer；此处为 0。
let changedTimer = 0;
// refreshChangedSoon：刷新已变更Soon；此处为 可重复调用的函数，函数体在调用时才执行。
// 刷新已变更Soon：在调用或事件触发时处理下方逻辑。
// clearTimeout：撤销旧定时任务，避免过期回调再执行。
// 更新 changedTimer；采用 调用 setTimeout 的结果。
const refreshChangedSoon = () => { clearTimeout(changedTimer); changedTimer = setTimeout(refreshChanged, 700); };

// diffPreferences：差异Preferences；此处为 按字段组织的对象。
const diffPreferences = { split: recall("freehand.diffSplit", false), wrap: recall("freehand.diffWrap", false) };
// diffKey：差异键；此处为 文本 ""。 diffData：差异数据；此处为 null。
let diffKey = "", diffData = null;
// showChanges：显示变更；此处为 调用 guard 的结果。
// 回调：在调用或事件触发时处理下方逻辑。 参数：commit＝Git 提交标识；to＝转为；background＝背景。
const showChanges = guard(async (commit, to, background = false) => {
  // 按条件 !view.session 选择处理路径；不满足时继续后续分支。
  // toast：调用toast操作。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!view.session) { toast("no session yet"); return; }
  // load：加载；此处为 sessionLoad。
  const load = sessionLoad;
  // query：查询参数或搜索文本；此处为 按 commit 选择候选值。
  const query = commit ? `?commit=${encodeURIComponent(commit)}${to ? `&to=${encodeURIComponent(to)}` : ""}` : "";
  // key：查找键；此处为 按变量插值得到的文本。
  const key = `${view.session}:${commit || ""}:${to || ""}`;
  // same：same；此处为 view.drawer === "changes" && diffKey === key。
  const same = view.drawer === "changes" && diffKey === key;
  // 按条件 !background && !same 选择处理路径；不满足时继续后续分支。
  if (!background && !same) {
    // 更新 view.drawerCommit；采用 commit || null。
    view.drawerCommit = commit || null;
    // openDrawer：调用打开Drawer操作。
    openDrawer("changes", "Changes", [], [el("p", "lede", "Loading changes…")]);
  }
  // request：请求数据；此处为 ++drawerRequest。
  const request = ++drawerRequest;
  // data：本次读写的数据；此处为 undefined（没有显式提供值）。
  let data;
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  // 更新 data；采用 等待 api(at("changes") + query) 完成后的结果。
  try { data = await api(at("changes") + query); }
  // 捕获异常；error 保留本次失败原因。
  catch (error) {
    // 按条件 load !== sessionLoad || request !== drawerRequest || view.drawer !== "changes" 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (load !== sessionLoad || request !== drawerRequest || view.drawer !== "changes") return;
    // 按条件 !background 选择处理路径；不满足时继续后续分支。
    if (!background) {
      // retry：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const retry = el("button", "btn", "Try again");
      // retry.addEventListener：注册事件处理器，事件发生时才运行回调。
      // 回调：在调用或事件触发时处理下方逻辑。
      retry.addEventListener("click", () => showChanges(commit, to));
      // $("drawer-body").replaceChildren：替换容器内容，避免旧节点残留。
      $("drawer-body").replaceChildren(el("p", "lede", error.message), retry);
    }
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    return;
  }
  // 按条件 load !== sessionLoad || request !== drawerRequest || view.drawer !== "changes" 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (load !== sessionLoad || request !== drawerRequest || view.drawer !== "changes") return;
  // 更新 diffData；采用 按字段组织的对象。
  diffData = { data, commit, to, key };
  // drawChanges：调用绘制变更操作。
  drawChanges(same);
});
// 回退文件：在调用或事件触发时处理下方逻辑。 参数：paths＝待处理路径集合。
async function revertFiles(paths) {
  // sure：sure；此处为 等待 confirmDialog(`Revert ${paths.length === 1 ? paths[0] : plural(paths.length, "file" 完成后的结果。
  const sure = await confirmDialog(`Revert ${paths.length === 1 ? paths[0] : plural(paths.length, "file")}?`,
    `Back as ${paths.length === 1 ? "it was" : "they were"} ${since(diffData?.data?.label)}. The other files keep `
    + "their changes; the model is told with your next message.", "Revert", { danger: true });
  // 按条件 !sure 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!sure) return;
  // done：是否完成或已完成对象；此处为 等待 api(at("revert-files"), { paths }) 完成后的结果。
  const done = await api(at("revert-files"), { paths });
  // toast：调用toast操作。
  toast(done.files.length ? `Reverted ${plural(done.files.length, "file")}` : "Nothing to revert");
  // showChanges：调用显示变更操作。
  showChanges(null, null, true);
}

// 绘制变更：在调用或事件触发时处理下方逻辑。 参数：preserve＝preserve。
function drawChanges(preserve = true) {
  // data：本次读写的数据；此处为 diffData。 commit：Git 提交标识；此处为 diffData。 key：查找键；此处为 diffData。
  const { data, commit, key } = diffData;
  // pane：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 $ 的结果。 scroll：scroll；此处为 按 preserve 选择候选值。
  const pane = $("drawer-body"), scroll = preserve ? pane.scrollTop : 0;
  // folded：folded；此处为 按 preserve 选择候选值。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
  const folded = preserve ? new Set([...pane.querySelectorAll(".d-file:not([open])")].map((n) => n.dataset.path))
    : new Set();
  // horizontal：horizontal；此处为 创建 Map 实例。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
  const horizontal = new Map([...pane.querySelectorAll(".d-file")].map((n) =>
    [n.dataset.path, n.querySelector(".d-body").scrollLeft]));
  // top：top；此处为 pane.getBoundingClientRect().top。
  const top = pane.getBoundingClientRect().top;
  // old：旧值或旧状态；此处为 preserve && [...pane.querySelectorAll(".d-file")].find((n) => n.getBoundingClientRe。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
  const old = preserve && [...pane.querySelectorAll(".d-file")].find((n) => n.getBoundingClientRect().bottom > top);
  // anchor：当前预览依附的标记节点；此处为 按 old 选择候选值。
  const anchor = old ? { path: old.dataset.path, y: old.getBoundingClientRect().top } : null;
  // body：请求、响应或文档正文；此处为 空数组。
  const body = [];
  // 按条件 data.off 选择处理路径；不满足时继续后续分支。
  // body.push：按顺序保存新项。
  // 按条件 !data.files.length 选择处理路径；不满足时继续后续分支。
  if (data.off) body.push(panelEmpty("pencil", "Changes are not tracked here", data.off));
  else if (!data.files.length) body.push(panelEmpty("pencil", commit ? "Nothing changed" : "No changes yet",
    "No file has changed" + (commit ? " in that turn." : ` ${since(data.label)}. What the model edits shows up `
      + "here, to review before you keep it.")));
  else {
    // added：新加入的内容；此处为 调用 data.files.reduce 的结果。 deleted：已删除；此处为 调用 data.files.reduce 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度；f＝当前文件句柄或回调。
    const added = data.files.reduce((n, f) => n + f.added, 0), deleted = data.files.reduce((n, f) => n + f.deleted, 0);
    // lede：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const lede = el("p", "lede", `${plural(data.files.length, "file")} · `);
    // lede.append：把子节点加入当前容器。
    lede.append(el("span", "plus", `+${added}`), " ", el("span", "minus", `−${deleted}`),
                commit ? " in that turn" : ` ${since(data.label)}`);
    // list：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const list = el("div", "d-list");
    // diff：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const diff = el("div", "diff" + (diffPreferences.wrap ? " wrap" : ""));
    // 更新 diff.innerHTML；采用 调用 diffHtml 的结果。
    diff.innerHTML = diffHtml(data.patch, diffPreferences.split);
    // diff.querySelectorAll(".d-file").forEach：调用用于Each操作。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
    diff.querySelectorAll(".d-file").forEach((n) => {
      // 更新 n.open；采用 !folded.has(n.dataset.path)。
      n.open = !folded.has(n.dataset.path);
      // 更新 n.querySelector(".d-body").scrollLeft；采用 horizontal.get(n.dataset.path) || 0。
      n.querySelector(".d-body").scrollLeft = horizontal.get(n.dataset.path) || 0;
      // tools：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const tools = el("div", "d-tools");
      // 按条件 window.freehandWorkbench 选择处理路径；不满足时继续后续分支。
      if (window.freehandWorkbench) {
        // comment：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const comment = el("button", "quiet review-feedback", "Comment / feedback");
        // comment.addEventListener：注册事件处理器，事件发生时才运行回调。
        // 回调：在调用或事件触发时处理下方逻辑。
        comment.addEventListener("click", () => window.freehandWorkbench.feedback(n.dataset.path));
        // tools.append：把子节点加入当前容器。
        tools.append(comment);
      }
      // one file back as it was before your message; the others stay (undo puts back all of them)
      // 按条件 !commit && !(view.state && atWork(view.state)) 选择处理路径；不满足时继续后续分支。
      if (!commit && !(view.state && atWork(view.state))) {
        // back：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const back = el("button", "quiet danger", "Revert this file…");
        // back.addEventListener：注册事件处理器，事件发生时才运行回调。
        // 回调：在调用或事件触发时处理下方逻辑。
        back.addEventListener("click", () => guard(revertFiles)([n.dataset.path]));
        // tools.append：把子节点加入当前容器。
        tools.append(back);
      }
      // n.append：把子节点加入当前容器。
      n.append(tools);
      // n.querySelector(".d-body").addEventListener：注册事件处理器，事件发生时才运行回调。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
      n.querySelector(".d-body").addEventListener("click", (event) => {
        // num：num；此处为 调用 event.target.closest 的结果。
        const num = event.target.closest(".d-num");
        // 按条件 !num || !window.freehandWorkbench 选择处理路径；不满足时继续后续分支。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        if (!num || !window.freehandWorkbench) return;
        // text：当前文本；此处为 num.parentElement.querySelector(".d-text")?.textContent || ""。
        const text = num.parentElement.querySelector(".d-text")?.textContent || "";
        // window.freehandWorkbench.feedback：调用feedback操作。
        window.freehandWorkbench.feedback(n.dataset.path, num.dataset.line, text);
      });
    });
    // names：名称集合；此处为 按字段组织的对象。
    const names = { A: "Added", M: "Changed", D: "Removed" };
    // 逐项遍历 data.files；读取成员值。
    // f：当前文件句柄或回调；此处为 undefined（没有显式提供值）。
    for (const f of data.files) {
      // row：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const row = el("button");
      // 更新 row.type；采用 文本 "button"。
      row.type = "button";
      // 更新 row.dataset.path；采用 f.path。
      row.dataset.path = f.path;
      // row.append：把子节点加入当前容器。
      row.append(el("span", `st ${f.status}`, names[f.status] || f.status), el("span", "path", "\u200e" + f.path),
                 el("span", "plus", f.binary ? "" : `+${f.added}`),
                 el("span", "minus", f.binary ? "bin" : `−${f.deleted}`));
      // row.addEventListener：注册事件处理器，事件发生时才运行回调。
      // 回调：在调用或事件触发时处理下方逻辑。
      row.addEventListener("click", () => {
        // target：目标位置或对象；此处为 调用 [...diff.querySelectorAll(".d-file")].find 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
        const target = [...diff.querySelectorAll(".d-file")].find((n) => n.dataset.path === f.path);
        // 按条件 target 选择处理路径；不满足时继续后续分支。
        // 更新 target.open；采用 true。
        // target.scrollIntoView：滚动使目标节点可见。
        if (target) { target.open = true; target.scrollIntoView({ block: "start" }); }
      });
      // list.append：把子节点加入当前容器。
      list.append(row);
    }
    // what changed, in one line, with the way to take all of it back beside it
    // summary：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const summary = el("div", "d-summary");
    // summary.append：把子节点加入当前容器。
    summary.append(lede);
    // 按条件 !commit && !(view.state && atWork(view.state)) 选择处理路径；不满足时继续后续分支。
    if (!commit && !(view.state && atWork(view.state))) {
      // button：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const button = el("button", "btn undo-these", "Undo these");
      // 更新 button.type；采用 文本 "button"。
      button.type = "button";
      // 更新 button.title；采用 按变量插值得到的文本。
      button.title = `Put every file back as it was ${since(data.label)}`;
      // button.addEventListener：注册事件处理器，事件发生时才运行回调。
      // 回调：在调用或事件触发时处理下方逻辑。
      button.addEventListener("click", () => undo());
      // summary.append：把子节点加入当前容器。
      summary.append(button);
    }
    // one file needs no list of files: its diff says which it is
    // body.push：按顺序保存新项。
    body.push(...(data.files.length > 1 ? [summary, list] : [summary]), diff);
    // 按条件 data.cut 选择处理路径；不满足时继续后续分支。
    // body.push：按顺序保存新项。
    if (data.cut) body.push(el("p", "lede", "The diff is long; only its beginning is shown."));
  }
  // tools：模型可调用的工具描述；此处为 空数组。
  const tools = [];
  // 逐项遍历 [["split", "Side by side", "columns"], ["wrap", "Wrap long lines", "wrap"]]；读取成员值。
  // label：用于显示的简短标签；此处为 undefined（没有显式提供值）。 glyph：glyph；此处为 undefined（没有显式提供值）。
  for (const [key, label, glyph] of [["split", "Side by side", "columns"], ["wrap", "Wrap long lines", "wrap"]]) {
    // button：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const button = el("button", "icon toggle");
    // 更新 button.type；采用 文本 "button"。
    button.type = "button";
    // button.append：把子节点加入当前容器。
    button.append(icon(glyph));
    // 更新 button.title；采用 label。
    button.title = label;
    // button.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    button.setAttribute("aria-pressed", String(diffPreferences[key]));
    // button.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    button.setAttribute("aria-label", key === "split" ? "Side-by-side diff" : "Wrap diff lines");
    // button.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    button.addEventListener("click", () => {
      // 更新 diffPreferences[key]；采用 !diffPreferences[key]。
      diffPreferences[key] = !diffPreferences[key];
      // keep：调用保留操作。
      keep(key === "split" ? "freehand.diffSplit" : "freehand.diffWrap", diffPreferences[key]);
      // drawChanges：调用绘制变更操作。
      drawChanges();
      $("drawer-tools").querySelectorAll("button")[key === "split" ? 0 : 1]?.focus({ preventScroll: true });
    });
    // 按条件 data.files.length 选择处理路径；不满足时继续后续分支。
    // tools.push：按顺序保存新项。
    if (data.files.length) tools.push(button);
  }
  // openDrawer：调用打开Drawer操作。
  openDrawer("changes", commit ? "What that turn changed" : cap(`changes ${since(data.label)}`), tools, body);
  // 更新 view.drawerCommit；采用 commit || null。
  view.drawerCommit = commit || null;
  // 更新 diffKey；采用 key。
  diffKey = key;
  // 更新 pane.scrollTop；采用 scroll。
  pane.scrollTop = scroll;
  // pane.querySelectorAll(".d-file").forEach：调用用于Each操作。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
  pane.querySelectorAll(".d-file").forEach((n) => {
    // 更新 n.querySelector(".d-body").scrollLeft；采用 horizontal.get(n.dataset.path) || 0。
    n.querySelector(".d-body").scrollLeft = horizontal.get(n.dataset.path) || 0;
  });
  // 按条件 anchor 选择处理路径；不满足时继续后续分支。
  if (anchor) {
    // target：目标位置或对象；此处为 调用 [...pane.querySelectorAll(".d-file")].find 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
    const target = [...pane.querySelectorAll(".d-file")].find((n) => n.dataset.path === anchor.path);
    // 按条件 target 选择处理路径；不满足时继续后续分支。
    // 更新 pane.scrollTop；采用 target.getBoundingClientRect().top - anchor.y。
    if (target) pane.scrollTop += target.getBoundingClientRect().top - anchor.y;
  }
  // mark：显示标记；此处为 可重复调用的函数，函数体在调用时才执行。
  // 标记：在调用或事件触发时处理下方逻辑。
  const mark = () => {
    // 按条件 view.drawer !== "changes" 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (view.drawer !== "changes") return;
    // edge：edge；此处为 pane.getBoundingClientRect().top + 8。
    const edge = pane.getBoundingClientRect().top + 8;
    // files：文件集合；此处为 有序数组。
    const files = [...pane.querySelectorAll(".d-file")];
    // current：判断异步结果是否仍属于当前页面的函数或当前值；此处为 files.find((n) => n.getBoundingClientRect().bottom > edge) || files.at(-1
    // )。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
    const current = files.find((n) => n.getBoundingClientRect().bottom > edge) || files.at(-1);
    // pane.querySelectorAll(".d-list button").forEach：调用用于Each操作。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
    pane.querySelectorAll(".d-list button").forEach((n) => {
      // 按条件 n.dataset.path === current?.dataset.path 选择处理路径；不满足时继续后续分支。
      // n.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      // n.removeAttribute：移除不再适用的节点属性。
      if (n.dataset.path === current?.dataset.path) n.setAttribute("aria-current", "true");
      else n.removeAttribute("aria-current");
    });
  };
  // 更新 pane.onscroll；采用 mark。
  pane.onscroll = mark;
  // mark：调用标记操作。
  mark();
}

// undo：undo；此处为 调用 guard 的结果。
// 回调：在调用或事件触发时处理下方逻辑。
const undo = guard(async () => {
  // 按条件 !view.session || !view.state 选择处理路径；不满足时继续后续分支。
  // toast：调用toast操作。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!view.session || !view.state) { toast("no session yet"); return; }
  // 按条件 view.state.busy 选择处理路径；不满足时继续后续分支。
  // toast：调用toast操作。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (view.state.busy) { toast("this waits until the model is done"); return; }
  // data：本次读写的数据；此处为 等待 api(at("changes")) 完成后的结果。
  const data = await api(at("changes"));
  // 按条件 data.off 选择处理路径；不满足时继续后续分支。
  // notice：调用notice操作。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (data.off) { notice(data.off); return; }
  // 按条件 !data.files.length 选择处理路径；不满足时继续后续分支。
  // toast：调用toast操作。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!data.files.length) { toast("no file has changed since your last message"); return; }
  // verbs：verbs；此处为 按字段组织的对象。
  const verbs = { A: "remove ", M: "restore", D: "restore" };
  // lines：文本行集合；此处为 调用 data.files.map 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：f＝当前文件句柄或回调。
  const lines = data.files.map((f) => `${verbs[f.status] || f.status}  ${f.path}`);
  // listing：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const listing = el("div", "files-list", lines.join("\n"));
  // 更新 listing.style.whiteSpace；采用 文本 "pre"。
  listing.style.whiteSpace = "pre";
  // about：说明；此处为 `The files go back to how they were before “${data.label}”. ` + "The model is told 。
  const about = `The files go back to how they were before “${data.label}”. `
    + "The model is told with your next message.";
  // sure：sure；此处为 等待 confirmDialog("Undo these changes?", about, "Yes, restore these files", { extra: li 完成后的结果。
  const sure = await confirmDialog("Undo these changes?", about, "Yes, restore these files", { extra: listing });
  // 按条件 !sure 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!sure) return;
  // done：是否完成或已完成对象；此处为 等待 api(at("undo"), {}) 完成后的结果。
  const done = await api(at("undo"), {});
  // setState：调用设置状态操作。
  setState(done.state);
  // toast：调用toast操作。
  toast(`${plural(done.files.length, "file")} restored`);
  await refreshChanged();
  // 按条件 view.drawer === "changes" && !view.drawerCommit 选择处理路径；不满足时继续后续分支。
  // showChanges：调用显示变更操作。
  if (view.drawer === "changes" && !view.drawerCommit) showChanges();   // what is left to undo, if anything
});

// rewind预览：在调用或事件触发时处理下方逻辑。 参数：id＝id；n＝数量或长度。
async function rewindPreview(id, n) {
  // base：基准路径或基准状态；此处为 按变量插值得到的文本。
  const base = `/api/sessions/${id}`;
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  // 返回 等待 api(`${base}/rewind-preview?n=${n}`) 完成后的结果，本次函数调用到此结束。
  try { return await api(`${base}/rewind-preview?n=${n}`); }
  // 捕获异常；error 保留本次失败原因。
  // 按条件 error.httpStatus !== 404 选择处理路径；不满足时继续后续分支。
  // 抛出 error，交给调用方的错误路径处理。
  catch (error) { if (error.httpStatus !== 404) throw error; }
  // Source-mode desktop can show new UI while an older service keeps a turn alive. Its existing diff API
  // can preview a recorded checkpoint; never substitute the latest turn for the message the person chose.
  // history：历史；此处为 等待 api(base) 完成后的结果。 state：当前状态；此处为 等待 api(base) 完成后的结果。
  const { history, state } = await api(base);
  // 按条件 state && atWork(state) 选择处理路径；不满足时继续后续分支。
  // 抛出 new Error("This waits until the model is done.")，交给调用方的错误路径处理。
  if (state && atWork(state)) throw new Error("This waits until the model is done.");
  // start：起始位置或起始状态；此处为 调用 history.findIndex 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
  const start = history.findIndex(event => event.type === "user" && event.n === n);
  // 按条件 start < 0 选择处理路径；不满足时继续后续分支。
  // 抛出 new Error("There is no such message to go back to.")，交给调用方的错误路径处理。
  if (start < 0) throw new Error("There is no such message to go back to.");
  // later：稍后；此处为 调用 history.slice 的结果。
  const later = history.slice(start + 1);
  // next：下一项；此处为 调用 later.findIndex 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
  const next = later.findIndex(event => event.type === "user" && Number.isInteger(event.n));
  // turn：轮次；此处为 按 next < 0 选择候选值。
  const turn = next < 0 ? later : later.slice(0, next);
  // checkpoint：请求前的上下文指纹与用量校准快照；此处为 调用 turn.find 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
  const checkpoint = turn.find(event => event.type === "changes" && /^[a-f0-9]{7,64}$/.test(event.commit || ""));
  // 按条件 !checkpoint 选择处理路径；不满足时继续后续分支。
  if (!checkpoint) {
    // 按条件 next < 0 选择处理路径；不满足时继续后续分支。
    if (next < 0) {
      // current：判断异步结果是否仍属于当前页面的函数或当前值；此处为 等待 api(`${base}/changes`) 完成后的结果。
      const current = await api(`${base}/changes`);
      // 按条件 !current.off && current.label === history[start].text.slice(0, 200) && !current.fil 选择处理路径；不满足时继续后续分支。
      // 返回 current，本次函数调用到此结束。
      if (!current.off && current.label === history[start].text.slice(0, 200) && !current.files.length) return current;
    }
    // 抛出 Object.assign(new Error("This running service cannot preview this message. " + "You，交给调用方的错误路径处理。
    throw Object.assign(new Error("This running service cannot preview this message. "
      + "You can still choose whether to revert files; they will be checked when you confirm."),
      { code: "preview_unsupported" });
  }
  // owned：归属状态；此处为 创建 Set 实例。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：file＝当前文件。
  const owned = new Set(later.filter(event => event.type === "changes")
    .flatMap(event => (event.files || []).map(file => file.path)));
  // data：本次读写的数据；此处为 等待 api(`${base}/changes?commit=${encodeURIComponent(checkpoint.commit)}`) 完成后的结果。
  const data = await api(`${base}/changes?commit=${encodeURIComponent(checkpoint.commit)}`);
  // 按条件 !Array.isArray(data.files) 选择处理路径；不满足时继续后续分支。
  // 抛出 new Error("The service returned an invalid file preview.")，交给调用方的错误路径处理。
  if (!Array.isArray(data.files)) throw new Error("The service returned an invalid file preview.");
  // 返回 按字段组织的对象，本次函数调用到此结束。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：file＝当前文件。
  return { ...data, files: data.files.filter(file => owned.has(file.path)), legacy: true,
    // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
    partial: later.some(event => event.type === "changes" && event.files?.length >= 200) };
}

// 确认Rewind：在调用或事件触发时处理下方逻辑。 参数：id＝id；n＝数量或长度。
function confirmRewind(id, n) {
  // 返回 调用 openDialog 的结果，本次函数调用到此结束。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：box＝容器；done＝是否完成或已完成对象。
  return openDialog((box, done) => {
    // form：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。 header：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const form = el("form"), header = el("div", "rewind-header");
    // title：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const title = el("h2", "", "Confirm Undo");
    // 更新 title.id；采用 文本 "rewind-title"。
    title.id = "rewind-title";
    // box.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    box.setAttribute("aria-labelledby", title.id);
    // close：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const close = el("button", "icon rewind-close");
    // 更新 close.type；采用 文本 "button"。
    close.type = "button";
    // close.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    close.setAttribute("aria-label", "Close");
    // close.append：把子节点加入当前容器。
    close.append(icon("close"));
    // close.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    close.addEventListener("click", () => done(null));
    // header.append：把子节点加入当前容器。
    header.append(title, close);
    // about：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const about = el("p", "", "The conversation will go back to before this message.");
    // label：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。 files：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const label = el("label", "rewind-option"), files = el("input");
    // 更新 files.type；采用 文本 "checkbox"。
    files.type = "checkbox";
    // 更新 files.name；采用 文本 "revert-files"。
    files.name = "revert-files";
    // 更新 files.checked；采用 true。
    files.checked = true;
    // desiredFiles：desired文件；此处为 true。 loading：正在加载的请求或加载标记；此处为 true。 conflicts：conflicts；此处为 0。
    let desiredFiles = true, loading = true, conflicts = 0;
    // label.append：把子节点加入当前容器。
    label.append(files, el("span", "", "Revert file changes"));
    // listing：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const listing = el("div", "rewind-files");
    // status：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const status = el("p", "rewind-status", "Loading changes…");
    // status.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    status.setAttribute("role", "status");
    // actions：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。 cancel：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const actions = el("div", "row"), cancel = el("button", "btn", "Cancel");
    // 更新 cancel.type；采用 文本 "button"。
    cancel.type = "button";
    // cancel.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    cancel.addEventListener("click", () => done(null));
    // confirm：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const confirm = el("button", "btn rewind-confirm", "Confirm");
    // 更新 confirm.type；采用 文本 "submit"。
    confirm.type = "submit";
    // 更新 confirm.disabled；采用 true。
    confirm.disabled = true;
    // enter：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const enter = el("kbd", "", "↵");
    // enter.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    enter.setAttribute("aria-hidden", "true");
    // confirm.append：把子节点加入当前容器。
    confirm.append(enter);
    // actions.append：把子节点加入当前容器。
    actions.append(cancel, confirm);
    // form.append：把子节点加入当前容器。
    form.append(header, about, label, listing, status, actions);
    // box.append：把子节点加入当前容器。
    box.append(form);
    // active：活跃；此处为 可重复调用的函数，函数体在调用时才执行。
    // 活跃：在调用或事件触发时处理下方逻辑。
    const active = () => box.open && form.isConnected && view.session === id;
    // form.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
    form.addEventListener("submit", (event) => {
      // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
      event.preventDefault();
      // revert：回退；此处为 files.checked && !files.disabled。
      const revert = files.checked && !files.disabled;
      // 按条件 confirm.disabled || !active() 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (confirm.disabled || !active()) return;
      // done：调用完成操作。
      done({ what: revert ? "both" : "conversation", force: revert && conflicts > 0 });
    });
    // 更新 box.onkeydown；采用 可重复调用的函数，函数体在调用时才执行。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
    box.onkeydown = (event) => {
      // 按条件 event.key === "Enter" && event.target === box && !composing(event) 选择处理路径；不满足时继续后续分支。
      if (event.key === "Enter" && event.target === box && !composing(event)) {
        // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
        event.preventDefault();
        // 按条件 !confirm.disabled 选择处理路径；不满足时继续后续分支。
        // form.requestSubmit：调用请求Submit操作。
        if (!confirm.disabled) form.requestSubmit();
      }
    };
    // Overwriting someone else's change to the same lines is a separate, named choice.
    // relabel：relabel；此处为 可重复调用的函数，函数体在调用时才执行。
    // relabel：在调用或事件触发时处理下方逻辑。
    const relabel = () => {
      // 更新 confirm.firstChild.textContent；采用 按 conflicts && files.checked && !files.disabled 选择候选值。
      confirm.firstChild.textContent = conflicts && files.checked && !files.disabled ? "Revert anyway" : "Confirm";
      // confirm.classList.toggle：调用toggle操作。
      confirm.classList.toggle("danger", Boolean(conflicts && files.checked && !files.disabled));
    };
    // relabel：调用relabel操作。
    relabel();
    // files.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    files.addEventListener("change", () => {
      // 更新 desiredFiles；采用 files.checked。
      desiredFiles = files.checked;
      // listing.classList.toggle：调用toggle操作。
      listing.classList.toggle("not-restoring", !files.checked);
      // 更新 confirm.disabled；采用 loading && desiredFiles。
      confirm.disabled = loading && desiredFiles;
      // relabel：调用relabel操作。
      relabel();
    });
    // load：加载；此处为 可重复调用的函数，函数体在调用时才执行。
    // 加载：在调用或事件触发时处理下方逻辑。
    const load = async () => {
      // 更新 status.textContent；采用 文本 "Loading changes…"。
      status.textContent = "Loading changes…";
      // 更新 status.hidden；采用 false。
      status.hidden = false;
      // 更新 loading；采用 true。
      loading = true;
      // 更新 confirm.disabled；采用 desiredFiles。
      confirm.disabled = desiredFiles;
      // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
      // 捕获异常；error 保留本次失败原因。
      try {
        // data：本次读写的数据；此处为 等待 rewindPreview(id, n) 完成后的结果。
        const data = await rewindPreview(id, n);
        // 按条件 !Array.isArray(data.files) 选择处理路径；不满足时继续后续分支。
        // 抛出 new Error("The service returned an invalid file preview.")，交给调用方的错误路径处理。
        if (!Array.isArray(data.files)) throw new Error("The service returned an invalid file preview.");
        // 按条件 !active() 选择处理路径；不满足时继续后续分支。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        if (!active()) return;
        // listing.replaceChildren：替换容器内容，避免旧节点残留。
        listing.replaceChildren();
        // 逐项遍历 data.files；读取成员值。
        // file：当前文件；此处为 undefined（没有显式提供值）。
        for (const file of data.files) {
          // row：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
          const row = el("div", "rewind-file");
          // mark：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
          const mark = el("span", "rewind-file-icon");
          // 更新 mark.innerHTML；采用 调用 fileIcon 的结果。
          mark.innerHTML = fileIcon(file.path);
          // mark.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
          mark.setAttribute("aria-hidden", "true");
          // name：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
          const name = el("span", "file-name", file.path);
          // 更新 name.title；采用 file.path。
          name.title = file.path;
          // row.append：把子节点加入当前容器。
          row.append(mark, name);
          // 按条件 file.conflict 选择处理路径；不满足时继续后续分支。
          // row.append：把子节点加入当前容器。
          // 按条件 file.kept 选择处理路径；不满足时继续后续分支。
          if (file.conflict) row.append(el("span", "rewind-conflict", "Overwrites your changes"));
          else if (file.kept) row.append(el("span", "rewind-kept", "Keeps your changes"));
          // 按条件 file.status === "A" 选择处理路径；不满足时继续后续分支。
          // row.append：把子节点加入当前容器。
          // 按条件 file.status === "D" 选择处理路径；不满足时继续后续分支。
          // 按条件 file.binary 选择处理路径；不满足时继续后续分支。
          if (file.status === "A") row.append(el("span", "removed", "Delete"));
          else if (file.status === "D") row.append(el("span", "added", "Restore"));
          else if (file.binary) row.append(el("span", "", "Restore"));
          else row.append(el("span", "added", `+${file.added}`), el("span", "removed", `−${file.deleted}`));
          // listing.append：把子节点加入当前容器。
          listing.append(row);
        }
        // 更新 files.disabled；采用 Boolean(data.off) || !data.files.length。
        files.disabled = Boolean(data.off) || !data.files.length;
        // 更新 files.checked；采用 desiredFiles && !files.disabled。
        files.checked = desiredFiles && !files.disabled;
        // listing.classList.toggle：调用toggle操作。
        listing.classList.toggle("not-restoring", !files.checked);
        // 更新 conflicts；采用 data.files.filter((file) => file.conflict).length。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：file＝当前文件。
        conflicts = data.files.filter((file) => file.conflict).length;
        // relabel：调用relabel操作。
        relabel();
        // 更新 status.textContent；采用 data.off || (conflicts ? `${plural(conflicts, "file")} also changed after the a
        // gent。
        status.textContent = data.off || (conflicts
          ? `${plural(conflicts, "file")} also changed after the agent edited ${conflicts > 1 ? "them" : "it"}, in the `
            + "same places. Reverting replaces those changes; you can put them back afterwards."
          : data.partial
          ? "Some file changes may not be listed. Files are checked again when you confirm."
          : data.files.length ? (data.legacy ? "Files are checked again when you confirm." : "")
            : "No file changes to revert.");
        // 更新 status.hidden；采用 !status.textContent。
        status.hidden = !status.textContent;
      } catch (error) {
        // 按条件 !active() 选择处理路径；不满足时继续后续分支。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        if (!active()) return;
        // A missing preview is not a failed safety check and must not silently change the person's choice.
        // 更新 files.disabled；采用 false。
        files.disabled = false;
        // 更新 files.checked；采用 desiredFiles。
        files.checked = desiredFiles;
        // recordDiag：调用recordDiag操作。
        recordDiag("rewind-preview", error.message);
        // status.replaceChildren：替换容器内容，避免旧节点残留。
        status.replaceChildren(el("span", "", "File preview unavailable. Your selection has not changed."),
          el("span", "rewind-error-detail", error.message));
        // retry：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const retry = el("button", "btn", "Try again");
        // 更新 retry.type；采用 文本 "button"。
        retry.type = "button";
        // retry.addEventListener：注册事件处理器，事件发生时才运行回调。
        retry.addEventListener("click", load);
        // status.append：把子节点加入当前容器。
        status.append(retry);
        // 按条件 error.code === "preview_unsupported" && window.freehandWorkbench 选择处理路径；不满足时继续后续分支。
        if (error.code === "preview_unsupported" && window.freehandWorkbench) {
          // health：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
          const health = el("button", "btn", "Service health");
          // 更新 health.type；采用 文本 "button"。
          health.type = "button";
          // health.addEventListener：注册事件处理器，事件发生时才运行回调。
          // 回调：在调用或事件触发时处理下方逻辑。
          // done：调用完成操作。
          // window.freehandWorkbench.open：调用打开操作。
          health.addEventListener("click", () => { done(null); window.freehandWorkbench.open("health"); });
          // status.append：把子节点加入当前容器。
          status.append(health);
        }
      }
      // 更新 loading；采用 false。
      loading = false;
      // 按条件 active() 选择处理路径；不满足时继续后续分支。
      // 更新 confirm.disabled；采用 false。
      if (active()) confirm.disabled = false;
    };
    void load();
  }, "rewind-dialog");
}

// 恢复用户消息：在调用或事件触发时处理下方逻辑。 参数：text＝当前文本。
function restoreUserMessage(text) {
  // message：消息文本或消息对象；此处为 调用 splitMessageFiles 的结果。
  const message = splitMessageFiles(text);
  // 按条件 message.text 选择处理路径；不满足时继续后续分支。
  // putInInput：调用put内部输入操作。
  if (message.text) putInInput(message.text);
  // 逐项遍历 message.files；读取成员值。
  // file：当前文件；此处为 undefined（没有显式提供值）。
  for (const file of message.files) {
    // 按条件 !view.files.some((f) => f.path === file.path) 选择处理路径；不满足时继续后续分支。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：f＝当前文件句柄或回调。
    // view.files.push：按顺序保存新项。
    if (!view.files.some((f) => f.path === file.path)) view.files.push(file);
  }
  // drawThumbs：调用绘制Thumbs操作。
  drawThumbs();
}

// rewind：rewind；此处为 调用 guard 的结果。
// 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度；text＝当前文本。
const rewind = guard(async (n, text) => {
  // 按条件 !view.state 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!view.state) return;
  // id：id；此处为 view.session。 load：加载；此处为 sessionLoad。
  const id = view.session, load = sessionLoad;
  // current：判断异步结果是否仍属于当前页面的函数或当前值；此处为 可重复调用的函数，函数体在调用时才执行。
  // 当前：在调用或事件触发时处理下方逻辑。
  const current = () => load === sessionLoad && view.session === id;
  // The event stream can lag behind Stop (or a turn started in another window).
  // latest：latest；此处为 等待 api(`/api/sessions/${id}`) 完成后的结果。
  const latest = await api(`/api/sessions/${id}`);
  // 按条件 !current() 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!current()) return;
  // setState：调用设置状态操作。
  setState(latest.state);
  // 按条件 atWork(latest.state) 选择处理路径；不满足时继续后续分支。
  if (atWork(latest.state)) {
    // toast：调用toast操作。
    toast(latest.state.stopping ? "still stopping — try again in a moment" : "this waits until the model is done");
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    return;
  }
  // notice：调用notice操作。
  notice("");
  // choice：选项；此处为 等待 confirmRewind(id, n) 完成后的结果。
  const choice = await confirmRewind(id, n);
  // 按条件 !choice || !current() 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!choice || !current()) return;
  // done：是否完成或已完成对象；此处为 等待 api(`/api/sessions/${id}/rewind`, { n, what: choice.what, force: choice.force }) 完成后的结果
  // 。
  const done = await api(`/api/sessions/${id}/rewind`, { n, what: choice.what, force: choice.force });
  // 按条件 !current() 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!current()) return;
  // 按条件 done.conversation 选择处理路径；不满足时继续后续分支。
  // drawHistory：调用绘制历史操作。
  if (done.conversation) drawHistory(done.history);
  // setState：调用设置状态操作。
  setState(done.state);
  // 按条件 done.text 选择处理路径；不满足时继续后续分支。
  // restoreUserMessage：调用恢复用户消息操作。
  if (done.text) restoreUserMessage(done.text);
  // 按条件 done.pictures && done.pictures.length 选择处理路径；不满足时继续后续分支。
  if (done.pictures && done.pictures.length) await attachStored(done.pictures);   // its images, back with it
  // 按条件 !current() 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!current()) return;
  // keepDraft：调用保留Draft操作。
  keepDraft();
  // overwritten：overwritten；此处为 done.overwritten || []。
  const overwritten = done.overwritten || [];
  // toast：调用toast操作。
  toast(overwritten.length ? `rewound; your changes to ${plural(overwritten.length, "file")} were replaced`
    : done.conversation ? "rewound" : `${plural(done.files, "file")} restored`,
  overwritten.length ? ["Put them back", putBack(id)] : null);
  // refreshChanged：调用刷新已变更操作。
  refreshChanged();
  // loadOverview().catch：调用catch操作。
  // 回调：在调用或事件触发时处理下方逻辑。
  loadOverview().catch(() => {});
}, true);

// What a forced rewind replaced, back as the person had it.
// putBack：在调用或事件触发时处理下方逻辑。 参数：id＝id。
function putBack(id) {
  // 返回 可重复调用的函数，函数体在调用时才执行，本次函数调用到此结束。
  // 回调：在调用或事件触发时处理下方逻辑。
  return async () => {
    // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
    // 捕获异常；error 保留本次失败原因。
    // toast：调用toast操作。
    try {
      // done：是否完成或已完成对象；此处为 等待 api(`/api/sessions/${id}/put-back`, {}) 完成后的结果。
      const done = await api(`/api/sessions/${id}/put-back`, {});
      // 按条件 view.session === id 选择处理路径；不满足时继续后续分支。
      // setState：调用设置状态操作。
      if (view.session === id) setState(done.state);
      // toast：调用toast操作。
      toast(`${plural(done.files.length, "file")} put back`);
      // refreshChanged：调用刷新已变更操作。
      refreshChanged();
    } catch (error) { toast(error.message); }
  };
}

// "Try again": the conversation back to before the person's message *n*, and *text* sent in its place with the
// message's images. Not sent, the words and images go to the input.
// tryAgain：tryAgain；此处为 调用 guard 的结果。
// 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度；text＝当前文本。
const tryAgain = guard(async (n, text) => {
  // 按条件 view.state && atWork(view.state) 选择处理路径；不满足时继续后续分支。
  // toast：调用toast操作。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (view.state && atWork(view.state)) { toast("this waits until the model is done"); return; }
  // id：id；此处为 view.session。 load：加载；此处为 sessionLoad。
  const id = view.session, load = sessionLoad;
  // current：判断异步结果是否仍属于当前页面的函数或当前值；此处为 可重复调用的函数，函数体在调用时才执行。
  // 当前：在调用或事件触发时处理下方逻辑。
  const current = () => view.session === id && sessionLoad === load;
  // done：是否完成或已完成对象；此处为 等待 api(at("rewind"), { n, what: "conversation" }) 完成后的结果。
  const done = await api(at("rewind"), { n, what: "conversation" });
  // 按条件 !current() 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!current()) return;
  // drawHistory：调用绘制历史操作。
  drawHistory(done.history);
  // setState：调用设置状态操作。
  setState(done.state);
  // pictures：图片；此处为 done.pictures || []。
  const pictures = done.pictures || [];
  // 更新 view.sentPics；采用 按 pictures.length 选择候选值。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：name＝当前名称。
  view.sentPics = pictures.length ? pictures.map((name) => authURL(`/api/sessions/${view.session}/images/${name}`)) : null;
  // sentState：已发送状态；此处为 view.state。
  const sentState = view.state;
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  // 捕获异常；err 保留本次失败原因。
  try {
    await api(at("message"), { text, pictures });
  } catch (err) {
    // 按条件 !current() 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (!current()) return;
    // 更新 view.sentPics；采用 null。
    view.sentPics = null;
    // restoreUserMessage：调用恢复用户消息操作。
    restoreUserMessage(text);                        // rewound but not sent: keep its files out of the editable text
    await attachStored(pictures);
    // 抛出 err，交给调用方的错误路径处理。
    throw err;
  }
  // 按条件 !current() 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!current()) return;
  // 更新 view.turnStart；采用 调用 Date.now 的结果。
  view.turnStart = Date.now();
  // 按条件 view.state === sentState 选择处理路径；不满足时继续后续分支。
  // setState：调用设置状态操作。
  if (view.state === sentState) setState({ ...view.state, busy: true, stopping: false });
  // input.focus：把键盘焦点移到目标控件。
  input.focus();
});

// branch：Git 分支名；此处为 调用 guard 的结果。
// 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
const branch = guard(async (n) => {
  // 按条件 view.state && view.state.busy 选择处理路径；不满足时继续后续分支。
  // toast：调用toast操作。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (view.state && view.state.busy) { toast("this waits until the model is done"); return; }
  // done：是否完成或已完成对象；此处为 等待 api(at("branch"), { n }) 完成后的结果。
  const done = await api(at("branch"), { n });
  await openSession(done.id);
  // loadOverview：调用加载Overview操作。
  loadOverview();
  // toast：调用toast操作。
  toast("branched into a new chat");
});

// 选择Rewind：在调用或事件触发时处理下方逻辑。
function pickRewind() {
  // mine：本方内容；此处为 有序数组。
  const mine = [...log.querySelectorAll(".you .back")];
  // 按条件 !mine.length 选择处理路径；不满足时继续后续分支。
  // toast：调用toast操作。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!mine.length) { toast("nothing to go back to yet"); return; }
  // mine[mine.length - 1].click：调用click操作。
  mine[mine.length - 1].click();
}

// KINDS：KINDS；此处为 按字段组织的对象。
const KINDS = { user: ["You", "#3a78ff"], assistant: ["The model", "#7a4dff"], reasoning: ["Thinking", "#d43dd0"],
                call: ["Commands", "#ff4d8d"], result: ["Output", "#ff8a2a"], note: ["Notes", "#9aa0a8"] };

// showContext：显示上下文；此处为 调用 guard 的结果。
// 回调：在调用或事件触发时处理下方逻辑。
const showContext = guard(async () => {
  // 按条件 !view.session 选择处理路径；不满足时继续后续分支。
  // toast：调用toast操作。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!view.session) { toast("no session yet"); return; }
  // load：加载；此处为 sessionLoad。
  const load = sessionLoad;
  // request：请求数据；此处为 ++drawerRequest。
  const request = ++drawerRequest;
  // data：本次读写的数据；此处为 等待 api(at("context")) 完成后的结果。
  const data = await api(at("context"));
  // 按条件 load !== sessionLoad || request !== drawerRequest 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (load !== sessionLoad || request !== drawerRequest) return;
  // used：已消耗的额度；此处为 data.tokens || data.items.reduce((n, i) => n + i.tokens, 0)。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度；i＝当前遍历位置。
  const used = data.tokens || data.items.reduce((n, i) => n + i.tokens, 0);
  // lede：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const lede = el("p", "lede", `${plural(data.items.length, "item")}, about ${tokens(used)} tokens`
    + (data.window ? ` of ${tokens(data.window)}. ` : ". ")
    + "This is the transcript the model reads on every step and edits itself: when something is no longer needed, "
    + "it cuts it out. Nothing here changes it.");
  // strip：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const strip = el("div", "strip");
  // legend：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const legend = el("div", "legend");
  // sums：sums；此处为 按字段组织的对象。
  const sums = {};
  // 逐项遍历 data.items；读取成员值。
  // item：当前条目；此处为 undefined（没有显式提供值）。
  for (const item of data.items) {
    // 更新 sums[item.kind]；采用 (sums[item.kind] || 0) + item.tokens。
    sums[item.kind] = (sums[item.kind] || 0) + item.tokens;
    // last：最后一项或上次状态；此处为 strip.lastChild。
    const last = strip.lastChild;
    // 按条件 last && last.dataset.kind === item.kind && data.items.length > 160 选择处理路径；不满足时继续后续分支。
    if (last && last.dataset.kind === item.kind && data.items.length > 160) {   // too many to draw one by one
      // 更新 last.style.flexGrow；采用 调用 String 的结果。
      last.style.flexGrow = String(Number(last.style.flexGrow) + item.tokens);
      // 跳过本次剩余处理，进入下一次循环。
      continue;
    }
    // block：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const block = el("i");
    // 更新 block.dataset.kind；采用 item.kind。
    block.dataset.kind = item.kind;
    // 更新 block.style.background；采用 KINDS[item.kind][1]。
    block.style.background = KINDS[item.kind][1];
    // 更新 block.style.flexGrow；采用 调用 String 的结果。
    block.style.flexGrow = String(Math.max(item.tokens, 1));
    // 更新 block.title；采用 按变量插值得到的文本。
    block.title = `${KINDS[item.kind][0]} · ${tokens(item.tokens)}`;
    // strip.append：把子节点加入当前容器。
    strip.append(block);
  }
  // 逐项遍历 Object.entries(KINDS)；读取成员值。
  // kind：条目或事件类型；此处为 undefined（没有显式提供值）。 label：用于显示的简短标签；此处为 undefined（没有显式提供值）。 colour：颜色值；此处为 undefined（没有显式提供值）
  // 。
  for (const [kind, [label, colour]] of Object.entries(KINDS)) {
    // 按条件 !sums[kind] 选择处理路径；不满足时继续后续分支。
    // 跳过本次剩余处理，进入下一次循环。
    if (!sums[kind]) continue;
    // entry：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const entry = el("span");
    // dot：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const dot = el("i");
    // 更新 dot.style.background；采用 colour。
    dot.style.background = colour;
    // entry.append：把子节点加入当前容器。
    entry.append(dot, `${label} ${tokens(sums[kind])}`);
    // legend.append：把子节点加入当前容器。
    legend.append(entry);
  }
  // table：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const table = el("table", "items");
  // data.items.forEach：调用用于Each操作。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：item＝当前条目。
  data.items.forEach((item) => {
    // row：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const row = el("tr");
    // kind：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const kind = el("td", "kind", KINDS[item.kind][0]);
    // 更新 kind.style.color；采用 KINDS[item.kind][1]。
    kind.style.color = KINDS[item.kind][1];
    // row.append：把子节点加入当前容器。
    row.append(kind, el("td", "size", tokens(item.tokens)),
               el("td", "prev", item.preview + (item.images ? `  [${plural(item.images, "image")}]` : "")));
    // table.append：把子节点加入当前容器。
    table.append(row);
  });
  // path：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const path = el("button", "btn", "Copy the file's path");
  // path.addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。
  path.addEventListener("click", () => copy(data.path, "path copied"));
  // openDrawer：调用打开Drawer操作。
  openDrawer("context", "The model's context", [path], [lede, strip, legend, table]);
});

// ---- settings -----------------------------------------------------------------------------------------------------
// TABS：TABS；此处为 有序数组。
const TABS = [["defaults", "General"], ["appearance", "Appearance"], ["shortcuts", "Shortcuts"],
              ["account", "Models"], ["context", "Context"], ["mcp", "MCP servers"], ["skills", "Skills"],
              ["usage", "Usage"], ["workspaces", "Workspaces"], ["trash", "Trash"], ["about", "About"]];
// SETTINGS_GROUPS：设置分组；此处为 按字段组织的对象。
const SETTINGS_GROUPS = { mcp: "Tools", usage: "Data", about: "Freehand" };
// what each page is for, under its title: one line, in the person's terms
// SETTINGS_HEADS：设置HEADS；此处为 按字段组织的对象。
const SETTINGS_HEADS = {
  defaults: ["General", "How conversations behave, and when Freehand asks for your attention."],
  appearance: ["Appearance", "Theme, type and spacing. The theme follows you to every window."],
  shortcuts: ["Shortcuts", "Keys for what you do most. Choose one and press the new keys."],
  account: ["Models", "The model new conversations use, and how Freehand reaches it. Open conversations keep theirs."],
  context: ["Context", "What happens when a long conversation outgrows the model's context window."],
  mcp: ["MCP servers", "Tools from MCP servers. The model reaches them from bash with freehand mcp."],
  skills: ["Skills", "Instructions you keep for particular kinds of task, read by the model when one matches."],
  usage: ["Usage", "What your conversations cost, estimated from the tokens they used."],
  workspaces: ["Workspaces", "Folders Freehand made so a conversation could work apart from your checkout."],
  trash: ["Trash", "Deleted conversations, with their history, until you delete them for good."],
  about: ["About", ""],
};
// the pages the workbench draws (its panels), in the one settings window rather than in a second one of their own
// WORKBENCH_TABS：工作台TABS；此处为 按字段组织的对象。
const WORKBENCH_TABS = { context: "compaction", appearance: "appearance", shortcuts: "shortcuts",
  usage: "usage", workspaces: "workspaces", trash: "trash" };

// an option with a glyph shows only the glyph; its words stay in the button, for a screen reader and a tooltip
// 文本片段：在调用或事件触发时处理下方逻辑。 参数：options＝选项集合；current＝判断异步结果是否仍属于当前页面的函数或当前值；change＝change。
function seg(options, current, change) {
  // box：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const box = el("div", "seg");
  // 逐项遍历 options；读取成员值。
  // value：当前待处理的值；此处为 undefined（没有显式提供值）。 label：用于显示的简短标签；此处为 undefined（没有显式提供值）。 glyph：glyph；此处为 undefined（没有显式提供
  // 值）。
  for (const [value, label, glyph] of options) {
    // button：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const button = el("button", value === current ? "on" : "", glyph ? "" : label);
    // 更新 button.type；采用 文本 "button"。
    button.type = "button";
    // 按条件 glyph 选择处理路径；不满足时继续后续分支。
    if (glyph) {
      // button.classList.add：把成员加入去重集合。
      button.classList.add("glyph");
      // 更新 button.title；采用 label。
      button.title = label;
      // button.append：把子节点加入当前容器。
      button.append(icon(glyph), el("span", "vh", label));
    }
    // button.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    button.addEventListener("click", () => change(value));
    // box.append：把子节点加入当前容器。
    box.append(button);
  }
  // 返回 box，本次函数调用到此结束。
  return box;
}

// a service's or a model's brand mark on a quiet tile, the first of *names* that has one, or its initial while
// none does (the marks come from the server, once asked for, as before a model's name)
// 品牌Tile：在调用或事件触发时处理下方逻辑。 参数：names＝名称集合；initial＝initial。
function brandTile(names, initial) {
  // tile：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const tile = el("span", "svc-mark");
  // tile.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  tile.setAttribute("aria-hidden", "true");
  // fill：填充；此处为 可重复调用的函数，函数体在调用时才执行。
  // 填充：在调用或事件触发时处理下方逻辑。
  const fill = () => {
    // logo：logo；此处为 null。
    let logo = null;
    // 逐项遍历 names；读取成员值。
    // n：数量或长度；此处为 undefined（没有显式提供值）。
    // 按条件 n && (logo = modelLogo(n, fill)) 选择处理路径；不满足时继续后续分支。
    // 结束当前循环或 switch 分支。
    for (const n of names) if (n && (logo = modelLogo(n, fill))) break;
    // tile.replaceChildren：替换容器内容，避免旧节点残留。
    tile.replaceChildren(logo || el("span", "initial", initial));
    // tile.classList.toggle：调用toggle操作。
    tile.classList.toggle("has-logo", Boolean(logo));
  };
  // fill：调用填充操作。
  fill();
  // 返回 tile，本次函数调用到此结束。
  return tile;
}
// the brand of a service as the icon catalog names it: ChatGPT is OpenAI's, Anthropic shows Claude's spark (what
// people know it by), a mainland endpoint its maker's
// Kimi's coloured mark has a black K lost on a dark page: Moonshot's one-colour mark takes the text's colour
// serviceBrand：服务品牌；此处为 可重复调用的函数，函数体在调用时才执行。
// 服务品牌：在调用或事件触发时处理下方逻辑。 参数：id＝id。
const serviceBrand = (id) => ({ chatgpt: "openai", anthropic: "claude", kimi: "moonshot", "kimi-cn": "moonshot",
  vertex: "vertexai" })[id]
  || String(id || "").replace(/-cn$/, "");
// a service's tile: its brand, with the service named on it for styles that want it
// 服务Tile：在调用或事件触发时处理下方逻辑。 参数：id＝id；initial＝initial。
function serviceTile(id, initial) {
  // tile：tile；此处为 调用 brandTile 的结果。
  const tile = brandTile([serviceBrand(id)], initial);
  // tile.classList.add：把成员加入去重集合。
  tile.classList.add(`svc-${id}`);
  // 返回 tile，本次函数调用到此结束。
  return tile;
}

// card：在调用或事件触发时处理下方逻辑。 参数：title＝界面标题；detail＝详细信息；controls＝controls。
function card(title, detail, ...controls) {
  // row：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const row = el("div", "card");
  // what：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const what = el("div", "what");
  // what.append：把子节点加入当前容器。
  what.append(el("b", "", title));
  // 按条件 detail 选择处理路径；不满足时继续后续分支。
  // what.append：把子节点加入当前容器。
  if (detail) what.append(el("span", "", detail));
  // row.append：把子节点加入当前容器。
  row.append(what, ...controls);
  // 返回 row，本次函数调用到此结束。
  return row;
}

// an on/off choice, drawn as the system draws one
// toggle：在调用或事件触发时处理下方逻辑。 参数：on＝响应；change＝change；label＝用于显示的简短标签。
function toggle(on, change, label) {
  // button：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
  const button = el("button", "switch");
  // 更新 button.type；采用 文本 "button"。
  button.type = "button";
  // button.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  button.setAttribute("role", "switch");
  // button.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  button.setAttribute("aria-checked", String(Boolean(on)));
  // 按条件 label 选择处理路径；不满足时继续后续分支。
  // button.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  if (label) button.setAttribute("aria-label", label);
  // button.addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。
  button.addEventListener("click", () => {
    // next：下一项；此处为 button.getAttribute("aria-checked") !== "true"。
    const next = button.getAttribute("aria-checked") !== "true";
    // button.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    button.setAttribute("aria-checked", String(next));
    // change：调用change操作。
    change(next);
  });
  // 返回 button，本次函数调用到此结束。
  return button;
}

// *adding*: open Models on adding a connection, to that service ("pick" for the list of them)
// 打开设置：在调用或事件触发时处理下方逻辑。 参数：tab＝tab；adding＝adding。
async function openSettings(tab = null, adding = null) {
  // the models page while there is none to talk to; the general one after
  // the old Advanced page is each connection's Advanced settings now; a page there is not, General
  // 按条件 tab === "connections" 选择处理路径；不满足时继续后续分支。
  // 更新 tab；采用 文本 "account"。
  // 更新 adding；采用 文本 "advanced"。
  if (tab === "connections") { tab = "account"; adding = "advanced"; }
  // 更新 tab；采用 { health: "about" }[tab] || tab || (view.overview && !view.overview.ready ? "accoun。
  tab = { health: "about" }[tab] || tab || (view.overview && !view.overview.ready ? "account" : "defaults");
  // 按条件 !SETTINGS_HEADS[tab] 选择处理路径；不满足时继续后续分支。
  // 更新 tab；采用 文本 "defaults"。
  if (!SETTINGS_HEADS[tab]) tab = "defaults";
  // data：本次读写的数据；此处为 null。 loadError：加载错误；此处为 null。
  let data = null, loadError = null;
  // settingsUrl：设置URL；此处为 调用 withCwd 的结果。 settingsLocation：设置Location；此处为 调用 locationBody 的结果。
  const settingsUrl = withCwd("/api/settings"), settingsLocation = locationBody();
  // poll：poll；此处为 0。
  let poll = 0;
  // a question asked in place (a dialog cannot open over this one): what would be removed or replaced
  // confirming：confirming；此处为 null。 notifyNote：通知说明；此处为 文本 ""。
  let confirming = null, notifyNote = "";
  window.freehandWorkbench?.resetModels(adding);
  // progressSession：进度会话；此处为 view.session。
  const progressSession = view.session;
  // communicationScopes：communicationScopes；此处为 按字段组织的对象。
  const communicationScopes = {progress_updates: progressSession ? "current" : "defaults",
    next_question: progressSession ? "current" : "defaults"};
  // mcpDraft：mcpDraft；此处为 按字段组织的对象。
  const mcpDraft = { name: "", target: "", pairs: "" };
  // 回调：在调用或事件触发时处理下方逻辑。 参数：box＝容器；done＝是否完成或已完成对象。
  await openDialog((box, done) => {
    // alive：存活；此处为 可重复调用的函数，函数体在调用时才执行。
    // 存活：在调用或事件触发时处理下方逻辑。
    const alive = () => dialog.open && dialogResolve === done;
    // close：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const close = el("button", "icon settings-close");
    // 更新 close.type；采用 文本 "button"。
    close.type = "button";
    // close.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    close.setAttribute("aria-label", "Close settings");
    // 更新 close.title；采用 文本 "Close (Esc)"。
    close.title = "Close (Esc)";
    // close.append：把子节点加入当前容器。
    close.append(icon("close"));
    // close.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    close.addEventListener("click", () => done(null));
    // shell：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const shell = el("div", "tabs");
    // nav：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const nav = el("nav");
    // nav.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    nav.setAttribute("aria-label", "Settings sections");
    // nav.append：把子节点加入当前容器。
    nav.append(el("div", "settings-caption", "Settings"));
    // select：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const select = el("select", "settings-select");
    // select.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    select.setAttribute("aria-label", "Settings section");
    // page：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const page = el("div", "settings-page");
    // head：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const head = el("header", "page-head");
    // pane：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
    const pane = el("div", "pane");
    // page.append：把子节点加入当前容器。
    page.append(head, pane);
    // post：后置；此处为 可重复调用的函数，函数体在调用时才执行。
    // 后置：在调用或事件触发时处理下方逻辑。 参数：path＝文件或资源路径；body＝请求、响应或文档正文。
    const post = async (path, body) => {
      // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
      // 捕获异常；err 保留本次失败原因。
      try {
        // 更新 data；采用 等待 api(path, { ...body, ...settingsLocation }) 完成后的结果。
        data = await api(path, { ...body, ...settingsLocation });
        // 按条件 data?.values 选择处理路径；不满足时继续后续分支。
        // 更新 view.notify；采用 data.values.notify。
        if (data?.values) view.notify = data.values.notify;
        // draw：调用绘制操作。
        draw();
        // loadOverview().then：调用then操作。
        // 回调：在调用或事件触发时处理下方逻辑。
        // 按条件 !view.session 选择处理路径；不满足时继续后续分支。
        // log.replaceChildren：替换容器内容，避免旧节点残留。
        loadOverview().then(() => { if (!view.session) log.replaceChildren(welcome(true)); });
        // 返回 true，本次函数调用到此结束。
        return true;
      } catch (err) {
        // toast：调用toast操作。
        toast(err.message);
        // 返回 false，本次函数调用到此结束。
        return false;
      }
    };
    // set：设置；此处为 可重复调用的函数，函数体在调用时才执行。
    // 设置：在调用或事件触发时处理下方逻辑。 参数：key＝查找键；value＝当前待处理的值。
    const set = (key, value) => post("/api/settings", { key, value });
    // "Remove" asks first, in place: the button becomes the question
    // ask：询问；此处为 可重复调用的函数，函数体在调用时才执行。
    // 询问：在调用或事件触发时处理下方逻辑。 参数：key＝查找键；question＝问题；action＝操作；run＝运行。
    const ask = (key, question, action, run) => {
      // 按条件 confirming !== key 选择处理路径；不满足时继续后续分支。
      if (confirming !== key) {
        // button：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const button = el("button", "btn danger", action);
        // 更新 button.type；采用 文本 "button"。
        button.type = "button";
        // button.addEventListener：注册事件处理器，事件发生时才运行回调。
        // 回调：在调用或事件触发时处理下方逻辑。
        // 更新 confirming；采用 key。
        // draw：调用绘制操作。
        button.addEventListener("click", () => { confirming = key; draw(); });
        // 返回 有序数组，本次函数调用到此结束。
        return [button];
      }
      // q：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const q = el("span", "ask", question);
      // yes：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。 no：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const yes = el("button", "btn danger", action), no = el("button", "btn", "Cancel");
      // 更新 yes.type；采用 no.type = "button"。
      yes.type = no.type = "button";
      // yes.addEventListener：注册事件处理器，事件发生时才运行回调。
      // 回调：在调用或事件触发时处理下方逻辑。
      // 更新 confirming；采用 null。
      // run：调用运行操作。
      yes.addEventListener("click", () => { confirming = null; run(); });
      // no.addEventListener：注册事件处理器，事件发生时才运行回调。
      // 回调：在调用或事件触发时处理下方逻辑。
      // 更新 confirming；采用 null。
      // draw：调用绘制操作。
      no.addEventListener("click", () => { confirming = null; draw(); });
      // setTimeout：调用设置超时操作。
      // 回调：在调用或事件触发时处理下方逻辑。
      setTimeout(() => no.focus());
      // 返回 有序数组，本次函数调用到此结束。
      return [q, no, yes];
    };
    // modelConnection：模型连接；此处为 null。
    let modelConnection = null;
    // panes：panes；此处为 按字段组织的对象。
    const panes = {
      // 账户：在调用或事件触发时处理下方逻辑。
      account() {
        // modelSettings：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const modelSettings = el("div", "settings-more model-settings");
        // pane.append：把子节点加入当前容器。
        pane.append(modelSettings);
        // 已保存：在调用或事件触发时处理下方逻辑。
        window.freehandWorkbench?.render("models", modelSettings, {connectionId: modelConnection,
          // 已选：在调用或事件触发时处理下方逻辑。 参数：id＝id。
          // 更新 modelConnection；采用 id。
          selected: (id) => { modelConnection = id; }, saved: async () => {
          // 按条件 !alive() 选择处理路径；不满足时继续后续分支。
          // 返回 undefined（没有显式提供值），本次函数调用到此结束。
          if (!alive()) return;
          // 更新 data；采用 等待 api(settingsUrl) 完成后的结果。
          data = await api(settingsUrl);
          // 按条件 alive() 选择处理路径；不满足时继续后续分支。
          // draw：调用绘制操作。
          if (alive()) draw();
        }});
      },
      // 默认值：在调用或事件触发时处理下方逻辑。
      defaults() {
        // v：遍历时对应的值；此处为 data.values。
        const v = data.values;
        // pane.append：把子节点加入当前容器。
        pane.append(el("h3", "", "Conversation"));
        // communicationSetting：communication设置项；此处为 可重复调用的函数，函数体在调用时才执行。
        // communication设置项：在调用或事件触发时处理下方逻辑。 参数：key＝查找键；words＝单词集合。
        const communicationSetting = (key, words) => {
          // cls：当前类，供类方法创建或访问同类对象；此处为 按 key === "progress_updates" 选择候选值。
          const cls = key === "progress_updates" ? "progress" : "suggestion";
          // current：判断异步结果是否仍属于当前页面的函数或当前值；此处为 communicationScopes[key] === "current" && progressSession === view.
          // session && view.。
          const current = communicationScopes[key] === "current" && progressSession === view.session && view.state;
          // has：是否包含；此处为 可重复调用的函数，函数体在调用时才执行。
          // 是否包含：在调用或事件触发时处理下方逻辑。 参数：obj＝数据对象。
          const has = (obj) => Object.prototype.hasOwnProperty.call(obj, key);
          // supported：supported；此处为 has(v) && (!current || has(view.state))。
          const supported = has(v) && (!current || has(view.state));
          // on：响应；此处为 按 current 选择候选值。
          const on = current ? (view.state.pending?.[key] ?? view.state[key]) === true
            : (v[key] ?? words.default) === true;
          // control：control；此处为 调用 toggle 的结果。
          // 回调：在调用或事件触发时处理下方逻辑。 参数：enabled＝已启用。
          const control = toggle(on, async (enabled) => {
            // Consent, where asked, precedes persistence: cancelling, Esc or a failed save leave the switch as it was.
            // control.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
            control.setAttribute("aria-checked", String(on));
            // 更新 control.disabled；采用 true。
            control.disabled = true;
            // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
            // 捕获异常；err 保留本次失败原因。
            // toast：调用toast操作。
            try {
              // 按条件 enabled && words.warning && !await confirmDialog(words.question, words.warning, wor 选择处理路径；不满足
              // 时继续后续分支。
              // 返回 undefined（没有显式提供值），本次函数调用到此结束。
              if (enabled && words.warning && !await confirmDialog(words.question, words.warning, words.enable)) return;
              // 按条件 !alive() 选择处理路径；不满足时继续后续分支。
              // 返回 undefined（没有显式提供值），本次函数调用到此结束。
              if (!alive()) return;
              // 按条件 current 选择处理路径；不满足时继续后续分支。
              if (current) {
                // 按条件 view.session !== progressSession 选择处理路径；不满足时继续后续分支。
                // 返回 undefined（没有显式提供值），本次函数调用到此结束。
                if (view.session !== progressSession) return;
                // result：处理结果；此处为 等待 api(`/api/sessions/${progressSession}/config`, {key, value: enabled}) 完成后的结果。
                const result = await api(`/api/sessions/${progressSession}/config`, {key, value: enabled});
                // 按条件 view.session === progressSession 选择处理路径；不满足时继续后续分支。
                // setState：调用设置状态操作。
                if (view.session === progressSession) setState(result.state);
                // 更新 data.values[key]；采用 enabled。
                data.values[key] = enabled;
                // toast：调用toast操作。
                toast(result.state.busy ? "Applies after the current turn" : words.saved);
                // draw：调用绘制操作。
                draw();
              } else {
                await post("/api/settings", {key, value: enabled});
              }
            } catch (err) { toast(err.message); }
            finally {
              // 更新 control.disabled；采用 false。
              control.disabled = false;
              // 按条件 alive() 选择处理路径；不满足时继续后续分支。
              if (alive()) pane.querySelector(`.${cls}-setting .switch`)?.focus();
            }
          }, words.title);
          // shown：最终展示内容；此处为 control。 detail：详细信息；此处为 words.detail。
          let shown = control, detail = words.detail;
          // 按条件 !supported 选择处理路径；不满足时继续后续分支。
          if (!supported) {
            // 更新 detail；采用 words.restart。
            detail = words.restart;
            // 按条件 window.freehandDesktop?.restartService 选择处理路径；不满足时继续后续分支。
            if (window.freehandDesktop?.restartService) {
              // 更新 shown；采用 调用 el 的结果。
              shown = el("button", "btn", "Restart service…");
              // 更新 shown.type；采用 文本 "button"。
              shown.type = "button";
              // shown.addEventListener：注册事件处理器，事件发生时才运行回调。
              // 回调：在调用或事件触发时处理下方逻辑。
              shown.addEventListener("click", async () => {
                // 按条件 !await confirmDialog("Restart local service?", "Running agent tasks block restart.  选择处理路径；不
                // 满足时继续后续分支。
                // 返回 undefined（没有显式提供值），本次函数调用到此结束。
                if (!await confirmDialog("Restart local service?", "Running agent tasks block restart. Local terminals "
                  + "will be closed. Conversations and saved drafts are kept.", "Restart")) return;
                // 更新 shown.disabled；采用 true。
                shown.disabled = true;
                // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
                // saveDrafts：调用保存Drafts操作。
                // 捕获异常；err 保留本次失败原因。
                // toast：调用toast操作。
                // 更新 shown.disabled；采用 false。
                try {
                  // keepDraft：调用保留Draft操作。
                  keepDraft(); saveDrafts(); await window.freehandStorage.flush();
                  await window.freehandDesktop.restartService();
                } catch (err) { toast(err.message); }
                finally { shown.disabled = false; }
              });
            } else {
              // 更新 shown；采用 调用 el 的结果。
              shown = el("span", "hand", "Restart required");
              // 更新 detail；采用 文本 " Stop and restart freehand web, then reopen 。
              detail += " Stop and restart freehand web, then reopen its address.";
            }
          }
          // row：当前行；此处为 调用 card 的结果。
          const row = card(words.title, detail, shown);
          // row.classList.add：把成员加入去重集合。
          row.classList.add(`${cls}-setting`);
          // pane.append：把子节点加入当前容器。
          pane.append(row);
          // 按条件 supported && progressSession && progressSession === view.session 选择处理路径；不满足时继续后续分支。
          if (supported && progressSession && progressSession === view.session) {
            // scope：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
            const scope = el("select");
            // 逐项遍历 [["current", "This conversation and new ones"], ["defaults", "New conversations"]]；读取成员值。
            // value：当前待处理的值；此处为 undefined（没有显式提供值）。 label：用于显示的简短标签；此处为 undefined（没有显式提供值）。
            for (const [value, label] of [["current", "This conversation and new ones"],
              ["defaults", "New conversations"]]) {
              // option：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
              const option = el("option", "", label);
              // 更新 option.value；采用 value。
              option.value = value;
              // scope.append：把子节点加入当前容器。
              scope.append(option);
            }
            // 更新 scope.value；采用 communicationScopes[key]。
            scope.value = communicationScopes[key];
            // scope.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
            scope.setAttribute("aria-label", words.apply);
            // scope.addEventListener：注册事件处理器，事件发生时才运行回调。
            // 回调：在调用或事件触发时处理下方逻辑。
            // 更新 communicationScopes[key]；采用 scope.value。
            // draw：调用绘制操作。
            scope.addEventListener("change", () => { communicationScopes[key] = scope.value; draw(); });
            // scopeCard：作用范围Card；此处为 调用 card 的结果。
            const scopeCard = card(words.apply, "", scope);
            // scopeCard.classList.add：把成员加入去重集合。
            scopeCard.classList.add(`${cls}-scope`);
            // pane.append：把子节点加入当前容器。
            pane.append(scopeCard);
            // 按条件 current && Object.prototype.hasOwnProperty.call(view.state.pending || {}, key) 选择处理路径；不满足时继续后续分支
            // 。
            if (current && Object.prototype.hasOwnProperty.call(view.state.pending || {}, key)) {
              // pane.append：把子节点加入当前容器。
              pane.append(el("p", "lede", "Applies after the current turn"));
            }
          }
        };
        // communicationSetting：调用communication设置项操作。
        communicationSetting("progress_updates", {
          title: "Progress updates", default: true,
          saved: "Progress updates saved", apply: "Apply progress updates to",
          detail: "Brief updates before tools, at key findings and when work goes quiet. On by default.",
          restart: "Restart the local service to use progress updates. Reloading the window only refreshes "
            + "the interface.",
        });
        // communicationSetting：调用communication设置项操作。
        communicationSetting("next_question", {
          title: "Next question", question: "Enable next-question suggestions?", enable: "Enable suggestions",
          saved: "Next-question suggestions saved", apply: "Apply next-question suggestions to",
          detail: "A suggested next message after a reply. Tab or → accepts; nothing is sent automatically. Off by default.",
          warning: "This may increase your costs. Each suggestion sends recent conversation text to this conversation's "
            + "model in a separate request, not included in its cost counter. Cancelling cannot undo tokens already "
            + "billed. Suggestions never send themselves.",
          restart: "Restart the local service to use next-question suggestions. Reloading the window only refreshes "
            + "the interface.",
        });
        // editors：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const editors = el("select");
        // 逐项遍历 [["code", "VS Code"], ["cursor", "Cursor"], ["windsurf", "Windsurf"], ["zed", "Zed"；读取成员值。
        // value：当前待处理的值；此处为 undefined（没有显式提供值）。 name：当前名称；此处为 undefined（没有显式提供值）。
        for (const [value, name] of [["code", "VS Code"], ["cursor", "Cursor"], ["windsurf", "Windsurf"],
          ["zed", "Zed"]]) {
          // option：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
          const option = el("option", "", name);
          // 更新 option.value；采用 value。
          option.value = value;
          // editors.append：把子节点加入当前容器。
          editors.append(option);
        }
        // 更新 editors.value；采用 调用 recall 的结果。
        editors.value = recall("freehand.editor", "code");
        // editors.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
        editors.setAttribute("aria-label", "Open files in");
        // editors.addEventListener：注册事件处理器，事件发生时才运行回调。
        // 回调：在调用或事件触发时处理下方逻辑。
        editors.addEventListener("change", () => keep("freehand.editor", editors.value));
        // pane.append：把子节点加入当前容器。
        pane.append(card("Open files in", "The editor that Open in editor uses", editors));
        // pane.append：把子节点加入当前容器。
        pane.append(el("h3", "", "Notifications"));
        // blocked：blocked；此处为 "Notifications are blocked for this page: allow them in the browser's settings for 。
        const blocked = "Notifications are blocked for this page: allow them in the browser's settings for this "
          + "site, then turn this on again.";
        // the desktop app notifies through its own process, not the page's permission (which an unsigned build denies)
        // web：web；此处为 !(desktop && desktop.notify)。
        const web = !(desktop && desktop.notify);
        // 按条件 web && v.notify === "system" && window.Notification && Notification.permission ===  选择处理路径；不满足时继续后续分
        // 支。
        if (web && v.notify === "system" && window.Notification && Notification.permission === "denied") {
          // 更新 notifyNote；采用 blocked。
          notifyNote = blocked;
        }
        // pane.append：把子节点加入当前容器。
        pane.append(card("When a reply is ready", "A notification, while you are in another window or conversation",
          // 回调：在调用或事件触发时处理下方逻辑。 参数：on＝响应。
          toggle(v.notify === "system", async (on) => {
            // 更新 notifyNote；采用 文本 ""。
            notifyNote = "";
            // 按条件 on && !web 选择处理路径；不满足时继续后续分支。
            // set：更新映射或指定状态。
            // 按条件 on 选择处理路径；不满足时继续后续分支。
            // 按条件 v.notify === "system" 选择处理路径；不满足时继续后续分支。
            // draw：调用绘制操作。
            if (on && !web) set("notify", "system");
            else if (on) {
              // 按条件 !window.Notification 选择处理路径；不满足时继续后续分支。
              // 更新 notifyNote；采用 文本 "This browser cannot show notifications."。
              // draw：调用绘制操作。
              // 返回 undefined（没有显式提供值），本次函数调用到此结束。
              if (!window.Notification) { notifyNote = "This browser cannot show notifications."; draw(); return; }
              // answer：回答；此处为 按 Notification.permission === "default" 选择候选值。
              const answer = Notification.permission === "default" ? await Notification.requestPermission()
                : Notification.permission;
              // 按条件 answer === "denied" 选择处理路径；不满足时继续后续分支。
              // 更新 notifyNote；采用 blocked。
              // draw：调用绘制操作。
              // 返回 undefined（没有显式提供值），本次函数调用到此结束。
              if (answer === "denied") { notifyNote = blocked; draw(); return; }
              // set：更新映射或指定状态。
              set("notify", "system");
            } else if (v.notify === "system") set("notify", null);  // the terminal's own choice (a bell) is left
            else draw();
          }, "Notify when a reply is ready")));
        // 按条件 notifyNote 选择处理路径；不满足时继续后续分支。
        // pane.append：把子节点加入当前容器。
        if (notifyNote) pane.append(el("p", "lede warn", notifyNote));
        // limits：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const limits = el("div", "settings-more");
        // pane.append：把子节点加入当前容器。
        pane.append(limits);
        window.freehandWorkbench?.render("limits", limits);
      },
      // mcp：在调用或事件触发时处理下方逻辑。
      mcp() {
        // pane.append：把子节点加入当前容器。
        pane.append(el("h3", "", "Servers"));
        // 逐项遍历 data.mcp；读取成员值。
        // server：服务端对象；此处为 undefined（没有显式提供值）。
        for (const server of data.mcp) {
          // tools：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
          const tools = el("div", "tools");
          // check：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
          const check = el("button", "btn", "Check");
          // 更新 check.type；采用 文本 "button"。
          check.type = "button";
          // 更新 check.title；采用 文本 "Ask the server which tools it offers"。
          check.title = "Ask the server which tools it offers";
          // check.addEventListener：注册事件处理器，事件发生时才运行回调。
          // 回调：在调用或事件触发时处理下方逻辑。
          check.addEventListener("click", async () => {
            // 更新 tools.textContent；采用 文本 "Asking…"。
            tools.textContent = "Asking…";
            // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
            // 捕获异常；err 保留本次失败原因。
            try {
              // found：查询或匹配结果；此处为 等待 api(`/api/mcp/${encodeURIComponent(server.name)}/tools`) 完成后的结果。
              const found = await api(`/api/mcp/${encodeURIComponent(server.name)}/tools`);
              // lines：文本行集合；此处为 调用 found.tools.map 的结果。
              // 回调：在调用或事件触发时处理下方逻辑。 参数：t＝当前文本片段或时间值。
              const lines = found.tools.map((t) => `${t.name}: ${(t.description || "").split("\n")[0]}`);
              // 更新 tools.textContent；采用 按 lines.length 选择候选值。
              tools.textContent = lines.length ? lines.join("\n") : "It answers, and offers no tools.";
            } catch (err) {
              // 更新 tools.textContent；采用 err.message。
              tools.textContent = err.message;
            }
          });
          // remove：移除；此处为 调用 ask 的结果。
          // 回调：在调用或事件触发时处理下方逻辑。
          const remove = ask(`mcp:${server.name}`, `Remove ${server.name}?`, "Remove", async () => {
            // 按条件 await post("/api/mcp", { name: server.name, remove: true }) 选择处理路径；不满足时继续后续分支。
            // toast：调用toast操作。
            if (await post("/api/mcp", { name: server.name, remove: true })) toast(`${server.name} removed`);
          });
          // row：当前行；此处为 调用 card 的结果。
          const row = card(server.name, server.target, ...(confirming === `mcp:${server.name}` ? [] : [check]),
                           ...remove);
          row.querySelector(".what span")?.classList.add("mono");
          // pane.append：把子节点加入当前容器。
          pane.append(row, tools);
        }
        // 按条件 !data.mcp.length 选择处理路径；不满足时继续后续分支。
        // pane.append：把子节点加入当前容器。
        if (!data.mcp.length) pane.append(el("div", "card empty", "No MCP servers yet."));
        // pane.append：把子节点加入当前容器。
        pane.append(el("h3", "", "Add a server"));
        // form：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const form = el("form");
        // field：字段；此处为 可重复调用的函数，函数体在调用时才执行。
        // 字段：在调用或事件触发时处理下方逻辑。 参数：label＝用于显示的简短标签；detail＝详细信息；placeholder＝placeholder；key＝查找键。
        const field = (label, detail, placeholder, key) => {
          // wrap：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。 node：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。 name：创建的 D
          // OM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
          const wrap = el("label", "wb-field"), node = el("input"), name = el("span", "", label);
          // 按条件 detail 选择处理路径；不满足时继续后续分支。
          // name.append：把子节点加入当前容器。
          if (detail) name.append(el("small", "", detail));
          // 更新 node.type；采用 文本 "text"。
          node.type = "text";
          // 更新 node.placeholder；采用 placeholder。
          node.placeholder = placeholder;
          // 更新 node.spellcheck；采用 false。
          node.spellcheck = false;
          // 更新 node.value；采用 mcpDraft[key]。
          node.value = mcpDraft[key];                 // kept while the pane is drawn again (a question, an error)
          // node.addEventListener：注册事件处理器，事件发生时才运行回调。
          // 回调：在调用或事件触发时处理下方逻辑。
          // 更新 mcpDraft[key]；采用 node.value。
          node.addEventListener("input", () => { mcpDraft[key] = node.value; });
          // wrap.append：把子节点加入当前容器。
          wrap.append(name, node);
          // form.append：把子节点加入当前容器。
          form.append(wrap);
          // 返回 node，本次函数调用到此结束。
          return node;
        };
        // field：调用字段操作。
        field("Name", "How the model refers to it", "files", "name");
        // field：调用字段操作。
        field("Command or address", "What starts it, or its http(s) address", "npx -y some-mcp-server ~/notes",
              "target");
        // field：调用字段操作。
        field("Environment", "NAME=VALUE pairs (headers, for an address)", "TOKEN=${MY_TOKEN}", "pairs");
        // add：加入；此处为 可重复调用的函数，函数体在调用时才执行。
        // 加入：在调用或事件触发时处理下方逻辑。
        const add = async () => {
          // value：当前待处理的值；此处为 调用 mcpDraft.target.trim 的结果。 named：命名项；此处为 调用 mcpDraft.name.trim 的结果。
          const value = mcpDraft.target.trim(), named = mcpDraft.name.trim();
          // ok：是否成功；此处为 等待 post("/api/mcp", { name: named, pairs_line: mcpDraft.pairs, ...(/^https?:\/\//.test 完成后
          // 的结果。
          const ok = await post("/api/mcp", { name: named, pairs_line: mcpDraft.pairs,
            ...(/^https?:\/\//.test(value) ? { url: value } : { command_line: value }) });
          // 按条件 ok 选择处理路径；不满足时继续后续分支。
          if (ok) {
            // Object.assign：调用assign操作。
            Object.assign(mcpDraft, { name: "", target: "", pairs: "" });
            // draw：调用绘制操作。
            draw();
            // toast：调用toast操作。
            toast(`${named} added`);
          }
        };
        // row：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const row = el("div", "row settings-actions");
        // taken：已占用项；此处为 调用 data.mcp.some 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：m＝当前元数据或正则匹配结果。
        const taken = data.mcp.some((m) => m.name === mcpDraft.name.trim());
        // 按条件 confirming === "mcp-replace" && taken 选择处理路径；不满足时继续后续分支。
        if (confirming === "mcp-replace" && taken) {
          // row.append：把子节点加入当前容器。
          row.append(el("span", "ask note", `There is a server named ${mcpDraft.name.trim()} already. Replace it?`));
          // no：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。 yes：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
          const no = el("button", "btn", "Cancel"), yes = el("button", "btn danger", "Replace");
          // 更新 no.type；采用 yes.type = "button"。
          no.type = yes.type = "button";
          // no.addEventListener：注册事件处理器，事件发生时才运行回调。
          // 回调：在调用或事件触发时处理下方逻辑。
          // 更新 confirming；采用 null。
          // draw：调用绘制操作。
          no.addEventListener("click", () => { confirming = null; draw(); });
          // yes.addEventListener：注册事件处理器，事件发生时才运行回调。
          // 回调：在调用或事件触发时处理下方逻辑。
          // 更新 confirming；采用 null。
          // add：把成员加入去重集合。
          yes.addEventListener("click", () => { confirming = null; add(); });
          // row.append：把子节点加入当前容器。
          row.append(no, yes);
          // setTimeout：调用设置超时操作。
          // 回调：在调用或事件触发时处理下方逻辑。
          setTimeout(() => no.focus());
        } else {
          // row.append：把子节点加入当前容器。
          row.append(el("button", "btn ink", "Add server"));
        }
        // form.append：把子节点加入当前容器。
        form.append(row);
        // form.addEventListener：注册事件处理器，事件发生时才运行回调。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
        form.addEventListener("submit", (event) => {
          // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
          event.preventDefault();
          // 按条件 data.mcp.some((m) => m.name === mcpDraft.name.trim()) 选择处理路径；不满足时继续后续分支。
          // 回调：在调用或事件触发时处理下方逻辑。 参数：m＝当前元数据或正则匹配结果。
          // 更新 confirming；采用 文本 "mcp-replace"。
          // draw：调用绘制操作。
          // 返回 undefined（没有显式提供值），本次函数调用到此结束。
          if (data.mcp.some((m) => m.name === mcpDraft.name.trim())) { confirming = "mcp-replace"; draw(); return; }
          // add：把成员加入去重集合。
          add();
        });
        // pane.append：把子节点加入当前容器。
        pane.append(form);
      },
      // skills：在调用或事件触发时处理下方逻辑。
      skills() {
        // the person's own skills are listed (and edited) above, by the workbench; a project's come from its folder
        // mine：本方内容；此处为 按变量插值得到的文本。
        const mine = `${data.home}/skills/`;
        // project：当前项目；此处为 调用 data.skills.filter 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：skill＝skill。
        const project = data.skills.filter((skill) => !skill.path.startsWith(mine));
        // 按条件 project.length 选择处理路径；不满足时继续后续分支。
        if (project.length) {
          // pane.append：把子节点加入当前容器。
          pane.append(el("h3", "", "From this project"));
          // 逐项遍历 project；读取成员值。
          // skill：skill；此处为 undefined（没有显式提供值）。
          // pane.append：把子节点加入当前容器。
          for (const skill of project) pane.append(card(skill.name, skill.description || short(skill.path)));
        }
        // pane.append：把子节点加入当前容器。
        pane.append(el("h3", "", "Instructions for every conversation"));
        // where：目标位置；此处为 data.instructions || `${data.home}/AGENTS.md`。
        const where = data.instructions || `${data.home}/AGENTS.md`;
        // copyPath：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const copyPath = el("button", "btn", "Copy path");
        // 更新 copyPath.type；采用 文本 "button"。
        copyPath.type = "button";
        // copyPath.addEventListener：注册事件处理器，事件发生时才运行回调。
        // 回调：在调用或事件触发时处理下方逻辑。
        copyPath.addEventListener("click", () => copy(where, "path copied"));
        // pane.append：把子节点加入当前容器。
        pane.append(card("AGENTS.md", data.instructions ? `${short(data.instructions)}, given to the model at the `
          + "start of every conversation" : `Not written yet. Write ${short(where)} and the model reads it at the `
          + "start of every conversation.", copyPath));
      },
      // 说明：在调用或事件触发时处理下方逻辑。
      about() {
        // hero：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const hero = el("div", "about-hero");
        // mark：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const mark = el("img");
        // 更新 mark.src；采用 文本 "favicon.svg"。
        mark.src = "favicon.svg";
        // 更新 mark.alt；采用 文本 ""。
        mark.alt = "";
        // words：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const words = el("div");
        // words.append：把子节点加入当前容器。
        words.append(el("b", "", `Freehand ${data.version}`),
                     el("span", "", "One loop, one bash tool, and a transcript the model edits itself."));
        // hero.append：把子节点加入当前容器。
        hero.append(mark, words);
        // pane.append：把子节点加入当前容器。
        pane.append(hero, el("h3", "", "Where things are"));
        // 逐项遍历 [["Settings", data.paths.config], ["Conversations", data.paths.sessions]]；读取成员值。
        // label：用于显示的简短标签；此处为 undefined（没有显式提供值）。 path：文件或资源路径；此处为 undefined（没有显式提供值）。
        for (const [label, path] of [["Settings", data.paths.config], ["Conversations", data.paths.sessions]]) {
          // button：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
          const button = el("button", "btn", "Copy path");
          // 更新 button.type；采用 文本 "button"。
          button.type = "button";
          // button.addEventListener：注册事件处理器，事件发生时才运行回调。
          // 回调：在调用或事件触发时处理下方逻辑。
          button.addEventListener("click", () => copy(path, "path copied"));
          // row：当前行；此处为 调用 card 的结果。
          const row = card(label, short(path), button);
          row.querySelector(".what span")?.classList.add("mono");
          // pane.append：把子节点加入当前容器。
          pane.append(row);
        }
        // pane.append：把子节点加入当前容器。
        pane.append(el("p", "lede", "The terminal has the same conversations: freehand -c continues the latest one "
          + "here, freehand --resume picks one."));
      },
    };

    // draw：绘制；此处为 可重复调用的函数，函数体在调用时才执行。
    // 绘制：在调用或事件触发时处理下方逻辑。
    const draw = () => {
      // 按条件 dialogResolve !== done 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (dialogResolve !== done) return;
      // pane.replaceChildren：替换容器内容，避免旧节点残留。
      pane.replaceChildren();
      // 更新 pane.dataset.tab；采用 tab。
      pane.dataset.tab = tab;
      // title：界面标题；此处为 SETTINGS_HEADS[tab]。 detail：详细信息；此处为 SETTINGS_HEADS[tab]。
      const [title, detail] = SETTINGS_HEADS[tab];
      // head.replaceChildren：替换容器内容，避免旧节点残留。
      head.replaceChildren(el("h2", "", title));
      // 按条件 detail 选择处理路径；不满足时继续后续分支。
      // head.append：把子节点加入当前容器。
      if (detail) head.append(el("p", "", detail));
      // 更新 select.value；采用 tab。
      select.value = tab;
      // nav.querySelectorAll("button").forEach：调用用于Each操作。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：b＝第二个操作数或当前对象。
      nav.querySelectorAll("button").forEach((b) => {
        // b.classList.toggle：调用toggle操作。
        b.classList.toggle("on", b.dataset.tab === tab);
        // 按条件 b.dataset.tab === tab 选择处理路径；不满足时继续后续分支。
        // b.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
        // b.removeAttribute：移除不再适用的节点属性。
        if (b.dataset.tab === tab) b.setAttribute("aria-current", "page");
        else b.removeAttribute("aria-current");
      });
      // 按条件 !data 选择处理路径；不满足时继续后续分支。
      if (!data) {
        // pane.append：把子节点加入当前容器。
        pane.append(el("p", "lede", loadError || "Loading…"));
        // 按条件 loadError 选择处理路径；不满足时继续后续分支。
        if (loadError) {
          // retry：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
          const retry = el("button", "btn settings-retry", "Try again");
          // 更新 retry.type；采用 文本 "button"。
          retry.type = "button";
          // retry.addEventListener：注册事件处理器，事件发生时才运行回调。
          retry.addEventListener("click", load);
          // pane.append：把子节点加入当前容器。
          pane.append(retry);
        }
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        return;
      }
      // 按条件 WORKBENCH_TABS[tab] 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (WORKBENCH_TABS[tab]) { window.freehandWorkbench?.render(WORKBENCH_TABS[tab], pane); return; }
      // panes[tab]：调用tab操作。
      panes[tab]();
      // a page of the workbench's with this one's own part: the person's skills above the rest, the service's
      // health below what this is
      // extra：附加；此处为 { skills: "skills", about: "health" }[tab]。
      const extra = { skills: "skills", about: "health" }[tab];
      // 按条件 extra && window.freehandWorkbench 选择处理路径；不满足时继续后续分支。
      if (extra && window.freehandWorkbench) {
        // more：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
        const more = el("div", "settings-more");
        // 按条件 tab === "skills" 选择处理路径；不满足时继续后续分支。
        // pane.prepend：调用prepend操作。
        // pane.append：把子节点加入当前容器。
        if (tab === "skills") pane.prepend(more); else pane.append(more);
        // window.freehandWorkbench.render：按最新状态绘制界面。
        window.freehandWorkbench.render(extra, more);
      }
    };
    // 逐项遍历 TABS；读取成员值。
    // id：id；此处为 undefined（没有显式提供值）。 label：用于显示的简短标签；此处为 undefined（没有显式提供值）。
    for (const [id, label] of TABS) {
      // 按条件 SETTINGS_GROUPS[id] 选择处理路径；不满足时继续后续分支。
      // nav.append：把子节点加入当前容器。
      if (SETTINGS_GROUPS[id]) nav.append(el("h3", "settings-group", SETTINGS_GROUPS[id]));
      // button：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const button = el("button", "", label);
      // 更新 button.type；采用 文本 "button"。
      button.type = "button";
      // 更新 button.dataset.tab；采用 id。
      button.dataset.tab = id;
      // button.addEventListener：注册事件处理器，事件发生时才运行回调。
      // 回调：在调用或事件触发时处理下方逻辑。
      // 更新 tab；采用 id。
      // 更新 confirming；采用 null。
      // 更新 page.scrollTop；采用 0。
      // draw：调用绘制操作。
      button.addEventListener("click", () => { tab = id; confirming = null; page.scrollTop = 0; draw(); });
      // nav.append：把子节点加入当前容器。
      nav.append(button);
      // option：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 el 的结果。
      const option = el("option", "", label);
      // 更新 option.value；采用 id。
      option.value = id;
      // select.append：把子节点加入当前容器。
      select.append(option);
    }
    // select.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    // 更新 tab；采用 select.value。
    // 更新 confirming；采用 null。
    // 更新 page.scrollTop；采用 0。
    // draw：调用绘制操作。
    select.addEventListener("change", () => { tab = select.value; confirming = null; page.scrollTop = 0; draw(); });
    // shell.append：把子节点加入当前容器。
    shell.append(nav, page);
    // box.append：把子节点加入当前容器。
    box.append(select, shell, close);
    // draw：调用绘制操作。
    draw();
    // load：加载；此处为 可重复调用的函数，函数体在调用时才执行。
    // 加载：在调用或事件触发时处理下方逻辑。
    const load = async () => {
      // 更新 loadError；采用 null。
      loadError = null;
      // draw：调用绘制操作。
      draw();
      // pane.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      pane.setAttribute("aria-busy", "true");
      // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
      // 捕获异常；error 保留本次失败原因。
      // pane.removeAttribute：移除不再适用的节点属性。
      try {
        // next：下一项；此处为 等待 api(settingsUrl) 完成后的结果。
        const next = await api(settingsUrl);
        // 按条件 !alive() 选择处理路径；不满足时继续后续分支。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        if (!alive()) return;
        // 更新 data；采用 next。
        data = next;
        // draw：调用绘制操作。
        draw();
      } catch (error) {
        // 按条件 !alive() 选择处理路径；不满足时继续后续分支。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        if (!alive()) return;
        // 更新 loadError；采用 error.message。
        loadError = error.message;
        // draw：调用绘制操作。
        draw();
      } finally { pane.removeAttribute("aria-busy"); }
    };
    void load();
  }, "wide settings");
  // clearInterval：调用清空Interval操作。
  clearInterval(poll);
  // 按条件 data 选择处理路径；不满足时继续后续分支。
  // 更新 view.notify；采用 data.values.notify。
  if (data) view.notify = data.values.notify;
}

// 连接：在调用或事件触发时处理下方逻辑。 参数：which＝目标类型。
function connect(which) {
  // openSettings：调用打开设置操作。
  openSettings("account", which === "more" || !which ? "pick" : which);
}

// ---- wiring -------------------------------------------------------------------------------------------------------
// $("menu").append：把子节点加入当前容器。
$("menu").append(icon("menu"));
// $("more").append：把子节点加入当前容器。
$("more").append(icon("moreVertical"));
// $("attach").append：把子节点加入当前容器。
$("attach").append(icon("plus"));
// $("new").prepend：调用prepend操作。
$("new").prepend(icon("plus"));
// $("add-project").append：把子节点加入当前容器。
$("add-project").append(icon("plus"));
// $("new-conversation").append：把子节点加入当前容器。
$("new-conversation").append(icon("plus"));
// 逐项遍历 SECTIONS；读取成员值。
// id：id；此处为 undefined（没有显式提供值）。
// setupSection：调用setupSection操作。
for (const id of SECTIONS) setupSection(id);
// $("sessions").addEventListener：注册事件处理器，事件发生时才运行回调。
$("sessions").addEventListener("scroll", markStuck, { passive: true });
// new ResizeObserver(markStuck).observe：调用通知观察器操作。
new ResizeObserver(markStuck).observe($("sessions"));
// $("drawer-close").append：把子节点加入当前容器。
$("drawer-close").append(icon("close"));
// $("hide-side").append：把子节点加入当前容器。
$("hide-side").append(icon("side"));
// $("settings").prepend：调用prepend操作。
$("settings").prepend(icon("gear"));
// NEW_KEY：新建键；此处为 按 desktop 选择候选值。
const NEW_KEY = desktop ? `${MOD}N` : `⇧${MOD}O`;
// 更新 $("new").querySelector("kbd").textContent；采用 NEW_KEY。
$("new").querySelector("kbd").textContent = NEW_KEY;
// 按条件 desktop 选择处理路径；不满足时继续后续分支。
// document.documentElement.classList.add：把成员加入去重集合。
if (desktop) document.documentElement.classList.add("desktop", desktop.platform === "darwin" ? "mac" : "other");

// Safari/WebKit can emit keyCode 229 with isComposing === false when confirming an IME candidate.
// composing：composing；此处为 可重复调用的函数，函数体在调用时才执行。
// composing：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
const composing = (event) => Boolean(event.isComposing || event.keyCode === 229);

// $("composer").addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
// event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
// send：调用发送操作。
$("composer").addEventListener("submit", (event) => { event.preventDefault(); send(); });
// input.addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
input.addEventListener("input", (event) => {
  // 按条件 view.settingInput 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (view.settingInput) return;
  window.freehandSuggestions?.editing();
  // 更新 backlog.at；采用 -1。
  backlog.at = -1;
  // grow：调用grow操作。
  grow();
  // 按条件 event.inputType === "insertLineBreak" 选择处理路径；不满足时继续后续分支。
  // revealLastLine：调用reveal上次行操作。
  if (event.inputType === "insertLineBreak") revealLastLine();
  // suggest：调用suggest操作。
  suggest();
});
// input.addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
input.addEventListener("keydown", (event) => {
  // 按条件 composing(event) 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (composing(event)) return;
  // menu：menu；此处为 view.popupItems.length > 0。
  const menu = view.popupItems.length > 0;
  // 按条件 !menu && !fileSuggestPending && !event.shiftKey && !event.altKey && !event.metaKey  选择处理路径；不满足时继续后续分支。
  // 按条件 !menu && !fileSuggestPending && event.key === "Escape" && !$("next-question").hidde 选择处理路径；不满足时继续后续分支。
  // 按条件 menu && (event.key === "ArrowDown" || event.key === "ArrowUp") 选择处理路径；不满足时继续后续分支。
  // 按条件 menu && (event.key === "Tab" || (event.key === "Enter" && !event.shiftKey)) 选择处理路径；不满足时继续后续分支。
  // 按条件 (menu || fileSuggestPending) && event.key === "Escape" 选择处理路径；不满足时继续后续分支。
  // 按条件 (event.key === "ArrowUp" || event.key === "ArrowDown") && !event.shiftKey && !event 选择处理路径；不满足时继续后续分支。
  // 按条件 event.key === "Enter" && !event.shiftKey 选择处理路径；不满足时继续后续分支。
  // 按条件 event.key === "Enter" && event.shiftKey && input.selectionStart === input.selection 选择处理路径；不满足时继续后续分支。
  if (!menu && !fileSuggestPending && !event.shiftKey && !event.altKey && !event.metaKey && !event.ctrlKey
      && (event.key === "Tab" || event.key === "ArrowRight") && window.freehandSuggestions?.accept()) {
    // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
    event.preventDefault();
  } else if (!menu && !fileSuggestPending && event.key === "Escape" && !$("next-question").hidden) {
    // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
    event.preventDefault();
    // event.stopPropagation：阻止事件继续向外层冒泡，避免一次操作触发两套逻辑。
    event.stopPropagation();
    window.freehandSuggestions?.cancel();
  } else if (menu && (event.key === "ArrowDown" || event.key === "ArrowUp")) {
    // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
    event.preventDefault();
    // n：数量或长度；此处为 view.popupItems.length。
    const n = view.popupItems.length;
    // 更新 view.popupAt；采用 (view.popupAt + (event.key === "ArrowDown" ? 1 : n - 1)) % n。
    view.popupAt = (view.popupAt + (event.key === "ArrowDown" ? 1 : n - 1)) % n;
    // showPopup：调用显示Popup操作。
    showPopup(view.popupItems, view.popupPick);
  } else if (menu && (event.key === "Tab" || (event.key === "Enter" && !event.shiftKey))) {
    // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
    event.preventDefault();
    // view.popupPick：调用popup选择操作。
    view.popupPick(view.popupItems[view.popupAt]);
  } else if ((menu || fileSuggestPending) && event.key === "Escape") {
    // event.stopPropagation：阻止事件继续向外层冒泡，避免一次操作触发两套逻辑。
    event.stopPropagation();
    // hidePopup：调用隐藏Popup操作。
    hidePopup();
  } else if ((event.key === "ArrowUp" || event.key === "ArrowDown") && !event.shiftKey && !event.altKey
             && !event.metaKey && !event.ctrlKey && input.selectionStart === input.selectionEnd
             && backlogStep(event.key === "ArrowUp")) {
    // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
    event.preventDefault();
  } else if (event.key === "Enter" && !event.shiftKey) {
    // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
    event.preventDefault();
    // send：调用发送操作。
    send(event.metaKey || event.ctrlKey ? "queue" : "steer");
  } else if (event.key === "Enter" && event.shiftKey && input.selectionStart === input.selectionEnd) {
    // next：下一项；此处为 调用 continueList 的结果。
    const next = continueList(input.value, input.selectionStart);
    // 按条件 !next 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (!next) return;
    // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
    event.preventDefault();
    // Replacing the whole draft resets its scroll position. Edit just the marker, keeping native undo.
    // input.setSelectionRange：调用设置SelectionRange操作。
    input.setSelectionRange(next.start, next.end);
    // 按条件 !document.execCommand(next.text ? "insertText" : "delete", false, next.text) 选择处理路径；不满足时继续后续分支。
    if (!document.execCommand(next.text ? "insertText" : "delete", false, next.text)) {
      // input.setRangeText：调用设置Range文本操作。
      input.setRangeText(next.text, next.start, next.end, "end");
      // grow：调用grow操作。
      grow();
    }
    // revealLastLine：调用reveal上次行操作。
    revealLastLine();
  }
});
// input.addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
input.addEventListener("paste", (event) => {
  // files：文件集合；此处为 有序数组。
  const files = [...(event.clipboardData?.files || [])];
  // 按条件 files.length 选择处理路径；不满足时继续后续分支。
  // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
  // attach：调用挂接操作。
  if (files.length) { event.preventDefault(); attach(files); }
});
// input.addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。
input.addEventListener("blur", () => setTimeout(hidePopup, 150));
// $("attach").addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。
$("attach").addEventListener("click", () => $("file").click());
// $("file").addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
// attach：调用挂接操作。
// 更新 event.target.value；采用 文本 ""。
$("file").addEventListener("change", (event) => { attach([...event.target.files]); event.target.value = ""; });
// Files dropped anywhere on the window attach to the message (the input lights up while they are over it).
// carriesFiles：carries文件；此处为 可重复调用的函数，函数体在调用时才执行。
// carries文件：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
const carriesFiles = (event) => [...(event.dataTransfer?.types || [])].includes("Files");
// dragDepth：dragDepth；此处为 0。
let dragDepth = 0;
// document.addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
document.addEventListener("dragenter", (event) => {
  // 按条件 !carriesFiles(event) 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!carriesFiles(event)) return;
  // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
  event.preventDefault();
  // 更新 dragDepth；采用 1。
  dragDepth += 1;
  // $("composer").classList.add：把成员加入去重集合。
  $("composer").classList.add("drop");
});
// document.addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
// 按条件 carriesFiles(event) 选择处理路径；不满足时继续后续分支。
// event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
document.addEventListener("dragover", (event) => { if (carriesFiles(event)) event.preventDefault(); });
// document.addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
document.addEventListener("dragleave", (event) => {
  // 按条件 !carriesFiles(event) 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!carriesFiles(event)) return;
  // 更新 dragDepth；采用 调用 Math.max 的结果。
  dragDepth = Math.max(dragDepth - 1, 0);
  // 按条件 !dragDepth 选择处理路径；不满足时继续后续分支。
  // $("composer").classList.remove：调用移除操作。
  if (!dragDepth) $("composer").classList.remove("drop");
});
// document.addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
document.addEventListener("drop", (event) => {
  // 按条件 !carriesFiles(event) 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!carriesFiles(event)) return;
  // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
  event.preventDefault();                             // never let the window navigate to the file
  // 更新 dragDepth；采用 0。
  dragDepth = 0;
  // $("composer").classList.remove：调用移除操作。
  $("composer").classList.remove("drop");
  // attach：调用挂接操作。
  attach([...event.dataTransfer.files], event.shiftKey);    // with Shift, in the desktop app: their paths
  // input.focus：把键盘焦点移到目标控件。
  input.focus();
});
// stop：停止；此处为 可重复调用的函数，函数体在调用时才执行。
// 停止：在调用或事件触发时处理下方逻辑。
const stop = () => {
  // 按条件 !view.state || !view.state.busy || view.state.stopping 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!view.state || !view.state.busy || view.state.stopping) return;
  // load：加载；此处为 sessionLoad。
  const load = sessionLoad;
  // setStopping：调用设置Stopping操作。
  setStopping(true);
  // api(at("interrupt"), {}).catch：调用catch操作。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：err＝错误信息。
  api(at("interrupt"), {}).catch((err) => {
    // 按条件 load !== sessionLoad 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (load !== sessionLoad) return;
    // setStopping：调用设置Stopping操作。
    setStopping(false);
    // notice：调用notice操作。
    notice(err.message);
  });
};
// $("send").addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
$("send").addEventListener("click", (event) => {
  // 按条件 !$("send").classList.contains("stop") 选择处理路径；不满足时继续后续分支。
  // setTimeout：调用设置超时操作。
  // 回调：在调用或事件触发时处理下方逻辑。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!$("send").classList.contains("stop")) { setTimeout(() => input.focus()); return; }   // the form sends
  // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
  event.preventDefault();
  // the second click of a double click, or one just after sending, would stop the turn it has just started
  // 按条件 event.detail > 1 || Date.now() - view.sentAt < 700 选择处理路径；不满足时继续后续分支。
  // input.focus：把键盘焦点移到目标控件。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (event.detail > 1 || Date.now() - view.sentAt < 700) { input.focus(); return; }
  // stop：调用停止操作。
  stop();
  // input.focus：把键盘焦点移到目标控件。
  input.focus();
});
// $("new").addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。
// drawSideButtons：调用绘制SideButtons操作。
// clearSession：调用清空会话操作。
$("new").addEventListener("click", () => {
  // $("app").classList.remove：调用移除操作。
  $("app").classList.remove("nav"); drawSideButtons(); clearSession();
});

// The sidebar: in its column on a wide window (⌘B or its button hides it, and the choice is kept), else over the
// page, opened from the header and closed by a tap beside it. On a window too narrow for three columns the drawer
// takes the sidebar's place while it is open.
// app：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 $ 的结果。
const app = $("app");
// over the page: on a phone, and beside the drawer on a window too narrow for three columns
// sideOver：sideOver；此处为 可重复调用的函数，函数体在调用时才执行。
// sideOver：在调用或事件触发时处理下方逻辑。
const sideOver = () => innerWidth <= 1000 || (app.classList.contains("drawer") && innerWidth <= 1320);
// toggleSide：在调用或事件触发时处理下方逻辑。
function toggleSide() {
  // 按条件 sideOver() 选择处理路径；不满足时继续后续分支。
  // app.classList.toggle：调用toggle操作。
  if (sideOver()) app.classList.toggle("nav");
  else {
    // hide：隐藏；此处为 !app.classList.contains("noside")。
    const hide = !app.classList.contains("noside");
    // app.classList.toggle：调用toggle操作。
    app.classList.toggle("noside", hide);
    // keep：调用保留操作。
    keep("noside", hide);
    // $("side").classList.toggle：调用toggle操作。
    $("side").classList.toggle("entering", !hide);
    // 按条件 !hide 选择处理路径；不满足时继续后续分支。
    // setTimeout：调用设置超时操作。
    // 回调：在调用或事件触发时处理下方逻辑。
    if (!hide) setTimeout(() => $("side").classList.remove("entering"), 320);
  }
  // drawSideButtons：调用绘制SideButtons操作。
  drawSideButtons();
  // 按条件 sideOver() && app.classList.contains("nav") 选择处理路径；不满足时继续后续分支。
  // $("quick").focus：把键盘焦点移到目标控件。
  if (sideOver() && app.classList.contains("nav")) $("quick").focus();
}
// 绘制SideButtons：在调用或事件触发时处理下方逻辑。
function drawSideButtons() {
  // docked：docked；此处为 !sideOver()。
  const docked = !sideOver();
  // hidden：隐藏；此处为 docked && app.classList.contains("noside")。
  const hidden = docked && app.classList.contains("noside");
  // overlay：overlay；此处为 !docked && app.classList.contains("nav")。
  const overlay = !docked && app.classList.contains("nav");
  // sideHidden：side隐藏；此处为 按 docked 选择候选值。
  const sideHidden = docked ? hidden : !overlay;
  // focusWasInside：focusWasInside；此处为 调用 $("side").contains 的结果。
  const focusWasInside = $("side").contains(document.activeElement);
  // 更新 $("side").inert；采用 sideHidden。
  $("side").inert = sideHidden;
  // $("side").setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  $("side").setAttribute("aria-hidden", String(sideHidden));
  // 更新 document.querySelector("main").inert；采用 overlay。
  document.querySelector("main").inert = overlay;
  // 更新 $("drawer").inert；采用 overlay。
  $("drawer").inert = overlay;
  // 按条件 sideHidden && focusWasInside && !dialog.open 选择处理路径；不满足时继续后续分支。
  // $("menu").focus：把键盘焦点移到目标控件。
  if (sideHidden && focusWasInside && !dialog.open) $("menu").focus();
  // 更新 $("hide-side").title；采用 按 docked 选择候选值。
  $("hide-side").title = docked ? `Hide the sidebar (${MOD}B)` : "Close the sidebar";
  // 更新 $("menu").title；采用 按 hidden 选择候选值。
  $("menu").title = hidden ? `Show the sidebar (${MOD}B)` : "Sessions";
  // $("menu").setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  $("menu").setAttribute("aria-label", hidden ? "Show the sidebar" : "Sessions");
  // $("menu").setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  $("menu").setAttribute("aria-expanded", String(docked ? !hidden : app.classList.contains("nav")));
}
// 按条件 recall("noside", false) 选择处理路径；不满足时继续后续分支。
// app.classList.add：把成员加入去重集合。
if (recall("noside", false)) app.classList.add("noside");
// drawSideButtons：调用绘制SideButtons操作。
drawSideButtons();
// addEventListener：注册事件处理器，事件发生时才运行回调。
addEventListener("resize", drawSideButtons);
// $("menu").addEventListener：注册事件处理器，事件发生时才运行回调。
$("menu").addEventListener("click", toggleSide);
// $("hide-side").addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。
$("hide-side").addEventListener("click", () => {
  // 按条件 sideOver() 选择处理路径；不满足时继续后续分支。
  // app.classList.remove：调用移除操作。
  // drawSideButtons：调用绘制SideButtons操作。
  // toggleSide：调用toggleSide操作。
  if (sideOver()) { app.classList.remove("nav"); drawSideButtons(); } else toggleSide();
});
// $("scrim").addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。
$("scrim").addEventListener("click", () => {
  // 按条件 app.classList.contains("nav") 选择处理路径；不满足时继续后续分支。
  // app.classList.remove：调用移除操作。
  // drawSideButtons：调用绘制SideButtons操作。
  // closeDrawer：调用关闭Drawer操作。
  if (app.classList.contains("nav")) { app.classList.remove("nav"); drawSideButtons(); } else closeDrawer();
});
// $("settings").addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。
$("settings").addEventListener("click", () => openSettings());
// $("service").addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。
$("service").addEventListener("click", () => openSettings("usage"));
// 逐项遍历 ["mouseenter", "focus"]；读取成员值。
// kind：条目或事件类型；此处为 undefined（没有显式提供值）。
for (const kind of ["mouseenter", "focus"]) {
  // $("service").addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。
  $("service").addEventListener(kind, () => drawService(serviceLimits.name || "", true));
}
// $("model").addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。
$("model").addEventListener("click", () => pickModelAndEffort());
// $("drawer-close").addEventListener：注册事件处理器，事件发生时才运行回调。
$("drawer-close").addEventListener("click", closeDrawer);
// $("latest").addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。
$("latest").addEventListener("click", () => {
  // 按条件 matchMedia("(prefers-reduced-motion: reduce)").matches 选择处理路径；不满足时继续后续分支。
  // toBottom：调用转为Bottom操作。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) { toBottom(); return; }
  // 更新 view.stuck；采用 true。
  view.stuck = true;                                  // what streams in meanwhile keeps to the bottom
  // 更新 view.unseenContent；采用 false。
  view.unseenContent = false;
  // 更新 lastScrollTop；采用 log.scrollTop。
  lastScrollTop = log.scrollTop;
  // log.scrollTo：调用scroll转为操作。
  log.scrollTo({ top: log.scrollHeight, behavior: "smooth" });
});
// find：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 $ 的结果。
const find = $("find");
// 检索：在调用或事件触发时处理下方逻辑。 参数：on＝响应。
function search(on) {
  // 更新 find.parentNode.hidden；采用 !on。
  find.parentNode.hidden = !on;
  // 按条件 on 选择处理路径；不满足时继续后续分支。
  // $("app").classList.add：把成员加入去重集合。
  // drawSideButtons：调用绘制SideButtons操作。
  // find.focus：把键盘焦点移到目标控件。
  // find.select：调用选择操作。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (on) { $("app").classList.add("nav"); drawSideButtons(); find.focus(); find.select(); return; }
  // 更新 find.value；采用 view.filter = ""。
  find.value = view.filter = "";
  // drawSessions：调用绘制会话操作。
  drawSessions();
}
// filterSessions：筛选会话；此处为 可重复调用的函数，函数体在调用时才执行。
// 筛选会话：在调用或事件触发时处理下方逻辑。
const filterSessions = () => search(true);
// $("quick").replaceChildren：替换容器内容，避免旧节点残留。
$("quick").replaceChildren(icon("search"), el("span", "", "Search"), el("kbd", "", `${MOD}K`));
// 更新 $("quick").title；采用 按变量插值得到的文本。
$("quick").title = `Sessions, projects and actions (${MOD}K)`;
// $("quick").addEventListener：注册事件处理器，事件发生时才运行回调。
$("quick").addEventListener("click", commandPalette);
// searchTimer：检索Timer；此处为 0。
let searchTimer = 0;
// find.addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。
find.addEventListener("input", () => {
  // 更新 view.filter；采用 find.value。
  view.filter = find.value;
  // drawSessions：调用绘制会话操作。
  drawSessions();
  // clearTimeout：撤销旧定时任务，避免过期回调再执行。
  clearTimeout(searchTimer);
  // q：当前查询或队列；此处为 调用 find.value.trim().toLowerCase 的结果。
  const q = find.value.trim().toLowerCase();
  // 按条件 !q 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!q) return;
  // 更新 searchTimer；采用 调用 setTimeout 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。
  searchTimer = setTimeout(async () => {
    // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
    try {
      // hits：命中项；此处为 等待 api(withCwd(`/api/search?q=${encodeURIComponent(q)}`)) 完成后的结果。 projects：项目；此处为 等待 api(with
      // Cwd(`/api/search?q=${encodeURIComponent(q)}`)) 完成后的结果。
      const { hits, projects } = await api(withCwd(`/api/search?q=${encodeURIComponent(q)}`));
      // 按条件 view.filter.trim().toLowerCase() !== q 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (view.filter.trim().toLowerCase() !== q) return;      // typed on meanwhile
      // 更新 view.found；采用 按字段组织的对象。
      view.found = { q, hits, projects: projects || [] };
      // drawSessions：调用绘制会话操作。
      drawSessions();
    } catch { /* the names already shown stay */ }
  }, 250);
});
// find.addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
find.addEventListener("keydown", (event) => {
  // 按条件 event.key === "Escape" 选择处理路径；不满足时继续后续分支。
  // event.stopPropagation：阻止事件继续向外层冒泡，避免一次操作触发两套逻辑。
  // search：调用检索操作。
  // $("input").focus：把键盘焦点移到目标控件。
  if (event.key === "Escape") { event.stopPropagation(); search(false); $("input").focus(); }
  // 按条件 event.key === "Enter" 选择处理路径；不满足时继续后续分支。
  // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
  if (event.key === "Enter") { event.preventDefault(); $("sessions").querySelector(".row")?.click(); }
  // 按条件 event.key === "ArrowDown" 选择处理路径；不满足时继续后续分支。
  // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
  if (event.key === "ArrowDown") { event.preventDefault(); $("sessions").querySelector(".row")?.focus(); }
});
// find.addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。
// 按条件 !find.value 选择处理路径；不满足时继续后续分支。
// search：调用检索操作。
find.addEventListener("blur", () => { if (!find.value) search(false); });
// 逐项遍历 [log, $("drawer-body")]；读取成员值。
// node：当前 DOM 节点；此处为 undefined（没有显式提供值）。
for (const node of [log, $("drawer-body")]) {
  // node.addEventListener：注册事件处理器，事件发生时才运行回调。
  node.addEventListener("click", fileClick);
  // node.addEventListener：注册事件处理器，事件发生时才运行回调。
  node.addEventListener("contextmenu", fileClick);
}
// log.addEventListener：注册事件处理器，事件发生时才运行回调。
log.addEventListener("scroll", followScroll);
// initPanelResize：调用initPanelResize操作。
initPanelResize();
// conversationTimeline：调用conversationTimeline操作。
// 回调：在调用或事件触发时处理下方逻辑。
// 更新 view.stuck；采用 false。
// syncLatest：调用syncLatest操作。
conversationTimeline(log, () => { view.stuck = false; syncLatest(); }, loadThrough);
// 逐项遍历 [log, $("drawer-body")]；读取成员值。
// node.addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
for (const node of [log, $("drawer-body")]) node.addEventListener("click", (event) => {
  // button：button；此处为 调用 event.target.closest 的结果。
  const button = event.target.closest("[data-copy], [data-wrap]");
  // 按条件 !button 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!button) return;
  // block：当前内容块；此处为 调用 button.closest 的结果。
  const block = button.closest(".code");
  // 按条件 button.hasAttribute("data-copy") 选择处理路径；不满足时继续后续分支。
  // copy：调用复制操作。
  if (button.hasAttribute("data-copy")) copy(block.querySelector("code").textContent, "code copied", button);
  else {
    // reading：reading；此处为 调用 readingPosition 的结果。
    const reading = readingPosition();
    // wrapped：wrapped；此处为 调用 block.classList.toggle 的结果。
    const wrapped = block.classList.toggle("wrap");
    // button.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    button.setAttribute("aria-pressed", String(wrapped));
    // 更新 button.title；采用 按 wrapped 选择候选值。
    button.title = wrapped ? "Unwrap lines" : "Wrap lines";
    // button.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    button.setAttribute("aria-label", button.title);
    // restoreReading：调用恢复Reading操作。
    restoreReading(reading);
  }
});
// $("more").addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。
$("more").addEventListener("click", () => {
  // 按条件 !view.session || !view.state 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!view.session || !view.state) return;
  // st：当前状态；此处为 view.state。
  const st = view.state;
  // used：已消耗的额度；此处为 按 st.context_window 选择候选值。
  const used = st.context_window ? `${tokens(st.context_tokens)} of ${tokens(st.context_window)} tokens in context`
    : "";
  // popMenu：调用popMenu操作。
  popMenu($("more"), sessionMenu(view.session, st.title, st, $("more"), [
    ...(used || st.cost ? [[used, st.cost].filter(Boolean).join(" · ")] : []),
    // 回调：在调用或事件触发时处理下方逻辑。
    ["Undo those changes", () => undo()],
    // 回调：在调用或事件触发时处理下方逻辑。
    ["Go back to an earlier message", () => pickRewind()],
    // 回调：在调用或事件触发时处理下方逻辑。
    ["Look inside the model's context", () => showContext()],
    // 回调：在调用或事件触发时处理下方逻辑。
    ["Copy the last reply", () => copyLast()],
    "-",
    // 回调：在调用或事件触发时处理下方逻辑。
    ["Copy working directory", () => copy(view.state.cwd, "working directory copied")],
    "-",
  ]));
});

// The title is renamed in place: a click, or Enter on it, or F2 anywhere.
// $("title").addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
$("title").addEventListener("keydown", (event) => {
  // 按条件 event.key === "Enter" && !$("title").isContentEditable && !composing(event) 选择处理路径；不满足时继续后续分支。
  if (event.key === "Enter" && !$("title").isContentEditable && !composing(event)) {
    // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
    event.preventDefault();
    // $("title").click：调用click操作。
    $("title").click();
  }
});
// $("title").addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。
$("title").addEventListener("click", () => {
  // title：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 $ 的结果。
  const title = $("title");
  // 按条件 !view.session || title.isContentEditable 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!view.session || title.isContentEditable) return;
  // 更新 title.contentEditable；采用 文本 "true"。
  title.contentEditable = "true";
  // title.focus：把键盘焦点移到目标控件。
  title.focus();
  // document.getSelection().selectAllChildren：调用选择全部Children操作。
  document.getSelection().selectAllChildren(title);
  // finish：收尾；此处为 调用 guard 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：save＝保存。
  const finish = guard(async (save) => {
    // 更新 title.contentEditable；采用 文本 "false"。
    title.contentEditable = "false";
    // title.removeEventListener：移除事件处理器，避免重复响应或资源泄漏。
    title.removeEventListener("keydown", keys);
    // cur：cur；此处为 view.state?.title || ""。
    const cur = view.state?.title || "";
    // name：当前名称；此处为 调用 title.textContent.trim 的结果。
    const name = title.textContent.trim();
    // 按条件 !save || !view.session || !name || name === cur 选择处理路径；不满足时继续后续分支。
    // 更新 title.textContent；采用 cur || "New conversation"。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (!save || !view.session || !name || name === cur) { title.textContent = cur || "New conversation"; return; }
    // setState：调用设置状态操作。
    setState((await api(at("title"), { title: name })).state);
    // loadOverview：调用加载Overview操作。
    loadOverview();
  });
  // keys：键集合；此处为 可重复调用的函数，函数体在调用时才执行。
  // 键：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
  const keys = (event) => {
    // 按条件 composing(event) 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (composing(event)) return;
    // 按条件 event.key === "Enter" 选择处理路径；不满足时继续后续分支。
    // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
    // title.blur：调用blur操作。
    if (event.key === "Enter") { event.preventDefault(); title.blur(); }
    // 按条件 event.key === "Escape" 选择处理路径；不满足时继续后续分支。
    if (event.key === "Escape") {                     // the rename is cancelled; the model is not stopped
      // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
      event.preventDefault();
      // event.stopPropagation：阻止事件继续向外层冒泡，避免一次操作触发两套逻辑。
      event.stopPropagation();
      // 更新 title.textContent；采用 view.state?.title || ""。
      title.textContent = view.state?.title || "";
      // title.blur：调用blur操作。
      title.blur();
      // input.focus：把键盘焦点移到目标控件。
      input.focus();
    }
  };
  // title.addEventListener：注册事件处理器，事件发生时才运行回调。
  title.addEventListener("keydown", keys);
  // title.addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。
  title.addEventListener("blur", () => finish(true), { once: true });
});

// A project chosen takes a moment to load (its sessions, its state). A message sent meanwhile waits for it and goes
// there (ensureSession), and the conversation it opens is left open; what is typed meanwhile stays in the input.
// Before, the message went to the project before, and the page went back to the new one's start, empty.
// folderLoad：folder加载；此处为 0。
let folderLoad = 0;
// openFolder：打开Folder；此处为 调用 guard 的结果。
// 回调：在调用或事件触发时处理下方逻辑。 参数：folder＝项目目录。
const openFolder = guard(async (folder) => {
  // load：加载；此处为 ++folderLoad。
  const load = ++folderLoad;
  // clearSession：调用清空会话操作。
  clearSession();
  // shown：最终展示内容；此处为 input.value。
  const shown = input.value;
  // loading：正在加载的请求或加载标记；此处为 view.opening = loadOverview(folder)。
  const loading = view.opening = loadOverview(folder);
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  // 按条件 view.opening === loading 选择处理路径；不满足时继续后续分支。
  // 更新 view.opening；采用 null。
  try { await loading; } finally { if (view.opening === loading) view.opening = null; }
  // 按条件 load !== folderLoad 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (load !== folderLoad) return;                    // another project was chosen since
  // 按条件 desktop && desktop.rememberFolder 选择处理路径；不满足时继续后续分支。
  // desktop.rememberFolder：调用记录Folder操作。
  if (desktop && desktop.rememberFolder) desktop.rememberFolder(view.cwd);   // where the app starts next time
  // 按条件 view.session || view.sending 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (view.session || view.sending) return;           // a message sent meanwhile: its conversation is the page
  // typed：typed；此处为 按 input.value !== shown 选择候选值。
  const typed = input.value !== shown ? input.value : null;
  // clearSession：调用清空会话操作。
  clearSession(true);                                 // again: the welcome names the folder, its draft back
  // 按条件 typed !== null 选择处理路径；不满足时继续后续分支。
  // setInput：调用设置输入操作。
  if (typed !== null) setInput(typed);
});
// newConversation：新建Conversation；此处为 可重复调用的函数，函数体在调用时才执行。
// 新建Conversation：在调用或事件触发时处理下方逻辑。
const newConversation = () => {
  // $("app").classList.remove：调用移除操作。
  $("app").classList.remove("nav");
  // drawSideButtons：调用绘制SideButtons操作。
  drawSideButtons();
  // 返回 调用 openFolder 的结果，本次函数调用到此结束。
  return openFolder(null);
};
// addProject：加入项目；此处为 调用 guard 的结果。
// 回调：在调用或事件触发时处理下方逻辑。 参数：folder＝项目目录。
const addProject = guard(async (folder) => {
  // picked：picked；此处为 folder || (desktop ? await desktop.pickFolder() : await askText("Add a project", "A。
  const picked = folder || (desktop ? await desktop.pickFolder()
    : await askText("Add a project", "A folder on this machine to work in, as a path.", view.cwd || "",
                    { action: "Add" }));
  // 按条件 !picked 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!picked) return;
  await openFolder((await api("/api/projects", { path: picked })).path);
});
// removeProject：移除项目；此处为 调用 guard 的结果。
// 回调：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
const removeProject = guard(async (p) => {
  await api("/api/projects", { path: p.path, remove: true });
  // next：下一项；此处为 调用 sessionGroups(view.overview).find 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：other＝另一个。
  const next = sessionGroups(view.overview).find((other) => other.path !== p.path && !other.missing);
  // 按条件 p.path !== view.cwd 选择处理路径；不满足时继续后续分支。
  // 按条件 next 选择处理路径；不满足时继续后续分支。
  // toast：调用toast操作。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (p.path !== view.cwd) await loadOverview();
  else if (next) await openFolder(next.path);
  else { toast("this is the folder Freehand was opened in: it stays"); return; }
  // toast：调用toast操作。
  toast("removed from the sidebar; its sessions are kept");
});
// $("add-project").addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。
$("add-project").addEventListener("click", () => addProject());
// $("new-conversation").addEventListener：注册事件处理器，事件发生时才运行回调。
$("new-conversation").addEventListener("click", newConversation);

// Typing with nothing to type into (after clicking the conversation, say) writes in the message input, as chat apps
// do. Not over a control that takes keys of its own, nor in a dialog.
// takesKeys：takes键；此处为 可重复调用的函数，函数体在调用时才执行。
// takes键：在调用或事件触发时处理下方逻辑。 参数：node＝当前 DOM 节点。
const takesKeys = (node) => node && (node.isContentEditable || ["INPUT", "TEXTAREA", "SELECT", "BUTTON", "A",
                                                                  "SUMMARY"].includes(node.tagName));
// document.addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
document.addEventListener("keydown", (event) => {
  // 按条件 event.defaultPrevented 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (event.defaultPrevented) return;
  // mod：mod；此处为 event.metaKey || event.ctrlKey。
  const mod = event.metaKey || event.ctrlKey;
  // active：活跃；此处为 document.activeElement。
  const active = document.activeElement;
  // a button clicked a moment ago (send, copy) takes Space and Enter, not the letters of the next message
  // pressable：pressable；此处为 active && (["BUTTON", "A", "SUMMARY"].includes(active.tagName) || active.getAttribu。
  const pressable = active && (["BUTTON", "A", "SUMMARY"].includes(active.tagName)
                               || active.getAttribute("role") === "button");
  // typing：typing；此处为 按 pressable 选择候选值。
  const typing = pressable ? event.key !== " " : !takesKeys(active);
  // 按条件 !mod && !event.altKey && !dialog.open && !active?.closest(".pop") && typing && (eve 选择处理路径；不满足时继续后续分支。
  if (!mod && !event.altKey && !dialog.open && !active?.closest(".pop") && typing
      && (event.key.length === 1 || event.keyCode === 229)) {
    // input.focus：把键盘焦点移到目标控件。
    input.focus();                                    // the key itself then lands in the input
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    return;
  }
  // 按条件 composing(event) 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (composing(event)) return;                       // Esc that ends a composition (pinyin, kana) stops nothing
  // 按条件 event.key === "Escape" && !dialog.open 选择处理路径；不满足时继续后续分支。
  // 按条件 dialog.open 选择处理路径；不满足时继续后续分支。
  // 按条件 mod && ((event.key.toLowerCase() === "n" && !event.shiftKey) || (event.key.toLowerC 选择处理路径；不满足时继续后续分支。
  // 按条件 mod && event.key.toLowerCase() === "k" 选择处理路径；不满足时继续后续分支。
  // 按条件 mod && event.key === "," 选择处理路径；不满足时继续后续分支。
  // 按条件 mod && event.key.toLowerCase() === "b" && !event.shiftKey && !event.altKey 选择处理路径；不满足时继续后续分支。
  // 按条件 mod && (event.key === "/" || event.code === "Slash") 选择处理路径；不满足时继续后续分支。
  // 按条件 event.key === "F2" && view.session && !$("title").isContentEditable 选择处理路径；不满足时继续后续分支。
  if (event.key === "Escape" && !dialog.open) {
    // 按条件 document.querySelector(".pop") 选择处理路径；不满足时继续后续分支。
    // leaveMenu：调用leaveMenu操作。
    // 按条件 !$("findbar").hidden 选择处理路径；不满足时继续后续分支。
    // closeFind：调用关闭查找操作。
    // 按条件 app.classList.contains("nav") && sideOver() 选择处理路径；不满足时继续后续分支。
    // app.classList.remove：调用移除操作。
    // drawSideButtons：调用绘制SideButtons操作。
    // 按条件 view.drawer 选择处理路径；不满足时继续后续分支。
    // closeDrawer：调用关闭Drawer操作。
    // 按条件 view.shelling 选择处理路径；不满足时继续后续分支。
    // api(at("interrupt"), {}).catch：调用catch操作。
    // 回调：在调用或事件触发时处理下方逻辑。
    // 按条件 view.state && view.state.busy 选择处理路径；不满足时继续后续分支。
    // stop：调用停止操作。
    if (document.querySelector(".pop")) leaveMenu();
    else if (!$("findbar").hidden) closeFind();
    else if (app.classList.contains("nav") && sideOver()) { app.classList.remove("nav"); drawSideButtons(); }
    else if (view.drawer) closeDrawer();
    else if (view.shelling) api(at("interrupt"), {}).catch(() => {});
    else if (view.state && view.state.busy) stop();
  } else if (dialog.open) {
    // ⌘N or ⌘K behind Settings changed the page under it
  } else if (mod && ((event.key.toLowerCase() === "n" && !event.shiftKey)
                     || (event.key.toLowerCase() === "o" && event.shiftKey))) {   // ⇧⌘O, as ChatGPT: browsers keep ⌘N
    // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
    event.preventDefault();
    // clearSession：调用清空会话操作。
    clearSession();
  } else if (mod && event.key.toLowerCase() === "k") {
    // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
    event.preventDefault();
    // commandPalette：调用命令调色板操作。
    commandPalette();
  } else if (mod && event.key === ",") {
    // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
    event.preventDefault();
    // openSettings：调用打开设置操作。
    openSettings();
  } else if (mod && event.key.toLowerCase() === "b" && !event.shiftKey && !event.altKey) {
    // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
    event.preventDefault();
    // toggleSide：调用toggleSide操作。
    toggleSide();
  } else if (mod && (event.key === "/" || event.code === "Slash")) {
    // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
    event.preventDefault();
    // help：调用help操作。
    help();
  } else if (event.key === "F2" && view.session && !$("title").isContentEditable) {
    // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
    event.preventDefault();
    // $("title").click：调用click操作。
    $("title").click();
  }
});

// ---- find in the conversation -------------------------------------------------------------------------------------
// The desktop app has no find of its own; the browser's does not open folded work. Matches are marked with the CSS
// highlight API, so the page itself is not changed, and a match in folded work opens its fold.
// finder：finder；此处为 按字段组织的对象。
const finder = { ranges: [], at: -1 };
// 查找匹配集合：在调用或事件触发时处理下方逻辑。
async function findMatches() {
  // q：当前查询或队列；此处为 调用 $("findtext").value.toLowerCase 的结果。
  const q = $("findtext").value.toLowerCase();
  // 更新 finder.ranges；采用 空数组。
  finder.ranges = [];
  // 按条件 q && log.querySelector(".earlier") 选择处理路径；不满足时继续后续分支。
  if (q && log.querySelector(".earlier")) {
    // 更新 $("findcount").textContent；采用 文本 "Loading…"。
    $("findcount").textContent = "Loading…";
    // wanted：期望值；此处为 可重复调用的函数，函数体在调用时才执行。
    // 期望值：在调用或事件触发时处理下方逻辑。
    const wanted = () => !$("findbar").hidden && $("findtext").value.toLowerCase() === q;
    // 按条件 !await loadThrough(0, wanted) 选择处理路径；不满足时继续后续分支。
    if (!await loadThrough(0, wanted)) {
      // 按条件 wanted() 选择处理路径；不满足时继续后续分支。
      // 更新 $("findcount").textContent；采用 文本 ""。
      if (wanted()) $("findcount").textContent = "";
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      return;
    }
  }
  // 按条件 q 选择处理路径；不满足时继续后续分支。
  if (q) {
    // walk：walk；此处为 调用 document.createTreeWalker 的结果。
    const walk = document.createTreeWalker(log, NodeFilter.SHOW_TEXT);
    // 按初始化、条件、递增顺序循环：node；逐次推进到边界。
    // node：当前 DOM 节点；此处为 调用 walk.nextNode 的结果。
    for (let node = walk.nextNode(); node; node = walk.nextNode()) {
      // text：当前文本；此处为 调用 node.data.toLowerCase 的结果。
      const text = node.data.toLowerCase();
      // 按初始化、条件、递增顺序循环：i >= 0；逐次推进到边界。
      // i：当前遍历位置；此处为 调用 text.indexOf 的结果。
      for (let i = text.indexOf(q); i >= 0; i = text.indexOf(q, i + q.length)) {
        // range：range；此处为 创建 Range 实例。
        const range = new Range();
        // range.setStart：调用设置开始操作。
        range.setStart(node, i);
        // range.setEnd：调用设置结束操作。
        range.setEnd(node, i + q.length);
        // finder.ranges.push：按顺序保存新项。
        finder.ranges.push(range);
      }
    }
  }
  // 更新 finder.at；采用 按 finder.ranges.length 选择候选值。
  finder.at = finder.ranges.length ? Math.min(Math.max(finder.at, 0), finder.ranges.length - 1) : -1;
  // showMatch：调用显示匹配操作。
  showMatch();
}
// 显示匹配：在调用或事件触发时处理下方逻辑。
function showMatch() {
  // marks：容纳时间线标记的节点；此处为 window.CSS && CSS.highlights。
  const marks = window.CSS && CSS.highlights;
  // here：当前位置；此处为 finder.ranges[finder.at]。
  const here = finder.ranges[finder.at];
  // 按条件 marks 选择处理路径；不满足时继续后续分支。
  if (marks) {
    // marks.set：更新映射或指定状态。
    marks.set("find", new Highlight(...finder.ranges));
    // 按条件 here 选择处理路径；不满足时继续后续分支。
    // marks.set：更新映射或指定状态。
    // marks.delete：移除失效条目。
    if (here) marks.set("find-here", new Highlight(here)); else marks.delete("find-here");
  }
  // 更新 $("findcount").textContent；采用 按 !$("findtext").value 选择候选值。
  $("findcount").textContent = !$("findtext").value ? "" : here ? `${finder.at + 1} of ${finder.ranges.length}`
    : "none";
  // 按条件 !here 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!here) return;
  // 按初始化、条件、递增顺序循环：n && n !== log；逐次推进到边界。
  // n：数量或长度；此处为 here.startContainer.parentElement。
  for (let n = here.startContainer.parentElement; n && n !== log; n = n.parentElement) {
    // 按条件 n.tagName === "DETAILS" && !n.open 选择处理路径；不满足时继续后续分支。
    // 更新 n.open；采用 true。
    if (n.tagName === "DETAILS" && !n.open) n.open = true;
  }
  // A match can sit deep inside command output, itself inside the bounded work panel. Centre the text, not
  // its containing <pre>, from the innermost scrollport out so it is visible through every clipping edge.
  // 按初始化、条件、递增顺序循环：n；逐次推进到边界。
  for (let n = here.startContainer.parentElement; n; n = n.parentElement) {
    // style：样式定义；此处为 调用 getComputedStyle 的结果。
    const style = getComputedStyle(n);
    // rect：rect；此处为 here.getClientRects()[0] || here.getBoundingClientRect()。
    const rect = here.getClientRects()[0] || here.getBoundingClientRect();
    // box：容器；此处为 调用 n.getBoundingClientRect 的结果。
    const box = n.getBoundingClientRect();
    // 按条件 /auto|scroll/.test(style.overflowY) && n.scrollHeight > n.clientHeight 选择处理路径；不满足时继续后续分支。
    if (/auto|scroll/.test(style.overflowY) && n.scrollHeight > n.clientHeight) {
      // 更新 n.scrollTop；采用 rect.top + rect.height / 2 - box.top - n.clientTop - n.clientHeight / 2。
      n.scrollTop += rect.top + rect.height / 2 - box.top - n.clientTop - n.clientHeight / 2;
    }
    // 按条件 /auto|scroll/.test(style.overflowX) && n.scrollWidth > n.clientWidth 选择处理路径；不满足时继续后续分支。
    if (/auto|scroll/.test(style.overflowX) && n.scrollWidth > n.clientWidth) {
      // 更新 n.scrollLeft；采用 rect.left + rect.width / 2 - box.left - n.clientLeft - n.clientWidth / 2。
      n.scrollLeft += rect.left + rect.width / 2 - box.left - n.clientLeft - n.clientWidth / 2;
    }
    // 按条件 n === log 选择处理路径；不满足时继续后续分支。
    // 结束当前循环或 switch 分支。
    if (n === log) break;
  }
  // 更新 view.stuck；采用 false。
  view.stuck = false;
  // syncLatest：调用syncLatest操作。
  syncLatest();
}
// 步长匹配：在调用或事件触发时处理下方逻辑。 参数：by＝依据。
function stepMatch(by) {
  // 按条件 !finder.ranges.length 选择处理路径；不满足时继续后续分支。
  // 返回 调用 findMatches 的结果，本次函数调用到此结束。
  if (!finder.ranges.length) return findMatches();
  // 更新 finder.at；采用 (finder.at + by + finder.ranges.length) % finder.ranges.length。
  finder.at = (finder.at + by + finder.ranges.length) % finder.ranges.length;
  // showMatch：调用显示匹配操作。
  showMatch();
}
// 打开查找：在调用或事件触发时处理下方逻辑。
function openFind() {
  // 更新 $("findbar").hidden；采用 false。
  $("findbar").hidden = false;
  // $("findtext").focus：把键盘焦点移到目标控件。
  $("findtext").focus();
  // $("findtext").select：调用选择操作。
  $("findtext").select();
  // findMatches：调用查找匹配集合操作。
  findMatches();
}
// 关闭查找：在调用或事件触发时处理下方逻辑。
function closeFind() {
  // 更新 $("findbar").hidden；采用 true。
  $("findbar").hidden = true;
  // 更新 finder.ranges；采用 空数组。
  finder.ranges = [];
  // 按条件 window.CSS && CSS.highlights 选择处理路径；不满足时继续后续分支。
  // CSS.highlights.delete：移除失效条目。
  if (window.CSS && CSS.highlights) { CSS.highlights.delete("find"); CSS.highlights.delete("find-here"); }
  // input.focus：把键盘焦点移到目标控件。
  input.focus();
}
// $("findtext").addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。
// 更新 finder.at；采用 0。
// findMatches：调用查找匹配集合操作。
$("findtext").addEventListener("input", () => { finder.at = 0; findMatches(); });
// $("findtext").addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
$("findtext").addEventListener("keydown", (event) => {
  // 按条件 event.key === "Enter" 选择处理路径；不满足时继续后续分支。
  // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
  // stepMatch：调用步长匹配操作。
  if (event.key === "Enter") { event.preventDefault(); stepMatch(event.shiftKey ? -1 : 1); }
  // 按条件 event.key === "Escape" 选择处理路径；不满足时继续后续分支。
  // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
  // event.stopPropagation：阻止事件继续向外层冒泡，避免一次操作触发两套逻辑。
  // closeFind：调用关闭查找操作。
  if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); closeFind(); }
});
// $("findprev").addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。
$("findprev").addEventListener("click", () => stepMatch(-1));
// $("findnext").addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。
$("findnext").addEventListener("click", () => stepMatch(1));
// $("findclose").addEventListener：注册事件处理器，事件发生时才运行回调。
$("findclose").addEventListener("click", closeFind);
// document.addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
document.addEventListener("keydown", (event) => {
  // 按条件 event.defaultPrevented || dialog.open 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (event.defaultPrevented || dialog.open) return;
  // mod：mod；此处为 event.metaKey || event.ctrlKey。
  const mod = event.metaKey || event.ctrlKey;
  // 按条件 !mod || event.altKey 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (!mod || event.altKey) return;
  // key：查找键；此处为 调用 event.key.toLowerCase 的结果。
  const key = event.key.toLowerCase();
  // 按条件 key === "f" && !event.shiftKey && (desktop || !$("findbar").hidden || log.querySele 选择处理路径；不满足时继续后续分支。
  // 按条件 key === "g" && !$("findbar").hidden 选择处理路径；不满足时继续后续分支。
  // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
  // stepMatch：调用步长匹配操作。
  if (key === "f" && !event.shiftKey && (desktop || !$("findbar").hidden || log.querySelector(".earlier"))) {
    // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
    event.preventDefault();
    // openFind：调用打开查找操作。
    openFind();  // native browser search cannot see unloaded turns
  }
  else if (key === "g" && !$("findbar").hidden) { event.preventDefault(); stepMatch(event.shiftKey ? -1 : 1); }
});

// 按条件 desktop && desktop.onCommand 选择处理路径；不满足时继续后续分支。
if (desktop && desktop.onCommand) {                   // the application menu's items
  // desktop.onCommand：调用响应命令操作。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：name＝当前名称；value＝当前待处理的值。
  desktop.onCommand((name, value) => {
    // 按条件 dialog.open 选择处理路径；不满足时继续后续分支。
    if (dialog.open) {
      // 按条件 name === "settings" && dialog.classList.contains("settings") && !document.querySele 选择处理路径；不满足时继续后续分支。
      // dialog.focus：把键盘焦点移到目标控件。
      if (name === "settings" && dialog.classList.contains("settings")
          && !document.querySelector("dialog.stacked[open]")) dialog.focus();
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      return;
    }
    // 按条件 name === "new" 选择处理路径；不满足时继续后续分支。
    // clearSession：调用清空会话操作。
    // 按条件 name === "settings" 选择处理路径；不满足时继续后续分支。
    // openSettings：调用打开设置操作。
    // 按条件 name === "find" 选择处理路径；不满足时继续后续分支。
    // commandPalette：调用命令调色板操作。
    // 按条件 name === "findtext" 选择处理路径；不满足时继续后续分支。
    // openFind：调用打开查找操作。
    // 按条件 name === "findnext" || name === "findprev" 选择处理路径；不满足时继续后续分支。
    // 按条件 name === "folder" && value 选择处理路径；不满足时继续后续分支。
    // addProject：调用加入项目操作。
    // 按条件 name === "sidebar" 选择处理路径；不满足时继续后续分支。
    // toggleSide：调用toggleSide操作。
    // 按条件 name === "workbench" 选择处理路径；不满足时继续后续分支。
    // 按条件 name === "session" && value && value !== view.session 选择处理路径；不满足时继续后续分支。
    // guard(openSession)：调用辅助操作。
    if (name === "new") clearSession();
    else if (name === "settings") openSettings();
    else if (name === "find") commandPalette();
    else if (name === "findtext") openFind();
    else if (name === "findnext" || name === "findprev") {
      // 按条件 $("findbar").hidden 选择处理路径；不满足时继续后续分支。
      // openFind：调用打开查找操作。
      // stepMatch：调用步长匹配操作。
      if ($("findbar").hidden) openFind(); else stepMatch(name === "findnext" ? 1 : -1);
    }
    else if (name === "folder" && value) addProject(value);
    else if (name === "sidebar") toggleSide();
    else if (name === "workbench") window.freehandWorkbench?.open(value);
    else if (name === "session" && value && value !== view.session) guard(openSession)(value);   // its notification
  });
}

// Back to the page: the session open is seen now (the tab's mark goes), and what changed meanwhile is drawn.
// document.addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。
document.addEventListener("visibilitychange", () => {
  // 按条件 !document.hidden && view.overview 选择处理路径；不满足时继续后续分支。
  // drawSessions：调用绘制会话操作。
  if (!document.hidden && view.overview) drawSessions();
});

// A session's address pasted into a tab that has the page open, or Back and Forward, change the hash: that session
// opens. (The page's own pushState fires no hashchange.)
// missing：缺失项；此处为 可重复调用的函数，函数体在调用时才执行。
// 缺失项：在调用或事件触发时处理下方逻辑。
// clearSession：调用清空会话操作。
// notice：调用notice操作。
const missing = () => { clearSession(); notice("That session is not here: deleted, or from another machine."); };
// window.addEventListener：注册事件处理器，事件发生时才运行回调。
// 回调：在调用或事件触发时处理下方逻辑。
window.addEventListener("hashchange", () => {
  // id：id；此处为 调用 location.hash.slice 的结果。
  const id = location.hash.slice(1);
  // 按条件 id && id !== view.session 选择处理路径；不满足时继续后续分支。
  // openSession(id).catch：调用catch操作。
  // 按条件 !id && view.session 选择处理路径；不满足时继续后续分支。
  // clearSession：调用清空会话操作。
  if (id && id !== view.session) openSession(id).catch(missing);
  else if (!id && view.session) clearSession();
});

// 立即执行的初始化函数：建立独立作用域，避免临时变量污染全局。
(async function start() {
  // initialLoad：initial加载；此处为 sessionLoad。
  const initialLoad = sessionLoad;
  // wanted：期望值；此处为 location.hash.slice(1) || recall("freehand.lastSession", "")。
  const wanted = location.hash.slice(1) || recall("freehand.lastSession", "");             // read now: a first message sent meanwhile sets the hash too
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  // 捕获异常；err 保留本次失败原因。
  try {
    // the folder last looked at (a server kept in the background was started in some other one)
    // last：最后一项或上次状态；此处为 调用 () => { try { return localStorage.getItem("freehand.cwd"); } catch { return null; } 的结
    // 果。
    // 立即执行的初始化函数：建立独立作用域，避免临时变量污染全局。
    // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
    // 返回 调用 localStorage.getItem 的结果，本次函数调用到此结束。
    // 返回 null，本次函数调用到此结束。
    const last = (() => { try { return localStorage.getItem("freehand.cwd"); } catch { return null; } })();
    // saved：保存的状态或已匹配的候选记录；此处为 按 desktop?.lastFolder 选择候选值。
    const saved = desktop?.lastFolder ? await desktop.lastFolder() : desktop ? null : undefined;
    // folder：项目目录；此处为 按 last === "null" 选择候选值。
    const folder = last === "null" ? null : last || saved;
    // 回调：在调用或事件触发时处理下方逻辑。
    await loadOverview(folder).catch(() => loadOverview(desktop ? null : undefined));
    // 按条件 sessionLoad !== initialLoad || view.session 选择处理路径；不满足时继续后续分支。
    // 按条件 wanted 选择处理路径；不满足时继续后续分支。
    // clearSession：调用清空会话操作。
    if (sessionLoad !== initialLoad || view.session) {
      // Navigation may still be loading; startup must not cancel the person's selection.
    } else if (wanted) await openSession(wanted).catch(missing); else clearSession(true);
    // The overview makes the controls usable; a slow settings response must not reset them afterwards.
    // initialNotify：initial通知；此处为 (await api(withCwd("/api/settings")).catch(() => ({ values: {} }))).values.notif
    // y。
    // 回调：在调用或事件触发时处理下方逻辑。
    const initialNotify = (await api(withCwd("/api/settings")).catch(() => ({ values: {} }))).values.notify;
    // 按条件 view.notify === undefined 选择处理路径；不满足时继续后续分支。
    // 更新 view.notify；采用 initialNotify。
    if (view.notify === undefined) view.notify = initialNotify;
  } catch (err) {
    // notice：调用notice操作。
    notice(err.message);
  }
  // the sidebar follows sessions working elsewhere: often while any works, rarely otherwise
  // (and, while one works, in a tab out of sight too: its end is what a notification says)
  // last：最后一项或上次状态；此处为 调用 Date.now 的结果。
  let last = Date.now();
  // setInterval：调用设置Interval操作。
  // 回调：在调用或事件触发时处理下方逻辑。
  setInterval(() => {
    // working：working；此处为 调用 sessionGroups(view.overview).some 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：p＝当前路径或处理对象。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：s＝当前字符串或状态对象。
    const working = sessionGroups(view.overview).some((p) => p.sessions.some((s) => s.busy));
    // 按条件 document.hidden && !working 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (document.hidden && !working) return;
    // 按条件 !document.hidden && ($("sessions").contains(document.activeElement) || document.que 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (!document.hidden && ($("sessions").contains(document.activeElement) || document.querySelector(".pop"))) return;
    // 按条件 !working && Date.now() - last < 20000 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (!working && Date.now() - last < 20000) return;
    // 更新 last；采用 调用 Date.now 的结果。
    last = Date.now();
    // loadOverview().catch：调用catch操作。
    // 回调：在调用或事件触发时处理下方逻辑。
    loadOverview().catch(() => {});
  }, 3000);
})();
