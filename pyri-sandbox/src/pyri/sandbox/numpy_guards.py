"""
numpy policy for the PyRI sandbox

Sandbox code may use numpy arrays, scalars and dtypes for normal math and indexing, and may call a curated set of
numpy functions through the ``np`` global (including ``np.linalg`` and ``np.random``). Everything that exposes raw
memory is blocked: buffer and pointer attributes (``data``, ``ctypes``, ``base``, ``flags``,
``Generator.bit_generator``), memory reinterpretation (``view``, ``getfield``, ``as_strided``, ``frombuffer``,
``ndarray(buffer=...)``), layout assignment (``strides``, ``shape``, ``dtype``), uninitialized memory (``empty``),
file I/O and global numpy state (``seterr``, ``np.random.seed``).

All checks are allowlists. A name that is not listed here is not available in the sandbox.
"""

import numpy as np
from pyri.plugins.sandbox_guards import (
    PyriSandboxGuardsPluginFactory,
    PyriSandboxValueGuard,
    SandboxNamespace,
    plain_tuple_result,
)

ARRAY_ATTRS = frozenset(["shape", "ndim", "size", "dtype", "T", "real", "imag", "itemsize", "nbytes"])

ARRAY_METHODS = frozenset(
    [
        "all",
        "any",
        "argmax",
        "argmin",
        "argsort",
        "astype",
        "clip",
        "conj",
        "conjugate",
        "copy",
        "cumprod",
        "cumsum",
        "diagonal",
        "dot",
        "fill",
        "flatten",
        "item",
        "max",
        "mean",
        "min",
        "nonzero",
        "prod",
        "ravel",
        "repeat",
        "reshape",
        "round",
        "searchsorted",
        "sort",
        "squeeze",
        "std",
        "sum",
        "swapaxes",
        "take",
        "tolist",
        "trace",
        "transpose",
        "var",
    ]
)

SCALAR_ATTRS = frozenset(["real", "imag", "dtype", "item", "tolist", "conjugate", "round"])

DTYPE_ATTRS = frozenset(["name", "kind", "itemsize", "char"])

NUMPY_NAMES = frozenset(
    [
        # Creation
        "array",
        "asarray",
        "zeros",
        "ones",
        "full",
        "eye",
        "identity",
        "arange",
        "linspace",
        "zeros_like",
        "ones_like",
        "full_like",
        "copy",
        "meshgrid",
        # Shape manipulation
        "concatenate",
        "stack",
        "hstack",
        "vstack",
        "column_stack",
        "reshape",
        "transpose",
        "squeeze",
        "expand_dims",
        "flip",
        "roll",
        "tile",
        "repeat",
        "broadcast_to",
        # Math
        "abs",
        "absolute",
        "sign",
        "sqrt",
        "square",
        "exp",
        "log",
        "log10",
        "log2",
        "sin",
        "cos",
        "tan",
        "arcsin",
        "arccos",
        "arctan",
        "arctan2",
        "sinh",
        "cosh",
        "tanh",
        "deg2rad",
        "rad2deg",
        "degrees",
        "radians",
        "hypot",
        "floor",
        "ceil",
        "round",
        "rint",
        "mod",
        "minimum",
        "maximum",
        "add",
        "subtract",
        "multiply",
        "divide",
        "power",
        "dot",
        "vdot",
        "inner",
        "outer",
        "cross",
        "matmul",
        "tensordot",
        "where",
        "clip",
        "interp",
        "polyval",
        "diff",
        # Reductions and tests
        "sum",
        "prod",
        "mean",
        "median",
        "std",
        "var",
        "min",
        "max",
        "amin",
        "amax",
        "argmin",
        "argmax",
        "argsort",
        "sort",
        "cumsum",
        "cumprod",
        "all",
        "any",
        "allclose",
        "isclose",
        "isnan",
        "isinf",
        "isfinite",
        "array_equal",
        "nonzero",
        "count_nonzero",
        "unique",
        "diag",
        "trace",
        "unravel_index",
        # Constants and dtypes
        "pi",
        "e",
        "inf",
        "nan",
        "newaxis",
        "float64",
        "float32",
        "int64",
        "int32",
        "uint8",
        "bool_",
        "complex128",
    ]
)

LINALG_NAMES = frozenset(
    [
        "norm",
        "inv",
        "pinv",
        "det",
        "solve",
        "lstsq",
        "eig",
        "eigh",
        "eigvals",
        "svd",
        "qr",
        "cholesky",
        "matrix_rank",
        "cond",
        "matrix_power",
    ]
)

