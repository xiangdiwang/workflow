#!/usr/bin/env bash
set -e

# 确保目录存在
mkdir -p /app/models/current

# 如果 current 下没有模型软链，就按你最近一次训练结果创建（示例路径按你之前 run_018 调整）
if [ ! -e /app/models/current/model.pkl ]; then
  ln -sf /app/models/sweep_runs/run_018_C0.5_dp_e0.1_th0.60_mgs30_sens_gender-is_local/teacher_fair.joblib \
         /app/models/current/model.pkl
fi

# 可选：打印一次部署信息，便于日志排障
if [ -f /app/models/current/deployed.json ]; then
  echo "[entrypoint] deployed.json:" && cat /app/models/current/deployed.json || true
fi

exec "$@"
