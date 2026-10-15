/**
 * 工作台页面（index.html）的逻辑。
 *
 * 输出展示已改由 /result.html 承载，所以本文件只负责：
 * 填表 → 调接口 → 跳转到结果页，外加历史记录与平台清单。
 *
 * **安全性**：这里不再把模型输出插进页面（渲染已搬到 result.js），
 * 但仍然统一用 `VC.el()`（createElement + textContent）构造 DOM。
 * 旧实现用 `innerHTML` 拼模板字符串，而 step.output / asset.copy 全部来自
 * 大模型——属于不受信输入。模型一旦返回 `</pre><script>…</script>`
 * （无论被提示注入还是偶然），浏览器就会当 HTML 执行。
 *
 * 取 token、构造元素、调接口、解析错误这些都来自 shared.js —— 它们原先在
 * 每个页面里各抄一份，修 bug 时必然漏掉某一份（真实发生过）。
 */

const form = document.querySelector("#campaign-form");
const statusEl = document.querySelector("#status");
// 这个容器只用于展示错误（结果展示已搬到 /result.html）
const errorEl = document.querySelector("#error-box");
const platformListEl = document.querySelector("#platform-list");
const historyEl = document.querySelector("#history");
const refreshHistoryButton = document.querySelector("#refresh-history");
const asyncButton = document.querySelector("#async-generate");
const logoutButton = document.querySelector("#logout-button");
const accountName = document.querySelector("#account-name");
const brandColorsEl = document.querySelector("#brand-colors");
const addBrandColorButton = document.querySelector("#add-brand-color");

/** 异步任务的轮询参数。
 *
 * 上限必须留够：真实模型下 5 次串行调用 + 出图，3 个平台实测约 18 秒，
 * 而异步任务还有并发上限（MAX_CONCURRENT_TASKS），排队时会更久。
 * 原来只等 30 秒，很容易误报「任务等待超时」，而后端其实还在正常跑。
 */
const POLL_INTERVAL_MS = 750;
const POLL_TIMEOUT_MS = 300000;

/** 登录后才执行：绑事件 + 拉初始数据。 */
function startWorkbench() {
  if (form) form.hidden = false;
  if (logoutButton) {
    logoutButton.addEventListener("click", () => {
      localStorage.removeItem(TOKEN_KEY);
      window.location.replace("/login.html");
    });
  }
  if (accountName) {
    VC.apiFetch("/api/auth/me")
      .then((response) => (response.ok ? response.json() : null))
      .then((user) => {
        if (user) accountName.textContent = `当前账号：${user.username}`;
      });
  }

  if (form) form.addEventListener("submit", submitCampaign);
  if (asyncButton) asyncButton.addEventListener("click", runAsyncGeneration);
  if (refreshHistoryButton) refreshHistoryButton.addEventListener("click", loadHistory);
  if (addBrandColorButton) addBrandColorButton.addEventListener("click", addBrandColor);

  loadPlatforms();
  loadHistory();
}

function addBrandColor(value = "#276749") {
  if (!brandColorsEl) return;
  const row = VC.el("div", "brand-color-row");
  const color = document.createElement("input");
  color.type = "color";
  color.name = "brand_color";
  color.setAttribute("aria-label", `品牌色 ${brandColorsEl.children.length + 1}`);
  color.value = value;
  color.title = "选择品牌色";
  const remove = VC.el("button", "remove-color-button", "移除");
  remove.type = "button";
  remove.addEventListener("click", () => row.remove());
  row.append(color, remove);
  brandColorsEl.append(row);
}

/** 统一的错误展示。原来三处各写一遍 `errorEl.replaceChildren(...)`。 */
function showError(message) {
  if (!errorEl) return;
  const card = VC.el("article", "card");
  card.append(VC.el("p", "error-text", String(message)));
  errorEl.replaceChildren(card);
}

function clearError() {
  if (errorEl) errorEl.replaceChildren();
}

function formPayload() {
  const data = new FormData(form);
  return {
    product_name: data.get("product_name"),
    product_info: data.get("product_info"),
    target_audience: data.get("target_audience"),
    brand_tone: String(data.get("brand_tone") || ""),
    platforms: String(data.get("platforms") || "")
      .split(",").map((item) => item.trim()).filter(Boolean),
    goal: String(data.get("goal") || ""),
    campaign_start: String(data.get("campaign_start") || ""),
    campaign_end: String(data.get("campaign_end") || ""),
    budget: String(data.get("budget") || ""),
    currency: String(data.get("currency") || "人民币"),
    product_price: String(data.get("product_price") || ""),
    max_cac: String(data.get("max_cac") || ""),
    promotion_constraints: String(data.get("promotion_constraints") || ""),
    target_region: String(data.get("target_region") || ""),
    baseline: String(data.get("baseline") || ""),
    conversion_channel: String(data.get("conversion_channel") || ""),
    primary_conversion: String(data.get("primary_conversion") || ""),
    // 用 `|| ""` 兜底而不是直接透传：字段一旦从表单里移除，
    // `data.get()` 会返回 null，而 null 会被后端判为 422。
    brand_profile: {
      name: String(data.get("brand_name") || ""),
      colors: [...document.querySelectorAll('input[name="brand_color"]')]
        .map((input) => input.value).filter(Boolean),
      preferred_words: String(data.get("preferred_words") || "")
        .split(",").map((item) => item.trim()).filter(Boolean),
      forbidden_words: String(data.get("forbidden_words") || "")
        .split(",").map((item) => item.trim()).filter(Boolean),
      default_cta: String(data.get("default_cta") || ""),
    },
  };
}

