"""Normalize raw Douyin live-stream events into BandoriPet's chat event shape.

Expected input format (from external Douyin comment fetcher)::

    {
        "type": "comment",           # comment | gift | follow | like | share | enter
        "user_id": "12345",
        "user_nickname": "张三",
        "content": "主播好可爱",
        "room_id": "webcast_123",
        "message_id": "abc123",
        # gift-specific
        "gift_name": "啤酒",
        "gift_count": 1,
        "repeat_count": 1,
    }

Events that are not user-generated content (e.g. room entry) return ``None``.
"""

import time


def normalize_douyin_event(event: dict) -> dict | None:
    """Normalize a raw Douyin event into BandoriPet's chat event format.

    Returns ``None`` when the event should be ignored (enter notifications,
    heartbeats, malformed payloads).
    """
    if not isinstance(event, dict):
        return None

    event_type = str(event.get("type") or "").lower()

    # Ignore room entry / system notifications entirely
    if event_type == "enter":
        return None

    text = _extract_douyin_text(event)
    if not text:
        return None

    sender_id = (
        str(event.get("user_id") or event.get("uid") or "").strip()
        or "anonymous"
    )
    sender_name = (
        str(event.get("user_nickname") or event.get("nickname") or "").strip()
        or sender_id
    )
    room_id = (
        str(event.get("room_id") or event.get("webcast_id") or "douyin_live").strip()
    )

    return {
        "platform": "douyin",
        "thread_id": room_id,
        "thread_name": "抖音直播间",
        "chat_type": "group",
        "sender_id": sender_id,
        "sender_name": sender_name,
        "text": text,
        "message_id": str(
            event.get("message_id") or event.get("id") or f"dy_{time.time_ns()}"
        ),
        "raw_event": event,
    }


def _extract_douyin_text(event: dict) -> str:
    """Extract human-readable text from a raw Douyin event."""
    event_type = str(event.get("type") or "").lower()

    if event_type == "comment":
        return (str(event.get("content") or event.get("text") or "")).strip()

    if event_type == "gift":
        gift_name = (
            str(event.get("gift_name") or event.get("giftName") or "礼物")
        ).strip()
        count = int(event.get("gift_count", event.get("count", 1)) or 1)
        repeat = int(event.get("repeat_count", event.get("repeatCount", 1)) or 1)
        total = count * repeat if repeat > 0 else count
        return f"送了 {total} 个 {gift_name}" if total > 1 else f"送了 {gift_name}"

    if event_type == "follow":
        return "关注了主播"

    if event_type == "like":
        count = int(event.get("count", 1) or 1)
        return f"点了 {count} 个赞" if count > 1 else "点了赞"

    if event_type == "share":
        return "分享了直播间"

    # Fallback: try common text fields
    return (str(event.get("content") or event.get("text") or "")).strip()
