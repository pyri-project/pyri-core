import numpy as np
import pytest

from pyri.util.simple_values import format_simple_value, is_simple_datatype, parse_simple_value


@pytest.mark.parametrize(
    "datatype, simple",
    [
        ("string", True),
        ("bool", True),
        ("double", True),
        ("single", True),
        ("uint64", True),
        ("double[]", True),
        ("int16[]", True),
        ("double[*]", True),
        ("bool[]", True),
        ("string[]", False),
        ("double{string}", False),
        ("com.robotraconteur.image.CompressedImage", False),
        ("varvalue", False),
    ],
)
def test_is_simple_datatype(datatype, simple):
    assert is_simple_datatype(datatype) is simple


@pytest.mark.parametrize(
    "datatype, value",
    [
        ("double", np.array([1.5])),
        ("double", np.array([0.1])),
        ("double", np.array([-1e-300])),
        ("single", np.array([0.1], dtype=np.float32)),
        ("int32", np.array([-7], dtype=np.int32)),
        ("uint64", np.array([2**64 - 1], dtype=np.uint64)),
        ("bool", np.array([True])),
        ("double[]", np.array([1.0, 2.5, -3e10])),
        ("double[]", np.zeros((0,))),
        ("int16[]", np.array([1, -2], dtype=np.int16)),
        ("bool[]", np.array([True, False])),
        ("double[*]", np.array([[1.0, 2.0, 3.0], [4.0, 5.0, 6.5]])),
    ],
)
def test_round_trip(datatype, value):
    text = format_simple_value(datatype, value)
    back = parse_simple_value(datatype, text)
    assert back.dtype == value.dtype
    np.testing.assert_array_equal(back, value)


def test_string():
    assert format_simple_value("string", "a\nb") == "a\nb"
    assert parse_simple_value("string", "a\nb") == "a\nb"
    assert format_simple_value("string", None) == ""


def test_format():
    assert format_simple_value("double", np.array([0.1])) == "0.1"
    assert format_simple_value("bool", np.array([True])) is True
    assert format_simple_value("double[]", np.array([1.0, 2.5])) == "1.0, 2.5"
    assert format_simple_value("double[*]", np.array([[1.0, 2.0], [3.0, 4.0]])) == "1.0, 2.0\n3.0, 4.0"


def test_parse_forms():
    np.testing.assert_array_equal(parse_simple_value("double[]", "1 2,3; 4"), [1, 2, 3, 4])
    np.testing.assert_array_equal(parse_simple_value("double[]", "[1, 2.5]"), [1, 2.5])
    np.testing.assert_array_equal(parse_simple_value("double[]", [1, 2]), [1, 2])
    np.testing.assert_array_equal(parse_simple_value("double[]", "  "), np.zeros((0,)))
    np.testing.assert_array_equal(parse_simple_value("double[*]", "[[1, 2], [3, 4]]"), [[1, 2], [3, 4]])
    np.testing.assert_array_equal(parse_simple_value("double[*]", "1 2\n\n3 4\n"), [[1, 2], [3, 4]])
    assert parse_simple_value("int32", "4.0")[0] == 4
    assert parse_simple_value("double", " 2 ").shape == (1,)


@pytest.mark.parametrize("text, expected", [(True, True), (False, False), ("true", True), ("0", False), ("Yes", True)])
def test_parse_bool(text, expected):
    assert parse_simple_value("bool", text)[0] == expected


@pytest.mark.parametrize(
    "datatype, text, message",
    [
        ("double", "abc", "isn't a number"),
        ("double", "", "Enter a value"),
        ("int32", "1.5", "isn't an integer"),
        ("int8", "200", "out of range"),
        ("uint16", "-1", "out of range"),
        ("single", "1e39", "out of range"),
        ("bool", "maybe", "isn't true or false"),
        ("double[]", "1, x", "isn't a number"),
        ("double[]", "[1, [2]]", "must be a list of values"),
        ("double[*]", "1 2\n3", "same number of values"),
        ("double{string}", "1", "isn't a simple type"),
    ],
)
def test_parse_errors(datatype, text, message):
    with pytest.raises(ValueError, match=message):
        parse_simple_value(datatype, text)


# --- Rows (csv)


def test_rows_roundtrip():
    from pyri.util.simple_values import format_simple_rows, parse_simple_rows

    m = np.array([[1.5, 2.0], [0.1, 1 / 3]])
    rows = format_simple_rows("double[*]", m)
    assert rows == [["1.5", "2.0"], ["0.1", "0.3333333333333333"]]
    np.testing.assert_array_equal(parse_simple_rows("double[*]", rows), m)
    assert format_simple_rows("int32[]", np.array([1, 2], dtype=np.int32)) == [["1", "2"]]
    assert format_simple_rows("bool", np.array([True])) == [["true"]]
    np.testing.assert_array_equal(parse_simple_rows("int32[]", [["1"], ["2"], ["3"]]), [1, 2, 3])
    np.testing.assert_array_equal(parse_simple_rows("int32[]", [["1", "2", ""], []]), [1, 2])
    assert parse_simple_rows("double", [[" 2.5 "]])[0] == 2.5
    with pytest.raises(ValueError):
        parse_simple_rows("double", [["1", "2"]])
    with pytest.raises(ValueError):
        parse_simple_rows("double[]", [["1", "2"], ["3", "4"]])
    with pytest.raises(ValueError):
        format_simple_rows("double[*]", np.zeros((2, 2, 2)))
    with pytest.raises(ValueError):
        format_simple_rows("string", "x")
