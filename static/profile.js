/**
 * 个人中心（profile.html）的逻辑。
 *
 * 这个页面原先带着三个和 app.js / result.js 同源的问题 —— 同一段逻辑被抄了
 * 三份，修的时候只修了前两份：
 *
 *   1. 未登录时跳转后**仍继续执行**，于是发出无令牌请求；
 *   2. `querySelector(...).addEventListener` 缺 null 检查；
 *   3. `el()` 只判 `undefined` 不判 `null`，传 null 会渲染出字面量 "null"。
 *
 * 现在统一用 shared.js 的公用件，并补上原先缺失的 401 处理
 * （token 过期时应当跳回登录页，而不是显示「加载失败」）。
 */

const userEl = document.querySelector("#profile-user");
const historyEl = document.querySelector("#profile-history");
const logoutButton = document.querySelector("#logout-button");
const refreshButton = document.querySelector("#refresh-history");

function logout() {
  VC.clearToken();
  window.location.replace("/login.html");
}

async function loadProfile() {
  const me = await VC.apiFetch("/api/auth/me");
  if (me.status === 401) return;          // apiFetch 已经清了 token 并跳登录页
  if (!me.ok) throw new Error(await VC.readError(me));

  const user = await me.json();
  if (userEl) {
    userEl.replaceChildren(
      VC.el("strong", null, user.username),
      VC.el("span", "muted", `用户 ID：${user.id}`),
    );
  }

  const response = await VC.apiFetch("/api/campaigns?limit=100");
  if (response.status === 401) return;
  if (!response.ok) throw new Error(await VC.readError(response));

  const records = await response.json();
  if (!historyEl) return;
  historyEl.replaceChildren();
  if (!records.length) {
    historyEl.append(VC.el("p", "muted", "暂无历史记录"));
    return;
  }
  for (const record of records) {
    const row = VC.el("button", "history-row");
    row.type = "button";
    row.append(
      VC.el("strong", null, record.product_name),
      VC.el("span", null,
        `${record.overall_score ?? "N/A"} 分 · ${(record.platforms || []).join("、")}`),
    );
    row.addEventListener("click", () => {
      window.location.href = `/result.html?id=${encodeURIComponent(record.id)}`;
    });
    historyEl.append(row);
  }
}

/** 加载并把失败显示在历史区。返回 Promise 以便调用方自行决定是否 await。 */
function refresh() {
  return loadProfile().catch((error) => {
    if (historyEl) {
      historyEl.replaceChildren(
        VC.el("p", "error-text", `加载失败：${error.message ?? error}`),
      );
    }
  });
}

// ---- 启动 ----
// 放在文件最底部是刻意的：上面用 const 取的元素引用此时都已初始化，
// 不会出现「函数已提升、但它依赖的 const 还在暂时性死区」的问题。
if (!VC.requireAuth()) {
  if (logoutButton) logoutButton.addEventListener("click", logout);
  if (refreshButton) refreshButton.addEventListener("click", refresh);
  refresh();
}
