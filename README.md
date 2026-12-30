# 旭鹿科技 · AI 监控盒子选型与视频告警对接

[官网在线试算](https://deernn.com/hardware#sizing) · [离线网页](sizing.html) · [Python 选型](sizing.py) · [本地告警演示](#本地演示)

**同样分析 16 路摄像头，为什么有时需要两台盒子？** 如果只把 4 路带检测框的实时画面送到大屏，参考方案是 1 台 16 路盒子。如果 16 路都要持续输出，单台 24 路盒子也只能输出 12 路，参考方案就变成 2 台 8 路盒子。只发送告警截图不占这里的推流路数。

## AI 监控盒子选型计算器

打开 [sizing.html](sizing.html)，在 GitHub 文件页点击 **Download raw file**，下载后用浏览器打开。单文件，不用启动服务，也不上传输入。切换「车间巡检」和「全量转推」查看差别，还可以下载包含试机记录栏的 TXT 询价清单。

![16 路分析并输出 16 路标注视频：四档设备的分析、推流和总台数对照](sizing-preview.png)

### 怎么算

每次只算一个现场。输入同时分析的路数（1 至 9999）和其中需要标注推流的路数（0 至分析路数），每路最多输出一路标注视频。多个独立现场分别计算后再相加。

| 旭鹿 RK3588 盒子单台分析路数 | 4 | 8 | 16 | 24 |
| --- | ---: | ---: | ---: | ---: |
| 单台标注推流上限 | 4 | 8 | 12 | 12 |

每档所需台数 = `max(向上取整(分析路数 / 单台分析路数), 向上取整(推流路数 / 单台推流上限))`。只比较同档组机，先选台数少的，台数相同时选较小档位。机房服务器仅按分析路数对照 64、128、256、512 路，推流能力另行核定。

这是[本系列的参考配置](https://deernn.com/hardware/rk3588-edge-box)，不是所有 RK3588 设备的通用上限，也不代表最低成本或实测吞吐。试机时请同时运行目标算法和标注推流，核对现场码流、检测频率和延迟。

### Python 调用

在仓库根目录运行，Python 3.10+，无需第三方依赖。两个位置参数依次为分析路数和标注推流路数，后者默认是 0。

```bash
python sizing.py 16 4
python sizing.py 16 16 --json
```

```python
from sizing import size_site

plan = size_site(analyze=16, push=16)
print(plan.count, plan.tier.channels)  # 2 台，每台 8 路
print(plan.per_box, plan.per_push)     # 均分后单台最多分析 8 路、推流 8 路
```

运行 `python -m unittest discover -s tests -p "test_sizing.py"` 验证选型规则。装有 Node.js 时还会比对网页和 Python 的结果。

## 视频告警对接示例

**用 Python 把旭鹿 AI 边缘计算盒、AI 视频分析服务器的告警接到你的平台。**

XuluVision: an offline RK3588 sizing calculator and Python examples for HTTP callbacks and MQTT subscribers.

以仓库装卸区为例：摄像头拍到有人进入作业区，盒子识别后把事件发给你的系统。HTTP 超时重发不应多开一张工单，录像稍后上传也不应再开一张。这套示例演示从接收报文到写入 SQLite 的过程，不需要平台管理员凭证。

[本地演示](#本地演示) · [HTTP 接收](#http-接收) · [MQTT 订阅](#mqtt-订阅) · [报文速查](#报文速查) · [接入排查](#接入排查)

## 本地演示

Python 3.10 或更高版本。HTTP 和本地演示只用标准库，无需设备、数据库服务或外网。

```bash
git clone https://github.com/666echo/xuluvision-integration-examples.git
cd xuluvision-integration-examples
python demo.py
```

看到下面这行即通过：

```text
验证通过：5 次推送，2 条业务记录（区域入侵、无感考勤），1 个附件索引。
```

[demo.py](demo.py) 在本机随机端口启动接收服务，按顺序发送测试、入侵、重复入侵、媒体补发和考勤报文。所有样例均为虚构数据，演示结束即关闭服务并清理临时库。它验证的是**消息接收和去重**，不是摄像头检测精度或硬件跑分。

```mermaid
flowchart LR
    C[摄像头或 NVR] --> A[旭鹿边缘盒子 / AI 视频分析服务器]
    A -->|HTTP JSON| H[HTTP 接收端]
    A -->|MQTT| B[消息代理]
    B --> M[MQTT 订阅端]
    H --> S[按事件去重]
    M --> S
    S --> D[(SQLite)]
    A -. HTTP 媒体通知 .-> H
```

## HTTP 接收

**在接收电脑上运行**以下命令。这里的 `/alerts/receive` 是你自己的接口路径，不是设备管理接口。

```bash
python http_receiver.py
```

另开终端，在同一目录发送样例。Windows PowerShell 请将 `curl` 写成 `curl.exe`。

```bash
curl -H "Content-Type: application/json" --data-binary "@samples/alert.json" http://127.0.0.1:8080/alerts/receive
```

第一次收到 `{"code": 0, "action": "inserted", "keyed": true, "images_saved": 0}`，再发同一条得到 `duplicate`。如果已有同一条记录，首次也会返回 `duplicate`。两者都返回 HTTP 200。

### 让真实设备推送

1. 在接收电脑上停止前面的本地服务，改为监听这台电脑的内网 IP。下面用 PowerShell 生成一枚**接收方自定**的令牌，IP 请换成实际值。
2. 在设备的推送方案中新建 HTTP 方案，按下表填写。在受信任环境中用 `$env:XULU_RECEIVER_TOKEN` 查看本次令牌并填入请求头。不要用设备登录密码、平台令牌或模型 Key。
3. 保存并测试。终端出现 `test` 后，还要把方案绑定到对应摄像头与告警规则。用授权测试画面触发一次真实事件，核对 `inserted` 和数据库记录。

```powershell
$env:XULU_RECEIVER_TOKEN = python -c "import secrets; print(secrets.token_urlsafe(32))"
python http_receiver.py --host 192.168.1.50 --port 8080 --db site.sqlite3
```

| 设备配置项 | 示例 |
| --- | --- |
| 接收 URL | `http://192.168.1.50:8080/alerts/receive`，从设备侧可访问 |
| 方法 | 推荐 `POST`，示例也支持 `PUT`、`PATCH` |
| 请求头 | `Content-Type: application/json`、`Authorization: Bearer <本次令牌>`，替换尖括号及其中内容 |
| 字段映射 | 首次可不填；需要随报文附图时选择原图 `xulu_image_origin`、标注图 `xulu_image_drawn` |

**图片默认不保存。** 需要时在上面的接收命令末尾加 `--image-dir images`，再用有图的 HTTP 事件联调。目录中按事件键的 SHA-256 摘要命名，后缀为 `-original` 或 `-drawn`。只处理 JPEG / PNG 的 Base64 Data URL，不访问设备本地路径，不自动请求对象存储 URL。若先收到 MQTT，再收到 HTTP，同一事件仍可补图。

> HTTP 服务只供本机或隔离的联调网络使用，明文 HTTP 不能保护令牌及截图。非本机监听必须提供至少 24 位令牌。正式接入请使用 HTTPS 网关、独立鉴权、访问控制和生产级 Web 服务。不要把端口直接暴露到公网。

## MQTT 订阅

自备 MQTT Broker。安装依赖后，先订阅设备推送方案中的**相同主题**，再在设备上点测试。

```bash
python -m pip install -r requirements-mqtt.txt
python mqtt_receiver.py --host 127.0.0.1 --port 1883 --topic alarm/test
```

看到 `MQTT subscribed` 后，可以在装有 Mosquitto 客户端的另一终端发布样例：

```bash
mosquitto_pub -h 127.0.0.1 -p 1883 -t alarm/test -f samples/alert.json
```

- `--host` 是 Broker 主机名或 IP，不带协议或主题。远程 Broker 使用 `--tls`（默认 8883）或 `--ca <私有CA文件>`，账号密码从环境变量 `MQTT_USER`、`MQTT_PASSWORD` 读取。
- 设备和订阅端都要能访问 Broker。设备上不要把另一台电脑的地址填成 `127.0.0.1`。发布端和订阅端使用各自的账号及权限。
- 普通设备告警采用 QoS 0，非保留消息。测试发布成功不等于订阅者已入库。需要明确业务接收回执时优先用 HTTP。普通 MQTT 消息不默认带图，媒体补发走 HTTP。
- 两个接收端默认都写当前目录下的 `alerts.sqlite3`。要跨协议去重，两边须指向同一份文件，例如都加 `--db site.sqlite3`。

## 报文速查

| 消息 | 关键字段 | 示例处理 |
| --- | --- | --- |
| [方案测试](samples/test.json) | `type=alert_scheme_test` | 返回 `test`，不生成业务记录 |
| [区域入侵](samples/alert.json) | `type=alert_record`、`alert_record_id` | 首次 `inserted`，重试 `duplicate` |
| [后续媒体](samples/media.json) | `type=alert_media_ready`、`object_storage` | 返回 `media`，只合并附件索引，不新增告警 |
| [无感考勤](samples/attendance.json) | `event_type=contactless_attendance`、`event_id` | 本地记录 ID 可为空，按事件号去重，`review` 是待核验 |

当前标准报文优先读取 `data` 中的 `camera_id`、`event_type`、`event_name` 和 `timestamp`，兼容有类型标识的扁平报文。自定义字段见 `custom_fields`。时间字符串按原值保存，需与设备约定时区。附件按记录、推送方案、媒体类型、对象键合并；`partial`、`pending`、`failed` 都不代表全部上传成功。签名链接可能过期，本例不保存该链接。

已有 Python 业务系统可以直接复用 [alerts.py](alerts.py)：

```python
from alerts import AlertStore

store = AlertStore("site.sqlite3")  # 启动时创建一次

def handle_message(raw_body: bytes):
    result = store.receive(raw_body)
    if result["action"] == "inserted" and result["keyed"]:
        print("新事件已入库，可以在业务系统中处理")
    return result
```

原始报文、人员资料、授权头不写入 SQLite。检查数据库可以运行：

```sql
SELECT event_key, camera_id, event_name, occurred_at FROM alerts ORDER BY rowid DESC LIMIT 10;
SELECT record_id, scheme_id, media_type, object_key FROM media;
```

**接生产系统时**：示例假设单一设备 ID 命名空间。多租户或多台设备可能发生 ID 冲突时，按可信的设备身份隔离库或为唯一键加来源前缀。没有稳定 ID 的有效事件每次单独入库，返回 `keyed: false`，不要据此自动执行开闸等动作。落库去重不等于下游工单只执行一次；正式项目应把业务任务与事件写入放在同一事务里，异步派发并重试。数据库、图片和对象键均按现场数据管理，限制访问与保存周期。

## 接入排查

| 现象 | 先检查 |
| --- | --- |
| 测试通过，正式告警没到 | 是否绑定方案、规则是否触发、接收方是否及时返回 2xx，避免重定向 |
| 返回 401 / 404 | Bearer 令牌是否一致、路径是否精确为 `/alerts/receive` |
| 返回 400 / 411 / 413 / 415 | 检查 JSON 类型、Content-Length、16 MiB 上限、Content-Type。本例不支持分块请求和 GET 查询串推送 |
| 返回 503 | 检查接收目录写权限、磁盘空间和数据库占用 |
| 有告警没有截图 | 测试消息本身无图。检查 HTTP 图片映射、`--image-dir`，以及是否为单独的媒体通知 |
| MQTT 没消息 | 先看订阅确认，再核对 Broker、Topic 大小写和发布/订阅权限 |

运行测试：`python -m unittest discover -s tests -v`。若本机已有允许匿名连接的独立测试 Broker，安装 MQTT 依赖后设置环境变量 `XULU_MQTT_TEST_PORT` 为其端口，再运行测试；否则该项自动跳过。测试仅向回环地址的随机主题发送虚构消息。

## 相关资料

- [旭鹿 AI 边缘计算盒与视频分析服务器选型](https://deernn.com/hardware) · [视频接入和告警输出规格](https://deernn.com/features)
- [仓储物流应用方案](https://deernn.com/industries/warehouse) · [企业微信与 MQTT 工单联调](https://deernn.com/insights/ai-box-wecom-mqtt-alarm-integration)
- [漏报、重复告警与 P95 延迟验收](https://deernn.com/insights/ai-video-box-alarm-validation-python) · [RK3588 负载测试](https://deernn.com/hardware/reports/rk3588-20261022)

反馈问题请提供接收方式、版本、状态码和脱敏的最小报文。请勿上传现场截图、真实设备号、人员信息、令牌或带签名的地址。

[MIT 许可](LICENSE) 适用于本仓库示例代码和文档，不包含设备固件、模型权重或算法实现。
