# Dockerfile
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# 系统依赖（保持你原来的）
RUN apt-get update && apt-get install -y \
    build-essential \
    curl \
    netcat-traditional \
    && rm -rf /var/lib/apt/lists/*

# 先装依赖
COPY requirements.txt /app/requirements.txt
RUN pip install -U pip setuptools wheel && \
    pip install --no-cache-dir --retries 5 --default-timeout=60 \
        -i https://pypi.org/simple -r requirements.txt

# 再拷代码
COPY . /app

# 入口（保留你原来的）
COPY entrypoint.sh /app/entrypoint.sh
RUN chmod +x /app/entrypoint.sh
ENTRYPOINT ["/app/entrypoint.sh"]

# ★ 关键：用 Daphne 跑 ASGI（替换原来的 runserver）
CMD ["daphne", "-b", "0.0.0.0", "-p", "8000", "govflow.asgi:application"]
