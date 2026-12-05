"""Cloud-only files: the release policies, and how the scanner uses them. Fakes only: nothing here
touches a real OneDrive folder or ``kernel32``."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from telcontar.core.client import InProcessClient
from telcontar.core.state.cloud import (
    FILE_ATTRIBUTE_PINNED,
    FILE_ATTRIBUTE_UNPINNED,
    CloudPolicy,
    NullCloudPolicy,
    WindowsCloudPolicy,
    default_cloud_policy,
)
from tests.support.scan import (
    LONG_AGO,
    RecordingCloud,
    build_tree,
    install,
    listing,
    open_client,
    put,
    scan_result,
    source_factory,
    start,
)

ARCHIVE = 0x20
RECALL_ON_DATA_ACCESS = 0x400000


class FakeKernel:
    """Just enough of ``kernel32``: one attribute word per path."""

    def __init__(self, attributes: int, *, set_ok: bool = True) -> None:
        self.attributes = attributes
        self.set_ok = set_ok
        self.get_calls: list[str] = []
        self.set_calls: list[tuple[str, int]] = []

    def GetFileAttributesW(self, name: str) -> int:  # noqa: N802 - the Windows name
        self.get_calls.append(name)
        return self.attributes

    def SetFileAttributesW(self, name: str, attributes: int) -> int:  # noqa: N802
        self.set_calls.append((name, attributes))
        if self.set_ok:
            self.attributes = attributes
        return 1 if self.set_ok else 0


# -- the policies ---------------------------------------------------------------------------------


def test_the_null_policy_does_nothing(tmp_path: Path) -> None:
    assert NullCloudPolicy().release(tmp_path / "anything") is None


def test_the_default_policy_is_chosen_by_the_os(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    assert isinstance(default_cloud_policy(), NullCloudPolicy)
    monkeypatch.setattr(sys, "platform", "win32")
    assert isinstance(default_cloud_policy(), WindowsCloudPolicy)  # built, not used: no kernel32


def test_the_module_imports_without_loading_the_windows_api() -> None:
    code = (
        "import sys\n"
        "import telcontar.core.state.cloud\n"
        "assert 'ctypes.wintypes' not in sys.modules\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert FILE_ATTRIBUTE_UNPINNED == 0x100000 and FILE_ATTRIBUTE_PINNED == 0x80000


def test_windows_release_sets_unpinned_clears_pinned_and_keeps_the_other_bits() -> None:
    kernel = FakeKernel(ARCHIVE | FILE_ATTRIBUTE_PINNED | RECALL_ON_DATA_ACCESS)
    WindowsCloudPolicy(kernel).release(Path("C:/Users/me/OneDrive/a.docx"))
    expected = ARCHIVE | FILE_ATTRIBUTE_UNPINNED | RECALL_ON_DATA_ACCESS
    assert kernel.attributes == expected
    assert kernel.set_calls == [(str(Path("C:/Users/me/OneDrive/a.docx")), expected)]


def test_windows_release_of_an_already_unpinned_file_changes_nothing() -> None:
    kernel = FakeKernel(ARCHIVE | FILE_ATTRIBUTE_UNPINNED)
    WindowsCloudPolicy(kernel).release(Path("a.docx"))
    assert kernel.set_calls == []


@pytest.mark.parametrize("invalid", [0xFFFFFFFF, -1])
def test_windows_release_of_a_file_it_cannot_read_raises_os_error(invalid: int) -> None:
    kernel = FakeKernel(invalid)
    with pytest.raises(OSError) as caught:
        WindowsCloudPolicy(kernel).release(Path("C:/secret-folder/a.docx"))
    assert kernel.set_calls == [] and "secret-folder" not in str(caught.value)


def test_windows_release_that_cannot_set_the_attribute_raises_os_error() -> None:
    with pytest.raises(OSError):
        WindowsCloudPolicy(FakeKernel(ARCHIVE, set_ok=False)).release(Path("a.docx"))


def test_a_very_long_path_gets_the_extended_prefix() -> None:
    kernel = FakeKernel(ARCHIVE)
    long_name = "C:\\" + "\\".join(["folder" * 5] * 12) + "\\a.docx"
    assert len(long_name) > 259
    WindowsCloudPolicy(kernel).release(Path(long_name))
    assert kernel.get_calls[0].startswith("\\\\?\\")
    short = FakeKernel(ARCHIVE)
    WindowsCloudPolicy(short).release(Path("C:\\short\\a.docx"))
    assert not short.get_calls[0].startswith("\\\\?\\")


def test_a_recording_cloud_is_a_cloud_policy() -> None:
    policy: CloudPolicy = RecordingCloud()
    policy.release(Path("x"))


# -- the scanner and the cloud --------------------------------------------------------------------


@pytest.fixture
async def client(tct_home: Path) -> AsyncIterator[InProcessClient]:
    async with open_client(tct_home) as instance:
        yield instance


def released_names(fake: RecordingCloud) -> list[str]:
    return sorted(path.name for path in fake.released)


async def test_cloud_only_files_are_hashed_counted_and_then_released(
    client: InProcessClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = tmp_path / "base"
    build_tree(base, 4)
    fake = RecordingCloud()
    source = source_factory(offline=("docs/file-0.txt", "notes/file-1.txt"))
    install(monkeypatch, cloud=fake, source=source)
    kb = await start(client, base)
    result = await scan_result(client, kb)
    assert result["counts"]["new"] == 4 and result["errors"] == []
    assert result["cloud_downloaded"] == 2 and result["cloud_released"] == 2
    assert result["hashed_files"] == 4
    assert released_names(fake) == ["file-0.txt", "file-1.txt"]  # the local ones stay as they are
    assert all(path.is_absolute() and path.parent.parent == base for path in fake.released)
    items = {item["path"]: item for item in await listing(client, kb)}
    assert items["docs/file-0.txt"]["content_id"].startswith("sha256:")  # it was really read
    assert "docs/file-0.txt" in source.made[0].opened


async def test_a_file_that_changed_since_it_was_hashed_is_not_released(
    client: InProcessClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = tmp_path / "base"
    build_tree(base, 4)
    fake = RecordingCloud()
    install(
        monkeypatch,
        cloud=fake,
        source=source_factory(
            offline=("docs/file-0.txt", "notes/file-1.txt"), changed_after_open=("docs/file-0.txt",)
        ),
    )
    kb = await start(client, base)
    result = await scan_result(client, kb)
    assert result["cloud_downloaded"] == 2 and result["cloud_released"] == 1
    assert released_names(fake) == ["file-1.txt"]
    assert result["errors"] == []  # not releasing is not an error


async def test_a_release_failure_is_reported_and_does_not_fail_the_scan(
    client: InProcessClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = tmp_path / "base"
    build_tree(base, 4)
    fake = RecordingCloud(fail=("file-0.txt",))
    install(
        monkeypatch,
        cloud=fake,
        source=source_factory(offline=("docs/file-0.txt", "notes/file-1.txt")),
    )
    kb = await start(client, base)
    result = await scan_result(client, kb)
    assert result["counts"]["new"] == 4
    assert result["cloud_downloaded"] == 2 and result["cloud_released"] == 1
    [error] = result["errors"]
    assert error["path"] == "docs/file-0.txt"
    assert error["reason"].startswith("cloud release failed: PermissionError")
    assert str(base) not in error["reason"]
    assert released_names(fake) == ["file-1.txt"]


async def test_a_cloud_file_the_cache_already_knows_is_not_downloaded_again(
    client: InProcessClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = tmp_path / "base"
    build_tree(base, 4)
    offline = ("docs/file-0.txt", "notes/file-1.txt")
    install(monkeypatch, cloud=RecordingCloud(), source=source_factory(offline=offline))
    kb = await start(client, base)
    await scan_result(client, kb)
    fake = RecordingCloud()
    source = source_factory(offline=offline)
    install(monkeypatch, cloud=fake, source=source)
    again = await scan_result(client, kb)
    assert again["hashed_files"] == 0 and again["cloud_downloaded"] == 0
    assert again["cloud_released"] == 0 and fake.released == []
    assert source.made[0].opened == []  # reading a placeholder would download it
    # a cloud file that changed is read (downloaded) again, and released again
    put(base, "docs/file-0.txt", "edited in the cloud", mtime=LONG_AGO + 10)
    third_cloud = RecordingCloud()
    install(monkeypatch, cloud=third_cloud, source=source_factory(offline=offline))
    third = await scan_result(client, kb)
    assert third["counts"]["modified"] == 1
    assert third["cloud_downloaded"] == 1 and third["cloud_released"] == 1
    assert released_names(third_cloud) == ["file-0.txt"]


async def test_local_files_are_never_released(
    client: InProcessClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = tmp_path / "base"
    build_tree(base, 4)
    fake = RecordingCloud()
    install(monkeypatch, cloud=fake, source=source_factory())
    kb = await start(client, base)
    result = await scan_result(client, kb)
    assert result["cloud_downloaded"] == 0 and result["cloud_released"] == 0
    assert fake.released == []
