"""
ICTC Wi-Fi Sensing (CSI - Channel State Information) Engine v3.3.0:
- Ho tro 3 nguon du lieu:
  1. USB Serial (COM3, COM4...) doc truc tiep goi CSI_DATA tu mach ESP32-S3 (921600 baud).
  2. HTTP Webhook (POST /api/wifi-csi/ingest) cho mang nhieu mach ESP32-S3 gui qua LAN.
  3. Simulator Mode (Gia lap song Wi-Fi CSI) de kiem thu giao dien & Sensor Fusion khong can phan cung.
- Xu ly tin hieu thuan numpy (<2% CPU):
  Tach bien do Amplitude -> Cua so truot 40 goi -> Top-20 subcarriers nhay nhat -> Motion Index
  -> Phan loai: EMPTY / OCCUPIED_STILL / ACTIVE_MOTION + uoc luong mat do nguoi.
"""

from collections import deque
import math
import re
import threading
import time
from typing import Callable

import numpy as np

from app.config import settings


def parse_esp_csi_line(line: str) -> tuple[int, np.ndarray] | None:
    """
    Phan tich dong CSI_DATA tu firmware Espressif esp-csi:
    CSI_DATA,CSI_DATA,<mac>,<rssi>,...,[Im0,Re0,Im1,Re1,...]
    Tra ve (rssi, amplitudes_1d) hoac None neu khong hop le.
    """
    if not line or "CSI_DATA" not in line:
        return None
    m = re.search(r"\[([^\]]+)\]", line)
    if not m:
        return None
    raw_nums = []
    for tok in m.group(1).replace(",", " ").split():
        try:
            raw_nums.append(float(tok))
        except ValueError:
            continue
    if len(raw_nums) < 16:
        return None

    # Espressif luu xen ke Imaginary, Real -> ghep cap tinh bien do sqrt(Re^2 + Im^2)
    n_pairs = len(raw_nums) // 2
    arr = np.array(raw_nums[: n_pairs * 2], dtype=np.float32).reshape(n_pairs, 2)
    amps = np.sqrt(arr[:, 0] ** 2 + arr[:, 1] ** 2)
    # Loai bo guard subcarriers o 2 dau va DC subcarrier o giua
    if len(amps) >= 32:
        amps = amps[4:-4]

    rssi = -55
    parts = line.split(",")
    if len(parts) > 3:
        try:
            rssi = int(parts[3])
        except ValueError:
            pass
    return rssi, amps


def list_serial_ports() -> list[dict]:
    try:
        import serial.tools.list_ports as lp
        return [{"device": p.device, "description": p.description} for p in lp.comports()]
    except Exception:
        return []


