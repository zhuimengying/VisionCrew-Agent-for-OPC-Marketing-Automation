# VisionCrew-Agent（创视 Agent）

面向 OPC（一人公司 / 小微创业者）的**多智能体营销内容生成与自优化系统**。

输入产品信息 → 五个 Agent 串行协作 → 输出小红书 / 抖音 / 电商主图等多平台营销素材
（配图 + 文案 + 评分 + 优化建议）。

| | |
|---|---|
| 版本 | v1.0.0（最终演示版） |
| Python | 3.10+（已在 3.13.13 验证） |
| 测试 | 全离线，不需要密钥 |
| 特色 | 无 API Key 也能跑通完整流程（自动降级为演示数据） |

> **新成员请依次读完第一、二、三节**，之后即可开工。
> 架构决策与分层细节见 [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)；
> 版本规划见 [`docs/ITERATION_PLAN.md`](docs/ITERATION_PLAN.md)。

---

## 一、5 分钟跑起来

```bash
# 1. 装依赖
pip install -r requirements.txt          # 运行所需
pip install -r requirements-dev.txt      # 要跑测试再装这个

# 2. 启动（默认演示模式，不联网、不需要密钥）
uvicorn app.main:app --reload
```

打开 <http://127.0.0.1:8000>，先注册或登录，再填写信息生成营销方案。

**预期结果**：5 个 Agent 的输出卡片 + 3 个平台的素材卡片（带占位图）+
综合评分 84 + 生成耗时。如果看到这些，环境就没问题。

想用真实模型：

```bash
cp .env.example .env        # Windows PowerShell: Copy-Item .env.example .env
# 编辑 .env：DEMO_MODE=false，填入 LLM_API_KEY
```

`DEMO_MODE=true` 或密钥留空时会**自动降级**为内置演示数据。这是刻意设计的
核心特性，不是缺陷 —— 任何人都能在没有密钥的情况下演示完整流程。

### 当前已支持

- 品牌档案与默认 CTA
- 低分自动优化、候选版本选优
- 历史查看、Markdown 导出、重新生成
- JSON/SQLite 存储切换
- 异步生成任务与状态轮询
- 品牌禁用词、绝对化表达质量提醒
- 图文评审：OCR 检查图中文字可读性（字号、对比度、裁切风险）+ 图文一致性
  （产品名/标题/CTA 是否真的上了图）。OCR 后端是**可选依赖**，见
  [`requirements-ocr.txt`](requirements-ocr.txt)；不装也不影响流程跑通。
- 品牌一致性评分：禁用词遵守、偏好词使用、**品牌色落实**（去像素里查，
  不信提示词）。只在品牌档案声明过的维度上评分，没声明的如实报「未评」。
- 营销执行方案：输入活动周期、预算、产品售价、获客成本、促销边界、地区、
  当前数据基线、成交渠道和主要转化动作，生成受众、渠道、漏斗、排期、预算与 KPI。
  这些经营数据均为可选项；未填写时会标为「待补充」，系统不会虚构业务数字或促销承诺。

**验证环境是否正常**（改完代码先跑这个）：

```bash
python -m pytest -p no:cacheprovider     # 全部测试，应全绿
python scripts/smoke_test.py             # 端到端冒烟，不需要 pytest
```

---

## 二、团队协作约定

这一节是团队约定，改动请先在群里说一声。

> **从没用过 Git / GitHub 的成员，请先读 [`docs/WORKFLOW.md`](docs/WORKFLOW.md)。**
> 那一份讲概念、具体命令、常见报错翻译和出错后怎么救；本节只讲团队规范。

### 2.1 仓库初始化（只需一个人做一次）

> ⚠️ 做这一步之前，先确认 `.env.example` 里**没有真实密钥**。
> 模板文件是提交进仓库的，密钥一旦进了历史就很难彻底清除。

```powershell
cd D:\1gh\python\agent_diffusion\visioncrew

git init -b main
git add .gitignore .gitattributes        # 先提交忽略规则，避免误提交 .env
git add .
git status                               # 逐项确认：不应出现 .env 和 data/
git commit -m "chore: 初始化 VisionCrew-Agent v0.3.0 仓库"
git tag -a v0.3.0 -m "v0.3.0 架构解耦版"

git remote add origin <仓库地址>
git push -u origin main
git push origin v0.3.0
```

