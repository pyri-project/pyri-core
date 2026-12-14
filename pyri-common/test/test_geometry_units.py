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


def test_joint_pose_get_round_trip():
    joints = sf.geometry_joint_pose_new("0, 90, -45, 0, 30, 0", "degrees")
    np.testing.assert_allclose(sf.geometry_joint_pose_get(joints, "degrees"), [0, 90, -45, 0, 30, 0], atol=1e-12)
    np.testing.assert_allclose(sf.geometry_joint_pose_get(joints, "radians"), joints)


def test_joint_pose_get_invalid():
    with pytest.raises(AssertionError, match="Invalid angle units"):
        sf.geometry_joint_pose_get([0.0, 1.0], "gradians")


@pytest.mark.parametrize("translation_units", ["meters", "millimeters"])
@pytest.mark.parametrize("rotation_units", ["degrees", "radians"])
def test_pose_component_get_with_units_round_trip(sandbox_node, translation_units, rotation_units):
    values = {"X": 100.0, "Y": -200.0, "Z": 300.0, "R_R": 30.0, "R_P": -20.0, "R_Y": 45.0}
    if translation_units == "meters":
        values.update(X=0.1, Y=-0.2, Z=0.3)
    if rotation_units == "radians":
        values.update(R_R=0.5, R_P=-0.3, R_Y=0.7)
    pose = sf.geometry_pose_new_with_units(*values.values(), translation_units, rotation_units)
    for c, v in values.items():
        assert sf.geometry_pose_component_get_with_units(pose, c, translation_units, rotation_units) == pytest.approx(
            v
        ), c


def test_pose_component_get_with_units_invalid(sandbox_node):
    pose = sf.geometry_pose_new(0.1, 0.2, 0.3, 0, 0, 0)
    with pytest.raises(AssertionError, match="Invalid translation units"):
        sf.geometry_pose_component_get_with_units(pose, "X", "inches", "degrees")
    with pytest.raises(AssertionError, match="Invalid pose component"):
        sf.geometry_pose_component_get_with_units(pose, "W", "meters", "degrees")


def test_pose_transform_round_trip(sandbox_node):
    import general_robotics_toolbox as rox

    pose = sf.geometry_pose_new(0.1, 0.2, 0.3, 0.4, -0.5, 0.6)
    T = sf.geometry_pose_to_transform(pose)
    assert type(T) is rox.Transform
    np.testing.assert_allclose(T.p, [0.1, 0.2, 0.3])
    np.testing.assert_allclose(T.R, rox.rpy2R([0.4, -0.5, 0.6]), atol=1e-12)
    pose2 = sf.geometry_transform_to_pose(T * T.inv() * T)
    T2 = sf.geometry_pose_to_transform(pose2)
    assert T2.isclose(T)


def test_transform_to_pose_rejects_other_types(sandbox_node):
    with pytest.raises(AssertionError, match="rox.Transform"):
        sf.geometry_transform_to_pose([0, 0, 0])


# Rotation and pose functions over rox


def test_rotation_conversions():
    import general_robotics_toolbox as rox

    R = sf.geometry_rotation_matrix([0, 0, 2], np.pi / 2)
    np.testing.assert_allclose(R, [[0, -1, 0], [1, 0, 0], [0, 0, 1]], atol=1e-12)
    rpy = [0.3, -0.2, 1.1]
    R = sf.geometry_rpy_to_rotation(rpy)
    np.testing.assert_allclose(sf.geometry_rotation_to_rpy(R), rpy)
    q = sf.geometry_rotation_to_quaternion(R)
    np.testing.assert_allclose(sf.geometry_quaternion_to_rotation(2 * q), R, atol=1e-12)
    np.testing.assert_allclose(sf.geometry_quaternion_to_rotation([1, 0, 0, 0]), np.eye(3))
    v = sf.geometry_rotation_to_rotation_vector(R)
    np.testing.assert_allclose(sf.geometry_rotation_vector_to_rotation(v), R, atol=1e-12)
    np.testing.assert_allclose(sf.geometry_rotation_vector_to_rotation([0, 0, 0]), np.eye(3))
    np.testing.assert_allclose(sf.geometry_rotation_to_rotation_vector(rox.rot([1, 0, 0], 0.5)), [0.5, 0, 0])


def test_rotation_argument_checks():
    with pytest.raises(AssertionError, match="axis must not be zero"):
        sf.geometry_rotation_matrix([0, 0, 0], 1)
    with pytest.raises(AssertionError, match="Not a valid rotation matrix"):
        sf.geometry_rotation_to_rpy(2 * np.eye(3))
    with pytest.raises(AssertionError, match="3 x 3"):
        sf.geometry_rotation_to_quaternion(np.eye(4))
    with pytest.raises(AssertionError, match="4 element quaternion"):
        sf.geometry_quaternion_to_rotation([1, 0, 0])


