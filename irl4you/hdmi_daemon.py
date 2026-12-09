#!/usr/bin/env python3
import argparse
import asyncio
import collections
import hmac
import json
import logging
import os
import pwd
import re
import secrets
import signal
import subprocess
import sys
import time
import urllib.request

LISTEN_HOST, LISTEN_PORT = "127.0.0.1", 9102
RTMP_PORT = 1935
RTMP_APP = "publish"
STAT_URL = "http://127.0.0.1:1936/"
HDMI_DEVICE = "/dev/hdmirx"
HDMI_STATUS = "/sys/kernel/debug/hdmirx/status"
HDMI_AUDIO = "hw:CARD=rockchiphdmiin"
KEY_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
DEFAULTS = {"enabled": False, "key": "hdmi", "bitrate": 8000, "fps": 30, "audio": "hdmi", "source": "hdmi", "usb_format": "auto", "audio_offset_ms": 0}
AUDIO_OFFSET_RANGE = (-1000, 1000)      # Ton gegenüber dem Bild verschieben (ms, positiv = Ton später); gilt, wenn der Ton von einer USB-Tonkarte oder dem Analogeingang kommt
SOURCE_CHOICES = ("hdmi", "usb", "mobcam", "irlcam", "test")
PHONE_SOURCES = ("mobcam", "irlcam")      # Quellen, bei denen ein Handy per USB Bild und Ton liefert (iPhone mit Moblin / Android mit der App IRL4YOU USB-Cam)
TEST_SIZE = (1280, 720)
TEST_TONES = ((440, -1), (660, 1))
TEST_LOGO = ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'><rect x='3' y='3' width='58' height='58' rx='14' fill='#0f172a' stroke='#22d3ee' stroke-width='4'/>"
             "<path d='M38 49V14L17 39h29' fill='none' stroke='#f8fafc' stroke-width='7' stroke-linecap='round' stroke-linejoin='round'/>"
             "<circle cx='49' cy='15' r='6' fill='#fb923c' stroke='#0f172a' stroke-width='2'/></svg>")
USB_FORMAT_CHOICES = ("auto", "mjpeg", "h264")
SYS_V4L = "/sys/class/video4linux"
PROC_ASOUND = "/proc/asound"
SYS_USB = "/sys/bus/usb/devices"
SYS_TYPEC = "/sys/class/typec"
APPLE_VENDOR = "05ac"
MOBCAM_HELPER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mobcam_rtmp.py")
IRLCAM_HELPER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "android_cam.py")
# Hersteller-Kennungen von Android-Handys (ohne ASUS 0b05 und MediaTek 0e8d: dort melden sich auch Bluetooth- und WLAN-Sticks)
ANDROID_VENDORS = ("04e8", "2a70", "22d9", "18d1", "2717", "12d1", "0fce", "0bb4", "1004", "05c6", "1bbb", "2d95", "2ae5", "19d2")
IRLCAM_GAP = 8.0                             # so lange gilt das Handy als noch da, wenn es sich nach dem Umschalten in den Zubehör-Modus neu meldet
IRLCAM_WAIT_APP = "Warte auf die App"        # Zeile des Hilfsprogramms: Handy ist verbunden, die App sendet noch nicht
IRLCAM_WAIT_PHONE = "Warte auf das Handy"    # Zeile des Hilfsprogramms: Handy wird noch umgeschaltet
IRLCAM_APP_TEXT = "Warte auf die App: am Handy IRL4YOU USB-Cam öffnen (beim ersten Mal den USB-Zugriff mit „Immer“ bestätigen)"
IRLCAM_PHONE_TEXT = "Kein Android-Handy angeschlossen (USB-Datenkabel, Handy entsperren)"
IRLCAM_SWITCH_TEXT = "Das Handy wird für die App vorbereitet (Handy entsperren, USB-Kabel prüfen)"
MOBCAM_WAIT = "Warte auf Moblin"
PHONE_LINE_RE = re.compile(r"^Handy: (\{.*\})$")                     # Zeile des Hilfsprogramms mit Akku, Laden, Strom und Temperatur des Handys
HELPER_LOG_RE = re.compile(r"^(Handy verbunden|Verbindung zum Handy beendet|Warte auf das Handy|Warte auf die App|info: Seit \d+ s geht kein Bild|info: Die App dreht"
                           r"|info: Bildgröße|info: Bild kam|info: Ton vom USB-Mikrofon|info: Kein USB-Mikrofon|info: Aufnahme des USB-Mikrofons)")   # Ereignisse des Hilfsprogramms, die ins Journal gehören (Fehlersuche: wann riss die Verbindung zum Handy ab)
PHONE_FRESH_S = 15.0                                                   # so lange gelten die Handydaten nach der letzten Zeile als aktuell
PHONE_HIST_S = 60.0                                                    # Abstand der Punkte im Akkuverlauf der Kachel
PHONE_HIST_MAX = 360                                                   # so viele Punkte bleiben erhalten (6 Stunden)
PHONE_HIST_GAP_S = 600.0                                               # länger ohne Werte: neuer Verlauf (anderes Handy oder lange Pause)
PHONE_LOG_S = 300.0                                                    # so oft steht der Handystand im Journal (und bei jedem Wechsel Laden/nicht Laden)
MOBCAM_FORMAT_RE = re.compile(r"^Bild: (\d+)x(\d+) (HEVC|H\.264)(?: (\d+) fps)?\b")      # Zeile des Hilfsprogramms, sobald das Handy Bild liefert
MOBCAM_TOO_HIGH = "Die Bitrate der Mobcam ist zu hoch. Bitte in Moblin höchstens 10 Mbit/s einstellen."
MOBCAM_PHONE_TEXT = "Kein iPhone angeschlossen (USB-Datenkabel, iPhone entsperren, „Vertrauen“ tippen)"
DJI_VENDOR = "2ca3"
POWER_WINDOW = 180.0
POWER_STAY = 10.0
USB_POWER_TEXT = "Die Kamera meldet sich nur kurz am USB und trennt sich wieder, meist fehlt ihr Strom. Bitte einen USB-Hub mit eigenem Netzteil verwenden."
PROBE_TIMEOUT = 8.0
USB_CANDIDATES = (("mjpeg", 1920, 1080, 30), ("mjpeg", 1280, 720, 30), ("h264", 1920, 1080, 30), ("h264", 1280, 720, 30), ("raw", 1280, 720, 30), ("raw", 640, 480, 30))
USB_BAD_AFTER = 3
PROBE_RETRY_PAUSE = 1.0
BITRATE_RANGE = (1000, 20000)
FPS_CHOICES = (25, 30)
AUDIO_CHOICES = ("hdmi", "usb", "analog", "mobcam", "none")
ANALOG_CODECS = ("es8388", "es8316", "es8323", "rt5616", "analog")
NICE = 10
GRACE = 15.0
STALL = 12.0
BACKOFF = (2.0, 4.0, 8.0, 15.0, 30.0)
STABLE = 30.0
TICK = 1.0

