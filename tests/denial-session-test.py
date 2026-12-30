#!/usr/bin/python3
import json
import os
from pathlib import Path
import runpy
import signal
import socket
import subprocess
import tempfile
import time
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SESSION = ROOT / "devices/lenovo-tb324zc/denial/usr/libexec/armada/armada-denial-session"


class DenialSessionTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.work = Path(scratch.name)
        board = self.work / "dt/soc@0/display-subsystem@9800000/dsi@9ac0000/panel@0"
        board.mkdir(parents=True)
        self.compatible = self.work / "dt/compatible"
        self.compatible.write_bytes(b"lenovo,wuji\0qcom,kaanapali\0")
        self.panel = board / "compatible"
        self.panel.write_bytes(b"lenovo,wuji-rm693a0-dvt2\0")
        login = self.script(
            "loginctl",
            'case "$*" in\n'
            '    *--property=Service*) printf "%s\\n" "$LOGIN_SERVICE" ;;\n'
            '    "show-seat seat0 -p ActiveSession --value") echo 141 ;;\n'
            '    "show-session self "*) printf "Id=%s\\nUser=%s\\nActive=%s\\nRemote=%s\\nSeat=%s\\nDesktop=%s\\nLockedHint=%s\\nService=%s\\n" '
            '"${LIVE_ID-141}" "${LIVE_UID-$(id -u)}" "${LIVE_ACTIVE-yes}" "${LIVE_REMOTE-no}" '
            '"${LIVE_SEAT-seat0}" "${LIVE_DESKTOP-Denial}" "${LIVE_LOCKED-no}" "$LOGIN_SERVICE" ;;\n'
            '    "show-session 141 "*) printf "User=%s\\nActive=%s\\nRemote=%s\\nSeat=seat0\\nDesktop=%s\\nLockedHint=%s\\n" '
            '"${GAME_UID:-$(id -u)}" "${GAME_ACTIVE:-yes}" "${GAME_REMOTE:-no}" '
            '"${GAME_DESKTOP:-gamescope}" "${GAME_LOCKED:-no}" ;;\n'
            '    *) exit 1 ;;\n'
            'esac\n',
        )
        steam_language = self.work / "steam-language.py"
        steam_language.write_text('import os\nprint(os.environ["STEAM_LANGUAGE"])\n')
        steamos = self.script(
            "steamosctl", 'printf "%s\\n" "$*" >>"$STEAMOS_LOG"\nexit "${SWITCH_STATUS:-0}"\n'
        )
        self.denial = self.script(
            "denial-session",
            'trap \'printf "stopped\\n" >>"$SESSION_LOG"; exit 143\' TERM\n'
            'printf "%s\\n" "${WAYLAND_DISPLAY-}" >"$RESTORE_DISPLAY"\n'
            'printf "%s\\n" "${XDG_CONFIG_DIRS-}" >"$XDG_RUNTIME_DIR/config-dirs"\n'
            'printf "%s\\n" "${DENIAL_PLANES-}" "${LC_MESSAGES-}" >"$SESSION_DEFAULTS"\n'
            'printf "%s|%s|%s\\n" "$DENIAL_SHELL_PROFILE" "$DENIAL_SYSTEM_OUTPUT_CONFIG" "$*" >"$SESSION_LOG"\n'
            'if [ "${HOLD_SESSION:-0}" = 1 ]; then while :; do sleep .05; done; fi\n'
            'exit "${SESSION_STATUS:-0}"\n',
        )
        systemctl = self.script(
            "systemctl", 'if [ "$2" = show ]; then echo "$GAME_GROUP"; exit 0; fi\n'
            '[ "$*" = "--user unset-environment WAYLAND_DISPLAY" ] || exit 2\n'
            'printf "unset\\n" >"$MANAGER_LOG"\nexit "${MANAGER_STATUS:-0}"\n',
        )
        self.entry = self.work / 'armada-denial-mobile.desktop'
        self.entry.touch()
        self.env = {
            **os.environ,
            'ARMADA_DENIAL_COMPOSITOR': str(self.script('deniald-wuji', 'exit 0\n')),
            'ARMADA_DENIAL_ENTRY': str(self.entry),
            "ARMADA_DT_ROOT": str(self.work / "dt"),
            "ARMADA_DENIAL_LAUNCHER": str(self.denial),
            "ARMADA_DENIAL_LOGINCTL": str(login),
            "ARMADA_DENIAL_STEAM_LANGUAGE": str(steam_language),
            "STEAM_LANGUAGE": "zh_CN",
            "LANG": "C.UTF-8",
            "LC_ALL": "",
            "LC_MESSAGES": "",
            "ARMADA_STEAMOSCTL": str(steamos),
            "ARMADA_DENIAL_SYSTEMCTL": str(systemctl),
            "MANAGER_LOG": str(self.work / "manager.log"),
            "RESTORE_DISPLAY": str(self.work / "restore-display.log"),
            "SESSION_DEFAULTS": str(self.work / "session-defaults.log"),
            "XDG_RUNTIME_DIR": str(self.work),
            "LOGIN_SERVICE": "sddm-autologin",
            "SESSION_LOG": str(self.work / "session.log"),
            "STEAMOS_LOG": str(self.work / "switch.log"),
        }

    def script(self, name, body):
        file = self.work / name
        file.write_text("#!/bin/sh\n" + body)
        file.chmod(0o755)
        return file

    def launch(self, *args, **env):
        return subprocess.run(["python3", SESSION, *args], env={**self.env, **env},
                              text=True, capture_output=True, timeout=5)

    def test_available_on_native_panel_only(self):
        self.assertEqual(self.launch("--available").returncode, 0)
        self.panel.unlink()
        self.assertNotEqual(self.launch("--available").returncode, 0)
        self.panel.write_bytes(b"lenovo,wuji-rm693a0-dvt2\0")
        self.compatible.write_bytes(b"lenovo,baldur\0qcom,kaanapali\0")
        self.assertNotEqual(self.launch("--available").returncode, 0)
        self.compatible.write_bytes(b"lenovo,wuji\0")
        self.denial.unlink()
        self.assertNotEqual(self.launch("--available").returncode, 0)

    def test_hidden_until_the_session_is_registered(self):
        self.entry.unlink()
        self.assertEqual(self.launch('--supported').returncode, 0)
        self.assertEqual(self.launch('--available').returncode, 1)
        Path(self.env['ARMADA_DENIAL_COMPOSITOR']).unlink()
        self.assertEqual(self.launch('--supported').returncode, 1)
        self.entry.touch()
        self.assertEqual(self.launch('--available').returncode, 1)

    def test_environment_is_released_after_the_compositor_exits(self):
        state = self.work / 'manager.json'
        state.write_text(json.dumps({'XCURSOR_THEME': 'Breeze'}))
        manager = self.script('manager', '''case "$2" in
  show-environment) cat "$STATE" ;;
  unset-environment|set-environment) printf '%s\\n' "$*" >>"$MANAGER_LOG" ;;
esac
''')
        child = self.script('session', 'printf "%s" "$LEFTOVER" >"$STATE"\n')
        leftover = {'XCURSOR_THEME': 'Denial-Sentinel', 'DENIAL_SHELL_PROFILE': 'mobile',
                    'DENIAL_SOCKET': str(self.work / 'denial/control.sock'),
                    'QT_QPA_PLATFORMTHEME': 'another-theme', 'WAYLAND_DISPLAY': 'wayland-8'}
        with socket.socket(socket.AF_UNIX) as sock:
            sock.bind(str(self.work / 'wayland-8'))
            sock.listen()
            self.assertEqual(self.launch(ARMADA_DENIAL_LAUNCHER=str(child),
                                         ARMADA_DENIAL_SYSTEMCTL=str(manager),
                                         STATE=str(state), LEFTOVER=json.dumps(leftover)).returncode, 0)
        log = (self.work / 'manager.log').read_text()
        self.assertIn('DENIAL_SHELL_PROFILE=mobile', log)
        self.assertIn('DENIAL_SOCKET=', log)
        self.assertIn('XCURSOR_THEME=Denial-Sentinel', log)
        self.assertIn('set-environment XCURSOR_THEME=Breeze', log)
        self.assertNotIn('another-theme', log)
        self.assertNotIn('WAYLAND_DISPLAY=', log)

    def test_autologin_locks_but_authenticated_sddm_does_not(self):
        self.assertEqual(self.launch().returncode, 0)
        self.assertEqual((self.work / "session.log").read_text().strip(),
                         "mobile|/usr/share/armada/denial/outputs.conf|--start-locked")
        self.assertEqual(self.launch(LOGIN_SERVICE="sddm").returncode, 0)
        self.assertEqual((self.work / "session.log").read_text().strip(),
                         "mobile|/usr/share/armada/denial/outputs.conf|")
        self.assertEqual((self.work / "switch.log").read_text(), "switch-to-game-mode\n")

    def test_manager_checks_the_live_caller_not_its_own_stale_login(self):
        proc = self.work / 'proc'
        sender = proc / '42'
        sender.mkdir(parents=True)
        group = '/user.slice/user@1000.service/app.slice/gamescope-session-plus@steam.service'
        scope = f'/user.slice/user-{os.getuid()}.slice/session-141.scope'
        with mock.patch.dict(os.environ, self.env, XDG_SESSION_ID='1', GAME_GROUP=group):
            check = runpy.run_path(str(SESSION))['local_unlocked_game']
            for caller in (group, scope):
                (sender / 'cgroup').write_text(f'0::{caller}\n')
                self.assertTrue(check('42', proc))
            for flags in ({'GAME_ACTIVE': 'no'}, {'GAME_REMOTE': 'yes'}, {'GAME_LOCKED': 'yes'},
                          {'GAME_DESKTOP': 'Denial'}, {'GAME_UID': str(os.getuid() + 1)}):
                with self.subTest(flags=flags), mock.patch.dict(os.environ, flags):
                    self.assertFalse(check('42', proc))
            for caller in (scope.replace('141', '142'), group + '/app-steam-app.scope', '/other'):
                (sender / 'cgroup').write_text(f'0::{caller}\n')
                self.assertFalse(check('42', proc))
            (sender / 'cgroup').write_text(f'0::{group}\n')
            self.panel.unlink()
            self.assertFalse(check('42', proc))
        self.assertFalse((self.work / 'armada-denial-game-switch').exists())

    def test_native_restart_requires_the_same_unlocked_local_denial_login(self):
        def allowed(**flags):
            env = {'XDG_SESSION_ID': '141', **flags}
            return self.launch('--check-restart', **env).returncode == 0

        marker = self.work / 'armada-denial-game-switch'
        marker.write_text('keep')
        self.assertTrue(allowed())
        self.assertTrue(allowed(LOGIN_SERVICE='sddm'))
        for flags in ({'LIVE_LOCKED': 'yes'}, {'LIVE_LOCKED': ''}, {'LIVE_REMOTE': 'yes'},
                      {'LIVE_ID': '142'}, {'XDG_SESSION_ID': ''}, {'LIVE_ACTIVE': 'no'},
                      {'LIVE_DESKTOP': 'gamescope'}, {'LIVE_SEAT': 'seat1'},
                      {'LIVE_UID': str(os.getuid() + 1)}, {'LOGIN_SERVICE': 'sshd'},
                      {'ARMADA_DENIAL_LOGINCTL': '/bin/false'}):
            with self.subTest(flags=flags):
                self.assertFalse(allowed(**flags))
        self.assertEqual(marker.read_text(), 'keep')
        self.assertFalse((self.work / 'switch.log').exists())

    def test_local_game_switch_starts_unlocked_once(self):
        marker = self.work / 'armada-denial-game-switch'
        marker.write_text(str(time.clock_gettime(time.CLOCK_BOOTTIME)))
        self.assertEqual(self.launch().returncode, 0)
        self.assertTrue((self.work / "session.log").read_text().rstrip().endswith("|"))
        self.assertEqual(self.launch().returncode, 0)
        self.assertTrue((self.work / "session.log").read_text().rstrip().endswith("|--start-locked"))

    def test_failed_startup_or_other_service_spends_the_handoff(self):
        marker = self.work / 'armada-denial-game-switch'
        for flags in ({'MANAGER_STATUS': '1'}, {'LOGIN_SERVICE': 'sddm'}, {'LOGIN_SERVICE': 'sshd'}):
            with self.subTest(flags=flags):
                marker.write_text(str(time.clock_gettime(time.CLOCK_BOOTTIME)))
                result = self.launch(**flags)
                self.assertEqual(result.returncode, 2 if 'MANAGER_STATUS' in flags else 0)
                if flags.get('LOGIN_SERVICE') == 'sshd':
                    self.assertIn('--start-locked', (self.work / 'session.log').read_text())
                self.assertFalse(marker.exists())

    def test_expired_switch_keeps_autologin_locked(self):
        marker = self.work / "armada-denial-game-switch"
        marker.write_text(str(time.clock_gettime(time.CLOCK_BOOTTIME) - 120))
        self.assertEqual(self.launch().returncode, 0)
        self.assertTrue((self.work / "session.log").read_text().rstrip().endswith("|--start-locked"))
        self.assertFalse(marker.exists())

    def test_wuji_power_defaults_follow_the_administrators_config_dirs(self):
        fallback = '/usr/share/armada/denial/xdg'
        for dirs in ('', '/managed/xdg:/etc/xdg'):
            with self.subTest(dirs=dirs):
                self.assertEqual(self.launch(XDG_CONFIG_DIRS=dirs).returncode, 0)
                actual = (self.work / 'config-dirs').read_text().strip()
                self.assertEqual(actual, (dirs or '/etc/xdg') + ':' + fallback)

    def test_wuji_composes_the_entire_scene_before_scanout(self):
        self.assertEqual(self.launch().returncode, 0)
        self.assertEqual((self.work / "session-defaults.log").read_text().splitlines()[0], "off")

    def test_default_locale_follows_steam_when_system_has_no_language(self):
        self.assertEqual(self.launch().returncode, 0)
        self.assertEqual((self.work / "session-defaults.log").read_text().splitlines()[1], "zh_CN.UTF-8")
        self.assertEqual(self.launch(STEAM_LANGUAGE="en").returncode, 0)
        self.assertEqual((self.work / "session-defaults.log").read_text().splitlines()[1], "")

    def test_explicit_system_language_is_not_replaced_by_steam(self):
        self.assertEqual(self.launch(LC_MESSAGES="en_US.UTF-8").returncode, 0)
        self.assertEqual((self.work / "session-defaults.log").read_text().splitlines()[1], "en_US.UTF-8")
        self.assertEqual(self.launch(LANG="en_US.UTF-8").returncode, 0)
        self.assertEqual((self.work / "session-defaults.log").read_text().splitlines()[1], "")

    def test_does_not_reuse_the_ended_compositors_display(self):
        self.assertEqual(self.launch(WAYLAND_DISPLAY="gone").returncode, 0)
        self.assertEqual((self.work / "restore-display.log").read_text(), "\n")
        self.assertEqual((self.work / "manager.log").read_text(), "unset\n")
        active = self.work / "active"
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as compositor:
            compositor.bind(str(active))
            compositor.listen(1)
            self.assertNotEqual(self.launch(WAYLAND_DISPLAY="active").returncode, 0)
        self.assertEqual(self.launch(WAYLAND_DISPLAY="active").returncode, 0)

    def test_failed_session_setup_requests_temporary_plasma(self):
        self.assertEqual(self.launch(MANAGER_STATUS="1").returncode, 2)
        self.assertEqual((self.work / "switch.log").read_text(),
                         "switch-to-desktop-mode armada-plasma-mobile.desktop\n")

    def test_failed_compositor_keeps_preference_and_requests_kde_once(self):
        self.assertEqual(self.launch(SESSION_STATUS="2").returncode, 2)
        self.assertEqual((self.work / "switch.log").read_text().splitlines(),
                         ["switch-to-desktop-mode armada-plasma-mobile.desktop"])

    def test_return_to_steam_ends_only_the_running_denial_after_switch(self):
        with subprocess.Popen(["python3", SESSION], env={**self.env, "HOLD_SESSION": "1"},
                              start_new_session=True) as session:
            try:
                for _ in range(200):
                    if (self.work / "session.log").exists():
                        break
                    self.assertIsNone(session.poll())
                    time.sleep(.01)
                else:
                    self.fail("Denial launcher did not start")
                self.assertEqual(self.launch("--return-to-game-mode", SWITCH_STATUS="3").returncode, 3)
                self.assertIsNone(session.poll())
                self.assertEqual(self.launch("--return-to-game-mode").returncode, 0)
                self.assertEqual(session.wait(timeout=5), 0)
            finally:
                if session.poll() is None:
                    os.killpg(session.pid, signal.SIGKILL)
        self.assertEqual((self.work / "switch.log").read_text().splitlines(),
                         ["switch-to-game-mode", "switch-to-game-mode"])
        self.assertEqual((self.work / "session.log").read_text().splitlines()[-1], "stopped")


if __name__ == "__main__":
    unittest.main()
