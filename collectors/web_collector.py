# health_knowledge_system/collectors/web_collector.py
# Универсальный коллектор для произвольных веб-сайтов.
# Использует requests + BeautifulSoup для извлечения текста со страницы.
# Поддерживает: retry с разными User-Agent, SSL fallback, читаемые сообщения об ошибках.

import time
import warnings
from dataclasses import dataclass
from typing import Optional
import requests
from bs4 import BeautifulSoup
from loguru import logger
from collectors.failure_logger import log_failure


@dataclass
class WebArticle:
    """Документ, полученный со произвольного URL."""
    url:      str
    title:    str
    text:     str
    topic:    str = ""
    source:   str = "web"
    lang:     str = "en"


# Набор User-Agent для ротации при 403
_USER_AGENTS = [
    # Chrome macOS
    ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
     "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"),
    # Firefox macOS
    ("Mozilla/5.0 (Macintosh; Intel Mac OS X 14.4; rv:125.0) "
     "Gecko/20100101 Firefox/125.0"),
    # Safari macOS
    ("Mozilla/5.0 (Macintosh; Intel Mac OS X 14_4_1) "
     "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4.1 Safari/605.1.15"),
    # Chrome Windows
    ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
     "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"),
]

_ACCEPT_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9,ru;q=0.8",
    "Accept-Encoding": "gzip, deflate, br",
    "Connection": "keep-alive",
    "Upgrade-Insecure-Requests": "1",
    "Cache-Control": "max-age=0",
}

# Человекочитаемые причины ошибок по HTTP-статусу
_HTTP_REASONS = {
    400: "400 Bad Request (неверный URL)",
    401: "401 Unauthorized (требует авторизации)",
    403: "403 Forbidden (сайт блокирует ботов)",
    404: "404 Not Found (страница не существует)",
    406: "406 Not Acceptable (сайт требует браузер)",
    410: "410 Gone (страница удалена)",
    429: "429 Too Many Requests (лимит запросов)",
    500: "500 Internal Server Error",
    503: "503 Service Unavailable",
}

# Теги, которые нужно удалить перед парсингом
_NOISE_TAGS = ["nav", "header", "footer", "aside", "script", "style",
               "noscript", "iframe", "form", "button", "advertisement"]


