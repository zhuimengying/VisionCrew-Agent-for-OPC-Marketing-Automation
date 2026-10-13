"""端到端冒烟检查。不依赖 pytest，只用已安装的 httpx + fastapi。

用法（在 visioncrew/ 目录下执行）：
    python scripts/smoke_test.py

它会在临时目录里建一个演示模式的应用，把主要接口跑一遍并校验结果，
退出码 0 表示全部通过。适合在没有测试框架的环境里做快速回归。
"""

from __future__ import annotations

import asyncio
import shutil
import sys
from pathlib import Path
from uuid import uuid4

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

#: 临时工作区。刻意不用 tempfile：部分受限环境禁止写入系统临时目录，
#: 放在项目内则任何环境都能运行，跑完即清理。
SCRATCH_DIR = PROJECT_ROOT / ".smoke"

import httpx  # noqa: E402

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402

_failures = 0


def check(label: str, condition: bool, detail: str = "") -> None:
    global _failures
    if not condition:
        _failures += 1
    mark = "PASS" if condition else "FAIL"
    suffix = f" — {detail}" if detail else ""
    print(f"[{mark}] {label}{suffix}")


def build_settings(tmp: Path) -> Settings:
    return Settings(
        _env_file=None,
        demo_mode=True,
        data_dir=tmp / "data",
        sqlite_path=tmp / "data" / "visioncrew.db",
        static_dir=PROJECT_ROOT / "static",
    )


