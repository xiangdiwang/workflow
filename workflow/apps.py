from django.apps import AppConfig
import importlib


class WorkflowConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "workflow"

    def ready(self):
        """确保信号加载：优先协作域的 signals_collab，同时兼容原有 signals。"""
        # 协作域信号（进度/会议 -> WS 广播）
        try:
            importlib.import_module("workflow.signals_collab")
        except Exception:
            # 没有协作模块时忽略
            pass
        # 兼容项目里已有的其它 signals（如果有）
        try:
            importlib.import_module("workflow.signals")
        except Exception:
            pass