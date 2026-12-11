from RestrictedPython.Guards import (
    safe_builtins as safe_builtins_zope,
    guarded_iter_unpack_sequence,
    guarded_unpack_sequence,
)
from RestrictedPython.Utilities import utility_builtins
import copy
import builtins
import math
import random
import string
from . import numpy_guards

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


class PyriGuards:
    def __init__(self):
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
        self.safe_builtins["np"] = numpy_guards.SandboxNumpy()
        self.safe_builtins["__import__"] = numpy_guards.numpy_internal_import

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

    def _numpy_write_wrapper(self):
        # numpy arrays allow item assignment only. numpy enforces bounds, read-only views and dtype casting.
        # Attribute assignment (strides, shape, dtype, ...) and item deletion are denied.
        def _deny(error_msg):
            def handler(self1, *args):
                raise TypeError(error_msg)

            return handler

        class NumpyWrapper(object):
            def __init__(self, ob):
                self.__dict__["ob"] = ob

            def __setitem__(self, index, value):
                self.__dict__["ob"][index] = value

            __delitem__ = _deny("numpy arrays do not support item deletion")

            __setattr__ = _deny("numpy array attributes may not be assigned")

            __delattr__ = _deny("numpy array attributes may not be deleted")

        return NumpyWrapper

    # Taken from RestrictedPython _full_write_guard, modified for use here
    def full_write_guard(self):
        # Nested scope abuse!
        # safetypes and Wrapper variables are used by guard()
        Wrapper = self._write_wrapper()
        NumpyWrapper = self._numpy_write_wrapper()

        def guard(ob):
            if self._is_safe(ob):
                return ob
            if numpy_guards.is_numpy_array(ob):
                return NumpyWrapper(ob)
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

        if numpy_guards.is_numpy_value(ob):
            return numpy_guards.numpy_hasattr(ob, name)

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

        if numpy_guards.is_numpy_value(ob):
            return numpy_guards.numpy_getattr(ob, name, default)

        try:
            f = getattr(ob, "_pyri_getattr_")
        except AttributeError:
            raise TypeError("attribute-less object (get)")

        return f(name, default)

    def guarded_getitem(self, ob, index):
        if self._is_safe(ob) or numpy_guards.is_numpy_value(ob):
            return ob[index]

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
        if self._is_safe(ob) or numpy_guards.is_numpy_value(ob):
            return ob
        if hasattr(ob, "_pyri_compare_op_"):
            return ob
        raise TypeError("object does not support compare operators")

    def check_binary_op_allowed(self, ob):
        if self._is_safe(ob) or numpy_guards.is_numpy_value(ob):
            return ob
        if hasattr(ob, "_pyri_binary_op_"):
            return ob
        raise TypeError("object does not support binary operators")

    def check_bool_op_allowed(self, ob):
        if self._is_safe(ob) or numpy_guards.is_numpy_value(ob):
            return ob
        if hasattr(ob, "_pyri_bool_op_"):
            return ob
        raise TypeError("object does not support boolean operators")

    def check_compare_allowed(self, ob):
        if self._is_safe(ob) or numpy_guards.is_numpy_value(ob):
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
