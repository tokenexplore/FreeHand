// 中文导读｜浏览器偏好同步：把选定 localStorage 键同步到本机服务，支持桌面恢复和多标签页草稿。
// 主流程：包装 Storage 方法 → 收集待同步差量 → 防抖发送 → 按递增序号确认 → 失败时合并重试。
// 设计原因：请求可能乱序返回；seq 让旧失败不能复活过期草稿，按字典项合并减少不同会话之间的覆盖。
// Mirror browser preferences to the authenticated local service. A new HTTP port is not a new person.
// 立即执行的初始化函数：建立独立作用域，避免临时变量污染全局。
(() => {
  // nativeGet：浏览器原始 getItem 方法，避免包装后递归调用自身；此处为 Storage.prototype.getItem。 nativeSet：浏览器原始 setItem 方法，供同步包装继续使用本地存储
  // ；此处为 Storage.prototype.setItem。
  const nativeGet = Storage.prototype.getItem, nativeSet = Storage.prototype.setItem;
  // nativeRemove：浏览器原始 removeItem 方法；此处为 Storage.prototype.removeItem。
  const nativeRemove = Storage.prototype.removeItem;
  // known：已经掌握的映射或集合；此处为 可重复调用的函数，函数体在调用时才执行。
  // 已知：在调用或事件触发时处理下方逻辑。 参数：key＝查找键。
  const known = (key) => key.startsWith("freehand.") || ["folded", "next", "noside"].includes(key);
  // dictionary：按内部键逐项合并的存储项集合；此处为 创建 Set 实例。
  const dictionary = new Set(["freehand.drafts", "freehand.draftImages", "freehand.draftFiles", "freehand.seen"]);
  // saved：保存的状态或已匹配的候选记录；此处为 window.freehandSavedState || {}。
  const saved = window.freehandSavedState || {};
  // values：当前页面持有的存储值副本；此处为 按字段组织的对象。
  const values = { ...saved };
  // pending：尚未提交的变更或待处理数据；此处为 按字段组织的对象。 timer：延后执行的定时器句柄；此处为 0。 flight：当前正在发送的同步请求，避免重复并发提交；此处为 null。 sending：当前请求
  // 携带的变更快照；此处为 null。 lastError：最近一次同步错误，用于告知用户并触发重试；此处为 文本 ""。 seq：本页面递增修订号，防止过期请求覆盖新状态；此处为 0。
  let pending = {}, timer = 0, flight = null, sending = null, lastError = "", seq = 0;
  // client：当前页面的客户端标识，用于区分多个标签页的修订；此处为 调用 crypto.randomUUID 的结果。
  const client = crypto.randomUUID();
  // report：报告；此处为 可重复调用的函数，函数体在调用时才执行。
  // 报告：在调用或事件触发时处理下方逻辑。
  const report = () => window.dispatchEvent(new CustomEvent("freehand-storage", { detail: lastError }));
  // enqueue：入队；此处为 可重复调用的函数，函数体在调用时才执行。
  // 收集单个存储键的变更并防抖提交，减少输入时的网络请求。 参数：key＝查找键；value＝当前待处理的值；old＝旧值或旧状态。
  const enqueue = (key, value, old) => {
    // 按条件 !known(key) || old === value 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (!known(key) || old === value) return;
    // 按条件 dictionary.has(key) 选择处理路径；不满足时继续后续分支。
    // 更新 pending[key]；采用 value。
    if (dictionary.has(key)) {
      // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
      // 更新 pending[key]；采用 value。
      try {
        // before：变更前的状态；此处为 调用 JSON.parse 的结果。 after：变更后的状态；此处为 调用 JSON.parse 的结果。
        const before = JSON.parse(old || "{}"), after = JSON.parse(value || "{}");
        // delta：delta；此处为 pending[key] || {}。
        const delta = pending[key] || {};
        // 逐项遍历 new Set([...Object.keys(before), ...Object.keys(after)])；读取成员值。
        // name：当前名称；此处为 undefined（没有显式提供值）。
        for (const name of new Set([...Object.keys(before), ...Object.keys(after)])) {
          // 按条件 JSON.stringify(before[name]) !== JSON.stringify(after[name]) 选择处理路径；不满足时继续后续分支。
          // 更新 delta[name]；采用 after[name] ?? null。
          if (JSON.stringify(before[name]) !== JSON.stringify(after[name])) delta[name] = after[name] ?? null;
        }
        // 按条件 !Object.keys(delta).length 选择处理路径；不满足时继续后续分支。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        if (!Object.keys(delta).length) return;
        // 更新 pending[key]；采用 delta。
        pending[key] = delta;
      } catch { pending[key] = value; }
    } else pending[key] = value;
    // 回调：在调用或事件触发时处理下方逻辑。
    // report：通知界面存储状态变化。
    window.freehandDesktop?.saveUIState?.({ [key]: pending[key] }).catch(() => {
      // 更新 lastError；采用 文本 "Desktop recovery backup could not be saved. 。
      lastError = "Desktop recovery backup could not be saved. Check disk space."; report();
    });
    // clearTimeout：撤销旧定时任务，避免过期回调再执行。
    clearTimeout(timer);
    // 更新 timer；采用 调用 setTimeout 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。
    timer = setTimeout(() => flush(), 150);
  };
  // merge：合并；此处为 可重复调用的函数，函数体在调用时才执行。
  // 按字典项合并新旧变更，避免不同会话的草稿互相覆盖。 参数：older＝older；newer＝判断修订是否比已存记录更新的函数。
  const merge = (older, newer) => {
    // result：处理结果；此处为 按字段组织的对象。
    const result = { ...older };
    // 逐项遍历 Object.entries(newer)；读取成员值。
    // key：查找键；此处为 undefined（没有显式提供值）。 value：当前待处理的值；此处为 undefined（没有显式提供值）。
    for (const [key, value] of Object.entries(newer)) {
      // 更新 result[key]；采用 按 dictionary.has(key) && value && typeof value === "object" && result[key] 选择候选值。
      result[key] = dictionary.has(key) && value && typeof value === "object" && result[key]
        ? { ...result[key], ...value } : value;
    }
    // 返回 result，本次函数调用到此结束。
    return result;
  };
  // 提交积累的界面变更；在页面离开与普通保存之间选择合适的同步方式。 参数：leaving＝leaving。
  async function flush(leaving = false) {
    // clearTimeout：撤销旧定时任务，避免过期回调再执行。
    clearTimeout(timer);
    // 按条件 flight && leaving !== true 选择处理路径；不满足时继续后续分支。
    // ok：是否成功；此处为 等待 flight 完成后的结果。
    // 返回 按 ok 选择候选值，本次函数调用到此结束。
    if (flight && leaving !== true) { const ok = await flight; return ok ? flush() : false; }
    // Unloading cannot wait for an older request. Its higher revision covers that request too, in case it dies.
    // 按条件 flight && leaving === true 选择处理路径；不满足时继续后续分支。
    // 更新 pending；采用 调用 merge 的结果。
    if (flight && leaving === true) pending = merge(sending, pending);
    // 按条件 !Object.keys(pending).length 选择处理路径；不满足时继续后续分支。
    // 返回 !lastError，本次函数调用到此结束。
    if (!Object.keys(pending).length) return !lastError;
    // changes：待应用的变更；此处为 pending。
    const changes = pending;
    // 更新 sending；采用 changes。
    sending = changes;
    // 更新 pending；采用 按字段组织的对象。
    pending = {};
    // sent：已经发送的次数或序号；此处为 ++seq。
    const sent = ++seq;
    // request：请求数据；此处为 调用 async () => { const abort = new AbortController(); const timeout = setTimeout(() => 的结果。
    // 立即执行的初始化函数：建立独立作用域，避免临时变量污染全局。
    const request = (async () => {
      // abort：取消请求的控制器；此处为 创建 AbortController 实例。
      const abort = new AbortController();
      // timeout：超时中断定时器；此处为 调用 setTimeout 的结果。
      // 回调：在调用或事件触发时处理下方逻辑。
      const timeout = setTimeout(() => abort.abort(), 15000);
      // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
      // 捕获异常；error 保留本次失败原因。
      // clearTimeout：撤销旧定时任务，避免过期回调再执行。
      try {
        // body：请求、响应或文档正文；此处为 调用 JSON.stringify 的结果。
        const body = JSON.stringify({ changes, client, seq: sent });
        // response：服务端响应；此处为 等待 fetch("/api/workbench/state", { method: "POST", headers: { "Content-Type": "applic
        // a 完成后的结果。
        const response = await fetch("/api/workbench/state", { method: "POST",
          headers: { "Content-Type": "application/json", ...window.freehandAuthHeaders() }, body,
          signal: abort.signal,
          // keepalive has a shared byte quota, not a JavaScript character limit (notably for Chinese drafts).
          keepalive: leaving === true && new Blob([body]).size < 50000 });
        // 按条件 !response.ok 选择处理路径；不满足时继续后续分支。
        // 抛出 new Error((await response.json()).error || "Draft storage unavailable")，交给调用方的错误路径处理。
        if (!response.ok) throw new Error((await response.json()).error || "Draft storage unavailable");
        await window.freehandDesktop?.ackUIState?.(changes);
        // 按条件 sent === seq 选择处理路径；不满足时继续后续分支。
        // 更新 lastError；采用 文本 ""。
        if (sent === seq) lastError = "";
      } catch (error) {
        // A pagehide save supersedes the older one; its late failure must not resurrect stale drafts or warnings.
        // 按条件 sent === seq 选择处理路径；不满足时继续后续分支。
        if (sent === seq) {
          // 更新 pending；采用 调用 merge 的结果。
          pending = merge(changes, pending);
          // why：why；此处为 按 error.name === "AbortError" 选择候选值。
          const why = error.name === "AbortError" ? "the local service did not respond" : error.message;
          // 更新 lastError；采用 "Changes have not synced to the local service: " + why + ". Retrying automatically;。
          lastError = "Changes have not synced to the local service: " + why
            + ". Retrying automatically; keep this window open or export your draft.";
        }
      } finally { clearTimeout(timeout); }
      // 按条件 sent === seq 选择处理路径；不满足时继续后续分支。
      // report：通知界面存储状态变化。
      if (sent === seq) report();
      // 返回 !lastError，本次函数调用到此结束。
      return !lastError;
    })();
    // 更新 flight；采用 request。
    flight = request;
    await request;
    // 按条件 flight === request 选择处理路径；不满足时继续后续分支。
    // 更新 flight；采用 null。
    // 更新 sending；采用 null。
    if (flight === request) { flight = null; sending = null; }
    // 返回 !lastError，本次函数调用到此结束。
    return !lastError;
  }
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  try {
    // 按初始化、条件、递增顺序循环：i < localStorage.length；逐次推进到边界。
    // i：当前遍历位置；此处为 0。
    for (let i = 0; i < localStorage.length; i++) {
      // key：查找键；此处为 调用 localStorage.key 的结果。
      const key = localStorage.key(i);
      // 按条件 known(key) && !(key in saved) 选择处理路径；不满足时继续后续分支。
      if (known(key) && !(key in saved)) {
        // 更新 values[key]；采用 调用 nativeGet.call 的结果。
        values[key] = nativeGet.call(localStorage, key);
        // enqueue：调用入队操作。
        enqueue(key, values[key], null);
      }
    }
    // 逐项遍历 Object.entries(saved)；读取成员值。
    // key：查找键；此处为 undefined（没有显式提供值）。 value：当前待处理的值；此处为 undefined（没有显式提供值）。
    for (const [key, value] of Object.entries(saved)) {
      // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
      // nativeSet.call：调用调用操作。
      try { nativeSet.call(localStorage, key, value); } catch { /* large attachments live on the server */ }
    }
  } catch { /* memory + the server also work when browser storage is disabled */ }
  // 更新 Storage.prototype.getItem；采用 可重复调用的函数，函数体在调用时才执行。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：key＝查找键。
  Storage.prototype.getItem = function(key) {
    // 按条件 this === localStorage && known(String(key)) && key in values 选择处理路径；不满足时继续后续分支。
    // 返回 values[key]，本次函数调用到此结束。
    if (this === localStorage && known(String(key)) && key in values) return values[key];
    // 返回 调用 nativeGet.call 的结果，本次函数调用到此结束。
    return nativeGet.call(this, key);
  };
  // 更新 Storage.prototype.setItem；采用 可重复调用的函数，函数体在调用时才执行。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：key＝查找键；value＝当前待处理的值。
  // 更新 value；采用 调用 String 的结果。
  Storage.prototype.setItem = function(key, value) {
    // 更新 key；采用 调用 String 的结果。
    key = String(key); value = String(value);
    // 按条件 this === localStorage && known(key) 选择处理路径；不满足时继续后续分支。
    // nativeSet.call：调用调用操作。
    if (this === localStorage && known(key)) {
      // old：旧值或旧状态；此处为 values[key] ?? nativeGet.call(this, key)。
      const old = values[key] ?? nativeGet.call(this, key);
      // 更新 values[key]；采用 value。
      values[key] = value;
      // enqueue：调用入队操作。
      enqueue(key, value, old);
      // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
      // nativeSet.call：调用调用操作。
      try { nativeSet.call(this, key, value); } catch { /* server remains the durable copy */ }
    } else nativeSet.call(this, key, value);
  };
  // 更新 Storage.prototype.removeItem；采用 可重复调用的函数，函数体在调用时才执行。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：key＝查找键。
  Storage.prototype.removeItem = function(key) {
    // 按条件 this === localStorage && known(key) 选择处理路径；不满足时继续后续分支。
    // enqueue：调用入队操作。
    if (this === localStorage && known(key)) { enqueue(key, null, values[key]); delete values[key]; }
    // nativeRemove.call：调用调用操作。
    nativeRemove.call(this, key);
  };
  // addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
  addEventListener("storage", (event) => {
    // 按条件 known(event.key || "") 选择处理路径；不满足时继续后续分支。
    if (known(event.key || "")) {
      // 按条件 event.newValue === null 选择处理路径；不满足时继续后续分支。
      // 更新 values[event.key]；采用 event.newValue。
      if (event.newValue === null) delete values[event.key]; else values[event.key] = event.newValue;
    }
  });
  // addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。
  // flush：调用提交积累数据操作。
  addEventListener("pagehide", () => { window.saveDrafts?.(); flush(true); });
  // document.addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。
  // 按条件 document.hidden 选择处理路径；不满足时继续后续分支。
  // flush：调用提交积累数据操作。
  document.addEventListener("visibilitychange", () => { if (document.hidden) flush(); });
  // addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。
  addEventListener("online", () => flush());
  // setInterval：调用设置Interval操作。
  // 回调：在调用或事件触发时处理下方逻辑。
  // 按条件 lastError 选择处理路径；不满足时继续后续分支。
  // flush：调用提交积累数据操作。
  setInterval(() => { if (lastError) flush(); }, 5000);
  // 更新 window.freehandStorage；采用 按字段组织的对象。
  // 错误：在调用或事件触发时处理下方逻辑。
  // 返回 lastError，本次函数调用到此结束。
  window.freehandStorage = { flush, get error() { return lastError; } };
})();
