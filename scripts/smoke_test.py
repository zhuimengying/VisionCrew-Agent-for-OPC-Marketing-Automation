"""端到端冒烟检查。不依赖 pytest，只用已安装的 httpx + fastapi。

用法（在 visioncrew/ 目录下执行）：
    python scripts/smoke_test.py

它会在临时目录里建一个演示模式的应用，把主要接口跑一遍并校验结果，
退出码 0 表示全部通过。适合在没有测试框架的环境里做快速回归。
"""

from __future__ import annotations

import asyncio
import gc
import shutil
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

#: 临时工作区。刻意不用 tempfile：部分受限环境禁止写入系统临时目录，
#: 放在项目内则任何环境都能运行，跑完即清理。
SCRATCH_DIR = PROJECT_ROOT / ".smoke"

#: 冒烟用的账号。只在临时库里存在，随 SCRATCH_DIR 一起删掉。
SMOKE_USER = {"username": "smoke", "password": "smoke-pass-123"}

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


def skip(label: str) -> None:
    print(f"[SKIP] {label}")


def build_settings(tmp: Path) -> Settings:
    # sqlite_path 必须一起指到临时目录：鉴权与异步任务都存在 SQLite 里，
    # 不给的话默认路径是项目真实的 data/visioncrew.db，冒烟会把用户写进真库。
    return Settings(
        _env_file=None,
        demo_mode=True,
        data_dir=tmp / "data",
        sqlite_path=tmp / "smoke.db",
        static_dir=PROJECT_ROOT / "static",
    )


