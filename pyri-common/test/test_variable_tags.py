import pytest

from pyri.util import variable_tags as vt


def test_parse_and_format():
    assert vt.parse_tag("kind:image") == vt.Tag("kind", "image", None)
    assert vt.parse_tag("bundle:seq1=2,7") == vt.Tag("bundle", "seq1", "2,7")
    assert vt.parse_tag("display:quiet_bundle=a=b") == vt.Tag("display", "quiet_bundle", "a=b")
    assert str(vt.Tag("bundle", "seq1", "3")) == "bundle:seq1=3"
    assert vt.format_tag("kind", "image") == "kind:image"
    for bad in ["image", "kind:", ":image", "1kind:image", "kind:my-image", "kind:image name", 3]:
        with pytest.raises(vt.TagError):
            vt.parse_tag(bad)


@pytest.mark.parametrize(
    "param_type,param,expected",
    [
        ("none", None, None),
        ("string", "hello world", "hello world"),
        ("number", "03", "3"),
        ("number", "-0.50", "-0.5"),
        ("number", "1e3", "1000"),
        ("numbers", "2,07", "2,7"),
        ("numbers", "0.1,0.2,0.3", "0.1,0.2,0.3"),
        ("bool", "True", "true"),
        ("bool", "0", "false"),
        ("numbers", None, None),
    ],
)
def test_normalize_param(param_type, param, expected):
    assert vt.normalize_param(param_type, param) == expected


@pytest.mark.parametrize(
    "param_type,param",
    [
        ("none", "x"),
        ("number", "abc"),
        ("number", " 3"),
        ("numbers", "1, 2"),
        ("numbers", "1,,2"),
        ("number", "nan"),
        ("bool", "maybe"),
        ("number", ""),
    ],
)
def test_bad_params(param_type, param):
    with pytest.raises(vt.TagError):
        vt.normalize_param(param_type, param)


def test_param_values_sort_by_number():
    keys = ["2,10", "2,9", "2", "10", "1,5"]
    values = [vt.param_value("numbers", k) for k in keys]
    assert values[0] == [2, 10]
    ordered = sorted(keys, key=lambda k: vt.param_sort_key(vt.param_value("numbers", k)))
    assert ordered == ["1,5", "2", "2,9", "2,10", "10"]
    assert vt.param_value("number", "-0.5") == -0.5
    assert vt.param_value("bool", "true") is True


def test_colors():
    assert vt.check_color("#ABCDEF") == "#abcdef"
    with pytest.raises(vt.TagError):
        vt.check_color("red")
    assert len(set(vt.TAG_COLOR_PALETTE)) == len(vt.TAG_COLOR_PALETTE) >= 8
    assert vt.text_color_for("#edc948") == "#000000"
    assert vt.text_color_for("#1f3a5f") == "#ffffff"
