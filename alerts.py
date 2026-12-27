"""旭鹿设备 HTTP / MQTT 共用的接收逻辑。仅保存对接所需的少量字段。"""

import base64
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import uuid


MAX_BYTES = 16 * 1024 * 1024


def text(value):
    return value.strip() if isinstance(value, str) else ""


def parse(payload):
    if not 0 < len(payload) <= MAX_BYTES:
        raise ValueError("invalid message size")
    try:
        message = json.loads(payload.decode("utf-8"))
    except RecursionError as exc:
        raise ValueError("invalid nesting") from exc
    if not isinstance(message, dict):
        raise ValueError("expected an object")
    return message


def event_key(message, data):
    record = text(message.get("alert_record_id")) or text(data.get("alert_record_id"))
    event = text(message.get("event_id")) or text(data.get("event_id"))
    attendance = data.get("attendance") or message.get("attendance")
    if isinstance(attendance, dict):
        event = event or text(attendance.get("event_id"))
    if data.get("event_type") == "contactless_attendance" or attendance:
        if event:
            return "event:" + event
    if record:
        return "record:" + record
    if event:
        return "event:" + event
    # 没有稳定 ID 时不能把多个事件合并成一条。
    return "unkeyed:" + uuid.uuid4().hex


def save_images(directory, key, message):
    """可选：接收 HTTP 随附的原图和标注图。不请求外部 URL，不使用远端文件名。"""
    saved = 0
    stem = hashlib.sha256(key.encode()).hexdigest()
    for kind in ("original", "drawn"):
        header, _, value = text(message.get(kind + "_image_base64")).partition(",")
        ext = {"data:image/jpeg;base64": "jpg", "data:image/png;base64": "png"}.get(header.lower())
        if not ext:
            continue
        try:
            image = base64.b64decode(value, validate=True)
        except ValueError:
            continue
        prefix = b"\xff\xd8\xff" if ext == "jpg" else b"\x89PNG\r\n\x1a\n"
        if not image.startswith(prefix):
            continue
        path = Path(directory) / f"{stem}-{kind}.{ext}"
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open("xb") as stream:
                stream.write(image)
        except FileExistsError:
            continue
        saved += 1
    return saved


class AlertStore:
    def __init__(self, database="alerts.sqlite3", image_dir=None):
        self.database = database
        self.image_dir = image_dir
        with closing(sqlite3.connect(database)) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS alerts (
                    event_key TEXT PRIMARY KEY,
                    camera_id TEXT, event_type TEXT, event_name TEXT, occurred_at TEXT
                );
                CREATE TABLE IF NOT EXISTS media (
                    record_id TEXT, scheme_id TEXT, media_type TEXT, object_key TEXT,
                    PRIMARY KEY (record_id, scheme_id, media_type, object_key)
                );
            """)

    def receive(self, payload):
        message = parse(payload)
        kind = message.get("type")
        if kind == "alert_scheme_test":
            return {"action": "test"}
        with closing(sqlite3.connect(self.database, timeout=2)) as db, db:
            if kind == "alert_media_ready":
                return self._media(db, message)
            if kind != "alert_record":
                raise ValueError("unsupported message type")

            # 标准报文读 data；旧设备可能只有顶层字段。
            data = message["data"] if isinstance(message.get("data"), dict) else message
            key = event_key(message, data)
            fields = tuple(text(data.get(k)) or text(message.get(k))
                           for k in ("camera_id", "event_type", "event_name", "timestamp"))
            if key.startswith("unkeyed:") and not any(fields):
                raise ValueError("empty alert")
            result = db.execute(
                "INSERT INTO alerts VALUES (?, ?, ?, ?, ?) ON CONFLICT(event_key) DO NOTHING",
                (key, *fields),
            )
            # 先到的是 MQTT 摘要时，后到的 HTTP 重复件仍有机会补图。
            saved = save_images(self.image_dir, key, message) if self.image_dir else 0
            return {"action": "inserted" if result.rowcount else "duplicate",
                    "keyed": not key.startswith("unkeyed:"), "images_saved": saved}

    @staticmethod
    def _media(db, message):
        record = text(message.get("alert_record_id"))
        storage = message.get("object_storage")
        if not record or not isinstance(storage, dict):
            raise ValueError("invalid media notice")
        objects = storage.get("objects") or []
        if not isinstance(objects, list):
            raise ValueError("invalid objects")
        status = text(storage.get("status"))
        if status not in ("uploaded", "partial", "failed", "pending"):
            status = "unknown"
        scheme = text(storage.get("push_scheme_id"))
        for item in objects:
            if not isinstance(item, dict) or not text(item.get("object_key")):
                raise ValueError("missing object key")
            db.execute(
                "INSERT INTO media VALUES (?, ?, ?, ?) ON CONFLICT DO NOTHING",
                (record, scheme, text(item.get("media_type")), text(item["object_key"])),
            )
        return {"action": "media", "status": status, "added": db.total_changes}
