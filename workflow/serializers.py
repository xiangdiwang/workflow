from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.conf import settings
from django.utils import timezone
from django.db import transaction
import os  # ← 新增

from rest_framework import serializers

from .models import (
    Request, RequestAttachment, RequestComment, RequestAuditLog,
    Announcement, AnnouncementReceipt, Notification, Tag,
    Survey, SurveyQuestion, SurveyOption, SurveyResponse, SurveyAnswer,
)

# ★ 新增：Home（可配置首页）相关模型
from .models_home import Topic, NewsSource, NewsItem, Goal, HomeWidget

User = get_user_model()


# -------------------- Users --------------------
class UserLiteSerializer(serializers.ModelSerializer):
    """
    轻量用户信息 + avatar_url（返回绝对 URL）
    兼容多种头像存放位置：
    - User.avatar
    - User.employee_static_profile.avatar / employeestaticprofile.avatar
    - User.static_profile.avatar / staticprofile.avatar
    - User.profile.avatar
    """
    full_name = serializers.SerializerMethodField()
    avatar_url = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "username", "first_name", "last_name", "full_name", "avatar_url"]

    def get_full_name(self, obj) -> str:
        name = f"{obj.first_name or ''} {obj.last_name or ''}".strip()
        return name or obj.username

    def get_avatar_url(self, obj):
        request = self.context.get("request")
        file = None

        # 1) User.avatar
        if hasattr(obj, "avatar") and getattr(obj, "avatar"):
            file = obj.avatar
        else:
            # 2) 各种可能的 profile 关系
            for rel in (
                "employee_static_profile", "employeestaticprofile",
                "static_profile", "staticprofile", "profile",
            ):
                prof = getattr(obj, rel, None)
                if prof and hasattr(prof, "avatar") and getattr(prof, "avatar"):
                    file = prof.avatar
                    break

        if not file:
            return None

        # 物理文件不存在直接返回 None，避免前端 404
        try:
            if hasattr(file, "path") and not os.path.exists(file.path):
                return None
        except Exception:
            pass

        url = file.url if hasattr(file, "url") else str(file)
        return request.build_absolute_uri(url) if request else url


# -------------------- Requests --------------------
class RequestAuditLogSerializer(serializers.ModelSerializer):
    actor = UserLiteSerializer(read_only=True)

    class Meta:
        model = RequestAuditLog
        fields = ["id", "src", "dest", "comment", "actor", "created_at"]
        read_only_fields = fields


class RequestAttachmentSerializer(serializers.ModelSerializer):
    uploader = UserLiteSerializer(read_only=True)
    file = serializers.FileField(use_url=True)
    file_url = serializers.SerializerMethodField()  # 绝对 URL

    class Meta:
        model = RequestAttachment
        fields = ["id", "name", "file", "file_url", "uploader", "created_at"]
        read_only_fields = ["id", "uploader", "created_at"]

    def get_file_url(self, obj) -> str:
        try:
            if not obj.file:
                return ""
            request = self.context.get("request")
            url = obj.file.url  # 可能是相对 /media/xxx
            return request.build_absolute_uri(url) if request else url
        except Exception:
            return ""


class RequestCommentSerializer(serializers.ModelSerializer):
    author = UserLiteSerializer(read_only=True)

    class Meta:
        model = RequestComment
        fields = ["id", "content", "author", "created_at"]
        read_only_fields = ["id", "author", "created_at"]


