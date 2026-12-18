"""Launcher CLI flow tests: menu, config dispatch, tunnel help, provider checks."""

import sys
from unittest import mock

from anywhereinput import launcher


class TestConfigDispatch:
    def test_config_list_dispatch(self, monkeypatch):
        import anywhereinput.config_cmd as cc

        called = []
        monkeypatch.setattr(cc, "_cmd_list_run", lambda args: called.append(args))
        monkeypatch.setattr(sys, "argv", ["anywhereinput", "config", "list"])
        launcher.main()
        assert len(called) == 1

    def test_config_init_dispatch_with_flags(self, monkeypatch):
        import anywhereinput.config_cmd as cc

        called = []
        monkeypatch.setattr(cc, "_cmd_init_run", lambda args: called.append(args))
        monkeypatch.setattr(
            sys, "argv", ["anywhereinput", "config", "init", "--recovery"]
        )
        launcher.main()
        assert len(called) == 1
        assert called[0].recovery is True

    def test_help_tunnels(self, monkeypatch):
        called = []
        monkeypatch.setattr(sys, "argv", ["anywhereinput", "--help-tunnels"])
        monkeypatch.setattr(
            launcher, "configure_from_args", lambda args: called.append("cfg")
        )
        monkeypatch.setattr(
            launcher, "print_tunnel_help", lambda: called.append("help")
        )
        launcher.main()
        assert "help" in called


class TestStartMenu:
    def _menu_with(self, monkeypatch, answers):
        inputs = iter(answers)
        monkeypatch.setattr("builtins.input", lambda *_: next(inputs))
        return launcher._print_start_menu()

    def test_invalid_choice_retries(self, monkeypatch):
        assert self._menu_with(monkeypatch, ["nope", "1"]) == "cloudflare"

    def test_local_choice(self, monkeypatch):
        assert self._menu_with(monkeypatch, ["5"]) == "local"

    def test_setup_choice(self, monkeypatch):
        assert self._menu_with(monkeypatch, ["s"]) == "setup"

    def test_quit_choice(self, monkeypatch):
        assert self._menu_with(monkeypatch, ["Q"]) == "quit"


class TestProviderChecks:
    def test_pinggy_and_zrok_from_path(self, monkeypatch):
        monkeypatch.setattr(launcher.shutil, "which", lambda name: "/usr/bin/" + name)
        assert launcher._check_pinggy() is True
        assert launcher._check_zrok() is True

    def test_missing_binaries(self, monkeypatch):
        monkeypatch.setattr(launcher.shutil, "which", lambda name: None)
        assert launcher._check_pinggy() is False
        assert launcher._check_zrok() is False
        assert launcher._check_tailscale() is False

    def test_tailscale_status(self, monkeypatch):
        monkeypatch.setattr(launcher.shutil, "which", lambda name: "/usr/bin/tailscale")
        with mock.patch.object(
            launcher.subprocess, "run", return_value=mock.Mock(returncode=0)
        ):
            assert launcher._check_tailscale() is True
        with mock.patch.object(launcher.subprocess, "run", side_effect=OSError("boom")):
            assert launcher._check_tailscale() is False

    def test_status_marks(self):
        assert launcher._status_mark(True) == "[OK]"
        assert launcher._status_mark(False) == "[X]"
        assert launcher._status_mark(False, uncertain=True) == "[?]"
