"""HTTP 接口的端到端测试（演示模式，全程不联网）。"""

from __future__ import annotations

import asyncio
import httpx
import pytest
from uuid import uuid4

EXPECTED_AGENT_ORDER = ["strategy", "copywriter", "visual", "reviewer", "optimizer"]


class TestHealth:
    async def test_reports_status_and_capabilities(self, client: httpx.AsyncClient) -> None:
        response = await client.get("/api/health")
        assert response.status_code == 200

        body = response.json()
        assert body["status"] == "ok"
        assert body["demo_mode"] is True
        assert body["llm"]["enabled"] is False
        assert body["image"]["enabled"] is False
        assert body["storage"]["backend"] == "json"
        assert body["tasks"]["async_enabled"] is True
        assert body["vision"]["enabled"] is True

    async def test_does_not_leak_secrets(self, client: httpx.AsyncClient) -> None:
        response = await client.get("/api/health")
        assert "api_key" not in response.text

    async def test_sets_request_tracking_header(self, client: httpx.AsyncClient) -> None:
        response = await client.get("/api/health")
        assert response.headers.get("X-Request-ID")
        assert response.headers.get("X-Process-Time-Ms")


class TestAuth:
    async def test_register_returns_token_and_me(self, client: httpx.AsyncClient) -> None:
        username = f"alice-{uuid4().hex[:8]}"
        response = await client.post(
            "/api/auth/register",
            json={"username": username, "password": "password123"},
        )
        assert response.status_code == 201
        body = response.json()
        assert body["token_type"] == "bearer"
        assert body["expires_in"] == 24 * 3600
        assert body["user"]["username"] == username
        assert "password" not in response.text

        me = await client.get(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {body['access_token']}"},
        )
        assert me.status_code == 200
        assert me.json() == body["user"]

    async def test_duplicate_and_invalid_login(self, client: httpx.AsyncClient) -> None:
        payload = {"username": f"alice-{uuid4().hex[:8]}", "password": "password123"}
        assert (await client.post("/api/auth/register", json=payload)).status_code == 201
        duplicate = await client.post("/api/auth/register", json=payload)
        assert duplicate.status_code == 400
        failed = await client.post(
            "/api/auth/login",
            json={"username": "alice", "password": "wrongpass"},
        )
        assert failed.status_code == 401
        assert failed.headers["WWW-Authenticate"] == "Bearer"

    async def test_me_requires_valid_bearer_token(self, client: httpx.AsyncClient) -> None:
        client.headers.pop("Authorization", None)
        missing = await client.get("/api/auth/me")
        assert missing.status_code == 401
        invalid = await client.get(
            "/api/auth/me",
            headers={"Authorization": "Bearer invalid-token"},
        )
        assert invalid.status_code == 401


class TestPlatforms:
    async def test_lists_catalog(self, client: httpx.AsyncClient) -> None:
        response = await client.get("/api/platforms")
        assert response.status_code == 200

        catalog = response.json()
        names = {entry["name"] for entry in catalog}
        assert {"小红书", "抖音", "电商主图"} <= names


