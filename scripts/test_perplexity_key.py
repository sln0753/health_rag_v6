# health_rag_v6/scripts/test_perplexity_key.py
# Quick check: is PERPLEXITY_API_KEY valid?

from __future__ import annotations

import os
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))

import bootstrap  # noqa: F401

from adapters.perplexity_adapter import PerplexityError, api_key, search


def _load_env() -> None:
    env_path = BASE / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        os.environ.setdefault(key.strip(), val.strip())


def main() -> int:
    _load_env()
    key = api_key()
    if not key:
        print("❌ PERPLEXITY_API_KEY не задан.")
        print("   Добавьте в health_rag_v6/.env: PERPLEXITY_API_KEY=pplx-...")
        return 1

    masked = key[:8] + "…" + key[-4:] if len(key) > 14 else "(short key)"
    print(f"🔑 Ключ: {masked}")

    try:
        results = search("mitochondria aging pubmed", max_results=2)
    except PerplexityError as exc:
        code = exc.status_code or "?"
        print(f"❌ Perplexity API ({code}): {exc}")
        return 2

    print("📡 POST /search → HTTP 200")
    print(f"✅ Токен рабочий. Результатов: {len(results)}")
    for i, item in enumerate(results[:2], 1):
        title = (item.get("title") or "?")[:70]
        url = item.get("url") or "?"
        print(f"   [{i}] {title}")
        print(f"       {url}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