class WebCollector:
    """
    Скрапит произвольные URL и возвращает WebArticle.
    - Retry с ротацией User-Agent при 403/429
    - SSL fallback при ошибках сертификата
    - last_error: человекочитаемая причина последнего сбоя
    """

    def __init__(self, delay: float = 1.0, timeout: int = 15):
        self.delay      = delay
        self.timeout    = timeout
        self.last_error = ""   # причина последней неудачи — читается в server.py

    def fetch(self, url: str, topic: str = "", name: str = "") -> Optional[WebArticle]:
        """
        Загружает страницу и извлекает текст.
        При 403/429 делает до 2 повторных попыток с другими User-Agent.
        При SSL-ошибке повторяет без проверки сертификата.
        """
        self.last_error = ""
        logger.info(f"WebCollector: {url}")

        # Попытки с разными UA (первая — стандартный Chrome, потом ротация)
        attempts = [
            {"headers": {"User-Agent": _USER_AGENTS[0], **_ACCEPT_HEADERS}, "verify": True},
            {"headers": {"User-Agent": _USER_AGENTS[1], **_ACCEPT_HEADERS}, "verify": True},
            {"headers": {"User-Agent": _USER_AGENTS[2], **_ACCEPT_HEADERS}, "verify": True},
        ]

        last_exc    = None
        http_status = 0

        for i, attempt in enumerate(attempts):
            try:
                resp = requests.get(
                    url,
                    headers=attempt["headers"],
                    timeout=self.timeout,
                    verify=attempt["verify"],
                    allow_redirects=True,
                )
                resp.raise_for_status()
                time.sleep(self.delay)
                return self._parse_response(resp, url=url, topic=topic, name=name)

            except requests.exceptions.SSLError as e:
                # SSL ошибка — повторяем без верификации сертификата
                logger.warning(f"  SSL ошибка, пробую без verify: {url}")
                try:
                    with warnings.catch_warnings():
                        warnings.simplefilter("ignore")
                        resp = requests.get(
                            url,
                            headers=attempt["headers"],
                            timeout=self.timeout,
                            verify=False,
                            allow_redirects=True,
                        )
                    resp.raise_for_status()
                    time.sleep(self.delay)
                    return self._parse_response(resp, url=url, topic=topic, name=name)
                except Exception as ssl_e:
                    last_exc    = ssl_e
                    http_status = 0
                    self.last_error = f"SSL ошибка: {type(ssl_e).__name__}"
                    break  # SSL проблема — дальнейшие попытки бессмысленны

            except requests.exceptions.HTTPError as e:
                http_status = e.response.status_code if e.response is not None else 0
                last_exc    = e
                reason      = _HTTP_REASONS.get(http_status, f"HTTP {http_status}")
                self.last_error = reason

                # 403/429 — пробуем следующий UA
                if http_status in (403, 429) and i < len(attempts) - 1:
                    wait = 2 if http_status == 429 else 0.5
                    logger.warning(f"  {reason} (попытка {i+1}), меняю User-Agent...")
                    time.sleep(wait)
                    continue

                # 404, 410 и прочие — дальше пробовать смысла нет
                break

            except requests.exceptions.Timeout:
                last_exc    = Exception("timeout")
                self.last_error = f"Timeout ({self.timeout}s)"
                break

            except requests.exceptions.ConnectionError as e:
                last_exc    = e
                self.last_error = f"Connection error: {type(e).__name__}"
                break

            except Exception as e:
                last_exc    = e
                self.last_error = str(e)[:80]
                break

        # Все попытки исчерпаны
        logger.warning(f"  ⚠ {self.last_error} — {url}")
        log_failure(topic=topic, source_type="web", url=url, name=name,
                    reason=self.last_error, http_status=http_status)
        return None

    def _parse_response(
        self, resp: requests.Response, url: str, topic: str, name: str
    ) -> Optional[WebArticle]:
        """Парсит HTML-ответ и возвращает WebArticle или None."""
        soup = BeautifulSoup(resp.text, "html.parser")

        # Удаляем шум
        for tag in _NOISE_TAGS:
            for el in soup.find_all(tag):
                el.decompose()

        # Заголовок страницы
        title = ""
        if soup.find("h1"):
            title = soup.find("h1").get_text(strip=True)
        elif soup.title:
            title = soup.title.get_text(strip=True)
        title = title or name or url

        # Ищем основной контент
        text = ""
        for tag in ["article", "main", "[role='main']"]:
            el = soup.find(tag)
            if el:
                text = el.get_text(separator="\n", strip=True)
                break

        # Fallback — берём body целиком
        if not text or len(text) < 200:
            body = soup.find("body")
            text = body.get_text(separator="\n", strip=True) if body else soup.get_text(separator="\n", strip=True)

        # Убираем пустые строки
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        text  = "\n".join(lines)

        if len(text) < 150:
            self.last_error = f"мало текста ({len(text)} симв.) — возможно JS-рендеринг"
            logger.warning(f"  ⚠ {self.last_error}: {url}")
            log_failure(topic=topic, source_type="web", url=url, name=name,
                        reason=self.last_error)
            return None

        logger.success(f"  → {len(text)} символов, заголовок: «{title[:60]}»")
        self.last_error = ""
        return WebArticle(url=url, title=title, text=text, topic=topic, source="web")

    def fetch_batch(self, urls: list[dict], topic: str = "") -> list[WebArticle]:
        """
        Загружает список URL.
        urls: [{"url": str, "name": str (опц.)}, ...]
        """
        results = []
        for item in urls:
            url  = item.get("url", "")
            name = item.get("name", "")
            if not url:
                continue
            art = self.fetch(url, topic=topic, name=name)
            if art:
                results.append(art)
        return results