log = logging.getLogger("pipbox-hdmi")


def parse_hdmirx_status(text):
    out = {"plugged": False, "locked": False, "width": 0, "height": 0, "fps": 0.0, "interlaced": False, "format": "", "depth": 0}
    if not isinstance(text, str):
        return out
    m = re.search(r"^status:\s*(\S+)", text, re.M)
    out["plugged"] = bool(m and m.group(1).lower() == "plugin")
    lock = re.findall(r"(?:Clk-Ch|Ch\d)\s*:\s*(\w+)", text)
    lock = [x for x in lock if x.lower() in ("lock", "unlock", "nolock")]
    m = re.search(r"^Timing:\s*(\d+)x(\d+)([pi])(\d+(?:\.\d+)?)", text, re.M)
    if m:
        out["width"], out["height"] = int(m.group(1)), int(m.group(2))
        out["interlaced"] = m.group(3) == "i"
        out["fps"] = float(m.group(4))
    m = re.search(r"^Color Format:\s*(\S+)", text, re.M)
    out["format"] = m.group(1) if m else ""
    m = re.search(r"^Color Depth:\s*(\d+)", text, re.M)
    out["depth"] = int(m.group(1)) if m else 0
    out["locked"] = bool(out["plugged"] and lock and all(x.lower() == "lock" for x in lock) and out["width"] and out["height"])
    return out


def signal_id(sig):
    return (sig.get("width"), sig.get("height"), round(float(sig.get("fps") or 0)), bool(sig.get("interlaced")), sig.get("device"))


def clean_settings(d, current=None):
    cur = dict(DEFAULTS)
    cur.update(current or {})
    if not isinstance(d, dict):
        raise ValueError("Ungültige Anfrage")
    out = dict(cur)
    if "enabled" in d:
        if not isinstance(d["enabled"], bool):
            raise ValueError("Einschalten: ja oder nein")
        out["enabled"] = d["enabled"]
    if "key" in d:
        k = d["key"]
        if not isinstance(k, str) or not KEY_RE.match(k) or k.startswith("test-"):
            raise ValueError("Schlüssel: nur a-z, 0-9, - und _, höchstens 32 Zeichen, nicht mit test- beginnen")
        out["key"] = k
    if "bitrate" in d:
        b = d["bitrate"]
        if isinstance(b, bool) or not isinstance(b, int) or not BITRATE_RANGE[0] <= b <= BITRATE_RANGE[1]:
            raise ValueError("Bitrate: %d bis %d kbit/s" % BITRATE_RANGE)
        out["bitrate"] = b
    if "fps" in d:
        if isinstance(d["fps"], bool) or d["fps"] not in FPS_CHOICES:
            raise ValueError("Bildrate: 25 oder 30")
        out["fps"] = d["fps"]
    if "audio" in d:
        if d["audio"] not in AUDIO_CHOICES:
            raise ValueError("Ton: HDMI-Ton, USB-Tonkarte, Analogeingang, iPhone-Mikrofon oder ohne Ton")
        out["audio"] = d["audio"]
    if "audio_offset_ms" in d:
        o = d["audio_offset_ms"]
        if isinstance(o, bool) or not isinstance(o, int) or not AUDIO_OFFSET_RANGE[0] <= o <= AUDIO_OFFSET_RANGE[1]:
            raise ValueError("Ton-Versatz: %d bis %d ms" % AUDIO_OFFSET_RANGE)
        out["audio_offset_ms"] = o
    if "source" in d:
        if d["source"] not in SOURCE_CHOICES:
            raise ValueError("Quelle: HDMI-Eingang, USB-Webcam, iPhone (Mobcam) oder Testbild")
        out["source"] = d["source"]
    if "usb_format" in d:
        if d["usb_format"] not in USB_FORMAT_CHOICES:
            raise ValueError("Bildformat: Automatisch, MJPEG oder H.264")
        out["usb_format"] = d["usb_format"]
    return out


ALSA_CLOCK = ["provide-clock=false", "slave-method=resample"]


def delay_chain(chain, ms):
    """Hängt an das Ende einer Gst-Kette (…, "queue", "!", "mux.") eine Verzögerung von ms Millisekunden: die letzte queue hält so lange Daten zurück."""
    if ms <= 0:
        return chain
    chain = list(chain)
    for i in range(len(chain) - 3, -1, -1):
        if chain[i] == "queue" and chain[i + 1] == "!" and chain[i + 2] == "mux.":
            chain[i:i + 1] = ["queue", "max-size-time=%d" % ((ms + 1000) * 1000000), "max-size-buffers=0", "max-size-bytes=0",
                              "min-threshold-time=%d" % (ms * 1000000)]
            return chain
    return chain


def apply_audio_offset(v, a, cfg, extern):
    """Ton vom USB-Mikrofon oder Analogeingang gegenüber dem Bild verschieben: positiv = Ton später (Ton wird gehalten), negativ = Bild später."""
    off = cfg.get("audio_offset_ms", 0) if extern else 0
    return delay_chain(v, -off if off < 0 else 0), delay_chain(a, off if off > 0 else 0)


def feeder_argv(cfg, rtmp_port=RTMP_PORT, rtmp_app=RTMP_APP, device=HDMI_DEVICE, audio_device=HDMI_AUDIO, extra_audio=None):
    cfg = clean_settings(cfg)
    if not (isinstance(device, str) and re.match(r"^/[A-Za-z0-9_./-]{1,120}$", device)) or "/../" in device + "/":
        raise ValueError("Gerät ungültig")
    if not (isinstance(audio_device, str) and re.match(r"^hw:CARD=[A-Za-z0-9_]{1,40}$", audio_device)):
        raise ValueError("Tongerät ungültig")
    if not (isinstance(rtmp_app, str) and re.match(r"^[a-z0-9_]{1,20}$", rtmp_app)) or not isinstance(rtmp_port, int):
        raise ValueError("RTMP-Ziel ungültig")
    v = ["v4l2src", "device=" + device, "!", "videorate", "!", "video/x-raw,framerate=%d/1" % cfg["fps"], "!",
         "mpph264enc", "bps=%d" % (cfg["bitrate"] * 1000), "gop=%d" % cfg["fps"], "!",
         "h264parse", "config-interval=-1", "!", "queue", "!", "mux."]
    if extra_audio is not None and not re.match(r"^plughw:CARD=[A-Za-z0-9_]{1,40}$", extra_audio):
        raise ValueError("Tongerät ungültig")
    if cfg["audio"] == "hdmi":
        a = ["alsasrc", "device=" + audio_device] + ALSA_CLOCK + ["!", "audioconvert", "!", "voaacenc", "bitrate=128000", "!", "aacparse", "!", "queue", "!", "mux."]
    elif cfg["audio"] in ("usb", "analog") and extra_audio:
        a = ["alsasrc", "device=" + extra_audio] + ALSA_CLOCK + ["!", "audioconvert", "!", "audioresample", "!", "audio/x-raw,rate=48000,channels=2", "!",
             "voaacenc", "bitrate=128000", "!", "aacparse", "!", "queue", "!", "mux."]
    else:
        a = ["audiotestsrc", "wave=silence", "is-live=true", "!", "audio/x-raw,rate=48000,channels=2", "!",
             "voaacenc", "bitrate=128000", "!", "aacparse", "!", "queue", "!", "mux."]
    v, a = apply_audio_offset(v, a, cfg, cfg["audio"] in ("usb", "analog") and bool(extra_audio))
    sink = ["flvmux", "name=mux", "streamable=true", "!", "rtmpsink", "location=rtmp://127.0.0.1:%d/%s/%s" % (rtmp_port, rtmp_app, cfg["key"])]
    return ["gst-launch-1.0", "-q"] + v + a + sink


