# -*- coding: utf-8 -*-
from rest_framework import serializers
from .models_home import Goal

# 模型真实字段集合
_MODEL_FIELD_NAMES = {f.name for f in Goal._meta.get_fields() if getattr(f, "concrete", False)}

# 常用字段（存在才加入）
_BASE_FIELDS = ["title", "description", "status", "progress", "due_date", "priority", "created_at", "updated_at"]
_SERIALIZER_FIELDS = ["id"] + [f for f in _BASE_FIELDS if f in _MODEL_FIELD_NAMES] + ["owner_name"]

# 可能作为截止日期的别名字段（模型层）
_DUE_ALIASES = [n for n in ("due_date", "due", "due_at", "deadline") if n in _MODEL_FIELD_NAMES]


class GoalSerializer(serializers.ModelSerializer):
    owner_name = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = Goal
        fields = _SERIALIZER_FIELDS
        read_only_fields = [f for f in ["created_at", "updated_at", "owner_name"] if f in _SERIALIZER_FIELDS]

    def __init__(self, *args, **kwargs):
        """
        兼容：即使模型里没有 status/progress/priority/due_date，也允许前端提交这些字段；
        - 若模型无对应字段，视为 write_only 临时字段，不入库（除了 due_date 会做别名映射）。
        """
        super().__init__(*args, **kwargs)
        extras = {
            "status": serializers.CharField(required=False, allow_null=True, write_only=True),
            "progress": serializers.IntegerField(required=False, allow_null=True, write_only=True),
            "priority": serializers.IntegerField(required=False, allow_null=True, write_only=True),
            "due_date": serializers.DateField(required=False, allow_null=True, write_only=True),
        }
        for name, field in extras.items():
            if name not in self.fields:
                self.fields[name] = field

    def get_owner_name(self, obj):
        if hasattr(obj, "owner") and getattr(obj, "owner", None):
            u = getattr(obj, "owner")
            return getattr(u, "username", None) or getattr(u, "email", None)
        if hasattr(obj, "team") and getattr(obj, "team", None):
            return getattr(obj.team, "name", None)
        return None

    # ---- 把 due_date 写到真实字段上（支持 due/due_at/deadline） ----
    def _apply_due_alias(self, attrs: dict):
        if "due_date" in attrs and _DUE_ALIASES:
            val = attrs.pop("due_date")
            target = _DUE_ALIASES[0]  # 优先第一个真实存在的字段
            attrs[target] = val

    def create(self, validated_data):
        self._apply_due_alias(validated_data)

        # 自动补 owner / team（若模型有这些字段）
        req = self.context.get("request")
        if req:
            if "owner" in _MODEL_FIELD_NAMES and not validated_data.get("owner"):
                validated_data["owner"] = req.user
            if "team" in _MODEL_FIELD_NAMES and not validated_data.get("team"):
                validated_data["team"] = getattr(req.user, "team", None)

        cleaned = {k: v for k, v in validated_data.items() if k in _MODEL_FIELD_NAMES}
        return super().create(cleaned)

    def update(self, instance, validated_data):
        self._apply_due_alias(validated_data)
        cleaned = {k: v for k, v in validated_data.items() if k in _MODEL_FIELD_NAMES}
        return super().update(instance, cleaned)

