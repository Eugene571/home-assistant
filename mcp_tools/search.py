"""Веб-поиск и fetch — без DeepSeek Search API: ddgs (без ключа) / Tavily / Brave."""
from __future__ import annotations

import html
import logging
import re

import httpx

log = logging.getLogger("assistant.search")
UA = "Mozilla/5.0 (compatible; home-assistant-telegram/0.1)"

_SCRIPT = re.compile(r"<(script|style|noscript|svg)[^>]*>.*?</\1>", re.S | re.I)
_BLOCK = re.compile(r"</?(p|div|br|li|h[1-6]|tr|section|article|header|footer|blockquote)\b[^>]*>", re.I)
_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"[ \t]+")
_NL = re.compile(r"\n\s*\n+")


def web_search(query: str, max_results: int = 5, provider: str = "ddgs", api_key: str = "") -> str:
    try:
        if provider == "none":
            return "Поиск отключён (SEARCH_PROVIDER=none)."
        if provider == "tavily" and api_key:
            items = _tavily(query, max_results, api_key)
        elif provider == "brave" and api_key:
            items = _brave(query, max_results, api_key)
        else:
            items = _ddgs(query, max_results)
    except Exception as e:  # noqa: BLE001
        log.exception("Ошибка поиска")
        return f"Ошибка поиска ({type(e).__name__}): {e}"
    if not items:
        return f"Ничего не найдено по запросу «{query}»."
    return "\n\n".join(f"{i}. {t}\n{u}\n{s}".strip() for i, (t, u, s) in enumerate(items, 1))


def _ddgs(query: str, n: int) -> list[tuple[str, str, str]]:
    try:
        from ddgs import DDGS  # новый пакет
    except ImportError:
        from duckduckgo_search import DDGS  # старое имя пакета
    with DDGS() as d:
        res = list(d.text(query, max_results=n))
    return [(r.get("title", ""), r.get("href") or r.get("url", ""), r.get("body", "")) for r in res]


def _tavily(query: str, n: int, key: str) -> list[tuple[str, str, str]]:
    r = httpx.post(
        "https://api.tavily.com/search",
        json={"query": query, "max_results": n, "include_answer": False},
        headers={"Authorization": f"Bearer {key}"},
        timeout=20,
    )
    r.raise_for_status()
    return [(x.get("title", ""), x.get("url", ""), x.get("content", "")) for x in r.json().get("results", [])]


def _brave(query: str, n: int, key: str) -> list[tuple[str, str, str]]:
    r = httpx.get(
        "https://api.search.brave.com/res/v1/web/search",
        params={"q": query, "count": n},
        headers={"X-Subscription-Token": key, "Accept": "application/json"},
        timeout=20,
    )
    r.raise_for_status()
    return [(x.get("title", ""), x.get("url", ""), x.get("description", "")) for x in r.json().get("web", {}).get("results", [])]


async def web_fetch(url: str, max_chars: int = 6000) -> str:
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=20, headers={"User-Agent": UA}) as client:
            r = await client.get(url)
    except Exception as e:  # noqa: BLE001
        return f"Не удалось открыть {url}: {type(e).__name__}: {e}"
    ctype = r.headers.get("content-type", "")
    if "html" in ctype or ctype.startswith("text/") or not ctype:
        text = html_to_text(r.text)
    else:
        text = f"[бинарный контент {ctype}, {len(r.content)} байт]"
    text = text.strip()
    if len(text) > max_chars:
        text = text[:max_chars] + "\n…(обрезано)"
    return f"{url} (HTTP {r.status_code})\n\n{text}"


def html_to_text(src: str) -> str:
    src = _SCRIPT.sub(" ", src)
    src = _BLOCK.sub("\n", src)
    src = _TAG.sub("", src)
    src = html.unescape(src)
    lines = [_WS.sub(" ", line).strip() for line in src.splitlines()]
    return _NL.sub("\n\n", "\n".join(lines)).strip()