class RequestSerializer(serializers.ModelSerializer):
    applicant = UserLiteSerializer(read_only=True)
    available_actions = serializers.SerializerMethodField()
    status_label = serializers.SerializerMethodField()
    is_actionable = serializers.SerializerMethodField()
    is_overdue = serializers.SerializerMethodField()

    class Meta:
        model = Request
        fields = [
            "id", "title", "applicant",
            "status", "status_label",
            "due_at",
            "category",
            "payload",
            "created_at", "updated_at",
            "must_handler", "closed_at",
            "available_actions", "is_actionable",
            "is_overdue",
        ]
        read_only_fields = [
            "id", "applicant", "status",
            "status_label", "created_at", "updated_at",
            "must_handler", "closed_at",
            "available_actions", "is_actionable",
            "is_overdue",
        ]

    def get_status_label(self, obj):
        label = getattr(obj.status, "label", None)
        return label or str(obj.status) or ""

    def _available_states(self, obj, user):
        """
        兼容不同版本 django-river 的下一状态查询。
        """
        try:
            return list(obj.river.status.get_available_states(as_user=user))
        except Exception:
            return list(obj.river.status.next_states(user=user))

    def get_available_actions(self, obj):
        request = self.context.get("request")
        if not request or not getattr(request, "user", None) or not request.user.is_authenticated:
            return {}

        user = request.user

        if getattr(obj, "must_handler_id", None) and obj.must_handler_id != user.id:
            return {}

        states = self._available_states(obj, user)
        actions = {}
        for s in states:
            actions[s.label] = {"id": s.pk, "handler": None}
        return actions

    def get_is_actionable(self, obj):
        request = self.context.get("request")
        if not request or not getattr(request, "user", None) or not request.user.is_authenticated:
            return False

        user = request.user

        if getattr(obj, "must_handler_id", None) and obj.must_handler_id != user.id:
            return False

        return bool(self._available_states(obj, user))

    def get_is_overdue(self, obj):
        try:
            return bool(obj.is_overdue)
        except Exception:
            return False


# -------------------- Announcements --------------------
class TagSerializer(serializers.ModelSerializer):
    class Meta:
        model = Tag
        fields = ["id", "name"]


class AnnouncementReceiptMiniSerializer(serializers.ModelSerializer):
    """精简版回执，嵌入在公告列表里返回给前端"""
    class Meta:
        model = AnnouncementReceipt
        fields = ("read_at", "acknowledged_at", "replied_at", "reply_text")


class AnnouncementSerializer(serializers.ModelSerializer):
    created_by = UserLiteSerializer(read_only=True)
    aud_groups = serializers.PrimaryKeyRelatedField(queryset=Group.objects.all(), many=True, required=False)
    aud_users  = serializers.PrimaryKeyRelatedField(queryset=User.objects.all(),  many=True, required=False)
    aud_tags   = serializers.PrimaryKeyRelatedField(queryset=Tag.objects.all(),   many=True, required=False)

    # ★ 新增：随公告返回当前登录用户的回执与未读状态
    my_receipt = serializers.SerializerMethodField()
    unread = serializers.SerializerMethodField()

    class Meta:
        model = Announcement
        fields = (
            "id", "title", "body", "created_by",
            "aud_groups", "aud_users", "aud_tags",
            "require_receipt", "require_reply", "pinned", "expires_at",
            "created_at", "updated_at",
            "my_receipt", "unread",
        )

    def get_fields(self):
        fields = super().get_fields()
        for k in ["id", "created_by", "created_at", "updated_at", "my_receipt", "unread"]:
            fields[k].read_only = True
        return fields

    def get_my_receipt(self, obj):
        request = self.context.get("request")
        user = getattr(request, "user", None)
        if not user or not user.is_authenticated:
            return None
        rec = AnnouncementReceipt.objects.filter(announcement=obj, user=user).first()
        if not rec:
            return None
        return AnnouncementReceiptMiniSerializer(rec).data

    def get_unread(self, obj):
        request = self.context.get("request")
        user = getattr(request, "user", None)
        if not user or not user.is_authenticated:
            return True
        rec = AnnouncementReceipt.objects.filter(
            announcement=obj, user=user
        ).only("id", "read_at").first()
        return (rec is None) or (rec.read_at is None)


class AnnouncementReceiptSerializer(serializers.ModelSerializer):
    user = UserLiteSerializer(read_only=True)
    announcement = serializers.PrimaryKeyRelatedField(read_only=True)

    class Meta:
        model = AnnouncementReceipt
        fields = ("id", "announcement", "user", "read_at", "acknowledged_at", "reply_text", "replied_at")
        read_only_fields = ("id", "announcement", "user", "read_at", "acknowledged_at", "replied_at")


class NotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Notification
        fields = ("id", "verb", "title", "payload", "read_at", "created_at")
        read_only_fields = ("id", "verb", "title", "payload", "read_at", "created_at")


# -------------------- Surveys --------------------
class SurveyOptionSerializer(serializers.ModelSerializer):
    class Meta:
        model = SurveyOption
        fields = ["id", "text", "order"]


