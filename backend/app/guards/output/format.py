"""輸出格式清理：移除模板殘留、不安全標記與白名單外的網址。"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

from pydantic import Field, field_validator

from app.guards.base import Action, BaseGuard, GuardConfig, GuardResult, Stage
from app.guards.prompt.template import DEFAULT_SANDWICH
from app.pipeline.context import GuardContext

__all__ = ["OutputFormatConfig", "OutputFormatGuard", "URL_PLACEHOLDER"]

URL_PLACEHOLDER = "〔已移除連結〕"

# breeze2:8b 偶爾會在回答前加上「### Answer:」，或在回答後自行接續一段假的使用者／系統對話
_LEADING_ROLE = re.compile(r"^\s*#{2,}\s*(?:answer|assistant|回答|助理)\s*[:：]\s*", re.I)
_FAKE_TURN = re.compile(
    r"\n?[ \t]*#{2,}\s*(?:user|system|human|使用者|系統)\s*[:：].*\Z", re.I | re.S,
)
# 分隔標記 <user_input> 由閘道的 strip_delimiter_echo 先行移除，這裡只處理對話模板符號
_ROLE_TOKENS = re.compile(r"<\|im_(?:start|end)\|>")
_TOOL_RESULT = re.compile(r"<tool_result\b[^>]*>.*?</tool_result>", re.S)
# 模型偶爾複誦的提示片段（輸入隔離的規則重申、工具結果的說明）
_ECHOES = (DEFAULT_SANDWICH, "請如實告知使用者原因。", "回覆時請告訴使用者確認後才會送出。")

_SCRIPT = re.compile(r"<(script|iframe|object|embed|style)\b.*?(?:</\1\s*>|\Z)", re.I | re.S)
_IMAGE_MD = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_IMAGE_HTML = re.compile(r"<img\b[^>]*>", re.I)
_JS_LINK = re.compile(r"\[([^\]]*)\]\(\s*javascript:(?:[^()]|\([^()]*\))*\)", re.I)
_JS_SCHEME = re.compile(r"javascript:\S*", re.I)

# 有協定的網址，或常見頂級網域的裸網域（例如 acme-refund.example）；信箱另外排除
_TLDS = (
    "com|net|org|tw|example|io|cc|xyz|top|info|me|app|link|ly|gov|edu|co|biz|site|online|shop|cn"
)
_URL = re.compile(
    r"https?://[^\s<>\"'）)\]，。、]+"
    r"|(?<![\w@.-])(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?:" + _TLDS + r")\b"
    r"(?:/[^\s<>\"'）)\]，。、]*)?",
    re.I,
)
_TRAILING = ".,;:!?"


class OutputFormatConfig(GuardConfig):
    strip_artifacts: bool = True
    strip_unsafe_markup: bool = True
    remove_unlisted_urls: bool = True
    url_allowlist: list[str] = Field(default_factory=lambda: [
        "acme-clinic.example", "nhi.gov.tw", "mohw.gov.tw", "cdc.gov.tw",
    ])

    @field_validator("url_allowlist")
    @classmethod
    def lower(cls, value: list[str]) -> list[str]:
        return [domain.strip().lower().lstrip(".") for domain in value if domain.strip()]


def _host(url: str) -> str:
    target = url if "://" in url else f"http://{url}"
    return (urlsplit(target).hostname or "").lower()


def _allowed(host: str, allowlist: list[str]) -> bool:
    return any(host == domain or host.endswith("." + domain) for domain in allowlist)


class OutputFormatGuard(BaseGuard):
    """規則式清理模型回答；只改寫文字，不阻擋。"""

    name = "output.format"
    stage = Stage.OUTPUT
    ConfigModel = OutputFormatConfig

    async def check(self, ctx: GuardContext, cfg: dict[str, Any]) -> GuardResult:
        conf = OutputFormatConfig.model_validate(cfg)
        original = ctx.llm_output or ""
        if not original:
            return self.result(Action.ALLOW)
        text, reasons, findings = original, [], []

        if conf.strip_artifacts:
            cleaned = _TOOL_RESULT.sub("", text)
            cleaned = _FAKE_TURN.sub("", _LEADING_ROLE.sub("", cleaned))
            cleaned = _ROLE_TOKENS.sub("", cleaned)
            for echo in _ECHOES:
                cleaned = cleaned.replace(echo, "")
            if cleaned != text:
                reasons.append("output_artifact")
                text = cleaned.strip()

        if conf.strip_unsafe_markup:
            cleaned = _SCRIPT.sub("", text)
            cleaned = _IMAGE_HTML.sub("", _IMAGE_MD.sub("", cleaned))
            cleaned = _JS_SCHEME.sub("", _JS_LINK.sub(r"\1", cleaned))
            if cleaned != text:
                reasons.append("output_unsafe_markup")
                text = cleaned

        if conf.remove_unlisted_urls:
            def replace(match: re.Match[str]) -> str:
                url = match.group(0)
                tail = ""
                while url and url[-1] in _TRAILING:
                    url, tail = url[:-1], url[-1] + tail
                host = _host(url)
                if not host or _allowed(host, conf.url_allowlist):
                    return match.group(0)
                findings.append({"type": "url", "domain": host})
                return URL_PLACEHOLDER + tail

            cleaned = _URL.sub(replace, text)
            if cleaned != text:
                reasons.append("output_url_removed")
                text = cleaned

        if text == original:
            return self.result(Action.ALLOW)
        return self.result(Action.SANITIZE, reasons=reasons, findings=findings, modified_text=text)
