from regforge.core.uistate import UiState


def test_round_trip_is_kept_per_ip(tmp_path):
    ip = tmp_path / "a.reg.yaml"
    state = UiState.load(ip, "a")
    assert (state.unit, state.auto_fold, state.views, state.hidden) == ("cell", True, {}, {})
    state.unit, state.auto_fold = "char", False
    state.views["내 뷰"] = ["NAME", "SW"]
    state.hidden["RTL"] = ["CLK"]
    state.widths["DESC"] = 40
    state.save()
    other = UiState.load(ip, "b")
    assert other.unit == "cell"
    other.view = "FW"
    other.save()
    again = UiState.load(ip, "a")
    assert vars(again) == vars(state)
    assert (tmp_path / ".regforge/ui.yaml").is_file()


def test_a_broken_file_is_ignored(tmp_path):
    (tmp_path / ".regforge").mkdir()
    (tmp_path / ".regforge/ui.yaml").write_text("a: [", encoding="utf-8")
    assert UiState.load(tmp_path / "a.reg.yaml", "a").unit == "cell"


def test_values_of_the_wrong_kind_are_ignored(tmp_path):
    (tmp_path / ".regforge").mkdir()
    (tmp_path / ".regforge/ui.yaml").write_text("a: { unit: 3, views: x }", encoding="utf-8")
    state = UiState.load(tmp_path / "a.reg.yaml", "a")
    assert (state.unit, state.views) == ("cell", {})