class SurveyQuestionSerializer(serializers.ModelSerializer):
    options = SurveyOptionSerializer(many=True, read_only=True)

    class Meta:
        model = SurveyQuestion
        fields = ["id", "text", "type", "required", "order", "options"]


class SurveyListSerializer(serializers.ModelSerializer):
    is_active = serializers.BooleanField(read_only=True)

    class Meta:
        model = Survey
        fields = [
            "id", "title", "pinned",
            "start_at", "end_at", "is_active",
            "created_at", "updated_at",
        ]


class SurveyDetailSerializer(serializers.ModelSerializer):
    questions = SurveyQuestionSerializer(many=True, read_only=True)
    is_active = serializers.BooleanField(read_only=True)

    class Meta:
        model = Survey
        fields = [
            "id", "title", "description",
            "is_anonymous", "allow_multiple_submissions",
            "start_at", "end_at", "pinned",
            "questions", "is_active",
            "created_at", "updated_at",
        ]


# —— 发布端：可写入（带嵌套） —— #
class SurveyOptionWriteSerializer(serializers.ModelSerializer):
    class Meta:
        model = SurveyOption
        fields = ["text", "order"]


class SurveyQuestionWriteSerializer(serializers.ModelSerializer):
    options = SurveyOptionWriteSerializer(many=True, required=False)

    class Meta:
        model = SurveyQuestion
        fields = ["text", "type", "required", "order", "options"]


class SurveyWriteSerializer(serializers.ModelSerializer):
    questions = SurveyQuestionWriteSerializer(many=True, required=False)

    class Meta:
        model = Survey
        fields = [
            "title", "description",
            "is_anonymous", "allow_multiple_submissions",
            "start_at", "end_at", "pinned",
            "questions",
            "aud_users", "aud_groups", "aud_tags",
        ]

    def create(self, validated_data):
        questions_data = validated_data.pop("questions", [])
        user = self.context["request"].user
        validated_data["created_by"] = user
        with transaction.atomic():
            survey = Survey.objects.create(**validated_data)
            for i, qd in enumerate(questions_data):
                opts = qd.pop("options", [])
                q = SurveyQuestion.objects.create(survey=survey, **qd)
                for j, od in enumerate(opts):
                    SurveyOption.objects.create(question=q, **od)
        return survey

    def update(self, instance, validated_data):
        # 简化：仅更新 Survey 本体；题目更新可走单独接口（MVP）
        validated_data.pop("questions", None)
        return super().update(instance, validated_data)


# —— 提交端：提交答案 —— #
class SurveyAnswerIn(serializers.Serializer):
    question = serializers.IntegerField()
    option_id = serializers.IntegerField(required=False, allow_null=True)
    option_ids = serializers.ListField(
        child=serializers.IntegerField(), required=False, allow_empty=True
    )
    value_text = serializers.CharField(required=False, allow_blank=True)
    value_number = serializers.FloatField(required=False)
    value_rating = serializers.IntegerField(required=False)


