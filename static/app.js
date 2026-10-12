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
const iterationsEl = document.querySelector("#iterations");
const actionsEl = document.querySelector("#actions");
const historyEl = document.querySelector("#history");
const refreshHistoryButton = document.querySelector("#refresh-history");
const asyncButton = document.querySelector("#async-generate");
const authForm = document.querySelector("#auth-form");
const registerButton = document.querySelector("#register-button");
const logoutButton = document.querySelector("#logout-button");
const authStatus = document.querySelector("#auth-status");
const authMessage = document.querySelector("#auth-message");
const loginHint = document.querySelector("#login-hint");
const TOKEN_KEY = "visioncrew_access_token";
let accessToken = localStorage.getItem(TOKEN_KEY);
let latestResultId = null;

async function apiFetch(url, options = {}) {
  const headers = new Headers(options.headers || {});
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
  const response = await fetch(url, {...options, headers});
  if (response.status === 401 && accessToken) {
    setSession(null);
    authMessage.textContent = "登录已失效，请重新登录。";
  }
  return response;
}

function setSession(session) {
  accessToken = session?.access_token || null;
  if (accessToken) localStorage.setItem(TOKEN_KEY, accessToken);
  else localStorage.removeItem(TOKEN_KEY);
  const authenticated = Boolean(accessToken);
  authForm.hidden = authenticated;
  logoutButton.hidden = !authenticated;
  form.hidden = !authenticated;
  loginHint.hidden = authenticated;
  refreshHistoryButton.disabled = !authenticated;
  asyncButton.disabled = !authenticated;
  authStatus.textContent = session?.user?.username || (authenticated ? "已登录" : "未登录");
  if (!authenticated) {
    historyEl.replaceChildren();
    clearResults();
  } else {
    authMessage.textContent = "";
    loadHistory();
  }
}

async function authenticate(path) {
  const data = new FormData(authForm);
  authMessage.textContent = "";
  try {
    const response = await fetch(path, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({
        username: data.get("username"),
        password: data.get("password"),
      }),
    });
    const body = await response.json();
    if (!response.ok) throw new Error(body.detail || "认证失败");
    setSession(body);
    authForm.reset();
  } catch (error) {
    authMessage.textContent = String(error.message || error);
  }
}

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
  for (const node of [scoreEl, stepsEl, assetsEl, warningsEl, iterationsEl, actionsEl]) {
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

function renderIterations(result) {
  iterationsEl.replaceChildren();
  const history = result.iteration_history ?? [];
  if (!history.length) return;
  const card = el("div", "iteration-card");
  card.append(el("strong", null, `版本迭代：${result.iteration_count ?? 0} 次`));
  const list = el("div", "iteration-list");
  for (const item of history) {
    list.append(el(
      "span",
      item.selected ? "iteration-chip iteration-chip--selected" : "iteration-chip",
      `第 ${Number(item.iteration) + 1} 版：${item.score} 分${item.selected ? " · 已采用" : ""}`,
    ));
  }
  card.append(list);
  iterationsEl.append(card);
}

function renderActions(result) {
  actionsEl.replaceChildren();
  if (!result?.id) return;
  const button = el("button", "secondary-button", "导出 Markdown");
  button.type = "button";
  button.addEventListener("click", async () => {
    const response = await apiFetch(`/api/campaigns/${encodeURIComponent(result.id)}/export`);
    if (!response.ok) return;
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = el("a");
    link.href = url;
    link.download = `${result.id}.md`;
    link.click();
    URL.revokeObjectURL(url);
  });
  actionsEl.append(button);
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
  latestResultId = result.id;
  renderWarnings(result.warnings);
  renderScore(result.score);
  renderIterations(result);
  renderActions(result);
  renderSteps(result.steps);
  renderAssets(result.final_assets);
}

function formPayload() {
  const data = new FormData(form);
  return {
    product_name: data.get("product_name"),
    product_info: data.get("product_info"),
    target_audience: data.get("target_audience"),
    brand_tone: data.get("brand_tone"),
    platforms: String(data.get("platforms"))
      .split(",").map((item) => item.trim()).filter(Boolean),
    goal: data.get("goal"),
    brand_profile: {
      name: data.get("brand_name"),
      forbidden_words: String(data.get("forbidden_words") || "")
        .split(",").map((item) => item.trim()).filter(Boolean),
      default_cta: data.get("default_cta"),
    },
  };
}

async function runAsyncGeneration() {
  const payload = formPayload();
  asyncButton.disabled = true;
  statusEl.textContent = "任务排队中";
  clearResults();
  try {
    const created = await apiFetch("/api/campaigns/generate/async", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(payload),
    });
    if (!created.ok) throw new Error(await created.text());
    const taskId = (await created.json()).task_id;
    for (let attempt = 0; attempt < 120; attempt += 1) {
      await new Promise((resolve) => setTimeout(resolve, 250));
      const response = await apiFetch(`/api/campaigns/tasks/${encodeURIComponent(taskId)}`);
      if (!response.ok) throw new Error(await response.text());
      const task = await response.json();
      statusEl.textContent = `异步任务：${task.status}`;
      if (task.status === "completed") {
        renderResult(task.result);
        await loadHistory();
        statusEl.textContent = "异步生成完成";
        return;
      }
      if (task.status === "failed") throw new Error(task.error || "异步任务失败");
    }
    throw new Error("任务等待超时");
  } catch (error) {
    statusEl.textContent = "异步生成失败";
    stepsEl.replaceChildren(el("article", "card", String(error)));
  } finally {
    asyncButton.disabled = false;
  }
}