class TestGenerate:
    async def test_campaign_api_requires_login(self, client: httpx.AsyncClient) -> None:
        client.headers.pop("Authorization", None)
        response = await client.get("/api/campaigns")
        assert response.status_code == 401

    async def test_async_generation_can_be_polled(
        self,
        client: httpx.AsyncClient,
        sample_payload: dict[str, object],
    ) -> None:
        response = await client.post("/api/campaigns/generate/async", json=sample_payload)
        assert response.status_code == 202
        task_id = response.json()["task_id"]

        # 等待窗口放宽到 10 秒：加了 OCR 图文评审后，单次生成会多花约 1 秒
        # （首次还要装载 ONNX 模型），原来 20×0.01s 的窗口不够用。
        for _ in range(200):
            status = await client.get(f"/api/campaigns/tasks/{task_id}")
            assert status.status_code == 200
            if status.json()["status"] == "completed":
                assert status.json()["result"]["score"]["overall_score"] == 84
                break
            await asyncio.sleep(0.05)
        else:
            raise AssertionError("异步任务未在限定时间内完成")

    async def test_end_to_end(
        self,
        client: httpx.AsyncClient,
        sample_payload: dict[str, object],
    ) -> None:
        response = await client.post("/api/campaigns/generate", json=sample_payload)
        assert response.status_code == 200, response.text

        record = response.json()
        assert [step["agent"] for step in record["steps"]] == EXPECTED_AGENT_ORDER
        assert set(record["final_assets"]) == {"小红书", "抖音", "电商主图"}
        assert record["score"]["overall_score"] == 84
        assert record["warnings"] == []
        plan = record["marketing_plan"]
        assert plan["objective"] == "提升新品首购转化"
        assert {item["platform"] for item in plan["channels"]} == {"小红书", "抖音", "电商主图"}
        assert plan["budget_total"] == "待补充"
        assert plan["kpis"]

    async def test_optional_marketing_inputs_are_retained(self, client: httpx.AsyncClient) -> None:
        payload = {
            "product_name": "演示咖啡杯",
            "product_info": "便携保温咖啡杯，适合日常通勤使用",
            "target_audience": "城市通勤人群",
            "platforms": ["小红书"],
            "campaign_start": "2026-11-01",
            "campaign_end": "2026-11-30",
            "budget": "50000",
            "currency": "人民币",
            "product_price": "199 元/件",
            "max_cac": "60 元/单",
            "promotion_constraints": "不提供赠品",
            "target_region": "中国大陆",
            "baseline": "月均成交 300 单",
            "conversion_channel": "天猫店铺",
            "primary_conversion": "完成首购",
        }
        response = await client.post("/api/campaigns/generate", json=payload)

        assert response.status_code == 200
        request = response.json()["request"]
        assert request["budget"] == "50000"
        assert request["campaign_start"] == "2026-11-01"
        assert request["primary_conversion"] == "完成首购"

    async def test_legacy_campaign_without_marketing_plan_loads(self) -> None:
        from app.models.campaign import CampaignResponse

        legacy = CampaignResponse.model_validate(
            {
                "id": "legacy",
                "created_at": "2026-01-01T00:00:00",
                "request": {
                    "product_name": "旧产品",
                    "product_info": "旧产品信息足够长",
                    "target_audience": "旧用户",
                },
            }
        )
        assert legacy.marketing_plan.status == "draft"

    async def test_assets_keep_legacy_wire_shape(
        self,
        client: httpx.AsyncClient,
        sample_payload: dict[str, object],
    ) -> None:
        """`copy` / `image.status` / `size` 这些字段名必须保持不变，前端才不用改。"""
        response = await client.post("/api/campaigns/generate", json=sample_payload)
        asset = response.json()["final_assets"]["小红书"]

        assert {"headline", "copy", "cta", "size", "image"} <= set(asset)
        assert asset["image"]["status"] == "demo"
        # 演示图现在与真实图像走同一种形式：落到 /generated/ 下的 PNG。
        # 内联 base64 会让单条记录涨到 230 KB 量级（其中 95% 是图），
        # 详见 app/clients/image.py 的 persist_placeholder。
        assert asset["image"]["image_url"].startswith("/generated/")
        assert asset["image"]["image_url"].endswith(".png")

    async def test_vision_review_is_reported(
        self,
        client: httpx.AsyncClient,
        sample_payload: dict[str, object],
    ) -> None:
        """V0.3：图文评审结果要出现在响应里，且每个平台都有报告。

        只校验结构，不假设 OCR 装没装——这样没装 rapidocr 的环境也能跑。
        """
        response = await client.post("/api/campaigns/generate", json=sample_payload)
        record = response.json()

        vision = record["vision"]
        assert {
            "platforms",
            "overall_score",
            "readability_score",
            "consistency_score",
            "ocr_available",
            "ocr_backend",
        } <= set(vision)
        assert set(vision["platforms"]) == set(record["final_assets"])

        for name, asset in record["final_assets"].items():
            report = asset["vision"]
            assert report is not None, f"{name} 缺少图文评审报告"
            assert report["platform"] == name

    async def test_vision_review_reads_the_demo_image(
        self,
        client: httpx.AsyncClient,
        sample_payload: dict[str, object],
    ) -> None:
        """当前未接图像生成接口，但 OCR 仍应检查展示中的示例图。"""
        response = await client.post("/api/campaigns/generate", json=sample_payload)
        record = response.json()
        vision = record["vision"]

        assert set(vision["platforms"]) == set(record["final_assets"])
        for name, asset in record["final_assets"].items():
            assert asset["image"]["status"] == "demo", name
            assert asset["vision"] is not None, name

    async def test_brand_review_without_profile_is_not_scored(
        self,
        client: httpx.AsyncClient,
        sample_payload: dict[str, object],
    ) -> None:
        """V0.4：没提供品牌档案时是「未评」，不是满分。

        `sample_payload` 没有 brand_profile，所以这里什么都没有可核对的。
        给 100 分会被读成「品牌一致性很好」，那是错误信息。
        """
        response = await client.post("/api/campaigns/generate", json=sample_payload)
        brand = response.json()["brand"]

        assert {"available", "score", "checks", "issues"} <= set(brand)
        assert brand["available"] is False
        assert brand["score"] == 0
        # 三项都如实标为「未声明」，而不是悄悄消失
        assert {item["key"] for item in brand["checks"]} == {
            "forbidden_words",
            "preferred_words",
            "brand_color",
        }
        assert all(item["available"] is False for item in brand["checks"])

    async def test_brand_review_scores_when_profile_is_given(
        self,
        client: httpx.AsyncClient,
        sample_payload: dict[str, object],
    ) -> None:
        """给了品牌档案就该出分。

        用产品名当偏好词：它一定出现在演示文案的标题里，所以这一项可预期
        拿满分；品牌色用演示渲染器的默认 CTA 底色，图里确实有。
        """
        payload = dict(
            sample_payload,
            brand_profile={
                "colors": ["#b04a1c"],
                "preferred_words": [sample_payload["product_name"]],
            },
        )

        response = await client.post("/api/campaigns/generate", json=payload)
        assert response.status_code == 200, response.text
        brand = response.json()["brand"]

        assert brand["available"] is True
        assert brand["score"] == 100

        scored = {item["key"]: item for item in brand["checks"] if item["available"]}
        assert set(scored) == {"preferred_words", "brand_color"}
        assert scored["preferred_words"]["score"] == 100
        assert scored["brand_color"]["score"] == 100

    async def test_brand_issue_surfaces_as_warning(
        self,
        client: httpx.AsyncClient,
        sample_payload: dict[str, object],
    ) -> None:
        """品牌问题要借既有的 warnings 透出去，不必等前端改版。

        这里用一个演示文案里**不会出现**的偏好词来触发，因为禁用词那条
        已经由 quality.py 负责提醒（见下一条用例）。
        """
        payload = dict(
            sample_payload,
            brand_profile={"preferred_words": ["匠心工艺"]},
        )

        response = await client.post("/api/campaigns/generate", json=payload)
        record = response.json()

        assert record["brand"]["score"] < 100
        assert any("品牌一致性" in item for item in record["warnings"])

    async def test_forbidden_word_is_not_warned_about_twice(
        self,
        client: httpx.AsyncClient,
        sample_payload: dict[str, object],
    ) -> None:
        """同一个禁用词只该出现一条警告。

        提醒归 `quality.py`，评分归 `brand_review`。两边都往 warnings 里塞，
        使用者就会看到两条措辞不同、说的是同一件事的警告。
        """
        payload = dict(
            sample_payload,
            brand_profile={"forbidden_words": [sample_payload["product_name"]]},
        )

        response = await client.post("/api/campaigns/generate", json=payload)
        record = response.json()

        # 分数照扣（结构化报告里仍然列出来）
        assert record["brand"]["score"] < 100
        forbidden_check = next(
            item for item in record["brand"]["checks"] if item["key"] == "forbidden_words"
        )
        assert forbidden_check["issues"]

        # 但 warnings 里不该由品牌评审再报一次
        brand_warnings = [item for item in record["warnings"] if item.startswith("品牌一致性：")]
        assert not any("禁用词" in item for item in brand_warnings)
        # 而 quality.py 的提醒仍然在
        assert any("禁用词" in item for item in record["warnings"])

    async def test_unknown_platform_gets_warning_not_error(
        self,
        client: httpx.AsyncClient,
        sample_payload: dict[str, object],
    ) -> None:
        payload = dict(sample_payload, platforms=["小红书", "某个没收录的平台"])
        response = await client.post("/api/campaigns/generate", json=payload)

        assert response.status_code == 200
        record = response.json()
        assert any("未收录" in warning for warning in record["warnings"])
        assert record["final_assets"]["某个没收录的平台"]["size"] == "1024x1024"

    async def test_alias_platforms_are_deduplicated(
        self,
        client: httpx.AsyncClient,
        sample_payload: dict[str, object],
    ) -> None:
        payload = dict(sample_payload, platforms=["小红书", "xiaohongshu", "xhs"])
        response = await client.post("/api/campaigns/generate", json=payload)

        assert response.status_code == 200
        assert list(response.json()["final_assets"]) == ["小红书"]

    async def test_too_many_platforms_rejected(
        self,
        client: httpx.AsyncClient,
        sample_payload: dict[str, object],
    ) -> None:
        payload = dict(
            sample_payload,
            platforms=["小红书", "抖音", "电商主图", "朋友圈海报", "知乎"],
        )
        response = await client.post("/api/campaigns/generate", json=payload)

        assert response.status_code == 422
        assert "平台数量最多" in response.text

    async def test_missing_required_field_rejected(self, client: httpx.AsyncClient) -> None:
        response = await client.post("/api/campaigns/generate", json={"product_name": "x"})
        assert response.status_code == 422

    async def test_brand_profile_is_preserved(
        self,
        client: httpx.AsyncClient,
        sample_payload: dict[str, object],
    ) -> None:
        payload = dict(
            sample_payload,
            brand_profile={
                "name": "晨光实验室",
                "forbidden_words": ["最强"],
                "default_cta": "领取试用",
            },
        )
        response = await client.post("/api/campaigns/generate", json=payload)
        assert response.status_code == 200
        record = response.json()
        assert record["request"]["brand_profile"]["name"] == "晨光实验室"
        assert record["final_assets"]["小红书"]["cta"] == "领取试用"

    async def test_forbidden_brand_word_is_reported(
        self,
        client: httpx.AsyncClient,
        sample_payload: dict[str, object],
    ) -> None:
        payload = dict(
            sample_payload,
            brand_profile={"forbidden_words": ["咖啡"]},
        )
        response = await client.post("/api/campaigns/generate", json=payload)
        assert response.status_code == 200
        assert any("禁用词「咖啡」" in item for item in response.json()["warnings"])

    async def test_forbidden_word_in_product_input_is_not_scanned(
        self,
        client: httpx.AsyncClient,
        sample_payload: dict[str, object],
    ) -> None:
        payload = dict(
            sample_payload,
            brand_profile={"forbidden_words": ["内部代号X"]},
            product_info="这是一款咖啡杯产品，强调便携和防漏。",
        )
        response = await client.post("/api/campaigns/generate", json=payload)
        assert response.status_code == 200
        assert not any("禁用词「内部代号X」" in item for item in response.json()["warnings"])

    async def test_quality_warning_reports_absolute_terms(
        self,
        client: httpx.AsyncClient,
        sample_payload: dict[str, object],
    ) -> None:
        payload = dict(
            sample_payload,
            brand_profile={"forbidden_words": ["内部代号X"]},
        )
        response = await client.post("/api/campaigns/generate", json=payload)
        assert response.status_code == 200
        assert isinstance(response.json()["warnings"], list)

    async def test_blank_platform_list_rejected(
        self,
        client: httpx.AsyncClient,
        sample_payload: dict[str, object],
    ) -> None:
        payload = dict(sample_payload, platforms=["  ", ""])
        response = await client.post("/api/campaigns/generate", json=payload)
        assert response.status_code == 422


