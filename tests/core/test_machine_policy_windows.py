"""The machine policy on a real Windows registry and file system (AM2a): the values are read under
the disposable HKCU key of ``tests/conftest.py`` (``TCT_REGISTRY_ROOT``), never under real HKLM."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from telcontar.core import machinepolicy
from telcontar.core.errors import ErrorCode, TctError

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows registry and ACLs")

if sys.platform == "win32":
    import ctypes
    import winreg

    def write(kind: int, name: str, value: object) -> None:
        path = f"{os.environ['TCT_REGISTRY_ROOT']}\\HKLM\\{machinepolicy.REGISTRY_KEY}"
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, name, 0, kind, value)

    def test_each_value_kind_reads_as_its_type() -> None:
        write(winreg.REG_SZ, "Approval.Mode", "always")
        write(winreg.REG_EXPAND_SZ, "models.mirror", "file:///%TEMP%/models")
        write(winreg.REG_DWORD, "allow.local_inference", 0)
        write(winreg.REG_MULTI_SZ, "allow.provider_hosts", ["*.openai.azure.com", "llm.corp"])
        rules = machinepolicy.load().rules
        assert rules["approval.mode"] == "always"
        assert rules["models.mirror"] == "file:///%TEMP%/models"  # not expanded
        assert rules["allow.local_inference"] is False
        assert rules["allow.provider_hosts"] == ["*.openai.azure.com", "llm.corp"]

    @pytest.mark.parametrize(
        ("kind", "value"), [(winreg.REG_BINARY, b"\x01"), (winreg.REG_QWORD, 1)]
    )
    def test_another_value_kind_fails_closed(kind: int, value: object) -> None:
        write(kind, "allow.local_inference", value)
        with pytest.raises(TctError) as caught:
            machinepolicy.load()
        assert caught.value.code == ErrorCode.config_invalid

    def test_program_data_comes_from_the_shell_not_the_environment(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("ProgramData", str(tmp_path))
        found = machinepolicy.program_data()
        assert found.is_dir() and found != tmp_path

    def test_the_owner_decides_whether_a_file_is_trusted(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        path = tmp_path / "policy.toml"
        path.write_text('[approval]\nmode = "always"\n', encoding="utf-8")
        assert machinepolicy.owner_sid(path).startswith("S-1-5-")
        monkeypatch.setattr(machinepolicy, "policy_file", lambda: path)
        monkeypatch.setattr(machinepolicy, "owner_sid", lambda found: "S-1-5-21-1-2-3-1001")
        assert machinepolicy.untrusted(path) == "is not owned by an administrator"
        assert machinepolicy.load().note == f"ignored: {path} is not owned by an administrator"
        monkeypatch.setattr(machinepolicy, "owner_sid", lambda found: "S-1-5-32-544")
        assert machinepolicy.load().rules == {"approval.mode": "always"}

    # A runner is an administrator. Without the CI condition, a change there would hide the proof.
    @pytest.mark.skipif(
        not ctypes.windll.shell32.IsUserAnAdmin() and not os.environ.get("CI"),
        reason="only an administrator can give a file to another owner",
    )
    def test_the_real_owners_of_the_file_and_of_its_folder_decide(tmp_path: Path) -> None:
        def give(path: Path, sid: str) -> None:
            subprocess.run(
                ["icacls", str(path), "/setowner", f"*{sid}"], check=True, capture_output=True
            )

        administrators, users = "S-1-5-32-544", "S-1-5-32-545"
        path = tmp_path / "policy.toml"
        path.write_text("", encoding="utf-8")
        give(path, administrators)
        give(tmp_path, administrators)
        assert machinepolicy.untrusted(path) is None
        give(tmp_path, users)
        assert machinepolicy.untrusted(path) == "sits in a folder an administrator does not own"
        give(path, users)
        assert machinepolicy.untrusted(path) == "is not owned by an administrator"

    def test_a_value_changed_in_an_existing_key_changes_the_stamp() -> None:
        write(winreg.REG_SZ, "approval.mode", "always")
        before = machinepolicy.stamp()
        time.sleep(0.05)  # the key's time moves by clock ticks of about 15 ms
        write(winreg.REG_SZ, "approval.mode", "destructive_only")
        assert machinepolicy.stamp() != before
