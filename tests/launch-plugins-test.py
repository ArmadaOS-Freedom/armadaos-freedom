#!/usr/bin/python3
"""Exercise the launch-plugin contract and the real exec chain as a normal user."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "system_files/usr/lib/armada"
LAUNCHER = ROOT / "system_files/usr/libexec/armada/armada-game-launch"
sys.path.insert(0, str(LIB))
import armada_launch_plugins as plugins


class LaunchPluginsTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.home = Path(work.name)
        self.decky = self.home / "homebrew"
        self.loader = self.decky / "settings/loader.json"
        self.loader.parent.mkdir(parents=True)
        self.write_json(self.loader, {})

    def write_json(self, path, data):
        path.write_text(json.dumps(data), encoding="utf-8")

    def plugin(self, folder, name, wrapper=None):
        manifest = self.decky / "plugins" / folder / "plugin.json"
        manifest.parent.mkdir(parents=True)
        data = {"name": name}
        if wrapper:
            data["armada"] = {"launch": {"wrapper": wrapper}}
        self.write_json(manifest, data)
        return manifest

    def executable(self, path, source, mode=0o755):
        path.write_text("#!/usr/bin/python3\n" + textwrap.dedent(source), encoding="utf-8")
        path.chmod(mode)

    def wrapper(self, path, label, mode=0o755):
        self.executable(path, f"""\
            import os
            import sys
            with open(os.environ['TRACE'], 'a') as trace:
                print({label!r}, os.getpid(), file=trace)
            os.environ['USER_CHOICE'] = 'wrapper default'
            os.execv(sys.argv[1], sys.argv[1:])
            """, mode)

    def test_metadata_contract(self):
        self.plugin("b-lsfg", "LSFG", "~/.lsfg")
        relative = self.plugin("a-relative", None, "bin/wrap")
        self.plugin("c-plain", "No declaration")
        self.plugin("d-invalid", "Invalid wrapper", ["wrap"])
        self.plugin("e-oversize", "Oversize", "~/oversize").write_bytes(
            b" " * plugins.MAX_METADATA_BYTES + b"{}")
        self.plugin("f-invalid-json", "Broken", "~/broken").write_text("{")
        self.write_json(self.loader, {"disabled_plugins": ["LSFG"]})

        self.assertEqual(plugins.declared(self.home), [
            {"name": "a-relative", "wrapper": "bin/wrap",
             "path": str(relative.parent / "bin/wrap"), "disabled": False},
            {"name": "LSFG", "wrapper": "~/.lsfg", "path": str(self.home / ".lsfg"),
             "disabled": True},
        ])
        self.assertEqual(plugins.launch_option_tokens({
            "wrapper": "~/.lsfg", "path": "/var/home/armada/.lsfg",
        }), ["/home/armada/.lsfg", "/home/armada/lsfg", "/var/home/armada/.lsfg",
             "/var/home/armada/lsfg", "~/.lsfg", "~/lsfg"])
        marker = ROOT / "system_files/usr/share/armada/plugin-features"
        self.assertIn("launch.wrapper", marker.read_text(encoding="utf-8").splitlines())

    def test_dispatch_never_discovers_as_root(self):
        with patch.object(os, "getuid", return_value=0), \
                patch.object(plugins, "_declared") as discover:
            plugins.exec_wrappers(str(LAUNCHER), ["/game"])
        discover.assert_not_called()

    @unittest.skipIf(os.getuid() == 0, "exec chain must be tested as an unprivileged user")
    def test_exec_pipeline(self):
        # Load the real launcher in each pass. Redirect only system paths to
        # fixtures; run discovery, chaining, settings and game exec unchanged.
        bootstrap = self.home / "launch"
        self.executable(bootstrap, f"""\
            import runpy
            import sys
            from pathlib import Path
            sys.path.insert(0, {str(LIB)!r})
            launch = runpy.run_path({str(LAUNCHER)!r})['main']
            config = launch.__globals__
            home = Path.home()
            config.update(BASE_FEX_CONFIG=home / 'base.json',
                          FEX_PROFILES_CONFIG=home / 'profiles.json',
                          PROTON_INJECT_SRC=home / 'no-protocol-libs')
            tweaks = config['armada_game_tweaks']
            tweaks.DEFAULTS_CONFIG = home / 'tweaks.json'
            tweaks.OVERRIDES_CONFIG = home / 'no-tweaks-override'
            config['armada_perf'].SESSION_SOCKET = str(home / 'no-session-socket')
            launch()
            """)
        self.write_json(self.home / "base.json", {"Config": {"Fixture": "base"}})
        self.write_json(self.home / "profiles.json", {"profiles": {
            "default": {"config": {"Fixture": "default"}},
            "fixture": {"config": {"Fixture": "per game"}},
        }})
        self.write_json(self.home / "tweaks.json", {"games": {"42": {
            "fexProfile": "fixture", "env": {"USER_CHOICE": "per game"},
        }}})
        game = self.home / "game"
        self.executable(game, """\
            import json
            import os
            import sys
            with open(os.environ['FEX_APP_CONFIG']) as config:
                fex = json.load(config)['Config']['Fixture']
            print(json.dumps([os.getpid(), os.geteuid(), sys.argv[1:], fex,
                              os.environ['USER_CHOICE'], os.environ['KEEP_ME'],
                              os.environ.get('ARMADA_LAUNCH_WRAPPED')]))
            """)
        trace = self.home / "trace"
        args = ["argument with spaces", "", "'quotes' * $HOME", "--", "line\nbreak"]
        env = {"HOME": str(self.home), "PATH": os.defpath, "TRACE": str(trace),
               "STEAM_COMPAT_APP_ID": "42", "KEEP_ME": "initial env",
               "PYTHONDONTWRITEBYTECODE": "1"}

        def run(expected):
            trace.unlink(missing_ok=True)
            with subprocess.Popen([str(bootstrap), str(game), *args], env=env,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as proc:
                try:
                    out, err = proc.communicate(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.communicate()
                    raise
            self.assertEqual(proc.returncode, 0, err)
            self.assertEqual(json.loads(out), [proc.pid, os.geteuid(), args, "per game",
                                              "per game", "initial env", None])
            calls = trace.read_text().splitlines() if trace.exists() else []
            self.assertEqual(calls, [f"{label} {proc.pid}" for label in expected])

        lsfg = self.plugin("b-lsfg", "LSFG", "~/.lsfg")
        first = self.plugin("a-first", "First", "first")
        self.wrapper(first.parent / "first", "first")
        plain = self.plugin("c-plain", "No declaration")
        self.wrapper(plain.parent / "wrapper", "must not run")
        unused = self.plugin("d-noexec", "Not executable", "wrap")
        self.wrapper(unused.parent / "wrap", "must not run", 0o644)

        with self.subTest("cold LSFG: declared but not executable yet"):
            run(["first"])
        self.wrapper(self.home / ".lsfg", "lsfg")
        with self.subTest("enabled LSFG: ordered exec, no recursion"):
            run(["first", "lsfg"])
        self.write_json(self.loader, {"disabled_plugins": ["LSFG"]})
        with self.subTest("disabled LSFG: leave the rest of the chain intact"):
            run(["first"])
        self.loader.write_text("{")
        with self.subTest("unreadable settings: skip dispatch, keep normal game launch"):
            run([])
        self.write_json(self.loader, {})
        shutil.rmtree(lsfg.parent)
        with self.subTest("absent LSFG: stray wrapper without a manifest never runs"):
            run(["first"])


if __name__ == "__main__":
    unittest.main()
