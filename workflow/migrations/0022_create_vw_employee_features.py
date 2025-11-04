from django.db import migrations

# SQLite 版视图：使用 julianday()/date() 函数，避免 INTERVAL/EXTRACT
CREATE_VIEW_SQL = r"""
CREATE VIEW IF NOT EXISTS vw_employee_features AS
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
    -- tenure_years: (今天 - 入职日) / 365
    CASE
      WHEN ep.hire_date IS NOT NULL
      THEN (julianday('now') - julianday(ep.hire_date)) / 365.0
      ELSE 0.0
    END AS tenure_years
  FROM auth_user u
  LEFT JOIN workflow_employeeprofile ep ON ep.user_id = u.id
  LEFT JOIN workflow_department d ON d.id = ep.department_id
  WHERE u.is_active = 1
),
kpi_recent AS (
  -- 近 180 天 KPI 平均（按你的 created_at 列名/类型调整）
  SELECT
    pr.profile_id AS profile_id,
    AVG(pr.kpi_score) AS kpi_recent_raw
  FROM workflow_performancereview pr
  WHERE pr.created_at >= datetime('now', '-180 day')
  GROUP BY pr.profile_id
),
task_30d AS (
  -- 近 30 天 任务分配/完成（按你的列名 status='done' 调整）
  SELECT
    r.assignee_id AS user_id,
    SUM(CASE WHEN r.created_at >= datetime('now','-30 day') THEN 1 ELSE 0 END) AS assigned_30d,
    SUM(CASE WHEN r.status = 'done' AND r.updated_at >= datetime('now','-30 day') THEN 1 ELSE 0 END) AS done_30d
  FROM workflow_request r
  GROUP BY r.assignee_id
),
resp_30d AS (
  -- 平均响应秒（如无 first_response_at 可留空）
  SELECT
    r.assignee_id AS user_id,
    AVG(
      -- (first_response_at - created_at) 的秒数
      (julianday(r.first_response_at) - julianday(r.created_at)) * 86400.0
    ) AS avg_resp_seconds_30d
  FROM workflow_request r
  WHERE r.created_at >= datetime('now','-30 day')
    AND r.first_response_at IS NOT NULL
  GROUP BY r.assignee_id
),
daily_30d AS (
  SELECT
    d.user_id AS user_id,
    SUM(CASE WHEN d.date >= date('now','-30 day') AND d.kind = 'report' THEN 1 ELSE 0 END) AS daily_cnt_30d
  FROM workflow_daily d
  GROUP BY d.user_id
),
training_180d AS (
  SELECT
    tr.profile_id AS profile_id,
    SUM(COALESCE(tr.hours, 0)) AS training_hours_180d
  FROM workflow_trainingrecord tr
  WHERE tr.finished_at >= date('now','-180 day')
  GROUP BY tr.profile_id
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

  COALESCE(kr.kpi_recent_raw, 0.0) AS kpi_recent,

  CASE
    WHEN t.assigned_30d IS NOT NULL AND t.assigned_30d > 0
    THEN CAST(t.done_30d AS REAL) / CAST(t.assigned_30d AS REAL)
    ELSE 0.0
  END AS task_done_rate_30d,

  CASE
    WHEN r.avg_resp_seconds_30d IS NULL OR r.avg_resp_seconds_30d <= 0
    THEN 0.0
    ELSE 1.0 / r.avg_resp_seconds_30d
  END AS resp_speed_30d_inv,

  -- 22 工作日近似，可根据你们考勤换成真实工作日口径
  MIN(1.0, COALESCE(d.daily_cnt_30d, 0) / 22.0) AS daily_submit_rate_30d,

  COALESCE(tr.training_hours_180d, 0.0) AS training_hours_180d

FROM base b
LEFT JOIN kpi_recent kr
  ON kr.profile_id = (SELECT id FROM workflow_employeeprofile WHERE user_id = b.user_id LIMIT 1)
LEFT JOIN task_30d t ON t.user_id = b.user_id
LEFT JOIN resp_30d r ON r.user_id = b.user_id
LEFT JOIN daily_30d d ON d.user_id = b.user_id
LEFT JOIN training_180d tr
  ON tr.profile_id = (SELECT id FROM workflow_employeeprofile WHERE user_id = b.user_id LIMIT 1);
"""

DROP_VIEW_SQL = "DROP VIEW IF EXISTS vw_employee_features;"

class Migration(migrations.Migration):

        dependencies = [
        ("workflow", "0021_auto_20250903_1539"),  # ✅ 改成它
    ]


        operations = [
        migrations.RunSQL(sql=CREATE_VIEW_SQL, reverse_sql=DROP_VIEW_SQL),
    ]