async def run_checks(data_dir: Path) -> None:
    app = create_app(build_settings(data_dir.parent))
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://smoke") as client:
        auth = await client.post(
            "/api/auth/register",
            json={"username": f"smoke-{uuid4().hex[:8]}", "password": "password123"},
        )
        check("POST /api/auth/register 返回 201", auth.status_code == 201, auth.text[:200])
        client.headers["Authorization"] = f"Bearer {auth.json()['access_token']}"
        # ---- 1. 健康检查 ----
        response = await client.get("/api/health")
        body = response.json()
        check("GET /api/health 返回 200", response.status_code == 200, str(response.status_code))
        check("健康检查报告 demo_mode", body.get("demo_mode") is True)
        check("健康检查不含密钥字段", "llm_api_key" not in str(body))
        check("响应带请求 ID", bool(response.headers.get("X-Request-ID")))

        # ---- 2. 平台规格 ----
        response = await client.get("/api/platforms")
        catalog = response.json()
        check("GET /api/platforms 返回 200", response.status_code == 200)
        check("平台清单非空", isinstance(catalog, list) and len(catalog) >= 4, f"{len(catalog)} 个")
        check(
            "平台含尺寸字段",
            all("size" in item for item in catalog),
        )

        # ---- 3. 生成方案（演示模式，不联网）----
        payload = {
            "product_name": "轻量便携咖啡杯",
            "product_info": "一款适合通勤、露营和办公室使用的保温咖啡杯，主打轻便防漏和长效保温。",
            "target_audience": "20-35 岁城市白领、咖啡爱好者",
            "brand_tone": "清爽、专业、有生活方式感",
            "platforms": ["小红书", "抖音", "电商主图"],
            "goal": "提升新品首购转化",
        }
        response = await client.post("/api/campaigns/generate", json=payload)
        check("POST /api/campaigns/generate 返回 200", response.status_code == 200, response.text[:200])
        record = response.json()

        check("返回 5 个 Agent 步骤", len(record.get("steps", [])) == 5, str(len(record.get("steps", []))))
        check(
            "步骤顺序为 策划→文案→视觉→评审→优化",
            [step["agent"] for step in record["steps"]]
            == ["strategy", "copywriter", "visual", "reviewer", "optimizer"],
        )
        check("返回 3 个平台素材", len(record.get("final_assets", {})) == 3)
        check("综合评分可用", record["score"]["overall_score"] == 84, str(record["score"]))
        check(
            "演示模式下图片状态为 demo",
            all(asset["image"]["status"] == "demo" for asset in record["final_assets"].values()),
        )
        check(
            "素材保留了 copy 别名字段",
            all("copy" in asset for asset in record["final_assets"].values()),
        )
        check(
            "平台尺寸按规格下发",
            record["final_assets"]["小红书"]["size"] == "1024x1536"
            and record["final_assets"]["电商主图"]["size"] == "1024x1024",
        )
        check(
            "标题字数上限作为数据下发",
            record["final_assets"]["电商主图"]["title_max_chars"] == 12,
        )
        check("记录已落盘", len(list(data_dir.glob("*.json"))) == 1)
        check(
            "演示模式无降级告警（标题偏长只作提示，不进 warnings）",
            record["warnings"] == [],
            str(record["warnings"]),
        )

        campaign_id = record["id"]

        # ---- 4. 历史列表 ----
        response = await client.get("/api/campaigns")
        summaries = response.json()
        check("GET /api/campaigns 返回 200", response.status_code == 200)
        check("历史列表含刚生成的记录", any(item["id"] == campaign_id for item in summaries))
        check("历史摘要带产品名", summaries[0]["product_name"] == payload["product_name"])

        # ---- 5. 单条详情 ----
        response = await client.get(f"/api/campaigns/{campaign_id}")
        check("GET /api/campaigns/{id} 返回 200", response.status_code == 200)
        check("详情 id 一致", response.json()["id"] == campaign_id)

        response = await client.get("/api/campaigns/not-a-valid-id")
        check("非法 id 返回 404", response.status_code == 404, str(response.status_code))

        # ---- 6. 平台数量上限 ----
        too_many = dict(payload, platforms=["小红书", "抖音", "电商主图", "朋友圈海报", "知乎"])
        response = await client.post("/api/campaigns/generate", json=too_many)
        check("超出平台上限返回 422", response.status_code == 422, str(response.status_code))
        check("422 提示平台数量", "平台数量最多" in response.text)

        # ---- 7. 未收录平台走兜底规格而非报错 ----
        unknown = dict(payload, platforms=["小红书", "某个没收录的平台"])
        response = await client.post("/api/campaigns/generate", json=unknown)
        check("未收录平台仍可生成", response.status_code == 200, response.text[:150])
        if response.status_code == 200:
            body = response.json()
            check(
                "未收录平台给出提示",
                any("未收录" in item for item in body["warnings"]),
                str(body["warnings"]),
            )
            check(
                "未收录平台使用通用方图",
                body["final_assets"]["某个没收录的平台"]["size"] == "1024x1024",
            )

        # ---- 8. 校验失败 ----
        response = await client.post("/api/campaigns/generate", json={"product_name": "x"})
        check("缺少必填字段返回 422", response.status_code == 422, str(response.status_code))

        # ---- 9. 静态资源挂载（路由顺序出错时这里会先炸）----
        response = await client.get("/")
        check(
            "GET / 返回前端页面",
            response.status_code == 200 and "创视 Agent" in response.text,
            str(response.status_code),
        )
        response = await client.get("/styles.css")
        check("GET /styles.css 可访问", response.status_code == 200, str(response.status_code))
        response = await client.get("/app.js")
        check("GET /app.js 可访问", response.status_code == 200, str(response.status_code))
        response = await client.get("/generated/")
        check(
            "/generated 已挂载（空目录返回 404 而非 500）",
            response.status_code < 500,
            str(response.status_code),
        )
        # API 前缀不能被静态挂载吞掉
        response = await client.get("/api/does-not-exist")
        check("未知 /api 路径返回 404 而非 HTML", response.status_code == 404, str(response.status_code))

    await app.state.container.aclose()


async def main() -> int:
    shutil.rmtree(SCRATCH_DIR, ignore_errors=True)
    SCRATCH_DIR.mkdir(parents=True, exist_ok=True)
    try:
        await run_checks(SCRATCH_DIR / "data")
    finally:
        shutil.rmtree(SCRATCH_DIR, ignore_errors=True)

    print()
    if _failures:
        print(f"结果：{_failures} 项失败")
        return 1
    print("结果：全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
