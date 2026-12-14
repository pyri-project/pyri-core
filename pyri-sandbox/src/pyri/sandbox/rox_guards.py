"""
general_robotics_toolbox policy for the PyRI sandbox

Sandbox code may call a curated set of general_robotics_toolbox functions through the ``rox`` global: rotations
(``rot``, ``R2rpy``, ``q2R``, ...), quaternions, subproblems, forward kinematics, Jacobians and inverse kinematics.
``rox.Transform`` and ``rox.Robot`` values can be created, read, multiplied and compared, but not modified.

All checks are allowlists. A name that is not listed here is not available in the sandbox.
"""

import logging
from pyri.plugins.sandbox_guards import (
    PyriSandboxGuardsPluginFactory,
    PyriSandboxValueGuard,
    SandboxNamespace,
    plain_tuple_result,
)

try:
    import general_robotics_toolbox as rox
except ImportError:
    rox = None

ROX_NAMES = frozenset(
    [
        # Rotations and quaternions
        "hat",
        "invhat",
        "rot",
        "R2rot",
        "screw_matrix",
        "q2R",
        "R2q",
        "q2rot",
        "rot2q",
        "quatcomplement",
        "quatproduct",
        "quatjacobian",
        "rpy2R",
        "R2rpy",
        "slerp",
        # Transforms
        "Transform",
        "identity_transform",
        # Kinematics
        "Robot",
        "fwdkin",
        "robotjacobian",
        "subproblem0",
        "subproblem1",
        "subproblem2",
        "subproblem3",
        "subproblem4",
        "iterative_invkin",
        "robot6_sphericalwrist_invkin",
        "ur_invkin",
        "equivalent_configurations",
    ]
)

TRANSFORM_ATTRS = frozenset(["R", "p", "parent_frame_id", "child_frame_id", "inv", "isclose"])

ROBOT_ATTRS = frozenset(
    [
        "H",
        "P",
        "joint_type",
        "joint_lower_limit",
        "joint_upper_limit",
        "joint_vel_limit",
        "joint_acc_limit",
        "M",
        "R_tool",
        "p_tool",
        "joint_names",
        "root_link_name",
        "tip_link_name",
        "T_flange",
        "T_base",
    ]
)


class RoxValueGuard(PyriSandboxValueGuard):
    """rox.Transform and rox.Robot: read-only attributes, Transform multiplication and comparison"""

    allow_binary_op = True
    allow_compare = True

    def matches(self, ob):
        t = type(ob)
        return t is rox.Transform or t is rox.Robot

    def _allowed_names(self, ob):
        if type(ob) is rox.Transform:
            return TRANSFORM_ATTRS
        return ROBOT_ATTRS

    def hasattr(self, ob, name):
        return name in self._allowed_names(ob) and hasattr(ob, name)

    def getattr(self, ob, name, default=None):
        if name not in self._allowed_names(ob):
            return super().getattr(ob, name, default)
        return getattr(ob, name, default)


class RoxGuardsPluginFactory(PyriSandboxGuardsPluginFactory):
    def get_plugin_name(self):
        return "pyri-sandbox-rox"

    def get_sandbox_globals(self):
        if rox is None:
            return {}
        return {"rox": SandboxNamespace("rox", rox, ROX_NAMES, wrap=plain_tuple_result)}

    def get_value_guards(self):
        if rox is None:
            return []
        return [RoxValueGuard()]


def get_sandbox_guards_factory():
    if rox is None:
        logging.getLogger("pyri.sandbox").warning(
            "general_robotics_toolbox is not installed: the rox global is not available in the sandbox"
        )
    return RoxGuardsPluginFactory()
