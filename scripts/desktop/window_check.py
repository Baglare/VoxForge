"""Pencereyi kullanıcının masaüstüne dokunmadan açar ve sınar.

Program ayrı bir Windows masaüstünde (``CreateDesktop``) çalışır: odak çalmaz, ekranda görünmez, fare ve
klavyeyi kullanmaz. Sayfa Chromium'un hata ayıklama kapısından, yalnız bu bilgisayardan yönetilir.

  python scripts/desktop/window_check.py ADIMLAR.cjs --exe VoxForge.exe [--data KLASÖR] [--args ...]
"""

from __future__ import annotations

import argparse
import ctypes
import os
import socket
import subprocess
import sys
import time
import urllib.request
from ctypes import wintypes
from pathlib import Path

HERE = Path(__file__).resolve().parent
DESKTOP_NAME = "VoxForgeDeneme"


class Startup(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR), ("lpDesktop", wintypes.LPWSTR), ("lpTitle", wintypes.LPWSTR),
        *[(name, wintypes.DWORD) for name in ("dwX", "dwY", "dwXSize", "dwYSize", "dwXCountChars", "dwYCountChars", "dwFillAttribute", "dwFlags")],
        ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD), ("lpReserved2", ctypes.c_void_p),
        ("hStdInput", wintypes.HANDLE), ("hStdOutput", wintypes.HANDLE), ("hStdError", wintypes.HANDLE),
    ]


class Process(ctypes.Structure):
    _fields_ = [("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE), ("dwProcessId", wintypes.DWORD), ("dwThreadId", wintypes.DWORD)]


def start_hidden(command: list[str], env: dict[str, str]) -> tuple[Process, int]:
    user, kernel = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
    user.CreateDesktopW.restype = wintypes.HANDLE
    user.CreateDesktopW.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
    desk = user.CreateDesktopW(DESKTOP_NAME, None, None, 0, 0x10000000, None)
    if not desk:
        raise SystemExit(f"Ayrı masaüstü açılamadı ({ctypes.get_last_error()}); pencere kullanıcının ekranında açılmadı.")
    startup, process = Startup(), Process()
    startup.cb, startup.lpDesktop = ctypes.sizeof(startup), DESKTOP_NAME
    block = ctypes.create_unicode_buffer("".join(f"{key}={value}\0" for key, value in sorted(env.items(), key=lambda item: item[0].upper())) + "\0")
    line = ctypes.create_unicode_buffer(subprocess.list2cmdline(command))
    kernel.CreateProcessW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, wintypes.BOOL, wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p]
    if not kernel.CreateProcessW(None, line, None, None, False, 0x400, block, None, ctypes.byref(startup), ctypes.byref(process)):
        raise SystemExit(f"Program açılamadı ({ctypes.get_last_error()}).")
    return process, desk


def related(folder: str) -> list[str]:
    """Processes whose command line mentions the tested folder; must be empty after closing."""
    script = f"Get-CimInstance Win32_Process | Where-Object {{ $_.CommandLine -like '*{folder}*' -and $_.ProcessId -ne $PID -and $_.CommandLine -notlike '*window_check*' }} | ForEach-Object {{ \"$($_.ProcessId) $($_.Name)\" }}"
    found = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True, creationflags=0x08000000)
    return [line for line in found.stdout.splitlines() if line.strip()]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("steps", type=Path, help="Adımları dışa veren .cjs dosyası")
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--data", type=Path)
    parser.add_argument("--app", type=Path, help="Kaynaktan açarken desktop klasörü")
    parser.add_argument("--out", type=Path, default=Path.cwd(), help="Ekran görüntüleri")
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--args", nargs=argparse.REMAINDER, default=[], help="Pencereye verilecek ek Chromium seçenekleri (en sonda)")
    args = parser.parse_args()
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    env = {**os.environ, **({"VOXFORGE_DATA": str(args.data.resolve())} if args.data else {})}
    command = [str(args.exe.resolve()), f"--remote-debugging-port={port}", "--remote-allow-origins=*", "--force-device-scale-factor=1", "--mute-audio", *args.args]
    if args.app:
        command.append(str(args.app.resolve()))
    process, _desk = start_hidden(command, env)
    try:
        for _ in range(240):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=1).read()
                break
            except OSError:
                time.sleep(0.25)
        else:
            raise SystemExit("Pencere 60 saniyede açılmadı.")
        args.out.mkdir(parents=True, exist_ok=True)
        code = subprocess.run(["node", str(HERE / "window_driver.cjs"), str(port), str(args.steps.resolve()), str(args.out.resolve())], timeout=args.timeout).returncode
    finally:
        kernel = ctypes.WinDLL("kernel32")
        if kernel.WaitForSingleObject(wintypes.HANDLE(process.hProcess), 30_000):
            print("UYARI: program 30 saniyede kapanmadı; yalnız bu süreç sonlandırıldı.")
            kernel.TerminateProcess(wintypes.HANDLE(process.hProcess), 1)
            code = 1
        time.sleep(1.5)
        left = related(str(args.exe.resolve().parent)) + (related(str(args.data.resolve())) if args.data else [])
        print("Kapanınca kalan süreç:", left or "yok")
    return code or (1 if left else 0)


if __name__ == "__main__":
    sys.exit(main())
