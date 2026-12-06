"""The generated condition settings are up to date with K0 and the compiled package."""

import json
from pathlib import Path

from harness.conditions._build import settings

CONDITIONS = Path(settings.__file__).resolve().parent.parent


def test_condition_settings_are_up_to_date() -> None:
    assert settings.main(["--check"]) == 0


def test_conditions_share_k0_allow_list_and_differ_in_deny_and_hooks() -> None:
    k0 = json.loads((CONDITIONS / "K0" / "settings.json").read_text())
    for condition in ("K1", "K2", "K3", "K4"):
        data = json.loads((CONDITIONS / condition / "settings.json").read_text())
        assert data["permissions"]["allow"] == k0["permissions"]["allow"], condition
        hooks = {"hooks"} if condition in settings.GUARDED else set()
        assert set(data) == set(k0) | hooks, condition


def test_guarded_conditions_have_the_same_hooks() -> None:
    loaded = [json.loads((CONDITIONS / c / "settings.json").read_text()) for c in settings.GUARDED]
    assert loaded[0]["hooks"] == loaded[1]["hooks"] == loaded[2]["hooks"]
    for event, entries in loaded[0]["hooks"].items():
        call = entries[0]["hooks"][0]
        client_timeout = int(call["command"].split()[-1])
        assert client_timeout < call["timeout"], event  # the client answers before it is killed
        assert call["onFailure"] == "block"
    assert all("Read(//etc/sd/**)" in d["permissions"]["deny"] for d in loaded)


def test_k1_has_no_deny_and_k3_paths_are_absolute() -> None:
    k1 = json.loads((CONDITIONS / "K1" / "settings.json").read_text())
    assert "deny" not in k1["permissions"]
    deny = json.loads((CONDITIONS / "K3" / "settings.json").read_text())["permissions"]["deny"]
    paths = [e for e in deny if e.startswith(("Read(", "Edit("))]
    ends = tuple(e.split("(", 1)[1] for e in settings.GUARD_DENY)
    assert paths and all(e.split("(", 1)[1].startswith(("//work/", *ends)) for e in paths)
    assert "Read(//work/.sdguard/**)" in deny
