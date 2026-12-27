from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import secrets
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event, Thread
import unittest

from alerts import AlertStore, MAX_BYTES
from http_receiver import make_server, PATH


def sample(name):
    return (Path(__file__).resolve().parents[1] / "samples" / f"{name}.json").read_bytes()


class StoreTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "alerts.sqlite3"
        self.store = AlertStore(self.db)

    def query(self, sql):
        with closing(sqlite3.connect(self.db)) as db:
            return db.execute(sql).fetchall()

    def test_connectivity_is_not_an_alert(self):
        self.assertEqual(self.store.receive(sample("test")), {"action": "test"})
        self.assertFalse(self.query("SELECT * FROM alerts"))

    def test_wrapped_fields_and_dedup_after_restart(self):
        obj = json.loads(sample("alert"))
        obj["event_name"] = "old"
        obj["custom_fields"]["event_name"] = "extra"
        obj["new_field"] = {"version": 1}
        self.assertEqual(self.store.receive(json.dumps(obj).encode())["action"], "inserted")
        self.assertEqual(AlertStore(self.db).receive(sample("alert"))["action"], "duplicate")
        self.assertEqual(self.query("SELECT camera_id, event_name FROM alerts"),
                         [("demo-camera-03", "区域入侵")])

    def test_concurrent_retries(self):
        with ThreadPoolExecutor(max_workers=5) as pool:
            results = list(pool.map(self.store.receive, [sample("alert")] * 10))
        self.assertEqual(sum(r["action"] == "inserted" for r in results), 1)

    def test_attendance_uses_event_even_if_local_id_changes(self):
        self.store.receive(sample("attendance"))
        obj = json.loads(sample("attendance"))
        obj["alert_record_id"] = "local-copy"
        self.assertEqual(self.store.receive(json.dumps(obj).encode())["action"], "duplicate")
        obj["event_id"] = obj["attendance"]["event_id"] = "other"
        self.assertEqual(self.store.receive(json.dumps(obj).encode())["action"], "inserted")

    def test_missing_ids_do_not_merge_unrelated_alerts(self):
        for _ in range(2):
            result = self.store.receive(b'{"type":"alert_record","event_type":"target"}')
            self.assertFalse(result["keyed"])
            self.assertEqual(result["action"], "inserted")

    def test_partial_media_before_alert_and_repeated_notices(self):
        result = self.store.receive(sample("media"))
        self.assertEqual(result, {"action": "media", "status": "partial", "added": 1})
        self.assertFalse(self.query("SELECT * FROM alerts"))
        self.store.receive(sample("alert"))
        self.assertEqual(self.store.receive(sample("media"))["added"], 0)
        obj = json.loads(sample("media"))
        storage = obj["object_storage"]
        storage["objects"].append({"media_type": "video", "object_key": "demo/001.mp4"})
        storage["status"] = "uploaded"
        self.assertEqual(self.store.receive(json.dumps(obj).encode())["added"], 1)
        storage["push_scheme_id"] = "demo-http-2"
        self.assertEqual(self.store.receive(json.dumps(obj).encode())["added"], 2)
        self.assertEqual(self.query("SELECT count(*) FROM alerts"), [(1,)])

    def test_bad_attachment_rolls_back_batch(self):
        obj = json.loads(sample("media"))
        obj["object_storage"]["objects"].append({})
        with self.assertRaises(ValueError):
            self.store.receive(json.dumps(obj).encode())
        self.assertFalse(self.query("SELECT * FROM media"))

    def test_images_opt_in_and_no_overwrite_on_duplicate(self):
        images = self.db.parent / "images"
        obj = json.loads(sample("alert"))
        obj["drawn_image_base64"] = ("data:image/png;base64,"
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")
        obj["original_image_base64"] = "data:image/jpeg;base64,invalid!"
        body = json.dumps(obj).encode()
        self.assertEqual(self.store.receive(body)["images_saved"], 0)
        self.assertFalse(images.exists())
        store = AlertStore(self.db, images)
        self.assertEqual(store.receive(body)["images_saved"], 1)
        self.assertEqual(store.receive(body)["images_saved"], 0)
        self.assertEqual(len(list(images.glob("*-drawn.png"))), 1)

    def test_invalid_payload(self):
        for value in (b"", b"[]", b"\xff", b'{"type":"other"}', b'{"type":"alert_record"}'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.store.receive(value)

    def test_bind_guard(self):
        with self.assertRaises(ValueError):
            make_server("0.0.0.0", 0, self.store)

    def test_http_auth_verbs_and_limits(self):
        token = secrets.token_hex(24)
        with make_server("127.0.0.1", 0, self.store, token) as server:
            thread = Thread(target=server.serve_forever, args=(0.02,))
            thread.start()

            def request(method="POST", path=PATH, body=sample("alert"), **extra):
                headers = {"Authorization": "Bearer " + token,
                           "Content-Type": "application/json; charset=utf-8", **extra}
                with closing(HTTPConnection(*server.server_address, timeout=3)) as conn:
                    conn.request(method, path, body, headers)
                    response = conn.getresponse()
                    return response.status, json.load(response)

            try:
                self.assertEqual(request(Authorization="")[0], 401)
                self.assertEqual(request(path="/other")[0], 404)
                self.assertEqual(request(body=b"{")[0], 400)
                self.assertEqual(request(**{"Content-Type": "text/plain"})[0], 415)
                self.assertEqual(request(body=b"", **{"Content-Length": str(MAX_BYTES + 1)})[0], 413)
                self.assertEqual(request()[1]["action"], "inserted")
                for method in ("PUT", "PATCH"):
                    status, result = request(method)
                    self.assertEqual((status, result["action"]), (200, "duplicate"))
                status, result = request(body=sample("media"))
                self.assertEqual((status, result["status"], result["added"]), (200, "partial", 1))
            finally:
                server.shutdown()
                thread.join()

    @unittest.skipUnless(os.getenv("XULU_MQTT_TEST_PORT"), "未指定本机专用测试 Broker")
    def test_mqtt_to_http_store(self):
        import paho.mqtt.publish as publish
        from mqtt_receiver import subscriber

        port = int(os.environ["XULU_MQTT_TEST_PORT"])
        topic = "integration/test/" + secrets.token_hex(8)
        ready, saved = Event(), Event()
        client = subscriber(self.store, topic)
        on_subscribe, on_message = client.on_subscribe, client.on_message

        def subscribed(*args):
            on_subscribe(*args)
            ready.set()

        def received(*args):
            on_message(*args)
            saved.set()

        client.on_subscribe = subscribed
        client.on_message = received
        client.connect("127.0.0.1", port)
        client.loop_start()
        try:
            self.assertTrue(ready.wait(5))
            publish.single(topic, sample("alert"), hostname="127.0.0.1", port=port)
            self.assertTrue(saved.wait(5))
            self.assertEqual(self.store.receive(sample("alert"))["action"], "duplicate")
        finally:
            client.disconnect()
            client.loop_stop()


if __name__ == "__main__":
    unittest.main()
