# -*- coding: utf-8 -*-
"""BYOK 大模型客户端：OpenAI 兼容协议，纯标准库实现。

配置保存在 data/llm_config.json，可被环境变量覆盖：
    LSYF_LLM_BASE_URL / LSYF_LLM_API_KEY / LSYF_LLM_MODEL

设计要点：
1. 没有配置 Key 时 available() 返回 False，业务层自动回退规则引擎，不阻断演示；
2. 只把 Key 发往用户自己填的 BaseURL，不经过任何中转；
3. 读取配置时永远返回掩码，接口不会把明文 Key 返回给浏览器；
4. 失败重试一次（429/5xx），错误信息脱敏，不落 Key。
"""

import json
import os
import ssl
import time
import urllib.error
import urllib.request

from . import config

CONFIG_PATH = config.DATA / "llm_config.json"

# 默认 UA（Python-urllib/x.y）会被部分 CDN 直接 403（Cloudflare 1010），必须显式带一个。
USER_AGENT = "liaoshi-youfang/2.0 (+python-urllib)"

PRESETS = {
    "deepseek": {"label": "DeepSeek", "base_url": "https://api.deepseek.com/v1", "model": "deepseek-chat"},
    "openai": {"label": "OpenAI", "base_url": "https://api.openai.com/v1", "model": "gpt-4o-mini"},
    "moonshot": {"label": "Kimi / Moonshot", "base_url": "https://api.moonshot.cn/v1", "model": "moonshot-v1-8k"},
    "zhipu": {"label": "智谱 GLM", "base_url": "https://open.bigmodel.cn/api/paas/v4", "model": "glm-4-flash"},
    "qwen": {"label": "通义千问", "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "model": "qwen-plus"},
    "custom": {"label": "自定义 / 本地 Ollama", "base_url": "http://127.0.0.1:11434/v1", "model": "qwen2.5:7b"},
}

DEFAULT = {
    "enabled": True,
    "preset": "deepseek",
    "base_url": PRESETS["deepseek"]["base_url"],
    "api_key": "",
    "model": PRESETS["deepseek"]["model"],
    "temperature": 0.4,
    "max_tokens": 700,
    "timeout": 40,
}

MASK = "••••••••"


def load():
    cfg = dict(DEFAULT)
    if CONFIG_PATH.exists():
        try:
            cfg.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
        except (json.JSONDecodeError, OSError):
            pass
    # 环境变量优先级最高，方便 CI / 本地临时覆盖
    cfg["base_url"] = os.environ.get("LSYF_LLM_BASE_URL", cfg.get("base_url") or DEFAULT["base_url"])
    cfg["api_key"] = os.environ.get("LSYF_LLM_API_KEY", cfg.get("api_key") or "")
    cfg["model"] = os.environ.get("LSYF_LLM_MODEL", cfg.get("model") or DEFAULT["model"])
    return cfg


def save(patch):
    cfg = load()
    before = dict(cfg)
    if patch.get("clear_key"):
        cfg["api_key"] = ""
    for k in ("enabled", "preset", "base_url", "api_key", "model", "temperature", "max_tokens", "timeout"):
        if k not in patch:
            continue
        v = patch[k]
        if k == "api_key":
            if v in (None, "", MASK) or (isinstance(v, str) and set(v) <= {"•", "*"}):
                continue  # 留空或掩码表示不修改
            v = str(v).strip()
        if k in ("temperature", "max_tokens", "timeout"):
            try:
                v = float(v) if k == "temperature" else int(v)
            except (TypeError, ValueError):
                return None, f"{k} 必须是数字"
        if k == "base_url":
            v = str(v).strip().rstrip("/")
            if not (v.startswith("http://") or v.startswith("https://")):
                return None, "BaseURL 必须以 http:// 或 https:// 开头"
        if k == "model":
            v = str(v).strip()
            if not v:
                return None, "模型名不能为空"
        cfg[k] = v
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    return public(cfg), ("" if cfg != before else "")


def public(cfg=None):
    cfg = cfg or load()
    key = cfg.get("api_key") or ""
    return {
        "enabled": bool(cfg.get("enabled")),
        "preset": cfg.get("preset") or "custom",
        "base_url": cfg.get("base_url") or "",
        "model": cfg.get("model") or "",
        "temperature": cfg.get("temperature", 0.4),
        "max_tokens": cfg.get("max_tokens", 700),
        "timeout": cfg.get("timeout", 40),
        "api_key_set": bool(key),
        "api_key_masked": (key[:3] + MASK + key[-4:]) if len(key) > 9 else (MASK if key else ""),
        "available": available(cfg),
        "presets": [{"id": k, **v} for k, v in PRESETS.items()],
        "note": "Key 只保存在本机 data/llm_config.json，只发送到你填写的 BaseURL；未配置时系统自动使用规则引擎。",
    }


def available(cfg=None):
    cfg = cfg or load()
    return bool(cfg.get("enabled") and cfg.get("api_key") and cfg.get("base_url") and cfg.get("model"))


def _endpoint(base):
    base = (base or "").rstrip("/")
    if base.endswith("/chat/completions"):
        return base
    return base + "/chat/completions"


# macOS 上 python.org 版 Python 经常没有 CA 证书，直接访问 https 会报
# CERTIFICATE_VERIFY_FAILED。按 certifi → 系统证书文件 → 默认上下文依次兜底。
_CA_CANDIDATES = (
    "/etc/ssl/cert.pem",
    "/opt/homebrew/etc/ca-certificates/cert.pem",
    "/usr/local/etc/openssl@3/cert.pem",
    "/usr/local/etc/ca-certificates/cert.pem",
)
_SSL_CTX = None


def _ssl_context():
    global _SSL_CTX
    if _SSL_CTX is not None:
        return _SSL_CTX
    try:
        import certifi  # 可选依赖：装了就用它，最省事
        _SSL_CTX = ssl.create_default_context(cafile=certifi.where())
        return _SSL_CTX
    except Exception:  # noqa: BLE001  没装 certifi 时继续往下找
        pass
    ctx = ssl.create_default_context()
    if (ctx.cert_store_stats() or {}).get("x509", 0):
        _SSL_CTX = ctx
        return ctx
    for path in _CA_CANDIDATES:
        if not os.path.exists(path):
            continue
        try:
            ctx.load_verify_locations(cafile=path)
            _SSL_CTX = ctx
            return ctx
        except (OSError, ssl.SSLError):
            continue
    _SSL_CTX = ctx
    return ctx


def _post(url, payload, api_key, timeout):
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": USER_AGENT,
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout, context=_ssl_context()) as resp:
        return json.loads(resp.read().decode("utf-8"))


