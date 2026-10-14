# 项目架构

本文说明 `visioncrew/` 的分层方式、为什么这样拆、以及在哪里扩展。
重构前的扁平实现原先放在工作区的上一层目录，仅供重构期对照，**已清理** ——
它不在本仓库、也不在 Git 历史里（仓库的首个提交就已是解耦版）。
新旧结构的具体差异见第六节。

## 一、分层与依赖方向

依赖是**单向**的，任何一层都不得反向依赖上层：

```
                        ┌──────────────┐
                        │   main.py    │  入口：构造应用与生命周期
                        └──────┬───────┘
                  ┌────────────┴────────────┐
                  ▼                         ▼
          ┌───────────────┐         ┌───────────────┐
          │  bootstrap.py │         │      api/     │
          │   （组装根）   │         │  HTTP 与鉴权  │
          └───────┬───────┘         └───────┬───────┘
                  │                         │
                  └────────────┬────────────┘
                               ▼
                      ┌──────────────────┐
                      │   container.py   │  容器的类型定义 + 资源释放
                      └────────┬─────────┘
                               │
        ┌──────────┬───────────┼───────────┬──────────┐
        ▼          ▼           ▼           ▼          ▼
    pipeline   storage     clients      auth      config
        │          │
        ▼          │
     agents        │
        │          │
        └────┬─────┘
             ▼
   platforms / models / errors / logging_setup
```

| 层 | 目录 | 职责 | 不许做的事 |
|---|---|---|---|
| models | `app/models/` | 数据契约、容错解析 | 不依赖任何其他业务层 |
| clients | `app/clients/` | 调外部模型，只管 IO | 不做业务判断，不决定降级策略 |
| agents | `app/agents/` | 单个 Agent 的语义与兜底 | 不互相 import |
| pipeline | `app/pipeline/` | 编排顺序、素材合成、图文评审、后台执行 | 不含提示词与业务文案 |
| storage | `app/storage/` | 结果与任务持久化 | 不认识 Agent 与 HTTP |
| api | `app/api/` | HTTP 契约、参数策略、鉴权 | 不写业务逻辑，**不依赖组装根** |
| container | `app/container.py` | 容器的类型定义与资源释放 | 不构造任何对象 |
| bootstrap | `app/bootstrap.py` | 组装根：对象图在这里搭一次 | — |
| main | `app/main.py` | 入口、生命周期 | — |

**`api` 与 `bootstrap` 之间没有依赖。** 这一点是刻意维持的：容器类型
原先定义在 `bootstrap.py` 里，于是 `api/deps.py` 必须
`from app.bootstrap import AppContainer` —— api 层反过来依赖组装根，
而组装根又要 import api（异步任务状态表当时放在 `api/tasks.py`），
形成方向上的来回。现在：

- 容器类型移到 `app/container.py`，两边都只依赖它；
- 任务状态表移到 `app/storage/tasks.py`，它本来就是存储关注点。

`models` 是最底层，**不依赖 platforms / clients / agents**。平台解析因此由调用方
（Agent、Composer、路由）各自触发，而不是塞进数据模型。

## 二、目录结构