然后到 GitHub 仓库设置里给 `main` 开 **branch protection**：禁止直接 push、
必须走 PR、至少 1 人 approve。这一条能挡掉绝大多数事故。

### 2.2 分支模型

```
main                     永远可运行、可演示；只通过 PR 合入
feature/<编号>-<简述>     从 main 切出，做完合回并删除
hotfix/<简述>            紧急修复，从 main 切出
release/v1.0            答辩前冻结，只修 bug
```

命名示例：`feature/12-multi-score`、`feature/15-ocr-check`、`hotfix/image-500`。

**分支是短命的**：从 main 切出，几天内做完，合并后立刻删掉。
同时存在超过两周的分支就是危险信号。

目前**不需要 `develop` 分支**。等真的感到「需要一条集成线」时再加 ——
流程是长出来的，不是配出来的。

### 2.3 日常开发流程

```powershell
# ① 从最新主干切分支
git switch main
git pull
git switch -c feature/12-multi-score

# ② 写代码，跑测试
python -m pytest -p no:cacheprovider

# ③ 提交（只提你改的东西，不要 git add . 一把梭）
git add app/agents/reviewer.py tests/test_agents.py
git commit -m "feat(reviewer): 增加多维评分规则"

# ④ 推送并开 PR
git push -u origin feature/12-multi-score
# 到 GitHub 上开 PR，选 Squash merge

# ⑤ 合并后在本地清理
git switch main
git pull
git branch -d feature/12-multi-score
```

**分支落后于主干时**，用 PR 页面的 **Update branch** 按钮（等价于把 main 并进来）：

```powershell
git switch main; git pull
git switch feature/12-multi-score
git merge main
```

**不要用 `git rebase` + `git push -f`**。这是新手最容易造成他人代码丢失的操作。

### 2.4 提交信息

用 Conventional Commits，中英文皆可但**团队要统一**：

```
feat(reviewer): 增加多维评分规则
fix(storage): 修复历史列表按 UUID 排序导致时间错乱
docs(arch): 补充 Provider 扩展说明
refactor(composer): 出图改为并发
test(api): 补充路径穿越回归测试
chore: 升级依赖
```

格式：`类型(范围): 描述`。范围建议用模块名（`agents` / `pipeline` / `api` / `storage`）。
一句话说清**做了什么**，不要写“修改代码”这类无信息量的描述。

### 2.5 PR 规范

即使只有两个人，也**必须走 PR**。PR 的价值不在形式，而在于它是一个
「改动说明 + 讨论 + 留痕」的地方，答辩时也是工作量证明。

PR 描述至少写三件事：

```markdown
## 改了什么
把评审维度从 2 个扩展到 4 个，并固定维度名称。

## 怎么验证
python -m pytest -p no:cacheprovider    → 110 passed
手动：POST /api/campaigns/generate，检查 score.dimensions 有 4 个键

## 影响面
- [ ] 改了 app/models/ 里的契约字段（若是，请说明是否给了默认值）
- [ ] 改了 config.py 的配置项
- [ ] 改了 static/app.js
Closes #12
```

**合并前自查清单**：

- [ ] `python -m pytest` 全绿
- [ ] 没有把 `.env`、密钥、`data/` 下的产物提交进去
- [ ] 如果改了 `app/models/` 里的字段，**加了默认值**（否则历史记录会读不出来）
- [ ] 新增配置项给了默认值

### 2.6 文件归属与冲突风险

这是本项目能并行开发的边界约定，**改之前先看这张表**：

| 文件 / 目录 | 冲突风险 | 约定 |
|---|---|---|
| `app/agents/*.py` | 🟢 极低 | 一人一个文件，五个 Agent 彼此零 import，随便并行 |
| `app/platforms/specs.py` | 🟢 低 | 加行即可，保持 `key` 唯一 |
| `app/clients/*.py` | 🟢 低 | 新 Provider 放新文件 |
| `app/api/routes/*.py` | 🟢 低 | 按资源分文件 |
| `app/models/agents.py` | 🟡 中 | **共享契约**，改前先在 Issue 里说 |
| `app/models/context.py` | 🟡 中 | 同上 |
| `app/pipeline/orchestrator.py` | 🟡 中 | 流水线顺序集中在这里，改动要沟通 |
| `app/config.py` | 🟡 中 | 加配置项必须给默认值 |
| `static/app.js` + `index.html` | 🔴 高 | 前端只有两个文件，**同一时间只让一个人改** |