async def run_checks(data_dir: Path) -> None:
    app = create_app(build_settings(data_dir.parent))
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://smoke") as client:
        # ---- 1. 健康检查 ----
        response = await client.get("/api/health")
        body = response.json()
        check("GET /api/health 返回 200", response.status_code == 200, str(response.status_code))
        check("健康检查报告 demo_mode", body.get("demo_mode") is True)
        check("健康检查不含密钥字段", "llm_api_key" not in str(body))
        check("响应带请求 ID", bool(response.headers.get("X-Request-ID")))
        check("健康检查报告图文评审开关", isinstance(body.get("vision"), dict))

        # ---- 2. 鉴权（业务接口需要 Bearer 令牌）----
        response = await client.get("/api/campaigns")
        check("未带令牌访问业务接口返回 401", response.status_code == 401, str(response.status_code))

        response = await client.post("/api/auth/register", json=SMOKE_USER)
        check("POST /api/auth/register 返回 201", response.status_code == 201, response.text[:150])
        token = response.json().get("access_token", "")
        check("注册即下发访问令牌", bool(token))
        client.headers["Authorization"] = f"Bearer {token}"

        response = await client.get("/api/auth/me")
        check(
            "GET /api/auth/me 返回当前用户",
            response.status_code == 200 and response.json().get("username") == SMOKE_USER["username"],
        )

        response = await client.post("/api/auth/login", json=SMOKE_USER)
        check("POST /api/auth/login 可用", response.status_code == 200, response.text[:150])

        response = await client.post(
            "/api/auth/login", json={"username": SMOKE_USER["username"], "password": "错的密码"}
        )
        check("错误密码返回 401", response.status_code == 401, str(response.status_code))

        # ---- 3. 平台规格 ----
        response = await client.get("/api/platforms")
        catalog = response.json()
        check("GET /api/platforms 返回 200", response.status_code == 200)
        check("平台清单非空", isinstance(catalog, list) and len(catalog) >= 4, f"{len(catalog)} 个")
        check(
            "平台含尺寸字段",
            all("size" in item for item in catalog),
        )

        # ---- 4. 生成方案（演示模式，不联网）----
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
        # 「图文评审已跳过」只在没装 OCR 依赖时出现，不算降级故障
        degradation = [item for item in record["warnings"] if "图文评审已跳过" not in item]
        check(
            "演示模式无降级告警（标题偏长只作提示，不进 warnings）",
            degradation == [],
            str(record["warnings"]),
        )

        # ---- 5. 图文评审（rapidocr 未安装时只校验结构）----
        vision = record.get("vision", {})
        check(
            "响应带图文评审块",
            {"platforms", "overall_score", "readability_score", "consistency_score", "ocr_available"}
            <= set(vision),
        )
        check(
            "每个平台都有图文评审报告",
            all(asset.get("vision") for asset in record["final_assets"].values()),
        )
        if vision.get("ocr_available"):
            check("OCR 后端为 rapidocr", vision.get("ocr_backend") == "rapidocr")
            check(
                "演示图里的文字被识别出来",
                all(asset["vision"]["texts"] for asset in record["final_assets"].values()),
            )
            check(
                "演示图通过可读性检查",
                all(
                    not asset["vision"]["readability"]["issues"]
                    for asset in record["final_assets"].values()
                ),
            )
            check(
                "演示图通过图文一致性检查",
                all(
                    not asset["vision"]["consistency"]["missing"]
                    for asset in record["final_assets"].values()
                ),
            )
        else:
            skip("未安装 rapidocr，跳过真实识别断言（pip install -r requirements-ocr.txt）")

        # ---- 6. 品牌一致性评分（V0.4）----
        brand = record.get("brand", {})
        check(
            "响应带品牌评分块",
            {"available", "score", "checks", "issues"} <= set(brand),
        )
        check(
            "未提供品牌档案时如实报「未评」而不是满分",
            brand.get("available") is False and brand.get("score") == 0,
        )
        check(
            "三项品牌检查都在（未声明也保留条目）",
            {item["key"] for item in brand.get("checks", [])}
            == {"forbidden_words", "preferred_words", "brand_color"},
        )

        branded_payload = dict(
            payload,
            brand_profile={
                "colors": ["#b04a1c"],
                "preferred_words": [payload["product_name"]],
            },
        )
        response = await client.post("/api/campaigns/generate", json=branded_payload)
        check("带品牌档案仍可生成", response.status_code == 200, response.text[:150])
        if response.status_code == 200:
            branded = response.json()["brand"]
            check("带品牌档案时出分", branded.get("available") is True)
            check("品牌评分满分", branded.get("score") == 100, str(branded.get("score")))
            scored = {item["key"]: item for item in branded["checks"] if item["available"]}
            check("偏好词维度满分", scored.get("preferred_words", {}).get("score") == 100)
            # 这一项是真的去读像素：演示渲染器会用声明的品牌色画 CTA 底色
            check("品牌色维度满分（读出像素）", scored.get("brand_color", {}).get("score") == 100)

        campaign_id = record["id"]

        # ---- 6. 历史列表 ----
        response = await client.get("/api/campaigns")
        summaries = response.json()
        check("GET /api/campaigns 返回 200", response.status_code == 200)
        check("历史列表含刚生成的记录", any(item["id"] == campaign_id for item in summaries))
        check("历史摘要带产品名", summaries[0]["product_name"] == payload["product_name"])

        # ---- 7. 单条详情 ----
        response = await client.get(f"/api/campaigns/{campaign_id}")
        check("GET /api/campaigns/{id} 返回 200", response.status_code == 200)
        check("详情 id 一致", response.json()["id"] == campaign_id)

        response = await client.get("/api/campaigns/not-a-valid-id")
        check("非法 id 返回 404", response.status_code == 404, str(response.status_code))

        # ---- 8. 平台数量上限 ----
        too_many = dict(payload, platforms=["小红书", "抖音", "电商主图", "朋友圈海报", "知乎"])
        response = await client.post("/api/campaigns/generate", json=too_many)
        check("超出平台上限返回 422", response.status_code == 422, str(response.status_code))
        check("422 提示平台数量", "平台数量最多" in response.text)

        # ---- 9. 未收录平台走兜底规格而非报错 ----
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

        # ---- 10. 校验失败 ----
        response = await client.post("/api/campaigns/generate", json={"product_name": "x"})
        check("缺少必填字段返回 422", response.status_code == 422, str(response.status_code))

        # ---- 11. 静态资源挂载（路由顺序出错时这里会先炸）----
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


def cleanup_scratch() -> None:
    """删除临时工作区。

    Windows 上 SQLite 的文件句柄有时要等到垃圾回收才真正释放，
    直接 rmtree 会留下 smoke.db。所以先催一次回收再删。
    删不掉也不报错——它只是一个临时目录。
    """
    gc.collect()
    shutil.rmtree(SCRATCH_DIR, ignore_errors=True)


async def main() -> int:
    cleanup_scratch()
    SCRATCH_DIR.mkdir(parents=True, exist_ok=True)
    try:
        await run_checks(SCRATCH_DIR / "data")
    finally:
        cleanup_scratch()

    print()
    if _failures:
        print(f"结果：{_failures} 项失败")
        return 1
    print("结果：全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
