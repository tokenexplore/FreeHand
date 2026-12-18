// 中文导读｜浏览器终端屏幕模型：用网格单元模拟终端颜色、光标、滚动区和 ANSI 控制序列。
// 主流程：输入字节转字符 → 状态机解析控制序列 → 修改屏幕网格 → render 将网格绘制成 DOM。
// 设计原因：屏幕模型不依赖 DOM，便于独立验证；显示列数单独处理中文等宽字符，不能直接当作字符串长度。
// A terminal screen for the integrated shell: enough of xterm (colours, cursor movement, scroll regions, the
// alternate screen, wide characters) for shells, git, test runners and full-screen programs like less, vim or htop.
// Plain JavaScript with no dependency, like the rest of the page. The screen model has no DOM in it, so it is
// tested on its own; render() draws it.
// 立即执行的初始化函数：建立独立作用域，避免临时变量污染全局。
(() => {
  // BASE16：ANSI 基础 16 色调色板；此处为 有序数组。
  const BASE16 = ["#1e1e1e", "#cd3131", "#0dbc79", "#e5e510", "#2472c8", "#bc3fbc", "#11a8cd", "#e5e5e5",
    "#666666", "#f14c4c", "#23d18b", "#f5f543", "#3b8eea", "#d670d6", "#29b8db", "#ffffff"];
  // palette：调色板；此处为 可重复调用的函数，函数体在调用时才执行。
  // 调色板：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
  const palette = (n) => {
    // 按条件 n < 16 选择处理路径；不满足时继续后续分支。
    // 返回 BASE16[n]，本次函数调用到此结束。
    if (n < 16) return BASE16[n];
    // 按条件 n < 232 选择处理路径；不满足时继续后续分支。
    if (n < 232) {
      // v：遍历时对应的值；此处为 有序数组。 i：当前遍历位置；此处为 n - 16。
      const v = [0, 95, 135, 175, 215, 255], i = n - 16;
      // 返回 按变量插值得到的文本，本次函数调用到此结束。
      return `rgb(${v[Math.floor(i / 36)]},${v[Math.floor(i / 6) % 6]},${v[i % 6]})`;
    }
    // g：当前分组或绿色通道；此处为 8 + (n - 232) * 10。
    const g = 8 + (n - 232) * 10;
    // 返回 按变量插值得到的文本，本次函数调用到此结束。
    return `rgb(${g},${g},${g})`;
  };
  // the characters that take two columns: CJK, Hangul, fullwidth forms and most emoji
  // wide：wide；此处为 可重复调用的函数，函数体在调用时才执行。
  // wide：在调用或事件触发时处理下方逻辑。 参数：code＝状态码、代码文本或错误代号。
  const wide = (code) => code >= 0x1100 && (code <= 0x115f || code === 0x2329 || code === 0x232a
    || (code >= 0x2e80 && code <= 0xa4cf && code !== 0x303f) || (code >= 0xac00 && code <= 0xd7a3)
    || (code >= 0xf900 && code <= 0xfaff) || (code >= 0xfe30 && code <= 0xfe4f) || (code >= 0xff00 && code <= 0xff60)
    || (code >= 0xffe0 && code <= 0xffe6) || (code >= 0x1f300 && code <= 0x1f64f) || (code >= 0x1f900 &&
      code <= 0x1f9ff)
    || (code >= 0x20000 && code <= 0x3fffd));
  // blank：blank；此处为 可重复调用的函数，函数体在调用时才执行。
  // blank：在调用或事件触发时处理下方逻辑。 参数：attr＝终端当前字符样式。
  const blank = (attr) => ({ ch: " ", attr });
  // PLAIN：默认字符属性；冻结后可安全地供多个单元共享；此处为 调用 Object.freeze 的结果。
  const PLAIN = Object.freeze({ fg: null, bg: null, bold: false, dim: false, italic: false, underline: false,
    inverse: false });

  // Screen：把屏幕状态和操作放在同一个对象中；构造器建立实例字段。
  class Screen {
    // function Object() { [native code] }。 参数：rows＝屏幕行数或展示行集合；cols＝屏幕列数；respond＝向 PTY 发送终端查询响应的回调。
    // 回调：在调用或事件触发时处理下方逻辑。
    // this.cols：屏幕列数；采用 cols。
    constructor(rows = 24, cols = 80, respond = () => {}) {
      // this.respond：向 PTY 发送终端查询响应的回调；采用 respond。
      this.respond = respond;                 // what the terminal answers (cursor position, device attributes)
      // this.scrollbackMax：scrollback最大；采用 3000。
      this.scrollbackMax = 3000;
      // this.rows：屏幕行数或展示行集合；采用 rows。
      this.rows = rows; this.cols = cols;
      // this.reset：调用重置操作。
      this.reset();
    }
    // 重置：在调用或事件触发时处理下方逻辑。
    // this.y：纵坐标或当前行号；采用 0。
    // this.pendingWrap：待处理包装；采用 false。
    // this.bottom：bottom；采用 this.rows - 1。
    // this.appCursor：app光标；采用 false。
    // this.bracketedPaste：bracketed粘贴；采用 false。
    // this.params：调用参数；采用 文本 ""。
    // this.osc：osc；采用 文本 ""。
    reset() {
      // this.attr：终端当前字符样式；采用 PLAIN。
      this.attr = PLAIN;
      // this.main：主入口；采用 调用 this.grid 的结果。
      this.main = this.grid(this.rows);
      // this.alt：alt；采用 null。
      this.alt = null;
      // this.lines：文本行集合；采用 this.main。
      this.lines = this.main;
      // this.scrollback：终端滚动历史；采用 空数组。
      this.scrollback = [];
      // this.x：当前输入值或横坐标；采用 0。
      this.x = 0; this.y = 0; this.pendingWrap = false;
      // this.top：top；采用 0。
      this.top = 0; this.bottom = this.rows - 1;
      // this.saved：保存的状态或已匹配的候选记录；采用 按字段组织的对象。
      this.saved = { x: 0, y: 0, attr: PLAIN };
      // this.cursorVisible：光标可见；采用 true。
      this.cursorVisible = true; this.appCursor = false; this.bracketedPaste = false;
      // this.state：当前状态；采用 文本 "text"。
      this.state = "text"; this.params = ""; this.osc = "";
      // this.title：界面标题；采用 文本 ""。
      this.title = "";
      // this.version：版本；采用 (this.version || 0) + 1。
      this.version = (this.version || 0) + 1;
    }
    // 网格：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度。
    // 返回 调用 Array.from 的结果，本次函数调用到此结束。
    // 回调：在调用或事件触发时处理下方逻辑。
    grid(n) { return Array.from({ length: n }, () => this.row()); }
    // 行：在调用或事件触发时处理下方逻辑。
    // 返回 调用 Array.from 的结果，本次函数调用到此结束。
    // 回调：在调用或事件触发时处理下方逻辑。
    row() { return Array.from({ length: this.cols }, () => blank(PLAIN)); }
    // resize：在调用或事件触发时处理下方逻辑。 参数：rows＝屏幕行数或展示行集合；cols＝屏幕列数。
    // 更新 cols；采用 调用 Math.max 的结果。
    // fit：调用适配操作。
    // 按条件 this.alt 选择处理路径；不满足时继续后续分支。
    // adjust：调用adjust操作。
    // this.top：top；采用 0。
    // this.bottom：bottom；采用 rows - 1。
    // this.y：纵坐标或当前行号；采用 调用 Math.min 的结果。
    // this.pendingWrap：待处理包装；采用 false。
    resize(rows, cols) {
      // 更新 rows；采用 调用 Math.max 的结果。
      rows = Math.max(2, rows | 0); cols = Math.max(10, cols | 0);
      // 按条件 rows === this.rows && cols === this.cols 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (rows === this.rows && cols === this.cols) return;
      // fit：适配；此处为 可重复调用的函数，函数体在调用时才执行。
      // 适配：在调用或事件触发时处理下方逻辑。 参数：lines＝文本行集合。
      const fit = (lines) => {
        // 逐项遍历 lines；读取成员值。
        // line：当前一行文本；此处为 undefined（没有显式提供值）。
        for (const line of lines) {
          // 按条件 line.length > cols 选择处理路径；不满足时继续后续分支。
          // 更新 line.length；采用 cols。
          if (line.length > cols) line.length = cols;
          // 在 line.length < cols 成立期间持续处理；循环体负责推进状态。
          // line.push：按顺序保存新项。
          while (line.length < cols) line.push(blank(PLAIN));
        }
      };
      // this.cols：屏幕列数；采用 cols。
      this.cols = cols;
      // fit：调用适配操作。
      fit(this.main); fit(this.scrollback); if (this.alt) fit(this.alt);
      // adjust：adjust；此处为 可重复调用的函数，函数体在调用时才执行。
      // adjust：在调用或事件触发时处理下方逻辑。 参数：lines＝文本行集合；isMain＝判断是否主入口。
      const adjust = (lines, isMain) => {
        // 在 lines.length > rows 成立期间持续处理；循环体负责推进状态。
        while (lines.length > rows) {
          // keep the cursor's line in sight: the lines above it go to the scrollback first
          // 按条件 this.lines === lines && this.y > 0 选择处理路径；不满足时继续后续分支。
          // lines.pop：调用pop操作。
          if (this.lines === lines && this.y > 0) {
            // gone：移除内容；此处为 调用 lines.shift 的结果。
            const gone = lines.shift();
            // 按条件 isMain 选择处理路径；不满足时继续后续分支。
            // this.scrollback.push：按顺序保存新项。
            if (isMain) this.scrollback.push(gone);
            // this.y：纵坐标或当前行号；采用 1。
            this.y -= 1;
          } else lines.pop();
        }
        // 在 lines.length < rows 成立期间持续处理；循环体负责推进状态。
        while (lines.length < rows) {
          // 按条件 isMain && this.lines === lines && this.scrollback.length 选择处理路径；不满足时继续后续分支。
          // lines.unshift：调用unshift操作。
          // 推进 this.y 的计数，使后续判断使用最新状态。
          // lines.push：按顺序保存新项。
          if (isMain && this.lines === lines &&
            this.scrollback.length) { lines.unshift(this.scrollback.pop()); this.y++; }
          else lines.push(this.row());
        }
      };
      // adjust：调用adjust操作。
      adjust(this.main, true); if (this.alt) adjust(this.alt, false);
      // this.rows：屏幕行数或展示行集合；采用 rows。
      this.rows = rows; this.top = 0; this.bottom = rows - 1;
      // this.x：当前输入值或横坐标；采用 调用 Math.min 的结果。
      this.x = Math.min(this.x, cols - 1); this.y = Math.min(this.y, rows - 1); this.pendingWrap = false;
      // 推进 this.version 的计数，使后续判断使用最新状态。
      this.version++;
    }
    // scrollUp：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度；top＝top；bottom＝bottom。
    scrollUp(n = 1, top = this.top, bottom = this.bottom) {
      // 按初始化、条件、递增顺序循环：i < n；逐次推进到边界。
      // i：当前遍历位置；此处为 0。
      for (let i = 0; i < n; i++) {
        // gone：移除内容；此处为 this.lines.splice(top, 1)[0]。
        const gone = this.lines.splice(top, 1)[0];
        // 按条件 this.lines === this.main && top === 0 选择处理路径；不满足时继续后续分支。
        if (this.lines === this.main && top === 0) {
          // this.scrollback.push：按顺序保存新项。
          this.scrollback.push(gone);
          // 按条件 this.scrollback.length > this.scrollbackMax 选择处理路径；不满足时继续后续分支。
          // this.scrollback.shift：调用shift操作。
          if (this.scrollback.length > this.scrollbackMax) this.scrollback.shift();
        }
        // this.lines.splice：调用splice操作。
        // 回调：在调用或事件触发时处理下方逻辑。
        this.lines.splice(bottom, 0, this.row().map(() => blank(this.bgOnly())));
      }
    }
    // scrollDown：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度；top＝top；bottom＝bottom。
    scrollDown(n = 1, top = this.top, bottom = this.bottom) {
      // 按初始化、条件、递增顺序循环：i < n；逐次推进到边界。
      // i：当前遍历位置；此处为 0。
      for (let i = 0; i < n; i++) {
        // this.lines.splice：调用splice操作。
        this.lines.splice(bottom, 1);
        // this.lines.splice：调用splice操作。
        // 回调：在调用或事件触发时处理下方逻辑。
        this.lines.splice(top, 0, this.row().map(() => blank(this.bgOnly())));
      }
    }
    // bg仅保留：在调用或事件触发时处理下方逻辑。
    // 返回 按 this.attr.bg === null 选择候选值，本次函数调用到此结束。
    bgOnly() { return this.attr.bg === null ? PLAIN : { ...PLAIN, bg: this.attr.bg }; }
    // 换行：在调用或事件触发时处理下方逻辑。
    newline() {
      // 按条件 this.y === this.bottom 选择处理路径；不满足时继续后续分支。
      // this.scrollUp：调用scrollUp操作。
      // 按条件 this.y < this.rows - 1 选择处理路径；不满足时继续后续分支。
      // 推进 this.y 的计数，使后续判断使用最新状态。
      if (this.y === this.bottom) this.scrollUp();
      else if (this.y < this.rows - 1) this.y++;
    }
    // put：在调用或事件触发时处理下方逻辑。 参数：ch＝当前字符。
    put(ch) {
      // code：状态码、代码文本或错误代号；此处为 调用 ch.codePointAt 的结果。 width：可用显示宽度；此处为 按 wide(code) 选择候选值。
      const code = ch.codePointAt(0), width = wide(code) ? 2 : 1;
      // 按条件 this.pendingWrap || this.x + width > this.cols 选择处理路径；不满足时继续后续分支。
      if (this.pendingWrap || this.x + width > this.cols) {
        // 按条件 this.pendingWrap || this.x + width > this.cols 选择处理路径；不满足时继续后续分支。
        // this.x：当前输入值或横坐标；采用 0。
        // this.newline：调用换行操作。
        if (this.pendingWrap || this.x + width > this.cols) { this.x = 0; this.newline(); }
        // this.pendingWrap：待处理包装；采用 false。
        this.pendingWrap = false;
      }
      // line：当前一行文本；此处为 this.lines[this.y]。
      const line = this.lines[this.y];
      // 更新 line[this.x]；采用 按字段组织的对象。
      line[this.x] = { ch, attr: this.attr };
      // 按条件 width === 2 && this.x + 1 < this.cols 选择处理路径；不满足时继续后续分支。
      // 更新 line[this.x + 1]；采用 按字段组织的对象。
      if (width === 2 && this.x + 1 < this.cols) line[this.x + 1] = { ch: "", attr: this.attr };
      // this.x：当前输入值或横坐标；采用 width。
      this.x += width;
      // 按条件 this.x >= this.cols 选择处理路径；不满足时继续后续分支。
      // this.x：当前输入值或横坐标；采用 this.cols - 1。
      // this.pendingWrap：待处理包装；采用 true。
      if (this.x >= this.cols) { this.x = this.cols - 1; this.pendingWrap = true; }
    }
    // 写入：在调用或事件触发时处理下方逻辑。 参数：data＝本次读写的数据。
    write(data) {
      // 逐项遍历 String(data)；读取成员值。
      // ch：当前字符；此处为 undefined（没有显式提供值）。
      // this.step：调用步长操作。
      for (const ch of String(data)) this.step(ch);
      // 推进 this.version 的计数，使后续判断使用最新状态。
      this.version++;
    }
    // 步长：在调用或事件触发时处理下方逻辑。 参数：ch＝当前字符。
    step(ch) {
      // state：当前状态；此处为 this.state。
      const state = this.state;
      // 按条件 state === "esc" 选择处理路径；不满足时继续后续分支。
      // 返回 调用 this.escape 的结果，本次函数调用到此结束。
      if (state === "esc") return this.escape(ch);
      // 按条件 state === "csi" 选择处理路径；不满足时继续后续分支。
      if (state === "csi") {
        // 按条件 /[0-9;?>=!:<]/.test(ch) 选择处理路径；不满足时继续后续分支。
        // this.params：调用参数；采用 ch。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        if (/[0-9;?>=!:<]/.test(ch)) { this.params += ch; return; }
        // 按条件 ch >= " " && ch <= "/" 选择处理路径；不满足时继续后续分支。
        // this.params：调用参数；采用 ch。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        if (ch >= " " && ch <= "/") { this.params += ch; return; }   // intermediate bytes, as in CSI ! p
        // this.state：当前状态；采用 文本 "text"。
        this.state = "text";
        // 返回 调用 this.csi 的结果，本次函数调用到此结束。
        return this.csi(ch, this.params);
      }
      // 按条件 state === "osc" 选择处理路径；不满足时继续后续分支。
      if (state === "osc") {
        // 按条件 ch === "\x07" 选择处理路径；不满足时继续后续分支。
        // this.endOsc：调用结束Osc操作。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        if (ch === "\x07") { this.endOsc(); return; }
        // 按条件 ch === "\x1b" 选择处理路径；不满足时继续后续分支。
        // this.state：当前状态；采用 文本 "osc-esc"。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        if (ch === "\x1b") { this.state = "osc-esc"; return; }
        // 按条件 this.osc.length < 4000 选择处理路径；不满足时继续后续分支。
        // this.osc：osc；采用 ch。
        if (this.osc.length < 4000) this.osc += ch;
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        return;
      }
      // 按条件 state === "osc-esc" 选择处理路径；不满足时继续后续分支。
      // this.endOsc：调用结束Osc操作。
      // 按条件 ch !== "\\" 选择处理路径；不满足时继续后续分支。
      // this.step：调用步长操作。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (state === "osc-esc") { this.endOsc(); if (ch !== "\\") this.step(ch); return; }
      // 按条件 state === "charset" 选择处理路径；不满足时继续后续分支。
      // this.state：当前状态；采用 文本 "text"。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (state === "charset") { this.state = "text"; return; }
      // 根据 ch 分派不同协议标记或操作类型。
      // 更新 this.pendingWrap；采用 false。
      // this.newline：调用换行操作。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      switch (ch) {
        // this.state：当前状态；采用 文本 "esc"。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        case "\x1b": this.state = "esc"; return;
        // this.x：当前输入值或横坐标；采用 0。
        // this.pendingWrap：待处理包装；采用 false。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        case "\r": this.x = 0; this.pendingWrap = false; return;
        case "\n": case "\x0b": case "\x0c": this.pendingWrap = false; this.newline(); return;
        // 按条件 this.x > 0 选择处理路径；不满足时继续后续分支。
        // 推进 this.x 的计数，使后续判断使用最新状态。
        // 更新 this.pendingWrap；采用 false。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        case "\b": if (this.x > 0) this.x--; this.pendingWrap = false; return;
        // 更新 this.x；采用 调用 Math.min 的结果。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        case "\t": this.x = Math.min(this.cols - 1, (Math.floor(this.x / 8) + 1) * 8); return;
        case "\x07": case "\x00": case "\x0e": case "\x0f": return;
        default:
          // 按条件 ch < " " || ch === "\x7f" 选择处理路径；不满足时继续后续分支。
          // 返回 undefined（没有显式提供值），本次函数调用到此结束。
          if (ch < " " || ch === "\x7f") return;
          // this.put：调用put操作。
          this.put(ch);
      }
    }
    // 结束Osc：在调用或事件触发时处理下方逻辑。
    // this.state：当前状态；采用 文本 "text"。
    endOsc() {
      // code：状态码、代码文本或错误代号；此处为 调用 this.osc.split 的结果。 rest：剩余待处理内容；此处为 调用 this.osc.split 的结果。
      const [code, ...rest] = this.osc.split(";");
      // 按条件 code === "0" || code === "2" 选择处理路径；不满足时继续后续分支。
      // this.title：界面标题；采用 调用 rest.join 的结果。
      if (code === "0" || code === "2") this.title = rest.join(";");
      // this.osc：osc；采用 文本 ""。
      this.osc = ""; this.state = "text";
    }
    // 转义：在调用或事件触发时处理下方逻辑。 参数：ch＝当前字符。
    escape(ch) {
      // this.state：当前状态；采用 文本 "text"。
      this.state = "text";
      // 根据 ch 分派不同协议标记或操作类型。
      // 更新 this.state；采用 文本 "charset"。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      switch (ch) {
        // 更新 this.state；采用 文本 "csi"。
        // this.params：调用参数；采用 文本 ""。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        case "[": this.state = "csi"; this.params = ""; return;
        // 更新 this.state；采用 文本 "osc"。
        // this.osc：osc；采用 文本 ""。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        case "]": this.state = "osc"; this.osc = ""; return;
        case "(": case ")": case "*": case "+": this.state = "charset"; return;
        // this.saved：保存的状态或已匹配的候选记录；采用 按字段组织的对象。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        case "7": this.saved = { x: this.x, y: this.y, attr: this.attr }; return;
        // 更新 { x: this.x, y: this.y, attr: this.attr }；采用 this.saved。
        // this.pendingWrap：待处理包装；采用 false。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        case "8": ({ x: this.x, y: this.y, attr: this.attr } = this.saved); this.pendingWrap = false; return;
        // this.newline：调用换行操作。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        case "D": this.newline(); return;
        // this.x：当前输入值或横坐标；采用 0。
        // this.newline：调用换行操作。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        case "E": this.x = 0; this.newline(); return;
        // 按条件 this.y === this.top 选择处理路径；不满足时继续后续分支。
        // this.scrollDown：调用scrollDown操作。
        // 按条件 this.y > 0 选择处理路径；不满足时继续后续分支。
        // 推进 this.y 的计数，使后续判断使用最新状态。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        case "M": if (this.y === this.top) this.scrollDown(); else if (this.y > 0) this.y--; return;
        // this.reset：调用重置操作。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        case "c": this.reset(); return;
        default:
      }
    }
    // 清空：在调用或事件触发时处理下方逻辑。 参数：line＝当前一行文本；from＝来自；to＝转为。
    clear(line, from, to) {
      // 按初始化、条件、递增顺序循环：i < to；逐次推进到边界。
      // i：当前遍历位置；此处为 from。
      // 更新 line[i]；采用 调用 blank 的结果。
      for (let i = from; i < to; i++) line[i] = blank(this.bgOnly());
    }
    // csi：在调用或事件触发时处理下方逻辑。 参数：final＝最终值；raw＝尚未解析或规范化的原始输入。
    csi(final, raw) {
      // priv：priv；此处为 调用 raw.startsWith 的结果。
      const priv = raw.startsWith("?");
      // args：解析后的参数；此处为 调用 raw.replace(/^[?>=!]/, "").split(";").map 的结果。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：v＝遍历时对应的值。
      const args = raw.replace(/^[?>=!]/, "").split(";").map((v) => parseInt(v, 10));
      // n：数量或长度；此处为 可重复调用的函数，函数体在调用时才执行。
      // n：在调用或事件触发时处理下方逻辑。 参数：i＝当前遍历位置；d＝当前目录或记录。
      const n = (i = 0, d = 1) => (Number.isFinite(args[i]) && args[i] > 0 ? args[i] : d);
      // line：当前一行文本；此处为 this.lines[this.y]。
      const line = this.lines[this.y];
      // this.pendingWrap：待处理包装；采用 false。
      this.pendingWrap = false;
      // 根据 final 分派不同协议标记或操作类型。
      // 更新 this.y；采用 调用 Math.min 的结果。
      // 结束当前循环或 switch 分支。
      // this.x：当前输入值或横坐标；采用 调用 Math.min 的结果。
      // 更新 this.x；采用 调用 Math.min 的结果。
      // 按条件 priv 选择处理路径；不满足时继续后续分支。
      // this.mode：调用mode操作。
      switch (final) {
        // this.y：纵坐标或当前行号；采用 调用 Math.max 的结果。
        // 结束当前循环或 switch 分支。
        case "A": this.y = Math.max(this.y < this.top ? 0 : this.top, this.y - n()); break;
        case "B": case "e": this.y = Math.min(this.y > this.bottom ? this.rows - 1 : this.bottom, this.y + n()); break;
        case "C": case "a": this.x = Math.min(this.cols - 1, this.x + n()); break;
        // 更新 this.x；采用 调用 Math.max 的结果。
        // 结束当前循环或 switch 分支。
        case "D": this.x = Math.max(0, this.x - n()); break;
        // 更新 this.x；采用 0。
        // 更新 this.y；采用 调用 Math.min 的结果。
        // 结束当前循环或 switch 分支。
        case "E": this.x = 0; this.y = Math.min(this.rows - 1, this.y + n()); break;
        // 更新 this.x；采用 0。
        // 更新 this.y；采用 调用 Math.max 的结果。
        // 结束当前循环或 switch 分支。
        case "F": this.x = 0; this.y = Math.max(0, this.y - n()); break;
        case "G": case "`": this.x = Math.min(this.cols - 1, n() - 1); break;
        // 更新 this.y；采用 调用 Math.min 的结果。
        // 结束当前循环或 switch 分支。
        case "d": this.y = Math.min(this.rows - 1, n() - 1); break;
        case "H": case "f": this.y = Math.min(this.rows - 1, n(0) - 1); this.x = Math.min(this.cols - 1,
          n(1) - 1); break;
        case "J": {
          // mode：当前处理模式；此处为 args[0] || 0。
          const mode = args[0] || 0;
          // 按条件 mode === 0 选择处理路径；不满足时继续后续分支。
          // this.clear：清空已处理状态。
          // 按初始化、条件、递增顺序循环：r < this.rows；逐次推进到边界。
          // r：当前记录或红色通道；此处为 this.y + 1。
          // 按条件 mode === 1 选择处理路径；不满足时继续后续分支。
          // 按初始化、条件、递增顺序循环：r < this.y；逐次推进到边界。
          // r：当前记录或红色通道；此处为 0。
          // 按条件 mode === 2 || mode === 3 选择处理路径；不满足时继续后续分支。
          if (mode === 0) { this.clear(line, this.x,
            this.cols); for (let r = this.y + 1; r < this.rows; r++) this.clear(this.lines[r], 0, this.cols); }
          else if (mode === 1) { this.clear(line, 0,
            this.x + 1); for (let r = 0; r < this.y; r++) this.clear(this.lines[r], 0, this.cols); }
          else if (mode === 2 || mode === 3) {
            // 按初始化、条件、递增顺序循环：r < this.rows；逐次推进到边界。
            // r：当前记录或红色通道；此处为 0。
            // this.clear：清空已处理状态。
            for (let r = 0; r < this.rows; r++) this.clear(this.lines[r], 0, this.cols);
            // 按条件 mode === 3 选择处理路径；不满足时继续后续分支。
            // this.scrollback：终端滚动历史；采用 空数组。
            if (mode === 3) this.scrollback = [];
          }
          // 结束当前循环或 switch 分支。
          break;
        }
        case "K": {
          // mode：当前处理模式；此处为 args[0] || 0。
          const mode = args[0] || 0;
          // 按条件 mode === 0 选择处理路径；不满足时继续后续分支。
          // this.clear：清空已处理状态。
          // 按条件 mode === 1 选择处理路径；不满足时继续后续分支。
          if (mode === 0) this.clear(line, this.x, this.cols);
          else if (mode === 1) this.clear(line, 0, this.x + 1);
          else this.clear(line, 0, this.cols);
          // 结束当前循环或 switch 分支。
          break;
        }
        // 按条件 this.y >= this.top && this.y <= this.bottom 选择处理路径；不满足时继续后续分支。
        // this.scrollDown：调用scrollDown操作。
        // 结束当前循环或 switch 分支。
        case "L": if (this.y >= this.top && this.y <= this.bottom) this.scrollDown(n(), this.y, this.bottom); break;
        // 按条件 this.y >= this.top && this.y <= this.bottom 选择处理路径；不满足时继续后续分支。
        // this.scrollUp：调用scrollUp操作。
        // 结束当前循环或 switch 分支。
        case "M": if (this.y >= this.top && this.y <= this.bottom) this.scrollUp(n(), this.y, this.bottom); break;
        // line.splice：调用splice操作。
        // 结束当前循环或 switch 分支。
        case "P": line.splice(this.x, Math.min(n(), this.cols - this.x));
          // 在 line.length < this.cols 成立期间持续处理；循环体负责推进状态。
          // line.push：按顺序保存新项。
          while (line.length < this.cols) line.push(blank(this.bgOnly())); break;
        // 按初始化、条件、递增顺序循环：i < n() && this.x < this.cols；逐次推进到边界。
        // i：当前遍历位置；此处为 0。
        // line.splice：调用splice操作。
        // 结束当前循环或 switch 分支。
        case "@": for (let i = 0; i < n() && this.x < this.cols; i++) line.splice(this.x, 0, blank(this.bgOnly()));
          // 更新 line.length；采用 this.cols。
          line.length = this.cols; break;
        // this.clear：清空已处理状态。
        // 结束当前循环或 switch 分支。
        case "X": this.clear(line, this.x, Math.min(this.cols, this.x + n())); break;
        // this.scrollUp：调用scrollUp操作。
        // 结束当前循环或 switch 分支。
        case "S": this.scrollUp(n()); break;
        // this.scrollDown：调用scrollDown操作。
        // 结束当前循环或 switch 分支。
        case "T": this.scrollDown(n()); break;
        case "r": {
          // top：top；此处为 n(0) - 1。 bottom：bottom；此处为 (Number.isFinite(args[1]) && args[1] > 0 ? args[1] : this.rows
          // ) - 1。
          const top = n(0) - 1, bottom = (Number.isFinite(args[1]) && args[1] > 0 ? args[1] : this.rows) - 1;
          // 按条件 top < bottom && bottom < this.rows 选择处理路径；不满足时继续后续分支。
          // this.top：top；采用 top。
          // this.bottom：bottom；采用 bottom。
          // this.x：当前输入值或横坐标；采用 0。
          // this.y：纵坐标或当前行号；采用 0。
          if (top < bottom && bottom < this.rows) { this.top = top; this.bottom = bottom; this.x = 0; this.y = 0; }
          // 结束当前循环或 switch 分支。
          break;
        }
        // this.saved：保存的状态或已匹配的候选记录；采用 按字段组织的对象。
        // 结束当前循环或 switch 分支。
        case "s": this.saved = { x: this.x, y: this.y, attr: this.attr }; break;
        // 更新 { x: this.x, y: this.y, attr: this.attr }；采用 this.saved。
        // 结束当前循环或 switch 分支。
        case "u": ({ x: this.x, y: this.y, attr: this.attr } = this.saved); break;
        // this.sgr：调用sgr操作。
        // 结束当前循环或 switch 分支。
        case "m": this.sgr(raw === "" ? [0] : args); break;
        // 按条件 args[0] === 6 选择处理路径；不满足时继续后续分支。
        // this.respond：调用respond操作。
        // 按条件 args[0] === 5 选择处理路径；不满足时继续后续分支。
        // 结束当前循环或 switch 分支。
        case "n": if (args[0] === 6) this.respond(`\x1b[${this.y + 1};${this.x + 1}R`);
          else if (args[0] === 5) this.respond("\x1b[0n"); break;
        // 按条件 !raw.startsWith(">") 选择处理路径；不满足时继续后续分支。
        // this.respond：调用respond操作。
        // 结束当前循环或 switch 分支。
        case "c": if (!raw.startsWith(">")) this.respond("\x1b[?1;2c"); break;
        case "h": case "l": if (priv) this.mode(args, final === "h"); break;
        default:
      }
    }
    // mode：在调用或事件触发时处理下方逻辑。 参数：args＝解析后的参数；on＝响应。
    mode(args, on) {
      // 逐项遍历 args；读取成员值。
      // m：当前元数据或正则匹配结果；此处为 undefined（没有显式提供值）。
      for (const m of args) {
        // 按条件 m === 25 选择处理路径；不满足时继续后续分支。
        // this.cursorVisible：光标可见；采用 on。
        // 按条件 m === 1 选择处理路径；不满足时继续后续分支。
        // this.appCursor：app光标；采用 on。
        // 按条件 m === 2004 选择处理路径；不满足时继续后续分支。
        // this.bracketedPaste：bracketed粘贴；采用 on。
        // 按条件 m === 1049 || m === 1047 || m === 47 选择处理路径；不满足时继续后续分支。
        if (m === 25) this.cursorVisible = on;
        else if (m === 1) this.appCursor = on;
        else if (m === 2004) this.bracketedPaste = on;
        else if (m === 1049 || m === 1047 || m === 47) {
          // 按条件 on && !this.alt 选择处理路径；不满足时继续后续分支。
          // this.lines：文本行集合；采用 this.alt。
          // this.bottom：bottom；采用 this.rows - 1。
          // 按条件 !on && this.alt 选择处理路径；不满足时继续后续分支。
          // this.lines：文本行集合；采用 this.main。
          if (on && !this.alt) {
            // 按条件 m === 1049 选择处理路径；不满足时继续后续分支。
            // this.saved：保存的状态或已匹配的候选记录；采用 按字段组织的对象。
            if (m === 1049) this.saved = { x: this.x, y: this.y, attr: this.attr };
            // this.alt：alt；采用 调用 this.grid 的结果。
            this.alt = this.grid(this.rows); this.lines = this.alt;
            // this.top：top；采用 0。
            this.top = 0; this.bottom = this.rows - 1;
          } else if (!on && this.alt) {
            // this.alt：alt；采用 null。
            this.alt = null; this.lines = this.main;
            // this.top：top；采用 0。
            this.top = 0; this.bottom = this.rows - 1;
            // 按条件 m === 1049 选择处理路径；不满足时继续后续分支。
            // 更新 { x: this.x, y: this.y, attr: this.attr }；采用 this.saved。
            if (m === 1049) ({ x: this.x, y: this.y, attr: this.attr } = this.saved);
          }
        }
      }
    }
    // sgr：在调用或事件触发时处理下方逻辑。 参数：args＝解析后的参数。
    sgr(args) {
      // a：第一个操作数或当前对象；此处为 按字段组织的对象。
      const a = { ...this.attr };
      // 按初始化、条件、递增顺序循环：i < args.length；逐次推进到边界。
      // i：当前遍历位置；此处为 0。
      for (let i = 0; i < args.length; i++) {
        // v：遍历时对应的值；此处为 按 Number.isFinite(args[i]) 选择候选值。
        const v = Number.isFinite(args[i]) ? args[i] : 0;
        // 按条件 v === 0 选择处理路径；不满足时继续后续分支。
        // Object.assign：调用assign操作。
        // 按条件 v === 1 选择处理路径；不满足时继续后续分支。
        // 更新 a.bold；采用 true。
        // 按条件 v === 2 选择处理路径；不满足时继续后续分支。
        // 更新 a.dim；采用 true。
        // 按条件 v === 3 选择处理路径；不满足时继续后续分支。
        // 更新 a.italic；采用 true。
        // 按条件 v === 4 选择处理路径；不满足时继续后续分支。
        // 更新 a.underline；采用 true。
        // 按条件 v === 7 选择处理路径；不满足时继续后续分支。
        // 更新 a.inverse；采用 true。
        // 按条件 v === 22 选择处理路径；不满足时继续后续分支。
        // 更新 a.bold；采用 false。
        // 更新 a.dim；采用 false。
        // 按条件 v === 23 选择处理路径；不满足时继续后续分支。
        // 更新 a.italic；采用 false。
        // 按条件 v === 24 选择处理路径；不满足时继续后续分支。
        // 更新 a.underline；采用 false。
        // 按条件 v === 27 选择处理路径；不满足时继续后续分支。
        // 更新 a.inverse；采用 false。
        // 按条件 v >= 30 && v <= 37 选择处理路径；不满足时继续后续分支。
        // 更新 a.fg；采用 调用 palette 的结果。
        // 按条件 v >= 90 && v <= 97 选择处理路径；不满足时继续后续分支。
        // 按条件 v === 39 选择处理路径；不满足时继续后续分支。
        // 更新 a.fg；采用 null。
        // 按条件 v >= 40 && v <= 47 选择处理路径；不满足时继续后续分支。
        // 更新 a.bg；采用 调用 palette 的结果。
        // 按条件 v >= 100 && v <= 107 选择处理路径；不满足时继续后续分支。
        // 按条件 v === 49 选择处理路径；不满足时继续后续分支。
        // 更新 a.bg；采用 null。
        // 按条件 v === 38 || v === 48 选择处理路径；不满足时继续后续分支。
        if (v === 0) Object.assign(a, PLAIN);
        else if (v === 1) a.bold = true;
        else if (v === 2) a.dim = true;
        else if (v === 3) a.italic = true;
        else if (v === 4) a.underline = true;
        else if (v === 7) a.inverse = true;
        else if (v === 22) { a.bold = false; a.dim = false; }
        else if (v === 23) a.italic = false;
        else if (v === 24) a.underline = false;
        else if (v === 27) a.inverse = false;
        else if (v >= 30 && v <= 37) a.fg = palette(v - 30);
        else if (v >= 90 && v <= 97) a.fg = palette(v - 90 + 8);
        else if (v === 39) a.fg = null;
        else if (v >= 40 && v <= 47) a.bg = palette(v - 40);
        else if (v >= 100 && v <= 107) a.bg = palette(v - 100 + 8);
        else if (v === 49) a.bg = null;
        else if (v === 38 || v === 48) {
          // key：查找键；此处为 按 v === 38 选择候选值。
          const key = v === 38 ? "fg" : "bg";
          // 按条件 args[i + 1] === 5 && Number.isFinite(args[i + 2]) 选择处理路径；不满足时继续后续分支。
          // 更新 a[key]；采用 调用 palette 的结果。
          // 更新 i；采用 2。
          // 按条件 args[i + 1] === 2 选择处理路径；不满足时继续后续分支。
          // 更新 i；采用 4。
          if (args[i + 1] === 5 && Number.isFinite(args[i + 2])) { a[key] = palette(args[i + 2] & 255); i += 2; }
          else if (args[i + 1] === 2) {
            // r：当前记录或红色通道；此处为 调用 [args[i + 2], args[i + 3], args[i + 4]].map 的结果。 g：当前分组或绿色通道；此处为 调用 [args[i + 2],
            //  args[i + 3], args[i + 4]].map 的结果。 b：第二个操作数或当前对象；此处为 调用 [args[i + 2], args[i + 3], args[i + 4]].map
            //  的结果。
            // 回调：在调用或事件触发时处理下方逻辑。 参数：c＝当前字符或组件。
            const [r, g, b] = [args[i + 2], args[i + 3], args[i + 4]].map((c) => (Number.isFinite(c) ? c & 255 : 0));
            // 更新 a[key]；采用 按变量插值得到的文本。
            a[key] = `rgb(${r},${g},${b})`; i += 4;
          }
        }
      }
      // this.attr：终端当前字符样式；采用 调用 Object.freeze 的结果。
      this.attr = Object.freeze(a);
    }
    // the visible text, for tests and for copying the screen
    // 文本：在调用或事件触发时处理下方逻辑。 参数：withScrollback＝附带Scrollback。
    text(withScrollback = false) {
      // rows：屏幕行数或展示行集合；此处为 按 withScrollback && this.lines === this.main 选择候选值。
      const rows = withScrollback && this.lines === this.main ? [...this.scrollback, ...this.lines] : this.lines;
      // 返回 调用 rows.map((l) => l.map((c) => c.ch).join("").replace(/\s+$/, "")).join("\n").replace 的结果，本次函数调用到此结束。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：l＝l。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：c＝当前字符或组件。
      return rows.map((l) => l.map((c) => c.ch).join("").replace(/\s+$/, "")).join("\n").replace(/\n+$/, "");
    }
    // the screen as HTML-free rows of runs: [{text, style}] per line, the cursor marked
    // runs：在调用或事件触发时处理下方逻辑。 参数：withScrollback＝附带Scrollback。
    runs(withScrollback = true) {
      // lines：文本行集合；此处为 按 withScrollback && this.lines === this.main 选择候选值。
      const lines = withScrollback && this.lines === this.main ? [...this.scrollback, ...this.lines] : this.lines;
      // offset：偏移；此处为 lines.length - this.rows。
      const offset = lines.length - this.rows;
      // 返回 调用 lines.map 的结果，本次函数调用到此结束。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：line＝当前一行文本；r＝当前记录或红色通道。
      return lines.map((line, r) => {
        // out：逐步构建的输出；此处为 空数组。
        const out = [];
        // line.forEach：调用用于Each操作。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：cell＝显示单元；c＝当前字符或组件。
        line.forEach((cell, c) => {
          // 按条件 cell.ch === "" 选择处理路径；不满足时继续后续分支。
          // 返回 undefined（没有显式提供值），本次函数调用到此结束。
          if (cell.ch === "") return;
          // cursor：光标；此处为 this.cursorVisible && r - offset === this.y && c === this.x。
          const cursor = this.cursorVisible && r - offset === this.y && c === this.x;
          // style：样式定义；此处为 调用 styleOf 的结果。
          const style = styleOf(cell.attr, cursor);
          // last：最后一项或上次状态；此处为 out[out.length - 1]。
          const last = out[out.length - 1];
          // 按条件 last && last.style === style && !cursor && !last.cursor 选择处理路径；不满足时继续后续分支。
          // 更新 last.text；采用 cell.ch。
          // out.push：按顺序保存新项。
          if (last && last.style === style && !cursor && !last.cursor) last.text += cell.ch;
          else out.push({ text: cell.ch, style, cursor });
        });
        // 返回 out，本次函数调用到此结束。
        return out;
      });
    }
  }

  // 样式所属：在调用或事件触发时处理下方逻辑。 参数：a＝第一个操作数或当前对象；cursor＝光标。
  function styleOf(a, cursor) {
    // fg：fg；此处为 a.fg。 bg：bg；此处为 a.bg。
    let fg = a.fg, bg = a.bg;
    // 按条件 a.inverse !== cursor 选择处理路径；不满足时继续后续分支。
    // f：当前文件句柄或回调；此处为 fg。
    // 更新 fg；采用 bg || "var(--term-bg)"。
    // 更新 bg；采用 f || "var(--term-fg)"。
    if (a.inverse !== cursor) { const f = fg; fg = bg || "var(--term-bg)"; bg = f || "var(--term-fg)"; }
    // parts：拆分后的内容片段；此处为 空数组。
    const parts = [];
    // 按条件 fg 选择处理路径；不满足时继续后续分支。
    // parts.push：按顺序保存新项。
    if (fg) parts.push(`color:${fg}`);
    // 按条件 bg 选择处理路径；不满足时继续后续分支。
    // parts.push：按顺序保存新项。
    if (bg) parts.push(`background:${bg}`);
    // 按条件 a.bold 选择处理路径；不满足时继续后续分支。
    // parts.push：按顺序保存新项。
    if (a.bold) parts.push("font-weight:700");
    // 按条件 a.dim 选择处理路径；不满足时继续后续分支。
    // parts.push：按顺序保存新项。
    if (a.dim) parts.push("opacity:.65");
    // 按条件 a.italic 选择处理路径；不满足时继续后续分支。
    // parts.push：按顺序保存新项。
    if (a.italic) parts.push("font-style:italic");
    // 按条件 a.underline 选择处理路径；不满足时继续后续分支。
    // parts.push：按顺序保存新项。
    if (a.underline) parts.push("text-decoration:underline");
    // 返回 调用 parts.join 的结果，本次函数调用到此结束。
    return parts.join(";");
  }

  // Keys as a terminal sends them.
  // 键输入：在调用或事件触发时处理下方逻辑。 参数：event＝当前事件；screen＝屏幕。
  function keyInput(event, screen) {
    // 按条件 event.metaKey || event.isComposing 选择处理路径；不满足时继续后续分支。
    // 返回 文本 ""，本次函数调用到此结束。
    if (event.metaKey || event.isComposing) return "";
    // app：终端或网页应用实例；此处为 screen && screen.appCursor。
    const app = screen && screen.appCursor;
    // arrows：arrows；此处为 按字段组织的对象。
    const arrows = { ArrowUp: "A", ArrowDown: "B", ArrowRight: "C", ArrowLeft: "D", Home: "H", End: "F" };
    // keys：键集合；此处为 按字段组织的对象。
    const keys = { Enter: "\r", Backspace: "\x7f", Tab: event.shiftKey ? "\x1b[Z" : "\t", Escape: "\x1b",
      Delete: "\x1b[3~", PageUp: "\x1b[5~", PageDown: "\x1b[6~", Insert: "\x1b[2~",
      F1: "\x1bOP", F2: "\x1bOQ", F3: "\x1bOR", F4: "\x1bOS", F5: "\x1b[15~", F6: "\x1b[17~", F7: "\x1b[18~",
      F8: "\x1b[19~", F9: "\x1b[20~", F10: "\x1b[21~", F11: "\x1b[23~", F12: "\x1b[24~" };
    // value：当前待处理的值；此处为 按 arrows[event.key] 选择候选值。
    let value = arrows[event.key] ? (app ? "\x1bO" : "\x1b[") + arrows[event.key]
      : keys[event.key] || (event.key.length === 1 || /^\p{L}$/u.test(event.key) ? event.key : "");
    // 按条件 event.ctrlKey && !event.altKey 选择处理路径；不满足时继续后续分支。
    if (event.ctrlKey && !event.altKey) {
      // k：遍历时的键或位置；此处为 event.key。
      const k = event.key;
      // 按条件 /^[a-z]$/i.test(k) 选择处理路径；不满足时继续后续分支。
      // 更新 value；采用 调用 String.fromCharCode 的结果。
      // 按条件 k === " " || k === "@" 选择处理路径；不满足时继续后续分支。
      // 更新 value；采用 文本 "\x00"。
      // 按条件 k === "[" 选择处理路径；不满足时继续后续分支。
      // 更新 value；采用 文本 "\x1b"。
      // 按条件 k === "\\" 选择处理路径；不满足时继续后续分支。
      // 更新 value；采用 文本 "\x1c"。
      // 按条件 k === "]" 选择处理路径；不满足时继续后续分支。
      // 更新 value；采用 文本 "\x1d"。
      // 按条件 k === "/" || k === "_" 选择处理路径；不满足时继续后续分支。
      // 更新 value；采用 文本 "\x1f"。
      if (/^[a-z]$/i.test(k)) value = String.fromCharCode(k.toUpperCase().charCodeAt(0) - 64);
      else if (k === " " || k === "@") value = "\x00";
      else if (k === "[") value = "\x1b";
      else if (k === "\\") value = "\x1c";
      else if (k === "]") value = "\x1d";
      else if (k === "/" || k === "_") value = "\x1f";
    }
    // 按条件 event.altKey && value && !event.ctrlKey 选择处理路径；不满足时继续后续分支。
    // 更新 value；采用 "\x1b" + value。
    if (event.altKey && value && !event.ctrlKey) value = "\x1b" + value;
    // 返回 value，本次函数调用到此结束。
    return value;
  }

  // Draws a Screen into an element: one div per line, spans per run of the same look. Only lines that changed are
  // written again.
  // 渲染：在调用或事件触发时处理下方逻辑。 参数：screen＝屏幕；node＝当前 DOM 节点。
  function render(screen, node) {
    // atEnd：位置结束；此处为 node.scrollHeight - node.scrollTop - node.clientHeight < 30。
    const atEnd = node.scrollHeight - node.scrollTop - node.clientHeight < 30;
    // lines：文本行集合；此处为 调用 screen.runs 的结果。
    const lines = screen.runs(true);
    // 在 node.childElementCount > lines.length 成立期间持续处理；循环体负责推进状态。
    // node.lastElementChild.remove：调用移除操作。
    while (node.childElementCount > lines.length) node.lastElementChild.remove();
    // 在 node.childElementCount < lines.length 成立期间持续处理；循环体负责推进状态。
    // node.append：把子节点加入当前容器。
    while (node.childElementCount < lines.length) node.append(document.createElement("div"));
    // lines.forEach：调用用于Each操作。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：runs＝runs；i＝当前遍历位置。
    lines.forEach((runs, i) => {
      // key：查找键；此处为 调用 JSON.stringify 的结果。
      const key = JSON.stringify(runs);
      // div：div；此处为 node.children[i]。
      const div = node.children[i];
      // 按条件 div._key === key 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (div._key === key) return;
      // 更新 div._key；采用 key。
      div._key = key;
      // div.replaceChildren：替换容器内容，避免旧节点残留。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：run＝运行。
      div.replaceChildren(...runs.map((run) => {
        // 按条件 !run.style && !run.cursor 选择处理路径；不满足时继续后续分支。
        // 返回 调用 document.createTextNode 的结果，本次函数调用到此结束。
        if (!run.style && !run.cursor) return document.createTextNode(run.text);
        // span：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 document.createElement 的结果。
        const span = document.createElement("span");
        // 更新 span.textContent；采用 run.text。
        span.textContent = run.text;
        // 按条件 run.style 选择处理路径；不满足时继续后续分支。
        // 更新 span.style.cssText；采用 run.style。
        if (run.style) span.style.cssText = run.style;
        // 按条件 run.cursor 选择处理路径；不满足时继续后续分支。
        // 更新 span.className；采用 文本 "cursor"。
        if (run.cursor) span.className = "cursor";
        // 返回 span，本次函数调用到此结束。
        return span;
      }));
      // 按条件 !runs.length 选择处理路径；不满足时继续后续分支。
      // div.append：把子节点加入当前容器。
      if (!runs.length) div.append(document.createTextNode(" "));
    });
    // 按条件 atEnd 选择处理路径；不满足时继续后续分支。
    // 更新 node.scrollTop；采用 node.scrollHeight。
    if (atEnd) node.scrollTop = node.scrollHeight;
  }

  // api：API；此处为 按字段组织的对象。
  const api = { Screen, keyInput, render, wide };
  // 按条件 typeof module !== "undefined" 选择处理路径；不满足时继续后续分支。
  // 更新 module.exports；采用 api。
  // 更新 globalThis.FreehandTerminal；采用 api。
  if (typeof module !== "undefined") module.exports = api;
  else globalThis.FreehandTerminal = api;
})();
