import os, requests, json

BASE = "http://127.0.0.1:8000"
USERNAME = os.environ.get("DJANGO_SUPERUSER_USERNAME", "ZhaoYue")
PASSWORD = os.environ.get("DJANGO_SUPERUSER_PASSWORD", "Apply1234!")

def req(method, url, **kw):
    r = requests.request(method, url, timeout=30, **kw)
    ok = 200 <= r.status_code < 300
    print(f"\n=== {method} {url} -> {r.status_code} ===")
    ct = r.headers.get("content-type","")
    body = r.text if "application/json" not in ct else json.dumps(r.json(), ensure_ascii=False, indent=2)
    print(body[:4000])  # 防止过长
    return r, ok

def get_token():
    _, _ = req("GET", f"{BASE}/api/healthz")
    r, ok = req("POST", f"{BASE}/api/token/",
                json={"username": USERNAME, "password": PASSWORD})
    if not ok: raise SystemExit("❌ token 获取失败")
    return r.json()["access"]

def create_session(token):
    # 显式带上 provider/model，规避后端默认值为空导致的 500
    provider_order = os.environ.get("AI_PROVIDER_ORDER", "dashscope,local")
    provider = provider_order.split(",")[0].strip()
    model = os.environ.get("ALIYUN_MODEL") or os.environ.get("VLLM_MODEL") or "qwen2.5-7b-instruct"

    headers = {"Authorization": f"Bearer {token}"}
    payload = {"title": "API Smoke Test", "provider": provider, "model": model, "scope": "general"}
    r, ok = req("POST", f"{BASE}/api/ai/chat/sessions", headers=headers, json=payload)
    if not ok: raise SystemExit("❌ 创建会话失败（见上面的响应正文/trace）")
    return r.json()["id"]

def send_message(token, sid, text="请用一句话概括 Sprint 2 的 DoD。"):
    headers = {"Authorization": f"Bearer {token}"}
    payload = {"text": text}
    r, ok = req("POST", f"{BASE}/api/ai/chat/sessions/{sid}/messages", headers=headers, json=payload)
    if not ok: raise SystemExit("❌ 发送消息失败（见上面的响应正文/trace）")
    return r.json()

if __name__ == "__main__":
    token = get_token()
    print("✅ Access token acquired.")
    # 看看列表接口是否通
    _ = req("GET", f"{BASE}/api/ai/chat/sessions", headers={"Authorization": f"Bearer {token}"})
    sid = create_session(token)
    print(f"✅ Created session {sid}")
    _ = send_message(token, sid)
    print("✅ All good.")

