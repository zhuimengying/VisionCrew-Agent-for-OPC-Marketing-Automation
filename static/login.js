/**
 * 登录 / 注册页（login.html、register.html）的逻辑。
 *
 * 两个页面共用这个脚本，靠路径判断该调哪个接口。
 */

const TOKEN_KEY = "visioncrew_access_token";
const form = document.querySelector("#auth-form");
const message = document.querySelector("#auth-message");
const isRegisterPage = window.location.pathname.endsWith("/register.html");

if (localStorage.getItem(TOKEN_KEY)) {
  // 已登录：直接回工作台，并**不再往下执行**。
  // 原来这里没有停止，会继续给表单挂一个用不上的 submit 监听。
  window.location.replace("/");
} else {
  start();
}

/** 登录字段的中文名，用于把后端校验错误翻成人话。 */
const FIELD_LABELS = { username: "用户名", password: "密码" };

/** 把接口返回的错误体压成一行可读文本。
 *
 * 后端的 422 有两种形状：
 * - 路由主动抛的 HTTPException → `{"detail": "用户名或密码错误"}`
 * - pydantic 校验失败 → `{"detail": [{loc, msg, type}, ...]}`（英文）
 *
 * 只认第一种的话，**什么都不填直接点登录**会显示成 `[object Object]`
 * —— 因为 `new Error([{...}])` 的 message 就是数组的默认字符串化结果。
 */
async function readError(response) {
  const text = await response.text();
  try {
    const detail = JSON.parse(text)?.detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      return detail.map((item) => {
        const path = Array.isArray(item?.loc) ? item.loc : [];
        const field = String(path[path.length - 1] ?? "");
        const label = FIELD_LABELS[field] ?? field;
        const msg = String(item?.msg ?? "").toLowerCase();
        if (msg.includes("at least 1")) return `${label}不能为空`;
        if (msg.includes("at most")) return `${label}太长`;
        return `${label}：${item?.msg ?? "格式不正确"}`;
      }).join("；");
    }
  } catch {
    /* 不是 JSON（例如网关返回的 HTML 错误页）就原样用 */
  }
  return text || `HTTP ${response.status}`;
}

async function authenticate(path) {
  const data = new FormData(form);
  message.textContent = "";
  try {
    const response = await fetch(path, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({
        username: data.get("username"),
        password: data.get("password"),
      }),
    });
    if (!response.ok) throw new Error(await readError(response));
    const body = await response.json();
    if (!body?.access_token) throw new Error("服务端没有返回登录凭证");
    localStorage.setItem(TOKEN_KEY, body.access_token);
    window.location.replace("/");
  } catch (error) {
    message.textContent = String(error?.message || error);
  }
}

function start() {
  if (!form) return;
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    authenticate(isRegisterPage ? "/api/auth/register" : "/api/auth/login");
  });
}