```
visioncrew/
├── app/
│   ├── main.py              应用工厂 + 启动入口
│   ├── bootstrap.py         组装根：对象图在这里搭起来
│   ├── config.py            全部可调参数（唯一事实来源）
│   ├── errors.py            异常层次
│   ├── logging_setup.py     日志配置
│   ├── api/
│   │   ├── deps.py          依赖注入（只依赖 container 的类型）
│   │   ├── middleware.py    请求 ID + 耗时
│   │   ├── router.py        /api 汇总
│   │   └── routes/          health / auth / campaigns / platforms
│   ├── container.py         共享容器的类型定义 + 资源释放
│   ├── bootstrap.py         组装根：对象图在这里搭一次
│   ├── auth.py              用户与会话存储（PBKDF2 + SQLite）
│   ├── models/
│   │   ├── agents.py        五个 Agent 的输出契约  ← 多人协作最重要的文件
│   │   ├── assets.py        ImageAsset / PlatformAsset
│   │   ├── vision.py        图文评审契约（可读性 / 一致性）
│   │   ├── brand.py         品牌一致性评分契约
│   │   ├── campaign.py      请求、响应、摘要
│   │   ├── context.py       Agent 之间的状态载体
│   │   └── parsing.py       LLM 输出容错解析
│   ├── agents/
│   │   ├── base.py          统一执行流程 + 降级协议
│   │   ├── prompts.py       提示词组装
│   │   ├── strategy.py      ┐
│   │   ├── copywriter.py    │
│   │   ├── visual.py        ├ 五个 Agent，彼此零 import
│   │   ├── reviewer.py      │
│   │   └── optimizer.py     ┘
│   ├── pipeline/
│   │   ├── orchestrator.py  顺序执行 + 记录
│   │   ├── composer.py      素材合成（并发 + 逐平台降级）
│   │   ├── vision_review.py 图文评审（OCR + 阈值判定，不调 LLM）
│   │   ├── brand_review.py  品牌一致性评分（规则 + 像素，不调 LLM）
│   │   ├── background.py    受控后台执行（并发上限 + 强引用 + 异常出口）
│   │   └── quality.py       无模型质量检查（禁用词 / 绝对化表述）
│   ├── clients/
│   │   ├── base.py          LLMClient / ImageClient / OCRClient 协议
│   │   ├── llm.py           OpenAI 兼容实现 + 演示实现
│   │   ├── image.py         图像实现 + 演示实现 + PNG 占位图渲染
│   │   ├── image_source.py  图片读取与解码（OCR 与品牌色校验共用）
│   │   ├── ocr.py           rapidocr 实现 + 不可用占位实现
│   │   ├── http_retry.py    共享重试/退避
│   │   └── factory.py       Provider 注册表（LLM / 图像 / OCR）
│   ├── platforms/specs.py   平台规格注册表
│   └── storage/
│       ├── base.py          CampaignRepository 协议 + 共享 id 校验
│       ├── json_repo.py     JSON 实现（原子写）
│       ├── sqlite_repo.py   SQLite 实现
│       └── tasks.py         异步任务状态表
├── static/                  原生前端
├── tests/                   373 项测试
├── scripts/smoke_test.py    不依赖 pytest 的端到端检查
└── docs/
    ├── ARCHITECTURE.md      本文
    └── ITERATION_PLAN.md    V0.1 → V1.0 路线图
```

## 三、关键设计决策

### 1. 每个 Agent 一个文件，彼此零 import

这是**为了多人并行开发**才这么拆的。原实现把 5 个 Agent 塞在 `agents.py` 一个
172 行的文件里，5 个人同时改必然天天冲突。

现在每个 Agent 只依赖 `base`（协议与降级）、`prompts`（格式）、`models`（输出契约），
**互不引用**。因此 `visual.py` 和 `reviewer.py` 可以同时被两个人改而零冲突。

### 2. 用上下文对象传状态，而不是层层传参

原实现的 `_optimizer_agent(req, strategy, copy, visual, review)` 有 5 个入参，
加一个 Agent 就要改所有签名。现在改为：

```python
ctx.strategy = await self._run_step(self._strategy, ctx, steps)
ctx.copy     = await self._run_step(self._copywriter, ctx, steps)
```

Agent 用 `ctx.require_strategy()` 取自己需要的东西，拿到的是**类型化对象**；
缺前置产物时立刻抛 `AgentError`，而不是在深处 `KeyError`。

### 3. 降级是显式的一等公民

「没有 API Key 也能完整演示」是这个项目的核心卖点，所以降级被做成协议而不是补丁：

| 情况 | 行为 |
|---|---|
| `DEMO_MODE=true` 或未配置 Key | 工厂直接返回 `DemoLLMClient` / `DemoImageClient` |
| LLM 超时/5xx/鉴权失败 | 重试后失败 → Agent 回退到 `fallback()`，记 `degraded=True` |
| LLM 返回非法 JSON | 容错解析抢救；彻底失败则回退 |
| LLM 个别字段类型错 | **逐字段**回退，好字段保留 |
| 图像接口失败 | 该平台 `status=failed` + 占位图，**其他平台不受影响** |
| 历史记录损坏 | 跳过该文件，接口照常返回 |

关键区分：**`ClientError`（外部依赖问题）→ 降级；`AgentError`（接线 bug）→ 抛出**。
若两者都降级，代码 bug 会被伪装成「模型服务故障」，排查方向完全跑偏。

### 4. 平台规格是数据，不是分支

原实现：

```python
if platform == "小红书" or platform == "抖音": return "1024x1536"
if platform == "电商主图": return "1024x1024"
return "1024x1024"     # 未知平台被静默当成方图
```