async function submitCampaign(event) {
  event.preventDefault();
  const button = form.querySelector("button");
  const payload = formPayload();

  if (button) button.disabled = true;
  statusEl.textContent = "Agent 协作中";
  clearError();

  try {
    const response = await VC.apiFetch("/api/campaigns/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!response.ok) throw new Error(await VC.readError(response));

    const result = await response.json();
    window.location.replace(`/result.html?id=${encodeURIComponent(result.id)}`);
  } catch (error) {
    statusEl.textContent = "生成失败";
    showError(error.message ?? error);
  } finally {
    if (button) button.disabled = false;
  }
}

async function runAsyncGeneration() {
  if (asyncButton) asyncButton.disabled = true;
  statusEl.textContent = "任务排队中";
  clearError();

  try {
    const created = await VC.apiFetch("/api/campaigns/generate/async", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(formPayload()),
    });
    if (!created.ok) throw new Error(await VC.readError(created));
    const taskId = (await created.json()).task_id;

    const started = Date.now();
    while (Date.now() - started < POLL_TIMEOUT_MS) {
      await new Promise((resolve) => setTimeout(resolve, POLL_INTERVAL_MS));
      const response = await VC.apiFetch(`/api/campaigns/tasks/${encodeURIComponent(taskId)}`);
      if (!response.ok) throw new Error(await VC.readError(response));

      const task = await response.json();
      const seconds = Math.round((Date.now() - started) / 1000);
      statusEl.textContent = `异步任务：${task.status}（已等待 ${seconds} 秒）`;

      if (task.status === "completed") {
        window.location.replace(`/result.html?id=${encodeURIComponent(task.result.id)}`);
        return;
      }
      if (task.status === "failed") throw new Error(task.error || "异步任务失败");
    }
    throw new Error(`等待超过 ${Math.round(POLL_TIMEOUT_MS / 1000)} 秒仍未完成，请稍后到历史记录里查看`);
  } catch (error) {
    statusEl.textContent = "异步生成失败";
    showError(error.message ?? error);
  } finally {
    if (asyncButton) asyncButton.disabled = false;
  }
}

async function loadHistory() {
  if (!historyEl) return;
  historyEl.replaceChildren();
  try {
    const response = await VC.apiFetch("/api/campaigns?limit=8");
    if (!response.ok) throw new Error(await VC.readError(response));
    const records = await response.json();
    if (!records.length) {
      historyEl.append(VC.el("p", "muted", "暂无历史记录"));
      return;
    }
    for (const record of records) {
      const row = VC.el("button", "history-row");
      row.type = "button";
      row.append(
        VC.el("strong", null, record.product_name),
        VC.el("span", null, `${record.overall_score ?? "N/A"} 分 · ${(record.platforms ?? []).join("、")}`),
      );
      // 直接跳转：结果页会自己拉详情，这里再预取一次纯属浪费一次往返
      row.addEventListener("click", () => {
        window.location.href = `/result.html?id=${encodeURIComponent(record.id)}`;
      });

      const rerun = VC.el("button", "history-rerun", "重新生成");
      rerun.type = "button";
      rerun.addEventListener("click", async (event) => {
        event.stopPropagation();
        rerun.disabled = true;
        rerun.textContent = "生成中";
        try {
          const response = await VC.apiFetch(
            `/api/campaigns/${encodeURIComponent(record.id)}/rerun`,
            {method: "POST"},
          );
          if (!response.ok) throw new Error(await VC.readError(response));
          const result = await response.json();
          window.location.href = `/result.html?id=${encodeURIComponent(result.id)}`;
        } catch (error) {
          statusEl.textContent = "重新生成失败";
          showError(error.message ?? error);
        } finally {
          rerun.disabled = false;
          rerun.textContent = "重新生成";
        }
      });

      const wrapper = VC.el("div", "history-item");
      wrapper.append(row, rerun);
      historyEl.append(wrapper);
    }
  } catch (error) {
    historyEl.append(VC.el("p", "muted", `历史记录加载失败：${error.message ?? error}`));
  }
}

async function loadPlatforms() {
  if (!platformListEl) return;
  try {
    const response = await VC.apiFetch("/api/platforms");
    if (!response.ok) throw new Error(String(response.status));
    const platforms = await response.json();

    platformListEl.replaceChildren();
    for (const item of platforms) {
      const chip = VC.el("span", "platform-chip", item.name);
      chip.title = `${item.size} · 标题 ≤${item.title_max_chars} 字`;
      platformListEl.append(chip);
    }
  } catch {
    // 平台清单只是提示信息，取不到不影响主流程
    platformListEl.replaceChildren(VC.el("span", "platform-chip", "平台清单加载失败"));
  }
}

// ---- 启动 ----
// 放在文件最底部是刻意的：上面用 const 取的元素引用此时都已初始化，
// 不会出现「函数已提升、但它依赖的 const 还在暂时性死区」的问题。
// 未登录时 requireAuth() 会跳登录页，此处**不再启动** ——
// 原实现在 redirect 之后继续执行，于是又发出若干无令牌请求，
// 还会把 hidden 的表单显示出来（跳转前闪一下）。
if (!VC.requireAuth()) {
  startWorkbench();
}
