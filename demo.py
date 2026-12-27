"""无需设备、账号或外部服务。本地发送五次 HTTP 请求并核对落库结果。"""

from contextlib import closing
from http.client import HTTPConnection
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Thread

from alerts import AlertStore
from http_receiver import make_server, PATH


SAMPLES = Path(__file__).with_name("samples")


def main():
    cases = [
        ("test", "test"),
        ("alert", "inserted"),
        ("alert", "duplicate"),
        ("media", "media"),
        ("attendance", "inserted"),
    ]
    with TemporaryDirectory() as tmp:
        database = Path(tmp) / "demo.sqlite3"
        with make_server("127.0.0.1", 0, AlertStore(database)) as server:
            worker = Thread(target=server.serve_forever, args=(0.05,))
            worker.start()
            try:
                for name, action in cases:
                    payload = (SAMPLES / f"{name}.json").read_bytes()
                    with closing(HTTPConnection(*server.server_address, timeout=4)) as conn:
                        conn.request("POST", PATH, payload, {"Content-Type": "application/json"})
                        response = conn.getresponse()
                        result = json.load(response)
                        if response.status != 200 or result.get("action") != action:
                            raise RuntimeError(f"{name}: HTTP {response.status}, {result}")
            finally:
                server.shutdown()
                worker.join()
        with closing(sqlite3.connect(database)) as db:
            events = db.execute("SELECT event_name FROM alerts ORDER BY rowid").fetchall()
            count = db.execute("SELECT count(*) FROM media").fetchone()[0]
            if len(events) != 2 or count != 1:
                raise RuntimeError("event or media count mismatch")
            print(f"验证通过：5 次推送，2 条业务记录（{events[0][0]}、{events[1][0]}），1 个附件索引。")


if __name__ == "__main__":
    main()