# np.random: a seeded Generator is the recommended API. The legacy module-level functions use numpy's global
# RandomState; they are allowed for convenience, but the global state setters (seed, set_state) are not, because
# that state is shared with plugin code.
RANDOM_NAMES = frozenset(
    [
        "default_rng",
        "random",
        "rand",
        "randn",
        "randint",
        "uniform",
        "normal",
        "standard_normal",
        "choice",
        "shuffle",
        "permutation",
    ]
)

# Generator.bit_generator is deliberately excluded: it exposes ctypes/cffi pointers to the generator state and a
# writable state property.
GENERATOR_METHODS = frozenset(
    [
        "random",
        "integers",
        "uniform",
        "normal",
        "standard_normal",
        "exponential",
        "poisson",
        "binomial",
        "triangular",
        "multivariate_normal",
        "choice",
        "shuffle",
        "permutation",
        "permuted",
    ]
)

_SCALAR_TYPES = (np.number, np.bool_, np.str_, np.dtype)


def is_numpy_array(ob):
    """Plain ndarray (no subclasses) without object elements"""
    return type(ob) is np.ndarray and not ob.dtype.hasobject


def is_numpy_value(ob):
    """True for numpy values the sandbox may operate on directly"""
    if type(ob) is np.ndarray:
        return not ob.dtype.hasobject
    return type(ob) is np.random.Generator or isinstance(ob, _SCALAR_TYPES)


def _not_allowed(ob, name):
    return AttributeError(
        '"{name}" is not allowed on {type_name} in the PyRI sandbox'.format(name=name, type_name=type(ob).__name__)
    )


def _allowed_names(ob):
    if type(ob) is np.ndarray:
        return ARRAY_ATTRS | ARRAY_METHODS
    if isinstance(ob, np.dtype):
        return DTYPE_ATTRS
    if type(ob) is np.random.Generator:
        return GENERATOR_METHODS
    return SCALAR_ATTRS


def numpy_hasattr(ob, name):
    return name in _allowed_names(ob) and hasattr(ob, name)


def numpy_getattr(ob, name, default=None):
    if name not in _allowed_names(ob):
        raise _not_allowed(ob, name)
    return getattr(ob, name, default)


class NumpyWrapper:
    """Write wrapper for numpy arrays: item assignment only. numpy enforces bounds, read-only views and dtype casting.
    Attribute assignment (strides, shape, dtype, ...) and item deletion are denied."""

    def __init__(self, ob):
        self.__dict__["ob"] = ob

    def __setitem__(self, index, value):
        self.__dict__["ob"][index] = value

    def __delitem__(self, index):
        raise TypeError("numpy arrays do not support item deletion")

    def __setattr__(self, name, value):
        raise TypeError("numpy array attributes may not be assigned")

    def __delattr__(self, name):
        raise TypeError("numpy array attributes may not be deleted")


class NumpyValueGuard(PyriSandboxValueGuard):
    """Arrays (without object elements), scalars, dtypes and random Generators"""

    allow_unary_op = True
    allow_binary_op = True
    allow_bool_op = True
    allow_compare = True

    def matches(self, ob):
        return is_numpy_value(ob)

    def hasattr(self, ob, name):
        return numpy_hasattr(ob, name)

    def getattr(self, ob, name, default=None):
        return numpy_getattr(ob, name, default)

    def getitem(self, ob, index):
        return ob[index]

    def write_wrapper(self, ob):
        if is_numpy_array(ob):
            return NumpyWrapper(ob)
        return None


class SandboxNumpy(SandboxNamespace):
    """The ``np`` global available to sandbox code"""

    def __init__(self):
        linalg = SandboxNamespace("np.linalg", np.linalg, LINALG_NAMES, wrap=plain_tuple_result)
        random = SandboxNamespace("np.random", np.random, RANDOM_NAMES)
        super().__init__("np", np, NUMPY_NAMES, extra={"linalg": linalg, "random": random})


class NumpyGuardsPluginFactory(PyriSandboxGuardsPluginFactory):
    def get_plugin_name(self):
        return "pyri-sandbox-numpy"

    def get_sandbox_globals(self):
        return {"np": SandboxNumpy()}

    def get_value_guards(self):
        return [NumpyValueGuard()]

    def get_internal_import_prefixes(self):
        # numpy's C code imports helper modules lazily (for example numpy._core._methods for ndarray.mean() and
        # numpy._core.arrayprint for str(array)), using the __import__ of the sandbox builtins
        return ["numpy"]


def get_sandbox_guards_factory():
    return NumpyGuardsPluginFactory()
