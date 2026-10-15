/**
 * 结果页（result.html）的渲染逻辑。
 *
 * 两条原则：
 *
 * 1. **只用 createElement + textContent 构造 DOM**，绝不把接口返回的内容拼进
 *    innerHTML —— 那些内容最终来自大模型，属于不受信输入。
 * 2. **面向使用者而不是开发者排序**。用户要的是各平台的成品素材，所以素材
 *    排在前面；五个 Agent 的原始产出（英文字段名、image_prompt /
 *    negative_prompt 这类术语）收进默认折叠的「生成过程」。
 */

const statusEl = document.querySelector("#result-status");

// ---------------------------------------------------------------------------
// 文案映射：把内部字段名与枚举值换成中文
// ---------------------------------------------------------------------------

/** Agent 输出字段的中文名。查不到的字段回落为原名，不会漏显示。 */
const FIELD_LABELS = {
  positioning: "定位",
  core_selling_points: "核心卖点",
  content_angle: "内容角度",
  platform_strategy: "平台策略",
  headline: "标题",
  sub_headline: "副标题",
  selling_copy: "卖点文案",
  cta: "行动按钮",
  platform_copy: "平台文案",
  image_prompt: "图像提示词",
  negative_prompt: "负向提示词",
  layout: "版面布局",
  style_keywords: "风格关键词",
  overall_score: "综合评分",
  dimensions: "评分维度",
  strengths: "优点",
  risks: "风险",
  optimized_actions: "优化动作",
  optimized_prompt: "优化后的提示词",
  next_iteration_focus: "下一轮重点",
};

/** 图片状态的中文名。`demo` 这种词对使用者没有意义。 */
const IMAGE_STATUS_LABELS = {
  success: "成品图片",
  demo: "示例效果图（非真实生成）",
  failed: "暂未生成图片",
};

/** 把任意输出值转成可读文本。
 *
 * 原实现对对象直接用 `Object.values(value).join("；")`，有两个问题：
 *
 * 1. **丢字段名**：`{策略清晰度: 88, 文案转化力: 78}` 会显示成「88；78」，
 *    而维度名恰恰是评审 Agent 最有价值的信息；
 * 2. **对 null 抛异常**：`typeof null === "object"` 成立，于是
 *    `Object.values(null)` 抛 TypeError，整个 render() 中断、整页空白。
 *
 * 对象按「键：值」逐层展开，数组用「、」连接。
 */
function formatValue(value) {
  if (value === null || value === undefined) return "";
  if (Array.isArray(value)) return value.map(formatValue).join("、");
  if (typeof value === "object") {
    return Object.entries(value)
      .map(([key, inner]) => `${FIELD_LABELS[key] ?? key}：${formatValue(inner)}`)
      .join("；");
  }
  return String(value);
}

function percent(value) {
  return typeof value === "number" ? `${(value * 100).toFixed(1)}%` : "—";
}

function contrastText(value) {
  return typeof value === "number" ? `${value.toFixed(1)}:1` : "—";
}

// ---------------------------------------------------------------------------
// 小部件
// ---------------------------------------------------------------------------

/** 一张评分卡：标题 + 大分数 + 若干「名称 值」行 + 备注。
 *
 * :param rows: [[名称, 值], ...]
 * :param note: 一行说明（可省略）
 * :param issues: 需要提醒的问题列表（可省略）
 */
function scoreCard(title, score, rows = [], note = "", issues = []) {
  const card = VC.el("div", "score-card");
  const head = VC.el("div", "score-head");
  head.append(VC.el("span", null, title));
  head.append(VC.el("strong", null, score));
  card.append(head);

  if (note) card.append(VC.el("p", "review-note", note));

  if (rows.length) {
    const list = VC.el("ul", "metric-list");
    for (const [name, value] of rows) {
      const item = VC.el("li");
      item.append(VC.el("span", null, name), VC.el("b", null, value));
      list.append(item);
    }
    card.append(list);
  }

  if (issues.length) {
    const list = VC.el("ul", "issue-list");
    for (const issue of issues) list.append(VC.el("li", null, issue));
    card.append(list);
  }
  return card;
}

