const TOKEN_KEY = "visioncrew_access_token";
const token = localStorage.getItem(TOKEN_KEY);
if (!token) window.location.replace("/login.html");
const api = (url) => fetch(url, {headers: {Authorization: `Bearer ${token}`}});
const userEl = document.querySelector("#profile-user");
const historyEl = document.querySelector("#profile-history");
const el = (tag, cls, text) => {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = String(text);
  return node;
};
function logout() {
  localStorage.removeItem(TOKEN_KEY);
  window.location.replace("/login.html");
}
async function loadProfile() {
  const me = await api("/api/auth/me");
  if (!me.ok) return logout();
  const user = await me.json();
  userEl.replaceChildren(el("strong", null, user.username), el("span", "muted", `用户 ID：${user.id}`));
  const response = await api("/api/campaigns?limit=100");
  if (!response.ok) throw new Error("历史记录加载失败");
  const records = await response.json();
  historyEl.replaceChildren();
  if (!records.length) {
    historyEl.append(el("p", "muted", "暂无历史记录"));
    return;
  }
  for (const record of records) {
    const row = el("button", "history-row");
    row.type = "button";
    row.append(el("strong", null, record.product_name), el("span", null, `${record.overall_score ?? "N/A"} 分 · ${(record.platforms || []).join("、")}`));
    row.onclick = () => { window.location.href = `/result.html?id=${encodeURIComponent(record.id)}`; };
    historyEl.append(row);
  }
}
document.querySelector("#logout-button").addEventListener("click", logout);
document.querySelector("#refresh-history").addEventListener("click", loadProfile);
loadProfile().catch(() => { historyEl.replaceChildren(el("p", "error-text", "个人信息加载失败")); });
