"""活动生成与历史记录接口。"""

from __future__ import annotations

from datetime import datetime
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query, Response

from app.api.deps import ContainerDep, CurrentUserDep
from app.models.campaign import (
    CampaignRequest,
    CampaignResponse,
    CampaignSummary,
)
from app.platforms.specs import normalize_platforms
from app.pipeline.quality import check_assets

router = APIRouter(prefix="/campaigns", tags=["campaigns"])


@router.post("/generate/async", status_code=202, summary="异步生成多平台营销方案")
async def generate_campaign_async(
    payload: CampaignRequest,
    container: ContainerDep,
    user: CurrentUserDep,
) -> dict[str, str]:
    task = container.task_store.create(user.id if user else None)
    # 走受控执行器而不是裸 asyncio.create_task()：
    # 后者不保存引用（事件循环只持弱引用，任务可能执行中被 GC）、
    # 没有并发上限、异常也只会变成一条「never retrieved」日志。
    container.background.spawn(
        f"campaign:{task.id}",
        lambda: container.task_store.run(
            task.id, lambda: generate_campaign(payload, container, user)
        ),
    )
    return {"task_id": task.id, "status": task.status}


@router.get("/tasks/{task_id}", summary="查询异步生成任务")
async def get_generation_task(task_id: str, container: ContainerDep, user: CurrentUserDep) -> dict[str, object]:
    task = container.task_store.get(task_id, user.id if user else None)
    if task is None:
        raise HTTPException(status_code=404, detail=f"未找到任务 {task_id}")
    body: dict[str, object] = {
        "task_id": task.id,
        "status": task.status,
        "created_at": task.created_at,
    }
    if task.result is not None:
        body["result"] = task.result
    if task.error is not None:
        body["error"] = task.error
    return body


@router.post(
    "/generate",
    response_model=CampaignResponse,
    summary="生成多平台营销方案",
)
async def generate_campaign(
    payload: CampaignRequest,
    container: ContainerDep,
    user: CurrentUserDep,
) -> CampaignResponse:
    settings = container.settings

    # 平台名归一化放在 API 层：它是「策略」，不是数据校验。
    # 下游（Agent、Composer）因此只需处理标准展示名，不必各自做别名兼容。
    resolved = normalize_platforms(payload.platforms)
    if len(resolved) > settings.max_platforms:
        raise HTTPException(
            # 用字面量 422 而不是 status.HTTP_422_UNPROCESSABLE_ENTITY：
            # 后者在新版 Starlette 里已改名并会触发弃用警告，字面量跨版本稳定。
            status_code=422,
            detail=(
                f"平台数量最多 {settings.max_platforms} 个，"
                f"当前解析出 {len(resolved)} 个：{[item.display_name for item in resolved]}"
            ),
        )

    normalized = payload.model_copy(
        update={"platforms": [item.display_name for item in resolved]}
    )

    result = await container.orchestrator.run(normalized)

    # 未收录平台的提示放在最前，因为它影响使用者对结果的预期
    unmatched = [
        f"平台「{item.requested_name}」未收录，已按通用方形规格处理。"
        for item in resolved
        if not item.matched
    ]
    safety_warnings = check_assets(
        result.assets,
        forbidden_words=normalized.brand_profile.forbidden_words,
        include_title_warnings=False,
    )

    record = CampaignResponse(
        id=uuid4().hex,
        owner_id=user.id if user else None,
        created_at=datetime.now(),
        request=normalized,
        steps=result.steps,
        final_assets=result.assets,
        marketing_plan=result.marketing_plan,
        score=result.review,
        vision=result.vision,
        brand=result.brand,
        warnings=unmatched + safety_warnings + result.warnings,
        duration_ms=result.duration_ms,
        iteration_count=result.iteration_count,
        selected_iteration=result.selected_iteration,
        iteration_history=result.iteration_history,
    )
    container.repository.save(record)
    return record


@router.get("", response_model=list[CampaignSummary], summary="历史生成记录")
async def list_campaigns(
    container: ContainerDep,
    user: CurrentUserDep,
    limit: int = Query(default=20, ge=1, le=200, description="返回条数上限"),
) -> list[CampaignSummary]:
    effective = min(limit, container.settings.history_limit)
    return container.repository.list(limit=effective, owner_id=user.id if user else None)


