// 中文导读｜输入建议界面：展示服务器预测的下一条消息，处理接受、隐藏和状态复位。
// 主流程：监听建议或输入变化 → 确认仍对应当前会话和草稿 → 显示候选 → 用户接受后写入输入框。
// 设计原因：建议不能盖掉用户已写内容；是否采纳由用户决定，展示本身不会提交消息。
/* Suggestions are not drafts. Only accepting one writes to the editor; nothing here ever sends a message. */
// 立即执行的初始化函数：建立独立作用域，避免临时变量污染全局。
(() => {
  // hint：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 $ 的结果。 words：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 $ 的结果。
  const hint = $("next-question"), words = $("next-question-text");
  // placeholder：placeholder；此处为 input.placeholder。
  const placeholder = input.placeholder;
  // job：job；此处为 null。 navigating：navigating；此处为 false。
  let job = null, navigating = false;

  // attachments：附件；此处为 可重复调用的函数，函数体在调用时才执行。
  // 附件：在调用或事件触发时处理下方逻辑。
  const attachments = () => view.images.length || view.files.length || pendingAttachments().length;
  // empty：空；此处为 可重复调用的函数，函数体在调用时才执行。
  // 空：在调用或事件触发时处理下方逻辑。
  const empty = () => !input.value && !attachments();
  // current：判断异步结果是否仍属于当前页面的函数或当前值；此处为 可重复调用的函数，函数体在调用时才执行。
  // 当前：在调用或事件触发时处理下方逻辑。 参数：item＝当前条目。
  const current = (item) => item?.session === view.session && item?.turn === view.state?.suggestion_turn
    && view.state?.next_question && !atWork(view.state);
  // restorable：restorable；此处为 可重复调用的函数，函数体在调用时才执行。
  // restorable：在调用或事件触发时处理下方逻辑。
  const restorable = () => job?.accepted && !job.dismissed && current(job) && !attachments();
  // eligible：eligible；此处为 可重复调用的函数，函数体在调用时才执行。
  // eligible：在调用或事件触发时处理下方逻辑。
  const eligible = () => view.session && view.state?.next_question && view.state?.suggestion_turn
    && !atWork(view.state) && !view.popupItems.length && !fileSuggestPending && empty();
  // matches：匹配集合；此处为 可重复调用的函数，函数体在调用时才执行。
  // 匹配集合：在调用或事件触发时处理下方逻辑。 参数：item＝当前条目。
  const matches = (item) => item === job && item.session === view.session
    && item.turn === view.state?.suggestion_turn && eligible();
  // hide：隐藏；此处为 可重复调用的函数，函数体在调用时才执行。
  // 隐藏：在调用或事件触发时处理下方逻辑。
  const hide = () => {
    // 更新 hint.hidden；采用 true。
    hint.hidden = true;
    // 更新 input.placeholder；采用 placeholder。
    input.placeholder = placeholder;
    // input.removeAttribute：移除不再适用的节点属性。
    input.removeAttribute("aria-describedby");
  };
  // display：显示；此处为 可重复调用的函数，函数体在调用时才执行。
  // 显示：在调用或事件触发时处理下方逻辑。 参数：result＝处理结果；item＝当前条目。
  const display = (result, item = job) => {
    // 按条件 !item || !matches(item) || item.dismissed || result.turn !== item.turn 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (!item || !matches(item) || item.dismissed || result.turn !== item.turn) return;
    // 按条件 result.status !== "ready" || !result.text 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (result.status !== "ready" || !result.text) return;
    // 更新 item.text；采用 result.text。
    item.text = result.text;
    // 更新 words.textContent；采用 result.text。
    words.textContent = result.text;
    // 更新 words.title；采用 result.text。
    words.title = result.text;
    // 更新 hint.hidden；采用 false。
    hint.hidden = false;
    // 更新 input.placeholder；采用 文本 ""。
    input.placeholder = "";
    // input.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    input.setAttribute("aria-describedby", "next-question-text");
  };
  // cancel：取消；此处为 可重复调用的函数，函数体在调用时才执行。
  // 取消：在调用或事件触发时处理下方逻辑。
  const cancel = () => {
    // hide：调用隐藏操作。
    hide();
    // 按条件 !job || job.dismissed 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (!job || job.dismissed) return;
    // 更新 job.dismissed；采用 true。
    job.dismissed = true;
    // clearTimeout：撤销旧定时任务，避免过期回调再执行。
    clearTimeout(job.timer);
    // The turn key also covers cancellation arriving before the request on the server.
    // 按条件 job.requested 选择处理路径；不满足时继续后续分支。
    // api(`/api/sessions/${job.session}/suggestion`, {turn: job.turn, cancel: true}).catc：调用catch操作。
    // 回调：在调用或事件触发时处理下方逻辑。
    if (job.requested) api(`/api/sessions/${job.session}/suggestion`, {turn: job.turn, cancel: true}).catch(() => {});
  };
  // sync：sync；此处为 可重复调用的函数，函数体在调用时才执行。
  // sync：在调用或事件触发时处理下方逻辑。
  const sync = () => {
    // 按条件 navigating 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (navigating) return;
    // 按条件 !eligible() 选择处理路径；不满足时继续后续分支。
    if (!eligible()) {
      // 按条件 restorable() 选择处理路径；不满足时继续后续分支。
      // hide：调用隐藏操作。
      // cancel：调用取消操作。
      if (restorable()) hide(); else cancel();
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      return;
    }
    // 按条件 job?.session === view.session && job.turn === view.state.suggestion_turn 选择处理路径；不满足时继续后续分支。
    if (job?.session === view.session && job.turn === view.state.suggestion_turn) {
      // 按条件 restorable() 选择处理路径；不满足时继续后续分支。
      // display：调用显示操作。
      if (restorable()) display({turn: job.turn, status: "ready", text: job.text});
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      return;
    }
    // cancel：调用取消操作。
    cancel();
    // item：当前条目；此处为 job = {session: view.session, turn: view.state.suggestion_turn, dismissed: false}。
    const item = job = {session: view.session, turn: view.state.suggestion_turn, dismissed: false};
    // 更新 item.timer；采用 调用 setTimeout 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。
    item.timer = setTimeout(async () => {
      // 按条件 !matches(item) || item.dismissed 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (!matches(item) || item.dismissed) return;
      // 更新 item.requested；采用 true。
      item.requested = true;
      // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
      try {
        // display：调用显示操作。
        display(await api(`/api/sessions/${item.session}/suggestion`, {turn: item.turn}), item);
      } catch { /* Optional, and never retry: a failed request may already have incurred a charge. */ }
    }, 250);
  };
  // leave：leave；此处为 可重复调用的函数，函数体在调用时才执行。
  // leave：在调用或事件触发时处理下方逻辑。
  const leave = () => {
    // 更新 navigating；采用 true。
    navigating = true;
    // hide：调用隐藏操作。
    hide();
    // Navigation is not dismissal. Finished results stay in the server's per-session cache for the return visit.
    // 按条件 !job?.text 选择处理路径；不满足时继续后续分支。
    // cancel：调用取消操作。
    if (!job?.text) cancel();
    // 按条件 job 选择处理路径；不满足时继续后续分支。
    // clearTimeout：撤销旧定时任务，避免过期回调再执行。
    if (job) clearTimeout(job.timer);
    // 更新 job；采用 null。
    job = null;
  };
  // resume：resume；此处为 可重复调用的函数，函数体在调用时才执行。
  // resume：在调用或事件触发时处理下方逻辑。
  // 更新 navigating；采用 false。
  // sync：调用sync操作。
  const resume = () => { navigating = false; sync(); };
  // accept：accept；此处为 可重复调用的函数，函数体在调用时才执行。
  // accept：在调用或事件触发时处理下方逻辑。
  const accept = () => {
    // 按条件 hint.hidden || !job?.text || !matches(job) || job.dismissed 选择处理路径；不满足时继续后续分支。
    // 返回 false，本次函数调用到此结束。
    if (hint.hidden || !job?.text || !matches(job) || job.dismissed) return false;
    // text：当前文本；此处为 job.text。
    const text = job.text;
    // Acceptance is not dismissal: clearing this draft may restore the same already-paid-for suggestion.
    // 更新 job.accepted；采用 true。
    job.accepted = true;
    // hide：调用隐藏操作。
    hide();
    // setInput：调用设置输入操作。
    setInput(text);
    // grow：调用grow操作。
    grow();
    // 返回 true，本次函数调用到此结束。
    return true;
  };
  // editing：editing；此处为 可重复调用的函数，函数体在调用时才执行。
  // editing：在调用或事件触发时处理下方逻辑。
  // 按条件 restorable() 选择处理路径；不满足时继续后续分支。
  // hide：调用隐藏操作。
  // cancel：调用取消操作。
  const editing = () => { if (restorable()) hide(); else cancel(); };
  // draftChanged：draft已变更；此处为 可重复调用的函数，函数体在调用时才执行。
  // draft已变更：在调用或事件触发时处理下方逻辑。
  const draftChanged = () => {
    // 按条件 restorable() 选择处理路径；不满足时继续后续分支。
    // 按条件 !empty() 选择处理路径；不满足时继续后续分支。
    // cancel：调用取消操作。
    if (restorable()) {
      // 按条件 eligible() 选择处理路径；不满足时继续后续分支。
      // display：调用显示操作。
      // hide：调用隐藏操作。
      if (eligible()) display({turn: job.turn, status: "ready", text: job.text});
      else hide();
    } else if (!empty()) cancel();
  };
  // 更新 window.freehandSuggestions；采用 按字段组织的对象。
  window.freehandSuggestions = {sync, cancel, accept, display, draftChanged, editing, leave, resume};
  // input.addEventListener：注册事件处理器，事件发生时才运行回调。
  input.addEventListener("compositionstart", cancel);
  // addEventListener：注册事件处理器，事件发生时才运行回调。
  addEventListener("freehand-state", sync);
  // addEventListener：注册事件处理器，事件发生时才运行回调。
  addEventListener("pagehide", leave);
  // addEventListener：注册事件处理器，事件发生时才运行回调。
  addEventListener("pageshow", resume);
  // sync：调用sync操作。
  sync();
})();
