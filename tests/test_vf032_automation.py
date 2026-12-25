"""VF-032 A: the automation contract, the command line and the MCP adapter (test voice only)."""

from __future__ import annotations

import inspect
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from voxforge import cli, mcp_server
from voxforge.api.core import Core
from voxforge.automation import READ, USER_ONLY, WRITE, Automation, AutomationError
from voxforge.playground.service import PlaygroundService
from voxforge.playground.workers import EngineManager

FIXTURE = Path(__file__).resolve().parents[1] / "examples" / "localization" / "ornek_diyalog.csv"


class RecordingServer:
    """Stands in for FastMCP: keeps what would have been registered."""

    def __init__(self) -> None:
        self.tools: dict[str, object] = {}

    def add_tool(self, function, name=None, description=None) -> None:
        self.tools[name] = function


class AutomationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(cls._tmp.cleanup)
        cls.root = Path(cls._tmp.name)
        cls.core = Core(playground=PlaygroundService(cls.root / "playground", EngineManager(cls.root / "logs")), root=cls.root / "projects")
        cls.addClassCleanup(cls.core.close)
        cls.tables = cls.root / "tablolar"
        cls.tables.mkdir()
        cls.table = cls.tables / "satirlar.csv"
        cls.table.write_text("line_id,character_id,language,source_text\n" + "".join(f"a{i},pilot,tr,Deneme satırı {i}.\n" for i in range(3)), encoding="utf-8")

    def test_token_covers_the_exact_audio_and_kind(self) -> None:
        user = Automation(self.core)
        slug = user.call("create_project", {"name": "Sürüm", "engine": "mock", "execute": True})["project"]
        dry = user.call("import_table", {"project": slug, "file": str(self.table)})
        user.call("import_table", {"project": slug, "file": str(self.table), "token": dry["token"], "execute": True})
        self.core.game.generate(slug)
        self.core.studio.wait(slug, 60)
        token = user.call("build_plan", {"project": slug, "kind": "trial"})["token"]
        with self.assertRaisesRegex(AutomationError, "sonra değişti"):
            user.call("build", {"project": slug, "kind": "final", "token": token, "execute": True})
        self.core.studio.set_spoken(slug, self.core.game.lines(slug)[0]["segment_id"], "Bambaşka bir cümle.")
        self.core.game.generate(slug)
        self.core.studio.wait(slug, 60)
        with self.assertRaisesRegex(AutomationError, "sonra değişti"):
            user.call("build", {"project": slug, "kind": "trial", "token": token, "execute": True})
        self.assertEqual(self.core.builds.list(slug), [])

    def test_translation_table_becomes_voice_lines(self) -> None:
        user, table = Automation(self.core), Path(__file__).resolve().parents[1] / "examples" / "localization" / "ornek_diyalog.csv"
        slug = user.call("create_project", {"name": "İki dil", "engine": "mock", "execute": True})["project"]
        given = {"project": slug, "file": str(table), "source_language": "tr"}
        user.call("import_table", {**given, "token": user.call("check_table", given)["token"], "execute": True})
        dry = user.call("voice_lines", {"project": slug})
        self.assertEqual((dry["dry_run"], dry["counts"]["new"], user.lines(slug)["total"]), (True, 16, 0))
        with self.assertRaisesRegex(AutomationError, "belirteci"):
            user.call("voice_lines", {"project": slug, "token": "x", "execute": True})
        user.call("voice_lines", {"project": slug, "token": dry["token"], "execute": True})
        self.assertEqual((user.lines(slug)["total"], user.call("plan", {"project": slug})["lines"]), (16, 16))

    def test_dry_run_token_and_repeat_protection(self) -> None:
        user = Automation(self.core)
        self.assertTrue(user.call("create_project", {"name": "Komut", "engine": "mock"})["dry_run"])
        self.assertEqual(user.projects()["projects"], [])
        made = user.call("create_project", {"name": "Komut", "engine": "mock", "execute": True}, request="istek-0001")
        again = user.call("create_project", {"name": "Komut", "engine": "mock", "execute": True}, request="istek-0001")
        self.assertEqual((again["project"], again["repeated"], len(user.projects()["projects"])), (made["project"], True, 1))
        with self.assertRaisesRegex(AutomationError, "başka bir işlem"):
            user.call("create_project", {"name": "Başka", "engine": "mock", "execute": True}, request="istek-0001")
        slug = made["project"]
        dry = user.call("import_table", {"project": slug, "file": str(self.table)})
        self.assertEqual((dry["dry_run"], user.lines(slug)["total"]), (True, 0))
        with self.assertRaisesRegex(AutomationError, "belirteci"):
            user.call("import_table", {"project": slug, "file": str(self.table), "execute": True})
        user.call("import_table", {"project": slug, "file": str(self.table), "token": dry["token"], "execute": True})
        plan = user.call("generate", {"project": slug})
        self.assertEqual((plan["lines"], plan["problems"]), (3, []))
        user.call("generate", {"project": slug, "token": plan["token"], "execute": True})
        self.core.studio.wait(slug, 60)
        with self.assertRaisesRegex(AutomationError, "sonra değişti"):  # eski plan yeniden çalışmaz
            user.call("generate", {"project": slug, "token": plan["token"], "execute": True})
        self.assertEqual(user.jobs(slug)["counts"]["done"], 3)
        self.assertEqual(user.quality(slug)["counts"]["mock"], 3)
        line = user.lines(slug)["lines"][0]
        self.assertEqual(user.call("takes", {"project": slug, "line": line["segment_id"]})["selected"], 0)
        with self.assertRaisesRegex(Exception, "deneme sesi"):
            built = user.call("build_plan", {"project": slug})
            user.call("build", {"project": slug, "token": built["token"], "execute": True})
        text = (self.core.studio.root / ".automation" / "log.jsonl").read_text(encoding="utf-8")
        self.assertNotIn("Deneme satırı", text)
        self.assertNotIn(str(self.tables), text)

    def test_outside_agent_is_off_until_the_user_opens_it(self) -> None:
        user, agent = Automation(self.core), Automation(self.core, source="mcp")
        hidden = self.core.game.create("Gizli", engine_id="mock")
        opened = self.core.game.create("Açık", engine_id="mock")
        user.access.write(mode="off", projects=[], folders=[])
        with self.assertRaisesRegex(AutomationError, "ayarlarında kapalı"):
            agent.call("projects")
        user.access.write(mode="read", projects=[opened], folders=[str(self.tables)])
        self.assertEqual([item["project"] for item in agent.call("projects")["projects"]], [opened])
        with self.assertRaisesRegex(AutomationError, "dış erişime açılmamış"):
            agent.call("project", {"project": hidden})
        self.assertEqual(agent.call("check_table", {"project": opened, "file": str(self.table)})["counts"]["new"], 3)
        with self.assertRaisesRegex(AutomationError, "izin verdiği klasörlerin dışında"):
            agent.call("check_table", {"project": opened, "file": str(self.tables / ".." / "tablolar" / ".." / "baska.csv")})
        with self.assertRaisesRegex(AutomationError, "CSV veya JSON"):
            agent.call("check_table", {"project": opened, "file": str(self.root / "projects" / "studio.db")})
        for name in ("pause", "generate", "create_project"):
            with self.assertRaisesRegex(AutomationError, "ayarlarında kapalı"):
                agent.call(name, {"project": opened} if name != "create_project" else {"name": "x", "engine": "mock"})
        user.access.write(mode="write")
        with self.assertRaisesRegex(AutomationError, "Bilinmeyen komut"):
            agent.call("publish", {"project": opened, "number": 1, "execute": True})

    def test_mcp_tools_match_the_contract(self) -> None:
        server, agent = RecordingServer(), Automation(self.core, source="mcp")
        names = mcp_server.register(server, agent)
        self.assertEqual(sorted(names), sorted((*READ, *WRITE)))
        self.assertFalse({f"voxforge_{name}" for name in USER_ONLY} & set(server.tools))
        generate = inspect.signature(server.tools["voxforge_generate"])
        self.assertEqual((generate.parameters["execute"].default, generate.parameters["project"].annotation, "request" in generate.parameters), (False, str, True))
        self.assertNotIn("request", inspect.signature(server.tools["voxforge_projects"]).parameters)
        slug = self.core.game.create("Araç", engine_id="mock")
        agent.access.write(mode="read", projects=[slug], folders=[])
        self.assertEqual(server.tools["voxforge_project"](project=slug)["engine"], "mock")
        with mock.patch("importlib.util.find_spec", return_value=None), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(mcp_server.main(["--check"]), mcp_server.WAITING)
        self.assertEqual(json.loads(out.getvalue())["status"], "WAITING_RUNTIME")

    def test_command_line_runs_a_whole_batch(self) -> None:
        data = self.root / "data"

        def run(*argv: str) -> tuple[int, dict]:
            with redirect_stdout(io.StringIO()) as out, mock.patch("voxforge.offline.install_network_guard"):
                code = cli.main(["--data", str(data), *argv])
            return code, json.loads(out.getvalue())

        code, made = run("create-project", "--name", "Uçtan uca", "--engine", "mock", "--language", "en", "--execute")
        self.assertEqual(code, 0, made)
        slug = made["project"]
        code, plan = run("check-table", "--project", slug, "--file", str(FIXTURE), "--source-language", "en")
        self.assertEqual((code, plan["kind"], plan["counts"]["new"]), (0, "localization", 8))
        code, plan = run("check-table", "--project", slug, "--file", str(self.table))
        self.assertEqual(run("import-table", "--project", slug, "--file", str(self.table), "--token", plan["token"], "--execute")[0], 0)
        _, plan = run("generate", "--project", slug)
        code, done = run("generate", "--project", slug, "--token", plan["token"], "--execute", "--wait")
        self.assertEqual((code, done["counts"]["done"], done["failed"]), (0, 3, []))
        self.assertEqual(run("generate", "--project", slug, "--token", "yok", "--execute")[0], 1)
        with self.assertRaises(SystemExit) as wrong, mock.patch("sys.stderr", io.StringIO()):
            cli.main(["olmayan-komut"])
        self.assertEqual(wrong.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
