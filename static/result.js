/**
 * 结果页（result.html）的渲染逻辑。
 *
 * 与 app.js 同一约定：**只用 createElement + textContent 构造 DOM**，
 * 绝不把接口返回的内容拼进 innerHTML —— 那些内容最终来自大模型，
 * 属于不受信输入。
 */

const TOKEN_KEY = "visioncrew_access_token";
const token = localStorage.getItem(TOKEN_KEY);

const statusEl = document.querySelector("#result-status");

if (!token) {
  // 未登录：跳登录页并且不再往下执行，否则会在跳转前发出一串无令牌请求
  window.location.replace("/login.html");
} else {
  load();
}

// 这两个刻意用**函数声明**而不是 `const` 箭头函数：load() 在文件上方就会被调用，
// 而 const 存在暂时性死区——写成箭头函数会得到
// 「Cannot access 'api' before initialization」，整页什么都渲染不出来。
function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function api(url, options = {}) {
  return fetch(url, {
    ...options,
    headers: {...(options.headers || {}), Authorization: `Bearer ${token}`},
  });
}

/** 把任意输出值转成可读文本。
 *
 * 原实现对对象直接用 `Object.values(value).join("；")`，有两个问题：
 *
 * 1. **丢字段名**：`{策略清晰度: 88, 文案转化力: 78}` 会显示成「88；78」，
 *    而维度名恰恰是评审 Agent 最有价值的信息；
 * 2. **对 null 抛异常**：`typeof null === "object"` 成立，于是
 *    `Object.values(null)` 抛 TypeError，整个 render() 中断、整页空白。
 */
function formatValue(value) {
  if (value === null || value === undefined) return "";
  if (Array.isArray(value)) return value.map(formatValue).join("、");
  if (typeof value === "object") {
    return Object.entries(value)
      .map(([key, inner]) => `${key}：${formatValue(inner)}`)
      .join("；");
  }
  return String(value);
}

async function load() {
  const id = new URLSearchParams(location.search).get("id");
  if (!id) {
    if (statusEl) statusEl.textContent = "缺少结果 id";
    return;
  }
  try {
    const response = await api(`/api/campaigns/${encodeURIComponent(id)}`);
    if (!response.ok) throw new Error("结果不存在或无权访问");
    render(await response.json());
  } catch (error) {
    if (statusEl) statusEl.textContent = error.message ?? String(error);
  }
}

function render(result) {
  if (statusEl) {
    statusEl.textContent =
      `${result.request.product_name} · 生成于 ${new Date(result.created_at).toLocaleString("zh-CN")}`;
  }

  const score = document.querySelector("#score");
  const scoreCard = el("div", "score-card");
  scoreCard.append(
    el("span", null, "综合评分"),
    el("strong", null, result.score?.overall_score ?? "暂无"),
  );
  score.append(scoreCard);

  const iterations = document.querySelector("#iterations");
  if ((result.iteration_history || []).length) {
    iterations.append(el(
      "p",
      "muted",
      `版本迭代 ${result.iteration_count || 0} 次，已采用第 ${(result.selected_iteration || 0) + 1} 版`,
    ));
  }

  const warnings = document.querySelector("#warnings");
  if (result.warnings?.length) {
    // 用列表而不是 join("；")：警告文案里本身就可能带「；」，
    // 拼成一段之后读者分不清有几条。
    const card = el("div", "warning-card");
    card.append(el("strong", null, "需要注意"));
    const list = el("ul");
    for (const item of result.warnings) list.append(el("li", null, item));
    card.append(list);
    warnings.append(card);
  }

  const steps = document.querySelector("#steps");
  for (const step of result.steps || []) {
    const card = el("article", "card");
    card.append(
      el("h3", null, step.title || step.agent),
      el("small", "muted", step.degraded ? "该步骤使用了降级结果" : "已完成"),
    );
    for (const [key, value] of Object.entries(step.output || {})) {
      card.append(el("p", null, `${key}：${formatValue(value)}`));
    }
    if (step.error) card.append(el("p", "error-text", `降级原因：${step.error}`));
    steps.append(card);
  }

  const assets = document.querySelector("#assets");
  for (const [platform, asset] of Object.entries(result.final_assets || {})) {
    const card = el("article", "card asset-card");
    card.append(el("h3", null, platform));

    const image = asset.image?.image_url || asset.image?.fallback_image_url;
    if (image) {
      const img = el("img", "asset-image");
      img.src = image;
      img.alt = `${platform} 营销素材`;
      img.loading = "lazy";
      // 用的是占位图时降低对比度，别让人误以为这是正常产出
      if (!asset.image?.image_url && asset.image?.fallback_image_url) {
        img.classList.add("asset-image--fallback");
      }
      card.append(img);
    }

    card.append(
      el("p", null, `标题：${asset.headline || "暂无"}`),
      el("p", null, `文案：${asset.copy || asset.copy_text || "暂无"}`),
      el("p", null, `行动按钮：${asset.cta || "暂无"}`),
      el("small", null, `尺寸：${asset.size || "未知"} · 图片状态：${asset.image?.status || "未知"}`),
    );
    if (asset.image?.error) card.append(el("p", "error-text", asset.image.error));
    assets.append(card);
  }

  const actions = document.querySelector("#actions");
  const button = el("button", "secondary-button", "导出 Markdown");
  button.type = "button";
  button.addEventListener("click", async () => {
    button.disabled = true;
    try {
      const response = await api(`/api/campaigns/${encodeURIComponent(result.id)}/export`);
      // 不检查 ok 的话，401/500 的错误响应会被原样存成 .md 文件
      if (!response.ok) throw new Error(`导出失败：HTTP ${response.status}`);
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = el("a");
      link.href = url;
      link.download = `${result.id}.md`;
      document.body.append(link);
      link.click();
      link.remove();
      // 原实现没有 revoke，对象 URL 会一直占着内存直到刷新页面
      URL.revokeObjectURL(url);
    } catch (error) {
      if (statusEl) statusEl.textContent = error.message ?? String(error);
    } finally {
      button.disabled = false;
    }
  });
  actions.append(button);
}
