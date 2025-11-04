from django.core.management.base import BaseCommand
from django.db import connection

SQL = r"""
DROP VIEW IF EXISTS vw_employee_features;

CREATE VIEW vw_employee_features AS
WITH base AS (
  SELECT
    u.id AS user_id,
    u.username AS username,
    ep.gender AS gender,
    ep.marital_status AS marital_status,
    COALESCE(ep.has_children, 0) AS has_children,
    ep.job_category AS job_category,
    ep.job_level AS job_level,
    d.name AS department,
    ep.hire_date AS hire_date,
    CASE
      WHEN ep.hire_date IS NOT NULL
      THEN (julianday('now') - julianday(ep.hire_date)) / 365.0
      ELSE 0.0
    END AS tenure_years
  FROM auth_user u
  LEFT JOIN workflow_employeeprofile ep ON ep.user_id = u.id
  LEFT JOIN workflow_department d ON d.id = ep.department_id
  WHERE u.is_active = 1
)
SELECT
  b.user_id,
  b.username,
  b.gender,
  b.marital_status,
  b.has_children,
  b.job_category,
  b.job_level,
  b.department,
  COALESCE(b.tenure_years, 0.0) AS tenure_years,
  /* 先全部置 0，后续再升级口径 */
  0.0 AS kpi_recent,
  0.0 AS task_done_rate_30d,
  0.0 AS resp_speed_30d_inv,
  0.0 AS daily_submit_rate_30d,
  0.0 AS training_hours_180d
FROM base b;
"""

class Command(BaseCommand):
    help = "Create a minimal vw_employee_features view (SQLite) without dependencies on task/performance/training tables."

    def handle(self, *args, **kwargs):
        with connection.cursor() as cur:
            cur.executescript(SQL)
        self.stdout.write(self.style.SUCCESS("vw_employee_features (minimal) created"))
