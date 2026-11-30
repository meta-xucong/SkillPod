"""Ordinary USB presence check, not hardware-backed attestation."""
from __future__ import annotations

import ctypes
import hashlib
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .core import PackError


def volume_serial(root: Path) -> int:
    if os.name != "nt" or not re.fullmatch(r"[A-Za-z]:\\", root.anchor):
        raise PackError("需要带盘符的 Windows USB 设备。")
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    serial = wintypes.DWORD()
    query = kernel.GetVolumeInformationW
    query.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD,
                      ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD),
                      ctypes.POINTER(wintypes.DWORD), wintypes.LPWSTR, wintypes.DWORD]
    query.restype = wintypes.BOOL
    if not query(root.anchor, None, 0, ctypes.byref(serial), None, None, None, 0):
        raise PackError("找不到 U 盘，请插回原盘重试。")
    return serial.value


@dataclass(frozen=True)
class Device:
    root: Path
    id: str
    serial: int

    def present(self) -> bool:
        return self.root.is_dir() and volume_serial(self.root) == self.serial


def inspect(root: Path) -> Device:
    serial = volume_serial(root)
    drive = root.anchor[0].upper()
    script = (
        "$ErrorActionPreference='Stop';"
        f"$d=@(Get-Partition -DriveLetter '{drive}' | Get-Disk);"
        "if($d.Count -ne 1 -or $d[0].BusType -ne 'USB'){exit 3};"
        "$s=([string]$d[0].SerialNumber).Trim();"
        "if(!$s -or $s -match '^0+$'){exit 4};"
        "[Console]::OutputEncoding=[Text.UTF8Encoding]::new();[Console]::Write($s)"
    )
    powershell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        out = subprocess.run([str(powershell), "-NoProfile", "-NonInteractive", "-Command", script],
                             capture_output=True, encoding="utf-8", errors="strict",
                             timeout=8, creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired, UnicodeError):
        raise PackError("无法读取 USB 设备信息，请检查连接后重试。") from None
    hardware = out.stdout.strip().upper()
    if out.returncode != 0 or not hardware or len(hardware) > 256:
        raise PackError("未识别到可签发的 USB 设备，或设备未提供序列号。")
    if volume_serial(root) != serial:
        raise PackError("检测期间 U 盘发生变化，请重试。")
    fingerprint = hashlib.sha256(f"usb-v1:{serial:08x}:{hardware}".encode()).hexdigest()
    return Device(root, fingerprint, serial)


def inspect_commercial(root: Path) -> Device:
    if root != Path(root.anchor):
        raise PackError("请指定购买授权的 U 盘卷根目录，例如 E:\\。")
    return inspect(root)
