// 中文导读｜Markdown 与代码展示：将模型文本、代码和差异转成页面可显示的安全标记。
// 主流程：先转义文本 → 识别允许的 Markdown 和链接 → 高亮代码与差异 → 生成复制及文件操作入口。
// 设计原因：先转义再添加有限标签，防止模型输出变成任意 HTML；本地文件链接仍需服务端做路径检查。
// Text into markup, for the page of `freehand web`: the model's Markdown, language-aware code, and diffs.
// Everything is escaped first and only then given the few tags below, so nothing the model (or a file) writes becomes
// markup of its own; web links are http(s), and local links are buttons whose paths are checked by the server.
"use strict";

// ENTITIES：HTML 特殊字符到安全实体的映射；此处为 按字段组织的对象。
const ENTITIES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
// esc：HTML 转义函数，先处理不可信文本再加展示标签；此处为 可重复调用的函数，函数体在调用时才执行。
// esc：在调用或事件触发时处理下方逻辑。 参数：s＝当前字符串或状态对象。
// 回调：在调用或事件触发时处理下方逻辑。 参数：c＝当前字符或组件。
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ENTITIES[c]);

// Local, original line icons. A web link's site icon is the one remote image (see `webIcon`).
// GLYPHS：本地图标的 SVG 路径表；此处为 按字段组织的对象。
const GLYPHS = {
  copy: "M9 9h10v10H9zM5 15V5h10", wrap: "M4 6h16M4 11h12a4 4 0 0 1 0 8h-4m3-3-3 3 3 3M4 16h3",
  text: "M7 3h7l4 4v14H7zM14 3v4h4M10 12h5M10 16h5",
  markdown: "M3 5h18v14H3zM6 15V9l3 3 3-3v6M17 9v6m-2-2 2 2 2-2",
  code: "m8 7-5 5 5 5m8-10 5 5-5 5M14 4l-4 16",
  json: "M9 4H7v6l-3 2 3 2v6h2M15 4h2v6l3 2-3 2v6h-2",
  image: "M3 4h18v16H3zM3 17l6-6 4 4 3-3 5 5M16 8h.01",
  pdf: "M7 3h7l4 4v14H7zM14 3v4h4M10 17v-6h2a2 2 0 0 1 0 4h-2",
  spreadsheet: "M4 3h16v18H4zM4 9h16M4 15h16M10 3v18",
  archive: "M4 4h16v5H4zM5 9v11h14V9M10 13h4",
  file: "M7 3h7l4 4v14H7zM14 3v4h4",
  globe: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM3 12h18M12 3c2.5 2.6 3.5 5.6 3.5 9s-1 6.4-3.5 9c-2.5-2.6-3.5-5.6-3.5-9"
    + "s1-6.4 3.5-9",
};
// glyph：在调用或事件触发时处理下方逻辑。 参数：name＝当前名称；cls＝当前类，供类方法创建或访问同类对象。
function glyph(name, cls = "i") {
  // 返回 按变量插值得到的文本，本次函数调用到此结束。
  return `<svg class="${cls}" viewBox="0 0 24 24" aria-hidden="true"><path d="${GLYPHS[name]}"></path></svg>`;
}
// legacyKind：在调用或事件触发时处理下方逻辑。 参数：ext＝扩展名。
function legacyKind(ext) {
  // 返回 按 /^(md|markdown)$/.test(ext) 选择候选值，本次函数调用到此结束。
  return /^(md|markdown)$/.test(ext) ? "markdown" : /^(txt|log|csv|tsv|rst)$/.test(ext) ? "text"
    : /^(json|jsonl)$/.test(ext) ? "json" : /^(png|jpg|jpeg|gif|webp|svg|bmp|heic)$/.test(ext) ? "image"
      : /^(xls|xlsx|xlsb|ods|numbers)$/.test(ext) ? "spreadsheet"
        : ext === "pdf" ? "pdf" : /^(zip|gz|tar|7z|rar|bz2|xz)$/.test(ext) ? "archive"
          : /^(js|ts|jsx|tsx|py|rb|rs|go|sh|c|h|cpp|java|swift|css|html|xml|sql|ya?ml|toml|tex|latex|sty|cls|bib)$/
            .test(ext) ? "code"
            : "file";
}
// The coloured icon of file-icons.js when the page has it, chosen as Pierre's file tree chooses: the whole name, then
// the longest extension ("test.ts" before "ts"). `type-<kind>` stays for the places styled by the broad kind.
// 先匹配完整文件名，再匹配最长扩展名，最后回退到默认图标。 参数：path＝文件或资源路径。
function fileIcon(path) {
  // name：当前名称；此处为 调用 String(path).split(/[?#]/)[0].replace(/[\\/]+$/, "").split(/[\\/]/).pop 的结果。
  const name = String(path).split(/[?#]/)[0].replace(/[\\/]+$/, "").split(/[\\/]/).pop();
  // ext：扩展名；此处为 调用 name.split(".").pop().toLowerCase 的结果。
  const ext = name.split(".").pop().toLowerCase();
  // kind：条目或事件类型；此处为 调用 legacyKind 的结果。
  const kind = legacyKind(ext);
  // 按条件 typeof FILE_ICONS === "undefined" 选择处理路径；不满足时继续后续分支。
  // 返回 调用 glyph 的结果，本次函数调用到此结束。
  if (typeof FILE_ICONS === "undefined") return glyph(kind, `i file-type type-${kind}`);
  // parts：拆分后的内容片段；此处为 调用 name.split 的结果。
  const parts = name.split(".");
  // token：当前认证令牌或协议标记；此处为 FILE_ICONS.names[name.toLowerCase()] || FILE_ICONS.exts[name]。
  let token = FILE_ICONS.names[name.toLowerCase()] || FILE_ICONS.exts[name];          // "Dockerfile", "AUTHORS"
  // 按初始化、条件、递增顺序循环：!token && i < parts.length；逐次推进到边界。
  // i：当前遍历位置；此处为 1。
  for (let i = 1; !token && i < parts.length; i++) {
    // tail：保留的尾部；此处为 调用 parts.slice(i).join 的结果。
    const tail = parts.slice(i).join(".");
    // 更新 token；采用 FILE_ICONS.exts[tail] || FILE_ICONS.exts[tail.toLowerCase()]。
    token = FILE_ICONS.exts[tail] || FILE_ICONS.exts[tail.toLowerCase()];
  }
  // 更新 token；采用 按 token && FILE_ICONS.symbols[token] 选择候选值。
  token = token && FILE_ICONS.symbols[token] ? token : "default";
  // 返回 `<svg class="i file-type type-${kind} fi-${token}" viewBox="0 0 16 16" aria-hidden=，本次函数调用到此结束。
  return `<svg class="i file-type type-${kind} fi-${token}" viewBox="0 0 16 16" aria-hidden="true">`
    + `${FILE_ICONS.symbols[token]}</svg>`;
}

// ---- web links ------------------------------------------------------------------------------------------------------
// A web link starts with its site's icon, so it reads as a link and not as coloured text. Icons come from Google's
// favicon service; a host that names something on this machine or a private network never leaves the page, and gets
// the local globe, as does a site whose icon failed to load (`faviconFailed` is filled by the page).
// faviconFailed：已加载失败的站点图标集合，避免反复请求；此处为 创建 Set 实例。
const faviconFailed = new Set();
// PRIVATE_SUFFIXES：不得交给外部图标服务的本地或私有域名后缀；此处为 调用 ("localhost local localdomain home.arpa arpa ts.net alt corp exampl
// e home internal  的结果。
const PRIVATE_SUFFIXES = ("localhost local localdomain home.arpa arpa ts.net alt corp example home internal intranet "
  + "invalid lan onion private test").split(" ");
// INTERNAL_LABELS：内网域名常见标签集合；此处为 创建 Set 实例。
const INTERNAL_LABELS = new Set(["corp", "internal", "intranet"]);

// 筛掉本地地址与私有域名，避免将它们发送给外部图标服务。 参数：href＝href。
function publicHost(href) {
  // m：当前元数据或正则匹配结果；此处为 调用 /^https?:\/\/(?:[^/?#@]*@)?(\[[^\]]*\]|[^/?#:]*)/i.exec 的结果。
  const m = /^https?:\/\/(?:[^/?#@]*@)?(\[[^\]]*\]|[^/?#:]*)/i.exec(href);
  // host：目标主机名；此处为 按 m 选择候选值。
  const host = m ? m[1].toLowerCase().replace(/\.$/, "") : "";
  // an address by number (IPv4, IPv6) is local or private far more often than not; it is never sent
  // 按条件 !host.includes(".") || host.includes(":") || host.includes("..") || /^[\d.]+$/.test 选择处理路径；不满足时继续后续分支。
  // 返回 null，本次函数调用到此结束。
  if (!host.includes(".") || host.includes(":") || host.includes("..") || /^[\d.]+$/.test(host)) return null;
  // 按条件 !/^[a-z0-9.-]+$/.test(host) 选择处理路径；不满足时继续后续分支。
  // 返回 null，本次函数调用到此结束。
  if (!/^[a-z0-9.-]+$/.test(host)) return null;
  // labels：labels；此处为 调用 host.split 的结果。
  const labels = host.split(".");
  // a numeric or hex last label is an address in disguise (0x7f.1 is 127.0.0.1); no top-level domain looks like one
  // 按条件 /^(?:\d+|0x[0-9a-f]*)$/.test(labels[labels.length - 1]) 选择处理路径；不满足时继续后续分支。
  // 返回 null，本次函数调用到此结束。
  if (/^(?:\d+|0x[0-9a-f]*)$/.test(labels[labels.length - 1])) return null;
  // 按条件 PRIVATE_SUFFIXES.some((t) => host === t || host.endsWith("." + t)) 选择处理路径；不满足时继续后续分支。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：t＝当前文本片段或时间值。
  // 返回 null，本次函数调用到此结束。
  if (PRIVATE_SUFFIXES.some((t) => host === t || host.endsWith("." + t))) return null;
  // 按条件 labels.some((l) => INTERNAL_LABELS.has(l)) 选择处理路径；不满足时继续后续分支。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：l＝l。
  // 返回 null，本次函数调用到此结束。
  if (labels.some((l) => INTERNAL_LABELS.has(l))) return null;
  // 返回 host，本次函数调用到此结束。
  return host;
}

// Code hosts get their own monochrome mark in the link's colour: one colour reads on both themes,
// and no external request is made. Marks from Simple Icons (CC0), https://simpleicons.org.
// BRAND_PATHS：品牌路径；此处为 按字段组织的对象。
const BRAND_PATHS = {
  github: "M12 .297c-6.63 0-12 5.373-12 12 0 5.303 3.438 9.8 8.205 11.385.6.113.82-.258.82-.577 0-.285-.01-1.04"
    + "-.015-2.04-3.338.724-4.042-1.61-4.042-1.61C4.422 18.07 3.633 17.7 3.633 17.7c-1.087-.744.084-.729.08"
    + "4-.729 1.205.084 1.838 1.236 1.838 1.236 1.07 1.835 2.809 1.305 3.495.998.108-.776.417-1.305.76-1.60"
    + "5-2.665-.3-5.466-1.332-5.466-5.93 0-1.31.465-2.38 1.235-3.22-.135-.303-.54-1.523.105-3.176 0 0 1.005"
    + "-.322 3.3 1.23.96-.267 1.98-.399 3-.405 1.02.006 2.04.138 3 .405 2.28-1.552 3.285-1.23 3.285-1.23.64"
    + "5 1.653.24 2.873.12 3.176.765.84 1.23 1.91 1.23 3.22 0 4.61-2.805 5.625-5.475 5.92.42.36.81 1.096.81"
    + " 2.22 0 1.606-.015 2.896-.015 3.286 0 .315.21.69.825.57C20.565 22.092 24 17.592 24 12.297c0-6.627-5."
    + "373-12-12-12",
  gitlab: "m23.6004 9.5927-.0337-.0862L20.3.9814a.851.851 0 0 0-.3362-.405.8748.8748 0 0 0-.9997.0539.8748.8748"
    + " 0 0 0-.29.4399l-2.2055 6.748H7.5375l-2.2057-6.748a.8573.8573 0 0 0-.29-.4412.8748.8748 0 0 0-.9997-"
    + ".0537.8585.8585 0 0 0-.3362.4049L.4332 9.5015l-.0325.0862a6.0657 6.0657 0 0 0 2.0119 7.0105l.0113.00"
    + "87.03.0213 4.976 3.7264 2.462 1.8633 1.4995 1.1321a1.0085 1.0085 0 0 0 1.2197 0l1.4995-1.1321 2.4619"
    + "-1.8633 5.006-3.7489.0125-.01a6.0682 6.0682 0 0 0 2.0094-7.003z",
  bitbucket: "M.778 1.213a.768.768 0 00-.768.892l3.263 19.81c.084.5.515.868 1.022.873H19.95a.772.772 0 00.77-.646l"
    + "3.27-20.03a.768.768 0 00-.768-.891zM14.52 15.53H9.522L8.17 8.466h7.561z",
  codeberg: "M11.999.747A11.974 11.974 0 0 0 0 12.75c0 2.254.635 4.465 1.833 6.376L11.837 6.19c.072-.092.251-.092"
    + ".323 0l4.178 5.402h-2.992l.065.239h3.113l.882 1.138h-3.674l.103.374h3.86l.777 1.003h-4.358l.135.483h"
    + "4.593l.695.894h-5.038l.165.589h5.326l.609.785h-5.717l.182.65h6.038l.562.727h-6.397l.183.65h6.717A12."
    + "003 12.003 0 0 0 24 12.75 11.977 11.977 0 0 0 11.999.747zm3.654 19.104.182.65h5.326c.173-.204.353-.4"
    + "33.513-.65zm.385 1.377.18.65h3.563c.233-.198.485-.428.712-.65zm.383 1.377.182.648h1.203c.356-.204.68"
    + "5-.412 1.042-.648zz",
  gitea: "M4.209 4.603c-.247 0-.525.02-.84.088-.333.07-1.28.283-2.054 1.027C-.403 7.25.035 9.685.089 10.052c.0"
    + "65.446.263 1.687 1.21 2.768 1.749 2.141 5.513 2.092 5.513 2.092s.462 1.103 1.168 2.119c.955 1.263 1."
    + "936 2.248 2.89 2.367 2.406 0 7.212-.004 7.212-.004s.458.004 1.08-.394c.535-.324 1.013-.893 1.013-.89"
    + "3s.492-.527 1.18-1.73c.21-.37.385-.729.538-1.068 0 0 2.107-4.471 2.107-8.823-.042-1.318-.367-1.55-.4"
    + "43-1.627-.156-.156-.366-.153-.366-.153s-4.475.252-6.792.306c-.508.011-1.012.023-1.512.027v4.474l-.63"
    + "4-.301c0-1.39-.004-4.17-.004-4.17-1.107.016-3.405-.084-3.405-.084s-5.399-.27-5.987-.324c-.187-.011-."
    + "401-.032-.648-.032zm.354 1.832h.111s.271 2.269.6 3.597C5.549 11.147 6.22 13 6.22 13s-.996-.119-1.641"
    + "-.348c-.99-.324-1.409-.714-1.409-.714s-.73-.511-1.096-1.52C1.444 8.73 2.021 7.7 2.021 7.7s.32-.859 1"
    + ".47-1.145c.395-.106.863-.12 1.072-.12zm8.33 2.554c.26.003.509.127.509.127l.868.422-.529 1.075a.686.6"
    + "86 0 0 0-.614.359.685.685 0 0 0 .072.756l-.939 1.924a.69.69 0 0 0-.66.527.687.687 0 0 0 .347.763.686"
    + ".686 0 0 0 .867-.206.688.688 0 0 0-.069-.882l.916-1.874a.667.667 0 0 0 .237-.02.657.657 0 0 0 .271-."
    + "137 8.826 8.826 0 0 1 1.016.512.761.761 0 0 1 .286.282c.073.21-.073.569-.073.569-.087.29-.702 1.55-."
    + "702 1.55a.692.692 0 0 0-.676.477.681.681 0 1 0 1.157-.252c.073-.141.141-.282.214-.431.19-.397.515-1."
    + "16.515-1.16.035-.066.218-.394.103-.814-.095-.435-.48-.638-.48-.638-.467-.301-1.116-.58-1.116-.58s0-."
    + "156-.042-.27a.688.688 0 0 0-.148-.241l.516-1.062 2.89 1.401s.48.218.583.619c.073.282-.019.534-.069.6"
    + "57-.24.587-2.1 4.317-2.1 4.317s-.232.554-.748.588a1.065 1.065 0 0 1-.393-.045l-.202-.08-4.31-2.1s-.4"
    + "17-.218-.49-.596c-.083-.31.104-.691.104-.691l2.073-4.272s.183-.37.466-.497a.855.855 0 0 1 .35-.077z",
  gitee: "M11.984 0A12 12 0 0 0 0 12a12 12 0 0 0 12 12 12 12 0 0 0 12-12A12 12 0 0 0 12 0a12 12 0 0 0-.016 0zm"
    + "6.09 5.333c.328 0 .593.266.592.593v1.482a.594.594 0 0 1-.593.592H9.777c-.982 0-1.778.796-1.778 1.778"
    + "v5.63c0 .327.266.592.593.592h5.63c.982 0 1.778-.796 1.778-1.778v-.296a.593.593 0 0 0-.592-.593h-4.15"
    + "a.592.592 0 0 1-.592-.592v-1.482a.593.593 0 0 1 .593-.592h6.815c.327 0 .593.265.593.592v3.408a4 4 0 "
    + "0 1-4 4H5.926a.593.593 0 0 1-.593-.593V9.778a4.444 4.444 0 0 1 4.445-4.444h8.296Z",
  sourcehut: "M12 0C5.371 0 0 5.371 0 12s5.371 12 12 12 12-5.371 12-12S18.629 0 12 0Zm0 21.677A9.675 9.675 0 0 1 2"
    + ".323 12 9.675 9.675 0 0 1 12 2.323 9.675 9.675 0 0 1 21.677 12 9.675 9.675 0 0 1 12 21.677Z",
};
// a host and its subdomains (gist.github.com); a user's own site on github.io keeps its own icon
// BRAND_HOSTS：品牌HOSTS；此处为 有序数组。
const BRAND_HOSTS = [["github.com", "github"], ["githubusercontent.com", "github"], ["ghe.com", "github"],
  ["gitlab.com", "gitlab"], ["bitbucket.org", "bitbucket"], ["codeberg.org", "codeberg"], ["gitea.com", "gitea"],
  ["gitee.com", "gitee"], ["sr.ht", "sourcehut"]];
// 品牌所属：在调用或事件触发时处理下方逻辑。 参数：host＝目标主机名。
function brandOf(host) {
  // 返回 BRAND_HOSTS.find(([h]) => host === h || host.endsWith("." + h))?.[1] ?? null，本次函数调用到此结束。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：h＝会话根目录或当前句柄。
  return BRAND_HOSTS.find(([h]) => host === h || host.endsWith("." + h))?.[1] ?? null;
}

// web图标：在调用或事件触发时处理下方逻辑。 参数：href＝href。
function webIcon(href) {
  // host：目标主机名；此处为 调用 publicHost 的结果。
  const host = publicHost(href);
  // brand：品牌；此处为 host && brandOf(host)。
  const brand = host && brandOf(host);
  // 按条件 brand 选择处理路径；不满足时继续后续分支。
  if (brand) {
    // 返回 `<svg class="web-icon brand-${brand}" viewBox="0 0 24 24" aria-hidden="true">` + `<，本次函数调用到此结束。
    return `<svg class="web-icon brand-${brand}" viewBox="0 0 24 24" aria-hidden="true">`
      + `<path fill="currentColor" d="${BRAND_PATHS[brand]}"></path></svg>`;
  }
  // 按条件 !host || faviconFailed.has(host) 选择处理路径；不满足时继续后续分支。
  // 返回 调用 glyph 的结果，本次函数调用到此结束。
  if (!host || faviconFailed.has(host)) return glyph("globe", "i web-icon");
  // src：来源；此处为 按变量插值得到的文本。
  const src = `https://www.google.com/s2/favicons?domain=${encodeURIComponent(host)}&amp;sz=32`;
  // 返回 `<img class="web-icon web-favicon" src="${src}" data-host="${host}" alt="" loading=，本次函数调用到此结束。
  return `<img class="web-icon web-favicon" src="${src}" data-host="${host}" alt="" loading="lazy"`
    + ` referrerpolicy="no-referrer" draggable="false">`;
}

// The icon and the first character (a bare address's scheme) share a line: an icon alone at a line's end is no link.
// webLink：在调用或事件触发时处理下方逻辑。 参数：href＝href；text＝当前文本。
function webLink(href, text) {
  // first：首项或首次处理标记；此处为 /^(?:https?:\/\/|&[#\w]+;|[\uD800-\uDBFF][\uDC00-\uDFFF]|[^<&\u0000-\u0003\s])/.exe。
  const first = /^(?:https?:\/\/|&[#\w]+;|[\uD800-\uDBFF][\uDC00-\uDFFF]|[^<&\u0000-\u0003\s])/.exec(text)?.[0] ?? "";
  // 返回 `<a class="web-link" href="${href}" target="_blank" rel="noopener noreferrer" title，本次函数调用到此结束。
  return `<a class="web-link" href="${href}" target="_blank" rel="noopener noreferrer" title="${href}">`
    + `<span class="web-lead">${webIcon(href)}${first}</span>${text.slice(first.length)}</a>`;
}

// ---- code -----------------------------------------------------------------------------------------------------------
// Language-specific lexical rules, not a shared bag of keywords: prose in TeX must remain prose.
// CODE_ALIASES：代码ALIASES；此处为 按字段组织的对象。
const CODE_ALIASES = {
  py: "python", python3: "python", js: "javascript", node: "javascript", nodejs: "javascript", jsx: "javascript",
  ts: "typescript", tsx: "typescript", sh: "bash", shell: "bash", zsh: "bash", yml: "yaml", tex: "latex",
  bib: "bibtex", rb: "ruby", rs: "rust", golang: "go", cxx: "cpp", "c++": "cpp", cc: "cpp", h: "c",
  cs: "csharp", "c#": "csharp", kt: "kotlin", html: "markup", xml: "markup", svg: "markup",
  scss: "css", makefile: "make", docker: "dockerfile", conf: "ini", rscript: "r",
};
// CODE_WORDS：代码WORDS；此处为 按字段组织的对象。
const CODE_WORDS = {
  python: "and as assert async await break class continue def del elif else except finally for from global if import "
    + "in is lambda nonlocal not or pass raise return try while with yield True False None",
  javascript: "async await break case catch class const continue debugger default delete do else export extends "
    + "finally for from function get if import in instanceof let new of return set static super switch this throw "
    + "try typeof var void while with yield true false null undefined",
  typescript: "abstract any as asserts boolean constructor declare enum implements infer interface is keyof module "
    + "namespace never number override private protected public readonly require satisfies string symbol type "
    + "unknown using",
  bash: "if then else elif fi for while until do done in case esac function select time coproc declare local export "
    + "readonly return break continue source alias unalias unset set shift trap eval exec",
  c: "auto break case char const continue default do double else enum extern float for goto if inline int long "
    + "register restrict return short signed sizeof static struct switch typedef union unsigned void volatile while",
  cpp: "alignas alignof and asm bool catch class concept constexpr consteval constinit decltype delete explicit "
    + "export false friend mutable namespace new noexcept not nullptr operator or private protected public requires "
    + "static_assert template this thread_local throw true try typename using virtual wchar_t",
  java: "abstract assert boolean break byte case catch char class const continue default do double else enum extends "
    + "final finally float for if implements import instanceof int interface long native new package private protected "
    + "public record return sealed short static strictfp super switch synchronized this throw throws transient try "
    + "var void volatile while true false null",
  csharp: "abstract as async await base bool break byte case catch char checked class const continue decimal default "
    + "delegate do double else enum event explicit extern false finally fixed float for foreach get if implicit in int "
    + "interface internal is lock long namespace new null object operator out override params private protected public "
    + "readonly record ref return sbyte sealed set short sizeof stackalloc static string struct switch this throw true "
    + "try typeof uint ulong unchecked unsafe ushort using var virtual void volatile while yield",
  go: "break case chan const continue default defer else fallthrough for func go goto if import interface map package "
    + "range return select struct switch type var true false nil iota",
  rust: "as async await break const continue crate dyn else enum extern false fn for if impl in let loop match "
    + "mod move "
    + "mut pub ref return self Self static struct super trait true type unsafe use where while",
  ruby: "alias and begin break case class def defined do else elsif end ensure false for if in module next nil not or "
    + "redo rescue retry return self super then true undef unless until when while yield",
  swift: "actor any as associatedtype async await break case catch class continue default defer deinit do else enum "
    + "extension fallthrough false fileprivate for func guard if import in init inout internal is let nil open "
    + "operator "
    + "private protocol public repeat rethrows return self some static struct subscript super switch throw throws true "
    + "try typealias var where while",
  kotlin: "abstract actual annotation as break by catch class companion const constructor continue crossinline data "
    + "delegate do dynamic else enum expect external false field final finally for fun get if import in infix init "
    + "inline inner interface internal is lateinit noinline null object open operator out override package private "
    + "protected public reified return sealed set super suspend tailrec this throw true try typealias val var "
    + "when while",
  sql: "select from where join inner left right outer full cross on as and or not null is in exists between like ilike "
    + "union all distinct group by order having limit offset asc desc insert into values update set delete "
    + "create alter "
    + "drop table index view primary foreign key references constraint default case when then else end with recursive "
    + "over partition returning true false begin commit rollback explain",
  lua: "and break do else elseif end false for function goto if in local nil not or repeat return then true "
    + "until while",
  r: "if else repeat while function for in next break TRUE FALSE NULL NA NaN Inf",
  php: "abstract and array as break callable case catch class clone const continue declare default die do echo else "
    + "elseif empty endfor endforeach endif endwhile eval exit extends final finally fn for foreach function global "
    + "goto if implements include instanceof interface isset list namespace new null or print private protected public "
    + "require return static switch throw trait true false try unset use var while xor yield",
  dockerfile: "FROM RUN CMD LABEL MAINTAINER EXPOSE ENV ADD COPY ENTRYPOINT VOLUME USER WORKDIR ARG ONBUILD STOPSIGNAL "
    + "HEALTHCHECK SHELL",
  make: "include ifdef ifndef ifeq ifneq else endif define endef export unexport override private vpath",
  css: "", json: "true false null", yaml: "true false null yes no on off", toml: "true false", ini: "true false",
};
// 更新 CODE_WORDS.typescript；采用 " " + CODE_WORDS.javascript。
CODE_WORDS.typescript += " " + CODE_WORDS.javascript;
// 更新 CODE_WORDS.cpp；采用 " " + CODE_WORDS.c。
CODE_WORDS.cpp += " " + CODE_WORDS.c;
// 更新 CODE_WORDS.jsonc；采用 CODE_WORDS.json。
CODE_WORDS.jsonc = CODE_WORDS.json;
// CODE_SETS：代码SETS；此处为 调用 Object.fromEntries 的结果。
// 回调：在调用或事件触发时处理下方逻辑。 参数：k＝遍历时的键或位置；v＝遍历时对应的值。
const CODE_SETS = Object.fromEntries(Object.entries(CODE_WORDS).map(([k, v]) => [k, new Set(v.split(" "))]));
// CODE_RULES：代码RULES；此处为 创建 Map 实例。
const CODE_RULES = new Map();
// tint：混色比例或结果；此处为 可重复调用的函数，函数体在调用时才执行。
// 调色：在调用或事件触发时处理下方逻辑。 参数：kind＝条目或事件类型；text＝当前文本。
const tint = (kind, text) => kind ? `<span class="t-${kind}">${esc(text)}</span>` : esc(text);

// 代码Rules：在调用或事件触发时处理下方逻辑。 参数：lang＝lang。
function codeRules(lang) {
  // 按条件 CODE_RULES.has(lang) 选择处理路径；不满足时继续后续分支。
  // 返回 调用 CODE_RULES.get 的结果，本次函数调用到此结束。
  if (CODE_RULES.has(lang)) return CODE_RULES.get(lang);
  // rules：rules；此处为 空数组。
  const rules = [];
  // add：加入；此处为 可重复调用的函数，函数体在调用时才执行。
  // 加入：在调用或事件触发时处理下方逻辑。 参数：kind＝条目或事件类型；re＝re。
  const add = (kind, re) => rules.push([kind, new RegExp(re.source, re.flags + "y")]);
  // string：字符串；此处为 /"(?:\\[\s\S]|[^"\\\n])*(?:"|$)|'(?:\\[\s\S]|[^'\\\n])*(?:'|$)/。
  const string = /"(?:\\[\s\S]|[^"\\\n])*(?:"|$)|'(?:\\[\s\S]|[^'\\\n])*(?:'|$)/;
  // blockComment：内容块Comment；此处为 /\/\*[\s\S]*?(?:\*\/|$)/。
  const blockComment = /\/\*[\s\S]*?(?:\*\/|$)/;
  // commentHash：commentHash；此处为 创建 Set 实例。
  const commentHash = new Set(["python", "bash", "ruby", "r", "yaml", "toml", "ini", "make", "dockerfile"]);
  // 按条件 lang === "latex" 选择处理路径；不满足时继续后续分支。
  // 按条件 lang === "bibtex" 选择处理路径；不满足时继续后续分支。
  // 按条件 lang === "markup" 选择处理路径；不满足时继续后续分支。
  if (lang === "latex") {
    // add：把成员加入去重集合。
    add("c", /%[^\n]*/);
    // add：把成员加入去重集合。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：m＝当前元数据或正则匹配结果。
    add((m) => tint("k", m[1]) + tint("p", "{") + tint("a", m[2]) + tint("p", "}"),
      /(\\(?:label|ref|eqref|pageref|autoref|cite[a-zA-Z]*|begin|end))\{([^{}\n]*)\}/);
    // add：把成员加入去重集合。
    add("k", /\\(?:[A-Za-z@]+\*?|[^\n])/);
    // add：把成员加入去重集合。
    add("p", /\$\$?|[{}\[\]_^&~]/);
    // add：把成员加入去重集合。
    add("", /[^\\%${}\[\]_^&~]+/);
  } else if (lang === "bibtex") {
    // add：把成员加入去重集合。
    add("c", /%[^\n]*/);
    // add：把成员加入去重集合。
    add("k", /@[A-Za-z]+/);
    // add：把成员加入去重集合。
    add("a", /[\w-]+(?=\s*=)/);
    // add：把成员加入去重集合。
    add("s", string);
    // add：把成员加入去重集合。
    add("p", /[{}=,]/);
  } else if (lang === "markup") {
    // add：把成员加入去重集合。
    add("c", /<!--[\s\S]*?(?:-->|$)/);
    // add：把成员加入去重集合。
    add("k", /<!DOCTYPE[^>]*>|<\/?[\w:.-]+/i);
    // add：把成员加入去重集合。
    add("a", /[\w:.-]+(?=\s*=)/);
    // add：把成员加入去重集合。
    add("s", string);
    // add：把成员加入去重集合。
    add("n", /&(?:#\d+|#x[\da-f]+|[a-z]+);/i);
    // add：把成员加入去重集合。
    add("p", /\/?>/);
    // add：把成员加入去重集合。
    add("", /[^<&>"'\s]+/);
  } else {
    // 按条件 commentHash.has(lang) 选择处理路径；不满足时继续后续分支。
    // add：把成员加入去重集合。
    // 按条件 lang === "sql" 选择处理路径；不满足时继续后续分支。
    // 按条件 lang === "lua" 选择处理路径；不满足时继续后续分支。
    // 按条件 lang !== "json" && lang !== "css" 选择处理路径；不满足时继续后续分支。
    if (commentHash.has(lang)) add("c", /#[^\n]*/);
    else if (lang === "sql") add("c", /--[^\n]*|\/\*[\s\S]*?(?:\*\/|$)/);
    else if (lang === "lua") add("c", /--\[\[[\s\S]*?(?:\]\]|$)|--[^\n]*/);
    else if (lang !== "json" && lang !== "css") add("c", /\/\/[^\n]*|\/\*[\s\S]*?(?:\*\/|$)/);
    // 按条件 lang === "css" 选择处理路径；不满足时继续后续分支。
    // add：把成员加入去重集合。
    if (lang === "css") add("c", blockComment);
    // 按条件 lang === "python" 选择处理路径；不满足时继续后续分支。
    if (lang === "python") {
      // add：把成员加入去重集合。
      add("s", /(?:[rubf]{1,2})?(?:"""[\s\S]*?(?:"""|$)|'''[\s\S]*?(?:'''|$))/i);
      // add：把成员加入去重集合。
      add("s", /[rubf]{1,2}(?:"(?:\\.|[^"\\\n])*(?:"|$)|'(?:\\.|[^'\\\n])*(?:'|$))/i);
      // add：把成员加入去重集合。
      add("a", /@[\w.]+/);
    }
    // 按条件 ["javascript", "typescript", "bash", "go"].includes(lang) 选择处理路径；不满足时继续后续分支。
    // add：把成员加入去重集合。
    if (["javascript", "typescript", "bash", "go"].includes(lang)) add("s", /`(?:\\[\s\S]|[^`\\])*(?:`|$)/);
    // 按条件 lang === "toml" 选择处理路径；不满足时继续后续分支。
    // add：把成员加入去重集合。
    if (lang === "toml") add("s", /"""[\s\S]*?(?:"""|$)|'''[\s\S]*?(?:'''|$)/);
    // 按条件 lang === "lua" 选择处理路径；不满足时继续后续分支。
    // add：把成员加入去重集合。
    if (lang === "lua") add("s", /\[\[[\s\S]*?(?:\]\]|$)/);
    // 按条件 lang === "rust" 选择处理路径；不满足时继续后续分支。
    // add：把成员加入去重集合。
    if (lang === "rust") add("s", /r(#+)?"[\s\S]*?"\1/);
    // 按条件 ["bash", "php", "make"].includes(lang) 选择处理路径；不满足时继续后续分支。
    // add：把成员加入去重集合。
    if (["bash", "php", "make"].includes(lang)) add("a", /\$(?:\{[^}\n]*\}|\([^)\n]*\)|[\w@#?$*!-]+)/);
    // 按条件 ["c", "cpp"].includes(lang) 选择处理路径；不满足时继续后续分支。
    // add：把成员加入去重集合。
    if (["c", "cpp"].includes(lang)) add("k", /#[ \t]*[a-z]+/);
    // 按条件 lang === "json" || lang === "jsonc" 选择处理路径；不满足时继续后续分支。
    // add：把成员加入去重集合。
    if (lang === "json" || lang === "jsonc") add("a", /"(?:\\.|[^"\\])*"(?=\s*:)/);
    // 按条件 ["yaml", "toml", "ini"].includes(lang) 选择处理路径；不满足时继续后续分支。
    if (["yaml", "toml", "ini"].includes(lang)) {
      // add：把成员加入去重集合。
      add("a", /[\w.-]+(?=\s*[:=])/);
      // 按条件 lang === "yaml" 选择处理路径；不满足时继续后续分支。
      // add：把成员加入去重集合。
      if (lang === "yaml") add("a", /[&*!][\w.-]+/);
      else add("a", /\[[^\]\n]+\]/);
    }
    // 按条件 lang === "css" 选择处理路径；不满足时继续后续分支。
    if (lang === "css") {
      // add：把成员加入去重集合。
      add("a", /--[\w-]+|[\w-]+(?=\s*:)/);
      // add：把成员加入去重集合。
      add("n", /#[\da-f]{3,8}\b/i);
      // add：把成员加入去重集合。
      add("k", /@[\w-]+|!important\b/);
      // add：把成员加入去重集合。
      add("f", /[.#][a-z_][\w-]*/i);
    }
    // add：把成员加入去重集合。
    add("s", lang === "sql" ? /'(?:''|[^'])*(?:'|$)|"(?:""|[^"])*(?:"|$)/ : string);
  }
  // 按条件 lang !== "latex" && lang !== "markup" 选择处理路径；不满足时继续后续分支。
  if (lang !== "latex" && lang !== "markup") {
    // add：把成员加入去重集合。
    add("n", /\b(?:0[xX][\da-fA-F_]+|0[bB][01_]+|0[oO][0-7_]+|\d[\d_]*(?:\.\d[\d_]*)?(?:[eE][+-]?\d+)?)\b/);
    // add：把成员加入去重集合。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：m＝当前元数据或正则匹配结果；at＝当前处理位置或索引；code＝状态码、代码文本或错误代号。
    add((m, at, code) => {
      // word：当前单词；此处为 m[0]。 key：查找键；此处为 按 ["sql", "yaml"].includes(lang) 选择候选值。
      const word = m[0], key = ["sql", "yaml"].includes(lang) ? word.toLowerCase() : word;
      // 按条件 CODE_SETS[lang]?.has(key) 选择处理路径；不满足时继续后续分支。
      // 返回 调用 tint 的结果，本次函数调用到此结束。
      if (CODE_SETS[lang]?.has(key)) return tint("k", word);
      // 按条件 ["json", "jsonc", "yaml", "toml", "ini", "bibtex"].includes(lang) 选择处理路径；不满足时继续后续分支。
      // 返回 调用 esc 的结果，本次函数调用到此结束。
      if (["json", "jsonc", "yaml", "toml", "ini", "bibtex"].includes(lang)) return esc(word);
      // 按条件 /^\s*\(/.test(code.slice(at + word.length)) 选择处理路径；不满足时继续后续分支。
      // 返回 调用 tint 的结果，本次函数调用到此结束。
      if (/^\s*\(/.test(code.slice(at + word.length))) return tint("f", word);
      // 按条件 /^[A-Z][A-Za-z\d]*[a-z][A-Za-z\d]*$/.test(word) 选择处理路径；不满足时继续后续分支。
      // 返回 调用 tint 的结果，本次函数调用到此结束。
      if (/^[A-Z][A-Za-z\d]*[a-z][A-Za-z\d]*$/.test(word)) return tint("t", word);
      // 返回 调用 esc 的结果，本次函数调用到此结束。
      return esc(word);
    }, /[A-Za-z_$][\w$]*/);
  }
  // CODE_RULES.set：更新映射或指定状态。
  CODE_RULES.set(lang, rules);
  // 返回 rules，本次函数调用到此结束。
  return rules;
}

// highlight：在调用或事件触发时处理下方逻辑。 参数：code＝状态码、代码文本或错误代号；lang＝lang。
function highlight(code, lang) {
  // 更新 lang；采用 调用 String(lang || "").toLowerCase 的结果。
  lang = String(lang || "").toLowerCase();
  // 更新 lang；采用 按 Object.hasOwn(CODE_ALIASES, lang) 选择候选值。
  lang = Object.hasOwn(CODE_ALIASES, lang) ? CODE_ALIASES[lang] : lang;
  // 按条件 code.length > 60000 || !(Object.hasOwn(CODE_WORDS, lang) || ["latex", "bibtex", "ma 选择处理路径；不满足时继续后续分支。
  if (code.length > 60000 || !(Object.hasOwn(CODE_WORDS, lang) || ["latex", "bibtex", "markup"].includes(lang))) {
    // 返回 调用 esc 的结果，本次函数调用到此结束。
    return esc(code);
  }
  // rules：rules；此处为 调用 codeRules 的结果。 out：逐步构建的输出；此处为 空数组。
  const rules = codeRules(lang), out = [];
  // 按初始化、条件、递增顺序循环：at < code.length；逐次推进到边界。
  // at：当前处理位置或索引；此处为 0。
  for (let at = 0; at < code.length;) {
    // found：查询或匹配结果；此处为 false。
    let found = false;
    // 逐项遍历 rules；读取成员值。
    // kind：条目或事件类型；此处为 undefined（没有显式提供值）。 re：re；此处为 undefined（没有显式提供值）。
    for (const [kind, re] of rules) {
      // 更新 re.lastIndex；采用 at。
      re.lastIndex = at;
      // m：当前元数据或正则匹配结果；此处为 调用 re.exec 的结果。
      const m = re.exec(code);
      // 按条件 !m 选择处理路径；不满足时继续后续分支。
      // 跳过本次剩余处理，进入下一次循环。
      if (!m) continue;
      // out.push：按顺序保存新项。
      out.push(typeof kind === "function" ? kind(m, at, code) : tint(kind, m[0]));
      // 更新 at；采用 m[0].length。
      at += m[0].length;
      // 更新 found；采用 true。
      found = true;
      // 结束当前循环或 switch 分支。
      break;
    }
    // 按条件 !found 选择处理路径；不满足时继续后续分支。
    // out.push：按顺序保存新项。
    if (!found) out.push(esc(code[at++]));
  }
  // 返回 调用 out.join 的结果，本次函数调用到此结束。
  return out.join("");
}

// 代码内容块：在调用或事件触发时处理下方逻辑。 参数：code＝状态码、代码文本或错误代号；lang＝lang。
function codeBlock(code, lang) {
  // 返回 `<div class="code"><div class="code-bar"><span>${esc(lang || "")}</span>` + `<span ，本次函数调用到此结束。
  return `<div class="code"><div class="code-bar"><span>${esc(lang || "")}</span>`
    + `<span class="code-tools"><button type="button" data-wrap title="Wrap lines" aria-label="Wrap lines"`
    + ` aria-pressed="false">${glyph("wrap")}</button><button type="button" data-copy title="Copy code"`
    + ` aria-label="Copy code">${glyph("copy")}</button></span></div>`
    + `<pre><code>${highlight(code, lang)}</code></pre></div>`;
}

// ---- math -----------------------------------------------------------------------------------------------------------
// SYMBOLS：SYMBOLS；此处为 按字段组织的对象。
const SYMBOLS = {
  alpha: "α", beta: "β", gamma: "γ", delta: "δ", epsilon: "ϵ", varepsilon: "ε", zeta: "ζ", eta: "η", theta: "θ",
  vartheta: "ϑ", iota: "ι", kappa: "κ", lambda: "λ", mu: "μ", nu: "ν", xi: "ξ", pi: "π", varpi: "ϖ", rho: "ρ",
  varrho: "ϱ", sigma: "σ", varsigma: "ς", tau: "τ", upsilon: "υ", phi: "ϕ", varphi: "φ", chi: "χ", psi: "ψ",
  omega: "ω", Gamma: "Γ", Delta: "Δ", Theta: "Θ", Lambda: "Λ", Xi: "Ξ", Pi: "Π", Sigma: "Σ", Upsilon: "Υ",
  Phi: "Φ", Psi: "Ψ", Omega: "Ω",
  cdot: "·", times: "×", div: "÷", pm: "±", mp: "∓", le: "≤", leq: "≤", ge: "≥", geq: "≥", neq: "≠", ne: "≠",
  approx: "≈", equiv: "≡", sim: "∼", simeq: "≃", cong: "≅", propto: "∝", ll: "≪", gg: "≫", infty: "∞",
  to: "→", rightarrow: "→", leftarrow: "←", gets: "←", Rightarrow: "⇒", Leftarrow: "⇐", implies: "⇒",
  iff: "⇔", Leftrightarrow: "⇔", leftrightarrow: "↔", mapsto: "↦", uparrow: "↑", downarrow: "↓",
  in: "∈", notin: "∉", ni: "∋", subset: "⊂", supset: "⊃", subseteq: "⊆", supseteq: "⊇", cup: "∪", cap: "∩",
  setminus: "∖", emptyset: "∅", varnothing: "∅", forall: "∀", exists: "∃", neg: "¬", lnot: "¬", land: "∧",
  wedge: "∧", lor: "∨", vee: "∨", oplus: "⊕", otimes: "⊗", circ: "∘", bullet: "•", star: "⋆", ast: "∗",
  partial: "∂", nabla: "∇", sum: "∑", prod: "∏", coprod: "∐", int: "∫", iint: "∬", oint: "∮", sqrt: "√",
  ldots: "…", cdots: "⋯", vdots: "⋮", ddots: "⋱", dots: "…", prime: "′", degree: "°", angle: "∠",
  perp: "⊥", parallel: "∥", mid: "∣", vert: "|", Vert: "‖", langle: "⟨", rangle: "⟩", lfloor: "⌊",
  rfloor: "⌋", lceil: "⌈", rceil: "⌉", hbar: "ℏ", ell: "ℓ", Re: "ℜ", Im: "ℑ", aleph: "ℵ", top: "⊤", bot: "⊥",
  vdash: "⊢", models: "⊨", therefore: "∴", because: "∵", lbrace: "{", rbrace: "}", "{": "{", "}": "}",
  "|": "‖", "%": "%", "$": "$", "&": "&", "#": "#", _: "_", ",": " ", ";": " ", ":": " ", "!": "", " ": " ",
  quad: " ", qquad: "  ", colon: ":", backslash: "\\",
  iiint: "∭", bigcup: "⋃", bigcap: "⋂", bigvee: "⋁", bigwedge: "⋀", bigoplus: "⨁", bigotimes: "⨂",
  Updownarrow: "⇕", updownarrow: "↕", Uparrow: "⇑", Downarrow: "⇓",
  lvert: "|", rvert: "|", lVert: "‖", rVert: "‖", lparen: "(", rparen: ")", lt: "<", gt: ">",
  nexists: "∄", nmid: "∤", nparallel: "∦", nsubseteq: "⊈", nsupseteq: "⊉", subsetneq: "⊊", supsetneq: "⊋",
  nleq: "≰", ngeq: "≱", nsim: "≁", ncong: "≇", leqslant: "⩽", geqslant: "⩾", lesssim: "≲", gtrsim: "≳",
  prec: "≺", succ: "≻", preceq: "⪯", succeq: "⪰", asymp: "≍", doteq: "≐", triangleq: "≜", coloneqq: "≔",
  coloneq: "≔", eqqcolon: "≕", longrightarrow: "⟶", longleftarrow: "⟵", longleftrightarrow: "⟷",
  Longrightarrow: "⟹", Longleftarrow: "⟸", Longleftrightarrow: "⟺", impliedby: "⟸", longmapsto: "⟼",
  hookrightarrow: "↪", hookleftarrow: "↩", twoheadrightarrow: "↠", rightsquigarrow: "⇝", leadsto: "⇝",
  rightleftharpoons: "⇌", nearrow: "↗", searrow: "↘", swarrow: "↙", nwarrow: "↖", dagger: "†", ddagger: "‡",
  odot: "⊙", ominus: "⊖", oslash: "⊘", bigodot: "⨀", sqcup: "⊔", sqcap: "⊓", bigsqcup: "⨆", uplus: "⊎",
  sqsubseteq: "⊑", sqsupseteq: "⊒", triangle: "△", triangleleft: "◁", triangleright: "▷", diamond: "⋄",
  square: "□", Box: "□", blacksquare: "■", dashv: "⊣", vDash: "⊨", Vdash: "⊩", ltimes: "⋉", rtimes: "⋊",
  bowtie: "⋈", wr: "≀", complement: "∁", wp: "℘", imath: "ı", jmath: "ȷ", smallsetminus: "∖", checkmark: "✓",
};
// \not before a relation: the struck glyph where Unicode has one, else a combining stroke over what follows.
// NEGATED：NEGATED；此处为 按字段组织的对象。
const NEGATED = { "=": "≠", "&lt;": "≮", "&gt;": "≯", "∈": "∉", "∋": "∌", "⊂": "⊄", "⊃": "⊅", "⊆": "⊈", "⊇": "⊉",
  "≡": "≢", "∼": "≁", "≃": "≄", "≅": "≇", "≈": "≉", "∃": "∄", "∣": "∤", "∥": "∦", "≤": "≰", "≥": "≱", "≺": "⊀",
  "≻": "⊁", "⊢": "⊬", "⊨": "⊭" };
// NAMES：名称；此处为 创建 Set 实例。
const NAMES = new Set(("sin cos tan cot sec csc arcsin arccos arctan sinh cosh tanh log ln lg exp lim limsup liminf "
  + "max min sup inf det dim ker gcd lcm deg arg Pr mod bmod").split(" "));
// MATH_ALPHABETS：MATHALPHABETS；此处为 按字段组织的对象。
const MATH_ALPHABETS = {
  mathbb: { upper: 0x1d538, lower: 0x1d552, digit: 0x1d7d8,
    exceptions: { C: "ℂ", H: "ℍ", N: "ℕ", P: "ℙ", Q: "ℚ", R: "ℝ", Z: "ℤ" } },
  mathcal: { upper: 0x1d49c, lower: 0x1d4b6, exceptions: { B: "ℬ", E: "ℰ", F: "ℱ", H: "ℋ", I: "ℐ", L: "ℒ", M: "ℳ",
    R: "ℛ", e: "ℯ", g: "ℊ", o: "ℴ" } },
  mathfrak: { upper: 0x1d504, lower: 0x1d51e, exceptions: { C: "ℭ", H: "ℌ", I: "ℑ", R: "ℜ", Z: "ℨ" } },
};
// 更新 MATH_ALPHABETS.mathscr；采用 MATH_ALPHABETS.mathcal。
MATH_ALPHABETS.mathscr = MATH_ALPHABETS.mathcal;
// The wide ones are the characters Chromium stretches over the whole base: ^, ¯ and → stay one letter wide.
// ACCENTS：ACCENTS；此处为 按字段组织的对象。
const ACCENTS = { hat: "^", widehat: "\u0302", tilde: "~", widetilde: "~", dot: "˙", ddot: "¨", vec: "→",
  acute: "´", grave: "`", check: "ˇ", breve: "˘", bar: "¯", overline: "‾", overrightarrow: "\u20d7",
  overleftarrow: "←", overbrace: "⏞", underbrace: "⏟", underline: "_" };
// MATH_SPACES：MATHSPACES；此处为 按字段组织的对象。
const MATH_SPACES = { ",": ".167em", ":": ".222em", ";": ".278em", "!": "-.167em", " ": ".333em",
  quad: "1em", qquad: "2em", enspace: ".5em", thinspace: ".167em" };
// MATH_ENVS：MATHENVS；此处为 创建 Set 实例。
const MATH_ENVS = new Set(("matrix pmatrix bmatrix Bmatrix vmatrix Vmatrix smallmatrix cases aligned align align* "
  + "gathered gather gather* split equation equation* displaymath array dcases "
  + "multline multline* eqnarray eqnarray*").split(" "));
// Environments that are math with no dollars around them, which is how a model sometimes writes a numbered equation.
// BARE_ENVS：BAREENVS；此处为 /^\s*\\begin\{(equation\*?|align\*?|gather\*?)\}/。
const BARE_ENVS = /^\s*\\begin\{(equation\*?|align\*?|gather\*?)\}/;
// TEXT_SPACES：文本SPACES；此处为 按字段组织的对象。
const TEXT_SPACES = { ",": "\u2009", ":": "\u2005", ";": "\u2004", "!": "", quad: "\u2003", qquad: "\u2003\u2003" };
// MATH_STYLES：MATHSTYLES；此处为 按字段组织的对象。
const MATH_STYLES = { mathrm: "normal", mathit: "italic", mathbf: "bold", boldsymbol: "bold-italic",
  bm: "bold-italic", mathsf: "sans-serif", mathtt: "monospace", mathcal: "script", mathscr: "script",
  mathfrak: "fraktur" };

// Native MathML supplies layout, stretchy fences and accessibility without a font download or a TeX runtime.
// This is a bounded, deliberately non-executable TeX subset. Unknown or unfinished input stays visible as source.
// tex：在调用或事件触发时处理下方逻辑。 参数：source＝原始来源；display＝显示；nested＝nested。
function tex(source, display = false, nested = 0) {
  // src：来源；此处为 调用 String 的结果。
  const src = String(source);
  // 按条件 src.length > 12000 || nested > 4 选择处理路径；不满足时继续后续分支。
  // 返回 null，本次函数调用到此结束。
  if (src.length > 12000 || nested > 4) return null;
  // at：当前处理位置或索引；此处为 0。 depth：depth；此处为 0。 steps：步骤；此处为 0。
  let at = 0, depth = 0, steps = 0;
  // fail：fail；此处为 可重复调用的函数，函数体在调用时才执行。
  // fail：在调用或事件触发时处理下方逻辑。
  // 抛出 new Error("unsupported math")，交给调用方的错误路径处理。
  const fail = () => { throw new Error("unsupported math"); };
  // tag：节点标签；此处为 可重复调用的函数，函数体在调用时才执行。
  // 节点标签：在调用或事件触发时处理下方逻辑。 参数：name＝当前名称；body＝请求、响应或文档正文；attrs＝属性。
  const tag = (name, body, attrs = "") => `<${name}${attrs}>${body}</${name}>`;
  // row：当前行；此处为 可重复调用的函数，函数体在调用时才执行。
  // 行：在调用或事件触发时处理下方逻辑。 参数：body＝请求、响应或文档正文。
  const row = (body) => tag("mrow", body);
  // op：操作码；此处为 可重复调用的函数，函数体在调用时才执行。
  // 操作码：在调用或事件触发时处理下方逻辑。 参数：text＝当前文本；attrs＝属性。
  const op = (text, attrs = "") => tag("mo", esc(text), attrs);
  // skip：skip；此处为 可重复调用的函数，函数体在调用时才执行。
  // skip：在调用或事件触发时处理下方逻辑。
  const skip = () => {
    // 在 at < src.length 成立期间持续处理；循环体负责推进状态。
    while (at < src.length) {
      // 按条件 /\s/.test(src[at]) 选择处理路径；不满足时继续后续分支。
      // 推进 at 的计数，使后续判断使用最新状态。
      // 按条件 src[at] === "%" 选择处理路径；不满足时继续后续分支。
      // 在 at < src.length && src[at] !== "\n" 成立期间持续处理；循环体负责推进状态。
      // 结束当前循环或 switch 分支。
      if (/\s/.test(src[at])) at++;
      else if (src[at] === "%") { while (at < src.length && src[at] !== "\n") at++; }
      else break;
    }
  };
  // readCommand：读取命令；此处为 可重复调用的函数，函数体在调用时才执行。
  // 读取命令：在调用或事件触发时处理下方逻辑。
  const readCommand = () => {
    // m：当前元数据或正则匹配结果；此处为 调用 /^\\([a-zA-Z]+|[^\n])/.exec 的结果。
    const m = /^\\([a-zA-Z]+|[^\n])/.exec(src.slice(at));
    // 按条件 !m 选择处理路径；不满足时继续后续分支。
    // fail：调用fail操作。
    if (!m) fail();
    // 更新 at；采用 m[0].length。
    at += m[0].length;
    // 返回 m[1]，本次函数调用到此结束。
    return m[1];
  };
  // raw：尚未解析或规范化的原始输入；此处为 可重复调用的函数，函数体在调用时才执行。
  // 原始：在调用或事件触发时处理下方逻辑。
  const raw = () => {
    // skip：调用skip操作。
    skip();
    // 按条件 src[at++] !== "{" 选择处理路径；不满足时继续后续分支。
    // fail：调用fail操作。
    if (src[at++] !== "{") fail();
    // start：起始位置或起始状态；此处为 at。
    const start = at;
    // nested：nested；此处为 1。
    let nested = 1;
    // 在 at < src.length 成立期间持续处理；循环体负责推进状态。
    while (at < src.length) {
      // ch：当前字符；此处为 src[at++]。
      const ch = src[at++];
      // 按条件 ch === "\\" 选择处理路径；不满足时继续后续分支。
      // 推进 at 的计数，使后续判断使用最新状态。
      // 跳过本次剩余处理，进入下一次循环。
      if (ch === "\\") { at++; continue; }
      // 按条件 ch === "{" && ++nested > 64 选择处理路径；不满足时继续后续分支。
      // fail：调用fail操作。
      if (ch === "{" && ++nested > 64) fail();
      // 按条件 ch === "}" && --nested === 0 选择处理路径；不满足时继续后续分支。
      // 返回 调用 src.slice 的结果，本次函数调用到此结束。
      if (ch === "}" && --nested === 0) return src.slice(start, at - 1);
    }
    // 返回 调用 fail 的结果，本次函数调用到此结束。
    return fail();
  };
  // group：分组；此处为 可重复调用的函数，函数体在调用时才执行。
  // 分组：在调用或事件触发时处理下方逻辑。
  const group = () => {
    // skip：调用skip操作。
    skip();
    // 按条件 src[at] !== "{" 选择处理路径；不满足时继续后续分支。
    // 返回 atom(true).html，本次函数调用到此结束。
    if (src[at] !== "{") return atom(true).html;
    // 推进 at 的计数，使后续判断使用最新状态。
    at++;
    // html：HTML；此处为 调用 seq 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。
    const html = seq(() => src[at] === "}");
    // 按条件 src[at++] !== "}" 选择处理路径；不满足时继续后续分支。
    // fail：调用fail操作。
    if (src[at++] !== "}") fail();
    // 返回 html，本次函数调用到此结束。
    return html;
  };
  // delimiter：delimiter；此处为 可重复调用的函数，函数体在调用时才执行。
  // delimiter：在调用或事件触发时处理下方逻辑。
  const delimiter = () => {
    // skip：调用skip操作。
    skip();
    // escaped：escaped；此处为 src[at] === "\\"。 value：当前待处理的值；此处为 按 escaped 选择候选值。
    const escaped = src[at] === "\\", value = escaped ? readCommand() : src[at++];
    // text：当前文本；此处为 按 escaped 选择候选值。
    const text = escaped ? Object.hasOwn(SYMBOLS, value) ? SYMBOLS[value] : value
      : ({ "<": "⟨", ">": "⟩" })[value] || value;
    // 按条件 text === "." 选择处理路径；不满足时继续后续分支。
    // 返回 文本 ""，本次函数调用到此结束。
    if (text === ".") return "";
    // 按条件 !text || !"()[]{}|‖⟨⟩⌊⌋⌈⌉/\\↑↓↕⇑⇓⇕".includes(text) 选择处理路径；不满足时继续后续分支。
    // fail：调用fail操作。
    if (!text || !"()[]{}|‖⟨⟩⌊⌋⌈⌉/\\↑↓↕⇑⇓⇕".includes(text)) fail();
    // 返回 调用 op 的结果，本次函数调用到此结束。
    return op(text, ' stretchy="true" fence="true"');
  };
  // table：查询表；此处为 可重复调用的函数，函数体在调用时才执行。
  // 表：在调用或事件触发时处理下方逻辑。 参数：env＝子进程环境变量。
  const table = (env = "") => {
    // rows：屏幕行数或展示行集合；此处为 空数组。
    const rows = [];
    // alignment：alignment；此处为 文本 ""。 cells：终端显示单元；此处为 空数组。 bars：bars；此处为 空数组。 ruled：ruled；此处为 false。
    let alignment = "", cells = [], bars = [], ruled = false;
    // rules：rules；此处为 空数组。
    const rules = [];                                 // rows with an \hline above them
    // 按条件 env === "array" 选择处理路径；不满足时继续后续分支。
    if (env === "array") {
      // skip：调用skip操作。
      skip();
      // 按条件 /^\[[tbc]\]/.test(src.slice(at)) 选择处理路径；不满足时继续后续分支。
      // 更新 at；采用 3。
      if (/^\[[tbc]\]/.test(src.slice(at))) at += 3;
      // spec：协议配置；此处为 调用 raw().replace 的结果。 columns：终端可用列数；此处为 调用 spec.replace 的结果。
      const spec = raw().replace(/\s/g, ""), columns = spec.replace(/\|/g, "");
      // 按条件 !/^[lcr|]{1,64}$/.test(spec) || !/^[lcr]{1,32}$/.test(columns) 选择处理路径；不满足时继续后续分支。
      // fail：调用fail操作。
      if (!/^[lcr|]{1,64}$/.test(spec) || !/^[lcr]{1,32}$/.test(columns)) fail();
      // 更新 alignment；采用 调用 [...columns].map((c) => ({ l: "left", c: "center", r: "right" })[c]).join 的结果。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：c＝当前字符或组件。
      alignment = [...columns].map((c) => ({ l: "left", c: "center", r: "right" })[c]).join(" ");
      // a | in the column spec is a rule on that side of the column it touches
      // column：column；此处为 0。
      let column = 0;
      // 逐项遍历 spec；读取成员值。
      // c：当前字符或组件；此处为 undefined（没有显式提供值）。
      // 按条件 c === "|" 选择处理路径；不满足时继续后续分支。
      // bars.push：按顺序保存新项。
      // 推进 column 的计数，使后续判断使用最新状态。
      for (const c of spec) { if (c === "|") bars.push(column); else column++; }
    }
    // hlines：hlines；此处为 可重复调用的函数，函数体在调用时才执行。
    // hlines：在调用或事件触发时处理下方逻辑。
    const hlines = () => {
      // skip：调用skip操作。
      skip();
      // 在 env === "array" && /^\\hline(?![A-Za-z])/.test(src.slice(at)) 成立期间持续处理；循环体负责推进状态。
      // 更新 at；采用 6。
      // 更新 ruled；采用 true。
      // skip：调用skip操作。
      while (env === "array" && /^\\hline(?![A-Za-z])/.test(src.slice(at))) { at += 6; ruled = true; skip(); }
    };
    // ending：ending；此处为 可重复调用的函数，函数体在调用时才执行。
    // ending：在调用或事件触发时处理下方逻辑。
    const ending = () => env === "substack" ? src[at] === "}"
      : env ? src.startsWith("\\end", at) : at === src.length;
    // finish：收尾；此处为 可重复调用的函数，函数体在调用时才执行。
    // 收尾：在调用或事件触发时处理下方逻辑。
    const finish = () => {
      // 按条件 env === "substack" 选择处理路径；不满足时继续后续分支。
      // 推进 at 的计数，使后续判断使用最新状态。
      // 按条件 env && (readCommand() !== "end" || raw() !== env) 选择处理路径；不满足时继续后续分支。
      // fail：调用fail操作。
      if (env === "substack") at++;
      else if (env && (readCommand() !== "end" || raw() !== env)) fail();
    };
    // hlines：调用hlines操作。
    hlines();
    // 按条件 ruled 选择处理路径；不满足时继续后续分支。
    // rules.push：按顺序保存新项。
    // 更新 ruled；采用 false。
    if (ruled) { rules.push(0); ruled = false; }
    // 在 true 成立期间持续处理；循环体负责推进状态。
    while (true) {
      // 按条件 ++steps > 6000 || cells.length >= 32 || rows.length >= 256 选择处理路径；不满足时继续后续分支。
      // fail：调用fail操作。
      if (++steps > 6000 || cells.length >= 32 || rows.length >= 256) fail();
      // cells.push：按顺序保存新项。
      // 回调：在调用或事件触发时处理下方逻辑。
      cells.push(seq(() => ending() || src[at] === "&" || src.startsWith("\\\\", at)));
      // skip：调用skip操作。
      skip();
      // 按条件 ending() 选择处理路径；不满足时继续后续分支。
      if (ending()) {
        // rows.push：按顺序保存新项。
        rows.push(cells);
        // finish：调用收尾操作。
        finish();
        // 结束当前循环或 switch 分支。
        break;
      }
      // 按条件 src[at] === "&" 选择处理路径；不满足时继续后续分支。
      // 推进 at 的计数，使后续判断使用最新状态。
      // 跳过本次剩余处理，进入下一次循环。
      if (src[at] === "&") { at++; continue; }
      // 按条件 !src.startsWith("\\\\", at) 选择处理路径；不满足时继续后续分支。
      // fail：调用fail操作。
      if (!src.startsWith("\\\\", at)) fail();
      // 更新 at；采用 2。
      at += 2;
      // \\[6pt] asks for more room under the row; the length is not something to print
      // 更新 at；采用 (/^\*?(?:\[\s*-?[\d.]+\s*[a-z]{2}\s*\])?/.exec(src.slice(at)) || [""])[0].length。
      at += (/^\*?(?:\[\s*-?[\d.]+\s*[a-z]{2}\s*\])?/.exec(src.slice(at)) || [""])[0].length;
      // rows.push：按顺序保存新项。
      rows.push(cells);
      // 更新 cells；采用 空数组。
      cells = [];
      // hlines：调用hlines操作。
      hlines();
      // 按条件 ruled 选择处理路径；不满足时继续后续分支。
      // rules.push：按顺序保存新项。
      // 更新 ruled；采用 false。
      if (ruled) { rules.push(rows.length); ruled = false; }
      // 按条件 ending() 选择处理路径；不满足时继续后续分支。
      if (ending()) {
        // finish：调用收尾操作。
        finish();
        // 结束当前循环或 switch 分支。
        break;
      }
    }
    // 按条件 !env && rows.length === 1 && rows[0].length === 1 选择处理路径；不满足时继续后续分支。
    // 返回 rows[0][0]，本次函数调用到此结束。
    if (!env && rows.length === 1 && rows[0].length === 1) return rows[0][0];
    // columns：终端可用列数；此处为 调用 Math.max 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：r＝当前记录或红色通道。
    const columns = Math.max(...rows.map((r) => r.length));
    // 按条件 columns > 32 || rows.length > 256 选择处理路径；不满足时继续后续分支。
    // fail：调用fail操作。
    if (columns > 32 || rows.length > 256) fail();
    // 按条件 /^(align|split)/.test(env) 选择处理路径；不满足时继续后续分支。
    // 按条件 env === "cases" || env === "dcases" 选择处理路径；不满足时继续后续分支。
    // 更新 alignment；采用 文本 "left left"。
    // 按条件 env.startsWith("eqnarray") 选择处理路径；不满足时继续后续分支。
    // 更新 alignment；采用 文本 "right center left"。
    if (/^(align|split)/.test(env)) {
      // 更新 alignment；采用 调用 Array.from({ length: columns }, (_, i) => i % 2 ? "left" : "right").join 的结果。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：_＝此位置的值不需要后续使用；i＝当前遍历位置。
      alignment = Array.from({ length: columns }, (_, i) => i % 2 ? "left" : "right").join(" ");
    } else if (env === "cases" || env === "dcases") alignment = "left left";
    else if (env.startsWith("eqnarray")) alignment = "right center left";
    // multline：multline；此处为 env.startsWith("multline") && rows.length > 1。
    const multline = env.startsWith("multline") && rows.length > 1;   // first line left, last right, the rest centred
    // aligned：aligned；此处为 调用 /^(align|split)/.test 的结果。
    const aligned = /^(align|split)/.test(env);
    // attrs：属性；此处为 按变量插值得到的文本。
    const attrs = ` columnalign="${alignment || "center"}" class="${aligned ? "m-aligned" : "m-matrix"}"`;
    // MathML Core (Chromium) uses CSS alignment/spacing rather than the legacy mtable attributes.
    // aligns：aligns；此处为 调用 (alignment || "center").split 的结果。
    const aligns = (alignment || "center").split(" ");
    // html：HTML；此处为 调用 tag 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：r＝当前记录或红色通道；y＝纵坐标或当前行号。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：cell＝显示单元；i＝当前遍历位置。
    const html = tag("mtable", rows.map((r, y) => tag("mtr", r.map((cell, i) => {
      // align：align；此处为 按 multline && !y 选择候选值。
      const align = multline && !y ? "left" : multline && y === rows.length - 1 ? "right"
        : aligns[Math.min(i, aligns.length - 1)];
      // lines：文本行集合；此处为 (bars.includes(i) ? " m-rule-l" : "") + (bars.includes(i + 1) && i === columns - 1 。
      const lines = (bars.includes(i) ? " m-rule-l" : "")
        + (bars.includes(i + 1) && i === columns - 1 ? " m-rule-r" : "")
        + (rules.includes(y) ? " m-rule-t" : "")
        + (rules.includes(y + 1) && y === rows.length - 1 ? " m-rule-b" : "");
      // 返回 调用 tag 的结果，本次函数调用到此结束。
      return tag("mtd", env === "dcases" ? tag("mstyle", cell, ' displaystyle="true"') : cell,
        ` class="m-${align}${lines}"`);
    }).join(""))).join(""), attrs);
    // fences：fences；此处为 按字段组织的对象。
    const fences = { pmatrix: ["(", ")"], bmatrix: ["[", "]"], Bmatrix: ["{", "}"],
      vmatrix: ["|", "|"], Vmatrix: ["‖", "‖"], cases: ["{", ""], dcases: ["{", ""] };
    // 按条件 !Object.hasOwn(fences, env) 选择处理路径；不满足时继续后续分支。
    // 返回 html，本次函数调用到此结束。
    if (!Object.hasOwn(fences, env)) return html;
    // left：左侧内容或剩余量；此处为 fences[env]。 right：右侧内容；此处为 fences[env]。
    const [left, right] = fences[env];
    // 返回 调用 row 的结果，本次函数调用到此结束。
    return row(op(left, ' stretchy="true" fence="true"') + html
      + (right ? op(right, ' stretchy="true" fence="true"') : ""));
  };
  // command：要执行的命令；此处为 可重复调用的函数，函数体在调用时才执行。
  // 命令：在调用或事件触发时处理下方逻辑。
  const command = () => {
    // name：当前名称；此处为 调用 readCommand 的结果。
    const name = readCommand();
    // 按条件 ["frac", "dfrac", "tfrac", "cfrac", "binom", "dbinom", "tbinom"].includes(name) 选择处理路径；不满足时继续后续分支。
    if (["frac", "dfrac", "tfrac", "cfrac", "binom", "dbinom", "tbinom"].includes(name)) {
      // binom：binom；此处为 调用 name.endsWith 的结果。
      const binom = name.endsWith("binom");
      // html：HTML；此处为 调用 tag 的结果。
      let html = tag("mfrac", group() + group(), binom ? ' linethickness="0"' : "");
      // 按条件 binom 选择处理路径；不满足时继续后续分支。
      // 更新 html；采用 调用 row 的结果。
      if (binom) html = row(op("(") + html + op(")"));
      // 按条件 /^[dtc]/.test(name) 选择处理路径；不满足时继续后续分支。
      // 更新 html；采用 调用 tag 的结果。
      if (/^[dtc]/.test(name)) html = tag("mstyle", html, ` displaystyle="${name[0] !== "t"}"`);
      // 返回 按字段组织的对象，本次函数调用到此结束。
      return { html };
    }
    // 按条件 name === "sqrt" 选择处理路径；不满足时继续后续分支。
    if (name === "sqrt") {
      // skip：调用skip操作。
      skip();
      // index：索引或索引表；此处为 文本 ""。
      let index = "";
      // 按条件 src[at] === "[" 选择处理路径；不满足时继续后续分支。
      if (src[at] === "[") {
        // the index ends at its own bracket, not at one inside it: \sqrt[a[0]]{x}
        // close：关闭；此处为 ++at。 open：打开；此处为 1。
        let close = ++at, open = 1;
        // 按初始化、条件、递增顺序循环：close < src.length；逐次推进到边界。
        for (; close < src.length; close++) {
          // 按条件 src[close] === "\\" 选择处理路径；不满足时继续后续分支。
          // 推进 close 的计数，使后续判断使用最新状态。
          // 按条件 /[[{]/.test(src[close]) 选择处理路径；不满足时继续后续分支。
          // 推进 open 的计数，使后续判断使用最新状态。
          // 按条件 /[\]}]/.test(src[close]) && --open === 0 选择处理路径；不满足时继续后续分支。
          // 结束当前循环或 switch 分支。
          if (src[close] === "\\") close++;
          else if (/[[{]/.test(src[close])) open++;
          else if (/[\]}]/.test(src[close]) && --open === 0) break;
        }
        // 按条件 src[close] !== "]" 选择处理路径；不满足时继续后续分支。
        // fail：调用fail操作。
        if (src[close] !== "]") fail();
        // 更新 index；采用 调用 seq 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。
        index = seq(() => at >= close);
        // 按条件 at++ !== close 选择处理路径；不满足时继续后续分支。
        // fail：调用fail操作。
        if (at++ !== close) fail();
      }
      // 返回 按字段组织的对象，本次函数调用到此结束。
      return { html: index ? tag("mroot", group() + index) : tag("msqrt", group()) };
    }
    // 按条件 name === "left" 选择处理路径；不满足时继续后续分支。
    if (name === "left") {
      // left：左侧内容或剩余量；此处为 调用 delimiter 的结果。 body：请求、响应或文档正文；此处为 调用 seq 的结果。
      // 回调：在调用或事件触发时处理下方逻辑。
      const left = delimiter(), body = seq(() => /^\\right\b/.test(src.slice(at)));
      // 按条件 readCommand() !== "right" 选择处理路径；不满足时继续后续分支。
      // fail：调用fail操作。
      if (readCommand() !== "right") fail();
      // 返回 按字段组织的对象，本次函数调用到此结束。
      return { html: row(left + body + delimiter()) };
    }
    // 按条件 name === "middle" 选择处理路径；不满足时继续后续分支。
    // 返回 按字段组织的对象，本次函数调用到此结束。
    if (name === "middle") return { html: delimiter() };
    // 按条件 /^(?:big|Big|bigg|Bigg)[lrm]?$/.test(name) 选择处理路径；不满足时继续后续分支。
    if (/^(?:big|Big|bigg|Bigg)[lrm]?$/.test(name)) {
      // size：当前大小；此处为 { big: "1.2em", Big: "1.6em", bigg: "2em", Bigg: "2.4em" }[name.replace(/[lrm]$/, "。
      const size = { big: "1.2em", Big: "1.6em", bigg: "2em", Bigg: "2.4em" }[name.replace(/[lrm]$/, "")];
      // 返回 按字段组织的对象，本次函数调用到此结束。
      return { html: delimiter().replace('<mo ', `<mo minsize="${size}" maxsize="${size}" `) };
    }
    // 按条件 name === "substack" 选择处理路径；不满足时继续后续分支。
    if (name === "substack") {
      // skip：调用skip操作。
      skip();
      // 按条件 src[at++] !== "{" 选择处理路径；不满足时继续后续分支。
      // fail：调用fail操作。
      if (src[at++] !== "{") fail();
      // 返回 按字段组织的对象，本次函数调用到此结束。
      return { html: tag("mstyle", table("substack"), ' displaystyle="false"') };
    }
    // 按条件 name === "begin" 选择处理路径；不满足时继续后续分支。
    if (name === "begin") {
      // env：子进程环境变量；此处为 调用 raw 的结果。
      const env = raw();
      // 按条件 !MATH_ENVS.has(env) 选择处理路径；不满足时继续后续分支。
      // fail：调用fail操作。
      if (!MATH_ENVS.has(env)) fail();
      // 返回 按字段组织的对象，本次函数调用到此结束。
      return { html: table(env) };
    }
    // 按条件 ["text", "textrm", "textit", "textbf", "mbox", "operatorname"].includes(name) 选择处理路径；不满足时继续后续分支。
    if (["text", "textrm", "textit", "textbf", "mbox", "operatorname"].includes(name)) {
      // limits：额度；此处为 name === "operatorname" && src[at] === "*"。
      const limits = name === "operatorname" && src[at] === "*";
      // 按条件 limits 选择处理路径；不满足时继续后续分支。
      // 推进 at 的计数，使后续判断使用最新状态。
      if (limits) at++;
      // text：当前文本；此处为 调用 raw 的结果。
      const text = raw();
      // 按条件 /\\(?![{}%$&#_\\ ,:;!]|q?quad(?![A-Za-z]))/.test(text) 选择处理路径；不满足时继续后续分支。
      // fail：调用fail操作。
      if (/\\(?![{}%$&#_\\ ,:;!]|q?quad(?![A-Za-z]))/.test(text)) fail();
      // plain：纯文本；此处为 可重复调用的函数，函数体在调用时才执行。
      // 纯文本：在调用或事件触发时处理下方逻辑。 参数：part＝当前内容片段。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：_＝此位置的值不需要后续使用；space＝space。
      const plain = (part) => part.replace(/\\(q?quad|[,:;!])\s*/g, (_, space) => TEXT_SPACES[space])
        .replace(/\\([{}%$&#_\\ ])/g, "$1");
      // attrs：属性；此处为 按 name === "textbf" 选择候选值。
      const attrs = name === "textbf" ? ' class="m-textbf"'
        : name === "textit" ? ' class="m-textit"' : "";
      // 按条件 name === "operatorname" 选择处理路径；不满足时继续后续分支。
      // 返回 按字段组织的对象，本次函数调用到此结束。
      if (name === "operatorname") return { html: tag("mo", esc(plain(text)), attrs), limits };
      // $...$ inside \text{...} goes back to math, as in "if $x > 0$"; a lone dollar is a dollar
      // parts：拆分后的内容片段；此处为 调用 text.split 的结果。
      const parts = text.split(/(?<!\\)\$/);
      // 按条件 parts.length < 3 || parts.length % 2 === 0 选择处理路径；不满足时继续后续分支。
      // 返回 按字段组织的对象，本次函数调用到此结束。
      if (parts.length < 3 || parts.length % 2 === 0) return { html: tag("mtext", esc(plain(text)), attrs) };
      // 返回 按字段组织的对象，本次函数调用到此结束。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：part＝当前内容片段；i＝当前遍历位置。
      return { html: row(parts.map((part, i) => {
        // 按条件 i % 2 === 0 选择处理路径；不满足时继续后续分支。
        // 返回 按 part 选择候选值，本次函数调用到此结束。
        if (i % 2 === 0) return part ? tag("mtext", esc(plain(part)), attrs) : "";
        // 返回 tex(part, false, nested + 1) ?? fail()，本次函数调用到此结束。
        return tex(part, false, nested + 1) ?? fail();
      }).join("")) };
    }
    // 按条件 Object.hasOwn(MATH_ALPHABETS, name) 选择处理路径；不满足时继续后续分支。
    if (Object.hasOwn(MATH_ALPHABETS, name)) {
      // alphabet：alphabet；此处为 MATH_ALPHABETS[name]。
      const alphabet = MATH_ALPHABETS[name];
      // body：请求、响应或文档正文；此处为 调用 group().replace(/<mi>([A-Za-z])<\/mi>/g, (_, c) => { const letter = alphabet.except
      //  的结果。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：_＝此位置的值不需要后续使用；c＝当前字符或组件。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：whole＝完整内容；digits＝digits。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：d＝当前目录或记录。
      const body = group().replace(/<mi>([A-Za-z])<\/mi>/g, (_, c) => {
        // letter：letter；此处为 alphabet.exceptions[c] || String.fromCodePoint(c.charCodeAt(0) + (/[A-Z]/.test(c) ?。
        const letter = alphabet.exceptions[c] || String.fromCodePoint(c.charCodeAt(0)
          + (/[A-Z]/.test(c) ? alphabet.upper - 65 : alphabet.lower - 97));
        // 返回 调用 tag 的结果，本次函数调用到此结束。
        return tag("mi", letter, ' mathvariant="normal"');
      }).replace(/<mn>(\d+)<\/mn>/g, (whole, digits) => !alphabet.digit ? whole    // the indicator 𝟙
        : tag("mn", [...digits].map((d) => String.fromCodePoint(alphabet.digit + Number(d))).join("")));
      // 返回 按字段组织的对象，本次函数调用到此结束。
      return { html: body };
    }
    // 按条件 Object.hasOwn(MATH_STYLES, name) 选择处理路径；不满足时继续后续分支。
    if (Object.hasOwn(MATH_STYLES, name)) {
      // 返回 按字段组织的对象，本次函数调用到此结束。
      return { html: tag("mstyle", group(), ` mathvariant="${MATH_STYLES[name]}" class="m-${name}"`) };
    }
    // 按条件 Object.hasOwn(ACCENTS, name) 选择处理路径；不满足时继续后续分支。
    if (Object.hasOwn(ACCENTS, name)) {
      // below：below；此处为 name === "underline" || name === "underbrace"。
      const below = name === "underline" || name === "underbrace";
      // 返回 按字段组织的对象，本次函数调用到此结束。
      return { html: tag(below ? "munder" : "mover", group() + op(ACCENTS[name], ' stretchy="true"'),
        below ? ' accentunder="true"' : ' accent="true"'), forceLimits: name.endsWith("brace") };
    }
    // 按条件 ["overset", "underset", "stackrel"].includes(name) 选择处理路径；不满足时继续后续分支。
    if (["overset", "underset", "stackrel"].includes(name)) {
      // over：over；此处为 调用 group 的结果。 base：基准路径或基准状态；此处为 调用 group 的结果。
      const over = group(), base = group();
      // 返回 按字段组织的对象，本次函数调用到此结束。
      return { html: tag(name === "underset" ? "munder" : "mover", base + over) };
    }
    // 按条件 ["displaystyle", "textstyle", "scriptstyle", "scriptscriptstyle"].includes(name) 选择处理路径；不满足时继续后续分支。
    if (["displaystyle", "textstyle", "scriptstyle", "scriptscriptstyle"].includes(name)) {
      // previous：上一次的值；此处为 display。
      const previous = display;
      // 更新 display；采用 name === "displaystyle"。
      display = name === "displaystyle";
      // body：请求、响应或文档正文；此处为 undefined（没有显式提供值）。
      let body;
      // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
      // 更新 body；采用 调用 seq 的结果。
      // 回调：在调用或事件触发时处理下方逻辑。
      // 更新 display；采用 previous。
      try { body = seq(() => src[at] === "}" || src[at] === "&" || /^\\(?:\\|end\b|right\b)/.test(src.slice(at))); }
      finally { display = previous; }
      // size：当前大小；此处为 按 name === "scriptstyle" 选择候选值。
      const size = name === "scriptstyle" ? "1" : name === "scriptscriptstyle" ? "2" : "0";
      // 返回 按字段组织的对象，本次函数调用到此结束。
      return { html: tag("mstyle", body, ` displaystyle="${name === "displaystyle"}" scriptlevel="${size}"`) };
    }
    // 按条件 Object.hasOwn(MATH_SPACES, name) 选择处理路径；不满足时继续后续分支。
    // 返回 按字段组织的对象，本次函数调用到此结束。
    if (Object.hasOwn(MATH_SPACES, name)) return { html: `<mspace width="${MATH_SPACES[name]}"></mspace>` };
    // 按条件 name === "pmod" 选择处理路径；不满足时继续后续分支。
    if (name === "pmod") {
      // 返回 按字段组织的对象，本次函数调用到此结束。
      return { html: row(`<mspace width="${display ? "1em" : ".444em"}"></mspace>` + op("(") + tag("mi", "mod")
        + '<mspace width=".333em"></mspace>' + group() + op(")")) };
    }
    // 按条件 /^[lr][vV]ert$/.test(name) 选择处理路径；不满足时继续后续分支。
    if (/^[lr][vV]ert$/.test(name)) {                 // said to open or close, so both bars are set alike
      // 返回 按字段组织的对象，本次函数调用到此结束。
      return { html: op(SYMBOLS[name], ` form="${name[0] === "l" ? "prefix" : "postfix"}" stretchy="false"`) };
    }
    // 按条件 name === "not" 选择处理路径；不满足时继续后续分支。
    if (name === "not") {
      // struck：struck；此处为 调用 /^<(mo|mi)[^>]*>([^<]+)<\/\1>$/.exec 的结果。
      const struck = /^<(mo|mi)[^>]*>([^<]+)<\/\1>$/.exec(atom(true).html);
      // 按条件 !struck 选择处理路径；不满足时继续后续分支。
      // fail：调用fail操作。
      if (!struck) fail();
      // 返回 按字段组织的对象，本次函数调用到此结束。
      return { html: tag("mo", NEGATED[struck[2]] || struck[2] + "\u0338") };
    }
    // 按条件 name === "nonumber" || name === "notag" 选择处理路径；不满足时继续后续分支。
    // 返回 按字段组织的对象，本次函数调用到此结束。
    if (name === "nonumber" || name === "notag") return { html: "" };
    // 按条件 name === "label" 选择处理路径；不满足时继续后续分支。
    // raw：调用原始操作。
    // 返回 按字段组织的对象，本次函数调用到此结束。
    if (name === "label") { raw(); return { html: "" }; }
    // 按条件 name === "tag" 选择处理路径；不满足时继续后续分支。
    if (name === "tag") {
      // bare：bare；此处为 src[at] === "*"。
      const bare = src[at] === "*";
      // 按条件 bare 选择处理路径；不满足时继续后续分支。
      // 推进 at 的计数，使后续判断使用最新状态。
      if (bare) at++;
      // label：用于显示的简短标签；此处为 调用 raw 的结果。
      const label = raw();
      // 按条件 /[\\$]/.test(label) 选择处理路径；不满足时继续后续分支。
      // fail：调用fail操作。
      if (/[\\$]/.test(label)) fail();
      // 返回 按字段组织的对象，本次函数调用到此结束。
      return { html: '<mspace width="2em"></mspace>' + tag("mtext", esc(bare ? label : `(${label})`)) };
    }
    // 按条件 name === "boxed" 选择处理路径；不满足时继续后续分支。
    // 返回 按字段组织的对象，本次函数调用到此结束。
    if (name === "boxed") return { html: tag("mrow", group(), ' class="m-boxed"') };
    // 按条件 name === "phantom" 选择处理路径；不满足时继续后续分支。
    // 返回 按字段组织的对象，本次函数调用到此结束。
    if (name === "phantom") return { html: tag("mphantom", group()) };
    // 按条件 name === "vphantom" 选择处理路径；不满足时继续后续分支。
    // 返回 按字段组织的对象，本次函数调用到此结束。
    if (name === "vphantom") return { html: tag("mpadded", tag("mphantom", group()), ' width="0"') };
    // 按条件 name === "hphantom" 选择处理路径；不满足时继续后续分支。
    // 返回 按字段组织的对象，本次函数调用到此结束。
    if (name === "hphantom") return { html: tag("mpadded", tag("mphantom", group()), ' height="0" depth="0"') };
    // 按条件 /^x(right|left|leftright|Right|Left|Leftright)arrow$/.test(name) || name === "xmaps 选择处理路径；不满足时继续后续分支。
    if (/^x(right|left|leftright|Right|Left|Leftright)arrow$/.test(name) || name === "xmapsto") {
      // skip：调用skip操作。
      skip();
      // under：under；此处为 文本 ""。
      let under = "";
      // 按条件 src[at] === "[" 选择处理路径；不满足时继续后续分支。
      if (src[at] === "[") {
        // 推进 at 的计数，使后续判断使用最新状态。
        at++;
        // 更新 under；采用 调用 seq 的结果。
        // 回调：在调用或事件触发时处理下方逻辑。
        under = seq(() => src[at] === "]");
        // 按条件 src[at++] !== "]" 选择处理路径；不满足时继续后续分支。
        // fail：调用fail操作。
        if (src[at++] !== "]") fail();
      }
      // The long arrow as an identifier: Chromium sets a label far above an operator and does not stretch it anyway.
      // kind：条目或事件类型；此处为 调用 name.slice 的结果。 long：完整；此处为 (/^[A-Z]/.test(kind) ? "Long" : "long") + kind.toLowerCase
      // ()。
      const kind = name.slice(1), long = (/^[A-Z]/.test(kind) ? "Long" : "long") + kind.toLowerCase();
      // over：over；此处为 调用 group 的结果。 arrow：arrow；此处为 调用 tag 的结果。
      const over = group(), arrow = tag("mi", SYMBOLS[long], ' mathvariant="normal"');
      // gap：gap；此处为 文本 '<mspace width=".278em"></mspace>'。
      const gap = '<mspace width=".278em"></mspace>';
      // 返回 按字段组织的对象，本次函数调用到此结束。
      return { html: gap + (under ? tag("munderover", arrow + under + over) : tag("mover", arrow + over)) + gap };
    }
    // 按条件 NAMES.has(name) 选择处理路径；不满足时继续后续分支。
    if (NAMES.has(name)) {
      // 返回 按字段组织的对象，本次函数调用到此结束。
      return { html: tag("mo", name === "bmod" ? "mod" : name, ' form="prefix"'),
        limits: /^(lim|limsup|liminf|max|min|sup|inf)$/.test(name) };
    }
    // 按条件 Object.hasOwn(SYMBOLS, name) 选择处理路径；不满足时继续后续分支。
    if (Object.hasOwn(SYMBOLS, name)) {
      // symbol：symbol；此处为 SYMBOLS[name]。
      const symbol = SYMBOLS[name];
      // large：large；此处为 调用 /^(sum|prod|coprod|int|iint|iiint|oint|bigcup|bigcap|bigvee|bigwedge|bigoplus|bigot 的结果
      // 。
      const large = /^(sum|prod|coprod|int|iint|iiint|oint|bigcup|bigcap|bigvee|bigwedge|bigoplus|bigotimes)$/
        .test(name);
      // identifier：identifier；此处为 调用 /^[\p{L}]$/u.test 的结果。
      const identifier = /^[\p{L}]$/u.test(symbol);
      // 返回 按字段组织的对象，本次函数调用到此结束。
      return { html: identifier ? tag("mi", symbol) : op(symbol, large ? ' largeop="true"' : ""),
        limits: large && !/int$/.test(name) };
    }
    // 返回 调用 fail 的结果，本次函数调用到此结束。
    return fail();
  };
  // atom：atom；此处为 可重复调用的函数，函数体在调用时才执行。
  // atom：在调用或事件触发时处理下方逻辑。 参数：single＝single。
  const atom = (single = false) => {
    // 按条件 ++depth > 64 || ++steps > 6000 选择处理路径；不满足时继续后续分支。
    // fail：调用fail操作。
    if (++depth > 64 || ++steps > 6000) fail();
    // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
    // 推进 depth 的计数，使后续判断使用最新状态。
    try {
      // skip：调用skip操作。
      skip();
      // c：当前字符或组件；此处为 src[at]。
      const c = src[at];
      // 按条件 c === undefined || /[}_^&]/.test(c) 选择处理路径；不满足时继续后续分支。
      // fail：调用fail操作。
      if (c === undefined || /[}_^&]/.test(c)) fail();
      // 按条件 c === "\\" 选择处理路径；不满足时继续后续分支。
      // 返回 调用 command 的结果，本次函数调用到此结束。
      if (c === "\\") return command();
      // 按条件 c === "{" 选择处理路径；不满足时继续后续分支。
      // 返回 按字段组织的对象，本次函数调用到此结束。
      if (c === "{") return { html: group() };
      // number：编号；此处为 调用 (single ? /^\d/ : /^(?:\d+(?:\.\d+)?|\.\d+)/).exec 的结果。
      const number = (single ? /^\d/ : /^(?:\d+(?:\.\d+)?|\.\d+)/).exec(src.slice(at));
      // 按条件 number 选择处理路径；不满足时继续后续分支。
      // 更新 at；采用 number[0].length。
      // 返回 按字段组织的对象，本次函数调用到此结束。
      if (number) { at += number[0].length; return { html: tag("mn", number[0]) }; }
      // ch：当前字符；此处为 调用 String.fromCodePoint 的结果。
      const ch = String.fromCodePoint(src.codePointAt(at));
      // 更新 at；采用 ch.length。
      at += ch.length;
      // 按条件 /[\p{L}\p{N}]/u.test(ch) 选择处理路径；不满足时继续后续分支。
      // 返回 按字段组织的对象，本次函数调用到此结束。
      if (/[\p{L}\p{N}]/u.test(ch)) return { html: tag("mi", esc(ch)) };
      // 按条件 c === "~" 选择处理路径；不满足时继续后续分支。
      // 返回 按字段组织的对象，本次函数调用到此结束。
      if (c === "~") return { html: '<mspace width=".333em"></mspace>' };
      // 返回 按字段组织的对象，本次函数调用到此结束。
      return { html: op(({ "-": "−", "*": "∗", "'": "′" })[c] || ch,
        /[()[\]]/.test(c) ? ' stretchy="false"' : "") };
    } finally { depth--; }
  };
  // scripted：scripted；此处为 可重复调用的函数，函数体在调用时才执行。
  // scripted：在调用或事件触发时处理下方逻辑。
  const scripted = () => {
    // base：基准路径或基准状态；此处为 调用 atom 的结果。
    const base = atom();
    // sub：sub；此处为 文本 ""。 sup：sup；此处为 文本 ""。 primes：primes；此处为 文本 ""。
    let sub = "", sup = "", primes = "";
    // limits：额度；此处为 base.forceLimits || (base.limits && display)。
    let limits = base.forceLimits || (base.limits && display);
    // 在 true 成立期间持续处理；循环体负责推进状态。
    while (true) {
      // skip：调用skip操作。
      skip();
      // mode：当前处理模式；此处为 调用 /^\\(limits|nolimits)(?![A-Za-z])/.exec 的结果。
      const mode = /^\\(limits|nolimits)(?![A-Za-z])/.exec(src.slice(at));
      // 按条件 mode 选择处理路径；不满足时继续后续分支。
      if (mode) {
        // 更新 at；采用 mode[0].length。
        at += mode[0].length;
        // 更新 limits；采用 mode[1] === "limits"。
        limits = mode[1] === "limits";
        // Explicit limits stay above/below even when the operator dictionary would move them inline.
        // 按条件 limits 选择处理路径；不满足时继续后续分支。
        // 更新 base.html；采用 调用 base.html.replace 的结果。
        if (limits) base.html = base.html.replace(/^<mo(?=[ >])/, '<mo movablelimits="false"');
        // 跳过本次剩余处理，进入下一次循环。
        continue;
      }
      // kind：条目或事件类型；此处为 src[at]。
      const kind = src[at];
      // 按条件 kind !== "_" && kind !== "^" && kind !== "'" 选择处理路径；不满足时继续后续分支。
      // 结束当前循环或 switch 分支。
      if (kind !== "_" && kind !== "^" && kind !== "'") break;
      // 推进 at 的计数，使后续判断使用最新状态。
      at++;
      // 按条件 kind === "'" 选择处理路径；不满足时继续后续分支。
      // 按条件 kind === "_" 选择处理路径；不满足时继续后续分支。
      // 按条件 sub 选择处理路径；不满足时继续后续分支。
      // fail：调用fail操作。
      // 更新 sub；采用 调用 group 的结果。
      // 按条件 sup 选择处理路径；不满足时继续后续分支。
      // 更新 sup；采用 调用 group 的结果。
      if (kind === "'") {
        // 按条件 sup || primes 选择处理路径；不满足时继续后续分支。
        // fail：调用fail操作。
        if (sup || primes) fail();
        // 更新 primes；采用 文本 "′"。
        primes = "′";
        // 在 src[at] === "'" 成立期间持续处理；循环体负责推进状态。
        // 更新 primes；采用 文本 "′"。
        // 推进 at 的计数，使后续判断使用最新状态。
        while (src[at] === "'") { primes += "′"; at++; }
      } else if (kind === "_") { if (sub) fail(); sub = group(); }
      else { if (sup) fail(); sup = group(); }
    }
    // an operator after the prime (A'^\top) is a mark there, not something to set space around
    // 按条件 primes 选择处理路径；不满足时继续后续分支。
    // 更新 sup；采用 按 sup 选择候选值。
    if (primes) sup = sup ? row(op(primes) + sup.replace(/^<mo>/, '<mo lspace="0" rspace="0">')) : op(primes);
    // 按条件 !sub && !sup 选择处理路径；不满足时继续后续分支。
    // 返回 base.html，本次函数调用到此结束。
    if (!sub && !sup) return base.html;
    // name：当前名称；此处为 按 limits 选择候选值。
    const name = limits ? sub && sup ? "munderover" : sub ? "munder" : "mover"
      : sub && sup ? "msubsup" : sub ? "msub" : "msup";
    // 返回 调用 tag 的结果，本次函数调用到此结束。
    return tag(name, base.html + sub + sup);
  };
  // seq：本页面递增修订号，防止过期请求覆盖新状态；此处为 可重复调用的函数，函数体在调用时才执行。
  // 修订号：在调用或事件触发时处理下方逻辑。 参数：stop＝停止。
  const seq = (stop) => {
    // 按条件 ++depth > 64 选择处理路径；不满足时继续后续分支。
    // fail：调用fail操作。
    if (++depth > 64) fail();
    // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
    // 推进 depth 的计数，使后续判断使用最新状态。
    try {
      // out：逐步构建的输出；此处为 空数组。
      const out = [];
      // skip：调用skip操作。
      skip();
      // 在 at < src.length && !stop() 成立期间持续处理；循环体负责推进状态。
      while (at < src.length && !stop()) {
        // out.push：按顺序保存新项。
        out.push(scripted());
        // skip：调用skip操作。
        skip();
      }
      // 返回 调用 row 的结果，本次函数调用到此结束。
      return row(out.join(""));
    } finally { depth--; }
  };
  // 把可能失败的操作放在 try 中；catch 处理失败，finally 负责必须执行的收尾。
  // 返回 调用 table 的结果，本次函数调用到此结束。
  // 返回 null，本次函数调用到此结束。
  try { return table(); } catch { return null; }
}

// Keep the original TeX in semantics for assistive tools; unsupported input is escaped, never silently dropped.
// mathHTML：在调用或事件触发时处理下方逻辑。 参数：source＝原始来源；display＝显示；block＝当前内容块。
function mathHtml(source, display, block = false) {
  // 更新 source；采用 调用 source.trim 的结果。
  source = source.trim();
  // drawn：drawn；此处为 调用 tex 的结果。 cls：当前类，供类方法创建或访问同类对象；此处为 按 display 选择候选值。
  const drawn = tex(source, display), cls = display ? "math display" : "math";
  // 按条件 drawn === null 选择处理路径；不满足时继续后续分支。
  // 返回 按变量插值得到的文本，本次函数调用到此结束。
  if (drawn === null) return `<code class="${cls} m-src">${esc(source)}</code>`;
  // tag：节点标签；此处为 按 block 选择候选值。
  const tag = block ? "div" : "span";
  // 返回 `<${tag} class="${cls}" title="${esc(source)}">` + `<math xmlns="http://www.w3.org/，本次函数调用到此结束。
  return `<${tag} class="${cls}" title="${esc(source)}">`
    + `<math xmlns="http://www.w3.org/1998/Math/MathML" display="${display ? "block" : "inline"}">`
    + `<semantics>${drawn}<annotation encoding="application/x-tex">${esc(source)}</annotation></semantics>`
    + `</math></${tag}>`;
}

// Currency and shell variables are not math. Escaped dollars stay text, including inside an unfinished stream.
// INLINE_MATH：内联MATH；此处为 创建 RegExp 实例。
const INLINE_MATH = new RegExp([
  /(?<!\\)\\\(([\s\S]+?)\\\)/.source, /(?<!\\)\\\[([\s\S]+?)\\\]/.source,
  /(?<!\\)\$\$([\s\S]+?)(?<=(?<!\\)(?:\\\\)*)\$\$/.source,   // a row's \\ before the end does not escape it
  /(?<![\\$\w])\$(?=\S)((?:\\\$|[^$\n])+?)(?<=\S)(?<!\\)\$(?![\w$({])/.source,
].join("|"), "g");
// Short names, numbers and punctuation with no word among them are a formula too: f(x), O(n), (a, b), -x, n!.
// PLAIN_MATH：纯文本MATH；此处为 /^(?=.*[A-Za-z\d])(?!.*[A-Za-z]{3})[A-Za-z\d'()[\],.!:;* /\s-]+$/。
const PLAIN_MATH = /^(?=.*[A-Za-z\d])(?!.*[A-Za-z]{3})[A-Za-z\d'()[\],.!:;*/\s-]+$/;
// looksLikeMath：looksLikeMath；此处为 可重复调用的函数，函数体在调用时才执行。
// looksLikeMath：在调用或事件触发时处理下方逻辑。 参数：s＝当前字符串或状态对象。
const looksLikeMath = (s) => /^\d+$/.test(s) || /^[A-Za-z]$/.test(s)
  || (/[\\^_=+<>{}|]|^[A-Za-z]{1,2}('*)$|^[A-Za-z]\w?\s*[-*/]\s*\w|\d/.test(s) || PLAIN_MATH.test(s))
  && !/^\d+([.,]\d+)?$/.test(s.trim());
// Where a line holds math, so that a | or a \| in a formula is left to the formula.
// mathSpans：在调用或事件触发时处理下方逻辑。 参数：line＝当前一行文本。
function mathSpans(line) {
  // spans：spans；此处为 空数组。
  const spans = [];
  // 逐项遍历 line.replace(/`[^`\n]+`/g, (code) => " ".repeat(code.length)).matchAll(INLINE_MATH)；读取成员值。
  // m：当前元数据或正则匹配结果；此处为 undefined（没有显式提供值）。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：code＝状态码、代码文本或错误代号。
  for (const m of line.replace(/`[^`\n]+`/g, (code) => " ".repeat(code.length)).matchAll(INLINE_MATH)) {
    // 按条件 m[4] === undefined || looksLikeMath(m[4]) 选择处理路径；不满足时继续后续分支。
    // spans.push：按顺序保存新项。
    if (m[4] === undefined || looksLikeMath(m[4])) spans.push([m.index, m.index + m[0].length]);
  }
  // 返回 spans，本次函数调用到此结束。
  return spans;
}

// ---- Markdown -------------------------------------------------------------------------------------------------------
// Match escaped text without swallowing HTML entities used as quotes or angle brackets, or held inline markup.
// bareWebLinks：在调用或事件触发时处理下方逻辑。 参数：source＝原始来源；link＝link。
function bareWebLinks(source, link) {
  // address：地址；此处为 创建 RegExp 实例。
  const address = new RegExp(/(?<![\w/@.+-])https?:\/\//.source
    + /(?:(?!&(?:lt|gt|quot|#39);)[^\s<>\u0000-\u0003，。！？；：、“”‘’（）【】《》])+/.source, "gi");
  // 返回 调用 source.replace 的结果，本次函数调用到此结束。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：whole＝完整内容。
  return source.replace(address, (whole) => {
    // href：href；此处为 whole。
    let href = whole;
    // Sentence punctuation and unmatched wrappers belong to the prose, not to the destination.
    // 在 href 成立期间持续处理；循环体负责推进状态。
    while (href) {
      // last：最后一项或上次状态；此处为 调用 href.slice 的结果。 open：打开；此处为 { ")": "(", "]": "[", "}": "{" }[last]。
      const last = href.slice(-1), open = { ")": "(", "]": "[", "}": "{" }[last];
      // 按条件 open 选择处理路径；不满足时继续后续分支。
      // 按条件 !/[.,;:!?*~]/.test(last) || /&(?:amp|lt|gt|quot|#39);$/.test(href) 选择处理路径；不满足时继续后续分支。
      // 结束当前循环或 switch 分支。
      if (open) {
        // 按条件 href.split(last).length <= href.split(open).length 选择处理路径；不满足时继续后续分支。
        // 结束当前循环或 switch 分支。
        if (href.split(last).length <= href.split(open).length) break;
      } else if (!/[.,;:!?*~]/.test(last) || /&(?:amp|lt|gt|quot|#39);$/.test(href)) break;
      // 更新 href；采用 调用 href.slice 的结果。
      href = href.slice(0, -1);
    }
    // 按条件 !/^https?:\/\/.+$/i.test(href) 选择处理路径；不满足时继续后续分支。
    // 返回 whole，本次函数调用到此结束。
    if (!/^https?:\/\/.+$/i.test(href)) return whole;
    // 返回 link(href, href) + whole.slice(href.length)，本次函数调用到此结束。
    return link(href, href) + whole.slice(href.length);
  });
}

// 内联：在调用或事件触发时处理下方逻辑。 参数：source＝原始来源。
function inline(source) {
  // code first, then math: a $ in `code` is code; both are put back once the rest is marked up
  // codes：codes；此处为 空数组。 maths：maths；此处为 空数组。
  const codes = [], maths = [];
  // s：当前字符串或状态对象；此处为 调用 String(source).replace(/[\u0000-\u0003]/g, "").replace(/`([^`\n]+)`/g, (_, code) => 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：_＝此位置的值不需要后续使用；code＝状态码、代码文本或错误代号。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：whole＝完整内容；paren＝paren；bracket＝bracket；double＝double；dollar＝dollar。
  let s = String(source).replace(/[\u0000-\u0003]/g, "").replace(/`([^`\n]+)`/g, (_, code) => {
    // codes.push：按顺序保存新项。
    codes.push(esc(code));
    // 返回 按变量插值得到的文本，本次函数调用到此结束。
    return `\u0000${codes.length - 1}\u0000`;
  }).replace(INLINE_MATH, (whole, paren, bracket, double, dollar) => {
    // body：请求、响应或文档正文；此处为 paren ?? bracket ?? double ?? dollar。
    const body = paren ?? bracket ?? double ?? dollar;
    // 按条件 dollar !== undefined && !looksLikeMath(dollar) 选择处理路径；不满足时继续后续分支。
    // 返回 whole，本次函数调用到此结束。
    if (dollar !== undefined && !looksLikeMath(dollar)) return whole;
    // maths.push：按顺序保存新项。
    maths.push(mathHtml(body, double !== undefined || bracket !== undefined));
    // 返回 按变量插值得到的文本，本次函数调用到此结束。
    return `\u0002${maths.length - 1}\u0002`;
  });
  // 更新 s；采用 调用 esc 的结果。
  s = esc(s);
  // links：links；此处为 空数组。
  const links = [];
  // hold：hold；此处为 可重复调用的函数，函数体在调用时才执行。
  // hold：在调用或事件触发时处理下方逻辑。 参数：html＝HTML。
  // links.push：按顺序保存新项。
  // 返回 按变量插值得到的文本，本次函数调用到此结束。
  const hold = (html) => { links.push(html); return `\u0001${links.length - 1}\u0001`; };
  // an image of the machine's own (a path) is shown, fetched through the session; one on the web stays a link
  // 更新 s；采用 调用 s.replace 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：_＝此位置的值不需要后续使用；alt＝alt；src＝来源。
  s = s.replace(/!\[([^\]\n]*)\]\(([^\s)]+)\)/g, (_, alt, src) => hold(/^https?:\/\//.test(src)
    ? webLink(src, alt || src)
    : `<img class="md-img" alt="${alt}" data-path="${src}">`));
  // an address may hold parentheses of its own (Wikipedia's do): a pair inside it is part of it
  // link：link；此处为 可重复调用的函数，函数体在调用时才执行。
  // link：在调用或事件触发时处理下方逻辑。 参数：href＝href；text＝当前文本。
  const link = (href, text) => hold(webLink(href, text));
  // destination：destination；此处为 创建 RegExp 实例。
  const destination = new RegExp(/\[([^\]\n]+)\]\([ \t]*/.source
    + /(&lt;[^\n]*?&gt;|(?:[^\s()\u0000-\u0003]|\([^\s()\u0000-\u0003]*\))+)/.source
    + /(?:\s+&quot;[^\n]*?&quot;)?[ \t]*\)/.source, "g");
  // 更新 s；采用 调用 s.replace(destination, (whole, text, raw) => { const href = raw.startsWith("&lt;")  的结果。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：whole＝完整内容；text＝当前文本；raw＝尚未解析或规范化的原始输入。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：_＝此位置的值不需要后续使用；href＝href。
  s = s.replace(destination, (whole, text, raw) => {
    // href：href；此处为 按 raw.startsWith("&lt;") 选择候选值。
    const href = raw.startsWith("&lt;") ? raw.slice(4, -4) : raw;
    // 按条件 !href || /[\u0000-\u0003]/.test(href) 选择处理路径；不满足时继续后续分支。
    // 返回 whole，本次函数调用到此结束。
    if (!href || /[\u0000-\u0003]/.test(href)) return whole;
    // 按条件 /^https?:\/\//i.test(href) 选择处理路径；不满足时继续后续分支。
    // 返回 调用 link 的结果，本次函数调用到此结束。
    if (/^https?:\/\//i.test(href)) return link(href, text);
    // 按条件 /^(?:[a-z][a-z0-9+.-]*:|[?#]|\/\/|\\)/i.test(href) && !/^file:\/\//i.test(href) &&  选择处理路径；不满足时继续后续分支。
    // 返回 whole，本次函数调用到此结束。
    if (/^(?:[a-z][a-z0-9+.-]*:|[?#]|\/\/|\\)/i.test(href)
        && !/^file:\/\//i.test(href) && !/^[a-z]:[/\\]/i.test(href)) return whole;
    // 返回 调用 hold 的结果，本次函数调用到此结束。
    return hold(`<span class="file-link"><button type="button" class="file-open" data-file="${href}"`
      + ` title="Preview ${href}">${fileIcon(href)}${text}</button>`
      + `<button type="button" class="file-more" data-file="${href}"`
      + ` aria-label="File actions: ${href}" title="File actions" aria-haspopup="menu">⋯</button></span>`);
  }).replace(/&lt;(https?:\/\/(?:(?!&(?:lt|gt);)[^\s\u0000-\u0003])+)&gt;/gi, (_, href) => link(href, href));
  // 更新 s；采用 调用 bareWebLinks(s, link) .replace(/\*\*([^*\n]+)\*\* /g, "<strong>$1</strong>") .replac 的结果。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：_＝此位置的值不需要后续使用；i＝当前遍历位置。
  s = bareWebLinks(s, link)
       .replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>")
       .replace(/(^|[^_\w])__([^_\n]+)__(?![_\w])/g, "$1<strong>$2</strong>")
       .replace(/(^|[^*\w])\*([^*\s][^*\n]*)\*(?![*\w])/g, "$1<em>$2</em>")
       .replace(/(^|[^_\w])_([^_\s][^_\n]*)_(?![_\w])/g, "$1<em>$2</em>")
       .replace(/~~([^~\n]+)~~/g, "<del>$1</del>")
       .replace(/\n/g, "<br>")
       .replace(/\u0001(\d+)\u0001/g, (_, i) => links[i])
       .replace(/\u0002(\d+)\u0002/g, (_, i) => maths[i]);
  // 返回 调用 s.replace 的结果，本次函数调用到此结束。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：_＝此位置的值不需要后续使用；i＝当前遍历位置。
  return s.replace(/\u0000(\d+)\u0000/g, (_, i) => `<code>${codes[i]}</code>`);
}

// Markdown：在调用或事件触发时处理下方逻辑。 参数：source＝原始来源。
function markdown(source) {
  // lines：文本行集合；此处为 调用 String(source).replace(/\r\n?/g, "\n").split 的结果。
  const lines = String(source).replace(/\r\n?/g, "\n").split("\n");
  // out：逐步构建的输出；此处为 空数组。
  const out = [];
  // para：para；此处为 空数组。
  let para = [];
  // a line break the model wrote stays one, as in the terminal and in other chat interfaces
  // flush：提交积累数据；此处为 可重复调用的函数，函数体在调用时才执行。
  // 提交积累的界面变更；在页面离开与普通保存之间选择合适的同步方式。
  // 按条件 para.length 选择处理路径；不满足时继续后续分支。
  // out.push：按顺序保存新项。
  // 更新 para；采用 空数组。
  const flush = () => { if (para.length) { out.push(`<p>${inline(para.join("\n"))}</p>`); para = []; } };
  // cells：终端显示单元；此处为 可重复调用的函数，函数体在调用时才执行。
  // 显示单元：在调用或事件触发时处理下方逻辑。 参数：row＝当前行。
  const cells = (row) => {                            // a | inside `code` or $math$ is not a column's edge
    // out：逐步构建的输出；此处为 空数组。 text：当前文本；此处为 调用 row.trim().replace(/^\|/, "").replace 的结果。 spans：spans；此处为 调用 mathSpan
    // s 的结果。
    const out = [], text = row.trim().replace(/^\|/, "").replace(/(?<!\\)\|$/, ""), spans = mathSpans(text);
    // cell：显示单元；此处为 文本 ""。 code：状态码、代码文本或错误代号；此处为 false。
    let cell = "", code = false;
    // 按初始化、条件、递增顺序循环：at < text.length；逐次推进到边界。
    // at：当前处理位置或索引；此处为 0。
    for (let at = 0; at < text.length; at++) {
      // ch：当前字符；此处为 text[at]。
      const ch = text[at];
      // 按条件 ch === "`" 选择处理路径；不满足时继续后续分支。
      // 更新 code；采用 !code。
      if (ch === "`") code = !code;
      // 按条件 ch !== "|" || spans.some(([from, to]) => at >= from && at < to) 选择处理路径；不满足时继续后续分支。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：from＝来自；to＝转为。
      // 更新 cell；采用 ch。
      // 按条件 cell.endsWith("\\") 选择处理路径；不满足时继续后续分支。
      // 更新 cell；采用 cell.slice(0, -1) + "|"。
      // 按条件 code 选择处理路径；不满足时继续后续分支。
      // out.push：按顺序保存新项。
      // 更新 cell；采用 文本 ""。
      if (ch !== "|" || spans.some(([from, to]) => at >= from && at < to)) cell += ch;   // \| in math is a norm
      else if (cell.endsWith("\\")) cell = cell.slice(0, -1) + "|";
      else if (code) cell += ch;
      else { out.push(cell.trim()); cell = ""; }
    }
    // out.push：按顺序保存新项。
    out.push(cell.trim());
    // 返回 out，本次函数调用到此结束。
    return out;
  };
  // Display math from line i, on one line or several: where it ends, and its html when nothing follows the close.
  // displayMath：显示Math；此处为 可重复调用的函数，函数体在调用时才执行。
  // 显示Math：在调用或事件触发时处理下方逻辑。 参数：i＝当前遍历位置。
  const displayMath = (i) => {
    // open：打开；此处为 调用 /^\s*(\$\$|\\\[)/.exec 的结果。 bare：bare；此处为 !open && BARE_ENVS.exec(lines[i])。
    const open = /^\s*(\$\$|\\\[)/.exec(lines[i]), bare = !open && BARE_ENVS.exec(lines[i]);
    // 按条件 !open && !bare 选择处理路径；不满足时继续后续分支。
    // 返回 null，本次函数调用到此结束。
    if (!open && !bare) return null;
    // close：关闭；此处为 按 bare 选择候选值。
    const close = bare ? `\\end{${bare[1]}}` : open[1] === "$$" ? "$$" : "\\]";
    // rest：剩余待处理内容；此处为 按 bare 选择候选值。
    const rest = bare ? lines[i] : lines[i].slice(open.index + open[0].length);
    // body：请求、响应或文档正文；此处为 空数组。
    const body = [];
    // end：结束位置；此处为 调用 rest.indexOf 的结果。 j：内层遍历位置；此处为 i。
    let end = rest.indexOf(close), j = i;
    // 按条件 end >= 0 选择处理路径；不满足时继续后续分支。
    // body.push：按顺序保存新项。
    if (end >= 0) body.push(rest.slice(0, end));
    else {
      // body.push：按顺序保存新项。
      body.push(rest);
      // 按初始化、条件、递增顺序循环：j < lines.length && lines[j].indexOf(close) < 0；逐次推进到边界。
      // body.push：按顺序保存新项。
      for (j = i + 1; j < lines.length && lines[j].indexOf(close) < 0; j++) body.push(lines[j]);
      // 按条件 j < lines.length 选择处理路径；不满足时继续后续分支。
      // 更新 end；采用 调用 lines[j].indexOf 的结果。
      // body.push：按顺序保存新项。
      if (j < lines.length) { end = lines[j].indexOf(close); body.push(lines[j].slice(0, end)); }
    }
    // 按条件 end < 0 选择处理路径；不满足时继续后续分支。
    // 返回 按字段组织的对象，本次函数调用到此结束。
    if (end < 0) return { end: i };                   // not closed (yet): text
    // 按条件 (j === i ? rest : lines[j]).slice(end + close.length).trim() 选择处理路径；不满足时继续后续分支。
    // 返回 按字段组织的对象，本次函数调用到此结束。
    if ((j === i ? rest : lines[j]).slice(end + close.length).trim()) return { end: j, text: !bare };
    // 返回 按字段组织的对象，本次函数调用到此结束。
    return { end: j, html: mathHtml(body.join("\n") + (bare ? close : ""), true, true) };
  };
  // 按初始化、条件、递增顺序循环：i < lines.length；逐次推进到边界。
  // i：当前遍历位置；此处为 0。
  for (let i = 0; i < lines.length; i++) {
    // line：当前一行文本；此处为 lines[i]。
    const line = lines[i];
    // fence：fence；此处为 调用 line.match 的结果。
    const fence = line.match(/^\s*(```+|~~~+)\s*([\w+#.-]*)/);
    // display：显示；此处为 调用 displayMath 的结果。
    const display = displayMath(i);
    // 按条件 fence 选择处理路径；不满足时继续后续分支。
    // 按条件 display && display.html 选择处理路径；不满足时继续后续分支。
    // 按条件 display && display.text 选择处理路径；不满足时继续后续分支。
    // 按条件 /^#{1,6}\s/.test(line) 选择处理路径；不满足时继续后续分支。
    // 按条件 /^\s*([-*_])(\s*\1){2,}\s*$/.test(line) 选择处理路径；不满足时继续后续分支。
    // 按条件 /^\s*\|.*\|\s*$/.test(line) && /^\s*\|?[\s:|-]*-[\s:|-]*\|?\s*$/.test(lines[i + 1]  选择处理路径；不满足时继续后续分支。
    // 按条件 /^\s*([-*+]|\d+[.)])\s+/.test(line) 选择处理路径；不满足时继续后续分支。
    // 按条件 /^\s*>/.test(line) 选择处理路径；不满足时继续后续分支。
    // 按条件 !line.trim() 选择处理路径；不满足时继续后续分支。
    if (fence) {
      // flush：调用提交积累数据操作。
      flush();
      // body：请求、响应或文档正文；此处为 空数组。
      const body = [];
      // 按初始化、条件、递增顺序循环：i < lines.length && !lines[i].trim().startsWith(fence[1])；逐次推进到边界。
      // body.push：按顺序保存新项。
      for (i++; i < lines.length && !lines[i].trim().startsWith(fence[1]); i++) body.push(lines[i]);
      // out.push：按顺序保存新项。
      out.push(codeBlock(body.join("\n"), fence[2]));
    } else if (display && display.html) {
      // flush：调用提交积累数据操作。
      flush();
      // out.push：按顺序保存新项。
      out.push(display.html);
      // 更新 i；采用 display.end。
      i = display.end;
    } else if (display && display.text) {             // more after the close: its lines are one paragraph's,
      // para.push：按顺序保存新项。
      para.push(...lines.slice(i, display.end + 1));  // so that "- x" inside the formula is not taken for a list
      // 更新 i；采用 display.end。
      i = display.end;
    } else if (/^#{1,6}\s/.test(line)) {
      // flush：调用提交积累数据操作。
      flush();
      // tag：节点标签；此处为 按变量插值得到的文本。
      const tag = `h${line.match(/^#+/)[0].length}`;
      // out.push：按顺序保存新项。
      out.push(`<${tag}>${inline(line.replace(/^#+\s+/, "").replace(/\s+#+$/, ""))}</${tag}>`);
    } else if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) {
      // flush：调用提交积累数据操作。
      flush();
      // out.push：按顺序保存新项。
      out.push("<hr>");
    } else if (/^\s*\|.*\|\s*$/.test(line) && /^\s*\|?[\s:|-]*-[\s:|-]*\|?\s*$/.test(lines[i + 1] || "")) {
      // flush：调用提交积累数据操作。
      flush();
      // head：保留的头部；此处为 调用 cells 的结果。
      const head = cells(line);
      // rows：屏幕行数或展示行集合；此处为 空数组。
      const rows = [];
      // 按初始化、条件、递增顺序循环：i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])；逐次推进到边界。
      // rows.push：按顺序保存新项。
      for (i += 2; i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i]); i++) rows.push(cells(lines[i]));
      // 推进 i 的计数，使后续判断使用最新状态。
      i--;
      // out.push：按顺序保存新项。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：c＝当前字符或组件。
      // 回调：在调用或事件触发时处理下方逻辑。 参数：r＝当前记录或红色通道。
      out.push('<div class="table"><table><thead><tr>' + head.map((c) => `<th>${inline(c)}</th>`).join("")
               + "</tr></thead><tbody>"
               + rows.map((r) => "<tr>" + r.map((c) => `<td>${inline(c)}</td>`).join("") + "</tr>").join("")
               + "</tbody></table></div>");
    } else if (/^\s*([-*+]|\d+[.)])\s+/.test(line)) {
      // flush：调用提交积累数据操作。
      flush();
      // stack：stack；此处为 空数组。
      const stack = [];                                 // open lists, by the indent of their items
      // html：HTML；此处为 文本 ""。
      let html = "";
      // 按初始化、条件、递增顺序循环：i < lines.length；逐次推进到边界。
      for (; i < lines.length; i++) {
        // item：当前条目；此处为 调用 lines[i].match 的结果。
        const item = lines[i].match(/^(\s*)([-*+]|\d+[.)])\s+(.*)$/);
        // 按条件 !item 选择处理路径；不满足时继续后续分支。
        if (!item) {
          // 按条件 !lines[i].trim() 选择处理路径；不满足时继续后续分支。
          if (!lines[i].trim()) {                     // a blank line between items: the same list goes on
            // next：下一项；此处为 lines[i + 1] || ""。
            const next = lines[i + 1] || "";
            // 按条件 stack.length && (/^\s*([-*+]|\d+[.)])\s+/.test(next) || /^\s{2,}\S/.test(next)) 选择处理路径；不满足时继续后续分
            // 支。
            // 跳过本次剩余处理，进入下一次循环。
            if (stack.length && (/^\s*([-*+]|\d+[.)])\s+/.test(next) || /^\s{2,}\S/.test(next))) continue;
            // 结束当前循环或 switch 分支。
            break;
          }
          // 按条件 !(/^\s+/.test(lines[i]) && stack.length) 选择处理路径；不满足时继续后续分支。
          // 结束当前循环或 switch 分支。
          if (!(/^\s+/.test(lines[i]) && stack.length)) break;
          // inner：内部数据；此处为 调用 lines[i].match 的结果。
          const inner = lines[i].match(/^(\s*)(```+|~~~+)\s*([\w+#.-]*)/);
          // 按条件 inner 选择处理路径；不满足时继续后续分支。
          if (inner) {                                // a code block in an item, indented with it
            // body：请求、响应或文档正文；此处为 空数组。
            const body = [];
            // 按初始化、条件、递增顺序循环：i < lines.length && !lines[i].trim().startsWith(inner[2])；逐次推进到边界。
            for (i++; i < lines.length && !lines[i].trim().startsWith(inner[2]); i++) {
              // body.push：按顺序保存新项。
              body.push(lines[i].startsWith(inner[1]) ? lines[i].slice(inner[1].length) : lines[i].trimStart());
            }
            // 更新 html；采用 调用 codeBlock 的结果。
            html += codeBlock(body.join("\n"), inner[3]);
            // 跳过本次剩余处理，进入下一次循环。
            continue;
          }
          // shown：最终展示内容；此处为 调用 displayMath 的结果。
          const shown = displayMath(i);               // display math in an item, indented with it
          // 按条件 shown && shown.html 选择处理路径；不满足时继续后续分支。
          // 更新 html；采用 shown.html。
          // 更新 i；采用 shown.end。
          // 跳过本次剩余处理，进入下一次循环。
          if (shown && shown.html) { html += shown.html; i = shown.end; continue; }
          // 更新 html；采用 "<br>" + inline(lines[i].trim())。
          html += "<br>" + inline(lines[i].trim());   // an indented line goes on with the item above it
          // 跳过本次剩余处理，进入下一次循环。
          continue;
        }
        // indent：indent；此处为 item[1].length。 tag：节点标签；此处为 按 /\d/.test(item[2]) 选择候选值。
        const indent = item[1].length, tag = /\d/.test(item[2]) ? "ol" : "ul";
        // 在 stack.length && indent < stack[stack.length - 1].indent 成立期间持续处理；循环体负责推进状态。
        // 更新 html；采用 按变量插值得到的文本。
        while (stack.length && indent < stack[stack.length - 1].indent) html += `</li></${stack.pop().tag}>`;
        // 按条件 !stack.length || indent > stack[stack.length - 1].indent 选择处理路径；不满足时继续后续分支。
        if (!stack.length || indent > stack[stack.length - 1].indent) {
          // stack.push：按顺序保存新项。
          stack.push({ indent, tag });
          // start：起始位置或起始状态；此处为 按 tag === "ol" 选择候选值。
          const start = tag === "ol" ? parseInt(item[2], 10) : 1;
          // 更新 html；采用 按 start !== 1 选择候选值。
          html += start !== 1 ? `<ol start="${start}">` : `<${tag}>`;
        } else {
          // 更新 html；采用 文本 "</li>"。
          html += "</li>";
        }
        // box：容器；此处为 调用 item[3].match 的结果。
        const box = item[3].match(/^\[( |x|X)\]\s+(.*)$/);
        // 更新 html；采用 按 box 选择候选值。
        html += box ? `<li class="task"><span class="box${box[1] === " " ? "" : " on"}"></span>${inline(box[2])}`
          : `<li>${inline(item[3])}`;
      }
      // 推进 i 的计数，使后续判断使用最新状态。
      i--;
      // 在 stack.length 成立期间持续处理；循环体负责推进状态。
      // 更新 html；采用 按变量插值得到的文本。
      while (stack.length) html += `</li></${stack.pop().tag}>`;
      // out.push：按顺序保存新项。
      out.push(html);
    } else if (/^\s*>/.test(line)) {
      // flush：调用提交积累数据操作。
      flush();
      // quote：quote；此处为 空数组。
      const quote = [];
      // 按初始化、条件、递增顺序循环：i < lines.length && /^\s*>/.test(lines[i])；逐次推进到边界。
      // quote.push：按顺序保存新项。
      for (; i < lines.length && /^\s*>/.test(lines[i]); i++) quote.push(lines[i].replace(/^\s*>\s?/, ""));
      // 推进 i 的计数，使后续判断使用最新状态。
      i--;
      // out.push：按顺序保存新项。
      out.push(`<blockquote>${markdown(quote.join("\n"))}</blockquote>`);
    } else if (!line.trim()) {
      // flush：调用提交积累数据操作。
      flush();
    } else {
      // para.push：按顺序保存新项。
      para.push(line);
    }
  }
  // flush：调用提交积累数据操作。
  flush();
  // 返回 调用 out.join 的结果，本次函数调用到此结束。
  return out.join("\n");
}

// ---- diffs ----------------------------------------------------------------------------------------------------------
// A unified diff as one block per file, each line marked as added, removed, a hunk header or context.
// A file's language by its name, for colouring the lines of its diff as code blocks are coloured.
// EXT_LANG：扩展名LANG；此处为 按字段组织的对象。
const EXT_LANG = {
  py: "py", js: "js", mjs: "js", cjs: "js", jsx: "js", ts: "ts", tsx: "ts", sh: "sh", bash: "sh", zsh: "sh",
  rb: "rb", go: "go", rs: "rs", java: "java", kt: "kt", c: "c", h: "c", cc: "cpp", cpp: "cpp", hpp: "cpp",
  cs: "cs", swift: "swift", php: "php", yaml: "yaml", yml: "yaml", toml: "toml", json: "json", jsonl: "json",
  jsonc: "jsonc", css: "css", scss: "css", sql: "sql", lua: "lua", r: "r", ini: "ini", dockerfile: "dockerfile",
  makefile: "make", tex: "latex", latex: "latex", sty: "latex", cls: "latex", bib: "bibtex",
  html: "html", htm: "html", xml: "xml", svg: "xml",
};
// langOf：lang所属；此处为 可重复调用的函数，函数体在调用时才执行。
// lang所属：在调用或事件触发时处理下方逻辑。 参数：path＝文件或资源路径。
const langOf = (path) => {
  // name：当前名称；此处为 调用 path.split("/").pop().toLowerCase 的结果。
  const name = path.split("/").pop().toLowerCase();
  // 返回 EXT_LANG[name] || EXT_LANG[name.split(".").pop()] || ""，本次函数调用到此结束。
  return EXT_LANG[name] || EXT_LANG[name.split(".").pop()] || "";
};

// 差异HTML：在调用或事件触发时处理下方逻辑。 参数：patch＝待处理差异或补丁；split＝是否在同一用户任务内部切分。
function diffHtml(patch, split = false) {
  // files：文件集合；此处为 空数组。
  const files = [];
  // current：判断异步结果是否仍属于当前页面的函数或当前值；此处为 null。
  let current = null;
  // 逐项遍历 String(patch).split("\n")；读取成员值。
  // line：当前一行文本；此处为 undefined（没有显式提供值）。
  for (const line of String(patch).split("\n")) {
    // 按条件 line.startsWith("diff --git ") 选择处理路径；不满足时继续后续分支。
    // 按条件 current && !/^(index |--- |\+\+\+ |new file|deleted file|old mode|new mode|similari 选择处理路径；不满足时继续后续分支。
    if (line.startsWith("diff --git ")) {
      // name：当前名称；此处为 调用 line.match 的结果。
      const name = line.match(/ b\/(.*)$/);
      // 更新 current；采用 按字段组织的对象。
      current = { path: name ? name[1] : line.slice(11), rows: [] };
      // files.push：按顺序保存新项。
      files.push(current);
    } else if (current && !/^(index |--- |\+\+\+ |new file|deleted file|old mode|new mode|similarity)/.test(line)) {
      // current.rows.push：按顺序保存新项。
      current.rows.push(line);
    }
  }
  // each line with its number (the new file's, or the old one's for a removed line): a click on the number
  // comments on that line
  // cell：显示单元；此处为 可重复调用的函数，函数体在调用时才执行。
  // 显示单元：在调用或事件触发时处理下方逻辑。 参数：row＝当前行；lang＝lang。
  const cell = (row, lang) => {
    // 按条件 row === undefined 选择处理路径；不满足时继续后续分支。
    // 返回 文本 '<div class="d-empty"></div>'，本次函数调用到此结束。
    if (row === undefined) return '<div class="d-empty"></div>';
    // line：当前一行文本；此处为 row。 num：num；此处为 row。
    const { line, num } = row;
    // cls：当前类，供类方法创建或访问同类对象；此处为 按 line.startsWith("@@") 选择候选值。
    const cls = line.startsWith("@@") ? "d-hunk" : line.startsWith("+") ? "d-add"
      : line.startsWith("-") ? "d-del" : "d-ctx";
    // 按条件 line.startsWith("Binary files") 选择处理路径；不满足时继续后续分支。
    // 返回 文本 '<div class="d-note">Binary file</div>'，本次函数调用到此结束。
    if (line.startsWith("Binary files")) return '<div class="d-note">Binary file</div>';
    // text：当前文本；此处为 按 cls === "d-hunk" 选择候选值。
    const text = cls === "d-hunk" ? line : line.slice(1);
    // body：请求、响应或文档正文；此处为 按 cls === "d-hunk" 选择候选值。
    const body = cls === "d-hunk" ? esc(text) : lang ? highlight(text, lang) : esc(text);
    // number：编号；此处为 按 cls === "d-hunk" 选择候选值。
    const number = cls === "d-hunk" ? "" : `<span class="d-num" data-line="${num}" title="Comment on line ${num}"`
      + ` role="button" tabindex="-1">${num}</span>`;
    // 返回 `<div class="${cls}">${number}<span class="d-sign">${cls === "d-add" ? "+" : cls ==，本次函数调用到此结束。
    return `<div class="${cls}">${number}<span class="d-sign">${cls === "d-add" ? "+" : cls === "d-del" ? "−" : ""}`
      + `</span><span class="d-text">${body || " "}</span></div>`;
  };
  // 返回 调用 files.map((f) => { const lang = langOf(f.path); while (f.rows.length && f.rows[f.ro 的结果，本次函数调用到此结束。
  // 回调：在调用或事件触发时处理下方逻辑。 参数：f＝当前文件句柄或回调。
  return files.map((f) => {
    // lang：lang；此处为 调用 langOf 的结果。
    const lang = langOf(f.path);
    // 在 f.rows.length && f.rows[f.rows.length - 1] === "" 成立期间持续处理；循环体负责推进状态。
    // f.rows.pop：调用pop操作。
    while (f.rows.length && f.rows[f.rows.length - 1] === "") f.rows.pop();      // the patch's last newline
    // oldNo：oldNo；此处为 0。 newNo：新建No；此处为 0。
    let oldNo = 0, newNo = 0;
    // numbered：numbered；此处为 调用 f.rows.map 的结果。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：line＝当前一行文本。
    const numbered = f.rows.map((line) => {
      // hunk：hunk；此处为 调用 line.match 的结果。
      const hunk = line.match(/^@@ -(\d+)(?:,\d+)? \+(\d+)/);
      // 按条件 hunk 选择处理路径；不满足时继续后续分支。
      // 更新 oldNo；采用 +hunk[1]。
      // 更新 newNo；采用 +hunk[2]。
      // 返回 按字段组织的对象，本次函数调用到此结束。
      if (hunk) { oldNo = +hunk[1]; newNo = +hunk[2]; return { line, num: 0 }; }
      // 按条件 line.startsWith("+") 选择处理路径；不满足时继续后续分支。
      // 返回 按字段组织的对象，本次函数调用到此结束。
      if (line.startsWith("+")) return { line, num: newNo++ };
      // 按条件 line.startsWith("-") 选择处理路径；不满足时继续后续分支。
      // 返回 按字段组织的对象，本次函数调用到此结束。
      if (line.startsWith("-")) return { line, num: oldNo++ };
      // 按条件 line.startsWith(" ") 选择处理路径；不满足时继续后续分支。
      // 推进 oldNo 的计数，使后续判断使用最新状态。
      // 返回 按字段组织的对象，本次函数调用到此结束。
      if (line.startsWith(" ")) { oldNo++; return { line, num: newNo++ }; }
      // 返回 按字段组织的对象，本次函数调用到此结束。
      return { line, num: 0 };
    });
    // rows：屏幕行数或展示行集合；此处为 空数组。
    const rows = [];
    // 按初始化、条件、递增顺序循环：i < numbered.length；逐次推进到边界。
    // i：当前遍历位置；此处为 0。
    for (let i = 0; i < numbered.length; i++) {
      // row：当前行；此处为 numbered[i]。 line：当前一行文本；此处为 row.line。
      const row = numbered[i], line = row.line;
      // 按条件 !split 选择处理路径；不满足时继续后续分支。
      // rows.push：按顺序保存新项。
      // 跳过本次剩余处理，进入下一次循环。
      if (!split) { rows.push(cell(row, lang)); continue; }
      // 按条件 /^[+-]/.test(line) 选择处理路径；不满足时继续后续分支。
      // 按条件 line.startsWith(" ") 选择处理路径；不满足时继续后续分支。
      // rows.push：按顺序保存新项。
      if (/^[+-]/.test(line)) {
        // removed：被移除的条目或数量；此处为 空数组。 added：新加入的内容；此处为 空数组。
        const removed = [], added = [];
        // 在 i < numbered.length && numbered[i].line.startsWith("-") 成立期间持续处理；循环体负责推进状态。
        // removed.push：按顺序保存新项。
        while (i < numbered.length && numbered[i].line.startsWith("-")) removed.push(numbered[i++]);
        // 在 i < numbered.length && numbered[i].line.startsWith("+") 成立期间持续处理；循环体负责推进状态。
        // added.push：按顺序保存新项。
        while (i < numbered.length && numbered[i].line.startsWith("+")) added.push(numbered[i++]);
        // 推进 i 的计数，使后续判断使用最新状态。
        i--;
        // 按初始化、条件、递增顺序循环：n < Math.max(removed.length, added.length)；逐次推进到边界。
        // n：数量或长度；此处为 0。
        for (let n = 0; n < Math.max(removed.length, added.length); n++) {
          // rows.push：按顺序保存新项。
          rows.push(`<div class="d-pair">${cell(removed[n], lang)}${cell(added[n], lang)}</div>`);
        }
      } else if (line.startsWith(" ")) rows.push(`<div class="d-pair">${cell(row, lang)}${cell(row, lang)}</div>`);
      else rows.push(cell(row, lang));
    }
    // width：可用显示宽度；此处为 f.rows.reduce((longest, line) => Math.max(longest, [...line.slice(1)] .reduce((n, c。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：longest＝longest；line＝当前一行文本。
    // 回调：在调用或事件触发时处理下方逻辑。 参数：n＝数量或长度；ch＝当前字符。
    const width = f.rows.reduce((longest, line) => Math.max(longest, [...line.slice(1)]
      .reduce((n, ch) => n + (ch.charCodeAt(0) > 255 ? 2 : 1), 0)), 12) + 10;
    // 返回 `<details class="d-file" data-path="${esc(f.path)}" open><summary>${fileIcon(f.path，本次函数调用到此结束。
    return `<details class="d-file" data-path="${esc(f.path)}" open><summary>${fileIcon(f.path)}${esc(f.path)}`
      + `</summary><div class="d-body${split ? " split" : ""}" style="--split-width:${width}ch">`
      + `${rows.join("")}</div></details>`;
  }).join("");
}