_ELEMENT_DA = {}


def gst_element_da(name):
    if name not in _ELEMENT_DA:
        try:
            _ELEMENT_DA[name] = subprocess.run(["gst-inspect-1.0", name], capture_output=True, timeout=10).returncode == 0
        except (OSError, subprocess.SubprocessError):
            _ELEMENT_DA[name] = False
    return _ELEMENT_DA[name]


def test_feeder_argv(cfg, rtmp_port=RTMP_PORT, rtmp_app=RTMP_APP, logo=None):
    """Einspeisung der Quelle "test": bewegtes Wellenmuster mit Beschriftung, Zeit und Logo; Ton: Stereo-Testton (links 440, rechts 660 Hz) oder Stille."""
    cfg = clean_settings(cfg)
    if not (isinstance(rtmp_app, str) and re.match(r"^[a-z0-9_]{1,20}$", rtmp_app)) or not isinstance(rtmp_port, int):
        raise ValueError("RTMP-Ziel ungültig")
    if logo is None:
        logo = gst_element_da("rsvgoverlay")
    w, h = TEST_SIZE
    size = max(64, int(h * 0.18))
    q = ["queue", "max-size-buffers=4", "max-size-bytes=0", "max-size-time=0", "!"]
    font = ["font-desc=Monospace Bold 36", "color=4294967040", "outline-color=4278190080", "shaded-background=true", "!"]
    v = ["videotestsrc", "is-live=true", "pattern=zone-plate", "kx2=15", "ky2=15", "kt=3", "!",
         "video/x-raw,format=BGRA,width=%d,height=%d,framerate=%d/1" % (w, h, cfg["fps"]), "!"] + q + [
         "textoverlay", "text=IRL4YOU BOX Testbild", "valignment=top", "halignment=left"] + font + q + [
         "timeoverlay", "valignment=bottom", "halignment=left"] + font + q + [
         *(["rsvgoverlay", "data=" + TEST_LOGO, "x=%d" % (w - size - 26), "y=%d" % (h - size - 22), "width=%d" % size, "height=%d" % size, "!"] if logo else []),
         "videoconvert", "!", "video/x-raw,format=NV12", "!"] + q + [
         "mpph264enc", "bps=%d" % (cfg["bitrate"] * 1000), "gop=%d" % cfg["fps"], "!",
         "h264parse", "config-interval=-1", "!", "queue", "!", "mux."]
    if cfg["audio"] == "none":
        a = ["audiotestsrc", "is-live=true", "wave=silence", "!", "audio/x-raw,rate=48000,channels=2", "!"]
    else:
        a = []
        for freq, pan in TEST_TONES:
            a += ["audiotestsrc", "is-live=true", "wave=sine", "freq=%d" % freq, "volume=0.1", "!", "audio/x-raw,rate=48000,channels=1", "!",
                  "audioconvert", "!", "audiopanorama", "panorama=%d" % pan, "!", "queue", "!", "amix."]
        a += ["audiomixer", "name=amix", "!", "audio/x-raw,rate=48000,channels=2", "!"]
    a += ["voaacenc", "bitrate=128000", "!", "aacparse", "!", "queue", "!", "mux."]
    sink = ["flvmux", "name=mux", "streamable=true", "!", "rtmpsink", "location=rtmp://127.0.0.1:%d/%s/%s" % (rtmp_port, rtmp_app, cfg["key"])]
    return ["gst-launch-1.0", "-q"] + v + a + sink


def _read(path, limit=200):
    try:
        with open(path, errors="replace") as f:
            return f.read(limit).strip()
    except OSError:
        return ""


def find_uvc_cameras(sysfs=SYS_V4L):
    out = []
    try:
        names = sorted(os.listdir(sysfs), key=lambda n: (len(n), n))
    except OSError:
        return out
    for n in names:
        if not re.match(r"^video\d{1,3}$", n):
            continue
        base = os.path.join(sysfs, n)
        if _read(os.path.join(base, "index")) not in ("", "0"):
            continue
        iface = os.path.realpath(os.path.join(base, "device"))
        if os.path.basename(os.path.realpath(os.path.join(iface, "driver"))) != "uvcvideo":
            continue
        usb = os.path.dirname(iface)
        out.append({"node": "/dev/" + n, "name": _read(os.path.join(base, "name"), 80) or "USB-Kamera", "bus": _read(os.path.join(usb, "busnum"), 8),
                    "dev": _read(os.path.join(usb, "devnum"), 8),
                    "id": (_read(os.path.join(usb, "idVendor"), 8) + ":" + _read(os.path.join(usb, "idProduct"), 8)).lower()})
    return out


def find_dji_devices(sysusb=SYS_USB):
    out = []
    try:
        names = sorted(os.listdir(sysusb))
    except OSError:
        return out
    for n in names:
        base = os.path.join(sysusb, n)
        if _read(os.path.join(base, "idVendor"), 8).lower() != DJI_VENDOR:
            continue
        out.append({"dev": n, "num": _read(os.path.join(base, "devnum"), 8), "id": (DJI_VENDOR + ":" + _read(os.path.join(base, "idProduct"), 8)).lower()})
    return out


def find_usb_audio(cam, asound=PROC_ASOUND):
    if not (cam and cam.get("bus") and cam.get("dev")):
        return None
    try:
        cards = sorted(os.listdir(asound))
    except OSError:
        return None
    want = "%03d/%03d" % (int(cam["bus"]), int(cam["dev"])) if str(cam["bus"]).isdigit() and str(cam["dev"]).isdigit() else None
    for c in cards:
        if not re.match(r"^card\d{1,2}$", c):
            continue
        if want and _read(os.path.join(asound, c, "usbbus"), 16) == want:
            cid = _read(os.path.join(asound, c, "id"), 40)
            if re.match(r"^[A-Za-z0-9_]{1,40}$", cid):
                return "plughw:CARD=" + cid
    return None


def _has_capture(card_dir):
    try:
        return any(re.match(r"^pcm\d+c$", n) for n in os.listdir(card_dir))
    except OSError:
        return False


