import pytest
import numpy as np
import importlib.resources as resources
import guards_data
from pyri.sandbox.pyri_sandbox import PrintCollector
from pyri.sandbox.restricting_transformer import PyriRestrictingNodeTransformer
from pyri.sandbox import guards
from RestrictedPython import compile_restricted

_policy = PyriRestrictingNodeTransformer


def _get_test_module(module_name, sandbox_globals=None, print_collector=None):

    if sandbox_globals is None:
        sandbox_builtins = guards.get_pyri_builtins_with_name_guard()
        sandbox_globals = {"__builtins__": sandbox_builtins}

    if print_collector is None:
        print_collector = PrintCollector()

    sandbox_globals["_print_"] = print_collector

    module_src = resources.files(guards_data).joinpath(module_name).read_text(encoding="utf-8")
    byte_code = compile_restricted(module_src, "<robotraconteur_sandbox>", "exec", policy=_policy)

    loc = dict()
    exec(byte_code, sandbox_globals, loc)

    return loc


def test_constants():
    mod = _get_test_module("constants.py.test")
    mod["test_constants"]()


def test_types():
    mod = _get_test_module("types.py.test")
    mod["test_bool"]()
    mod["test_int"]()
    mod["test_float"]()
    mod["test_complex"]()

    mod["test_str"]()
    mod["test_bytearray"]()

    mod["test_list"]()
    mod["test_set"]()
    mod["test_dict"]()
    mod["test_tuple"]()


def _vec():
    return np.array([1.0, 2.0, 3.0])


def _mat():
    return np.arange(1.0, 10.0).reshape(3, 3)


def test_numpy_allowed():
    mod = _get_test_module("numpy.py.test")
    e = mod["test_arithmetic"](_vec(), _mat())
    assert e.tolist() == [14.0, 32.0, 50.0]
    mod["test_indexing"](_vec(), _mat())
    a, m = mod["test_setitem"](_vec(), _mat())
    assert a.tolist() == [5.0, 2.0, 3.0]
    assert m.tolist() == [[5.0, 2.0, 3.0], [2.0, 5.0, 6.0], [3.0, 8.0, 0.0]]
    mod["test_attributes"](_vec(), _mat())
    assert mod["test_iteration"](_vec()) == 6.0
    mod["test_np_namespace"]()
    mod["test_lazy_numpy_imports"](_vec())
    mod["test_random"]()


@pytest.mark.parametrize(
    "func_name",
    [
        "get_attr_ctypes",
        "get_attr_data",
        "get_attr_base",
        "get_attr_flags",
        "get_attr_strides",
        "call_view",
        "call_tofile",
        "get_scalar_data",
        "builtin_getattr_ctypes",
    ],
)
def test_numpy_memory_attributes_blocked(func_name):
    mod = _get_test_module("numpy.py.test")
    a = _vec()
    with pytest.raises(AttributeError, match="not allowed"):
        mod[func_name](a)


@pytest.mark.parametrize("func_name", ["set_strides", "set_shape", "builtin_setattr_strides", "del_item"])
def test_numpy_layout_writes_blocked(func_name):
    mod = _get_test_module("numpy.py.test")
    a = _vec()
    with pytest.raises(TypeError):
        mod[func_name](a)
    assert a.tolist() == [1.0, 2.0, 3.0]
    assert a.strides == (8,)


@pytest.mark.parametrize(
    "func_name",
    [
        "np_empty",
        "np_frombuffer",
        "np_lib",
        "np_ctypeslib",
        "np_load",
        "np_ndarray",
        "np_linalg_lapack",
        "rng_bit_generator",
        "rng_getattr_bit_generator",
        "np_random_seed",
        "np_random_set_state",
        "np_random_generator_class",
        "np_random_bit_generator_class",
    ],
)
def test_numpy_namespace_blocked(func_name):
    mod = _get_test_module("numpy.py.test")
    with pytest.raises(AttributeError, match="not allowed"):
        mod[func_name]()


@pytest.mark.parametrize(
    "value",
    [
        np.array([1, "a", None], dtype=object),
        np.array([1.0, 2.0]).view(np.recarray),
        np.matrix([[1.0, 2.0]]),
    ],
)
def test_numpy_unsafe_arrays_rejected(value):
    mod = _get_test_module("numpy.py.test")
    with pytest.raises(TypeError):
        mod["add_values"](value)
    with pytest.raises(TypeError):
        mod["index_value"](value)


def test_numpy_reassign_np_blocked():
    mod = _get_test_module("numpy.py.test")
    with pytest.raises(AssertionError, match="reserved name np"):
        mod["reassign_np"]()


def test_numpy_random_generator_setattr_blocked():
    mod = _get_test_module("numpy.py.test")
    with pytest.raises(TypeError):
        mod["rng_set_attr"]()


class _Unhashable:
    __hash__ = None


def test_unhashable_object_is_rejected_cleanly():
    mod = _get_test_module("numpy.py.test")
    with pytest.raises(TypeError, match="attribute-less object"):
        mod["index_value"](_Unhashable())


"""def test_abs():
    mod = _get_test_module()
    mod['test_abs']()

def test_open():
    mod = _get_test_module()
    with pytest.raises(NameError):
        mod['test_open']()"""


@pytest.mark.parametrize("module_name", ["imports.py.test", "imports_from.py.test"])
def test_import_statements_rejected(module_name):
    with pytest.raises(SyntaxError, match="not allowed"):
        _get_test_module(module_name)
