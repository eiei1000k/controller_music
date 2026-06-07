import importlib.util
import math
import sys
import time
from pathlib import Path
from typing import Any, cast


def _load_hid_binary_extension():
    for entry in sys.path:
        if not entry:
            continue

        base = Path(entry)
        if not base.exists() or not base.is_dir():
            continue

        for candidate in sorted(base.glob("hid*.pyd")):
            sys.modules.pop("hid", None)
            spec = importlib.util.spec_from_file_location("hid", candidate)
            if spec is None or spec.loader is None:
                continue

            module = importlib.util.module_from_spec(spec)
            sys.modules["hid"] = module
            spec.loader.exec_module(module)
            return module

    return None


def _load_hid_module():
    try:
        import hid as hid_module

        return hid_module
    except ImportError as exc:
        hid_module = _load_hid_binary_extension()
        if hid_module is not None:
            return hid_module

        raise ImportError(
            "hid を読み込めませんでした。競合する hid パッケージを削除し、hidapi をインストールしてください: pip uninstall hid ; pip install hidapi"
        ) from exc


hid = cast(Any, _load_hid_module())

NINTENDO_VENDOR_ID = 0x057E
JOYCON_L_PRODUCT_ID = 0x2006
JOYCON_R_PRODUCT_ID = 0x2007
PRO_CONTROLLER_PRODUCT_ID = 0x2009

NEUTRAL_RUMBLE = bytes([0x00, 0x01, 0x40, 0x40])


def create_hid_device() -> Any:
    if hasattr(hid, "device"):
        return hid.device()
    if hasattr(hid, "Device"):
        return hid.Device()

    raise AttributeError("hid モジュールに device / Device がありません")


def _device_sort_key(info):
    return (
        int(info.get("vendor_id") or 0),
        int(info.get("product_id") or 0),
        str(info.get("product_string") or ""),
        str(info.get("manufacturer_string") or ""),
        str(info.get("path") or ""),
    )


def list_supported_devices():
    devices = []
    for d in hid.enumerate():
        vendor_id = d.get("vendor_id")
        product_id = d.get("product_id")

        if vendor_id == NINTENDO_VENDOR_ID and product_id in {
            JOYCON_L_PRODUCT_ID,
            JOYCON_R_PRODUCT_ID,
            PRO_CONTROLLER_PRODUCT_ID,
        }:
            devices.append(d)
            continue

        product_name = (d.get("product_string") or "").lower()
        manufacturer = (d.get("manufacturer_string") or "").lower()

        if "joy-con" in product_name or ("nintendo" in manufacturer and "controller" in product_name):
            devices.append(d)

    devices.sort(key=_device_sort_key)
    return devices


def classify_device(info):
    pid = info.get("product_id")
    product_name = (info.get("product_string") or "").lower()

    if pid == JOYCON_L_PRODUCT_ID:
        return "L"
    if pid == JOYCON_R_PRODUCT_ID:
        return "R"
    if pid == PRO_CONTROLLER_PRODUCT_ID:
        return "P"
    if "joy-con (l)" in product_name:
        return "L"
    if "joy-con (r)" in product_name:
        return "R"
    if "pro controller" in product_name:
        return "P"
    if "joy-con" in product_name:
        return "U"
    return "U"


def discover_devices():
    raw_devices = list_supported_devices()

    grouped = {
        "L": [],
        "R": [],
        "P": [],
        "U": [],
    }

    for info in raw_devices:
        grouped[classify_device(info)].append(info)

    discovered = []

    for side in ("L", "R", "P", "U"):
        for index, info in enumerate(grouped[side], start=1):
            logical_name = f"{side}{index}"
            discovered.append({
                "logical_name": logical_name,
                "side": side,
                "info": info,
            })

    discovered.sort(key=lambda x: x["logical_name"])
    return discovered


def fit_freq(freq):
    while freq < 41.0:
        freq *= 2.0
    while freq > 1252.0:
        freq /= 2.0
    return freq