def find_extra_audio(kind, asound=PROC_ASOUND, exclude=None):
    """Zusätzliche Tonquelle: 'usb' = erste USB-Tonkarte mit Aufnahme (Mikrofon, Funkstrecke, Mischpult), die nicht die Kamera selbst ist;
    'analog' = eingebauter Analogeingang des Boards (Audio-Codec). Gibt plughw:CARD=<id> zurück oder None."""
    if kind not in ("usb", "analog"):
        return None
    try:
        cards = sorted(os.listdir(asound), key=lambda c: (len(c), c))
    except OSError:
        return None
    for c in cards:
        if not re.match(r"^card\d{1,2}$", c):
            continue
        base = os.path.join(asound, c)
        cid = _read(os.path.join(base, "id"), 40)
        if not re.match(r"^[A-Za-z0-9_]{1,40}$", cid) or not _has_capture(base) or "plughw:CARD=" + cid == exclude:
            continue
        usb = os.path.exists(os.path.join(base, "usbbus"))
        if kind == "usb" and usb:
            return "plughw:CARD=" + cid
        if kind == "analog" and not usb and any(k in cid.lower() for k in ANALOG_CODECS):
            return "plughw:CARD=" + cid
    return None


def find_apple_phone(sysusb=SYS_USB):
    """Ein am USB angeschlossenes iPhone oder iPad (Hersteller Apple, Gerät, keine Schnittstelle)."""
    try:
        names = sorted(os.listdir(sysusb))
    except OSError:
        return None
    for n in names:
        if ":" in n or not re.match(r"^\d+-[\d.]+$", n):
            continue
        base = os.path.join(sysusb, n)
        if _read(os.path.join(base, "idVendor"), 8).lower() == APPLE_VENDOR:
            return {"name": _read(os.path.join(base, "product"), 60) or "iPhone", "id": (_read(os.path.join(base, "idVendor"), 8) + ":" + _read(os.path.join(base, "idProduct"), 8)).lower()}
    return None


def find_android_phone(sysusb=SYS_USB):
    """Ein am USB angeschlossenes Android-Handy (bekannter Hersteller, kein Hub), auch im Zubehör-Modus (18d1:2d00 und ähnlich)."""
    try:
        names = sorted(os.listdir(sysusb))
    except OSError:
        return None
    for n in names:
        if ":" in n or not re.match(r"^\d+-[\d.]+$", n):
            continue
        base = os.path.join(sysusb, n)
        vid = _read(os.path.join(base, "idVendor"), 8).lower()
        if vid in ANDROID_VENDORS and _read(os.path.join(base, "bDeviceClass"), 8) != "09":
            return {"name": _read(os.path.join(base, "product"), 60) or "Android-Handy",
                    "id": (vid + ":" + _read(os.path.join(base, "idProduct"), 8)).lower()}
    return None


def typec_make_host(typec=SYS_TYPEC, vendors=(APPLE_VENDOR,)):
    """Hängt ein Handy (Apple oder, wenn angegeben, Android) am USB-C-Anschluss, auf dem die Box als Gerät arbeitet, schaltet die Box per USB-PD auf Host. True = umgeschaltet."""
    try:
        ports = sorted(n for n in os.listdir(typec) if re.match(r"^port\d+$", n))
    except OSError:
        return False
    for p in ports:
        role = _read(os.path.join(typec, p, "data_role"), 40)
        if "[device]" not in role:
            continue
        ident = _read(os.path.join(typec, p + "-partner", "identity", "id_header"), 20)
        try:
            vendor = int(ident, 16) & 0xFFFF
        except ValueError:
            continue
        if "%04x" % vendor not in vendors:
            continue
        try:
            with open(os.path.join(typec, p, "data_role"), "w") as f:
                f.write("host")
        except OSError:
            continue
        log.info("USB-C-Anschluss %s: die Box arbeitet jetzt als Host für das Handy", p)
        return True
    return False


def mobcam_feeder_argv(cfg, rtmp_port=RTMP_PORT, rtmp_app=RTMP_APP, helper=MOBCAM_HELPER):
    cfg = clean_settings(cfg)
    if not (isinstance(rtmp_app, str) and re.match(r"^[a-z0-9_]{1,20}$", rtmp_app)) or not isinstance(rtmp_port, int):
        raise ValueError("RTMP-Ziel ungültig")
    # Bild und Ton gehen unverändert durch (kein Kodieren): Bitrate, Bildrate und Codec (H.264 oder H.265) stellt man in Moblin ein
    return [sys.executable or "/usr/bin/python3", "-u", helper, "--key", cfg["key"], "--rtmp-port", str(rtmp_port), "--rtmp-app", rtmp_app,
            "--audio", "none" if cfg["audio"] == "none" else "mobcam"]


def irlcam_feeder_argv(cfg, rtmp_port=RTMP_PORT, rtmp_app=RTMP_APP, helper=IRLCAM_HELPER):
    """Android-Handy mit der App IRL4YOU USB-Cam: Bild und Ton kommen per USB-Zubehör-Protokoll, das Hilfsprogramm reicht sie unverändert an SRS."""
    cfg = clean_settings(cfg)
    argv = mobcam_feeder_argv(cfg, rtmp_port, rtmp_app, helper=helper)
    if cfg["audio"] == "usb":                       # Ton vom USB-Mikrofon (Empfänger) statt vom Handy; das Hilfsprogramm sucht die Tonkarte selbst
        argv[-1:] = ["usb", "--audio-offset", str(cfg["audio_offset_ms"])]
    return argv


def usb_candidates(fmt):
    if fmt in ("mjpeg", "h264"):
        return tuple(sorted(USB_CANDIDATES, key=lambda c: c[0] != fmt))
    return USB_CANDIDATES


def usb_caps(cand):
    kind, w, h, f = cand
    media = {"mjpeg": "image/jpeg", "h264": "video/x-h264", "raw": "video/x-raw"}[kind]
    label = {"mjpeg": "MJPEG", "h264": "H.264", "raw": "RAW"}[kind]
    return "%s %dx%d@%d" % (label, w, h, f), "%s,width=%d,height=%d,framerate=%d/1" % (media, w, h, f)


PADDED_H264 = ("action6",)


def usb_h264_padded(cand, name=""):
    n = (name or "").lower().replace(" ", "").replace("_", "")
    return cand[0] == "h264" and cand[2] % 16 != 0 and any(k in n for k in PADDED_H264)


def _usb_decode(kind):
    if kind == "mjpeg":
        return ["jpegparse", "!", "mppjpegdec"]
    if kind == "h264":
        return ["h264parse", "config-interval=-1"]
    return ["videoconvert"]


def usb_probe_argv(device, cand):
    if not re.match(r"^/dev/video\d{1,3}$", device or ""):
        raise ValueError("Gerät ungültig")
    return ["gst-launch-1.0", "-q", "v4l2src", "device=" + device, "num-buffers=3", "!", usb_caps(cand)[1], "!"] + _usb_decode(cand[0]) + ["!", "fakesink"]


