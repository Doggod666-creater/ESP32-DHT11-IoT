# ESP32 智慧农业环境监测系统

> 从传感器到浏览器大屏的一条完整链路：ESP32 + DHT11 采集 → MQTT 上云 → 后端拉取清洗 → ECharts 实时可视化。
> 项目重点不在"能跑"，而在**遇到问题时怎么把根因定位出来**，以及**系统出错时怎么不骗人**。

![python](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)
![platform](https://img.shields.io/badge/platform-ESP32-informational)
![license](https://img.shields.io/badge/license-MIT-green)
[![tests](https://github.com/Doggod666-creater/ESP32-DHT11-IoT/actions/workflows/tests.yml/badge.svg)](https://github.com/Doggod666-creater/ESP32-DHT11-IoT/actions/workflows/tests.yml)

---

## 一、这套东西长什么样

```
┌────────────┐   Wi-Fi/MQTT    ┌──────────────┐   HTTP 拉取   ┌─────────────┐   REST    ┌───────────┐
│  ESP32     │ ──────────────▶ │  巴法云       │ ◀──────────── │ backend.py  │ ────────▶ │dashboard  │
│  + DHT11   │  topic:esp32room│  消息中转     │  getmsg 接口  │  Flask      │  3s 轮询  │  ECharts  │
└────────────┘                 └──────────────┘               └─────────────┘           └───────────┘
     采集                            上云                          清洗 / 校验 / 降级              展示
```

| 层 | 技术 | 职责 |
|---|---|---|
| 感知层 | ESP32-WROOM-32 + DHT11 | 采集温湿度，冷启动脏数据就地过滤 |
| 传输层 | MQTT 3.1.1（巴法云，TCP 9501） | 上行 `Temp:24.4,Humi:19.0`；WiFi 断线自动重连 |
| 服务层 | Python + Flask + requests | 拉取、剥报文、量程校验、历史缓存、降级语义 |
| 展示层 | 原生 HTML + ECharts 5 | 三卡实时值 + 30 点趋势曲线，断链时整页降级 |

---

## 二、快速开始

```bash
git clone https://github.com/Doggod666-creater/ESP32-DHT11-IoT.git
cd ESP32-DHT11-IoT
pip install -r requirements.txt

# 1) 配置巴法云私钥（二选一，推荐环境变量）
export BEMFA_UID=你的私钥            # Windows CMD: set BEMFA_UID=...
export BEMFA_TOPIC=esp32room

# 2) 起后端
python backend.py
# 浏览器打开 dashboard.html，或直接访问 http://127.0.0.1:5000/api/data
```

固件烧录见 [`firmware/esp32_dht11_bemfa/`](firmware/esp32_dht11_bemfa/)，需要在 `esp32_dht11_bemfa.ino` 顶部填 WiFi 账号与巴法云私钥。

> **密钥不入库**：仓库里没有任何真实私钥。`config.local.json` 已写进 `.gitignore`，只保留 `config.example.json` 作为模板。

---

## 三、接口

| 方法 | 路径 | 说明 | 正常返回 |
|---|---|---|---|
| GET | `/api/data` | 最新一条读数 | `200` + `{temp, humi, status, valid, ts}` |
| GET | `/api/history` | 内存环形缓冲里的历史点（最多 120 条） | `200` + `{count, data:[{ts,temp,humi}]}` |
| GET | `/api/health` | 是否配好私钥、运行时长、样本数 | `200` + `{uid_configured, topic, uptime_sec, samples}` |

**降级约定**：数据源断开、报文解析失败、读数超出物理量程、私钥缺失——一律返回 `503`，并在 body 里带 `status`（人可读）与 `error`（机器可读），同时附上最后一次有效读数和 `age_sec`。

这是有意设计的。**用 `200 + temp:0.0` 表示"取不到数据"，等于把故障伪装成 0℃，而 0℃ 是一个合法的真实读数。**

---

## 四、测试

```bash
pytest -v                     # 全量：14 passed, 2 skipped（无凭证时联网用例自动跳过）
pytest -v -m "not network"    # 只跑离线用例
BEMFA_UID=... pytest -v       # 带上凭证，跑 50 路并发上报
```

| 类别 | 用例 | 是否需要凭证 |
|---|---|---|
| 报文解析 | 正常报文 / 告警报文无湿度 / 空串 / 乱码 / 负温度 | 否 |
| 量程校验 | 参数化 7 组，含 `0.0` 合法、`85.0` 与 `200.0` 判脏 | 否 |
| 接口降级 | 未配私钥返回 503、health 如实上报、history 结构 | 否 |
| 联网 | 单设备连接、50 路并发上报（成功率 ≥ 90%） | 是 |

设计要求：**clone 下来不配任何东西就能跑绿**。需要凭证的用例用 `skipif` 跳过，而不是让整个套件变红——否则新人第一眼看到的就是一片失败，会直接关掉页面。

---

## 五、三个排障记录（面试常问）

### 1. 平台连不上：`rc=-2` 到底是密钥错还是网络错

换平台调试时一直返回 `rc=-2`（连接超时）。密钥、地址、topic 三样都是刚复制的，肉眼看不出问题。

做法是**控制变量**：写脚本把「平台地址 / 端口 / 密钥」三个变量单独替换，交叉比对。结果很明确——换密钥无效，换地址无效，**只有端口从 1883/8883 换成 9501 才通**。结论：当前网络（校园网 / 手机热点）对 1883、8883 做了封锁，不是配置错误。

脚本保留在 [`tools_port_probe.py`](tools_port_probe.py)。

> 这条经验后来复用了两次：一次是 V3.0 里后端和设备抢 MQTT 连接（同一 clientId 只允许一条连接，后端一上线设备就被踢），一次是排查前端跨域。**先证明"不是哪一层"，再改代码。**

### 2. DHT11 冷启动吐 `0.0`

上电前几帧固定输出 `0.0℃ / 0.0%`，直接上云会在曲线上打出一个个深坑，看起来像"棚里结冰了"。

判据给了两条：**室内环境不可能 0℃** + **连续几帧后突变为正常量级**。两条同时成立才判脏，单条会误杀真实的低温读数。

### 3. 后端吞掉异常，返回 `0.0`

早期版本 `except` 分支直接 `return jsonify({"temp": 0.0, ...})`。后果是：网络断了、平台挂了、密钥过期了，大屏显示的都是 `0.0℃`，而且**状态栏写着"等待数据"**——一个不痛不痒的字。

现在改成 `503` + `valid:false` + `age_sec`，前端把 `null` 渲染成 `—`。**故障要长得像故障。**

更细的过程记在 [`docs/troubleshooting.md`](docs/troubleshooting.md)。

---

## 六、目录结构

```
.
├── backend.py                     # Flask 服务：拉取 / 解析 / 校验 / 降级
├── dashboard.html                 # ECharts 大屏（null 安全、断链降级）
├── tools_port_probe.py            # 端口封锁排查脚本（控制变量法）
├── tests/test_iot.py              # 16 个用例：解析 / 量程 / 降级 / 并发
├── firmware/esp32_dht11_bemfa/    # Arduino 固件与烧录说明
├── docs/
│   ├── troubleshooting.md         # 完整排障记录
│   └── images/                    # 接线图、串口日志、压测报告、大屏截图
├── requirements.txt
├── pytest.ini
├── config.example.json
└── LICENSE
```

---

## 七、运行效果

| 接线 | 串口 |
|---|---|
| ![wiring](docs/images/hardware_wiring.jpg) | ![serial](docs/images/serial_monitor.png) |

| 大屏 | 压测报告 |
|---|---|
| ![dashboard](docs/images/web_dashboard_normal.png) | ![report](docs/images/pytest_test_report.png) |

---

## 八、已知限制

- 巴法云单 topic、单 clientId 只允许一条 MQTT 连接，多端同时订阅会互相踢线；后端因此改用 HTTP 接口读取，避免与设备抢连接。
- 历史数据存在进程内存里，重启即清空；持久化方案（SQLite 落库 + 按时间窗查询）在后续版本里做。
- DHT11 精度为 ±2℃ / ±5%RH，只适合演示与趋势观察，不适合做控制闭环的输入。

## License

[MIT](LICENSE) © 2026 尚千贺
