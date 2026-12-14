import pytest
import numpy as np
import importlib.resources as resources
import guards_data
from pyri.sandbox.pyri_sandbox import PrintCollector
from pyri.sandbox.restricting_transformer import PyriRestrictingNodeTransformer
from pyri.sandbox import guards
from RestrictedPython import compile_restricted
from pyri.plugins.sandbox_guards import PyriSandboxGuardsPluginFactory, PyriSandboxValueGuard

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


# Sandbox guard plugins


class _Point:
    def __init__(self, x, y):
        self.x = x
        self.y = y

    def __add__(self, other):
        return _Point(self.x + other.x, self.y + other.y)


class _PointGuard(PyriSandboxValueGuard):
    allow_binary_op = True

    def matches(self, ob):
        return type(ob) is _Point

    def hasattr(self, ob, name):
        return name == "x"

    def getattr(self, ob, name, default=None):
        if name != "x":
            return super().getattr(ob, name, default)
        return ob.x


class _GuardsFactory(PyriSandboxGuardsPluginFactory):
    def __init__(self, name, sandbox_globals=None, value_guards=None):
        super().__init__()
        self._name = name
        self._globals = sandbox_globals or {}
        self._value_guards = value_guards or []

    def get_plugin_name(self):
        return self._name

    def get_sandbox_globals(self):
        return self._globals

    def get_value_guards(self):
        return self._value_guards


def _run_source(src, guard_factories):
    sandbox_builtins = guards.PyriGuards(guard_factories).safe_builtins
    guards.append_assign_name_guard(sandbox_builtins, [])
    sandbox_globals = {"__builtins__": sandbox_builtins, "_print_": PrintCollector()}
    byte_code = compile_restricted(src, "<robotraconteur_sandbox>", "exec", policy=_policy)
    loc = dict()
    exec(byte_code, sandbox_globals, loc)
    return loc, sandbox_builtins


_POINT_SRC = """
def get_x(p):
    return p.x

def get_y(p):
    return p.y

def add(a, b):
    return a + b

def set_x(p):
    p.x = 5

def index(p):
    return p[0]

def compare(a, b):
    return a < b

def make():
    return Point(1, 2)
"""


def test_guard_plugin_value_guard():
    factory = _GuardsFactory("points", {"Point": _Point}, [_PointGuard()])
    mod, _ = _run_source(_POINT_SRC, [factory])
    p = mod["make"]()
    assert mod["get_x"](p) == 1
    assert mod["add"](p, p).x == 2
    with pytest.raises(AttributeError, match='"y" is not allowed'):
        mod["get_y"](p)
    with pytest.raises(TypeError):
        mod["set_x"](p)
    with pytest.raises(TypeError):
        mod["index"](p)
    with pytest.raises(TypeError, match="does not support compare"):
        mod["compare"](p, p)


def test_guard_plugin_value_without_guard_is_rejected():
    # Without the value guard, the same object is opaque to sandbox code
    factory = _GuardsFactory("points", {"Point": _Point})
    mod, _ = _run_source(_POINT_SRC, [factory])
    p = mod["make"]()
    with pytest.raises(TypeError, match="attribute-less object"):
        mod["get_x"](p)
    with pytest.raises(TypeError, match="binary operators"):
        mod["add"](p, p)


def test_guard_plugin_global_conflicts_refused():
    first = object()
    factories = [
        _GuardsFactory("a", {"thing": first}),
        _GuardsFactory("b", {"thing": object(), "_hidden": object(), "len": object(), "__import__": object()}),
    ]
    _, sandbox_builtins = _run_source("", factories)
    assert sandbox_builtins["thing"] is first
    assert "_hidden" not in sandbox_builtins
    assert sandbox_builtins["len"] is len
    assert sandbox_builtins["__import__"] is not factories[1].get_sandbox_globals()["__import__"]


def test_guard_plugin_global_is_reserved_name():
    factory = _GuardsFactory("points", {"Point": _Point})
    mod, _ = _run_source("def f():\n    Point = 1\n", [factory])
    with pytest.raises(AssertionError, match="reserved name Point"):
        mod["f"]()


def test_no_guard_plugins():
    _, sandbox_builtins = _run_source("", [])
    assert "np" not in sandbox_builtins
    with pytest.raises(ImportError):
        sandbox_builtins["__import__"]("numpy")


def test_installed_guard_plugins():
    sandbox_builtins = guards.get_pyri_bultins()
    assert type(sandbox_builtins["np"]).__name__ == "SandboxNumpy"
    internal_import = sandbox_builtins["__import__"]
    assert internal_import("numpy._core") is not None
    for name in ["os", "numpyx", "sys"]:
        with pytest.raises(ImportError):
            internal_import(name)
    with pytest.raises(ImportError):
        internal_import("numpy", level=1)


# rox guard plugin


def test_rox_rotations():
    mod = _get_test_module("rox.py.test")
    R, rpy, k, theta, R_q, R_rpy, khat = mod["rotations"]()
    np.testing.assert_allclose(R, [[0, -1, 0], [1, 0, 0], [0, 0, 1]], atol=1e-12)
    np.testing.assert_allclose(rpy, [0, 0, np.pi / 2], atol=1e-12)
    np.testing.assert_allclose(k, [0, 0, 1], atol=1e-12)
    assert theta == pytest.approx(np.pi / 2)
    np.testing.assert_allclose(R_q, R, atol=1e-12)
    np.testing.assert_allclose(R_rpy, R, atol=1e-12)
    np.testing.assert_allclose(khat, [[0, -3, 2], [3, 0, -1], [-2, 1, 0]])


def test_rox_transforms():
    mod = _get_test_module("rox.py.test")
    R, p, is_identity, equal = mod["transforms"]()
    np.testing.assert_allclose(p, [0, 0, 0], atol=1e-12)
    assert is_identity
    assert equal


def test_rox_kinematics():
    mod = _get_test_module("rox.py.test")
    p, J_shape, H = mod["kinematics"]()
    np.testing.assert_allclose(p, [2, 0, 0])
    assert J_shape == (6, 2)
    assert H.shape == (3, 2)


def _rox_values():
    import general_robotics_toolbox as rox

    T = rox.Transform(np.eye(3), [1, 2, 3])
    robot = rox.Robot(np.eye(3)[:, :2], np.zeros((3, 3)), [0, 0])
    return rox, T, robot


def test_rox_writes_blocked():
    mod = _get_test_module("rox.py.test")
    _, T, robot = _rox_values()
    with pytest.raises(TypeError):
        mod["transform_set_attr"](T)
    with pytest.raises(TypeError):
        mod["robot_set_attr"](robot)
    np.testing.assert_allclose(T.p, [1, 2, 3])


@pytest.mark.parametrize("name", ["toH", "__dict__", "__class__", "_ignore", "frobnicate"])
def test_rox_transform_attrs_blocked(name):
    mod = _get_test_module("rox.py.test")
    _, T, _ = _rox_values()
    with pytest.raises(AttributeError):
        mod["get_attr"](T, name)


def test_rox_index_and_order_blocked():
    mod = _get_test_module("rox.py.test")
    _, T, _ = _rox_values()
    with pytest.raises(TypeError):
        mod["index"](T)
    with pytest.raises(TypeError):
        mod["less_than"](T, T)


@pytest.mark.parametrize(
    "name", ["general_robotics_toolbox", "np", "random_R", "apply_robot_aux_transforms", "sys", "math", "_ignore"]
)
def test_rox_namespace_blocked(name):
    mod = _get_test_module("rox.py.test")
    with pytest.raises(AttributeError):
        mod["rox_name"](name)
