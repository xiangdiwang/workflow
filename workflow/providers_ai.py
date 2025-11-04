# workflow/providers_ai.py
import json
import time
import requests
from django.conf import settings


class DashScopeOpenAIClient:
    """阿里云 DashScope 兼容 OpenAI /v1 接口（chat-completions）"""

    def __init__(self):
        self.base_url = getattr(settings, "ALIYUN_BASE_URL",
                                "https://dashscope.aliyuncs.com/compatible-mode/v1").rstrip("/")
        self.model = getattr(settings, "ALIYUN_MODEL", "qwen-plus")
        self.api_key = getattr(settings, "DASHSCOPE_API_KEY", None)
        if not self.api_key:
            raise ValueError("DASHSCOPE_API_KEY 未配置")

    def chat(self, messages, stream=False, tools=None, temperature=0.3, top_p=0.95, model=None):
        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": (model or self.model),
            "messages": messages,
            "temperature": temperature,
            "top_p": top_p,
            "stream": bool(stream),
        }
        if tools:
            payload["tools"] = tools

        if not stream:
            t0 = time.time()
            r = requests.post(url, json=payload, headers=headers, timeout=60)
            r.raise_for_status()
            data = r.json()
            # 补充 latency_ms（方便上层记录）
            data["latency_ms"] = int((time.time() - t0) * 1000)
            return data

        # 流式
        with requests.post(url, json=payload, headers=headers, stream=True, timeout=300) as r:
            r.raise_for_status()
            for raw in r.iter_lines(decode_unicode=True):
                if not raw:
                    continue
                if raw.startswith("data:"):
                    line = raw[5:].strip()
                    if line == "[DONE]":
                        yield {"final": True}
                        break
                    try:
                        chunk = json.loads(line)
                    except Exception:
                        continue
                    # OpenAI 兼容：choices[0].delta.content / choices[0].text
                    delta = ""
                    try:
                        choice0 = (chunk.get("choices") or [{}])[0]
                        delta = (choice0.get("delta", {}) or {}).get("content") or choice0.get("text") or ""
                    except Exception:
                        delta = ""
                    if delta:
                        yield {"delta": delta}


class LocalOpenAIClient:
    """本地 vLLM / OpenAI 兼容 /v1 接口"""

    def __init__(self):
        self.base_url = getattr(settings, "VLLM_BASE_URL", "http://vllm:8000/v1").rstrip("/")
        self.model = getattr(settings, "VLLM_MODEL", "qwen2.5-7b-instruct")
        # 本地一般不校验 key；若你有鉴权，可在 settings 里放 VLLM_API_KEY
        self.api_key = getattr(settings, "VLLM_API_KEY", "")

    def chat(self, messages, stream=False, tools=None, temperature=0.3, top_p=0.95, model=None):
        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": (model or self.model),
            "messages": messages,
            "stream": bool(stream),
            "temperature": temperature,
            "top_p": top_p,
        }
        if tools:
            payload["tools"] = tools

        if not stream:
            t0 = time.time()
            r = requests.post(url, json=payload, headers=headers, timeout=60)
            r.raise_for_status()
            data = r.json()
            data["latency_ms"] = int((time.time() - t0) * 1000)
            return data

        with requests.post(url, json=payload, headers=headers, stream=True, timeout=300) as r:
            r.raise_for_status()
            for raw in r.iter_lines(decode_unicode=True):
                if not raw:
                    continue
                if raw.startswith("data:"):
                    line = raw[5:].strip()
                    if line == "[DONE]":
                        yield {"final": True}
                        break
                    try:
                        chunk = json.loads(line)
                    except Exception:
                        continue
                    delta = ""
                    try:
                        choice0 = (chunk.get("choices") or [{}])[0]
                        delta = (choice0.get("delta", {}) or {}).get("content") or choice0.get("text") or ""
                    except Exception:
                        delta = ""
                    if delta:
                        yield {"delta": delta}


class AIClientRouter:
    """按 provider / 配置顺序选择可用 Client"""

    def __init__(self, order=None):
        order = order if order is not None else getattr(settings, "AI_PROVIDER_ORDER", ["aliyun", "local"])
        if isinstance(order, str):
            order = [s.strip() for s in order.split(",") if s.strip()]
        self.order = list(order)

    @classmethod
    def pick(cls, provider=None):
        """优先按显式 provider 选择；否则按 settings.AI_PROVIDER_ORDER 兜底"""
        p = (provider or "").strip().lower()
        if p == "aliyun" and getattr(settings, "DASHSCOPE_API_KEY", None):
            return DashScopeOpenAIClient()
        if p == "local":
            return LocalOpenAIClient()
        return cls().get()

    def get(self):
        for p in self.order:
            if p == "aliyun" and getattr(settings, "DASHSCOPE_API_KEY", None):
                return DashScopeOpenAIClient()
            if p == "local":
                return LocalOpenAIClient()
        # final fallback：尽量给出一个可实例化的客户端
        if getattr(settings, "DASHSCOPE_API_KEY", None):
            return DashScopeOpenAIClient()
        return LocalOpenAIClient()

