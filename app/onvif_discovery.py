"""
ONVIF WS-Discovery + Fast LAN RTSP Port-554 Scanner cho He sinh thai ICTC.
Tu dong do tim Camera IP (Hikvision, Dahua, Imou, Ezviz, Tapo, KBVision) trong mang noi bo
ma khong can cai them thu vien ngoai.
"""

from concurrent.futures import ThreadPoolExecutor
import re
import socket
import uuid

WS_DISCOVERY_ADDR = ("239.255.255.250", 3702)


def _get_local_subnet_prefix() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            local_ip = s.getsockname()[0]
        parts = local_ip.split(".")
        if len(parts) == 4:
            return ".".join(parts[:3])
    except Exception:
        pass
    return "192.168.1"


def _rtsp_templates_for_ip(ip: str) -> list[dict]:
    return [
        {"brand": "Hikvision / KBVision", "url": f"rtsp://admin:PASSWORD@{ip}:554/Streaming/Channels/101"},
        {"brand": "Dahua / Imou", "url": f"rtsp://admin:PASSWORD@{ip}:554/cam/realmonitor?channel=1&subtype=0"},
        {"brand": "Ezviz", "url": f"rtsp://admin:VERIFY_CODE@{ip}:554/h264_stream"},
        {"brand": "TP-Link Tapo", "url": f"rtsp://user:PASSWORD@{ip}:554/stream1"},
    ]


def _ws_discovery_probe(timeout: float = 2.0) -> dict[str, dict]:
    found: dict[str, dict] = {}
    msg_id = uuid.uuid4()
    probe_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
    <e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope"
                xmlns:w="http://schemas.xmlsoap.org/ws/2004/08/addressing"
                xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery"
                xmlns:dn="http://www.onvif.org/ver10/network/wsdl">
      <e:Header>
        <w:MessageID>uuid:{msg_id}</w:MessageID>
        <w:To>urn:schemas-xmlsoap-org:ws:2005:04:discovery</w:To>
        <w:Action>http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</w:Action>
      </e:Header>
      <e:Body>
        <d:Probe><d:Types>dn:NetworkVideoTransmitter</d:Types></d:Probe>
      </e:Body>
    </e:Envelope>""".encode("utf-8")

    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.settimeout(timeout)
        sock.sendto(probe_xml, WS_DISCOVERY_ADDR)
        while True:
            try:
                data, addr = sock.recvfrom(8192)
                ip = addr[0]
                text = data.decode("utf-8", errors="ignore")
                brand = "ONVIF IP Camera"
                for b in ("Hikvision", "Dahua", "Imou", "Ezviz", "Tapo", "Axis", "Uniview", "KBVision"):
                    if b.lower() in text.lower():
                        brand = b
                        break
                xaddr_m = re.search(r"http://[0-9a-zA-Z\.\-:]+/onvif[^\s<]*", text)
                found[ip] = {
                    "ip": ip,
                    "brand": brand,
                    "source_type": "ONVIF",
                    "onvif_url": xaddr_m.group(0) if xaddr_m else "",
                    "rtsp_templates": _rtsp_templates_for_ip(ip),
                }
            except socket.timeout:
                break
        sock.close()
    except Exception:
        pass
    return found


def _check_rtsp_port(ip: str) -> str | None:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.28)
            if s.connect_ex((ip, 554)) == 0:
                return ip
    except Exception:
        pass
    return None


def discover_lan_cameras(scan_subnet: bool = True) -> list[dict]:
    """Ket hop WS-Discovery ONVIF va quet nhanh cong RTSP 554 tren mang LAN /24."""
    found = _ws_discovery_probe(timeout=1.8)
    if scan_subnet:
        prefix = _get_local_subnet_prefix()
        ips = [f"{prefix}.{i}" for i in range(1, 255) if f"{prefix}.{i}" not in found]
        with ThreadPoolExecutor(max_workers=64) as ex:
            for hit in ex.map(_check_rtsp_port, ips):
                if hit:
                    found[hit] = {
                        "ip": hit,
                        "brand": "RTSP Camera (Port 554)",
                        "source_type": "RTSP_SCAN",
                        "onvif_url": "",
                        "rtsp_templates": _rtsp_templates_for_ip(hit),
                    }
    return sorted(found.values(), key=lambda x: tuple(int(p) for p in x["ip"].split(".") if p.isdigit()))
