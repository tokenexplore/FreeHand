// 中文导读｜浏览器请求认证：从页面启动信息提取本地服务访问凭据，为后续请求提供认证头。
// 主流程：启动时读取认证信息 → 清理地址中的敏感片段 → 封装请求头函数 → 供 api 和状态同步使用。
// 设计原因：认证信息不应长期停留在可复制的 URL；资源票据和普通 API 认证各有范围，不能任意混用。
// The one-time address token, kept for this origin only. Cookies are host-scoped, not port-scoped, so another
// service on this machine would receive one; the token must never become ambient. The page strips it from the
// address and sends it in an Authorization header. URLs a browser loads itself (images, PDFs, EventSource, the UI
// bootstrap) get a short-lived path-scoped ticket, never the session token.
// 立即执行的初始化函数：建立独立作用域，避免临时变量污染全局。
(() => {
  "use strict";
  // KEY：键；此处为 文本 "freehandAuthToken"。
  const KEY = "freehandAuthToken";
  // params：调用参数；此处为 创建 URLSearchParams 实例。
  const params = new URLSearchParams(location.search);
  // given：调用方或地址明确传入的值；此处为 调用 params.get 的结果。
  const given = params.get("token");
  // stored：读取已存值的函数或已存数据；此处为 可重复调用的函数，函数体在调用时才执行。
  // stored：在调用或事件触发时处理下方逻辑。
  const stored = () => {
    // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
    // 返回 localStorage.getItem(KEY) || sessionStorage.getItem(KEY) || ""，本次函数调用到此结束。
    // 返回 文本 ""，本次函数调用到此结束。
    try { return localStorage.getItem(KEY) || sessionStorage.getItem(KEY) || ""; } catch { return ""; }
  };
  // 按条件 given 选择处理路径；不满足时继续后续分支。
  if (given) {
    // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
    // localStorage.setItem：写入当前 origin 的浏览器存储。
    try { localStorage.setItem(KEY, given); } catch { /* storage refused: keep it in memory */ }
    // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
    // sessionStorage.setItem：写入当前 origin 的浏览器存储。
    try { sessionStorage.setItem(KEY, given); } catch { /* storage refused: keep it in memory */ }
    // params.delete：移除失效条目。
    params.delete("token");
    // query：查询参数或搜索文本；此处为 调用 params.toString 的结果。
    const query = params.toString();
    // history.replaceState：调用替换状态操作。
    history.replaceState(null, "", location.pathname + (query ? `?${query}` : "") + location.hash);
  }
  // token：当前认证令牌或协议标记；此处为 given || stored()。
  const token = given || stored();
  // 更新 window.freehandAuthHeaders；采用 可重复调用的函数，函数体在调用时才执行。
  // 回调：在调用或事件触发时处理下方逻辑。
  window.freehandAuthHeaders = () => ({ Authorization: `Bearer ${token}` });
  // state.js needs the saved UI state before app.js reads it. One blocking local ticket request keeps that order
  // and avoids putting the session token in the script URL.
  // 按条件 token 选择处理路径；不满足时继续后续分支。
  if (token) {
    // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
    try {
      // request：请求数据；此处为 创建 XMLHttpRequest 实例。
      const request = new XMLHttpRequest();
      // request.open：调用打开操作。
      request.open("GET", "/api/ticket?scope=" + encodeURIComponent("/api/workbench/bootstrap.js"), false);
      // request.setRequestHeader：调用设置请求Header操作。
      request.setRequestHeader("Authorization", `Bearer ${token}`);
      // request.send：调用发送操作。
      request.send();
      // ticket：限定路径与有效期的资源访问票据；此处为 按 request.status === 200 选择候选值。
      const ticket = request.status === 200 ? (JSON.parse(request.responseText || "{}").ticket || "") : "";
      // 按条件 ticket 选择处理路径；不满足时继续后续分支。
      if (ticket) {
        // document.write：调用写入操作。
        document.write(`<script src="/api/workbench/bootstrap.js?ticket=${encodeURIComponent(ticket)}"><\/script>`);
      }
    } catch { /* the page still works without recovered UI state */ }
  }
})();