class WiFiCSIEngine:
    def __init__(self, on_motion_alert: Callable[[dict], None] | None = None):
        self.on_motion_alert = on_motion_alert
        self.lock = threading.Lock()
        self.running = True

        self.mode = settings.wifi_csi_mode  # off | serial | webhook | simulator
        self.com_port = settings.wifi_csi_com_port
        self.baudrate = 921600
        self.sim_scenario = "empty"  # empty | still | motion | crowd

        self.connected = False
        self.last_packet_ts = 0.0
        self.packet_count = 0
        self.rssi = -55
        self.node_ids: set[str] = set()

        self._amp_window: deque[np.ndarray] = deque(maxlen=40)
        self._history: deque[dict] = deque(maxlen=60)
        self._baseline_std = 1.8
        self._calibrating_until = 0.0
        self._calib_samples: list[float] = []

        self.motion_index = 0.0
        self.presence_state = "OFFLINE"  # OFFLINE | EMPTY | OCCUPIED_STILL | ACTIVE_MOTION
        self.occupancy_estimate = "0 người"
        self._active_motion_since = 0.0
        self._last_alert_ts = 0.0
        self._last_error = ""

        threading.Thread(target=self._worker_loop, daemon=True).start()

    def configure(self, mode: str | None = None, com_port: str | None = None, sim_scenario: str | None = None):
        with self.lock:
            if mode in ("off", "serial", "webhook", "simulator"):
                self.mode = mode
                self._amp_window.clear()
                self._last_error = ""
                if mode == "off":
                    self.connected = False
                    self.presence_state = "OFFLINE"
                    self.motion_index = 0.0
                    self.occupancy_estimate = "Chưa bật"
            if com_port is not None:
                self.com_port = com_port.strip()
            if sim_scenario in ("empty", "still", "motion", "crowd"):
                self.sim_scenario = sim_scenario

    def start_calibration(self, seconds: int = 10):
        with self.lock:
            self._calib_samples = []
            self._calibrating_until = time.time() + max(3, min(30, seconds))

    def is_active_motion(self, max_age_seconds: float = 8.0) -> bool:
        with self.lock:
            if not self.connected or (time.time() - self.last_packet_ts) > max_age_seconds:
                return False
            return self.presence_state == "ACTIVE_MOTION"

    def ingest_amplitudes(self, amps: np.ndarray, rssi: int = -55, node_id: str = "esp32-s3-1"):
        if amps is None or len(amps) < 8:
            return
        now = time.time()
        alert_payload = None

        with self.lock:
            self.connected = True
            self.last_packet_ts = now
            self.packet_count += 1
            self.rssi = int(rssi)
            self.node_ids.add(node_id)

            # Chuan hoa chieu dai vector neu node gui so subcarrier khac nhau
            if self._amp_window and len(self._amp_window[0]) != len(amps):
                self._amp_window.clear()
            self._amp_window.append(amps.astype(np.float32))

            if len(self._amp_window) >= 8:
                mat = np.stack(list(self._amp_window), axis=0)  # [T, K]
                sub_std = np.std(mat, axis=0)
                top_k = np.sort(sub_std)[-min(20, len(sub_std)) :]
                raw_var = float(np.mean(top_k))

                if now < self._calibrating_until:
                    self._calib_samples.append(raw_var)
                    if self._calib_samples:
                        self._baseline_std = max(0.35, float(np.median(self._calib_samples)))
                elif self._calibrating_until > 0.0:
                    self._calibrating_until = 0.0

                idx = round(raw_var / max(0.35, self._baseline_std), 2)
                self.motion_index = idx

                if idx < 1.6:
                    self.presence_state = "EMPTY"
                    self.occupancy_estimate = "0 người"
                    self._active_motion_since = 0.0
                elif idx < 3.2:
                    self.presence_state = "OCCUPIED_STILL"
                    self.occupancy_estimate = "1 người (ngồi/đứng yên)"
                    self._active_motion_since = 0.0
                else:
                    self.presence_state = "ACTIVE_MOTION"
                    if idx >= 7.0:
                        self.occupancy_estimate = "3–4+ người (ước lượng)"
                    elif idx >= 5.0:
                        self.occupancy_estimate = "2–3 người (ước lượng)"
                    else:
                        self.occupancy_estimate = "1–2 người (đang di chuyển)"

                    if self._active_motion_since == 0.0:
                        self._active_motion_since = now
                    elif (
                        settings.wifi_csi_alert_enabled
                        and (now - self._active_motion_since) >= 5.0
                        and (now - self._last_alert_ts) >= settings.alert_cooldown_seconds
                    ):
                        self._last_alert_ts = now
                        alert_payload = {
                            "motion_index": idx,
                            "occupancy_estimate": self.occupancy_estimate,
                            "node_id": node_id,
                            "rssi": self.rssi,
                        }

                # Ghi lich su bieu do moi ~0.4s
                if not self._history or (now - self._history[-1]["ts"]) >= 0.4:
                    self._history.append({
                        "ts": round(now, 2),
                        "motion_index": self.motion_index,
                        "state": self.presence_state,
                    })

        if alert_payload and self.on_motion_alert:
            try:
                self.on_motion_alert(alert_payload)
            except Exception:
                pass

    def ingest_raw_line(self, line: str, node_id: str = "esp32-s3-1") -> bool:
        parsed = parse_esp_csi_line(line)
        if not parsed:
            return False
        rssi, amps = parsed
        self.ingest_amplitudes(amps, rssi=rssi, node_id=node_id)
        return True

    def get_status(self) -> dict:
        with self.lock:
            now = time.time()
            stale = (now - self.last_packet_ts) > 6.0 if self.last_packet_ts > 0 else True
            if self.mode == "webhook" and stale:
                self.connected = False
            calibrating_left = max(0, int(self._calibrating_until - now)) if now < self._calibrating_until else 0
            return {
                "mode": self.mode,
                "com_port": self.com_port,
                "sim_scenario": self.sim_scenario,
                "connected": self.connected and not stale,
                "presence_state": self.presence_state if (self.connected and not stale) else "OFFLINE",
                "motion_index": self.motion_index,
                "baseline_std": round(self._baseline_std, 2),
                "occupancy_estimate": self.occupancy_estimate,
                "rssi": self.rssi,
                "packet_count": self.packet_count,
                "nodes": sorted(list(self.node_ids)),
                "calibrating_seconds_left": calibrating_left,
                "alert_enabled": settings.wifi_csi_alert_enabled,
                "error": self._last_error,
                "history": list(self._history),
            }

    def _run_simulator_step(self, step: int):
        base = np.linspace(18.0, 26.0, 52, dtype=np.float32)
        scen = self.sim_scenario
        if scen == "empty":
            noise = np.random.normal(0.0, 1.3, 52).astype(np.float32)
            rssi = -52
        elif scen == "still":
            breath = 2.6 * math.sin(step * 0.25)
            noise = np.random.normal(0.0, 2.5, 52).astype(np.float32) + breath
            rssi = -56
        elif scen == "motion":
            wave = 6.5 * math.sin(step * 0.7)
            noise = np.random.normal(0.0, 6.2, 52).astype(np.float32) + wave
            rssi = -61
        else:  # crowd
            wave = 11.0 * math.sin(step * 0.9)
            noise = np.random.normal(0.0, 11.5, 52).astype(np.float32) + wave
            rssi = -66
        self.ingest_amplitudes(np.abs(base + noise), rssi=rssi, node_id="sim-esp32-s3")

    def _worker_loop(self):
        step = 0
        ser = None
        while self.running:
            mode = self.mode
            if mode == "simulator":
                if ser is not None:
                    try:
                        ser.close()
                    except Exception:
                        pass
                    ser = None
                step += 1
                self._run_simulator_step(step)
                time.sleep(0.12)
                continue

            if mode == "serial":
                port = self.com_port
                if not port:
                    self._last_error = "Chưa chọn cổng COM cho ESP32-S3."
                    self.connected = False
                    time.sleep(1.0)
                    continue
                try:
                    import serial
                    if ser is None or not ser.is_open or ser.port != port:
                        if ser is not None:
                            ser.close()
                        ser = serial.Serial(port, self.baudrate, timeout=1.0)
                        self._last_error = ""
                    raw = ser.readline().decode("utf-8", errors="ignore").strip()
                    if raw:
                        self.ingest_raw_line(raw, node_id=f"usb-{port}")
                except ImportError:
                    self._last_error = "Thiếu thư viện pyserial (cài: pip install pyserial)."
                    self.connected = False
                    time.sleep(3.0)
                except Exception as e:
                    self._last_error = f"Lỗi đọc cổng {port}: {e}"
                    self.connected = False
                    if ser is not None:
                        try:
                            ser.close()
                        except Exception:
                            pass
                        ser = None
                    time.sleep(2.0)
                continue

            # off or webhook mode
            if ser is not None:
                try:
                    ser.close()
                except Exception:
                    pass
                ser = None
            time.sleep(0.5)