def chat(messages, temperature=None, max_tokens=None, timeout=None):
    """返回 (text, error)。error 为空表示成功。"""
    cfg = load()
    if not cfg.get("enabled"):
        return None, "大模型未启用"
    if not cfg.get("api_key"):
        return None, "未配置 API Key"
    if not cfg.get("base_url") or not cfg.get("model"):
        return None, "BaseURL 或模型名为空"

    payload = {
        "model": cfg["model"],
        "messages": messages,
        "temperature": cfg.get("temperature", 0.4) if temperature is None else temperature,
        "max_tokens": max_tokens or cfg.get("max_tokens", 700),
        "stream": False,
    }
    url = _endpoint(cfg["base_url"])
    last_err = ""
    for attempt in range(2):
        try:
            data = _post(url, payload, cfg["api_key"], timeout or cfg.get("timeout", 40))
            choices = data.get("choices") or []
            if not choices:
                return None, f"模型返回为空：{str(data)[:160]}"
            msg = choices[0].get("message") or {}
            text = msg.get("content") or ""
            if not text and msg.get("reasoning_content"):
                text = msg["reasoning_content"]
            return text.strip(), ""
        except urllib.error.HTTPError as exc:
            body = ""
            try:
                body = exc.read().decode("utf-8", "ignore")[:200]
            except Exception:  # noqa: BLE001
                pass
            last_err = f"HTTP {exc.code}" + (f"：{body}" if body else "")
            if exc.code in (429, 500, 502, 503) and attempt == 0:
                time.sleep(0.8)
                continue
            break
        except urllib.error.URLError as exc:
            reason = str(exc.reason)
            if "CERTIFICATE_VERIFY_FAILED" in reason or "certificate verify failed" in reason:
                last_err = ("HTTPS 证书校验失败：本机 Python 缺少 CA 证书，"
                            "请在 .venv 里执行 pip install certifi 后重试")
            else:
                last_err = f"网络错误：{reason}"
            break
        except TimeoutError:
            last_err = "请求超时"
            break
        except json.JSONDecodeError:
            last_err = "返回不是合法 JSON"
            break
    return None, last_err


def test():
    """连通性测试：一次极短对话，返回耗时。"""
    t0 = time.time()
    text, err = chat([{"role": "user", "content": "只回复四个字：连通正常"}],
                     temperature=0, max_tokens=20, timeout=20)
    ms = int((time.time() - t0) * 1000)
    if err:
        return {"ok": False, "error": err, "ms": ms}
    return {"ok": True, "reply": text, "ms": ms, "model": load().get("model")}


def models(base_url=None, api_key=None, timeout=20):
    """拉取上游 OpenAI 兼容 /models 列表，返回 (ids, error)。用于设置面板里选模型名。

    base_url / api_key 可传当前表单里的值（不必先保存）；为空则用已保存的配置。
    """
    cfg = load()
    base = (base_url or cfg.get("base_url") or "").rstrip("/")
    key = api_key if api_key not in (None, "", MASK) else (cfg.get("api_key") or "")
    if not base:
        return None, "BaseURL 为空"
    if base.endswith("/chat/completions"):
        base = base[: -len("/chat/completions")]
    req = urllib.request.Request(
        base + "/models",
        headers={"Authorization": f"Bearer {key}", "User-Agent": USER_AGENT},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_ssl_context()) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", "ignore")[:200]
        except Exception:  # noqa: BLE001
            pass
        return None, f"HTTP {exc.code}" + (f"：{body}" if body else "")
    except urllib.error.URLError as exc:
        return None, f"网络错误：{exc.reason}"
    except TimeoutError:
        return None, "请求超时"
    except json.JSONDecodeError:
        return None, "返回不是合法 JSON"
    items = data.get("data") if isinstance(data, dict) else data
    if not isinstance(items, list):
        return None, "上游没有返回模型列表"
    ids = []
    for it in items:
        mid = it.get("id") if isinstance(it, dict) else str(it)
        if mid and mid not in ids:
            ids.append(mid)
    return ids, ""