async function loadHistory() {
  historyEl.replaceChildren();
  try {
    const response = await apiFetch("/api/campaigns?limit=8");
    if (!response.ok) throw new Error(String(response.status));
    const records = await response.json();
    if (!records.length) {
      historyEl.append(el("p", "muted", "暂无历史记录"));
      return;
    }
    for (const record of records) {
      const row = el("button", "history-row");
      row.type = "button";
      row.append(
        el("strong", null, record.product_name),
        el("span", null, `${record.overall_score ?? "N/A"} 分 · ${(record.platforms ?? []).join("、")}`),
      );
      row.addEventListener("click", async () => {
        const detail = await apiFetch(`/api/campaigns/${encodeURIComponent(record.id)}`);
        if (detail.ok) renderResult(await detail.json());
      });
      const rerun = el("button", "history-rerun", "重新生成");
      rerun.type = "button";
      rerun.addEventListener("click", async (event) => {
        event.stopPropagation();
        rerun.disabled = true;
        rerun.textContent = "生成中";
        try {
          const response = await apiFetch(
            `/api/campaigns/${encodeURIComponent(record.id)}/rerun`,
            {method: "POST"},
          );
          if (!response.ok) throw new Error(await response.text());
          renderResult(await response.json());
          await loadHistory();
        } catch (error) {
          statusEl.textContent = "重新生成失败";
          stepsEl.replaceChildren(el("article", "card", String(error)));
        }
      });
      const wrapper = el("div", "history-item");
      wrapper.append(row, rerun);
      historyEl.append(wrapper);
    }
  } catch {
    historyEl.append(el("p", "muted", "历史记录加载失败"));
  }
}

async function loadPlatforms() {
  try {
    const response = await apiFetch("/api/platforms");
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
  const payload = formPayload();

  button.disabled = true;
  statusEl.textContent = "Agent 协作中";
  clearResults();

  try {
    const response = await apiFetch("/api/campaigns/generate", {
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
    await loadHistory();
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
setSession(accessToken ? {access_token: accessToken} : null);
refreshHistoryButton.addEventListener("click", loadHistory);
asyncButton.addEventListener("click", runAsyncGeneration);
authForm.addEventListener("submit", (event) => {
  event.preventDefault();
  authenticate("/api/auth/login");
});
registerButton.addEventListener("click", () => authenticate("/api/auth/register"));
logoutButton.addEventListener("click", () => setSession(null));
