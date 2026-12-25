"""VoxForge from the command line: ``python -m voxforge.cli <komut>`` (VF-032 A).

    python -m voxforge.cli projects
    python -m voxforge.cli plan --project gece-kapisi --language tr
    python -m voxforge.cli generate --project gece-kapisi --token … --execute --wait

Output is one JSON object. Exit codes: 0 done, 1 refused or failed (``error`` says why),
2 wrong usage, 3 finished but some lines failed, 130 stopped by the user (the queue is kept).
Commands that change something only show what they would do until ``--execute`` is given.
"""

from __future__ import annotations

import argparse
import inspect
import json
import sys
from pathlib import Path
from typing import Any

FAILED_LINES = 3


def build_parser() -> argparse.ArgumentParser:
    from voxforge.automation import MODES, WRITE, commands

    parser = argparse.ArgumentParser(prog="python -m voxforge.cli", description="VoxForge yerel komutları. Hiçbir komut model indirmez, ses veya model silmez.")
    parser.add_argument("--data", type=Path, help="Taşınabilir sürümün data klasörü; verilmezse bu depodaki veriler")
    sub = parser.add_subparsers(dest="command", required=True, metavar="komut")
    for name, method in commands("cli").items():
        text = inspect.getdoc(method) or ""
        item = sub.add_parser(name.replace("_", "-"), help=text.split("\n")[0], description=text)
        for key, parameter in list(inspect.signature(method).parameters.items())[1:]:
            flag, default = f"--{key.replace('_', '-')}", parameter.default
            if parameter.annotation == "bool":
                item.add_argument(flag, action="store_true", help="Önizleme yerine gerçekten uygula" if key == "execute" else None)
            elif str(parameter.annotation).startswith("list"):
                item.add_argument(flag, nargs="*", default=[])
            else:
                kind = int if parameter.annotation == "int" else str
                item.add_argument(flag, type=kind, required=default is inspect.Parameter.empty, default=None if default is inspect.Parameter.empty else default)
        if name in WRITE:
            item.add_argument("--request", default="", help="Aynı kimlikle yinelenen istek ikinci kez çalışmaz")
        if name in ("generate", "resume"):
            item.add_argument("--wait", action="store_true", help="Kuyruk bitene kadar bekle (bekleme olmadan komut yalnız kuyruğa alır)")
    access = sub.add_parser("access", help="Dış araçların (MCP) erişimini göster veya değiştir")
    access.add_argument("--mode", choices=tuple(MODES))
    access.add_argument("--projects", nargs="*", help="Erişime açılan proje kimlikleri")
    access.add_argument("--folders", nargs="*", help="Tablo okunabilecek klasörler")
    log = sub.add_parser("log", help="Son otomasyon işlemleri")
    log.add_argument("--limit", type=int, default=50)
    target = sub.add_parser("export-folder", help="Projenin dışa aktarma klasörünü seç")
    target.add_argument("--project", required=True)
    target.add_argument("--folder", required=True)
    return parser


def execute(automation: Any, arguments: dict[str, Any]) -> tuple[dict[str, Any], int]:
    command, wait, request = arguments.pop("command").replace("-", "_"), arguments.pop("wait", False), arguments.pop("request", "")
    if command == "access":
        changes = {key: value for key, value in arguments.items() if value is not None}
        return (automation.access.write(**changes) if changes else automation.access.read()), 0
    if command == "log":
        return {"log": automation.log(arguments["limit"])}, 0
    if command == "export_folder":
        return {"folder": automation.core.builds.set_target(arguments["project"], arguments["folder"])}, 0
    if command in ("generate", "resume") and arguments.get("execute") and not wait and not arguments.get("queue_only"):
        if command == "resume":
            raise ValueError("Devam etmek için --wait gerekir; kuyruk bu komutun içinde çalışır.")
        arguments["queue_only"] = True  # komut bitince süreç kapanır: işler masaüstü veya --wait için kuyrukta kalır
    result = automation.call(command, arguments, request=request)
    if not (wait and arguments.get("execute")):
        return result, 0
    slug = arguments["project"]
    try:
        automation.core.studio.wait(slug)
    except KeyboardInterrupt:
        automation.core.studio.pause(slug)
        automation.core.studio.wait(slug, 600)
        return {**result, "stopped": True, **automation.jobs(slug)}, 130
    state = automation.jobs(slug)
    return {**result, **state}, FAILED_LINES if state["failed"] else 0


def main(argv: list[str] | None = None) -> int:
    arguments = vars(build_parser().parse_args(argv))
    from voxforge.api.__main__ import open_data
    from voxforge.api.core import Core
    from voxforge.automation import Automation, user_errors
    from voxforge.offline import install_network_guard

    install_network_guard()
    data = arguments.pop("data")
    core = open_data(data) if data else Core()
    try:
        result, code = execute(Automation(core), arguments)
    except user_errors() as exc:
        text = f"Eksik veya bilinmeyen alan: {exc}" if isinstance(exc, KeyError) else str(exc)
        result, code = {"error": text}, 1
    finally:
        core.close()
    print(json.dumps(result, ensure_ascii=False, indent=1, default=str))
    return code


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
