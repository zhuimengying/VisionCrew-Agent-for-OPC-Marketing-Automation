"""VisionCrew-Agent：面向 OPC 的多智能体营销内容生成与自优化系统。

本包按「依赖单向」分层，任何一层都不得反向依赖上层：

    models     纯数据定义，无外部依赖
    clients    模型调用（LLM / 图像），只依赖 models 与 config
    agents     单个 Agent，依赖 clients 与 models
    pipeline   编排与素材合成，依赖 agents
    storage    结果持久化，只依赖 models
    api        HTTP 接口，依赖 pipeline 与 storage
    main       组装根（composition root），负责把上面所有部件接起来

保持这个方向，任何模块都可以被单独测试和替换。
"""
