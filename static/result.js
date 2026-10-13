const token = localStorage.getItem("visioncrew_access_token");
if (!token) window.location.replace("/login.html");
const status = document.querySelector("#result-status");
const el = (tag, cls, text) => {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = String(text);
  return node;
};
const api = (url, options = {}) => fetch(url, {
  ...options,
  headers: {...(options.headers || {}), Authorization: `Bearer ${token}`},
});
function render(result) {
  status.textContent = `${result.request.product_name} · 生成于 ${new Date(result.created_at).toLocaleString("zh-CN")}`;
  const score = document.querySelector("#score");
  score.append(el("div", "score-card"));
  score.firstChild.append(el("span", null, "综合评分"), el("strong", null, result.score?.overall_score ?? "暂无"));
  const iterations = document.querySelector("#iterations");
  if ((result.iteration_history || []).length) iterations.append(el("p", "muted", `版本迭代 ${result.iteration_count || 0} 次，已采用第 ${(result.selected_iteration || 0) + 1} 版`));
  const warnings = document.querySelector("#warnings");
  if (result.warnings?.length) warnings.append(el("p", "warning-card", result.warnings.join("；")));
  const steps = document.querySelector("#steps");
  for (const step of result.steps || []) {
    const card = el("article", "card");
    card.append(el("h3", null, step.title || step.agent), el("small", "muted", step.degraded ? "该步骤使用了降级结果" : "已完成"));
    for (const [key, value] of Object.entries(step.output || {})) {
      const text = Array.isArray(value) ? value.join("、") : typeof value === "object" ? Object.values(value).join("；") : value;
      card.append(el("p", null, `${key}：${text}`));
    }
    steps.append(card);
  }
  const assets = document.querySelector("#assets");
  for (const [platform, asset] of Object.entries(result.final_assets || {})) {
    const card = el("article", "card asset-card");
    card.append(el("h3", null, platform));
    const image = asset.image?.image_url || asset.image?.fallback_image_url;
    if (image) { const img = el("img", "asset-image"); img.src = image; img.alt = `${platform} 营销素材`; card.append(img); }
    card.append(el("p", null, `标题：${asset.headline || "暂无"}`), el("p", null, `文案：${asset.copy || asset.copy_text || "暂无"}`), el("p", null, `行动按钮：${asset.cta || "暂无"}`), el("small", null, `尺寸：${asset.size || "未知"} · 图片状态：${asset.image?.status || "未知"}`));
    assets.append(card);
  }
  const actions = document.querySelector("#actions");
  const button = el("button", "secondary-button", "导出 Markdown");
  button.onclick = async () => { const response = await api(`/api/campaigns/${encodeURIComponent(result.id)}/export`); const blob = await response.blob(); const link = document.createElement("a"); link.href = URL.createObjectURL(blob); link.download = `${result.id}.md`; link.click(); };
  actions.append(button);
}
const id = new URLSearchParams(location.search).get("id");
api(`/api/campaigns/${encodeURIComponent(id || "")}`).then(async (response) => {
  if (!response.ok) throw new Error("结果不存在或无权访问");
  render(await response.json());
}).catch((error) => { status.textContent = error.message; });