**待填**（项目领导人补充）：

| 成员 | 主要负责 | 备份 |
|---|---|---|
| （待填） | | |
| （待填） | | |
| （待填） | | |

### 2.7 红线

1. **不要把真实密钥写进任何会被提交的文件**。`.env` 已被忽略，`.env.example` 是模板。
2. **不要直接 push 到 `main`**，哪怕只是改一个错别字。
3. **不要 `git push -f` 已推送的分支**，不要 rebase 共享分支。
4. **给模型加字段必须给默认值**，否则历史记录文件会反序列化失败（被当作损坏记录跳过）。
5. **不要在 `app/agents/` 里互相 import**。需要共享逻辑就放 `prompts.py` 或 `base.py`。
6. **不要用微信/QQ 传 `.py` 文件互相覆盖**，一律走 Git。
7. ⚠️ **不要用 PowerShell 直接改含中文的 UTF-8 文件**。Windows PowerShell 5.1 默认用
   ANSI 读写，会把中文变成乱码再写回去（本项目踩过这个坑，一个测试文件被整篇写坏）。
   改用编辑器，或明确指定 `-Encoding UTF8` 读**和**写。

---

## 三、代码地图

```
visioncrew/
├── app/
│   ├── main.py          应用工厂与启动入口
│   ├── container.py     共享容器的类型定义（api 与组装根都依赖它）
│   ├── bootstrap.py     组装根：所有对象在这里接线（换实现改这里）
│   ├── auth.py          用户与会话存储
│   ├── config.py        全部可调参数（唯一事实来源）
│   ├── errors.py        异常层次
│   ├── api/             HTTP 接口：deps / middleware / routes
│   ├── models/          数据契约 + LLM 输出容错解析  ← 共享契约区
│   ├── agents/          base + prompts + 五个独立 Agent
│   ├── pipeline/        orchestrator + composer + vision_review + brand_review + background
│   ├── clients/         LLM / 图像 / OCR 调用 + 图片读取（协议 + 实现 + 重试 + Provider 注册表）
│   ├── platforms/       平台规格注册表
│   └── storage/         仓储协议 + JSON/SQLite 实现 + 异步任务状态表
├── static/              原生前端（无构建步骤）
├── tests/               测试
├── scripts/             冒烟脚本
└── docs/                架构说明与迭代计划
```

**依赖方向严格单向**，任何一层都不得反向依赖上层：

```
models → clients → agents → pipeline → api → main
```

`api` 与 `bootstrap`（组装根）之间**没有依赖**：容器类型放在
`app/container.py`，两边都只依赖它。这样 api 层不必反过来依赖组装根。
详见 [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) 第一节。

### 我要改 X，该动哪个文件？

| 我想… | 去这里 |
|---|---|
| 改某个 Agent 的提示词或兜底内容 | `app/agents/<名字>.py`，只改这一个文件 |
| 调整 Agent 的执行顺序 | `app/pipeline/orchestrator.py` |
| 改出图逻辑（并发、尺寸、降级） | `app/pipeline/composer.py` |
| 改图文评审的阈值与判定 | `app/pipeline/vision_review.py` + `.env` |
| 改 OCR 后端或换识别引擎 | `app/clients/ocr.py` + `factory.register_ocr_provider` |
| 改演示占位图的排版 | `app/clients/image.py` 的 `render_placeholder_png` |
| 加平台 / 改平台尺寸与标题字数上限 | `app/platforms/specs.py` |
| 换模型服务商 | `app/clients/factory.py` + `.env` |
| 改请求重试与退避策略 | `app/clients/http_retry.py` |
| 加接口 | `app/api/routes/` 新建文件 + `app/api/router.py` include |
| 改请求/响应字段 | `app/models/campaign.py`（**加字段要给默认值**） |
| 改 Agent 的输出字段 | `app/models/agents.py`（同上） |
| 换存储后端（如 SQLite） | 实现 `app/storage/base.py` 的协议 + 改 `bootstrap.py` |
| 加配置项 | `app/config.py` + `.env.example` |
| 改前端 | `static/app.js`（注意 2.6 的冲突风险） |

---

## 四、怎么加东西

