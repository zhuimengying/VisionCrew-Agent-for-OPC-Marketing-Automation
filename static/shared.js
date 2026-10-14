/**
 * 四个页面共用的前端工具。
 *
 * **为什么单独成文件**：这些逻辑（取 token、构造 DOM、调接口、解析错误）
 * 原先在每个页面里各抄一份，于是修 bug 时必然漏掉某一份。真实发生过两次：
 *
 * - 「后端 422 的 `detail` 是数组」在 app.js 修了，login.js 漏了 → 会显示
 *   `[object Object]`；
 * - 「跳转后没有停止执行」和「querySelector 缺 null 检查」在 app.js、
 *   result.js 修了，profile.js 漏了 → 未登录时仍会发出无令牌请求。
 *
 * **为什么用 IIFE + `window.VC` 而不是一堆顶层函数**：经典 `<script>` 共享同一个
 * 全局作用域，各页面里同名的顶层 `const` 会直接抛
 * 「Identifier 'X' has already been declared」。放进闭包只暴露一个名字，
 * 既避免冲突，也让调用点一眼能看出「这是公用件」。
 *
 * **引用的页面必须在自己的脚本之前引入本文件**（见各 HTML 末尾）。
 */

(function () {
  "use strict";

  const TOKEN_KEY = "visioncrew_access_token";

  /** 请求字段的中文名，用于把后端校验错误翻成人话。 */
  const FIELD_LABELS = {
    product_name: "产品名称",
    product_info: "产品信息",
    target_audience: "目标人群",
    brand_tone: "品牌调性",
    platforms: "投放平台",
    goal: "营销目标",
    brand_profile: "品牌档案",
    username: "用户名",
    password: "密码",
  };

  function getToken() {
    return localStorage.getItem(TOKEN_KEY);
  }

  function saveToken(token) {
    localStorage.setItem(TOKEN_KEY, token);
  }

  function clearToken() {
    localStorage.removeItem(TOKEN_KEY);
  }

  /** 未登录就跳登录页。
   *
   * :returns: true 表示**正在跳转，调用方必须立刻停止**。
   *
   * 这个返回值是刻意的：原先各处写的是
   * `if (!token) window.location.replace("/login.html");`
   * —— 跳转之后脚本继续往下跑，于是又发出若干无令牌请求，
   * 有的页面还会把 hidden 的表单显示出来（跳转前闪一下）。
   */
  function requireAuth() {
    if (getToken()) return false;
    window.location.replace("/login.html");
    return true;
  }

  /** 创建元素并把文本安全地写入。
   *
   * 用 textContent 而不是 innerHTML：内容最终来自大模型，属于不受信输入。
   * 注意判空写的是 `!== undefined && !== null` —— 只判 undefined 的话，
   * 传 null 会渲染出字面量 "null"。
   */
  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  /** 带令牌请求；401 时清 token 并跳登录页。 */
  async function apiFetch(url, options = {}) {
    const headers = new Headers(options.headers || {});
    const token = getToken();
    if (token) headers.set("Authorization", `Bearer ${token}`);

    const response = await fetch(url, { ...options, headers });
    if (response.status === 401 && token) {
      clearToken();
      window.location.replace("/login.html");
    }
    return response;
  }

  /** 把一条 pydantic 校验错误转成人话。 */
  function describeValidationError(item) {
    const path = Array.isArray(item?.loc) ? item.loc : [];
    const field = String(path[path.length - 1] ?? "");
    const label = FIELD_LABELS[field] ?? field;
    const msg = String(item?.msg ?? "格式不正确");
    const lower = msg.toLowerCase();

    if (lower.includes("field required")) return `缺少必填项：${label}`;
    if (lower.includes("at least 1")) return `${label}至少要填 1 项`;
    if (lower.includes("at least")) return `${label}太短`;
    if (lower.includes("at most")) return `${label}太长`;
    return `${label}：${msg}`;
  }

  /** 把接口返回的错误体压成一行可读文本。
   *
   * 后端的 422 有两种形状，都要处理：
   *
   * - 路由里主动抛的 HTTPException → `{"detail": "中文说明"}`
   * - pydantic 校验失败 → `{"detail": [{loc, msg, type}, ...]}`（**英文**）
   *
   * 只认第一种的话，用户会看到一整段
   * `[{"type":"string_too_short","loc":["body","product_info"],...}]`
   * —— 既看不懂，也看不出该改哪里。
   *
   * 触发路径是真实的：`product_info` 后端要求至少 5 个字符，
   * 而表单只要求非空，填一个字就会走到这里。
   */
  async function readError(response) {
    const text = await response.text();
    try {
      const detail = JSON.parse(text)?.detail;
      if (typeof detail === "string") return detail;
      if (Array.isArray(detail)) return detail.map(describeValidationError).join("；");
    } catch {
      /* 不是 JSON（例如网关返回的 HTML 错误页）就原样用 */
    }
    return text || `HTTP ${response.status}`;
  }

  window.VC = {
    FIELD_LABELS,
    apiFetch,
    clearToken,
    describeValidationError,
    el,
    getToken,
    readError,
    requireAuth,
    saveToken,
  };
})();