def usb_feeder_argv(cfg, device, cand, audio_device=None, rtmp_port=RTMP_PORT, rtmp_app=RTMP_APP, name=""):
    cfg = clean_settings(cfg)
    if not re.match(r"^/dev/video\d{1,3}$", device or ""):
        raise ValueError("Gerät ungültig")
    if audio_device is not None and not re.match(r"^plughw:CARD=[A-Za-z0-9_]{1,40}$", audio_device):
        raise ValueError("Tongerät ungültig")
    if not (isinstance(rtmp_app, str) and re.match(r"^[a-z0-9_]{1,20}$", rtmp_app)) or not isinstance(rtmp_port, int):
        raise ValueError("RTMP-Ziel ungültig")
    kind = cand[0]
    fps = cand[3]
    v = ["v4l2src", "device=" + device, "!", usb_caps(cand)[1], "!"] + _usb_decode(kind) + ["!"]
    if kind == "h264" and usb_h264_padded(cand, name):
        v += ["queue", "!", "mppvideodec", "crop-rectangle=<0,0,%d,%d>" % (cand[1], cand[2]), "height=%d" % cand[2], "!", "queue", "!",
              "mpph264enc", "bps=%d" % (cfg["bitrate"] * 1000), "gop=%d" % fps, "!", "h264parse", "config-interval=-1", "!", "queue", "!", "mux."]
    elif kind == "h264":
        v += ["queue", "!", "mux."]
    else:
        v += ["queue", "!", "mpph264enc", "bps=%d" % (cfg["bitrate"] * 1000), "gop=%d" % fps, "!", "h264parse", "config-interval=-1", "!", "queue", "!", "mux."]
    if cfg["audio"] in ("hdmi", "usb", "analog") and audio_device:
        a = ["alsasrc", "device=" + audio_device] + ALSA_CLOCK + ["!", "audioconvert", "!", "audioresample", "!", "audio/x-raw,rate=48000,channels=2", "!",
             "voaacenc", "bitrate=128000", "!", "aacparse", "!", "queue", "!", "mux."]
    else:
        a = ["audiotestsrc", "wave=silence", "is-live=true", "!", "audio/x-raw,rate=48000,channels=2", "!",
             "voaacenc", "bitrate=128000", "!", "aacparse", "!", "queue", "!", "mux."]
    v, a = apply_audio_offset(v, a, cfg, cfg["audio"] in ("usb", "analog") and bool(audio_device))
    sink = ["flvmux", "name=mux", "streamable=true", "!", "rtmpsink", "location=rtmp://127.0.0.1:%d/%s/%s" % (rtmp_port, rtmp_app, cfg["key"])]
    return ["gst-launch-1.0", "-q"] + v + a + sink


def rtmp_publishing(key, stat_url=None):
    try:
        with urllib.request.urlopen(stat_url or STAT_URL, timeout=2) as r:
            body = r.read().decode("utf-8", "replace")
    except Exception:
        return None
    m = re.search(r"<stream>\s*<name>\s*%s\s*</name>[\s\S]*?</stream>" % re.escape(key), body)
    return bool(m and "<publishing/>" in m.group(0))


def friendly_error(lines, usb=False):
    text = " ".join(lines)[-600:]
    low = text.lower()
    if usb and ("no such device" in low or "cannot identify device" in low or "could not open" in low or "device busy" in low or "streamon" in low):
        return "Die USB-Kamera ist nicht erreichbar oder wird schon benutzt"
    if "busy" in low and ("alsa" in low or "audio" in low or "snd" in low):
        return "Das Tongerät ist belegt"
    if "no such device" in low or "cannot identify device" in low or "could not open" in low and "hdmirx" in low:
        return "HDMI-Gerät nicht gefunden"
    if "timings invalid" in low or "not lock" in low or "streamon" in low:
        return "Kein HDMI-Signal"
    if "rtmp" in low and ("connect" in low or "could not" in low or "failed" in low):
        return "Keine Verbindung zum RTMP-Eingang der Box"
    if "mpp" in low and ("fail" in low or "error" in low):
        return "Der Hardware-Kodierer meldet einen Fehler"
    return "Die Einspeisung wurde beendet" + (": " + re.sub(r"\s+", " ", lines[-1])[:120] if lines else "")