// ---------------------------------------------------------------------------
// 渲染
// ---------------------------------------------------------------------------

async function load() {
  const id = new URLSearchParams(location.search).get("id");
  if (!id) {
    if (statusEl) statusEl.textContent = "缺少结果 id";
    return;
  }
  try {
    const response = await VC.apiFetch(`/api/campaigns/${encodeURIComponent(id)}`);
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
  renderSummary(result);
  renderMarketingPlan(result.marketing_plan ?? {});
  renderIterations(result);
  renderAssets(result);
  renderWarnings(result);
  renderProcess(result);
  renderActions(result);
}

function planList(host, title, items, renderItem) {
  const section = VC.el("section", "plan-block");
  section.append(VC.el("h3", null, title));
  if (!items.length) {
    section.append(VC.el("p", "muted", "待补充"));
  } else {
    const list = VC.el("ul", "plan-list");
    for (const value of items) {
      const item = VC.el("li");
      renderItem(item, value);
      list.append(item);
    }
    section.append(list);
  }
  host.append(section);
}

function renderMarketingPlan(plan) {
  const host = document.querySelector("#marketing-plan");
  host.replaceChildren();

  const overview = VC.el("div", "plan-overview");
  const status = plan.status === "ready" ? "方案已生成" : "草案，待补齐关键经营数据";
  overview.append(
    VC.el("p", "plan-status", status),
    VC.el("h3", null, plan.positioning || "定位待补充"),
    VC.el("p", null, `营销目标：${plan.objective || "待补充"}`),
    VC.el("p", null, `主要转化：${plan.primary_conversion || "待补充"}`),
    VC.el("p", null, `核心信息：${plan.core_message || "待补充"}`),
  );
  host.append(overview);

  const grid = VC.el("div", "plan-grid");
  planList(grid, "目标受众", plan.audience_segments ?? [], (item, entry) => {
    item.textContent = `${entry.name || "受众"}：需求 ${entry.need || "待补充"}；沟通 ${entry.message || "待补充"}；异议 ${entry.objection || "待补充"}；回应 ${entry.response || "待补充"}`;
  });
  planList(grid, "转化路径", plan.funnel ?? [], (item, entry) => {
    item.textContent = `${entry.stage || "阶段"} / ${entry.channel || "渠道待定"}：${entry.action || "待补充"}；内容 ${entry.content || "待补充"}；观察 ${entry.metric || "待补充"}`;
  });
  planList(grid, "渠道打法", plan.channels ?? [], (item, entry) => {
    item.textContent = `${entry.platform || "渠道"}：${entry.role || "角色待补充"}；内容 ${entry.content_pillar || "待补充"}；形式 ${entry.format || "待补充"}；频率 ${entry.cadence || "待补充"}；行动 ${entry.cta || "待补充"}。${entry.publish_notes || ""}`;
  });
  planList(grid, "执行排期", plan.schedule ?? [], (item, entry) => {
    item.textContent = `${entry.period || "阶段"}：${entry.objective || "目标待补充"}；任务 ${(entry.tasks ?? []).join("、") || "待补充"}；交付 ${(entry.deliverables ?? []).join("、") || "待补充"}；负责人 ${entry.owner || "待指定"}`;
  });
  planList(grid, "预算分配", plan.budget_allocations ?? [], (item, entry) => {
    item.textContent = `${entry.channel || "渠道待定"}：${entry.amount || "待补充"}；依据 ${entry.rationale || "待补充"}`;
  });
  planList(grid, "衡量指标", plan.kpis ?? [], (item, entry) => {
    item.textContent = `${entry.name || "指标"}：${entry.definition || "待补充"}；目标 ${entry.target || "待补充"}；测量 ${entry.measurement || "待补充"}`;
  });
  host.append(grid);

  const metadata = VC.el("p", "plan-meta");
  metadata.textContent = `活动周期：${plan.campaign_period || "待补充"} · 总预算：${plan.budget_total || "待补充"}`;
  host.append(metadata);

  const notes = [...(plan.assumptions ?? []).map((value) => `待确认：${value}`), ...(plan.risks ?? []).map((value) => `风险：${value}`)];
  if (notes.length) {
    const noteList = VC.el("ul", "plan-notes");
    for (const note of notes) noteList.append(VC.el("li", null, note));
    host.append(noteList);
  }
}

/** 三块评分概览。三者来源不同，所以并列展示而不是合成一个总分。 */
function renderSummary(result) {
  const host = document.querySelector("#summary");
  host.replaceChildren();

  // 1) 文本方案评分（由 LLM 评审 Agent 给出）
  const score = result.score ?? {};
  const dimensions = score.dimensions ?? {};
  host.append(scoreCard(
    "文本方案评分",
    score.overall_score ?? "暂无",
    Object.entries(dimensions).map(([name, value]) => [name, value]),
    "由评审 Agent 对文本方案打分",
  ));

  // 2) 图文评审（OCR + 规则计算，不调模型）
  const vision = result.vision ?? {};
  if (vision.ocr_available) {
    host.append(scoreCard(
      "图文评审",
      vision.overall_score ?? "暂无",
      [
        ["文字可读性", vision.readability_score ?? "—"],
        ["图文一致性", vision.consistency_score ?? "—"],
        ["识别到的平台", Object.keys(vision.platforms ?? {}).length],
      ],
      "图片文字与文案检查",
      vision.issues ?? [],
    ));
  }

  // 3) 品牌一致性（规则 + 像素，不调模型）
  const brand = result.brand ?? {};
  if (brand.available) {
    const rows = (brand.checks ?? [])
      .filter((check) => check.available)
      .map((check) => [check.label || check.key, `${check.score}·${check.detail || ""}`]);
    host.append(scoreCard("品牌一致性", brand.score ?? "暂无", rows, "", brand.issues ?? []));
  } else {
    host.append(scoreCard(
      "品牌一致性",
      "未评",
      [],
      "没有提供品牌档案，或档案里没有可核对的项（禁用词 / 偏好词 / 品牌色）。" +
      "在工作台的品牌区域填写后即可评分。",
    ));
  }
}

function renderIterations(result) {
  const host = document.querySelector("#iterations");
  host.replaceChildren();
  if (!(result.iteration_history || []).length) return;
  host.textContent =
    `共生成 ${result.iteration_count || 0} 个候选版本，采用第 ${(result.selected_iteration || 0) + 1} 版`;
}

/** 平台素材：用户真正要的交付物，排在最前面。 */
function renderAssets(result) {
  const host = document.querySelector("#assets");
  host.replaceChildren();
  const entries = Object.entries(result.final_assets || {});
  if (!entries.length) {
    host.append(VC.el("p", "muted", "没有生成任何素材"));
    return;
  }

  for (const [platform, asset] of entries) {
    const card = VC.el("article", "card asset-card");
    card.append(VC.el("h3", null, platform));

    const image = asset.image?.image_url || asset.image?.fallback_image_url;
    if (image) {
      const img = VC.el("img", "asset-image");
      img.src = image;
      img.alt = `${platform} 营销素材`;
      img.loading = "lazy";
      // 展示的是占位图时降低对比度，别让人误以为这是正常产出
      if (!asset.image?.image_url && asset.image?.fallback_image_url) {
        img.classList.add("asset-image--fallback");
      }
      card.append(img);
    }

    card.append(
      VC.el("p", null, `标题：${asset.headline || "暂无"}`),
      VC.el("p", null, `文案：${asset.copy || asset.copy_text || "暂无"}`),
      VC.el("p", null, `行动按钮：${asset.cta || "暂无"}`),
      VC.el("small", null,
        `尺寸 ${asset.size || "未知"} · ${
          IMAGE_STATUS_LABELS[asset.image?.status] || asset.image?.status || "状态未知"}`),
    );
    if (asset.image?.error) card.append(VC.el("p", "muted", "图片暂时无法生成，请稍后重试。"));

    const review = asset.vision;
    if (review) {
      const lines = [];
      if (asset.image?.status !== "success") {
        lines.push("示例图片文字检查（非真实生成成品评分）");
      }
      if (review.ocr === "ok") {
        const read = review.readability ?? {};
        const consist = review.consistency ?? {};
        lines.push(
          `文字可读性 ${read.score ?? "—"} · 图文一致性 ${consist.score ?? "—"}` +
          `（最小字号 ${percent(read.min_height_ratio)}，文字对比度 ${contrastText(read.min_contrast_ratio)}）`,
        );
        if ((review.texts ?? []).length) {
          lines.push(`图上识别到的文字：${review.texts.join("、")}`);
        }
        for (const issue of [...(read.issues ?? []), ...(consist.issues ?? [])]) {
          lines.push(issue);
        }
      } else if (review.ocr === "unavailable") {
        lines.push("图片文字检查暂不可用。");
      } else {
        lines.push("图片文字检查未能完成。");
      }
      const block = VC.el("div", "asset-review");
      for (const line of lines) block.append(VC.el("p", null, line));
      card.append(block);
    }

    host.append(card);
  }
}

function renderWarnings(result) {
  const host = document.querySelector("#warnings");
  host.replaceChildren();
  if (!(result.warnings ?? []).length) return;

  // 用列表而不是 join("；")：警告文案里本身就可能带「；」，
  // 拼成一段之后读者分不清有几条。
  const card = VC.el("div", "warning-card");
  card.append(VC.el("strong", null, `需要注意（${result.warnings.length} 条）`));
  const list = VC.el("ul");
  for (const item of result.warnings) {
    const message = /rapidocr|OCR 后端|图文评审已跳过/i.test(item)
      ? "图片文字检查暂不可用，其他生成内容不受影响。"
      : item;
    list.append(VC.el("li", null, message));
  }
  card.append(list);
  host.append(card);
}

/** 五个 Agent 的原始产出 —— 默认折叠，展开后字段名已中文化。 */
function renderProcess(result) {
  const host = document.querySelector("#steps");
  host.replaceChildren();
  for (const step of result.steps || []) {
    const card = VC.el("article", "card");
    card.append(
      VC.el("h3", null, step.title || step.agent),
      VC.el("small", "muted",
        step.degraded
          ? "该步骤调模型失败，用的是兜底内容"
          : `已完成${step.elapsed_ms ? ` · ${step.elapsed_ms} ms` : ""}`),
    );
    for (const [key, value] of Object.entries(step.output || {})) {
      card.append(VC.el("p", null, `${FIELD_LABELS[key] ?? key}：${formatValue(value)}`));
    }
    if (step.error) card.append(VC.el("p", "error-text", `降级原因：${step.error}`));
    host.append(card);
  }
  if (!(result.steps ?? []).length) host.append(VC.el("p", "muted", "没有步骤记录"));
}

function renderActions(result) {
  const host = document.querySelector("#actions");
  host.replaceChildren();
  if (!result?.id) return;
  const button = VC.el("button", "secondary-button", "导出 Markdown");
  button.type = "button";
  button.addEventListener("click", async () => {
    button.disabled = true;
    try {
      const response = await VC.apiFetch(`/api/campaigns/${encodeURIComponent(result.id)}/export`);
      // 不检查 ok 的话，401/500 的错误响应会被原样存成 .md 文件
      if (!response.ok) throw new Error(`导出失败：HTTP ${response.status}`);
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = VC.el("a");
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
  host.append(button);
}

// ---- 启动 ----
// 放在文件最底部是刻意的：上面用 const 取的元素引用此时都已初始化，
// 不会出现「函数已提升、但它依赖的 const 还在暂时性死区」的问题 ——
// 这里踩过一次坑：守卫写在顶部时 load() 会先于 el/api 的 const 执行，
// 得到「Cannot access 'api' before initialization」，整页什么都不渲染。
if (!VC.requireAuth()) {
  load();
}