def test_pose_rotation_position_matrix(sandbox_node):
    pose = sf.geometry_pose_new(0.1, 0.2, 0.3, 0.4, -0.5, 0.6)
    R = sf.geometry_pose_get_rotation(pose)
    p = sf.geometry_pose_get_position(pose)
    np.testing.assert_allclose(R, sf.geometry_rpy_to_rotation([0.4, -0.5, 0.6]), atol=1e-12)
    np.testing.assert_allclose(p, [0.1, 0.2, 0.3])
    pose2 = sf.geometry_pose_from_rotation_position(R, p)
    assert sf.geometry_pose_distance(pose, pose2) == pytest.approx(0, abs=1e-12)
    assert sf.geometry_pose_rotation_angle(pose, pose2) == pytest.approx(0, abs=1e-7)
    H = sf.geometry_pose_to_matrix(pose)
    np.testing.assert_allclose(H[0:3, 0:3], R, atol=1e-12)
    np.testing.assert_allclose(H[3], [0, 0, 0, 1])
    np.testing.assert_allclose(sf.geometry_pose_get_position(sf.geometry_matrix_to_pose(H)), p)
    with pytest.raises(AssertionError, match="last row"):
        sf.geometry_matrix_to_pose(np.zeros((4, 4)))


def test_pose_transform_point(sandbox_node):
    pose = sf.geometry_pose_new(1, 2, 3, 0, 0, np.pi / 2)
    np.testing.assert_allclose(sf.geometry_pose_transform_point(pose, [1, 0, 0]), [1, 3, 3], atol=1e-12)


def test_pose_difference_and_interpolate(sandbox_node):
    a = sf.geometry_pose_new(0, 0, 0, 0, 0, 0)
    b = sf.geometry_pose_new(3, 4, 0, 0, 0, np.pi / 2)
    assert sf.geometry_pose_distance(a, b) == pytest.approx(5)
    assert sf.geometry_pose_rotation_angle(a, b) == pytest.approx(np.pi / 2)
    mid = sf.geometry_pose_interpolate(a, b, 0.5)
    np.testing.assert_allclose(sf.geometry_pose_get_position(mid), [1.5, 2, 0], atol=1e-12)
    np.testing.assert_allclose(
        sf.geometry_rotation_to_rpy(sf.geometry_pose_get_rotation(mid)), [0, 0, np.pi / 4], atol=1e-12
    )
    assert sf.geometry_pose_rotation_angle(a, sf.geometry_pose_interpolate(a, b, 0)) == pytest.approx(0, abs=1e-7)
    assert sf.geometry_pose_rotation_angle(b, sf.geometry_pose_interpolate(a, b, 1)) == pytest.approx(0, abs=1e-7)
    # The same pose: no NaN from a zero angle rotation
    same = sf.geometry_pose_interpolate(b, b, 0.3)
    assert sf.geometry_pose_distance(b, same) == pytest.approx(0, abs=1e-12)
    with pytest.raises(AssertionError, match="from 0 to 1"):
        sf.geometry_pose_interpolate(a, b, 1.5)


def test_fit_transform(sandbox_node):
    rng = np.random.default_rng(1)
    pose = sf.geometry_pose_new(0.5, -0.2, 0.3, 0.1, 0.7, -1.2)
    a = rng.uniform(-1, 1, (6, 3))
    b = np.array([sf.geometry_pose_transform_point(pose, p) for p in a])
    fit = sf.geometry_fit_transform(a, b + rng.normal(0, 1e-6, b.shape))
    assert sf.geometry_pose_distance(fit, pose) < 1e-5
    assert sf.geometry_pose_rotation_angle(fit, pose) < 1e-5
    # Mirrored points have no proper rotation fit: the result is still a rotation, not a reflection
    fit = sf.geometry_fit_transform(a, a * [1, 1, -1])
    assert np.linalg.det(sf.geometry_pose_get_rotation(fit)) == pytest.approx(1)
    with pytest.raises(AssertionError, match="in a line"):
        sf.geometry_fit_transform([[0, 0, 0], [1, 0, 0], [2, 0, 0]], [[0, 0, 0], [1, 0, 0], [2, 0, 0]])
    with pytest.raises(AssertionError, match="same number"):
        sf.geometry_fit_transform(a, b[:4])


def test_fit_plane():
    rng = np.random.default_rng(2)
    n = np.array([1.0, 2.0, 2.0]) / 3
    d = 0.5
    # Points on the plane: d * n plus combinations of two directions in the plane
    u = np.cross(n, [1, 0, 0])
    u /= np.linalg.norm(u)
    v = np.cross(n, u)
    pts = np.array([d * n + s * u + t * v for s, t in rng.uniform(-1, 1, (10, 2))])
    plane = sf.geometry_fit_plane(pts + rng.normal(0, 1e-7, pts.shape))
    np.testing.assert_allclose(plane[0:3], n, atol=1e-5)
    assert plane[3] == pytest.approx(d, abs=1e-5)
    with pytest.raises(AssertionError, match="one \\[x, y, z\\] point per row"):
        sf.geometry_fit_plane([1, 2, 3])
