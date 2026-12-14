from RestrictedPython.Guards import (
    safe_builtins as safe_builtins_zope,
    guarded_iter_unpack_sequence,
    guarded_unpack_sequence,
)
from RestrictedPython.Utilities import utility_builtins
import copy
import builtins
import functools
import logging
import math
import random
import string
from typing import List, Optional
from pyri.plugins.sandbox_guards import PyriSandboxGuardsPluginFactory, get_sandbox_guards_plugin_factories

_log = logging.getLogger("pyri.sandbox.guards")

# TODO: Do implicit conversions and iterators need to be guarded? Currently unguarded

# Builtins that are unsafe for use on an untrusted user on a server
# but are necessary for robotics software

_pyri_safe_names = [
    "dict",
    "iter",
    "list",
    "max",
    "min",
    "sum",
    "all",
    "any",
    "bytearray",
    "bytes",
    # RestrictedPython 9 removed these from its safe builtins because they iterate in C, bypassing the _getiter_
    # guard. PyRI does not restrict iteration (see guarded_getiter), so they are safe to keep for user programs.
    "sorted",
    "tuple",
    "zip",
]


@functools.lru_cache(maxsize=None)
def _installed_guard_factories():
    # Guard plugins are installed packages, so they don't change while the process runs
    return tuple(get_sandbox_guards_plugin_factories())


def make_internal_import(prefixes):
    """
    ``__import__`` for the sandbox builtins

    C code in extension modules imports helper modules lazily (for example numpy imports ``numpy._core._methods``
    for ``ndarray.mean()``). CPython resolves those imports with the ``__import__`` in the builtins of the calling
    frame, which is the sandbox. Only the modules under the guard plugins' prefixes are allowed. Sandbox code itself
    can't reach this function: import statements are rejected by the transformer, and names starting with "_" are
    rejected everywhere.
    """
    prefixes = tuple(prefixes)

    def internal_import(name, globals=None, locals=None, fromlist=(), level=0):
        if level == 0 and any(name == p or name.startswith(p + ".") for p in prefixes):
            return builtins.__import__(name, globals, locals, fromlist, level)
        raise ImportError("import is not allowed in the PyRI sandbox")

    return internal_import


