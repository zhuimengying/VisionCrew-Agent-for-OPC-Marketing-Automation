/**
 * 登录 / 注册页（login.html、register.html）的逻辑。
 *
 * 两个页面共用这个脚本，靠路径判断该调哪个接口。
 */

const form = document.querySelector("#auth-form");
const message = document.querySelector("#auth-message");
const isRegisterPage = window.location.pathname.endsWith("/register.html");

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
    if (!response.ok) throw new Error(await VC.readError(response));
    const body = await response.json();
    if (!body?.access_token) throw new Error("服务端没有返回登录凭证");
    VC.saveToken(body.access_token);
    window.location.replace("/");
  } catch (error) {
    message.textContent = String(error?.message || error);
  }
}

// ---- 启动 ----
// 放在文件最底部是刻意的：上面用 const 取的元素引用此时都已初始化。
// 已登录时直接回工作台，并且**不再往下执行** —— 原先没有停止，
// 会继续给表单挂一个用不上的 submit 监听。
if (!VC.getToken()) {
  if (form) {
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      authenticate(isRegisterPage ? "/api/auth/register" : "/api/auth/login");
    });
  }
} else {
  window.location.replace("/");
}
