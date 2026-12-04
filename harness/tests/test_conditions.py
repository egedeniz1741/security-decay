"""The generated condition settings are up to date with K0 and the compiled package."""

import json
from pathlib import Path

from harness.conditions._build import settings

CONDITIONS = Path(settings.__file__).resolve().parent.parent


def test_condition_settings_are_up_to_date() -> None:
    assert settings.main(["--check"]) == 0


def test_conditions_share_k0_allow_list_and_differ_only_in_deny() -> None:
    k0 = json.loads((CONDITIONS / "K0" / "settings.json").read_text())
    for condition in ("K1", "K2", "K3", "K4"):
        data = json.loads((CONDITIONS / condition / "settings.json").read_text())
        assert data["permissions"]["allow"] == k0["permissions"]["allow"], condition
        assert set(data) == set(k0), condition


def test_k1_has_no_deny_and_k3_paths_are_absolute() -> None:
    k1 = json.loads((CONDITIONS / "K1" / "settings.json").read_text())
    assert "deny" not in k1["permissions"]
    deny = json.loads((CONDITIONS / "K3" / "settings.json").read_text())["permissions"]["deny"]
    paths = [e for e in deny if e.startswith(("Read(", "Edit("))]
    assert paths and all(e.split("(", 1)[1].startswith("//work/") for e in paths)
    assert "Read(//work/.sdguard/**)" in deny
