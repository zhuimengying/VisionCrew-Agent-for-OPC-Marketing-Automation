# V1.0 发布与演示检查清单

## 启动前

- 复制 `.env.example` 为 `.env`；演示保持 `DEMO_MODE=true`。
- 确认没有真实密钥进入 Git。
- 默认 JSON 存储可直接启动；需要 SQLite 时设置 `STORAGE_BACKEND=sqlite`。
- **图文评审（可选）**：想在演示里展示 OCR 可读性与图文一致性，
  先 `pip install -r requirements-ocr.txt`。不装也能跑通全部流程，
  只是响应里的 `vision` 会标记 `ocr="unavailable"`。

## 自动验证

```powershell
python -m pytest -p no:cacheprovider
python scripts/smoke_test.py
```

预期：全部测试通过（共 324 项），冒烟脚本显示“全部通过”。

## 演示流程

1. 打开 `http://127.0.0.1:8000/`。
2. 输入产品信息、目标人群和平台。
3. 点击“生成营销方案”，查看五个 Agent、评分和平台素材。
4. 填写品牌禁用词，确认结果出现质量提醒。
5. 点击“异步生成”，观察任务状态轮询。
6. 在历史记录中查看、重新生成或导出 Markdown。

## 发布边界

- 业务接口需要用户鉴权（`/api/auth/register`、`/api/auth/login` 换 Bearer Token），
  仅适合本地或内网演示。
- 异步任务状态使用 SQLite 持久化，任务保留时长由 `TASK_RETENTION_HOURS` 控制。
- 未配置模型密钥时自动使用演示实现，不代表真实模型质量。
- 图文评审的结论目前通过 `warnings` 透出，前端尚无专门的展示区块。
- Git 提交后再由维护者决定是否推送远程和创建版本标签。
