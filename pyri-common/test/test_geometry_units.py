"""The geometry sandbox functions that take units: geometry_joint_pose_new and geometry_pose_new_with_units"""

import numpy as np
import pytest
import RobotRaconteur as RR
from RobotRaconteurCompanion.StdRobDef import RegisterStdRobDefServiceTypes

from pyri.sandbox_context import PyriSandboxContext
from pyri.sandbox_functions import sandbox_functions as sf


@pytest.fixture
def sandbox_node():
    node = RR.RobotRaconteurNode()
    node.Init()
    RegisterStdRobDefServiceTypes(node)
    old_node = PyriSandboxContext.node
    PyriSandboxContext.node = node
    try:
        yield node
    finally:
        PyriSandboxContext.node = old_node
        node.Shutdown()


def test_joint_pose_new_degrees():
    np.testing.assert_allclose(
        sf.geometry_joint_pose_new("0, 90, -45, 0, 30, 0", "degrees"),
        np.deg2rad([0, 90, -45, 0, 30, 0]),
    )


def test_joint_pose_new_radians_list_and_brackets():
    assert sf.geometry_joint_pose_new("[0.5, -1, 2]", "radians") == [0.5, -1.0, 2.0]
    assert sf.geometry_joint_pose_new([0.5, -1, 2], "RADIANS") == [0.5, -1.0, 2.0]


def test_joint_pose_new_invalid():
    with pytest.raises(AssertionError, match="numbers separated by commas"):
        sf.geometry_joint_pose_new("1, a", "degrees")
    with pytest.raises(AssertionError, match="Invalid angle units"):
        sf.geometry_joint_pose_new("1, 2", "gradians")


@pytest.mark.parametrize(
    "translation_units,rotation_units,args",
    [
        ("meters", "radians", (0.1, 0.2, 0.3, np.pi / 2, 0.1, -0.2)),
        ("millimeters", "degrees", (100, 200, 300, 90, np.rad2deg(0.1), np.rad2deg(-0.2))),
        ("millimeters", "radians", (100, 200, 300, np.pi / 2, 0.1, -0.2)),
        ("meters", "degrees", (0.1, 0.2, 0.3, 90, np.rad2deg(0.1), np.rad2deg(-0.2))),
    ],
)
def test_pose_new_with_units(sandbox_node, translation_units, rotation_units, args):
    pose = sf.geometry_pose_new_with_units(*args, translation_units, rotation_units)
    expected = sf.geometry_pose_new(0.1, 0.2, 0.3, np.pi / 2, 0.1, -0.2)
    for c in ("X", "Y", "Z", "R_R", "R_P", "R_Y"):
        assert sf.geometry_pose_component_get(pose, c) == pytest.approx(sf.geometry_pose_component_get(expected, c)), c


def test_pose_new_with_units_invalid(sandbox_node):
    with pytest.raises(AssertionError, match="Invalid translation units"):
        sf.geometry_pose_new_with_units(1, 2, 3, 0, 0, 0, "inches", "degrees")
    with pytest.raises(AssertionError, match="Invalid rotation units"):
        sf.geometry_pose_new_with_units(1, 2, 3, 0, 0, 0, "meters", "turns")
