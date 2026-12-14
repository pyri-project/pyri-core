"""Linalg sandbox functions and the blocks that call them"""

import inspect

import numpy as np
import pytest

from pyri.blockly.blockly import get_blockly_factory
from pyri.plugins.sandbox_functions import get_all_plugin_sandbox_functions
from pyri.sandbox_functions import sandbox_functions as sf


def test_core_blocks_call_registered_functions():
    functions = get_all_plugin_sandbox_functions()
    for name, block in get_blockly_factory().get_all_blocks().items():
        if block.sandbox_function_name_selector is not None:
            names = block.sandbox_function_name_selector.sandbox_function_names.values()
        elif block.sandbox_function_name is not None:
            names = [block.sandbox_function_name]
        else:
            continue
        for function_name in names:
            assert function_name in functions, f"block {name} calls unknown sandbox function {function_name}"
            # The generated code passes the block's arguments by position
            n_args = len(block.sandbox_function_arguments or [])
            try:
                inspect.signature(functions[function_name]).bind(*range(n_args))
            except TypeError:
                raise AssertionError(f"block {name} passes {n_args} arguments to {function_name}") from None


def test_norm_normalize():
    assert sf.linalg_norm([3, 4]) == pytest.approx(5)
    assert sf.linalg_norm(np.ones((2, 2))) == pytest.approx(2)
    np.testing.assert_allclose(sf.linalg_normalize([3, 4]), [0.6, 0.8])
    with pytest.raises(AssertionError, match="zero vector"):
        sf.linalg_normalize([0, 0, 0])


def test_abs_sqrt():
    np.testing.assert_allclose(sf.linalg_abs([-1, 2, -3]), [1, 2, 3])
    np.testing.assert_allclose(sf.linalg_sqrt([4, 9]), [2, 3])


def test_distance_angle():
    assert sf.linalg_distance([1, 2, 3], [1, 2, 5]) == pytest.approx(2)
    assert sf.linalg_angle_between([1, 0, 0], [0, 2, 0]) == pytest.approx(np.pi / 2)
    assert sf.linalg_angle_between([1, 0, 0], [-1, 0, 0]) == pytest.approx(np.pi)
    assert sf.linalg_angle_between([1, 0, 0], [1, 1e-9, 0]) == pytest.approx(1e-9)
    with pytest.raises(AssertionError, match="zero vector"):
        sf.linalg_angle_between([0, 0, 0], [1, 0, 0])


def test_is_close():
    assert sf.linalg_is_close([1, 2, 3], [1, 2, 3.0005], 0.001) is True
    assert sf.linalg_is_close([1, 2, 3], [1, 2, 3.01], 0.001) is False
    assert sf.linalg_is_close(1.0, 1.0005, 0.001) is True
    with pytest.raises(AssertionError, match="Size mismatch"):
        sf.linalg_is_close([1, 2], [1, 2, 3], 0.001)


def test_identity():
    np.testing.assert_array_equal(sf.linalg_identity(3), np.eye(3))


def test_slice_concatenate():
    a = [1, 2, 3, 4, 5, 6]
    np.testing.assert_array_equal(sf.linalg_vector_slice(a, 0, 3), [1, 2, 3])
    np.testing.assert_array_equal(sf.linalg_vector_slice(a, 3, 6), [4, 5, 6])
    np.testing.assert_array_equal(sf.linalg_concatenate([1, 2], [3]), [1, 2, 3])
    np.testing.assert_array_equal(sf.linalg_concatenate([1, 2], 3), [1, 2, 3])
    with pytest.raises(AssertionError, match="Only vectors"):
        sf.linalg_concatenate(np.eye(2), [1])


def test_matrix_rows_columns():
    m = np.arange(6, dtype=np.float64).reshape(2, 3)
    np.testing.assert_array_equal(sf.linalg_matrix_get_row(m, 1), [3, 4, 5])
    np.testing.assert_array_equal(sf.linalg_matrix_get_column(m, 2), [2, 5])
    m2 = sf.linalg_matrix_set_row(m, 0, [9, 9, 9])
    np.testing.assert_array_equal(m2[0], [9, 9, 9])
    m3 = sf.linalg_matrix_set_column(m, 1, [7, 8])
    np.testing.assert_array_equal(m3[:, 1], [7, 8])
    # The input is not changed
    np.testing.assert_array_equal(m, np.arange(6).reshape(2, 3))


def test_clip_interpolate():
    np.testing.assert_array_equal(sf.linalg_clip([-1, 0.5, 2], 0, 1), [0, 0.5, 1])
    assert sf.linalg_clip(5, 0, 1) == 1.0
    np.testing.assert_array_equal(sf.linalg_clip([5, 5], [0, 0], [1, 2]), [1, 2])
    with pytest.raises(AssertionError, match="lower limit"):
        sf.linalg_clip(1, 2, 0)
    np.testing.assert_allclose(sf.linalg_interpolate([0, 0], [2, 4], 0.25), [0.5, 1])
    assert sf.linalg_interpolate(1, 3, 0.5) == 2.0


def test_rank_cond_lstsq():
    assert sf.linalg_matrix_rank(np.eye(3)) == 3
    assert sf.linalg_matrix_rank([[1, 2], [2, 4]]) == 1
    assert sf.linalg_matrix_cond(np.diag([1.0, 100.0])) == pytest.approx(100)
    assert sf.linalg_matrix_inv_cond(np.diag([1.0, 100.0])) == pytest.approx(0.01)
    assert sf.linalg_matrix_inv_cond(np.eye(3)) == pytest.approx(1)
    assert sf.linalg_matrix_inv_cond([[1, 2], [2, 4]]) == pytest.approx(0, abs=1e-12)
    # Not square: a 6 x 7 Jacobian
    J = np.random.default_rng(0).normal(size=(6, 7))
    assert sf.linalg_matrix_inv_cond(J) == pytest.approx(1 / sf.linalg_matrix_cond(J))
    # Fit y = 2x + 1 to points
    x = np.array([0.0, 1.0, 2.0, 3.0])
    A = np.column_stack([x, np.ones(4)])
    np.testing.assert_allclose(sf.linalg_matrix_lstsq(A, 2 * x + 1), [2, 1])


def test_svd_matches_numpy():
    J = np.random.default_rng(0).normal(size=(6, 7))
    res = sf.linalg_matrix_svd(J)
    assert type(res) is list and len(res) == 3
    U, S, Vh = res
    U2, S2, Vh2 = np.linalg.svd(J)
    assert (U.shape, S.shape, Vh.shape) == ((6, 6), (6,), (7, 7))
    np.testing.assert_allclose(S, S2)
    np.testing.assert_allclose(U @ np.diag(S) @ Vh[:6], J, atol=1e-12)
    np.testing.assert_allclose(np.abs(Vh), np.abs(Vh2))
    # The last row of Vh spans the null space of a 6 x 7 Jacobian
    np.testing.assert_allclose(J @ Vh[6], 0, atol=1e-12)


def test_mean_std():
    assert sf.linalg_mean([1, 2, 3]) == pytest.approx(2)
    np.testing.assert_allclose(sf.linalg_mean([[0, 0, 0], [2, 4, 6]]), [1, 2, 3])
    np.testing.assert_allclose(sf.linalg_std([[0, 0, 0], [2, 4, 6]]), [1, 2, 3])
