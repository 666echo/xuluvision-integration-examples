"""使用 Paho MQTT 2.x 订阅设备推送主题。该程序不是 Broker。"""

import argparse
import os
import sqlite3
import sys

import paho.mqtt.client as mqtt

from alerts import AlertStore


def subscriber(store, topic):
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)

    def connected(client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            print("Broker 拒绝连接，请检查认证配置", file=sys.stderr, flush=True)
            return
        # 每次重连后重新订阅。
        result, _ = client.subscribe(topic, qos=0)
        if result != mqtt.MQTT_ERR_SUCCESS:
            raise RuntimeError("无法发送订阅请求")

    def subscribed(client, userdata, mid, reason_codes, properties):
        if not reason_codes or any(code.is_failure for code in reason_codes):
            raise RuntimeError("订阅被拒绝，请检查主题和权限")
        print("MQTT subscribed", flush=True)

    def received(client, userdata, message):
        try:
            result = store.receive(message.payload)
        except ValueError:
            print("MQTT invalid payload", file=sys.stderr, flush=True)
        except (sqlite3.Error, OSError):
            print("MQTT storage failed", file=sys.stderr, flush=True)
        else:
            print("MQTT", result, flush=True)

    client.on_connect = connected
    client.on_subscribe = subscribed
    client.on_message = received
    return client


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int)
    parser.add_argument("--topic", default="alarm/test")
    parser.add_argument("--db", default="alerts.sqlite3")
    parser.add_argument("--tls", action="store_true")
    parser.add_argument("--ca", help="私有 CA 的 PEM 文件，隐含 --tls")
    args = parser.parse_args()
    tls = bool(args.tls or args.ca)
    if not args.topic or "+" in args.topic or "#" in args.topic:
        parser.error("请使用设备配置的单个确切主题")
    if args.host not in ("localhost", "127.0.0.1", "::1") and not tls:
        parser.error("远程 Broker 请使用 --tls 或 --ca")
    user = os.getenv("MQTT_USER")
    password = os.getenv("MQTT_PASSWORD")
    if password and not user:
        parser.error("请设置 MQTT_USER")
    client = subscriber(AlertStore(args.db), args.topic)
    if user:
        client.username_pw_set(user, password)
    if tls:
        client.tls_set(ca_certs=args.ca)
    client.connect(args.host, args.port or (8883 if tls else 1883), keepalive=60)
    try:
        client.loop_forever()
    except KeyboardInterrupt:
        pass
    finally:
        client.disconnect()


if __name__ == "__main__":
    main()
