"""A one-pixel control move, changed action, or missing evidence cannot pass a parity check."""
import json

import pytest
from PIL import Image

from scripts.compare_virtual_lab_state import compare_state


def capture(directory, *, x=2, label="Apply", scale=1, color=(30, 40, 50)):
    directory.mkdir()
    Image.new("RGB", (12, 8), color).save(directory / "client.png")
    state = {
        "scenario": {"route": ["Identification", "Model Settings"], "board": "Uno",
                     "scale": scale, "viewport": [1360, 800], "seed": 23},
        "client": [12, 8],
        "controls": [{"id": "apply", "text": label, "rect": [x, 1, 8, 3],
                      "enabled": True, "focused": True}],
        "effects": {"close": "return to identification", "applied": False},
    }
    (directory / "state.json").write_text(json.dumps(state), encoding="utf-8")


def test_exact_pair_and_one_pixel_difference(tmp_path):
    reference, candidate, evidence = (tmp_path / name for name in ("qt", "web", "evidence"))
    capture(reference)
    capture(candidate)
    assert compare_state(reference, candidate, evidence)["identical"]
    image = Image.open(candidate / "client.png")
    image.putpixel((3, 4), (31, 40, 50))
    image.save(candidate / "client.png")
    result = compare_state(reference, candidate, evidence)
    assert not result["identical"] and result["different_pixels"] == 1
    assert result["difference_box"] == [3, 4, 4, 5]
    assert result["field_differences"] == []
    assert (evidence / "difference.png").is_file() and (evidence / "overlay.png").is_file()


def test_control_and_action_changes_are_not_hidden_by_identical_images(tmp_path):
    qt, web = tmp_path / "qt", tmp_path / "web"
    capture(qt)
    capture(web, x=3, label="OK")
    state = json.loads((web / "state.json").read_text())
    state["effects"]["applied"] = True
    (web / "state.json").write_text(json.dumps(state))
    result = compare_state(qt, web, tmp_path / "evidence")
    assert not result["identical"] and result["different_pixels"] == 0
    assert set(result["field_differences"]) == {"controls[0].rect[0]", "controls[0].text", "effects.applied"}


def test_different_scenarios_and_missing_proof_cannot_pass(tmp_path):
    qt, web = tmp_path / "qt", tmp_path / "web"
    capture(qt); capture(web, scale=1.25)
    with pytest.raises(ValueError, match="scenario"):
        compare_state(qt, web, tmp_path / "evidence")
    state = json.loads((qt / "state.json").read_text())
    del state["effects"]
    (qt / "state.json").write_text(json.dumps(state))
    with pytest.raises(ValueError, match="effects"):
        compare_state(qt, web, tmp_path / "evidence")


def test_unequal_client_dimensions_are_not_resized(tmp_path):
    qt, web = tmp_path / "qt", tmp_path / "web"
    capture(qt); capture(web)
    Image.new("RGB", (11, 8)).save(web / "client.png")
    state = json.loads((web / "state.json").read_text())
    state["client"] = [11, 8]
    (web / "state.json").write_text(json.dumps(state))
    result = compare_state(qt, web, tmp_path / "evidence")
    assert not result["identical"] and result["different_pixels"] is None
    assert result["field_differences"] == ["client[0]"]
