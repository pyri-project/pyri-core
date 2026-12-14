"""Sandbox guard plugins: extra globals and value types for sandbox code.

The PyRI sandbox only lets user code touch types it knows are safe. A guard plugin (entry point group
``pyri.plugins.sandbox_guards``) widens that set:

* ``get_sandbox_globals()`` adds global names, usually a :class:`SandboxNamespace` that exposes an allowlisted part of a
  module (``np``, ``rox``)
* ``get_value_guards()`` adds :class:`PyriSandboxValueGuard` objects. Each one decides which attributes, items and
  operators sandbox code may use on a family of foreign values (numpy arrays, rox transforms)
* ``get_internal_import_prefixes()`` lists modules that C code may import lazily while sandbox code runs (see
  ``make_internal_import`` in pyri.sandbox.guards)

Guard plugins are trusted code, at the same level as sandbox function plugins: whatever they allow, sandbox code can
reach. Use allowlists, and never expose attributes that reach raw memory, files, modules or interpreter internals.
"""

from typing import Any, Callable, Dict, List, Optional
from . import util as plugin_util


class PyriSandboxValueGuard:
    """Access policy for one family of foreign value types. The defaults deny everything."""

    # Operators sandbox code may apply to matching values
    allow_unary_op = False
    allow_binary_op = False
    allow_bool_op = False
    allow_compare = False

    def matches(self, ob) -> bool:
        """True if this guard handles ob. Match exact types (type(ob) is ...), not subclasses, unless every subclass
        is known to be safe."""
        return False

    def hasattr(self, ob, name: str) -> bool:
        return False

    def getattr(self, ob, name: str, default=None):
        """The attribute, or AttributeError if it is not allowed. Names starting with "_" never reach a guard."""
        raise AttributeError(
            '"{name}" is not allowed on {type_name} in the PyRI sandbox'.format(name=name, type_name=type(ob).__name__)
        )

    def getitem(self, ob, index):
        raise TypeError("{type_name} does not support indexing in the PyRI sandbox".format(type_name=type(ob).__name__))

    def write_wrapper(self, ob) -> Optional[Any]:
        """An object whose __setitem__, __delitem__, __setattr__ and __delattr__ apply the allowed writes to ob, or None
        to deny all writes"""
        return None


class PyriSandboxGuardsPluginFactory:
    def __init__(self):
        super().__init__()

    def get_plugin_name(self) -> str:
        return ""

    def get_sandbox_globals(self) -> Dict[str, Any]:
        return {}

    def get_value_guards(self) -> List[PyriSandboxValueGuard]:
        return []

    def get_internal_import_prefixes(self) -> List[str]:
        return []


def get_sandbox_guards_plugin_factories() -> List[PyriSandboxGuardsPluginFactory]:
    return plugin_util.get_plugin_factories("pyri.plugins.sandbox_guards")


def plain_tuple_result(f: Callable) -> Callable:
    """Wrap f so a namedtuple result (numpy 2 EigResult, SVDResult, ...) comes back as a plain tuple, which the
    sandbox can index"""

    def wrapper(*args, **kwargs):
        res = f(*args, **kwargs)
        if isinstance(res, tuple) and type(res) is not tuple:
            return tuple(res)
        return res

    wrapper.__name__ = getattr(f, "__name__", "wrapper")
    wrapper.__doc__ = getattr(f, "__doc__", None)
    return wrapper


class SandboxNamespace:
    """Read-only proxy that exposes only the allowlisted names of a module

    prefix: the name sandbox code uses, for messages (for example "np.linalg")
    wrap: optional function applied to each value before it is returned (for example plain_tuple_result)
    extra: names that map to fixed values (for example nested namespaces)
    """

    def __init__(self, prefix: str, module, names, wrap: Optional[Callable] = None, extra: Optional[dict] = None):
        self.__prefix = prefix
        self.__module = module
        self.__names = frozenset(names)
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
