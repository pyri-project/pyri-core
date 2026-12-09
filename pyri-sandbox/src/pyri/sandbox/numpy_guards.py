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

import builtins
import numpy as np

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


def numpy_internal_import(name, globals=None, locals=None, fromlist=(), level=0):
    """
    ``__import__`` for the sandbox builtins

    numpy's C code imports helper modules lazily (for example ``numpy._core._methods`` for ``ndarray.mean()`` and
    ``numpy._core.arrayprint`` for ``str(array)``). CPython resolves those imports with the ``__import__`` in the
    builtins of the calling frame, which is the sandbox. Sandbox code itself can't reach this function: import
    statements are rejected by the transformer, and names starting with "_" are rejected everywhere.
    """
    if level == 0 and (name == "numpy" or name.startswith("numpy.")):
        return builtins.__import__(name, globals, locals, fromlist, level)
    raise ImportError("import is not allowed in the PyRI sandbox")


def _plain_tuple_result(f):
    # numpy 2 returns namedtuples (EigResult, SVDResult, ...) from linalg. Convert them to plain tuples so the
    # sandbox can index them.
    def wrapper(*args, **kwargs):
        res = f(*args, **kwargs)
        if isinstance(res, tuple) and type(res) is not tuple:
            return tuple(res)
        return res

    wrapper.__name__ = getattr(f, "__name__", "wrapper")
    wrapper.__doc__ = getattr(f, "__doc__", None)
    return wrapper


class _SandboxNamespace:
    """Read-only proxy that exposes only allowlisted names of a module"""

    def __init__(self, prefix, module, names, wrap=None, extra=None):
        self.__prefix = prefix
        self.__module = module
        self.__names = names
        self.__wrap = wrap
        self.__extra = dict(extra or {})

    def _pyri_getattr_(self, name, default=None):
        if name in self.__extra:
            return self.__extra[name]
        if name not in self.__names:
            raise AttributeError(
                '"{prefix}.{name}" is not allowed in the PyRI sandbox'.format(prefix=self.__prefix, name=name)
            )
        val = getattr(self.__module, name)
        if self.__wrap is not None:
            val = self.__wrap(val)
        return val

    def __repr__(self):
        return "<PyRI sandbox namespace {prefix}>".format(prefix=self.__prefix)


class SandboxNumpy(_SandboxNamespace):
    """The ``np`` global available to sandbox code"""

    def __init__(self):
        linalg = _SandboxNamespace("np.linalg", np.linalg, LINALG_NAMES, wrap=_plain_tuple_result)
        random = _SandboxNamespace("np.random", np.random, RANDOM_NAMES)
        super().__init__("np", np, NUMPY_NAMES, extra={"linalg": linalg, "random": random})
