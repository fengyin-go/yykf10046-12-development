"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。"""
from __future__ import annotations

from app.routers import entity_access, resource

# 通用资源路由先注册，实体专用路径最后注册，避免 /{module}/{entry_id} 抢匹配。
ROUTERS = [resource, entity_access]
