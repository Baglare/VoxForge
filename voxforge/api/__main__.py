"""Start the desktop backend: ``python -m voxforge.api [--browser] [--parent]``.

``--parent`` (desktop shell): prints one JSON line with the port and stops when stdin closes,
so the engines never outlive the window. ``--browser``: opens the same screens in the default
browser with a one-time code.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import socket
import sys
import threading
from pathlib import Path

STATIC = Path(__file__).resolve().parents[2] / "desktop" / "dist"


def open_data(folder: Path):
    """Same folder names as the repository, so an existing VoxForge folder can be opened too."""
    from scripts import voice_profile_utils
    from voxforge.api.core import Core
    from voxforge.models import registry
    from voxforge.playground.service import PlaygroundService
    from voxforge.playground.workers import EngineManager

    folder = folder.resolve()
    outputs, projects = folder / "outputs", folder / "studio_projects"
    for path in (folder / "profiles", outputs / "playground", projects):
        path.mkdir(parents=True, exist_ok=True)
    os.environ["VOXFORGE_STUDIO_ROOT"] = str(projects)
    voice_profile_utils.PROFILES_DIR = folder / "profiles"
    registry._default = registry.ModelRegistry(state_path=outputs / "models" / "state.json")
    playground = PlaygroundService(outputs / "playground", EngineManager(outputs / "playground" / "logs", registry=registry._default))
    return Core(playground=playground, root=projects, trash=outputs / "voice_library_trash")


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m voxforge.api")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--parent", action="store_true")
    parser.add_argument("--browser", action="store_true")
    parser.add_argument("--static", type=Path, default=STATIC)
    parser.add_argument("--data", type=Path, help="Projeler, sesler ve çıktılar için ayrı klasör (taşınabilir sürüm ve deneme)")
    args = parser.parse_args()

    import uvicorn

    from voxforge.api.app import create_app
    from voxforge.api.core import Core
    from voxforge.offline import install_network_guard

    install_network_guard()
    token = os.environ.pop("VOXFORGE_API_TOKEN", "") or secrets.token_urlsafe(32)
    if len(token) < 32:
        raise SystemExit("VOXFORGE_API_TOKEN en az 32 karakter olmalı.")
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", args.port))
    listener.listen(128)  # port duyurulmadan önce bağlantı kabul etmeli
    port = listener.getsockname()[1]
    code = None if args.parent else secrets.token_urlsafe(24)
    core = open_data(args.data) if args.data else Core()
    server = uvicorn.Server(uvicorn.Config(
        create_app(core, token, port=port, static=args.static, login_code=code), log_level="warning", access_log=False, timeout_graceful_shutdown=5, server_header=False,
    ))

    if args.parent:
        def watch() -> None:
            sys.stdin.buffer.read()  # pencere kapanınca veya çökünce boru kapanır
            server.should_exit = True

        threading.Thread(target=watch, daemon=True).start()
        print(json.dumps({"port": port}), flush=True)
    else:
        address = f"http://127.0.0.1:{port}/#code={code}"
        print(f"VoxForge: {address}\nBu bağlantı bir kez kullanılır. Kapatmak için Ctrl+C.", flush=True)
        if args.browser:
            import webbrowser

            threading.Timer(0.8, webbrowser.open, [address]).start()
    try:
        server.run(sockets=[listener])
    finally:
        core.close()


if __name__ == "__main__":
    main()
