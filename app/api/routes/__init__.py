"""路由模块：按资源拆分，每个文件只关心自己的资源。"""

from app.api.routes import campaigns, health, platforms

__all__ = ["campaigns", "health", "platforms"]