@router.get("/{campaign_id}", response_model=CampaignResponse, summary="查看单次生成详情")
async def get_campaign(campaign_id: str, container: ContainerDep, user: CurrentUserDep) -> CampaignResponse:
    record = container.repository.get(campaign_id, owner_id=user.id if user else None)
    if record is None:
        raise HTTPException(
            status_code=404,
            detail=f"未找到记录 {campaign_id}",
        )
    return record


@router.post(
    "/{campaign_id}/rerun",
    response_model=CampaignResponse,
    summary="基于历史请求重新生成",
)
async def rerun_campaign(campaign_id: str, container: ContainerDep, user: CurrentUserDep) -> CampaignResponse:
    record = container.repository.get(campaign_id, owner_id=user.id if user else None)
    if record is None:
        raise HTTPException(status_code=404, detail=f"未找到记录 {campaign_id}")
    return await generate_campaign(record.request, container, user)


@router.get(
    "/{campaign_id}/export",
    response_class=Response,
    summary="导出单次生成结果为 Markdown",
)
async def export_campaign(campaign_id: str, container: ContainerDep, user: CurrentUserDep) -> Response:
    record = container.repository.get(campaign_id, owner_id=user.id if user else None)
    if record is None:
        raise HTTPException(status_code=404, detail=f"未找到记录 {campaign_id}")

    # 按 agent 名查，而不是硬编码下标：步骤顺序一旦调整，steps[1] 会静默取到
    # 别的 Agent 的输出（原来只靠 len(steps) > 1 兜底，挡不住顺序变化）
    copy_step = next((step for step in record.steps if step.agent == "copywriter"), None)
    headline = copy_step.output.get("headline", "") if copy_step else ""

    lines = [
        f"# {record.request.product_name} 营销方案",
        "",
        f"- 生成时间：{record.created_at.isoformat()}",
        f"- 综合评分：{record.score.overall_score}",
        f"- 选中版本：第 {record.selected_iteration} 版",
        "",
        "## 产品信息",
        record.request.product_info,
        "",
        "## 营销执行计划",
        f"- 方案状态：{record.marketing_plan.status}",
        f"- 定位：{record.marketing_plan.positioning}",
        f"- 营销目标：{record.marketing_plan.objective}",
        f"- 主要转化：{record.marketing_plan.primary_conversion}",
        f"- 活动周期：{record.marketing_plan.campaign_period}",
        f"- 总预算：{record.marketing_plan.budget_total}",
        "",
        "### 受众与沟通",
        *[f"- {item.name}：需求 {item.need}；信息 {item.message}；异议 {item.objection}；回应 {item.response}"
          for item in record.marketing_plan.audience_segments],
        "",
        "### 转化漏斗",
        *[f"- {item.stage}（{item.channel}）：{item.action}；内容 {item.content}；指标 {item.metric}"
          for item in record.marketing_plan.funnel],
        "",
        "### 渠道计划",
        *[f"- {item.platform}：{item.role}；内容支柱 {item.content_pillar}；形式 {item.format}；频率 {item.cadence}；CTA {item.cta}；注意 {item.publish_notes}"
          for item in record.marketing_plan.channels],
        "",
        "### 执行排期",
        *[f"- {item.period}：{item.objective}；任务：{'、'.join(item.tasks)}；交付：{'、'.join(item.deliverables)}；负责人：{item.owner}"
          for item in record.marketing_plan.schedule],
        "",
        "### 预算与衡量",
        *[f"- {item.channel}：{item.amount}；依据：{item.rationale}"
          for item in record.marketing_plan.budget_allocations],
        *[f"- KPI {item.name}：{item.definition}；目标 {item.target}；测量 {item.measurement}"
          for item in record.marketing_plan.kpis],
        "",
        "### 前提与风险",
        *[f"- 前提：{item}" for item in record.marketing_plan.assumptions],
        *[f"- 风险：{item}" for item in record.marketing_plan.risks],
        "",
        "## 核心文案",
        f"- 标题：{headline}",
        "",
        "## 平台素材",
    ]
    for platform, asset in record.final_assets.items():
        lines.extend(
            [
                f"### {platform}",
                f"- 尺寸：{asset.size}",
                f"- 标题：{asset.headline}",
                f"- 文案：{asset.copy_text}",
                f"- CTA：{asset.cta}",
                f"- 图片状态：{asset.image.status}",
                "",
            ]
        )
    if record.warnings:
        lines.extend(["## 注意事项", *[f"- {item}" for item in record.warnings], ""])

    return Response(
        content="\n".join(lines),
        media_type="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="{record.id}.md"'},
    )


__all__ = ["router"]
