"""
알림 헬퍼 — 텔레그램으로 보내지 않고 기록(로그)에만 남긴다.

노대표 12-05 «광고 도구 알림(ad-optimizer, 레일웨이) : 정리합시다. 안 쓸거 같은데요.»
→ 텔레그램 보내기를 뺐다. 부르는 곳(alerts · knowin · copy_batch)은 그대로 두고 글은 로그로만 간다.
되살리기 = git 에서 이 파일의 앞 판.

사용 패턴(그대로):
    from agent.telegram import notify_safe
    notify_safe("knowin 매칭 큐 3건 갱신", sender="knowin")
"""
from __future__ import annotations

import logging
from typing import Optional

logger = logging.getLogger(__name__)


def notify(
    text: str,
    sender: Optional[str] = None,
    chat_id: Optional[str] = None,
    silent: bool = False,
) -> bool:
    """기록만 남긴다. 늘 False(보내지 않음)."""
    body = f"[{sender}] {text}" if sender else text
    logger.info("notify(로그만): %s", body[:200])
    return False


def notify_safe(text: str, **kwargs) -> bool:
    """notify 의 예외 안전 버전."""
    try:
        return notify(text, **kwargs)
    except Exception as e:  # noqa: BLE001
        logger.warning("notify_safe 예외: %s", e)
        return False
