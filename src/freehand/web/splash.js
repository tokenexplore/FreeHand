// 中文导读｜启动画面：在主界面准备期间绘制品牌启动动画，并在就绪后收尾。
// 主流程：建立动画元素 → 按帧推进绘图 → 监听应用就绪 → 停止计时与清理画面。
// 设计原因：启动动画只是加载反馈；结束时释放动画资源，避免隐藏后继续占用渲染时间。
/* The opening animation: on the page's own background, light or dark, the mark is written the way the film writes
   it, one pen stroke from the tail to the end of the bar, the name is wiped in beside it, and the whole logo then
   flies to the sidebar's logo and becomes it. Once per window: a reload in the same tab goes straight to the app.
   A click or a key cuts it short. */
// 立即执行的初始化函数：建立独立作用域，避免临时变量污染全局。
(function splash() {
  "use strict";
  // KEY：键；此处为 文本 "freehand.splashed"。
  const KEY = "freehand.splashed";
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  try {
    // 按条件 sessionStorage.getItem(KEY) 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (sessionStorage.getItem(KEY)) return;
    // sessionStorage.setItem：写入当前 origin 的浏览器存储。
    sessionStorage.setItem(KEY, "1");
  } catch { /* storage refused: show it */ }
  // nobody wants to sit through it under automation or with reduced motion
  // 按条件 navigator.webdriver || matchMedia("(prefers-reduced-motion: reduce)").matches 选择处理路径；不满足时继续后续分支。
  // 返回 undefined（没有显式提供值），本次函数调用到此结束。
  if (navigator.webdriver || matchMedia("(prefers-reduced-motion: reduce)").matches) return;

  // root：根目录或入口节点；此处为 document.documentElement。
  const root = document.documentElement;
  // overlay：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 document.createElement 的结果。
  const overlay = document.createElement("div");
  // 更新 overlay.id；采用 文本 "splash"。
  overlay.id = "splash";
  // overlay.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
  overlay.setAttribute("aria-hidden", "true");
  // document.body.prepend：调用prepend操作。
  document.body.prepend(overlay);
  // root.classList.add：把成员加入去重集合。
  root.classList.add("splashing");

  // done：是否完成或已完成对象；此处为 false。
  let done = false;
  // 收尾：在调用或事件触发时处理下方逻辑。
  function finish() {
    // 按条件 done 选择处理路径；不满足时继续后续分支。
    // 返回 undefined（没有显式提供值），本次函数调用到此结束。
    if (done) return;
    // 更新 done；采用 true。
    done = true;
    // overlay.remove：调用移除操作。
    overlay.remove();
    // root.classList.remove：调用移除操作。
    root.classList.remove("splashing");
  }
  // setTimeout：调用设置超时操作。
  setTimeout(finish, 9000);  // whatever goes wrong, the app is never left behind a blank screen

  // seg：文本片段；此处为 可重复调用的函数，函数体在调用时才执行。
  // 文本片段：在调用或事件触发时处理下方逻辑。 参数：t＝当前文本片段或时间值；a＝第一个操作数或当前对象；b＝第二个操作数或当前对象。
  const seg = (t, a, b) => Math.min(1, Math.max(0, (t - a) / (b - a)));
  // io3：io3；此处为 可重复调用的函数，函数体在调用时才执行。
  // io3：在调用或事件触发时处理下方逻辑。 参数：k＝遍历时的键或位置。
  const io3 = (k) => (k < .5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2);
  // out3：out3；此处为 可重复调用的函数，函数体在调用时才执行。
  // out3：在调用或事件触发时处理下方逻辑。 参数：k＝遍历时的键或位置。
  const out3 = (k) => 1 - Math.pow(1 - k, 3);
  // lerp：lerp；此处为 可重复调用的函数，函数体在调用时才执行。
  // 计算线性插值，使位置或颜色能随进度平滑变化。 参数：a＝第一个操作数或当前对象；b＝第二个操作数或当前对象；k＝遍历时的键或位置。
  const lerp = (a, b, k) => a + (b - a) * k;

  // milliseconds, after the film's 28.0 to 31.0 s, then the flight to the sidebar
  // T：终端模块引用或动画分阶段时间表；具体结构由此处初值确定；此处为 按字段组织的对象。
  const T = { draw: [100, 1600], shift: [1300, 2600], word: [1700, 3000], move: [3300, 4150] };

  // fetch("/splash.svg").then((r) => (r.ok ? r.text() : Promise.reject(new Error(r.stat：调用catch操作。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：r＝当前记录或红色通道。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：src＝来源。
  fetch("/splash.svg").then((r) => (r.ok ? r.text() : Promise.reject(new Error(r.status)))).then((src) => {
    // 更新 overlay.innerHTML；采用 src。
    overlay.innerHTML = src;
    // svg：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 overlay.querySelector 的结果。 mark：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 svg.qu
    // erySelector 的结果。 word：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 svg.querySelector 的结果。
    const svg = overlay.querySelector("svg"), mark = svg.querySelector(".mark"), word = svg.querySelector(".word");
    // markPaths：标记路径；此处为 有序数组。 wordPath：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 word.querySelector 的结果。
    const markPaths = [...mark.querySelectorAll("path")], wordPath = word.querySelector("path");
    // MARK_D：标记D；此处为 调用 markPaths[0].getAttribute 的结果。
    const MARK_D = markPaths[0].getAttribute("d");
    // the name is uncovered from the left by a soft edge, as in the film
    // defs：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 svg.querySelector 的结果。
    const defs = svg.querySelector("defs");
    // defs.insertAdjacentHTML：调用插入AdjacentHTML操作。
    defs.insertAdjacentHTML("beforeend",
      '<linearGradient id="fh-splash-wipe" gradientUnits="userSpaceOnUse" y1="0" y2="0">' +
      '<stop offset="0" stop-color="#fff"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>' +
      '<mask id="fh-splash-mask" maskUnits="userSpaceOnUse" x="150" y="-60" width="820" height="380">' +
      '<rect x="150" y="-60" width="820" height="380" fill="url(#fh-splash-wipe)"/></mask>');
    // wipe：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 defs.querySelector 的结果。
    const wipe = defs.querySelector("#fh-splash-wipe");
    // word.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    word.setAttribute("mask", "url(#fh-splash-mask)");

    // PEN：PEN；此处为 调用 window.freehandPen 的结果。
    const PEN = window.freehandPen(markPaths[0]);  // pen.js: the mark grows along its one pen stroke
    // penK：penK；此处为 -1。
    let penK = -1;
    // 绘制标记：在调用或事件触发时处理下方逻辑。 参数：k＝遍历时的键或位置。
    function drawMark(k) {
      // 按条件 k === penK 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (k === penK) return;
      // 更新 penK；采用 k。
      penK = k;
      // d：当前目录或记录；此处为 按 k < 1 选择候选值。
      const d = k < 1 ? PEN.at(k) : MARK_D;
      // 逐项遍历 markPaths；读取成员值。
      // p：当前路径或处理对象；此处为 undefined（没有显式提供值）。
      // p.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      for (const p of markPaths) p.setAttribute("d", d);
    }

    // While it is written the mark stands alone in the middle, larger; it then steps aside for the name.
    // box：容器；此处为 调用 mark.getBBox 的结果。 cx：cx；此处为 box.x + box.width / 2。 cy：cy；此处为 box.y + box.height / 2。
    const box = mark.getBBox(), cx = box.x + box.width / 2, cy = box.y + box.height / 2;
    // vb：vb；此处为 svg.viewBox.baseVal。 DX：DX；此处为 vb.x + vb.width / 2 - cx。 DY：DY；此处为 23.8。 GROW：GROW；此处为 1.34。
    const vb = svg.viewBox.baseVal, DX = vb.x + vb.width / 2 - cx, DY = 23.8, GROW = 1.34;
    /* The name in the ink of the logo for the theme the page is in, the one the sidebar's logo has too, looked at every
       frame: the theme can be put on the page after the animation has begun (a page that came without it), and the
       background, a variable of the theme, changes with it at once. */
    // DARK：深色；此处为 调用 matchMedia 的结果。
    const DARK = matchMedia("(prefers-color-scheme: dark)");
    // painted：painted；此处为 文本 ""。
    let painted = "";
    // ink：在调用或事件触发时处理下方逻辑。
    function ink() {
      // theme：当前主题；此处为 root.dataset.theme。 dark：深色；此处为 theme === "dark" || (theme !== "light" && DARK.matches)。
      const theme = root.dataset.theme, dark = theme === "dark" || (theme !== "light" && DARK.matches);
      // c：当前字符或组件；此处为 按 dark 选择候选值。
      const c = dark ? "rgb(245,245,242)" : "rgb(11,11,12)";
      // 按条件 c === painted 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (c === painted) return;
      // 更新 painted；采用 c。
      painted = c;
      // wordPath.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      wordPath.setAttribute("fill", c);
      // wordPath.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      wordPath.setAttribute("stroke", c);
    }
    // flight：当前正在发送的同步请求，避免重复并发提交；此处为 null。
    let flight = null;  // where the sidebar's logo is, measured once the flight starts

    // flightPlan：在调用或事件触发时处理下方逻辑。
    function flightPlan() {
      // side：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 document.getElementById 的结果。
      const side = document.getElementById("side");
      // img：img；此处为 调用 [...document.querySelectorAll("#side .logo img")].find 的结果。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：el＝用于创建 DOM 节点的辅助函数。
      const img = [...document.querySelectorAll("#side .logo img")].find((el) => el.offsetWidth > 0);
      // from：来自；此处为 调用 svg.getBoundingClientRect 的结果。
      const from = svg.getBoundingClientRect();
      // 按条件 !img || !side || side.getAttribute("aria-hidden") === "true" 选择处理路径；不满足时继续后续分支。
      // 返回 按字段组织的对象，本次函数调用到此结束。
      if (!img || !side || side.getAttribute("aria-hidden") === "true") return { from, to: null };
      // to：转为；此处为 调用 img.getBoundingClientRect 的结果。
      const to = img.getBoundingClientRect();
      // seen：已经遇到的标识集合；此处为 to.width > 0 && to.right > 0 && to.left < innerWidth && to.bottom > 0 && to.top < i。
      const seen = to.width > 0 && to.right > 0 && to.left < innerWidth && to.bottom > 0 && to.top < innerHeight;
      // 返回 按字段组织的对象，本次函数调用到此结束。
      return { from, to: seen ? to : null };
    }

    // start：起始位置或起始状态；此处为 调用 performance.now 的结果。
    let start = performance.now();
    // 帧：在调用或事件触发时处理下方逻辑。 参数：now＝当前时刻。
    function frame(now) {
      // 按条件 done 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (done) return;
      // t：当前文本片段或时间值；此处为 now - start。
      const t = now - start;
      // ink：调用ink操作。
      ink();
      // drawMark：调用绘制标记操作。
      drawMark(io3(seg(t, ...T.draw)));
      // sh：sh；此处为 1 - io3(seg(t, ...T.shift))。
      const sh = 1 - io3(seg(t, ...T.shift));
      // mark.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      mark.setAttribute("transform", `translate(${(DX * sh).toFixed(2)} ${(DY * sh).toFixed(2)}) ` +
        `translate(${cx} ${cy}) scale(${lerp(1, GROW, sh).toFixed(4)}) translate(${-cx} ${-cy})`);
      // kw：kw；此处为 调用 out3 的结果。
      const kw = out3(seg(t, ...T.word));
      // 更新 word.style.opacity；采用 调用 seg(t, T.word[0], T.word[0] + 400).toFixed 的结果。
      word.style.opacity = seg(t, T.word[0], T.word[0] + 400).toFixed(3);
      // word.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      word.setAttribute("transform", `translate(${((1 - kw) * -23).toFixed(2)} 0)`);
      // edge：edge；此处为 调用 lerp 的结果。
      const edge = lerp(205, 935, kw);  // from just before the name to past its end, the soft edge 32 units wide
      // wipe.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      wipe.setAttribute("x1", (edge - 32).toFixed(1));
      // wipe.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      wipe.setAttribute("x2", edge.toFixed(1));

      // 按条件 t >= T.move[0] 选择处理路径；不满足时继续后续分支。
      if (t >= T.move[0]) {
        // 按条件 !flight 选择处理路径；不满足时继续后续分支。
        if (!flight) {
          // 更新 flight；采用 调用 flightPlan 的结果。
          flight = flightPlan();
          // 更新 overlay.style.pointerEvents；采用 文本 "none"。
          overlay.style.pointerEvents = "none";  // the app answers as soon as the logo leaves
        }
        // k：遍历时的键或位置；此处为 调用 io3 的结果。 from：来自；此处为 flight。 to：转为；此处为 flight。
        const k = io3(seg(t, ...T.move)), { from, to } = flight;
        // 按条件 to 选择处理路径；不满足时继续后续分支。
        if (to) {
          // s：当前字符串或状态对象；此处为 调用 lerp 的结果。
          const s = lerp(1, to.width / from.width, k);
          // 更新 svg.style.transform；采用 `translate(${lerp(0, to.left - from.left, k).toFixed(2)}px,` + `${lerp(0, to
          // .top - 。
          svg.style.transform = `translate(${lerp(0, to.left - from.left, k).toFixed(2)}px,` +
            `${lerp(0, to.top - from.top, k).toFixed(2)}px) scale(${s.toFixed(5)})`;
        } else {
          // 更新 svg.style.opacity；采用 调用 (1 - k).toFixed 的结果。
          svg.style.opacity = (1 - k).toFixed(3);
          // 更新 svg.style.transform；采用 按变量插值得到的文本。
          svg.style.transform = `scale(${lerp(1, .94, k).toFixed(4)})`;
        }
        // veil：veil；此处为 (1 - out3(seg(t, T.move[0] + 50, T.move[1]))) * 100。
        const veil = (1 - out3(seg(t, T.move[0] + 50, T.move[1]))) * 100;
        // 更新 overlay.style.backgroundColor；采用 按变量插值得到的文本。
        overlay.style.backgroundColor = `color-mix(in srgb, var(--bg) ${veil.toFixed(1)}%, transparent)`;
        // 按条件 t >= T.move[1] 选择处理路径；不满足时继续后续分支。
        // finish：调用收尾操作。
        // 返回 undefined（没有显式提供值），本次函数调用到此结束。
        if (t >= T.move[1]) { finish(); return; }
      }
      // requestAnimationFrame：把下一次绘制安排到浏览器帧周期。
      requestAnimationFrame(frame);
    }
    // a click or a key skips to the flight, with the logo complete
    // skip：skip；此处为 可重复调用的函数，函数体在调用时才执行。
    // skip：在调用或事件触发时处理下方逻辑。
    const skip = () => {
      // t：当前文本片段或时间值；此处为 performance.now() - start。
      const t = performance.now() - start;
      // 按条件 t < T.move[0] 选择处理路径；不满足时继续后续分支。
      // 更新 start；采用 performance.now() - T.move[0]。
      if (t < T.move[0]) start = performance.now() - T.move[0];
    };
    // overlay.addEventListener：注册事件处理器，事件发生时才运行回调。
    overlay.addEventListener("pointerdown", skip);
    // addEventListener：注册事件处理器，事件发生时才运行回调。
    addEventListener("keydown", skip, { once: true });
    // 更新 start；采用 调用 performance.now 的结果。
    start = performance.now();
    // frame：调用帧操作。
    frame(start);  // the finished mark that was just parsed must not be painted even once
  }).catch(finish);
})();
