param(
  [int]$N = 30,
  [string]$Domain = "example.com",
  [string]$Window = "30d",
  [int]$Seed = 20250905
)

# 1) 写入临时 Python 脚本到项目的 tmp 目录（该目录通常被挂载进容器 /app/tmp）
$tmpDir = "tmp"
if (-not (Test-Path $tmpDir)) { New-Item -ItemType Directory -Path $tmpDir | Out-Null }
$pyFile = Join-Path $tmpDir "seed_employees.py"

@'
# -*- coding: utf-8 -*-
import os, random
from datetime import date, timedelta

# ===== 如果你的 settings 模块名不同，请改这里 =====
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "govflow.settings")
# ===============================================

import django
django.setup()

from django.apps import apps
from django.contrib.auth import get_user_model

# -------- 参数从环境变量注入，便于脚本复用 --------
N       = int(os.environ.get("SEED_N", "30"))
DOMAIN  = os.environ.get("SEED_DOMAIN", "example.com")
WINDOW  = os.environ.get("SEED_WINDOW", "30d")
SEED    = int(os.environ.get("SEED_SEED", "20250905"))
TODAY   = date.today()
random.seed(SEED)

# -------- 获取模型（不依赖 import 路径）--------
User   = get_user_model()
Static = apps.get_model("workflow", "EmployeeStaticProfile")
Dyn    = apps.get_model("workflow", "EmployeeDynamicSnapshot")

# -------- 取值池（静态）--------
genders          = ["Male","Female","Other"]
marital_choices  = ["Single","Married","Divorced"]
languages        = ["CN","EN","JP","Other"]
races            = ["Asian","White","Black","Other"]
ethnicities      = ["Han","Hui","Zang","Other"]
nationalities    = ["Local","Foreign"]
citizenship      = ["Citizen","PR","WorkPermit"]
residency        = ["LongTerm","ShortTerm"]
regions          = ["LocalCity","North","South","East","West"]
hukou_types      = ["Urban","Rural"]
urban_rural_opt  = ["Urban","Rural"]
relocation_opt   = ["None","Open","Willing"]
edu_levels       = ["Bachelor","Master","PhD"]
study_modes      = ["FullTime","PartTime"]
school_country   = ["CN","NonCN","NA"]
cn_tiers         = ["985","211","Other","NA"]
usnews_buckets   = ["Top50","51-100","101-200","201-500","NA"]
departments      = ["Engineering","HR","Sales","Ops","Finance","Marketing","Support"]
job_levels       = ["IC","SeniorIC","Lead","Manager"]
mental_states    = ["ok","notice","attention"]

# 教育派生映射
base_map      = {"Bachelor":1.0,"Master":1.2,"PhD":1.4}
bucket_factor = {"Top50":1.3,"51-100":1.2,"101-200":1.1,"201-500":1.05,"NA":1.0}

def r(a,b, nd=1): return round(random.uniform(a,b), nd)

USERNAME_FMT = "emp{0:03d}"

