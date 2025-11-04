# filename: workflow/models_org.py
from django.db import models
from django.contrib.auth import get_user_model

User = get_user_model()


class Department(models.Model):
    name = models.CharField(max_length=128, unique=True)
    # 部门编码：允许为空（null/blank），默认 None；不再使用空字符串
    code = models.CharField(
        max_length=64, unique=True, null=True, blank=True, default=None
    )
    parent = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        related_name="children",
        on_delete=models.SET_NULL,
    )
    # 可设置一个主负责人（便于前端展示）；不等同于多经理授权
    manager = models.ForeignKey(
        User,
        null=True,
        blank=True,
        related_name="primary_managed_departments",
        on_delete=models.SET_NULL,
    )

    class Meta:
        verbose_name = "Department"
        verbose_name_plural = "Departments"

    def __str__(self):
        return self.name


class DepartmentMember(models.Model):
    ROLE_EMPLOYEE = "employee"
    ROLE_MANAGER = "manager"
    ROLE_CHOICES = (
        (ROLE_EMPLOYEE, "Employee"),
        (ROLE_MANAGER, "Manager"),
    )

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="dept_memberships",
    )
    department = models.ForeignKey(
        Department,
        on_delete=models.CASCADE,
        related_name="members",
    )
    role = models.CharField(
        max_length=16,
        choices=ROLE_CHOICES,
        default=ROLE_EMPLOYEE,
    )
    # 是否为主属部门：一个用户可能有多个部门关系，但只有一个 True
    is_primary = models.BooleanField(default=False)

    class Meta:
        verbose_name = "Department Member"
        verbose_name_plural = "Department Members"
        unique_together = (("user", "department"),)

    def __str__(self):
        return f"{self.user} @ {self.department} ({self.role})"