class Daemon:
    def __init__(self, state_dir, rtmp_port=RTMP_PORT, rtmp_app=RTMP_APP, stat_url=STAT_URL, device=HDMI_DEVICE,
                 status_file=HDMI_STATUS, audio_device=HDMI_AUDIO, read_status=None, spawn=None, publishing=None, clock=time.monotonic,
                 sysfs=SYS_V4L, asound=PROC_ASOUND, probe=None, sysusb=SYS_USB, typec=SYS_TYPEC):
        self.state_dir = state_dir
        self.config_file = os.path.join(state_dir, "hdmi.json")
        self.token_path = os.path.join(state_dir, "hdmi-token")
        self.rtmp_port, self.rtmp_app, self.stat_url = rtmp_port, rtmp_app, stat_url
        self.device, self.status_file, self.audio_device = device, status_file, audio_device
        self._read_status = read_status or self._read_status_file
        self._spawn = spawn or self._spawn_process
        self._publishing = publishing or (lambda key: rtmp_publishing(key, self.stat_url))
        self.clock = clock
        self.sysfs, self.asound, self.sysusb, self.typec = sysfs, asound, sysusb, typec
        self.dji_seen = {}
        self._probe_run = probe or self._probe_process
        self.usb = {"present": False, "name": "", "node": "", "format": "", "audio": "", "power": False}
        self.mobcam_fmt = ""
        self.phone, self.phone_logged, self.phone_hist = None, -1e9, []
        self._helper_last = ""
        self.irl_seen = None
        self.usb_choice = None
        self.usb_bad = set()
        self.usb_cur = None
        self.usb_quick_fails = 0
        self.token = self._load_token()
        self.cfg = self.load()
        self.state, self.message = "off", ""
        self.signal = parse_hdmirx_status("")
        self.signal_known = False
        self.proc = None
        self.tail = collections.deque(maxlen=12)
        self.started = 0.0
        self.sig_at_start = None
        self.fails = 0
        self.next_try = 0.0
        self.published = None
        self.missing_since = None
        self.restarts = 0
        self.closing = False
        self._reader = None

    def _load_token(self):
        try:
            with open(self.token_path) as f:
                t = f.read().strip()
            if len(t) >= 32:
                return t
        except OSError:
            pass
        t = secrets.token_urlsafe(32)
        fd = os.open(self.token_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(t + "\n")
        try:
            pw = pwd.getpwnam("pipbox")
            os.chown(self.token_path, pw.pw_uid, pw.pw_gid)
        except (KeyError, PermissionError):
            pass
        return t

    def load(self):
        try:
            with open(self.config_file) as f:
                saved = json.load(f)
            if isinstance(saved, dict) and saved.get("fps") not in FPS_CHOICES:
                saved["fps"] = 30          # die erste Mobcam-Fassung erlaubte 50 und 60; diese Werte werden nicht mehr gebraucht (Moblin gibt die Bildrate vor)
            return clean_settings(saved)
        except (OSError, ValueError):
            return dict(DEFAULTS)

    def save(self):
        tmp = self.config_file + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(self.cfg, f, indent=1)
        os.replace(tmp, self.config_file)

    @property
    def available(self):
        if self.cfg.get("source") in ("usb", "mobcam", "irlcam", "test"):
            return True
        return os.path.exists(self.device)

    @staticmethod
    def _probe_process(argv):
        try:
            return subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, timeout=PROBE_TIMEOUT).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False

    def _usb_pick(self):
        cams = find_uvc_cameras(self.sysfs)
        return cams[0] if cams else None

    def _usb_power_problem(self, cam):
        now = self.clock()
        if cam:
            self.dji_seen.clear()
            return False
        here = set()
        for d in find_dji_devices(self.sysusb):
            here.add(d["num"])
            first, _ = self.dji_seen.get(d["num"], (now, now))
            self.dji_seen[d["num"]] = (first, now)
        for num in [n for n, (_, last) in self.dji_seen.items() if now - last > POWER_WINDOW]:
            del self.dji_seen[num]
        stays = any(now - first >= POWER_STAY for num, (first, _) in self.dji_seen.items() if num in here)
        return len(self.dji_seen) >= 2 or stays

    def _usb_waiting_message(self):
        return USB_POWER_TEXT if self.usb.get("power") else "Keine USB-Kamera angeschlossen"

    def _usb_choose_format(self, cam):
        if self.usb_choice and self.usb_choice[0] == cam["node"]:
            return self.usb_choice[1]
        for cand in usb_candidates(self.cfg.get("usb_format")):
            if (cam["node"], cand) in self.usb_bad:
                continue
            argv = usb_probe_argv(cam["node"], cand)
            if self._probe_run(argv) or (self._pause(PROBE_RETRY_PAUSE) or self._probe_run(argv)):
                self.usb_choice = (cam["node"], cand)
                return cand
        self.usb_choice = None
        return None

    @staticmethod
    def _pause(seconds):
        time.sleep(seconds)

    def _usb_note_failure(self):
        if self.cfg.get("source") != "usb" or not self.usb_cur or self.clock() - self.started >= STABLE:
            self.usb_quick_fails = 0
            return
        self.usb_quick_fails += 1
        if self.usb_quick_fails >= USB_BAD_AFTER:
            self.usb_bad.add(self.usb_cur)
            if self.usb_choice == self.usb_cur:
                self.usb_choice = None
            self.usb_quick_fails = 0
            log.warning("Das Bildformat %s läuft nicht stabil, die Box nimmt das nächste", usb_caps(self.usb_cur[1])[0])

    def _read_status_file(self):
        with open(self.status_file) as f:
            return f.read(4096)

    async def read_signal(self):
        if self.cfg.get("source") == "test":
            self.signal_known = True
            sig = parse_hdmirx_status("")
            sig.update(plugged=True, locked=True, width=TEST_SIZE[0], height=TEST_SIZE[1], fps=float(self.cfg["fps"]), device="test")
            return sig
        if self.cfg.get("source") == "usb":
            cam = self._usb_pick()
            self.signal_known = True
            sig = parse_hdmirx_status("")
            if cam:
                f = self.usb_choice[1] if self.usb_choice and self.usb_choice[0] == cam["node"] else None
                sig.update(plugged=True, locked=True, width=f[1] if f else 0, height=f[2] if f else 0, fps=float(f[3]) if f else 0.0, device=cam["node"])
            self.usb = dict(self.usb, power=self._usb_power_problem(cam), present=bool(cam), name=cam["name"] if cam else "", node=cam["node"] if cam else "",
                            format=usb_caps(self.usb_choice[1])[0] if cam and self.usb_choice and self.usb_choice[0] == cam["node"] else "")
            return sig
        if self.cfg.get("source") == "mobcam":
            self.signal_known = True
            sig = parse_hdmirx_status("")
            if self.cfg.get("enabled"):
                typec_make_host(self.typec)
            phone = find_apple_phone(self.sysusb)
            if phone:
                sig.update(plugged=True, locked=True, device="mobcam")
            self.usb = dict(self.usb, power=False, present=bool(phone), name=phone["name"] if phone else "", node="",
                            format=self.mobcam_fmt if phone and self.proc is not None else "", audio=self._phone_audio())
            return sig
        if self.cfg.get("source") == "irlcam":
            self.signal_known = True
            sig = parse_hdmirx_status("")
            if self.cfg.get("enabled"):
                typec_make_host(self.typec, ANDROID_VENDORS)
            phone = find_android_phone(self.sysusb)
            now = self.clock()
            if phone:
                self.irl_seen = (now, phone)
            elif self.irl_seen and self.proc is not None and now - self.irl_seen[0] < IRLCAM_GAP:
                phone = self.irl_seen[1]            # das Handy meldet sich nach dem Umschalten in den Zubehör-Modus kurz neu
            if phone:
                sig.update(plugged=True, locked=True, device="irlcam")
            self.usb = dict(self.usb, power=False, present=bool(phone), name=phone["name"] if phone else "", node="",
                            format=self.mobcam_fmt if phone and self.proc is not None else "", audio=self._phone_audio())
            return sig
        loop = asyncio.get_event_loop()
        try:
            text = await loop.run_in_executor(None, self._read_status)
        except Exception:
            self.signal_known = False
            return parse_hdmirx_status("")
        self.signal_known = True
        return parse_hdmirx_status(text)

    async def _spawn_process(self, argv):
        return await asyncio.create_subprocess_exec(
            *argv, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
            preexec_fn=lambda: os.nice(NICE))

    def _phone_audio(self):
        """Ton der Handy-Quellen für die Anzeige: 'mobcam' = Mikrofon des Handys; bei USB-Mikrofon die Tonkarte (leer = keine gefunden)."""
        if self.cfg.get("source") == "irlcam" and self.cfg.get("audio") == "usb":
            return find_extra_audio("usb", self.asound) or ""
        return "mobcam"

    def _phone_seen(self, raw):
        try:
            d = json.loads(raw)
        except ValueError:
            return
        if not isinstance(d, dict) or not d:
            return
        now = self.clock()
        first, chg_old = self.phone is None, (self.phone or {}).get("chg")
        self.phone = dict(d, _t=now)
        if isinstance(d.get("bat"), (int, float)) and not isinstance(d.get("bat"), bool):
            if self.phone_hist and now - self.phone_hist[-1][0] > PHONE_HIST_GAP_S:
                self.phone_hist.clear()
            if not self.phone_hist or now - self.phone_hist[-1][0] >= PHONE_HIST_S:
                self.phone_hist.append((now, int(d["bat"])))
                del self.phone_hist[:-PHONE_HIST_MAX]
        if first or d.get("chg") != chg_old or now - self.phone_logged >= PHONE_LOG_S:
            self.phone_logged = now
            log.info("IRL4YOU USB-Cam: Handy %s", ", ".join(x for x in (
                "Akku %s %%" % d["bat"] if "bat" in d else "", ("lädt" if d["chg"] else "lädt nicht") if "chg" in d else "",
                "%s mA" % d["cur"] if "cur" in d else ("Stromrichtung noch nicht erkannt" if d.get("cur_cal") == 0 else ""),
                ("Kabel" if d["plug"] else "ohne Kabel") if "plug" in d else "", "%s °C" % d["temp"] if "temp" in d else "",
                "Hitzestufe %s" % d["thermal"] if d.get("thermal") else "") if x))

    def phone_now(self):
        """Handydaten für die Anzeige: nur mit angestecktem Handy, laufender Einspeisung und frischen Werten, sonst None (die Kachel verschwindet)"""
        if self.cfg.get("source") != "irlcam" or not self.usb.get("present") or self.proc is None or not self.phone:
            return None
        if self.clock() - self.phone["_t"] > PHONE_FRESH_S:
            return None
        out = {k: v for k, v in self.phone.items() if k != "_t"}
        if len(self.phone_hist) >= 2:
            now = self.clock()
            out["hist"] = [[int(now - t), b] for t, b in self.phone_hist]      # Sekunden seit dem Punkt, Akku in %
        return out

    async def _drain(self, proc):
        try:
            while True:
                line = await proc.stderr.readline()
                if not line:
                    break
                text = line.decode("utf-8", "replace").strip()
                self.tail.append(text)
                p = PHONE_LINE_RE.match(text)
                if p:
                    self._phone_seen(p.group(1))
                if HELPER_LOG_RE.match(text) and text != self._helper_last:      # gleiche Zeile nacheinander nur einmal (die Wartemeldung kommt alle 3 s)
                    self._helper_last = text
                    log.info("IRL4YOU USB-Cam: %s", text)
                m = MOBCAM_FORMAT_RE.match(text)
                if m:
                    self.mobcam_fmt = "%s×%s %s%s" % (m.group(1), m.group(2), "HEVC" if m.group(3) == "HEVC" else "H.264", " %s fps" % m.group(4) if m.group(4) else "")
                    log.info("%s: Bild %s", "IRL4YOU USB-Cam" if self.cfg.get("source") == "irlcam" else "Mobcam", self.mobcam_fmt)
        except Exception:
            pass

    async def _usb_argv(self):
        cam = self._usb_pick()
        if cam is None:
            return None, None
        loop = asyncio.get_event_loop()
        cand = await loop.run_in_executor(None, self._usb_choose_format, cam)
        if cand is None:
            self._failed("Die Kamera liefert kein Bild. Sie muss eingeschaltet und im Webcam-Modus sein (an der Kamera: USB-Modus „Webcam“)")
            return None, None
        own = find_usb_audio(cam, self.asound)
        if self.cfg["audio"] == "hdmi":
            audio = own
        else:
            audio = find_extra_audio(self.cfg["audio"], self.asound, exclude=own)
        self.usb = dict(self.usb, present=True, name=cam["name"], node=cam["node"], format=usb_caps(cand)[0], audio=(audio or ""))
        return usb_feeder_argv(self.cfg, cam["node"], cand, audio, self.rtmp_port, self.rtmp_app, cam.get("name", "")), cand

    async def _start(self, sig):
        if self.cfg.get("source") == "test":
            loop = asyncio.get_event_loop()
            logo = await loop.run_in_executor(None, gst_element_da, "rsvgoverlay")
            argv = test_feeder_argv(self.cfg, self.rtmp_port, self.rtmp_app, logo)
        elif self.cfg.get("source") == "usb":
            argv, cand = await self._usb_argv()
            if argv is None:
                return
            self.usb_cur = (self.usb["node"], cand)
            sig = dict(sig, width=cand[1], height=cand[2], fps=float(cand[3]), device=self.usb["node"])
        elif self.cfg.get("source") == "mobcam":
            argv = mobcam_feeder_argv(self.cfg, self.rtmp_port, self.rtmp_app)
        elif self.cfg.get("source") == "irlcam":
            argv = irlcam_feeder_argv(self.cfg, self.rtmp_port, self.rtmp_app)
        else:
            argv = feeder_argv(self.cfg, self.rtmp_port, self.rtmp_app, self.device, self.audio_device,
                               find_extra_audio(self.cfg.get("audio"), self.asound))
        self.tail.clear()
        self.mobcam_fmt = ""
        self.phone, self.phone_logged = None, -1e9
        self._helper_last = ""
        try:
            self.proc = await self._spawn(argv)
        except Exception as e:
            self.proc = None
            self._failed("Start nicht möglich: %s" % (str(e) or e.__class__.__name__))
            return
        self.started = self.clock()
        self.sig_at_start = signal_id(sig)
        self.published, self.missing_since = None, None
        self.state, self.message = "starting", ""
        if getattr(self.proc, "stderr", None) is not None:
            self._reader = asyncio.ensure_future(self._drain(self.proc))
        if self.cfg.get("source") in PHONE_SOURCES:
            log.info("Einspeisung gestartet (%s: Bild und Ton unverändert, Schlüssel %s)", self.cfg["source"], self.cfg["key"])
        else:
            log.info("Einspeisung gestartet (%s, %dx%d@%s, %d kbit/s, Schlüssel %s)", self.cfg.get("source", "hdmi"), sig.get("width") or 0, sig.get("height") or 0,
                     sig.get("fps") or "?", self.cfg["bitrate"], self.cfg["key"])

    async def _stop(self):
        proc, self.proc = self.proc, None
        if proc is None:
            return
        if proc.returncode is None:
            try:
                proc.terminate()
                await asyncio.wait_for(proc.wait(), 3)
            except asyncio.TimeoutError:
                try:
                    proc.kill()
                    await asyncio.wait_for(proc.wait(), 3)
                except Exception:
                    pass
            except ProcessLookupError:
                pass
        if self._reader is not None:
            self._reader.cancel()
            self._reader = None
        log.info("Einspeisung beendet")

    def _failed(self, message):
        self.fails += 1
        wait = BACKOFF[min(self.fails - 1, len(BACKOFF) - 1)]
        self.next_try = self.clock() + wait
        self.state, self.message = "error", message
        log.warning("%s (nächster Versuch in %d s)", message, wait)

    async def tick(self):
        if self.closing:
            return
        if not self.available:
            await self._stop()
            self.state, self.message = "unavailable", "Diese Box hat keinen HDMI-Eingang"
            return
        sig = await self.read_signal()
        self.signal = sig
        running = self.proc is not None and self.proc.returncode is None
        if self.proc is not None and not running:
            rc = self.proc.returncode
            if self._reader is not None:
                try:
                    await asyncio.wait_for(self._reader, 1)
                except Exception:
                    pass
            self.proc, self._reader = None, None
            if self.clock() - self.started >= STABLE:
                self.fails = 0
            self._usb_note_failure()
            self._failed(friendly_error(list(self.tail), self.cfg.get("source") == "usb") if rc else "Die Einspeisung wurde beendet")
            self.restarts += 1
            return
        if not self.cfg["enabled"]:
            if running:
                await self._stop()
            self.state, self.message, self.fails = "off", "", 0
            return
        if self.signal_known and not sig["locked"]:
            if running:
                await self._stop()
            self.state, self.message, self.fails = "waiting", (self._usb_waiting_message() if self.cfg.get("source") == "usb" else MOBCAM_PHONE_TEXT if self.cfg.get("source") == "mobcam" else IRLCAM_PHONE_TEXT if self.cfg.get("source") == "irlcam" else "Kein HDMI-Signal"), 0
            return
        if running:
            if self.signal_known and signal_id(sig) != self.sig_at_start:
                log.info("Bildformat hat gewechselt, die Einspeisung startet neu")
                await self._stop()
                self.next_try = self.clock()
                self.state = "starting"
                return
            await self._watch_stream()
            return
        if self.clock() < self.next_try:
            return
        await self._start(sig)

    async def _watch_stream(self):
        now = self.clock()
        loop = asyncio.get_event_loop()
        pub = await loop.run_in_executor(None, self._publishing, self.cfg["key"])
        self.published = pub
        age = now - self.started
        if self.cfg.get("source") == "mobcam" and self.tail and MOBCAM_TOO_HIGH in self.tail[-1]:
            self.started = now
            self.state, self.message, self.missing_since = "starting", MOBCAM_TOO_HIGH, None
            return
        if self.cfg.get("source") == "mobcam" and self.tail and MOBCAM_WAIT in self.tail[-1]:
            self.started = now
            self.state, self.message, self.missing_since = "starting", MOBCAM_WAIT + " (Stream-Adresse mobcam://localhost:7790)", None
            return
        if self.cfg.get("source") == "irlcam" and self.tail and self.tail[-1].startswith((IRLCAM_WAIT_APP, IRLCAM_WAIT_PHONE)):
            self.started = now
            self.state, self.message, self.missing_since = "starting", (IRLCAM_APP_TEXT if self.tail[-1].startswith(IRLCAM_WAIT_APP) else IRLCAM_SWITCH_TEXT), None
            return
        if pub is None:
            if age >= 5:
                self.state, self.message = "streaming", ""
            return
        if pub:
            self.missing_since = None
            self.state, self.message = "streaming", ""
            if age >= STABLE:
                self.fails = 0
            return
        if age < GRACE:
            self.state = "starting"
            return
        if self.missing_since is None:
            self.missing_since = now
        if now - self.missing_since >= STALL:
            log.warning("Der Stream erscheint nicht im RTMP-Eingang, die Einspeisung startet neu")
            await self._stop()
            self.restarts += 1
            self._failed("Der Stream kommt nicht in der Box an")

    def status(self):
        s = {"ok": True, "available": self.available, "state": self.state, "message": self.message, "settings": dict(self.cfg), "usb": dict(self.usb),
             "signal": {k: self.signal[k] for k in ("plugged", "locked", "width", "height", "fps", "interlaced", "format", "depth")},
             "signal_known": self.signal_known, "publishing": self.published, "restarts": self.restarts}
        ph = self.phone_now()
        if ph:
            s["phone"] = ph
        return s

    async def handle(self, req):
        cmd = req.get("cmd")
        if cmd == "status":
            return self.status()
        if cmd == "set":
            new = clean_settings(req.get("settings"), self.cfg)
            if new.get("source") != self.cfg.get("source"):
                if new["source"] in PHONE_SOURCES and (new["audio"] == "hdmi" or new["audio"] in ("usb", "analog") and not (new["source"] == "irlcam" and new["audio"] == "usb")):
                    new["audio"] = "mobcam"
                elif new["source"] not in PHONE_SOURCES and new["audio"] == "mobcam":
                    new["audio"] = "hdmi"
            changed = new != self.cfg
            if new.get("usb_format") != self.cfg.get("usb_format"):
                self.usb_choice, self.usb_bad, self.usb_quick_fails = None, set(), 0
            self.cfg = new
            self.save()
            if changed and self.proc is not None:
                await self._stop()
                self.next_try = self.clock()
            if changed:
                self.fails = 0
            return self.status()
        if cmd == "restart":
            await self._stop()
            self.fails, self.next_try = 0, self.clock()
            return self.status()
        return {"error": "Unbekannter Befehl"}

    async def client(self, reader, writer):
        try:
            while True:
                line = await reader.readline()
                if not line:
                    break
                req = None
                try:
                    req = json.loads(line)
                    if not isinstance(req, dict):
                        raise ValueError("Ungültige Anfrage")
                    if not hmac.compare_digest(str(req.get("token", "")), self.token):
                        resp = {"error": "kein Zugriff"}
                    else:
                        resp = await self.handle(req)
                except Exception as e:
                    resp = {"error": str(e) or "Ungültige Anfrage"}
                resp["reply_to"] = req.get("id") if isinstance(req, dict) else None
                writer.write((json.dumps(resp) + "\n").encode())
                await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()

    async def supervise(self):
        while not self.closing:
            try:
                await self.tick()
            except Exception:
                log.exception("Fehler in der Überwachung")
            await asyncio.sleep(TICK)

    async def shutdown(self):
        self.closing = True
        await self._stop()

    async def main(self, host=LISTEN_HOST, port=LISTEN_PORT):
        server = await asyncio.start_server(self.client, host, port)
        log.info("bereit auf %s:%d, Quelle: %s, HDMI-Eingang: %s", host, port, self.cfg.get("source", "hdmi"), "vorhanden" if os.path.exists(self.device) else "fehlt")
        asyncio.ensure_future(self.supervise())
        async with server:
            await server.serve_forever()


