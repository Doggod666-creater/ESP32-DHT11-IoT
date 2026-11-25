# ESP32 固件

## 依赖库

Arduino IDE → 库管理器安装：

- `PubSubClient`（MQTT 客户端）
- `DHT sensor library`（Adafruit，附带 `Adafruit Unified Sensor`）

开发板选择：`ESP32 Dev Module`（Arduino-ESP32 核心包 ≥ 2.0）

## 接线

| DHT11 | ESP32 |
|---|---|
| VCC | 3V3 |
| GND | GND |
| DATA | GPIO4 |

DATA 与 VCC 之间建议加 4.7kΩ～10kΩ 上拉电阻。接线实拍见 [`../../docs/images/hardware_wiring.jpg`](../../docs/images/hardware_wiring.jpg)。

## 烧录前必须改的三处

打开 `esp32_dht11_bemfa.ino`，把顶部这三个占位符替换成你自己的：

```cpp
const char* ssid     = "YOUR_WIFI_SSID";
const char* password = "YOUR_WIFI_PASSWORD";
const char* clientId = "YOUR_BEMFA_PRIVATE_KEY";   // 巴法云私钥，同时充当 MQTT clientId
```

`topic` 默认 `esp32room`，需与后端 `BEMFA_TOPIC` 一致。

> **不要把真实值提交回仓库。** 本仓库的固件只保留占位符。

## 上报格式

```
Temp:24.4,Humi:19.0              正常
Temp:28.1,Humi:60.0,Alarm:1      温度 ≥ 26℃ 追加告警标记
```

采集周期 5 秒。`isnan()` 与 `0` 值就地丢弃——这是第一道过滤，服务端还有第二道量程校验，两层互不依赖。

## 常见问题

**串口一直打点（`.....`）**：WiFi 连不上。确认 SSID 不是 5GHz 专网（ESP32 只支持 2.4GHz）。

**连上 WiFi 但 MQTT 反复重连**：多半是私钥填错，或 9501 端口被网络封锁。先跑仓库根目录的 `tools_port_probe.py` 确认端口可达，再查凭据。

**温度恒定不动**：DHT11 采样间隔低于 1 秒会返回上一次的值，属器件特性，不是代码问题。
