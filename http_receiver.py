"""接收设备主动推送的 JSON，而不是调用设备的管理 API。"""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import secrets
import sqlite3

from alerts import AlertStore, MAX_BYTES


PATH = "/alerts/receive"


class Receiver(BaseHTTPRequestHandler):
    timeout = 5

    def log_message(self, *args):
        # 避免默认访问日志记录带参数的 URL。
        pass

    def reply(self, http_status, **result):
        body = json.dumps({"code": 0 if http_status == 200 else http_status, **result}).encode()
        self.send_response(http_status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path != PATH:
            return self.reply(404)
        if self.server.token:
            auth = self.headers.get("Authorization", "").encode("utf-8")
            if not secrets.compare_digest(auth, b"Bearer " + self.server.token):
                return self.reply(401)
        if self.headers.get_content_type() != "application/json":
            return self.reply(415)
        lengths = self.headers.get_all("Content-Length", [])
        if self.headers.get("Transfer-Encoding") or len(lengths) != 1:
            return self.reply(411)
        try:
            size = int(lengths[0])
        except ValueError:
            return self.reply(400)
        if size > MAX_BYTES:
            return self.reply(413)
        if size <= 0:
            return self.reply(400)
        try:
            body = self.rfile.read(size)
        except TimeoutError:
            return self.reply(408)
        if len(body) != size:
            return self.reply(400)
        try:
            result = self.server.store.receive(body)
        except ValueError:
            return self.reply(400)
        except (sqlite3.Error, OSError):
            return self.reply(503)
        print("HTTP", result, flush=True)
        self.reply(200, **result)

    do_PUT = do_POST
    do_PATCH = do_POST


def make_server(host, port, store, token=""):
    if host != "127.0.0.1" and len(token) < 24:
        raise ValueError("非本机监听需设置至少 24 位的 XULU_RECEIVER_TOKEN")
    if token and (not token.isascii() or not token.isprintable() or " " in token):
        raise ValueError("接收端令牌须使用不带空格的可见 ASCII 字符")
    server = ThreadingHTTPServer((host, port), Receiver)
    server.store = store
    server.token = token.encode()
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--db", default="alerts.sqlite3")
    parser.add_argument("--image-dir", help="可选：保存随报文发送的 JPEG / PNG 图片")
    args = parser.parse_args()
    store = AlertStore(args.db, args.image_dir)
    try:
        server = make_server(args.host, args.port, store, os.getenv("XULU_RECEIVER_TOKEN", ""))
    except ValueError as exc:
        parser.error(str(exc))
    with server:
        print(f"HTTP http://{args.host}:{server.server_port}{PATH}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