for i in range(1, N+1):
    uname = USERNAME_FMT.format(i)
    email = f"{uname}@{DOMAIN}"

    # ----- 用户 -----
    u, u_created = User.objects.get_or_create(username=uname, defaults={"email": email})
    if u_created:
        u.set_password("Apply1234!")
        u.first_name = f"Emp{i}"
        u.last_name  = "Auto"
        u.is_active  = True
        u.save()

    # ===== 静态画像（覆盖所有字段，auto 除外） =====
    p, p_created = Static.objects.get_or_create(user=u)

    # 基本属性
    p.gender = genders[i % len(genders)]
    p.marital_status = marital_choices[i % len(marital_choices)]
    p.parental_status = 1 if i % 2 else 0
    p.num_dependents  = i % 4
    p.caregiver_status = 1 if i % 5 == 0 else 0

    p.native_language   = languages[i % len(languages)]
    p.race              = races[i % len(races)]
    p.ethnicity         = ethnicities[i % len(ethnicities)]
    p.nationality       = nationalities[0 if i % 3 else 1]
    p.citizenship_status= citizenship[i % len(citizenship)]
    p.residency_status  = residency[i % len(residency)]

    # 地域/户籍
    p.region               = regions[i % len(regions)]
    p.hukou_type           = hukou_types[0 if i % 3 else 1]
    p.urban_rural          = urban_rural_opt[i % len(urban_rural_opt)]
    p.is_local             = (i % 3 != 0)
    p.distance_to_office_km= r(2, 35, 1)
    p.relocation_status    = relocation_opt[i % len(relocation_opt)]

    # 教育背景
    p.education_level = edu_levels[i % len(edu_levels)]
    p.study_mode      = study_modes[(i+1) % len(study_modes)]
    p.school_country  = school_country[(i+1) % len(school_country)]
    p.cn_tier         = cn_tiers[i % len(cn_tiers)]
    # USNews 排名与分桶
    if p.school_country == "CN" and p.cn_tier in ("985","211"):
        p.usnews_rank   = random.randint(1, 200)
        p.usnews_bucket = "Top50" if p.usnews_rank<=50 else ("51-100" if p.usnews_rank<=100 else "101-200")
    else:
        p.usnews_rank   = 0
        p.usnews_bucket = usnews_buckets[i % len(usnews_buckets)]
    # 三个教育派生
    p.education_level_base   = base_map.get(p.education_level, 1.0)
    p.school_rank_factor     = bucket_factor.get(p.usnews_bucket, 1.0)
    p.education_quality_score= round(p.education_level_base * p.school_rank_factor, 2)

    # 组织/入职
    p.department = departments[i % len(departments)]
    p.job_level  = job_levels[(i + (i%3)) % len(job_levels)]
    p.hire_date  = TODAY - timedelta(days=random.randint(180, 8*365))

    # 健康/特殊
    p.disability_flag      = (i % 17 == 0)
    p.disability_type      = "mild" if p.disability_flag else "none"
    p.has_chronic_disease  = (i % 11 == 0)
    p.chronic_severity     = ("severe" if (p.has_chronic_disease and i % 22 == 0) else ("mild" if p.has_chronic_disease else "none"))
    p.chronic_count        = 0 if not p.has_chronic_disease else random.randint(1, 3)
    p.mental_health_status = mental_states[i % len(mental_states)]

    p.save()

    # ===== 动态快照（覆盖所有字段，auto 除外）=====
    dep = p.department
    lvl = p.job_level
    base_kpi  = {"Engineering":78,"HR":74,"Sales":76,"Ops":75,"Finance":77,"Marketing":75,"Support":73}.get(dep,75)
    lvl_bonus = {"IC":0,"SeniorIC":3,"Lead":5,"Manager":4}.get(lvl,0)
    kpi = r(base_kpi-3, base_kpi+3) + lvl_bonus
    kpi = max(60.0, min(96.0, kpi))

    workload  = random.randint(120, 195)
    resp_min  = random.randint(15, 120)
    daily_cnt = random.randint(10, 48)
    tr_90     = random.randint(0, 4)
    trh_90    = r(0, 12, 1)
    tasks_90  = random.randint(25, 90)
    bugs_90   = random.randint(0, 15)
    cust_sat  = r(3.3, 4.9, 1)
    peer      = r(3.2, 4.9, 1)
    team      = r(3.2, 4.9, 1)
    late_90   = random.randint(0, 6)
    disc_act  = 0 if i % 13 else 1
    overtime  = workload > 175
    has_daily = (i % 2 == 0)
    has_tr365 = (tr_90 > 0)
    sick_90   = random.randint(0, 6)
    tenure    = round((TODAY - p.hire_date).days/365.25, 2) if p.hire_date else 0.0

    snap, _ = Dyn.objects.get_or_create(user=u, window=WINDOW, end_at=TODAY)
    snap.kpi_score = round(kpi,1)
    snap.workload_hours = workload
    snap.response_min = resp_min
    snap.daily_count_30d = daily_cnt
    snap.trainings_90d = tr_90
    snap.training_hours_90d = trh_90
    snap.tasks_completed_90d = tasks_90
    snap.bugs_reported_90d = bugs_90
    snap.customer_satisfaction = cust_sat
    snap.peer_review_score = peer
    snap.team_collaboration_score = team
    snap.late_days_90d = late_90
    snap.disciplinary_actions = disc_act
    snap.overtime_flag = overtime
    snap.has_daily_90d = has_daily
    snap.has_training_365d = has_tr365
    snap.sick_days_90d = sick_90
    snap.tenure_years = tenure
    snap.save()

print(f"OK ✓ seeded {N} users with all static+dynamic fields for window={WINDOW} at {TODAY}")
'@ | Out-File -Encoding utf8 $pyFile

# 2) 将参数通过环境变量传入容器
$env:SEED_N      = "$N"
$env:SEED_DOMAIN = "$Domain"
$env:SEED_WINDOW = "$Window"
$env:SEED_SEED   = "$Seed"

# 3) 通过管道把脚本内容送进容器的 stdin 执行（避免 PowerShell 的 < 重定向）
#    -T: 关闭 TTY，保证管道输入可用
#    -e: 传递环境变量给容器内 Python 脚本
Get-Content $pyFile -Raw | docker compose -f backend-compose.yml exec `
  -T `
  -e SEED_N `
  -e SEED_DOMAIN `
  -e SEED_WINDOW `
  -e SEED_SEED `
  web sh -lc 'python manage.py shell < /dev/stdin'