现在是一份 `PlatformSpec` 元组 + 别名索引。加平台 = 加一行数据，不改控制流；
未知平台走兜底规格并**显式告警**，不再静默。V0.4 的「平台模板」直接长在这里。

### 5. 内容质量提示 ≠ 降级告警

标题超出平台字数上限属于「建议」，图像失败属于「故障」。两者混在 `warnings` 里
会让演示界面看起来像坏了。现在字数上限作为 `title_max_chars` **随素材下发**，
由前端展示为 `标题 17/12 字（偏长）`，`warnings` 只保留真正的降级事件。

### 6. 确定性评审不做成 Agent（图文评审 / 品牌评分）

`app/agents/reviewer.py` 的注释曾建议「新增一个 Agent 实现图片级评审」，实际
实现刻意没那样做：`BaseAgent` 的契约是**拿 LLM 生成结构化输出**，而图文评审
读像素、读 OCR 结果、按阈值判定，全程不碰模型。硬塞进去会得到一个不调 LLM 的
Agent，白白浪费 `base.py` 的降级与容错解析机制，也会让「Agent 都要访问模型」
这条心智失效。

它因此落在 `pipeline/vision_review.py`，与 `AssetComposer` 平级——两者都是
**确定性计算**：给定输入必然得到同一输出，可以放心写单元测试。V0.4 的
品牌一致性评分（`pipeline/brand_review.py`）遵循同一条规则。

顺序上它们必须排在 `composer` **之后**（评的是成品），而 LLM 评审 Agent 排在
`composer` 之前（评的是文本方案）。这也解释了为什么最终响应里有**三套并列的
评分**：

| 字段 | 来源 | 评什么 |
|---|---|---|
| `score` | LLM 评审 Agent | 文本方案的四个维度 |
| `vision` | OCR + 阈值 | 图里的字清不清楚、文案上没上到图上 |
| `brand` | 规则 + 像素 | 有没有守住品牌档案的约束 |

合并不了：来源不同，合并后「分数掉了」就无法归因到是模型变差、出图变差，
还是品牌档案被违反。

**评分之外还有一个共同的表达约定：没评就说没评。** `vision.ocr_available`
和 `brand.available` 为 `false` 时表示「这次没有条件评」，而不是「评下来很差」。
用一个 0 分去表达「没评」，会被读成完全相反的结论。

### 7. OCR 是可选依赖，缺了要如实说「没评」

LLM 与图像都有远程实现可退化，**OCR 没有**：本机装了 rapidocr 才有。
所以 `build_ocr_client` 在缺依赖时返回 `NullOCRClient`，评审据此产出
`ocr="unavailable"` 的报告，而不是一堆 0 分——0 分会被读成「图片质量很差」，
那是错误信息。

同理，`unavailable`（这个后端做不了，例如输入是 SVG）与 `failed`（这次没读到，
例如文件缺失）在 `OCRResult.status` 里是分开的两件事。

## 四、扩展点

| 想做的事 | 改哪里 | 不用碰 |
|---|---|---|
| 加一个 Agent | 新建 `agents/xxx.py` + 编排器加一行 | 其他 Agent |
| 加平台 | `platforms/specs.py` 加一行 | 任何判断逻辑 |
| 换 LLM / 图像 Provider | `register_llm_provider(...)` + `.env` 切 provider | Agent、流水线 |
| 换 OCR 后端 | `register_ocr_provider(...)` + `.env` 切 `OCR_BACKEND` | 评审逻辑、流水线 |
| 调图文评审阈值 | `app/pipeline/vision_review.py` 的构造参数（由 `.env` 下发） | OCR 客户端 |
| 调品牌评分阈值 | `app/pipeline/brand_review.py` 的构造参数（由 `.env` 下发） | OCR 客户端、评审逻辑 |
| 换存储到 SQLite | 实现 `CampaignRepository` 三个方法，改 `bootstrap.py` | API、Agent |
| 加接口 | `api/routes/` 新文件 + `router.py` include | 既有路由 |
| 换前端框架 | 只要保持 API 契约（见 `test_api.py`） | 后端全部 |

**新增一个 Agent 的完整步骤**（约 30 行）：