def encode_amp(amp):
    amp = max(0.0, min(amp, 1.0))
    if amp <= 0.0:
        return 0, 0x40

    x = math.log2(amp * 1000.0) * 32.0 - 0x60

    if amp < 0.117:
        encoded = int(round(x / (5.0 - amp * amp) - 1.0))
    elif amp < 0.23:
        encoded = int(round(x - 0x5C))
    else:
        encoded = int(round(x * 2.0 - 0xF6))

    encoded = max(1, min(encoded, 100))
    hf_amp = min(encoded * 2, 0x01FC)
    lf_amp = min(encoded // 2 + 0x40, 0x0072)
    return hf_amp, lf_amp


def encode_rumble(freq, amp):
    freq = fit_freq(freq)
    encoded_freq = int(round(math.log2(freq / 10.0) * 32.0))
    hf_freq = (encoded_freq - 0x60) * 4
    lf_freq = encoded_freq - 0x40
    hf_amp, lf_amp = encode_amp(amp)

    b0 = hf_freq & 0xFF
    b1 = ((hf_freq >> 8) & 0xFF) | (hf_amp & 0xFF)
    b2 = (lf_freq & 0x7F) | (((lf_amp >> 8) & 0x01) << 7)
    b3 = lf_amp & 0xFF
    return bytes([b0, b1, b2, b3])


class JoyConDevice:
    def __init__(self, logical_name, device_info, side):
        self.logical_name = logical_name
        self.device_info = device_info
        self.side = side
        self.dev: Any = create_hid_device()
        self.dev.open_path(device_info["path"])
        self.packet_number = 0

    def _next_packet_number(self):
        value = self.packet_number & 0x0F
        self.packet_number = (self.packet_number + 1) & 0x0F
        return value

    def close(self):
        try:
            self.stop()
        finally:
            self.dev.close()

    def send_subcommand(self, subcommand, payload=b"", left_rumble=NEUTRAL_RUMBLE, right_rumble=NEUTRAL_RUMBLE):
        buf = bytearray(0x40)
        buf[0] = 0x01
        buf[1] = self._next_packet_number()
        buf[2:6] = left_rumble
        buf[6:10] = right_rumble
        buf[10] = subcommand
        buf[11:11 + len(payload)] = payload
        self.dev.write(bytes(buf))

    def enable_vibration(self):
        self.send_subcommand(0x48, b"\x01")
        time.sleep(0.05)

    def make_packet(self, hz, amp):
        return encode_rumble(hz, amp)

    def rumble(self, packet):
        if self.side == "L":
            left = packet
            right = NEUTRAL_RUMBLE
        elif self.side == "R":
            left = NEUTRAL_RUMBLE
            right = packet
        else:
            left = packet
            right = packet

        buf = bytearray(10)
        buf[0] = 0x10
        buf[1] = self._next_packet_number()
        buf[2:6] = left
        buf[6:10] = right
        self.dev.write(bytes(buf))

    def stop(self):
        self.rumble(NEUTRAL_RUMBLE)


def open_devices(required_names=None):
    discovered = discover_devices()
    available = {item["logical_name"]: item for item in discovered}

    def resolve_target_name(requested_name):
        if requested_name in available:
            return requested_name

        shorthand_map = {
            "L": "L1",
            "R": "R1",
            "P": "P1",
            "U": "U1",
        }

        mapped_name = shorthand_map.get(requested_name)
        if mapped_name in available:
            return mapped_name

        for item in discovered:
            if item["side"] == requested_name:
                return item["logical_name"]

        return requested_name

    if required_names is None:
        target_names = list(available.keys())
    else:
        target_names = [resolve_target_name(name) for name in required_names]
        missing = [name for name in target_names if name not in available]
        if missing:
            found = ", ".join(sorted(available.keys())) if available else "なし"
            missing_text = ", ".join(sorted(missing))
            raise RuntimeError(f"必要なデバイスが見つかりません: {missing_text}\n認識済み: {found}")

    devices = {}
    opened = []

    try:
        for requested_name, target_name in zip(required_names or target_names, target_names):
            item = available[target_name]
            device = JoyConDevice(requested_name, item["info"], item["side"])
            device.enable_vibration()
            devices[requested_name] = device
            opened.append(device)
        return devices
    except Exception:
        for device in opened:
            try:
                device.close()
            except Exception:
                pass
        raise