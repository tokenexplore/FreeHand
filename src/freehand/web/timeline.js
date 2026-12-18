// 中文导读｜会话时间线导航：在聊天记录旁绘制轮次标记，支持悬停预览、跳转和历史分段加载。
// 主流程：根据消息建立轮次索引 → 绘制标记 → 预览摘要 → 按需加载较早消息 → 滚动到目标。
// 设计原因：导航轨道放在聊天记录之外，折叠工具输出时点击目标不会跟着移动；跳转前先加载目标历史，避免定位到尚不存在的节点。
/* The rail is outside the transcript: folding work and streaming output must not move its hit targets. */
// 建立独立时间线轨道，把轮次预览和按需加载后的跳转连接起来。 参数：log＝日志；beforeJump＝之前Jump；loadThrough＝加载Through。
function conversationTimeline(log, beforeJump, loadThrough) {
  // make：构建；此处为 可重复调用的函数，函数体在调用时才执行。
  // 构建：在调用或事件触发时处理下方逻辑。 参数：tag＝节点标签；cls＝当前类，供类方法创建或访问同类对象；text＝当前文本。
  const make = (tag, cls, text = "") => {
    // node：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 document.createElement 的结果。
    const node = document.createElement(tag);
    // 更新 node.className；采用 cls。
    node.className = cls;
    // 更新 node.textContent；采用 text。
    node.textContent = text;
    // 返回 node，本次函数调用到此结束。
    return node;
  };
  // rail：独立于聊天记录的时间线导航节点；此处为 调用 make 的结果。
  const rail = make("nav", "timeline");
  // rail.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  rail.setAttribute("aria-label", "Conversation turns");
  // marks：容纳时间线标记的节点；此处为 调用 make 的结果。
  const marks = make("div", "timeline-marks");
  // rail.append：把子节点加入当前容器。
  rail.append(marks);
  // preview：预览；此处为 调用 make 的结果。
  const preview = make("aside", "timeline-preview");
  // 更新 preview.id；采用 文本 "timeline-preview"。
  preview.id = "timeline-preview";
  // preview.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  preview.setAttribute("aria-label", "Conversation preview");
  // 更新 rail.hidden；采用 preview.hidden = true。
  rail.hidden = preview.hidden = true;
  // log.after：调用之后操作。
  log.after(rail, preview);
  // firstLoaded：首次Loaded；此处为 0。 turns：按用户提交整理的轮次信息；此处为 空数组。 active：活跃；此处为 -1。 shape：用于判断是否需要重建标记的结构签名；此处为 文本 ""。 a
  // nchor：当前预览依附的标记节点；此处为 null。 frame：帧；此处为 0。 closeTimer：关闭Timer；此处为 0。 dirty：是否需要重新计算显示状态；此处为 true。
  let firstLoaded = 0, turns = [], active = -1, shape = "", anchor = null, frame = 0, closeTimer = 0, dirty = true;
  // Pixel pitch of a dot and of a bar (kept in step with app.css), and the most height the rail may take: a short
  // column reads as one control, where marks spread over the whole window read as scattered noise.
  // DOT：时间线圆点占用的垂直间距；此处为 10。 BAR：时间线分组条占用的垂直间距；此处为 16。 REACH：时间线最大显示高度；此处为 168。
  const DOT = 10, BAR = 16, REACH = 168;
  // date：date；此处为 可重复调用的函数，函数体在调用时才执行。
  // date：在调用或事件触发时处理下方逻辑。 参数：turn＝轮次；options＝选项集合。
  const date = (turn, options) => turn.at ? new Date(turn.at).toLocaleString(undefined, options) : "";
  // time：时间；此处为 可重复调用的函数，函数体在调用时才执行。
  // 时间：在调用或事件触发时处理下方逻辑。 参数：turn＝轮次。
  const time = (turn) => date(turn, { hour: "numeric", minute: "2-digit" });
  // engaged：engaged；此处为 可重复调用的函数，函数体在调用时才执行。
  // engaged：在调用或事件触发时处理下方逻辑。
  const engaged = () => rail.matches(":hover") || preview.matches(":hover")
    || rail.contains(document.activeElement) || preview.contains(document.activeElement);

  // 隐藏：在调用或事件触发时处理下方逻辑。
  function hide() {
    // clearTimeout：撤销旧定时任务，避免过期回调再执行。
    clearTimeout(closeTimer);
    // 按条件 anchor 选择处理路径；不满足时继续后续分支。
    // anchor.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    if (anchor) anchor.setAttribute("aria-expanded", "false");
    // 更新 preview.hidden；采用 true。
    preview.hidden = true;
    // 更新 anchor；采用 null。
    anchor = null;
  }
  // leave：在调用或事件触发时处理下方逻辑。
  function leave() {
    // clearTimeout：撤销旧定时任务，避免过期回调再执行。
    clearTimeout(closeTimer);
    // 更新 closeTimer；采用 调用 setTimeout 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。
    // 按条件 !engaged() 选择处理路径；不满足时继续后续分支。
    // hide：调用隐藏操作。
    // schedule：调用schedule操作。
    closeTimer = setTimeout(() => { if (!engaged()) { hide(); schedule(); } }, 160);
  }
  // 位置预览：在调用或事件触发时处理下方逻辑。
  function placePreview() {
    // 按条件 !anchor || preview.hidden 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (!anchor || preview.hidden) return;
    // bounds：bounds；此处为 调用 log.getBoundingClientRect 的结果。 mark：显示标记；此处为 调用 anchor.getBoundingClientRect 的结果。
    const bounds = log.getBoundingClientRect(), mark = anchor.getBoundingClientRect();
    // 更新 preview.style.maxHeight；采用 按变量插值得到的文本。
    preview.style.maxHeight = `${Math.max(0, bounds.height - 16)}px`;
    // 更新 preview.style.width；采用 按变量插值得到的文本。
    preview.style.width = `${Math.min(340, Math.max(0, bounds.width - 48))}px`;
    // 更新 preview.style.left；采用 按变量插值得到的文本。
    preview.style.left = `${bounds.left + 36}px`;
    // height：显示高度；此处为 preview.getBoundingClientRect().height。
    const height = preview.getBoundingClientRect().height;
    // 更新 preview.style.top；采用 按变量插值得到的文本。
    preview.style.top = `${Math.max(bounds.top + 8, Math.min(mark.top - height / 2,
      bounds.bottom - height - 8))}px`;
  }
  // jump：在调用或事件触发时处理下方逻辑。 参数：index＝索引或索引表。
  async function jump(index) {
    // turn：轮次；此处为 turns[index]。
    const turn = turns[index];
    // 按条件 !turn 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (!turn) return;
    // hide：调用隐藏操作。
    hide();
    // 按条件 !turn.node && !await loadThrough(index) 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (!turn.node && !await loadThrough(index)) return;
    // node：当前 DOM 节点；此处为 turn.node || log.querySelector(`.you[data-n="${index}"]`)。
    const node = turn.node || log.querySelector(`.you[data-n="${index}"]`);
    // 按条件 !node 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (!node) return;
    // beforeJump：调用之前Jump操作。
    beforeJump();
    // 更新 node.tabIndex；采用 -1。
    node.tabIndex = -1;
    // node.focus：把键盘焦点移到目标控件。
    node.focus({ preventScroll: true });
    // log.scrollTo：调用scroll转为操作。
    log.scrollTo({ top: log.scrollTop + node.getBoundingClientRect().top
      - log.getBoundingClientRect().top - 16,
      behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth" });
  }
  // 显示：在调用或事件触发时处理下方逻辑。 参数：button＝button；start＝起始位置或起始状态；end＝结束位置。
  function show(button, start, end) {
    // clearTimeout：撤销旧定时任务，避免过期回调再执行。
    clearTimeout(closeTimer);
    // hide：调用隐藏操作。
    hide();
    // 更新 anchor；采用 button。
    anchor = button;
    // button.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    button.setAttribute("aria-expanded", "true");
    // first：首项或首次处理标记；此处为 turns[start]。 last：最后一项或上次状态；此处为 turns[end]。
    const first = turns[start], last = turns[end];
    // preview.replaceChildren：替换容器内容，避免旧节点残留。
    preview.replaceChildren(make("div", "timeline-title", first.text));
    // meta：会话统计与状态元数据；此处为 调用 make 的结果。
    const meta = make("div", "timeline-meta");
    // 按条件 start === end 选择处理路径；不满足时继续后续分支。
    if (start === end) {
      // meta.append：把子节点加入当前容器。
      meta.append(make("span", "", `${start + 1} of ${turns.length}`), make("span", "", date(first)));
    } else {
      // day：day；此处为 调用 date 的结果。
      const day = date(first, { month: "short", day: "numeric" });
      // lastDay：上次Day；此处为 调用 date 的结果。
      const lastDay = date(last, { month: "short", day: "numeric" });
      // range：range；此处为 按 first.at && last.at 选择候选值。
      const range = first.at && last.at ? `${day}, ${time(first)} – `
        + `${day === lastDay ? "" : lastDay + ", "}${time(last)} · ` : "";
      // 更新 meta.textContent；采用 按变量插值得到的文本。
      meta.textContent = `${range}${end - start + 1} turns · ${start + 1}–${end + 1} of ${turns.length}`;
    }
    // preview.append：把子节点加入当前容器。
    preview.append(meta);
    // 按条件 start !== end 选择处理路径；不满足时继续后续分支。
    if (start !== end) {
      // list：列表；此处为 调用 make 的结果。
      const list = make("div", "timeline-list");
      // 按初始化、条件、递增顺序循环：i <= end；逐次推进到边界。
      // i：当前遍历位置；此处为 start。
      for (let i = start; i <= end; i++) {
        // row：当前行；此处为 调用 make 的结果。
        const row = make("button", "timeline-row");
        // 更新 row.type；采用 文本 "button"。
        row.type = "button";
        // row.append：把子节点加入当前容器。
        row.append(make("span", "timeline-time", time(turns[i]) || `${i + 1}`),
          make("span", "timeline-excerpt", turns[i].text));
        // row.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
        row.setAttribute("aria-label", `Turn ${i + 1}: ${turns[i].text}`);
        // row.addEventListener：注册事件处理器，事件发生时才运行回调。
        // 回调：在调用或事件触发时处理下方逻辑。
        row.addEventListener("click", () => jump(i));
        // list.append：把子节点加入当前容器。
        list.append(row);
      }
      // preview.append：把子节点加入当前容器。
      preview.append(list);
    }
    // 更新 preview.hidden；采用 false。
    preview.hidden = false;
    // placePreview：调用位置预览操作。
    placePreview();
  }
  // 标记：在调用或事件触发时处理下方逻辑。 参数：start＝起始位置或起始状态；end＝结束位置。
  function marker(start, end) {
    // button：button；此处为 调用 make 的结果。
    const button = make("button", "timeline-mark" + (start !== end ? " group" : ""));
    // 更新 button.type；采用 文本 "button"。
    button.type = "button";
    // 更新 button.dataset.start；采用 start。
    button.dataset.start = start;
    // 更新 button.dataset.end；采用 end。
    button.dataset.end = end;
    // button.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    button.setAttribute("aria-label", start === end ? `Turn ${start + 1}: ${turns[start].text}`
      : `Turns ${start + 1}–${end + 1}: ${turns[start].text}`);
    // button.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    button.setAttribute("aria-controls", preview.id);
    // button.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    button.setAttribute("aria-expanded", "false");
    // button.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    button.addEventListener("mouseenter", () => show(button, start, end));
    // button.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    button.addEventListener("focus", () => show(button, start, end));
    // button.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    button.addEventListener("click", () => jump(start));
    // 返回 button，本次函数调用到此结束。
    return button;
  }
  // When every turn cannot have a dot, the earliest fold into bars of equal size, counted from the first turn so
  // that a new turn rarely moves them. The latest turns keep their own dots: they are where a reader goes most.
  // layout：在调用或事件触发时处理下方逻辑。 参数：count＝已处理数量；room＝可用空间。
  function layout(count, room) {
    // 按条件 count * DOT <= room 选择处理路径；不满足时继续后续分支。
    // 返回 按字段组织的对象，本次函数调用到此结束。
    if (count * DOT <= room) return { size: 1, bars: 0 };
    // 按初始化、条件、递增顺序循环：size < count；逐次推进到边界。
    // size：当前大小；此处为 2。
    for (let size = 2; size < count; size++) {
      // 按初始化、条件、递增顺序循环：bars * size <= count - 2；逐次推进到边界。
      // bars：bars；此处为 1。
      for (let bars = 1; bars * size <= count - 2; bars++) {
        // 按条件 (count - bars * size) * DOT + bars * BAR <= room 选择处理路径；不满足时继续后续分支。
        // 返回 按字段组织的对象，本次函数调用到此结束。
        if ((count - bars * size) * DOT + bars * BAR <= room) return { size, bars };
      }
    }
    // 返回 按字段组织的对象，本次函数调用到此结束。
    return { size: 1, bars: 0 };
  }
  // 绘制：在调用或事件触发时处理下方逻辑。 参数：plan＝plan。
  function draw(plan) {
    // hide：调用隐藏操作。
    hide();
    // marks.replaceChildren：替换容器内容，避免旧节点残留。
    marks.replaceChildren();
    // There are no model-generated topics in Freehand. Consecutive runs of turns keep long chats navigable instead.
    // 按初始化、条件、递增顺序循环：b < plan.bars；逐次推进到边界。
    // b：第二个操作数或当前对象；此处为 0。
    // marks.append：把子节点加入当前容器。
    for (let b = 0; b < plan.bars; b++) marks.append(marker(b * plan.size, (b + 1) * plan.size - 1));
    // 按初始化、条件、递增顺序循环：i < turns.length；逐次推进到边界。
    // i：当前遍历位置；此处为 plan.bars * plan.size。
    // marks.append：把子节点加入当前容器。
    for (let i = plan.bars * plan.size; i < turns.length; i++) marks.append(marker(i, i));
  }
  // 更新：在调用或事件触发时处理下方逻辑。
  function update() {
    // 更新 frame；采用 0。
    frame = 0;
    // changed：是否发生变化；此处为 false。
    let changed = false;
    // 按条件 dirty 选择处理路径；不满足时继续后续分支。
    if (dirty) {
      // 更新 dirty；采用 false。
      dirty = false;
      // nodes：nodes；此处为 有序数组。
      const nodes = [...log.querySelectorAll(":scope > .you:not(.queued)")];
      // earlier：早期；此处为 log.querySelector(".earlier")?.previews || []。
      const earlier = log.querySelector(".earlier")?.previews || [];
      // 更新 firstLoaded；采用 earlier.length。
      firstLoaded = earlier.length;
      // 更新 changed；采用 earlier.length + nodes.length !== turns.length || nodes.some((node, i) => node !== 。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：node＝当前 DOM 节点；i＝当前遍历位置。
      changed = earlier.length + nodes.length !== turns.length
        || nodes.some((node, i) => node !== turns[i + earlier.length]?.node);
      // 按条件 changed 选择处理路径；不满足时继续后续分支。
      if (changed) {
        // 更新 turns；采用 调用 earlier.map 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：t＝当前文本片段或时间值。
        turns = earlier.map((t) => ({ text: t.text || "Attached image", at: t.at * 1000 }));
        // turns.push：按顺序保存新项。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：node＝当前 DOM 节点。
        turns.push(...nodes.map((node) => ({ node,
          text: node.querySelector(".text")?.textContent.trim().replace(/\s+/g, " ").slice(0, 240) || "Attached image",
          at: Number(node.dataset.at) || 0 })));
      }
    }
    // One turn is all in sight already: a lone mark beside it would be a stray dot, not navigation.
    // 更新 rail.hidden；采用 turns.length < 2。
    rail.hidden = turns.length < 2;
    // 按条件 turns.length < 2 选择处理路径；不满足时继续后续分支。
    // 更新 active；采用 -1。
    // 更新 shape；采用 文本 ""。
    // marks.replaceChildren：替换容器内容，避免旧节点残留。
    // hide：调用隐藏操作。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (turns.length < 2) { active = -1; shape = ""; marks.replaceChildren(); hide(); return; }
    // bounds：bounds；此处为 调用 log.getBoundingClientRect 的结果。
    const bounds = log.getBoundingClientRect();
    // 更新 rail.style.top；采用 按变量插值得到的文本。
    rail.style.top = `${log.offsetTop + 8}px`;
    // 更新 rail.style.height；采用 按变量插值得到的文本。
    rail.style.height = `${Math.max(0, bounds.height - 16)}px`;
    // Binary search avoids measuring every message on each scroll or streamed chunk.
    // low：low；此处为 firstLoaded。 high：high；此处为 turns.length。
    let low = firstLoaded, high = turns.length;
    // 在 low < high 成立期间持续处理；循环体负责推进状态。
    while (low < high) {
      // mid：mid；此处为 (low + high) >>> 1。
      const mid = (low + high) >>> 1;
      // 按条件 turns[mid].node.getBoundingClientRect().top <= bounds.top + 64 选择处理路径；不满足时继续后续分支。
      // 更新 low；采用 mid + 1。
      // 更新 high；采用 mid。
      if (turns[mid].node.getBoundingClientRect().top <= bounds.top + 64) low = mid + 1;
      else high = mid;
    }
    // 更新 active；采用 按 log.scrollHeight - log.clientHeight - log.scrollTop < 2 选择候选值。
    active = log.scrollHeight - log.clientHeight - log.scrollTop < 2
      ? turns.length - 1 : Math.max(firstLoaded, low - 1);
    // plan：plan；此处为 调用 layout 的结果。
    const plan = layout(turns.length, Math.min(REACH, bounds.height - 24));
    // nextShape：下一项Shape；此处为 按变量插值得到的文本。
    const nextShape = `${turns.length}:${plan.size}:${plan.bars}`;
    // A resize may refold the marks, but not under a pointer or focus that is using them.
    // 按条件 changed || (nextShape !== shape && !engaged()) 选择处理路径；不满足时继续后续分支。
    if (changed || (nextShape !== shape && !engaged())) {
      // 更新 shape；采用 nextShape。
      shape = nextShape;
      // draw：调用绘制操作。
      draw(plan);
    }
    // 逐项遍历 marks.children；读取成员值。
    // button：button；此处为 undefined（没有显式提供值）。
    for (const button of marks.children) {
      // current：判断异步结果是否仍属于当前页面的函数或当前值；此处为 active >= Number(button.dataset.start) && active <= Number(button.datas
      // et.end)。
      const current = active >= Number(button.dataset.start) && active <= Number(button.dataset.end);
      // 按条件 current 选择处理路径；不满足时继续后续分支。
      // button.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      // button.removeAttribute：移除不再适用的节点属性。
      if (current) button.setAttribute("aria-current", "step"); else button.removeAttribute("aria-current");
      // 更新 button.tabIndex；采用 按 current 选择候选值。
      button.tabIndex = current ? 0 : -1;
      // 按条件 current && !engaged() 选择处理路径；不满足时继续后续分支。
      if (current && !engaged()) {
        // top：top；此处为 button.offsetTop。
        const top = button.offsetTop;
        // 按条件 top < marks.scrollTop || top + button.offsetHeight > marks.scrollTop + marks.client 选择处理路径；不满足时继续后续分
        // 支。
        if (top < marks.scrollTop || top + button.offsetHeight > marks.scrollTop + marks.clientHeight) {
          // 更新 marks.scrollTop；采用 top - marks.clientHeight / 2。
          marks.scrollTop = top - marks.clientHeight / 2;
        }
      }
    }
    // placePreview：调用位置预览操作。
    placePreview();
  }
  // schedule：在调用或事件触发时处理下方逻辑。
  // 按条件 !frame 选择处理路径；不满足时继续后续分支。
  // 更新 frame；采用 调用 requestAnimationFrame 的结果。
  function schedule() { if (!frame) frame = requestAnimationFrame(update); }
  // rail.addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
  rail.addEventListener("keydown", (event) => {
    // buttons：buttons；此处为 有序数组。 index：索引或索引表；此处为 调用 buttons.indexOf 的结果。
    const buttons = [...marks.children], index = buttons.indexOf(document.activeElement);
    // next：下一项；此处为 undefined（没有显式提供值）。
    let next;
    // 按条件 event.key === "ArrowDown" 选择处理路径；不满足时继续后续分支。
    // 更新 next；采用 调用 Math.min 的结果。
    if (event.key === "ArrowDown") next = Math.min(buttons.length - 1, index + 1);
    // 按条件 event.key === "ArrowUp" 选择处理路径；不满足时继续后续分支。
    // 更新 next；采用 调用 Math.max 的结果。
    if (event.key === "ArrowUp") next = Math.max(0, index - 1);
    // 按条件 event.key === "Home" 选择处理路径；不满足时继续后续分支。
    // 更新 next；采用 0。
    if (event.key === "Home") next = 0;
    // 按条件 event.key === "End" 选择处理路径；不满足时继续后续分支。
    // 更新 next；采用 buttons.length - 1。
    if (event.key === "End") next = buttons.length - 1;
    // 按条件 next !== undefined 选择处理路径；不满足时继续后续分支。
    // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
    // event.stopPropagation：阻止事件继续向外层冒泡，避免一次操作触发两套逻辑。
    if (next !== undefined) { event.preventDefault(); event.stopPropagation(); buttons[next]?.focus(); }
    // 按条件 event.key === "ArrowRight" && !preview.hidden 选择处理路径；不满足时继续后续分支。
    if (event.key === "ArrowRight" && !preview.hidden) {
      // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
      event.preventDefault(); preview.querySelector("button")?.focus();
    }
  });
  // 逐项遍历 [rail, preview]；读取成员值。
  // node：当前 DOM 节点；此处为 undefined（没有显式提供值）。
  for (const node of [rail, preview]) {
    // node.addEventListener：注册事件处理器，事件发生时才运行回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    node.addEventListener("mouseenter", () => clearTimeout(closeTimer));
    // node.addEventListener：注册事件处理器，事件发生时才运行回调。
    node.addEventListener("mouseleave", leave);
    // node.addEventListener：注册事件处理器，事件发生时才运行回调。
    node.addEventListener("focusout", leave);
  }
  // Escape dismisses a preview rather than reaching the application's stop-working shortcut.
  // document.addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
  document.addEventListener("keydown", (event) => {
    // 按条件 event.key !== "Escape" || event.isComposing || event.keyCode === 229 || preview.hid 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (event.key !== "Escape" || event.isComposing || event.keyCode === 229 || preview.hidden) return;
    // event.preventDefault：阻止浏览器默认行为，由当前处理器接管。
    event.preventDefault();
    // event.stopImmediatePropagation：调用停止ImmediatePropagation操作。
    event.stopImmediatePropagation();
    // 按条件 preview.contains(document.activeElement) 选择处理路径；不满足时继续后续分支。
    if (preview.contains(document.activeElement)) anchor?.focus({ preventScroll: true });
    // hide：调用隐藏操作。
    hide();
  }, true);
  // document.addEventListener：注册事件处理器，事件发生时才运行回调。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件。
  document.addEventListener("pointerdown", (event) => {
    // 按条件 !rail.contains(event.target) && !preview.contains(event.target) 选择处理路径；不满足时继续后续分支。
    // hide：调用隐藏操作。
    if (!rail.contains(event.target) && !preview.contains(event.target)) hide();
  });
  // marks.addEventListener：注册事件处理器，事件发生时才运行回调。
  marks.addEventListener("scroll", placePreview, { passive: true });
  // log.addEventListener：注册事件处理器，事件发生时才运行回调。
  log.addEventListener("scroll", schedule, { passive: true });
  // window.addEventListener：注册事件处理器，事件发生时才运行回调。
  window.addEventListener("resize", schedule);
  // new ResizeObserver(schedule).observe：调用通知观察器操作。
  new ResizeObserver(schedule).observe(log);
  // new MutationObserver((changes) => { if (changes.some((change) => change.target === ：调用通知观察器操作。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：changes＝待应用的变更。
  new MutationObserver((changes) => {
    // 按条件 changes.some((change) => change.target === log) 选择处理路径；不满足时继续后续分支。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：change＝change。
    // 更新 dirty；采用 true。
    if (changes.some((change) => change.target === log)) dirty = true;
    // schedule：调用schedule操作。
    schedule();
  }).observe(log, { childList: true, subtree: true, characterData: true });
  // log.addEventListener：注册事件处理器，事件发生时才运行回调。
  log.addEventListener("load", schedule, true);
  // log.addEventListener：注册事件处理器，事件发生时才运行回调。
  log.addEventListener("toggle", schedule, true);
  // schedule：调用schedule操作。
  schedule();
}