```python
class BrandAgent(BaseAgent[BrandOutput]):
    name = "brand"
    title = "品牌一致性 Agent"
    output_model = BrandOutput
    system_prompt = "你是品牌一致性审查 Agent。只输出 JSON 对象……"

    def fallback(self, ctx: CampaignContext) -> BrandOutput:
        # 必须基于 ctx.request 生成，不能是静态文案
        ...

    def build_user_prompt(self, ctx: CampaignContext) -> str:
        strategy = ctx.require_strategy()
        ...
```

然后在 `models/context.py` 加一个字段、在 `orchestrator.py` 加一行赋值。

## 五、并行开发的边界约定

| 文件 | 冲突风险 | 建议 |
|---|---|---|
| `agents/*.py` | 极低 | 一人一个文件，随便并行 |
| `platforms/specs.py` | 低 | 加行即可，注意保持 key 唯一 |
| `clients/*.py` | 低 | 新增 Provider 放新文件 |
| `models/agents.py` | **中** | 改前先在 Issue 里说，加字段务必给默认值 |
| `models/context.py` | **中** | 同上 |
| `pipeline/orchestrator.py` | 中 | 顺序调整集中在这里，改前先沟通 |
| `config.py` | **中** | 加配置项要给默认值 |
| `api/routes/*.py` | 低 | 按资源分文件 |
| `static/app.js` | **高** | 前端只有两个文件，建议同一时间只一人改 |

改 `models/` 里的契约字段时，**必须给默认值**，否则历史记录文件会反序列化失败
（会被当作损坏记录跳过）。

## 六、与重构前的主要差异

**架构**
- `agents.py`（172 行单体）→ 5 个独立文件 + base + prompts
- 每次调用新建 `httpx.AsyncClient` → 进程级连接池复用
- `image_client.py` 在 import 期 `mkdir` → 显式 `ensure_directories()`
- 相对路径（依赖启动目录）→ 基于 `PROJECT_ROOT` 的绝对路径

**鲁棒性**
- LLM 失败直接 500 → 重试 + 降级 + `warnings`
- `json.loads` 一票否决 → 去围栏/找配平对象 + 逐字段容错
- 多平台图片串行 `await` → `asyncio.gather` + 并发上限
- 无重试 → 可重试状态码指数退避 + 抖动
- 非原子写（中断留半截 JSON）→ 临时文件 + `os.replace`
- 损坏记录导致整个历史接口 500 → 跳过并记警告
- 历史列表按**随机 UUID 文件名**排序 → 按 `created_at` 倒序
- 未知平台静默降级 → 兜底规格 + 显式告警

**安全**
- `.env.example` 内含真实 API Key → 占位符
- `campaign_id` 直接拼路径（目录穿越）→ UUID 白名单校验
- 前端 `innerHTML` 拼接 LLM 输出（XSS）→ `createElement` + `textContent`
- SVG 里未转义的平台名 → XML 转义
- CORS `allow_origins=["*"]` + `allow_credentials=True`（规范上无效）→ 关闭凭据

**可观测性**
- 无请求日志 → 请求 ID（响应头 `X-Request-ID`）+ 耗时
- 无健康信息 → `/api/health` 报告当前生效的 provider 与降级原因（不含密钥）

**质量**
- 无测试 → 373 项测试 + 独立冒烟脚本
- 字段名 `copy` 遮蔽 `BaseModel.copy` → 别名 `copy` + 字段名 `copy_text`（对外不变）

## 七、已知边界

1. **图文评审依赖可选依赖**。OCR 用 rapidocr（见 `requirements-ocr.txt`），
   未安装时 `vision` 会如实标记 `ocr="unavailable"`，流程照常但读不到字。
2. **OCR 只判断客观项**。字够不够大、对比度够不够、关键文案在不在图上——
   它不评价排版美观、配色协调这类主观质量。
3. **`vision` / `brand` 已在前端展示**：结果页顶部是三块评分卡
   （文本方案 / 图文评审 / 品牌一致性），每个素材卡还带该平台自己的图文评审
   详情（可读性、一致性、最小字号、对比度、图上识别到的文字）。
   未评时显示「未评」并说明原因，**不会显示成 0 分** —— 0 会被读成
   「质量很差」，那是相反的结论。
4. **异步执行不等于分布式队列**。任务状态在 SQLite 中持久化，但执行仍由单个应用进程承载。
5. **真实模型质量与耗时**取决于所配置 Provider；Demo Mode 只用于流程演示。

> 用户鉴权已实现（`app/auth.py` + `/api/auth/*`，业务接口要求 Bearer Token），
> 不再是边界项。
