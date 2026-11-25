"""ESP32 环境监测系统 · 测试集

设计原则
1. 能离线跑的用例放前面：报文解析、量程校验这类纯函数不需要连网，clone 下来就能跑
2. 需要凭证的用例统一用 skipif 跳过，不因为「没配私钥」让整个套件变红
3. 并发用例单独标记，避免每次跑全量都打云端

运行：
    pytest -v                       # 全量（无凭证时自动跳过联网用例）
    pytest -v -m "not network"      # 只跑离线用例
    set BEMFA_UID=... & pytest -v   # 带上凭证跑联网用例
"""

import os
import sys
import threading
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import backend  # noqa: E402

UID = (os.environ.get("BEMFA_UID") or "").strip()
TOPIC = (os.environ.get("BEMFA_TOPIC") or "esp32room").strip()
SERVER = "bemfa.com"
PORT = 9501

needs_uid = pytest.mark.skipif(not UID, reason="未设置 BEMFA_UID，跳过联网用例")


# --------------------------------------------------------------------------
# 一、报文解析（离线）
# --------------------------------------------------------------------------
def test_parse_normal_payload():
    temp, humi = backend.parse_msg("Temp:24.4,Humi:19.0")
    assert temp == pytest.approx(24.4)
    assert humi == pytest.approx(19.0)


def test_parse_alarm_payload_has_no_humidity():
    """告警报文里没有湿度字段，必须返回 None 而不是 0。"""
    temp, humi = backend.parse_msg("Alarm:1,当前温度:28.1度")
    assert temp == pytest.approx(28.1)
    assert humi is None


def test_parse_empty_and_garbage():
    assert backend.parse_msg("") == (None, None)
    assert backend.parse_msg("hello world") == (None, None)
    assert backend.parse_msg(None) == (None, None)


def test_parse_negative_temperature():
    temp, humi = backend.parse_msg("Temp:-8.5,Humi:40")
    assert temp == pytest.approx(-8.5)
    assert humi == pytest.approx(40.0)


# --------------------------------------------------------------------------
# 二、量程校验（离线）
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    "temp,humi,expected",
    [
        (24.4, 55.0, True),
        (0.0, 0.0, True),        # 0 是合法读数，不能当脏数据
        (-8.5, 30.0, True),
        (85.0, 55.0, False),     # DHT11 上电默认值，典型脏数据
        (200.0, 55.0, False),    # 断线时常见
        (24.4, 120.0, False),
        (None, 55.0, True),      # 缺字段不算越界
    ],
)
def test_is_plausible(temp, humi, expected):
    assert backend.is_plausible(temp, humi) is expected


# --------------------------------------------------------------------------
# 三、接口降级语义（离线）
# --------------------------------------------------------------------------
def test_api_data_returns_503_without_credentials(monkeypatch):
    """没配私钥时必须 503 + 明确状态，不能返回 200 和 0.0。"""
    monkeypatch.setattr(backend, "UID", "")
    client = backend.app.test_client()
    resp = client.get("/api/data")
    assert resp.status_code == 503
    body = resp.get_json()
    assert body["valid"] is False
    assert body["status"] == "未配置私钥"
    assert body["temp"] is None


def test_api_health_reports_missing_uid(monkeypatch):
    monkeypatch.setattr(backend, "UID", "")
    client = backend.app.test_client()
    body = client.get("/api/health").get_json()
    assert body["uid_configured"] is False


def test_api_history_shape():
    client = backend.app.test_client()
    body = client.get("/api/history").get_json()
    assert set(body.keys()) == {"count", "data"}
    assert isinstance(body["data"], list)


# --------------------------------------------------------------------------
# 四、联网用例（需要 BEMFA_UID）
# --------------------------------------------------------------------------
@needs_uid
@pytest.mark.network
def test_single_device_can_connect():
    mqtt = pytest.importorskip("paho.mqtt.client")
    client = mqtt.Client(client_id=UID, protocol=mqtt.MQTTv311)
    try:
        client.connect(SERVER, PORT, 60)
        assert client.is_connected()
    finally:
        client.disconnect()


@needs_uid
@pytest.mark.network
def test_fifty_devices_publish_concurrently():
    """50 路并发上报，验证云端接入与消息吞吐。

    注意：巴法云对同一 clientId 只允许一条连接，所以这里每路都用独立 clientId 后缀，
    否则会互相踢下线——这一点在 README 的排障记录里有说明。
    """
    mqtt = pytest.importorskip("paho.mqtt.client")
    ok = []
    lock = threading.Lock()

    def worker(n):
        cid = "%s-%d" % (UID, n)
        cli = mqtt.Client(client_id=cid, protocol=mqtt.MQTTv311)
        try:
            cli.connect(SERVER, PORT, 10)
            cli.publish(TOPIC, "Temp:28.5,Humi:60.0")
            time.sleep(0.05)
            with lock:
                ok.append(n)
        except Exception:
            pass
        finally:
            try:
                cli.disconnect()
            except Exception:
                pass

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(1, 51)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    print("\n并发上报成功 %d/50" % len(ok))
    assert len(ok) >= 45, "并发成功率过低：%d/50" % len(ok)