async def amain(args):
    daemon = Daemon(args.state, args.rtmp_port, args.rtmp_app, args.stat_url, args.device, args.status_file, args.audio_device)
    loop = asyncio.get_running_loop()
    stop = asyncio.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop.set)
        except (NotImplementedError, RuntimeError, ValueError):
            pass
    main_task = asyncio.ensure_future(daemon.main(LISTEN_HOST, args.port))
    stopper = asyncio.ensure_future(stop.wait())
    await asyncio.wait({main_task, stopper}, return_when=asyncio.FIRST_COMPLETED)
    if stop.is_set():
        log.info("wird beendet")
        try:
            await asyncio.wait_for(daemon.shutdown(), 10)
        except Exception as e:
            log.info("Beenden unvollständig: %s", e)
        logging.shutdown()
        os._exit(0)
    stopper.cancel()
    main_task.cancel()
    if not main_task.cancelled() and main_task.done() and main_task.exception():
        raise main_task.exception()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", default="/var/lib/pipbox")
    ap.add_argument("--port", type=int, default=LISTEN_PORT)
    ap.add_argument("--rtmp-port", type=int, default=RTMP_PORT)
    ap.add_argument("--rtmp-app", default=RTMP_APP)
    ap.add_argument("--stat-url", default=STAT_URL)
    ap.add_argument("--device", default=HDMI_DEVICE)
    ap.add_argument("--status-file", default=HDMI_STATUS)
    ap.add_argument("--audio-device", default=HDMI_AUDIO)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    asyncio.run(amain(args))


if __name__ == "__main__":
    main()
