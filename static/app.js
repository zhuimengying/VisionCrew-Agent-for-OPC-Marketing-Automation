/**
 * 工作台页面（index.html）的逻辑。
 *
 * 输出展示已改由 /result.html 承载，所以本文件只负责：
 * 填表 → 调接口 → 跳转到结果页，外加历史记录与平台清单。
 *
 * **安全性**：这里不再把模型输出插进页面（渲染已搬到 result.js），
 * 但仍然统一用 `el()`（createElement + textContent）构造 DOM。
 * 旧实现用 `innerHTML` 拼模板字符串，而 step.output / asset.copy 全部来自
 * 大模型——属于不受信输入。模型一旦返回 `</pre><script>…</script>`
 * （无论被提示注入还是偶然），浏览器就会当 HTML 执行。result.js 沿用同一约定。
 */

const TOKEN_KEY = "visioncrew_access_token";
const accessToken = localStorage.getItem(TOKEN_KEY);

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

/** 异步任务的轮询参数。
 *
 * 上限必须留够：真实模型下 5 次串行调用 + 出图，3 个平台实测约 18 秒，
 * 而异步任务还有并发上限（MAX_CONCURRENT_TASKS），排队时会更久。
 * 原来只等 30 秒，很容易误报「任务等待超时」，而后端其实还在正常跑。
 */
const POLL_INTERVAL_MS = 750;
const POLL_TIMEOUT_MS = 300000;

if (!accessToken) {
  // 未登录：跳登录页并且**不启动下面的逻辑**。
  // 原实现在 redirect 之后继续执行，于是又发出若干无令牌请求，
  // 还会把 hidden 的表单显示出来（跳转前闪一下）。
  window.location.replace("/login.html");
} else {
  startWorkbench();
}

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
    apiFetch("/api/auth/me")
      .then((response) => (response.ok ? response.json() : null))
      .then((user) => {
        if (user) accountName.textContent = `当前账号：${user.username}`;
      });
  }

  if (form) form.addEventListener("submit", submitCampaign);
  if (asyncButton) asyncButton.addEventListener("click", runAsyncGeneration);
  if (refreshHistoryButton) refreshHistoryButton.addEventListener("click", loadHistory);

  loadPlatforms();
  loadHistory();
}

async function apiFetch(url, options = {}) {
  const headers = new Headers(options.headers || {});
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
  const response = await fetch(url, {...options, headers});
  if (response.status === 401 && accessToken) {
    localStorage.removeItem(TOKEN_KEY);
    window.location.replace("/login.html");
  }
  return response;
}

/** 创建元素并把文本安全地写入（textContent 不做 HTML 解析）。 */
function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

/** 统一的错误展示。原来三处各写一遍 `errorEl.replaceChildren(...)`。 */
function showError(message) {
  if (!errorEl) return;
  const card = el("article", "card");
  card.append(el("p", "error-text", String(message)));
  errorEl.replaceChildren(card);
}

function clearError() {
  if (errorEl) errorEl.replaceChildren();
}

/** 请求字段的中文名，用于把后端校验错误翻成人话。 */
const REQUEST_FIELD_LABELS = {
  product_name: "产品名称",
  product_info: "产品信息",
  target_audience: "目标人群",
  brand_tone: "品牌调性",
  platforms: "投放平台",
  goal: "营销目标",
  brand_profile: "品牌档案",
};

/** 把一条 pydantic 校验错误转成人话。 */
function describeValidationError(item) {
  const path = Array.isArray(item?.loc) ? item.loc : [];
  const field = String(path[path.length - 1] ?? "");
  const label = REQUEST_FIELD_LABELS[field] ?? field;
  const msg = String(item?.msg ?? "格式不正确");
  const lower = msg.toLowerCase();

  if (lower.includes("field required")) return `缺少必填项：${label}`;
  if (lower.includes("at least 1")) return `${label} 至少要填 1 项`;
  if (lower.includes("at least")) return `${label} 太短`;
  if (lower.includes("at most")) return `${label} 太长`;
  return `${label}：${msg}`;
}

/** 把接口返回的错误体压成一行可读文本。
 *
 * 后端的 422 有两种形状，都要处理：
 *
 * - 路由里主动抛的 HTTPException → `{"detail": "中文说明"}`
 * - pydantic 校验失败 → `{"detail": [{loc, msg, type}, ...]}`（**英文**）
 *
 * 只认第一种的话，用户少填一个字段就会看到一整段
 * `[{"type":"missing","loc":["body","product_info"],"msg":"Field required"...}]`
 * —— 既看不懂，也看不出该改哪里。
 */
async function readError(response) {
  const text = await response.text();
  try {
    const detail = JSON.parse(text)?.detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      return detail.map(describeValidationError).join("；");
    }
  } catch {
    /* 不是 JSON 就原样用 */
  }
  return text || `HTTP ${response.status}`;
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
    // 用 `|| ""` 兜底而不是直接透传：字段一旦从表单里移除，
    // `data.get()` 会返回 null，而 null 会被后端判为 422。
    brand_profile: {
      name: String(data.get("brand_name") || ""),
      // 品牌色：非法值后端会忽略（parse_hex_color 返回 None），
      // 所以这里不做校验，写错不会让整次生成失败。
      colors: String(data.get("brand_colors") || "")
        .split(",").map((item) => item.trim()).filter(Boolean),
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
    const response = await apiFetch("/api/campaigns/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!response.ok) throw new Error(await readError(response));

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
    const created = await apiFetch("/api/campaigns/generate/async", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(formPayload()),
    });
    if (!created.ok) throw new Error(await readError(created));
    const taskId = (await created.json()).task_id;

    const started = Date.now();
    while (Date.now() - started < POLL_TIMEOUT_MS) {
      await new Promise((resolve) => setTimeout(resolve, POLL_INTERVAL_MS));
      const response = await apiFetch(`/api/campaigns/tasks/${encodeURIComponent(taskId)}`);
      if (!response.ok) throw new Error(await readError(response));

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
    const response = await apiFetch("/api/campaigns?limit=8");
    if (!response.ok) throw new Error(await readError(response));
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
      // 直接跳转：结果页会自己拉详情，这里再预取一次纯属浪费一次往返
      row.addEventListener("click", () => {
        window.location.href = `/result.html?id=${encodeURIComponent(record.id)}`;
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
          if (!response.ok) throw new Error(await readError(response));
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

      const wrapper = el("div", "history-item");
      wrapper.append(row, rerun);
      historyEl.append(wrapper);
    }
  } catch (error) {
    historyEl.append(el("p", "muted", `历史记录加载失败：${error.message ?? error}`));
  }
}

async function loadPlatforms() {
  if (!platformListEl) return;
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
