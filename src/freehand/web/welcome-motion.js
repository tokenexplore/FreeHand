// 中文导读｜欢迎页动效：控制新会话页面的品牌与欢迎动画。
// 主流程：读取页面元素和动效偏好 → 计算时间进度 → 更新图形样式 → 页面切换时停止。
// 设计原因：尊重减少动态效果的系统偏好；动效生命周期与页面可见状态绑定，避免离开页面后仍在后台运算。
/* The welcome page of a new session comes in as the app opens: the logo as the opening animation writes it (the mark
   in one pen stroke, larger and alone, then stepping aside for the name, wiped in from the left), then the lettering
   under it, wiped in the same way.
   The page's own images stay where they are and are only hidden while a drawing over them moves; it is taken away
   once done, so what is left is exactly the still page. */
// 立即执行的初始化函数：建立独立作用域，避免临时变量污染全局。
(function welcomeMotion() {
  "use strict";
  // root：根目录或入口节点；此处为 document.documentElement。
  const root = document.documentElement;
  // texts：待合并文本集合；此处为 创建 Map 实例。
  const texts = new Map();
  // load：加载；此处为 可重复调用的函数，函数体在调用时才执行。
  // 加载：在调用或事件触发时处理下方逻辑。 参数：url＝目标 URL。
  const load = (url) => {
    // 按条件 !texts.has(url) 选择处理路径；不满足时继续后续分支。
    if (!texts.has(url)) {
      // texts.set：更新映射或指定状态。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：r＝当前记录或红色通道。
      texts.set(url, fetch(url).then((r) => (r.ok ? r.text() : Promise.reject(new Error(r.status)))));
      // texts.get(url).catch：调用catch操作。
      // 回调：在调用或事件触发时处理下方逻辑。
      texts.get(url).catch(() => texts.delete(url));
    }
    // 返回 调用 texts.get 的结果，本次函数调用到此结束。
    return texts.get(url);
  };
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
  // milliseconds: the opening animation's choreography, a little quicker, then the lettering
  // T：终端模块引用或动画分阶段时间表；具体结构由此处初值确定；此处为 按字段组织的对象。
  const T = { draw: [80, 1300], shift: [1050, 2150], still: [1300, 1900], word: [1400, 2500], line: [2150, 3250] };
  // made：已计算的图形缓存或用于生成唯一 SVG 标识的计数；此处为 0。
  let made = 0;
  /* When the animation that is playing began. The page is drawn again while it plays (a project chosen draws it at
     once and again when the project has loaded, to name it): the new page goes on from where the old one was, rather
     than going blank and starting over. */
  // playing：正在播放的欢迎动画时间状态，重绘页面时复用进度；此处为 null。
  let playing = null;

  // overlay：在调用或事件触发时处理下方逻辑。 参数：src＝来源；holder＝holder。
  function overlay(src, holder) {
    // box：创建的 DOM 展示节点，类名和文本由右侧参数确定；此处为 调用 document.createElement 的结果。
    const box = document.createElement("div");
    // the ids of the gradients and masks are the page's, not the file's: two drawings must not share them
    // tag：节点标签；此处为 "fh-w" + (++made) + "-"。
    const tag = "fh-w" + (++made) + "-";
    // 更新 box.innerHTML；采用 调用 src.replace(/fh-splash-/g, tag).replace(/id="sg"/g, `id="${tag}sg"`) .replace 的结果。
    box.innerHTML = src.replace(/fh-splash-/g, tag).replace(/id="sg"/g, `id="${tag}sg"`)
      .replace(/url\(#sg\)/g, `url(#${tag}sg)`);
    // svg：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 box.querySelector 的结果。
    const svg = box.querySelector("svg");
    // svg.removeAttribute：移除不再适用的节点属性。
    svg.removeAttribute("role");
    // svg.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    svg.setAttribute("aria-hidden", "true");
    // svg.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    svg.setAttribute("class", "welcome-motion");
    // holder.append：把子节点加入当前容器。
    holder.append(svg);
    // 返回 按字段组织的对象，本次函数调用到此结束。
    return { svg, tag };
  }

  // A soft edge running from the left uncovers *node*: what the opening animation does to the name.
  // wiper：在调用或事件触发时处理下方逻辑。 参数：svg＝svg；tag＝节点标签；node＝当前 DOM 节点；x＝当前输入值或横坐标；width＝可用显示宽度；from＝来自；to＝转为。
  function wiper(svg, tag, node, x, width, from, to) {
    // defs：defs；此处为 svg.querySelector("defs") || svg.insertBefore(document.createElementNS(svg.namespac。
    const defs = svg.querySelector("defs") || svg.insertBefore(document.createElementNS(svg.namespaceURI, "defs"),
      svg.firstChild);
    // y：纵坐标或当前行号；此处为 svg.viewBox.baseVal.y - 60。 height：显示高度；此处为 svg.viewBox.baseVal.height + 120。
    const y = svg.viewBox.baseVal.y - 60, height = svg.viewBox.baseVal.height + 120;
    // defs.insertAdjacentHTML：调用插入AdjacentHTML操作。
    defs.insertAdjacentHTML("beforeend",
      `<linearGradient id="${tag}wipe" gradientUnits="userSpaceOnUse" y1="0" y2="0">` +
      '<stop offset="0" stop-color="#fff"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>' +
      `<mask id="${tag}mask" maskUnits="userSpaceOnUse" x="${x}" y="${y}" width="${width}" height="${height}">` +
      `<rect x="${x}" y="${y}" width="${width}" height="${height}" fill="url(#${tag}wipe)"/></mask>`);
    // wipe：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 svg.querySelector 的结果。
    const wipe = svg.querySelector(`#${tag}wipe`);
    // node.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    node.setAttribute("mask", `url(#${tag}mask)`);
    // *k* from 0 to 1: the edge goes from *from* to *to*; *soft* is its width, *slide* how far the node comes from
    // 返回 可重复调用的函数，函数体在调用时才执行，本次函数调用到此结束。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：k＝遍历时的键或位置；fade＝fade；soft＝soft；slide＝slide。
    return (k, fade, soft, slide) => {
      // 更新 node.style.opacity；采用 调用 fade.toFixed 的结果。
      node.style.opacity = fade.toFixed(3);
      // node.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      node.setAttribute("transform", `translate(${((1 - k) * -slide).toFixed(2)} 0)`);
      // edge：edge；此处为 调用 lerp 的结果。
      const edge = lerp(from, to, k);
      // wipe.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      wipe.setAttribute("x1", (edge - soft).toFixed(1));
      // wipe.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      wipe.setAttribute("x2", edge.toFixed(1));
    };
  }

  /* The mark is written exactly as the opening animation writes it: the film's outline growing along its pen stroke.
     That outline is thinner than the logo's own mark and lies wholly inside it; the logo's mark comes up over it
     while the logo steps aside, so the drawing ends as the page's image and nothing changes when the image takes its
     place. */
  // logo：在调用或事件触发时处理下方逻辑。 参数：svg＝svg；tag＝节点标签；logoMark＝logo标记。
  function logo(svg, tag, logoMark) {
    // mark：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 svg.querySelector 的结果。 word：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 svg.query
    // Selector 的结果。
    const mark = svg.querySelector(".mark"), word = svg.querySelector(".word");
    // markPaths：标记路径；此处为 有序数组。 wordPath：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 word.querySelector 的结果。
    const markPaths = [...mark.querySelectorAll("path")], wordPath = word.querySelector("path");
    // pen：pen；此处为 调用 window.freehandPen 的结果。
    const pen = window.freehandPen(markPaths[0]);
    // still：still；此处为 调用 mark.cloneNode 的结果。
    const still = mark.cloneNode(true);
    // 逐项遍历 still.querySelectorAll("path")；读取成员值。
    // p：当前路径或处理对象；此处为 undefined（没有显式提供值）。
    // p.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    for (const p of still.querySelectorAll("path")) p.setAttribute("d", logoMark);
    // still.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
    still.setAttribute("class", "mark-still");
    // 更新 still.style.opacity；采用 文本 "0"。
    still.style.opacity = "0";
    // mark.after：调用之后操作。
    mark.after(still);
    // name：当前名称；此处为 调用 wiper 的结果。
    const name = wiper(svg, tag, word, 150, 820, 205, 935);  // the opening animation's own numbers
    // b：第二个操作数或当前对象；此处为 调用 mark.getBBox 的结果。 cx：cx；此处为 b.x + b.width / 2。 cy：cy；此处为 b.y + b.height / 2。
    const b = mark.getBBox(), cx = b.x + b.width / 2, cy = b.y + b.height / 2;
    // vb：vb；此处为 svg.viewBox.baseVal。 DX：DX；此处为 vb.x + vb.width / 2 - cx。 DY：DY；此处为 23.8。 GROW：GROW；此处为 1.34。
    const vb = svg.viewBox.baseVal, DX = vb.x + vb.width / 2 - cx, DY = 23.8, GROW = 1.34;
    // dark：深色；此处为 调用 matchMedia 的结果。
    const dark = matchMedia("(prefers-color-scheme: dark)");
    // penK：penK；此处为 -1。
    let penK = -1;
    // 返回 可重复调用的函数，函数体在调用时才执行，本次函数调用到此结束。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：t＝当前文本片段或时间值。
    return (t) => {
      // theme：当前主题；此处为 root.dataset.theme。 ink：ink；此处为 按 theme === "dark" || (theme !== "light" && dark.matches) 选
      // 择候选值。
      const theme = root.dataset.theme, ink = theme === "dark" || (theme !== "light" && dark.matches)
        ? "rgb(245,245,242)" : "rgb(11,11,12)";
      // wordPath.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      wordPath.setAttribute("fill", ink);
      // wordPath.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      wordPath.setAttribute("stroke", ink);
      // k：遍历时的键或位置；此处为 调用 io3 的结果。
      const k = io3(seg(t, ...T.draw));
      // 按条件 k !== penK 选择处理路径；不满足时继续后续分支。
      if (k !== penK) {
        // 更新 penK；采用 k。
        penK = k;
        // d：当前目录或记录；此处为 调用 pen.at 的结果。
        const d = pen.at(k);
        // 逐项遍历 markPaths；读取成员值。
        // p：当前路径或处理对象；此处为 undefined（没有显式提供值）。
        // p.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
        for (const p of markPaths) p.setAttribute("d", d);
      }
      // 更新 still.style.opacity；采用 调用 io3(seg(t, ...T.still)).toFixed 的结果。
      still.style.opacity = io3(seg(t, ...T.still)).toFixed(3);
      // sh：sh；此处为 1 - io3(seg(t, ...T.shift))。
      const sh = 1 - io3(seg(t, ...T.shift));
      // move：move；此处为 `translate(${(DX * sh).toFixed(2)} ${(DY * sh).toFixed(2)}) ` + `translate(${cx} ${。
      const move = `translate(${(DX * sh).toFixed(2)} ${(DY * sh).toFixed(2)}) ` +
        `translate(${cx} ${cy}) scale(${lerp(1, GROW, sh).toFixed(4)}) translate(${-cx} ${-cy})`;
      // mark.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      mark.setAttribute("transform", move);
      // still.setAttribute：设置节点属性，供布局、交互或无障碍功能读取。
      still.setAttribute("transform", move);
      // name：调用名称操作。
      name(out3(seg(t, ...T.word)), seg(t, T.word[0], T.word[0] + 350), 32, 23);
    };
  }

  // The lettering comes in as the name does, its soft edge and its slide in proportion to its size.
  // lettering：在调用或事件触发时处理下方逻辑。 参数：svg＝svg；tag＝节点标签。
  function lettering(svg, tag) {
    // shape：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 svg.querySelector 的结果。 vb：vb；此处为 svg.viewBox.baseVal。 scale：scale；此处为
    //  vb.width / 904.75。
    const shape = svg.querySelector("path"), vb = svg.viewBox.baseVal, scale = vb.width / 904.75;
    // soft：soft；此处为 32 * scale * 1.6。 line：当前一行文本；此处为 调用 wiper 的结果。
    const soft = 32 * scale * 1.6, line = wiper(svg, tag, shape, vb.x - 20, vb.width + soft + 40, vb.x,
      vb.x + vb.width + soft);
    // 返回 可重复调用的函数，函数体在调用时才执行，本次函数调用到此结束。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：t＝当前文本片段或时间值。
    return (t) => line(out3(seg(t, ...T.line)), seg(t, T.line[0], T.line[0] + 350), soft, 23 * scale);
  }

  // Returns whether it plays: never under automation or reduced motion, nor under the opening animation, which has
  // just written the logo itself.
  // 更新 window.freehandWelcomeMotion；采用 可重复调用的函数，函数体在调用时才执行。
  // freehandWelcomeMotion：在调用或事件触发时处理下方逻辑。 参数：box＝容器。
  window.freehandWelcomeMotion = function freehandWelcomeMotion(box) {
    // 按条件 navigator.webdriver || matchMedia("(prefers-reduced-motion: reduce)").matches || ro 选择处理路径；不满足时继续后续分支。
    // 返回 false，本次函数调用到此结束。
    if (navigator.webdriver || matchMedia("(prefers-reduced-motion: reduce)").matches
      || root.classList.contains("splashing") || !window.freehandPen) return false;
    // brand：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 box.querySelector 的结果。 tagline：从页面中查找的 DOM 节点，可能需要检查是否存在；此处为 调用 box.q
    // uerySelector 的结果。
    const brand = box.querySelector(".welcome-brand"), tagline = box.querySelector(".welcome-tagline");
    // 按条件 !brand 选择处理路径；不满足时继续后续分支。
    // 返回 false，本次函数调用到此结束。
    if (!brand) return false;
    // holders：holders；此处为 调用 [brand, tagline].filter 的结果。
    const holders = [brand, tagline].filter(Boolean);
    // 逐项遍历 holders；读取成员值。
    // h：会话根目录或当前句柄；此处为 undefined（没有显式提供值）。
    // h.classList.add：把成员加入去重集合。
    for (const h of holders) h.classList.add("writing");
    // over：over；此处为 false。
    let over = false;
    // settle：settle；此处为 可重复调用的函数，函数体在调用时才执行。
    // settle：在调用或事件触发时处理下方逻辑。
    const settle = () => {
      // 按条件 over 选择处理路径；不满足时继续后续分支。
      // 返回 undefined（没有显式提供值），本次函数调用到此结束。
      if (over) return;
      // 更新 over；采用 true。
      over = true;
      // 逐项遍历 holders；读取成员值。
      // h：会话根目录或当前句柄；此处为 undefined（没有显式提供值）。
      for (const h of holders) {
        // h.classList.remove：调用移除操作。
        h.classList.remove("writing");
        h.querySelector(":scope > .welcome-motion")?.remove();
      }
    };
    // end：结束位置；此处为 按 tagline 选择候选值。
    const end = tagline ? T.line[1] : Math.max(T.word[1], T.still[1]);
    // setTimeout：调用设置超时操作。
    setTimeout(settle, end + 4000);  // whatever goes wrong, the page is never left without its logo
    // Promise.all([load("/splash.svg"), load("/logo-on-light.svg"), tagline ? load("/welc：调用catch操作。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：logoSrc＝logo来源；stillSrc＝still来源；lineSrc＝行来源。
    Promise.all([load("/splash.svg"), load("/logo-on-light.svg"), tagline ? load("/welcome-tagline.svg") : null])
      .then(([logoSrc, stillSrc, lineSrc]) => {
        // 按条件 over || !box.isConnected 选择处理路径；不满足时继续后续分支。
        // 返回 调用 settle 的结果，本次函数调用到此结束。
        if (over || !box.isConnected) return settle();
        // logoMark：logo标记；此处为 stillSrc.match(/<path[^>]* d="([^"]+)"/)[1]。
        const logoMark = stillSrc.match(/<path[^>]* d="([^"]+)"/)[1];  // the first path of the logo is its mark
        // a：第一个操作数或当前对象；此处为 调用 overlay 的结果。 steps：步骤；此处为 有序数组。
        const a = overlay(logoSrc, brand), steps = [logo(a.svg, a.tag, logoMark)];
        // 按条件 lineSrc 选择处理路径；不满足时继续后续分支。
        if (lineSrc) {
          // b：第二个操作数或当前对象；此处为 调用 overlay 的结果。
          const b = overlay(lineSrc, tagline);
          // steps.push：按顺序保存新项。
          steps.push(lettering(b.svg, b.tag));
        }
        // now：当前时刻；此处为 调用 performance.now 的结果。
        const now = performance.now();
        // start：起始位置或起始状态；此处为 按 playing !== null && now - playing < end 选择候选值。
        const start = playing !== null && now - playing < end ? playing : now;
        // 更新 playing；采用 start。
        playing = start;
        // frame：帧；此处为 可重复调用的函数，函数体在调用时才执行。
        // 帧：在调用或事件触发时处理下方逻辑。 参数：now＝当前时刻。
        const frame = (now) => {
          // 按条件 over 选择处理路径；不满足时继续后续分支。
          // 返回 undefined（没有显式提供值），本次函数调用到此结束。
          if (over) return;
          // 按条件 !box.isConnected 选择处理路径；不满足时继续后续分支。
          // 返回 调用 settle 的结果，本次函数调用到此结束。
          if (!box.isConnected) return settle();
          // t：当前文本片段或时间值；此处为 now - start。
          const t = now - start;
          // 逐项遍历 steps；读取成员值。
          // step：步长；此处为 undefined（没有显式提供值）。
          // step：调用步长操作。
          for (const step of steps) step(t);
          // 按条件 t >= end 选择处理路径；不满足时继续后续分支。
          // 返回 调用 settle 的结果，本次函数调用到此结束。
          if (t >= end) return settle();
          // requestAnimationFrame：把下一次绘制安排到浏览器帧周期。
          requestAnimationFrame(frame);
        };
        // frame：调用帧操作。
        frame(now);  // the finished drawing that was just parsed must not be painted even once
      }).catch(settle);
    // 返回 true，本次函数调用到此结束。
    return true;
  };
})();