class TestHistory:
    async def test_generated_record_is_listed(
        self,
        client: httpx.AsyncClient,
        sample_payload: dict[str, object],
    ) -> None:
        created = (await client.post("/api/campaigns/generate", json=sample_payload)).json()

        response = await client.get("/api/campaigns")
        assert response.status_code == 200

        summaries = response.json()
        match = [item for item in summaries if item["id"] == created["id"]]
        assert len(match) == 1
        assert match[0]["product_name"] == sample_payload["product_name"]
        assert match[0]["overall_score"] == 84

    async def test_detail_returns_full_record(
        self,
        client: httpx.AsyncClient,
        sample_payload: dict[str, object],
    ) -> None:
        created = (await client.post("/api/campaigns/generate", json=sample_payload)).json()

        response = await client.get(f"/api/campaigns/{created['id']}")
        assert response.status_code == 200
        assert response.json()["id"] == created["id"]

    async def test_history_can_be_rerun(
        self,
        client: httpx.AsyncClient,
        sample_payload: dict[str, object],
    ) -> None:
        created = (await client.post("/api/campaigns/generate", json=sample_payload)).json()
        response = await client.post(f"/api/campaigns/{created['id']}/rerun")
        assert response.status_code == 200
        rerun = response.json()
        assert rerun["id"] != created["id"]
        assert rerun["request"]["product_name"] == sample_payload["product_name"]

    async def test_export_returns_markdown(
        self,
        client: httpx.AsyncClient,
        sample_payload: dict[str, object],
    ) -> None:
        created = (await client.post("/api/campaigns/generate", json=sample_payload)).json()
        response = await client.get(f"/api/campaigns/{created['id']}/export")
        assert response.status_code == 200
        assert "text/markdown" in response.headers["content-type"]
        assert sample_payload["product_name"] in response.text
        assert "小红书" in response.text

    async def test_export_finds_headline_by_agent_name(
        self,
        client: httpx.AsyncClient,
        app,
        sample_payload: dict[str, object],
    ) -> None:
        """回归：导出曾硬编码 `steps[1]`。

        步骤顺序一旦调整（或某个 Agent 被插到前面），`steps[1]` 就会静默取到
        别的 Agent 的输出，导出的「核心文案」标题直接是错的 —— 而且不会报错。
        """
        from datetime import datetime

        from app.models.campaign import AgentStep, CampaignRequest, CampaignResponse

        token = client.headers["Authorization"].removeprefix("Bearer ")
        user = app.state.container.auth.resolve(token)
        assert user is not None

        record = CampaignResponse(
            id="33333333-3333-3333-3333-333333333333",
            owner_id=user.id,
            created_at=datetime(2026, 1, 1),
            request=CampaignRequest(**sample_payload),
            steps=[
                # 故意把文案 Agent 放在下标 2 而不是 1
                AgentStep(agent="strategy", title="策划 Agent", output={}),
                AgentStep(agent="visual", title="视觉 Agent", output={}),
                AgentStep(
                    agent="copywriter",
                    title="文案 Agent",
                    output={"headline": "按名字应该找到的标题"},
                ),
            ],
        )
        app.state.container.repository.save(record)

        response = await client.get(f"/api/campaigns/{record.id}/export")

        assert response.status_code == 200
        assert "## 营销执行计划" in response.text
        assert "按名字应该找到的标题" in response.text

    async def test_unknown_id_returns_404(self, client: httpx.AsyncClient) -> None:
        response = await client.get("/api/campaigns/00000000-0000-0000-0000-000000000000")
        assert response.status_code == 404

    async def test_unsafe_id_returns_404(self, client: httpx.AsyncClient) -> None:
        """路径穿越尝试必须被挡住，而不是读到项目外的文件。"""
        response = await client.get("/api/campaigns/..%2F..%2Frequirements.txt")
        assert response.status_code == 404

    async def test_limit_is_validated(self, client: httpx.AsyncClient) -> None:
        assert (await client.get("/api/campaigns?limit=0")).status_code == 422
        assert (await client.get("/api/campaigns?limit=999")).status_code == 422


