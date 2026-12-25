import customtkinter as ctk
import tkinter as tk
import subprocess
import sys
import os
import json
import uuid
import re
import base64
import urllib.parse
import time
import socket
import winreg
import ctypes
import shutil
import requests
from pathlib import Path
from threading import Thread
from threading import Lock
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

try:
    import pystray
    from PIL import Image, ImageDraw
    TRAY_AVAILABLE = True
except Exception:
    TRAY_AVAILABLE = False

ctk.set_appearance_mode("System")
ctk.set_default_color_theme("blue")

# 并行测速默认值
TEST_WORKERS_DEFAULT = 32
TEST_TIMEOUT = 5.0
TEST_WORKERS_OPTIONS = ["8", "16", "32", "64", "128", "256"]
DEFAULT_TEST_TIMEOUT = 5.0
DEFAULT_CONNECTIVITY_URLS = [
    ("https://www.gstatic.com/generate_204", "GStatic"),
    ("https://www.google.com/generate_204", "Google"),
    ("https://cp.cloudflare.com/", "Cloudflare"),
]
PROXY_MODES = ["规则模式", "全局模式", "直连模式", "PAC模式"]
TUN_STACK_OPTIONS = ["system", "gvisor", "mixed"]
TUN_MTU_OPTIONS = ["9000", "1500", "1400", "1280"]
DEFAULT_TUN_SETTINGS = {
    "auto_route": True,
    "strict_route": False,
    "stack": "mixed",
    "mtu": 1500,
    "enable_ipv6": False,
    "route_exclude": "",
    "ipv4_address": "172.19.0.1/30",
    "interface_name": "Mobility0",
}

CORE_OPTIONS = ["自动", "Xray", "sing-box", "Mihomo", "Hysteria"]
CORE_PROTOCOLS = ["vmess", "vless", "trojan", "shadowsocks", "socks", "http", "hysteria2", "tuic", "masque", "anytls", "wireguard"]
# 默认「自动」：仅在选自动时由软件推荐；用户指定 Xray/sing-box/Mihomo 则严格使用
DEFAULT_CORE_MAP = {p: "自动" for p in CORE_PROTOCOLS}
PROXY_MODE_DEFAULT = "规则模式"
REFRESH_OPTIONS = ["不自动更新", "1小时", "6小时", "12小时", "24小时", "自定义"]
REFRESH_HOURS = {"不自动更新": 0, "1小时": 1, "6小时": 6, "12小时": 12, "24小时": 24}
THEME_OPTIONS = ["跟随系统", "浅色", "深色"]
FONT_SIZE_OPTIONS = ["12", "13", "14", "15", "16", "18"]
FONT_SIZE_DEFAULT = "13"
THEME_MAP = {"跟随系统": "System", "浅色": "Light", "深色": "Dark"}
DNS_OPTIONS = ["系统默认", "国内 DNS", "国外 DNS", "自定义"]
DNS_PRESETS = {
    "系统默认": None,
    "国内 DNS": ["223.5.5.5", "119.29.29.29"],
    "国外 DNS": ["8.8.8.8", "1.1.1.1"],
}
LOG_LEVELS = ["警告", "信息", "调试"]
LOG_LEVEL_MAP = {"警告": "warning", "信息": "info", "调试": "debug"}
LOG_LEVEL_REV = {"warning": "警告", "info": "信息", "debug": "调试"}

APP_VERSION = "0.31.12"
GITHUB_REPO = "Cuarentas/Mobility"


def normalize_version(v: str) -> tuple:
    v = (v or "").strip().lstrip("vV")
    parts = []
    for x in v.split("."):
        try:
            parts.append(int(re.sub(r"[^0-9].*", "", x) or 0))
        except Exception:
            parts.append(0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:3])


def version_newer(remote: str, local: str) -> bool:
    return normalize_version(remote) > normalize_version(local)



def get_base_dir() -> Path:
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).parent
    return Path(__file__).parent


def get_resource_path(relative: str) -> Path:
    if getattr(sys, 'frozen', False):
        if hasattr(sys, '_MEIPASS'):
            return Path(sys._MEIPASS) / relative
        return Path(sys.executable).parent / relative
    return Path(__file__).parent / relative



def find_xray():
    """查找 xray.exe 路径"""
    candidates = [
        get_base_dir() / "core" / "xray.exe",
        get_base_dir() / "xray.exe",
    ]
    try:
        candidates.append(get_resource_path("core/xray.exe"))
    except Exception:
        pass
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        candidates.append(Path(sys._MEIPASS) / "core" / "xray.exe")
    for c in candidates:
        try:
            if c and Path(c).exists():
                return Path(c)
        except Exception:
            pass
    return None



def wait_local_port(port: int, host: str = "127.0.0.1", timeout: float = 8.0) -> bool:
    """等待本地端口可连接（用于确认 Xray SOCKS 已就绪再拉 TUN）。"""
    import socket
    deadline = time.time() + max(0.5, float(timeout))
    while time.time() < deadline:
        try:
            with socket.create_connection((host, int(port)), 0.4):
                return True
        except Exception:
            time.sleep(0.15)
    return False

def ensure_wintun(core_dir: Path, log_fn=None) -> bool:
    """确保 wintun.dll 与 xray.exe 同目录（Windows system 栈必需）。"""
    core_dir = Path(core_dir)
    core_dir.mkdir(parents=True, exist_ok=True)
    dest = core_dir / "wintun.dll"
    targets = [
        dest,
        get_base_dir() / "wintun.dll",
        get_base_dir() / "core" / "wintun.dll",
    ]
    for pth in targets:
        if pth.exists() and pth.stat().st_size > 1000:
            if pth.resolve() != dest.resolve():
                try:
                    import shutil
                    shutil.copy2(pth, dest)
                    if log_fn:
                        log_fn(f"已复制 wintun.dll → {dest}")
                except Exception:
                    pass
            return dest.exists()
    # 从官方包下载（含多架构）
    url = "https://www.wintun.net/builds/wintun-0.14.1.zip"
    try:
        if log_fn:
            log_fn("正在下载 wintun.dll ...")
        import tempfile, zipfile
        r = requests.get(url, timeout=60, headers={"User-Agent": "Mobility"})
        r.raise_for_status()
        tmp = Path(tempfile.gettempdir()) / "wintun.zip"
        tmp.write_bytes(r.content)
        out = Path(core_dir) / "wintun.dll"
        Path(core_dir).mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(tmp, "r") as zf:
            # prefer amd64
            candidates = [n for n in zf.namelist() if n.lower().endswith("wintun.dll")]
            pick = None
            for n in candidates:
                if "amd64" in n.lower() or "x64" in n.lower():
                    pick = n
                    break
            if not pick and candidates:
                pick = candidates[0]
            if not pick:
                if log_fn:
                    log_fn("wintun 压缩包内未找到 dll")
                return False
            out.write_bytes(zf.read(pick))
        if log_fn:
            log_fn(f"wintun.dll 已保存到 {out}")
        return out.exists()
    except Exception as e:
        if log_fn:
            log_fn(f"下载 wintun 失败：{e}")
        return False



def find_singbox():
    candidates = [
        get_base_dir() / "core" / "sing-box.exe",
        get_base_dir() / "sing-box.exe",
    ]
    try:
        if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
            candidates.append(Path(sys._MEIPASS) / "core" / "sing-box.exe")
    except Exception:
        pass
    for c in candidates:
        try:
            if c.exists():
                return c
        except Exception:
            pass
    return None


def ensure_singbox(core_dir: Path, log_fn=None):
    """确保 sing-box.exe 存在；缺失时尝试从 GitHub 下载。"""
    core_dir = Path(core_dir)
    core_dir.mkdir(parents=True, exist_ok=True)
    dest = core_dir / "sing-box.exe"
    if dest.exists() and dest.stat().st_size > 1000:
        return dest
    existing = find_singbox()
    if existing and existing.resolve() != dest.resolve():
        try:
            import shutil
            shutil.copy2(existing, dest)
            return dest
        except Exception:
            pass
    # 官方资源名含版本号，先走 API 再下载
    try:
        if log_fn:
            log_fn("正在下载 sing-box 核心 ...")
        import tempfile, zipfile
        api = "https://api.github.com/repos/SagerNet/sing-box/releases/latest"
        meta = requests.get(api, timeout=30, headers={"User-Agent": "Mobility"}).json()
        url = None
        for a in meta.get("assets") or []:
            name = a.get("name") or ""
            if name.endswith("windows-amd64.zip") and "cgo" not in name:
                url = a.get("browser_download_url")
                break
        if not url:
            for a in meta.get("assets") or []:
                name = (a.get("name") or "").lower()
                if "windows" in name and "amd64" in name and name.endswith(".zip"):
                    url = a.get("browser_download_url")
                    break
        if not url:
            if log_fn:
                log_fn("未找到 sing-box windows-amd64 资源")
            return None
        r = requests.get(url, timeout=120, headers={"User-Agent": "Mobility"})
        r.raise_for_status()
        tmp = Path(tempfile.gettempdir()) / "singbox.zip"
        tmp.write_bytes(r.content)
        with zipfile.ZipFile(tmp, "r") as zf:
            pick = None
            for n in zf.namelist():
                if n.lower().endswith("sing-box.exe"):
                    pick = n
                    break
            if not pick:
                if log_fn:
                    log_fn("sing-box 压缩包内未找到 exe")
                return None
            dest.write_bytes(zf.read(pick))
        if log_fn:
            log_fn(f"sing-box 已保存到 {dest}")
        return dest if dest.exists() else None
    except Exception as e:
        if log_fn:
            log_fn(f"下载 sing-box 失败：{e}")
        return None


def find_mihomo():
    candidates = [
        get_base_dir() / "core" / "mihomo.exe",
        get_base_dir() / "mihomo.exe",
    ]
    try:
        if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
            candidates.append(Path(sys._MEIPASS) / "core" / "mihomo.exe")
    except Exception:
        pass
    for c in candidates:
        try:
            if c.exists():
                return c
        except Exception:
            pass
    return None



def find_hysteria():
    """查找 hysteria.exe（Hysteria2 原生核心）"""
    candidates = [
        get_base_dir() / "core" / "hysteria.exe",
        get_base_dir() / "hysteria.exe",
    ]
    try:
        candidates.append(get_resource_path("core/hysteria.exe"))
    except Exception:
        pass
    try:
        if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
            candidates.append(Path(sys._MEIPASS) / "core" / "hysteria.exe")
    except Exception:
        pass
    for c in candidates:
        try:
            if c and Path(c).exists() and Path(c).stat().st_size > 1000:
                return Path(c)
        except Exception:
            continue
    return None



def ensure_mihomo(core_dir: Path, log_fn=None):
    """确保 mihomo.exe 存在；缺失时从 GitHub 下载。"""
    core_dir = Path(core_dir)
    core_dir.mkdir(parents=True, exist_ok=True)
    dest = core_dir / "mihomo.exe"
    if dest.exists() and dest.stat().st_size > 1000:
        return dest
    existing = find_mihomo()
    if existing and existing.resolve() != dest.resolve():
        try:
            import shutil
            shutil.copy2(existing, dest)
            return dest
        except Exception:
            pass
    try:
        if log_fn:
            log_fn("正在下载 Mihomo 核心 ...")
        import tempfile, zipfile
        api = "https://api.github.com/repos/MetaCubeX/mihomo/releases/latest"
        meta = requests.get(api, timeout=30, headers={"User-Agent": "Mobility"}).json()
        url = None
        # 优先：mihomo-windows-amd64-vX.Y.Z.zip（非 compatible / 非 go1xx）
        assets = meta.get("assets") or []
        for a in assets:
            name = a.get("name") or ""
            if re.match(r"mihomo-windows-amd64-v[\d.]+\.zip$", name):
                url = a.get("browser_download_url")
                break
        if not url:
            for a in assets:
                name = (a.get("name") or "").lower()
                if "windows-amd64" in name and name.endswith(".zip") and "compatible" not in name:
                    url = a.get("browser_download_url")
                    break
        if not url:
            if log_fn:
                log_fn("未找到 mihomo windows-amd64 资源")
            return None
        r = requests.get(url, timeout=120, headers={"User-Agent": "Mobility"})
        r.raise_for_status()
        tmp = Path(tempfile.gettempdir()) / "mihomo.zip"
        tmp.write_bytes(r.content)
        with zipfile.ZipFile(tmp, "r") as zf:
            pick = None
            for n in zf.namelist():
                low = n.lower()
                if low.endswith(".exe") and "mihomo" in low:
                    pick = n
                    break
            if not pick:
                for n in zf.namelist():
                    if n.lower().endswith(".exe"):
                        pick = n
                        break
            if not pick:
                if log_fn:
                    log_fn("mihomo 压缩包内未找到 exe")
                return None
            dest.write_bytes(zf.read(pick))
        if log_fn:
            log_fn(f"mihomo 已保存到 {dest}")
        return dest if dest.exists() else None
    except Exception as e:
        if log_fn:
            log_fn(f"下载 mihomo 失败：{e}")
        return None



def get_core_binary_version(exe_path, name_hint="") -> str:
    """尝试读取核心 exe 版本号。"""
    if not exe_path:
        return "未安装"
    try:
        path = Path(exe_path)
        if not path.exists() or path.stat().st_size < 1000:
            return "未安装"
    except Exception:
        return "未安装"
    hint = (name_hint or path.name or "").lower()
    try:
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        arg_lists = [
            [str(path), "-v"],
            [str(path), "version"],
            [str(path), "-version"],
            [str(path), "--version"],
        ]
        for args in arg_lists:
            try:
                r = subprocess.run(args, capture_output=True, text=True, timeout=6, creationflags=flags)
                out = ((r.stdout or "") + "\n" + (r.stderr or "")).strip()
                if not out:
                    continue
                if "mihomo" in hint or "clash" in hint:
                    patterns = [
                        r"(?:Mihomo|Clash(?:\s*Meta)?)[^0-9\n]*v?([0-9]+\.[0-9]+\.[0-9]+(?:-[\w.]+)?)",
                        r"\bv([0-9]+\.[0-9]+\.[0-9]+)\b",
                        r"\b([0-9]+\.[0-9]+\.[0-9]+)\b",
                    ]
                elif "sing" in hint:
                    patterns = [
                        r"version\s+([0-9]+\.[0-9]+\.[0-9]+)",
                        r"sing-box[^0-9\n]*([0-9]+\.[0-9]+\.[0-9]+)",
                        r"\b([0-9]+\.[0-9]+\.[0-9]+)\b",
                    ]
                else:
                    patterns = [
                        r"Xray\s+([0-9.]+)",
                        r"(?:Mihomo|Clash(?:\s*Meta)?)[^0-9\n]*v?([0-9]+\.[0-9]+\.[0-9]+)",
                        r"version\s+([0-9]+\.[0-9]+\.[0-9]+)",
                        r"\b([0-9]+\.[0-9]+\.[0-9]+(?:\.[0-9]+)?)\b",
                    ]
                for pat in patterns:
                    m = re.search(pat, out, re.I)
                    if m and m.group(1) and m.group(1) not in (".", "0", "0.0"):
                        return m.group(1)
            except Exception:
                continue
    except Exception:
        pass
    return "未知"



def fetch_github_latest_tag(repo: str) -> str:
    """从 GitHub releases/latest 取 tag_name。"""
    try:
        api = "https://api.github.com/repos/%s/releases/latest" % repo
        r = requests.get(api, timeout=20, headers={"User-Agent": "Mobility"})
        r.raise_for_status()
        tag = (r.json() or {}).get("tag_name") or ""
        return str(tag).lstrip("vV").strip()
    except Exception:
        return ""


def fetch_xray_latest_version() -> str:
    return fetch_github_latest_tag("XTLS/Xray-core")


def fetch_singbox_latest_version() -> str:
    return fetch_github_latest_tag("SagerNet/sing-box")


def fetch_hysteria_latest_version() -> str:
    return fetch_github_latest_tag("apernet/hysteria")


def fetch_mihomo_latest_version() -> str:
    return fetch_github_latest_tag("MetaCubeX/mihomo")

def get_xray_version(xray_path) -> str:
    if not xray_path:
        xray_path = find_xray()
    if not xray_path or not Path(xray_path).exists():
        return "未找到"
    try:
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        r = subprocess.run(
            [str(xray_path), "version"],
            capture_output=True, text=True, timeout=2,
            creationflags=flags,
            cwd=str(Path(xray_path).parent),
        )
        out = (r.stdout or "") + (r.stderr or "")
        m = re.search(r"Xray\s+([0-9]+(?:\.[0-9]+)*)", out, re.I)
        if m:
            return m.group(1)
        m2 = re.search(r"\b([0-9]+\.[0-9]+\.[0-9]+)\b", out)
        if m2:
            return m2.group(1)
        line = out.strip().splitlines()[0] if out.strip() else ""
        return line[:48] if line else "未知"
    except Exception:
        return "未知"


def get_icons_dir() -> Path:
    candidates = [
        get_base_dir() / "icons",
        Path(sys.executable).parent / "icons",
        Path(sys.executable).parent / "_internal" / "icons",
    ]
    try:
        candidates.append(get_resource_path("icons"))
    except Exception:
        pass
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        candidates.append(Path(sys._MEIPASS) / "icons")
    for d in candidates:
        try:
            if d and Path(d).exists():
                return Path(d)
        except Exception:
            pass
    return get_base_dir() / "icons"


def b64_decode(s: str) -> str:
    s = s.strip().replace('-', '+').replace('_', '/')
    pad = 4 - len(s) % 4
    if pad != 4:
        s += '=' * pad
    return base64.b64decode(s).decode('utf-8', errors='ignore')


def parse_vmess(link: str) -> dict | None:
    try:
        raw = link[8:]
        data = json.loads(b64_decode(raw))
        net = (data.get("net") or "tcp")
        if str(net).lower() == "websocket":
            net = "ws"
        return {
            "protocol": "vmess",
            "name": data.get("ps") or data.get("remark") or "vmess",
            "address": data.get("add") or data.get("address") or data.get("host") or "",
            "port": int(data.get("port", 443)),
            "uuid": data.get("id"),
            "alterId": int(data.get("aid", 0)),
            "security": data.get("scy") or "auto",
            "network": net or "tcp",
            "type": data.get("type") or "none",
            "host": data.get("host") or "",
            "path": data.get("path") or "/",
            "tls": data.get("tls") or "",
            "sni": data.get("sni") or data.get("host") or "",
            "fp": data.get("fp") or "chrome",
            "alpn": data.get("alpn") or "",
            "raw": link,
            "latency": None,
        }
    except Exception:
        return None


def parse_vless(link: str) -> dict | None:
    try:
        parsed = urllib.parse.urlparse(link)
        uuid = parsed.username
        address = parsed.hostname
        port = parsed.port or 443
        name = urllib.parse.unquote(parsed.fragment) if parsed.fragment else "vless"
        params = urllib.parse.parse_qs(parsed.query)

        def get_param(key, default=""):
            return params.get(key, [default])[0]

        return {
            "protocol": "vless",
            "name": name,
            "address": address,
            "port": int(port),
            "uuid": uuid,
            "encryption": get_param("encryption", "none") or "none",
            "flow": get_param("flow", ""),
            "network": get_param("type", "tcp") or "tcp",
            "security": get_param("security", "none") or "none",
            "sni": get_param("sni") or get_param("host") or "",
            "fp": get_param("fp", "") or "chrome",
            "pbk": get_param("pbk", ""),
            "sid": get_param("sid", ""),
            "spx": get_param("spx", ""),
            "path": urllib.parse.unquote(get_param("path", "") or "/") or "/",
            "host": get_param("host", "") or get_param("sni", ""),
            "serviceName": get_param("serviceName", "") or get_param("serviceName", ""),
            "mode": get_param("mode", ""),
            "alpn": get_param("alpn", ""),
            "headerType": get_param("headerType", ""),
            "raw": link,
            "latency": None,
        }
    except Exception:
        return None


def parse_trojan(link: str) -> dict | None:
    try:
        parsed = urllib.parse.urlparse(link)
        password = urllib.parse.unquote(parsed.username or "")
        address = parsed.hostname
        port = parsed.port or 443
        name = urllib.parse.unquote(parsed.fragment) if parsed.fragment else "trojan"
        params = urllib.parse.parse_qs(parsed.query)

        def get_param(key, default=""):
            return params.get(key, [default])[0]

        return {
            "protocol": "trojan",
            "name": name,
            "address": address,
            "port": int(port),
            "password": password,
            "network": get_param("type", "tcp"),
            "security": get_param("security", "tls"),
            "sni": get_param("sni") or get_param("peer") or "",
            "path": get_param("path", ""),
            "host": get_param("host", ""),
            "fp": get_param("fp") or get_param("fingerprint") or "chrome",
            "alpn": get_param("alpn", ""),
            "raw": link,
            "latency": None,
        }
    except Exception:
        return None


def parse_ss(link: str) -> dict | None:
    """解析 ss:// 链接（支持标准与 SIP002）"""
    try:
        raw = link[5:]  # 去掉 ss://
        name = "ss"
        if "#" in raw:
            raw, frag = raw.split("#", 1)
            name = urllib.parse.unquote(frag) or "ss"

        method = password = address = None
        port = 443

        # SIP002: ss://base64(method:password)@host:port
        if "@" in raw and not raw.startswith("@"):
            userinfo, hostinfo = raw.rsplit("@", 1)
            # userinfo 可能是 base64
            try:
                decoded = b64_decode(urllib.parse.unquote(userinfo))
                if ":" in decoded:
                    userinfo = decoded
            except Exception:
                userinfo = urllib.parse.unquote(userinfo)
            if ":" not in userinfo:
                return None
            method, password = userinfo.split(":", 1)
            hostinfo = hostinfo.split("?")[0]
            if ":" in hostinfo:
                address, port_s = hostinfo.rsplit(":", 1)
                port = int(port_s)
            else:
                address = hostinfo
        else:
            # 旧格式: ss://base64(method:password@host:port)
            decoded = b64_decode(urllib.parse.unquote(raw.split("?")[0]))
            if "@" not in decoded or ":" not in decoded:
                return None
            userinfo, hostinfo = decoded.rsplit("@", 1)
            method, password = userinfo.split(":", 1)
            if ":" in hostinfo:
                address, port_s = hostinfo.rsplit(":", 1)
                port = int(port_s)
            else:
                address = hostinfo

        if not all([method, password, address]):
            return None
        return {
            "protocol": "shadowsocks",
            "name": name,
            "address": address,
            "port": int(port),
            "method": method,
            "password": password,
            "raw": link,
            "latency": None,
        }
    except Exception:
        return None




def parse_socks(link: str) -> dict | None:
    """解析 socks:// / socks5:// / socks4:// 链接。"""
    try:
        from urllib.parse import urlparse, unquote, parse_qs
        raw = (link or "").strip()
        if not raw:
            return None
        low = raw.lower()
        version = "5"
        if low.startswith("socks4://"):
            version = "4"
        elif low.startswith("socks5://") or low.startswith("socks://"):
            version = "5"
        else:
            return None
        u = urlparse(raw)
        host = u.hostname
        if not host:
            return None
        port = int(u.port or 1080)
        user = unquote(u.username or "")
        password = unquote(u.password or "")
        q = {k: (v[0] if v else "") for k, v in parse_qs(u.query).items()}
        name = unquote(u.fragment) if u.fragment else ("%s:%s" % (host, port))
        _u = user or q.get("user") or q.get("username") or ""
        _p = password or q.get("pass") or q.get("password") or ""
        _u, _p = normalize_socks_auth(_u, _p)
        return {
            "protocol": "socks",
            "name": name or host,
            "address": host,
            "port": port,
            "user": _u,
            "username": _u,
            "password": _p,
            "version": version,
            "udp": str(q.get("udp", "true")).lower() not in ("0", "false", "no"),
        }
    except Exception:
        return None


def normalize_socks_auth(user: str, password: str):
    """若用户名是 base64(user:pass) 则拆开；兼容 URL 编码。"""
    import base64
    from urllib.parse import unquote
    u = unquote((user or "").strip())
    p = unquote((password or "").strip())
    def _try(s):
        if not s or len(s) < 4:
            return None
        # 去空白
        s = "".join(str(s).split())
        for candidate in (s, s + "=", s + "==", s + "==="):
            try:
                raw = base64.b64decode(candidate, validate=False)
                dec = raw.decode("utf-8", errors="strict")
                if ":" in dec:
                    a, b = dec.split(":", 1)
                    a, b = a.strip(), b.strip()
                    if a and b and all(ord(ch) < 128 for ch in a + b):
                        return a, b
            except Exception:
                continue
        return None
    # user 里是 user:pass 明文
    if u and (not p) and ":" in u and "@" not in u:
        a, b = u.split(":", 1)
        if a and b:
            return a, b
    if u and (not p or u == p):
        got = _try(u)
        if got:
            return got
    if p and not u:
        got = _try(p)
        if got:
            return got
    # 若 password 也是 base64(user:pass) 且 user 像乱码
    if p and u and len(u) > 8:
        got = _try(p)
        if got:
            return got
    return u, p


def parse_hysteria2(link: str) -> dict | None:
    """解析 hysteria2:// 或 hy2:// 链接。"""
    try:
        from urllib.parse import urlparse, parse_qs, unquote
        raw = link.strip()
        if raw.startswith("hy2://"):
            raw = "hysteria2://" + raw[6:]
        u = urlparse(raw)
        host = u.hostname
        port = u.port or 443
        if not host:
            return None
        password = unquote(u.username or "")
        q = {k: (v[0] if v else "") for k, v in parse_qs(u.query).items()}
        name = unquote(u.fragment) if u.fragment else ("%s:%s" % (host, port))
        sni = q.get("sni") or q.get("peer") or host
        insecure = str(q.get("insecure") or q.get("allowInsecure") or "0") in ("1", "true", "True")
        obfs = q.get("obfs") or ""
        obfs_password = q.get("obfs-password") or q.get("obfs_password") or ""
        return {
            "protocol": "hysteria2",
            "name": name or host,
            "address": host,
            "port": int(port),
            "password": password,
            "sni": sni,
            "insecure": insecure,
            "obfs": obfs,
            "obfs_password": obfs_password,
            "network": "hysteria2",
            "raw": link.strip(),
        }
    except Exception:
        return None


def parse_tuic(link: str) -> dict | None:
    """解析 tuic:// 链接。"""
    try:
        from urllib.parse import urlparse, parse_qs, unquote
        u = urlparse(link.strip())
        host = u.hostname
        port = u.port or 443
        if not host:
            return None
        uuid = unquote(u.username or "")
        password = unquote(u.password or "")
        q = {k: (v[0] if v else "") for k, v in parse_qs(u.query).items()}
        name = unquote(u.fragment) if u.fragment else ("%s:%s" % (host, port))
        sni = q.get("sni") or host
        return {
            "protocol": "tuic",
            "name": name or host,
            "address": host,
            "port": int(port),
            "uuid": uuid,
            "password": password,
            "sni": sni,
            "congestion_control": q.get("congestion_control") or q.get("cc") or "bbr",
            "udp_relay_mode": q.get("udp_relay_mode") or "native",
            "alpn": q.get("alpn") or "h3",
            "allow_insecure": str(q.get("allow_insecure") or q.get("insecure") or "0") in ("1", "true", "True"),
            "network": "tuic",
            "raw": link.strip(),
        }
    except Exception:
        return None



def node_dup_key(node: dict) -> str:
    """用于判断节点是否重复：协议+地址+端口+uuid/密码。"""
    if not isinstance(node, dict):
        return ""
    proto = (node.get("protocol") or "").lower().strip()
    addr = (node.get("address") or "").lower().strip()
    port = str(node.get("port") or "").strip()
    uid = str(
        node.get("uuid")
        or node.get("id")
        or node.get("password")
        or node.get("token")
        or node.get("private_key")
        or ""
    ).strip()
    if not uid:
        uid = str(node.get("name") or "").strip()
    return "%s|%s|%s|%s" % (proto, addr, port, uid)

def parse_link(link: str) -> dict | None:
    link = link.strip()
    if not link:
        return None
    if link.startswith("vmess://"):
        return parse_vmess(link)
    if link.startswith("vless://"):
        return parse_vless(link)
    if link.startswith("trojan://"):
        return parse_trojan(link)
    if link.startswith("ss://"):
        return parse_ss(link)
    if link.startswith("socks://") or link.startswith("socks5://") or link.startswith("socks4://"):
        return parse_socks(link)
    if link.startswith("hysteria2://") or link.startswith("hy2://"):
        return parse_hysteria2(link)
    if link.startswith("tuic://"):
        return parse_tuic(link)
    if link.startswith("anytls://"):
        return parse_anytls(link)
    if link.startswith("wg://") or link.startswith("wireguard://"):
        return parse_wireguard_uri(link)
    return None


def parse_subscription_content(content: str) -> list[dict]:
    content = (content or "").strip()
    if not content:
        return []
    if content.startswith("\ufeff"):
        content = content.lstrip("\ufeff")
    nodes = []
    seen = set()
    schemes = (
        "vmess://", "vless://", "trojan://", "ss://", "ssr://",
        "socks://", "socks5://", "socks4://",
        "hysteria2://", "hy2://", "hysteria://",
        "tuic://", "anytls://", "wg://", "wireguard://",
    )
    link_re = re.compile(
        r"(?:vmess|vless|trojan|ssr?|socks5?|socks4?|hysteria2?|hy2|tuic|anytls|wireguard|wg)://[^\s<>\"'\]\)]+",
        re.IGNORECASE,
    )

    def _add(link: str):
        link = (link or "").strip().strip("'\"<>")
        if not link or link in seen:
            return
        # ssr 暂不支持解析，跳过
        if link.lower().startswith("ssr://"):
            return
        node = parse_link(link)
        if node and node.get("address"):
            seen.add(link)
            nodes.append(node)

    # 整段 base64 订阅
    try:
        decoded = b64_decode(content)
        if decoded and ("://" in decoded or "\n" in decoded):
            content = decoded
    except Exception:
        pass

    for line in content.splitlines():
        line = line.strip()
        if not line or line.startswith(("#", ";", "//")):
            continue
        if any(s in line.lower() for s in ("vmess://", "vless://", "trojan://", "ss://", "socks://", "hy2://", "hysteria", "tuic://", "anytls://", "wg://", "wireguard://")):
            for m in link_re.finditer(line):
                _add(m.group(0))
            continue
        try:
            inner = b64_decode(line).strip()
            if not inner:
                continue
            if "://" in inner:
                for m in link_re.finditer(inner):
                    _add(m.group(0))
                if not any(True for _ in link_re.finditer(inner)):
                    for sub in inner.splitlines():
                        sub = sub.strip()
                        if sub.lower().startswith(schemes):
                            _add(sub)
        except Exception:
            continue

    if not nodes:
        for m in link_re.finditer(content):
            _add(m.group(0))
    return nodes



def _safe_yaml_unquote(s: str) -> str:
    s = (s or "").strip()
    if len(s) >= 2 and ((s[0] == s[-1] == '"') or (s[0] == s[-1] == "'")):
        return s[1:-1]
    return s



def parse_anytls(link: str) -> dict | None:
    """anytls://password@host:port?sni=...&fp=chrome#name"""
    try:
        from urllib.parse import urlparse, parse_qs, unquote
        u = urlparse(link)
        host = u.hostname or ""
        port = int(u.port or 443)
        password = unquote(u.username or "")
        qs = parse_qs(u.query or "")
        def _q(k, default=""):
            v = qs.get(k) or qs.get(k.lower())
            return (v[0] if v else default) or default
        name = unquote(u.fragment) if u.fragment else (host or "anytls")
        return {
            "protocol": "anytls",
            "name": name,
            "address": host,
            "port": port,
            "password": password,
            "sni": _q("sni") or _q("peer") or host,
            "fp": _q("fp") or _q("fingerprint") or "chrome",
            "alpn": _q("alpn") or "",
            "insecure": _q("insecure", "0") in ("1", "true", "yes"),
            "udp": True,
        }
    except Exception:
        return None


def parse_wireguard_uri(link: str) -> dict | None:
    """wg:// or wireguard:// 简化链接：private@host:port?public=...&ip=...#name"""
    try:
        from urllib.parse import urlparse, parse_qs, unquote
        u = urlparse(link)
        host = u.hostname or ""
        port = int(u.port or 51820)
        private_key = unquote(u.username or "")
        qs = parse_qs(u.query or "")
        def _q(k, default=""):
            v = qs.get(k) or qs.get(k.replace("_", "-"))
            return (v[0] if v else default) or default
        name = unquote(u.fragment) if u.fragment else (host or "wireguard")
        return {
            "protocol": "wireguard",
            "name": name,
            "address": host,
            "port": port,
            "private_key": private_key or _q("private-key") or _q("private_key"),
            "public_key": _q("public") or _q("public-key") or _q("public_key"),
            "preshared_key": _q("preshared-key") or _q("psk") or "",
            "ip": _q("ip") or _q("address") or "",
            "ipv6": _q("ipv6") or "",
            "dns": _q("dns") or "",
            "mtu": _q("mtu") or "1280",
            "udp": True,
        }
    except Exception:
        return None


def parse_clash_proxies(text: str) -> list:
    """轻量解析 Clash / Mihomo YAML 的 proxies（含 masque）。"""
    nodes = []
    if not text:
        return nodes
    import re as _re
    # 只取 proxies: 段，避免 proxy-groups 干扰
    section = text
    msec = _re.search(r"(?m)^proxies:\s*\n", text)
    if msec:
        start = msec.end()
        # 直到下一个顶层键（无缩进且以 word: 开头）
        mend = _re.search(r"(?m)^[A-Za-z0-9_-]+:\s*$", text[start:])
        section = text[start: start + mend.start()] if mend else text[start:]
    elif "type:" not in text:
        return nodes

    blocks = _re.split(r"\n(?=\s*-\s+(?:name:|\{))", "\n" + section)
    if len(blocks) <= 1:
        blocks = _re.split(r"\n\s*-\s+", "\n" + section)
    for block in blocks:
        if "type:" not in block and "type :" not in block:
            continue
        fields = {}
        try:
            compact = " ".join(block.split())
            if "{" in compact and "}" in compact:
                inner = compact[compact.find("{") + 1 : compact.rfind("}")]
                parts, buf, depth = [], [], 0
                for ch in inner:
                    if ch == "[":
                        depth += 1
                    elif ch == "]":
                        depth = max(0, depth - 1)
                    if ch == "," and depth == 0:
                        parts.append("".join(buf)); buf = []
                    else:
                        buf.append(ch)
                if buf:
                    parts.append("".join(buf))
                for part in parts:
                    part = part.strip()
                    if ":" not in part:
                        continue
                    k, v = part.split(":", 1)
                    k = k.strip().strip("'\"").lower()
                    v = _safe_yaml_unquote(v.strip())
                    if k:
                        fields[k] = v
        except Exception:
            pass
        for line in block.splitlines():
            raw = line.rstrip()
            if not raw.strip() or raw.strip().startswith("#"):
                continue
            # 去掉列表前缀
            line = raw.strip()
            if line.startswith("- "):
                line = line[2:].strip()
            if line.startswith("{") and "}" in line:
                continue
            if ":" not in line:
                continue
            k, v = line.split(":", 1)
            k = k.strip().lower()
            v = _safe_yaml_unquote(v.strip())
            if v.startswith("[") and v.endswith("]"):
                v = v[1:-1]
            if k:
                fields[k] = v
        typ = (fields.get("type") or "").lower()
        server = fields.get("server") or fields.get("address") or ""
        port = fields.get("port") or ""
        name = fields.get("name") or server or typ or "clash"
        if not server or not port:
            continue
        try:
            port_i = int(float(str(port).split()[0]))
        except Exception:
            continue
        node = None
        if typ == "trojan":
            # path/host 常在 ws-opts 嵌套里，行解析容易丢，用块文本二次提取
            path = fields.get("path") or ""
            host = fields.get("host") or ""
            fp = fields.get("client-fingerprint") or fields.get("fp") or "chrome"
            try:
                m = _re.search(r"path:\s*['\"]?([^'\"\n]+)", block)
                if m and not path:
                    path = m.group(1).strip()
                m = _re.search(r"(?i)(?:headers:\s*\{\s*Host\s*:\s*|Host\s*:\s*)['\"]?([^'\"\n\},]+)", block)
                if m and not host:
                    host = m.group(1).strip()
                m = _re.search(r"(?i)(?:client-fingerprint|fp)\s*:\s*['\"]?([\w-]+)", block)
                if m:
                    fp = m.group(1).strip() or fp
            except Exception:
                pass
            sni = fields.get("sni") or fields.get("servername") or host or server
            node = {
                "protocol": "trojan", "name": name, "address": server, "port": port_i,
                "password": fields.get("password") or "",
                "sni": sni,
                "host": host or sni,
                "path": path or "",
                "network": (fields.get("network") or "tcp").lower(),
                "fp": fp or "chrome",
                "security": "tls",
            }
        elif typ == "vmess":
            node = {"protocol": "vmess", "name": name, "address": server, "port": port_i,
                    "uuid": fields.get("uuid") or fields.get("id") or "",
                    "alterId": int(fields.get("alterid") or fields.get("aid") or 0),
                    "security": fields.get("cipher") or fields.get("security") or "auto",
                    "network": (fields.get("network") or "tcp").lower(),
                    "path": fields.get("path") or "", "host": fields.get("host") or "",
                    "tls": "tls" if str(fields.get("tls")).lower() in ("true", "tls", "1") else ""}
        elif typ == "vless":
            path = fields.get("path") or ""
            host = fields.get("host") or ""
            try:
                m = _re.search(r"path:\s*['\"]?([^'\"\n]+)", block)
                if m and not path:
                    path = m.group(1).strip()
                m = _re.search(r"(?i)(?:headers:\s*\{\s*Host\s*:\s*|Host\s*:\s*)['\"]?([^'\"\n\},]+)", block)
                if m and not host:
                    host = m.group(1).strip()
            except Exception:
                pass
            node = {"protocol": "vless", "name": name, "address": server, "port": port_i,
                    "uuid": fields.get("uuid") or fields.get("id") or "",
                    "flow": fields.get("flow") or "",
                    "security": fields.get("security") or "tls",
                    "network": (fields.get("network") or "tcp").lower(),
                    "path": path, "host": host,
                    "sni": fields.get("servername") or fields.get("sni") or host or "",
                    "pbk": fields.get("public-key") or fields.get("pbk") or "",
                    "sid": fields.get("short-id") or fields.get("sid") or "",
                    "fp": fields.get("client-fingerprint") or fields.get("fp") or "chrome"}
        elif typ in ("ss", "shadowsocks"):
            node = {"protocol": "shadowsocks", "name": name, "address": server, "port": port_i,
                    "method": fields.get("cipher") or fields.get("method") or "aes-256-gcm",
                    "password": fields.get("password") or ""}
        elif typ in ("socks", "socks5", "socks4"):
            _su = fields.get("username") or fields.get("user") or ""
            _sp = fields.get("password") or fields.get("pass") or ""
            _su, _sp = normalize_socks_auth(_su, _sp)
            node = {
                "protocol": "socks",
                "name": name,
                "address": server,
                "port": port_i,
                "user": _su,
                "username": _su,
                "password": _sp,
                "version": "4" if typ == "socks4" else "5",
                "udp": str(fields.get("udp", True)).lower() not in ("false", "0", "no"),
            }
        elif typ in ("hysteria2", "hy2"):
            node = {"protocol": "hysteria2", "name": name, "address": server, "port": port_i,
                    "password": fields.get("password") or fields.get("auth") or "",
                    "sni": fields.get("sni") or server,
                    "insecure": str(fields.get("skip-cert-verify")).lower() in ("true", "1")}
        elif typ == "tuic":
            token = fields.get("token") or ""
            uuid = fields.get("uuid") or fields.get("user") or ""
            password = fields.get("password") or fields.get("passwd") or ""
            if token and not uuid:
                password = password or token
                uuid = uuid or token
            node = {
                "protocol": "tuic", "name": name, "address": server, "port": port_i,
                "uuid": uuid, "password": password, "token": token,
                "sni": fields.get("sni") or fields.get("servername") or server,
                "congestion_control": fields.get("congestion-controller") or fields.get("congestion_controller") or fields.get("cc") or "bbr",
                "udp_relay_mode": fields.get("udp-relay-mode") or fields.get("udp_relay_mode") or "native",
                "alpn": fields.get("alpn") or "h3",
                "allow_insecure": str(fields.get("skip-cert-verify")).lower() in ("true", "1"),
            }
        elif typ == "masque":
            # Cloudflare MASQUE：server 常为 172.16.0.2 占位，真实入口 IP 在 name/ip 中
            addr = (server or "").strip()
            ip_f = str(fields.get("ip") or "").strip()
            ip6_f = str(fields.get("ipv6") or "").strip()
            public_v4 = []
            public_v6 = []
            try:
                import re as _re
                blob = " ".join([str(name or ""), str(server or ""), ip_f, ip6_f])
                for m in _re.finditer(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b", blob):
                    ip = m.group(1)
                    if not is_private_ip(ip) and ip not in public_v4:
                        public_v4.append(ip)
                for m in _re.finditer(r"\b((?:[0-9a-fA-F]{1,4}:){2,7}[0-9a-fA-F]{1,4})\b", blob):
                    ip6 = m.group(1)
                    if not is_private_ip(ip6) and ip6 not in public_v6:
                        public_v6.append(ip6)
            except Exception:
                pass
            if not port_i:
                port_i = 443
            if public_v4:
                addr = public_v4[0]
                ip_f = public_v4[0]
            elif public_v6:
                addr = public_v6[0]
                ip6_f = public_v6[0]
            elif ip_f and not is_private_ip(ip_f):
                addr = ip_f
            elif addr and not is_private_ip(addr):
                pass
            elif ip6_f and not is_private_ip(ip6_f):
                addr = ip6_f

            # 最终仍是内网占位则用公网 ip 覆盖，保证测速有目标
            if is_private_ip(addr) and public_v4:
                addr = public_v4[0]
            if is_private_ip(addr) and public_v6:
                addr = public_v6[0]
            if not port_i:
                port_i = 443
            node = {
                "protocol": "masque",
                "name": name,
                "address": addr,
                "port": port_i or 443,
                "private_key": fields.get("private-key") or fields.get("private_key") or "",
                "public_key": fields.get("public-key") or fields.get("public_key") or "",
                "ip": ip_f or (public_v4[0] if public_v4 else ""),
                "ipv6": ip6_f or (public_v6[0] if public_v6 else ""),
                "uri": fields.get("uri") or "",
                "mtu": fields.get("mtu") or "1280",
                "sni": fields.get("sni") or "www.cloudflareaccess.com",
                "congestion_controller": fields.get("congestion-controller") or "bbr",
                "dns": fields.get("dns") or "",
                "udp": True,
            }
        elif typ == "anytls":
            node = {
                "protocol": "anytls",
                "name": name,
                "address": server,
                "port": port_i,
                "password": fields.get("password") or "",
                "sni": fields.get("sni") or fields.get("servername") or server,
                "fp": fields.get("client-fingerprint") or fields.get("fp") or "chrome",
                "alpn": fields.get("alpn") or "",
                "insecure": str(fields.get("skip-cert-verify")).lower() in ("true", "1"),
                "udp": True,
            }
        elif typ in ("wireguard", "wg"):
            node = {
                "protocol": "wireguard",
                "name": name,
                "address": server,
                "port": port_i,
                "private_key": fields.get("private-key") or fields.get("private_key") or "",
                "public_key": fields.get("public-key") or fields.get("public_key") or "",
                "preshared_key": fields.get("preshared-key") or fields.get("preshared_key") or fields.get("psk") or "",
                # 注意：不可回落到 address（那是 server 主机名）
                "ip": fields.get("ip") or "",
                "ipv6": fields.get("ipv6") or "",
                "dns": fields.get("dns") or "",
                "mtu": fields.get("mtu") or "1280",
                "reserved": fields.get("reserved") or "",
                "allowed_ips": fields.get("allowed-ips") or fields.get("allowed_ips") or "",
                "udp": True,
            }
        if node:
            nodes.append(node)
    return nodes



def parse_json_nodes(text: str) -> list:
    nodes = []
    try:
        data = json.loads(text)
    except Exception:
        return nodes
    outs = []
    if isinstance(data, dict):
        if isinstance(data.get("outbounds"), list):
            outs = data["outbounds"]
        elif isinstance(data.get("proxies"), list):
            outs = data["proxies"]
        elif data.get("type") and data.get("server"):
            outs = [data]
    elif isinstance(data, list):
        outs = data
    for o in outs:
        if not isinstance(o, dict):
            continue
        typ = (o.get("type") or o.get("protocol") or "").lower()
        if typ in ("direct", "block", "dns", "freedom", "blackhole", "api", "selector", "urltest"):
            continue
        server = o.get("server") or o.get("address") or ""
        port = o.get("server_port") or o.get("port") or 0
        name = o.get("tag") or o.get("name") or server or typ
        if not server or not port:
            try:
                vnext = (o.get("settings") or {}).get("vnext") or []
                if vnext:
                    server = vnext[0].get("address")
                    port = vnext[0].get("port")
                    users = vnext[0].get("users") or [{}]
                    uuid = users[0].get("id") or ""
                    proto = (o.get("protocol") or typ or "vmess").lower()
                    nodes.append({"protocol": proto, "name": str(name), "address": server,
                                  "port": int(port), "uuid": uuid, "network": "tcp"})
            except Exception:
                pass
            continue
        try:
            port = int(port)
        except Exception:
            continue
        proto = "shadowsocks" if typ in ("ss", "shadowsocks") else typ
        if proto == "hy2":
            proto = "hysteria2"
        if proto not in ("hysteria2", "tuic", "trojan", "vmess", "vless", "shadowsocks"):
            continue
        tls = o.get("tls") if isinstance(o.get("tls"), dict) else {}
        nodes.append({
            "protocol": proto, "name": str(name), "address": server, "port": port,
            "password": o.get("password") or "", "uuid": o.get("uuid") or "",
            "method": o.get("method") or o.get("cipher") or "",
            "sni": tls.get("server_name") or o.get("sni") or server,
            "flow": o.get("flow") or "",
        })
    return nodes


def parse_surge_like(text: str) -> list:
    nodes = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or line.startswith("[") or "=" not in line:
            continue
        name, rest = line.split("=", 1)
        name = name.strip()
        parts = [p.strip() for p in rest.split(",")]
        if len(parts) < 3:
            continue
        typ = parts[0].lower()
        server = parts[1]
        try:
            port = int(parts[2])
        except Exception:
            continue
        kv = {}
        for p in parts[3:]:
            if "=" in p:
                k, v = p.split("=", 1)
                kv[k.strip().lower()] = v.strip()
        if typ == "trojan":
            nodes.append({"protocol": "trojan", "name": name, "address": server, "port": port,
                          "password": kv.get("password") or "", "sni": kv.get("sni") or server})
        elif typ in ("ss", "shadowsocks"):
            nodes.append({"protocol": "shadowsocks", "name": name, "address": server, "port": port,
                          "method": kv.get("encrypt-method") or kv.get("method") or "aes-256-gcm",
                          "password": kv.get("password") or ""})
        elif typ == "vmess":
            nodes.append({"protocol": "vmess", "name": name, "address": server, "port": port,
                          "uuid": kv.get("uuid") or kv.get("password") or "",
                          "alterId": int(kv.get("alterid") or 0), "network": kv.get("obfs") or "tcp"})
        elif typ == "vless":
            nodes.append({"protocol": "vless", "name": name, "address": server, "port": port,
                          "uuid": kv.get("uuid") or "", "sni": kv.get("sni") or server})
        elif typ in ("hysteria2", "hy2"):
            nodes.append({"protocol": "hysteria2", "name": name, "address": server, "port": port,
                          "password": kv.get("password") or "", "sni": kv.get("sni") or server})
    return nodes



def normalize_group_name(name: str, *, local: bool = False) -> str:
    """统一分组显示名：本地： / 在线： / 单节点："""
    g = (name or "").strip() or ("本地导入" if local else "订阅")
    if g.startswith("单节点:") or g.startswith("单节点："):
        base = g.split(":", 1)[-1].split("：", 1)[-1].strip()
        if base in ("手动添加", "手动添加节点"):
            base = "手动"
        return "单节点：" + base
    if g.startswith("本地:") or g.startswith("本地："):
        return "本地：" + g.split(":", 1)[-1].split("：", 1)[-1].strip()
    if g.startswith("在线:") or g.startswith("在线："):
        return "在线：" + g.split(":", 1)[-1].split("：", 1)[-1].strip()
    if g.startswith("单节点"):
        base = g[3:].lstrip(":：").strip()
        return "单节点：" + (base or "导入")
    if local or g.startswith("本地"):
        base = g[2:].lstrip(":：").strip() if g.startswith("本地") else g
        return "本地：" + (base or "导入")
    return "在线：" + g


def group_order_key(g: str):
    """分组排序：收藏 → 本地 → 在线 → 单节点。"""
    g = (g or "").strip()
    if g.startswith("收藏"):
        return (-1, g)
    if g.startswith("本地"):
        return (0, g)
    if g.startswith("单节点"):
        return (2, g)
    if g.startswith("在线"):
        return (1, g)
    return (1, g)


def parse_nodes_any(text: str) -> list:
    """统一入口：URI 订阅 / Clash / JSON / Surge 等。"""
    text = (text or "").strip()
    if not text:
        return []
    # Clash/Mihomo YAML 优先（避免被 base64/URI 误判）
    if "proxies:" in text and ("type:" in text or "type :" in text):
        nodes = parse_clash_proxies(text)
        if nodes:
            return nodes
    nodes = []
    try:
        nodes = parse_subscription_content(text)
    except Exception:
        nodes = []
    if nodes:
        return nodes
    if text.startswith("{") or text.startswith("["):
        nodes = parse_json_nodes(text)
        if nodes:
            return nodes
    if "type:" in text and "server:" in text:
        nodes = parse_clash_proxies(text)
        if nodes:
            return nodes
    nodes = parse_surge_like(text)
    if nodes:
        return nodes
    try:
        i = text.find("{")
        if i >= 0:
            nodes = parse_json_nodes(text[i:])
            if nodes:
                return nodes
    except Exception:
        pass
    # 最后兜底：全文正则抠链接
    try:
        nodes = parse_subscription_content(text)
        if nodes:
            return nodes
    except Exception:
        pass
    return nodes



def http_delay_through_proxy(http_port: int, timeout: float = 5.0):
    """经本地 HTTP 代理访问 generate_204，返回毫秒。"""
    import time
    import urllib.request
    url = "http://www.gstatic.com/generate_204"
    proxy = "http://127.0.0.1:%d" % int(http_port)
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({"http": proxy, "https": proxy})
    )
    opener.addheaders = [("User-Agent", "Mozilla/5.0 MobilityDelay")]
    t0 = time.perf_counter()
    try:
        with opener.open(url, timeout=timeout) as resp:
            code = getattr(resp, "status", None) or resp.getcode()
            if code is not None and int(code) >= 500:
                return None
        return max(1, int((time.perf_counter() - t0) * 1000))
    except Exception:
        return None



def real_http_delay_one(node, core_path, work_dir, timeout=5.0):
    """经 Xray 真实代理访问 generate_204。不可用返回 None（）。"""
    import json, os, subprocess, time
    from pathlib import Path
    try:
        ob = build_outbound(node)
        if not ob:
            return None
    except Exception:
        return None
    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    port = 29200 + (os.getpid() % 300) + (abs(hash(str(node.get("address")) + str(node.get("port")))) % 80)
    ob = dict(ob)
    ob["tag"] = "proxy"
    cfg = {
        "log": {"loglevel": "error"},
        "inbounds": [{
            "tag": "http-in", "port": int(port), "listen": "127.0.0.1",
            "protocol": "http", "settings": {},
        }],
        "outbounds": [
            ob,
            {"tag": "direct", "protocol": "freedom", "settings": {}},
            {"tag": "block", "protocol": "blackhole"},
        ],
        "routing": {"domainStrategy": "AsIs", "rules": [
            {"type": "field", "inboundTag": ["http-in"], "outboundTag": "proxy"}
        ]},
    }
    cfg_path = work_dir / ("delay_one_%d.json" % port)
    try:
        cfg_path.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    except Exception:
        return None
    creationflags = 0
    try:
        if os.name == "nt":
            creationflags = subprocess.CREATE_NO_WINDOW
    except Exception:
        pass
    proc = None
    try:
        proc = subprocess.Popen(
            [str(core_path), "run", "-c", str(cfg_path)],
            cwd=str(Path(core_path).parent),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=creationflags,
        )
        time.sleep(0.4)
        if proc.poll() is not None:
            return None
        return http_delay_through_proxy(port, timeout=timeout)
    except Exception:
        return None
    finally:
        try:
            if proc and proc.poll() is None:
                proc.kill()
        except Exception:
            pass
        try:
            cfg_path.unlink(missing_ok=True)
        except Exception:
            pass


def batch_real_delay_test(nodes, xray_path, work_dir, timeout=5.0, log_fn=None):
    """单次启动 Xray，多入站测真实 HTTP 延迟。返回 {batch_index: ms}。"""
    import json, os, subprocess, time
    from pathlib import Path
    results = {}
    if not nodes:
        return results
    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    inbounds, outbounds, rules = [], [], []
    outbounds.append({"tag": "direct", "protocol": "freedom", "settings": {}})
    outbounds.append({"tag": "block", "protocol": "blackhole"})
    port_base = 29100
    index_map = []
    for i, n in enumerate(nodes):
        try:
            ob = build_outbound(n)
            if not ob:
                results[i] = None
                continue
            tag = "ob%d" % i
            ob["tag"] = tag
            outbounds.append(ob)
            port = port_base + i
            inbounds.append({
                "tag": "in%d" % i,
                "port": port,
                "listen": "127.0.0.1",
                "protocol": "http",
                "settings": {},
            })
            rules.append({"type": "field", "inboundTag": ["in%d" % i], "outboundTag": tag})
            index_map.append((i, port))
        except Exception:
            results[i] = None
    if not index_map:
        return results
    cfg = {
        "log": {"loglevel": "error"},
        "inbounds": inbounds,
        "outbounds": outbounds,
        "routing": {"domainStrategy": "AsIs", "rules": rules},
    }
    cfg_path = work_dir / ("delay_test_%d.json" % os.getpid())
    try:
        cfg_path.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    except Exception:
        return results
    creationflags = 0
    try:
        if os.name == "nt":
            creationflags = subprocess.CREATE_NO_WINDOW
    except Exception:
        pass
    proc = None
    try:
        proc = subprocess.Popen(
            [str(xray_path), "run", "-c", str(cfg_path)],
            cwd=str(Path(xray_path).parent),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
        )
        time.sleep(0.5)
        if proc.poll() is not None:
            return results
        from concurrent.futures import ThreadPoolExecutor, as_completed
        def _one(item):
            idx, port = item
            return idx, http_delay_through_proxy(port, timeout=timeout)
        with ThreadPoolExecutor(max_workers=min(32, len(index_map))) as ex:
            for fut in as_completed([ex.submit(_one, it) for it in index_map]):
                try:
                    idx, ms = fut.result()
                    results[idx] = ms
                except Exception:
                    pass
    finally:
        try:
            if proc and proc.poll() is None:
                proc.kill()
        except Exception:
            pass
        try:
            cfg_path.unlink(missing_ok=True)
        except Exception:
            pass
    return results




_IPV6_OK = None

def has_ipv6_connectivity(force: bool = False) -> bool:
    """检测本机是否具备可用 IPv6（无路由时 IPv6 测速全超时属正常）。"""
    global _IPV6_OK
    if _IPV6_OK is not None and not force:
        return bool(_IPV6_OK)
    ok = False
    try:
        s = socket.socket(socket.AF_INET6, socket.SOCK_DGRAM)
        try:
            s.settimeout(0.6)
            s.connect(("2606:4700:4700::1111", 53))
            ok = True
        finally:
            try:
                s.close()
            except Exception:
                pass
    except Exception:
        ok = False
    _IPV6_OK = ok
    return ok


def is_private_ip(host: str) -> bool:
    """判断是否为内网/保留地址（MASQUE 常见 172.16.0.2 占位）。"""
    try:
        h = str(host or "").strip().strip("[]").split("%")[0]
        if not h:
            return True
        if h in ("0.0.0.0", "127.0.0.1", "localhost", "::1"):
            return True
        parts = h.split(".")
        if len(parts) == 4 and all(p.isdigit() for p in parts):
            a, b = int(parts[0]), int(parts[1])
            if a == 10:
                return True
            if a == 172 and 16 <= b <= 31:
                return True
            if a == 192 and b == 168:
                return True
            if a == 127:
                return True
            if a == 169 and b == 254:
                return True
            if a == 100 and 64 <= b <= 127:
                return True
            return False
        hl = h.lower()
        if hl.startswith("fc") or hl.startswith("fd") or hl.startswith("fe80"):
            return True
        return False
    except Exception:
        return False



def extract_hosts_from_node(node: dict) -> list:
    """从节点字段/名称中提取可测速主机（IPv4 优先），MASQUE 会从 name/ip 挖公网 IP。"""
    hosts = []
    seen = set()

    def _add(v):
        v = str(v or "").strip()
        if not v:
            return
        parts = re.split(r"[\s|,;/]+", v)
        for part in parts:
            h = part.strip().strip("[]").strip("()").strip()
            if not h or h.isdigit():
                continue
            if h.count(":") == 1 and not h.startswith("["):
                left, right = h.rsplit(":", 1)
                if right.isdigit():
                    h = left.strip()
            h = h.split("%")[0].strip()
            if not h or len(h) < 3:
                continue
            if h.lower() in ("http", "https", "ws", "wss", "tcp", "udp", "tls", "ma", "masque", "cloudflare"):
                continue
            if is_private_ip(h):
                continue
            is_v6 = (":" in h and not any(c.isalpha() for c in h.replace(":", "")))
            if is_v6 and not has_ipv6_connectivity():
                continue
            key = h.lower()
            if key in seen:
                continue
            seen.add(key)
            hosts.append(h)

    if not isinstance(node, dict):
        return hosts
    # 优先 ip 字段（MASQUE 真实入口常在此）
    for k in ("ip", "address", "server", "servername", "hostname", "ipv6"):
        _add(node.get(k))
    try:
        blob = " ".join(str(node.get(k) or "") for k in ("name", "uri", "_label", "host", "sni", "remark"))
        for m in re.finditer(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b", blob):
            _add(m.group(1))
        for m in re.finditer(r"\b((?:[0-9a-fA-F]{1,4}:){2,7}[0-9a-fA-F]{1,4})\b", blob):
            _add(m.group(1))
    except Exception:
        pass
    # IPv4 优先，避免无路由 IPv6 拖成全超时
    v4, v6, other = [], [], []
    for h in hosts:
        if re.match(r"^\d{1,3}(?:\.\d{1,3}){3}$", h):
            v4.append(h)
        elif ":" in h and not any(c.isalpha() for c in h.replace(":", "")):
            v6.append(h)
        else:
            other.append(h)
    return v4 + other + v6



def udp_probe(host: str, port: int, timeout: float = 2.0) -> int | None:
    """UDP 可达性粗测（WG/TUIC/Hy2）。
    多数服务不回包：不再空等完整 timeout（否则会假显示 ~3000ms）。
    有回包用真实 RTT；无回包用短耗时数字（不标超时）。
    """
    try:
        host = str(host or "").strip().strip("[]")
        port = int(port)
        if not host or port <= 0:
            return None
        is_v6 = ":" in host and not any(c.isalpha() for c in host.replace(":", ""))
        if is_v6 and not has_ipv6_connectivity():
            return None
        family = socket.AF_INET6 if is_v6 else socket.AF_INET
        s = socket.socket(family, socket.SOCK_DGRAM)
        try:
            wait = min(float(timeout or 2.0), 0.45)
            if wait < 0.2:
                wait = 0.2
            s.settimeout(wait)
            t0 = time.perf_counter()
            try:
                s.connect((host, port))
                s.send(b"\x00\x00\x00\x00")
            except Exception:
                return None
            got = False
            try:
                s.recv(64)
                got = True
            except Exception:
                pass
            ms = int((time.perf_counter() - t0) * 1000)
            if ms < 1:
                ms = 1
            if not got:
                ms = max(ms, 40)
                if ms > 500:
                    ms = 500
            return ms
        finally:
            try:
                s.close()
            except Exception:
                pass
    except Exception:
        return None



def tcp_ping(host: str, port: int, timeout: float = TEST_TIMEOUT) -> int | None:
    """TCP 连通性测速。自动清洗 host，支持 IPv4/IPv6/域名。"""
    try:
        host = str(host or "").strip().strip("[]").strip()
        # 去掉异常尾巴：空格、竖线、端口残留
        if not host:
            return None
        if " " in host or "|" in host or ";" in host:
            # 只取第一段合法 token
            for part in re.split(r"[\s|,;]+", host):
                part = part.strip().strip("[]")
                if not part:
                    continue
                if part.isdigit():
                    continue
                host = part
                break
        host = host.split("%")[0].strip()
        if host.endswith(":") and host.count(":") == 1:
            return None
        try:
            port = int(port)
        except Exception:
            return None
        if not host or port <= 0 or port > 65535:
            return None
        timeout = float(timeout or TEST_TIMEOUT)
        if timeout < 0.8:
            timeout = 0.8
        # 纯 IPv6 且本机无 IPv6：直接跳过
        is_v6_literal = (":" in host and not any(c.isalpha() for c in host.replace(":", "")))
        if is_v6_literal and not has_ipv6_connectivity():
            return None
        t0 = time.perf_counter()
        try:
            if is_v6_literal:
                infos = socket.getaddrinfo(host, port, socket.AF_INET6, socket.SOCK_STREAM)
            else:
                # 域名：优先 IPv4，避免无 IPv6 环境拖死
                try:
                    infos = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
                except Exception:
                    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except Exception:
            return None
        if not infos:
            return None
        # 尝试最多 2 个解析结果
        last_err = None
        for info in infos[:2]:
            try:
                af, socktype, proto, _canon, sa = info
                s = socket.socket(af, socktype, proto)
                try:
                    s.settimeout(timeout)
                    t1 = time.perf_counter()
                    s.connect(sa)
                    ms = int((time.perf_counter() - t1) * 1000)
                    if ms < 0:
                        ms = 0
                    return ms
                finally:
                    try:
                        s.close()
                    except Exception:
                        pass
            except Exception as e:
                last_err = e
                continue
        return None
    except Exception:
        return None




def tls_ping(host: str, port: int, timeout: float = 3.0, server_name: str | None = None) -> int | None:
    """TCP + TLS 握手耗时（适合 anytls / 多数 443 TLS 入口）。成功即返回真实 ms，不因偏大改成超时。"""
    import ssl
    try:
        host = str(host or "").strip().strip("[]").strip()
        port = int(port)
        if not host or port <= 0:
            return None
        timeout = float(timeout or 3.0)
        if timeout < 1.0:
            timeout = 1.0
        is_v6 = ":" in host and not any(c.isalpha() for c in host.replace(":", ""))
        if is_v6 and not has_ipv6_connectivity():
            return None
        try:
            if is_v6:
                infos = socket.getaddrinfo(host, port, socket.AF_INET6, socket.SOCK_STREAM)
            else:
                try:
                    infos = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
                except Exception:
                    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except Exception:
            return None
        sni = (server_name or host or "").strip() or host
        for info in (infos or [])[:2]:
            s = None
            ss = None
            try:
                af, socktype, proto, _c, sa = info
                s = socket.socket(af, socktype, proto)
                s.settimeout(timeout)
                t0 = time.perf_counter()
                s.connect(sa)
                ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
                try:
                    ctx.set_alpn_protocols(["h2", "http/1.1"])
                except Exception:
                    pass
                ss = ctx.wrap_socket(s, server_hostname=sni)
                ms = int((time.perf_counter() - t0) * 1000)
                if ms < 0:
                    ms = 0
                return ms
            except Exception:
                continue
            finally:
                try:
                    if ss is not None:
                        ss.close()
                except Exception:
                    pass
                try:
                    if s is not None:
                        s.close()
                except Exception:
                    pass
        return None
    except Exception:
        return None



def build_ws_settings(node: dict, sni: str = "") -> dict:
    """WebSocket 配置（ / Xray）。

    path 含 ?ed=2048 时：拆成 path + maxEarlyData + earlyDataHeaderName，
    避免部分核心把带 query 的 path 匹配失败导致 503。
    """
    host_header = (node.get("host") or sni or node.get("sni") or "").strip()
    path = (node.get("path") or "/").strip() or "/"
    try:
        path = urllib.parse.unquote(path)
    except Exception:
        pass
    if not path.startswith("/"):
        path = "/" + path
    max_early = 0
    try:
        m_ed = re.search(r"[?&]ed=(\d+)", path)
        if m_ed:
            max_early = int(m_ed.group(1))
            # 去掉 query，只保留纯 path
            path = path.split("?", 1)[0] or "/"
    except Exception:
        pass
    if max_early <= 0:
        try:
            max_early = int(node.get("maxEarlyData") or node.get("ed") or 0)
        except Exception:
            max_early = 0
    ws = {"path": path}
    if host_header:
        # Xray 26：只用独立 host，避免 headers.Host 弃用警告
        ws["host"] = host_header
    if max_early > 0:
        ws["maxEarlyData"] = max_early
        ws["earlyDataHeaderName"] = "Sec-WebSocket-Protocol"
    return ws



def build_outbound(node: dict) -> dict:
    if not node or not isinstance(node, dict):
        return None
    protocol = (node.get("protocol") or "").lower()

    if protocol == "vmess":
        enc = str(node.get("security") or node.get("scy") or "auto").strip() or "auto"
        if enc.lower() in ("tls", "xtls", "reality"):
            enc = "auto"
        try:
            aid = int(node.get("alterId") or 0)
        except Exception:
            aid = 0
        uid = str(node.get("uuid") or node.get("id") or "").strip()
        user = {"id": uid, "alterId": aid, "security": enc}
        network = str(node.get("network") or "tcp").lower().strip() or "tcp"
        if network == "websocket":
            network = "ws"
        stream = {"network": network}
        tls_flag = str(node.get("tls") or node.get("security") or "").lower().strip()
        if tls_flag in ("auto", "aes-128-gcm", "chacha20-poly1305", "none", "zero"):
            # security 也可能是加密方式，不是传输层 TLS
            tls_flag = str(node.get("tls") or "").lower().strip()
        sni = (node.get("sni") or node.get("host") or node.get("address") or "")
        host_hdr = (node.get("host") or node.get("sni") or "").strip()
        fp = str(node.get("fp") or "").strip()
        if fp in ("none", "0"):
            fp = ""
        try:
            port_i = int(node.get("port") or 443)
        except Exception:
            port_i = 443
        # 以节点 tls 字段为准（本例 tls=tls 必须开）
        need_tls = tls_flag in ("tls", "xtls", "true", "1")
        if (not need_tls) and tls_flag not in ("none", "0", "false"):
            if network in ("ws", "grpc") and port_i == 443:
                need_tls = True
        if need_tls:
            stream["security"] = "tls"
            tls_set = {
                "serverName": sni,
                "fingerprint": fp,
            }
            # Xray 26 已移除 allowInsecure，不要写入
            alpn = node.get("alpn")
            if isinstance(alpn, str) and alpn.strip():
                tls_set["alpn"] = [x.strip() for x in alpn.split(",") if x.strip()]
            elif isinstance(alpn, list) and alpn:
                tls_set["alpn"] = list(alpn)
            stream["tlsSettings"] = tls_set
        if network == "ws":
            stream["wsSettings"] = build_ws_settings(node, sni)
            # 确保 Host 头存在（CDN 节点必需）
            try:
                if host_hdr and isinstance(stream.get("wsSettings"), dict):
                    stream["wsSettings"]["host"] = host_hdr
            except Exception:
                pass
        elif network == "grpc":
            stream["grpcSettings"] = {
                "serviceName": (node.get("path") or node.get("serviceName") or "").lstrip("/")
            }
        elif network == "tcp":
            header_type = str(node.get("type") or node.get("headerType") or "").lower()
            if header_type == "http":
                stream["tcpSettings"] = {
                    "header": {
                        "type": "http",
                        "request": {
                            "path": [node.get("path") or "/"],
                            "headers": {"Host": [host_hdr or sni or ""]},
                        },
                    }
                }
        addr = str(
            node.get("address") or node.get("add") or node.get("host") or node.get("server") or ""
        ).strip()
        if not uid:
            raise ValueError("VMess 节点缺少 UUID")
        if not addr:
            raise ValueError("VMess 节点缺少地址")
        out = {
            "tag": "proxy",
            "protocol": "vmess",
            "settings": {
                "vnext": [{
                    "address": addr,
                    "port": port_i,
                    "users": [user],
                }]
            },
            "streamSettings": stream,
        }
        try:
            sec = (stream.get("security") or "").lower()
        except Exception:
            sec = ""
        try:
            net = (stream.get("network") or "tcp").lower()
        except Exception:
            net = "tcp"
        # VMess 默认关闭 Mux，与 v2rayN 常见配置一致，避免 WS/CDN 异常
        return out

    if protocol == "vless":
        uid = str(node.get("uuid") or node.get("id") or "").strip()
        user = {
            "id": uid,
            "encryption": "none",
        }
        flow = (node.get("flow") or "").strip()
        if flow:
            user["flow"] = flow

        network = str(node.get("network") or node.get("type") or "tcp").lower().strip()
        if network in ("websocket", "ws"):
            network = "ws"
        if network in ("httpupgrade", "http_upgrade"):
            network = "httpupgrade"
        if network in ("splithttp", "xhttp"):
            network = "xhttp"
        stream = {"network": network if network else "tcp"}

        security = (node.get("security") or "").lower().strip()
        if not security or security in ("none", "0", "false"):
            if node.get("pbk"):
                security = "reality"
            elif node.get("sni") or node.get("fp") or str(node.get("tls") or "").lower() in ("tls", "true", "1"):
                security = "tls"
            else:
                security = "none"
        # tls 字段优先
        if str(node.get("tls") or "").lower() in ("tls", "true", "1") and security in ("none", "", "0", "false"):
            security = "tls"

        sni = (node.get("sni") or node.get("host") or node.get("address") or "")
        fp = str(node.get("fp") or "").strip().lower()
        if fp in ("none", "0"):
            fp = ""
        _fp_ok = ("chrome", "firefox", "safari", "edge", "ios", "android", "360", "qq", "random", "randomized")
        if fp and fp not in _fp_ok:
            fp = "chrome"
        if not fp and security == "tls" and network in ("ws", "grpc", "httpupgrade", "xhttp"):
            fp = "chrome"

        if security == "tls":
            stream["security"] = "tls"
            tls = {"serverName": sni}
            if fp:
                tls["fingerprint"] = fp
            alpn = node.get("alpn")
            if alpn:
                if isinstance(alpn, str):
                    tls["alpn"] = [x.strip() for x in alpn.split(",") if x.strip()]
                elif isinstance(alpn, list):
                    tls["alpn"] = list(alpn)
            stream["tlsSettings"] = tls
        elif security == "reality":
            if network in ("ws", "websocket", "httpupgrade", "http"):
                raise ValueError(
                    "Xray 26 不再支持 REALITY + WebSocket（仅支持 RAW/XHTTP/gRPC）。"
                    "请将核心设为自动或 sing-box 后重试。"
                )
            stream["security"] = "reality"
            stream["realitySettings"] = {
                "show": False,
                "serverName": sni,
                "fingerprint": fp or "chrome",
                "publicKey": (node.get("pbk") or "").strip(),
                "shortId": (node.get("sid") or "").strip(),
                "spiderX": (node.get("spx") or "") or "",
            }

        if network == "ws":
            stream["wsSettings"] = build_ws_settings(node, sni)
        elif network == "grpc":
            stream["grpcSettings"] = {
                "serviceName": node.get("serviceName") or node.get("path") or "",
                "multiMode": False,
            }
        elif network == "xhttp":
            stream["network"] = "xhttp"
            stream["xhttpSettings"] = {
                "path": node.get("path") or "/",
                "host": node.get("host") or sni or "",
                "mode": node.get("mode") or "auto",
            }
        elif network == "httpupgrade":
            stream["network"] = "httpupgrade"
            stream["httpupgradeSettings"] = {
                "path": node.get("path") or "/",
                "host": node.get("host") or sni or "",
            }
        elif network in ("h2", "http"):
            stream["network"] = "h2"
            stream["httpSettings"] = {
                "path": node.get("path") or "/",
                "host": [node.get("host") or sni or node.get("address") or ""],
            }
        elif network == "tcp":
            header_type = (node.get("headerType") or node.get("header") or "").lower()
            if header_type == "http":
                stream["tcpSettings"] = {
                    "header": {
                        "type": "http",
                        "request": {
                            "path": [node.get("path") or "/"],
                            "headers": {
                                "Host": [node.get("host") or sni or node.get("address") or ""]
                            },
                        },
                    }
                }

        try:
            port_i = int(node.get("port") or 443)
        except Exception:
            port_i = 443
        settings = {
            "vnext": [{
                "address": str(node.get("address") or "").strip(),
                "port": port_i,
                "users": [user],
            }],
        }
        # xudp 仅在非 WS 时启用，避免部分 CDN/WS 节点异常
        net = (stream.get("network") or "tcp").lower()
        if net not in ("ws", "websocket", "httpupgrade"):
            settings["packetEncoding"] = "xudp"
        return {
            "tag": "proxy",
            "protocol": "vless",
            "settings": settings,
            "streamSettings": stream,
        }

    if protocol == "trojan":
        network = str(node.get("network") or node.get("type") or "tcp").lower().strip() or "tcp"
        if network in ("websocket", "ws"):
            network = "ws"
        sni = (node.get("sni") or node.get("host") or node.get("address") or "")
        fp = str(node.get("fp") or "").strip()
        if fp in ("none", "0", ""):
            # CDN / WS 节点无 fp 时默认 chrome（与 v2rayN 常见默认一致）
            fp = "chrome" if network == "ws" else ""
        stream = {
            "network": network,
            "security": "tls",
            "tlsSettings": {"serverName": sni},
        }
        if fp:
            stream["tlsSettings"]["fingerprint"] = fp
        # 仅当节点显式带 alpn 时写入，避免强制 http/1.1 导致部分节点 503
        alpn = node.get("alpn")
        if alpn:
            if isinstance(alpn, str) and alpn.strip():
                stream["tlsSettings"]["alpn"] = [x.strip() for x in alpn.split(",") if x.strip()]
            elif isinstance(alpn, list) and alpn:
                stream["tlsSettings"]["alpn"] = list(alpn)
        if network == "ws":
            stream["wsSettings"] = build_ws_settings(node, sni)
        try:
            port_i = int(node.get("port") or 443)
        except Exception:
            port_i = 443
        pwd = str(node.get("password") or node.get("uuid") or "").strip()
        addr = str(node.get("address") or "").strip()
        if not addr or not pwd:
            return None
        return {
            "tag": "proxy",
            "protocol": "trojan",
            "settings": {
                "servers": [{
                    "address": addr,
                    "port": port_i,
                    "password": pwd,
                }]
            },
            "streamSettings": stream,
        }

    if protocol == "shadowsocks":
        return {
            "tag": "proxy",
            "protocol": "shadowsocks",
            "settings": {
                "servers": [{
                    "address": node["address"],
                    "port": node["port"],
                    "method": node.get("method") or "aes-256-gcm",
                    "password": node["password"],
                }]
            },
        }

    if protocol in ("socks", "socks5", "socks4"):
        addr = str(node.get("address") or node.get("server") or "").strip()
        try:
            port = int(node.get("port") or 1080)
        except Exception:
            port = 1080
        if not addr:
            raise ValueError("SOCKS 节点缺少地址")
        user = str(node.get("user") or node.get("username") or node.get("id") or "").strip()
        password = str(node.get("password") or node.get("pass") or "").strip()
        user, password = normalize_socks_auth(user, password)
        server = {"address": addr, "port": int(port)}
        if user or password:
            server["users"] = [{"user": user, "pass": password}]
        # Xray socks 可带 version
        try:
            ver = str(node.get("version") or "5")
            if ver in ("4", "5"):
                server["version"] = ver
        except Exception:
            pass
        return {
            "tag": "proxy",
            "protocol": "socks",
            "settings": {"servers": [server]},
        }

    if protocol in ("shadowsocks", "ss"):
        addr = str(node.get("address") or node.get("server") or "").strip()
        try:
            port = int(node.get("port") or 0)
        except Exception:
            port = 0
        method = str(node.get("method") or node.get("cipher") or "aes-256-gcm").strip() or "aes-256-gcm"
        password = str(node.get("password") or node.get("pass") or "").strip()
        if not addr or port <= 0 or not password:
            return None
        stream = {"network": "tcp"}
        # 可选插件
        plugin = str(node.get("plugin") or "").strip()
        plugin_opts = str(node.get("plugin_opts") or node.get("pluginOpts") or "").strip()
        settings = {
            "servers": [{
                "address": addr,
                "port": port,
                "method": method,
                "password": password,
            }]
        }
        if plugin:
            # Xray 用 streamSettings + 部分版本支持 sip003，这里仅标准 ss
            pass
        return {
            "tag": "proxy",
            "protocol": "shadowsocks",
            "settings": settings,
            "streamSettings": stream,
        }

    return None


def node_key(node: dict) -> str:
    """节点唯一键，用于高亮/选中（避免同名同延迟标签撞车）。"""
    if not isinstance(node, dict):
        return ""
    return "%s|%s|%s|%s" % (
        node.get("protocol") or "",
        node.get("address") or "",
        node.get("port") or "",
        node.get("name") or "",
    )


def node_label(node: dict) -> str:
    lat = node.get("latency")
    if lat is None:
        lat_s = "未测"
    elif lat < 0:
        lat_s = "超时"
    else:
        lat_s = f"{lat}ms"
    name = str(node.get("name") or "node").strip()
    proto = (node.get("protocol") or "?").lower()
    # 名称里已带 [vless]/[Hy2] 等前缀时不再重复
    low = name.lower()
    if low.startswith("[") and "]" in name[:16]:
        display = name
    else:
        display = f"[{proto}] {name}"
    if len(display) > 36:
        display = display[:36] + "…"
    return f"{display} ({lat_s})"


class App(ctk.CTk):
    def __init__(self):
        super().__init__()

        self.title("Mobility")
        try:
            sw = int(self.winfo_screenwidth() or 1366)
            sh = int(self.winfo_screenheight() or 768)
        except Exception:
            sw, sh = 1366, 768
        self._ui_screen = (sw, sh)
        # 固定默认 980×780（1920×1080 @100%/125%；启动后不再自动改尺寸）
        self._preferred_win = (980, 780)
        win_w, win_h = self._preferred_win
        x = max(0, (sw - win_w) // 2)
        y = max(0, min(20, (sh - win_h) // 2))
        self.geometry("%dx%d+%d+%d" % (win_w, win_h, x, y))
        self.resizable(True, True)
        self.minsize(920, 680)

        self.base_dir = get_base_dir()
        self.core_dir = self.base_dir / "core"
        self.core_dir.mkdir(exist_ok=True)
        self.logs_dir = self.base_dir / "logs"
        self.logs_dir.mkdir(exist_ok=True)
        self.log_file = self.logs_dir / "xray.log"
        self.app_log_file = self.logs_dir / "mobility.log"
        self.settings_path = self.base_dir / "Subscribe.json"
        self.log_level = "警告"

        self.xray_process = None
        self.singbox_process = None
        self.mihomo_process = None
        self.hysteria_process = None
        self.is_running = False
        try:
            self.after(0, self._update_run_button_visual)
        except Exception:
            pass
        self.is_testing = False
        self.nodes: list[dict] = []
        self.current_node = None
        self.subscription_url = ""
        self.subscriptions = []
        self.test_timeout = DEFAULT_TEST_TIMEOUT
        self.connectivity_urls = list(DEFAULT_CONNECTIVITY_URLS)
        self.group_nodes_by_sub = True
        self.rule_set_urls = []
        self._drag_data = None
        self._pending_node = None
        self._pending_label = None
        self._node_row_meta = []
        self._xray_ver = "未知"
        self.tun_enabled = False
        self.tun_settings = dict(DEFAULT_TUN_SETTINGS)
        self.policy_groups = []
        self.chain_proxy = {"enabled": False, "pre_key": ""}
        self.custom_config_text = ""
        self.custom_outbounds = []
        self.active_policy_group = ""
        self.routing_extra_direct = ""
        self.routing_extra_proxy = ""
        self.routing_extra_block = ""
        self.routing_extra_ip_direct = ""
        self.routing_extra_ip_proxy = ""
        self.routing_abroad_only = False
        self.routing_process_direct = ""
        self.routing_process_proxy = ""
        self.health_check_enabled = False
        self.health_check_interval_min = 5
        self._health_job = None
        self._sub_refresh_fail_count = 0
        self.notify_enabled = False
        self.favorite_keys = []
        self.recent_keys = []
        self.proxy_core = "Xray"
        self.core_map = dict(DEFAULT_CORE_MAP)
        self.live_stats_enabled = False  # 实时网速/内存，默认关闭
        self.tray_show_speed = False  # 托盘标题显示上传下载
        self.font_size = 13
        self.hotkey_toggle = ""
        self.hotkey_proxy = ""  # 兼容旧版「启停」
        self.hotkey_start = ""
        self.hotkey_stop = ""
        self.hotkey_clear_proxy = ""
        self.hotkey_set_proxy = ""
        self.hotkey_pac = ""
        self.hotkey_clipboard = ""
        self.hotkey_scan_screen = ""
        self.hotkey_test_group = ""
        self.proxy_mode = PROXY_MODE_DEFAULT
        self.close_to_tray = False
        self.auto_start = False
        self.auto_connect = False
        self.socks_port = 10808
        self.http_port = 10809
        self.refresh_label = "不自动更新"
        self._refresh_after_id = None
        self.start_minimized = False
        self.theme_label = "跟随系统"
        self.allow_lan = False
        self.filter_text = ""
        self.direct_domains = ""
        self.proxy_domains = ""
        self.dns_mode = "系统默认"
        self.dns_custom = "8.8.8.8,1.1.1.1"
        self.log_level = "警告"
        self.tray_icon = None
        self._proxy_backup = None  # 启动代理前的系统代理，退出时还原给 v2rayN 等
        self._proxy_owned = False
        self._winhttp_backup = None
        self._lock = Lock()
        self._run_started_at = None
        self._bytes_up = 0
        self._bytes_down = 0
        self._last_up = 0
        self._last_down = 0
        self._last_stat_ts = 0.0
        self._speed_up = 0.0
        self._speed_down = 0.0
        self.api_port = 10085
        self._custom_refresh_hours = 0
        self.icons_dir = get_icons_dir()

        try:
            ctk.set_widget_scaling(1.0)
            ctk.set_window_scaling(1.0)
        except Exception:
            pass
        self.create_widgets()
        self.protocol("WM_DELETE_WINDOW", self.on_closing)

        try:
            self.update_idletasks()
        except Exception:
            pass
        try:
            self.bind("<Delete>", self._on_delete_key)
            self.bind("<Return>", self.confirm_pending_node)
            self.bind("<KP_Enter>", self.confirm_pending_node)
        except Exception:
            pass
        self.after(50, self.startup)

    def create_widgets(self):
        # 窗口图标
        try:
            ico = self.icons_dir / "mobility.ico"
            if ico.exists():
                self.iconbitmap(str(ico))
        except Exception:
            pass

        # ===== 顶栏：仅状态信息 =====
        top = ctk.CTkFrame(self, fg_color=("gray90", "gray17"), corner_radius=0, height=48)
        top.pack(fill="x")
        top.pack_propagate(False)

        self.title_label = ctk.CTkLabel(
            top, text="Mobility", font=("Microsoft YaHei UI", 18, "bold"),
            text_color=("#2563EB", "#60A5FA"))
        self.title_label.pack(side="left", padx=(16, 10))
        self.app_ver_label = ctk.CTkLabel(
            top, text=f"v{APP_VERSION}", font=("Microsoft YaHei UI", 12),
            text_color=("gray40", "gray60"))
        self.app_ver_label.pack(side="left", padx=(4, 10))
        self.status_label = ctk.CTkLabel(top, text="未运行", font=("Microsoft YaHei UI", 14, "bold"), text_color=("#DC2626", "#F87171"))
        self.status_label.pack(side="left", padx=8)
        self.version_label = ctk.CTkLabel(
            top, text="",
            font=("Microsoft YaHei UI", 11), text_color=("gray45", "gray55")
        )
        self.version_label.pack(side="left", padx=(4, 8))
        self.current_label = ctk.CTkLabel(
            top, text="当前节点：无", font=("Microsoft YaHei UI", 12),
            text_color=("gray40", "gray60"), width=260, anchor="w"
        )
        self.current_label.pack(side="left", padx=4)

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=12, pady=8)

        # ===== 订阅区：URL 拉长到「加载」前，右侧两行右对齐 =====
        bar = ctk.CTkFrame(body, fg_color=("gray92", "gray18"), corner_radius=10)
        bar.pack(fill="x", pady=(0, 4))
        bar_inner = ctk.CTkFrame(bar, fg_color="transparent")
        bar_inner.pack(fill="x", padx=8, pady=6)

        # 左侧：两行控件；右侧：2x4 图标（不挤占节点区）
        left_col = ctk.CTkFrame(bar_inner, fg_color="transparent")
        left_col.pack(side="left", fill="x", expand=True)

        _field_fg = ("#F1F5F9", "#1E293B")
        _field_bd = ("#CBD5E1", "#334155")
        _field_font = ("Microsoft YaHei UI", 12)

        # 订阅下拉仅后台维护
        self.sub_select = ctk.CTkComboBox(
            left_col, width=120, height=32, values=["（无订阅）"], state="readonly",
            command=self.on_sub_select
        )
        self.sub_select.set("（无订阅）")

        # 网格：col0=搜索/并发+模式 同宽；col1=URL/主题…13 同宽
        self._top_grid = ctk.CTkFrame(left_col, fg_color="transparent")
        self._top_grid.pack(fill="x", pady=(0, 0))
        self._top_grid.grid_columnconfigure(0, weight=0)
        self._top_grid.grid_columnconfigure(1, weight=0)

        # --- 搜索（row0 col0）---
        self.search_box = ctk.CTkFrame(
            self._top_grid, height=32, corner_radius=6,
            fg_color=_field_fg, border_width=1, border_color=_field_bd,
        )
        self.search_box.grid(row=0, column=0, sticky="ew", padx=(0, 8), pady=(0, 6))
        self.search_box.grid_propagate(False)
        # StringVar 读写稳定；占位符用焦点切换模拟（CTk 绑 StringVar 后 placeholder 失效）
        self._search_placeholder = "🔍 搜索节点"
        try:
            import tkinter as _tk
            self.filter_var = _tk.StringVar(value=self._search_placeholder)
        except Exception:
            self.filter_var = None
        self._search_buf = ""
        self._search_ph_color = ("#94A3B8", "#64748B")
        self._search_tx_color = ("#0F172A", "#E2E8F0")
        self.filter_entry = ctk.CTkEntry(
            self.search_box, height=28, border_width=0,
            fg_color="transparent",
            font=_field_font,
            text_color=self._search_ph_color,
            textvariable=self.filter_var if self.filter_var is not None else None,
        )
        self.filter_entry.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=2)
        self.clear_search_btn = ctk.CTkButton(
            self.search_box, text="×", width=28, height=26, corner_radius=4,
            fg_color=("#E2E8F0", "#475569"), hover_color=("#CBD5E1", "#64748B"),
            text_color=("#0F172A", "#F8FAFC"), font=("Microsoft YaHei UI", 14),
            command=lambda: self.clear_node_filter(),
        )
        self.clear_search_btn.pack(side="right", padx=(2, 4), pady=2)

        def _sync_search_buf(_e=None):
            try:
                v = ""
                if getattr(self, "filter_var", None) is not None:
                    v = self.filter_var.get() or ""
                if not v:
                    try:
                        v = self.filter_entry.get() or ""
                    except Exception:
                        pass
                if not v:
                    try:
                        v = self.filter_entry._entry.get() or ""
                    except Exception:
                        pass
                v = (v or "").strip()
                if v in ("🔍 搜索节点", "搜索节点", "节点搜索"):
                    v = ""
                self._search_buf = v
            except Exception:
                pass

        def _on_search_return(_e=None):
            _sync_search_buf()
            self.apply_node_filter()
            return "break"

        def _on_search_escape(_e=None):
            self.clear_node_filter()
            return "break"

        def _search_focus_in(_e=None):
            try:
                ph = getattr(self, "_search_placeholder", "🔍 搜索节点")
                cur = ""
                if getattr(self, "filter_var", None) is not None:
                    cur = (self.filter_var.get() or "").strip()
                if cur == ph or cur == "":
                    if self.filter_var is not None:
                        self.filter_var.set("")
                    try:
                        self.filter_entry.configure(text_color=self._search_tx_color)
                    except Exception:
                        pass
            except Exception:
                pass

        def _search_focus_out(_e=None):
            try:
                ph = getattr(self, "_search_placeholder", "🔍 搜索节点")
                cur = ""
                if getattr(self, "filter_var", None) is not None:
                    cur = (self.filter_var.get() or "").strip()
                if not cur or cur == ph:
                    if self.filter_var is not None:
                        self.filter_var.set(ph)
                    self._search_buf = ""
                    try:
                        self.filter_entry.configure(text_color=self._search_ph_color)
                    except Exception:
                        pass
            except Exception:
                pass

        try:
            self.filter_entry.bind("<KeyRelease>", _sync_search_buf)
            self.filter_entry.bind("<Return>", _on_search_return)
            self.filter_entry.bind("<KP_Enter>", _on_search_return)
            self.filter_entry.bind("<Escape>", _on_search_escape)
            self.filter_entry.bind("<FocusIn>", _search_focus_in)
            self.filter_entry.bind("<FocusOut>", _search_focus_out)
            if getattr(self.filter_entry, "_entry", None) is not None:
                ent = self.filter_entry._entry
                ent.bind("<KeyRelease>", _sync_search_buf)
                ent.bind("<Return>", _on_search_return)
                ent.bind("<KP_Enter>", _on_search_return)
                ent.bind("<Escape>", _on_search_escape)
                ent.bind("<FocusIn>", _search_focus_in)
                ent.bind("<FocusOut>", _search_focus_out)
        except Exception:
            pass
        try:
            self.filter_entry.bind("<Return>", lambda e: self._search_enter())
            self.filter_entry.bind("<KP_Enter>", lambda e: self._search_enter())
            self.filter_entry.bind("<Escape>", lambda e: self.clear_node_filter())
            # 回车才过滤；按键仅同步关键字
            self.filter_entry.bind("<KeyRelease>", lambda e: self._on_search_key(e))
            if getattr(self.filter_entry, "_entry", None) is not None:
                self.filter_entry._entry.bind("<Return>", lambda e: self._search_enter())
                self.filter_entry._entry.bind("<Escape>", lambda e: self.clear_node_filter())
        except Exception:
            pass

        # --- URL（row0 col1）---
        self.url_box = ctk.CTkFrame(
            self._top_grid, height=32, corner_radius=6,
            fg_color=_field_fg, border_width=1, border_color=_field_bd,
        )
        self.url_box.grid(row=0, column=1, sticky="ew", padx=(0, 0), pady=(0, 6))
        self.url_box.grid_propagate(False)
        self.entry = ctk.CTkEntry(
            self.url_box, height=28, border_width=0,
            fg_color="transparent", placeholder_text="🔗 订阅 URL 或节点链接",
            font=_field_font,
        )
        self.entry.pack(side="left", fill="x", expand=True, padx=(8, 0), pady=2)
        self.clear_url_btn = ctk.CTkButton(
            self.url_box, text="×", width=26, height=26, corner_radius=4,
            fg_color="transparent", hover_color=("#E2E8F0", "#334155"),
            text_color=("#64748B", "#94A3B8"),
            command=self.clear_url_entry,
        )
        self.clear_url_btn.pack(side="right", padx=(0, 4), pady=2)

        # --- 并发+模式（row1 col0）---
        self._row2a = ctk.CTkFrame(self._top_grid, fg_color="transparent")
        self._row2a.grid(row=1, column=0, sticky="w", padx=(0, 8))
        ctk.CTkLabel(self._row2a, text="并发", font=("Microsoft YaHei UI", 12)).pack(side="left", padx=(4, 2))
        self.workers_combo = ctk.CTkComboBox(
            self._row2a, width=72, height=30, values=TEST_WORKERS_OPTIONS, state="readonly"
        )
        self.workers_combo.set(str(TEST_WORKERS_DEFAULT))
        self.workers_combo.pack(side="left", padx=2)
        ctk.CTkLabel(self._row2a, text="模式", font=("Microsoft YaHei UI", 13)).pack(side="left", padx=(10, 2))
        self.mode_combo = ctk.CTkComboBox(
            self._row2a, width=120, height=30, values=PROXY_MODES, state="readonly",
            command=self.on_mode_change, font=("Microsoft YaHei UI", 13),
        )
        self.mode_combo.set(PROXY_MODE_DEFAULT)
        self.mode_combo.pack(side="left", padx=(2, 4))

        # --- 主题…字体13（row1 col1）---
        self._row2b = ctk.CTkFrame(self._top_grid, fg_color="transparent")
        self._row2b.grid(row=1, column=1, sticky="w")
        ctk.CTkLabel(self._row2b, text="主题", font=("Microsoft YaHei UI", 12)).pack(side="left", padx=(0, 2))
        self.theme_combo = ctk.CTkComboBox(
            self._row2b, width=92, height=30, values=THEME_OPTIONS, state="readonly",
            command=self.on_theme_change, font=("Microsoft YaHei UI", 12),
        )
        self.theme_combo.set("跟随系统")
        self.theme_combo.pack(side="left", padx=2)

        ctk.CTkLabel(self._row2b, text="DNS", font=("Microsoft YaHei UI", 12)).pack(side="left", padx=(8, 2))
        self.dns_combo = ctk.CTkComboBox(
            self._row2b, width=92, height=30, values=DNS_OPTIONS, state="readonly",
            command=self.on_dns_change, font=("Microsoft YaHei UI", 12),
        )
        self.dns_combo.set("系统默认")
        self.dns_combo.pack(side="left", padx=2)

        ctk.CTkLabel(self._row2b, text="日志", font=("Microsoft YaHei UI", 12)).pack(side="left", padx=(8, 2))
        self.loglevel_combo = ctk.CTkComboBox(
            self._row2b, width=68, height=30, values=LOG_LEVELS, state="readonly",
            command=self.on_loglevel_change, font=("Microsoft YaHei UI", 12),
        )
        self.loglevel_combo.set("警告")
        self.loglevel_combo.pack(side="left", padx=2)

        ctk.CTkLabel(self._row2b, text="字体", font=("Microsoft YaHei UI", 12)).pack(side="left", padx=(8, 2))
        self.font_combo = ctk.CTkComboBox(
            self._row2b, width=54, height=30, values=FONT_SIZE_OPTIONS, state="readonly",
            command=self.on_font_size_change, font=("Microsoft YaHei UI", 12),
        )
        self.font_combo.set(str(getattr(self, "font_size", 13)))
        self.font_combo.pack(side="left", padx=2)

        try:
            # 仅启动后对齐一次，避免反复刷新拖慢启动
            self.after(200, self._align_search_url_fields)
        except Exception:
            pass

        try:
            self._init_action_icons(20)
        except Exception:
            pass
        self.icon_grid = ctk.CTkFrame(bar_inner, fg_color="transparent")
        self.icon_grid.pack(side="right", padx=(8, 0))
        _ib, _gap = 34, 4
        soft, soft_h = "#5B8FB9", "#4A7FA8"
        def _ico_btn(img, fallback, cmd, stop=False):
            return ctk.CTkButton(
                self.icon_grid,
                text="" if img else fallback,
                image=img,
                width=_ib, height=_ib,
                fg_color=("#DC2626" if stop else soft),
                hover_color=("#B91C1C" if stop else soft_h),
                corner_radius=8,
                command=cmd,
            )
        self.load_btn = _ico_btn(getattr(self, "_ico_load", None), "载", self.load_nodes_thread)
        self.sub_menu_btn = _ico_btn(getattr(self, "_ico_sub_mgr", None), "订", self.open_sub_menu)
        self.node_menu_btn = _ico_btn(getattr(self, "_ico_node_tools", None), "工", self.open_node_menu)
        self.import_menu_btn = _ico_btn(getattr(self, "_ico_import", None), "导", self.open_import_menu)
        self.test_group_btn = _ico_btn(getattr(self, "_ico_test_group", None), "Z", self.test_current_group_thread)
        # 「配置项」菜单按钮
        self.test_all_btn = _ico_btn(getattr(self, "_ico_test_all", None), "配", self.open_config_menu)
        self.start_btn = _ico_btn(getattr(self, "_ico_start", None), ">", lambda: self.start_proxy_thread(from_user=True))
        self.stop_btn = _ico_btn(getattr(self, "_ico_stop", None), "S", self.stop_proxy, stop=True)
        try:
            self.after(300, self._update_run_button_visual)
            self.after(350, self.refresh_status_bar)
        except Exception:
            pass
        self.load_btn.grid(row=0, column=0, padx=_gap, pady=(0, _gap))
        self.sub_menu_btn.grid(row=0, column=1, padx=_gap, pady=(0, _gap))
        self.node_menu_btn.grid(row=0, column=2, padx=_gap, pady=(0, _gap))
        self.import_menu_btn.grid(row=0, column=3, padx=_gap, pady=(0, _gap))
        self.test_group_btn.grid(row=1, column=0, padx=_gap, pady=0)
        self.test_all_btn.grid(row=1, column=1, padx=_gap, pady=0)
        self.start_btn.grid(row=1, column=2, padx=_gap, pady=0)
        self.stop_btn.grid(row=1, column=3, padx=_gap, pady=0)
        try:
            self._bind_hover_tip(self.load_btn, "加载订阅", delay_ms=1000)
            self._bind_hover_tip(self.sub_menu_btn, "订阅管理", delay_ms=1000)
            self._bind_hover_tip(self.node_menu_btn, "节点工具", delay_ms=1000)
            self._bind_hover_tip(self.import_menu_btn, "导入", delay_ms=1000)
            self._bind_hover_tip(self.test_group_btn, "测速所选分组", delay_ms=1000)
            self._bind_hover_tip(self.test_all_btn, "配置项", delay_ms=1000)
            self._bind_hover_tip(self.start_btn, "启动代理", delay_ms=1000)
            self._bind_hover_tip(self.stop_btn, "停止代理", delay_ms=1000)
        except Exception:
            pass

        # 兼容旧引用
        self.add_sub_btn = self.sub_menu_btn
        self.del_sub_btn = self.sub_menu_btn
        self.rename_sub_btn = self.sub_menu_btn
        self.refresh_all_btn = self.sub_menu_btn
        self.clip_btn = self.import_menu_btn
        self.qr_btn = self.import_menu_btn
        self.show_qr_btn = self.import_menu_btn
        self.test_btn = self.node_menu_btn
        self.test_filter_btn = self.node_menu_btn
        self.best_btn = self.node_menu_btn
        self.copy_btn = self.node_menu_btn
        self.ping_btn = self.node_menu_btn
        self.move_up_btn = self.node_menu_btn
        self.move_down_btn = self.node_menu_btn

        # ===== 运行状态条（不再放启动/停止）=====
        stats = ctk.CTkFrame(body, fg_color=("gray90", "gray20"), corner_radius=8, height=48)
        stats.pack(fill="x", pady=(2, 6))
        stats.pack_propagate(False)

        self.live_stats_var = ctk.BooleanVar(value=False)
        self.live_stats_enabled = False
        self.live_stats_sw = ctk.CTkSwitch(
            stats, text="实时统计", variable=self.live_stats_var, width=90,
            command=self.on_live_stats_toggle
        )
        self.live_stats_sw.pack(side="right", padx=10)

        self.stat_up_label = ctk.CTkLabel(stats, text="↑ 0 B/s", font=("Microsoft YaHei UI", 12), text_color="#EA580C")
        self.stat_up_label.pack(side="left", padx=12)
        self.stat_down_label = ctk.CTkLabel(stats, text="↓ 0 B/s", font=("Microsoft YaHei UI", 12), text_color="#2563EB")
        self.stat_down_label.pack(side="left", padx=8)
        self.stat_total_label = ctk.CTkLabel(stats, text="流量 0 B", font=("Microsoft YaHei UI", 12))
        self.stat_total_label.pack(side="left", padx=12)
        self.stat_time_label = ctk.CTkLabel(stats, text="时长 00:00:00", font=("Microsoft YaHei UI", 12))
        self.stat_time_label.pack(side="left", padx=8)
        self.stat_mem_label = ctk.CTkLabel(stats, text="内存 --", font=("Microsoft YaHei UI", 12))
        self.stat_mem_label.pack(side="left", padx=8)

        # ===== 中部：节点列表 + 右侧设置 =====
        mid = ctk.CTkFrame(body, fg_color="transparent")
        mid.pack(fill="both", expand=True, pady=4)

        left = ctk.CTkFrame(mid)
        left.pack(side="left", fill="both", expand=True, padx=(0, 6))

        import tkinter as tk
        from tkinter import ttk
        try:
            style = ttk.Style()
            style.theme_use("clam")
            style.configure("Mobility.Treeview", rowheight=22, font=("Microsoft YaHei UI", 7))
            style.configure("Mobility.Treeview.Heading", font=("Microsoft YaHei UI", 8, "bold"))
            style.map("Mobility.Treeview",
                      background=[("selected", "#2563EB")],
                      foreground=[("selected", "#FFFFFF")])
        except Exception:
            pass
        # 使用 grid 保证表格区域占满上部，避免表头沉底
        left.grid_columnconfigure(0, weight=1)
        left.grid_rowconfigure(1, weight=1)
        self.group_bar = ctk.CTkFrame(left, fg_color=("gray92", "gray22"), corner_radius=6, height=34)
        self.group_bar.grid(row=0, column=0, sticky="ew", padx=6, pady=(4, 0))
        self._group_bar_btns = {}
        self._group_order = []
        self._drag_group = None
        self._selected_group_view = None
        self.filter_entry = None
        self.filter_text = ""
        tree_frame = ctk.CTkFrame(left, fg_color="transparent")
        tree_frame.grid(row=1, column=0, sticky="nsew", padx=6, pady=(4, 8))
        # ttk 放在原生 tk.Frame 中才能正确 expand（CTkFrame 内直接 pack Treeview 易沉底）
        host = tk.Frame(tree_frame)
        host.pack(fill="both", expand=True)
        host.grid_rowconfigure(0, weight=1)
        host.grid_columnconfigure(0, weight=1)
        cols = ("type", "name", "address", "port", "net", "group", "delay", "traffic")
        self.node_tree = ttk.Treeview(
            host, columns=cols, show="headings", selectmode="extended",
            style="Mobility.Treeview", height=22,
        )
        self._tree_sort_col = "delay"
        try:
            self.tree.bind("<Control-a>", self._tree_select_all)
            self.tree.bind("<Control-A>", self._tree_select_all)
            self.tree.bind("<Control-c>", self._tree_copy_nodes)
            self.tree.bind("<Control-C>", self._tree_copy_nodes)
            self.tree.bind("<Control-v>", self._tree_paste_nodes)
            self.tree.bind("<Control-V>", self._tree_paste_nodes)
            self.bind("<Control-v>", self._tree_paste_nodes)
            self.bind("<Control-V>", self._tree_paste_nodes)
        except Exception:
            pass

        self._tree_sort_reverse = False
        heads = [
            ("type", "类型", 90), ("name", "别名", 170), ("address", "地址", 120),
            ("port", "端口", 56), ("net", "传输", 60), ("group", "分组", 110),
            ("delay", "延迟", 60), ("traffic", "流量", 70),
        ]
        for cid, text, w in heads:
            self.node_tree.heading(cid, text=text, anchor="w", command=(lambda c=cid: self._sort_tree_by(c)))
            self.node_tree.column(cid, width=w, minwidth=40, stretch=True)
        ysb = ttk.Scrollbar(host, orient="vertical", command=self.node_tree.yview)
        xsb = ttk.Scrollbar(host, orient="horizontal", command=self.node_tree.xview)
        self.node_tree.configure(yscrollcommand=ysb.set, xscrollcommand=xsb.set)
        self.node_tree.grid(row=0, column=0, sticky="nsew")
        ysb.grid(row=0, column=1, sticky="ns")
        xsb.grid(row=1, column=0, sticky="ew")
        self.node_list = tree_frame
        self._node_tree_iids = {}
        self._tree_group_iids = {}
        self._tree_iid_node = {}
        self.node_tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self.node_tree.bind("<Double-1>", self._on_tree_double)
        self.node_tree.bind("<Return>", self.confirm_pending_node)
        self.node_tree.bind("<Button-3>", self._on_tree_right)
        try:
            self.node_tree.bind("<<TreeviewOpen>>", self._on_tree_open)
            self.node_tree.bind("<<TreeviewClose>>", self._on_tree_close)
        except Exception:
            pass
        try:
            left.pack_propagate(True)
        except Exception:
            pass
        self._node_buttons = []
        self._selected_label = None

        # 兼容旧代码：隐藏 combo
        self.node_combo = None

        try:
            rw = max(210, min(240, int((getattr(self, "_ui_screen", (1200, 800))[0]) * 0.12)))
        except Exception:
            rw = 220
        right_wrap = ctk.CTkFrame(mid, width=rw)
        right_wrap.pack(side="right", fill="y")
        right_wrap.pack_propagate(False)
        right = ctk.CTkScrollableFrame(right_wrap, width=max(150, min(168, rw - 12)))
        right.pack(fill="both", expand=True)
        ctk.CTkLabel(right, text="⚙ 设置", font=("Microsoft YaHei UI", 14, "bold")).pack(anchor="w", padx=8, pady=(6, 6))

        self.tray_check = ctk.CTkSwitch(right, text="关闭到托盘", command=self.on_tray_option)
        self.tray_check.pack(anchor="w", padx=6, pady=3)
        self.autostart_check = ctk.CTkSwitch(right, text="开机自启", command=self.on_autostart_option)
        self.autostart_check.pack(anchor="w", padx=8, pady=6)
        self.autoconnect_check = ctk.CTkSwitch(right, text="启动自动连接", command=self.on_autoconnect_option)
        self.autoconnect_check.pack(anchor="w", padx=8, pady=6)
        self.minimized_check = ctk.CTkSwitch(right, text="启动后最小化", command=self.on_minimized_option)
        self.minimized_check.pack(anchor="w", padx=8, pady=6)
        self.lan_check = ctk.CTkSwitch(right, text="允许局域网", command=self.on_lan_option)
        self.lan_check.pack(anchor="w", padx=8, pady=6)
        self.tun_check = ctk.CTkSwitch(right, text="TUN 模式", command=self.on_tun_toggle)
        self.tun_check.pack(anchor="w", padx=8, pady=6)
        self.health_check = ctk.CTkSwitch(right, text="节点健康巡检", command=self.on_health_check_option)
        self.health_check.pack(anchor="w", padx=8, pady=6)
        if getattr(self, "health_check_enabled", False):
            try:
                self.health_check.select()
            except Exception:
                pass
        self.notify_check = ctk.CTkSwitch(right, text="重要事件通知", command=self.on_notify_option)
        self.notify_check.pack(anchor="w", padx=8, pady=6)
        if getattr(self, "notify_enabled", False):
            try:
                self.notify_check.select()
            except Exception:
                pass
        # TUN/路由 详细设置见下方按钮区，避免重复入口

        # 端口：标签固定宽 + 输入框填满，避免启动时被裁切
        pr1 = ctk.CTkFrame(right, fg_color="transparent")
        pr1.pack(fill="x", padx=8, pady=(10, 2))
        pr1.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(pr1, text="SOCKS", width=56, anchor="w",
                     font=("Microsoft YaHei UI", 12)).grid(row=0, column=0, sticky="w")
        self.socks_entry = ctk.CTkEntry(pr1, height=30, font=("Consolas", 13), placeholder_text="默认 10808")
        self.socks_entry.grid(row=0, column=1, sticky="ew", padx=(6, 0))

        pr2 = ctk.CTkFrame(right, fg_color="transparent")
        pr2.pack(fill="x", padx=8, pady=2)
        pr2.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(pr2, text="HTTP", width=56, anchor="w",
                     font=("Microsoft YaHei UI", 12)).grid(row=0, column=0, sticky="w")
        self.http_entry = ctk.CTkEntry(pr2, height=30, font=("Consolas", 13), placeholder_text="默认 10809")
        self.http_entry.grid(row=0, column=1, sticky="ew", padx=(6, 0))

        self.apply_port_btn = ctk.CTkButton(right, text="应用端口", height=28, command=self.apply_ports)
        self.apply_port_btn.pack(fill="x", padx=8, pady=(6, 4))

        # 主题/DNS/日志/字体已移至顶部并发行；保留自定义 DNS 输入框（默认不显示）
        self.refresh_interval_combo = None
        self.refresh_custom_entry = None
        self.dns_entry = ctk.CTkEntry(self, height=28, placeholder_text="自定义 DNS，如 8.8.8.8,1.1.1.1")
        try:
            _cd = getattr(self, "custom_dns", None) or ""
            if _cd:
                self.dns_entry.insert(0, _cd)
        except Exception:
            pass
        self.core_proto_combos = {}
        self.direct_entry = None
        self.proxy_entry = None

        # 右侧按钮区
        bh = 26
        btn_box = ctk.CTkFrame(right, fg_color="transparent")
        btn_box.pack(fill="x", padx=4, pady=(4, 6))
        btn_box.grid_columnconfigure(0, weight=1, uniform="btn")
        btn_box.grid_columnconfigure(1, weight=1, uniform="btn")

        self.core_type_btn = ctk.CTkButton(btn_box, text="核心设置", height=bh, command=lambda: self._click_action("核心设置", self.open_core_type_dialog))
        self.core_type_btn.grid(row=0, column=0, sticky="ew", pady=3, padx=(0, 3))
        self.hotkey_setting_btn = ctk.CTkButton(btn_box, text="热键设置", height=bh, command=lambda: self._click_action("热键设置", self.open_hotkey_dialog))
        self.hotkey_setting_btn.grid(row=0, column=1, sticky="ew", pady=3, padx=(3, 0))

        self.tun_setting_btn = ctk.CTkButton(btn_box, text="TUN 设置", height=bh, command=lambda: self._click_action("TUN 设置", self.open_tun_settings_dialog))
        self.tun_setting_btn.grid(row=1, column=0, sticky="ew", pady=3, padx=(0, 3))
        self.route_setting_btn = ctk.CTkButton(btn_box, text="路由设置", height=bh, command=lambda: self._click_action("路由设置", self.open_routing_dialog))
        self.route_setting_btn.grid(row=1, column=1, sticky="ew", pady=3, padx=(3, 0))

        self.clear_log_btn = ctk.CTkButton(btn_box, text="清空日志", height=bh, command=lambda: self._click_action("清空日志", self.clear_log))
        self.clear_log_btn.grid(row=2, column=0, sticky="ew", pady=3, padx=(0, 3))
        self.update_btn = ctk.CTkButton(btn_box, text="检查更新", height=bh, command=lambda: self._click_action("检查更新", self.check_update_thread))
        self.update_btn.grid(row=2, column=1, sticky="ew", pady=3, padx=(3, 0))

        self.core_update_btn = ctk.CTkButton(btn_box, text="更新核心", height=bh, command=lambda: self._click_action("更新核心", self.open_core_update_dialog))
        self.core_update_btn.grid(row=3, column=0, sticky="ew", pady=3, padx=(0, 3))
        self.geo_update_btn = ctk.CTkButton(btn_box, text="更新规则", height=bh, command=lambda: self._click_action("更新规则", self.update_geo_thread))
        self.geo_update_btn.grid(row=3, column=1, sticky="ew", pady=3, padx=(3, 0))

        self.admin_btn = ctk.CTkButton(btn_box, text="管理员运行", height=bh, command=lambda: self._click_action("管理员运行", self.restart_as_admin))
        self.admin_btn.grid(row=4, column=0, sticky="ew", pady=3, padx=(0, 3))
        self.about_btn = ctk.CTkButton(btn_box, text="关于", height=bh, command=lambda: self._click_action("关于", self.show_about))
        self.about_btn.grid(row=4, column=1, sticky="ew", pady=3, padx=(3, 0))

        # 备份/恢复已并入「配置项」菜单，设置栏不再重复
        self.open_release_btn = ctk.CTkButton(btn_box, text="打开发布页", height=bh, command=lambda: self._click_action("打开发布页", self.open_releases_page))
        self.open_release_btn.grid(row=5, column=0, columnspan=2, sticky="ew", pady=3)

        # ===== 底部日志（首页） =====
        log_frame = ctk.CTkFrame(body, fg_color="transparent")
        log_frame.pack(fill="both", expand=True, pady=(4, 0))
        log_head = ctk.CTkFrame(log_frame, fg_color="transparent")
        log_head.pack(fill="x")
        ctk.CTkLabel(log_head, text="运行日志", font=("Microsoft YaHei UI", 12, "bold")).pack(side="left")
        # 先 pack 右侧开关，保证与上方「实时统计」右边缘对齐
        self.log_autoscroll_var = ctk.BooleanVar(value=True)
        self.log_autoscroll_sw = ctk.CTkSwitch(
            log_head, text="自动滚动", variable=self.log_autoscroll_var, width=90,
            command=self._on_log_autoscroll
        )
        self.log_autoscroll_sw.pack(side="right", padx=10)
        log_tools = ctk.CTkFrame(log_head, fg_color="transparent")
        log_tools.pack(side="right", padx=(0, 4))
        self.log_filter_entry = ctk.CTkEntry(log_tools, width=140, height=26, placeholder_text="过滤器(支持正则)")
        self.log_filter_entry.pack(side="left", padx=(0, 4))
        self.log_filter_entry.bind("<KeyRelease>", lambda e: self.apply_log_filter())
        ctk.CTkLabel(log_tools, text="高度", font=("Microsoft YaHei UI", 11)).pack(side="left", padx=(4, 2))
        self.log_height_var = ctk.StringVar(value=str(getattr(self, "log_height_px", 120) or 120))
        self.log_height_combo = ctk.CTkComboBox(
            log_tools, values=["80", "90", "120", "160", "200", "260", "320", "400"],
            width=70, height=26, variable=self.log_height_var, command=self.on_log_height_change,
        )
        self.log_height_combo.pack(side="left", padx=(0, 6))
        self.btn_log_copy = ctk.CTkButton(log_tools, text="📋", width=36, height=26, command=self.copy_log, text_color="#111111")
        self.btn_log_copy.pack(side="left", padx=2)
        self.btn_log_clear = ctk.CTkButton(log_tools, text="🗑", width=36, height=26, command=self.clear_log, text_color="#111111")
        self.btn_log_clear.pack(side="left", padx=2)
        try:
            self._attach_tooltip(self.btn_log_copy, "复制日志")
            self._attach_tooltip(self.btn_log_clear, "清空日志")
        except Exception:
            pass
        try:
            _lh = int(self.log_height_var.get() or 120)
        except Exception:
            _lh = 120
        self.log_box = ctk.CTkTextbox(log_frame, height=max(100, min(800, _lh)), font=("Consolas", 11))
        self.log_box.pack(fill="both", expand=True, pady=4)
        self._log_lines = []
        self._log_autoscroll = True
        try:
            self._setup_log_tags()
        except Exception:
            pass
        # 稳定布局：勿重新 parent mid（否则右侧功能键会消失）
        try:
            mid.pack_forget()
            log_frame.pack_forget()
            stats.pack_forget()
            bar.pack_forget()
            bar.pack(fill="x", pady=(0, 4))
            stats.pack(fill="x", pady=(2, 6))
            log_frame.pack(side="bottom", fill="both", expand=True, pady=(6, 0))
            mid.pack(fill="both", expand=True, pady=4)
        except Exception:
            pass


        try:
            self.status_bar = ctk.CTkFrame(self, fg_color=("#E5E7EB", "#374151"), height=30, corner_radius=0)
            left_s = ctk.CTkFrame(self.status_bar, fg_color="transparent")
            left_s.pack(side="left", padx=10, pady=3)
            self.status_inbound_label = ctk.CTkLabel(
                left_s, text="本地: socks:-- / http:--", font=("Microsoft YaHei UI", 11)
            )
            self.status_inbound_label.pack(side="left", padx=(0, 14))
            self.status_sysproxy_label = ctk.CTkLabel(
                left_s, text="系统代理: --", font=("Microsoft YaHei UI", 11)
            )
            self.status_sysproxy_label.pack(side="left", padx=(0, 14))
            self.status_count_label = ctk.CTkLabel(
                left_s, text="节点数: 0", font=("Microsoft YaHei UI", 11)
            )
            self.status_count_label.pack(side="left", padx=(0, 12))
            self.status_node_label = ctk.CTkLabel(
                left_s, text="节点: 无", font=("Microsoft YaHei UI", 11), anchor="w"
            )
            self.status_node_label.pack(side="left")
            self.status_chain_label = ctk.CTkLabel(
                left_s,
                text="",
                font=("Microsoft YaHei UI", 11, "bold"),
                text_color=("#7C3AED", "#C4B5FD"),
                anchor="w",
            )
            self.status_chain_label.pack(side="left", padx=(10, 0))
            # 兼容旧代码引用（不再显示）
            self.status_route_label = None
            self.status_speed_label = None
            try:
                body.pack_forget()
            except Exception:
                pass
            self.status_bar.pack(side="bottom", fill="x")
            try:
                body.pack(fill="both", expand=True, padx=12, pady=8)
            except Exception:
                pass
        except Exception as e:
            try:
                self.log("状态栏创建失败：%s" % e)
            except Exception:
                pass

        self.log("Mobility 已启动")
        self._ui_ready = True
        try:
            # 不再定时/反复改窗口尺寸
            self.after(500, self.refresh_status_bar)
            self.after(3000, self._status_bar_tick)
        except Exception:
            pass
        try:
            # 强制刷新右侧栏，减轻首次绘制发虚
            self.update_idletasks()
            if hasattr(self, "socks_entry"):
                self.socks_entry.update()
                self.http_entry.update()
        except Exception:
            pass


    def _on_tree_open(self, event=None):
        try:
            iid = self.node_tree.focus()
            if iid and str(iid).startswith("g:"):
                g = str(iid)[2:]
                collapsed = getattr(self, "_collapsed_groups", None)
                if isinstance(collapsed, set) and g in collapsed:
                    collapsed.discard(g)
        except Exception:
            pass

    def _on_tree_close(self, event=None):
        try:
            iid = self.node_tree.focus()
            if iid and str(iid).startswith("g:"):
                g = str(iid)[2:]
                collapsed = getattr(self, "_collapsed_groups", None)
                if not isinstance(collapsed, set):
                    collapsed = set()
                    self._collapsed_groups = collapsed
                collapsed.add(g)
        except Exception:
            pass

    def _on_tree_select(self, event=None):
        try:
            tree = getattr(self, "node_tree", None)
            if not tree:
                return
            sel = tree.selection()
            if not sel:
                return
            iid = sel[0]
            if str(iid).startswith("g:"):
                return
            meta = getattr(self, "_tree_iid_node", {}) or {}
            node = meta.get(iid)
            if isinstance(node, dict):
                self._pending_node = node
                try:
                    self._pending_key = node_key(node)
                except Exception:
                    pass
                try:
                    lat = node.get("latency")
                    lat_s = f"{lat}ms" if isinstance(lat, int) and lat >= 0 else ""
                    if hasattr(self, "current_label") and self.current_label:
                        self.current_label.configure(text=self._short_node_text(node, lat_s))
                except Exception:
                    pass
        except Exception:
            pass

    def _on_tree_double(self, event=None):
        try:
            self.confirm_pending_node()
        except Exception:
            pass
        return "break"

    def _on_tree_right(self, event=None):
        try:
            tree = self.node_tree
            row = tree.identify_row(event.y)
            if not row or str(row).startswith("g:"):
                return
            tree.selection_set(row)
            meta = getattr(self, "_tree_iid_node", {}) or {}
            node = meta.get(row)
            if isinstance(node, dict):
                self._pending_node = node
                self._node_context_menu(event, node)
        except Exception:
            pass

    def clear_node_list_ui(self):
        self._node_buttons = []
        self._node_row_meta = []
        self._group_header_meta = []
        self._node_tree_iids = {}
        # 只清空行，绝不销毁 Treeview 本体（否则表头/选择全丢）
        try:
            tree = getattr(self, "node_tree", None)
            if tree is not None:
                tree.delete(*tree.get_children())
        except Exception:
            pass

    def _update_node_latency_labels(self):
        """测速后只更新按钮文字，不销毁重建列表。"""
        try:
            meta = getattr(self, "_node_row_meta", None) or []
            for item in meta:
                n = item.get("node")
                btn = item.get("btn")
                if not n or not btn:
                    continue
                try:
                    lb = node_label(n)
                except Exception:
                    lb = n.get("name") or "节点"
                n["_label"] = lb
                try:
                    btn.configure(text=lb)
                except Exception:
                    pass
            try:
                self._paint_node_buttons()
            except Exception:
                pass
        except Exception:
            try:
                self.refresh_node_list(keep_selection=True, resort=True)
            except Exception:
                pass

    def _paint_node_buttons(self):
        """Treeview 高亮当前/预选节点。"""
        tree = getattr(self, "node_tree", None)
        if not tree:
            return
        node = None
        pn = getattr(self, "_pending_node", None)
        cn = getattr(self, "current_node", None)
        if isinstance(pn, dict):
            node = pn
        elif isinstance(cn, dict):
            node = cn
        iid = None
        if isinstance(node, dict):
            try:
                iid = (getattr(self, "_node_tree_iids", {}) or {}).get(node_key(node))
            except Exception:
                iid = None
            if not iid:
                # 回退扫描
                try:
                    for k, n in (getattr(self, "_tree_iid_node", {}) or {}).items():
                        try:
                            if node_key(n) == node_key(node):
                                iid = k
                                break
                        except Exception:
                            continue
                except Exception:
                    pass
        try:
            if iid and tree.exists(iid):
                tree.selection_set(iid)
                tree.focus(iid)
                tree.see(iid)
        except Exception:
            pass



    def get_tree_selected_nodes(self):
        """节点栏多选：返回当前选中的节点列表。"""
        nodes = []
        tree = getattr(self, "node_tree", None)
        if tree is None:
            return nodes
        try:
            sel = tree.selection()
        except Exception:
            sel = ()
        m = getattr(self, "_tree_iid_node", {}) or {}
        for iid in sel:
            n = m.get(iid)
            if isinstance(n, dict):
                nodes.append(n)
        return nodes

    def delete_nodes(self, nodes_to_del):
        """删除选中节点（右键菜单或键盘 Delete）。"""
        if not nodes_to_del:
            return
        keys = set()
        for n in nodes_to_del:
            if not isinstance(n, dict):
                continue
            try:
                keys.add(node_key(n))
            except Exception:
                keys.add("%s|%s|%s" % (n.get("name") or "", n.get("address") or "", n.get("port") or ""))
        if not keys:
            return
        old_n = list(self.nodes or [])
        new_nodes = []
        for n in old_n:
            if not isinstance(n, dict):
                continue
            try:
                k = node_key(n)
            except Exception:
                k = "%s|%s|%s" % (n.get("name") or "", n.get("address") or "", n.get("port") or "")
            if k in keys:
                continue
            new_nodes.append(n)
        removed = len(old_n) - len(new_nodes)
        if removed <= 0:
            try:
                self.log("操作：未删除任何节点")
            except Exception:
                pass
            return
        self.nodes = new_nodes
        try:
            self.favorite_keys = [x for x in (getattr(self, "favorite_keys", []) or []) if x not in keys]
        except Exception:
            pass
        try:
            cn = getattr(self, "current_node", None)
            if isinstance(cn, dict):
                try:
                    ck = node_key(cn)
                except Exception:
                    ck = ""
                if ck in keys:
                    self.current_node = new_nodes[0] if new_nodes else None
                    self._pending_node = self.current_node
        except Exception:
            pass
        try:
            self.save_settings()
        except Exception:
            pass
        try:
            if hasattr(self, "save_nodes"):
                self.save_nodes()
            elif hasattr(self, "_save_subscribe_file"):
                self._save_subscribe_file()
        except Exception:
            pass
        try:
            self.refresh_node_list(keep_selection=False, resort=True)
        except Exception:
            pass
        try:
            self.log("操作：已删除 %d 个节点" % removed)
        except Exception:
            pass

    def _on_delete_key(self, event=None):
        """键盘 Delete：删除节点栏多选/当前节点（输入框内不触发）。"""
        try:
            focus = self.focus_get()
            if focus is not None:
                cls = focus.__class__.__name__.lower()
                if "entry" in cls or "textbox" in cls or "text" in cls or "combo" in cls:
                    return None
        except Exception:
            pass
        nodes = []
        try:
            nodes = self.get_tree_selected_nodes()
        except Exception:
            nodes = []
        if not nodes:
            n = getattr(self, "_pending_node", None) or getattr(self, "current_node", None)
            if isinstance(n, dict):
                nodes = [n]
        if not nodes:
            return "break"
        try:
            self.delete_nodes(nodes)
        except Exception as e:
            try:
                self.log("操作：删除失败：%s" % e)
            except Exception:
                pass
        return "break"

    def _node_context_menu(self, event, node):
        if not isinstance(node, dict):
            return
        try:
            import tkinter as tk
            menu = tk.Menu(self, tearoff=0)
            try:
                k = node_key(node)
            except Exception:
                k = "%s|%s" % (node.get("name") or "", node.get("address") or "")
            is_fav = k in set(getattr(self, "favorite_keys", []) or [])

            def _toggle():
                fk = list(getattr(self, "favorite_keys", []) or [])
                if k in fk:
                    self.favorite_keys = [x for x in fk if x != k]
                else:
                    self.favorite_keys = ([k] + [x for x in fk if x != k])[:200]
                try:
                    self.save_settings()
                    self.refresh_node_list(keep_selection=True, resort=True)
                except Exception:
                    pass

            menu.add_command(label=("取消收藏" if is_fav else "收藏"), command=_toggle)
            menu.add_command(label="编辑节点", command=lambda: self.show_node_info_dialog(node))
            menu.add_separator()
            def _do_del():
                sel = []
                try:
                    sel = self.get_tree_selected_nodes()
                except Exception:
                    sel = []
                if not sel:
                    sel = [node]
                self.delete_nodes(sel)
            menu.add_command(label="删除节点", command=_do_del)
            # 合并到其它分组
            try:
                cur_g = (node.get("_group") or node.get("group") or "").strip()
                targets = self.list_merge_target_groups(exclude=cur_g)
                if targets:
                    sub = tk.Menu(menu, tearoff=0)
                    for tg in targets[:30]:
                        sub.add_command(
                            label=tg,
                            command=lambda g=tg, nd=node: self.merge_nodes_to_group([nd], g),
                        )
                    menu.add_cascade(label="合并节点到…", menu=sub)
            except Exception:
                pass
            try:
                menu.tk_popup(event.x_root, event.y_root)
            finally:
                try:
                    menu.grab_release()
                except Exception:
                    pass
        except Exception:
            try:
                self.show_node_info_dialog(node)
            except Exception:
                pass


    def _group_context_menu(self, event, group_name: str):
        """分组标题右键：整组合并到其它组。"""
        g = (group_name or "").strip()
        if not g or g.startswith("收藏"):
            return
        try:
            import tkinter as tk
            menu = tk.Menu(self, tearoff=0)
            nodes = [
                n for n in (self.nodes or [])
                if isinstance(n, dict) and (n.get("_group") or n.get("group") or "").strip() == g
            ]
            targets = self.list_merge_target_groups(exclude=g)
            if not targets:
                menu.add_command(label="（无其它分组可合并）", state="disabled")
            else:
                sub = tk.Menu(menu, tearoff=0)
                for tg in targets[:30]:
                    sub.add_command(
                        label=tg,
                        command=lambda dst=tg, ns=list(nodes): self.merge_nodes_to_group(ns, dst),
                    )
                menu.add_cascade(label="合并本组到…", menu=sub)
            try:
                menu.tk_popup(event.x_root, event.y_root)
            finally:
                try:
                    menu.grab_release()
                except Exception:
                    pass
        except Exception:
            pass

    def show_node_info_dialog(self, node):
        """编辑节点：布局与字段 常用项。"""
        if not isinstance(node, dict):
            return
        try:
            live = self.resolve_live_node(node) if hasattr(self, "resolve_live_node") else None
            if live is not None:
                node = live
        except Exception:
            pass

        win = ctk.CTkToplevel(self)
        win.title("编辑节点")
        win.geometry("560x640")
        try:
            win.transient(self)
            win.grab_set()
        except Exception:
            pass
        self._dialog_set_icon(win)

        form = ctk.CTkScrollableFrame(win)
        form.pack(fill="both", expand=True, padx=8, pady=6)
        fields = {}

        def section(title):
            fr = ctk.CTkFrame(form, fg_color=("gray90", "gray25"))
            fr.pack(fill="x", pady=(10, 4))
            ctk.CTkLabel(fr, text=title, font=ctk.CTkFont(weight="bold")).pack(anchor="w", padx=8, pady=4)

        def add_entry(label, key, value="", width=360):
            row = ctk.CTkFrame(form, fg_color="transparent")
            row.pack(fill="x", pady=2)
            ctk.CTkLabel(row, text=label, width=130, anchor="w").pack(side="left")
            ent = ctk.CTkEntry(row)
            ent.pack(side="left", fill="x", expand=True, padx=(4, 0))
            if value is None:
                value = ""
            ent.insert(0, str(value))
            fields[key] = ent
            return ent

        def add_combo(label, key, values, current=""):
            row = ctk.CTkFrame(form, fg_color="transparent")
            row.pack(fill="x", pady=2)
            ctk.CTkLabel(row, text=label, width=130, anchor="w").pack(side="left")
            cb = ctk.CTkComboBox(row, values=values, width=240)
            try:
                cur = str(current or "")
                if cur in values:
                    cb.set(cur)
                elif values:
                    cb.set(values[0])
            except Exception:
                pass
            cb.pack(side="left", padx=(4, 0))
            fields[key] = cb
            return cb

        proto = (node.get("protocol") or "vless").lower()
        if proto == "ss":
            proto = "shadowsocks"

        section("配置项")
        add_entry("别名 (remarks)", "name", node.get("name") or node.get("_label") or "")
        add_entry("地址 (address)", "address", node.get("address") or "")
        add_entry("端口 (port)", "port", node.get("port") or "")
        add_combo("协议", "protocol",
                  ["vless", "vmess", "trojan", "shadowsocks", "socks", "hysteria2", "tuic", "wireguard", "anytls", "masque"],
                  proto)

        is_wg = proto in ("wireguard", "wg")
        if is_wg:
            add_entry("PrivateKey", "private_key",
                      node.get("private_key") or node.get("private-key") or "")
            add_entry("PublicKey", "public_key",
                      node.get("public_key") or node.get("public-key") or "")
            add_entry("PreSharedKey", "preshared_key",
                      node.get("preshared_key") or node.get("preshared-key") or "")
            reserved = node.get("reserved") or ""
            if isinstance(reserved, list):
                reserved = ",".join(str(x) for x in reserved)
            add_entry("Reserved", "reserved", reserved if reserved != "" else "0,0,0")
            ip4 = str(node.get("ip") or "").strip()
            ip6 = str(node.get("ipv6") or "").strip()
            addr_disp = ip4
            if ip6:
                addr_disp = (ip4 + "," + ip6) if ip4 else ip6
            add_entry("Address (IPv4,IPv6)", "wg_address", addr_disp)
            add_entry("MTU", "mtu", node.get("mtu") or "1280")
            dns_v = node.get("dns") or ""
            if isinstance(dns_v, list):
                dns_v = ",".join(str(x) for x in dns_v)
            add_entry("DNS", "dns", dns_v)
            add_entry("AllowedIPs", "allowed_ips",
                      node.get("allowed_ips") or node.get("allowed-ips") or "0.0.0.0/0,::/0")
        else:
            row_u = ctk.CTkFrame(form, fg_color="transparent")
            row_u.pack(fill="x", pady=2)
            ctk.CTkLabel(row_u, text="用户 ID (id)", width=130, anchor="w").pack(side="left")
            ent_uuid = ctk.CTkEntry(row_u)
            ent_uuid.pack(side="left", fill="x", expand=True, padx=(4, 4))
            ent_uuid.insert(0, str(node.get("uuid") or node.get("id") or node.get("password") or ""))
            fields["uuid"] = ent_uuid

            def _gen_uuid():
                try:
                    ent_uuid.delete(0, "end")
                    ent_uuid.insert(0, str(uuid.uuid4()))
                except Exception:
                    pass

            ctk.CTkButton(row_u, text="生成", width=64, command=_gen_uuid).pack(side="left")

        if (not is_wg) and proto == "vless":
            add_entry("流控 (flow)", "flow", node.get("flow") or "")
            add_entry("加密方式", "encryption", node.get("encryption") or "none")
        if proto == "vmess":
            add_entry("加密方式", "security_vmess", node.get("security") or "auto")
            add_entry("alterId", "alterId", node.get("alterId") or 0)
        if proto == "trojan":
            add_entry("密码 (password)", "password", node.get("password") or "")
        if proto in ("shadowsocks", "ss"):
            add_entry("方法 (method)", "method", node.get("method") or "aes-256-gcm")
            add_entry("密码", "password", node.get("password") or "")
        if proto in ("socks", "socks5"):
            add_entry("用户名", "username", node.get("username") or node.get("user") or "")
            add_entry("密码", "password", node.get("password") or "")

        if not is_wg:
            section("底层传输方式 (transport)")
            net = (node.get("network") or node.get("type") or "tcp").lower()
            if net in ("websocket",):
                net = "ws"
            add_combo("传输协议 (network)", "network",
                      ["tcp", "ws", "grpc", "h2", "httpupgrade", "xhttp", "quic", "kcp"],
                      net)
            add_entry("Host", "host", node.get("host") or "")
            add_entry("路径 (path)", "path", node.get("path") or "")
            add_entry("gRPC serviceName", "serviceName",
                      node.get("serviceName") or "")
            add_combo("gRPC 模式", "grpc_mode", ["gun", "multi"], node.get("grpc_mode") or "gun")

            section("传输层安全 (TLS)")
            sec = (node.get("security") or node.get("tls") or "none")
            if str(sec).lower() in ("true", "1"):
                sec = "tls"
            add_combo("安全 (security)", "security", ["none", "tls", "reality"], str(sec).lower() or "none")
            add_entry("SNI", "sni", node.get("sni") or "")
            add_combo("Fingerprint", "fp",
                      ["", "chrome", "firefox", "safari", "edge", "ios", "android", "qq", "random", "randomized"],
                      node.get("fp") or "")
            add_entry("ALPN", "alpn", node.get("alpn") or "")
            add_entry("Reality pbk", "pbk", node.get("pbk") or "")
            add_entry("Reality sid", "sid", node.get("sid") or "")
            add_entry("SpiderX", "spx", node.get("spx") or "")

        tip = ctk.CTkLabel(win, text="保存后写入当前节点；若正在使用该节点将热切换应用", text_color="gray")
        tip.pack(fill="x", padx=12)

        def _val(key):
            w = fields.get(key)
            if w is None:
                return ""
            try:
                return (w.get() or "").strip()
            except Exception:
                return ""

        def _save():
            try:
                name = _val("name")
                if name:
                    node["name"] = name
                    node["_label"] = name
                node["address"] = _val("address")
                try:
                    node["port"] = int(_val("port") or 0)
                except Exception:
                    node["port"] = _val("port")
                node["protocol"] = (_val("protocol") or proto).lower()
                if node["protocol"] in ("wireguard", "wg") or is_wg:
                    node["private_key"] = _val("private_key")
                    node["public_key"] = _val("public_key")
                    node["preshared_key"] = _val("preshared_key")
                    node["reserved"] = _val("reserved")
                    node["mtu"] = _val("mtu") or "1280"
                    node["dns"] = _val("dns")
                    node["allowed_ips"] = _val("allowed_ips")
                    # Address 拆分 IPv4/IPv6
                    addr_all = _val("wg_address")
                    v4, v6 = "", ""
                    for part in re.split(r"[\s,;]+", addr_all or ""):
                        part = part.strip()
                        if not part:
                            continue
                        base = part.split("/")[0].strip().strip("[]")
                        if ":" in base and not v6:
                            v6 = part if "/" in part else (base + "/128")
                        elif base.count(".") == 3 and not v4:
                            v4 = part if "/" in part else (base + "/32")
                    if v4:
                        node["ip"] = v4
                    if v6:
                        node["ipv6"] = v6
                uid = _val("uuid")
                if uid:
                    node["uuid"] = uid
                    node["id"] = uid
                    if node["protocol"] == "trojan" and not _val("password"):
                        node["password"] = uid
                for k in ("flow", "encryption", "password", "method", "username",
                          "host", "path", "serviceName", "sni", "fp", "alpn", "pbk", "sid", "spx"):
                    if k in fields:
                        node[k] = _val(k)
                if "security" in fields:
                    node["security"] = _val("security")
                    if node["security"] == "tls":
                        node["tls"] = "tls"
                if "security_vmess" in fields:
                    node["security"] = _val("security_vmess")
                if "network" in fields:
                    node["network"] = _val("network")
                if "alterId" in fields:
                    try:
                        node["alterId"] = int(_val("alterId") or 0)
                    except Exception:
                        node["alterId"] = 0
                if "grpc_mode" in fields:
                    node["grpc_mode"] = _val("grpc_mode")
                try:
                    self.save_settings()
                except Exception:
                    pass
                try:
                    self.refresh_node_list(keep_selection=True, resort=False)
                except Exception:
                    pass
                self.log("操作：已保存节点 %s" % (node.get("name") or ""))
                if getattr(self, "is_running", False):
                    try:
                        cur = getattr(self, "current_node", None)
                        if cur is node or (cur and node_key(cur) == node_key(node)):
                            self.switch_to_node(node, reason="编辑节点", keep_proxy=True)
                    except Exception:
                        pass
                win.destroy()
            except Exception as e:
                try:
                    self.log("保存节点失败：%s" % e)
                except Exception:
                    pass

        bf = ctk.CTkFrame(win, fg_color="transparent")
        bf.pack(fill="x", pady=8, padx=12)
        ctk.CTkButton(bf, text="确定", width=100, command=_save).pack(side="right", padx=6)
        ctk.CTkButton(bf, text="取消", width=100, command=win.destroy).pack(side="right", padx=6)


    def on_node_button_click(self, node, btn):
        """左键预选节点：只改高亮，不整表刷新（避免卡顿）。"""
        if not isinstance(node, dict):
            return
        self._pending_node = node
        self._pending_label = node.get("_label") or node.get("name")
        self._pending_key = node_key(node)
        # 若在收藏列表中，橙色活动组切到「收藏：」
        try:
            k = node_key(node)
            if k in set(getattr(self, "favorite_keys", []) or []):
                g = "收藏："
            else:
                g = (node.get("_group") or node.get("group") or "").strip()
        except Exception:
            g = (node.get("_group") or node.get("group") or "").strip()
        if g:
            self._active_test_group = g
            try:
                # 展开收藏组、收起其它（可选，仅切换高亮）
                if g == "收藏：":
                    coll = getattr(self, "_collapsed_groups", None)
                    if isinstance(coll, set):
                        coll.discard("收藏：")
                self._paint_group_headers()
            except Exception:
                pass
        self._paint_node_buttons()

    def confirm_pending_node(self, event=None):
        """回车确认预选节点为当前唯一使用节点。"""
        node = getattr(self, "_pending_node", None)
        if not node:
            return "break"
        try:
            focus = self.focus_get()
            if focus is not None:
                cls = focus.__class__.__name__.lower()
                if "entry" in cls or "textbox" in cls or "text" in cls:
                    return None
        except Exception:
            pass
        try:
            _k = node_key(node)
            if _k in set(getattr(self, "favorite_keys", []) or []):
                self._active_test_group = "收藏："
                coll = getattr(self, "_collapsed_groups", None)
                if isinstance(coll, set):
                    coll.discard("收藏：")
            else:
                g = (node.get("_group") or node.get("group") or "").strip()
                if g:
                    self._active_test_group = g
        except Exception:
            pass
        # 确认后仅此一个为当前代理节点；同步测速分组到该节点所在组
        live = self.resolve_live_node(node) if hasattr(self, "resolve_live_node") else node
        if live:
            node = live
        self.current_node = node
        # 链式开启时：节点栏选择 = 落地出口（强制同一）
        try:
            ch = dict(getattr(self, "chain_proxy", {}) or {})
            if ch.get("enabled"):
                self._apply_node_as_chain_exit(node, restart_if_running=False)
        except Exception:
            pass
        try:
            import time as _t
            self._manual_select_ts = _t.time()
            self._manual_node_lock = True  # 手动选择后禁止自动切换
            self._failover_tried = set()
        except Exception:
            pass
        try:
            _k = node_key(node)
            self.recent_keys = ([_k] + [x for x in (getattr(self, "recent_keys", []) or []) if x != _k])[:20]
        except Exception:
            pass
        self._selected_label = node.get("_label") or node.get("name")
        self._pending_node = node
        self._pending_label = self._selected_label
        self._pending_key = node_key(node)
        g = (node.get("_group") or node.get("group") or "").strip()
        if g:
            self._active_test_group = g
        self._paint_node_buttons()
        try:
            self._paint_group_headers()
        except Exception:
            pass
        try:
            self.current_label.configure(text=self._short_node_text(node))
            try:
                self.refresh_status_bar()
            except Exception:
                pass
        except Exception:
            pass
        try:
            ch = dict(getattr(self, "chain_proxy", {}) or {})
            if ch.get("enabled"):
                self.log("已确认使用节点：%s（链式出口）%s" % (node.get("name"), (" 分组：%s" % g) if g else ""))
            else:
                self.log("已确认使用节点：%s%s" % (node.get("name"), ("（分组：%s）" % g) if g else ""))
        except Exception:
            pass
        if g:
            try:
                before = set(getattr(self, "_collapsed_groups", set()) or set())
                self._focus_group_only(g)
                try:
                    self.after(0, lambda n=best: self._focus_node_ui(n))
                except Exception:
                    pass
            except Exception:
                pass
        try:
            self.save_settings()
        except Exception:
            pass
        # 运行中换节点：按新节点协议自动匹配核心并热重启
        if getattr(self, "is_running", False):
            try:
                self.log("检测到代理运行中，正在按新节点自动切换核心并重启…")
            except Exception:
                pass
            Thread(target=self._restart_proxy_quick, daemon=True).start()
        return "break"

    def is_admin(self) -> bool:
        try:
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False

    def refresh_version_label(self, core_name: str = None):
        """顶部显示：软件版本 + 当前核心名称与版本。"""
        try:
            if not core_name:
                node = None
                try:
                    node = self.get_selected_node()
                except Exception:
                    node = getattr(self, "current_node", None)
                if node:
                    core_name = self.resolve_core_for_node(node)
                else:
                    core_name = getattr(self, "proxy_core", None) or "Xray"
            core_name = str(core_name).strip() or "Xray"
            low = core_name.lower()
            if low.startswith("sing"):
                path = self.core_dir / "sing-box.exe"
                for c in [path, get_base_dir() / "core" / "sing-box.exe", get_base_dir() / "sing-box.exe"]:
                    if c.exists():
                        path = c
                        break
                ver = get_core_binary_version(path, "sing-box")
                label = f"sing-box {ver}"
            elif low.startswith("mihomo") or low == "clash":
                path = self.core_dir / "mihomo.exe"
                for c in [path, get_base_dir() / "core" / "mihomo.exe", get_base_dir() / "mihomo.exe"]:
                    if c.exists():
                        path = c
                        break
                ver = get_core_binary_version(path, "mihomo")
                label = f"Mihomo {ver}"
            else:
                path = getattr(self, "xray_path", None) or find_xray()
                ver = get_xray_version(path)
                self._xray_ver = ver
                label = f"Xray {ver}"
            if hasattr(self, "version_label"):
                self.version_label.configure(text=label)
        except Exception:
            try:
                if hasattr(self, "version_label"):
                    self.version_label.configure(text="")
            except Exception:
                pass

    def open_core_type_dialog(self):
        """二级窗口：按协议映射核心（类似 v2rayN）。"""
        win = ctk.CTkToplevel(self)
        win.title("核心类型设置")
        win.geometry("460x620")
        win.transient(self)
        try:
            win.grab_set()
        except Exception:
            pass

        ctk.CTkLabel(win, text="核心设置", font=("Microsoft YaHei UI", 16, "bold")).pack(
            anchor="w", padx=20, pady=(16, 8)
        )
        ctk.CTkLabel(
            win,
            text="为每种协议指定核心。选「自动」才由软件推荐；\n选 Xray / sing-box / Mihomo / Hysteria 则严格按你的选择启动。",
            font=("Microsoft YaHei UI", 11),
            text_color=("gray40", "gray60"),
        ).pack(anchor="w", padx=20, pady=(0, 10))

        proto_labels = {
            "vmess": "VMess",
            "vless": "VLESS",
            "trojan": "Trojan",
            "shadowsocks": "Shadowsocks",
            "socks": "Socks",
            "http": "HTTP",
            "hysteria2": "Hysteria2",
            "tuic": "TUIC",
            "masque": "MASQUE",
            "anytls": "AnyTLS",
            "wireguard": "WireGuard",
        }
        combos = {}
        if not getattr(self, "core_map", None):
            self.core_map = dict(DEFAULT_CORE_MAP)

        form_scroll = ctk.CTkScrollableFrame(win, fg_color="transparent")
        form_scroll.pack(fill="both", expand=True, padx=16, pady=(0, 6))
        form = form_scroll

        for proto in CORE_PROTOCOLS:
            row = ctk.CTkFrame(form, fg_color="transparent")
            row.pack(fill="x", pady=4)
            ctk.CTkLabel(
                row, text=proto_labels.get(proto, proto), width=110, anchor="w",
                font=("Microsoft YaHei UI", 12),
            ).pack(side="left")
            cb = ctk.CTkComboBox(
                row, width=160, height=30, values=CORE_OPTIONS, state="readonly",
                font=("Microsoft YaHei UI", 12),
            )
            cb.set(self.core_map.get(proto, "Xray"))
            cb.pack(side="right")
            combos[proto] = cb

        self.core_proto_combos = combos

        btn_row = ctk.CTkFrame(win, fg_color="transparent")
        btn_row.pack(side="bottom", fill="x", padx=20, pady=16)

        def do_reset():
            for proto, cb in combos.items():
                cb.set("自动")

        def do_ok():
            if not getattr(self, "core_map", None):
                self.core_map = dict(DEFAULT_CORE_MAP)
            for proto, cb in combos.items():
                val = (cb.get() or "自动").strip()
                self.core_map[proto] = val if val in CORE_OPTIONS else "自动"
            self.save_settings()
            try:
                self.refresh_version_label()
            except Exception:
                pass
            self.log("核心类型映射已保存")
            try:
                win.grab_release()
            except Exception:
                pass
            win.destroy()

        def do_cancel():
            try:
                win.grab_release()
            except Exception:
                pass
            win.destroy()

        ctk.CTkButton(btn_row, text="重置", width=90, command=do_reset).pack(side="left")
        ctk.CTkButton(btn_row, text="取消", width=90, command=do_cancel).pack(side="right", padx=(8, 0))
        ctk.CTkButton(btn_row, text="确定", width=90, fg_color="#2563EB", command=do_ok).pack(side="right")

    def on_core_map_change(self, proto: str, value=None):
        if not getattr(self, "core_map", None):
            self.core_map = dict(DEFAULT_CORE_MAP)
        self.core_map[proto] = (value or "自动").strip()
        self.save_settings()
        self.log(f"协议 {proto} → 核心 {self.core_map[proto]}")
        try:
            self.refresh_version_label()
        except Exception:
            pass

    def resolve_core_for_node(self, node: dict) -> str:
        """按用户在「核心设置」中的映射选择核心。
        - 指定 Xray / sing-box / Mihomo：严格使用，不再改判
        - 选择「自动」：再按协议做推荐
        - TUN 时：按协议自动选核（Mihomo 用自带 TUN；Xray/sing-box 用 sing-box TUN）
        - Xray 26+：REALITY 仅支持 RAW/XHTTP/gRPC，WS+REALITY 自动走 sing-box
        """
        proto = (node.get("protocol") or "").lower()
        if proto == "ss":
            proto = "shadowsocks"
        cmap = getattr(self, "core_map", None) or DEFAULT_CORE_MAP
        chosen = str(cmap.get(proto) or "自动").strip()
        sec = (node.get("security") or node.get("tls") or "").lower()
        net = (node.get("network") or "tcp").lower()
        # 用户指定核心：严格遵守（含 Hysteria）
        if chosen in ("Xray", "sing-box", "Mihomo", "Hysteria"):
            if chosen == "Hysteria" and proto not in ("hysteria", "hysteria2", "hy2"):
                # Hysteria 核心仅适合 Hy2，其它协议回落
                pass
            else:
                return chosen
        if proto in ("tuic",):
            return "sing-box"
        if proto in ("hysteria", "hysteria2", "hy2"):
            # 自动：有 hysteria.exe 用 Hysteria；否则 Mihomo
            try:
                if find_hysteria():
                    return "Hysteria"
            except Exception:
                pass
            return "Mihomo"
        if proto in ("masque", "wireguard", "anytls", "wg"):
            return "Mihomo"
        # Reality + WS/HTTPUpgrade：Xray 26 已移除支持
        if sec == "reality" and net in ("ws", "websocket", "httpupgrade", "http"):
            if chosen in ("自动", "", "Xray"):
                return "sing-box"
        if proto in ("wireguard",):
            return "Mihomo"
        return "Xray"

    def on_core_change(self, value=None):
        try:
            self.proxy_core = (value or self.core_combo.get() or "Xray").strip()
        except Exception:
            self.proxy_core = "Xray"
        self.log(f"当前代理核心：{self.proxy_core}")
        if self.proxy_core == "sing-box":
            self.log("已切换：协议出站 + TUN 均由 sing-box 负责")
        else:
            self.log("已切换：协议出站由 Xray 负责；TUN 时由 sing-box 协助接管")
        self.save_settings()
        # 切换核心后若在运行则提示重启
        if self.is_running:
            self.log("核心已切换，请停止后重新启动以生效")

    def on_tun_toggle(self):
        enabled = bool(self.tun_check.get()) if hasattr(self, "tun_check") else False
        if enabled and not self.is_admin():
            self.log("启用 TUN 失败：需要管理员权限。请点击右侧「管理员运行」按钮，在 UAC 确认后重新打开 TUN")
            try:
                self.tun_check.deselect()
            except Exception:
                pass
            self.tun_enabled = False
            return
        if enabled:
            ok = ensure_wintun(self.core_dir, log_fn=self.log)
            if not ok:
                self.log("无法准备 wintun.dll，已取消 TUN")
                try:
                    self.tun_check.deselect()
                except Exception:
                    pass
                self.tun_enabled = False
                self.save_settings()
                return
            # 需要已选节点
            node = None
            try:
                node = self.get_selected_node()
            except Exception:
                node = self.current_node
            if not node and self.nodes:
                # 自动选延迟最低或第一个
                try:
                    tested = [n for n in self.nodes if isinstance(n.get("latency"), int) and n["latency"] >= 0]
                    node = min(tested, key=lambda x: x["latency"]) if tested else self.nodes[0]
                    self.current_node = node
                except Exception:
                    node = self.nodes[0]
                    self.current_node = node
            if not node:
                self.log("请先加载并选择节点，再开启 TUN")
                try:
                    self.tun_check.deselect()
                except Exception:
                    pass
                self.tun_enabled = False
                self.save_settings()
                return
            self.tun_enabled = True
            self._manual_node_lock = True
            self.save_settings()
            self.log("TUN 已开启" + ("（管理员模式）" if self.is_admin() else ""))
            self.log("正在按当前节点以 TUN 启动…")
            try:
                if self.is_running:
                    self.stop_proxy(restore_sysproxy=False)
            except Exception:
                pass
            try:
                self._halt_actions = False
                self._starting = False
                self._restarting = False
                self._block_autostart_once = False
            except Exception:
                pass
            self.after(500, lambda: self.start_proxy_thread(from_user=True))
            return

        # 关闭 TUN：只停止，不自动再开
        self.tun_enabled = False
        self.save_settings()
        self.log("TUN 模式：关闭")
        try:
            self.start_hotkey_listener()
        except Exception:
            pass
        if self.is_running:
            self.log("已关闭 TUN，停止当前连接（不会自动重开代理）")
            try:
                self.stop_proxy(restore_sysproxy=bool(getattr(self, "_proxy_owned", False)))
            except Exception:
                pass
        try:
            self._halt_actions = False
            self.start_btn.configure(state="normal")
            self.after(0, self._update_run_button_visual)
            self.after(0, self.refresh_status_bar)
        except Exception:
            pass

    def on_font_size_change(self, value=None):
        try:
            self.font_size = int(value or self.font_combo.get())
        except Exception:
            self.font_size = 13
        self.save_settings()
        self.log(f"字体大小：{self.font_size}（日志区已应用，其余部分重启后生效）")
        try:
            self.log_box.configure(font=("Consolas", max(10, self.font_size - 1)))
        except Exception:
            pass



    
    
    def _get_work_area_px(self):
        """返回 (wx, wy, work_w, work_h)，优先 Windows 工作区。"""
        try:
            sw = int(self.winfo_screenwidth() or 1366)
            sh = int(self.winfo_screenheight() or 768)
        except Exception:
            sw, sh = 1366, 768
        wx, wy, work_w, work_h = 0, 0, max(640, sw - 8), max(480, sh - 48)
        try:
            import ctypes
            class _RECT(ctypes.Structure):
                _fields_ = [
                    ("left", ctypes.c_long), ("top", ctypes.c_long),
                    ("right", ctypes.c_long), ("bottom", ctypes.c_long),
                ]
            _rc = _RECT()
            if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(_rc), 0):
                wx, wy = int(_rc.left), int(_rc.top)
                work_w = max(640, int(_rc.right - _rc.left))
                work_h = max(480, int(_rc.bottom - _rc.top))
        except Exception:
            pass
        return wx, wy, work_w, work_h

    def _ensure_window_in_workarea(self):
        """强制主窗口使用优选尺寸并完全落在工作区内（不被任务栏遮挡）。"""
        try:
            self.update_idletasks()
        except Exception:
            pass
        wx, wy, work_w, work_h = self._get_work_area_px()
        pref_w, pref_h = getattr(self, "_preferred_win", (1020, 700))
        margin = 10
        max_w = max(900, work_w - margin * 2)
        max_h = max(600, work_h - margin * 2)
        new_w = min(pref_w, max_w)
        new_h = min(pref_h, max_h)
        # 工作区较矮时再压一档，保证底栏可见
        if new_h > int(work_h * 0.90):
            new_h = max(600, int(work_h * 0.90))
        if new_w > int(work_w * 0.92):
            new_w = max(900, int(work_w * 0.92))
        new_x = int(wx + max(0, (work_w - new_w) // 2))
        new_y = int(wy + max(0, (work_h - new_h) // 2))
        if new_y + new_h > wy + work_h - margin:
            new_y = max(wy + margin, wy + work_h - new_h - margin)
        if new_x + new_w > wx + work_w - margin:
            new_x = max(wx + margin, wx + work_w - new_w - margin)
        try:
            self.maxsize(max_w, max_h)
        except Exception:
            pass
        try:
            self.geometry("%dx%d+%d+%d" % (new_w, new_h, new_x, new_y))
            self.update_idletasks()
        except Exception:
            pass


    def _popup_action_menu(self, title: str, actions: list, anchor_widget=None, keep_order: bool = False, two_col: bool = False):
        """二级菜单规范（配置项已定型，后续菜单沿用）：
        - 两列紧凑；添加类按字数排列
        - 含「导入/导出/备份/恢复」的项整行置底
        - 宽度 ≈ 文字宽度 + 1 字
        - keep_order=True 保持顺序；--- 为分隔线
        - 不用 FocusOut；支持 Esc / 点空白收起
        """
        try:
            old = getattr(self, "_action_menu_win", None)
            if old is not None and old.winfo_exists():
                old.destroy()
        except Exception:
            pass
        try:
            if getattr(self, "_menu_outside_bound", False):
                self.unbind("<Button-1>")
                self._menu_outside_bound = False
        except Exception:
            pass

        win = ctk.CTkToplevel(self)
        self._action_menu_win = win
        win.title(title)
        win.resizable(False, False)
        try:
            win.attributes("-topmost", False)
        except Exception:
            pass
        try:
            win.transient(self)
        except Exception:
            pass
        try:
            ico = self.icons_dir / "mobility.ico"
            if ico.exists():
                win.iconbitmap(str(ico))
            else:
                for name in ("logo-main.png", "logo-main-32.png"):
                    png = self.icons_dir / name
                    if png.exists():
                        try:
                            from PIL import Image, ImageTk
                            img = Image.open(png)
                            win._menu_icon = ImageTk.PhotoImage(img)
                            win.iconphoto(True, win._menu_icon)
                        except Exception:
                            pass
                        break
        except Exception:
            pass

        try:
            actions = list(actions or [])
            # 有分隔线或 keep_order：保持原序；否则按字数排序（旧菜单风格）
            if (not keep_order) and (not any(str(a[0] or "").strip() == "---" for a in actions)):
                actions = sorted(actions, key=lambda a: (len(str(a[0] or "")), str(a[0] or "")))
        except Exception:
            actions = list(actions or [])
        def _is_footer_label(s):
            s = str(s or "")
            return any(k in s for k in ("导入", "导出", "备份", "恢复"))

        main_labels = [
            str(a[0] or "") for a in actions
            if str(a[0] or "").strip() != "---" and not _is_footer_label(a[0])
        ]
        max_len = max((len(x) for x in main_labels), default=8)
        visible_n = sum(1 for a in actions if str(a[0] or "").strip() != "---")
        footer_n = sum(1 for a in actions if _is_footer_label(a[0]))
        main_n = max(0, visible_n - footer_n)
        if two_col and main_n >= 6:
            cols = 2
            # 比最长文字略宽一点（约 1 个汉字）
            col_w = max(110, min(160, 18 + max_len * 12))
            w = col_w * 2 + 20
            rows_est = (main_n + 1) // 2 + 1 + footer_n  # 分段线 + 底栏
            h = 40 + 34 * max(1, rows_est)
        else:
            cols = 1
            # 单列菜单：按中文宽度留足，避免「从本地文件导入」等被裁切
            w = max(220, min(300, 36 + max_len * 16))
            h = 40 + 34 * max(1, len(actions))
        try:
            sh_lim = int(self.winfo_screenheight() or 800) - 80
            sw_lim = int(self.winfo_screenwidth() or 1280) - 40
        except Exception:
            sh_lim, sw_lim = 720, 1200
        h = min(h, max(220, sh_lim))
        w = min(w, max(180, sw_lim))
        try:
            if anchor_widget is not None:
                anchor_widget.update_idletasks()
                ax = int(anchor_widget.winfo_rootx())
                ay_below = int(anchor_widget.winfo_rooty() + anchor_widget.winfo_height() + 4)
                ay_above = int(anchor_widget.winfo_rooty() - h - 4)
                try:
                    sw = int(win.winfo_screenwidth())
                    sh = int(win.winfo_screenheight())
                except Exception:
                    sw, sh = 1920, 1080
                if ay_below + h <= sh - 8:
                    ay = ay_below
                elif ay_above >= 8:
                    ay = ay_above
                else:
                    ay = max(8, min(ay_below, sh - h - 8))
                ax = max(8, min(ax, sw - w - 8))
                win.geometry("%dx%d+%d+%d" % (w, h, ax, ay))
            else:
                win.geometry("%dx%d" % (w, h))
        except Exception:
            win.geometry("%dx%d" % (w, h))

        head = ctk.CTkFrame(win, fg_color=("#E2E8F0", "#0F172A"), corner_radius=0, height=36)
        head.pack(fill="x")
        head.pack_propagate(False)
        ctk.CTkLabel(head, text=title, font=("Microsoft YaHei UI", 13, "bold"),
                     text_color=("#0F172A", "#F8FAFC")).pack(side="left", padx=12, pady=6)
        try:
            box = ctk.CTkScrollableFrame(win, fg_color="transparent", height=max(120, int(h) - 52))
        except Exception:
            box = ctk.CTkFrame(win, fg_color="transparent")
        box.pack(fill="both", expand=True, padx=10, pady=(6, 10))

        def dismiss():
            try:
                if getattr(self, "_menu_outside_bound", False):
                    self.unbind("<Button-1>")
                    self._menu_outside_bound = False
            except Exception:
                pass
            try:
                if getattr(self, "_action_menu_win", None) is win:
                    self._action_menu_win = None
                if win.winfo_exists():
                    win.destroy()
            except Exception:
                pass

        def make_cmd(fn):
            def _run():
                dismiss()
                try:
                    fn()
                except Exception as e:
                    self.log("%s 失败：%s" % (title, e))
            return _run

        try:
            actions = list(actions or [])
        except Exception:
            actions = []
        if cols == 2:
            grid_box = ctk.CTkFrame(box, fg_color="transparent")
            grid_box.pack(fill="both", expand=True)
            grid_box.grid_columnconfigure(0, weight=1)
            grid_box.grid_columnconfigure(1, weight=1)

            def _mk_btn(parent, label, fn, full=False):
                b = ctk.CTkButton(
                    parent, text="  " + str(label), height=28, anchor="w",
                    fg_color=("#F1F5F9", "#1E293B"), text_color=("#0F172A", "#E2E8F0"),
                    hover_color=("#BFDBFE", "#1D4ED8"),
                    font=("Microsoft YaHei UI", 12),
                    corner_radius=8,
                    command=make_cmd(fn),
                )
                return b

            def _is_foot(lab):
                s = str(lab or "")
                return any(k in s for k in ("导入", "导出", "备份", "恢复"))

            main_items = []
            foot_items = []
            for label, fn in actions:
                if str(label or "").strip() == "---":
                    continue
                if _is_foot(label):
                    foot_items.append((label, fn))
                else:
                    main_items.append((label, fn))

            r = 0
            c = 0
            # 上一段：策略/自定义（前 4 个 advanced 之后可加分隔：按是否「添加 [」区分）
            for idx, (label, fn) in enumerate(main_items):
                # 在第一个「添加 [」前插入分隔（策略组区与协议区）
                if idx > 0 and str(label).startswith("添加 [") and not str(main_items[idx - 1][0]).startswith("添加 ["):
                    if c != 0:
                        c = 0
                        r += 1
                    sep = ctk.CTkFrame(grid_box, height=2, fg_color=("#CBD5E1", "#334155"))
                    sep.grid(row=r, column=0, columnspan=2, sticky="ew", pady=5, padx=4)
                    r += 1
                    c = 0
                _mk_btn(grid_box, label, fn).grid(row=r, column=c, sticky="ew", pady=2, padx=2)
                c += 1
                if c >= 2:
                    c = 0
                    r += 1
            if c != 0:
                r += 1
            # 底栏：导入/导出 永远整行置底
            if foot_items:
                sep = ctk.CTkFrame(grid_box, height=2, fg_color=("#CBD5E1", "#334155"))
                sep.grid(row=r, column=0, columnspan=2, sticky="ew", pady=6, padx=4)
                r += 1
                for label, fn in foot_items:
                    _mk_btn(grid_box, label, fn).grid(row=r, column=0, columnspan=2, sticky="ew", pady=2, padx=2)
                    r += 1
        else:
            for label, fn in actions:
                if str(label or "").strip() == "---":
                    try:
                        sep = ctk.CTkFrame(box, height=2, fg_color=("#CBD5E1", "#334155"))
                        sep.pack(fill="x", pady=6, padx=4)
                    except Exception:
                        pass
                    continue
                ctk.CTkButton(
                    box, text="  " + str(label), height=34, anchor="w",
                    fg_color=("#F1F5F9", "#1E293B"), text_color=("#0F172A", "#E2E8F0"),
                    hover_color=("#BFDBFE", "#1D4ED8"),
                    font=("Microsoft YaHei UI", 12),
                    corner_radius=8,
                    command=make_cmd(fn),
                ).pack(fill="x", pady=3)

        def on_outside(event):
            try:
                if not win.winfo_exists():
                    dismiss()
                    return
                x, y = int(event.x_root), int(event.y_root)
                wx, wy = int(win.winfo_rootx()), int(win.winfo_rooty())
                ww, wh = int(win.winfo_width()), int(win.winfo_height())
                if wx <= x <= wx + ww and wy <= y <= wy + wh:
                    return
                dismiss()
            except Exception:
                dismiss()

        def enable_outside():
            try:
                self.bind("<Button-1>", on_outside, add="+")
                self._menu_outside_bound = True
            except Exception:
                pass

        win.after(220, enable_outside)
        win.bind("<Escape>", lambda e: dismiss())
        # 其它软件置前时自动收起（不置顶菜单）
        def _focus_watch():
            try:
                if not win.winfo_exists():
                    return
                # 若主窗口与菜单都无焦点，视为切到其它程序
                try:
                    f = self.focus_get()
                except Exception:
                    f = None
                try:
                    mf = win.focus_get()
                except Exception:
                    mf = None
                if f is None and mf is None:
                    # 再确认：前台不是本进程
                    try:
                        import ctypes
                        hwnd = ctypes.windll.user32.GetForegroundWindow()
                        pid = ctypes.c_ulong()
                        ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                        if pid.value != ctypes.windll.kernel32.GetCurrentProcessId():
                            dismiss()
                            return
                    except Exception:
                        pass
                win.after(350, _focus_watch)
            except Exception:
                pass
        win.after(400, _focus_watch)
        try:
            win.protocol("WM_DELETE_WINDOW", dismiss)
        except Exception:
            pass
        try:
            win.lift()
            win.focus_force()
        except Exception:
            pass

    def open_sub_menu(self):
        self._popup_action_menu(
            "订阅管理",
            [
                ("更新当前订阅", self.refresh_current_sub_thread),
                ("更新所选分组", self.refresh_current_sub_thread),
                ("更新全部订阅", self.refresh_all_subs_thread),
                ("删除所选分组", self.remove_subscription),
                ("删除所有订阅", self.remove_all_subscriptions),
            ],
            getattr(self, "sub_menu_btn", None),
            keep_order=True,
        )


    def _ask_string_dialog(self, title: str, prompt: str, initial: str = "", max_len: int = 0):
        """统一风格输入框（带软件图标），替代 tkinter.simpledialog。"""
        result = {"value": None}
        win = ctk.CTkToplevel(self)
        win.title(title)
        win.geometry("400x210")
        win.transient(self)
        try:
            win.grab_set()
        except Exception:
            pass
        try:
            ico = self.icons_dir / "mobility.ico"
            if ico.exists():
                win.iconbitmap(str(ico))
        except Exception:
            pass
        ctk.CTkLabel(win, text=title, font=("Microsoft YaHei UI", 15, "bold")).pack(
            anchor="w", padx=20, pady=(16, 6)
        )
        ctk.CTkLabel(
            win, text=prompt, font=("Microsoft YaHei UI", 12),
            text_color=("gray40", "gray60"), justify="left",
        ).pack(anchor="w", padx=20, pady=(0, 8))
        entry = ctk.CTkEntry(win, height=34)
        if initial:
            entry.insert(0, str(initial))
        entry.pack(fill="x", padx=20, pady=4)
        try:
            entry.focus_set()
        except Exception:
            pass
        btns = ctk.CTkFrame(win, fg_color="transparent")
        btns.pack(fill="x", padx=20, pady=(16, 16))

        def on_ok():
            val = entry.get()
            if max_len and val is not None:
                val = str(val)[:max_len]
            result["value"] = val
            try:
                win.destroy()
            except Exception:
                pass

        def on_cancel():
            result["value"] = None
            try:
                win.destroy()
            except Exception:
                pass

        ctk.CTkButton(btns, text="取消", width=80, command=on_cancel).pack(side="right", padx=(8, 0))
        ctk.CTkButton(btns, text="确定", width=80, command=on_ok).pack(side="right")
        try:
            entry.bind("<Return>", lambda e: on_ok())
            win.bind("<Escape>", lambda e: on_cancel())
        except Exception:
            pass
        try:
            self.wait_window(win)
        except Exception:
            pass
        return result["value"]

    def _delete_group_nodes(self, group_name: str):
        """删除指定分组内全部节点。"""
        g = (group_name or "").strip()
        if not g or g == "所有":
            return
        try:
            before = len(self.nodes or [])
            self.nodes = [n for n in (self.nodes or []) if (n.get("_group") or n.get("group") or "") != g]
            removed = before - len(self.nodes)
            self.log("操作：已删除分组「%s」节点 %d 个" % (g, removed))
            if getattr(self, "_selected_group_view", None) == g:
                self._selected_group_view = "所有"
            try:
                self.save_settings()
            except Exception:
                pass
            try:
                self.refresh_node_list(keep_selection=False)
            except Exception:
                pass
        except Exception as e:
            try:
                self.log("删除分组失败：%s" % e)
            except Exception:
                pass


    def edit_group_dialog(self, group_name: str):
        """分组编辑（ 常用项：别名/URL/自动更新）。"""
        gname = (group_name or "").strip()
        if not gname or gname == "所有":
            return
        meta = dict(getattr(self, "_group_meta", None) or {})
        info = dict(meta.get(gname) or {})
        # 尝试从已知订阅 URL 推断
        url0 = str(info.get("url") or getattr(self, "subscription_url", "") or "")
        hours0 = str(info.get("hours") if info.get("hours") is not None else getattr(self, "_custom_refresh_hours", 0) or 0)
        win = ctk.CTkToplevel(self)
        win.title("订阅分组设置")
        win.geometry("520x360")
        try:
            win.transient(self)
            win.grab_set()
        except Exception:
            pass
        self._dialog_set_icon(win)
        pad = {"padx": 12, "pady": 6}
        ctk.CTkLabel(win, text="别名", anchor="w").pack(fill="x", **pad)
        ent_name = ctk.CTkEntry(win)
        ent_name.pack(fill="x", padx=12)
        ent_name.insert(0, gname)
        ctk.CTkLabel(win, text="订阅地址 (Url)", anchor="w").pack(fill="x", **pad)
        ent_url = ctk.CTkEntry(win)
        ent_url.pack(fill="x", padx=12)
        if url0:
            ent_url.insert(0, url0)
        ctk.CTkLabel(win, text="自动更新间隔（小时，0=不自动更新）", anchor="w").pack(fill="x", **pad)
        ent_hours = ctk.CTkEntry(win)
        ent_hours.pack(fill="x", padx=12)
        ent_hours.insert(0, str(hours0))
        ctk.CTkLabel(win, text="备注", anchor="w").pack(fill="x", **pad)
        ent_remark = ctk.CTkEntry(win)
        ent_remark.pack(fill="x", padx=12)
        if info.get("remark"):
            ent_remark.insert(0, str(info.get("remark")))

        def _save():
            new_name = (ent_name.get() or "").strip() or gname
            url = (ent_url.get() or "").strip()
            try:
                hours = float((ent_hours.get() or "0").strip() or 0)
            except Exception:
                hours = 0
            remark = (ent_remark.get() or "").strip()
            if new_name != gname:
                try:
                    self.rename_node_group_dialog(preset=gname)
                    # 若用户改了名，直接批量改
                    for n in (self.nodes or []):
                        if isinstance(n, dict) and (n.get("_group") or n.get("group") or "") == gname:
                            n["_group"] = new_name
                            n["group"] = new_name
                except Exception:
                    for n in (self.nodes or []):
                        if isinstance(n, dict) and (n.get("_group") or n.get("group") or "") == gname:
                            n["_group"] = new_name
                            n["group"] = new_name
            meta = dict(getattr(self, "_group_meta", None) or {})
            if gname in meta and new_name != gname:
                meta.pop(gname, None)
            meta[new_name] = {"url": url, "hours": hours, "remark": remark}
            self._group_meta = meta
            if url:
                self.subscription_url = url
            try:
                self._custom_refresh_hours = hours
            except Exception:
                pass
            try:
                self.save_settings()
            except Exception:
                pass
            try:
                self.refresh_node_list(keep_selection=False)
            except Exception:
                pass
            self.log("操作：已保存分组设置「%s」" % new_name)
            try:
                win.destroy()
            except Exception:
                pass

        bf = ctk.CTkFrame(win, fg_color="transparent")
        bf.pack(fill="x", pady=12, padx=12)
        ctk.CTkButton(bf, text="确定", width=100, command=_save).pack(side="right", padx=6)
        ctk.CTkButton(bf, text="取消", width=100, command=win.destroy).pack(side="right", padx=6)

    def open_group_context_menu(self, group_name: str, anchor_widget=None):
        """分组栏右键：编辑/删除/订阅更新（ 常用项）。"""
        gname = (group_name or "").strip()
        if gname == "所有":
            try:
                self._popup_action_menu("分组：所有", [("（全部节点，无更多操作）", lambda: None)], anchor_widget)
            except Exception:
                pass
            return
        hours = float(getattr(self, "_custom_refresh_hours", 0) or 0)
        if hours > 0:
            sub_label = "订阅更新：%g小时" % hours
        else:
            sub_label = "订阅更新间隔…"
        actions = [
            ("编辑分组…", lambda n=gname: self.edit_group_dialog(n)),
            ("重命名", lambda n=gname: self.rename_node_group_dialog(preset=n)),
            (sub_label, self._dialog_custom_refresh_hours),
            ("删除此分组", lambda n=gname: self._delete_group_nodes(n)),
        ]
        try:
            self._popup_action_menu("分组：%s" % (gname[:20] or "未命名"), actions, anchor_widget)
        except Exception as e:
            try:
                self.log("分组菜单失败：%s" % e)
            except Exception:
                pass

    def _dialog_custom_refresh_hours(self):
        """订阅更新：用户填写小时数（最多 3 字符），留空=不自动更新。"""
        cur = getattr(self, "_custom_refresh_hours", 0) or 0
        init = ""
        if cur and float(cur) > 0:
            init = ("%g" % float(cur))[:3]
        try:
            raw = self._ask_string_dialog(
                "订阅更新",
                "填写自动更新间隔（小时，最多 3 个字符）\n留空或不填 = 不自动更新",
                initial=init,
                max_len=3,
            )
        except Exception as e:
            self.log("无法打开订阅更新对话框：%s" % e)
            return
        if raw is None:
            return
        text = str(raw).strip()[:3]
        if not text:
            self._custom_refresh_hours = 0
            self.refresh_label = "不自动更新"
            self.save_settings()
            self.schedule_subscription_refresh()
            self.log("订阅定时更新：已关闭（留空）")
            return
        try:
            hours = float(text)
            if hours <= 0:
                self._custom_refresh_hours = 0
                self.refresh_label = "不自动更新"
                self.save_settings()
                self.schedule_subscription_refresh()
                self.log("订阅定时更新：已关闭")
                return
        except Exception:
            self.log("小时数格式无效，请输入数字（最多 3 字符）")
            return
        self._custom_refresh_hours = hours
        self.refresh_label = "自定义"
        self.save_settings()
        self.schedule_subscription_refresh()
        self.log("订阅定时更新：每 %g 小时" % hours)

    def rename_node_group_dialog(self, preset=None):

        """重命名分组（分组栏右键或节点工具）。"""
        old_g = (preset or "").strip() if preset else ""
        if not old_g:
            node = getattr(self, "current_node", None) or getattr(self, "_pending_node", None)
            if not node:
                for n in (self.nodes or []):
                    if isinstance(n, dict):
                        node = n
                        break
            if not node:
                self.log("请先选中一个节点或右键分组按钮再重命名")
                return
            old_g = (node.get("_group") or node.get("group") or "").strip() or "未分组"
        try:
            base = old_g
            for pref in ("在线：", "在线:", "本地：", "本地:"):
                if base.startswith(pref):
                    base = base[len(pref):]
                    break
            new_base = self._ask_string_dialog(
                "重命名分组",
                "当前分组：%s\n请输入新名称（自动保留 在线/本地 前缀）：" % old_g,
                initial=base,
            )
        except Exception as e:
            self.log("无法打开改名对话框：%s" % e)
            return
        if not new_base or not str(new_base).strip():
            return
        is_local = old_g.startswith("本地")
        try:
            new_g = normalize_group_name(str(new_base).strip(), local=is_local)
        except Exception:
            prefix = "本地：" if is_local else "在线："
            nb = str(new_base).strip()
            new_g = nb if nb.startswith(("本地", "在线", "单节点", "收藏")) else (prefix + nb)
        if not new_g:
            self.log("新分组名无效")
            return
        cnt = 0
        for n in self.nodes or []:
            if not isinstance(n, dict):
                continue
            g = (n.get("_group") or n.get("group") or "").strip()
            if g == old_g:
                n["_group"] = new_g
                n["group"] = new_g
                cnt += 1
        try:
            body_old, body_new = old_g, new_g
            for pref in ("在线：", "在线:", "本地：", "本地:"):
                if body_old.startswith(pref):
                    body_old = body_old[len(pref):]
                if body_new.startswith(pref):
                    body_new = body_new[len(pref):]
            for s in getattr(self, "subscriptions", []) or []:
                if isinstance(s, dict) and (s.get("name") or "") in (body_old, old_g):
                    s["name"] = body_new
        except Exception:
            pass
        if getattr(self, "_selected_group_view", None) == old_g:
            self._selected_group_view = new_g
        if getattr(self, "_active_test_group", None) == old_g:
            self._active_test_group = new_g
        try:
            go = list(getattr(self, "_group_order", None) or [])
            if old_g in go:
                go[go.index(old_g)] = new_g
                self._group_order = go
        except Exception:
            pass
        self.group_nodes_by_sub = True
        try:
            self.save_settings()
        except Exception:
            pass
        try:
            self.refresh_sub_select()
        except Exception:
            pass
        self.refresh_node_list(keep_selection=True, resort=False)
        if getattr(self, "_selected_group_view", None) == old_g:
            self._selected_group_view = new_g
        if getattr(self, "_active_test_group", None) == old_g:
            self._active_test_group = new_g
        self.log("分组已改名：%s → %s（%s 个节点）" % (old_g, new_g, cnt))

    def open_node_menu(self):
        self._popup_action_menu(
            "节点工具",
            [
                ("节点上移", lambda: self.move_selected_node(-1)),
                ("节点下移", lambda: self.move_selected_node(1)),
                ("连接诊断", self.open_diagnostics_dialog),
                ("重命名分组", self.rename_node_group_dialog),
                ("选择最快节点", self.select_best),
                ("复制当前节点", self.copy_selected_node),
                ("备注与标签", self.edit_node_note_dialog),
                ("删除当前节点", self.delete_selected_node),
                ("连通性测试", self.connectivity_test_thread),
                ("立即健康巡检", self.health_check_once_thread),
                ("测速筛选结果", self.test_filtered_thread),
                ("测速/连通性设置", self.open_speed_settings_dialog),
            ],
            getattr(self, "node_menu_btn", None),
        )


    def refresh_current_sub_thread(self):
        Thread(target=self.refresh_current_sub, daemon=True).start()

    def refresh_current_sub(self):
        """只更新当前选中的订阅（或输入框中的 URL）。"""
        url = ""
        try:
            url = (self.entry.get() or "").strip()
        except Exception:
            url = ""
        if not url.startswith(("http://", "https://")):
            # 从当前订阅选择回填
            name = ""
            try:
                name = self.sub_select.get()
            except Exception:
                name = ""
            for s in self.subscriptions or []:
                n = s.get("name") or (s.get("url") or "")[:24]
                if n == name and s.get("url"):
                    url = s.get("url")
                    try:
                        self.entry.delete(0, "end")
                        self.entry.insert(0, url)
                    except Exception:
                        pass
                    break
        if not url.startswith(("http://", "https://")):
            self.log("请先选择订阅或在输入框填入订阅 URL")
            return
        self.subscription_url = url
        self.log("正在更新当前订阅…")
        self.load_nodes()

    def delete_selected_node(self):
        node = None
        try:
            node = self.get_selected_node()
        except Exception:
            node = getattr(self, "current_node", None)
        if not node:
            self.log("请先选择要删除的节点")
            return
        try:
            idx = self.nodes.index(node)
        except ValueError:
            lab = node.get("_label") or node.get("name")
            idx = next(
                (i for i, n in enumerate(self.nodes or [])
                 if (n.get("_label") or n.get("name")) == lab),
                -1,
            )
        if idx < 0:
            self.log("未在列表中找到该节点")
            return
        removed = self.nodes.pop(idx)
        name = removed.get("name") or removed.get("_label") or "节点"
        if self.current_node is removed or (
            self.current_node
            and (self.current_node.get("_label") or self.current_node.get("name"))
            == (removed.get("_label") or removed.get("name"))
        ):
            self.current_node = self.nodes[idx] if idx < len(self.nodes) else (
                self.nodes[idx - 1] if self.nodes else None
            )
            self._selected_label = (
                self.current_node.get("_label") if self.current_node else None
            )
        self.refresh_node_list(keep_selection=True, resort=False)
        self.save_settings()
        try:
            if self.current_node:
                self.current_label.configure(text=self._short_node_text(self.current_node))
            else:
                self.current_label.configure(text="当前节点：无")
        except Exception:
            pass
        self.log("已删除节点：%s" % name)

    
    def open_config_menu(self):
        """配置项：添加类按字数两列；导入/导出（多格式）置底整行。"""
        def _add_proto(proto):
            def _do():
                node = {
                    "protocol": proto,
                    "name": "新建-%s" % proto,
                    "address": "",
                    "port": 443,
                    "uuid": "",
                    "password": "",
                    "network": "tcp",
                    "security": "none",
                    "_group": "单节点：手动",
                    "group": "单节点：手动",
                }
                try:
                    if not isinstance(getattr(self, "nodes", None), list):
                        self.nodes = []
                    self.nodes.append(node)
                    self.refresh_node_list(keep_selection=False, resort=False)
                    self.show_node_info_dialog(node)
                except Exception as e:
                    try:
                        self.log("添加节点失败：%s" % e)
                    except Exception:
                        pass
            return _do

        advanced = sorted([
            ("添加策略组", self.open_policy_group_dialog),
            ("添加链式代理", self.open_chain_proxy_dialog),
            ("添加自定义配置", self.open_custom_config_dialog),
            ("添加自定义出站", self.open_custom_outbound_dialog),
        ], key=lambda a: (len(a[0]), a[0]))

        protos = sorted([
            ("添加 [VMess]", _add_proto("vmess")),
            ("添加 [VLESS]", _add_proto("vless")),
            ("添加 [Shadowsocks]", _add_proto("shadowsocks")),
            ("添加 [Trojan]", _add_proto("trojan")),
            ("添加 [Hysteria2]", _add_proto("hysteria2")),
            ("添加 [WireGuard]", _add_proto("wireguard")),
            ("添加 [MASQUE]", _add_proto("masque")),
            ("添加 [SOCKS]", _add_proto("socks")),
            ("添加 [HTTP]", _add_proto("http")),
            ("添加 [TUIC]", _add_proto("tuic")),
            ("添加 [AnyTLS]", _add_proto("anytls")),
        ], key=lambda a: (len(a[0]), a[0]))

        items = (
            advanced
            + [("---", None)]
            + protos
            + [("---", None)]
            + [
                # 多格式导出：URI / Clash YAML / 备份 JSON
                ("导出节点（URI / Clash / 备份）", self.export_config_dialog),
                ("导入节点与设置（恢复）", self.import_config_dialog),
            ]
        )
        self._popup_action_menu(
            "配置项", items,
            getattr(self, "test_all_btn", None),
            keep_order=True,
            two_col=True,
        )



    def scan_image_qr_thread(self):
        """从图片文件识别二维码（依赖可选库时启用）。"""
        def _run():
            try:
                from tkinter import filedialog
                path = filedialog.askopenfilename(
                    title="选择含二维码的图片",
                    filetypes=[("图片", "*.png;*.jpg;*.jpeg;*.bmp;*.webp"), ("所有文件", "*.*")],
                )
                if not path:
                    return
                data = None
                try:
                    from PIL import Image
                    import zxingcpp  # optional
                    img = Image.open(path)
                    results = zxingcpp.read_barcodes(img)
                    if results:
                        data = results[0].text
                except Exception:
                    try:
                        from pyzbar.pyzbar import decode as zbar_decode
                        from PIL import Image
                        dec = zbar_decode(Image.open(path))
                        if dec:
                            data = dec[0].data.decode("utf-8", errors="ignore")
                    except Exception as e:
                        self.after(0, lambda: self.log("图片二维码识别不可用：%s（可改用扫描屏幕）" % e))
                        return
                if data:
                    self.after(0, lambda d=data: self._import_share_text(d) if hasattr(self, "_import_share_text") else self.import_clipboard_thread())
                    self.after(0, lambda: self.log("已从图片识别二维码"))
                else:
                    self.after(0, lambda: self.log("图片中未识别到二维码"))
            except Exception as e:
                self.after(0, lambda: self.log("扫描图片失败：%s" % e))
        import threading
        threading.Thread(target=_run, daemon=True).start()

    def open_import_menu(self):
        self._popup_action_menu(
            "导入 / 二维码",
            [
                ("从剪贴板导入", self.import_clipboard_thread),
                ("从本地文件导入", self.import_local_nodes_dialog),
                ("扫描屏幕二维码", self.scan_screen_qr_thread),
                ("扫描图片二维码", getattr(self, "scan_image_qr_thread", lambda: self.log("图片扫码不可用"))),
                ("生成节点二维码", self.show_node_qr),
            ],
            getattr(self, "import_menu_btn", None),
            keep_order=True,
        )

    def open_tun_settings_dialog(self):
        """TUN 模式设置（参考 v2rayN）。"""
        win = ctk.CTkToplevel(self)
        win.title("TUN 模式设置")
        try:
            sh = int(win.winfo_screenheight() or 900)
            win.geometry("520x%d" % min(520, max(400, sh - 80)))
        except Exception:
            win.geometry("520x480")
        win.transient(self)
        try:
            win.grab_set()
        except Exception:
            pass

        ts = dict(DEFAULT_TUN_SETTINGS)
        ts.update(getattr(self, "tun_settings", {}) or {})

        ctk.CTkLabel(win, text="TUN 模式设置", font=("Microsoft YaHei UI", 16, "bold")).pack(
            anchor="w", padx=20, pady=(16, 8)
        )
        form = ctk.CTkFrame(win, fg_color="transparent")
        form.pack(fill="both", expand=True, padx=20)

        def switch_row(label, key):
            fr = ctk.CTkFrame(form, fg_color="transparent")
            fr.pack(fill="x", pady=6)
            ctk.CTkLabel(fr, text=label, width=120, anchor="w").pack(side="left")
            var = ctk.BooleanVar(value=bool(ts.get(key)))
            sw = ctk.CTkSwitch(fr, text="", variable=var)
            sw.pack(side="right")
            return var

        def combo_row(label, values, current):
            fr = ctk.CTkFrame(form, fg_color="transparent")
            fr.pack(fill="x", pady=6)
            ctk.CTkLabel(fr, text=label, width=120, anchor="w").pack(side="left")
            cb = ctk.CTkComboBox(fr, width=160, values=values, state="readonly")
            cb.set(str(current if current is not None else values[0]))
            cb.pack(side="right")
            return cb

        def entry_row(label, current, placeholder=""):
            fr = ctk.CTkFrame(form, fg_color="transparent")
            fr.pack(fill="x", pady=6)
            ctk.CTkLabel(fr, text=label, width=120, anchor="w").pack(side="left")
            ent = ctk.CTkEntry(fr, width=260, placeholder_text=placeholder)
            ent.insert(0, str(current or ""))
            ent.pack(side="right", fill="x", expand=True, padx=(8, 0))
            return ent

        var_auto = switch_row("自动路由", "auto_route")
        var_strict = switch_row("严格路由", "strict_route")
        cb_stack = combo_row("协议栈", TUN_STACK_OPTIONS, ts.get("stack", "system"))
        cb_mtu = combo_row("MTU", TUN_MTU_OPTIONS, ts.get("mtu", 1400))
        var_v6 = switch_row("启用 IPv6", "enable_ipv6")
        ent_exclude = entry_row("路由排除地址", ts.get("route_exclude", ""), "逗号分隔")
        ent_v4 = entry_row("IPv4 地址", ts.get("ipv4_address", "172.19.0.1/30"), "172.19.0.1/30")
        ent_if = entry_row("接口名称", ts.get("interface_name", "Mobility0"), "Mobility0")

        ctk.CTkLabel(
            form,
            text="自动路由=接管系统默认路由；严格路由更激进。修改后需重新启动代理生效。",
            font=("Microsoft YaHei UI", 11),
            text_color=("gray40", "gray60"),
            justify="left",
        ).pack(anchor="w", pady=(10, 4))

        btn_row = ctk.CTkFrame(win, fg_color="transparent")
        btn_row.pack(side="bottom", fill="x", padx=20, pady=16)

        def do_reset():
            var_auto.set(True)
            var_strict.set(False)
            cb_stack.set("system")
            cb_mtu.set("1400")
            var_v6.set(False)
            ent_exclude.delete(0, "end")
            ent_v4.delete(0, "end")
            ent_v4.insert(0, "172.19.0.1/30")
            ent_if.delete(0, "end")
            ent_if.insert(0, "Mobility0")

        def do_ok():
            try:
                mtu = int(cb_mtu.get() or 1400)
            except Exception:
                mtu = 1400
            self.tun_settings = {
                "auto_route": bool(var_auto.get()),
                "strict_route": bool(var_strict.get()),
                "stack": (cb_stack.get() or "system").strip(),
                "mtu": mtu,
                "enable_ipv6": bool(var_v6.get()),
                "route_exclude": (ent_exclude.get() or "").strip(),
                "ipv4_address": (ent_v4.get() or "172.19.0.1/30").strip(),
                "interface_name": (ent_if.get() or "Mobility0").strip(),
            }
            self.save_settings()
            self.log("TUN 设置已保存，重新启动代理后生效")
            try:
                win.grab_release()
            except Exception:
                pass
            win.destroy()

        def do_cancel():
            try:
                win.grab_release()
            except Exception:
                pass
            win.destroy()

        ctk.CTkButton(btn_row, text="重置", width=90, command=do_reset).pack(side="left")
        ctk.CTkButton(btn_row, text="取消", width=90, command=do_cancel).pack(side="right", padx=(8, 0))
        ctk.CTkButton(btn_row, text="确定", width=90, fg_color="#2563EB", command=do_ok).pack(side="right")


    def open_speed_settings_dialog(self):
        win = ctk.CTkToplevel(self)
        win.title("测速 / 连通性设置")
        win.geometry("480x360")
        win.transient(self)
        try:
            win.grab_set()
        except Exception:
            pass
        ctk.CTkLabel(win, text="测速与连通性", font=("Microsoft YaHei UI", 16, "bold")).pack(
            anchor="w", padx=16, pady=(14, 8)
        )
        form = ctk.CTkFrame(win, fg_color="transparent")
        form.pack(fill="both", expand=True, padx=16)
        row = ctk.CTkFrame(form, fg_color="transparent")
        row.pack(fill="x", pady=6)
        ctk.CTkLabel(row, text="TCP 测速超时(秒)", width=140, anchor="w").pack(side="left")
        timeout_entry = ctk.CTkEntry(row, width=100)
        timeout_entry.insert(0, str(getattr(self, "test_timeout", DEFAULT_TEST_TIMEOUT)))
        timeout_entry.pack(side="left", padx=8)
        row2 = ctk.CTkFrame(form, fg_color="transparent")
        row2.pack(fill="x", pady=6)
        group_var = ctk.BooleanVar(value=bool(getattr(self, "group_nodes_by_sub", True)))
        ctk.CTkCheckBox(row2, text="节点列表按订阅分组显示", variable=group_var).pack(side="left")
        ctk.CTkLabel(form, text="连通性测试目标（每行：URL 或 URL|名称）", anchor="w").pack(fill="x", pady=(10, 4))
        urls_box = ctk.CTkTextbox(form, height=140)
        urls_box.pack(fill="both", expand=True)
        lines = []
        for item in getattr(self, "connectivity_urls", None) or DEFAULT_CONNECTIVITY_URLS:
            if isinstance(item, (list, tuple)):
                u, n = item[0], (item[1] if len(item) > 1 else item[0])
            else:
                u, n = item, item
            lines.append(f"{u}|{n}" if n and n != u else str(u))
        urls_box.insert("1.0", chr(10).join(lines))

        def save():
            try:
                self.test_timeout = max(1.0, float(timeout_entry.get().strip() or DEFAULT_TEST_TIMEOUT))
            except Exception:
                self.test_timeout = DEFAULT_TEST_TIMEOUT
            self.group_nodes_by_sub = bool(group_var.get())
            parsed = []
            for line in urls_box.get("1.0", "end").splitlines():
                line = line.strip()
                if not line:
                    continue
                if "|" in line:
                    u, n = line.split("|", 1)
                    parsed.append((u.strip(), n.strip() or u.strip()))
                else:
                    parsed.append((line, line))
            if parsed:
                self.connectivity_urls = parsed
            self.save_settings()
            self.refresh_node_list(keep_selection=True, resort=False)
            self.log(f"测速超时={self.test_timeout}s，分组={'开' if self.group_nodes_by_sub else '关'}")
            win.destroy()

        ctk.CTkButton(win, text="保存", width=100, command=save).pack(pady=12)

    def open_diagnostics_dialog(self):
        win = ctk.CTkToplevel(self)
        win.title("连接诊断")
        win.geometry("560x480")
        win.transient(self)
        try:
            win.grab_set()
        except Exception:
            pass
        ctk.CTkLabel(win, text="连接诊断", font=("Microsoft YaHei UI", 16, "bold")).pack(
            anchor="w", padx=16, pady=(14, 6)
        )
        box = ctk.CTkTextbox(win, height=360)
        box.pack(fill="both", expand=True, padx=16, pady=6)
        lines = []
        lines.append(f"软件版本: v{APP_VERSION}")
        lines.append(f"运行状态: {'运行中' if getattr(self, 'is_running', False) else '未运行'}")
        lines.append(f"TUN: {'开' if getattr(self, 'tun_enabled', False) else '关'}")
        lines.append(f"代理模式: {getattr(self, 'proxy_mode', '')}")
        try:
            sp, hp = self.get_ports()
        except Exception:
            sp, hp = 10808, 10809
        lines.append(f"本地端口: SOCKS {sp} / HTTP {hp}")
        node = getattr(self, "current_node", None)
        if node:
            lines.append(f"当前节点: [{node.get('protocol')}] {node.get('name')} {node.get('address')}:{node.get('port')}")
        else:
            lines.append("当前节点: 无")
        for name, attr in (("Xray", "xray_process"), ("sing-box", "singbox_process"), ("Mihomo", "mihomo_process")):
            proc = getattr(self, attr, None)
            if proc and proc.poll() is None:
                lines.append(f"{name} 进程: PID {proc.pid}")
            else:
                lines.append(f"{name} 进程: 未运行")
        try:
            reg = self._read_proxy_reg()
            lines.append(f"系统代理启用: {reg.get('ProxyEnable')}")
            lines.append(f"ProxyServer: {reg.get('ProxyServer') or '（空）'}")
            lines.append(f"AutoConfigURL: {reg.get('AutoConfigURL') or '（空）'}")
        except Exception as e:
            lines.append(f"读取系统代理失败: {e}")
        for port in (sp, hp):
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(0.4)
                ok = s.connect_ex(("127.0.0.1", int(port))) == 0
                s.close()
                lines.append(f"127.0.0.1:{port} 监听: {'是' if ok else '否'}")
            except Exception as e:
                lines.append(f"127.0.0.1:{port} 探测失败: {e}")
        for fn in ("xray.exe", "sing-box.exe", "mihomo.exe", "geoip.dat", "geosite.dat", "wintun.dll"):
            fp = self.core_dir / fn
            lines.append(f"core/{fn}: {'存在' if fp.exists() else '缺失'}")
        text = "\n".join(lines)
        box.insert("1.0", text)
        box.configure(state="disabled")

        def copy_all():
            try:
                self.clipboard_clear()
                self.clipboard_append(text)
                self.log("诊断信息已复制")
            except Exception as e:
                self.log(f"复制失败：{e}")

        bf = ctk.CTkFrame(win, fg_color="transparent")
        bf.pack(fill="x", padx=16, pady=10)
        def run_live_probe():
            import socket
            def append(s):
                try:
                    box.insert("end", s + "\n")
                    box.see("end")
                except Exception:
                    pass
            def work():
                append("---- 在线探测 ----")
                try:
                    sp, hp = self.get_ports()
                except Exception:
                    sp, hp = 10808, 10809
                for port in (sp, hp):
                    ok = False
                    try:
                        s = socket.socket()
                        s.settimeout(0.4)
                        ok = s.connect_ex(("127.0.0.1", int(port))) == 0
                        s.close()
                    except Exception:
                        pass
                    append("端口 %s: %s" % (port, "监听中" if ok else "未监听"))
                import urllib.request
                def probe(url, proxy=None):
                    try:
                        h = [urllib.request.ProxyHandler({"http": proxy, "https": proxy} if proxy else {})]
                        op = urllib.request.build_opener(*h)
                        r = op.open(urllib.request.Request(url, headers={"User-Agent": "Mobility"}), timeout=6)
                        return "OK %s" % getattr(r, "status", 200)
                    except Exception as e:
                        return "失败 %s" % e
                append("直连 baidu: " + probe("https://www.baidu.com/"))
                append("直连 google204: " + probe("https://www.google.com/generate_204"))
                append("代理 google204: " + probe("https://www.google.com/generate_204", "http://127.0.0.1:%s" % hp))
            Thread(target=work, daemon=True).start()
        ctk.CTkButton(bf, text="在线探测", width=100, command=run_live_probe).pack(side="left", padx=(0, 8))
        ctk.CTkButton(bf, text="复制全部", width=100, command=copy_all).pack(side="left")
        ctk.CTkButton(bf, text="关闭", width=80, command=win.destroy).pack(side="right")

    def export_config_dialog(self):
        """导出：可选 URI列表 / Clash YAML / 软件备份JSON。"""
        win = ctk.CTkToplevel(self)
        win.title("导出节点")
        win.geometry("380x280")
        win.transient(self)
        try:
            win.grab_set()
        except Exception:
            pass
        ctk.CTkLabel(win, text="选择导出格式", font=("Microsoft YaHei UI", 15, "bold")).pack(
            anchor="w", padx=18, pady=(16, 8)
        )
        fmt_var = ctk.StringVar(value="URI 节点列表 (.txt)")
        options = [
            "URI 节点列表 (.txt)",
            "Clash / Mihomo proxies (.yaml)",
            "软件备份 JSON（节点+设置）",
        ]
        box = ctk.CTkComboBox(win, values=options, variable=fmt_var, width=320, state="readonly")
        box.pack(padx=18, pady=6)
        ctk.CTkLabel(
            win,
            text="URI：vmess/vless/trojan/ss 等链接\nClash：可导入其他 Clash 客户端\n备份 JSON：本软件完整恢复用",
            font=("Microsoft YaHei UI", 11),
            text_color=("gray40", "gray60"),
            justify="left",
        ).pack(anchor="w", padx=18, pady=8)

        def do_export():
            fmt = fmt_var.get()
            try:
                from tkinter import filedialog
            except Exception:
                self.log("无法打开文件对话框")
                return
            try:
                win.destroy()
            except Exception:
                pass
            if "备份" in fmt or "JSON" in fmt:
                path = filedialog.asksaveasfilename(
                    title="导出备份", defaultextension=".json",
                    initialfile="Mobility-backup.json",
                    filetypes=[("JSON", "*.json"), ("All", "*.*")],
                )
                if not path:
                    return
                try:
                    self.save_settings()
                    Path(path).write_text(self.settings_path.read_text(encoding="utf-8"), encoding="utf-8")
                    self.log("已导出备份：%s" % path)
                except Exception as e:
                    self.log("导出失败：%s" % e)
                return
            if "Clash" in fmt or "yaml" in fmt.lower():
                path = filedialog.asksaveasfilename(
                    title="导出 Clash", defaultextension=".yaml",
                    initialfile="Mobility-clash.yaml",
                    filetypes=[("YAML", "*.yaml *.yml"), ("All", "*.*")],
                )
                if not path:
                    return
                try:
                    Path(path).write_text(self.export_nodes_clash_yaml(), encoding="utf-8")
                    self.log("已导出 Clash：%s（%s 个节点）" % (path, len(self.nodes or [])))
                except Exception as e:
                    self.log("导出 Clash 失败：%s" % e)
                return
            # URI list
            path = filedialog.asksaveasfilename(
                title="导出 URI 列表", defaultextension=".txt",
                initialfile="Mobility-nodes.txt",
                filetypes=[("Text", "*.txt"), ("All", "*.*")],
            )
            if not path:
                return
            try:
                lines = []
                for n in (self.nodes or []):
                    u = self.node_to_share_uri(n)
                    if u:
                        lines.append(u)
                Path(path).write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
                self.log("已导出 URI：%s（%s 条）" % (path, len(lines)))
            except Exception as e:
                self.log("导出 URI 失败：%s" % e)

        bf = ctk.CTkFrame(win, fg_color="transparent")
        bf.pack(fill="x", padx=18, pady=16)
        ctk.CTkButton(bf, text="导出", width=100, command=do_export).pack(side="left")
        ctk.CTkButton(bf, text="取消", width=80, command=win.destroy).pack(side="right")

    def node_to_share_uri(self, node: dict) -> str:
        """尽量还原分享链接；不支持的返回空。"""
        if not node:
            return ""
        if node.get("raw") and str(node.get("raw")).startswith(("vmess://", "vless://", "trojan://", "ss://", "hy2://", "hysteria2://", "tuic://")):
            return str(node.get("raw")).strip()
        proto = (node.get("protocol") or "").lower()
        name = node.get("name") or "node"
        host = node.get("address") or ""
        port = node.get("port") or ""
        if not host or not port:
            return ""
        try:
            from urllib.parse import quote
            if proto == "trojan":
                pwd = quote(node.get("password") or "", safe="")
                sni = node.get("sni") or host
                return "trojan://%s@%s:%s?sni=%s#%s" % (pwd, host, port, quote(sni), quote(name))
            if proto in ("ss", "shadowsocks"):
                import base64
                method = node.get("method") or "aes-256-gcm"
                password = node.get("password") or ""
                userinfo = base64.urlsafe_b64encode(("%s:%s" % (method, password)).encode()).decode().rstrip("=")
                return "ss://%s@%s:%s#%s" % (userinfo, host, port, quote(name))
            if proto == "vless":
                uuid = node.get("uuid") or ""
                return "vless://%s@%s:%s?encryption=none#%s" % (uuid, host, port, quote(name))
            if proto in ("hysteria2", "hy2"):
                pwd = quote(node.get("password") or "", safe="")
                return "hysteria2://%s@%s:%s#%s" % (pwd, host, port, quote(name))
        except Exception:
            return ""
        return ""

    def export_nodes_clash_yaml(self) -> str:
        """导出为简易 Clash proxies YAML。"""
        lines = ["# Mobility exported proxies", "proxies:"]
        for n in (self.nodes or []):
            if not isinstance(n, dict):
                continue
            try:
                proxy = self.node_to_mihomo_proxy(n)
            except Exception:
                continue
            lines.append("  - name: %s" % json.dumps(proxy.get("name") or "node", ensure_ascii=False))
            for k, v in proxy.items():
                if k == "name":
                    continue
                if isinstance(v, bool):
                    lines.append("    %s: %s" % (k, "true" if v else "false"))
                elif isinstance(v, (int, float)):
                    lines.append("    %s: %s" % (k, v))
                elif isinstance(v, list):
                    lines.append("    %s: [%s]" % (k, ", ".join(str(x) for x in v)))
                elif isinstance(v, dict):
                    lines.append("    %s:" % k)
                    for k2, v2 in v.items():
                        if isinstance(v2, dict):
                            lines.append("      %s: %s" % (k2, json.dumps(v2, ensure_ascii=False)))
                        else:
                            lines.append("      %s: %s" % (k2, json.dumps(v2, ensure_ascii=False) if isinstance(v2, str) else v2))
                else:
                    lines.append("    %s: %s" % (k, json.dumps(str(v), ensure_ascii=False)))
        return "\n".join(lines) + "\n"


    def import_local_nodes_dialog(self):
        """从本地文件导入节点：支持 URI 订阅、Clash、V2Ray/sing-box JSON、Surge/Loon。"""
        if getattr(self, "_importing_local", False):
            self.log("正在导入本地文件，请稍候...")
            return
        self._importing_local = True
        try:
            self._import_local_nodes_dialog_impl()
        finally:
            self._importing_local = False

    def _import_local_nodes_dialog_impl(self):
        try:
            from tkinter import filedialog
        except Exception:
            self.log("无法打开文件对话框")
            return
        # 支持一次多选；每个文件按文件名自动成组
        paths = filedialog.askopenfilenames(
            title="导入本地节点文件（可多选）",
            filetypes=[
                ("节点/订阅文件", "*.txt *.yaml *.yml *.json *.conf *.list *.ini"),
                ("全部文件", "*.*"),
            ],
        )
        if not paths:
            return
        if isinstance(paths, str):
            paths = (paths,)
        all_new = []
        group_names = []
        total_parsed = 0
        for path in paths:
            try:
                raw = Path(path).read_text(encoding="utf-8", errors="ignore")
            except Exception as e:
                self.log("读取失败 %s：%s" % (Path(path).name, e))
                continue
            nodes = parse_nodes_any(raw)
            if not nodes:
                try:
                    nodes = parse_subscription_content(raw)
                except Exception:
                    nodes = []
            if not nodes:
                self.log("未能解析：%s" % Path(path).name)
                continue
            group_name = normalize_group_name(Path(path).stem[:24], local=True)
            for n in nodes:
                if isinstance(n, dict):
                    n["_group"] = group_name
                    n["group"] = group_name
                    n["from_local"] = True
            all_new.extend(nodes)
            group_names.append(group_name)
            total_parsed += len(nodes)
            self.log("文件「%s」→ %d 个节点（组：%s）" % (Path(path).name, len(nodes), group_name))
        if not all_new:
            self.log("未能从所选文件解析出任何节点")
            return
        merged = self.merge_nodes_with_dup_policy(list(self.nodes or []), all_new, context="本地导入")
        if merged is None:
            return
        self.nodes = merged
        self.group_nodes_by_sub = True
        focus_g = group_names[-1] if group_names else None
        try:
            if not hasattr(self, "_collapsed_groups") or not isinstance(self._collapsed_groups, set):
                self._collapsed_groups = set()
            for n in self.nodes or []:
                if isinstance(n, dict):
                    gg = (n.get("_group") or n.get("group") or "").strip()
                    if gg and gg != focus_g:
                        self._collapsed_groups.add(gg)
            if focus_g:
                self._collapsed_groups.discard(focus_g)
                self._selected_group_view = focus_g
                self._active_test_group = focus_g
        except Exception:
            pass
        self.refresh_node_list(keep_selection=False)
        self.save_settings()
        self.log(
            "本地导入完成：%d 个文件，共 %d 个节点；分组：%s"
            % (len(group_names), total_parsed, "、".join(group_names[:8]) + ("…" if len(group_names) > 8 else ""))
        )

    def import_config_dialog(self):
        """导入：与导出对称，可选 URI列表 / Clash YAML / 软件备份JSON。"""
        win = ctk.CTkToplevel(self)
        win.title("导入节点与设置")
        win.geometry("400x300")
        win.transient(self)
        try:
            win.grab_set()
        except Exception:
            pass
        ctk.CTkLabel(win, text="选择导入格式", font=("Microsoft YaHei UI", 15, "bold")).pack(
            anchor="w", padx=18, pady=(16, 8)
        )
        fmt_var = ctk.StringVar(value="URI 节点列表 (.txt)")
        options = [
            "URI 节点列表 (.txt)",
            "Clash / Mihomo proxies (.yaml)",
            "软件备份 JSON（节点+设置）",
        ]
        box = ctk.CTkComboBox(win, values=options, variable=fmt_var, width=340, state="readonly")
        box.pack(padx=18, pady=6)
        ctk.CTkLabel(
            win,
            text="URI：vmess/vless/trojan/ss 等链接文本\nClash：其他客户端导出的 proxies YAML\n备份 JSON：本软件完整恢复（覆盖当前设置）",
            font=("Microsoft YaHei UI", 11),
            text_color=("gray40", "gray60"),
            justify="left",
        ).pack(anchor="w", padx=18, pady=8)

        def do_import():
            fmt = fmt_var.get()
            try:
                from tkinter import filedialog
            except Exception:
                self.log("无法打开文件对话框")
                return
            try:
                win.destroy()
            except Exception:
                pass
            # 备份 JSON：完整恢复
            if "备份" in fmt or "JSON" in fmt:
                path = filedialog.askopenfilename(
                    title="导入备份 JSON",
                    filetypes=[("JSON", "*.json"), ("所有文件", "*.*")],
                )
                if not path:
                    return
                try:
                    data = json.loads(Path(path).read_text(encoding="utf-8"))
                    if not isinstance(data, dict):
                        self.log("导入文件格式无效（需要备份 JSON 对象）")
                        return
                    self.settings_path.write_text(
                        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
                    )
                    self.load_settings()
                    self.refresh_node_list(keep_selection=False, resort=False)
                    try:
                        self.refresh_sub_select()
                    except Exception:
                        pass
                    self.log("已导入备份：%s" % path)
                except Exception as e:
                    self.log("导入备份失败：%s" % e)
                return
            # URI / Clash：按节点文件导入（复用本地导入解析）
            if "Clash" in fmt or "yaml" in fmt.lower():
                path = filedialog.askopenfilename(
                    title="导入 Clash YAML",
                    filetypes=[("YAML", "*.yaml *.yml"), ("所有文件", "*.*")],
                )
            else:
                path = filedialog.askopenfilename(
                    title="导入 URI 节点列表",
                    filetypes=[("文本", "*.txt *.list *.conf"), ("所有文件", "*.*")],
                )
            if not path:
                return
            try:
                raw = Path(path).read_text(encoding="utf-8", errors="ignore")
            except Exception as e:
                self.log("读取文件失败：%s" % e)
                return
            try:
                nodes = parse_nodes_any(raw)
            except Exception as e:
                self.log("解析失败：%s" % e)
                return
            if not nodes:
                self.log("未能解析出节点，请确认文件格式与所选导入类型一致")
                return
            group_name = normalize_group_name(Path(path).stem[:24], local=True)
            for n in nodes:
                if isinstance(n, dict):
                    n["_group"] = group_name
                    n["group"] = group_name
                    n["from_local"] = True
            try:
                if hasattr(self, "_merge_imported_nodes"):
                    merged = self._merge_imported_nodes(nodes, group_name)
                else:
                    merged = (list(self.nodes or []) + list(nodes)) if self.nodes else list(nodes)
                if merged is None:
                    return
                self.nodes = merged
                try:
                    self.active_group = group_name
                except Exception:
                    pass
                self.refresh_node_list(keep_selection=False, resort=False)
                try:
                    self.refresh_sub_select()
                except Exception:
                    pass
                try:
                    self.save_settings()
                except Exception:
                    pass
                self.log("导入成功：%s 个节点（组：%s）" % (len(nodes), group_name))
            except Exception as e:
                self.log("导入失败：%s" % e)

        ctk.CTkButton(win, text="选择文件并导入", height=36, command=do_import).pack(
            padx=18, pady=(12, 8), fill="x"
        )
        ctk.CTkButton(win, text="取消", height=32, fg_color=("gray70", "gray40"), command=win.destroy).pack(
            padx=18, pady=(0, 16), fill="x"
        )

    def fetch_rule_set_and_merge(self, url: str, kind: str = "direct"):
        url = (url or "").strip()
        if not url.startswith(("http://", "https://")):
            self.log("规则集 URL 无效")
            return
        try:
            self.log(f"正在拉取规则集：{url}")
            resp = requests.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0 Mobility"})
            resp.raise_for_status()
            domains = []
            for line in (resp.text or "").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or line.startswith("//"):
                    continue
                if line.startswith("domain:"):
                    line = line[7:].strip()
                elif line.startswith("full:"):
                    line = line[5:].strip()
                elif line.startswith("regexp:"):
                    continue
                line = line.split("#")[0].strip()
                if line:
                    domains.append(line)
            if not domains:
                self.log("规则集中未解析到域名")
                return
            attr = {"direct": "routing_extra_direct", "proxy": "routing_extra_proxy", "block": "routing_extra_block"}.get(kind, "routing_extra_direct")
            old = getattr(self, attr, "") or ""
            existing = set(x.strip() for x in old.replace(",", "\n").splitlines() if x.strip())
            added = 0
            for d in domains:
                if d not in existing:
                    existing.add(d)
                    added += 1
            setattr(self, attr, "\n".join(sorted(existing)))
            self.save_settings()
            self.log(f"规则集合并完成：新增 {added}，总计 {len(existing)}（{kind}）")
        except Exception as e:
            self.log(f"拉取规则集失败：{e}")


    def preview_route_decision(self, host: str) -> str:
        """根据当前分流规则粗判 host/IP 走向（直连/代理/拦截）。"""
        host = (host or "").strip().lower()
        if not host:
            return "请输入域名或 IP"
        # IP 判断
        is_ip = False
        try:
            import ipaddress
            ipaddress.ip_address(host.split("/")[0])
            is_ip = True
        except Exception:
            is_ip = False

        def lines(text):
            out = []
            for line in (text or "").replace(",", "\n").splitlines():
                s = line.strip().lower()
                if s and not s.startswith("#"):
                    out.append(s.lstrip("."))
            return out

        def match_domain(h, rules):
            for r in rules:
                rr = r.lstrip(".")
                if h == rr or h.endswith("." + rr) or h.endswith(rr):
                    return r
            return None

        def match_ip(h, rules):
            try:
                import ipaddress
                addr = ipaddress.ip_address(h.split("/")[0])
            except Exception:
                return None
            for r in rules:
                try:
                    if "/" in r:
                        if addr in ipaddress.ip_network(r, strict=False):
                            return r
                    elif str(addr) == r:
                        return r
                except Exception:
                    if h == r:
                        return r
            return None

        block = lines(getattr(self, "routing_extra_block", ""))
        d_dom = lines(getattr(self, "routing_extra_direct", "")) + lines(getattr(self, "direct_domains", ""))
        p_dom = lines(getattr(self, "routing_extra_proxy", "")) + lines(getattr(self, "proxy_domains", ""))
        d_ip = lines(getattr(self, "routing_extra_ip_direct", ""))
        p_ip = lines(getattr(self, "routing_extra_ip_proxy", ""))
        mode = getattr(self, "proxy_mode", None) or "规则模式"

        if is_ip:
            m = match_ip(host, block)
            if m:
                return "拦截（命中黑名单 IP：%s）" % m
            m = match_ip(host, d_ip)
            if m:
                return "直连（命中直连 IP：%s）" % m
            m = match_ip(host, p_ip)
            if m:
                return "代理（命中代理 IP：%s）" % m
        else:
            m = match_domain(host, block)
            if m:
                return "拦截（命中黑名单：%s）" % m
            m = match_domain(host, d_dom)
            if m:
                return "直连（命中直连域名：%s）" % m
            m = match_domain(host, p_dom)
            if m:
                return "代理（命中代理域名：%s）" % m

        if "直连" in str(mode):
            return "直连（当前为直连模式）"
        if "全局" in str(mode):
            return "代理（当前为全局模式）"
        # 规则模式默认：常见国内后缀直连，其余代理（与内置规则大致一致）
        if not is_ip:
            for suf in (".cn", ".中国", ".公司", ".网络"):
                if host.endswith(suf):
                    return "直连（规则模式默认：国内后缀 %s）" % suf
        return "代理（规则模式默认：未命中自定义规则）"

    def diagnose_start_failure(self, core_name: str = "", err_text: str = "") -> str:
        """启动失败一键诊断摘要。"""
        lines = ["---------- 启动失败诊断 ----------"]
        core_name = (core_name or getattr(self, "proxy_core", "") or "").strip()
        err_text = (err_text or "")[:800]
        # 核心文件
        try:
            base = Path(getattr(self, "base_dir", Path(".")))
            core_dir = base / "core"
            mapping = {
                "Xray": "xray.exe",
                "sing-box": "sing-box.exe",
                "Mihomo": "mihomo.exe",
            }
            for k, fn in mapping.items():
                fp = core_dir / fn
                lines.append("%s：%s" % (fn, "存在" if fp.is_file() else "缺失"))
        except Exception as e:
            lines.append("检查核心文件失败：%s" % e)
        # 端口占用
        for label, attr, default in (
            ("SOCKS", "socks_port", 10808),
            ("HTTP", "http_port", 10809),
        ):
            try:
                port = int(getattr(self, attr, None) or default)
            except Exception:
                port = default
            busy = False
            try:
                import socket
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(0.3)
                busy = s.connect_ex(("127.0.0.1", port)) == 0
                s.close()
            except Exception:
                pass
            lines.append("%s 端口 %s：%s" % (label, port, "被占用" if busy else "空闲"))
        if err_text:
            low = err_text.lower()
            if "only one usage" in low or "address already in use" in low or "bind" in low:
                lines.append("提示：端口被占用，请更换本地端口或结束占用进程后重试")
            if "access is denied" in low or "permission" in low or "管理员" in err_text:
                lines.append("提示：可能需要管理员权限（TUN/网卡相关）")
            if "cannot find" in low or "no such file" in low or "缺失" in err_text:
                lines.append("提示：核心或依赖文件缺失，请用「更新核心」重装")
            lines.append("错误摘录：%s" % err_text.replace("\n", " ")[:240])
        # 配置是否存在
        try:
            cfg = Path(getattr(self, "base_dir", Path("."))) / "core" / "config.json"
            lines.append("配置文件：%s" % ("存在" if cfg.is_file() else "未生成"))
        except Exception:
            pass
        text = "\n".join(lines)
        try:
            self.log(text)
        except Exception:
            pass
        return text

    def notify(self, title: str, body: str = ""):
        """可选系统通知（默认关闭）。"""
        if not getattr(self, "notify_enabled", False):
            return
        title = str(title or "Mobility")[:80]
        body = str(body or "")[:160]
        try:
            # Windows 气泡：powershell 非阻塞
            import subprocess
            ps = (
                "powershell -NoProfile -WindowStyle Hidden -Command \""
                "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null; "
                # 简化：用 balloon tip via systray 不可靠，退回 log
                "\""
            )
            # 更稳妥：仅在托盘提示文字
            if getattr(self, "tray_icon", None) is not None:
                try:
                    self.tray_icon.title = "%s - %s" % (title, body[:40])
                except Exception:
                    pass
            self.log("通知：%s %s" % (title, body))
        except Exception:
            try:
                self.log("通知：%s %s" % (title, body))
            except Exception:
                pass

    def edit_node_note_dialog(self, node=None):
        node = node or getattr(self, "current_node", None) or getattr(self, "_pending_node", None)
        if not node:
            self.log("请先选择节点再编辑备注/标签")
            return
        win = ctk.CTkToplevel(self)
        win.title("节点备注与标签")
        win.geometry("420x260")
        win.transient(self)
        try:
            win.grab_set()
        except Exception:
            pass
        ctk.CTkLabel(win, text=str(node.get("name") or "")[:60], font=("Microsoft YaHei UI", 13, "bold")).pack(
            anchor="w", padx=16, pady=(12, 6)
        )
        ctk.CTkLabel(win, text="备注").pack(anchor="w", padx=16)
        note_e = ctk.CTkEntry(win, height=32)
        note_e.pack(fill="x", padx=16, pady=4)
        note_e.insert(0, str(node.get("note") or node.get("remark") or ""))
        ctk.CTkLabel(win, text="标签（逗号分隔）").pack(anchor="w", padx=16, pady=(8, 0))
        tags_e = ctk.CTkEntry(win, height=32)
        tags_e.pack(fill="x", padx=16, pady=4)
        tags0 = node.get("tags") or ""
        if isinstance(tags0, (list, tuple)):
            tags0 = ",".join(str(x) for x in tags0)
        tags_e.insert(0, str(tags0))

        def ok():
            node["note"] = note_e.get().strip()
            raw = tags_e.get().strip()
            node["tags"] = [x.strip() for x in raw.replace("，", ",").split(",") if x.strip()]
            try:
                self.save_settings()
            except Exception:
                pass
            try:
                self.refresh_node_list(keep_selection=True, resort=False)
            except Exception:
                pass
            self.log("操作：已保存节点备注/标签")
            try:
                win.destroy()
            except Exception:
                pass

        bf = ctk.CTkFrame(win, fg_color="transparent")
        bf.pack(fill="x", padx=16, pady=16)
        ctk.CTkButton(bf, text="保存", width=90, command=ok).pack(side="right", padx=4)
        ctk.CTkButton(bf, text="取消", width=90, command=win.destroy).pack(side="right")


    def open_policy_group_dialog(self):
        win = ctk.CTkToplevel(self)
        win.title("策略组")
        win.geometry("460x400")
        try:
            win.transient(self)
            win.grab_set()
        except Exception:
            pass
        self._dialog_set_icon(win)
        ctk.CTkLabel(win, text="策略组", font=("Microsoft YaHei UI", 16, "bold")).pack(anchor="w", padx=16, pady=(12, 4))
        ctk.CTkLabel(
            win,
            text="分组与节点均为下拉选择；点「加入」添加成员。",
            font=("Microsoft YaHei UI", 11),
            text_color=("gray40", "gray60"),
        ).pack(anchor="w", padx=16)
        form = ctk.CTkFrame(win, fg_color="transparent")
        form.pack(fill="both", expand=True, padx=16)
        row = ctk.CTkFrame(form, fg_color="transparent")
        row.pack(fill="x", pady=4)
        ctk.CTkLabel(row, text="组名", width=72, anchor="w").pack(side="left")
        name_e = ctk.CTkEntry(row, width=260)
        name_e.pack(side="left", padx=6)
        name_e.insert(0, "策略组1")
        row2 = ctk.CTkFrame(form, fg_color="transparent")
        row2.pack(fill="x", pady=4)
        ctk.CTkLabel(row2, text="策略", width=72, anchor="w").pack(side="left")
        strat = self._compact_combo(row2, ["最低延迟", "故障转移", "轮询"], width=160, height=6, current="最低延迟")
        strat.pack(side="left", padx=6)
        groups = list(self._list_node_groups() or []) or ["全部"]
        row3 = ctk.CTkFrame(form, fg_color="transparent")
        row3.pack(fill="x", pady=4)
        ctk.CTkLabel(row3, text="来源分组", width=72, anchor="w").pack(side="left")
        src_g = self._compact_combo(row3, groups, width=260, height=10, current=groups[0])
        src_g.pack(side="left", padx=6)
        row4 = ctk.CTkFrame(form, fg_color="transparent")
        row4.pack(fill="x", pady=4)
        ctk.CTkLabel(row4, text="选择节点", width=72, anchor="w").pack(side="left")
        key_by_name = {}

        def rebuild_names():
            key_by_name.clear()
            items = []
            for n in self._nodes_in_group(src_g.get()):
                label = self._node_label_short(n)
                try:
                    key = node_key(n)
                except Exception:
                    key = label
                try:
                    lat = n.get("latency")
                    lat = int(lat) if lat is not None else None
                except Exception:
                    lat = None
                if lat is not None and lat >= 0:
                    show = "%s  ·  %dms" % (label, lat)
                    sk = (0, lat, label.lower())
                else:
                    show = "%s  ·  超时" % label
                    sk = (1, 999999, label.lower())
                items.append((sk, show, key))
            items.sort(key=lambda x: x[0])
            names = []
            for _sk, show, key in items:
                base, idx = show, 1
                while show in key_by_name:
                    show = "%s (%d)" % (base, idx)
                    idx += 1
                names.append(show)
                key_by_name[show] = key
            return names

        names0 = rebuild_names()
        node_cb = self._compact_combo(row4, names0 or ["（无节点）"], width=260, height=12, current=(names0[0] if names0 else "（无节点）"))
        node_cb.pack(side="left", padx=6)

        def on_src(*_):
            names = rebuild_names()
            node_cb.configure(values=names or ["（无节点）"])
            try:
                node_cb.set(names[0] if names else "（无节点）")
            except Exception:
                pass

        try:
            src_g.bind("<<ComboboxSelected>>", on_src)
        except Exception:
            pass

        member_keys, member_labels = [], []
        ctk.CTkLabel(form, text="已选成员", font=("Microsoft YaHei UI", 12, "bold")).pack(anchor="w", pady=(8, 2))
        mem_box = ctk.CTkTextbox(form, height=90)
        mem_box.pack(fill="x")
        mem_box.configure(state="disabled")

        def refresh_mem():
            mem_box.configure(state="normal")
            mem_box.delete("1.0", "end")
            mem_box.insert("1.0", "\n".join(member_labels) if member_labels else "（空）")
            mem_box.configure(state="disabled")

        def add_member():
            lb = node_cb.get()
            k = key_by_name.get(lb)
            if not k or k in member_keys:
                return
            member_keys.append(k)
            member_labels.append(lb)
            refresh_mem()

        def clear_members():
            member_keys.clear()
            member_labels.clear()
            refresh_mem()

        brow = ctk.CTkFrame(form, fg_color="transparent")
        brow.pack(fill="x", pady=6)
        ctk.CTkButton(brow, text="加入", width=80, command=add_member).pack(side="left", padx=(0, 6))
        ctk.CTkButton(brow, text="清空成员", width=80, command=clear_members).pack(side="left")

        def on_ok():
            name = (name_e.get() or "").strip() or "策略组"
            if not member_keys:
                self.log("操作：策略组未选择成员")
                return
            groups_pg = [g for g in list(getattr(self, "policy_groups", []) or []) if (g.get("name") or "") != name]
            groups_pg.append({"name": name, "keys": list(member_keys), "strategy": strat.get() or "最低延迟"})
            self.policy_groups = groups_pg
            self.active_policy_group = name
            self.save_settings()
            self.log("操作：已保存策略组「%s」（%d 节点）" % (name, len(member_keys)))
            try:
                win.destroy()
            except Exception:
                pass

        bf = ctk.CTkFrame(win, fg_color="transparent")
        bf.pack(fill="x", padx=16, pady=12)
        ctk.CTkButton(bf, text="保存", width=100, fg_color="#2563EB", command=on_ok).pack(side="right", padx=6)
        ctk.CTkButton(bf, text="取消", width=100, command=win.destroy).pack(side="right")


    def _dialog_set_icon(self, win):
        try:
            ico = self.icons_dir / "mobility.ico"
            if ico.exists():
                win.iconbitmap(str(ico))
        except Exception:
            pass

    def _list_node_groups(self):
        order = []
        seen = set()
        for g in list(getattr(self, "_group_order", None) or []):
            g = (g or "").strip()
            if g and g not in seen:
                seen.add(g)
                order.append(g)
        for n in list(self.nodes or []):
            if not isinstance(n, dict):
                continue
            g = (n.get("_group") or n.get("group") or "").strip() or "未分组"
            if g not in seen:
                seen.add(g)
                order.append(g)
        if not order:
            order = ["全部"]
        if "全部" not in order:
            order = ["全部"] + order
        return order

    def _nodes_in_group(self, group_name: str):
        gname = (group_name or "").strip()
        out = []
        for n in list(self.nodes or []):
            if not isinstance(n, dict):
                continue
            if not gname or gname == "全部":
                out.append(n)
                continue
            g = (n.get("_group") or n.get("group") or "").strip() or "未分组"
            if g == gname:
                out.append(n)
        return out

    def _node_label_short(self, n: dict) -> str:
        return (n.get("name") or n.get("address") or "node")[:48]


    def _compact_combo(self, parent, values, width=32, height=12, current=None):
        """系统下拉框。width = 字符列宽（不是像素）。"""
        from tkinter import ttk
        vals = list(values) if values else ["（无）"]
        cols = int(width or 32)
        if cols < 6:
            cols = 6
        if cols > 40:
            cols = 40
        cb = ttk.Combobox(parent, values=vals, state="readonly", height=int(height or 12), width=cols)
        try:
            style = ttk.Style()
            style.configure(
                "Mobility.TCombobox",
                padding=3,
                font=("Microsoft YaHei UI", 10),
            )
            cb.configure(style="Mobility.TCombobox")
        except Exception:
            pass
        try:
            if current and current in vals:
                cb.set(current)
            else:
                cb.set(vals[0])
        except Exception:
            try:
                cb.current(0)
            except Exception:
                pass
        return cb

    def open_chain_proxy_dialog(self):
        win = ctk.CTkToplevel(self)
        win.title("链式代理")
        # 加高保证底部按钮完整可见
        win.geometry("480x360")
        try:
            win.minsize(460, 340)
            win.transient(self)
            win.grab_set()
        except Exception:
            pass
        self._dialog_set_icon(win)

        body = ctk.CTkFrame(win, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=16, pady=(12, 0))

        ctk.CTkLabel(body, text="链式代理", font=("Microsoft YaHei UI", 16, "bold")).pack(anchor="w")
        ctk.CTkLabel(
            body,
            text="本机 → 前置 → 落地。节点按延迟排序。",
            font=("Microsoft YaHei UI", 11),
            text_color=("gray40", "gray60"),
        ).pack(anchor="w", pady=(2, 8))

        ch = dict(getattr(self, "chain_proxy", {}) or {})
        en_var = ctk.BooleanVar(value=bool(ch.get("enabled")))
        sw_row = ctk.CTkFrame(body, fg_color="transparent")
        sw_row.pack(fill="x", pady=(0, 10))
        ctk.CTkLabel(sw_row, text="启用链式代理", font=("Microsoft YaHei UI", 12)).pack(side="left")
        ctk.CTkSwitch(sw_row, text="", variable=en_var, width=42).pack(side="left", padx=(12, 0))

        raw_groups = list(self._list_node_groups() or []) or ["全部"]

        def ellipsis_mid(s, max_len):
            s = str(s or "").strip()
            if len(s) <= max_len:
                return s
            if max_len < 5:
                return s[:max_len]
            head = max(2, (max_len - 1) // 2)
            tail = max_len - 1 - head
            return s[:head] + "…" + s[-tail:]

        # 分组下拉显示名（过长头…尾），映射回真实组名
        g_show_to_real = {}
        g_shows = []
        for g in raw_groups:
            show = ellipsis_mid(g, 10)
            base, idx = show, 1
            while show in g_show_to_real:
                show = ellipsis_mid(g, 8) + str(idx)
                idx += 1
            g_show_to_real[show] = g
            g_shows.append(show)

        def fmt_node_label(n):
            name = str(n.get("name") or n.get("address") or "node").strip()
            name = ellipsis_mid(name, 20)
            try:
                lat = n.get("latency")
                lat = int(lat) if lat is not None else None
            except Exception:
                lat = None
            if lat is not None and lat >= 0:
                show = "%s · %dms" % (name, lat)
                sk = (0, lat, name.lower())
            else:
                show = "%s · 超时" % name
                sk = (1, 999999, name.lower())
            # 整串再限制约 28 字符可视宽度
            if len(show) > 28:
                show = ellipsis_mid(show, 28)
            return show, sk

        def build_node_maps(gname_real):
            items = []
            for n in self._nodes_in_group(gname_real):
                show, sort_key = fmt_node_label(n)
                try:
                    key = node_key(n)
                except Exception:
                    key = show
                items.append((sort_key, show, key))
            items.sort(key=lambda x: x[0])
            names, key_by_name = [], {}
            for _sk, show, key in items:
                base, idx = show, 1
                while show in key_by_name:
                    show = "%s(%d)" % (base[:24], idx)
                    idx += 1
                names.append(show)
                key_by_name[show] = key
            return names, key_by_name

        def add_node_block(title, key_attr):
            ctk.CTkLabel(body, text=title, font=("Microsoft YaHei UI", 12, "bold")).pack(anchor="w", pady=(2, 4))
            row = ctk.CTkFrame(body, fg_color="transparent")
            row.pack(fill="x", pady=(0, 8))
            ctk.CTkLabel(row, text="分组", width=32, anchor="w").pack(side="left")
            g_cb = self._compact_combo(row, g_shows, width=10, height=10, current=g_shows[0])
            g_cb.pack(side="left", padx=(2, 10))
            ctk.CTkLabel(row, text="节点", width=32, anchor="w").pack(side="left")

            def real_g():
                return g_show_to_real.get(g_cb.get(), g_cb.get())

            names, keys = build_node_maps(real_g())
            pick = names[0] if names else "（无节点）"
            want = ch.get(key_attr) or ""
            if key_attr == "exit_key" and not want:
                try:
                    cn = getattr(self, "current_node", None)
                    if cn:
                        want = node_key(cn)
                except Exception:
                    pass
            for lb, k in keys.items():
                if k == want:
                    pick = lb
                    break
            n_cb = self._compact_combo(row, names or ["（无节点）"], width=28, height=12, current=pick)
            n_cb.pack(side="left", padx=(2, 0))

            def on_g(*_a, _g=g_cb, _n=n_cb, _keys=keys):
                nm, ks = build_node_maps(g_show_to_real.get(_g.get(), _g.get()))
                _keys.clear()
                _keys.update(ks)
                _n.configure(values=nm or ["（无节点）"])
                try:
                    _n.set(nm[0] if nm else "（无节点）")
                except Exception:
                    pass

            try:
                g_cb.bind("<<ComboboxSelected>>", on_g)
            except Exception:
                pass
            return keys, n_cb

        pre_keys, pre_n = add_node_block("前置节点", "pre_key")
        exit_keys, exit_n = add_node_block("落地节点（出口）", "exit_key")

        ctk.CTkLabel(
            body,
            text="开启后在底部状态栏显示链式信息。",
            font=("Microsoft YaHei UI", 11),
            text_color=("gray40", "gray60"),
        ).pack(anchor="w", pady=(4, 0))

        def on_ok():
            pk = pre_keys.get(pre_n.get()) if pre_n.get() != "（无节点）" else None
            ek2 = exit_keys.get(exit_n.get()) if exit_n.get() != "（无节点）" else None
            self.chain_proxy = {
                "enabled": bool(en_var.get()),
                "pre_key": pk,
                "exit_key": ek2,
            }
            if en_var.get() and ek2:
                for n in list(self.nodes or []):
                    try:
                        if node_key(n) == ek2:
                            self._sync_ui_to_node(
                                n,
                                "出口已同步为：%s（与节点栏一致）" % ((n.get("name") or "")[:40]),
                            )
                            break
                    except Exception:
                        pass
            elif not en_var.get():
                try:
                    cn = getattr(self, "current_node", None)
                    if cn:
                        self.current_label.configure(text=self._short_node_text(cn))
                except Exception:
                    pass
            self.save_settings()
            try:
                self.refresh_status_bar()
            except Exception:
                pass
            if en_var.get():
                self.log("操作：链式开启 — 状态栏显示前置→出口")
            else:
                self.log("操作：链式代理已关闭")
            try:
                if en_var.get() and getattr(self, "is_running", False):
                    self.log("操作：链式已变更，正在热切换…")
                    Thread(target=self._restart_proxy_quick, daemon=True).start()
            except Exception:
                pass
            try:
                win.destroy()
            except Exception:
                pass

        # 底部按钮固定高度区域，避免被裁切
        bf = ctk.CTkFrame(win, fg_color="transparent", height=52)
        bf.pack(side="bottom", fill="x", padx=16, pady=12)
        bf.pack_propagate(False)
        ctk.CTkButton(bf, text="保存", width=96, height=32, fg_color="#2563EB", command=on_ok).pack(side="right", padx=(8, 0), pady=8)
        ctk.CTkButton(bf, text="取消", width=96, height=32, command=win.destroy).pack(side="right", pady=8)


    def open_custom_config_dialog(self):
        win = ctk.CTkToplevel(self)
        win.title("自定义配置"); win.geometry("560x520")
        try:
            win.transient(self)
            win.grab_set()
        except Exception:
            pass
        self._dialog_set_icon(win)
        ctk.CTkLabel(win, text="自定义配置", font=("Microsoft YaHei UI", 16, "bold")).pack(anchor="w", padx=16, pady=(14, 4))
        ctk.CTkLabel(win, text="粘贴 JSON（Xray/sing-box）或 YAML（Mihomo）片段，将深度合并到生成配置。", font=("Microsoft YaHei UI", 11), text_color=("gray40", "gray60")).pack(anchor="w", padx=16)
        tb = ctk.CTkTextbox(win, height=360); tb.pack(fill="both", expand=True, padx=16, pady=6)
        try: tb.insert("1.0", getattr(self, "custom_config_text", "") or "")
        except Exception: pass
        def on_ok():
            try: self.custom_config_text = tb.get("1.0", "end").strip()
            except Exception: self.custom_config_text = ""
            self.save_settings(); self.log("自定义配置已保存（%d 字符）" % len(self.custom_config_text or ""))
            try: win.destroy()
            except Exception: pass
        bf = ctk.CTkFrame(win, fg_color="transparent"); bf.pack(fill="x", padx=16, pady=12)
        ctk.CTkButton(bf, text="保存", width=100, command=on_ok).pack(side="right", padx=6)
        ctk.CTkButton(bf, text="清空", width=100, command=lambda: tb.delete("1.0", "end")).pack(side="right", padx=6)
        ctk.CTkButton(bf, text="取消", width=100, command=win.destroy).pack(side="right")

    def open_custom_outbound_dialog(self):
        win = ctk.CTkToplevel(self)
        win.title("自定义出站"); win.geometry("480x400")
        try:
            win.transient(self)
            win.grab_set()
        except Exception:
            pass
        self._dialog_set_icon(win)
        ctk.CTkLabel(win, text="自定义出站", font=("Microsoft YaHei UI", 16, "bold")).pack(anchor="w", padx=16, pady=(14, 4))
        form = ctk.CTkFrame(win, fg_color="transparent"); form.pack(fill="x", padx=16, pady=8)
        def row_entry(label, default=""):
            r = ctk.CTkFrame(form, fg_color="transparent"); r.pack(fill="x", pady=4)
            ctk.CTkLabel(r, text=label, width=100, anchor="w").pack(side="left")
            e = ctk.CTkEntry(r, width=280); e.pack(side="left", padx=6)
            if default: e.insert(0, default)
            return e
        tag_e = row_entry("标签 tag", "custom-out")
        type_r = ctk.CTkFrame(form, fg_color="transparent"); type_r.pack(fill="x", pady=4)
        ctk.CTkLabel(type_r, text="类型", width=100, anchor="w").pack(side="left")
        type_cb = ctk.CTkComboBox(type_r, values=["freedom", "blackhole", "dns", "socks", "http"], width=180, state="readonly")
        type_cb.set("freedom"); type_cb.pack(side="left", padx=6)
        server_e = row_entry("服务器(可选)"); port_e = row_entry("端口(可选)")
        user_e = row_entry("用户(可选)"); pass_e = row_entry("密码(可选)")
        def on_ok():
            tag = (tag_e.get() or "").strip() or "custom-out"
            typ = (type_cb.get() or "freedom").strip()
            item = {"tag": tag, "type": typ}
            if server_e.get().strip(): item["server"] = server_e.get().strip()
            if port_e.get().strip():
                try: item["port"] = int(port_e.get().strip())
                except Exception: item["port"] = port_e.get().strip()
            if user_e.get().strip(): item["user"] = user_e.get().strip()
            if pass_e.get().strip(): item["pass"] = pass_e.get().strip()
            outs = [o for o in list(getattr(self, "custom_outbounds", []) or []) if (o.get("tag") or "") != tag]
            outs.append(item); self.custom_outbounds = outs
            self.save_settings(); self.log("已添加自定义出站 tag=%s type=%s" % (tag, typ))
            try: win.destroy()
            except Exception: pass
        bf = ctk.CTkFrame(win, fg_color="transparent"); bf.pack(fill="x", padx=16, pady=12)
        ctk.CTkButton(bf, text="保存", width=100, command=on_ok).pack(side="right", padx=6)
        ctk.CTkButton(bf, text="取消", width=100, command=win.destroy).pack(side="right")

    def _merge_custom_config(self, cfg: dict) -> dict:
        text = (getattr(self, "custom_config_text", None) or "").strip()
        if not text or not isinstance(cfg, dict):
            return cfg
        extra = None
        try:
            import json as _json
            extra = _json.loads(text)
        except Exception:
            try:
                import yaml as _yaml  # type: ignore
                extra = _yaml.safe_load(text)
            except Exception:
                try: self.log("自定义配置解析失败，已忽略")
                except Exception: pass
                return cfg
        if not isinstance(extra, dict):
            return cfg
        def deep_merge(a, b):
            if not isinstance(a, dict) or not isinstance(b, dict):
                return b
            out = dict(a)
            for k, v in b.items():
                if k in out and isinstance(out[k], dict) and isinstance(v, dict):
                    out[k] = deep_merge(out[k], v)
                elif k in out and isinstance(out[k], list) and isinstance(v, list):
                    out[k] = list(out[k]) + list(v)
                else:
                    out[k] = v
            return out
        try:
            return deep_merge(cfg, extra)
        except Exception:
            return cfg

    def _append_custom_outbounds_xray(self, outbounds: list) -> list:
        outs = list(outbounds or [])
        for item in list(getattr(self, "custom_outbounds", []) or []):
            if not isinstance(item, dict):
                continue
            tag = item.get("tag") or "custom-out"
            typ = (item.get("type") or "freedom").lower()
            if typ == "freedom":
                outs.append({"tag": tag, "protocol": "freedom", "settings": {}})
            elif typ == "blackhole":
                outs.append({"tag": tag, "protocol": "blackhole", "settings": {}})
            elif typ == "dns":
                outs.append({"tag": tag, "protocol": "dns", "settings": {}})
            elif typ in ("socks", "http"):
                server = item.get("server") or "127.0.0.1"
                port = int(item.get("port") or (1080 if typ == "socks" else 8080))
                users = []
                if item.get("user"):
                    users = [{"user": item.get("user"), "pass": item.get("pass") or ""}]
                srv = {"address": server, "port": port}
                if users: srv["users"] = users
                outs.append({"tag": tag, "protocol": typ, "settings": {"servers": [srv]}})
        return outs

    def _resolve_chain_pre_node(self):
        ch = dict(getattr(self, "chain_proxy", {}) or {})
        if not ch.get("enabled"):
            return None
        key = ch.get("pre_key") or ""
        if not key:
            return None
        for n in list(self.nodes or []):
            try:
                if node_key(n) == key:
                    return n
            except Exception:
                continue
        return None

    def _resolve_chain_exit_node(self):
        ch = dict(getattr(self, "chain_proxy", {}) or {})
        if not ch.get("enabled"):
            return None
        key = ch.get("exit_key") or ""
        if not key:
            return None
        for n in list(self.nodes or []):
            try:
                if node_key(n) == key:
                    return n
            except Exception:
                continue
        return None

    def _sync_ui_to_node(self, node: dict, reason: str = ""):
        """把节点栏选中/顶栏与指定节点对齐。"""
        if not isinstance(node, dict):
            return
        try:
            self.current_node = node
            self._pending_node = node
            self._selected_label = node.get("_label") or node.get("name")
            self._pending_label = self._selected_label
            try:
                self._pending_key = node_key(node)
            except Exception:
                pass
            try:
                self.current_label.configure(text=self._short_node_text(node))
            except Exception:
                try:
                    self.current_label.configure(text=self._short_node_text(node))
                except Exception:
                    pass
            try:
                self._paint_node_buttons()
            except Exception:
                pass
            if reason:
                self.log("操作：%s" % reason)
        except Exception:
            pass

    def _chain_status_text(self, node: dict = None) -> str:
        """顶栏状态：链式开启时显示 前置→出口。"""
        ch = dict(getattr(self, "chain_proxy", {}) or {})
        if not ch.get("enabled"):
            return self._short_node_text(node or getattr(self, "current_node", None) or {})
        pre = self._resolve_chain_pre_node()
        exit_n = node or self._resolve_chain_exit_node() or getattr(self, "current_node", None)
        pre_name = (pre.get("name") if isinstance(pre, dict) else None) or "?"
        exit_name = (exit_n.get("name") if isinstance(exit_n, dict) else None) or "?"
        def short(s):
            s = str(s)
            return (s[:10] + "…") if len(s) > 11 else s
        return "链式：%s → %s" % (short(pre_name), short(exit_name))

    def _apply_node_as_chain_exit(self, node: dict, restart_if_running: bool = True):
        """节点栏选中 → 若链式开启则同步为落地出口。"""
        if not isinstance(node, dict):
            return
        ch = dict(getattr(self, "chain_proxy", {}) or {})
        if not ch.get("enabled"):
            return
        try:
            ek = node_key(node)
        except Exception:
            return
        pk = ch.get("pre_key") or ""
        if pk and pk == ek:
            self.log("操作：该节点已是前置，不能同时作为落地；请另选出口")
            return
        ch["exit_key"] = ek
        self.chain_proxy = ch
        try:
            self.save_settings()
        except Exception:
            pass
        self._sync_ui_to_node(node, "链式出口已同步为：%s" % ((node.get("name") or "")[:40]))
        if restart_if_running and getattr(self, "is_running", False):
            try:
                self.log("操作：出口变更，正在热切换…")
                Thread(target=self._restart_proxy_quick, daemon=True).start()
            except Exception:
                pass


    def _apply_policy_group_node(self, node: dict) -> dict:
        name = (getattr(self, "active_policy_group", None) or "").strip()
        if not name:
            return node
        g = None
        for x in list(getattr(self, "policy_groups", []) or []):
            if (x.get("name") or "") == name:
                g = x; break
        if not g:
            return node
        keys = set(g.get("keys") or [])
        members = []
        for n in list(self.nodes or []):
            try:
                if node_key(n) in keys:
                    members.append(n)
            except Exception:
                pass
        if not members:
            return node
        strat = g.get("strategy") or "最低延迟"
        if strat == "轮询":
            idx = int(getattr(self, "_policy_rr_index", 0) or 0) % len(members)
            self._policy_rr_index = idx + 1
            pick = members[idx]
        elif strat == "故障转移":
            pick = None
            for n in members:
                lat = n.get("latency")
                if isinstance(lat, (int, float)) and 0 <= lat < 100000:
                    pick = n; break
            pick = pick or members[0]
        else:
            def lat_key(n):
                lat = n.get("latency")
                return lat if isinstance(lat, (int, float)) and lat >= 0 else 10**9
            pick = sorted(members, key=lat_key)[0]
        try:
            self.log("策略组「%s」选用：%s" % (name, (pick.get("name") or "")[:40]))
        except Exception:
            pass
        return pick

    def open_routing_dialog(self):
        """路由与分流增强设置。"""
        win = ctk.CTkToplevel(self)
        win.title("路由与分流设置")
        try:
            sh = int(win.winfo_screenheight() or 900)
            win.geometry("560x%d" % min(740, max(480, sh - 80)))
        except Exception:
            win.geometry("560x640")
        win.transient(self)
        try:
            win.grab_set()
        except Exception:
            pass

        ctk.CTkLabel(win, text="路由与分流设置", font=("Microsoft YaHei UI", 16, "bold")).pack(
            anchor="w", padx=20, pady=(16, 6)
        )
        ctk.CTkLabel(
            win,
            text="统一管理直连 / 代理 / 拦截域名（每行一条或逗号分隔）。\n保存后重新启动代理生效。",
            font=("Microsoft YaHei UI", 11),
            text_color=("gray40", "gray60"),
            justify="left",
        ).pack(anchor="w", padx=20, pady=(0, 8))

        form = ctk.CTkScrollableFrame(win, fg_color="transparent")
        form.pack(fill="both", expand=True, padx=20, pady=(0, 4))

        def box(title, default):
            ctk.CTkLabel(form, text=title, font=("Microsoft YaHei UI", 12, "bold")).pack(anchor="w", pady=(8, 2))
            tb = ctk.CTkTextbox(form, height=90)
            tb.pack(fill="x")
            if default:
                tb.insert("1.0", default)
            return tb

        d0 = (getattr(self, "routing_extra_direct", "") or "").strip()
        p0 = (getattr(self, "routing_extra_proxy", "") or "").strip()
        dd = (getattr(self, "direct_domains", "") or "").strip()
        pd = (getattr(self, "proxy_domains", "") or "").strip()
        if dd and dd not in d0:
            d0 = (d0 + "\n" + dd.replace(",", "\n")).strip() if d0 else dd.replace(",", "\n")
        if pd and pd not in p0:
            p0 = (p0 + "\n" + pd.replace(",", "\n")).strip() if p0 else pd.replace(",", "\n")

        tb_direct = box("强制直连（含原直连域名）", d0)
        tb_proxy = box("强制代理（含原代理域名）", p0)
        tb_block = box("拦截（黑名单）", getattr(self, "routing_extra_block", "") or "")
        tb_ip_d = box("强制直连 IP/CIDR", getattr(self, "routing_extra_ip_direct", "") or "")
        tb_ip_p = box("强制代理 IP/CIDR", getattr(self, "routing_extra_ip_proxy", "") or "")
        tb_proc_d = box("进程直连（每行一个进程名，如 telegram.exe）", getattr(self, "routing_process_direct", "") or "")
        tb_proc_p = box("进程代理（每行一个进程名）", getattr(self, "routing_process_proxy", "") or "")


        ie = ctk.CTkFrame(form, fg_color="transparent")
        ie.pack(fill="x", pady=(6, 2))

        def export_rules():
            try:
                from tkinter import filedialog
                path = filedialog.asksaveasfilename(
                    title="导出分流规则", defaultextension=".json",
                    initialfile="Mobility-rules.json",
                    filetypes=[("JSON", "*.json")],
                )
                if not path:
                    return
                payload = {
                    "routing_extra_direct": tb_direct.get("1.0", "end").strip(),
                    "routing_extra_proxy": tb_proxy.get("1.0", "end").strip(),
                    "routing_extra_block": tb_block.get("1.0", "end").strip(),
                    "routing_extra_ip_direct": tb_ip_d.get("1.0", "end").strip(),
                    "routing_extra_ip_proxy": tb_ip_p.get("1.0", "end").strip(),
                }
                Path(path).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
                self.log("已导出分流规则：" + path)
            except Exception as e:
                self.log("导出规则失败：%s" % e)

        def import_rules():
            try:
                from tkinter import filedialog
                path = filedialog.askopenfilename(title="导入分流规则", filetypes=[("JSON", "*.json")])
                if not path:
                    return
                data = json.loads(Path(path).read_text(encoding="utf-8"))
                mapping = (
                    (tb_direct, "routing_extra_direct"),
                    (tb_proxy, "routing_extra_proxy"),
                    (tb_block, "routing_extra_block"),
                    (tb_ip_d, "routing_extra_ip_direct"),
                    (tb_ip_p, "routing_extra_ip_proxy"),
                )
                for tb, key in mapping:
                    if key in data:
                        tb.delete("1.0", "end")
                        tb.insert("1.0", data.get(key) or "")
                self.log("已导入分流规则：" + path)
            except Exception as e:
                self.log("导入规则失败：%s" % e)

        ctk.CTkButton(ie, text="导出规则 JSON", width=110, command=export_rules).pack(side="left", padx=(0, 6))
        ctk.CTkButton(ie, text="导入规则 JSON", width=110, command=import_rules).pack(side="left")

        ctk.CTkLabel(form, text="从 URL 更新规则集", font=("Microsoft YaHei UI", 12, "bold")).pack(anchor="w", pady=(10, 2))
        ru = ctk.CTkFrame(form, fg_color="transparent")
        ru.pack(fill="x", pady=4)
        rule_url_entry = ctk.CTkEntry(ru, height=30, placeholder_text="规则列表 URL（每行一个域名）")
        rule_url_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        kind_cb = ctk.CTkComboBox(ru, width=90, values=["direct", "proxy", "block"], state="readonly")
        kind_cb.set("direct")
        kind_cb.pack(side="left", padx=4)

        def do_fetch_rules():
            u = rule_url_entry.get().strip()
            k = kind_cb.get() or "direct"
            def _run():
                self.fetch_rule_set_and_merge(u, k)
                def _ui():
                    try:
                        if k == "direct":
                            tb_direct.delete("1.0", "end")
                            tb_direct.insert("1.0", getattr(self, "routing_extra_direct", "") or "")
                        elif k == "proxy":
                            tb_proxy.delete("1.0", "end")
                            tb_proxy.insert("1.0", getattr(self, "routing_extra_proxy", "") or "")
                        else:
                            tb_block.delete("1.0", "end")
                            tb_block.insert("1.0", getattr(self, "routing_extra_block", "") or "")
                    except Exception:
                        pass
                self.after(0, _ui)
            Thread(target=_run, daemon=True).start()

        ctk.CTkButton(ru, text="拉取合并", width=88, command=do_fetch_rules).pack(side="left", padx=4)

        def apply_abroad_only():
            self.routing_abroad_only = True
            preset = "\n".join([
                ".cn", "baidu.com", "qq.com", "so.com", "360.cn", "taobao.com",
                "alipay.com", "bilibili.com", "163.com", "zhihu.com", "jd.com",
                "weibo.com", "ifeng.com", "microsoft.com", "apple.com",
            ])
            try:
                tb_direct.delete("1.0", "end")
                tb_direct.insert("1.0", preset)
            except Exception:
                pass

        # 规则预览
        ctk.CTkLabel(form, text="规则预览（输入域名或 IP）", font=("Microsoft YaHei UI", 12, "bold")).pack(anchor="w", pady=(10, 2))
        pv = ctk.CTkFrame(form, fg_color="transparent")
        pv.pack(fill="x", pady=4)
        preview_entry = ctk.CTkEntry(pv, height=30, placeholder_text="例如 www.google.com 或 1.1.1.1")
        preview_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        preview_lbl = ctk.CTkLabel(form, text="结果：—", font=("Microsoft YaHei UI", 12), text_color=("#0F766E", "#5EEAD4"))
        preview_lbl.pack(anchor="w", pady=(2, 4))

        def do_preview():
            # 先用当前文本框内容临时覆盖，便于保存前预览
            self.routing_extra_direct = tb_direct.get("1.0", "end").strip()
            self.routing_extra_proxy = tb_proxy.get("1.0", "end").strip()
            self.routing_extra_block = tb_block.get("1.0", "end").strip()
            self.routing_extra_ip_direct = tb_ip_d.get("1.0", "end").strip()
            self.routing_extra_ip_proxy = tb_ip_p.get("1.0", "end").strip()
            host = preview_entry.get().strip()
            res = self.preview_route_decision(host)
            preview_lbl.configure(text="结果：" + res)
            self.log("操作：规则预览 %s → %s" % (host, res))

        ctk.CTkButton(pv, text="预览", width=72, command=do_preview).pack(side="left")

        ctk.CTkButton(form, text="一键：仅代理国外", height=32, fg_color="#0D9488", command=apply_abroad_only).pack(fill="x", pady=(8, 4))

        btn_row = ctk.CTkFrame(win, fg_color="transparent")
        btn_row.pack(side="bottom", fill="x", padx=20, pady=16)

        def do_ok():
            self.routing_extra_direct = tb_direct.get("1.0", "end").strip()
            self.routing_extra_proxy = tb_proxy.get("1.0", "end").strip()
            self.routing_extra_block = tb_block.get("1.0", "end").strip()
            self.routing_extra_ip_direct = tb_ip_d.get("1.0", "end").strip()
            self.routing_extra_ip_proxy = tb_ip_p.get("1.0", "end").strip()
            try:
                self.routing_process_direct = tb_proc_d.get("1.0", "end").strip()
                self.routing_process_proxy = tb_proc_p.get("1.0", "end").strip()
            except Exception:
                pass
            self.direct_domains = ",".join(
                [x.strip() for x in self.routing_extra_direct.replace(",", "\n").splitlines() if x.strip()]
            )
            self.proxy_domains = ",".join(
                [x.strip() for x in self.routing_extra_proxy.replace(",", "\n").splitlines() if x.strip()]
            )
            self.save_settings()
            self.log("操作：路由规则已保存（进程规则在 Mihomo 下生效，请重新启动代理）")
            try:
                win.grab_release()
            except Exception:
                pass
            win.destroy()

        def do_cancel():
            try:
                win.grab_release()
            except Exception:
                pass
            win.destroy()

        ctk.CTkButton(btn_row, text="取消", width=90, command=do_cancel).pack(side="right", padx=(8, 0))
        ctk.CTkButton(btn_row, text="确定", width=90, fg_color="#2563EB", command=do_ok).pack(side="right")

    def move_selected_node(self, delta: int):
        node = None
        try:
            node = self.get_selected_node()
        except Exception:
            node = getattr(self, "current_node", None)
        if not node or not self.nodes:
            self.log("请先选择要移动的节点")
            return
        try:
            idx = self.nodes.index(node)
        except ValueError:
            lab = node.get("_label") or node.get("name")
            idx = next((i for i, n in enumerate(self.nodes) if (n.get("_label") or n.get("name")) == lab), -1)
        if idx < 0:
            return
        new_i = idx + int(delta)
        if new_i < 0 or new_i >= len(self.nodes):
            return
        self.nodes[idx], self.nodes[new_i] = self.nodes[new_i], self.nodes[idx]
        self.current_node = self.nodes[new_i]
        try:
            self._selected_label = self.current_node.get("_label") or node_label(self.current_node)
        except Exception:
            self._selected_label = self.current_node.get("_label")
        # 快速更新两个按钮文案，避免 100+ 节点整表销毁重建导致卡顿
        try:
            self._swap_node_buttons(idx, new_i)
        except Exception:
            self.refresh_node_list(keep_selection=True, resort=False)
        # 持久化节流：不每次写盘
        try:
            if hasattr(self, "_move_save_after") and self._move_save_after:
                self.after_cancel(self._move_save_after)
        except Exception:
            pass
        self._move_save_after = self.after(800, self.save_settings)
        self.log("节点已" + ("上移" if delta < 0 else "下移"))

    def _swap_node_buttons(self, i: int, j: int):
        """仅交换两个节点按钮显示，不重建列表。"""
        btns = [b for b in getattr(self, "_node_buttons", []) if hasattr(b, "configure") and hasattr(b, "cget")]
        # _node_buttons 与当前过滤列表对应；无过滤时与 self.nodes 对齐
        if not btns or max(i, j) >= len(btns) or max(i, j) >= len(self.nodes):
            self.refresh_node_list(keep_selection=True, resort=False)
            return
        for pos in (i, j):
            n = self.nodes[pos]
            try:
                lb = node_label(n)
            except Exception:
                lb = n.get("_label") or n.get("name") or ("节点%d" % (pos + 1))
            n["_label"] = lb
            n["_index"] = pos
            try:
                btns[pos].configure(text=lb)
            except Exception:
                pass
        # 高亮当前
        sel = getattr(self, "_selected_label", None)
        for b in btns:
            try:
                txt = b.cget("text")
                if sel and txt == sel:
                    b.configure(fg_color=("#EA580C", "#C2410C"), text_color="white")
                else:
                    b.configure(fg_color=("gray85", "gray25"), text_color=("gray10", "gray90"))
            except Exception:
                pass
        try:
            self.current_label.configure(text=self._short_node_text(self.current_node))
        except Exception:
            pass

    def export_diagnostics(self):
        try:
            from tkinter import filedialog
            path = filedialog.asksaveasfilename(
                title="导出诊断信息",
                defaultextension=".txt",
                filetypes=[("Text", "*.txt")],
                initialfile="Mobility-diag-v%s.txt" % APP_VERSION,
            )
            if not path:
                return
            lines = [
                "Mobility v%s" % APP_VERSION,
                "Core map: %s" % (getattr(self, "core_map", {}),),
                "Proxy mode: %s" % (getattr(self, "proxy_mode", ""),),
                "TUN: %s settings=%s" % (getattr(self, "tun_enabled", False), getattr(self, "tun_settings", {})),
                "Node: %s" % (getattr(self, "current_node", None),),
                "",
                "---- log ----",
            ]
            try:
                if hasattr(self, "log_box"):
                    lines.append(self.log_box.get("1.0", "end"))
            except Exception:
                pass
            for name in ("xray.log", "error.log", "singbox.log", "singbox-tun.json", "config.json"):
                fp = self.core_dir / name
                if fp.exists():
                    lines.append("")
                    lines.append("---- %s ----" % name)
                    try:
                        lines.append(fp.read_text(encoding="utf-8", errors="ignore")[-8000:])
                    except Exception as e:
                        lines.append(str(e))
            Path(path).write_text("\n".join(lines), encoding="utf-8")
            self.log("诊断信息已导出：%s" % path)
        except Exception as e:
            self.log("导出失败：%s" % e)

    def open_hotkey_dialog(self):
        """全局热键设置（：按键捕获）。"""
        win = ctk.CTkToplevel(self)
        win.title("全局热键设置")
        win.geometry("480x480")
        win.transient(self)
        try:
            win.grab_set()
        except Exception:
            pass
        try:
            ico = self.icons_dir / "mobility.ico"
            if ico.exists():
                win.iconbitmap(str(ico))
        except Exception:
            pass

        ctk.CTkLabel(win, text="全局热键设置", font=("Microsoft YaHei UI", 16, "bold")).pack(
            anchor="w", padx=20, pady=(16, 8)
        )
        form = ctk.CTkFrame(win, fg_color="transparent")
        form.pack(fill="x", padx=20)

        def _fmt_key(e):
            parts = []
            try:
                if e.state & 0x4:
                    parts.append("ctrl")
                if e.state & 0x20000 or e.state & 0x8:
                    parts.append("alt")
                if e.state & 0x1:
                    parts.append("shift")
            except Exception:
                pass
            ks = (e.keysym or "").lower()
            if ks in (
                "control_l", "control_r", "alt_l", "alt_r",
                "shift_l", "shift_r", "super_l", "super_r", "win_l", "win_r",
            ):
                return None
            if len(ks) == 1 and ks.isalnum():
                parts.append(ks)
            elif ks.startswith("f") and ks[1:].isdigit():
                parts.append(ks)
            else:
                mapping = {"return": "enter", "escape": "esc", "space": "space"}
                parts.append(mapping.get(ks, ks))
            if not parts:
                return None
            return "+".join(parts)

        def capture_row(label, default):
            fr = ctk.CTkFrame(form, fg_color="transparent")
            fr.pack(fill="x", pady=6)
            ctk.CTkLabel(
                fr, text=label, width=130, anchor="w", font=("Microsoft YaHei UI", 12)
            ).pack(side="left")
            ent = ctk.CTkEntry(fr, height=32)
            ent.insert(0, default or "")
            ent.pack(side="left", fill="x", expand=True, padx=(8, 0))

            def on_press(event, entry=ent):
                combo = _fmt_key(event)
                if not combo:
                    return "break"
                entry.delete(0, "end")
                entry.insert(0, combo)
                return "break"

            def on_focus_in(event, entry=ent):
                try:
                    entry.delete(0, "end")
                    entry.insert(0, "请按下热键…")
                except Exception:
                    pass

            ent.bind("<KeyPress>", on_press)
            ent.bind("<FocusIn>", on_focus_in)
            return ent

        e_toggle = capture_row("显示主界面", getattr(self, "hotkey_toggle", "") or "")
        e_clear = capture_row("清除系统代理", getattr(self, "hotkey_clear_proxy", "") or "")
        e_set = capture_row("自动配置系统代理", getattr(self, "hotkey_set_proxy", "") or "")
        e_pac = capture_row("PAC 模式", getattr(self, "hotkey_pac", "") or "")
        e_clip = capture_row("剪贴板导入", getattr(self, "hotkey_clipboard", "") or "")
        e_scan = capture_row("扫描屏幕二维码", getattr(self, "hotkey_scan_screen", "") or "")
        e_tg = capture_row("测速所选分组", getattr(self, "hotkey_test_group", "") or "")

        ctk.CTkLabel(
            win,
            text="直接按键盘进行设置（点击输入框后按下组合键）\n留空表示不注册；确定后立即生效",
            font=("Microsoft YaHei UI", 11),
            text_color=("gray40", "gray60"),
            justify="left",
        ).pack(anchor="w", padx=20, pady=(12, 4))

        btns = ctk.CTkFrame(win, fg_color="transparent")
        btns.pack(fill="x", padx=20, pady=(16, 16))

        def _clean(v):
            v = (v or "").strip().lower()
            if not v or v.startswith("请按下"):
                return ""
            return v

        def on_ok():
            self.hotkey_toggle = _clean(e_toggle.get())
            self.hotkey_start = ""
            self.hotkey_stop = ""
            self.hotkey_proxy = ""
            self.hotkey_clear_proxy = _clean(e_clear.get())
            self.hotkey_set_proxy = _clean(e_set.get())
            self.hotkey_pac = _clean(e_pac.get())
            self.hotkey_clipboard = _clean(e_clip.get())
            self.hotkey_scan_screen = _clean(e_scan.get())
            self.hotkey_test_group = _clean(e_tg.get())
            self.save_settings()
            try:
                self.apply_hotkeys()
            except Exception:
                try:
                    self.start_hotkey_listener()
                except Exception:
                    pass
            self.log("热键已更新")
            try:
                win.destroy()
            except Exception:
                pass

        def on_reset():
            for ent in (e_toggle, e_proxy, e_clear, e_set, e_pac):
                try:
                    ent.delete(0, "end")
                except Exception:
                    pass

        ctk.CTkButton(btns, text="重置", width=80, command=on_reset).pack(side="left")
        ctk.CTkButton(btns, text="取消", width=80, command=win.destroy).pack(side="right", padx=(8, 0))
        ctk.CTkButton(btns, text="确定", width=80, command=on_ok).pack(side="right")

    def apply_hotkeys(self):
        self.save_settings()
        self.start_hotkey_listener()
        self.log(f"热键已应用：显示={self.hotkey_toggle} 启动={getattr(self,'hotkey_start','')} 停止={getattr(self,'hotkey_stop','')}")

    def start_hotkey_listener(self):
        try:
            import keyboard
        except Exception:
            self.log("提示：热键需要 keyboard 库（构建时已尝试打包）")
            return
        try:
            keyboard.unhook_all_hotkeys()
        except Exception:
            pass
        try:
            if self.hotkey_toggle:
                keyboard.add_hotkey(self.hotkey_toggle, lambda: self.after(0, self.toggle_window_visibility))
            if getattr(self, "hotkey_start", ""):
                keyboard.add_hotkey(self.hotkey_start, lambda: self.after(0, self.start_proxy_thread))
            if getattr(self, "hotkey_stop", ""):
                keyboard.add_hotkey(self.hotkey_stop, lambda: self.after(0, self.stop_proxy))
            # 兼容旧配置
            if getattr(self, "hotkey_proxy", "") and not getattr(self, "hotkey_start", "") and not getattr(self, "hotkey_stop", ""):
                keyboard.add_hotkey(self.hotkey_proxy, lambda: self.after(0, self.toggle_proxy_hotkey))
            if getattr(self, "hotkey_clear_proxy", ""):
                keyboard.add_hotkey(self.hotkey_clear_proxy, lambda: self.after(0, self._hotkey_clear_proxy))
            if getattr(self, "hotkey_set_proxy", ""):
                keyboard.add_hotkey(self.hotkey_set_proxy, lambda: self.after(0, self._hotkey_set_proxy))
            if getattr(self, "hotkey_pac", ""):
                keyboard.add_hotkey(self.hotkey_pac, lambda: self.after(0, self._hotkey_pac_mode))
            if getattr(self, "hotkey_clipboard", ""):
                keyboard.add_hotkey(self.hotkey_clipboard, lambda: self.after(0, self.import_clipboard_thread))
            if getattr(self, "hotkey_scan_screen", ""):
                keyboard.add_hotkey(self.hotkey_scan_screen, lambda: self.after(0, self.scan_screen_qr_thread))
            if getattr(self, "hotkey_test_group", ""):
                keyboard.add_hotkey(self.hotkey_test_group, lambda: self.after(0, getattr(self, "test_selected_group_thread", lambda: None)))
        except Exception as e:
            self.log(f"注册热键失败：{e}")

    def _hotkey_clear_proxy(self):
        try:
            self.set_system_proxy(False)
            self.log("热键：已清除系统代理")
        except Exception as e:
            self.log(f"热键清除代理失败：{e}")

    def _hotkey_set_proxy(self):
        try:
            _, http_port = self.get_ports()
            if self.apply_system_proxy_for_mode(http_port):
                self.log(f"热键：已配置系统代理 127.0.0.1:{http_port}")
            else:
                self.log("热键：配置系统代理失败")
        except Exception as e:
            self.log(f"热键配置代理失败：{e}")

    def _hotkey_pac_mode(self):
        """热键：切换到 PAC 模式并应用系统代理。"""
        try:
            self.proxy_mode = "PAC模式"
            try:
                if getattr(self, "mode_combo", None) is not None:
                    # 尝试设置下拉
                    vals = []
                    try:
                        vals = list(self.mode_combo.cget("values") or [])
                    except Exception:
                        vals = []
                    for cand in ("PAC模式", "PAC 模式", "PAC"):
                        if cand in vals:
                            self.mode_combo.set(cand)
                            break
            except Exception:
                pass
            _, http_port = self.get_ports()
            ok = False
            try:
                ok = bool(self.set_system_proxy(True, port=int(http_port), pac=True))
            except Exception:
                try:
                    ok = bool(self.apply_system_proxy_for_mode(http_port))
                except Exception:
                    ok = False
            self.save_settings()
            self.log("热键：已切换 PAC 模式" + ("并设置系统代理" if ok else "（请先启动代理）"))
        except Exception as e:
            self.log("热键 PAC 失败：%s" % e)


    def toggle_window_visibility(self):
        try:
            if self.state() == "withdrawn":
                self.deiconify()
                self.lift()
            else:
                self.withdraw()
        except Exception:
            pass

    def toggle_proxy_hotkey(self):
        if self.is_running:
            self.stop_proxy()
        else:
            self.start_proxy_thread()

    def get_download_proxies(self):
        """若本软件代理已运行，返回供 requests 使用的本地代理，加速 GitHub 下载。"""
        if not getattr(self, "is_running", False):
            return None
        try:
            _sp, hp = self.get_ports()
            hp = int(hp)
        except Exception:
            hp = int(getattr(self, "http_port", 10809) or 10809)
        url = "http://127.0.0.1:%s" % hp
        return {"http": url, "https": url}

    def http_get(self, url: str, timeout: int = 120, headers=None):
        """带可选本地代理的 GET；代理失败时回退直连一次。"""
        headers = headers or {"User-Agent": "Mobility"}
        proxies = None
        try:
            proxies = self.get_download_proxies()
        except Exception:
            proxies = None
        if proxies:
            try:
                self.log("通过本地代理下载：%s" % url[:80])
                r = requests.get(url, timeout=timeout, headers=headers, proxies=proxies)
                r.raise_for_status()
                return r
            except Exception as e:
                self.log("代理下载失败，改直连：%s" % e)
        r = requests.get(url, timeout=timeout, headers=headers)
        r.raise_for_status()
        return r

    def update_geo_thread(self):
        Thread(target=self.update_geo_only, daemon=True).start()

    def update_geo_only(self):
        """更新 geoip.dat + geosite.dat 两个规则文件。"""
        self.log("开始更新规则文件（geoip.dat + geosite.dat）...")
        try:
            core_dir = Path(get_base_dir()) / "core"
            core_dir.mkdir(parents=True, exist_ok=True)
            items = [
                ("geoip.dat", "https://github.com/v2fly/geoip/releases/latest/download/geoip.dat"),
                ("geosite.dat", "https://github.com/v2fly/domain-list-community/releases/latest/download/dlc.dat"),
            ]
            ok = 0
            for geo_name, geo_url in items:
                try:
                    self.log("下载 %s ..." % geo_name)
                    gr = self.http_get(geo_url, timeout=120)
                    data = gr.content
                    (core_dir / geo_name).write_bytes(data)
                    self.log("%s 已更新（%s 字节）" % (geo_name, len(data)))
                    ok += 1
                except Exception as ge:
                    self.log("%s 更新失败：%s" % (geo_name, ge))
            self.log("规则文件更新结束：成功 %s/2（geoip.dat、geosite.dat）" % ok)
        except Exception as e:
            self.log("更新规则失败：%s" % e)

    def open_releases_page(self):
        import webbrowser
        url = f"https://github.com/{GITHUB_REPO}/releases"
        try:
            webbrowser.open(url)
            self.log(f"已打开：{url}")
        except Exception as e:
            self.log(f"打开浏览器失败：{e}")

    def restart_as_admin(self):
        if self.is_admin():
            self.log("当前已是管理员权限")
            return
        try:
            if getattr(sys, "frozen", False):
                exe = str(sys.executable)
                params = ""
            else:
                exe = str(sys.executable)
                script = str(Path(__file__).resolve())
                params = '"%s"' % script
            # ShellExecuteW 返回值 > 32 表示成功发起
            ret = int(ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, None, 1) or 0)
            if ret <= 32:
                self.log("请求管理员失败（可能取消了 UAC），错误码：%s" % ret)
                return
            self.log("已发起管理员启动，请在 UAC 点「是」。当前窗口将关闭…")
            self.close_to_tray = False
            # 先停托盘图标，避免任务栏残留第二个图标
            try:
                icon = getattr(self, "tray_icon", None)
                if icon is not None:
                    try:
                        icon.stop()
                    except Exception:
                        pass
                    self.tray_icon = None
            except Exception:
                pass
            try:
                if getattr(self, "is_running", False):
                    self.stop_proxy(restore_sysproxy=True)
            except Exception:
                pass
            try:
                self.destroy()
            except Exception:
                pass
            os._exit(0)
        except Exception as e:
            self.log(f"请求管理员失败：{e}")

    def show_about(self):
        try:
            from tkinter import messagebox
            messagebox.showinfo(
                "关于 Mobility",
                f"Mobility 代理客户端\n"
                f"软件版本：v{APP_VERSION}\n"
                f"Xray 核心：{getattr(self, '_xray_ver', '未知')}\n\n"
                f"仓库：{GITHUB_REPO}\n"
                f"功能：多订阅 / 测速 / 分流 / 系统代理\n"
                f"手动更新：GitHub Releases\n"
                f"核心更新：设置 → 更新核心"
            )
        except Exception as e:
            self.log(f"打开关于失败：{e}")

    def open_core_update_dialog(self):
        """二级窗口：每核心「仅检查」+「更新」共 6 个按钮；打开时不联网、不跑版本对比。"""
        win = ctk.CTkToplevel(self)
        win.title("更新核心")
        win.geometry("400x560")
        win.transient(self)
        try:
            win.attributes("-topmost", False)
        except Exception:
            pass
        try:
            win.grab_set()
        except Exception:
            pass

        ctk.CTkLabel(win, text="更新核心", font=("Microsoft YaHei UI", 16, "bold")).pack(
            anchor="w", padx=20, pady=(16, 4)
        )
        ctk.CTkLabel(
            win,
            text="打开本窗口不检查版本（避免卡顿）。\n「仅检查」：对比本地与最新版；「更新」：下载并替换。\n规则文件请使用主界面「更新规则」。",
            font=("Microsoft YaHei UI", 11),
            text_color=("gray40", "gray60"),
            justify="left",
        ).pack(anchor="w", padx=20, pady=(0, 10))

        def run(fn):
            try:
                win.destroy()
            except Exception:
                pass
            Thread(target=fn, daemon=True).start()

        body = ctk.CTkFrame(win, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=20)

        rows = [
            ("仅检查 Xray 版本", self.check_xray_version_only, "更新 Xray 核心", self.update_xray_core),
            ("仅检查 sing-box 版本", self.check_singbox_version_only, "更新 sing-box 核心", self.update_singbox_core),
            ("仅检查 Mihomo 版本", self.check_mihomo_version_only, "更新 Mihomo 核心", self.update_mihomo_core),
            ("仅检查 Hysteria 版本", self.check_hysteria_version_only, "更新 Hysteria 核心", self.update_hysteria_core),
        ]
        for c1, f1, c2, f2 in rows:
            row = ctk.CTkFrame(body, fg_color="transparent")
            row.pack(fill="x", pady=4)
            row.grid_columnconfigure(0, weight=1)
            row.grid_columnconfigure(1, weight=1)
            ctk.CTkButton(row, text=c1, height=34, command=lambda f=f1: run(f)).grid(
                row=0, column=0, sticky="ew", padx=(0, 4)
            )
            ctk.CTkButton(row, text=c2, height=34, command=lambda f=f2: run(f)).grid(
                row=0, column=1, sticky="ew", padx=(4, 0)
            )

        ctk.CTkButton(
            body, text="全部更新三个核心", height=34,
            fg_color="#2563EB", command=lambda: run(self.update_all_cores)
        ).pack(fill="x", pady=(12, 4))
        ctk.CTkButton(win, text="关闭", width=90, command=win.destroy).pack(pady=10)

    def check_xray_version_only(self):
        self.log("检查 Xray 版本 ...")
        try:
            local = get_xray_version(getattr(self, "xray_path", None) or find_xray())
            self.log("本地 Xray：%s" % local)
            remote = fetch_xray_latest_version()
            if remote:
                self.log("最新 Xray：%s" % remote)
                if local and local not in ("未知", "无", "未安装") and not version_newer(remote, local):
                    self.log("Xray 已是最新版本（%s）" % local)
                elif local and local not in ("未知", "无", "未安装"):
                    self.log("发现新版本：%s → %s（可点「更新 Xray 核心」）" % (local, remote))
                else:
                    self.log("本地未检测到有效版本，可点「更新 Xray 核心」安装")
            else:
                self.log("无法获取 Xray 最新版本（网络或 GitHub 限制）")
        except Exception as e:
            self.log("检查 Xray 失败：%s" % e)

    def check_singbox_version_only(self):
        self.log("检查 sing-box 版本 ...")
        try:
            path = self.core_dir / "sing-box.exe"
            local = get_core_binary_version(path, "sing-box") if path.exists() else "未安装"
            self.log("本地 sing-box：%s" % local)
            remote = fetch_singbox_latest_version()
            if remote:
                self.log("最新 sing-box：%s" % remote)
                if local and local not in ("未知", "无", "未安装") and not version_newer(remote, local):
                    self.log("sing-box 已是最新版本（%s）" % local)
                elif local and local not in ("未知", "无", "未安装"):
                    self.log("发现新版本：%s → %s（可点「更新 sing-box 核心」）" % (local, remote))
                else:
                    self.log("本地未安装，可点「更新 sing-box 核心」安装")
            else:
                self.log("无法获取 sing-box 最新版本")
        except Exception as e:
            self.log("检查 sing-box 失败：%s" % e)

    def check_mihomo_version_only(self):
        self.log("检查 Mihomo 版本 ...")
        try:
            path = self.core_dir / "mihomo.exe"
            local = get_core_binary_version(path, "mihomo") if path.exists() else "未安装"
            self.log("本地 Mihomo：%s" % local)
            remote = fetch_mihomo_latest_version()
            if remote:
                self.log("最新 Mihomo：%s" % remote)
                if local and local not in ("未知", "无", "未安装", ".") and not version_newer(remote, local):
                    self.log("Mihomo 已是最新版本（%s）" % local)
                elif local and local not in ("未知", "无", "未安装", "."):
                    self.log("发现新版本：%s → %s（可点「更新 Mihomo 核心」）" % (local, remote))
                else:
                    self.log("本地未检测到有效版本，可点「更新 Mihomo 核心」安装")
            else:
                self.log("无法获取 Mihomo 最新版本")
        except Exception as e:
            self.log("检查 Mihomo 失败：%s" % e)

    def _stop_core_process(self, attr: str, name: str):
        try:
            proc = getattr(self, attr, None)
            if proc is not None and proc.poll() is None:
                self.log("检测到 %s 正在运行，先停止..." % name)
                try:
                    proc.terminate()
                except Exception:
                    pass
                try:
                    proc.wait(timeout=3)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                setattr(self, attr, None)
                time.sleep(0.35)
        except Exception:
            pass

    def _replace_exe(self, dest: Path, data: bytes, label: str) -> bool:
        dest = Path(dest)
        tmp_exe = dest.with_suffix(dest.suffix + ".new")
        try:
            tmp_exe.write_bytes(data)
            if dest.exists():
                try:
                    dest.unlink()
                except PermissionError:
                    self.log("%s 仍被占用，请先点「停止」再更新" % label)
                    self.log("已另存为 %s" % tmp_exe.name)
                    return False
            tmp_exe.replace(dest)
            self.log("%s 已更新" % label)
            return True
        except Exception as e:
            self.log("写入 %s 失败：%s" % (label, e))
            return False

    def _with_proxy_env(self, fn):
        _old_http = os.environ.get("HTTP_PROXY")
        _old_https = os.environ.get("HTTPS_PROXY")
        try:
            px = self.get_download_proxies()
            if px:
                os.environ["HTTP_PROXY"] = px.get("http") or ""
                os.environ["HTTPS_PROXY"] = px.get("https") or ""
                self.log("下载将尝试使用本地代理")
            return fn()
        finally:
            if _old_http is None:
                os.environ.pop("HTTP_PROXY", None)
            else:
                os.environ["HTTP_PROXY"] = _old_http
            if _old_https is None:
                os.environ.pop("HTTPS_PROXY", None)
            else:
                os.environ["HTTPS_PROXY"] = _old_https

    def _capture_running_state(self) -> bool:
        return bool(getattr(self, "is_running", False))

    def _restore_running_state(self, was_running: bool, did_stop: bool = False):
        """仅在实际停止过核心时恢复代理；已在运行则不动。"""
        if getattr(self, "_skip_core_restore", False):
            return
        if not was_running:
            return
        if not did_stop:
            # 未停止过（例如已是最新），保持现状
            return
        if getattr(self, "is_running", False):
            self.log("代理仍在运行，无需重新启动")
            return
        self.log("更新前代理为开启状态，正在自动重新启动...")
        try:
            self.after(300, self.start_proxy_thread)
        except Exception:
            try:
                self.start_proxy_thread()
            except Exception as e:
                self.log("自动重新启动失败：%s" % e)

    def update_xray_core(self):
        was = self._capture_running_state()
        did_stop = False
        self.log("检查 Xray 版本 ...")
        try:
            local = get_xray_version(getattr(self, "xray_path", None) or find_xray())
            self.log("本地 Xray：%s" % local)
            remote = ""
            try:
                px = self.get_download_proxies()
                api = "https://api.github.com/repos/XTLS/Xray-core/releases/latest"
                r = requests.get(api, timeout=20, headers={"User-Agent": "Mobility"}, proxies=px)
                r.raise_for_status()
                remote = str((r.json() or {}).get("tag_name") or "").lstrip("vV")
            except Exception:
                remote = fetch_xray_latest_version()
            if remote:
                self.log("最新 Xray：%s" % remote)
            if remote and local and local not in ("未知", "无", "未安装") and not version_newer(remote, local):
                self.log("Xray 已是最新版本（%s），无需更新" % local)
                return
            if not remote:
                self.log("无法获取远端版本，继续尝试下载最新包 ...")

            import tempfile, zipfile
            url = "https://github.com/XTLS/Xray-core/releases/latest/download/Xray-windows-64.zip"
            tmp = Path(tempfile.gettempdir()) / "xray_update.zip"
            self.log("下载：%s" % url)
            r = self.http_get(url, timeout=120)
            tmp.write_bytes(r.content)
            core_dir = Path(get_base_dir()) / "core"
            core_dir.mkdir(parents=True, exist_ok=True)

            # 仅当 Xray 在跑时才停（当前代理用的是 Xray）
            proc = getattr(self, "xray_process", None)
            if proc is not None and proc.poll() is None:
                self._stop_core_process("xray_process", "Xray")
                did_stop = True
                self.is_running = False
                try:
                    self.after(0, self._update_run_button_visual)
                except Exception:
                    pass
                try:
                    self.after(0, lambda: self._update_start_btn_state(False))
                except Exception:
                    pass
                try:
                    self.after(0, self.restore_proxy_backup)
                except Exception:
                    pass
                time.sleep(0.5)

            with zipfile.ZipFile(tmp, "r") as zf:
                for name in zf.namelist():
                    if name.lower().endswith("xray.exe"):
                        self._replace_exe(core_dir / "xray.exe", zf.read(name), "xray.exe")
                        break
            new_v = get_xray_version(core_dir / "xray.exe")
            self._xray_ver = new_v
            self.log("当前 Xray 版本：%s" % new_v)
            try:
                self.after(0, lambda: self.refresh_version_label("Xray"))
            except Exception:
                pass
            self.log("Xray 核心更新流程结束")
        except Exception as e:
            self.log("更新 Xray 失败：%s" % e)
        self._restore_running_state(was, did_stop=did_stop)

    def update_singbox_core(self):
        was = self._capture_running_state()
        did_stop = False
        self.log("检查 sing-box 版本 ...")
        try:
            path = self.core_dir / "sing-box.exe"
            local = get_core_binary_version(path, "sing-box") if path.exists() else "未安装"
            self.log("本地 sing-box：%s" % local)
            remote = fetch_singbox_latest_version()
            if remote:
                self.log("最新 sing-box：%s" % remote)
            if remote and local and local not in ("未知", "无", "未安装") and not version_newer(remote, local):
                self.log("sing-box 已是最新版本（%s），无需更新" % local)
                return

            # 仅当 sing-box 进程在跑时才停；Xray 代理运行中不强制重启
            proc = getattr(self, "singbox_process", None)
            if proc is not None and proc.poll() is None:
                self._stop_core_process("singbox_process", "sing-box")
                did_stop = True
                # TUN/sing-box 作为主代理时才标记未运行
                if getattr(self, "proxy_core", "").lower().startswith("sing") or getattr(self, "tun_enabled", False):
                    self.is_running = False
                    try:
                        self.after(0, self._update_run_button_visual)
                    except Exception:
                        pass
                    try:
                        self.after(0, lambda: self._update_start_btn_state(False))
                    except Exception:
                        pass
                    try:
                        self.after(0, self.restore_proxy_backup)
                    except Exception:
                        pass
                time.sleep(0.4)

            if path.exists():
                try:
                    path.unlink()
                except Exception as e:
                    self.log("删除旧 sing-box 失败：%s（若文件占用请先停止）" % e)
            self._with_proxy_env(lambda: ensure_singbox(self.core_dir, log_fn=self.log))
            new_v = get_core_binary_version(self.core_dir / "sing-box.exe", "sing-box")
            self.log("当前 sing-box 版本：%s" % new_v)
            try:
                self.after(0, lambda: self.refresh_version_label("sing-box"))
            except Exception:
                pass
            self.log("sing-box 核心更新流程结束")
        except Exception as e:
            self.log("更新 sing-box 失败：%s" % e)
        # 仅当我们停过且当前主核心依赖 sing-box 时才自动重启
        need = did_stop and was
        self._restore_running_state(need, did_stop=did_stop)

    def update_mihomo_core(self):
        was = self._capture_running_state()
        did_stop = False
        self.log("检查 Mihomo 版本 ...")
        try:
            path = self.core_dir / "mihomo.exe"
            local = get_core_binary_version(path, "mihomo") if path.exists() else "未安装"
            self.log("本地 Mihomo：%s" % local)
            remote = fetch_mihomo_latest_version()
            if remote:
                self.log("最新 Mihomo：%s" % remote)
            if remote and local and local not in ("未知", "无", "未安装") and not version_newer(remote, local):
                self.log("Mihomo 已是最新版本（%s），无需更新" % local)
                return

            proc = getattr(self, "mihomo_process", None)
            if proc is not None and proc.poll() is None:
                self._stop_core_process("mihomo_process", "Mihomo")
                did_stop = True
                if str(getattr(self, "proxy_core", "")).lower().startswith("mihomo"):
                    self.is_running = False
                    try:
                        self.after(0, self._update_run_button_visual)
                    except Exception:
                        pass
                    try:
                        self.after(0, lambda: self._update_start_btn_state(False))
                    except Exception:
                        pass
                    try:
                        self.after(0, self.restore_proxy_backup)
                    except Exception:
                        pass
                time.sleep(0.4)

            if path.exists():
                try:
                    path.unlink()
                except Exception as e:
                    self.log("删除旧 Mihomo 失败：%s" % e)
            self._with_proxy_env(lambda: ensure_mihomo(self.core_dir, log_fn=self.log))
            new_v = get_core_binary_version(self.core_dir / "mihomo.exe", "mihomo")
            self.log("当前 Mihomo 版本：%s" % new_v)
            try:
                self.after(0, lambda: self.refresh_version_label("Mihomo"))
            except Exception:
                pass
            self.log("Mihomo 核心更新流程结束")
        except Exception as e:
            self.log("更新 Mihomo 失败：%s" % e)
        need = did_stop and was
        self._restore_running_state(need, did_stop=did_stop)


    def check_hysteria_version_only(self):
        self.log("检查 Hysteria 版本 ...")
        try:
            path = Path(getattr(self, "core_dir", Path("."))) / "hysteria.exe"
            hy = find_hysteria()
            if hy:
                path = Path(hy)
            local = get_core_binary_version(path, "hysteria") if path.exists() else "未安装"
            self.log("本地 Hysteria：%s" % local)
            remote = fetch_hysteria_latest_version()
            if remote:
                self.log("最新 Hysteria：%s" % remote)
            else:
                self.log("无法获取 Hysteria 最新版本")
        except Exception as e:
            self.log("检查 Hysteria 失败：%s" % e)

    def update_hysteria_core(self):
        was = self._capture_running_state()
        did_stop = False
        self.log("检查 Hysteria 版本 ...")
        try:
            path = Path(getattr(self, "core_dir", Path("."))) / "hysteria.exe"
            local = get_core_binary_version(path, "hysteria") if path.exists() else "未安装"
            self.log("本地 Hysteria：%s" % local)
            remote = fetch_hysteria_latest_version()
            if remote:
                self.log("最新 Hysteria：%s" % remote)
            if remote and local and local not in ("未知", "无", "未安装", "未找到") and not version_newer(remote, local):
                self.log("Hysteria 已是最新版本（%s），无需更新" % local)
                return
            proc = getattr(self, "hysteria_process", None)
            if proc is not None and proc.poll() is None:
                try:
                    self.stop_proxy()
                    did_stop = True
                except Exception:
                    pass
            self.log("正在下载 Hysteria 核心 ...")
            core_dir = Path(getattr(self, "core_dir", Path(".")))
            core_dir.mkdir(parents=True, exist_ok=True)
            api = "https://api.github.com/repos/apernet/hysteria/releases/latest"
            headers = {"User-Agent": "Mobility"}
            data = requests.get(api, headers=headers, timeout=30).json()
            asset = None
            for a in data.get("assets") or []:
                name = (a.get("name") or "").lower()
                if "windows-amd64" in name and name.endswith(".exe"):
                    asset = a
                    break
            if not asset:
                self.log("未找到 Hysteria Windows 资源")
                return
            url = asset.get("browser_download_url")
            dest = core_dir / "hysteria.exe"
            tmp = core_dir / "hysteria.exe.part"
            with requests.get(url, headers=headers, stream=True, timeout=120) as r:
                r.raise_for_status()
                with open(tmp, "wb") as f:
                    for chunk in r.iter_content(chunk_size=256 * 1024):
                        if chunk:
                            f.write(chunk)
            tmp.replace(dest)
            self.log("Hysteria 核心已更新：%s" % (remote or dest.name))
        except Exception as e:
            self.log("更新 Hysteria 失败：%s" % e)
        finally:
            try:
                if did_stop and was:
                    self.start_proxy_thread()
            except Exception:
                pass

    def update_all_cores(self):
        was = self._capture_running_state()
        self.log("开始检查并全部更新核心 ...")
        self._skip_core_restore = True
        any_stop = {"v": False}
        try:
            # 包装：记录是否停过
            def wrap(fn):
                before = getattr(self, "is_running", False)
                fn()
                after = getattr(self, "is_running", False)
                if before and not after:
                    any_stop["v"] = True
            wrap(self.update_xray_core)
            wrap(self.update_singbox_core)
            wrap(self.update_mihomo_core)
            wrap(self.update_hysteria_core)
        finally:
            self._skip_core_restore = False
        self.log("全部核心检查/更新结束（规则请用「更新规则」）")
        self._restore_running_state(was, did_stop=any_stop["v"])

    def update_core_thread(self):
        # 兼容旧入口：打开选择对话框
        self.after(0, self.open_core_update_dialog)

    def update_core(self):
        # 兼容旧调用
        self.update_all_cores()


    def _setup_log_tags(self):
        """运行日志颜色：正常=绿色，警告/错误=玫瑰红。"""
        try:
            tb = getattr(self.log_box, "_textbox", None) or self.log_box
            rose = "#E11D48"
            tb.tag_configure("log_error", foreground=rose)
            tb.tag_configure("log_warn", foreground=rose)
            tb.tag_configure("log_ok", foreground="#16A34A")
            tb.tag_configure("log_info", foreground="#16A34A")
            tb.tag_configure("log_update", foreground="#16A34A")
        except Exception:
            pass
    def _log_tag_for(self, line: str) -> str:
        low = (line or "").lower()
        for k in ("失败", "错误", "异常", "error", "exception", "traceback",
                  "permission denied", "access is denied", "denied", "崩溃", "fatal", "critical",
                  "503", "502", "unexpected eof", "无法连接", "启动失败"):
            if k in low:
                return "log_error"
        for k in ("警告", "warning", "warn]", "[warn", "deprecated", "探测失败", "未通过"):
            if k in low:
                return "log_warn"
        return "log_info"
    def _insert_log_line(self, line: str):
        tag = self._log_tag_for(line) or "log_info"
        try:
            tb = getattr(self.log_box, "_textbox", None)
            if tb is not None:
                tb.insert("end", line + "\n", tag)
            else:
                self.log_box.insert("end", line + "\n")
        except Exception:
            try:
                self.log_box.insert("end", line + "\n")
            except Exception:
                pass
    def _ui_log_allowed(self, line: str) -> bool:
        """界面日志：启停、测速进度、功能键操作、警告/错误。"""
        s = (line or "").strip()
        if not s:
            return False
        low = s.lower()
        # 右侧功能键 / 设置操作反馈（必须显示）
        if s.startswith("操作：") or s.startswith("操作:"):
            return True
        if s.startswith("---------- 启动失败诊断") or "启动失败诊断" in s:
            return True
        if any(x in s for x in (
            "日志已清空",
            "节点健康巡检",
            "健康巡检",
            "已备份配置",
            "已导入",
            "已导出",
            "备份失败",
            "导入失败",
            "导出失败",
            "重要事件通知",
            "通知：",
            "规则预览",
            "SOCKS 端口",
            "HTTP 端口",
            "xray.exe",
            "sing-box.exe",
            "mihomo.exe",
            "配置文件：",
            "提示：端口",
            "提示：可能需要管理员",
            "提示：核心或依赖",
            "错误摘录",
            "已保存节点备注",
            "订阅状态",
            "托盘网速显示",
            "实时统计",
            "状态：",
            "查看当前状态",
            "Hysteria",
            "重复节点",
            "发现",
        )):
            return True
        # 测速相关：需要让用户知道已开始/进度/完成
        if any(x in s for x in (
            "开始并行测速", "测速完成", "进度 ", "已选择最低延迟",
            "开始测速", "测速所选", "测速全部",
            "连通探测", "代理连通",
            "自动切换", "手动选择", "跳过自动", "无更多", "切换节点",
            "本组没有", "不跨组",
        )):
            return True
        # 排除其它噪声
        if any(x in s for x in (
            "transport/", "app/proxyman", "proxy/http:", "proxy/vmess", "[核心]",
            "优:", "解析到", "订阅",
            "映射=", "实际核心", "配置文件", "出站", "VLESS 参数",
            "代理模式已切换", "系统代理已设置", "系统代理状态",
            "开始启动", "----------", "流量统计", "Stats API",
            "已检测到", "正在拉取", "DNS 模式", "当前代理核心",
            "提示：TCP",
        )):
            if not any(k in s for k in ("失败", "错误", "异常", "FATAL", "ERROR", "启动失败")):
                return False
        # 警告 / 错误
        for k in (
            "失败", "错误", "异常", "警告", "error", "exception", "traceback",
            "warning", "fatal", "critical", "denied", "崩溃", "failed", "FATAL", "ERROR",
        ):
            if k in low:
                return True
        # 仅保留明确的启停结果
        for k in (
            "代理已启动", "代理已停止", "代理启动失败",
            "系统代理已还原",
            "Mobility 已启动",
        ):
            if k in s:
                return True
        return False

    def _log_level_name(self, line: str) -> str:
        tag = self._log_tag_for(line)
        if tag == "log_error":
            return "错误"
        if tag == "log_warn":
            return "警告"
        return "信息"

    def log(self, msg: str):
        """写界面日志（带颜色）+ logs/mobility.log。"""
        try:
            try:
                import time as _lt
                key = str(msg).strip()
                if "请先加载并选择节点" in key or "以管理员身份运行" in key:
                    last = getattr(self, "_log_dedupe", {})
                    now = _lt.time()
                    if now - float(last.get(key, 0)) < 2.5:
                        return
                    last[key] = now
                    self._log_dedupe = last
            except Exception:
                pass
            if not hasattr(self, "_log_lines"):
                self._log_lines = []
            line = str(msg)
            try:
                logs_dir = getattr(self, "logs_dir", None)
                if logs_dir is None:
                    logs_dir = Path(getattr(self, "base_dir", Path("."))) / "logs"
                    logs_dir.mkdir(parents=True, exist_ok=True)
                    self.logs_dir = logs_dir
                app_log = getattr(self, "app_log_file", None) or (logs_dir / "mobility.log")
                ts = time.strftime("%Y-%m-%d %H:%M:%S")
                with open(app_log, "a", encoding="utf-8", errors="ignore") as f:
                    f.write("[%s] %s\n" % (ts, line))
            except Exception:
                pass
            self._log_lines.append(line)
            if len(self._log_lines) > 2000:
                self._log_lines = self._log_lines[-1200:]
            if not hasattr(self, "log_box"):
                return
            # 界面只显示启停与警告/错误；完整日志仍写入 logs/mobility.log
            if not self._ui_log_allowed(line):
                return

            def _ui():
                try:
                    self._insert_log_line(line)
                    auto = True
                    try:
                        if hasattr(self, "log_autoscroll_var"):
                            auto = bool(self.log_autoscroll_var.get())
                        else:
                            auto = bool(getattr(self, "_log_autoscroll", True))
                    except Exception:
                        auto = True
                    self._log_autoscroll = auto
                    if auto:
                        try:
                            self.log_box.see("end")
                            self.log_box.update_idletasks()
                        except Exception:
                            pass
                    try:
                        end_idx = self.log_box.index("end-1c")
                        if float(str(end_idx).split(".")[0]) > 800:
                            self.log_box.delete("1.0", "200.0")
                            if auto:
                                self.log_box.see("end")
                    except Exception:
                        pass
                except Exception:
                    pass

            try:
                self.after(0, _ui)
            except Exception:
                _ui()
        except Exception:
            pass


    def apply_log_filter(self):
        try:
            filt = (self.log_filter_entry.get() or "").strip().lower()
            if not getattr(self, "_log_lines", None):
                self._log_lines = self.log_box.get("1.0", "end-1c").splitlines()
            self.log_box.delete("1.0", "end")
            for line in self._log_lines:
                if not filt or filt in line.lower():
                    self._insert_log_line(line)
            if getattr(self, "_log_autoscroll", True):
                self.log_box.see("end")
        except Exception:
            pass



    def _attach_tooltip(self, widget, text: str, delay_ms: int = 1000):
        tip = {"win": None, "after": None}

        def hide(_e=None):
            try:
                if tip["after"]:
                    self.after_cancel(tip["after"])
            except Exception:
                pass
            tip["after"] = None
            try:
                if tip["win"] is not None:
                    tip["win"].destroy()
            except Exception:
                pass
            tip["win"] = None

        def show():
            hide()
            try:
                import tkinter as tk
                win = tk.Toplevel(self)
                win.wm_overrideredirect(True)
                try:
                    win.attributes("-topmost", True)
                except Exception:
                    pass
                lbl = tk.Label(win, text=text, bg="#111827", fg="#F9FAFB", font=("Microsoft YaHei UI", 9), padx=8, pady=4)
                lbl.pack()
                x = widget.winfo_rootx() + 8
                y = widget.winfo_rooty() + widget.winfo_height() + 4
                win.geometry("+%d+%d" % (x, y))
                tip["win"] = win
            except Exception:
                pass

        def schedule(_e=None):
            hide()
            try:
                tip["after"] = self.after(int(delay_ms), show)
            except Exception:
                pass

        try:
            widget.bind("<Enter>", schedule)
            widget.bind("<Leave>", hide)
            widget.bind("<ButtonPress>", hide)
        except Exception:
            pass

    def on_log_height_change(self, value=None):
        try:
            h = int(value or self.log_height_var.get() or 200)
        except Exception:
            h = 200
        h = max(100, min(800, h))
        self.log_height_px = h
        try:
            self.log_box.configure(height=h)
        except Exception:
            pass

    def clear_system_proxy(self):
        """还原/清除本软件写入的系统代理。"""
        try:
            self.set_system_proxy(False)
        except Exception:
            try:
                self.restore_proxy_backup()
            except Exception:
                pass

    def clear_system_proxy_manual(self):
        try:
            self.clear_system_proxy()
            self.log("已手动清除系统代理")
            self.refresh_status_bar()
        except Exception as e:
            self.log("清除系统代理失败：%s" % e)

    def _status_bar_tick(self):
        try:
            self.refresh_status_bar()
        except Exception:
            pass
        try:
            self.after(3000, self._status_bar_tick)
        except Exception:
            pass

    def refresh_status_bar(self):
        try:
            if not getattr(self, "status_inbound_label", None):
                return
            try:
                sp, hp = self.get_ports()
            except Exception:
                sp, hp = 10808, 10809
            self.status_inbound_label.configure(text="本地: socks:%s / http:%s" % (sp, hp))
            en = bool(getattr(self, "is_running", False))
            tun_on = bool(getattr(self, "tun_enabled", False))
            try:
                is_adm = bool(self.is_admin())
            except Exception:
                is_adm = False
            owned = bool(getattr(self, "_proxy_owned", False))
            # 与顶部状态一致，不重复堆叠
            if en:
                if tun_on:
                    conn = "连接: 运行中 · TUN"
                elif owned:
                    conn = "连接: 运行中 · 系统代理"
                else:
                    conn = "连接: 运行中"
            else:
                conn = "连接: 未运行"
            parts = [conn, "管理员" if is_adm else "普通用户"]
            self.status_sysproxy_label.configure(text=" | ".join(parts))
            try:
                total = len([x for x in (getattr(self, "nodes", None) or []) if isinstance(x, dict)])
                if hasattr(self, "status_count_label") and self.status_count_label:
                    self.status_count_label.configure(text="节点数: %d" % total)
            except Exception:
                pass
            n = getattr(self, "current_node", None) or getattr(self, "selected_node", None)
            if isinstance(n, dict):
                nm = self._node_alias_only(n)
                ip = str(n.get("address") or n.get("ip") or "").strip().strip("[]")
                try:
                    port = str(int(n.get("port") or 0) or "")
                except Exception:
                    port = str(n.get("port") or "").strip()
                parts = [nm]
                if ip:
                    parts.append(ip)
                if port and port != "0":
                    parts.append(port)
                show = " ".join(parts)
                if len(show) > 48:
                    show = show[:47] + "…"
                self.status_node_label.configure(text="节点: %s" % show)
            else:
                self.status_node_label.configure(text="节点: 无")
            try:
                ch_lab = getattr(self, "status_chain_label", None)
                if ch_lab is not None:
                    ch = dict(getattr(self, "chain_proxy", {}) or {})
                    if ch.get("enabled"):
                        pre = self._resolve_chain_pre_node()
                        exit_n = self._resolve_chain_exit_node() or getattr(self, "current_node", None)
                        def _nm(x):
                            if not isinstance(x, dict):
                                return "?"
                            s = str(x.get("name") or "?")
                            return (s[:12] + "…") if len(s) > 13 else s
                        ch_lab.configure(
                            text="  |  链式: %s → %s" % (_nm(pre), _nm(exit_n)),
                            text_color=("#7C3AED", "#C4B5FD"),
                        )
                    else:
                        ch_lab.configure(text="")
            except Exception:
                pass
        except Exception:
            pass

    def copy_log(self):
        try:
            text = self.log_box.get("1.0", "end-1c")
            self.clipboard_clear()
            self.clipboard_append(text)
        except Exception:
            pass

    def _on_log_autoscroll(self):
        try:
            self._log_autoscroll = bool(self.log_autoscroll_var.get())
        except Exception:
            self._log_autoscroll = True

    def clear_log(self):
        self.log_box.delete("1.0", "end")
        self.log("日志已清空")

    def check_update_thread(self):
        Thread(target=self.check_update, daemon=True).start()

    def check_update(self):
        self.log("正在检查更新...")
        self.log("当前软件版本：v%s" % APP_VERSION)
        tag = ""
        url = "https://github.com/%s/releases" % GITHUB_REPO
        try:
            headers = {
                "User-Agent": "Mobility-Client",
                "Accept": "application/vnd.github+json",
            }
            proxies = None
            try:
                proxies = self.get_download_proxies()
            except Exception:
                proxies = None
            api = "https://api.github.com/repos/%s/releases/latest" % GITHUB_REPO
            r = None
            try:
                r = requests.get(api, timeout=15, headers=headers, proxies=proxies)
            except Exception:
                r = None
            if r is not None and r.status_code == 200:
                data = r.json()
                tag = data.get("tag_name") or data.get("name") or ""
                url = data.get("html_url") or url
            elif r is not None and r.status_code == 403:
                self.log("GitHub API 访问受限（限流），改用发布页检测...")
            elif r is not None and r.status_code == 404:
                self.log("未找到 Release，请确认仓库已发布版本")
                return

            if not tag:
                try:
                    page = "https://github.com/%s/releases/latest" % GITHUB_REPO
                    rr = requests.get(
                        page, timeout=15, headers={"User-Agent": "Mobility-Client"},
                        proxies=proxies, allow_redirects=True,
                    )
                    final = str(rr.url or "")
                    m = re.search(r"/releases/tag/([^/\s?#]+)", final)
                    if m:
                        tag = m.group(1)
                        url = final
                    elif rr.status_code == 200:
                        m2 = re.search(r"/releases/tag/([vV0-9][^\"'/\s]*)", rr.text or "")
                        if m2:
                            tag = m2.group(1)
                except Exception as e2:
                    self.log("发布页检测失败：%s" % e2)

            if not tag:
                self.log("检查更新失败：无法获取版本（可开启代理后重试，或稍后再试）")
                return

            self.log("仓库最新版本：%s" % tag)
            if version_newer(tag, APP_VERSION):
                self.log("发现新版本，请到 GitHub Releases 下载更新")
                if url:
                    self.log("发布页面：%s" % url)
                    try:
                        import webbrowser
                        webbrowser.open(url)
                    except Exception:
                        pass
            else:
                if version_newer(APP_VERSION, tag):
                    self.log("本地版本 v%s 新于仓库 %s" % (APP_VERSION, str(tag).lstrip("v")))
                else:
                    self.log("当前已是最新版本")
        except Exception as e:
            msg = str(e)
            if "403" in msg or "rate limit" in msg.lower():
                self.log("检查更新失败：GitHub 限流，请稍后再试或先启动代理后重试")
            else:
                self.log("检查更新失败：%s" % e)

    def startup(self):
        """分阶段启动，减轻首屏卡顿。"""
        try:
            self.load_settings()
        except Exception as e:
            try:
                self.log("加载设置失败：%s" % e)
            except Exception:
                pass
        try:
            if hasattr(self, "app_ver_label"):
                self.app_ver_label.configure(text="v%s" % APP_VERSION)
        except Exception:
            pass
        self.after(120, self._startup_refresh_list)
        self.after(200, self._startup_core)
        self.after(600, self._startup_tray_hotkeys)
        self.after(2000, self.update_home_stats)
        try:
            self.after(1500, self.schedule_subscription_refresh)
        except Exception:
            pass
        try:
            self.after(2500, self.schedule_health_check)
        except Exception:
            pass
        if getattr(self, "start_minimized", False) and TRAY_AVAILABLE:
            self.after(800, self.withdraw)
            self.log("已按设置启动后最小化到托盘")
        if getattr(self, "auto_connect", False) and self.nodes:
            self.log("已开启启动自动连接，正在启动代理...")
            self.after(1800, self.start_proxy_thread)

    def _startup_refresh_list(self):
        if not getattr(self, "_need_list_refresh", False) and not (getattr(self, "nodes", None) or []):
            return
        try:
            self._need_list_refresh = False
        except Exception:
            pass
        try:
            self.refresh_node_list(keep_selection=True)
        except Exception:
            pass

    def _startup_core(self):
        try:
            self.prepare_core()
        except Exception:
            pass
        # 版本探测放到后台，避免卡住首屏
        def _probe():
            ver = "未知"
            try:
                ver = get_xray_version(getattr(self, "xray_path", None) or find_xray())
            except Exception:
                ver = "未知"
            self._xray_ver = ver
            try:
                self.after(0, self.refresh_version_label)
            except Exception:
                pass
        try:
            Thread(target=_probe, daemon=True).start()
        except Exception:
            try:
                self._xray_ver = get_xray_version(getattr(self, "xray_path", None) or find_xray())
                self.refresh_version_label()
            except Exception:
                self._xray_ver = "未知"

    def _startup_tray_hotkeys(self):
        try:
            self.start_hotkey_listener()
        except Exception:
            pass
        if TRAY_AVAILABLE:
            try:
                self.setup_tray()
            except Exception as e:
                self.log("托盘初始化失败：%s" % e)
        else:
            self.log("系统托盘不可用（缺少 pystray）")

    def prepare_core(self):
        xray_exe = self.core_dir / "xray.exe"
        if xray_exe.exists():
            self.xray_path = xray_exe
            self.log("已检测到核心文件")
            # wintun 仅在缺失时补齐，避免每次启动做磁盘扫描
            try:
                if not (self.core_dir / "wintun.dll").exists():
                    ensure_wintun(self.core_dir, log_fn=None)
            except Exception:
                pass
            return
        try:
            bundled = get_resource_path("core/xray.exe")
            if bundled.exists():
                shutil.copy2(bundled, xray_exe)
                self.xray_path = xray_exe
                self.log("已提取内置核心")
                return
        except Exception as e:
            self.log(f"提取内置核心失败: {e}")
        local_core = self.base_dir / "core" / "xray.exe"
        if local_core.exists() and local_core != xray_exe:
            shutil.copy2(local_core, xray_exe)
            self.log("已使用目录内核心")
            return
        self.log("未找到核心文件，请确保 core 目录完整")

    def on_mode_change(self, value=None):
        self.proxy_mode = self.mode_combo.get() or PROXY_MODE_DEFAULT
        self.log(f"代理模式已切换为：{self.proxy_mode}")
        self.save_settings()
        if self.is_running:
            self.log("模式已更改，请停止后重新启动代理以生效")

    def on_tray_option(self):
        self.close_to_tray = bool(self.tray_check.get())
        self.save_settings()
        self.log(f"关闭到托盘：{'开启' if self.close_to_tray else '关闭'}")

    def on_autostart_option(self):
        self.auto_start = bool(self.autostart_check.get())
        ok = self.set_auto_start(self.auto_start)
        if ok:
            self.log(f"开机自启：{'已开启' if self.auto_start else '已关闭'}")
        else:
            self.log("设置开机自启失败")
            # 回滚勾选
            if self.auto_start:
                self.autostart_check.deselect()
                self.auto_start = False
            else:
                self.autostart_check.select()
                self.auto_start = True
        self.save_settings()

    def on_autoconnect_option(self):
        self.auto_connect = bool(self.autoconnect_check.get())
        self.save_settings()
        self.log(f"启动时自动连接：{'开启' if self.auto_connect else '关闭'}")

    def on_minimized_option(self):
        self.start_minimized = bool(self.minimized_check.get())
        self.save_settings()
        self.log(f"启动后最小化：{'开启' if self.start_minimized else '关闭'}")

    def on_theme_change(self, value=None):
        self.theme_label = self.theme_combo.get() or "跟随系统"
        mode = THEME_MAP.get(self.theme_label, "System")
        ctk.set_appearance_mode(mode)
        self.save_settings()
        self.log(f"主题已切换：{self.theme_label}")

    def connectivity_test_thread(self):
        Thread(target=self.connectivity_test, daemon=True).start()

    def connectivity_test(self):
        """连通性：不强制要求已启动代理。
        - 先测当前节点 TCP 端口是否通
        - 若已启动代理，再经代理测 Google/YouTube
        - 若未启动，仅做节点 TCP + 本机直连参考
        """
        self.log("---------- 连通性测试 ----------")
        node = None
        try:
            node = self.get_selected_node()
        except Exception:
            node = self.current_node
        # 1) 节点 TCP
        if node and node.get("address") and node.get("port"):
            host = str(node.get("address"))
            port = int(node.get("port") or 0)
            try:
                import socket
                t0 = time.perf_counter()
                s = socket.create_connection((host, port), timeout=5)
                s.close()
                ms = int((time.perf_counter() - t0) * 1000)
                self.log(f"  节点 TCP {host}:{port}: 通 ({ms}ms)")
            except Exception as e:
                self.log(f"  节点 TCP {host}:{port}: 不通 ({e})")
        else:
            self.log("  未选择节点，跳过节点 TCP 测试")

        # 2) HTTP 目标
        targets = list(getattr(self, "connectivity_urls", None) or DEFAULT_CONNECTIVITY_URLS)
        proxies = None
        if self.is_running:
            _, http_port = self.get_ports()
            proxies = {
                "http": f"http://127.0.0.1:{http_port}",
                "https": f"http://127.0.0.1:{http_port}",
            }
            self.log("  （经当前代理测试网页）")
        else:
            self.log("  （未启动代理，以下为直连参考，失败属正常）")

        ok_count = 0
        for url, name in targets:
            try:
                t0 = time.perf_counter()
                r = requests.get(url, proxies=proxies, timeout=8, allow_redirects=True)
                ms = int((time.perf_counter() - t0) * 1000)
                if r.status_code in (200, 204, 301, 302):
                    self.log(f"  {name}: 成功 {ms}ms (HTTP {r.status_code})")
                    ok_count += 1
                else:
                    self.log(f"  {name}: 异常 HTTP {r.status_code} ({ms}ms)")
            except Exception as e:
                self.log(f"  {name}: 失败 ({e})")
        self.log(f"连通性结果：{ok_count}/{len(targets)} 成功")
        if self.is_running and ok_count == 0:
            self.log("提示：代理可能未真正可用，请更换节点后重试")

    def on_refresh_change(self, value=None):
        if value is not None:
            self.refresh_label = str(value)
        elif getattr(self, "refresh_interval_combo", None) is not None:
            try:
                self.refresh_label = self.refresh_interval_combo.get() or "不自动更新"
            except Exception:
                self.refresh_label = getattr(self, "refresh_label", "不自动更新") or "不自动更新"
        self.refresh_label = getattr(self, "refresh_label", None) or "不自动更新"
        self.save_settings()
        self.schedule_subscription_refresh()
        self.log(f"订阅定时更新：{self.refresh_label}")

    def apply_custom_refresh(self):
        try:
            raw = ""
            if hasattr(self, "refresh_custom_entry"):
                raw = self.refresh_custom_entry.get().strip()
            elif hasattr(self, "custom_refresh_entry"):
                raw = self.custom_refresh_entry.get().strip()
            hours = float(raw)
            if hours <= 0:
                self.log("请输入大于 0 的小时数")
                return
            self.refresh_label = "自定义"
            self.settings_refresh_hours = hours
            try:
                if getattr(self, "refresh_interval_combo", None) is not None:
                    self.refresh_interval_combo.set("自定义")
            except Exception:
                pass
            self.save_settings()
            self.schedule_subscription_refresh()
            self.log(f"自定义更新间隔：{hours} 小时")
        except Exception:
            self.log("输入无效，请输入数字（如 0.5、2、36）")



    def _click_action(self, name: str, fn):
        """右侧功能键统一记录点击，便于确认操作已触发。"""
        try:
            self.log("操作：%s" % name)
        except Exception:
            pass
        try:
            return fn()
        except Exception as e:
            try:
                self.log("%s 失败：%s" % (name, e))
            except Exception:
                pass
            return None


    def on_notify_option(self):
        try:
            self.notify_enabled = bool(self.notify_check.get())
        except Exception:
            self.notify_enabled = True
        try:
            self.log("重要事件通知：%s" % ("已开启" if self.notify_enabled else "已关闭"))
        except Exception:
            pass
        try:
            self.save_settings()
        except Exception:
            pass

    def on_health_check_option(self):
        try:
            self.health_check_enabled = bool(self.health_check.get())
        except Exception:
            self.health_check_enabled = True
        try:
            self.log("节点健康巡检：%s" % ("已开启" if self.health_check_enabled else "已关闭"))
        except Exception:
            pass
        try:
            self.save_settings()
        except Exception:
            pass
        self.schedule_health_check()

    def schedule_health_check(self):
        job = getattr(self, "_health_job", None)
        if job is not None:
            try:
                self.after_cancel(job)
            except Exception:
                pass
            self._health_job = None
        if not getattr(self, "health_check_enabled", False):
            return
        try:
            mins = max(1, int(getattr(self, "health_check_interval_min", 5) or 5))
        except Exception:
            mins = 5
        ms = mins * 60 * 1000

        def _tick():
            try:
                Thread(target=self._health_check_worker, daemon=True).start()
            except Exception:
                pass
            self.schedule_health_check()

        self._health_job = self.after(ms, _tick)

    def health_check_once_thread(self):
        Thread(target=self._health_check_worker, daemon=True).start()

    def _health_check_worker(self):
        """轻量巡检：仅探测当前代理/节点，不强制切换。"""
        if getattr(self, "_halt_actions", False):
            return
        if not getattr(self, "is_running", False):
            return
        node = getattr(self, "current_node", None) or getattr(self, "_pending_node", None)
        if not node:
            return
        name = node.get("name") or "当前节点"
        ok = False
        detail = ""
        try:
            host = str(node.get("address") or "")
            port = int(node.get("port") or 0)
            if host and port:
                lat = tcp_ping(host, port, timeout=3.0)
                ok = lat is not None and int(lat) >= 0
                detail = ("TCP %sms" % lat) if ok else "TCP 失败"
            else:
                detail = "无节点地址"
        except Exception as e:
            ok = False
            detail = str(e)[:80]
        # 若代理在跑，再经本地端口做一次轻量探测
        if getattr(self, "is_running", False):
            local_ok = False
            try:
                import socket as _s
                for _p in (
                    int(getattr(self, "socks_port", None) or 10808),
                    int(getattr(self, "http_port", None) or 10809),
                ):
                    try:
                        ss = _s.create_connection(("127.0.0.1", int(_p)), timeout=1.2)
                        ss.close()
                        local_ok = True
                        break
                    except Exception:
                        continue
            except Exception:
                local_ok = False
            if local_ok:
                detail = (detail + " / 本地端口OK") if ok else "本地端口OK"
                ok = True
            else:
                if bool(getattr(self, "tun_enabled", False)) or bool(getattr(self, "_restarting", False)):
                    pass
                else:
                    detail = (detail + " / 本地端口异常") if ok else "本地端口异常"
        msg = "健康巡检：%s → %s（%s）" % (name, "正常" if ok else "异常", detail)
        try:
            self.after(0, lambda m=msg: self.log(m))
        except Exception:
            pass

    def export_full_backup(self):
        """一键导出完整备份（节点+设置+规则）。"""
        try:
            from tkinter import filedialog
        except Exception:
            self.log("无法打开文件对话框")
            return
        path = filedialog.asksaveasfilename(
            title="备份配置",
            defaultextension=".json",
            initialfile="Mobility-backup-" + APP_VERSION + ".json",
            filetypes=[("JSON", "*.json"), ("All", "*.*")],
        )
        if not path:
            return
        try:
            self.save_settings()
            raw = self.settings_path.read_text(encoding="utf-8")
            data = json.loads(raw) if raw.strip() else {}
            data["_backup_meta"] = {
                "app": "Mobility",
                "version": APP_VERSION,
                "exported_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            }
            Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            self.log("已备份配置：" + path)
        except Exception as e:
            self.log("备份失败：%s" % e)

    def schedule_subscription_refresh(self):
        # 取消旧定时
        job = getattr(self, "_refresh_job", None)
        if job is not None:
            try:
                self.after_cancel(job)
            except Exception:
                pass
            self._refresh_job = None

        label = getattr(self, "refresh_label", None) or "不自动更新"
        hours = 0.0
        try:
            if getattr(self, "refresh_interval_combo", None) is not None:
                label = self.refresh_interval_combo.get() or label
        except Exception:
            pass
        hours = float(REFRESH_HOURS.get(label, 0) or 0)
        if label == "自定义" or hours <= 0:
            hours = float(getattr(self, "settings_refresh_hours", 0) or getattr(self, "_custom_refresh_hours", 0) or 0)
        if not hours or hours <= 0:
            return
        ms = int(float(hours) * 3600 * 1000)

        fail_n = int(getattr(self, "_sub_refresh_fail_count", 0) or 0)
        if fail_n >= 3:
            ms = int(ms * min(3.0, 1.0 + fail_n * 0.5))

        def _tick():
            try:
                if hasattr(self, "refresh_all_subs_thread"):
                    self.refresh_all_subs_thread()
                else:
                    self.load_nodes_thread()
            except Exception:
                try:
                    self.load_nodes_thread()
                except Exception:
                    pass
            self.schedule_subscription_refresh()

        self._refresh_job = self.after(ms, _tick)


    def _auto_refresh_sub(self):
        pass  # 静默自动更新
        if self.subscription_url:
            self.entry.delete(0, "end")
            self.entry.insert(0, self.subscription_url)
            self.load_nodes_thread()
        else:
            self.log("无订阅地址，跳过定时更新")
        # 继续下一轮
        self.schedule_subscription_refresh()


    def next_clipboard_group_name(self) -> str:
        """每次剪贴板导入使用新组：单节点（No.1）…"""
        max_n = 0
        for n in list(getattr(self, "nodes", None) or []):
            if not isinstance(n, dict):
                continue
            g = str(n.get("_group") or n.get("group") or "")
            m = re.search(r"单节点[：:(（\[]?\s*No\.?\s*(\d+)", g, re.I)
            if m:
                try:
                    max_n = max(max_n, int(m.group(1)))
                except Exception:
                    pass
        return "单节点（No.%d）" % (max_n + 1)

    def list_merge_target_groups(self, exclude: str = "") -> list:
        names = []
        seen = set()
        for n in list(getattr(self, "nodes", None) or []):
            if not isinstance(n, dict):
                continue
            g = str(n.get("_group") or n.get("group") or "").strip()
            if not g or g.startswith("收藏"):
                continue
            if exclude and g == exclude:
                continue
            if g not in seen:
                seen.add(g)
                names.append(g)
        try:
            names.sort(key=lambda x: group_order_key(x))
        except Exception:
            names.sort()
        return names

    def merge_nodes_to_group(self, nodes: list, target_group: str):
        target = (target_group or "").strip()
        if not target or not nodes:
            return 0
        try:
            if target.startswith("本地"):
                target = normalize_group_name(target, local=True)
            else:
                target = normalize_group_name(target, local=False)
        except Exception:
            pass
        keys = set()
        for n in nodes:
            if isinstance(n, dict):
                try:
                    keys.add(node_key(n))
                except Exception:
                    keys.add(id(n))
        moved = 0
        for n in list(getattr(self, "nodes", None) or []):
            if not isinstance(n, dict):
                continue
            try:
                k = node_key(n)
            except Exception:
                k = id(n)
            if k in keys:
                n["_group"] = target
                n["group"] = target
                moved += 1
        try:
            self.save_settings()
        except Exception:
            try:
                self.save_settings()
            except Exception:
                pass
        try:
            self.refresh_node_list(keep_selection=True, resort=True)
        except Exception:
            pass
        self.log("已合并 %d 个节点到「%s」" % (moved, target))
        return moved


    def ask_duplicate_nodes_policy(self, dup_count: int, samples: list) -> str:
        """弹窗询问重复节点处理：overwrite / keep / cancel。"""
        result = {"choice": "keep"}
        try:
            win = ctk.CTkToplevel(self)
            win.title("发现重复节点")
            win.geometry("420x280")
            win.transient(self)
            try:
                win.grab_set()
            except Exception:
                pass
            try:
                win.focus_force()
            except Exception:
                pass
            ctk.CTkLabel(
                win,
                text="发现 %s 个重复节点" % int(dup_count),
                font=("Microsoft YaHei UI", 15, "bold"),
            ).pack(anchor="w", padx=20, pady=(16, 6))
            sample = "、".join([str(x)[:28] for x in (samples or [])[:5]])
            if sample:
                ctk.CTkLabel(
                    win,
                    text="例如：%s%s" % (sample, "…" if dup_count > 5 else ""),
                    font=("Microsoft YaHei UI", 12),
                    text_color=("gray40", "gray60"),
                    wraplength=380,
                    justify="left",
                ).pack(anchor="w", padx=20, pady=(0, 8))
            ctk.CTkLabel(
                win,
                text="请选择处理方式：\n· 覆盖：用新导入的节点替换已有重复项\n· 保留：跳过重复，只加入新节点\n· 取消：放弃本次导入",
                font=("Microsoft YaHei UI", 12),
                justify="left",
            ).pack(anchor="w", padx=20, pady=6)

            def set_choice(c):
                result["choice"] = c
                try:
                    win.grab_release()
                except Exception:
                    pass
                try:
                    win.destroy()
                except Exception:
                    pass

            bf = ctk.CTkFrame(win, fg_color="transparent")
            bf.pack(fill="x", padx=20, pady=16)
            ctk.CTkButton(bf, text="覆盖", width=90, fg_color="#DC2626", command=lambda: set_choice("overwrite")).pack(side="left", padx=4)
            ctk.CTkButton(bf, text="保留", width=90, command=lambda: set_choice("keep")).pack(side="left", padx=4)
            ctk.CTkButton(bf, text="取消", width=90, fg_color="gray50", command=lambda: set_choice("cancel")).pack(side="right", padx=4)
            try:
                win.protocol("WM_DELETE_WINDOW", lambda: set_choice("cancel"))
            except Exception:
                pass
            try:
                win.lift()
                win.focus_force()
                self.update_idletasks()
            except Exception:
                pass
            try:
                self.wait_window(win)
            except Exception:
                try:
                    win.wait_window()
                except Exception:
                    pass
        except Exception as e:
            try:
                self.log("重复节点对话框失败：%s（默认保留）" % e)
            except Exception:
                pass
            result["choice"] = "keep"
        return result.get("choice") or "keep"

    def ask_duplicate_nodes_policy_from_thread(self, dup_count: int, samples: list) -> str:
        """弹出重复节点对话框并等待结果。
        主线程必须直接弹窗；工作线程用 after + Event。禁止在主线程 Event.wait（会卡死）。
        """
        on_main = False
        try:
            on_main = threading.current_thread() is threading.main_thread()
        except Exception:
            on_main = True
        if on_main:
            try:
                return self.ask_duplicate_nodes_policy(dup_count, samples)
            except Exception:
                return "keep"

        result = {"choice": "keep"}
        ev = threading.Event()

        def _ui():
            try:
                result["choice"] = self.ask_duplicate_nodes_policy(dup_count, samples)
            except Exception:
                result["choice"] = "keep"
            finally:
                try:
                    ev.set()
                except Exception:
                    pass

        try:
            self.after(0, _ui)
            if not ev.wait(timeout=120):
                result["choice"] = "keep"
        except Exception:
            result["choice"] = "keep"
        return result.get("choice") or "keep"

    def merge_nodes_with_dup_policy(self, existing: list, incoming: list, context: str = "导入") -> list | None:
        """合并节点；若有重复则询问覆盖/保留/取消。返回 None 表示用户取消。"""
        existing = [n for n in (existing or []) if isinstance(n, dict)]
        incoming = [n for n in (incoming or []) if isinstance(n, dict)]
        if not incoming:
            return list(existing)

        old_map = {}
        for n in existing:
            k = node_dup_key(n)
            if k:
                old_map[k] = n

        dups = []
        for n in incoming:
            k = node_dup_key(n)
            if k and k in old_map:
                dups.append(n)

        policy = "keep"
        if dups:
            names = [str(n.get("name") or n.get("address") or "节点") for n in dups[:8]]
            try:
                self.log("提示：%s 发现 %s 个重复节点" % (context, len(dups)))
            except Exception:
                pass
            try:
                policy = self.ask_duplicate_nodes_policy_from_thread(len(dups), names)
            except Exception:
                policy = "keep"
            if policy == "cancel":
                try:
                    self.log("%s已取消（存在重复节点）" % context)
                except Exception:
                    pass
                return None
            try:
                self.log("%s重复节点处理：%s" % (context, "覆盖" if policy == "overwrite" else "保留"))
            except Exception:
                pass

        if policy == "overwrite":
            drop = set(node_dup_key(n) for n in dups if node_dup_key(n))
            base = [n for n in existing if node_dup_key(n) not in drop]
            seen = set()
            new_list = []
            for n in incoming:
                k = node_dup_key(n)
                if not k:
                    new_list.append(n)
                    continue
                if k in seen:
                    for i in range(len(new_list) - 1, -1, -1):
                        if node_dup_key(new_list[i]) == k:
                            new_list[i] = n
                            break
                else:
                    seen.add(k)
                    new_list.append(n)
            return base + new_list

        seen = set(node_dup_key(n) for n in existing if node_dup_key(n))
        merged = list(existing)
        for n in incoming:
            k = node_dup_key(n)
            if k and k in seen:
                continue
            if k:
                seen.add(k)
            merged.append(n)
        return merged

    
    def _tree_select_all(self, event=None):
        try:
            if hasattr(self, "tree") and self.tree is not None:
                children = self.tree.get_children()
                if children:
                    self.tree.selection_set(children)
            return "break"
        except Exception:
            return None

    def _tree_copy_nodes(self, event=None):
        try:
            tree = getattr(self, "tree", None)
            if tree is None:
                return None
            sel = tree.selection()
            if not sel:
                return None
            lines = []
            for iid in sel:
                n = None
                try:
                    n = (getattr(self, "_tree_iid_node", {}) or {}).get(iid)
                except Exception:
                    n = None
                if not isinstance(n, dict):
                    continue
                raw = (n.get("raw") or "").strip()
                if raw:
                    lines.append(raw)
                else:
                    # 退化为可读信息
                    lines.append("%s	%s	%s	%s" % (
                        n.get("protocol") or "", n.get("name") or "",
                        n.get("address") or "", n.get("port") or "",
                    ))
            if lines:
                text = "\n".join(lines)
                try:
                    self.clipboard_clear()
                    self.clipboard_append(text)
                except Exception:
                    pass
                try:
                    self.log("已复制 %d 条节点" % len(lines))
                except Exception:
                    pass
            return "break"
        except Exception:
            return None

    def _tree_paste_nodes(self, event=None):
        try:
            if getattr(self, "is_testing", False):
                return "break"
            # 若焦点在输入框则不拦截
            try:
                w = self.focus_get()
                cls = w.__class__.__name__ if w is not None else ""
                if "Entry" in cls or "Text" in cls:
                    return None
            except Exception:
                pass
            try:
                text = self.clipboard_get()
            except Exception:
                text = ""
            text = (text or "").strip()
            if not text:
                return "break"
            # 复用剪贴板导入逻辑（单节点/多链接）
            try:
                self.import_clipboard()
            except Exception:
                try:
                    Thread(target=self.import_clipboard, daemon=True).start()
                except Exception:
                    pass
            return "break"
        except Exception:
            return None

    def import_clipboard_thread(self):
        Thread(target=self.import_clipboard, daemon=True).start()

    def import_clipboard(self):
        try:
            text = self.clipboard_get()
        except Exception:
            text = ""
        text = (text or "").strip()
        if not text:
            self.log("剪贴板为空")
            return
        self.log("正在从剪贴板解析...")
        # 订阅 URL：走多订阅合并加载，不清空已有组
        if text.startswith(("http://", "https://")):
            try:
                self.entry.delete(0, "end")
                self.entry.insert(0, text)
            except Exception:
                pass
            self.subscription_url = text
            self.load_nodes()
            return
        nodes = parse_nodes_any(text) or parse_subscription_content(text) or []
        if not nodes and "://" in text:
            # 多行 URI
            for line in text.splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                try:
                    node = parse_link(line)
                except Exception:
                    node = None
                if node:
                    nodes.append(node)
            if not nodes:
                try:
                    node = parse_link(text.strip())
                except Exception:
                    node = None
                if node:
                    nodes = [node]
        if not nodes:
            self.log("剪贴板中未识别到有效节点或订阅链接")
            return
        try:
            group_name = self.next_clipboard_group_name()
        except Exception:
            group_name = "单节点（No.1）"
        for n in nodes:
            if isinstance(n, dict):
                n["_group"] = group_name
                n["group"] = group_name
        try:
            self._active_test_group = group_name
        except Exception:
            pass
        # 与已有节点合并，绝不整体覆盖
        seen = set()
        merged = []
        for n in list(self.nodes or []):
            if not isinstance(n, dict):
                continue
            key = "%s|%s|%s|%s" % (n.get("protocol"), n.get("address"), n.get("port"), n.get("name"))
            if key in seen:
                continue
            seen.add(key)
            merged.append(n)
        added = 0
        for n in nodes:
            if not isinstance(n, dict):
                continue
            key = "%s|%s|%s|%s" % (n.get("protocol"), n.get("address"), n.get("port"), n.get("name"))
            if key in seen:
                continue
            seen.add(key)
            merged.append(n)
            added += 1
        self.nodes = merged
        self.group_nodes_by_sub = True
        try:
            if not hasattr(self, "_collapsed_groups") or not isinstance(self._collapsed_groups, set):
                self._collapsed_groups = set()
            self._collapsed_groups.add(group_name)
        except Exception:
            pass
        def _ui():
            try:
                self.refresh_node_list(keep_selection=True)
            except Exception:
                pass
            try:
                self.save_settings()
            except Exception:
                pass
            self.log("剪贴板导入成功：新增 %s 个，合计 %s（其它订阅/本地已保留）" % (added, len(self.nodes)))
        try:
            self.after(0, _ui)
        except Exception:
            _ui()

    def scan_screen_qr_thread(self):
        # 改为主线程弹窗，用户确认后再截屏（类似身份验证器扫码）
        self.after(0, self.open_qr_scanner_dialog)

    def open_qr_scanner_dialog(self):
        """屏幕扫码：先展示取景界面，用户点击「开始识别」再截屏。"""
        win = ctk.CTkToplevel(self)
        win.title("扫描二维码")
        win.geometry("380x420")
        win.attributes("-topmost", True)
        try:
            win.grab_set()
        except Exception:
            pass

        ctk.CTkLabel(win, text="扫描节点二维码", font=("Microsoft YaHei UI", 16, "bold")).pack(pady=(16, 4))
        ctk.CTkLabel(
            win,
            text="请将订阅/节点二维码完整显示在屏幕上\n（可先把本窗口移开），再点击下方按钮",
            font=("Microsoft YaHei UI", 12),
            text_color=("gray40", "gray60"),
            justify="center",
        ).pack(pady=(0, 10))

        # 简易取景框
        frame = ctk.CTkFrame(win, width=240, height=240, fg_color=("gray90", "gray20"), corner_radius=12)
        frame.pack(pady=8)
        frame.pack_propagate(False)
        ctk.CTkLabel(
            frame,
            text="▢\n\n将二维码置于屏幕可见区域\n\n▢",
            font=("Microsoft YaHei UI", 14),
            text_color=("#2563EB", "#60A5FA"),
            justify="center",
        ).pack(expand=True)

        status = ctk.CTkLabel(win, text="等待开始…", font=("Microsoft YaHei UI", 12))
        status.pack(pady=8)

        btn_row = ctk.CTkFrame(win, fg_color="transparent")
        btn_row.pack(side="bottom", fill="x", padx=20, pady=16)

        def do_close():
            try:
                win.grab_release()
            except Exception:
                pass
            win.destroy()

        def do_scan():
            status.configure(text="3 秒后截屏，请露出二维码…")
            scan_btn.configure(state="disabled")

            def _countdown(n):
                if n > 0:
                    status.configure(text="%d 秒后截屏…" % n)
                    win.after(1000, lambda: _countdown(n - 1))
                else:
                    status.configure(text="正在截屏识别…")
                    Thread(target=self._scan_screen_qr_worker, args=(win, status, scan_btn), daemon=True).start()

            # 先隐藏扫码窗，避免挡到二维码
            try:
                win.withdraw()
            except Exception:
                pass
            self.after(300, lambda: _countdown(2))

        scan_btn = ctk.CTkButton(btn_row, text="开始识别", width=120, height=36, fg_color="#2563EB", command=do_scan)
        scan_btn.pack(side="right")
        ctk.CTkButton(btn_row, text="取消", width=90, height=36, command=do_close).pack(side="right", padx=(0, 8))

    def _scan_screen_qr_worker(self, win, status_label, scan_btn):
        def ui(msg, reopen=False):
            def _():
                try:
                    if reopen:
                        win.deiconify()
                        win.lift()
                    status_label.configure(text=msg)
                    scan_btn.configure(state="normal")
                except Exception:
                    pass
            self.after(0, _)

        try:
            from PIL import ImageGrab
        except Exception:
            ui("缺少 Pillow，无法截屏", reopen=True)
            return

        try:
            img = ImageGrab.grab()
        except Exception as e:
            ui("截屏失败：%s" % e, reopen=True)
            return

        texts = []
        try:
            from pyzbar.pyzbar import decode as zbar_decode
            for obj in zbar_decode(img):
                try:
                    texts.append(obj.data.decode("utf-8", errors="ignore"))
                except Exception:
                    pass
        except Exception:
            pass
        if not texts:
            try:
                import cv2
                import numpy as np
                arr = np.array(img.convert("RGB"))
                arr = arr[:, :, ::-1]
                det = cv2.QRCodeDetector()
                val, _, _ = det.detectAndDecode(arr)
                if val:
                    texts.append(val)
                # multi
                try:
                    ok, decoded, _, _ = det.detectAndDecodeMulti(arr)
                    if ok and decoded:
                        for v in decoded:
                            if v and v not in texts:
                                texts.append(v)
                except Exception:
                    pass
            except Exception:
                pass

        if not texts:
            self.log("未识别到二维码。请把二维码完整显示在屏幕上后重试")
            ui("未识别到二维码，请重试", reopen=True)
            return

        self.log("识别到 %d 个二维码" % len(texts))
        # 复用原有导入逻辑
        try:
            self._import_qr_texts(texts)
            ui("导入成功", reopen=True)
            self.after(1000, lambda: win.destroy() if win.winfo_exists() else None)
        except Exception as e:
            self.log("扫码导入失败：%s" % e)
            ui("导入失败：%s" % e, reopen=True)

    def _import_qr_texts(self, texts):
        """解析扫码文本并入订阅/节点。"""
        from urllib.parse import urlparse
        added_nodes = []
        for i, text in enumerate(texts):
            text = (text or "").strip()
            if not text:
                continue
            self.log("二维码%d：%s%s" % (i + 1, text[:80], "..." if len(text) > 80 else ""))
            low = text.lower()
            if low.startswith("http://") or low.startswith("https://"):
                try:
                    nm = (urlparse(text).netloc or "")[:20] or ("扫码订阅%d" % (len(self.subscriptions) + 1))
                except Exception:
                    nm = "扫码订阅%d" % (len(self.subscriptions) + 1)
                self.subscriptions.append({"name": nm, "url": text})
                self.subscription_url = text
                try:
                    self.entry.delete(0, "end")
                    self.entry.insert(0, text)
                    self.load_nodes_thread()
                except Exception:
                    pass
            else:
                node = None
                try:
                    node = parse_link(text)
                except Exception:
                    node = None
                if node:
                    added_nodes.append(node)
                else:
                    try:
                        more = parse_subscription_content(text)
                        if more:
                            added_nodes.extend(more)
                    except Exception:
                        pass
        if added_nodes:
            try:
                gname = self.next_clipboard_group_name()
            except Exception:
                gname = "单节点（No.1）"
            for n in added_nodes:
                if isinstance(n, dict):
                    n["_group"] = gname
                    n["group"] = gname
            seen = set()
            merged = []
            for n in list(self.nodes or []) + list(added_nodes):
                if not isinstance(n, dict):
                    continue
                key = "%s|%s|%s|%s" % (n.get("protocol"), n.get("address"), n.get("port"), n.get("name"))
                if key in seen:
                    continue
                seen.add(key)
                merged.append(n)
            self.nodes = merged
            self.group_nodes_by_sub = True
            try:
                if not hasattr(self, "_collapsed_groups") or not isinstance(self._collapsed_groups, set):
                    self._collapsed_groups = set()
                self._collapsed_groups.add(gname)
            except Exception:
                pass
        def _ui():
            self.refresh_node_list(keep_selection=True)
            try:
                self.refresh_sub_select()
            except Exception:
                pass
            self.save_settings()
            self.log("扫码导入完成，当前共 %d 个节点（已合并保留其它组）" % len(self.nodes))
        self.after(0, _ui)

    def show_node_qr(self):
        """为当前节点或订阅链接生成二维码，方便手机扫描。"""
        content = ""
        title = "二维码"
        node = None
        try:
            node = self.get_selected_node()
        except Exception:
            node = self.current_node
        if node and node.get("raw"):
            content = node.get("raw") or ""
            title = f"节点：{node.get('name') or ''}"
        if not content:
            url = ""
            try:
                url = self.entry.get().strip()
            except Exception:
                pass
            if not url:
                url = self.subscription_url or ""
            if url.startswith(("http://", "https://")):
                content = url
                title = "订阅链接"
            elif url and "://" in url:
                content = url
                title = "节点链接"
        if not content:
            self.log("请先选择节点，或在订阅框填入链接后再生成二维码")
            return
        try:
            import qrcode
            from PIL import Image, ImageTk
        except Exception:
            self.log("缺少 qrcode 库，请重新构建后使用")
            return
        try:
            qr = qrcode.QRCode(version=None, error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=6, border=2)
            qr.add_data(content)
            qr.make(fit=True)
            img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
        except Exception as e:
            self.log(f"生成二维码失败：{e}")
            return

        # 弹窗显示
        try:
            import tkinter as tk
            win = ctk.CTkToplevel(self)
            win.title(title[:40] or "二维码")
            win.geometry("360x420")
            win.attributes("-topmost", True)
            ctk.CTkLabel(win, text=title[:48], font=("Microsoft YaHei UI", 13, "bold")).pack(pady=(12, 6))
            # resize for display
            disp = img.resize((280, 280), Image.Resampling.NEAREST)
            photo = ImageTk.PhotoImage(disp)
            lbl = tk.Label(win, image=photo, bg="white")
            lbl.image = photo
            lbl.pack(pady=8)
            hint = content if len(content) <= 60 else content[:57] + "..."
            ctk.CTkLabel(win, text=hint, font=("Consolas", 10), text_color=("gray40", "gray60"), wraplength=320).pack(padx=12)
            btn_row = ctk.CTkFrame(win, fg_color="transparent")
            btn_row.pack(pady=10)

            def _save():
                try:
                    from tkinter import filedialog
                    path = filedialog.asksaveasfilename(
                        defaultextension=".png",
                        filetypes=[("PNG", "*.png")],
                        initialfile="mobility-qr.png",
                    )
                    if path:
                        img.save(path)
                        self.log(f"二维码已保存：{path}")
                except Exception as e:
                    self.log(f"保存失败：{e}")

            ctk.CTkButton(btn_row, text="保存图片", width=100, command=_save).pack(side="left", padx=6)
            ctk.CTkButton(btn_row, text="关闭", width=80, command=win.destroy).pack(side="left", padx=6)
            self.log(f"已生成二维码（{title}）")
        except Exception as e:
            self.log(f"显示二维码窗口失败：{e}")

    def copy_selected_node(self):
        node = self.get_selected_node()
        if not node:
            self.log("没有可复制的节点")
            return
        raw = node.get("raw") or ""
        if not raw:
            self.log("该节点没有原始分享链接")
            return
        try:
            self.clipboard_clear()
            self.clipboard_append(raw)
            self.log(f"已复制节点链接：{node.get('name', '')}")
        except Exception as e:
            self.log(f"复制失败：{e}")

    def apply_ports(self):
        try:
            sp = int(self.socks_entry.get().strip())
            hp = int(self.http_entry.get().strip())
            if not (1 <= sp <= 65535 and 1 <= hp <= 65535):
                raise ValueError("端口范围 1-65535")
            if sp == hp:
                raise ValueError("SOCKS 与 HTTP 端口不能相同")
            self.socks_port = sp
            self.http_port = hp
            self._user_ports_locked = True
            self.save_settings()
            self.log(f"端口已应用：SOCKS={sp}  HTTP={hp}（已记住）")
            if self.is_running:
                self.log("端口已更改，请停止后重新启动代理以生效")
        except Exception as e:
            self.log(f"端口设置无效：{e}")


    def _apply_listen_ports(self, socks_port: int, http_port: int, reason: str = ""):
        """统一写入本地监听端口（属性 + 输入框）。"""
        try:
            self.socks_port = int(socks_port)
            self.http_port = int(http_port)
        except Exception:
            self.socks_port, self.http_port = 10808, 10809
        for attr, val in (("socks_entry", self.socks_port), ("http_entry", self.http_port)):
            try:
                w = getattr(self, attr, None)
                if w is not None:
                    w.delete(0, "end")
                    w.insert(0, str(val))
            except Exception:
                pass
        if reason:
            try:
                self.log(reason)
            except Exception:
                pass

    def _restore_default_ports(self):
        """停止后尽量恢复默认 10808/10809。"""
        try:
            self._apply_listen_ports(10808, 10809)
            self._ports_temporarily_switched = False
        except Exception:
            pass

    def get_ports(self):
        """输入框有值则用用户值，否则默认 10808/10809。"""
        try:
            sp_s = self._safe_widget_get("socks_entry", None)
            hp_s = self._safe_widget_get("http_entry", None)
            sp = int(str(sp_s).strip()) if sp_s is not None and str(sp_s).strip() else 10808
            hp = int(str(hp_s).strip()) if hp_s is not None and str(hp_s).strip() else 10809
            if not (1 <= sp <= 65535):
                sp = 10808
            if not (1 <= hp <= 65535):
                hp = 10809
            if sp == hp:
                hp = sp + 1 if sp < 65535 else sp - 1
            self.socks_port, self.http_port = sp, hp
            return sp, hp
        except Exception:
            self.socks_port, self.http_port = 10808, 10809
            return 10808, 10809

    def set_auto_start(self, enable: bool) -> bool:
        """写入/删除当前用户开机启动项"""
        try:
            key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
            app_name = "Mobility"
            if getattr(sys, 'frozen', False):
                cmd = f'"{sys.executable}"'
            else:
                cmd = f'"{sys.executable}" "{Path(__file__).resolve()}"'
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_ALL_ACCESS) as key:
                if enable:
                    winreg.SetValueEx(key, app_name, 0, winreg.REG_SZ, cmd)
                else:
                    try:
                        winreg.DeleteValue(key, app_name)
                    except FileNotFoundError:
                        pass
            return True
        except Exception as e:
            self.log(f"开机自启注册表操作失败：{e}")
            return False

    def make_tray_image(self):
        # 简单生成一个托盘图标
        size = 64
        image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        draw.ellipse((4, 4, size - 4, size - 4), fill=(41, 128, 185, 255))
        draw.ellipse((18, 18, size - 18, size - 18), fill=(236, 240, 241, 255))
        return image

    def load_tray_image(self, state: str = "disconnected"):
        """state: main/connected/pac/warning/disconnected"""
        name_map = {
            "main": ["logo-main-64.png", "logo-main.png"],
            "connected": ["logo-connected-64.png", "logo-connected.png"],
            "pac": ["logo-pac-64.png", "logo-pac.png"],
            "warning": ["logo-warning-64.png", "logo-warning.png"],
            "disconnected": ["logo-disconnected-64.png", "logo-disconnected.png"],
        }
        for name in name_map.get(state, name_map["disconnected"]):
            path = self.icons_dir / name
            try:
                if path.exists() and path.stat().st_size > 100:
                    img = Image.open(path).convert("RGBA")
                    img = img.resize((64, 64), Image.Resampling.LANCZOS)
                    return img
            except Exception:
                continue
        return self.make_tray_image()

    def set_tray_state(self, state: str):
        if not self.tray_icon:
            return
        try:
            self.tray_icon.icon = self.load_tray_image(state)
            labels = {
                "connected": "Mobility - 已连接",
                "pac": "Mobility - 规则模式",
                "warning": "Mobility - 警告",
                "disconnected": "Mobility - 未连接",
                "main": "Mobility",
            }
            self.tray_icon.title = labels.get(state, "Mobility")
        except Exception:
            pass

    def setup_tray(self):
        if not TRAY_AVAILABLE:
            self.log("未安装 pystray，托盘功能不可用")
            return
        if self.tray_icon is not None:
            return

        menu = pystray.Menu(
            pystray.MenuItem("显示主窗口", self.tray_show_window, default=True),
            pystray.MenuItem("启动 / 重连", self.tray_start),
            pystray.MenuItem("停止代理", self.tray_stop),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("切换最低延迟", lambda: self.after(0, self._tray_select_best)),
            pystray.MenuItem("规则 / 全局 / PAC", pystray.Menu(
                pystray.MenuItem("规则模式", lambda: self.after(0, lambda: self._tray_set_mode("规则模式"))),
                pystray.MenuItem("全局模式", lambda: self.after(0, lambda: self._tray_set_mode("全局模式"))),
                pystray.MenuItem("PAC模式", lambda: self.after(0, lambda: self._tray_set_mode("PAC模式"))),
            )),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("当前状态", lambda: self.after(0, self._tray_show_status)),
            pystray.MenuItem("托盘显示网速", lambda: self.after(0, self._toggle_tray_speed)),
            pystray.MenuItem("清除系统代理", lambda: self.after(0, self._hotkey_clear_proxy)),
            pystray.MenuItem("退出", self.tray_quit),
        )
        img = self.load_tray_image("disconnected")
        self.tray_icon = pystray.Icon("Mobility", img, "Mobility - 未连接", menu)
        Thread(target=self.tray_icon.run, daemon=True).start()
        # 不绑定 Map：CustomTkinter 在 Map+configure 下易黑屏/递归
        # 启动时清理上次异常退出残留的系统代理
        try:
            self.after(300, self.force_clear_stale_proxy)
        except Exception:
            pass


    def _on_window_map(self, event=None):
        return

    def _force_window_repaint(self):
        return

    def _on_window_visibility(self, event=None):
        return

    def _on_window_unmap(self, event=None):
        return


    def tray_show_window(self, icon=None, item=None):
        def _do():
            try:
                self._suspend_ui_refresh = False
                self._restoring_window = False
            except Exception:
                pass
            try:
                st = str(self.state() or "")
                if st in ("withdrawn", "iconic"):
                    self.deiconify()
                self.state("normal")
            except Exception:
                try:
                    self.deiconify()
                except Exception:
                    pass
            try:
                self.lift()
            except Exception:
                pass
        try:
            self.after(0, _do)
        except Exception:
            _do()


    def _ensure_speed_bar(self):
        """不再创建独立悬浮窗；网速仅写入系统托盘图标标题。"""
        self._hide_speed_bar()

    def _place_speed_bar(self):
        return

    def _hide_speed_bar(self):
        try:
            bar = getattr(self, "_speed_bar", None)
            if bar is not None:
                try:
                    if bar.winfo_exists():
                        bar.destroy()
                except Exception:
                    try:
                        bar.destroy()
                    except Exception:
                        pass
        except Exception:
            pass
        self._speed_bar = None
        self._speed_bar_label = None

    def _update_tray_speed_title(self, up_s: str = "", down_s: str = ""):
        if not getattr(self, "tray_show_speed", False):
            return
        icon = getattr(self, "tray_icon", None)
        if icon is None:
            return
        try:
            if not up_s and not down_s:
                up = getattr(self, "_speed_up", 0) or 0
                down = getattr(self, "_speed_down", 0) or 0
                if hasattr(self, "_fmt_bytes"):
                    up_s = self._fmt_bytes(up)
                    down_s = self._fmt_bytes(down)
                else:
                    up_s = str(int(up))
                    down_s = str(int(down))
            st = "运行" if getattr(self, "is_running", False) else "未运行"
            icon.title = "Mobility %s  ↑%s/s ↓%s/s" % (st, up_s, down_s)
        except Exception:
            pass

    def _toggle_tray_speed(self):
        self.tray_show_speed = not bool(getattr(self, "tray_show_speed", False))
        self.log("托盘网速显示：%s（任务栏托盘图标，无独立窗口）" % ("开启" if self.tray_show_speed else "关闭"))
        if self.tray_show_speed:
            self._live_stats_before_tray_speed = bool(getattr(self, "live_stats_enabled", False))
            try:
                self.live_stats_enabled = True
                if hasattr(self, "live_stats_var"):
                    self.live_stats_var.set(True)
            except Exception:
                pass
            try:
                if hasattr(self, "live_stats_switch"):
                    self.live_stats_switch.select()
            except Exception:
                pass
            self._hide_speed_bar()
            self._update_tray_speed_title("0", "0")
        else:
            self._hide_speed_bar()
            prev = bool(getattr(self, "_live_stats_before_tray_speed", False))
            if not prev:
                try:
                    self.live_stats_enabled = False
                    if hasattr(self, "live_stats_var"):
                        self.live_stats_var.set(False)
                    if hasattr(self, "live_stats_switch"):
                        self.live_stats_switch.deselect()
                except Exception:
                    pass
            try:
                if getattr(self, "tray_icon", None) is not None:
                    st = "运行中" if getattr(self, "is_running", False) else "未连接"
                    self.tray_icon.title = "Mobility - %s" % st
            except Exception:
                pass
        try:
            self.save_settings()
        except Exception:
            pass


    def _update_tray_speed_title(self, up_s, down_s):
        if not getattr(self, "tray_show_speed", False):
            return
        if not getattr(self, "tray_icon", None):
            return
        try:
            st = "运行" if getattr(self, "is_running", False) else "停止"
            self.tray_icon.title = "Mobility %s | ↑%s ↓%s" % (st, up_s, down_s)
        except Exception:
            pass

    def tray_start(self, icon=None, item=None):
        self.after(0, lambda: self.start_proxy_thread(from_user=True))

    def tray_stop(self, icon=None, item=None):
        self.after(0, self.stop_proxy)

    def tray_quit(self, icon=None, item=None):
        def _do():
            self.close_to_tray = False
            self.on_closing()
        self.after(0, _do)

    def _tray_set_mode(self, mode: str):
        try:
            if mode in PROXY_MODES:
                self.proxy_mode = mode
                if hasattr(self, "mode_combo"):
                    self.mode_combo.set(mode)
                self.save_settings()
                self.log("托盘切换模式：" + mode)
                if self.is_running:
                    self.stop_proxy()
                    self.after(400, self.start_proxy_thread)
        except Exception as e:
            self.log("托盘切换模式失败：%s" % e)


    def _tray_reconnect(self):
        """托盘：停止后重连当前节点。"""
        try:
            if self.is_running:
                self.stop_proxy()
            self.after(400, self.start_proxy_thread)
            self.log("托盘：重新连接当前节点")
        except Exception as e:
            self.log("托盘重连失败：%s" % e)

    def _tray_select_best(self):
        try:
            if not self.nodes:
                self.log("托盘：无节点，请先加载订阅")
                return
            self.select_best()
            if self.is_running:
                self._tray_reconnect()
            else:
                self.log("托盘：已切换到最低延迟节点（未启动，可点启动）")
        except Exception as e:
            self.log("托盘切换最快节点失败：%s" % e)

    def _tray_show_status(self):
        """托盘「查看当前状态」：写入运行日志并刷新托盘标题。"""
        try:
            st = "运行中" if self.is_running else "未运行"
            node = getattr(self, "current_node", None) or {}
            name = node.get("name") or "无"
            proto = (node.get("protocol") or "-").lower()
            lat = node.get("latency")
            lat_s = "%sms" % lat if isinstance(lat, int) and lat >= 0 else "未测速"
            mode = getattr(self, "proxy_mode", "") or "-"
            core = getattr(self, "proxy_core", "") or "-"
            msg = "状态：%s | 模式：%s | 核心：%s | [%s] %s (%s)" % (st, mode, core, proto, name, lat_s)
            self.log(msg)
            try:
                if getattr(self, "tray_icon", None) is not None:
                    self.tray_icon.title = "Mobility %s | %s" % (st, (name or "")[:28])
            except Exception:
                pass
            try:
                self.notify("当前状态", "%s | %s" % (st, (name or "")[:40]))
            except Exception:
                pass
        except Exception as e:
            try:
                self.log("读取状态失败：%s" % e)
            except Exception:
                pass


    def save_settings(self):
        try:
            slim_nodes = []
            for n in (self.nodes or []):
                if not isinstance(n, dict):
                    continue
                item = {}
                for k, v in n.items():
                    if str(k).startswith("_"):
                        continue
                    item[k] = v
                g = n.get("_group") or n.get("group")
                if g:
                    item["group"] = g
                slim_nodes.append(item)

            def read_str(attr_widget, attr_fallback, default=""):
                w = getattr(self, attr_widget, None)
                if w is not None:
                    try:
                        return str(w.get())
                    except Exception:
                        pass
                return str(getattr(self, attr_fallback, default) or default)

            def read_bool(attr_widget, attr_fallback, default=False):
                w = getattr(self, attr_widget, None)
                if w is not None:
                    try:
                        return bool(w.get())
                    except Exception:
                        pass
                return bool(getattr(self, attr_fallback, default))

            entry_txt = ""
            w = getattr(self, "entry", None)
            if w is not None:
                try:
                    entry_txt = str(w.get() or "").strip()
                except Exception:
                    entry_txt = ""

            cur = getattr(self, "current_node", None)
            selected_label = ""
            if isinstance(cur, dict):
                selected_label = cur.get("_label") or cur.get("name") or ""

            data = {
                "subscription_url": getattr(self, "subscription_url", "") or entry_txt,
                "subscriptions": list(getattr(self, "subscriptions", []) or []),
                "tun_enabled": bool(getattr(self, "tun_enabled", False)),
                "live_stats_enabled": False,
                "tun_settings": dict(getattr(self, "tun_settings", {}) or {}),
                "routing_extra_direct": getattr(self, "routing_extra_direct", "") or "",
                "routing_extra_proxy": getattr(self, "routing_extra_proxy", "") or "",
                "routing_extra_block": getattr(self, "routing_extra_block", "") or "",
                "routing_extra_ip_direct": getattr(self, "routing_extra_ip_direct", "") or "",
                "routing_extra_ip_proxy": getattr(self, "routing_extra_ip_proxy", "") or "",
                "routing_process_direct": getattr(self, "routing_process_direct", "") or "",
            "routing_process_proxy": getattr(self, "routing_process_proxy", "") or "",
            "routing_abroad_only": bool(getattr(self, "routing_abroad_only", False)),
                "policy_groups": list(getattr(self, "policy_groups", []) or []),
                "chain_proxy": dict(getattr(self, "chain_proxy", {}) or {}),
                "custom_config_text": getattr(self, "custom_config_text", "") or "",
                "custom_outbounds": list(getattr(self, "custom_outbounds", []) or []),
                "active_policy_group": getattr(self, "active_policy_group", "") or "",
                "health_check_enabled": bool(getattr(self, "health_check_enabled", False)),
                "health_check_interval_min": int(getattr(self, "health_check_interval_min", 5) or 5),
                "notify_enabled": bool(getattr(self, "notify_enabled", False)),
                "favorite_keys": list(getattr(self, "favorite_keys", []) or [])[:200],
                "recent_keys": list(getattr(self, "recent_keys", []) or [])[:20],
                "nodes": slim_nodes,
                "selected_label": selected_label,
                "test_workers": read_str("workers_combo", "test_workers", str(TEST_WORKERS_DEFAULT)),
                "proxy_mode": read_str("mode_combo", "proxy_mode", PROXY_MODE_DEFAULT),
                "close_to_tray": read_bool("tray_check", "close_to_tray", True),
                "auto_start": read_bool("autostart_check", "auto_start", False),
                "auto_connect": read_bool("autoconnect_check", "auto_connect", False),
                "socks_port": (int(getattr(self, "socks_port", 10808) or 10808)
                               if getattr(self, "_user_ports_locked", False) else 10808),
                "http_port": (int(getattr(self, "http_port", 10809) or 10809)
                              if getattr(self, "_user_ports_locked", False) else 10809),
                "user_ports_locked": bool(getattr(self, "_user_ports_locked", False)),
                "refresh_label": read_str("refresh_interval_combo", "refresh_label", "不自动更新"),
                "start_minimized": read_bool("minimized_check", "start_minimized", False),
                "theme_label": read_str("theme_combo", "theme_label", "跟随系统"),
                "allow_lan": read_bool("lan_check", "allow_lan", False),
                "direct_domains": read_str("direct_entry", "direct_domains", ""),
                "proxy_domains": read_str("proxy_entry", "proxy_domains", ""),
                "dns_mode": read_str("dns_combo", "dns_mode", "系统默认"),
                "dns_custom": read_str("dns_entry", "dns_custom", ""),
                "log_level": read_str("loglevel_combo", "log_level", "调试"),
                "proxy_core": getattr(self, "proxy_core", "Xray") or "Xray",
                "core_map": dict(getattr(self, "core_map", None) or DEFAULT_CORE_MAP),
                "test_timeout": float(getattr(self, "test_timeout", DEFAULT_TEST_TIMEOUT) or DEFAULT_TEST_TIMEOUT),
                "group_order": list(getattr(self, "_group_order", None) or []),
                "group_nodes_by_sub": bool(getattr(self, "group_nodes_by_sub", True)),
                "rule_set_urls": list(getattr(self, "rule_set_urls", []) or []),
                "connectivity_urls": [],
                "hotkey_toggle": getattr(self, "hotkey_toggle", "") or "",
                "hotkey_proxy": getattr(self, "hotkey_proxy", "") or "",
                "hotkey_start": getattr(self, "hotkey_start", "") or "",
                "hotkey_stop": getattr(self, "hotkey_stop", "") or "",
                "hotkey_clear_proxy": getattr(self, "hotkey_clear_proxy", "") or "",
                "hotkey_set_proxy": getattr(self, "hotkey_set_proxy", "") or "",
                "hotkey_pac": getattr(self, "hotkey_pac", "") or "",
                "hotkey_clipboard": getattr(self, "hotkey_clipboard", "") or "",
                "hotkey_scan_screen": getattr(self, "hotkey_scan_screen", "") or "",
                "hotkey_test_group": getattr(self, "hotkey_test_group", "") or "",
            }
            try:
                lv = getattr(self, "live_stats_var", None)
                if lv is not None:
                    data["live_stats_enabled"] = bool(lv.get())
            except Exception:
                data["live_stats_enabled"] = bool(getattr(self, "live_stats_enabled", False))

            cu_out = []
            for x in (getattr(self, "connectivity_urls", None) or DEFAULT_CONNECTIVITY_URLS or []):
                try:
                    if isinstance(x, (list, tuple)) and x:
                        cu_out.append([str(x[0]), str(x[1] if len(x) > 1 else x[0])])
                    elif isinstance(x, dict) and x.get("url"):
                        cu_out.append([str(x.get("url")), str(x.get("name") or x.get("url"))])
                except Exception:
                    continue
            data["connectivity_urls"] = cu_out

            self.settings_path.write_text(
                json.dumps(data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception as e:
            self.log(f"保存设置失败：{e}")


    def load_settings(self):
        if not self.settings_path.exists():
            return
        try:
            data = json.loads(self.settings_path.read_text(encoding="utf-8"))
            url = data.get("subscription_url") or ""
            nodes = data.get("nodes") or []
            if url:
                self.subscription_url = url
                # 启动不把 URL 填回输入框，避免误触发/界面干扰
            self.subscriptions = data.get("subscriptions") or []
            if not self.subscriptions and url.startswith("http"):
                self.subscriptions = [{"name": "订阅1", "url": url}]
            try:
                self.refresh_sub_select()
            except Exception:
                pass
            self.tun_enabled = bool(data.get("tun_enabled", False))

            cm = data.get("core_map") or {}
            self.core_map = dict(DEFAULT_CORE_MAP)
            if isinstance(cm, dict):
                for k, v in cm.items():
                    if k in self.core_map and v in CORE_OPTIONS:
                        self.core_map[k] = v
            self.proxy_core = data.get("proxy_core") or "Xray"
            try:
                if hasattr(self, "core_combo"):
                    self.core_combo.set(self.proxy_core if self.proxy_core in CORE_OPTIONS else "Xray")
            except Exception:
                pass
            try:
                self.refresh_version_label()
            except Exception:
                pass
            try:
                for proto, cb in getattr(self, "core_proto_combos", {}).items():
                    cb.set(self.core_map.get(proto, "Xray"))
            except Exception:
                pass
            self.live_stats_enabled = bool(data.get("live_stats_enabled", False))
            try:
                if hasattr(self, "live_stats_var"):
                    self.live_stats_var.set(self.live_stats_enabled)
            except Exception:
                pass
            if hasattr(self, "tun_check"):
                try:
                    if self.tun_enabled:
                        self.tun_check.select()
                    else:
                        self.tun_check.deselect()
                except Exception:
                    pass
            try:
                self.font_size = int(data.get("font_size") or 13)
            except Exception:
                self.font_size = 13
            if hasattr(self, "font_combo"):
                self.font_combo.set(str(self.font_size))
            self.hotkey_toggle = data.get("hotkey_toggle") or ""
            self.hotkey_proxy = data.get("hotkey_proxy") or ""
            self.hotkey_start = data.get("hotkey_start") or ""
            self.hotkey_stop = data.get("hotkey_stop") or ""
            # 兼容旧版单一「启停」热键
            if not self.hotkey_start and not self.hotkey_stop and self.hotkey_proxy:
                self.hotkey_start = self.hotkey_proxy
            self.hotkey_clear_proxy = data.get("hotkey_clear_proxy") or ""
            self.hotkey_pac = data.get("hotkey_pac", "") or ""
            self.hotkey_set_proxy = data.get("hotkey_set_proxy") or ""
            self.hotkey_clipboard = data.get("hotkey_clipboard") or ""
            self.hotkey_scan_screen = data.get("hotkey_scan_screen") or ""
            self.hotkey_test_group = data.get("hotkey_test_group") or ""
            ts = data.get("tun_settings") or {}
            self.tun_settings = dict(DEFAULT_TUN_SETTINGS)
            if isinstance(ts, dict):
                self.tun_settings.update(ts)
            self.routing_extra_direct = data.get("routing_extra_direct") or ""
            self.routing_extra_proxy = data.get("routing_extra_proxy") or ""
            self.routing_extra_block = data.get("routing_extra_block") or ""
            self.routing_extra_ip_direct = data.get("routing_extra_ip_direct") or ""
            self.routing_extra_ip_proxy = data.get("routing_extra_ip_proxy") or ""
            self.routing_process_direct = str(data.get("routing_process_direct", "") or "")
            self.routing_process_proxy = str(data.get("routing_process_proxy", "") or "")
            self.routing_abroad_only = bool(data.get("routing_abroad_only", False))
            self.policy_groups = list(data.get("policy_groups") or [])
            self.chain_proxy = dict(data.get("chain_proxy") or {"enabled": False, "pre_key": ""})
            self.custom_config_text = data.get("custom_config_text") or ""
            self.custom_outbounds = list(data.get("custom_outbounds") or [])
            self.active_policy_group = data.get("active_policy_group") or ""
            self.health_check_enabled = bool(data.get("health_check_enabled", True))
            self.notify_enabled = bool(data.get("notify_enabled", True))
            try:
                self.health_check_interval_min = max(1, int(data.get("health_check_interval_min") or 5))
            except Exception:
                self.health_check_interval_min = 5
            try:
                self.favorite_keys = list(data.get("favorite_keys") or [])[:200]
            except Exception:
                self.favorite_keys = []
            try:
                self.recent_keys = list(data.get("recent_keys") or [])[:20]
            except Exception:
                self.recent_keys = []
            try:
                self.test_timeout = float(data.get("test_timeout") or DEFAULT_TEST_TIMEOUT)
            except Exception:
                self.test_timeout = DEFAULT_TEST_TIMEOUT
            self.group_nodes_by_sub = bool(data.get("group_nodes_by_sub", True))
            self.rule_set_urls = data.get("rule_set_urls") if isinstance(data.get("rule_set_urls"), list) else []
            cu = data.get("connectivity_urls")
            if isinstance(cu, list) and cu:
                parsed = []
                for item in cu:
                    if isinstance(item, (list, tuple)) and item:
                        parsed.append((item[0], item[1] if len(item) > 1 else item[0]))
                    elif isinstance(item, dict) and item.get("url"):
                        parsed.append((item.get("url"), item.get("name") or item.get("url")))
                if parsed:
                    self.connectivity_urls = parsed
            try:
                self.settings_refresh_hours = float(data.get("settings_refresh_hours") or 0)
            except Exception:
                self.settings_refresh_hours = 0
            tw = str(data.get("test_workers") or TEST_WORKERS_DEFAULT)
            if tw in TEST_WORKERS_OPTIONS:
                self.workers_combo.set(tw)
            pm = data.get("proxy_mode") or PROXY_MODE_DEFAULT
            if pm in PROXY_MODES:
                self.proxy_mode = pm
                self.mode_combo.set(pm)
            self.close_to_tray = bool(data.get("close_to_tray", True))
            try:
                self._group_order = list(data.get("group_order") or [])
            except Exception:
                self._group_order = []
            if hasattr(self, "tray_check"):
                if self.close_to_tray:
                    self.tray_check.select()
                else:
                    self.tray_check.deselect()
            self.auto_start = bool(data.get("auto_start", False))
            if hasattr(self, "autostart_check"):
                if self.auto_start:
                    self.autostart_check.select()
                else:
                    self.autostart_check.deselect()
            self.auto_connect = bool(data.get("auto_connect", False))
            if hasattr(self, "autoconnect_check"):
                if self.auto_connect:
                    self.autoconnect_check.select()
                else:
                    self.autoconnect_check.deselect()
            try:
                self._user_ports_locked = bool(data.get("user_ports_locked", False))
                sp = int(data.get("socks_port", 10808))
                hp = int(data.get("http_port", 10809))
                if (not self._user_ports_locked) or sp in (20808, 30808, 40808) or hp in (20809, 30809, 40809):
                    sp, hp = 10808, 10809
                    self._user_ports_locked = False
                self.socks_port, self.http_port = sp, hp
            except Exception:
                self.socks_port, self.http_port = 10808, 10809
                self._user_ports_locked = False
            if not getattr(self, "_user_ports_locked", False):
                self.socks_port, self.http_port = 10808, 10809
            if getattr(self, "socks_entry", None) is not None:
                self.socks_entry.delete(0, "end")
                # 默认端口不写入输入框，保持空白；仅用户自定义时显示
                if getattr(self, "_user_ports_locked", False) or int(self.socks_port or 10808) != 10808:
                    self.socks_entry.insert(0, str(self.socks_port))
            if getattr(self, "http_entry", None) is not None:
                self.http_entry.delete(0, "end")
                if getattr(self, "_user_ports_locked", False) or int(self.http_port or 10809) != 10809:
                    self.http_entry.insert(0, str(self.http_port))
            rl = data.get("refresh_label") or "不自动更新"
            if rl in REFRESH_OPTIONS:
                self.refresh_label = rl
                if getattr(self, "refresh_interval_combo", None) is not None:
                    try:
                        self.refresh_interval_combo.set(rl)
                    except Exception:
                        pass
            self.start_minimized = bool(data.get("start_minimized", False))
            if hasattr(self, "minimized_check"):
                if self.start_minimized:
                    self.minimized_check.select()
                else:
                    self.minimized_check.deselect()
            tl = data.get("theme_label") or "跟随系统"
            if tl in THEME_OPTIONS:
                self.theme_label = tl
                if getattr(self, "theme_combo", None) is not None:
                    self.theme_combo.set(tl)
                ctk.set_appearance_mode(THEME_MAP.get(tl, "System"))
            self.allow_lan = bool(data.get("allow_lan", False))
            if hasattr(self, "lan_check"):
                try:
                    if self.allow_lan:
                        self.lan_check.select()
                    else:
                        self.lan_check.deselect()
                except Exception:
                    pass
            self.direct_domains = data.get("direct_domains") or ""
            self.proxy_domains = data.get("proxy_domains") or ""
            if getattr(self, "direct_entry", None) is not None:
                self.direct_entry.delete(0, "end")
                self.direct_entry.insert(0, self.direct_domains)
            if getattr(self, "proxy_entry", None) is not None:
                self.proxy_entry.delete(0, "end")
                self.proxy_entry.insert(0, self.proxy_domains)
            self.dns_mode = data.get("dns_mode") or "系统默认"
            if self.dns_mode in DNS_OPTIONS and hasattr(self, "dns_combo"):
                self.dns_combo.set(self.dns_mode)
            self.dns_custom = data.get("dns_custom") or "8.8.8.8,1.1.1.1"
            if getattr(self, "dns_entry", None) is not None:
                self.dns_entry.delete(0, "end")
                self.dns_entry.insert(0, self.dns_custom)
                try:
                    self.dns_entry.pack_forget()
                except Exception:
                    pass
                try:
                    if self.dns_mode == "自定义":
                        self.dns_entry.pack(fill="x", padx=8, pady=2, after=self.dns_combo)
                except Exception:
                    if self.dns_mode == "自定义":
                        try:
                            self.dns_entry.pack(fill="x", padx=8, pady=2)
                        except Exception:
                            pass
            raw_lv = data.get("log_level") or "警告"
            # 兼容旧版英文配置
            if raw_lv in LOG_LEVEL_REV:
                raw_lv = LOG_LEVEL_REV[raw_lv]
            self.log_level = raw_lv if raw_lv in LOG_LEVELS else "调试"
            if hasattr(self, "loglevel_combo"):
                self.loglevel_combo.set(self.log_level)
            if nodes:
                self.nodes = nodes
                for n in self.nodes:
                    if "latency" not in n:
                        n["latency"] = None
                self._selected_label = data.get("selected_label") or ""
                # 恢复时全部分组折叠，避免上百节点展开导致卡死/递归绘制
                try:
                    self._collapsed_groups = set()
                    for n in self.nodes:
                        if isinstance(n, dict):
                            gg = (n.get("_group") or n.get("group") or "").strip()
                            if gg:
                                self._collapsed_groups.add(gg)
                except Exception:
                    self._collapsed_groups = set()
                # 启动时延后刷新列表，避免首屏卡顿
                self._need_list_refresh = True
                self.log(f"已恢复上次数据：{len(self.nodes)} 个节点（分组已折叠）")
            elif url:
                self.log("已恢复订阅地址，请点击「加载订阅」")
        except Exception as e:
            self.log(f"读取本地设置失败：{e}")

    def filtered_nodes(self):
        kw = (self.filter_text or "").strip().lower()
        if not kw:
            return list(self.nodes)
        out = []
        for n in self.nodes:
            if not isinstance(n, dict):
                continue
            tags = n.get("tags") or ""
            if isinstance(tags, (list, tuple)):
                tags = " ".join(str(x) for x in tags)
            blob = "%s %s %s %s %s" % (
                n.get("name", ""),
                n.get("address", ""),
                n.get("protocol", ""),
                n.get("note", "") or n.get("remark", "") or "",
                tags,
            )
            if kw in blob.lower():
                out.append(n)
        return out

    def _visible_node_items(self):
        items = []
        try:
            nodes = self.filtered_nodes() if hasattr(self, "filtered_nodes") else list(self.nodes or [])
        except Exception:
            nodes = list(getattr(self, "nodes", None) or [])
        for n in nodes:
            if isinstance(n, dict):
                items.append(n)
        return items

    def _nav_nodes(self, delta: int = 1):
        try:
            items = self._visible_node_items()
            if not items:
                return "break"
            cur = getattr(self, "current_node", None)
            idx = 0
            if cur:
                try:
                    ck = node_key(cur)
                    for i, n in enumerate(items):
                        if node_key(n) == ck:
                            idx = i
                            break
                except Exception:
                    pass
            idx = max(0, min(len(items) - 1, idx + int(delta)))
            node = items[idx]
            try:
                self.current_node = node
                self._pending_node = node
            except Exception:
                pass
            try:
                self.refresh_node_list(keep_selection=True)
            except Exception:
                pass
            try:
                if hasattr(self, "_focus_node_ui"):
                    self._focus_node_ui(node)
            except Exception:
                pass
            try:
                lat = node.get("latency")
                lat_s = f"{lat}ms" if isinstance(lat, int) and lat >= 0 else ""
                if hasattr(self, "current_label") and self.current_label:
                    self.current_label.configure(text=self._short_node_text(node, lat_s))
            except Exception:
                pass
        except Exception:
            pass
        return "break"

    def _schedule_search(self):
        """输入防抖自动搜索。"""
        try:
            job = getattr(self, "_search_job", None)
            if job is not None:
                self.after_cancel(job)
        except Exception:
            pass
        try:
            self._search_job = self.after(280, self.apply_node_filter)
        except Exception:
            pass

    def _search_enter(self, event=None):
        self.apply_node_filter()
        return "break"


    def _align_search_url_fields(self):
        """搜索宽度=并发+模式列宽；URL宽度=主题…13列宽。失败则重试，不回退固定值。"""
        try:
            self.update_idletasks()
            sb = getattr(self, "search_box", None)
            ub = getattr(self, "url_box", None)
            a = getattr(self, "_row2a", None)
            b = getattr(self, "_row2b", None)
            if not sb or not ub or not a or not b:
                return
            wa = int(a.winfo_width() or 0)
            wb = int(b.winfo_width() or 0)
            # 未完成布局时宽为 1/0，稍后重试，绝不使用假的固定回退宽度
            if wa < 80 or wb < 80:
                return
            sb.configure(width=wa)
            ub.configure(width=wb)
            try:
                sb.grid_propagate(False)
                ub.grid_propagate(False)
            except Exception:
                pass
        except Exception:
            pass


    def _on_search_key(self, event=None):
        # 仅同步关键字，不实时过滤（回车才搜索）
        try:
            if event is not None and getattr(event, "keysym", "") in ("Return", "KP_Enter", "Escape"):
                return
            txt = ""
            fv = getattr(self, "filter_var", None)
            if fv is not None:
                txt = (fv.get() or "").strip()
            if not txt:
                fe = getattr(self, "filter_entry", None)
                if fe is not None:
                    txt = (fe.get() or "").strip()
            if txt in ("搜索节点", "节点搜索", "🔍 搜索节点", "🔍搜索节点"):
                txt = ""
            self.filter_text = txt
        except Exception:
            pass

    def _get_search_keyword(self) -> str:
        """优先 StringVar / 缓冲区，避免 CTkEntry.get() 读空。"""
        candidates = []
        try:
            if getattr(self, "filter_var", None) is not None:
                candidates.append(self.filter_var.get() or "")
        except Exception:
            pass
        try:
            candidates.append(getattr(self, "_search_buf", "") or "")
        except Exception:
            pass
        fe = getattr(self, "filter_entry", None)
        if fe is not None:
            try:
                candidates.append(fe.get() or "")
            except Exception:
                pass
            try:
                ent = getattr(fe, "_entry", None)
                if ent is not None:
                    candidates.append(ent.get() or "")
            except Exception:
                pass
        txt = ""
        ph = getattr(self, "_search_placeholder", "🔍 搜索节点")
        for c in candidates:
            c = (c or "").strip()
            if c and c not in (ph, "🔍 搜索节点", "搜索节点", "节点搜索", "🔍搜索节点"):
                txt = c
                break
        return txt

    def _node_matches_keyword(self, n, kw: str) -> bool:
        if not kw:
            return True
        if not isinstance(n, dict):
            return False
        kw = kw.lower().strip()
        proto = str(n.get("protocol") or "").lower().strip()
        # 协议别名 / 短写：只按协议匹配，避免 tr 命中地址里的 .tr2、名称子串
        proto_map = {
            "vless": ("vless",),
            "vl": ("vless",),
            "vmess": ("vmess",),
            "vm": ("vmess",),
            "trojan": ("trojan",),
            "tr": ("trojan",),
            "troj": ("trojan",),
            "ss": ("ss", "shadowsocks"),
            "shadowsocks": ("ss", "shadowsocks"),
            "socks": ("socks", "socks5", "socks4"),
            "hysteria2": ("hysteria2", "hy2", "hysteria"),
            "hy2": ("hysteria2", "hy2", "hysteria"),
            "hy": ("hysteria2", "hy2", "hysteria"),
            "hysteria": ("hysteria2", "hy2", "hysteria"),
            "tuic": ("tuic",),
            "wireguard": ("wireguard", "wg"),
            "wg": ("wireguard", "wg"),
            "anytls": ("anytls",),
            "any": ("anytls",),
            "masque": ("masque",),
        }
        if kw in proto_map:
            return proto in proto_map[kw]
        if kw == proto:
            return True
        # 短词且为某协议前缀时，只匹配协议（避免 tr→地址 .tr2）
        if len(kw) <= 3:
            hit = []
            for aliases in proto_map.values():
                for a in aliases:
                    if a.startswith(kw):
                        hit.extend(aliases)
            if hit:
                return proto in set(hit)
        blob = "%s %s %s %s %s %s %s" % (
            n.get("name") or "",
            n.get("_label") or "",
            n.get("address") or "",
            n.get("network") or "",
            n.get("type") or "",
            n.get("_group") or n.get("group") or "",
            n.get("port") or "",
        )
        return kw in blob.lower()

    def _fill_tree_nodes(self, nodes_list):
        tree = getattr(self, "node_tree", None)
        if tree is None:
            return 0
        try:
            tree.delete(*tree.get_children())
        except Exception:
            pass
        self._tree_iid_node = {}
        self._node_tree_iids = {}
        count = 0
        for n in nodes_list or []:
            if not isinstance(n, dict):
                continue
            try:
                proto = str(n.get("protocol") or "").upper() or "-"
                name = str(n.get("name") or "")
                addr = str(n.get("address") or "")
                try:
                    port_s = str(int(n.get("port") or 0) or "")
                except Exception:
                    port_s = str(n.get("port") or "")
                net = str(n.get("network") or n.get("type") or "-")
                grp = str(n.get("_group") or n.get("group") or "")[:18]
                lat = n.get("latency")
                if isinstance(lat, int) and lat >= 0:
                    delay = "%d ms" % lat
                elif lat == -1:
                    delay = "超时"
                else:
                    delay = "-"
                traf = "-"
                try:
                    b = int(n.get("traffic") or n.get("total_bytes") or 0)
                    if b >= 1048576:
                        traf = "%.2f MB" % (b / 1048576.0)
                    elif b >= 1024:
                        traf = "%.1f KB" % (b / 1024.0)
                    elif b > 0:
                        traf = "%d B" % b
                except Exception:
                    pass
                iid = "s:%d" % count
                vals = (proto, name, addr, port_s, net, grp, delay, traf)
                tree.insert("", "end", iid=iid, values=vals)
                self._tree_iid_node[iid] = n
                count += 1
            except Exception:
                continue
        return count

    def apply_node_filter(self):
        kw = self._get_search_keyword()
        self.filter_text = kw
        self._search_buf = kw
        try:
            all_nodes = list(self.nodes or [])
            if kw:
                shown = [n for n in all_nodes if self._node_matches_keyword(n, kw)]
            else:
                shown = all_nodes
            n = self._fill_tree_nodes(shown)
            self.log("操作：搜索「%s」→ %d 条" % (kw if kw else "*", n))
        except Exception as ex:
            try:
                self.log("操作：搜索失败：%s" % ex)
            except Exception:
                pass

    def clear_node_filter(self):
        # 1) 恢复占位符显示
        ph = getattr(self, "_search_placeholder", "🔍 搜索节点")
        try:
            if getattr(self, "filter_var", None) is not None:
                self.filter_var.set(ph)
        except Exception:
            pass
        self._search_buf = ""
        self.filter_text = ""
        fe = getattr(self, "filter_entry", None)
        if fe is not None:
            try:
                fe.configure(state="normal", text_color=getattr(self, "_search_ph_color", ("#94A3B8", "#64748B")))
            except Exception:
                pass
            try:
                fe.delete(0, "end")
            except Exception:
                pass
            try:
                if getattr(self, "filter_var", None) is not None:
                    self.filter_var.set(ph)
            except Exception:
                pass
        # 3) 恢复完整列表
        try:
            self._last_refresh_ts = 0
            self._suspend_ui_refresh = False
            self._refreshing_list = False
            self._restoring_window = False
            self._refresh_node_list_impl(keep_selection=True, resort=False)
            self.log("操作：已清除搜索过滤")
        except Exception as ex:
            try:
                n = self._fill_tree_nodes(list(self.nodes or []))
                self.log("操作：已清除搜索（回退 %d）" % n)
            except Exception:
                try:
                    self.log("操作：清除搜索失败：%s" % ex)
                except Exception:
                    pass


    def on_lan_option(self):
        self.allow_lan = bool(self.lan_check.get())
        self.save_settings()
        self.log(f"允许局域网连接：{'开启' if self.allow_lan else '关闭'}")
        if self.allow_lan:
            self.log("局域网设备可使用 本机IP:10808(SOCKS)/10809(HTTP)；不通时请放行防火墙")
        if getattr(self, "is_running", False):
            self.log("正在按新局域网设置重启代理…")
            try:
                self._halt_actions = False
                self._block_autostart_once = False
            except Exception:
                pass
            def _re():
                try:
                    self.stop_proxy(restore_sysproxy=False)
                except Exception:
                    pass
                try:
                    self._halt_actions = False
                except Exception:
                    pass
                self.start_proxy_thread(from_user=True)
            self.after(400, _re)

    def _all_group_names(self):
        names = set()
        for n in self.nodes or []:
            if not isinstance(n, dict):
                continue
            g = (n.get("_group") or n.get("group") or "").strip()
            if not g:
                continue
            try:
                gn = normalize_group_name(g, local=g.startswith("本地")) or g
            except Exception:
                gn = g
            names.add(g)
            names.add(gn)
        for item in getattr(self, "_group_header_meta", None) or []:
            gn = (item.get("name") or "").strip()
            if gn:
                names.add(gn)
        return names

    def _collapse_others(self, keep: str):
        """展开 keep，收起其它所有分组。"""
        if not hasattr(self, "_collapsed_groups") or not isinstance(self._collapsed_groups, set):
            self._collapsed_groups = set()
        keep = (keep or "").strip()
        try:
            keep_n = normalize_group_name(keep, local=keep.startswith("本地")) or keep
        except Exception:
            keep_n = keep
        for g in self._all_group_names():
            if g == keep or g == keep_n:
                self._collapsed_groups.discard(g)
            else:
                self._collapsed_groups.add(g)
        self._active_test_group = keep_n or keep

    def _toggle_group_collapse(self, name: str):
        """三角形折叠/展开：展开时其它组自动收起。"""
        if not name:
            return
        if not hasattr(self, "_collapsed_groups") or not isinstance(self._collapsed_groups, set):
            self._collapsed_groups = set()
        name = (name or "").strip()
        try:
            name_n = normalize_group_name(name, local=name.startswith("本地")) or name
        except Exception:
            name_n = name
        key = name_n or name
        aliases = {x for x in (name, name_n, key) if x}
        is_collapsed = any(a in self._collapsed_groups for a in aliases)
        if is_collapsed:
            # 展开本中并收起其它
            self._collapse_others(key)
            mark = "▾"
        else:
            # 折叠本组
            self._collapsed_groups.add(key)
            self._collapsed_groups.add(name)
            mark = "▸"
        try:
            for item in getattr(self, "_group_header_meta", None) or []:
                gn = (item.get("name") or "").strip()
                try:
                    gnn = normalize_group_name(gn, local=gn.startswith("本地")) or gn
                except Exception:
                    gnn = gn
                if gn in aliases or gnn in aliases:
                    tri = item.get("tri")
                    if tri is not None:
                        try:
                            tri.configure(text=mark)
                        except Exception:
                            pass
        except Exception:
            pass
        self._schedule_refresh_node_list(keep_selection=True, resort=False)

    def _on_group_header_click(self, name: str):
        """单击分组标题：选中并展开，其它组收起。"""
        if not hasattr(self, "_collapsed_groups") or not isinstance(self._collapsed_groups, set):
            self._collapsed_groups = set()
        name = (name or "").strip()
        try:
            key = normalize_group_name(name, local=name.startswith("本地")) or name
        except Exception:
            key = name
        self._collapse_others(key)
        self._schedule_refresh_node_list(keep_selection=True, resort=False)

    def _scroll_to_node(self, node: dict):
        try:
            tree = getattr(self, "node_tree", None)
            if not tree or not isinstance(node, dict):
                return
            iid = (getattr(self, "_node_tree_iids", {}) or {}).get(node_key(node))
            if iid and tree.exists(iid):
                tree.see(iid)
                tree.selection_set(iid)
        except Exception:
            pass

    def _focus_node_ui(self, node: dict):
        """高亮 + 滚动到节点（主线程）。"""
        try:
            self.current_node = node
        except Exception:
            pass
        try:
            self._paint_node_selection_only()
        except Exception:
            pass
        try:
            self._scroll_to_node(node)
        except Exception:
            pass


    def _focus_group_only(self, keep_name: str):
        """展开 keep_name，收起其它分组。"""
        self._collapse_others(keep_name)

    def _paint_group_headers(self):
        """只更新分组标题高亮，不重建节点列表。"""
        active = getattr(self, "_active_test_group", None)
        for item in getattr(self, "_group_header_meta", None) or []:
            g = item.get("name")
            btn = item.get("btn")
            if not btn:
                continue
            is_active = (g == active)
            try:
                btn.configure(
                    fg_color=("#F59E0B", "#D97706") if is_active else "transparent",
                    text_color=("white", "white") if is_active else ("#2563EB", "#93C5FD"),
                    hover_color=("#FBBF24", "#B45309") if is_active else ("gray90", "gray25"),
                )
            except Exception:
                pass


    def refresh_node_list(self, keep_selection: bool = True, resort: bool = False):
        """刷新节点列表：按订阅分组 + 拖拽排序。必须在主线程调用。"""
        if getattr(self, "_suspend_ui_refresh", False) or getattr(self, "_restoring_window", False):
            return
        if getattr(self, "_switching_node", False) or getattr(self, "_failover_running", False):
            try:
                self._paint_node_selection_only()
            except Exception:
                pass
            return
        # 防重入：重建过程中再次请求则合并一次
        if getattr(self, "_refreshing_list", False):
            self._refresh_pending = (keep_selection, resort)
            return
        try:
            import time as _t
            now = _t.time()
            last = float(getattr(self, "_last_refresh_ts", 0) or 0)
            if (now - last) < 0.35 and not resort:
                self._refresh_pending = (keep_selection, resort)
                if not getattr(self, "_refresh_scheduled", False):
                    self._refresh_scheduled = True
                    def _later():
                        self._refresh_scheduled = False
                        pend = getattr(self, "_refresh_pending", None)
                        if pend is not None:
                            self._refresh_pending = None
                            self.refresh_node_list(pend[0], pend[1])
                    self.after(400, _later)
                return
            self._last_refresh_ts = now
        except Exception:
            pass
        self._refreshing_list = True
        try:
            self._refresh_node_list_impl(keep_selection=keep_selection, resort=resort)
        finally:
            self._refreshing_list = False
            pend = getattr(self, "_refresh_pending", None)
            if pend is not None:
                self._refresh_pending = None
                try:
                    self.after(0, lambda ks=pend[0], rs=pend[1]: self.refresh_node_list(ks, rs))
                except Exception:
                    pass

    def _schedule_refresh_node_list(self, keep_selection: bool = True, resort: bool = False):
        """从任意线程/事件安全调度到主线程刷新。"""
        try:
            self.after(0, lambda: self.refresh_node_list(keep_selection, resort))
        except Exception:
            try:
                self.refresh_node_list(keep_selection, resort)
            except Exception:
                pass

    def _refresh_node_list_impl(self, keep_selection: bool = True, resort: bool = False):
        try:
            nodes = list(self.nodes or [])
            try:
                favs = set(getattr(self, "favorite_keys", []) or [])
                recents = list(getattr(self, "recent_keys", []) or [])
                rindex = {k: i for i, k in enumerate(recents)}
                def _sk(n):
                    try:
                        k = node_key(n)
                    except Exception:
                        k = ""
                    lat = n.get("latency")
                    lat_v = lat if isinstance(lat, int) and lat >= 0 else 10**9
                    return (0 if k in favs else 1, rindex.get(k, 999), lat_v, n.get("name") or "")
                if resort:
                    nodes = sorted(nodes, key=_sk)
            except Exception:
                pass
            self.clear_node_list_ui()
            self._node_row_meta = []
            self._group_header_meta = []

            if not nodes:
                try:
                    pass
                except Exception:
                    pass
                empty = ctk.CTkLabel(
                    self.node_list, text="（请先加载订阅或节点）",
                    font=("Microsoft YaHei UI", 12), text_color=("gray50", "gray55"),
                )
                empty.pack(pady=20)
                self._node_buttons.append(empty)
                return

            if resort:
                def sort_key(n):
                    lat = n.get("latency")
                    if lat is None:
                        return (2, 999999)
                    if isinstance(lat, (int, float)) and lat < 0:
                        return (1, 999999)
                    try:
                        return (0, int(lat))
                    except Exception:
                        return (2, 999999)
                nodes.sort(key=sort_key)
            self.nodes = nodes

            kw = ""
            try:
                kw = (getattr(self, "filter_text", None) or "").strip().lower()
            except Exception:
                kw = ""
            if not kw:
                try:
                    fe = getattr(self, "filter_entry", None)
                    if fe is not None:
                        kw = (fe.get() or "").strip().lower()
                except Exception:
                    kw = ""
            if kw in ("节点搜索", "搜索节点"):
                kw = ""
            try:
                self.filter_text = kw
            except Exception:
                pass

            prev = self._selected_label if keep_selection else None
            shown = 0
            selected_btn = None
            group_by = bool(getattr(self, "group_nodes_by_sub", False))
            collapsed = getattr(self, "_collapsed_groups", None)
            if not isinstance(collapsed, set):
                collapsed = set()
                self._collapsed_groups = collapsed

            display = []
            groups, order = {}, []
            # 收藏 key：已收藏节点只出现在「收藏节点」组，避免重复计数与双高亮
            try:
                favs = set(getattr(self, "favorite_keys", []) or [])
            except Exception:
                favs = set()
            fav_nodes = []
            for n in self.nodes:
                if kw:
                    try:
                        if not self._node_matches_keyword(n, kw):
                            continue
                    except Exception:
                        continue
                try:
                    nk = node_key(n)
                except Exception:
                    nk = ""
                if nk and nk in favs:
                    fav_nodes.append(n)
                    continue  # 不进入原分组
                raw_g = (n.get("_group") or n.get("group") or n.get("sub") or "").strip() or "未分组"
                is_local = raw_g.startswith("本地") or bool(n.get("from_local"))
                if raw_g in ("未分组", "默认"):
                    g = raw_g
                elif raw_g.startswith("单节点"):
                    try:
                        g = normalize_group_name(raw_g, local=False)
                    except Exception:
                        g = raw_g
                else:
                    try:
                        g = normalize_group_name(raw_g, local=is_local)
                    except Exception:
                        g = raw_g
                    if g != raw_g:
                        n["_group"] = g
                        n["group"] = g
                if g not in groups:
                    groups[g] = []
                    order.append(g)
                groups[g].append(n)
            # 组内按延迟从小到大（超时/未测排后）
            def _lat_key(n):
                lat = n.get("latency")
                if lat is None:
                    return (2, 999999)
                try:
                    v = int(lat)
                except Exception:
                    return (2, 999999)
                if v < 0:
                    return (1, 999999)
                return (0, v)
            if resort:
                for g in list(groups.keys()):
                    groups[g] = sorted(groups[g], key=_lat_key)
            # 收藏节点组：有收藏才显示；按名称字数→名称排序
            if fav_nodes:
                fav_nodes = sorted(
                    fav_nodes,
                    key=lambda n: (
                        len(str(n.get("name") or "")),
                        str(n.get("name") or ""),
                    ),
                )
                groups["收藏："] = fav_nodes
                order = ["收藏："] + [g for g in order if g != "收藏："]

            # 收藏 → 本地 → 在线 → 单节点
            try:
                order = sorted(order, key=group_order_key)
            except Exception:
                pass
            try:
                saved = list(getattr(self, "_group_order", None) or [])
                if saved:
                    custom = [g for g in saved if g in groups]
                    for g in order:
                        if g not in custom:
                            custom.append(g)
                    if custom:
                        order = custom
            except Exception:
                pass

            # 超过一组就显示分组标题；设置里可关
            show_headers = len(order) > 1
            if not group_by:
                show_headers = False
            if group_by and len(order) == 1 and order[0] not in ("未分组", "默认"):
                show_headers = True

            if show_headers:
                for g in order:
                    display.append(("group", g))
                    if g in collapsed:
                        continue
                    for n in groups[g]:
                        display.append(("node", n))
            else:
                for n in self.nodes:
                    display.append(("node", n))

            # ---- 分组栏（短名）+ 当前组节点表（Treeview 表头常驻）----
            tree = getattr(self, "node_tree", None)
            if tree is None:
                return
            self._tree_iid_node = {}
            self._node_tree_iids = {}
            try:
                tree.delete(*tree.get_children())
            except Exception:
                pass

            def _short_gname(g: str, limit: int = 10) -> str:
                s = str(g or "")
                tag = ""
                for pfx, tg in (
                    ("在线：", "在线:"), ("在线:", "在线:"),
                    ("本地：", "本地:"), ("本地:", "本地:"),
                    ("单节点：", "单:"), ("单节点:", "单:"),
                    ("收藏：", "藏:"), ("收藏:", "藏:"),
                ):
                    if s.startswith(pfx):
                        tag = tg
                        s = s[len(pfx):]
                        break
                s = (s or "").strip() or "未命名"
                for suf in (".yaml", ".yml", ".txt", ".json"):
                    if s.lower().endswith(suf):
                        s = s[: -len(suf)]
                # 手动添加组固定显示为（单：手动）
                if tag in ("单:", "单：") and s in ("手动", "手动添加", "手动添加节点"):
                    return "（单：手动）"
                room = max(4, limit - len(tag))
                if len(s) > room:
                    s = s[: room - 1] + "…"
                return tag + s

            def _delay_text(n):
                lat = n.get("latency")
                if isinstance(lat, int) and lat >= 0:
                    return "%d ms" % lat
                if lat == -1:
                    return "超时"
                return "-"

            # 分组栏
            try:
                bar = getattr(self, "group_bar", None)
                if bar is not None:
                    for ch in list(bar.winfo_children()):
                        try:
                            ch.destroy()
                        except Exception:
                            pass
                    self._group_bar_btns = {}
                    # 虚拟分组「所有」：展示全部节点（）
                    if order and "所有" not in order:
                        order = ["所有"] + list(order)
                    try:
                        if kw:
                            filtered = []
                            for n in list(nodes or []):
                                if not isinstance(n, dict):
                                    continue
                                if self._node_matches_keyword(n, kw):
                                    filtered.append(n)
                            groups["所有"] = filtered
                        else:
                            groups["所有"] = list(nodes)
                    except Exception:
                        groups["所有"] = []
                    sel = getattr(self, "_selected_group_view", None)
                    if not sel:
                        sel = "所有"
                        self._selected_group_view = sel
                    if order and sel not in order:
                        sel = order[0]
                        self._selected_group_view = sel
                    # 按可用宽度计算每行列数，超出换行
                    try:
                        bar.update_idletasks()
                        bw = int(bar.winfo_width() or 0)
                    except Exception:
                        bw = 0
                    if bw < 120:
                        try:
                            bw = int(self.winfo_width() or 800) - 280
                        except Exception:
                            bw = 600
                    btn_w = 100
                    cols = max(1, min(12, bw // btn_w))
                    for idx, g in enumerate(order):
                        cnt = len(groups.get(g, []))
                        active = (g == sel)
                        b = ctk.CTkButton(
                            bar,
                            text="%s(%d)" % (_short_gname(g), cnt),
                            width=72,
                            height=26,
                            fg_color=("#F59E0B", "#D97706") if active else ("gray75", "gray30"),
                            text_color=("white", "white") if active else ("gray10", "gray90"),
                            font=("Microsoft YaHei UI", 11),
                            command=lambda: None,
                        )
                        try:
                            def _on_right(e, name=g, btn=b):
                                try:
                                    self.open_group_context_menu(name, anchor_widget=btn)
                                except Exception:
                                    pass
                                return "break"
                            b.bind("<Button-3>", _on_right)
                        except Exception:
                            pass
                        try:
                            b.bind("<ButtonPress-1>", lambda e, name=g: self._group_drag_start(e, name))
                            b.bind("<B1-Motion>", lambda e, name=g: self._group_drag_motion(e, name))
                            b.bind("<ButtonRelease-1>", lambda e, name=g: self._group_drag_end(e, name))
                        except Exception:
                            pass
                        r, c = divmod(idx, cols)
                        b.grid(row=r, column=c, padx=3, pady=3, sticky="w")
                        self._group_bar_btns[g] = b
                    for c in range(cols):
                        try:
                            bar.grid_columnconfigure(c, weight=0)
                        except Exception:
                            pass
            except Exception:
                pass

            sel = getattr(self, "_selected_group_view", None)
            if sel == "所有":
                if kw:
                    node_list = list(groups.get("所有") or [])
                    if not node_list:
                        node_list = []
                        for n in list(nodes or []):
                            if not isinstance(n, dict):
                                continue
                            if self._node_matches_keyword(n, kw):
                                node_list.append(n)
                else:
                    node_list = list(nodes)
            elif sel and sel in groups:
                node_list = list(groups.get(sel) or [])
                if kw:
                    tmp = []
                    for n in node_list:
                        if not isinstance(n, dict):
                            continue
                        if self._node_matches_keyword(n, kw):
                            tmp.append(n)
                    node_list = tmp
                try:
                    import re as _re
                    for n in node_list:
                        if not isinstance(n, dict):
                            continue
                        if str(n.get("protocol") or "").lower() != "masque":
                            continue
                        cur = str(n.get("address") or "")
                        if cur and not is_private_ip(cur):
                            continue
                        blob = str(n.get("name") or "")
                        found = None
                        for m in _re.finditer(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b", blob):
                            if not is_private_ip(m.group(1)):
                                found = m.group(1)
                                break
                        if found:
                            n["address"] = found
                            n["ip"] = found
                except Exception:
                    pass
            elif order:
                sel = order[0]
                self._selected_group_view = sel
                node_list = list(groups.get(sel) or [])
            else:
                node_list = list(self.nodes or [])

            if resort:
                def _lk(n):
                    lat = n.get("latency")
                    if lat is None:
                        return (2, 999999)
                    try:
                        v = int(lat)
                    except Exception:
                        return (2, 999999)
                    if v < 0:
                        return (1, 999999)
                    return (0, v)
                try:
                    node_list = sorted(node_list, key=_lk)
                except Exception:
                    pass

            seq = 0
            for n in node_list:
                try:
                    lb = node_label(n)
                except Exception:
                    lb = n.get("name") or "节点"
                n["_label"] = lb
                if kw:
                    blob = ("%s %s %s %s" % (
                        n.get("name", ""), n.get("address", ""),
                        n.get("protocol", ""), n.get("_group", ""),
                    )).lower()
                    if kw not in blob:
                        continue
                seq += 1
                proto = str(n.get("protocol") or "").upper() or "-"
                addr = str(n.get("address") or "")
                try:
                    port_s = str(int(n.get("port") or 0) or "")
                except Exception:
                    port_s = str(n.get("port") or "")
                net = str(n.get("network") or n.get("type") or "-")
                grp = _short_gname(str(n.get("_group") or n.get("group") or sel or ""))
                iid = "n:%d" % seq
                def _traf(nn):
                    b = nn.get("traffic") or nn.get("total_bytes") or 0
                    try:
                        b = int(b)
                    except Exception:
                        b = 0
                    if b <= 0:
                        return "-"
                    # 统一带单位；≥10KB 起用 MB 显示更直观
                    if b >= 1024 * 1024:
                        return "%.2f MB" % (b / 1048576.0)
                    if b >= 10 * 1024:
                        return "%.2f MB" % (b / 1048576.0)
                    if b >= 1024:
                        return "%.1f KB" % (b / 1024.0)
                    return "%d B" % b
                vals = (proto, str(n.get("name") or lb), addr, port_s, net, grp, _delay_text(n), _traf(n))
                try:
                    tree.insert("", "end", iid=iid, values=vals)
                except Exception:
                    iid = "n:%d:%d" % (seq, seq * 17)
                    try:
                        tree.insert("", "end", iid=iid, values=vals)
                    except Exception:
                        continue
                self._tree_iid_node[iid] = n
                try:
                    self._node_tree_iids[node_key(n)] = iid
                except Exception:
                    pass
                self._node_row_meta.append({"node": n, "iid": iid})
                shown += 1

            try:
                pass
            except Exception:
                pass
            try:
                self._paint_node_buttons()
            except Exception:
                pass
            try:
                cn = getattr(self, "current_node", None) or getattr(self, "_pending_node", None)
                if isinstance(cn, dict):
                    self.current_label.configure(text=self._short_node_text(cn))
            except Exception:
                pass
            try:
                self.update_idletasks()
                if hasattr(self, "node_tree") and self.node_tree:
                    self.node_tree.update_idletasks()
            except Exception:
                pass
            try:
                # 刷新底栏节点数
                total = len([x for x in (self.nodes or []) if isinstance(x, dict)])
                if hasattr(self, "status_count_label") and self.status_count_label:
                    self.status_count_label.configure(text="节点数: %d" % total)
            except Exception:
                pass
        except Exception as e:
            try:
                self.log(f"刷新节点列表失败：{e}")
            except Exception:
                pass



    def _sort_tree_by(self, col: str):
        """表头排序：按真实节点字段重排当前组并刷新（不自动选节点）。"""
        try:
            if getattr(self, "_tree_sort_col", None) == col:
                self._tree_sort_reverse = not bool(getattr(self, "_tree_sort_reverse", False))
            else:
                self._tree_sort_col = col
                self._tree_sort_reverse = False
            rev = bool(getattr(self, "_tree_sort_reverse", False))
            sel = getattr(self, "_selected_group_view", None)

            def lat_of(n):
                lat = n.get("latency") if isinstance(n, dict) else None
                try:
                    v = int(lat)
                except Exception:
                    return 10 ** 9
                if lat is None:
                    return 10 ** 9
                if v < 0:
                    return 10 ** 8
                return v

            def key_fn(n):
                if not isinstance(n, dict):
                    return (1, 0, "")
                proto = str(n.get("protocol") or "").lower()
                name = str(n.get("name") or "").lower()
                if col == "type":
                    return (proto, lat_of(n), name)
                if col == "delay":
                    return (lat_of(n), proto, name)
                if col == "port":
                    try:
                        return (int(n.get("port") or 0), name)
                    except Exception:
                        return (0, name)
                if col == "traffic":
                    try:
                        return (int(n.get("traffic") or n.get("total_bytes") or 0), name)
                    except Exception:
                        return (0, name)
                if col == "name":
                    return (name,)
                if col == "address":
                    return (str(n.get("address") or "").lower(),)
                if col == "net":
                    return (str(n.get("network") or n.get("type") or "").lower(), lat_of(n))
                if col == "group":
                    return (str(n.get("_group") or n.get("group") or "").lower(), lat_of(n))
                return (str(n.get(col) or "").lower(),)

            nodes = [n for n in (getattr(self, "nodes", None) or []) if isinstance(n, dict)]
            if sel:
                cur, head, tail = [], [], []
                seen = False
                for n in nodes:
                    g = (n.get("_group") or n.get("group") or "").strip()
                    if g == sel:
                        cur.append(n)
                        seen = True
                    elif not seen:
                        head.append(n)
                    else:
                        tail.append(n)
                cur.sort(key=key_fn, reverse=rev)
                self.nodes = head + cur + tail
            else:
                self.nodes = sorted(nodes, key=key_fn, reverse=rev)
            self._allow_auto_pick = False
            self.refresh_node_list(keep_selection=True, resort=False)
        except Exception as e:
            try:
                self.log("排序失败：%s" % e)
            except Exception:
                pass


    def _group_drag_start(self, event, name: str):
        self._drag_group = name
        self._drag_start_xy = (event.x_root, event.y_root)
        self._drag_moved = False

    def _group_drag_motion(self, event, name: str):
        try:
            x0, y0 = getattr(self, "_drag_start_xy", (event.x_root, event.y_root))
            if abs(event.x_root - x0) + abs(event.y_root - y0) > 8:
                self._drag_moved = True
        except Exception:
            pass

    def _group_drag_end(self, event, name: str):
        moved = bool(getattr(self, "_drag_moved", False))
        src = getattr(self, "_drag_group", None) or name
        self._drag_group = None
        if not moved:
            try:
                self._select_group_view(name)
            except Exception:
                pass
            return
        target = None
        try:
            for g, btn in (getattr(self, "_group_bar_btns", {}) or {}).items():
                try:
                    bx, by = btn.winfo_rootx(), btn.winfo_rooty()
                    bw, bh = btn.winfo_width(), btn.winfo_height()
                    if bx <= event.x_root <= bx + bw and by <= event.y_root <= by + bh:
                        target = g
                        break
                except Exception:
                    continue
        except Exception:
            target = None
        if not target or target == src:
            return
        try:
            order = list(getattr(self, "_group_order", None) or [])
            if not order:
                order = list(getattr(self, "_group_bar_btns", {}) or {})
            if src in order:
                order = [g for g in order if g != src]
            elif src not in order:
                pass
            try:
                ti = order.index(target)
            except ValueError:
                ti = len(order)
            order.insert(ti, src)
            self._group_order = order
            try:
                self.save_settings()
            except Exception:
                pass
            self.refresh_node_list(keep_selection=True, resort=False)
            self.log("分组顺序已调整")
        except Exception as e:
            try:
                self.log("调整分组顺序失败：%s" % e)
            except Exception:
                pass

    def _select_group_view(self, name: str):
        try:
            self._selected_group_view = name
            self._active_test_group = name
        except Exception:
            pass
        try:
            if hasattr(self, "filter_entry"):
                self.filter_entry.delete(0, "end")
            self.filter_text = ""
        except Exception:
            pass
        try:
            self.refresh_node_list(keep_selection=True, resort=False)
        except Exception:
            pass

    def _node_drag_start(self, event, node, btn):
        self._drag_data = {"node": node, "btn": btn, "start_y": event.y_root, "moved": False}
        try:
            btn.configure(fg_color=("#FDBA74", "#9A3412"))
        except Exception:
            pass

    def _node_drag_motion(self, event, node, btn):
        d = getattr(self, "_drag_data", None)
        if not d or d.get("node") is not node:
            return
        if abs(event.y_root - d.get("start_y", 0)) > 6:
            d["moved"] = True

    def _node_drag_end(self, event, node, btn):
        d = getattr(self, "_drag_data", None)
        self._drag_data = None
        if not d or d.get("node") is not node:
            return
        if not d.get("moved"):
            try:
                self.on_node_button_click(node, btn)
            except Exception:
                pass
            return
        target = None
        try:
            y = event.y_root
            nearest, best_dist = None, 10**9
            for meta in getattr(self, "_node_row_meta", []) or []:
                b = meta.get("btn")
                n2 = meta.get("node")
                if not b or n2 is None:
                    continue
                try:
                    by = b.winfo_rooty()
                    bh = b.winfo_height() or 30
                    if by <= y <= by + bh:
                        target = n2
                        break
                    dist = abs(by + bh / 2 - y)
                    if dist < best_dist:
                        best_dist, nearest = dist, n2
                except Exception:
                    continue
            if target is None:
                target = nearest
        except Exception:
            target = None
        try:
            if target is not None and node_key(target) == node_key(node):
                target = None
        except Exception:
            if target is node:
                target = None
        if not target:
            try:
                self.on_node_button_click(node, btn)
            except Exception:
                pass
            return
        try:
            nodes = list(self.nodes or [])
            def _idx(n0):
                k0 = node_key(n0)
                for ii, nn in enumerate(nodes):
                    try:
                        if node_key(nn) == k0:
                            return ii
                    except Exception:
                        pass
                return -1
            i = _idx(node)
            j = _idx(target)
            if i < 0 or j < 0:
                self.log("拖拽失败：找不到节点位置")
                return
            item = nodes.pop(i)
            if j > i:
                j -= 1
            nodes.insert(j, item)
            self.nodes = nodes
            self.current_node = item
            self._selected_label = item.get("_label")
            self.refresh_node_list(keep_selection=True, resort=False)
            self.save_settings()
            self.log("已拖拽调整节点顺序")
        except Exception as e:
            self.log(f"拖拽排序失败：{e}")


    def refresh_sub_select(self):
        names = []
        for s in self.subscriptions:
            base = s.get("name") or (s.get("url") or "")[:24]
            if s.get("last_err"):
                base = "%s ·失败" % base
            elif s.get("last_ok"):
                base = "%s ·%s" % (base, (s.get("last_ok") or "")[-5:])
            names.append(base)
            s["_display"] = base
        if not names:
            self.sub_select.configure(values=["（无订阅）"])
            self.sub_select.set("（无订阅）")
            return
        self.sub_select.configure(values=names)
        cur = self.subscription_url
        for s in self.subscriptions:
            if s.get("url") == cur:
                self.sub_select.set(s.get("_display") or s.get("name") or (s.get("url") or "")[:24])
                return
        self.sub_select.set(names[0])

    def on_sub_select(self, value=None):
        name = value or self.sub_select.get()
        for s in self.subscriptions:
            n = s.get("name") or (s.get("url") or "")[:24]
            disp = s.get("_display") or n
            if n == name or disp == name:
                self.entry.delete(0, "end")
                self.entry.insert(0, s.get("url") or "")
                self.subscription_url = s.get("url") or ""
                # 状态摘要
                try:
                    if s.get("last_err"):
                        self.log("订阅状态：%s 上次失败 %s" % (n, s.get("last_err")))
                    elif s.get("last_ok"):
                        self.log("订阅状态：%s 上次成功 %s（%s 节点）" % (n, s.get("last_ok"), s.get("last_count") or "?"))
                except Exception:
                    pass
                break

    def add_subscription(self):
        url = self.entry.get().strip()
        if not url.startswith(("http://", "https://")):
            self.log("请输入有效的订阅 URL 后再点添加")
            return
        for s in self.subscriptions:
            if s.get("url") == url:
                self.log("该订阅已存在")
                self.subscription_url = url
                self.refresh_sub_select()
                return
        try:
            from urllib.parse import urlparse
            name = (urlparse(url).netloc or "")[:20] or f"订阅{len(self.subscriptions)+1}"
        except Exception:
            name = f"订阅{len(self.subscriptions)+1}"
        self.subscriptions.append({"name": name, "url": url})
        self.subscription_url = url
        self.refresh_sub_select()
        self.save_settings()
        self.log(f"已添加订阅：{name}")
        self.load_nodes_thread()

    def remove_subscription(self):
        """删除节点列表中橙色高亮的分组（及其节点）；若为在线组则同步移除对应订阅项。"""
        g = (getattr(self, "_active_test_group", None) or "").strip()
        if not g:
            self.log("请先点击要删除的分组（橙色高亮），再点「删除所选分组」")
            return
        is_local = g.startswith("本地")
        # 去掉前缀得到订阅显示名
        bare = g
        for pfx in ("在线：", "在线:", "本地：", "本地:"):
            if bare.startswith(pfx):
                bare = bare[len(pfx):].strip()
                break
        removed_n = 0
        kept = []
        for n in list(self.nodes or []):
            if not isinstance(n, dict):
                continue
            ng = (n.get("_group") or n.get("group") or "").strip()
            if ng == g:
                removed_n += 1
                continue
            kept.append(n)
        self.nodes = kept
        # 在线组：从 subscriptions 里删对应项
        if not is_local and bare:
            before = len(self.subscriptions or [])
            self.subscriptions = [
                s for s in (self.subscriptions or [])
                if (s.get("name") or (s.get("url") or "")[:24]) != bare
            ]
            if len(self.subscriptions) < before:
                self.log("已从订阅列表移除：%s" % bare)
        try:
            if getattr(self, "_active_test_group", None) == g:
                self._active_test_group = None
        except Exception:
            pass
        if self.current_node and (self.current_node.get("_group") or self.current_node.get("group")) == g:
            self.current_node = None
            try:
                self.current_label.configure(text="当前节点：无")
            except Exception:
                pass
        try:
            self.refresh_sub_select()
        except Exception:
            pass
        try:
            self.refresh_node_list(keep_selection=False)
        except Exception:
            pass
        self.save_settings()
        self.log("已删除分组：%s（节点 %s 个，剩余 %s）" % (g, removed_n, len(self.nodes)))

    def remove_all_subscriptions(self):
        """删除全部订阅（含在线与本地分组及全部节点）。"""
        try:
            import tkinter.messagebox as messagebox
            ok = messagebox.askyesno(
                "删除所有订阅",
                "将删除全部在线订阅与本地导入分组及所有节点，此操作不可恢复。确定？",
            )
        except Exception:
            ok = True
        if not ok:
            return
        n_sub = len(self.subscriptions or [])
        n_nodes = len(self.nodes or [])
        self.subscriptions = []
        self.nodes = []
        self.current_node = None
        self._pending_node = None
        self._active_test_group = None
        self.subscription_url = ""
        try:
            self.entry.delete(0, "end")
        except Exception:
            pass
        try:
            self.current_label.configure(text="当前节点：无")
        except Exception:
            pass
        try:
            self.refresh_sub_select()
        except Exception:
            pass
        try:
            self.refresh_node_list(keep_selection=False)
        except Exception:
            pass
        self.save_settings()
        self.log("已清空全部订阅与节点：订阅 %s 个，节点 %s 个" % (n_sub, n_nodes))

    def rename_subscription(self):
        self.log("请在节点区分组按钮上右键改名")
        return
        name = self.sub_select.get() if hasattr(self, "sub_select") else ""
        if not name or name == "（无订阅）":
            self.log("请先选择要改名的订阅")
            return
        try:
            new_name = self._ask_string_dialog("订阅改名", f"当前名称：{name}\n请输入新名称：")
        except Exception:
            new_name = None
        if not new_name:
            return
        new_name = new_name.strip()
        if not new_name:
            self.log("名称不能为空")
            return
        # 重名检查
        for s in self.subscriptions:
            n = s.get("name") or (s.get("url") or "")[:24]
            if n == new_name and n != name:
                self.log("已存在同名订阅")
                return
        for s in self.subscriptions:
            n = s.get("name") or (s.get("url") or "")[:24]
            if n == name:
                s["name"] = new_name
                self.log(f"订阅已改名：{name} → {new_name}")
                break
        self.refresh_sub_select()
        try:
            self.sub_select.set(new_name)
        except Exception:
            pass
        self.save_settings()

    def refresh_all_subs_thread(self):
        Thread(target=self.refresh_all_subs, daemon=True).start()

    def refresh_all_subs(self):
        if not self.subscriptions:
            url = self.entry.get().strip()
            if url.startswith("http"):
                self.subscriptions.append({"name": "订阅1", "url": url})
            else:
                self.log("没有可更新的订阅")
                return
        self.after(0, lambda: self.load_btn.configure(state="disabled"))
        # 保留本地导入等非在线订阅组
        keep_nodes = []
        for n in list(self.nodes or []):
            if not isinstance(n, dict):
                continue
            g = str(n.get("_group") or n.get("group") or "")
            if g.startswith("本地:") or g.startswith("本地：") or n.get("from_local"):
                keep_nodes.append(n)
        all_nodes = []
        seen = set()
        for n in keep_nodes:
            key = f"{n.get('protocol')}|{n.get('address')}|{n.get('port')}|{n.get('name')}"
            seen.add(key)
            all_nodes.append(n)
        for s in self.subscriptions:
            url = s.get("url") or ""
            if not url:
                continue
            try:
                self.log(f"更新订阅：{s.get('name')} ...")
                resp = requests.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0 Mobility"})
                resp.raise_for_status()
                nodes = parse_nodes_any(resp.text) or parse_subscription_content(resp.text)
                gname = normalize_group_name(s.get("name") or (url[:24] if url else "订阅"), local=False)
                cnt = 0
                for n in nodes or []:
                    if not isinstance(n, dict):
                        continue
                    n["_group"] = gname
                    n["group"] = gname
                    n["from_sub"] = s.get("name")
                    key = f"{n.get('protocol')}|{n.get('address')}|{n.get('port')}|{n.get('name')}"
                    if key in seen:
                        continue
                    seen.add(key)
                    all_nodes.append(n)
                    cnt += 1
                self.log(f"  -> {cnt} 个节点（组：{gname}）")
            except Exception as e:
                self.log(f"  失败：{e}")
        self.nodes = all_nodes
        self.group_nodes_by_sub = True
        try:
            if not hasattr(self, "_collapsed_groups") or not isinstance(self._collapsed_groups, set):
                self._collapsed_groups = set()
            for n in self.nodes or []:
                if isinstance(n, dict):
                    gg = (n.get("_group") or n.get("group") or "").strip()
                    if gg:
                        self._collapsed_groups.add(gg)
        except Exception:
            pass

        def _ui():
            self.refresh_node_list(keep_selection=False)
            self.save_settings()
            self.load_btn.configure(state="normal")
            local_n = sum(1 for n in self.nodes if str(n.get('_group') or '').startswith('本地:'))
            self.log(f"全部订阅更新完成：合计 {len(self.nodes)}（其中本地保留 {local_n}）")
        self.after(0, _ui)

    def clear_url_entry(self):
        try:
            self.entry.delete(0, "end")
        except Exception:
            pass
        self.subscription_url = ""

    def load_nodes_thread(self):
        if getattr(self, "_loading_nodes", False):
            self.log("正在加载中，请稍候…")
            return
        Thread(target=self.load_nodes, daemon=True).start()

    def load_nodes(self):
        self._loading_nodes = True
        def _reset_load_ui(clear_entry=False):
            try:
                self.load_btn.configure(state="normal")
            except Exception:
                pass
            if clear_entry:
                try:
                    self.entry.delete(0, "end")
                except Exception:
                    pass
            self._loading_nodes = False
        self.after(0, lambda: self.load_btn.configure(state="disabled"))
        text = self.entry.get().strip()
        if not text:
            self.log("错误：请输入订阅链接或节点链接")
            self.after(0, lambda: _reset_load_ui(False))
            return

        prev_nodes = list(self.nodes or [])
        try:
            if text.startswith(("http://", "https://")):
                self.subscription_url = text
                if not any(s.get("url") == text for s in self.subscriptions):
                    try:
                        from urllib.parse import urlparse
                        nm = (urlparse(text).netloc or "")[:20] or f"订阅{len(self.subscriptions)+1}"
                    except Exception:
                        nm = f"订阅{len(self.subscriptions)+1}"
                    self.subscriptions.append({"name": nm, "url": text})
                self.log("正在拉取订阅...")
                last_err = None
                resp = None
                for attempt in range(3):
                    try:
                        resp = requests.get(
                            text,
                            timeout=15,
                            headers={"User-Agent": "Mozilla/5.0 Mobility/" + APP_VERSION},
                        )
                        resp.raise_for_status()
                        self._sub_refresh_fail_count = 0
                        break
                    except Exception as e:
                        last_err = e
                        self._sub_refresh_fail_count = int(getattr(self, "_sub_refresh_fail_count", 0) or 0) + 1
                        if attempt < 2:
                            wait = 0.5 * (2 ** attempt)
                            self.log("订阅拉取失败，%.1f 秒后重试（%s/3）…" % (wait, attempt + 1))
                            time.sleep(wait)
                        else:
                            try:
                                for s in list(getattr(self, "subscriptions", None) or []):
                                    if (s.get("url") or "").strip() == text:
                                        s["last_err"] = str(last_err)[:120]
                                        s["last_ok"] = s.get("last_ok") or ""
                                        break
                            except Exception:
                                pass
                            raise last_err
                new_nodes = parse_nodes_any(resp.text) or parse_subscription_content(resp.text)
                try:
                    import time as _time
                    for s in list(getattr(self, "subscriptions", None) or []):
                        if (s.get("url") or "").strip() == text:
                            s["last_ok"] = _time.strftime("%Y-%m-%d %H:%M")
                            s["last_err"] = ""
                            s["last_count"] = len(new_nodes or [])
                            break
                except Exception:
                    pass
                sub_name = "订阅"
                try:
                    if getattr(self, "sub_select", None) is not None:
                        sub_name = (self.sub_select.get() or "订阅").strip() or "订阅"
                except Exception:
                    pass
                try:
                    for s in self.subscriptions or []:
                        if (s.get("url") or "").strip() == text:
                            sub_name = (s.get("name") or sub_name).strip() or sub_name
                            break
                except Exception:
                    pass
                sub_name = normalize_group_name(sub_name, local=False)
                for n in new_nodes or []:
                    if isinstance(n, dict):
                        n["_group"] = sub_name
                        n["group"] = sub_name
                # 多订阅共存：只替换本订阅组，保留其它在线组与本地组
                base = []
                for n in list(prev_nodes or []):
                    if not isinstance(n, dict):
                        continue
                    g = (n.get("_group") or n.get("group") or "").strip()
                    if g == sub_name:
                        continue
                    base.append(n)
                merged = self.merge_nodes_with_dup_policy(base, list(new_nodes or []), context="订阅加载")
                if merged is None:
                    # 用户取消：恢复原列表
                    self.nodes = list(prev_nodes or [])
                    return
                added = max(0, len(merged) - len(base))
                self.nodes = merged
                self.group_nodes_by_sub = True
                # 其它分组折叠，新导入分组展开并选中
                try:
                    if not hasattr(self, "_collapsed_groups") or not isinstance(self._collapsed_groups, set):
                        self._collapsed_groups = set()
                    for n in self.nodes or []:
                        if isinstance(n, dict):
                            gg = (n.get("_group") or n.get("group") or "").strip()
                            if gg and gg != sub_name:
                                self._collapsed_groups.add(gg)
                    self._collapsed_groups.discard(sub_name)
                    self._selected_group_view = sub_name
                    self._active_test_group = sub_name
                except Exception:
                    pass
                self.log("订阅解析完成：本组 %s 个，合计 %s 个（已切换到：%s）" % (added, len(self.nodes), sub_name))
            else:
                self.subscription_url = ""
                if "://" in text and "\n" not in text:
                    node = parse_link(text)
                    if node:
                        # 单节点追加，不清空已有
                        node["_group"] = node.get("_group") or self.next_clipboard_group_name()
                        node["group"] = node["_group"]
                        prev = list(prev_nodes or [])
                        prev.append(node)
                        self.nodes = prev
                    else:
                        self.nodes = prev_nodes
                else:
                    parsed = parse_subscription_content(text) or parse_nodes_any(text) or []
                    for n in parsed:
                        if isinstance(n, dict) and not n.get("_group"):
                            n["_group"] = self.next_clipboard_group_name()
                            n["group"] = n["_group"]
                    seen = set()
                    merged = list(prev_nodes or [])
                    for n in merged:
                        if isinstance(n, dict):
                            seen.add("%s|%s|%s|%s" % (n.get("protocol"), n.get("address"), n.get("port"), n.get("name")))
                    for n in parsed:
                        if not isinstance(n, dict):
                            continue
                        key = "%s|%s|%s|%s" % (n.get("protocol"), n.get("address"), n.get("port"), n.get("name"))
                        if key in seen:
                            continue
                        seen.add(key)
                        merged.append(n)
                    self.nodes = merged
                self.log("解析完成，共 %s 个节点" % len(self.nodes or []))
        except Exception as e:
            err = str(e)
            self.log("加载失败：%s" % err)
            # 失败快速复位：恢复按钮并清空 URL 栏（避免残留乱码/失效链接）
            self.after(0, lambda: _reset_load_ui(clear_entry=True))
            return

        if not self.nodes:
            self.log("未解析到有效节点")
            try:
                self.refresh_node_list()
            except Exception:
                pass
            self.after(0, lambda: _reset_load_ui(clear_entry=True))
            return

        count = len(self.nodes)

        def _ui_ok():
            try:
                self.log("解析到 %s 个节点，正在刷新列表..." % count)
                try:
                    if text.startswith(("http://", "https://")):
                        self.entry.delete(0, "end")
                except Exception:
                    pass
                self.refresh_node_list(keep_selection=False)
                try:
                    self.refresh_sub_select()
                except Exception:
                    pass
                self.save_settings()
            finally:
                try:
                    self.load_btn.configure(state="normal")
                except Exception:
                    pass
                self._loading_nodes = False
        self.after(0, _ui_ok)


    def on_dns_change(self, value=None):
        self.dns_mode = self.dns_combo.get() or "系统默认"
        try:
            self.dns_entry.pack_forget()
        except Exception:
            pass
        if self.dns_mode == "自定义":
            try:
                self._open_custom_dns_dialog()
            except Exception as e:
                try:
                    self.log("打开自定义 DNS 失败：%s" % e)
                except Exception:
                    pass
            return
        self.save_settings()
        self.log(f"DNS 模式：{self.dns_mode}（重启代理后生效）")

    def _open_custom_dns_dialog(self):
        dlg = ctk.CTkToplevel(self)
        dlg.title("自定义 DNS")
        dlg.geometry("420x180")
        dlg.transient(self)
        try:
            dlg.grab_set()
        except Exception:
            pass
        ctk.CTkLabel(dlg, text="请输入 DNS（多个用逗号分隔）", font=("Microsoft YaHei UI", 13)).pack(
            anchor="w", padx=16, pady=(16, 6)
        )
        ent = ctk.CTkEntry(dlg, height=34, placeholder_text="例如 8.8.8.8,1.1.1.1")
        ent.pack(fill="x", padx=16, pady=4)
        try:
            cur = ""
            if getattr(self, "dns_entry", None) is not None:
                cur = (self.dns_entry.get() or "").strip()
            if not cur:
                cur = getattr(self, "custom_dns", "") or ""
            if cur:
                ent.insert(0, cur)
        except Exception:
            pass

        def _ok():
            val = (ent.get() or "").strip()
            if not val:
                self.log("未填写 DNS，已取消自定义")
                try:
                    self.dns_mode = "系统默认"
                    self.dns_combo.set("系统默认")
                except Exception:
                    pass
                try:
                    dlg.destroy()
                except Exception:
                    pass
                return
            try:
                if getattr(self, "dns_entry", None) is not None:
                    self.dns_entry.delete(0, "end")
                    self.dns_entry.insert(0, val)
            except Exception:
                pass
            self.custom_dns = val
            self.dns_mode = "自定义"
            try:
                self.dns_combo.set("自定义")
            except Exception:
                pass
            self.save_settings()
            self.log("DNS 模式：自定义 → %s（重启代理后生效）" % val)
            try:
                dlg.destroy()
            except Exception:
                pass

        def _cancel():
            try:
                self.dns_mode = "系统默认"
                self.dns_combo.set("系统默认")
            except Exception:
                pass
            try:
                dlg.destroy()
            except Exception:
                pass

        bf = ctk.CTkFrame(dlg, fg_color="transparent")
        bf.pack(fill="x", padx=16, pady=16)
        ctk.CTkButton(bf, text="确定", width=100, command=_ok).pack(side="right", padx=4)
        ctk.CTkButton(bf, text="取消", width=100, fg_color="gray", command=_cancel).pack(side="right", padx=4)

    def on_loglevel_change(self, value=None):
        self.log_level = self.loglevel_combo.get() or "警告"
        self.save_settings()
        self.log(f"日志级别：{self.log_level}（重启代理后生效）")

    def export_latency_csv(self):
        try:
            from tkinter import filedialog
            path = filedialog.asksaveasfilename(
                title="导出测速结果", defaultextension=".csv",
                initialfile="mobility_latency.csv",
                filetypes=[("CSV", "*.csv"), ("All", "*.*")],
            )
            if not path:
                return
            import csv
            with open(path, "w", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f)
                w.writerow(["协议", "名称", "地址", "端口", "分组", "延迟ms", "流量"])
                for n in list(self.nodes or []):
                    if not isinstance(n, dict):
                        continue
                    lat = n.get("latency")
                    if isinstance(lat, int) and lat >= 0:
                        lat_s = str(lat)
                    elif lat == -1:
                        lat_s = "超时"
                    else:
                        lat_s = ""
                    w.writerow([
                        n.get("protocol") or "",
                        n.get("name") or "",
                        n.get("address") or "",
                        n.get("port") or "",
                        n.get("_group") or n.get("group") or "",
                        lat_s,
                        n.get("traffic") or n.get("total_bytes") or "",
                    ])
            self.log("操作：已导出测速结果 %s" % path)
        except Exception as ex:
            self.log("操作：导出测速失败：%s" % ex)

    def retry_load_subscription(self):
        try:
            self.log("操作：重试拉取订阅…")
            if hasattr(self, "load_subscription"):
                self.load_subscription()
            elif hasattr(self, "on_load"):
                self.on_load()
            else:
                self.log("操作：未找到加载入口")
        except Exception as ex:
            self.log("操作：重试失败：%s" % ex)

    def test_all_thread(self):
        if self.is_testing:
            self.log("正在测速中，请稍候...")
            return
        if not self.nodes:
            self.log("请先加载节点")
            return
        Thread(target=lambda: self.test_all(only_filtered=False), daemon=True).start()

    def test_filtered_thread(self):
        if self.is_testing:
            self.log("正在测速中，请稍候...")
            return
        if not self.nodes:
            self.log("请先加载节点")
            return
        view = self.filtered_nodes()
        if not view:
            self.log("当前筛选结果为空")
            return
        Thread(target=lambda: self.test_all(only_filtered=True), daemon=True).start()

    def test_current_group_thread(self):
        if self.is_testing:
            self.log("正在测速中，请稍候...")
            return
        if not self.nodes:
            self.log("请先加载节点")
            return
        g = (getattr(self, "_active_test_group", None) or getattr(self, "_selected_group_view", None) or "").strip()
        if not g:
            node = getattr(self, "current_node", None) or getattr(self, "_pending_node", None)
            if not node:
                for n in self.nodes:
                    if isinstance(n, dict):
                        node = n
                        break
            if node:
                g = (node.get("_group") or node.get("group") or "未分组").strip() or "未分组"
        if not g:
            self.log("请先点击要测速的分组栏，再点 ⚡")
            return
        try:
            g2 = normalize_group_name(g, local=g.startswith("本地"))
            if g2:
                g = g2
        except Exception:
            pass
        self._active_test_group = g
        # 虚拟分组「所有」：直接测全部
        g_plain = (g or "").replace("在线：", "").replace("在线:", "").replace("本地：", "").replace("本地:", "").strip()
        g_plain = g_plain.split("(")[0].strip()
        if g in ("所有", "全部", "All", "all") or g_plain == "所有":
            cnt = sum(1 for n in self.nodes if isinstance(n, dict))
            self.log("开始测速所选分组：所有（%d 个节点）" % cnt)
            Thread(target=lambda: self.test_all(only_filtered=False, only_group="所有"), daemon=True).start()
            return
        cnt = 0
        for n in self.nodes:
            if not isinstance(n, dict):
                continue
            gg = (n.get("_group") or n.get("group") or "").strip()
            try:
                ggn = normalize_group_name(gg, local=gg.startswith("本地")) or gg
            except Exception:
                ggn = gg
            if gg == g or ggn == g:
                cnt += 1
        self.log("开始测速所选分组：%s（%d 个节点）" % (g, cnt))
        if cnt <= 0:
            self.log("该分组下没有节点，请重新点击分组栏后再试")
            return
        Thread(target=lambda gg=g: self.test_all(only_filtered=False, only_group=gg), daemon=True).start()

    def test_all(self, only_filtered: bool = False, only_group: str | None = None):

        self.is_testing = True
        try:
            import time as _t
            self._test_t0 = _t.time()
        except Exception:
            self._test_t0 = 0
        if bool(getattr(self, "tun_enabled", False)) and bool(getattr(self, "is_running", False)):
            try:
                self.log("提示：TUN 运行中，测速使用直连 TCP（避免被 TUN 劫持导致全超时）")
            except Exception:
                pass
            self._tun_speedtest_tcp_only = True
        else:
            self._tun_speedtest_tcp_only = False
        # 用户重新测速：解除手动选节点锁定，允许测速后自动优选/故障转移
        try:
            self._manual_node_lock = False
        except Exception:
            pass

        # 建立待测列表：(全局 index, node)
        if only_filtered:
            targets = []
            for i, n in enumerate(self.nodes):
                if n in self.filtered_nodes() or n.get("_label") in {x.get("_label") for x in self.filtered_nodes()}:
                    targets.append((i, n))
            # 更稳妥：按过滤关键词重新筛
            kw = (self.filter_text or "").strip().lower()
            targets = []
            for i, n in enumerate(self.nodes):
                if not kw:
                    targets.append((i, n))
                else:
                    blob = f"{n.get('name','')} {n.get('address','')} {n.get('protocol','')}".lower()
                    if kw in blob:
                        targets.append((i, n))
            self.log(f"仅测速筛选结果：{len(targets)} 个节点")
        else:
            targets = [(i, n) for i, n in enumerate(self.nodes)]

        if only_group:
            g0 = str(only_group).strip()
            # 虚拟分组「所有」：测全部节点
            g0_plain = g0.replace("在线：", "").replace("在线:", "").replace("本地：", "").replace("本地:", "").strip()
            if g0 in ("所有", "全部", "All", "all") or g0_plain.startswith("所有") or g0_plain.split("(")[0].strip() == "所有":
                self._last_tested_group = "所有"
                self.log("测速全部分组节点：%s 个" % len(targets))
            else:
                try:
                    g0n = normalize_group_name(g0, local=g0.startswith("本地")) or g0
                except Exception:
                    g0n = g0
                def _gmatch(n):
                    gg = ((n.get("_group") or n.get("group") or "").strip() or "未分组")
                    if gg == g0 or gg == g0n:
                        return True
                    try:
                        ggn = normalize_group_name(gg, local=gg.startswith("本地")) or gg
                    except Exception:
                        ggn = gg
                    return ggn == g0 or ggn == g0n
                targets = [(i, n) for i, n in targets if _gmatch(n)]
                self._last_tested_group = g0n
                self.log("仅测速当前分组：%s（%s 个）" % (g0n, len(targets)))
        else:
            self._last_tested_group = None

        total = len(targets)
        if total == 0:
            self.log("没有可测速的节点")
            self.is_testing = False
            return

        try:
            chosen = int(self.workers_combo.get())
        except Exception:
            chosen = TEST_WORKERS_DEFAULT
        workers = min(chosen, max(1, total))
        timeout = float(getattr(self, "test_timeout", DEFAULT_TEST_TIMEOUT) or DEFAULT_TEST_TIMEOUT)
        if timeout > 3.0:
            timeout = 3.0
        self.log(f"开始并行测速：{total} 个节点，并发 {workers}，超时 {timeout}s")
        try:
            if not has_ipv6_connectivity():
                if not getattr(self, "_logged_no_ipv6", False):
                    self.log("提示：本机无可用 IPv6，已跳过 IPv6 地址测速（属网络环境，非故障）")
                    self._logged_no_ipv6 = True
        except Exception:
            pass
        # 测速期间挂起列表重建，避免滚动/刷新卡顿
        self._suspend_ui_refresh = True
        t_start = time.perf_counter()
        ok = 0

        def _one(pair):
            i, node = pair
            try:
                if not isinstance(node, dict):
                    return i, None
                if getattr(self, "_halt_actions", False):
                    return i, None
                proto = str(node.get("protocol") or "").lower().strip()
                try:
                    p0 = int(node.get("port") or 0)
                except Exception:
                    p0 = 0
                if p0 <= 0 and proto in ("masque", "hysteria2", "hy2", "tuic", "hysteria", "anytls"):
                    p0 = 443
                hosts = extract_hosts_from_node(node)
                if not hosts:
                    addr = str(node.get("address") or node.get("ip") or "").strip().strip("[]")
                    if addr and not is_private_ip(addr):
                        hosts = [addr]
                if not hosts or p0 <= 0:
                    return i, None
                to = float(timeout) if timeout else 3.0
                if to > 5.0:
                    to = 5.0
                if to < 1.5:
                    to = 1.5
                # 高延迟协议放宽，但仍返回真实 ms，绝不因偏大改成超时
                udp_like = proto in ("masque", "hysteria2", "hy2", "tuic", "wireguard", "wg", "anytls", "hysteria")
                tls_like = proto in ("anytls", "trojan", "vless", "vmess") or (p0 in (443, 8443, 2053, 2083, 2087, 2096))
                if udp_like or tls_like:
                    if to < 4.0:
                        to = 4.0
                ports = [p0]
                if proto == "masque":
                    for extra in (443, 8443):
                        if extra not in ports:
                            ports.append(extra)
                sni = str(node.get("sni") or node.get("host") or node.get("servername") or "").strip()
                candidates = []

                def _add(ms):
                    if ms is None:
                        return
                    try:
                        v = int(ms)
                    except Exception:
                        return
                    if v < 0:
                        return
                    candidates.append(v)

                # 1) anytls / TLS 类：优先 TLS 握手耗时（比纯 TCP 更接近真实可用）
                if tls_like or proto == "anytls":
                    for h in hosts[:2]:
                        for pt in ports[:2]:
                            try:
                                _add(tls_ping(h, pt, timeout=to, server_name=sni or h))
                            except Exception:
                                pass
                            if candidates:
                                break
                        if candidates:
                            break

                # 2) 通用 TCP（Hy2 等也先测，避免 UDP 空等虚高）
                for h in hosts[:3]:
                    for pt in ports:
                        try:
                            _add(tcp_ping(h, pt, timeout=to))
                        except Exception:
                            pass
                        if candidates and proto in ("vmess", "vless", "trojan", "ss", "shadowsocks", "socks"):
                            break
                    if candidates and proto in ("vmess", "vless", "trojan", "ss", "shadowsocks", "socks"):
                        break

                # 3) UDP 补充（短超时；无回包也只给温和 ms，不标超时）
                if udp_like:
                    if not candidates:
                        for h in hosts[:2]:
                            for pt in ports[:2]:
                                try:
                                    _add(udp_probe(h, pt, timeout=min(to, 1.0)))
                                except Exception:
                                    pass
                    else:
                        for h in hosts[:1]:
                            try:
                                _add(udp_probe(h, ports[0], timeout=0.4))
                            except Exception:
                                pass

                if not candidates:
                    # 全部失败 → 才记超时；有任意成功（哪怕上千 ms）都保留数字
                    return i, None
                # 取最小值作为延迟（多种探测中最快的一次）
                return i, int(min(candidates))
            except Exception:
                return i, None

        try:
            with ThreadPoolExecutor(max_workers=workers) as ex:
                futs = [ex.submit(_one, p) for p in targets]
                done = 0
                for fut in as_completed(futs):
                    if getattr(self, "_halt_actions", False):
                        break
                    i, ms = fut.result()
                    done += 1
                    if ms is None:
                        self.nodes[i]["latency"] = -1
                    else:
                        self.nodes[i]["latency"] = int(ms)
                        ok += 1
                    step = max(20, total // 10)
                    if done % step == 0 or done == total:
                        d, tot = done, total
                        try:
                            self.after(0, lambda d=d, tot=tot: self.log("  进度 %d/%d ..." % (d, tot)))
                        except Exception:
                            try:
                                self.log("  进度 %d/%d ..." % (d, tot))
                            except Exception:
                                pass
        finally:
            self._suspend_ui_refresh = False

        try:
            import time as _t
            elapsed = _t.time() - float(getattr(self, "_test_t0", _t.time()) or _t.time())
        except Exception:
            elapsed = 0
        try:
            self.log("测速完成：成功 %d/%d，耗时 %.1fs" % (ok, total, elapsed))
        except Exception:
            pass

        ranked = sorted(
            [n for n in self.nodes if isinstance(n, dict) and isinstance(n.get("latency"), int) and n["latency"] >= 0],
            key=lambda x: x["latency"]
        )
        for n in ranked[:5]:
            self.log(f"  优: {n['name']} → {n['latency']}ms")

        def _finish_ui():
            # 测速结束：组内按延迟重排 + 选最低延迟（不碰顶栏按钮 state）
            self.is_testing = False
            try:
                # 全局按延迟排序，refresh 时组内再次排序
                def _lat_key(n):
                    if not isinstance(n, dict):
                        return (2, 10**9)
                    lat = n.get("latency")
                    if lat is None:
                        return (2, 10**9)
                    try:
                        v = int(lat)
                    except Exception:
                        return (2, 10**9)
                    if v < 0:
                        return (1, 10**9)
                    return (0, v)
                try:
                    self.nodes.sort(key=_lat_key)
                except Exception:
                    pass
                self.refresh_node_list(keep_selection=True, resort=True)
            except Exception:
                try:
                    self._update_node_latency_labels()
                except Exception:
                    pass
            try:
                # 全部测速（_last_tested_group 为空）时跨组选最低延迟
                fg = not bool((getattr(self, "_last_tested_group", None) or "").strip())
                self._allow_auto_pick = True
                try:
                    self.select_best(force_global=fg)
                finally:
                    self._allow_auto_pick = False
            except Exception:
                pass
            # 存盘放到后台，避免卡住 UI
            def _save():
                try:
                    self.save_settings()
                except Exception:
                    pass
            try:
                Thread(target=_save, daemon=True).start()
            except Exception:
                try:
                    self.save_settings()
                except Exception:
                    pass
            # 不再 configure 顶栏按钮 state，杜绝图标闪烁
        try:
            self.after(0, _finish_ui)
        except Exception:
            self.is_testing = False
        if hasattr(self, "test_filter_btn"):
            self.after(0, lambda: self.test_filter_btn.configure(state="normal"))

    def select_best(self, force_global: bool = False):
        # 仅测速完成后允许自动优选；其它刷新/排序禁止改选节点
        if not getattr(self, "_allow_auto_pick", False):
            return
        if not self.nodes:
            self.log("没有节点可选")
            return
        # 全部测速：跨所有分组选最低延迟；分组测速：仅本组
        if force_global:
            prefer_g = ""
        else:
            prefer_g = (getattr(self, "_last_tested_group", None) or "").strip()
            # 「所有」虚拟分组：按全部节点选最低延迟
            pg = prefer_g.replace("在线：", "").replace("在线:", "").replace("本地：", "").replace("本地:", "").strip()
            pg = pg.split("(")[0].strip()
            if prefer_g in ("所有", "全部", "All", "all") or pg == "所有":
                prefer_g = ""

        def _gnorm(g):
            g = (g or "").strip()
            if not g:
                return ""
            try:
                return normalize_group_name(g, local=g.startswith("本地")) or g
            except Exception:
                return g

        prefer_n = _gnorm(prefer_g) if prefer_g else ""
        pool = []
        for n in self.nodes:
            if not isinstance(n, dict):
                continue
            lat = n.get("latency")
            if lat is None or (isinstance(lat, (int, float)) and lat < 0):
                continue
            if prefer_g or prefer_n:
                g = (n.get("_group") or n.get("group") or "").strip()
                gn = _gnorm(g)
                if g != prefer_g and gn != prefer_g and g != prefer_n and gn != prefer_n:
                    continue
            pool.append(n)
        if not pool:
            if prefer_g:
                self.log("本组没有测速成功的节点（不跨组选择）")
                return
            pool = [n for n in self.nodes if isinstance(n, dict) and isinstance(n.get("latency"), int) and n.get("latency") >= 0]
        best = None
        for n in pool:
            lat = n.get("latency")
            if best is None or lat < best["latency"]:
                best = n
            elif best is not None and lat == best["latency"]:
                if node_key(n) < node_key(best):
                    best = n
        if best is None:
            self.log("没有测速成功的节点，请先点「当前分组测速」或「测速全部」")
            return
        if bool(getattr(self, "tun_enabled", False)):
            try:
                self._manual_node_lock = True
            except Exception:
                pass
            self.log("TUN 已开启：测速完成，保持当前节点（请手动点选切换）")
            return
        # 测速选节点：仅选中，绝不自动启动代理
        self._block_autostart_once = True
        self.current_node = best
        try:
            self._manual_node_lock = False
            self._failover_tried = set()
        except Exception:
            pass
        self._selected_label = best.get("_label") or best.get("name")
        self._pending_node = best
        self._pending_label = self._selected_label
        try:
            self._pending_key = node_key(best)
        except Exception:
            self._pending_key = None
        try:
            bg = (best.get("_group") or best.get("group") or "").strip()
            if bg:
                self._selected_group_view = bg
                self._active_test_group = bg
        except Exception:
            pass
        g = (best.get("_group") or best.get("group") or "").strip()
        gtxt = f"，分组：{g}" if g else ""
        self.log(f"已选择最低延迟：{best['name']} ({best['latency']}ms){gtxt}")
        if g:
            try:
                self._collapse_others(g)
            except Exception:
                self._active_test_group = g
        try:
            self.refresh_node_list(keep_selection=True, resort=False)
        except Exception:
            pass
        try:
            self._focus_node_ui(best)
        except Exception:
            try:
                self.current_label.configure(text=self._short_node_text(best, f"{best.get('latency')}ms"))
            except Exception:
                pass
            try:
                self.after(80, lambda n=best: self._scroll_to_node(n))
            except Exception:
                pass
        try:
            Thread(target=self.save_settings, daemon=True).start()
        except Exception:
            try:
                self.save_settings()
            except Exception:
                pass

    def resolve_live_node(self, node):
        """按唯一键从当前 self.nodes 取最新节点对象，避免列表刷新后引用失效。"""
        if not isinstance(node, dict):
            return None
        try:
            k = node_key(node)
        except Exception:
            k = None
        if k:
            for n in self.nodes or []:
                if not isinstance(n, dict):
                    continue
                try:
                    if node_key(n) == k:
                        return n
                except Exception:
                    pass
        # 回退：地址端口协议
        addr, port, proto = node.get("address"), node.get("port"), node.get("protocol")
        for n in self.nodes or []:
            if not isinstance(n, dict):
                continue
            if n.get("address") == addr and n.get("port") == port and n.get("protocol") == proto:
                return n
        return node if node in (self.nodes or []) else None

    def get_selected_node(self):
        node = getattr(self, "current_node", None) or getattr(self, "_pending_node", None)
        live = self.resolve_live_node(node) if node else None
        if live:
            return live
        if self.nodes:
            return self.nodes[0]
        return None



    def _parse_ip_list(self, text: str) -> list:
        out = []
        if not text:
            return out
        for chunk in text.replace(",", "\n").splitlines():
            s = chunk.strip()
            if s and not s.startswith("#"):
                out.append(s)
        return out

    def parse_domain_list(self, text: str) -> list:
        if not text:
            return []
        parts = []
        for chunk in text.replace("\n", ",").split(","):
            d = chunk.strip().lower()
            if not d:
                continue
            # 支持 *.example.com -> domain:example.com 或完整域名
            if d.startswith("*."):
                d = "domain:" + d[2:]
            elif d.startswith("domain:") or d.startswith("full:") or d.startswith("regexp:"):
                pass
            else:
                d = "domain:" + d
            parts.append(d)
        # 去重保序
        seen = set()
        out = []
        for p in parts:
            if p not in seen:
                seen.add(p)
                out.append(p)
        return out

    def apply_custom_domains(self):
        if getattr(self, "direct_entry", None) is not None:
            self.direct_domains = self.direct_entry.get().strip()
        if getattr(self, "proxy_entry", None) is not None:
            self.proxy_domains = self.proxy_entry.get().strip()
        self.save_settings()
        dd = self.parse_domain_list(self.direct_domains)
        pd = self.parse_domain_list(self.proxy_domains)
        self.log(f"自定义域名已保存：直连 {len(dd)} 条，代理 {len(pd)} 条")
        if self.is_running:
            self.log("域名规则已更改，请停止后重新启动代理以生效")


    def _safe_widget_get(self, name: str, default=""):
        """安全读取控件值，避免控件为 None 时 .get 报错。"""
        w = getattr(self, name, None)
        if w is None:
            return default
        try:
            return w.get()
        except Exception:
            return default

    def build_routing_rules(self) -> list:
        """根据代理模式生成路由规则"""
        mode = self.proxy_mode or PROXY_MODE_DEFAULT
        direct_txt = self._safe_widget_get("direct_entry", None)
        if direct_txt is None:
            direct_txt = getattr(self, "direct_domains", "") or ""
        proxy_txt = self._safe_widget_get("proxy_entry", None)
        if proxy_txt is None:
            proxy_txt = getattr(self, "proxy_domains", "") or ""
        custom_direct = self.parse_domain_list(direct_txt or "")
        custom_proxy = self.parse_domain_list(proxy_txt or "")

        rules = []
        # 自定义域名优先
        if custom_direct:
            rules.append({"type": "field", "outboundTag": "direct", "domain": custom_direct})
        if custom_proxy:
            rules.append({"type": "field", "outboundTag": "proxy", "domain": custom_proxy})
        extra_d = self.parse_domain_list(getattr(self, "routing_extra_direct", "") or "")
        extra_p = self.parse_domain_list(getattr(self, "routing_extra_proxy", "") or "")
        extra_b = self.parse_domain_list(getattr(self, "routing_extra_block", "") or "")
        if extra_d:
            rules.append({"type": "field", "outboundTag": "direct", "domain": extra_d})
        if extra_p:
            rules.append({"type": "field", "outboundTag": "proxy", "domain": extra_p})
        if extra_b:
            rules.append({"type": "field", "outboundTag": "block", "domain": extra_b})
        ip_d = self._parse_ip_list(getattr(self, "routing_extra_ip_direct", "") or "")
        ip_p = self._parse_ip_list(getattr(self, "routing_extra_ip_proxy", "") or "")
        if ip_d:
            rules.append({"type": "field", "outboundTag": "direct", "ip": ip_d})
        if ip_p:
            rules.append({"type": "field", "outboundTag": "proxy", "ip": ip_p})

        # 直连模式：全部直连
        if mode == "直连模式":
            rules.append({"type": "field", "outboundTag": "direct", "network": "tcp,udp"})
            return rules

        # 全局模式：仅私有地址直连，其余走代理
        if mode == "全局模式":
            rules.append({"type": "field", "outboundTag": "direct", "ip": ["geoip:private"]})
            rules.append({"type": "field", "outboundTag": "proxy", "network": "tcp,udp"})
            return rules

        # 规则模式：国内直连，国外代理
        # 屏蔽 443/UDP，迫使浏览器走 TCP（减轻 YouTube QUIC 经代理极慢/白屏）
        rules.extend([
            {"type": "field", "outboundTag": "direct", "ip": ["geoip:private"]},
            {"type": "field", "outboundTag": "direct", "domain": ["geosite:private"]},
            {"type": "field", "outboundTag": "block", "port": "443", "network": "udp"},
            # 国内直连：即使节点挂了，国内站仍走 freedom
            {"type": "field", "outboundTag": "direct", "ip": ["geoip:cn"]},
            {"type": "field", "outboundTag": "direct", "domain": ["geosite:cn", "regexp:.*[.]cn$", "domain:baidu.com", "domain:qq.com", "domain:weixin.qq.com", "domain:aliyun.com", "domain:taobao.com", "domain:jd.com", "domain:163.com", "domain:126.com", "domain:bilibili.com", "domain:zhihu.com", "domain:douyin.com", "domain:bytedance.com", "domain:tencent.com", "domain:huawei.com", "domain:mi.com", "domain:iqiyi.com", "domain:youku.com"]},
            {"type": "field", "outboundTag": "proxy", "network": "tcp,udp"},
        ])
        return rules

    def create_config(self, node: dict) -> Path:
        try:
            node = self._apply_policy_group_node(node)
        except Exception:
            pass
        outbound = build_outbound(node)
        if not outbound:
            raise ValueError("无法生成出站配置")
        try:
            pre = self._resolve_chain_pre_node()
            if pre is not None:
                pre_ob = build_outbound(pre)
                if pre_ob:
                    pre_ob["tag"] = "chain-pre"
                    outbound.setdefault("streamSettings", {})
                    outbound["streamSettings"].setdefault("sockopt", {})
                    outbound["streamSettings"]["sockopt"]["dialerProxy"] = "chain-pre"
                    self._chain_pre_outbound = pre_ob
                    self.log("链式代理已启用，前置：%s" % ((pre.get("name") or "")[:40]))
                else:
                    self._chain_pre_outbound = None
            else:
                self._chain_pre_outbound = None
        except Exception:
            self._chain_pre_outbound = None
        try:
            ss = outbound.get("streamSettings") or {}
            self.log(
                "出站摘要：proto=%s net=%s sec=%s sni=%s"
                % (
                    outbound.get("protocol"),
                    ss.get("network"),
                    ss.get("security") or "none",
                    ((ss.get("tlsSettings") or ss.get("realitySettings") or {}).get("serverName") or ""),
                )
            )
        except Exception:
            pass

        mode = self.proxy_mode or PROXY_MODE_DEFAULT
        # 直连模式时默认出站改为 direct，更干净
        outbounds = [
            outbound,
            {"tag": "direct", "protocol": "freedom", "settings": {"domainStrategy": "UseIP"}},
            {"tag": "block", "protocol": "blackhole"},
        ]
        try:
            pre_ob = getattr(self, "_chain_pre_outbound", None)
            if pre_ob:
                outbounds.insert(1, pre_ob)
        except Exception:
            pass
        try:
            outbounds = self._append_custom_outbounds_xray(outbounds)
        except Exception:
            pass
        if mode == "直连模式":
            # 把 direct 放第一位作为默认
            outbounds = [
                {"tag": "direct", "protocol": "freedom", "settings": {"domainStrategy": "UseIP"}},
                outbound,
                {"tag": "block", "protocol": "blackhole"},
            ]

        socks_port, http_port = self.get_ports()
        listen_ip = "0.0.0.0" if self.allow_lan else "127.0.0.1"

        # DNS
        dns_mode = self._safe_widget_get("dns_combo", None)
        if dns_mode is None:
            dns_mode = getattr(self, "dns_mode", "系统默认") or "系统默认"
        dns_servers = DNS_PRESETS.get(dns_mode) if isinstance(DNS_PRESETS, dict) else None
        if dns_mode == "自定义":
            raw = self._safe_widget_get("dns_entry", None)
            if raw is None:
                raw = getattr(self, "dns_custom", "") or ""
            dns_servers = [x.strip() for x in str(raw).split(",") if x.strip()]
        log_level_label = self._safe_widget_get("loglevel_combo", None)
        if log_level_label is None:
            log_level_label = getattr(self, "log_level", "警告") or "警告"
        log_level = LOG_LEVEL_MAP.get(log_level_label, "warning") if isinstance(LOG_LEVEL_MAP, dict) else "warning"

        # access 写盘会严重拖慢每个连接；与 v2rayN 一致默认关闭访问日志
        config = {
            "log": {
                "loglevel": log_level if log_level in ("warning", "error", "info", "debug") else "warning",
                "access": "none",
                "error": str(getattr(self, "logs_dir", self.core_dir) / "xray-error.log"),
            },
            "inbounds": [
                {
                    "tag": "socks",
                    "port": socks_port,
                    "listen": listen_ip,
                    "protocol": "socks",
                    "settings": {"udp": True},
                    "sniffing": {
                        "enabled": True,
                        "routeOnly": True,
                        "destOverride": ["http", "tls", "quic"],
                    },
                },
                {
                    "tag": "http",
                    "port": http_port,
                    "listen": listen_ip,
                    "protocol": "http",
                    "sniffing": {
                        "enabled": True,
                        "routeOnly": True,
                        "destOverride": ["http", "tls", "quic"],
                    },
                },
            ],
            "outbounds": outbounds,
            "routing": {
                "domainStrategy": "IPIfNonMatch",
                "rules": self.build_routing_rules(),
            },
        }
        # Stats API：节点流量统计依赖此接口（轻量采样 / 实时统计）
        try:
            api_port = int(getattr(self, "api_port", 10085) or 10085)
            config["stats"] = {}
            config["api"] = {"tag": "api", "services": ["StatsService"]}
            config["policy"] = {
                "levels": {
                    "0": {
                        "handshake": 4,
                        "connIdle": 300,
                        "uplinkOnly": 2,
                        "downlinkOnly": 5,
                        "bufferSize": 10240,
                    }
                },
                "system": {
                    "statsInboundUplink": True,
                    "statsInboundDownlink": True,
                    "statsOutboundUplink": True,
                    "statsOutboundDownlink": True,
                }
            }
            ibs = list(config.get("inbounds") or [])
            if not any(isinstance(x, dict) and x.get("tag") == "api" for x in ibs):
                ibs.append({
                    "tag": "api",
                    "listen": "127.0.0.1",
                    "port": api_port,
                    "protocol": "dokodemo-door",
                    "settings": {"address": "127.0.0.1"},
                })
            config["inbounds"] = ibs
            rules = list((config.get("routing") or {}).get("rules") or [])
            rules.insert(0, {"type": "field", "inboundTag": ["api"], "outboundTag": "api"})
            config.setdefault("routing", {})["rules"] = rules
            # API 出站占位
            obs = list(config.get("outbounds") or [])
            if not any(isinstance(o, dict) and o.get("tag") == "api" for o in obs):
                obs.append({"tag": "api", "protocol": "freedom", "settings": {}})
            config["outbounds"] = obs
        except Exception:
            pass
        # 出站 sockopt 加速（tcpNoDelay）
        try:
            for ob in config.get("outbounds") or []:
                if not isinstance(ob, dict):
                    continue
                if ob.get("protocol") in ("freedom", "blackhole", "dns"):
                    continue
                ss = ob.setdefault("streamSettings", {})
                so = ss.setdefault("sockopt", {})
                so["tcpNoDelay"] = True
                so["tcpKeepAliveIdle"] = 30
                # Mux 在部分 CDN/Trojan/VLESS 上会导致 503/断流，默认关闭（与 v2rayN 常见稳妥配置一致）
                if isinstance(ob, dict):
                    ob["mux"] = {"enabled": False}
        except Exception:
            pass
        if dns_servers:
            # 简单列表（兼容旧预设）
            config["dns"] = {"servers": dns_servers, "queryStrategy": "UseIPv4"}
        else:
            # 默认分流 DNS：国外域名走 1.1.1.1，国内走阿里，避免污染导致 Google/YouTube 极慢
            config["dns"] = {
                "queryStrategy": "UseIPv4",
                "servers": [
                    {
                        "address": "1.1.1.1",
                        "domains": ["geosite:geolocation-!cn"],
                        "expectIPs": ["geoip:!cn"],
                    },
                    {
                        "address": "8.8.8.8",
                        "domains": ["geosite:geolocation-!cn"],
                    },
                    {
                        "address": "223.5.5.5",
                        "domains": ["geosite:cn"],
                        "expectIPs": ["geoip:cn"],
                    },
                    "223.5.5.5",
                    "1.1.1.1",
                ],
            }



        try:
            config = self._merge_custom_config(config)
        except Exception:
            pass
        config_path = self.core_dir / "config.json"
        with open(config_path, "w", encoding="utf-8") as f:
            json.dump(config, f, indent=2, ensure_ascii=False)
        # 调试副本
        try:
            logs_dir = Path(getattr(self, "logs_dir", self.core_dir))
            logs_dir.mkdir(parents=True, exist_ok=True)
            (logs_dir / "last-config.json").write_text(
                json.dumps(config, indent=2, ensure_ascii=False), encoding="utf-8"
            )
        except Exception:
            pass
        return config_path

    def write_pac_file(self, port: int) -> Path:
        """生成更稳妥的 PAC：直连内网/常用国内域名，其余走代理。"""
        pac_path = Path(getattr(self, "base_dir", Path("."))) / "mobility.pac"
        port = int(port)
        body = (
            "function FindProxyForURL(url, host) {\n"
            "  host = host.toLowerCase();\n"
            "  if (isPlainHostName(host) || shExpMatch(host, \"localhost\") ||\n"
            "      shExpMatch(host, \"127.*\") || shExpMatch(host, \"10.*\") ||\n"
            "      shExpMatch(host, \"192.168.*\") || shExpMatch(host, \"172.16.*\") ||\n"
            "      shExpMatch(host, \"172.17.*\") || shExpMatch(host, \"172.18.*\") ||\n"
            "      shExpMatch(host, \"172.19.*\") || shExpMatch(host, \"172.2*.*\") ||\n"
            "      shExpMatch(host, \"172.30.*\") || shExpMatch(host, \"172.31.*\") ||\n"
            "      shExpMatch(host, \"*.local\") || shExpMatch(host, \"*.lan\"))\n"
            "    return \"DIRECT\";\n"
            "  if (shExpMatch(host, \"*.cn\") || shExpMatch(host, \"*.baidu.com\") ||\n"
            "      shExpMatch(host, \"*.qq.com\") || shExpMatch(host, \"*.aliyun.com\") ||\n"
            "      shExpMatch(host, \"*.taobao.com\") || shExpMatch(host, \"*.jd.com\") ||\n"
            "      shExpMatch(host, \"*.163.com\") || shExpMatch(host, \"*.126.com\"))\n"
            "    return \"DIRECT\";\n"
            "  return \"PROXY 127.0.0.1:%d; DIRECT\";\n"
            "}\n"
        ) % port
        try:
            pac_path.write_text(body, encoding="utf-8")
        except Exception:
            pass
        return pac_path


    def apply_system_proxy_for_mode(self, port: int) -> bool:
        # TUN 模式不写系统代理，避免退出后干扰 v2rayN；流量走虚拟网卡
        if bool(getattr(self, "tun_enabled", False)):
            return True
        mode = getattr(self, "proxy_mode", "") or ""
        if "PAC" in mode:
            # 现代 Windows/浏览器常忽略 file:// PAC，导致网页全挂。
            # 等效实现：系统 HTTP 代理 + Xray 规则分流；同时写出 pac 文件供手工使用。
            try:
                self.write_pac_file(port)
            except Exception:
                pass
            ok = self.set_system_proxy(True, port, pac=False)
            if ok:
                self.log("PAC 模式：已设系统代理 127.0.0.1:%s（规则分流，兼容浏览器）" % port)
                self.log("已生成 mobility.pac（若需可在系统设置中手动指定）")
            return ok
        return self.set_system_proxy(True, port, pac=False)

    def _tray_notify(self, title: str, message: str):
        try:
            icon = getattr(self, "tray_icon", None)
            if icon is not None and hasattr(icon, "notify"):
                icon.notify(str(message)[:200], str(title)[:60])
        except Exception:
            pass

    def _notify_proxy_change(self):
        """通知系统代理设置已变更（WinINET + 广播，尽量让 v2rayN 立即生效）。"""
        try:
            INTERNET_OPTION_SETTINGS_CHANGED = 39
            INTERNET_OPTION_REFRESH = 37
            INTERNET_OPTION_PROXY_SETTINGS_CHANGED = 95
            fn = ctypes.windll.Wininet.InternetSetOptionW
            fn(0, INTERNET_OPTION_SETTINGS_CHANGED, 0, 0)
            fn(0, INTERNET_OPTION_PROXY_SETTINGS_CHANGED, 0, 0)
            fn(0, INTERNET_OPTION_REFRESH, 0, 0)
        except Exception:
            pass
        try:
            HWND_BROADCAST = 0xFFFF
            WM_SETTINGCHANGE = 0x001A
            SMTO_ABORTIFHUNG = 0x0002
            ctypes.windll.user32.SendMessageTimeoutW(
                HWND_BROADCAST, WM_SETTINGCHANGE, 0, "Internet Settings",
                SMTO_ABORTIFHUNG, 1000, ctypes.byref(ctypes.c_ulong())
            )
        except Exception:
            try:
                ctypes.windll.user32.SendMessageW(0xFFFF, 0x001A, 0, 0)
            except Exception:
                pass

    def _read_proxy_reg(self):
        """读取当前 WinINet 代理设置。"""
        data = {
            "ProxyEnable": 0,
            "ProxyServer": "",
            "AutoConfigURL": "",
            "had_auto": False,
            "had_server": False,
        }
        key_path = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
        try:
            k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_READ)
            try:
                data["ProxyEnable"], _ = winreg.QueryValueEx(k, "ProxyEnable")
            except Exception:
                pass
            try:
                data["ProxyServer"], _ = winreg.QueryValueEx(k, "ProxyServer")
                data["had_server"] = True
            except Exception:
                pass
            try:
                data["AutoConfigURL"], _ = winreg.QueryValueEx(k, "AutoConfigURL")
                data["had_auto"] = True
            except Exception:
                pass
            winreg.CloseKey(k)
        except Exception:
            pass
        return data

    def _proxy_backup_path(self) -> Path:
        base = Path(getattr(self, "base_dir", Path(".")))
        d = base / "logs"
        try:
            d.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass
        return d / "proxy_backup.json"

    def save_proxy_before_override(self):
        """在本软件写入系统代理前，备份当前设置（便于退出后还给 v2rayN）。"""
        # 已接管过则保留首次备份，避免把 Mobility 自己的代理当备份
        if self._proxy_owned and self._proxy_backup is not None:
            return
        cur = self._read_proxy_reg()
        v = (cur.get("ProxyServer") or "").lower().replace(" ", "")
        ours = ("127.0.0.1:10808", "127.0.0.1:10809", "127.0.0.1:20808", "127.0.0.1:20809")
        if any(x in v for x in ours):
            self._proxy_backup = {
                "ProxyEnable": 0,
                "ProxyServer": "",
                "ProxyOverride": cur.get("ProxyOverride") or "",
                "AutoConfigURL": "",
                "had_server": False,
                "had_override": bool(cur.get("had_override")),
                "had_pac": False,
            }
        else:
            self._proxy_backup = cur
        try:
            import json as _json
            self._proxy_backup_path().write_text(
                _json.dumps(self._proxy_backup, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass
        self._winhttp_backup = None

    def restore_proxy_backup(self):
        """完整还原进入本软件前的系统代理，并通知系统（尽量让 v2rayN 无需换节点）。"""
        key_path = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
        b = self._proxy_backup
        if b is None:
            try:
                import json as _json
                bp = self._proxy_backup_path()
                if bp.exists():
                    b = _json.loads(bp.read_text(encoding="utf-8"))
                    self._proxy_backup = b
            except Exception:
                b = None
        ours = (
            "127.0.0.1:10808", "127.0.0.1:10809", "127.0.0.1:20808", "127.0.0.1:20809",
            "localhost:10808", "localhost:10809", "localhost:20808", "localhost:20809",
        )
        try:
            k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_ALL_ACCESS)

            def _is_ours(server):
                v = (server or "").lower().replace(" ", "")
                return any(x in v for x in ours)

            if b and isinstance(b, dict):
                try:
                    enable = int(b.get("ProxyEnable") or 0)
                except Exception:
                    enable = 0
                server = b.get("ProxyServer") or ""
                if _is_ours(server):
                    enable = 0
                    server = ""
                try:
                    winreg.SetValueEx(k, "ProxyEnable", 0, winreg.REG_DWORD, 1 if enable else 0)
                except Exception:
                    pass
                if server and enable:
                    try:
                        winreg.SetValueEx(k, "ProxyServer", 0, winreg.REG_SZ, str(server))
                    except Exception:
                        pass
                else:
                    try:
                        winreg.SetValueEx(k, "ProxyServer", 0, winreg.REG_SZ, "")
                    except Exception:
                        try:
                            winreg.DeleteValue(k, "ProxyServer")
                        except Exception:
                            pass
                try:
                    ov = b.get("ProxyOverride")
                    if ov is not None and b.get("had_override"):
                        winreg.SetValueEx(k, "ProxyOverride", 0, winreg.REG_SZ, str(ov))
                except Exception:
                    pass
                try:
                    pac = b.get("AutoConfigURL") or ""
                    if pac and b.get("had_pac"):
                        winreg.SetValueEx(k, "AutoConfigURL", 0, winreg.REG_SZ, str(pac))
                    else:
                        try:
                            winreg.SetValueEx(k, "AutoConfigURL", 0, winreg.REG_SZ, "")
                        except Exception:
                            try:
                                winreg.DeleteValue(k, "AutoConfigURL")
                            except Exception:
                                pass
                except Exception:
                    pass
            else:
                try:
                    val, _ = winreg.QueryValueEx(k, "ProxyServer")
                except Exception:
                    val = ""
                if getattr(self, "_proxy_owned", False) or _is_ours(val):
                    try:
                        winreg.SetValueEx(k, "ProxyEnable", 0, winreg.REG_DWORD, 0)
                    except Exception:
                        pass
                    if _is_ours(val):
                        try:
                            winreg.SetValueEx(k, "ProxyServer", 0, winreg.REG_SZ, "")
                        except Exception:
                            try:
                                winreg.DeleteValue(k, "ProxyServer")
                            except Exception:
                                pass
            try:
                winreg.CloseKey(k)
            except Exception:
                pass
        except Exception:
            pass
        try:
            self._proxy_owned = False
        except Exception:
            pass
        try:
            self._notify_proxy_change()
        except Exception:
            pass
        try:
            import time as _t
            _t.sleep(0.05)
            self._notify_proxy_change()
        except Exception:
            pass


    def clear_system_proxy_force(self) -> bool:
        """强制关闭系统代理（仅在无备份或明确需要清空时使用）。"""
        ok = True
        key_path = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
        try:
            internet_settings = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_ALL_ACCESS
            )
            try:
                winreg.SetValueEx(internet_settings, "ProxyEnable", 0, winreg.REG_DWORD, 0)
            except Exception:
                ok = False
            for name in ("AutoConfigURL", "ProxyServer"):
                try:
                    winreg.DeleteValue(internet_settings, name)
                except Exception:
                    pass
            winreg.CloseKey(internet_settings)
        except Exception:
            ok = False
        self._notify_proxy_change()
        return ok


    def _our_core_dirs(self):
        dirs = []
        try:
            d = getattr(self, "core_dir", None)
            if d:
                dirs.append(str(Path(d).resolve()).lower())
        except Exception:
            pass
        try:
            b = getattr(self, "base_dir", None)
            if not b:
                try:
                    b = get_base_dir()
                except Exception:
                    b = None
            if b:
                dirs.append(str(Path(b).resolve()).lower())
                dirs.append(str((Path(b) / "core").resolve()).lower())
        except Exception:
            pass
        out = []
        for x in dirs:
            if x and x not in out:
                out.append(x)
        return out

    def _pid_is_our_core(self, pid) -> bool:
        try:
            ipid = int(pid)
        except Exception:
            return False
        if ipid <= 4:
            return False
        try:
            flags = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
        except Exception:
            flags = 0
        path = ""
        try:
            out = subprocess.check_output(
                ["wmic", "process", "where", "ProcessId=%s" % ipid, "get", "ExecutablePath", "/VALUE"],
                creationflags=flags, text=True, errors="ignore", timeout=2,
            )
            for line in (out or "").splitlines():
                if line.upper().startswith("EXECUTABLEPATH="):
                    path = line.split("=", 1)[-1].strip().strip('"')
                    break
        except Exception:
            path = ""
        if not path:
            return False
        pl = path.replace("/", "\\").lower()
        for d in self._our_core_dirs():
            if d and d in pl:
                return True
        return False

    def _kill_our_core_processes(self, ports=None):
        """只结束本软件持有的核心进程句柄，不做全局 taskkill / wmic（避免卡顿与误杀 v2rayN）。"""
        for attr in ("xray_process", "singbox_process", "mihomo_process", "hysteria_process"):
            proc = getattr(self, attr, None)
            if proc is not None:
                try:
                    if proc.poll() is None:
                        proc.terminate()
                except Exception:
                    pass
                try:
                    if proc.poll() is None:
                        proc.kill()
                except Exception:
                    pass
                try:
                    setattr(self, attr, None)
                except Exception:
                    pass

    
    def kill_stale_core_processes(self):
        """结束后台由本软件拉起的核心。"""
        try:
            self._kill_our_core_processes()
        except Exception:
            pass

    
    def _port_is_busy(self, port: int) -> bool:
        try:
            import socket
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(0.25)
            busy = s.connect_ex(("127.0.0.1", int(port))) == 0
            s.close()
            return busy
        except Exception:
            return False

    def _restore_default_ports_if_temp(self):
        """临时端口用完后回到默认 10808/10809。"""
        try:
            if not getattr(self, "_ports_temporarily_switched", False):
                return
            self.socks_port = 10808
            self.http_port = 10809
            self._ports_temporarily_switched = False
            try:
                if getattr(self, "socks_entry", None) is not None:
                    self.socks_entry.delete(0, "end")
                if getattr(self, "http_entry", None) is not None:
                    self.http_entry.delete(0, "end")
            except Exception:
                pass
            try:
                self.refresh_status_bar()
            except Exception:
                pass
        except Exception:
            pass

    def _free_core_ports(self):
        """仅释放本软件核心占用的本地端口。"""
        try:
            ports = [int(self.get_ports()[0]), int(self.get_ports()[1])]
        except Exception:
            ports = [10808, 10809]
        try:
            self._kill_our_core_processes(ports=ports)
        except Exception:
            pass

    
    def restore_network_environment(self, kill_cores: bool = True):
        """停止核心并还原系统代理（优先还原进入前的设置，兼容 v2rayN）。"""
        if getattr(self, "_restoring_network", False):
            return
        self._restoring_network = True
        try:
            for stopper in (getattr(self, "stop_singbox", None), getattr(self, "stop_mihomo", None)):
                if stopper:
                    try:
                        stopper()
                    except Exception:
                        pass
            if self.xray_process:
                try:
                    self.xray_process.kill()
                except Exception:
                    pass
                self.xray_process = None
            if kill_cores:
                try:
                    self.kill_stale_core_processes()
                except Exception:
                    pass
            # 关键点：还原备份，而不是粗暴清空（否则 v2rayN 需换节点重写代理）
            try:
                # 只要曾经写过系统代理或存在备份，就还原；绝不强制清空
                if self._proxy_owned or self._proxy_backup is not None:
                    self.restore_proxy_backup()
                else:
                    # 尝试从磁盘备份还原（异常退出后的二次打开再退出）
                    try:
                        if self._proxy_backup_path().exists():
                            self.restore_proxy_backup()
                    except Exception:
                        pass
            except Exception:
                pass
            try:
                self.clear_local_proxy_env()
            except Exception:
                pass
        finally:
            self._restoring_network = False

    def force_clear_stale_proxy(self):
        """若系统代理仍指向本软件本地端口，强制关闭，避免拖垮 v2rayN 等其它客户端。"""
        if sys.platform != "win32":
            return False
        try:
            hp = str(int(getattr(self, "http_port", 10809) or 10809))
            sp = str(int(getattr(self, "socks_port", 10808) or 10808))
            markers = (
                "127.0.0.1:%s" % hp,
                "127.0.0.1:%s" % sp,
                "localhost:%s" % hp,
                "localhost:%s" % sp,
            )
            key_path = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
            k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_ALL_ACCESS)
            changed = False
            try:
                enable, _ = winreg.QueryValueEx(k, "ProxyEnable")
            except Exception:
                enable = 0
            try:
                server, _ = winreg.QueryValueEx(k, "ProxyServer")
            except Exception:
                server = ""
            server_l = str(server or "").lower().replace(" ", "")
            points_here = any(m in server_l for m in markers)
            try:
                auto, _ = winreg.QueryValueEx(k, "AutoConfigURL")
            except Exception:
                auto = ""
            auto_l = str(auto or "").lower()
            pac_here = "mobility.pac" in auto_l
            if int(enable or 0) == 1 and points_here:
                winreg.SetValueEx(k, "ProxyEnable", 0, winreg.REG_DWORD, 0)
                changed = True
            if points_here:
                try:
                    winreg.DeleteValue(k, "ProxyServer")
                except Exception:
                    try:
                        winreg.SetValueEx(k, "ProxyServer", 0, winreg.REG_SZ, "")
                    except Exception:
                        pass
                changed = True
            if pac_here:
                try:
                    winreg.DeleteValue(k, "AutoConfigURL")
                except Exception:
                    try:
                        winreg.SetValueEx(k, "AutoConfigURL", 0, winreg.REG_SZ, "")
                    except Exception:
                        pass
                changed = True
            winreg.CloseKey(k)
            if changed:
                try:
                    self._notify_proxy_change()
                except Exception:
                    pass
                try:
                    self.log("已清除残留的本软件系统代理（避免影响其它客户端）")
                except Exception:
                    pass
            return changed
        except Exception:
            return False


    def _apply_sysproxy_after_start(self, http_port: int):
        """启动后设置系统代理（TUN 下也设置，保证浏览器可上网）。"""
        try:
            return bool(self.set_system_proxy(True, port=int(http_port)))
        except Exception as e:
            try:
                self.log("设置系统代理失败：%s" % e)
            except Exception:
                pass
            return False


    def _force_clear_our_proxy_if_stale(self):
        """退出后若系统代理仍指向本软件 10808/10809，则还原备份或关闭，避免拖死 v2rayN。"""
        try:
            reg = self._read_proxy_reg()
            v = (reg.get("ProxyServer") or "").lower().replace(" ", "")
            ours = (
                "127.0.0.1:10808", "127.0.0.1:10809",
                "127.0.0.1:20808", "127.0.0.1:20809",
                "localhost:10808", "localhost:10809",
                "localhost:20808", "localhost:20809",
                "socks=127.0.0.1", "http=127.0.0.1",
            )
            if not any(x in v for x in ours):
                return
            # 仍指向我们：优先还原备份
            try:
                self.restore_proxy_backup()
            except Exception:
                pass
            reg2 = self._read_proxy_reg()
            v2 = (reg2.get("ProxyServer") or "").lower().replace(" ", "")
            if any(x in v2 for x in ("127.0.0.1:10808", "127.0.0.1:10809")):
                key_path = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
                k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_ALL_ACCESS)
                try:
                    winreg.SetValueEx(k, "ProxyEnable", 0, winreg.REG_DWORD, 0)
                except Exception:
                    pass
                try:
                    winreg.DeleteValue(k, "ProxyServer")
                except Exception:
                    try:
                        winreg.SetValueEx(k, "ProxyServer", 0, winreg.REG_SZ, "")
                    except Exception:
                        pass
                try:
                    winreg.CloseKey(k)
                except Exception:
                    pass
            try:
                self._notify_proxy_change()
            except Exception:
                pass
        except Exception:
            pass

    def set_system_proxy(self, enable: bool, port: int = 10809, pac: bool = False):
        try:
            # 关闭：只还原备份，绝不先清空（否则会把 v2rayN 的系统代理弄丢）
            if not enable:
                try:
                    self.restore_proxy_backup()
                except Exception:
                    pass
                try:
                    self._force_clear_our_proxy_if_stale()
                except Exception:
                    pass
                try:
                    self._notify_proxy_change()
                except Exception:
                    pass
                self._proxy_owned = False
                return True

            try:
                self.save_proxy_before_override()
            except Exception:
                pass
            internet_settings = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Internet Settings",
                0, winreg.KEY_ALL_ACCESS
            )
            if pac:
                pac_path = self.write_pac_file(port)
                url = pac_path.resolve().as_uri()
                winreg.SetValueEx(internet_settings, "ProxyEnable", 0, winreg.REG_DWORD, 0)
                winreg.SetValueEx(internet_settings, "AutoConfigURL", 0, winreg.REG_SZ, url)
            else:
                # 必须清掉 PAC，否则浏览器仍走旧 AutoConfigURL
                for _ in range(2):
                    try:
                        winreg.DeleteValue(internet_settings, "AutoConfigURL")
                    except Exception:
                        pass
                    try:
                        winreg.SetValueEx(internet_settings, "AutoConfigURL", 0, winreg.REG_SZ, "")
                    except Exception:
                        pass
                winreg.SetValueEx(internet_settings, "ProxyEnable", 0, winreg.REG_DWORD, 1)
                ps = "socks=127.0.0.1:%(s)s;http=127.0.0.1:%(p)s;https=127.0.0.1:%(p)s" % {"s": int(getattr(self, "socks_port", 10808) or 10808), "p": int(port)}
                winreg.SetValueEx(internet_settings, "ProxyServer", 0, winreg.REG_SZ, ps)
                try:
                    winreg.SetValueEx(
                        internet_settings, "ProxyOverride", 0, winreg.REG_SZ,
                        "localhost;127.*;10.*;172.16.*;172.17.*;172.18.*;172.19.*;172.2*;172.3*;192.168.*;<local>",
                    )
                except Exception:
                    pass
            winreg.CloseKey(internet_settings)
            self._notify_proxy_change()
            self._proxy_owned = True
            try:
                cur = self._read_proxy_reg()
                self.log(
                    "系统代理状态：Enable=%s Server=%s PAC=%s"
                    % (cur.get("ProxyEnable"), (cur.get("ProxyServer") or "")[:80],
                       "有" if (cur.get("AutoConfigURL") or "").strip() else "无")
                )
            except Exception:
                pass
            return True
        except Exception as e:
            self.log("设置系统代理失败：%s" % e)
            return False

    def read_xray_error(self) -> str:
        err_file = self.core_dir / "error.log"
        if not err_file.exists():
            return ""
        try:
            lines = err_file.read_text(encoding="utf-8", errors="ignore").strip().splitlines()
            return "\n".join(lines[-8:]) if lines else ""
        except Exception:
            return ""

    def _node_alias_only(self, node: dict) -> str:
        """仅别名：去掉 | 后的 IP/端口/备注等长串。"""
        if not isinstance(node, dict):
            return "无"
        name = str(node.get("name") or "").strip()
        if not name:
            return str(node.get("address") or "无")[:20]
        if "|" in name:
            name = name.split("|", 1)[0].strip()
        if not name:
            name = str(node.get("address") or "无")
        if len(name) > 22:
            name = name[:21] + "…"
        return name

    def _short_node_text(self, node: dict, lat_s: str = "") -> str:
        name = self._node_alias_only(node) if isinstance(node, dict) else "无"
        proto = (node or {}).get("protocol") or ""
        # 顶栏空间有限，过长用省略号，避免挡住核心版本
        max_name = 18
        if len(name) > max_name:
            name = name[: max_name - 1] + "…"
        base = f"节点：{name}"
        if proto:
            base = f"节点：[{proto}] {name}"
        if lat_s:
            base += f" ({lat_s})"
        if len(base) > 36:
            base = base[:35] + "…"
        return base

    def _fmt_bytes(self, n: float) -> str:
        n = float(n or 0)
        for u in ("B", "KB", "MB", "GB", "TB"):
            if abs(n) < 1024:
                return f"{n:.1f} {u}" if u != "B" else f"{int(n)} {u}"
            n /= 1024
        return f"{n:.1f} PB"

    def _fmt_duration(self, secs: float) -> str:
        secs = int(max(0, secs))
        h, r = divmod(secs, 3600)
        m, s = divmod(r, 60)
        return f"{h:02d}:{m:02d}:{s:02d}"

    def _probe_stats_api(self):
        """启动后探测 Stats API 是否可用（只提示一次）。"""
        try:
            if getattr(self, "_stats_api_probed", False):
                return
            self._stats_api_probed = True
            xray_exe = self.core_dir / "xray.exe"
            if not xray_exe.exists() or not self.xray_process:
                return
            api_port = int(getattr(self, "api_port", 10085))
            flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(0.4)
                ok = s.connect_ex(("127.0.0.1", api_port)) == 0
                s.close()
            except Exception:
                ok = False
            if not ok:
                self.log("流量统计：API 端口 %s 未监听，统计可能为 0" % api_port)
                return
            r = subprocess.run(
                [str(xray_exe), "api", "statsquery", "--server=127.0.0.1:%d" % api_port, "-pattern", "outbound"],
                capture_output=True, text=True, timeout=2.5,
                creationflags=flags, cwd=str(self.core_dir),
            )
            out = ((r.stdout or "") + (r.stderr or "")).strip()
            if r.returncode == 0 or "value" in out.lower() or ">>>" in out:
                self.log("流量统计：Stats API 已就绪")
            else:
                self.log("流量统计：API 响应异常，界面速率可能为 0")
        except Exception as e:
            try:
                self.log("流量统计探测失败：%s" % e)
            except Exception:
                pass

    def _query_mihomo_traffic(self):
        """Mihomo external-controller 累计流量 (up, down)。"""
        try:
            proc = getattr(self, "mihomo_process", None)
            if proc is not None:
                try:
                    if proc.poll() is not None:
                        return None
                except Exception:
                    pass
            import urllib.request
            req = urllib.request.Request(
                "http://127.0.0.1:9090/connections",
                headers={"User-Agent": "Mobility"},
            )
            with urllib.request.urlopen(req, timeout=1.5) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="ignore") or "{}")
            if not isinstance(data, dict):
                return None
            up = int(data.get("uploadTotal") or 0)
            down = int(data.get("downloadTotal") or 0)
            if up < 0:
                up = 0
            if down < 0:
                down = 0
            return up, down
        except Exception:
            return None

    def _query_xray_traffic(self):
        """返回 (uplink_bytes, downlink_bytes) 或 None。"""
        try:
            if not self.xray_process or (self.xray_process.poll() if self.xray_process is not None else 0) is not None:
                return None
            xray_exe = self.core_dir / "xray.exe"
            if not xray_exe.exists():
                return None
            flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            api_port = int(getattr(self, "api_port", 10085))
            import re as _re

            def _run(args):
                try:
                    r = subprocess.run(
                        args, capture_output=True, text=True, timeout=1.8,
                        creationflags=flags, cwd=str(self.core_dir),
                    )
                    return ((r.stdout or "") + (r.stderr or "")).strip()
                except Exception:
                    return ""

            def _collect_from_mapping(items):
                up = down = 0
                up_i = down_i = 0
                for it in items:
                    if not isinstance(it, dict):
                        continue
                    name = str(it.get("name") or "").lower()
                    try:
                        val = int(it.get("value") or 0)
                    except Exception:
                        val = 0
                    if val < 0:
                        val = 0
                    if "outbound>>>proxy>>>uplink" in name or "outbound>>>proxy>>>traffic>>>uplink" in name:
                        up = max(up, val)
                    elif "outbound>>>proxy>>>downlink" in name or "outbound>>>proxy>>>traffic>>>downlink" in name:
                        down = max(down, val)
                    elif ">>>uplink" in name and "outbound>>>" in name and "api" not in name:
                        up = max(up, val)
                    elif ">>>downlink" in name and "outbound>>>" in name and "api" not in name:
                        down = max(down, val)
                    elif "inbound>>>socks>>>uplink" in name or "inbound>>>http>>>uplink" in name:
                        up_i += val
                    elif "inbound>>>socks>>>downlink" in name or "inbound>>>http>>>downlink" in name:
                        down_i += val
                if up or down:
                    return up, down
                if up_i or down_i:
                    return up_i, down_i
                return 0, 0

            up = down = 0
            out = _run([
                str(xray_exe), "api", "statsquery",
                "--server=127.0.0.1:%d" % api_port, "-pattern", "",
            ])
            if out:
                # JSON
                js = None
                try:
                    s = out.find("{")
                    if s >= 0:
                        js = json.loads(out[s:])
                except Exception:
                    js = None
                if isinstance(js, dict):
                    items = js.get("stat") or js.get("stats") or js.get("Stat") or []
                    if isinstance(items, dict):
                        items = [items]
                    up, down = _collect_from_mapping(items or [])
                if up == 0 and down == 0:
                    # 文本格式 name / value
                    cur = ""
                    up_p = down_p = up_i = down_i = 0
                    for line in out.splitlines():
                        low = line.lower().strip()
                        if ">>>" in low:
                            cur = low
                        if "value" in low and cur:
                            ms = _re.findall(r"(\d+)", line)
                            if not ms:
                                cur = ""
                                continue
                            v = int(ms[-1])
                            if "outbound>>>proxy>>>uplink" in cur:
                                up_p = max(up_p, v)
                            elif "outbound>>>proxy>>>downlink" in cur:
                                down_p = max(down_p, v)
                            elif "inbound>>>socks>>>uplink" in cur or "inbound>>>http>>>uplink" in cur:
                                up_i += v
                            elif "inbound>>>socks>>>downlink" in cur or "inbound>>>http>>>downlink" in cur:
                                down_i += v
                            cur = ""
                    if up_p or down_p:
                        up, down = up_p, down_p
                    elif up_i or down_i:
                        up, down = up_i, down_i

            if up == 0 and down == 0:
                for n in ("outbound>>>proxy>>>uplink", "inbound>>>socks>>>uplink", "inbound>>>http>>>uplink"):
                    o2 = _run([str(xray_exe), "api", "stats", "--server=127.0.0.1:%d" % api_port, "-name", n])
                    ms = _re.findall(r"(\d+)", o2 or "")
                    if ms:
                        up = max(up, int(ms[-1]))
                for n in ("outbound>>>proxy>>>downlink", "inbound>>>socks>>>downlink", "inbound>>>http>>>downlink"):
                    o2 = _run([str(xray_exe), "api", "stats", "--server=127.0.0.1:%d" % api_port, "-name", n])
                    ms = _re.findall(r"(\d+)", o2 or "")
                    if ms:
                        down = max(down, int(ms[-1]))
            return up, down
        except Exception:
            return None


    def _xray_memory_mb(self) -> str:
        try:
            if not self.xray_process or (self.xray_process.poll() if self.xray_process is not None else 0) is not None:
                return "--"
            pid = self.xray_process.pid
            mb = None
            try:
                import psutil
                proc = psutil.Process(pid)
                # 仅当前 xray 进程，不含子进程合计膨胀
                mb = proc.memory_info().rss / (1024 * 1024)
            except Exception:
                flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
                r = subprocess.run(
                    ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                    capture_output=True, text=True, timeout=1, creationflags=flags,
                )
                parts = [x.strip().strip('"') for x in (r.stdout or "").split(",")]
                if len(parts) >= 5:
                    mem = parts[-1].replace("K", "").replace("k", "").replace(",", "").replace(" ", "")
                    try:
                        mb = int(mem) / 1024
                    except Exception:
                        pass
            if mb is None:
                return "--"
            return f"{mb:.0f} MB"
        except Exception:
            return "--"


    def _sample_stats_worker(self):
        try:
            tr = None
            core = str(getattr(self, "current_core", "") or getattr(self, "core_name", "") or "").lower()
            if "mihomo" in core or "clash" in core or "meta" in core:
                try:
                    tr = self._query_mihomo_traffic()
                except Exception:
                    tr = None
            if not tr:
                try:
                    tr = self._query_xray_traffic()
                except Exception:
                    tr = None
            if not tr:
                try:
                    tr = self._query_mihomo_traffic()
                except Exception:
                    tr = None
            now = time.time()
            speed_up = getattr(self, "_speed_up", 0.0)
            speed_down = getattr(self, "_speed_down", 0.0)
            total = (getattr(self, "_bytes_up", 0) or 0) + (getattr(self, "_bytes_down", 0) or 0)
            if tr:
                up, down = tr
                last_ts = getattr(self, "_last_stat_ts", 0) or 0
                prev_up = getattr(self, "_last_up", 0) or 0
                prev_down = getattr(self, "_last_down", 0) or 0
                delta = 0
                if last_ts:
                    dt = max(0.001, now - last_ts)
                    speed_up = max(0.0, (up - prev_up) / dt)
                    speed_down = max(0.0, (down - prev_down) / dt)
                    # 累计到当前节点（仅正向增量）
                    delta = max(0, int(up - prev_up) + int(down - prev_down))
                self._last_up, self._last_down = up, down
                self._last_stat_ts = now
                self._bytes_up, self._bytes_down = up, down
                self._speed_up, self._speed_down = speed_up, speed_down
                total = up + down
                if delta > 0:
                    try:
                        cn = getattr(self, "current_node", None)
                        if isinstance(cn, dict):
                            cn["traffic"] = int(cn.get("traffic") or 0) + delta
                            cn["total_bytes"] = int(cn.get("total_bytes") or 0) + delta
                    except Exception:
                        pass
            mem = "--"
            # 内存最多 15 秒刷新一次
            if not hasattr(self, "_last_mem_ts"):
                self._last_mem_ts = 0
            if now - self._last_mem_ts > 15:
                self._last_mem_ts = now
                mem = self._xray_memory_mb()
                self._last_mem_text = mem
            else:
                mem = getattr(self, "_last_mem_text", "--")

            def _apply():
                try:
                    light_only = bool(getattr(self, "_light_traffic_only", False))
                    if hasattr(self, "stat_up_label") and not light_only:
                        up_mbps = (speed_up * 8) / 1_000_000
                        down_mbps = (speed_down * 8) / 1_000_000
                        self.stat_up_label.configure(
                            text=f"↑ {self._fmt_bytes(speed_up)}/s ({up_mbps:.2f} Mbps)"
                        )
                        self.stat_down_label.configure(
                            text=f"↓ {self._fmt_bytes(speed_down)}/s ({down_mbps:.2f} Mbps)"
                        )
                        self.stat_total_label.configure(text=f"流量 {self._fmt_bytes(total)}")
                    # 节点流量列：轻量模式也更新
                    try:
                        cn = getattr(self, "current_node", None)
                        tree = getattr(self, "node_tree", None)
                        if isinstance(cn, dict) and tree is not None:
                            iid = None
                            try:
                                iid = (getattr(self, "_node_tree_iids", {}) or {}).get(node_key(cn))
                            except Exception:
                                iid = None
                            if not iid:
                                try:
                                    sel = tree.selection()
                                    if sel:
                                        iid = sel[0]
                                except Exception:
                                    pass
                            if iid and tree.exists(iid):
                                vals = list(tree.item(iid, "values") or [])
                                if len(vals) >= 8:
                                    b = int(cn.get("traffic") or cn.get("total_bytes") or 0)
                                    if b >= 1024 * 1024:
                                        traf_s = "%.2f MB" % (b / 1048576.0)
                                    elif b >= 10 * 1024:
                                        traf_s = "%.2f MB" % (b / 1048576.0)
                                    elif b >= 1024:
                                        traf_s = "%.1f KB" % (b / 1024.0)
                                    elif b > 0:
                                        traf_s = "%d B" % b
                                    else:
                                        traf_s = "-"
                                    vals[7] = traf_s
                                    tree.item(iid, values=vals)
                    except Exception:
                        pass
                        try:
                            self._update_tray_speed_title(
                                f"{self._fmt_bytes(speed_up)}/s",
                                f"{self._fmt_bytes(speed_down)}/s",
                            )
                        except Exception:
                            pass
                        try:
                            if getattr(self, "tray_show_speed", False):
                                try:
                                    self._update_tray_speed_title(
                                        self._fmt_bytes(speed_up),
                                        self._fmt_bytes(speed_down),
                                    )
                                except Exception:
                                    self._update_tray_speed_title()
                        except Exception:
                            pass
                    if hasattr(self, "stat_mem_label"):
                        self.stat_mem_label.configure(text=f"内存 {mem}")
                except Exception:
                    pass
                finally:
                    self._stats_busy = False
                    try:
                        self._light_traffic_only = False
                    except Exception:
                        pass
            self.after(0, _apply)
        except Exception:
            self._stats_busy = False

    def _tick_node_traffic(self):
        try:
            if not getattr(self, "is_running", False):
                try:
                    self._node_traffic_tick_on = False
                except Exception:
                    pass
                return
            if getattr(self, "_stats_busy", False):
                self.after(5000, self._tick_node_traffic)
                return
            self._light_traffic_only = True
            self._stats_busy = True
            Thread(target=self._sample_stats_worker, daemon=True).start()
        except Exception:
            pass
        try:
            self.after(5000, self._tick_node_traffic)
        except Exception:
            pass

    def on_live_stats_toggle(self):
        try:
            self.live_stats_enabled = bool(self.live_stats_var.get())
        except Exception:
            self.live_stats_enabled = False
        if self.live_stats_enabled:
            self.log("实时统计：已开启")
            if self.is_running:
                # 立即采一次
                if not getattr(self, "_stats_busy", False):
                    self._stats_busy = True
                    Thread(target=self._sample_stats_worker, daemon=True).start()
        else:
            self.log("实时统计：已关闭")
            # 关闭实时统计时同步关闭托盘网速，并去掉悬浮窗残留
            if getattr(self, "tray_show_speed", False):
                self.tray_show_speed = False
                self._live_stats_before_tray_speed = False
                try:
                    self._hide_speed_bar()
                except Exception:
                    pass
                try:
                    if getattr(self, "tray_icon", None) is not None:
                        st = "运行中" if getattr(self, "is_running", False) else "未连接"
                        self.tray_icon.title = "Mobility - %s" % st
                except Exception:
                    pass
                self.log("托盘网速显示：已随实时统计关闭")
            try:
                if hasattr(self, "stat_up_label"):
                    self.stat_up_label.configure(text="↑ --")
                    self.stat_down_label.configure(text="↓ --")
                if hasattr(self, "stat_mem_label"):
                    self.stat_mem_label.configure(text="内存 --")
            except Exception:
                pass

    def update_home_stats(self):
        try:
            if self.is_running:
                try:
                    self.status_label.configure(text="运行中", font=("Microsoft YaHei UI", 14, "bold"), text_color=("#16A34A", "#4ADE80"))
                except Exception:
                    pass
                if self._run_started_at and hasattr(self, "stat_time_label"):
                    self.stat_time_label.configure(
                        text=f"时长 {self._fmt_duration(time.time() - self._run_started_at)}"
                    )
                if getattr(self, "live_stats_enabled", False):
                    if not getattr(self, "_stats_busy", False):
                        self._stats_busy = True
                        self._light_traffic_only = False
                        Thread(target=self._sample_stats_worker, daemon=True).start()
                elif getattr(self, "is_running", False):
                    try:
                        import time as _t
                        last = float(getattr(self, "_light_traffic_ts", 0) or 0)
                        if _t.time() - last >= 8 and not getattr(self, "_stats_busy", False):
                            self._light_traffic_ts = _t.time()
                            self._stats_busy = True
                            self._light_traffic_only = True
                            Thread(target=self._sample_stats_worker, daemon=True).start()
                    except Exception:
                        pass
                else:
                    pass
                    try:
                        if hasattr(self, "stat_up_label"):
                            self.stat_up_label.configure(text="↑ --")
                            self.stat_down_label.configure(text="↓ --")
                        if hasattr(self, "stat_mem_label"):
                            self.stat_mem_label.configure(text="内存 --")
                    except Exception:
                        pass
            else:
                try:
                    self.status_label.configure(text="未运行", font=("Microsoft YaHei UI", 14, "bold"), text_color=("#DC2626", "#F87171"))
                except Exception:
                    pass
                if hasattr(self, "stat_time_label"):
                    self.stat_time_label.configure(text="时长 00:00:00")
                if hasattr(self, "stat_up_label"):
                    self.stat_up_label.configure(text="↑ 0 B/s")
                    self.stat_down_label.configure(text="↓ 0 B/s")
                    try:
                        self._update_tray_speed_title("0 B/s", "0 B/s")
                    except Exception:
                        pass
                    total = (getattr(self, "_bytes_up", 0) or 0) + (getattr(self, "_bytes_down", 0) or 0)
                    self.stat_total_label.configure(text=f"流量 {self._fmt_bytes(total)}")
                if hasattr(self, "stat_mem_label"):
                    self.stat_mem_label.configure(text="内存 --")
        except Exception:
            pass
        self.after(3500 if getattr(self, "live_stats_enabled", False) else 5000, self.update_home_stats)




    def node_to_singbox_outbound(self, node: dict) -> dict:
        """把节点转成 sing-box 出站配置。"""
        proto = (node.get("protocol") or "").lower()
        server = node.get("address") or ""
        port = int(node.get("port") or 443)
        network = (node.get("network") or "tcp").lower()
        tls_enabled = False
        if proto == "trojan":
            tls_enabled = True
        elif proto in ("vless", "vmess"):
            sec = (node.get("security") or node.get("tls") or "").lower()
            tls_enabled = sec in ("tls", "reality", "xtls")
        elif node.get("tls"):
            tls_enabled = str(node.get("tls")).lower() in ("tls", "true", "1")

        outbound = {
            "type": proto if proto != "shadowsocks" else "shadowsocks",
            "tag": "proxy",
            "server": server,
            "server_port": port,
        }

        if proto in ("socks", "socks5", "socks4"):
            outbound = {
                "type": "socks",
                "tag": "proxy",
                "server": server,
                "server_port": port,
                "version": "4" if proto == "socks4" or str(node.get("version")) == "4" else "5",
            }
            user = str(node.get("user") or node.get("username") or "").strip()
            password = str(node.get("password") or "").strip()
            if user:
                outbound["username"] = user
                outbound["password"] = password
            return outbound

        if proto in ("hysteria2", "hy2"):
            outbound = {
                "type": "hysteria2",
                "tag": "proxy",
                "server": server,
                "server_port": port,
                "password": node.get("password") or node.get("uuid") or "",
                "tls": {
                    "enabled": True,
                    "server_name": node.get("sni") or server,
                    "insecure": bool(node.get("insecure")),
                    "alpn": ["h3"],
                },
            }
            if node.get("obfs"):
                outbound["obfs"] = {
                    "type": node.get("obfs") or "salamander",
                    "password": node.get("obfs_password") or "",
                }
            return outbound
        if proto == "tuic":
            alpn = node.get("alpn") or "h3"
            if isinstance(alpn, str):
                alpn_list = [a.strip() for a in alpn.split(",") if a.strip()]
            else:
                alpn_list = list(alpn) if alpn else ["h3"]
            outbound = {
                "type": "tuic",
                "tag": "proxy",
                "server": server,
                "server_port": port,
                "uuid": node.get("uuid") or "",
                "password": node.get("password") or "",
                "congestion_control": node.get("congestion_control") or "bbr",
                "udp_relay_mode": node.get("udp_relay_mode") or "native",
                "tls": {
                    "enabled": True,
                    "server_name": node.get("sni") or server,
                    "insecure": bool(node.get("allow_insecure")),
                    "alpn": alpn_list,
                },
            }
            return outbound
        if proto == "trojan":
            outbound["password"] = node.get("password") or ""
        elif proto == "vmess":
            outbound["uuid"] = node.get("uuid") or ""
            outbound["alter_id"] = int(node.get("alterId") or 0)
            outbound["security"] = node.get("security") or "auto"
        elif proto == "vless":
            outbound["uuid"] = node.get("uuid") or ""
            flow = (node.get("flow") or "").strip()
            if flow:
                outbound["flow"] = flow
            outbound["packet_encoding"] = "xudp"
        elif proto == "shadowsocks":
            outbound["method"] = node.get("method") or "aes-256-gcm"
            outbound["password"] = node.get("password") or ""
        else:
            raise ValueError(f"sing-box 暂不支持协议：{proto}")

        # TLS
        if tls_enabled:
            tls = {
                "enabled": True,
                "server_name": node.get("sni") or node.get("host") or server,
                "insecure": True,
            }
            if (node.get("security") or "").lower() == "reality" or node.get("pbk"):
                tls["reality"] = {
                    "enabled": True,
                    "public_key": node.get("pbk") or "",
                    "short_id": node.get("sid") or "",
                }
                if node.get("fp"):
                    tls["utls"] = {"enabled": True, "fingerprint": node.get("fp") or "chrome"}
            elif node.get("fp"):
                tls["utls"] = {"enabled": True, "fingerprint": node.get("fp") or "chrome"}
            outbound["tls"] = tls

        # Transport
        if network == "ws":
            outbound["transport"] = {
                "type": "ws",
                "path": node.get("path") or "/",
                "headers": {"Host": node.get("host") or node.get("sni") or server},
            }
        elif network == "grpc":
            outbound["transport"] = {
                "type": "grpc",
                "service_name": node.get("serviceName") or node.get("path") or "",
            }
        elif network == "h2" or network == "http":
            outbound["transport"] = {
                "type": "http",
                "path": node.get("path") or "/",
                "host": [node.get("host") or node.get("sni") or server],
            }

        return outbound


    def node_to_mihomo_proxy(self, node: dict) -> dict:
        """节点转 Mihomo/Clash Meta 代理项。"""
        proto = (node.get("protocol") or "").lower()
        name = node.get("name") or "node"
        server = node.get("address") or ""
        port = int(node.get("port") or 443)
        network = (node.get("network") or "tcp").lower()
        proxy = {"name": name, "server": server, "port": port}

        if proto == "trojan":
            proxy["type"] = "trojan"
            proxy["password"] = node.get("password") or ""
            proxy["sni"] = node.get("sni") or node.get("host") or server
            proxy["skip-cert-verify"] = True
            proxy["udp"] = True
            fp = (node.get("fp") or "").strip()
            if not fp or fp in ("none", "0"):
                fp = "chrome"
            proxy["client-fingerprint"] = fp
            if network == "ws":
                proxy["network"] = "ws"
                path = node.get("path") or "/"
                try:
                    path = urllib.parse.unquote(str(path))
                except Exception:
                    path = str(path or "/")
                proxy["ws-opts"] = {
                    "path": path,
                    "headers": {"Host": node.get("host") or node.get("sni") or server},
                }
            elif network == "grpc":
                proxy["network"] = "grpc"
                proxy["grpc-opts"] = {"grpc-service-name": node.get("serviceName") or ""}
        elif proto == "vmess":
            proxy["type"] = "vmess"
            proxy["uuid"] = node.get("uuid") or ""
            proxy["alterId"] = int(node.get("alterId") or 0)
            proxy["cipher"] = node.get("security") or "auto"
            tls_on = str(node.get("tls") or "").lower() in ("tls", "true", "1")
            if tls_on or (node.get("security") or "").lower() == "tls":
                proxy["tls"] = True
                proxy["servername"] = node.get("sni") or node.get("host") or server
                proxy["skip-cert-verify"] = True
            if network == "ws":
                proxy["network"] = "ws"
                proxy["ws-opts"] = {
                    "path": node.get("path") or "/",
                    "headers": {"Host": node.get("host") or server},
                }
            elif network == "grpc":
                proxy["network"] = "grpc"
                proxy["grpc-opts"] = {"grpc-service-name": node.get("serviceName") or ""}
        elif proto == "vless":
            proxy["type"] = "vless"
            proxy["uuid"] = node.get("uuid") or ""
            proxy["flow"] = node.get("flow") or ""
            proxy["udp"] = True
            sec = (node.get("security") or "").lower()
            if str(node.get("tls") or "").lower() in ("tls", "true", "1"):
                sec = sec if sec in ("tls", "reality") else "tls"
            if sec in ("tls", "reality") or node.get("pbk"):
                proxy["tls"] = True
                proxy["servername"] = node.get("sni") or node.get("host") or server
                proxy["skip-cert-verify"] = True
                fp = (node.get("fp") or "").strip()
                if not fp or fp in ("none", "0"):
                    fp = "chrome"
                proxy["client-fingerprint"] = fp
                if sec == "reality" or node.get("pbk"):
                    proxy["reality-opts"] = {
                        "public-key": node.get("pbk") or "",
                        "short-id": node.get("sid") or "",
                    }
            if network == "ws":
                proxy["network"] = "ws"
                path = node.get("path") or "/"
                try:
                    path = urllib.parse.unquote(str(path))
                except Exception:
                    path = str(path or "/")
                proxy["ws-opts"] = {
                    "path": path,
                    "headers": {"Host": node.get("host") or node.get("sni") or server},
                }
            elif network == "grpc":
                proxy["network"] = "grpc"
                proxy["grpc-opts"] = {"grpc-service-name": node.get("serviceName") or ""}
        elif proto in ("shadowsocks", "ss"):
            proxy["type"] = "ss"
            proxy["cipher"] = node.get("method") or "aes-256-gcm"
            proxy["password"] = node.get("password") or ""
        elif proto in ("socks", "socks5", "socks4"):
            proxy["type"] = "socks5" if proto != "socks4" and str(node.get("version")) != "4" else "socks4"
            user = str(node.get("user") or node.get("username") or node.get("id") or "").strip()
            password = str(node.get("password") or node.get("pass") or "").strip()
            try:
                user, password = normalize_socks_auth(user, password)
            except Exception:
                pass
            if user:
                proxy["username"] = user
            if password or user:
                proxy["password"] = password
            # 默认开启 UDP（与 v2rayN 一致，便于游戏/DNS）
            proxy["udp"] = True if node.get("udp") is None else bool(node.get("udp"))
        elif proto in ("hysteria2", "hy2"):
            proxy["type"] = "hysteria2"
            proxy["password"] = node.get("password") or node.get("auth") or ""
            proxy["sni"] = node.get("sni") or node.get("host") or server
            proxy["skip-cert-verify"] = True
            proxy["udp"] = True
            fp = (node.get("fp") or "").strip()
            if not fp or fp in ("none", "0"):
                fp = "chrome"
            proxy["client-fingerprint"] = fp
            try:
                proxy["ports"] = str(int(node.get("port") or port))
            except Exception:
                pass
            if node.get("up"):
                proxy["up"] = node.get("up")
            if node.get("down"):
                proxy["down"] = node.get("down")
        elif proto == "tuic":
            proxy["type"] = "tuic"
            proxy["uuid"] = node.get("uuid") or ""
            proxy["password"] = node.get("password") or ""
            proxy["sni"] = node.get("sni") or server
            proxy["congestion-controller"] = node.get("congestion_control") or "bbr"
            proxy["udp-relay-mode"] = node.get("udp_relay_mode") or "native"
            proxy["skip-cert-verify"] = bool(node.get("allow_insecure"))
        elif proto == "masque":
            proxy["type"] = "masque"
            proxy["private-key"] = node.get("private_key") or node.get("private-key") or ""
            proxy["public-key"] = node.get("public_key") or node.get("public-key") or ""
            if node.get("ip"):
                proxy["ip"] = node.get("ip")
            if node.get("ipv6"):
                proxy["ipv6"] = node.get("ipv6")
            if node.get("uri"):
                proxy["uri"] = node.get("uri")
            try:
                proxy["mtu"] = int(node.get("mtu") or 1280)
            except Exception:
                proxy["mtu"] = 1280
            proxy["udp"] = True
            proxy["remote-dns-resolve"] = True
            proxy["congestion-controller"] = node.get("congestion_controller") or node.get("congestion-controller") or "bbr"
            proxy["sni"] = node.get("sni") or "www.cloudflareaccess.com"
            dns = node.get("dns") or ""
            if isinstance(dns, str) and dns.strip():
                proxy["dns"] = [x.strip() for x in dns.split(",") if x.strip()]
            elif isinstance(dns, list):
                proxy["dns"] = dns
            else:
                proxy["dns"] = ["1.1.1.1", "8.8.8.8"]
        elif proto == "anytls":
            proxy["type"] = "anytls"
            proxy["password"] = node.get("password") or ""
            proxy["sni"] = node.get("sni") or server
            proxy["client-fingerprint"] = node.get("fp") or "chrome"
            proxy["udp"] = True
            # 与常见 Clash 订阅一致，默认跳过证书校验以降低握手失败重试
            proxy["skip-cert-verify"] = True if node.get("insecure") is None else bool(node.get("insecure"))
            alpn = node.get("alpn") or ""
            if isinstance(alpn, str) and alpn.strip():
                proxy["alpn"] = [x.strip() for x in alpn.replace(";", ",").split(",") if x.strip()]
            elif isinstance(alpn, list):
                proxy["alpn"] = alpn
        elif proto in ("wireguard", "wg"):
            proxy["type"] = "wireguard"
            proxy["private-key"] = node.get("private_key") or node.get("private-key") or node.get("secretKey") or ""
            proxy["public-key"] = node.get("public_key") or node.get("public-key") or node.get("publicKey") or ""
            psk = node.get("preshared_key") or node.get("preshared-key") or node.get("preSharedKey") or ""
            if psk:
                proxy["preshared-key"] = psk
            # ip/ipv6 可能被拼成 "172.16.0.2/32,2606:.../128"，需拆分
            def _split_wg_addrs(raw):
                v4, v6 = "", ""
                s = str(raw or "").strip()
                if not s:
                    return v4, v6
                for part in re.split(r"[\s,;]+", s):
                    part = part.strip()
                    if not part:
                        continue
                    base = part.split("/")[0].strip().strip("[]")
                    if ":" in base:
                        if not v6:
                            v6 = part if "/" in part else (base + "/128")
                    elif base.count(".") == 3:
                        if not v4:
                            v4 = part if "/" in part else (base + "/32")
                return v4, v6
            ip_raw = node.get("ip") or node.get("local_address") or node.get("localAddress") or ""
            ipv6_raw = node.get("ipv6") or ""
            v4, v6 = _split_wg_addrs(ip_raw)
            if not v6 and ipv6_raw:
                _, v6b = _split_wg_addrs(ipv6_raw)
                v6 = v6 or v6b
            if not v4 and not v6:
                # 兼容 allowed-ips 误写入
                v4, v6 = _split_wg_addrs(node.get("allowed_ips") or node.get("allowed-ips") or "")
            if v4:
                proxy["ip"] = v4
            if v6:
                proxy["ipv6"] = v6
            if not proxy.get("ip") and not proxy.get("ipv6"):
                proxy["ip"] = "10.0.0.2/32"
            try:
                proxy["mtu"] = int(node.get("mtu") or 1280)
            except Exception:
                proxy["mtu"] = 1280
            proxy["udp"] = True
            allowed = node.get("allowed_ips") or node.get("allowed-ips") or ""
            if isinstance(allowed, str) and allowed.strip():
                proxy["allowed-ips"] = [x.strip() for x in re.split(r"[\s,;]+", allowed) if x.strip()]
            elif isinstance(allowed, list) and allowed:
                proxy["allowed-ips"] = allowed
            else:
                proxy["allowed-ips"] = ["0.0.0.0/0", "::/0"]
            reserved = node.get("reserved") or ""
            if reserved not in ("", None):
                try:
                    if isinstance(reserved, list):
                        proxy["reserved"] = [int(x) for x in reserved]
                    elif isinstance(reserved, str):
                        parts = [x.strip() for x in reserved.replace(" ", "").split(",") if x.strip()]
                        if parts:
                            proxy["reserved"] = [int(x) for x in parts]
                except Exception:
                    pass
            dns = node.get("dns") or ""
            if isinstance(dns, str) and dns.strip():
                proxy["dns"] = [x.strip() for x in dns.replace(";", ",").split(",") if x.strip()]
            elif isinstance(dns, list):
                proxy["dns"] = dns
            # 未写 allowed-ips 时默认全通（/Clash）
            if not proxy.get("allowed-ips"):
                proxy["allowed-ips"] = ["0.0.0.0/0", "::/0"]
        else:
            raise ValueError(f"Mihomo 暂不支持协议：{proto}")
        return proxy


    def create_hysteria_config(self, node: dict, socks_port: int, http_port: int) -> Path:
        """Hysteria2 原生核心客户端配置。"""
        server = node.get("address") or ""
        port = int(node.get("port") or 443)
        password = node.get("password") or node.get("uuid") or ""
        sni = node.get("sni") or server
        cfg = {
            "server": "%s:%s" % (server, port),
            "auth": password,
            "tls": {
                "sni": sni,
                "insecure": bool(node.get("insecure")),
            },
            "socks5": {
                "listen": "127.0.0.1:%s" % int(socks_port),
            },
            "http": {
                "listen": "127.0.0.1:%s" % int(http_port),
            },
        }
        if node.get("obfs"):
            cfg["obfs"] = {
                "type": node.get("obfs") or "salamander",
                "salamander": {"password": node.get("obfs_password") or password},
            }
        path = Path(getattr(self, "base_dir", Path("."))) / "core" / "hysteria.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def create_mihomo_config(self, node: dict, socks_port: int, http_port: int, enable_tun: bool) -> Path:
        """生成 Mihomo (Clash Meta) 配置。"""
        try:
            node = self._apply_policy_group_node(node)
        except Exception:
            pass
        proxy = self.node_to_mihomo_proxy(node)
        # 链式代理：最终节点经前置节点建连（dialer-proxy）
        self._chain_pre_mihomo = None
        try:
            pre = self._resolve_chain_pre_node()
            if pre is not None:
                # 前置不能与最终是同一节点
                try:
                    same = (node_key(pre) == node_key(node))
                except Exception:
                    same = False
                if same:
                    self.log("警告：链式前置与当前节点相同，已忽略链式")
                else:
                    pre_p = self.node_to_mihomo_proxy(pre)
                    if pre_p:
                        pre_name = "chain-pre-" + str(pre_p.get("name") or "node").strip()
                        # 去掉可能导致 YAML/引用问题的字符
                        pre_name = pre_name.replace(",", "_").replace("'", "").replace('"', "")[:60] or "chain-pre"
                        pre_p["name"] = pre_name
                        # 前置自身不能再套 dialer
                        pre_p.pop("dialer-proxy", None)
                        proxy["dialer-proxy"] = pre_name
                        self._chain_pre_mihomo = pre_p
                        self.log("操作：Mihomo 链式代理 前置[%s] → 出口[%s]" % (
                            (pre.get("name") or "")[:30], (node.get("name") or "")[:30]
                        ))
        except Exception as ex:
            self._chain_pre_mihomo = None
            try:
                self.log("链式代理配置失败：%s" % ex)
            except Exception:
                pass
        # 代理名避免特殊符号导致分组引用失败
        pname = str(proxy.get("name") or "node").strip() or "node"
        pname = pname.replace(",", "_").replace("'", "").replace('"', "")[:60] or "node"
        proxy["name"] = pname
        mode = self.proxy_mode or "规则模式"
        proto = (node.get("protocol") or "").lower()
        # 注意：Clash/Mihomo 的 global 模式走内置 GLOBAL 组，不会用我们的 PROXY 组
        # 因此用 rule + MATCH,PROXY 实现“全局走指定节点”
        if "直连" in mode:
            clash_mode = "direct"
        else:
            # 规则 / 全局 / MASQUE：统一 rule，靠 rules 决定
            clash_mode = "rule"

        need_v6 = proto in ("masque", "wireguard", "wg") or (":" in str(node.get("address") or ""))

        rules = [
            "IP-CIDR,127.0.0.0/8,DIRECT",
            "IP-CIDR,10.0.0.0/8,DIRECT",
            "IP-CIDR,172.16.0.0/12,DIRECT",
            "IP-CIDR,192.168.0.0/16,DIRECT",
            "IP-CIDR,169.254.0.0/16,DIRECT",
            "IP-CIDR,224.0.0.0/4,DIRECT",
        ]
        if clash_mode == "direct":
            rules.append("MATCH,DIRECT")
        elif "全局" in mode:
            rules.append("MATCH,PROXY")
        else:
            # 规则模式（含 MASQUE）：国内直连，减轻网页卡顿
            rules.extend([
                "GEOSITE,private,DIRECT",
                "GEOIP,private,DIRECT,no-resolve",
                "GEOSITE,cn,DIRECT",
                "DOMAIN-SUFFIX,cn,DIRECT",
                "DOMAIN-SUFFIX,中国,DIRECT",
                "DOMAIN-SUFFIX,公司,DIRECT",
                "DOMAIN-SUFFIX,网络,DIRECT",
                "DOMAIN-KEYWORD,baidu,DIRECT",
                "DOMAIN-KEYWORD,qq.com,DIRECT",
                "DOMAIN-KEYWORD,tencent,DIRECT",
                "DOMAIN-KEYWORD,weixin,DIRECT",
                "DOMAIN-KEYWORD,wechat,DIRECT",
                "DOMAIN-KEYWORD,alipay,DIRECT",
                "DOMAIN-KEYWORD,taobao,DIRECT",
                "DOMAIN-KEYWORD,tmall,DIRECT",
                "DOMAIN-KEYWORD,bilibili,DIRECT",
                "DOMAIN-KEYWORD,zhihu,DIRECT",
                "DOMAIN-KEYWORD,douyin,DIRECT",
                "DOMAIN-KEYWORD,bytedance,DIRECT",
                "DOMAIN-KEYWORD,jd.com,DIRECT",
                "DOMAIN-KEYWORD,163.com,DIRECT",
                "DOMAIN-KEYWORD,aliyun,DIRECT",
                "DOMAIN-KEYWORD,alicdn,DIRECT",
                "DOMAIN-KEYWORD,mi.com,DIRECT",
                "DOMAIN-KEYWORD,xiaomi,DIRECT",
                "DOMAIN-KEYWORD,huawei,DIRECT",
                "DOMAIN-SUFFIX,msftconnecttest.com,DIRECT",
                "DOMAIN-SUFFIX,msftncsi.com,DIRECT",
                "GEOIP,CN,DIRECT,no-resolve",
                "MATCH,PROXY",
            ])

        try:
            for _line in (getattr(self, "routing_process_direct", "") or "").replace(",", "\n").splitlines():
                _pn = (_line or "").strip()
                if _pn:
                    rules.insert(0, "PROCESS-NAME,%s,DIRECT" % _pn)
            for _line in (getattr(self, "routing_process_proxy", "") or "").replace(",", "\n").splitlines():
                _pn = (_line or "").strip()
                if _pn:
                    rules.insert(0, "PROCESS-NAME,%s,PROXY" % _pn)
        except Exception:
            pass

        cfg = {
            # 分别开启 HTTP / SOCKS，避免只有 mixed 导致 UDP/部分应用走不了 SOCKS
            "port": int(http_port),
            "socks-port": int(socks_port),
            "mixed-port": int(http_port),
            "allow-lan": bool(getattr(self, "allow_lan", False)),
            "external-controller": "127.0.0.1:9090",
            "secret": "",
            "mode": clash_mode,
            "log-level": "warning",
            "ipv6": False,
            "unified-delay": False,
            "tcp-concurrent": True,
            "profile": {"store-selected": True, "store-fake-ip": True},
            "find-process-mode": "always",
            "keep-alive-interval": 15,
            "geodata-mode": True,
            "geo-auto-update": False,
            "sniffer": {
                "enable": True,
                "force-dns-mapping": True,
                "parse-pure-ip": False,
                "override-destination": False,
                "sniff": {
                    "TLS": {"ports": [443, 8443]},
                    "HTTP": {"ports": [80, 443]},
                    "QUIC": {"ports": [443, 8443]},
                },
            },
            "dns": {
                "enable": True,
                "ipv6": False,
                "enhanced-mode": "fake-ip",
                "fake-ip-range": "198.18.0.1/16",
                "fake-ip-filter": ["*.lan", "localhost", "*.local", "geosite:cn", "geosite:private"],
                "default-nameserver": ["223.5.5.5", "119.29.29.29"],
                "nameserver": ["223.5.5.5", "1.1.1.1", "https://dns.alidns.com/dns-query"],
                "proxy-server-nameserver": ["223.5.5.5", "119.29.29.29"],
                "nameserver-policy": {
                    "geosite:cn": ["223.5.5.5", "119.29.29.29"],
                    "geosite:private": ["223.5.5.5"],
                    "+.cn": ["223.5.5.5", "119.29.29.29"],
                },
            },
            "proxies": ([self._chain_pre_mihomo, proxy] if getattr(self, "_chain_pre_mihomo", None) else [proxy]),
            "proxy-groups": [
                {"name": "PROXY", "type": "select", "proxies": [pname]},
            ],
            "rules": rules,
        }
        if enable_tun:
            cfg["tun"] = {
                "enable": True,
                "stack": "system",
                "auto-route": True,
                "auto-detect-interface": True,
                "strict-route": False,
                "mtu": 1500,
                "udp-timeout": 300,
                # 不用 any:53 全局劫持，减少退出后 DNS/路由残留影响 v2rayN
                "dns-hijack": ["198.18.0.2:53"],
                "endpoint-independent-nat": True,
                "auto-redirect": False,
            }
            cfg["dns"]["listen"] = "127.0.0.1:1053"
        # 性能相关
        cfg["tcp-concurrent"] = True
        cfg["unified-delay"] = True
        cfg["find-process-mode"] = "off"
        cfg["keep-alive-interval"] = 15
        try:
            sn = cfg.get("sniffer") or {}
            sn.update({
                "enable": True,
                "parse-pure-ip": True,
                "force-dns-mapping": True,
                "override-destination": False,
            })
            cfg["sniffer"] = sn
        except Exception:
            pass
        # 注入链式前置与自定义出站
        try:
            proxies = list(cfg.get("proxies") or [])
            pre_p = getattr(self, "_chain_pre_mihomo", None)
            if pre_p and all((x.get("name") != pre_p.get("name")) for x in proxies if isinstance(x, dict)):
                proxies.insert(0, pre_p)
            for item in list(getattr(self, "custom_outbounds", []) or []):
                if not isinstance(item, dict):
                    continue
                typ = (item.get("type") or "").lower()
                tag = item.get("tag") or "custom-out"
                if typ == "socks":
                    proxies.append({"name": tag, "type": "socks", "server": item.get("server") or "127.0.0.1",
                                    "port": int(item.get("port") or 1080),
                                    "username": item.get("user") or "", "password": item.get("pass") or ""})
                elif typ == "http":
                    proxies.append({"name": tag, "type": "http", "server": item.get("server") or "127.0.0.1",
                                    "port": int(item.get("port") or 8080),
                                    "username": item.get("user") or "", "password": item.get("pass") or ""})
            cfg["proxies"] = proxies
        except Exception:
            pass
        try:
            cfg = self._merge_custom_config(cfg)
        except Exception:
            pass
        try:
            proxies = list(cfg.get("proxies") or [])
            pre_p = getattr(self, "_chain_pre_mihomo", None)
            if pre_p and all((x.get("name") != pre_p.get("name")) for x in proxies if isinstance(x, dict)):
                proxies.insert(0, pre_p)
            for item in list(getattr(self, "custom_outbounds", []) or []):
                if not isinstance(item, dict):
                    continue
                typ = (item.get("type") or "").lower()
                tag = item.get("tag") or "custom-out"
                if typ == "socks":
                    proxies.append({"name": tag, "type": "socks", "server": item.get("server") or "127.0.0.1", "port": int(item.get("port") or 1080), "username": item.get("user") or "", "password": item.get("pass") or ""})
                elif typ == "http":
                    proxies.append({"name": tag, "type": "http", "server": item.get("server") or "127.0.0.1", "port": int(item.get("port") or 8080), "username": item.get("user") or "", "password": item.get("pass") or ""})
            cfg["proxies"] = proxies
        except Exception:
            pass
        try:
            cfg = self._merge_custom_config(cfg)
        except Exception:
            pass
        # Mihomo 支持 JSON
        path_json = self.core_dir / "mihomo.json"
        with open(path_json, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
        return path_json

    def stop_mihomo(self):
        try:
            import urllib.request
            req = urllib.request.Request(
                "http://127.0.0.1:9090/shutdown",
                data=b"",
                method="POST",
                headers={"Content-Type": "application/json"},
            )
            urllib.request.urlopen(req, timeout=2.0)
            import time as _t
            _t.sleep(0.8)
        except Exception:
            pass
        if getattr(self, "mihomo_process", None):
            try:
                self.mihomo_process.terminate()
                try:
                    self.mihomo_process.wait(timeout=4)
                except Exception:
                    self.mihomo_process.kill()
            except Exception:
                pass
            self.mihomo_process = None
        # 清理 TUN 可能残留的 DNS 缓存；给系统时间收回 auto-route
        try:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            subprocess.run(["ipconfig", "/flushdns"], capture_output=True, timeout=3, creationflags=flags)
            for _name in ("Meta", "mihomo", "Mihomo", "sing-tun", "singbox_tun"):
                try:
                    subprocess.run(
                        ["netsh", "interface", "set", "interface", "name=%s" % _name, "admin=DISABLED"],
                        capture_output=True, timeout=2, creationflags=flags,
                    )
                except Exception:
                    pass
        except Exception:
            pass
        try:
            import time as _t
            _t.sleep(0.8)
        except Exception:
            pass

    def create_singbox_full_config(self, node: dict, socks_port: int, http_port: int, enable_tun: bool) -> Path:
        """sing-box 完整配置：mixed 入站 + 可选 TUN + 节点出站。"""
        outbound = self.node_to_singbox_outbound(node)
        # sing-box 1.13+：嗅探请用 route.rules action=sniff，入站勿再写 sniff 字段
        inbounds = [
            {
                "type": "mixed",
                "tag": "mixed-in",
                "listen": "127.0.0.1",
                "listen_port": int(http_port),
            }
        ]
        # SOCKS 单独端口（与界面 SOCKS 一致）
        if int(socks_port) != int(http_port):
            inbounds.append({
                "type": "socks",
                "tag": "socks-in",
                "listen": "127.0.0.1",
                "listen_port": int(socks_port),
            })

        if enable_tun:
            excludes = [
                "127.0.0.0/8",
                "10.0.0.0/8",
                "172.16.0.0/12",
                "192.168.0.0/16",
                "169.254.0.0/16",
            ]
            try:
                addr = (node.get("address") or "").strip()
                if addr and not any(c.isalpha() for c in addr):
                    excludes.append(f"{addr}/32" if ":" not in addr or "." in addr else addr)
            except Exception:
                pass
            inbounds.append({
                "type": "tun",
                "tag": "tun-in",
                "interface_name": "Mobility0",
                "address": ["172.19.0.1/30"],
                "mtu": 1400,
                "auto_route": True,
                "strict_route": False,
                "stack": "system",
                "route_exclude_address": excludes,
            })

        mode = self.proxy_mode or "规则模式"
        rules = [{"action": "sniff"}]
        # 国内直连：优先 rule-set（geosite/geoip），再辅以常见域名兜底
        cn_suffix = [
            ".cn", ".中国", ".公司", ".网络",
            "baidu.com", "bdstatic.com", "so.com", "360.cn", "360.com", "qhimg.com",
            "qq.com", "weixin.qq.com", "gtimg.com", "qcloud.com", "tencent.com",
            "taobao.com", "alicdn.com", "alipay.com", "aliyun.com", "tmall.com", "alibaba.com",
            "bilibili.com", "bilivideo.com", "hdslb.com",
            "163.com", "126.com", "yeah.net", "netease.com",
            "zhihu.com", "zhimg.com", "douyin.com", "bytedance.com", "toutiao.com", "ixigua.com",
            "jd.com", "360buyimg.com", "mi.com", "xiaomi.com", "huawei.com", "harmonyos.com",
            "weibo.com", "sina.com.cn", "sina.com", "sohu.com", "iqiyi.com", "youku.com",
            "ifeng.com", "cctv.com", "xinhuanet.com", "people.com.cn",
            "csdn.net", "oschina.net", "gitee.com", "cnblogs.com",
            "microsoft.com", "windows.com", "live.com", "office.com", "msn.com",
            "apple.com", "icloud.com", "mzstatic.com",
            "douban.com", "smzdm.com", "pinduoduo.com", "meituan.com", "dianping.com",
            "kuaishou.com", "yy.com", "huya.com", "douyu.com",
        ]
        cn_keyword = [
            "baidu", "tencent", "weixin", "alipay", "taobao", "aliyun", "alibaba",
            "bilibili", "bytedance", "douyin", "zhihu", "xiaomi", "huawei",
            "ifeng", "xinhua", "people", "cctv", "netease",
        ]
        rule_sets = []
        if "全局" in mode:
            final = "proxy"
        elif "直连" in mode:
            final = "direct"
        else:
            rules.append({"ip_is_private": True, "outbound": "direct"})
            # 远程 rule-set（首次会直连下载并缓存；失败也不影响下方域名兜底）
            rule_sets = [
                {
                    "tag": "geosite-cn",
                    "type": "remote",
                    "format": "binary",
                    "url": "https://raw.githubusercontent.com/SagerNet/sing-geosite/rule-set/geosite-cn.srs",
                    "download_detour": "direct",
                },
                {
                    "tag": "geoip-cn",
                    "type": "remote",
                    "format": "binary",
                    "url": "https://raw.githubusercontent.com/SagerNet/sing-geoip/rule-set/geoip-cn.srs",
                    "download_detour": "direct",
                },
            ]
            rules.append({"rule_set": "geosite-cn", "outbound": "direct"})
            rules.append({"rule_set": "geoip-cn", "outbound": "direct"})
            rules.append({"domain_suffix": cn_suffix, "outbound": "direct"})
            rules.append({"domain_keyword": cn_keyword, "outbound": "direct"})
            try:
                extra_d = []
                for line in (getattr(self, "routing_extra_direct", "") or "").replace(",", "\n").splitlines():
                    d = line.strip().lstrip("*").lstrip(".")
                    if d:
                        extra_d.append(d)
                if extra_d:
                    rules.append({"domain_suffix": extra_d, "outbound": "direct"})
                extra_p = []
                for line in (getattr(self, "routing_extra_proxy", "") or "").replace(",", "\n").splitlines():
                    d = line.strip().lstrip("*").lstrip(".")
                    if d:
                        extra_p.append(d)
                if extra_p:
                    rules.append({"domain_suffix": extra_p, "outbound": "proxy"})
            except Exception:
                pass
            final = "proxy"

        dns_rules = []
        if "全局" not in mode and "直连" not in mode:
            dns_rules = [
                {"rule_set": "geosite-cn", "server": "dns-local"},
                {"domain_suffix": cn_suffix, "server": "dns-local"},
                {"domain_keyword": cn_keyword, "server": "dns-local"},
            ]
        cfg = {
            "log": {"level": "info", "timestamp": True},
            "dns": {
                "servers": [
                    {"type": "udp", "tag": "dns-local", "server": "223.5.5.5"},
                    {"type": "local", "tag": "dns-system"},
                    {"type": "udp", "tag": "dns-remote", "server": "1.1.1.1", "detour": "proxy"},
                ],
                "rules": dns_rules,
                "final": "dns-local",
                "strategy": "prefer_ipv4",
            },
            "inbounds": inbounds,
            "outbounds": [
                outbound,
                {"type": "direct", "tag": "direct"},
                {"type": "block", "tag": "block"},
            ],
            "route": {
                "auto_detect_interface": True,
                "default_domain_resolver": "dns-local",
                "final": final,
                "rules": rules,
            },
        }
        if rule_sets:
            cfg["route"]["rule_set"] = rule_sets
            cfg["dns"]["rules"] = dns_rules

        path = self.core_dir / "singbox-full.json"
        with open(path, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
        return path

    def create_singbox_tun_config(self, socks_port: int, http_port: int = None, node: dict = None) -> Path:
        """生成 sing-box TUN 配置：流量进 TUN 后转发到本地 Xray SOCKS。

        必须排除节点服务器地址，否则 Xray 访问远端会再次被 TUN 吸走形成环路，
        表现为「先普通启动再开 TUN 才通、冷启动勾选 TUN 不通」。
        """
        if http_port is None:
            try:
                _, http_port = self.get_ports()
            except Exception:
                http_port = 10809
        excludes = [
            "127.0.0.0/8",
            "10.0.0.0/8",
            "172.16.0.0/12",
            "192.168.0.0/16",
            "169.254.0.0/16",
            "224.0.0.0/4",
        ]
        # 排除当前代理节点 IP，避免出站环路
        try:
            n = node or getattr(self, "current_node", None) or {}
            addr = (n.get("address") or "").strip()
            if addr and not any(c.isalpha() for c in addr):
                # 纯 IP
                if ":" in addr and "." not in addr:
                    excludes.append(addr)  # IPv6 literal
                else:
                    excludes.append(f"{addr}/32")
            elif addr:
                # 域名：加入 dns 直连规则，并在 route 里对域名 direct（见下）
                pass
        except Exception:
            pass

        ts = dict(DEFAULT_TUN_SETTINGS)
        ts.update(getattr(self, "tun_settings", {}) or {})
        try:
            extra = (ts.get("route_exclude") or "").replace(";", ",").split(",")
            for x in extra:
                x = x.strip()
                if x and x not in excludes:
                    excludes.append(x)
        except Exception:
            pass

        route_rules = [
            {"action": "sniff"},
            {"ip_is_private": True, "outbound": "direct"},
            # 国内常见域名走直连，避免 TUN 全部进代理导致国内站超时
            {
                "domain_suffix": [
                    ".cn", ".中国", ".公司", ".网络",
                    "baidu.com", "qq.com", "weixin.qq.com", "wechat.com",
                    "taobao.com", "aliyun.com", "alipay.com", "tmall.com",
                    "163.com", "126.com", "yeah.net",
                    "bilibili.com", "hdslb.com",
                    "zhihu.com", "douyin.com", "bytedance.com",
                    "jd.com", "360.cn", "huawei.com", "mi.com", "xiaomi.com",
                    "microsoft.com", "office.com", "live.com", "windows.com",
                    "apple.com", "icloud.com",
                    "gtimg.com", "qpic.cn", "dhgate.com",
                ],
                "outbound": "direct",
            },
            {
                "domain_keyword": [
                    "baidu", "weixin", "wechat", "alipay", "taobao",
                    "bilibili", "douyin", "zhihu",
                ],
                "outbound": "direct",
            },
        ]
        # 节点域名单直连（不走 TUN 出站环）
        try:
            n = node or getattr(self, "current_node", None) or {}
            addr = (n.get("address") or "").strip()
            if addr and any(c.isalpha() for c in addr):
                route_rules.insert(1, {"domain": [addr], "outbound": "direct"})
        except Exception:
            pass

        cfg = {
            "log": {"level": "warn", "timestamp": True},
            "inbounds": [
                {
                    "type": "tun",
                    "tag": "tun-in",
                    "interface_name": ts.get("interface_name") or "Mobility0",
                    "address": [ts.get("ipv4_address") or "172.19.0.1/30"],
                    "mtu": int(ts.get("mtu") or 1400),
                    "auto_route": bool(ts.get("auto_route", True)),
                    "strict_route": bool(ts.get("strict_route", False)),
                    "stack": ts.get("stack") or "system",
                    "route_exclude_address": excludes,
                }
            ],
            "dns": {
                "servers": [
                    {"type": "udp", "tag": "dns-local", "server": "223.5.5.5"},
                ],
                "final": "dns-local",
                "strategy": "prefer_ipv4",
            },
            "outbounds": [
                {
                    "type": "socks",
                    "tag": "proxy",
                    "server": "127.0.0.1",
                    "server_port": int(socks_port),
                    "version": "5",
                },
                {"type": "direct", "tag": "direct"},
            ],
            "route": {
                "auto_detect_interface": True,
                "default_domain_resolver": "dns-local",
                "final": "proxy",
                "rules": route_rules,
            },
        }
        # 规则/PAC：保留国内直连；全局：去掉域名直连规则，全部进代理
        try:
            mode = getattr(self, "proxy_mode", "") or ""
            if "全局" in mode:
                cfg["route"]["rules"] = [r for r in route_rules if "domain_suffix" not in r and "domain_keyword" not in r]
            # 额外路由设置
            extra_d = []
            for line in (getattr(self, "routing_extra_direct", "") or "").splitlines():
                d = line.strip()
                if d:
                    extra_d.append(d.lstrip("*").lstrip("."))
            if extra_d:
                cfg["route"]["rules"].insert(1, {"domain_suffix": extra_d, "outbound": "direct"})
            extra_p = []
            for line in (getattr(self, "routing_extra_proxy", "") or "").splitlines():
                d = line.strip()
                if d:
                    extra_p.append(d.lstrip("*").lstrip("."))
            if extra_p:
                cfg["route"]["rules"].insert(1, {"domain_suffix": extra_p, "outbound": "proxy"})
        except Exception:
            pass
        path = self.core_dir / "singbox-tun.json"
        with open(path, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
        return path

    def stop_singbox(self):
        if getattr(self, "singbox_process", None):
            try:
                self.singbox_process.terminate()
                try:
                    self.singbox_process.wait(timeout=2)
                except Exception:
                    self.singbox_process.kill()
            except Exception:
                pass
            self.singbox_process = None

    def _restart_proxy_quick(self):
        # 运行中换节点：保持系统代理与端口，只热替换核心
        self._restarting = True
        self._hot_swap = True
        try:
            import time as _t
            self._restarting_ts = _t.time()
        except Exception:
            self._restarting_ts = 0
        try:
            self._halt_actions = False
        except Exception:
            pass
        if not getattr(self, "current_node", None):
            self._restarting = False
            self._hot_swap = False
            return
        try:
            self._kill_our_core_processes()
        except Exception:
            pass
        try:
            import time as _t
            _t.sleep(0.12)
        except Exception:
            pass
        # 先置为未运行，避免启动失败后仍显示「运行中」导致后续全挂
        try:
            self.is_running = False
        except Exception:
            pass
        try:
            self.start_proxy()
        except Exception as ex:
            try:
                self.log("操作：热切换失败：%s" % ex)
            except Exception:
                pass
        try:
            if not getattr(self, "is_running", False):
                self.log("操作：热切换未成功，本地代理端口可能无进程；请再点一次「启动」或换节点")
                try:
                    self.after(0, self._update_start_btn_state)
                except Exception:
                    pass
                try:
                    self.after(0, lambda: self.start_btn and self.start_btn.configure(state="normal"))
                except Exception:
                    pass
        except Exception:
            pass
        try:
            self._restarting = False
            self._restarting_ts = 0
            self._hot_swap = False
        except Exception:
            pass


    def _watch_core_alive(self):
        """启动后检查核心是否仍在运行；异常退出时提示（不自动反复弹窗）。"""
        if not getattr(self, "is_running", False):
            return
        try:
            if not getattr(self, "_node_traffic_tick_on", False):
                self._node_traffic_tick_on = True
                self.after(2000, self._tick_node_traffic)
        except Exception:
            pass
        dead = False
        try:
            xp = getattr(self, "xray_process", None)
            if xp is not None and xp.poll() is not None:
                dead = True
            sp = getattr(self, "singbox_process", None)
            if sp is not None and sp.poll() is not None and str(getattr(self, "proxy_core", "")).lower().startswith("sing"):
                dead = True
            mp = getattr(self, "mihomo_process", None)
            if mp is not None and mp.poll() is not None and str(getattr(self, "proxy_core", "")).lower().startswith("mihomo"):
                dead = True
        except Exception:
            dead = False
        if dead:
            self.log("警告：核心进程已退出，已临时关闭系统代理以保障国内网络可用")
            try:
                # 核心挂了若仍挂着系统代理，所有流量（含国内）都会失败
                self.set_system_proxy(False)
            except Exception:
                try:
                    self.restore_proxy_backup()
                except Exception:
                    pass
            try:
                self.is_running = False
            except Exception:
                pass
            try:
                err = self.read_xray_error() if hasattr(self, "read_xray_error") else ""
                if err:
                    for ln in err.strip().splitlines()[-6:]:
                        self.log("  " + ln[:200])
            except Exception:
                pass
            # 不自动 stop，避免与用户操作打架；标记状态
            try:
                socks, http_p = self.get_ports()
                import socket as _s
                ss = _s.socket(_s.AF_INET, _s.SOCK_STREAM)
                ss.settimeout(0.3)
                try:
                    port_ok = ss.connect_ex(("127.0.0.1", int(http_p))) == 0
                finally:
                    ss.close()
                if not port_ok:
                    self.log("警告：本地端口未监听，建议点 ■ 停止后换节点再启动")
            except Exception:
                pass
            return
        # 再观察一次
        try:
            self.after(4000, self._watch_core_alive)
        except Exception:
            pass


    def _node_latency_key(self, n):
        lat = n.get("latency") if isinstance(n, dict) else None
        try:
            v = int(lat)
        except Exception:
            v = 10**9
        if v < 0:
            v = 10**9
        return v

    def _sorted_nodes_by_latency(self) -> list:
        nodes = [n for n in (self.nodes or []) if isinstance(n, dict)]
        return sorted(nodes, key=self._node_latency_key)

    def _kill_cores_keep_proxy(self):
        """只停核心进程，不还原系统代理（用于无缝切节点）。"""
        for attr in ("xray_process", "singbox_process", "mihomo_process", "hysteria_process"):
            proc = getattr(self, attr, None)
            if not proc:
                continue
            try:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=1.5)
                    except Exception:
                        try:
                            proc.kill()
                        except Exception:
                            pass
            except Exception:
                pass
            try:
                setattr(self, attr, None)
            except Exception:
                pass

    def switch_to_node(self, node, *, reason: str = "", keep_proxy: bool = True, quiet: bool = False):
        """切换节点。quiet=True 时用于自动故障转移：少刷 UI、不立即连通探测。"""
        if not node or not isinstance(node, dict):
            return False
        if getattr(self, "_halt_actions", False):
            return False
        if getattr(self, "_switching_node", False):
            return False
        self._switching_node = True
        self._starting = False
        try:
            live = self.resolve_live_node(node) if hasattr(self, "resolve_live_node") else node
            if live:
                node = live
            self.current_node = node
            self._pending_node = node
            try:
                lat = node.get("latency")
                lat_s = f"{lat}ms" if isinstance(lat, int) and lat >= 0 else "未测速"
                self.after(0, lambda: self.current_label.configure(text=self._short_node_text(node, lat_s)))
            except Exception:
                pass
            try:
                g = (node.get("_group") or node.get("group") or "").strip()
                if g:
                    self._active_test_group = g
            except Exception:
                pass
            was_running = bool(getattr(self, "is_running", False))
            # TUN 下频繁换节点会导致路由未就绪而长时间断网：串行 + 冷却
            if was_running and bool(getattr(self, "tun_enabled", False)):
                import time as _tnow
                last = float(getattr(self, "_last_tun_switch_ts", 0) or 0)
                now = _tnow.time()
                if now - last < 2.5:
                    if not quiet:
                        self.log("TUN 切换过快，请稍候再换节点…")
                    return False
                self._last_tun_switch_ts = now
            if was_running and keep_proxy:
                if not quiet:
                    self.log("切换节点（%s）：%s" % (reason or "手动", node.get("name") or ""))
                else:
                    self.log("切换节点（%s）：%s" % (reason or "自动切换", node.get("name") or ""))
                self._kill_cores_keep_proxy()
                self.is_running = False
                try:
                    self.after(0, self._update_run_button_visual)
                except Exception:
                    pass
                # 自动切换时跳过探测，避免连环卡顿
                prev_skip = getattr(self, "_skip_post_probe", False)
                if quiet:
                    self._skip_post_probe = True
                try:
                    self.start_proxy()
                finally:
                    self._skip_post_probe = prev_skip
                # 轻量高亮 + 定位到新节点
                try:
                    self.after(0, lambda n=node: self._focus_node_ui(n))
                except Exception:
                    pass
                return bool(getattr(self, "is_running", False))
            elif was_running and not keep_proxy:
                try:
                    self.stop_proxy()
                except Exception:
                    pass
                self._halt_actions = False
                try:
                    self.start_proxy()
                except Exception:
                    pass
                return bool(getattr(self, "is_running", False))
            else:
                if not quiet:
                    self.log("已选择节点：%s（未启动）" % (node.get("name") or ""))
                try:
                    self.after(0, self._paint_node_selection_only)
                except Exception:
                    pass
                return True
        finally:
            self._switching_node = False

    def _paint_node_selection_only(self):
        try:
            self._paint_node_buttons()
        except Exception:
            pass

    def _auto_failover_next(self):
        """探测失败后切换到同组下一低延迟节点。"""
        if getattr(self, "_halt_actions", False):
            return
        if getattr(self, "_failover_running", False):
            return
        # 手动选择后仅 3 秒冷却，避免永久锁死自动切换
        try:
            import time as _t
            ts = float(getattr(self, "_manual_select_ts", 0) or 0)
            if getattr(self, "_manual_node_lock", False) and (_t.time() - ts) < 3.0:
                self.log("刚手动选节点，3 秒内跳过自动切换")
                return
        except Exception:
            pass
        if not getattr(self, "is_running", False):
            return
        self._failover_running = True
        try:
            tried = getattr(self, "_failover_tried", None)
            if not isinstance(tried, set):
                tried = set()
                self._failover_tried = tried
            cur = self.current_node
            try:
                if cur:
                    tried.add(node_key(cur))
            except Exception:
                pass
            prefer_g = ""
            if isinstance(cur, dict):
                prefer_g = (cur.get("_group") or cur.get("group") or "").strip()
            if not prefer_g:
                prefer_g = (
                    (getattr(self, "_active_test_group", None) or "").strip()
                    or (getattr(self, "_last_tested_group", None) or "").strip()
                )

            def _gnorm(g):
                g = (g or "").strip()
                try:
                    return normalize_group_name(g, local=g.startswith("本地")) or g
                except Exception:
                    return g

            prefer_n = _gnorm(prefer_g) if prefer_g else ""
            nxt = None
            for n in self._sorted_nodes_by_latency():
                if prefer_g or prefer_n:
                    g = (n.get("_group") or n.get("group") or "").strip()
                    gn = _gnorm(g)
                    if g != prefer_g and gn != prefer_g and g != prefer_n and gn != prefer_n:
                        continue
                try:
                    k = node_key(n)
                except Exception:
                    continue
                if k in tried:
                    continue
                if self._node_latency_key(n) >= 10**9:
                    continue
                nxt = n
                break
            if not nxt:
                self.log("警告：本组已无更多可自动切换的节点")
                self._failover_running = False
                return
            try:
                tried.add(node_key(nxt))
            except Exception:
                pass
            if len(tried) > 8:
                self.log("警告：自动切换次数已达上限")
                self._failover_running = False
                return
            self.log(
                "尝试自动切换节点 → %s（%sms）"
                % (nxt.get("name") or "", self._node_latency_key(nxt))
            )

            def _do():
                try:
                    # 保留用户手动锁定状态；自动切换不应解除手动选择
                    ok = self.switch_to_node(nxt, reason="自动切换", keep_proxy=True, quiet=True)
                    if ok and not getattr(self, "_halt_actions", False):
                        try:
                            self.after(0, lambda n=nxt: self._focus_node_ui(n))
                        except Exception:
                            pass
                        try:
                            self._skip_post_probe = False
                            self._probe_after_id = self.after(2000, self._post_start_probe)
                        except Exception:
                            pass
                    elif not getattr(self, "_halt_actions", False):
                        try:
                            self.after(0, lambda: self.log("自动切换未成功，将尝试下一个"))
                            self._failover_after_id = self.after(800, self._auto_failover_next)
                        except Exception:
                            pass
                except Exception as e:
                    try:
                        self.after(0, lambda: self.log("自动切换失败：%s" % e))
                    except Exception:
                        pass
                finally:
                    self._failover_running = False

            Thread(target=_do, daemon=True).start()
            return
        except Exception as e:
            try:
                self.log("自动切换异常：%s" % e)
            except Exception:
                pass
            self._failover_running = False


    def _post_start_probe(self):
        """启动后经本地代理探测外网；失败仅提示，不停止代理。"""
        if getattr(self, "_halt_actions", False):
            return
        if getattr(self, "_skip_post_probe", False):
            return
        try:
            node = self.get_selected_node() or {}
            if (node.get("protocol") or "").lower() in ("vless", "vmess"):
                self.log(
                    "%s 参数：net=%s sec=%s tls=%s sni=%s host=%s path=%s fp=%s"
                    % (
                        (node.get("protocol") or "").upper(),
                        node.get("network"),
                        node.get("security"),
                        node.get("tls"),
                        node.get("sni"),
                        node.get("host"),
                        (node.get("path") or ""),
                        node.get("fp"),
                    )
                )
        except Exception:
            pass
        try:
            _, http_port = self.get_ports()
        except Exception:
            http_port = 10809

        def _work():
            try:
                import time as _time
                _time.sleep(2.2)
                # 先确认本地 HTTP 入站端口已监听
                try:
                    import socket as _s
                    ok_port = False
                    for _ in range(16):
                        # 核心若已退出则不必空等
                        try:
                            xp = getattr(self, "xray_process", None)
                            if xp is not None and xp.poll() is not None:
                                break
                        except Exception:
                            pass
                        ss = _s.socket(_s.AF_INET, _s.SOCK_STREAM)
                        ss.settimeout(0.4)
                        try:
                            if ss.connect_ex(("127.0.0.1", int(http_port))) == 0:
                                ok_port = True
                                break
                        finally:
                            ss.close()
                        _time.sleep(0.3)
                    if not ok_port:
                        self.after(0, lambda: self.log(
                            "警告：本地 HTTP 端口 %s 未监听（核心可能未就绪或已退出）" % http_port
                        ))
                        return
                except Exception:
                    pass
                import urllib.request
                proxy = "http://127.0.0.1:%s" % int(http_port)
                opener = urllib.request.build_opener(
                    urllib.request.ProxyHandler({"http": proxy, "https": proxy})
                )
                opener.addheaders = [("User-Agent", "Mozilla/5.0 MobilityProbe")]
                urls = (
                    "http://www.gstatic.com/generate_204",
                    "http://connectivitycheck.gstatic.com/generate_204",
                    "http://cp.cloudflare.com/",
                    "http://captive.apple.com/hotspot-detect.html",
                )
                last_err = None
                ok = False
                code = None
                for u in urls:
                    try:
                        with opener.open(u, timeout=10) as resp:
                            code = getattr(resp, "status", None) or resp.getcode()
                        # 2xx/3xx/404 可用；502/503 在部分节点/CDN 上仍可能上网，作软成功
                        if code is None or int(code) in (200, 204, 301, 302, 404, 502, 503) or int(code) < 500:
                            ok = True
                            break
                        last_err = RuntimeError("HTTP %s" % code)
                    except Exception as e:
                        last_err = e
                        continue
                if ok:
                    # 成功则清空本轮失败尝试记录
                    try:
                        self._failover_tried = set()
                    except Exception:
                        pass
                    self.after(0, lambda c=code: self.log("代理连通探测：OK (%s)" % c))
                else:
                    err = str(last_err)[:140] if last_err else "unknown"
                    if getattr(self, "tun_enabled", False):
                        pass
                    elif getattr(self, "_manual_node_lock", False):
                        self.after(0, lambda e=err: self.log(
                            "警告：连通探测未通过：%s（已手动选节点，不自动切换）" % e
                        ))
                    else:
                        self.after(0, lambda e=err: self.log(
                            "警告：连通探测未通过：%s（将自动切换下一低延迟节点）" % e
                        ))
                        try:
                            self._failover_after_id = self.after(800, self._auto_failover_next)
                        except Exception:
                            pass
                    try:
                        # 核心原始日志只追加到文件，不刷界面
                        ep = Path(getattr(self, "logs_dir", self.core_dir)) / "xray-error.log"
                        if not ep.exists():
                            ep = self.core_dir / "xray-error.log"
                        if ep.exists():
                            lines = ep.read_text(encoding="utf-8", errors="ignore").strip().splitlines()[-4:]
                            app_log = getattr(self, "app_log_file", None)
                            if app_log:
                                with open(app_log, "a", encoding="utf-8", errors="ignore") as f:
                                    for ln in lines:
                                        f.write("[核心] %s\n" % ln[:300])
                    except Exception:
                        pass
            except Exception as e:
                self.after(0, lambda: self.log("警告：连通探测异常：%s（代理仍保持运行）" % str(e)[:120]))

        Thread(target=_work, daemon=True).start()
    def _update_start_btn_state(self, running: bool = None):
        """未运行：与其它键同色柔和蓝；运行中：绿色。仅改颜色避免闪烁。"""
        if running is None:
            running = bool(getattr(self, "is_running", False))
        try:
            if not hasattr(self, "start_btn") or self.start_btn is None:
                return
            if running:
                self.start_btn.configure(fg_color="#3D9B6E", hover_color="#348562")
            else:
                self.start_btn.configure(fg_color="#5B8FB9", hover_color="#4A7FA8")
        except Exception:
            pass


    def _init_action_icons(self, size: int = 20):
        """生成柔和风格图标：整圆刻度在圆内。"""
        try:
            from PIL import Image, ImageDraw
            import math as _math
        except Exception:
            return

        def _gen(kind: str):
            s = 64
            img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
            d = ImageDraw.Draw(img)
            cx = cy = s // 2
            if kind == "test_all":
                # 配置项：列表菜单图标
                try:
                    d.rounded_rectangle([12, 12, 52, 52], radius=8, outline=(255, 255, 255, 255), width=3)
                except Exception:
                    d.rectangle([12, 12, 52, 52], outline=(255, 255, 255, 255), width=3)
                for yy in (22, 32, 42):
                    d.ellipse([18, yy - 3, 24, yy + 3], fill=(255, 255, 255, 255))
                    d.line([(28, yy), (46, yy)], fill=(255, 255, 255, 255), width=3)
            elif kind == "test_group":
                d.polygon(
                    [(38, 8), (18, 34), (30, 34), (24, 56), (48, 28), (34, 28)],
                    fill=(255, 255, 255, 255),
                )
            elif kind in ("start", "running"):
                d.polygon([(22, 14), (22, 50), (50, 32)], fill=(255, 255, 255, 255))
            elif kind == "stop":
                d.rounded_rectangle([18, 18, 46, 46], radius=4, fill=(255, 255, 255, 255))
            elif kind == "load":
                d.ellipse([12, 18, 36, 40], fill=(255, 255, 255, 255))
                d.ellipse([28, 14, 52, 38], fill=(255, 255, 255, 255))
                d.rectangle([18, 28, 46, 40], fill=(255, 255, 255, 255))
                d.polygon([(32, 34), (24, 44), (28, 44), (28, 54), (36, 54), (36, 44), (40, 44)], fill=(255, 255, 255, 255))
            elif kind == "sub_mgr":
                d.rounded_rectangle([18, 14, 50, 28], radius=3, outline=(255, 255, 255, 255), width=3)
                d.rounded_rectangle([14, 24, 46, 38], radius=3, outline=(255, 255, 255, 255), width=3)
                d.rounded_rectangle([10, 34, 42, 50], radius=3, fill=(255, 255, 255, 255))
            elif kind == "node_tools":
                for (x, y) in ((20, 20), (44, 20), (32, 44)):
                    d.ellipse([x - 7, y - 7, x + 7, y + 7], fill=(255, 255, 255, 255))
                d.line([(20, 20), (44, 20)], fill=(255, 255, 255, 255), width=3)
                d.line([(20, 20), (32, 44)], fill=(255, 255, 255, 255), width=3)
                d.line([(44, 20), (32, 44)], fill=(255, 255, 255, 255), width=3)
            elif kind == "import":
                d.polygon([(12, 22), (32, 8), (52, 22), (52, 28), (12, 28)], fill=(255, 255, 255, 255))
                d.rounded_rectangle([14, 28, 50, 52], radius=4, outline=(255, 255, 255, 255), width=4)
                d.line([(32, 30), (32, 44)], fill=(255, 255, 255, 255), width=3)
                d.polygon([(32, 48), (24, 40), (40, 40)], fill=(255, 255, 255, 255))
            return img

        def _to_ctk(im):
            try:
                return ctk.CTkImage(light_image=im, dark_image=im, size=(size, size))
            except Exception:
                return None

        self._ico_test_all = _to_ctk(_gen("test_all"))
        self._ico_test_group = _to_ctk(_gen("test_group"))
        self._ico_start = _to_ctk(_gen("start"))
        self._ico_stop = _to_ctk(_gen("stop"))
        self._ico_running = _to_ctk(_gen("running")) or self._ico_start
        self._ico_load = _to_ctk(_gen("load"))
        self._ico_sub_mgr = _to_ctk(_gen("sub_mgr"))
        self._ico_node_tools = _to_ctk(_gen("node_tools"))
        self._ico_import = _to_ctk(_gen("import"))
        self._action_icons_ready = True

    def _bind_hover_tip(self, widget, text: str, delay_ms: int = 1000):
        """鼠标悬停 delay_ms 后显示提示，移出即消失。"""
        if widget is None:
            return
        try:
            if getattr(widget, "_mob_tip_bound", None) == text:
                return
            widget._mob_tip_bound = text
        except Exception:
            pass
        state = {"after": None, "tip": None}

        def _hide():
            try:
                if state["after"] is not None:
                    widget.after_cancel(state["after"])
            except Exception:
                pass
            state["after"] = None
            try:
                if state["tip"] is not None:
                    state["tip"].destroy()
            except Exception:
                pass
            state["tip"] = None

        def _show():
            state["after"] = None
            try:
                if state["tip"] is not None:
                    return
                import tkinter as tk
                tip = tk.Toplevel(widget)
                tip.wm_overrideredirect(True)
                tip.attributes("-topmost", True)
                try:
                    tip.wm_attributes("-alpha", 0.92)
                except Exception:
                    pass
                lbl = tk.Label(
                    tip, text=text, justify="left",
                    background="#111827", foreground="#F9FAFB",
                    font=("Microsoft YaHei UI", 10),
                    padx=8, pady=4,
                )
                lbl.pack()
                x = widget.winfo_rootx() + 8
                y = widget.winfo_rooty() + widget.winfo_height() + 6
                tip.geometry("+%d+%d" % (x, y))
                state["tip"] = tip
            except Exception:
                state["tip"] = None

        def _enter(_e=None):
            _hide()
            try:
                state["after"] = widget.after(int(delay_ms), _show)
            except Exception:
                pass

        def _leave(_e=None):
            _hide()

        try:
            widget.bind("<Enter>", _enter, add="+")
            widget.bind("<Leave>", _leave, add="+")
            widget.bind("<ButtonPress>", lambda e: _hide(), add="+")
        except Exception:
            pass


    def _update_run_button_visual(self):
        """运行中：启动键常亮绿色+边框；停止：蓝色。无定时闪烁，几乎不占资源。"""
        try:
            running = bool(getattr(self, "is_running", False))
            sb = getattr(self, "start_btn", None)
            tb = getattr(self, "stop_btn", None)
            if sb is not None:
                if running:
                    sb.configure(
                        fg_color=("#22C55E", "#16A34A"),
                        hover_color=("#16A34A", "#15803D"),
                        border_width=3,
                        border_color=("#86EFAC", "#4ADE80"),
                    )
                else:
                    sb.configure(
                        fg_color=("#3B82F6", "#2563EB"),
                        hover_color=("#2563EB", "#1D4ED8"),
                        border_width=0,
                        border_color=("#3B82F6", "#2563EB"),
                    )
            if tb is not None:
                if running:
                    tb.configure(
                        fg_color=("#EF4444", "#DC2626"),
                        hover_color=("#DC2626", "#B91C1C"),
                        border_width=2,
                        border_color=("#FCA5A5", "#F87171"),
                    )
                else:
                    tb.configure(
                        fg_color=("#9CA3AF", "#6B7280"),
                        hover_color=("#6B7280", "#4B5563"),
                        border_width=0,
                    )
            try:
                self.title("Mobility  ● 运行中" if running else "Mobility")
            except Exception:
                pass
        except Exception:
            pass


    def _pulse_run_button(self):
        return


    
    def _free_local_ports(self, ports=None):
        """只结束本软件 Popen 持有的核心，绝不按端口/进程名全局 taskkill（避免误杀 v2rayN 的 xray）。"""
        try:
            self._kill_our_core_processes()
        except Exception:
            pass


    def start_proxy_thread(self, from_user: bool = False):
        # 测速后自动优选节点会误触发自动启动：仅拦截非用户发起的启动
        if (not from_user) and getattr(self, "_block_autostart_once", False):
            self._block_autostart_once = False
            return
        if from_user:
            try:
                self._block_autostart_once = False
            except Exception:
                pass
        if self.is_running:
            self.log("代理已在运行中，请先停止；或回车确认新节点以自动切换")
            return
        # 卡住标志：超过 2s 自动解除
        import time as _tnow
        now = _tnow.time()
        if getattr(self, "_starting", False):
            t0 = float(getattr(self, "_starting_ts", 0) or 0)
            if t0 and now - t0 < 2:
                self.log("正在启动，请稍候…")
                return
            self._starting = False
        if getattr(self, "_restarting", False):
            t0 = float(getattr(self, "_restarting_ts", 0) or 0)
            if t0 and now - t0 < 2 and getattr(self, "is_running", False):
                self.log("正在切换，请稍候…")
                return
            self._restarting = False
        self._halt_actions = False
        self._starting = True
        self._starting_ts = now
        try:
            self.log("正在启动代理…")
        except Exception:
            pass
        def _run():
            try:
                self.start_proxy()
            finally:
                self._starting = False
                self._starting_ts = 0
                try:
                    self.after(0, lambda: self.start_btn and self.start_btn.configure(state="normal") if self.start_btn else None)
                except Exception:
                    pass
        Thread(target=_run, daemon=True).start()


    def _mark_proxy_start_failed(self, reason: str = ""):
        try:
            self.is_running = False
        except Exception:
            pass
        try:
            self._hot_swap = False
            self._restarting = False
        except Exception:
            pass
        if reason:
            try:
                self.log("操作：启动失败 — %s" % reason)
            except Exception:
                pass
        try:
            self.after(0, lambda: self.start_btn and self.start_btn.configure(state="normal"))
        except Exception:
            pass
        try:
            self.after(0, self._update_start_btn_state)
        except Exception:
            pass
        try:
            self.after(0, self.refresh_version_label)
        except Exception:
            pass

    def start_proxy(self):
        self.after(0, lambda: self.start_btn and self.start_btn.configure(state="disabled") if self.start_btn else None)
        try:
            if hasattr(self, "tun_check") and self.tun_check is not None:
                self.tun_enabled = bool(self.tun_check.get())
            if getattr(self, "tun_enabled", False):
                self._manual_node_lock = True
        except Exception:
            pass
        hot = bool(getattr(self, "_hot_swap", False) or getattr(self, "_restarting", False))
        if hot:
            self.log("操作：热切换节点（保持系统代理）")
        else:
            self.log("---------- 开始启动 ----------")
        try:
            self._kill_our_core_processes()
        except Exception:
            pass
        if not hot:
            try:
                self._free_local_ports([10808, 10809, 20808, 20809])
                time.sleep(0.12)
            except Exception:
                pass
        else:
            try:
                # 热切换：稍等端口释放，避免上一个核心未退出导致新核心起不来、后续全挂
                time.sleep(0.15)
                socks_p, http_p = self.get_ports()
                if self._port_is_busy(socks_p) or self._port_is_busy(http_p):
                    self._kill_our_core_processes()
                    time.sleep(0.2)
            except Exception:
                pass
        prefer_sp, prefer_hp = 10808, 10809
        try:
            # 若本会话已因占用切到 20808/20809，换节点时保持，直到停止/退出
            if getattr(self, "_ports_temporarily_switched", False) and not getattr(self, "_user_ports_locked", False):
                # 本会话已锁定临时端口，换节点/重启核心不再探测 10808
                self._apply_listen_ports(20808, 20809)
                self._ports_temporarily_switched = True
            elif not getattr(self, "_user_ports_locked", False):
                self._apply_listen_ports(prefer_sp, prefer_hp)
                if self._port_is_busy(prefer_sp) or self._port_is_busy(prefer_hp):
                    try:
                        self._kill_our_core_processes(ports=[prefer_sp, prefer_hp])
                    except Exception:
                        pass
                    try:
                        import time as _t
                        _t.sleep(0.05)
                    except Exception:
                        pass
                    if self._port_is_busy(prefer_sp) or self._port_is_busy(prefer_hp):
                        self.log("警告：10808/10809 仍被占用，改用 20808/20809（本会话保持）")
                        alt_sp, alt_hp = 20808, 20809
                        if (not self._port_is_busy(alt_sp)) and (not self._port_is_busy(alt_hp)):
                            self._apply_listen_ports(alt_sp, alt_hp)
                            self._ports_temporarily_switched = True
                            self.log("已临时使用 SOCKS %s / HTTP %s" % (alt_sp, alt_hp))
                        else:
                            self.log("临时端口也被占用，请关闭其它代理软件后重试")
                else:
                    self._ports_temporarily_switched = False
        except Exception:
            pass

        node = self.get_selected_node()
        try:
            ch = dict(getattr(self, "chain_proxy", {}) or {})
            if ch.get("enabled") and ch.get("exit_key"):
                ek = ch.get("exit_key")
                for n in list(self.nodes or []):
                    try:
                        if node_key(n) == ek:
                            node = n
                            break
                    except Exception:
                        pass
        except Exception:
            pass
        if node and hasattr(self, "resolve_live_node"):
            node = self.resolve_live_node(node) or node
        if not node:
            text = self.entry.get().strip()
            if text and not text.startswith(("http://", "https://")):
                node = parse_link(text)
            if not node:
                self.log("错误：请先加载订阅并选择节点（点节点后按回车确认）")
                self.is_running = False
                self.after(0, lambda: self.start_btn and self.start_btn.configure(state="normal") if self.start_btn else None)
                return

        if not str(node.get("address") or "").strip() or not node.get("port"):
            self.log("错误：节点地址或端口无效（address=%r port=%r）" % (node.get("address"), node.get("port")))
            self.after(0, lambda: self.start_btn and self.start_btn.configure(state="normal") if self.start_btn else None)
            return

        # 代理只用当前确认节点，与橙色测速分组无关
        self.current_node = node
        g = (node.get("_group") or node.get("group") or "").strip()
        if g:
            self._active_test_group = g
        if g:
            self.log("节点所属分组：%s" % g)
        lat = node.get("latency")
        lat_s = f"{lat}ms" if isinstance(lat, int) and lat >= 0 else "未测速"
        self.log(f"使用节点：[{node['protocol']}] {node['name']} ({lat_s})")
        self.log(f"服务器：{node['address']}:{node['port']}")
        self.log(f"代理模式：{self.proxy_mode}")
        self.after(0, lambda: self.current_label.configure(
            text=self._short_node_text(node, lat_s)
        ))
        try:
            self.after(0, lambda: self.refresh_version_label())
        except Exception:
            pass

        core_name = self.resolve_core_for_node(node)
        self.proxy_core = core_name
        _p = (node.get("protocol") or "").lower()
        if _p == "ss":
            _p = "shadowsocks"
        mapped = (getattr(self, "core_map", {}) or {}).get(_p, "")
        self.log(f"节点协议 [{node.get('protocol')}] 映射={mapped or '自动'} → 实际核心 {core_name}")
        if (node.get("protocol") or "").lower() == "masque":
            self.log("提示：MASQUE 使用 Mihomo；规则模式=国内直连+境外代理")
            core_name = "Mihomo"
            self.proxy_core = core_name

        try:
            self.after(0, lambda: self.refresh_version_label(core_name))
        except Exception:
            pass

        socks_port, http_port = self.get_ports()
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

        # ========== Hysteria 原生核心（第四核心） ==========
        if core_name.lower().startswith("hysteria"):
            hy = find_hysteria()
            if not hy:
                self.log("未找到 hysteria.exe，回退 Mihomo（hy2）")
                core_name = "Mihomo"
                self.proxy_core = core_name
            else:
                try:
                    socks_port = int(getattr(self, "socks_port", None) or 10808)
                    http_port = int(getattr(self, "http_port", None) or (socks_port + 1))
                except Exception:
                    socks_port, http_port = 10808, 10809
                try:
                    cfg_path = self.create_hysteria_config(node, socks_port, http_port)
                    self.log("Hysteria 配置已生成")
                except Exception as e:
                    self.log("生成 Hysteria 配置失败：%s" % e)
                    self.is_running = False
                    self.after(0, lambda: self.start_btn and self.start_btn.configure(state="normal") if self.start_btn else None)
                    return
                flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
                try:
                    self.hysteria_process = subprocess.Popen(
                        [hy, "-c", str(cfg_path)],
                        cwd=str(Path(hy).parent),
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        creationflags=flags,
                    )
                    time.sleep(0.6)
                    if (self.hysteria_process.poll() if self.hysteria_process is not None else 0) is not None:
                        self.log("Hysteria 启动失败")
                        try:
                            self.diagnose_start_failure("Hysteria", "process exit")
                        except Exception:
                            pass
                        self.hysteria_process = None
                        self.after(0, lambda: self.start_btn and self.start_btn.configure(state="normal") if self.start_btn else None)
                        return
                    self.is_running = True
                    try:
                        self.after(0, self._update_run_button_visual)
                    except Exception:
                        pass
                    self._run_started_at = time.time()
                    try:
                        self._apply_sysproxy_after_start(http_port)
                    except Exception as e:
                        self.log("设置系统代理失败：%s" % e)
                    self.log("代理已启动（Hysteria）")
                    try:
                        self.notify("代理已启动", "Hysteria")
                    except Exception:
                        pass
                    try:
                        self.after(0, lambda: self.refresh_version_label("Hysteria"))
                    except Exception:
                        pass
                    self.after(0, lambda: self.start_btn and self.start_btn.configure(state="normal") if self.start_btn else None)
                    try:
                        self.after(0, self._update_start_btn_state)
                    except Exception:
                        pass
                    return
                except Exception as e:
                    self.log("启动 Hysteria 失败：%s" % e)
                    self.hysteria_process = None
                    self.is_running = False
                    self.after(0, lambda: self.start_btn and self.start_btn.configure(state="normal") if self.start_btn else None)
                    return

        # ========== sing-box 核心：独立完整配置 ==========
        if core_name.lower().startswith("sing"):
            sb = ensure_singbox(self.core_dir, log_fn=self.log)
            if not sb:
                self.log("错误：找不到 sing-box 核心")
                self.is_running = False
                self.after(0, lambda: self.start_btn and self.start_btn.configure(state="normal") if self.start_btn else None)
                return
            try:
                self.log("sing-box 版本：%s" % (get_core_binary_version(sb, "sing-box") or "未知"))
            except Exception:
                pass
            if getattr(self, "tun_enabled", False):
                try:
                    ensure_wintun(self.core_dir, log_fn=self.log)
                except Exception:
                    pass
            try:
                sb_cfg = self.create_singbox_full_config(
                    node, socks_port, http_port, bool(getattr(self, "tun_enabled", False))
                )
                self.log("sing-box 配置已生成")
            except Exception as e:
                self.log(f"生成 sing-box 配置失败：{e}")
                self.is_running = False
                self.after(0, lambda: self.start_btn and self.start_btn.configure(state="normal") if self.start_btn else None)
                return
            try:
                sb_log = self.core_dir / "singbox.log"
                sb_log_handle = open(sb_log, "w", encoding="utf-8", errors="ignore")
                self.singbox_process = subprocess.Popen(
                    [str(sb), "run", "-c", str(sb_cfg)],
                    cwd=str(self.core_dir),
                    creationflags=flags,
                    stdout=sb_log_handle,
                    stderr=subprocess.STDOUT,
                )
                time.sleep(1.8)
                if self.singbox_process is not None and (self.singbox_process.poll() if self.singbox_process is not None else 0) is not None:
                    self.log("sing-box 启动失败")
                    try:
                        txt = sb_log.read_text(encoding="utf-8", errors="ignore")
                        for ln in txt.strip().splitlines()[-12:]:
                            self.log("  " + ln[:220])
                    except Exception:
                        pass
                    self.singbox_process = None
                    self.is_running = False
                    self.after(0, lambda: self.start_btn and self.start_btn.configure(state="normal") if self.start_btn else None)
                    return
                # 系统代理指向 sing-box mixed/http 端口
                if self.apply_system_proxy_for_mode(http_port):
                    self.log(f"系统代理已设置 127.0.0.1:{http_port}")
                self.is_running = True
                try:
                    self.after(0, self._update_run_button_visual)
                except Exception:
                    pass
                try:
                    self.after(0, lambda: self._update_start_btn_state(True))
                except Exception:
                    pass
                self.after(0, lambda: self.status_label.configure(text="运行中", font=("Microsoft YaHei UI", 14, "bold"), text_color=("#16A34A", "#4ADE80")))
                tun_s = " + TUN" if getattr(self, "tun_enabled", False) else ""
                self.log(f"代理已启动（sing-box{tun_s}）")
                try:
                    self.notify("代理已启动", "sing-box")
                except Exception:
                    pass
                try:
                    self._tray_notify("Mobility", "代理已连接")
                except Exception:
                    pass
                try:
                    self._post_start_probe()
                except Exception:
                    pass
                self._run_started_at = time.time()
                self.set_tray_state("connected")
                self.save_settings()
            except Exception as e:
                self.log(f"启动 sing-box 失败：{e}")
                self.singbox_process = None
            self.after(0, lambda: self.start_btn and self.start_btn.configure(state="normal") if self.start_btn else None)
            return

        # ========== Mihomo 核心 ==========
        if core_name.lower().startswith("mihomo") or core_name.lower() == "clash":
            mh = ensure_mihomo(self.core_dir, log_fn=self.log)
            if not mh:
                self.log("错误：找不到 Mihomo 核心")
                self.is_running = False
                self.after(0, lambda: self.start_btn and self.start_btn.configure(state="normal") if self.start_btn else None)
                return
            if getattr(self, "tun_enabled", False):
                try:
                    ensure_wintun(self.core_dir, log_fn=self.log)
                except Exception:
                    pass
            try:
                mh_cfg = self.create_mihomo_config(
                    node, socks_port, http_port, bool(getattr(self, "tun_enabled", False))
                )
                self.log("Mihomo 配置已生成")
            except Exception as e:
                self.log("生成 Mihomo 配置失败：%s" % e)
                self.is_running = False
                self.after(0, lambda: self.start_btn and self.start_btn.configure(state="normal") if self.start_btn else None)
                return
            try:
                mh_log = self.core_dir / "mihomo.log"
                try:
                    mh_log_handle = open(mh_log, "w", encoding="utf-8", errors="ignore")
                except Exception:
                    mh_log_handle = subprocess.DEVNULL
                self.mihomo_process = subprocess.Popen(
                    [str(mh), "-d", str(self.core_dir), "-f", str(mh_cfg)],
                    cwd=str(self.core_dir),
                    creationflags=flags,
                    stdout=mh_log_handle,
                    stderr=subprocess.STDOUT,
                )
                time.sleep(0.8)
                if self.mihomo_process is not None and (self.mihomo_process.poll() if self.mihomo_process is not None else 0) is not None:
                    self.log("Mihomo 启动失败，请查看 core/mihomo.log")
                    try:
                        _mh_err = ""
                        try:
                            if mh_log.exists():
                                _mh_err = mh_log.read_text(encoding="utf-8", errors="ignore")[-500:]
                        except Exception:
                            pass
                        self.diagnose_start_failure("Mihomo", _mh_err or "mihomo exit")
                        self.notify("启动失败", "Mihomo")
                    except Exception:
                        pass
                    try:
                        if mh_log.exists():
                            txt = mh_log.read_text(encoding="utf-8", errors="ignore")
                            for ln in txt.strip().splitlines()[-15:]:
                                self.log("  " + ln[:220])
                    except Exception:
                        pass
                    self.mihomo_process = None
                    self.is_running = False
                    self.after(0, lambda: self.start_btn and self.start_btn.configure(state="normal") if self.start_btn else None)
                    return
                port_ok = False
                try:
                    port_ok = wait_local_port(int(http_port), timeout=12)
                except Exception:
                    port_ok = False
                if port_ok:
                    self.log("本地端口 %s 已监听" % http_port)
                else:
                    self.log("警告：本地端口 %s 未监听" % http_port)
                    try:
                        if self.mihomo_process is not None and (self.mihomo_process.poll() if self.mihomo_process is not None else 0) is not None:
                            self.log("Mihomo 进程已退出")
                        if mh_log.exists():
                            txt = mh_log.read_text(encoding="utf-8", errors="ignore")
                            for ln in txt.strip().splitlines()[-20:]:
                                self.log("  " + ln[:220])
                    except Exception:
                        pass
                if not getattr(self, "tun_enabled", False):
                    if self.apply_system_proxy_for_mode(http_port):
                        self.log("系统代理已设置 127.0.0.1:%s" % http_port)
                self.is_running = True
                try:
                    self.after(0, self._update_run_button_visual)
                except Exception:
                    pass
                try:
                    self.after(0, lambda: self._update_start_btn_state(True))
                except Exception:
                    pass
                self.after(0, lambda: self.status_label.configure(
                    text="运行中", font=("Microsoft YaHei UI", 14, "bold"), text_color=("#16A34A", "#4ADE80")
                ))
                tun_s = " + TUN" if getattr(self, "tun_enabled", False) else ""
                self.log("代理已启动（Mihomo%s）" % tun_s)
                try:
                    self.notify("代理已启动", "Mihomo")
                except Exception:
                    pass
                try:
                    self._tray_notify("Mobility", "代理已连接")
                except Exception:
                    pass
                try:
                    self._post_start_probe()
                except Exception:
                    pass
                self._run_started_at = time.time()
                self.set_tray_state("connected")
                self.save_settings()
            except Exception as e:
                self.log("启动 Mihomo 失败：%s" % e)
                self.mihomo_process = None
            self.after(0, lambda: self.start_btn and self.start_btn.configure(state="normal") if self.start_btn else None)
            return

        # ========== Xray 核心（默认） ==========
        xray_exe = self.core_dir / "xray.exe"
        if not xray_exe.exists():
            self.prepare_core()
            if not xray_exe.exists():
                self.log("错误：找不到核心文件")
                self.is_running = False
                self.after(0, lambda: self.start_btn and self.start_btn.configure(state="normal") if self.start_btn else None)
                return

        for f in ("error.log", "access.log"):
            p = self.core_dir / f
            if p.exists():
                try:
                    p.unlink()
                except Exception:
                    pass

        try:
            config_path = self.create_config(node)
            self.log("配置文件已生成")
            try:
                import json as _j
                _cfg = _j.loads((self.core_dir / "config.json").read_text(encoding="utf-8"))
                for ob in _cfg.get("outbounds") or []:
                    if ob.get("tag") == "proxy":
                        ss = ob.get("streamSettings") or {}
                        self.log(
                            "出站 stream: net=%s sec=%s ws=%s"
                            % (
                                ss.get("network"),
                                ss.get("security"),
                                _j.dumps(ss.get("wsSettings") or {}, ensure_ascii=False),
                            )
                        )
                        break
            except Exception as _e:
                self.log("出站调试信息读取失败：%s" % _e)

        except Exception as e:
            self.log(f"生成配置失败：{e}")
            self.after(0, lambda: self.start_btn and self.start_btn.configure(state="normal") if self.start_btn else None)
            return

        try:
            log_handle = open(self.log_file, "w", encoding="utf-8")
            if getattr(self, "tun_enabled", False):
                try:
                    ensure_wintun(self.core_dir, log_fn=self.log)
                except Exception:
                    pass
            self.xray_process = subprocess.Popen(
                [str(xray_exe), "run", "-c", str(config_path)],
                cwd=str(self.core_dir),
                creationflags=subprocess.CREATE_NO_WINDOW,
                stdout=log_handle,
                stderr=log_handle,
            )

            time.sleep(1.5)
            # TUN 启动后检查 error.log 是否有接口错误
            if getattr(self, "tun_enabled", False):
                try:
                    errp = self.core_dir / "error.log"
                    if errp.exists():
                        err_txt = errp.read_text(encoding="utf-8", errors="ignore")
                        low = err_txt.lower()
                        if "failed" in low or "error" in low or "wintun" in low:
                            # 只打最后几行，避免刷屏
                            lines = [ln for ln in err_txt.strip().splitlines() if ln.strip()][-8:]
                            if lines:
                                self.log("核心日志（TUN）：")
                                for ln in lines:
                                    self.log("  " + ln[:200])
                except Exception:
                    pass
            ret = (self.xray_process.poll() if self.xray_process is not None else 0)
            if ret is not None:
                self.log(f"代理启动失败，退出码：{ret}")
                err = self.read_xray_error()
                full = err or ""
                if not full:
                    try:
                        log_handle.close()
                        full = self.log_file.read_text(encoding="utf-8", errors="ignore").strip()
                    except Exception:
                        full = ""
                if full:
                    self.log("核心输出：")
                    for line in full.splitlines()[-12:]:
                        self.log("  " + line)
                if "wintun" in full.lower():
                    self.log("TUN 启动失败：缺少或无法加载 wintun.dll，已自动关闭 TUN")
                    self.tun_enabled = False
                    try:
                        self.after(0, lambda: self.tun_check.deselect())
                    except Exception:
                        pass
                    self.save_settings()
                    self.log("请关闭 TUN 后重新启动，或点击 TUN 时自动下载 wintun")
                try:
                    self.diagnose_start_failure("Xray", (full or "") or ("exit %s" % ret))
                    self.notify("启动失败", "Xray")
                except Exception:
                    pass
                self.xray_process = None
                self.is_running = False
                self.after(0, lambda: self.start_btn and self.start_btn.configure(state="normal") if self.start_btn else None)
                return

            socks_port, http_port = self.get_ports()
            proxy_ok = True
            if getattr(self, "tun_enabled", False):
                # 1) 先确认 Xray 本地端口就绪，避免 TUN 转发打到空端口
                if not wait_local_port(socks_port, timeout=8):
                    self.log(f"等待本地 SOCKS {socks_port} 超时，TUN 可能无法转发")
                else:
                    self.log(f"本地 SOCKS {socks_port} 已就绪")
                # TUN 不写系统代理
                try:
                    self.log("TUN 模式：不设置系统代理（流量走虚拟网卡）")
                except Exception:
                    pass
                sb = ensure_singbox(self.core_dir, log_fn=self.log)
                if not sb:
                    self.log("未找到 sing-box，无法启用 TUN")
                    try:
                        self.xray_process.terminate()
                    except Exception:
                        pass
                    self.xray_process = None
                    self.is_running = False
                    self.after(0, lambda: self.start_btn and self.start_btn.configure(state="normal"))
                    return
                try:
                    ensure_wintun(self.core_dir, log_fn=self.log)
                except Exception:
                    pass
                # 3) 生成 TUN 配置时排除节点地址，防止路由环路
                sb_cfg = self.create_singbox_tun_config(socks_port, http_port, node=self.current_node)
                flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
                sb_log = self.core_dir / "singbox.log"
                try:
                    sb_log_handle = open(sb_log, "w", encoding="utf-8", errors="ignore")
                except Exception:
                    sb_log_handle = subprocess.DEVNULL
                self.singbox_process = subprocess.Popen(
                    [str(sb), "run", "-c", str(sb_cfg)],
                    cwd=str(self.core_dir),
                    creationflags=flags,
                    stdout=sb_log_handle,
                    stderr=subprocess.STDOUT,
                )
                time.sleep(1.5)
                if self.singbox_process is not None and (self.singbox_process.poll() if self.singbox_process is not None else 0) is not None:
                    self.log("sing-box TUN 启动失败，请确认：①管理员运行 ②core\\wintun.dll 存在")
                    try:
                        if sb_log.exists():
                            txt = sb_log.read_text(encoding="utf-8", errors="ignore").strip()
                            if txt:
                                self.log("sing-box 输出：")
                                for ln in txt.splitlines()[-10:]:
                                    self.log("  " + ln[:220])
                    except Exception:
                        pass
                    try:
                        self.xray_process.terminate()
                    except Exception:
                        pass
                    self.xray_process = None
                    self.singbox_process = None
                    self.is_running = False
                    self.after(0, lambda: self.start_btn and self.start_btn.configure(state="normal"))
                    return
                core_name = getattr(self, "proxy_core", "Xray") or "Xray"
                self.log(f"sing-box TUN 已启动（代理核心：{core_name}，流量经本地 SOCKS）")
            else:
                proxy_ok = bool(self.apply_system_proxy_for_mode(http_port))
                if proxy_ok:
                    self.log(f"系统代理已设置为 127.0.0.1:{http_port}")

            if proxy_ok:
                self.is_running = True
                try:
                    self.after(0, self._update_run_button_visual)
                except Exception:
                    pass
                try:
                    self.after(0, lambda: self._update_start_btn_state(True))
                except Exception:
                    pass
                # 实时统计默认保持用户开关（不再因 TUN 强制关闭）
                self.after(0, lambda: self.status_label.configure(
                    text="运行中", font=("Microsoft YaHei UI", 14, "bold"), text_color=("#16A34A", "#4ADE80")
                ))
                self.log("代理已启动" + ("（sing-box TUN）" if getattr(self, "tun_enabled", False) else ""))
                try:
                    self.notify("代理已启动", "Xray")
                except Exception:
                    pass
                try:
                    self._tray_notify("Mobility", "代理已连接")
                except Exception:
                    pass
                try:
                    self.after(2500, self._watch_core_alive)
                except Exception:
                    pass
                try:
                    self._post_start_probe()
                except Exception:
                    pass
                try:
                    if not getattr(self, "tun_enabled", False):
                        self.after(800, self._probe_stats_api)
                except Exception:
                    pass
                if self.allow_lan and not getattr(self, "tun_enabled", False):
                    self.log(f"已允许局域网：其他设备可连 本机IP:{http_port} (HTTP) / {self.get_ports()[0]} (SOCKS)")
                self._run_started_at = time.time()
                self._bytes_up = self._bytes_down = 0
                self._last_up = self._last_down = 0
                self._last_stat_ts = 0.0
                self._speed_up = self._speed_down = 0.0
                mode = self.proxy_mode or ""
                if getattr(self, "tun_enabled", False):
                    self.set_tray_state("connected")
                elif "规则" in mode:
                    self.set_tray_state("pac")
                else:
                    self.set_tray_state("connected")
                self.save_settings()
            else:
                self.xray_process.terminate()
                self.xray_process = None
                self.log("设置系统代理失败，已停止 Xray")

        except Exception as e:
            self.log(f"启动失败：{e}")
            try:
                self.diagnose_start_failure(getattr(self, "proxy_core", "") or "core", str(e))
                self.notify("启动失败", str(e)[:80])
            except Exception:
                pass
            self.xray_process = None

        self.after(0, lambda: self.start_btn and self.start_btn.configure(state="normal") if self.start_btn else None)

    def stop_proxy(self, restore_sysproxy: bool = True):
        # 停止时中止测速/探测/自动切换等一切后台动作
        try:
            self._halt_actions = True
            self.is_testing = False
            self._failover_running = False
            self._switching_node = False
            self._starting = False
            self._starting_ts = 0
            self._restarting = False
            self._restarting_ts = 0
            if restore_sysproxy:
                try:
                    self._ports_temporarily_switched = False
                except Exception:
                    pass
                try:
                    self._free_local_ports([10808, 10809, 20808, 20809])
                except Exception:
                    pass
            # 仅「真正停止」时恢复默认端口；热切换节点不得清掉本会话临时端口
            try:
                if restore_sysproxy and getattr(self, "_ports_temporarily_switched", False):
                    self._ports_temporarily_switched = False
                    try:
                        self._apply_listen_ports(10808, 10809)
                    except Exception:
                        pass
            except Exception:
                pass
            self._failover_tried = set()
            # 取消已排队的 after 回调（探测/故障转移）
            self._manual_node_lock = True  # 停止后禁止自动切换直到用户再操作
            for attr in ("_failover_after_id", "_probe_after_id", "_watch_after_id", "_health_after_id", "_stats_after_id"):
                aid = getattr(self, attr, None)
                if aid is not None:
                    try:
                        self.after_cancel(aid)
                    except Exception:
                        pass
                    try:
                        setattr(self, attr, None)
                    except Exception:
                        pass
        except Exception:
            pass
        # 停止时务必还原系统代理，避免影响 v2rayN 等
        try:
            if restore_sysproxy:
                self.restore_network_environment(kill_cores=True)
            else:
                # 热切换：只杀核心、不还原系统代理，避免断网窗口
                try:
                    if getattr(self, "xray_process", None):
                        self.xray_process.kill()
                except Exception:
                    pass
                self.xray_process = None
                for stopper in (getattr(self, "stop_singbox", None), getattr(self, "stop_mihomo", None), getattr(self, "stop_hysteria", None)):
                    if stopper:
                        try:
                            stopper()
                        except Exception:
                            pass
        except Exception:
            if restore_sysproxy and getattr(self, "_proxy_owned", False):
                try:
                    self.set_system_proxy(False)
                except Exception:
                    pass
            elif restore_sysproxy:
                # 未接管系统代理（例如纯 TUN）时不改注册表
                try:
                    self._proxy_owned = False
                except Exception:
                    pass
        # 仅真正停止时恢复默认端口；热切换必须保持 20808/20809
        if restore_sysproxy:
            try:
                self._restore_default_ports_if_temp()
            except Exception:
                pass
        self.is_running = False
        try:
            self.after(0, self._update_run_button_visual)
        except Exception:
            pass
        try:
            self.after(0, lambda: self._update_start_btn_state(False))
        except Exception:
            pass
        # 保留用户 TUN 勾选（停止/换节点不自动关闭 TUN）
        self._run_started_at = None
        try:
            self.status_label.configure(text="未运行", font=("Microsoft YaHei UI", 14, "bold"), text_color=("#DC2626", "#F87171"))
        except Exception:
            pass
        try:
            self.set_tray_state("disconnected")
        except Exception:
            pass
        self._stats_api_probed = False
        if restore_sysproxy:
            try:
                self._free_core_ports()
            except Exception:
                pass
            try:
                import time as _t
                _t.sleep(0.1)
            except Exception:
                pass
            try:
                if not getattr(self, "_user_ports_locked", False):
                    flags = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
                    try:
                        self._kill_our_core_processes()
                    except Exception:
                        pass
                    import time as _t2
                    _t2.sleep(0.1)
                    self._restore_default_ports()
                    try:
                        self.save_settings()
                    except Exception:
                        pass
            except Exception:
                pass
        self.log("代理已停止，系统代理已还原" if restore_sysproxy else "代理核心已停止（保持系统代理，热切换中）")
        try:
            self.after(0, self._update_run_button_visual)
        except Exception:
            pass
        try:
            self._tray_notify("Mobility", "代理已断开")
        except Exception:
            pass
        # 恢复启动按钮
        try:
            self.after(0, lambda: self.start_btn.configure(state="normal"))
        except Exception:
            try:
                self.start_btn.configure(state="normal")
            except Exception:
                pass


    def cleanup_logs_on_exit(self):
        """退出时清理常规日志：仅保留含警告/错误的内容或文件。"""
        logs_dir = getattr(self, "logs_dir", None)
        if logs_dir is None:
            try:
                logs_dir = Path(getattr(self, "base_dir", Path("."))) / "logs"
            except Exception:
                return
        try:
            logs_dir = Path(logs_dir)
        except Exception:
            return
        if not logs_dir.is_dir():
            return

        # 判定严重行的关键词（中英）
        serious_kw = (
            "error", "err]", "[error", "warning", "warn]", "[warn",
            "failed", "failure", "exception", "traceback", "critical", "fatal",
            "错误", "失败", "异常", "警告", "严重", "崩溃", "拒绝", "无法",
        )

        def line_is_serious(line: str) -> bool:
            low = (line or "").lower()
            if not low.strip():
                return False
            for k in serious_kw:
                if k in low:
                    return True
            return False

        for fp in list(logs_dir.glob("*")):
            try:
                if not fp.is_file():
                    continue
                # 过大的二进制直接跳过
                if fp.suffix.lower() in (".dll", ".exe", ".dat"):
                    continue
                try:
                    text = fp.read_text(encoding="utf-8", errors="ignore")
                except Exception:
                    try:
                        fp.unlink()
                    except Exception:
                        pass
                    continue
                lines = text.splitlines()
                serious_lines = [ln for ln in lines if line_is_serious(ln)]
                if not serious_lines:
                    # 无警告/错误：删除整个文件
                    try:
                        fp.unlink()
                    except Exception:
                        pass
                    continue
                # 有严重内容：只保留这些行，并加上说明头
                try:
                    header = [
                        "# Mobility 退出时保留的警告/错误日志",
                        "# 常规信息日志已自动清理",
                        "",
                    ]
                    fp.write_text("\n".join(header + serious_lines) + "\n", encoding="utf-8")
                except Exception:
                    pass
            except Exception:
                continue

    def on_closing(self):
        """快速退出：先杀核心+还原代理，立即 destroy，再 os._exit 释放文件锁。"""
        try:
            self._halt_actions = True
            self.is_running = False
            self._force_quit = True
        except Exception:
            pass
        # 关闭到托盘（未强制退出时）
        try:
            force = bool(getattr(self, "_force_quit", False))
            # 注意：上方已置 True，托盘逻辑用参数区分
        except Exception:
            force = True
        # 重新读取：若用户点的是窗口关闭且开启了 close_to_tray，且不是托盘「退出」
        try:
            from_tray_quit = bool(getattr(self, "_quit_from_tray", False))
            if (not from_tray_quit) and getattr(self, "close_to_tray", False) and TRAY_AVAILABLE and getattr(self, "tray_icon", None) is not None:
                try:
                    st = str(self.state())
                except Exception:
                    st = ""
                if st not in ("iconic", "withdrawn"):
                    try:
                        self.save_settings()
                    except Exception:
                        pass
                    try:
                        self.withdraw()
                    except Exception:
                        try:
                            self.iconify()
                        except Exception:
                            pass
                    return
        except Exception:
            pass

        # --- 真正退出：同步最短路径 ---
        try:
            self._kill_our_core_processes()
        except Exception:
            pass
        try:
            for attr in ("xray_process", "singbox_process", "mihomo_process", "hysteria_process"):
                proc = getattr(self, attr, None)
                if proc is not None:
                    try:
                        if proc.poll() is None:
                            proc.kill()
                    except Exception:
                        pass
                    try:
                        setattr(self, attr, None)
                    except Exception:
                        pass
        except Exception:
            pass
        # 代理还原一次即可（避免多次 sleep）
        try:
            self.restore_proxy_backup()
        except Exception:
            try:
                self.set_system_proxy(False)
            except Exception:
                pass
        try:
            self._force_clear_our_proxy_if_stale()
        except Exception:
            try:
                self.force_clear_stale_proxy()
            except Exception:
                pass
        try:
            self._notify_proxy_change()
        except Exception:
            pass
        try:
            bp = self._proxy_backup_path()
            if bp is not None and bp.exists():
                bp.unlink()
            self._proxy_backup = None
        except Exception:
            pass
        try:
            self.save_settings()
        except Exception:
            pass
        try:
            import keyboard
            keyboard.unhook_all_hotkeys()
        except Exception:
            pass
        try:
            if getattr(self, "tray_icon", None) is not None:
                self.tray_icon.stop()
                self.tray_icon = None
        except Exception:
            pass
        # 关闭可能占用目录的日志句柄
        try:
            for attr in ("_log_fp", "app_log_fp", "_file_log_fp"):
                fp = getattr(self, attr, None)
                if fp is not None:
                    try:
                        fp.close()
                    except Exception:
                        pass
                    try:
                        setattr(self, attr, None)
                    except Exception:
                        pass
        except Exception:
            pass
        try:
            self.destroy()
        except Exception:
            pass
        # 强制结束进程，避免任务栏驻留 / 目录占用
        try:
            import os as _os
            _os._exit(0)
        except Exception:
            pass



def ensure_single_instance() -> bool:
    """Windows 下仅允许运行一个 Mobility 实例。"""
    try:
        kernel32 = ctypes.windll.kernel32
        # 全局互斥体
        handle = kernel32.CreateMutexW(None, False, "Global\\MobilityProxySingleInstance")
        last = kernel32.GetLastError()
        # ERROR_ALREADY_EXISTS = 183
        if last == 183:
            return False
        # 保持句柄，进程退出系统自动释放
        ensure_single_instance._handle = handle
        return True
    except Exception:
        return True


if __name__ == "__main__":
    import atexit

    def _atexit_restore():
        # 仅还原本进程若曾接管的系统代理；禁止全局 taskkill，避免误杀 v2rayN
        pass

    atexit.register(_atexit_restore)

    if not ensure_single_instance():
        try:
            import tkinter as tk
            from tkinter import messagebox
            root = tk.Tk()
            root.withdraw()
            messagebox.showwarning("Mobility", "程序已在运行，不能重复启动。")
            root.destroy()
        except Exception:
            pass
        raise SystemExit(0)
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass

    app = App()
    app.mainloop()