### 加一个 Agent（约 30 行）

1. 新建 `app/agents/brand.py`：

```python
class BrandAgent(BaseAgent[BrandOutput]):
    name = "brand"
    title = "品牌一致性 Agent"
    output_model = BrandOutput
    system_prompt = "你是品牌一致性审查 Agent。只输出 JSON 对象……"

    def fallback(self, ctx: CampaignContext) -> BrandOutput:
        # 必须基于 ctx.request 生成，不能是静态文案——
        # 否则演示模式下所有产品的输出会长得一模一样
        ...

    def build_user_prompt(self, ctx: CampaignContext) -> str:
        strategy = ctx.require_strategy()   # 缺前置会立刻抛 AgentError
        ...
```

2. 在 `app/models/agents.py` 加输出契约（字段给默认值）。
3. 在 `app/models/context.py` 加一个字段。
4. 在 `app/pipeline/orchestrator.py` 加一行赋值。
5. 在 `app/bootstrap.py` 里实例化并传进去。
6. 补测试。

**不需要改任何既有 Agent 文件。**

### 加一个平台

只改 `app/platforms/specs.py`，往 `_PLATFORM_SPECS` 里加一行：

```python
PlatformSpec(
    key="weibo", name="微博", aliases=("weibo",),
    size="1024x1024", aspect_ratio="1:1",
    title_max_chars=18, selling_point_count=3,
    cta_style="话题感、易转发", notes="……",
),
```

别名索引自动更新，`/api/platforms` 自动包含它，不需要改任何判断逻辑。

### 接一个新模型 Provider

```python
# app/clients/factory.py 或你自己的模块
from app.clients.factory import register_llm_provider

def _build_local(settings, http) -> LLMClient:
    return MyLocalClient(...)

register_llm_provider("local", _build_local)
```

然后 `.env` 里设 `LLM_PROVIDER=local`。Agent 和流水线完全不知道换了实现。

---

## 五、配置

全部通过 `.env` 或同名大写环境变量覆盖，汇总在 `app/config.py`。

| 变量 | 默认 | 说明 |
|---|---|---|
| `DEMO_MODE` | `true` | 为真时不调用外部模型，全走内置演示数据 |
| `LLM_PROVIDER` | `openai_compatible` | 也可设 `demo` |
| `LLM_BASE_URL` | `https://api.deepseek.com` | OpenAI 兼容接口地址 |
| `LLM_API_KEY` | 空 | **留空即自动降级** |
| `LLM_MODEL` | `deepseek-chat` | |
| `LLM_TIMEOUT_SECONDS` / `LLM_MAX_RETRIES` | `60` / `2` | |
| `IMAGE_API_BASE_URL` / `IMAGE_API_KEY` / `IMAGE_MODEL` | 空 | 三项任一为空即用内置 PNG 占位图 |
| `VISION_REVIEW_ENABLED` | `true` | 关掉则不装载 OCR，响应里也不产出 `vision` |
| `OCR_BACKEND` | `auto` | `auto`（装了就用）/ `rapidocr` / `none` |
| `READABILITY_MIN_FONT_RATIO` | `0.02` | 最小字号占画面高度的比例 |
| `READABILITY_MIN_CONTRAST` | `3.0` | 最低 WCAG 文字对比度 |
| `CONSISTENCY_MATCH_THRESHOLD` | `0.6` | 关键词相似度低于它算「没上到图上」 |
| `BRAND_REVIEW_ENABLED` | `true` | 关掉则不产出 `brand` 报告 |
| `BRAND_COLOR_DISTANCE` | `48` | 命中品牌色的 RGB 欧氏距离阈值 |
| `BRAND_COLOR_MIN_RATIO` | `0.005` | 品牌色命中面积下限（像素占比） |
| `MAX_PLATFORMS` | `4` | 单次请求平台数上限，超出返回 422 |
| `MAX_CONCURRENT_IMAGES` | `4` | 并发出图上限 |
| `MAX_CONCURRENT_TASKS` | `2` | 异步生成任务的并发上限 |
| `HISTORY_LIMIT` | `100` | 历史列表返回上限 |
| `CORS_ORIGINS` | `["*"]` | JSON 数组写法 |

---

