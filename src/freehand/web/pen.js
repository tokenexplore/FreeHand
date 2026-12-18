// 中文导读｜笔画动画：计算并绘制品牌笔画的几何轨迹。
// 主流程：接收路径和动画进度 → 计算采样位置与笔宽 → 绘制当前笔画。
// 设计原因：几何计算独立于欢迎页调度，多个动画可以共用同一条品牌笔画而不重复路径数据。
/* A filled outline written as one pen stroke, for the opening animation (splash.js) and the welcome page
   (welcome-motion.js). An outline that is one stroke runs out along one edge from the tail to the tip and back along
   the other; pairing the two edges point by point gives the stroke in order, so it can grow along itself.
   freehandPen(path) takes a path element holding one closed outline and returns { length, at(k) }: at(k) is the path
   data of the stroke written to the fraction k, with a round nib at its leading edge. */
// 立即执行的初始化函数：建立独立作用域，避免临时变量污染全局。
(function pen() {
  "use strict";
  // made：已计算的图形缓存或用于生成唯一 SVG 标识的计数；此处为 创建 Map 实例。
  const made = new Map();  // the same outline drawn again (each new welcome page) is not worked out again

  /* The outline's points, *step* apart along it. Worked out here from the path data, which takes a few milliseconds:
     the browser's getPointAtLength, asked once per point, takes the better part of a second for the logo. Absolute
     M, L, Q, C and Z are what the drawings use; anything else is left to the browser. */
  // 解析 SVG 曲线并采样，避免逐点调用浏览器路径测量导致卡顿。 参数：d＝当前目录或记录；step＝步长。
  function outline(d, step) {
    // tokens：token；此处为 d.match(/[A-Za-z]|-?(?:\d+\.?\d*|\.\d+)(?:e-?\d+)?/g) || []。
    const tokens = d.match(/[A-Za-z]|-?(?:\d+\.?\d*|\.\d+)(?:e-?\d+)?/g) || [];
    // fine：将曲线细分得到的短线段顶点；此处为 空数组。
    const fine = [];  // the outline as short straight pieces
    // at：当前处理位置或索引；此处为 0。 cmd：待启动命令；此处为 文本 ""。 x：当前输入值或横坐标；此处为 0。 y：纵坐标或当前行号；此处为 0。 x0：当前子路径起点横坐标；此处为 0。 y0：当前子路径起
    // 点纵坐标；此处为 0。
    let at = 0, cmd = "", x = 0, y = 0, x0 = 0, y0 = 0;
    // num：num；此处为 可重复调用的函数，函数体在调用时才执行。
    // num：在调用或事件触发时处理下方逻辑。
    const num = () => +tokens[at++];
    // 在 at < tokens.length 成立期间持续处理；循环体负责推进状态。
    while (at < tokens.length) {
      // 按条件 /[A-Za-z]/.test(tokens[at]) 选择处理路径；不满足时继续后续分支。
      // 更新 cmd；采用 tokens[at++]。
      if (/[A-Za-z]/.test(tokens[at])) cmd = tokens[at++];
      // 按条件 cmd === "M" 选择处理路径；不满足时继续后续分支。
      // 更新 y；采用 y0 = num()。
      // fine.push：按顺序保存新项。
      // 更新 cmd；采用 文本 "L"。
      // 按条件 cmd === "L" 选择处理路径；不满足时继续后续分支。
      // 更新 x；采用 调用 num 的结果。
      // 更新 y；采用 调用 num 的结果。
      // 按条件 cmd === "Q" || cmd === "C" 选择处理路径；不满足时继续后续分支。
      // 更新 y；采用 ey。
      // 按条件 cmd === "Z" || cmd === "z" 选择处理路径；不满足时继续后续分支。
      // 更新 x；采用 x0。
      // 更新 y；采用 y0。
      // 更新 cmd；采用 文本 ""。
      // 返回 null，本次函数调用到此结束。
      if (cmd === "M") {
        // 按条件 fine.length 选择处理路径；不满足时继续后续分支。
        // 返回 null，本次函数调用到此结束。
        if (fine.length) return null;  // one outline only
        // 更新 x；采用 x0 = num()。
        x = x0 = num(); y = y0 = num(); fine.push([x, y]); cmd = "L";
      } else if (cmd === "L") { x = num(); y = num(); fine.push([x, y]); }
      else if (cmd === "Q" || cmd === "C") {
        // c：当前字符或组件；此处为 按 cmd === "Q" 选择候选值。 ex：曲线终点横坐标；此处为 调用 num 的结果。 ey：曲线终点纵坐标；此处为 调用 num 的结果。
        const c = cmd === "Q" ? [num(), num()] : [num(), num(), num(), num()], ex = num(), ey = num();
        // pts：pts；此处为 调用 [[x, y], ...(cmd === "Q" ? [c] : [[c[0], c[1]], [c[2], c[3]]]), [ex, ey]].map 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。 参数：q＝当前查询或队列。
        const pts = [[x, y], ...(cmd === "Q" ? [c] : [[c[0], c[1]], [c[2], c[3]]]), [ex, ey]].map((q) => q.flat());
        // 按初始化、条件、递增顺序循环：i <= 16；逐次推进到边界。
        // i：当前遍历位置；此处为 1。
        for (let i = 1; i <= 16; i++) {  // de Casteljau, sixteen pieces a curve
          // q：当前查询或队列；此处为 调用 pts.map 的结果。
          // 回调：在调用或事件触发时处理下方逻辑。 参数：v＝遍历时对应的值。
          let q = pts.map((v) => v.slice());
          // 在 q.length > 1 成立期间持续处理；循环体负责推进状态。
          // 更新 q；采用 调用 q.slice(1).map 的结果。
          // 回调：在调用或事件触发时处理下方逻辑。 参数：v＝遍历时对应的值；j＝内层遍历位置。
          while (q.length > 1) q = q.slice(1).map((v, j) => [lerp(q[j][0], v[0], i / 16), lerp(q[j][1], v[1], i / 16)]);
          // fine.push：按顺序保存新项。
          fine.push(q[0]);
        }
        // 更新 x；采用 ex。
        x = ex; y = ey;
      } else if (cmd === "Z" || cmd === "z") { fine.push([x0, y0]); x = x0; y = y0; cmd = ""; }
      else return null;
    }
    // 按条件 fine.length < 3 选择处理路径；不满足时继续后续分支。
    // 返回 null，本次函数调用到此结束。
    if (fine.length < 3) return null;
    // lens：到每个顶点的累计长度；此处为 有序数组。
    const lens = [0];
    // 按初始化、条件、递增顺序循环：i < fine.length；逐次推进到边界。
    // i：当前遍历位置；此处为 1。
    for (let i = 1; i < fine.length; i++)
      // lens.push：按顺序保存新项。
      lens.push(lens[i - 1] + Math.hypot(fine[i][0] - fine[i - 1][0], fine[i][1] - fine[i - 1][1]));
    // L：轮廓总长度；此处为 lens[lens.length - 1]。 N：轮廓采样点数量；此处为 调用 Math.max 的结果。 P：按长度均匀采样的轮廓点数组；此处为 空数组。
    const L = lens[lens.length - 1], N = Math.max(8, Math.ceil(L / step)), P = [];
    // 按初始化、条件、递增顺序循环：i < N；逐次推进到边界。
    // j：内层遍历位置；此处为 1。
    for (let i = 0, j = 1; i < N; i++) {
      // want：want；此处为 i * L / N。
      const want = i * L / N;
      // 在 j < lens.length - 1 && lens[j] < want 成立期间持续处理；循环体负责推进状态。
      // 推进 j 的计数，使后续判断使用最新状态。
      while (j < lens.length - 1 && lens[j] < want) j++;
      // k：遍历时的键或位置；此处为 (want - lens[j - 1]) / (lens[j] - lens[j - 1] || 1)。
      const k = (want - lens[j - 1]) / (lens[j] - lens[j - 1] || 1);
      // P.push：按顺序保存新项。
      P.push([lerp(fine[j - 1][0], fine[j][0], k), lerp(fine[j - 1][1], fine[j][1], k)]);
    }
    // 返回 P，本次函数调用到此结束。
    return P;
  }
  // lerp：lerp；此处为 可重复调用的函数，函数体在调用时才执行。
  // 计算线性插值，使位置或颜色能随进度平滑变化。 参数：a＝第一个操作数或当前对象；b＝第二个操作数或当前对象；k＝遍历时的键或位置。
  const lerp = (a, b, k) => a + (b - a) * k;
  // 对不支持的路径写法采用浏览器测量作为回退。 参数：path＝文件或资源路径；step＝步长。
  function slowly(path, step) {
    // L：轮廓总长度；此处为 调用 path.getTotalLength 的结果。 N：轮廓采样点数量；此处为 调用 Math.max 的结果。 P：按长度均匀采样的轮廓点数组；此处为 空数组。
    const L = path.getTotalLength(), N = Math.max(8, Math.ceil(L / step)), P = [];
    // 按初始化、条件、递增顺序循环：i < N；逐次推进到边界。
    // i：当前遍历位置；此处为 0。
    // q：当前查询或队列；此处为 调用 path.getPointAtLength 的结果。
    // P.push：按顺序保存新项。
    for (let i = 0; i < N; i++) { const q = path.getPointAtLength(i * L / N); P.push([q.x, q.y]); }
    // 返回 P，本次函数调用到此结束。
    return P;
  }

  // the points of an outline, for whoever needs its size or its turn without a pen (null: ask the browser)
  // 更新 window.freehandOutline；采用 outline。
  window.freehandOutline = outline;

  // 更新 window.freehandPen；采用 可重复调用的函数，函数体在调用时才执行。
  // 把轮廓两侧按动态规划配对，生成可按进度增长的笔画。 参数：path＝文件或资源路径；step＝步长。
  window.freehandPen = function freehandPen(path, step = .5) {
    // whole：完整内容；此处为 调用 path.getAttribute 的结果。 key：查找键；此处为 step + " " + whole。
    const whole = path.getAttribute("d"), key = step + " " + whole;
    // 按条件 made.has(key) 选择处理路径；不满足时继续后续分支。
    // 返回 调用 made.get 的结果，本次函数调用到此结束。
    if (made.has(key)) return made.get(key);
    // P：按长度均匀采样的轮廓点数组；此处为 outline(whole, step) || slowly(path, step)。 N：轮廓采样点数量；此处为 P.length。
    const P = outline(whole, step) || slowly(path, step), N = P.length;
    // iS：轮廓最左端点的索引；此处为 0。 iE：轮廓最右端点的索引；此处为 0。
    let iS = 0, iE = 0;  // the two caps: the leftmost and the rightmost point of the outline
    // P.forEach：调用用于Each操作。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：q＝当前查询或队列；i＝当前遍历位置。
    // 按条件 q[0] < P[iS][0] 选择处理路径；不满足时继续后续分支。
    // 更新 iS；采用 i。
    // 按条件 q[0] > P[iE][0] 选择处理路径；不满足时继续后续分支。
    // 更新 iE；采用 i。
    P.forEach((q, i) => { if (q[0] < P[iS][0]) iS = i; if (q[0] > P[iE][0]) iE = i; });
    // A：轮廓的一侧边缘点数组；此处为 空数组。 B：轮廓的另一侧边缘点数组；此处为 空数组。
    const A = [], B = [];
    // 按初始化、条件、递增顺序循环：undefined；逐次推进到边界。
    // i：当前遍历位置；此处为 iS。
    // A.push：按顺序保存新项。
    // 按条件 i === iE 选择处理路径；不满足时继续后续分支。
    // 结束当前循环或 switch 分支。
    for (let i = iS; ; i = (i + 1) % N) { A.push(P[i]); if (i === iE) break; }
    // 按初始化、条件、递增顺序循环：undefined；逐次推进到边界。
    // B.push：按顺序保存新项。
    // 按条件 i === iE 选择处理路径；不满足时继续后续分支。
    // 结束当前循环或 switch 分支。
    for (let i = iS; ; i = (i - 1 + N) % N) { B.push(P[i]); if (i === iE) break; }
    // n：数量或长度；此处为 A.length。 m：当前元数据或正则匹配结果；此处为 B.length。 D：两侧边缘配对的动态规划累计距离表；此处为 创建 Float32Array 实例。
    const n = A.length, m = B.length, D = new Float32Array(n * m);
    // dist：dist；此处为 可重复调用的函数，函数体在调用时才执行。
    // dist：在调用或事件触发时处理下方逻辑。 参数：i＝当前遍历位置；j＝内层遍历位置。
    const dist = (i, j) => Math.hypot(A[i][0] - B[j][0], A[i][1] - B[j][1]);
    // 按初始化、条件、递增顺序循环：i < n；逐次推进到边界。
    // 按初始化、条件、递增顺序循环：j < m；逐次推进到边界。
    // j：内层遍历位置；此处为 0。
    for (let i = 0; i < n; i++) for (let j = 0; j < m; j++) {  // the shortest rungs stay square to the stroke
      // best：best；此处为 按 !i && !j 选择候选值。
      const best = !i && !j ? 0 : Math.min(i ? D[(i - 1) * m + j] : Infinity, j ? D[i * m + j - 1] : Infinity,
        i && j ? D[(i - 1) * m + j - 1] : Infinity);
      // 更新 D[i * m + j]；采用 dist(i, j) + best。
      D[i * m + j] = dist(i, j) + best;
    }
    // steps：步骤；此处为 空数组。
    const steps = [];
    // 按初始化、条件、递增顺序循环：undefined；逐次推进到边界。
    for (let i = n - 1, j = m - 1; ;) {
      // steps.push：按顺序保存新项。
      steps.push([i, j]);
      // 按条件 !i && !j 选择处理路径；不满足时继续后续分支。
      // 结束当前循环或 switch 分支。
      if (!i && !j) break;
      // a：第一个操作数或当前对象；此处为 按 i 选择候选值。 b：第二个操作数或当前对象；此处为 按 j 选择候选值。
      const a = i ? D[(i - 1) * m + j] : Infinity, b = j ? D[i * m + j - 1] : Infinity;
      // c：当前字符或组件；此处为 按 i && j 选择候选值。
      const c = i && j ? D[(i - 1) * m + j - 1] : Infinity;
      // 按条件 c <= a && c <= b 选择处理路径；不满足时继续后续分支。
      // 推进 i 的计数，使后续判断使用最新状态。
      // 推进 j 的计数，使后续判断使用最新状态。
      // 按条件 a <= b 选择处理路径；不满足时继续后续分支。
      if (c <= a && c <= b) { i--; j--; } else if (a <= b) i--; else j--;
    }
    // steps.reverse：调用reverse操作。
    steps.reverse();
    // cum：cum；此处为 有序数组。
    const cum = [0];
    // turn：轮次；此处为 0。
    let turn = 0;
    // 按初始化、条件、递增顺序循环：s < steps.length；逐次推进到边界。
    // s：当前字符串或状态对象；此处为 1。
    for (let s = 1; s < steps.length; s++) {
      // i0：i0；此处为 steps[s - 1]。 j0：j0；此处为 steps[s - 1]。 i1：i1；此处为 steps[s]。 j1：j1；此处为 steps[s]。
      const [i0, j0] = steps[s - 1], [i1, j1] = steps[s];
      // cum.push：按顺序保存新项。
      cum.push(cum[s - 1] + Math.hypot(A[i1][0] + B[j1][0] - A[i0][0] - B[j0][0],
        A[i1][1] + B[j1][1] - A[i0][1] - B[j0][1]) / 2);
      // q：当前查询或队列；此处为 有序数组。
      const q = [A[i0], A[i1], B[j1], B[j0]];
      // 按初始化、条件、递增顺序循环：v < 4；逐次推进到边界。
      // v：遍历时对应的值；此处为 0。
      // 更新 turn；采用 q[v][0] * q[(v + 1) % 4][1] - q[(v + 1) % 4][0] * q[v][1]。
      for (let v = 0; v < 4; v++) turn += q[v][0] * q[(v + 1) % 4][1] - q[(v + 1) % 4][0] * q[v][1];
    }
    // f：当前文件句柄或回调；此处为 可重复调用的函数，函数体在调用时才执行。 str：str；此处为 可重复调用的函数，函数体在调用时才执行。
    // f：在调用或事件触发时处理下方逻辑。 参数：v＝遍历时对应的值。
    // str：在调用或事件触发时处理下方逻辑。 参数：q＝当前查询或队列。
    const f = (v) => v.toFixed(2), str = (q) => f(q[0]) + " " + f(q[1]);
    // sa：sa；此处为 调用 A.map 的结果。 sbr：sbr；此处为 调用 B.map(str).reverse 的结果。 sweep：sweep；此处为 按 turn > 0 选择候选值。 total：累计总量；
    // 此处为 cum[cum.length - 1]。
    const sa = A.map(str), sbr = B.map(str).reverse(), sweep = turn > 0 ? 1 : 0, total = cum[cum.length - 1];
    // 位置：在调用或事件触发时处理下方逻辑。 参数：k＝遍历时的键或位置。
    function at(k) {
      // 按条件 k >= 1 选择处理路径；不满足时继续后续分支。
      // 返回 whole，本次函数调用到此结束。
      if (k >= 1) return whole;
      // 按条件 k <= 0 选择处理路径；不满足时继续后续分支。
      // 返回 文本 ""，本次函数调用到此结束。
      if (k <= 0) return "";
      // target：目标位置或对象；此处为 k * total。
      const target = k * total;
      // lo：lo；此处为 0。 hi：hi；此处为 cum.length - 1。
      let lo = 0, hi = cum.length - 1;
      // 在 lo < hi 成立期间持续处理；循环体负责推进状态。
      // mid：mid；此处为 (lo + hi) >> 1。
      // 按条件 cum[mid] < target 选择处理路径；不满足时继续后续分支。
      // 更新 lo；采用 mid + 1。
      // 更新 hi；采用 mid。
      while (lo < hi) { const mid = (lo + hi) >> 1; if (cum[mid] < target) lo = mid + 1; else hi = mid; }
      // i：当前遍历位置；此处为 steps[lo]。 j：内层遍历位置；此处为 steps[lo]。 r：当前记录或红色通道；此处为 调用 (dist(i, j) / 2).toFixed 的结果。
      const [i, j] = steps[lo], r = (dist(i, j) / 2).toFixed(2);
      // the leading edge is a half circle from one edge to the other: a round nib
      // 返回 "M" + sa.slice(0, i + 1).join("L") + `A${r} ${r} 0 0 ${sweep} ` + sbr.slice(m - 1 -，本次函数调用到此结束。
      return "M" + sa.slice(0, i + 1).join("L") + `A${r} ${r} 0 0 ${sweep} ` + sbr.slice(m - 1 - j).join("L") + "Z";
    }
    // made1：made1；此处为 按字段组织的对象。
    const made1 = { length: total, at };
    // made.set：更新映射或指定状态。
    made.set(key, made1);
    // 返回 made1，本次函数调用到此结束。
    return made1;
  };
})();