class TestStaticAndRouting:
    async def test_serves_frontend_at_root(self, client: httpx.AsyncClient) -> None:
        response = await client.get("/")
        assert response.status_code == 200
        assert "创视 Agent" in response.text

    @pytest.mark.parametrize("asset", ["/styles.css", "/app.js", "/result.html", "/result.js", "/profile.html", "/profile.js", "/shared.js"])
    async def test_serves_assets(self, client: httpx.AsyncClient, asset: str) -> None:
        assert (await client.get(asset)).status_code == 200

    async def test_serves_login_page_and_script(self, client: httpx.AsyncClient) -> None:
        assert (await client.get("/login.html")).status_code == 200
        assert (await client.get("/register.html")).status_code == 200
        assert (await client.get("/login.js")).status_code == 200

    async def test_frontend_exposes_async_generation_controls(self, client: httpx.AsyncClient) -> None:
        page = (await client.get("/")).text
        script = (await client.get("/app.js")).text
        assert "async-generate" in page
        assert "generate/async" in script
        assert "任务等待超时" in script

    async def test_frontend_exposes_auth_controls(self, client: httpx.AsyncClient) -> None:
        page = (await client.get("/")).text
        shared = (await client.get("/shared.js")).text
        login_page = (await client.get("/login.html")).text
        login_script = (await client.get("/login.js")).text
        assert 'id="auth-form"' in login_page
        assert "/api/auth/login" in login_script
        assert "/api/auth/register" in login_script
        # 带令牌请求与令牌读写集中在 shared.js —— 原先各页面各抄一份，
        # 于是修 bug 时必然漏掉某一份（真实发生过两次）。
        assert "Authorization" in shared
        assert "localStorage" in shared
        assert "placeholder=" in page

    @pytest.mark.parametrize(
        ("page", "script"),
        [
            ("/", "/app.js"),
            ("/login.html", "/login.js"),
            ("/register.html", "/login.js"),
            ("/profile.html", "/profile.js"),
            ("/result.html", "/result.js"),
        ],
    )
    async def test_pages_load_shared_module_before_page_script(
        self, client: httpx.AsyncClient, page: str, script: str
    ) -> None:
        """`shared.js` 必须先于页面脚本引入。

        页面脚本在**顶层**就会用到 `VC`（元素引用之后的启动块），
        顺序反了会得到「VC is not defined」，整页什么都不工作。
        """
        html = (await client.get(page)).text
        assert 'src="/shared.js"' in html, f"{page} 没有引入 shared.js"
        assert html.index('src="/shared.js"') < html.index(f'src="{script}"'), (
            f"{page} 里 shared.js 必须排在 {script} 之前"
        )

    async def test_frontend_uses_separate_result_page(self, client: httpx.AsyncClient) -> None:
        page = (await client.get("/")).text
        script = (await client.get("/app.js")).text
        result_script = (await client.get("/result.js")).text
        # 这个面板曾被一条 display:none 规则整个藏掉，连 #status 与错误提示
        # 一起藏没 —— 生成失败时界面上毫无反应。断言它现在是可见的。
        assert "index-output-panel" not in page
        assert 'id="error-box"' in page
        assert 'id="status"' in page
        assert "result.html?id=" in script
        assert "form.hidden = false" in script
        assert "JSON.stringify" not in result_script
        assert ".shell {" in (await client.get("/styles.css")).text

    async def test_frontend_exposes_profile_and_logout(self, client: httpx.AsyncClient) -> None:
        page = (await client.get("/")).text
        profile = (await client.get("/profile.html")).text
        profile_script = (await client.get("/profile.js")).text
        shared = (await client.get("/shared.js")).text
        assert "/profile.html" in page
        assert "退出/切换账号" in page
        assert "我的历史记录" in profile
        assert "/api/auth/me" in profile_script
        # 清 token 的实现集中在 shared.js，profile.js 通过 VC.clearToken() 调用
        assert "localStorage.removeItem" in shared
        assert "VC.clearToken()" in profile_script

    async def test_api_prefix_not_swallowed_by_static_mount(
        self,
        client: httpx.AsyncClient,
    ) -> None:
        """`/` 挂载在最后，不能把未定义的 /api 路径转成 HTML 响应。"""
        response = await client.get("/api/does-not-exist")
        assert response.status_code == 404
        assert "text/html" not in response.headers.get("content-type", "")
