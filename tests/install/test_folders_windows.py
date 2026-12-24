"""The script of the folder dialog, in the real PowerShell. Nobody is there to click on a runner: the
answer of the dialog is given, everything around it runs."""

from __future__ import annotations

import sys

import pytest

from telcontar.core.errors import ErrorCode, TctError
from telcontar.install import folders

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
SHOW = "$ask.ShowDialog($front)"


@pytest.mark.parametrize(
    ("answer", "path"), [("OK", "C:\\Dossier \u00e9t\u00e9"), ("Cancel", None)]
)
def test_the_answer_of_the_dialog_comes_back(
    answer: str, path: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert SHOW in folders.PICK
    given = f"$($ask.SelectedPath = 'C:\\Dossier ' + [char]233 + 't' + [char]233; '{answer}')"
    monkeypatch.setattr(folders, "PICK", folders.PICK.replace(SHOW, given))
    assert folders.pick() == path


def test_a_dialog_that_cannot_open_says_to_type_the_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(folders, "PICK", "exit 1")
    with pytest.raises(TctError) as caught:
        folders.pick()
    assert caught.value.code == ErrorCode.not_supported
