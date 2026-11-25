"""ESP32 环境监测系统 · 后端服务

链路：ESP32(DHT11) --MQTT--> 巴法云 --HTTP(拉取)--> 本服务 --REST--> 大屏

设计要点
1. 私钥不落库：从环境变量 BEMFA_UID / BEMFA_TOPIC 读取，本地调试可放 config.local.json（已 gitignore）
2. 故障不掩盖：数据源不可用时返回 503 + 明确状态，绝不返回 0.0（0℃ 会被误读成真实读数）
3. 读数先校验再入账：超出物理量程的值标记 valid=false，不写入历史曲线

运行：
    set BEMFA_UID=你的私钥            (Windows PowerShell: $env:BEMFA_UID="...")
    python backend.py
"""

import json
import os
import re
import time
from collections import deque

import requests
from flask import Flask, jsonify

try:
    from flask_cors import CORS
except ImportError:  # 未安装 flask-cors 时降级运行，仅影响跨域调试
    CORS = None

BEMFA_API = "http://apis.bemfa.com/va/getmsg"
FETCH_TIMEOUT = 3
HISTORY_MAX = 120

# 物理量程：超出即视为脏数据（DHT11 冷启动常见 0.0 / 85.0 / NaN）
TEMP_MIN, TEMP_MAX = -20.0, 60.0
HUMI_MIN, HUMI_MAX = 0.0, 100.0

START_TS = time.time()


def load_config():
    """优先生效环境变量，其次读同目录的 config.local.json。"""
    uid = (os.environ.get("BEMFA_UID") or "").strip()
    topic = (os.environ.get("BEMFA_TOPIC") or "").strip()

    if not uid:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.local.json")
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as f:
                    cfg = json.load(f)
                uid = str(cfg.get("uid", "")).strip()
                topic = str(cfg.get("topic", "")).strip() or topic
            except (ValueError, OSError):
                pass

    return uid, (topic or "esp32room")


UID, TOPIC = load_config()

app = Flask(__name__)
if CORS:
    CORS(app)

_history = deque(maxlen=HISTORY_MAX)
_last = {"temp": None, "humi": None, "ts": None, "status": "等待数据..."}

TEMP_PATTERNS = [
    re.compile(r"Temp[:：]\s*(-?\d+(?:\.\d+)?)"),
    re.compile(r"当前温度[:：]\s*(-?\d+(?:\.\d+)?)"),
]
HUMI_PATTERNS = [
    re.compile(r"Humi[:：]\s*(-?\d+(?:\.\d+)?)"),
    re.compile(r"当前湿度[:：]\s*(-?\d+(?:\.\d+)?)"),
]


def _pick(patterns, text):
    for pat in patterns:
        m = pat.search(text)
        if m:
            return float(m.group(1))
    return None


def parse_msg(msg):
    """把巴法云的一条消息解析成 (temp, humi)。

    支持两种报文：
      Temp:24.4,Humi:19.0              正常上报
      Alarm:1,当前温度:28.1度           越限告警（无湿度）
    解析不出来返回 None，让上层判定为无效，而不是兜底成 0。
    """
    if not msg:
        return None, None
    return _pick(TEMP_PATTERNS, msg), _pick(HUMI_PATTERNS, msg)


def is_plausible(temp, humi):
    if temp is not None and not (TEMP_MIN <= temp <= TEMP_MAX):
        return False
    if humi is not None and not (HUMI_MIN <= humi <= HUMI_MAX):
        return False
    return True


def _degraded(status, error):
    age = None if _last["ts"] is None else int(time.time()) - _last["ts"]
    return {
        "temp": _last["temp"],
        "humi": _last["humi"],
        "status": status,
        "valid": False,
        "ts": _last["ts"],
        "age_sec": age,
        "error": error,
    }, 503


def fetch_latest():
    """返回 (payload, http_status)。任何异常都变成显式状态，不吞掉。"""
    if not UID:
        return _degraded("未配置私钥", "缺少 BEMFA_UID，请设置环境变量或创建 config.local.json")

    try:
        resp = requests.get(
            BEMFA_API,
            params={"uid": UID, "topic": TOPIC, "type": 1},
            timeout=FETCH_TIMEOUT,
        )
        body = resp.json()
    except requests.RequestException as exc:
        return _degraded("数据源不可用", str(exc))
    except ValueError:
        return _degraded("数据源返回非 JSON", "response is not json")

    if body.get("code") != 0:
        return _degraded("数据源错误码 %s" % body.get("code"), str(body.get("message", "")))

    data = body.get("data") or []
    if not data:
        return _degraded("等待设备上报", "empty data")

    temp, humi = parse_msg(data[0].get("msg", ""))
    if temp is None and humi is None:
        return _degraded("报文无法解析", str(data[0].get("msg", ""))[:80])

    if not is_plausible(temp, humi):
        # 脏数据：不写历史、不覆盖 last，只报状态
        return _degraded("传感器数据异常", "读数超出量程 temp=%s humi=%s" % (temp, humi))

    now = int(time.time())
    _last.update({"temp": temp, "humi": humi, "ts": now, "status": "正常运行"})
    _history.append({"ts": now, "temp": temp, "humi": humi})
    return {
        "temp": temp,
        "humi": humi,
        "status": "温度告警" if temp >= 26.0 else "正常运行",
        "valid": True,
        "ts": now,
    }, 200


@app.route("/api/data")
def api_data():
    payload, code = fetch_latest()
    return jsonify(payload), code


@app.route("/api/history")
def api_history():
    return jsonify({"count": len(_history), "data": list(_history)}), 200


@app.route("/api/health")
def api_health():
    return jsonify(
        {
            "uid_configured": bool(UID),
            "topic": TOPIC,
            "uptime_sec": int(time.time() - START_TS),
            "samples": len(_history),
        }
    ), 200


if __name__ == "__main__":
    if not UID:
        print("[warn] 未读取到 BEMFA_UID：接口将返回 503，请设置环境变量或 config.local.json")
    print("后端已启动 -> http://127.0.0.1:5000/api/data")
    app.run(host="0.0.0.0", port=5000)
