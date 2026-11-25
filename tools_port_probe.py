"""端口连通性排查脚本（控制变量法）

背景：接巴法云时一直拿到 rc=-2（连接超时）。密钥、域名、topic 都是从控制台复制的，
肉眼挑不出错。要判断到底是"配置错"还是"网络把端口封了"，就得把变量一个个单独换掉。

用法：
    python tools_port_probe.py            # 探测默认端口组合
    python tools_port_probe.py bemfa.com  # 指定主机

输出：逐个端口给出 可连接 / 超时 / 拒绝，用于区分「网络封锁」与「服务未监听」。
"""

import os
import socket
import sys

SERVER = "bemfa.com"
PORTS = [1883, 8883, 9501]
TIMEOUT = 4.0


def probe(host, port, timeout=TIMEOUT):
    """返回 (状态, 说明)。区分超时与拒绝，两者含义完全不同。"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        code = sock.connect_ex((host, port))
        if code == 0:
            return "OPEN", "端口可达"
        if code in (10060, 110):
            return "TIMEOUT", "连接超时（常见于防火墙/运营商封锁）"
        if code in (10061, 111):
            return "REFUSED", "连接被拒绝（服务未监听或被本地策略拦截）"
        return "ERR", "错误码 %s" % code
    except socket.timeout:
        return "TIMEOUT", "超时"
    except OSError as exc:
        return "ERR", str(exc)
    finally:
        sock.close()


def main():
    host = sys.argv[1] if len(sys.argv) > 1 else SERVER
    print("目标：%s" % host)
    print("-" * 56)
    opened = []
    for port in PORTS:
        state, note = probe(host, port)
        print("  %-6s %-9s %s" % (port, state, note))
        if state == "OPEN":
            opened.append(port)
    print("-" * 56)

    if not (os.environ.get("BEMFA_UID") or "").strip():
        print("提示：未设置 BEMFA_UID，本脚本只测 TCP 可达性，不做鉴权验证。")

    if not opened:
        print("结论：端口全不通 -> 优先怀疑网络层（校园网/热点/运营商），不是代码。")
        return 1
    if 1883 not in opened:
        print("结论：1883 不可达但备用端口可用。这是「网络封锁」而非「配置错误」的典型特征。")
    else:
        print("结论：标准端口可达。若仍连不上，问题在凭据或 topic，不在网络。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
