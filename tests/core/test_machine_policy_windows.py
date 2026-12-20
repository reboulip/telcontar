"""The machine policy on a real Windows registry and file system (AM2a): the values are read under
the disposable HKCU key of ``tests/conftest.py`` (``TCT_REGISTRY_ROOT``), never under real HKLM."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from telcontar.core import machinepolicy
from telcontar.core.errors import ErrorCode, TctError

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows registry and ACLs")

if sys.platform == "win32":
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