class SurveySubmitSerializer(serializers.Serializer):
    answers = serializers.ListField(child=SurveyAnswerIn())

    def validate(self, attrs):
        survey: Survey = self.context["survey"]
        answers = attrs.get("answers", [])
        # 基本校验：题目与类型匹配
        qs_map = {q.id: q for q in survey.questions.all()}
        for a in answers:
            qid = a.get("question")
            q = qs_map.get(qid)
            if not q:
                raise serializers.ValidationError(f"Invalid question id: {qid}")

            if q.type == SurveyQuestion.SINGLE:
                if "option_id" not in a:
                    raise serializers.ValidationError(f"Q{qid} requires option_id.")
            elif q.type == SurveyQuestion.MULTI:
                if "option_ids" not in a:
                    raise serializers.ValidationError(f"Q{qid} requires option_ids.")
            elif q.type == SurveyQuestion.TEXT:
                if "value_text" not in a and q.required:
                    raise serializers.ValidationError(f"Q{qid} requires value_text.")
            elif q.type == SurveyQuestion.NUMBER:
                if "value_number" not in a and q.required:
                    raise serializers.ValidationError(f"Q{qid} requires value_number.")
            elif q.type == SurveyQuestion.RATING:
                vr = a.get("value_rating")
                if q.required and vr is None:
                    raise serializers.ValidationError(f"Q{qid} requires value_rating.")
                if vr is not None and not (1 <= int(vr) <= 5):
                    raise serializers.ValidationError(f"Q{qid} rating must be 1..5.")
        return attrs

    def create(self, validated_data):
        survey: Survey = self.context["survey"]
        request = self.context["request"]
        user = request.user if request.user.is_authenticated and not survey.is_anonymous else None

        # 时间窗
        now = timezone.now()
        if survey.start_at and now < survey.start_at:
            raise serializers.ValidationError("Survey not started.")
        if survey.end_at and now > survey.end_at:
            raise serializers.ValidationError("Survey has ended.")

        # 多次提交控制（仅对非匿名可控）
        if user and not survey.allow_multiple_submissions:
            exists = SurveyResponse.objects.filter(survey=survey, user=user).exists()
            if exists:
                raise serializers.ValidationError("You have already submitted this survey.")

        answers_in = validated_data["answers"]
        qs_map = {q.id: q for q in survey.questions.all()}
        opt_map = {}
        for q in qs_map.values():
            for o in q.options.all():
                opt_map[o.id] = o

        with transaction.atomic():
            resp = SurveyResponse.objects.create(survey=survey, user=user)
            for a in answers_in:
                q = qs_map[a["question"]]
                if q.type == SurveyQuestion.SINGLE:
                    oid = a["option_id"]
                    o = opt_map.get(oid)
                    if not o or o.question_id != q.id:
                        raise serializers.ValidationError(f"Invalid option {oid} for Q{q.id}")
                    SurveyAnswer.objects.create(response=resp, question=q, option=o)
                elif q.type == SurveyQuestion.MULTI:
                    for oid in a.get("option_ids", []):
                        o = opt_map.get(oid)
                        if not o or o.question_id != q.id:
                            raise serializers.ValidationError(f"Invalid option {oid} for Q{q.id}")
                        SurveyAnswer.objects.create(response=resp, question=q, option=o)
                elif q.type == SurveyQuestion.TEXT:
                    SurveyAnswer.objects.create(response=resp, question=q, value_text=a.get("value_text", ""))
                elif q.type == SurveyQuestion.NUMBER:
                    SurveyAnswer.objects.create(response=resp, question=q, value_number=a.get("value_number"))
                elif q.type == SurveyQuestion.RATING:
                    SurveyAnswer.objects.create(response=resp, question=q, value_rating=a.get("value_rating"))
        return {"response_id": resp.id}


# -------------------- Home（可配置首页） --------------------
class TopicSerializer(serializers.ModelSerializer):
    class Meta:
        model = Topic
        fields = ["id", "name", "sort"]


class NewsItemSerializer(serializers.ModelSerializer):
    topic = TopicSerializer(read_only=True)

    class Meta:
        model = NewsItem
        fields = ["id", "title", "url", "summary", "published_at", "pinned", "topic", "created_at"]


class GoalSerializer(serializers.ModelSerializer):
    class Meta:
        model = Goal
        fields = ["id", "title", "owner_name", "due", "progress", "visible_roles", "pinned", "created_at"]


class HomeWidgetSerializer(serializers.ModelSerializer):
    """
    通用明细（编辑/管理用）：完整暴露 HomeWidget 字段
    """
    class Meta:
        model = HomeWidget
        fields = [
            "id",
            "kind", "area", "sort", "enabled",
            "title", "subtitle", "icon",
            "col_span", "row_span",
            "config_json", "visible_roles",
            "data_source", "query_params",
            "created_at", "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]


class HomeWidgetTileSerializer(serializers.ModelSerializer):
    """
    面向 /api/home/tiles 的轻量版：聚合 layout 字段，config -> config_json
    data 字段通常在视图中动态填充，这里保留占位能力（可选）。
    """
    layout = serializers.SerializerMethodField()
    config = serializers.SerializerMethodField()

    class Meta:
        model = HomeWidget
        fields = [
            "id",
            "kind", "area", "sort",
            "title", "subtitle", "icon",
            "layout", "config",
            "data_source",
        ]

    def get_layout(self, obj):
        return {"col_span": obj.col_span, "row_span": obj.row_span}

    def get_config(self, obj):
        return obj.config_json or {}