class PyriGuards:
    def __init__(self, guard_factories: Optional[List[PyriSandboxGuardsPluginFactory]] = None):
        """guard_factories: the sandbox guard plugins to use, default the installed ones"""
        self.safe_builtins = copy.deepcopy(safe_builtins_zope)

        for name in _pyri_safe_names:
            self.safe_builtins[name] = getattr(builtins, name)

        self.safe_builtins.update(utility_builtins)
        del self.safe_builtins["whrandom"]
        del self.safe_builtins["same_type"]
        del self.safe_builtins["test"]
        del self.safe_builtins["reorder"]
        # Exceptions that are not Exception subclasses: catching them could swallow the sandbox's stop. The
        # restricting transformer refuses them in except clauses; removing them here also blocks aliases.
        for name in ("BaseException", "GeneratorExit", "KeyboardInterrupt", "SystemExit"):
            self.safe_builtins.pop(name, None)

        self.safe_builtins["setattr"] = self.guarded_setattr
        self.safe_builtins["delattr"] = self.guarded_delattr
        self.safe_builtins["_getattr_"] = self.guarded_getattr
        self.safe_builtins["getattr"] = self.guarded_getattr
        self.safe_builtins["hasattr"] = self.guarded_hasattr
        self.safe_builtins["_getitem_"] = self.guarded_getitem
        self.safe_builtins["_getiter_"] = self.guarded_getiter
        self.safe_builtins["_write_"] = self.full_write_guard()
        self.safe_builtins["_check_return_"] = self.check_return
        self.safe_builtins["_check_unary_op_allowed_"] = self.check_unary_op_allowed
        self.safe_builtins["_check_binary_op_allowed_"] = self.check_binary_op_allowed
        self.safe_builtins["_check_bool_op_allowed_"] = self.check_bool_op_allowed
        self.safe_builtins["_check_compare_allowed_"] = self.check_compare_allowed
        self.safe_builtins["_iter_unpack_sequence_"] = guarded_iter_unpack_sequence
        self.safe_builtins["_unpack_sequence_"] = guarded_unpack_sequence
        del self.safe_builtins["__build_class__"]

        if guard_factories is None:
            guard_factories = _installed_guard_factories()
        self.value_guards = []
        import_prefixes = []
        global_sources = dict()
        for factory in guard_factories:
            plugin_name = factory.get_plugin_name()
            for name, value in factory.get_sandbox_globals().items():
                if name.startswith("_") or name in self.safe_builtins:
                    source = global_sources.get(name, "the sandbox")
                    _log.warning(
                        "Sandbox guard plugin %r provides global %r, which is reserved or already provided by %s: "
                        "ignoring it",
                        plugin_name,
                        name,
                        source,
                    )
                    continue
                self.safe_builtins[name] = value
                global_sources[name] = repr(plugin_name)
            self.value_guards.extend(factory.get_value_guards())
            import_prefixes.extend(factory.get_internal_import_prefixes())
        self.safe_builtins["__import__"] = make_internal_import(import_prefixes)

        self.safetypes = {
            dict,
            list,
            int,
            float,
            complex,
            str,
            set,
            frozenset,
            bool,
            bytes,
            bytearray,
            tuple,
            math,
            random,
            string,
        }

    def _value_guard(self, ob):
        """The guard plugin value guard that handles ob, or None"""
        for g in self.value_guards:
            if g.matches(ob):
                return g
        return None

    def _is_safe(self, ob):
        # Don't bother wrapping simple types, or objects that claim to
        # handle their own write security.
        # Use identity for the type/module check: "ob in safetypes" hashes ob, which fails for unhashable objects
        # and calls untrusted __eq__/__hash__ implementations.
        return (
            ob is None
            or type(ob) in self.safetypes
            or any(ob is t for t in self.safetypes)
            or hasattr(ob, "_pyri_object")
        )

    # Taken from RestrictedPython _full_write_guard, modified for use here
    def _write_wrapper(self):
        # Construct the write wrapper class
        def _handler(secattr, error_msg):
            # Make a class method.
            def handler(self1, *args):
                try:
                    f = getattr(self1.ob, secattr)
                except AttributeError:
                    raise TypeError(error_msg)
                f(*args)

            return handler

        class Wrapper(object):
            def __init__(self, ob):
                self.__dict__["ob"] = ob

            __setitem__ = _handler("_pyri_setitem_", "object does not support item or slice assignment")

            __delitem__ = _handler("_pyri_delitem_", "object does not support item or slice assignment")

            __setattr__ = _handler("_pyri_setattr_", "attribute-less object (assign or del)")

            __delattr__ = _handler("_pyri_delattr_", "attribute-less object (assign or del)")

        return Wrapper

    # Taken from RestrictedPython _full_write_guard, modified for use here
    def full_write_guard(self):
        # Nested scope abuse!
        # safetypes and Wrapper variables are used by guard()
        Wrapper = self._write_wrapper()

        def guard(ob):
            if self._is_safe(ob):
                return ob
            g = self._value_guard(ob)
            if g is not None:
                w = g.write_wrapper(ob)
                if w is not None:
                    return w
            # Hand the object to the Wrapper instance, then return the instance.
            return Wrapper(ob)

        return guard

    def guarded_setattr(self, object, name, value):
        if name.startswith("_"):
            raise AttributeError('"{name}" is an invalid attribute name because it starts with "_"'.format(name=name))
        setattr(self.full_write_guard()(object), name, value)

    def guarded_delattr(self, object, name):
        if name.startswith("_"):
            raise AttributeError('"{name}" is an invalid attribute name because it starts with "_"'.format(name=name))
        delattr(self.full_write_guard()(object), name)

    def guarded_hasattr(self, ob, name, hasattr=hasattr):
        """Getattr implementation which prevents using format on string objects.
        format() is considered harmful:
        http://lucumr.pocoo.org/2016/12/29/careful-with-str-format/
        """
        if isinstance(ob, str) and name == "format":
            raise NotImplementedError("Using format() on a %s is not safe." % ob.__class__.__name__)
        if name.startswith("_"):
            raise AttributeError('"{name}" is an invalid attribute name because it starts with "_"'.format(name=name))

        if self._is_safe(ob):
            return hasattr(ob, name)

        g = self._value_guard(ob)
        if g is not None:
            return g.hasattr(ob, name)

        try:
            f = getattr(ob, "_pyri_getattr_")
        except AttributeError:
            return False
        try:
            f(name)
            return True
        except AttributeError:
            return False

    def guarded_getattr(self, ob, name, default=None, getattr=getattr):
        """Getattr implementation which prevents using format on string objects.
        format() is considered harmful:
        http://lucumr.pocoo.org/2016/12/29/careful-with-str-format/
        """
        if isinstance(ob, str) and name == "format":
            raise NotImplementedError("Using format() on a %s is not safe." % ob.__class__.__name__)
        if name.startswith("_"):
            raise AttributeError('"{name}" is an invalid attribute name because it starts with "_"'.format(name=name))

        if self._is_safe(ob):
            return getattr(ob, name, default)

        g = self._value_guard(ob)
        if g is not None:
            return g.getattr(ob, name, default)

        try:
            f = getattr(ob, "_pyri_getattr_")
        except AttributeError:
            raise TypeError("attribute-less object (get)")

        return f(name, default)

    def guarded_getitem(self, ob, index):
        if self._is_safe(ob):
            return ob[index]

        g = self._value_guard(ob)
        if g is not None:
            return g.getitem(ob, index)

        try:
            f = getattr(ob, "_pyri_getitem_")
        except AttributeError:
            raise TypeError("attribute-less object (get)")

        return f(index)

    def guarded_getiter(self, ob):
        # No retrictions
        return ob

    def check_return(self, val):
        return val

    def check_unary_op_allowed(self, ob):
        if self._is_safe(ob):
            return ob
        g = self._value_guard(ob)
        if g is not None and g.allow_unary_op:
            return ob
        if hasattr(ob, "_pyri_compare_op_"):
            return ob
        raise TypeError("object does not support compare operators")

    def check_binary_op_allowed(self, ob):
        if self._is_safe(ob):
            return ob
        g = self._value_guard(ob)
        if g is not None and g.allow_binary_op:
            return ob
        if hasattr(ob, "_pyri_binary_op_"):
            return ob
        raise TypeError("object does not support binary operators")

    def check_bool_op_allowed(self, ob):
        if self._is_safe(ob):
            return ob
        g = self._value_guard(ob)
        if g is not None and g.allow_bool_op:
            return ob
        if hasattr(ob, "_pyri_bool_op_"):
            return ob
        raise TypeError("object does not support boolean operators")

    def check_compare_allowed(self, ob):
        if self._is_safe(ob):
            return ob
        g = self._value_guard(ob)
        if g is not None and g.allow_compare:
            return ob
        if hasattr(ob, "_pyri_compare_op_"):
            return ob
        raise TypeError("object does not support compare")


def get_pyri_bultins():
    guards = PyriGuards()
    return guards.safe_builtins


def get_assign_name_guard(protected_names):
    def _check_assign_name(name):
        if name in protected_names:
            raise AssertionError("Attempt to overwrite reserved name {0}".format(name))

    return _check_assign_name


def append_assign_name_guard(builtins_, extra_protected_names):

    names = []
    for n in builtins_.keys():
        if not n.startswith("_"):
            names.append(n)

    names.extend(extra_protected_names)
    builtins_["_check_assign_name_"] = get_assign_name_guard(names)
    return builtins_


def get_pyri_builtins_with_name_guard(extra_protected_names=()):
    builtins_ = get_pyri_bultins()
    return append_assign_name_guard(builtins_, extra_protected_names)
