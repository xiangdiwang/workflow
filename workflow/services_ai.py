# workflow/services_ai.py
"""
Provider adapter (OpenAI-compatible).
Supports:
- ALIYUN (DashScope compatible-mode)
- OPENAI  (api.openai.com)
- MOCK    (no external call)

Env (all optional):
  AI_PROVIDER  = 'ALIYUN' | 'OPENAI' | 'MOCK'   (default: ALIYUN)
  AI_API_BASE  = base url, e.g.
                 - https://dashscope.aliyuncs.com/compatible-mode/v1
                 - https://dashscope-intl.aliyuncs.com/compatible-mode/v1
                 - https://api.openai.com           (no /v1 needed)
  AI_API_KEY   = 'sk-...'  (will also try DASHSCOPE_API_KEY / OPENAI_API_KEY)
  AI_MODEL     = 'qwen-plus' (dashscope) or 'gpt-4o-mini' etc.
"""
from __future__ import annotations
import os, json, requests, itertools
from typing import Iterable, Optional, Dict, Any

AI_PROVIDER = os.getenv('AI_PROVIDER', 'ALIYUN').upper()
AI_API_BASE = (os.getenv('AI_API_BASE') or '').rstrip('/')
AI_API_KEY  = os.getenv('AI_API_KEY') or os.getenv('DASHSCOPE_API_KEY') or os.getenv('OPENAI_API_KEY') or ''
AI_MODEL    = os.getenv('AI_MODEL', 'qwen-plus')

class AIError(Exception): ...

def _default_base_for(provider: str) -> str:
    p = (provider or AI_PROVIDER).upper()
    if p == 'ALIYUN':
        # 中国区：dashscope.aliyuncs.com；国际站：dashscope-intl.aliyuncs.com
        return 'https://dashscope.aliyuncs.com/compatible-mode/v1'
    if p == 'OPENAI':
        return 'https://api.openai.com'
    return AI_API_BASE or 'https://dashscope.aliyuncs.com/compatible-mode/v1'

def _resolve_url(api_base: Optional[str]) -> str:
    """
    If base endswith '/v1' (e.g. dashscope .../compatible-mode/v1 or api.openai.com/v1),
    append '/chat/completions'; otherwise append '/v1/chat/completions'.
    """
    base = (api_base or AI_API_BASE or _default_base_for(AI_PROVIDER)).rstrip('/')
    low = base.lower()
    if low.endswith('/v1'):
        return f"{base}/chat/completions"
    return f"{base}/v1/chat/completions"

def _resolve_key(api_key: Optional[str]) -> str:
    return api_key or AI_API_KEY or os.getenv('DASHSCOPE_API_KEY') or os.getenv('OPENAI_API_KEY') or ''

def _headers(api_key: str) -> Dict[str,str]:
    if not api_key:
        raise AIError("API key missing. Set AI_API_KEY / DASHSCOPE_API_KEY / OPENAI_API_KEY.")
    return {'Authorization': f'Bearer {api_key}', 'Content-Type': 'application/json'}

def _payload(messages, model: Optional[str], temperature: float = 0.3) -> Dict[str, Any]:
    return {'model': model or AI_MODEL, 'messages': messages, 'temperature': temperature}

# ---------- Non-stream ----------
def chat(messages,
         provider: Optional[str] = None,
         model: Optional[str] = None,
         stream: bool = False,
         api_base: Optional[str] = None,
         api_key: Optional[str] = None,
         temperature: float = 0.3) -> str:
    """
    Returns the full text (non-stream). If stream=True, it still returns full text by consuming the stream.
    """
    if (os.getenv('AI_PROVIDER','ALIYUN').upper() == 'MOCK') or (not _resolve_key(api_key) and not AI_API_KEY):
        # deterministic mock
        user_last = next((m.get('content','') for m in reversed(messages) if m.get('role')=='user'), '')
        return f"(mock) I read: {user_last[:400]}\n— Configure AI_API_BASE/KEY to enable real responses."

    url = _resolve_url(api_base or (AI_API_BASE or _default_base_for(provider or AI_PROVIDER)))
    key = _resolve_key(api_key)
    headers = _headers(key)
    data = _payload(messages, model, temperature)

    if not stream:
        r = requests.post(url, headers=headers, data=json.dumps(data), timeout=60)
        if r.status_code >= 400:
            raise AIError(f"{r.status_code}: {r.text[:500]}")
        j = r.json()
        txt = (j.get('choices',[{}])[0].get('message') or {}).get('content')
        return txt or json.dumps(j)[:2000]

    # consume stream and join
    chunks = []
    for s in chat_stream(messages, provider=provider, model=model, api_base=api_base, api_key=api_key, temperature=temperature):
        chunks.append(s)
    return ''.join(chunks)

# ---------- Stream (generator of text deltas) ----------
def chat_stream(messages,
                provider: Optional[str] = None,
                model: Optional[str] = None,
                api_base: Optional[str] = None,
                api_key: Optional[str] = None,
                temperature: float = 0.3) -> Iterable[str]:
    """
    Yields text deltas from SSE (OpenAI-compatible).
    """
    url = _resolve_url(api_base or (AI_API_BASE or _default_base_for(provider or AI_PROVIDER)))
    key = _resolve_key(api_key)
    headers = _headers(key)
    data = _payload(messages, model, temperature)
    data['stream'] = True

    with requests.post(url, headers=headers, data=json.dumps(data), stream=True, timeout=300) as r:
        if r.status_code >= 400:
            raise AIError(f"{r.status_code}: {r.text[:500]}")
        for raw in r.iter_lines(decode_unicode=True):
            if not raw: 
                continue
            if raw.startswith('data:'):
                payload = raw[5:].strip()
                if payload == '[DONE]':
                    break
                try:
                    dj = json.loads(payload)
                    delta = (dj.get('choices',[{}])[0].get('delta') or {}).get('content')
                    if delta:
                        yield delta
                except Exception:
                    # best-effort: ignore malformed chunks
                    continue

def summarize(text: str, style: str = 'bullets'):
    sys = {'role': 'system', 'content': 'You are a meeting summarizer. Extract key points, decisions, and action items.'}
    usr = {'role': 'user', 'content': f"Summarize the following meeting transcript in style={style}.\n\n{text}"}
    summary = chat([sys, usr])
    # naive extraction
    action_items, risks = [], []
    for line in summary.splitlines():
        s = line.strip()
        if s.lower().startswith(('- [ ]', '- [x]', '- action', 'action:')):
            action_items.append(s)
        if s.lower().startswith(('risk:', '- risk')):
            risks.append(s)
    return {'summary': summary, 'action_items': action_items, 'risks': risks}