## 六、接口

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 健康检查 + 当前生效的 provider（不含密钥） |
| POST | `/api/campaigns/generate` | 生成营销方案 |
| GET | `/api/campaigns` | 历史记录摘要（按时间倒序） |
| GET | `/api/campaigns/{id}` | 单次生成详情 |
| GET | `/api/platforms` | 可用平台规格 |

交互式文档：<http://127.0.0.1:8000/docs>

```bash
curl -X POST http://127.0.0.1:8000/api/campaigns/generate \
  -H "Content-Type: application/json" \
  -d '{
    "product_name": "轻量便携咖啡杯",
    "product_info": "适合通勤和露营的保温咖啡杯，主打轻便防漏。",
    "target_audience": "20-35 岁城市白领",
    "platforms": ["小红书", "抖音", "电商主图"]
  }'
```

响应里的 `warnings` 列出所有降级情况（模型失败 / 图像失败 / 平台未收录 /
图文评审发现的问题），前端用黄色提示条展示。**排查问题时先看它**。

### 三套评分，别混淆

| 字段 | 来源 | 评的是什么 |
|---|---|---|
| `score` | LLM 评审 Agent | **文本方案**：策略清晰度、文案转化力、视觉可执行性、平台适配度 |
| `vision` | OCR + 规则计算，**不调 LLM** | **成品图**：文字可读性、图文一致性 |
| `brand` | 规则 + 像素计算，**不调 LLM** | **品牌遵守**：禁用词、偏好词、品牌色落实 |

三者刻意并列而不合并：来源与含义都不同，合并会让「分数掉了」无法归因。

`vision` 里每个平台一份报告：

```jsonc
{
  "overall_score": 100,
  "readability_score": 100,   // 字号占比、WCAG 对比度、是否贴边
  "consistency_score": 100,   // 产品名/标题/CTA 是否真的上了图
  "ocr_available": true,
  "ocr_backend": "rapidocr",
  "platforms": {
    "小红书": {
      "ocr": "ok",            // ok | unavailable | failed
      "texts": ["轻量便携咖啡杯", "限时五折", "立即购买"],
      "readability": { "min_height_ratio": 0.0286, "min_contrast_ratio": 3.65, "issues": [] },
      "consistency": { "matched": ["产品名「轻量便携咖啡杯」"], "missing": [], "coverage": 1.0 }
    }
  }
}
```

`brand` 则逐项列出**只在档案声明过的维度上**的得分：

```jsonc
{
  "available": true,          // 没提供品牌档案时为 false，表示「未评」
  "score": 100,               // 已声明维度的平均分
  "checks": [
    { "key": "forbidden_words", "label": "禁用词遵守", "available": false,
      "detail": "品牌档案未声明禁用词" },
    { "key": "preferred_words", "label": "偏好词使用", "available": true,
      "score": 100, "detail": "用上 1/1 个偏好词", "issues": [] },
    { "key": "brand_color", "label": "品牌色落实", "available": true,
      "score": 100, "detail": "3/3 个平台的图里检出了品牌色", "issues": [] }
  ],
  "issues": []
}
```

两处「没评」要分清楚，它们都不是「差」：

- `vision.ocr_available=false`：没装 OCR 后端，读不到图上的字；
- `brand.available=false`：没提供品牌档案，或档案什么都没约束，无可核对。

这正是它们返回 0 分之外还需带一个 `available` 标志的原因 ——
单看 0 分会被读成相反的结论。

### 营销方案输入

创建方案时，除产品名称、产品信息和目标人群外，可在「营销执行数据」中补充：

- 活动开始/结束日期、总预算和币种；
- 产品售价、可接受获客成本和促销边界；
- 目标地区、当前曝光/访问/成交等数据基线；
- 成交渠道和主要转化动作。

这些字段都是可选的。填写后会随活动请求保存，并作为策划 Agent 的输入；留空时
系统会在方案中标记待补充项，不把模型推测当成已确认事实。品牌名称、品牌色、
偏好词、禁用词和默认行动按钮也可直接在表单的「品牌档案」中填写。

### 排错用的两个开关

- `GET /api/health` 会告诉你**当前实际生效**的 provider 和是否处于演示模式 ——
  输出看起来「很假」时先查这里。
- 每个响应都带 `X-Request-ID` 头，服务端日志里有同 ID 的完整记录。
  前端报错时拿这个 ID 去日志里搜同一次请求。

---

## 七、测试

