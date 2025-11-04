# filename: workflow/services/daily_rules.py
from datetime import datetime, date as date_cls
from django.utils import timezone
from django.contrib.auth.models import Group
from typing import Literal
import pytz

from workflow.models_settings import DailySettings

Kind = Literal["plan", "report"]

def _is_admin(user) -> bool:
    # 你的项目里“管理员”的定义：支持 is_staff / is_superuser / 或者 Group("Admin")
    if getattr(user, "is_superuser", False) or getattr(user, "is_staff", False):
        return True
    try:
        return user.groups.filter(name__in=["Admin", "Admins", "Manager", "Managers"]).exists()
    except Exception:
        return False

def _aware_deadline(dt_date: date_cls, cutoff_time, tz_name: str):
    """
    将某天的截止时间(时:分)组合为带时区的 aware datetime
    """
    tz = pytz.timezone(tz_name)
    naive = datetime.combine(dt_date, cutoff_time)
    return tz.localize(naive)

def can_submit_daily(user, target_date: date_cls, kind: Kind = "report") -> tuple[bool, str]:
    """
    返回 (允许?, 原因/提示)
    规则来源：Settings → Daily
    """
    s = DailySettings.load()
    tz_name = s.timezone_name or timezone.get_current_timezone_name()
    now = timezone.now().astimezone(pytz.timezone(tz_name))
    today = now.date()

    # 管理员绕过
    if s.admin_override and _is_admin(user):
        return True, "Admin override allowed."

    # 未来日期（一般禁止）
    if target_date > today:
        return False, "Future date is not allowed."

    # 过去日期：看是否允许补交
    if target_date < today:
        if s.allow_backfill:
            return True, "Backfill allowed for past dates."
        return False, "Backfill is disabled for past dates."

    # == 今天：按对应 cutoff 判定 ==
    cutoff_time = s.plan_cutoff_time if kind == "plan" else s.report_cutoff_time
    deadline = _aware_deadline(today, cutoff_time, tz_name)
    if now > deadline:
        label = "plan" if kind == "plan" else "report"
        return False, f"{label.capitalize()} cutoff passed."

    return True, "OK"
