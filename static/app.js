/**
 * 前端渲染逻辑。
 *
 * 与旧实现最重要的差别：**不再使用 innerHTML 拼接**。
 *
 * 旧代码把 Agent 的返回值直接插进模板字符串：
 *     stepsEl.innerHTML = `<pre>${asJsonBlock(step.output)}</pre>`
 * step.output / asset.copy 等内容全部来自大模型，属于不受信输入。
 * 模型一旦返回 `</pre><script>…</script>`（无论是被提示注入还是偶然），
 * 浏览器就会把它当 HTML 执行——这是典型的 XSS。
 *
 * 这里统一用 createElement + textContent 构建 DOM，从根上消除注入面。
 */

const form = document.querySelector("#campaign-form");
const statusEl = document.querySelector("#status");
const stepsEl = document.querySelector("#steps");
const assetsEl = document.querySelector("#assets");
const scoreEl = document.querySelector("#score");
const warningsEl = document.querySelector("#warnings");
const platformListEl = document.querySelector("#platform-list");

const IMAGE_STATUS_LABEL = {
  success: "生成成功",
  demo: "演示占位图",
  failed: "生成失败",
};

/** 创建元素并把文本安全地写入（textContent 不做 HTML 解析）。 */
function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function jsonBlock(value) {
  return el("pre", null, JSON.stringify(value, null, 2));
}

function clearResults() {
  for (const node of [scoreEl, stepsEl, assetsEl, warningsEl]) {
    node.replaceChildren();
  }
}

function renderWarnings(warnings) {
  warningsEl.replaceChildren();
  if (!Array.isArray(warnings) || warnings.length === 0) return;

  const card = el("div", "warning-card");
  card.append(el("strong", null, "需要注意"));
  const list = el("ul");
  for (const item of warnings) {
    list.append(el("li", null, item));
  }
  card.append(list);
  warningsEl.append(card);
}

function renderScore(score) {
  scoreEl.replaceChildren();
  const card = el("div", "score-card");
  card.append(el("span", null, "综合评分"));
  card.append(el("strong", null, score?.overall_score ?? "N/A"));
  card.append(jsonBlock(score?.dimensions ?? {}));
  scoreEl.append(card);
}

function renderSteps(steps) {
  stepsEl.replaceChildren();
  for (const step of steps ?? []) {
    const card = el("article", "card");
    const header = el("div", "card-header");
    header.append(el("h3", null, step.title ?? step.agent));
    if (step.degraded) {
      header.append(el("span", "badge badge--warn", "已降级"));
    }
    card.append(header);
    card.append(el("small", "muted", `agent: ${step.agent}`));
    card.append(jsonBlock(step.output ?? {}));
    if (step.error) {
      card.append(el("p", "error-text", `降级原因：${step.error}`));
    }
    stepsEl.append(card);
  }
}

function renderAssetImage(asset) {
  const image = asset.image ?? {};
  const primary = image.image_url;
  const fallback = image.fallback_image_url;

  // 失败时优先展示 fallback 占位图，但明确标注，不伪装成成功
  const url = primary || fallback;
  if (!url) return null;

  const img = el("img", "asset-image");
  if (!primary && fallback) img.classList.add("asset-image--fallback");
  img.src = url;
  img.alt = `${asset.platform} 营销素材`;
  img.loading = "lazy";
  return img;
}

function renderAssets(assets) {
  assetsEl.replaceChildren();
  for (const [platform, asset] of Object.entries(assets ?? {})) {
    const card = el("article", "card asset-card");
    card.append(el("h3", null, platform));

    const img = renderAssetImage(asset);
    if (img) card.append(img);

    const status = asset.image?.status ?? "unknown";
    const label = IMAGE_STATUS_LABEL[status] ?? status;
    const meta = [`状态：${label}`, `尺寸：${asset.size ?? "未知"}`];

    // 标题长度是「内容质量提示」，不是故障，所以只在这里展示而不进 warnings，
    // 避免把建议和真正的降级混为一谈。
    if (asset.title_max_chars > 0 && asset.headline) {
      const length = asset.headline.length;
      const over = length > asset.title_max_chars;
      meta.push(`标题 ${length}/${asset.title_max_chars} 字${over ? "（偏长）" : ""}`);
    }
    card.append(el("small", null, meta.join(" · ")));

    if (asset.image?.error) {
      card.append(el("p", "error-text", asset.image.error));
    }

    card.append(jsonBlock(asset));
    assetsEl.append(card);
  }
}

function renderResult(result) {
  renderWarnings(result.warnings);
  renderScore(result.score);
  renderSteps(result.steps);
  renderAssets(result.final_assets);
}

async function loadPlatforms() {
  try {
    const response = await fetch("/api/platforms");
    if (!response.ok) throw new Error(String(response.status));
    const platforms = await response.json();

    platformListEl.replaceChildren();
    for (const item of platforms) {
      const chip = el("span", "platform-chip", item.name);
      chip.title = `${item.size} · 标题 ≤${item.title_max_chars} 字`;
      platformListEl.append(chip);
    }
  } catch {
    // 平台清单只是提示信息，取不到不影响主流程
    platformListEl.replaceChildren(el("span", "platform-chip", "平台清单加载失败"));
  }
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = form.querySelector("button");
  const data = new FormData(form);

  const payload = {
    product_name: data.get("product_name"),
    product_info: data.get("product_info"),
    target_audience: data.get("target_audience"),
    brand_tone: data.get("brand_tone"),
    platforms: String(data.get("platforms"))
      .split(",")
      .map((item) => item.trim())
      .filter(Boolean),
    goal: data.get("goal"),
  };

  button.disabled = true;
  statusEl.textContent = "Agent 协作中";
  clearResults();

  try {
    const response = await fetch("/api/campaigns/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });

    if (!response.ok) {
      throw new Error(await response.text());
    }

    const result = await response.json();
    renderResult(result);

    const elapsed = result.duration_ms ? ` · ${result.duration_ms}ms` : "";
    statusEl.textContent = `生成完成${elapsed}`;
  } catch (error) {
    statusEl.textContent = "生成失败";
    const card = el("article", "card");
    card.append(el("pre", null, String(error)));
    stepsEl.replaceChildren(card);
  } finally {
    button.disabled = false;
  }
});

loadPlatforms();