```bash
python -m pytest -p no:cacheprovider     # 全部
python -m pytest tests/test_agents.py    # 单个文件
python -m pytest -k "composer"           # 按关键字
python scripts/smoke_test.py             # 端到端冒烟，不需要 pytest
```

测试**全部离线**：演示模式 + 依赖注入的假客户端（见 `tests/fakes.py`），
不联网、不需要密钥。因此可以在任何机器上、CI 里放心跑。

`-p no:cacheprovider` 是为了在受限环境（文件沙箱、部分 CI 容器）里避免
pytest 写缓存目录失败的警告。普通环境可以不加。

**改完代码的最小验证流程**：`pytest` → `smoke_test.py`。
前者查单元行为，后者查真实 HTTP 链路（含静态挂载与路由优先级）。

---

## 八、排错

| 现象 | 原因 / 处理 |
|---|---|
| 生成结果是固定的模板文案 | 处于演示模式。查 `/api/health`，确认 `demo_mode` 与 `llm.enabled` |
| 配置了密钥但仍走演示 | `DEMO_MODE` 还是 `true`，或 `LLM_API_KEY` 为空/带多余空格 |
| 图片全是绿色占位图 | 图像接口三项参数未配齐（`IMAGE_API_BASE_URL`/`KEY`/`MODEL`） |
| 返回 500 | 看服务端日志里 `[request_id]` 那一行；`request_id` 也在响应体里 |
| 历史列表为空 | `data/` 被清理过，或记录 JSON 损坏被跳过（日志有警告） |
| `pytest` 报 cache 目录 PermissionError | 受限环境，加 `-p no:cacheprovider` |
| 端口被占用 | `uvicorn app.main:app --port 8123` |
| 控制台中文乱码 | 设 `$env:PYTHONIOENCODING="utf-8"` 再运行 |
| 改完 `models/` 后历史记录读不出来 | 新字段没给默认值，见 2.7 红线第 4 条 |

---

## 九、版本与路线图

| 版本 | 内容 | 状态 |
|---|---|---|
| V0.1 | 最小可运行原型：FastAPI + 五 Agent 串行 + 演示模式 + 静态前端 | ✅ |
| V0.2 | 接入真实图像生成 API，多平台尺寸，三态图片状态 | ✅ |
| V0.3 | 评审与自优化闭环：多维评分、OCR 文字可读性、图文一致性 | ✅ |
| V0.4 | 品牌档案与平台适配：品牌色/禁用词、四平台模板、品牌一致性评分 | ✅ |
| V1.0 | 历史管理、异步任务、SQLite、用户鉴权、导出、结果页图文/品牌展示、发布检查 | ✅ 当前 |
| 后续 | 分布式任务队列；可保存并复用的长期品牌档案；演示样例与预置产品；前端自动化测试；答辩与论文材料 | 规划中 |

详见 [`docs/ITERATION_PLAN.md`](docs/ITERATION_PLAN.md)。

**已知限制**（不要在演示时被问倒）：

- 图文评审依赖可选依赖 rapidocr。未安装时 `vision` 会标记
  `ocr="unavailable"`，流程照常，但读不到图上的字
- `vision` / `brand` 结果已在结果页评分区和素材详情中展示；`warnings` 也会保留需注意的问题
- 营销经营数据和品牌档案随单次活动请求提交；目前没有可保存并跨活动复用的长期品牌档案管理页，
  重新生成历史活动会沿用该活动当时保存的请求数据
- 品牌一致性**只在档案声明过的维度上评分**。没声明就报「未评」，
  不会被判为不合格 —— 所以分数高不代表品牌做得全
- OCR 只能判断「这些字在不在图上、够不够清楚」，不评价排版美观、
  配色协调这类主观质量
- 品牌色检查在演示模式下**必然通过**：演示图是我们自己渲染的，会把声明的
  品牌色真的画进 CTA 底色。它的价值体现在真实图像接口上 ——
  那时模型可能完全忽略提示词里的配色要求
- 异步任务由单进程执行，不是分布式任务队列
- 默认存储仍为本地 JSON；可配置切换 SQLite

> 本 README 的目标是「让协作能立刻开始」，刻意不写会随版本过期的细节。
> 本文档与 `docs/RELEASE_CHECKLIST.md` 一起作为 V1.0 演示说明。
