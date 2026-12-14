# Geometry Blocks and Sandbox Functions

"Geometry" section in the Blockly toolbox. Provides blocks and functions for geometry computations, with a focus on poses and transforms These functions and blocks are provided by the `pyri-common` package.

## geometry_pose_new

![](figures/blocks/geometry_pose_new.png)

    geometry_pose_new(x, y, z, r_r, r_p, r_y)

Create a new pose using XYZ-RPY format. Units are meters and radians (use
`geometry_degrees_to_radians()` to convert from degrees)

Parameters:

* x (float): X position in meters
* y (float): Y position in meters
* z (float): Z position in meters
* r_r (float): Roll in radians
* r_p (float): Pitch in radians
* r_y (float): Yaw in radians

Return (Pose): Pose named array

## geometry_pose_new_with_units

    geometry_pose_new_with_units(x, y, z, r_r, r_p, r_y, translation_units, rotation_units)

Create a new pose using XYZ-RPY format, with translation in meters or millimeters and roll, pitch and yaw in
degrees or radians. The pose is stored in meters and radians. The block has a dropdown for each of the units.

Parameters:

* x (float): X position
* y (float): Y position
* z (float): Z position
* r_r (float): Roll
* r_p (float): Pitch
* r_y (float): Yaw
* translation_units (str): The units of x, y and z: `meters` or `millimeters`
* rotation_units (str): The units of roll, pitch and yaw: `degrees` or `radians`

Return (Pose): Pose named array

## geometry_joint_pose_new

    geometry_joint_pose_new(joint_position, units)

Create a new joint pose (joint position) from angles in radians or degrees. The result is in radians, the
units robot joint positions use. The block has a text field for the angles and a dropdown for the units.

Parameters:

* joint_position (str or array): The joint angles, as a list or as text separated by commas such as
  `"0, 90, -45, 0, 30, 0"`
* units (str): The units of the angles: `degrees` or `radians`

Return (array): The joint position in radians

## geometry_joint_pose_get

    geometry_joint_pose_get(joint_position, units)

Get the angles of a joint pose (joint position) in degrees or radians. Joint poses are stored in radians. The
block has a dropdown for the units.

Parameters:

* joint_position (array): The joint position in radians, such as a joint pose global or the robot's
  joint position
* units (str): The units to return the angles in: `degrees` or `radians`

Return (array): The joint angles in the selected units

## geometry_pose_component_get_with_units

    geometry_pose_component_get_with_units(pose, component_name, translation_units, rotation_units)

Get an XYZ-RPY component of a pose, with x, y and z in meters or millimeters and roll, pitch and yaw in
degrees or radians. The units that do not apply to the component are not used. The block has a dropdown for
the component and for each of the units.

Parameters:

* pose (Pose): The pose
* component_name (str): The component to get. May be `X`, `Y`, `Z`, `R_R`, `R_P`, or `R_Y`
* translation_units (str): The units of x, y and z: `meters` or `millimeters`
* rotation_units (str): The units of roll, pitch and yaw: `degrees` or `radians`

Return (float): The pose value in the selected units

## geometry_pose_inv

![](figures/blocks/geometry_pose_inv.png)

    geometry_pose_inv(pose)

Invert a pose

Parameters:

pose (Pose): The pose to invert

Return (Pose): The inverted pose

## geometry_pose_multiply

![](figures/blocks/geometry_pose_multiply.png)

    geometry_pose_multiply(pose_a, pose_b)

Multiply one pose with another

Parameters:

* pose_a (Pose): The first pose
* pose_b (Pose): The second pose

Return (Pose): The result of the multiplication

## geometry_pose_component_get

![](figures/blocks/geometry_pose_component_get.png)

    geometry_pose_component_get(pose, component_name)

Get an XYZ-RPY component of a pose, in meters or radians.

Parameters:

* pose (Pose): The pose
* component_name (str): The component to get. May be `X`, `Y`, `Z`, `R_R`, `R_P`, or `R_Y`

Return (float): The pose value, in meters or radians

## geometry_pose_component_set

![](figures/blocks/geometry_pose_component_set.png)

    geometry_pose_component_set(pose, component_name, value)

Set an XYZ-RPY component of a pose. This function does not modify in place.
It returns a new pose.

Parameters:

* pose (Pose): The pose
* component_name (str): The component to get. May be `X`, `Y`, `Z`, `R_R`, `R_P`, or `R_Y`
* value (float): The new pose component value in meters or radians

Return (Pose): The new pose with updated value

## geometry_degrees_to_radians

    geometry_degrees_to_radians(value)

Convert an angle, or a list of angles such as a joint position, from degrees to radians. Joint positions
and pose orientations (RPY) are in radians.

Parameters:

* value (float or array): The angle or angles in degrees

Return (float or array): The angle or angles in radians

## geometry_radians_to_degrees

    geometry_radians_to_degrees(value)

Convert an angle, or a list of angles such as a joint position, from radians to degrees. Joint positions
and pose orientations (RPY) are in radians.

Parameters:

* value (float or array): The angle or angles in radians

Return (float or array): The angle or angles in degrees

## geometry_rotation_matrix

    geometry_rotation_matrix(axis, angle)

Create a rotation matrix for a rotation about an axis

Parameters:

* axis (array): The 3 element rotation axis. It does not need to be a unit vector.
* angle (float): The rotation angle in radians

Return (matrix): The 3 x 3 rotation matrix

## Convert Rotation Matrix

The drop down selects RPY, quaternion or rotation vector:

### geometry_rotation_to_rpy

    geometry_rotation_to_rpy(R)

Convert a rotation matrix to roll, pitch and yaw angles in radians, the same convention that poses use

Parameters:

* R (matrix): The 3 x 3 rotation matrix

Return (array): [roll, pitch, yaw] in radians

### geometry_rotation_to_quaternion

    geometry_rotation_to_quaternion(R)

Convert a rotation matrix to a unit quaternion [w, x, y, z]

Parameters:

* R (matrix): The 3 x 3 rotation matrix

Return (array): The quaternion [w, x, y, z]

### geometry_rotation_to_rotation_vector

    geometry_rotation_to_rotation_vector(R)

Convert a rotation matrix to a rotation vector: the rotation axis scaled by the rotation angle in radians

Parameters:

* R (matrix): The 3 x 3 rotation matrix

Return (array): The 3 element rotation vector

## Rotation Matrix From

The drop down selects RPY, quaternion or rotation vector:

### geometry_rpy_to_rotation

    geometry_rpy_to_rotation(rpy)

Convert roll, pitch and yaw angles in radians to a rotation matrix

Parameters:

* rpy (array): [roll, pitch, yaw] in radians

Return (matrix): The 3 x 3 rotation matrix

### geometry_quaternion_to_rotation

    geometry_quaternion_to_rotation(q)

Convert a quaternion [w, x, y, z] to a rotation matrix. The quaternion is normalized first.

Parameters:

* q (array): The quaternion [w, x, y, z]

Return (matrix): The 3 x 3 rotation matrix

### geometry_rotation_vector_to_rotation

    geometry_rotation_vector_to_rotation(v)

Convert a rotation vector (the rotation axis scaled by the rotation angle in radians) to a rotation matrix

Parameters:

* v (array): The 3 element rotation vector

Return (matrix): The 3 x 3 rotation matrix

## Get Pose Rotation Matrix or Position

The drop down selects the rotation matrix or the position:

### geometry_pose_get_rotation

    geometry_pose_get_rotation(pose)

Get the orientation of a pose as a rotation matrix

Parameters:

* pose (Pose): The pose

Return (matrix): The 3 x 3 rotation matrix

### geometry_pose_get_position

    geometry_pose_get_position(pose)

Get the position of a pose as a vector, in meters

Parameters:

* pose (Pose): The pose

Return (array): The position [x, y, z] in meters

## geometry_pose_from_rotation_position

    geometry_pose_from_rotation_position(R, p)

Create a pose from a rotation matrix and a position

Parameters:

* R (matrix): The 3 x 3 rotation matrix
* p (array): The position [x, y, z] in meters

Return (Pose): The pose

## Pose and 4x4 Matrix

The drop down selects the direction of the conversion:

### geometry_pose_to_matrix

    geometry_pose_to_matrix(pose)

Convert a pose to a 4 x 4 homogeneous transform matrix

Parameters:

* pose (Pose): The pose

Return (matrix): The 4 x 4 matrix [[R, p], [0, 0, 0, 1]], position in meters

### geometry_matrix_to_pose

    geometry_matrix_to_pose(H)

Convert a 4 x 4 homogeneous transform matrix to a pose

Parameters:

* H (matrix): The 4 x 4 matrix [[R, p], [0, 0, 0, 1]], position in meters

Return (Pose): The pose

## geometry_pose_transform_point

    geometry_pose_transform_point(pose, point)

Transform a point by a pose: rotate it by the pose orientation, then add the pose position. Use this to
convert a point in a frame, such as a tool or a camera, to the frame the pose is relative to.

Parameters:

* pose (Pose): The pose
* point (array): The point [x, y, z] in meters

Return (array): The transformed point [x, y, z] in meters

## Pose Difference

The drop down selects the distance or the rotation angle:

### geometry_pose_distance

    geometry_pose_distance(pose_a, pose_b)

Compute the distance between the positions of two poses, in meters

Parameters:

* pose_a (Pose): The first pose
* pose_b (Pose): The second pose

Return (float): The distance in meters

### geometry_pose_rotation_angle

    geometry_pose_rotation_angle(pose_a, pose_b)

Compute the angle of the rotation from the orientation of one pose to the orientation of another, in radians
from 0 to pi

Parameters:

* pose_a (Pose): The first pose
* pose_b (Pose): The second pose

Return (float): The angle in radians

## geometry_pose_interpolate

    geometry_pose_interpolate(pose_a, pose_b, t)

Interpolate between two poses: pose_a at t = 0, pose_b at t = 1. The position is interpolated in a straight line,
and the orientation rotates at a constant rate about a fixed axis (spherical linear interpolation).

Parameters:

* pose_a (Pose): The start pose
* pose_b (Pose): The end pose
* t (float): The fraction of the way from pose_a to pose_b, from 0 to 1

Return (Pose): The interpolated pose

## geometry_fit_transform

    geometry_fit_transform(points_a, points_b)

Find the pose that best maps one set of points onto another (least squares rigid transform, the Kabsch
algorithm). Use this for calibration: points_a are points measured in one frame, such as a fixture or camera
frame, and points_b are the same points measured in another frame, such as the robot base frame. Then
geometry_pose_transform_point(pose, a) is approximately b for each pair.

Parameters:

* points_a (matrix): N x 3 matrix, one [x, y, z] point per row, at least 3 points not in a line
* points_b (matrix): N x 3 matrix, the matching points in the same order

Return (Pose): The pose that maps points_a onto points_b

## geometry_fit_plane

    geometry_fit_plane(points)

Find the plane that best fits a set of points (least squares). The plane is returned as [nx, ny, nz, d]: the
unit normal n and offset d, so that dot(n, x) = d for points x on the plane. The normal points away from the
origin when d is not zero.

Parameters:

* points (matrix): N x 3 matrix, one [x, y, z] point per row, at least 3 points not in a line

Return (array): [nx, ny, nz, d]

## Sandbox Functions without Blocks

These functions connect poses to the `rox` module in PyRI procedures.

### geometry_pose_to_transform

    geometry_pose_to_transform(pose)

Convert a pose to a rox.Transform, for use with the rox functions (rox.fwdkin, rox.slerp, ...)

Parameters:

pose (Pose): The pose

Return (rox.Transform): The transform, with rotation matrix R and position vector p

### geometry_transform_to_pose

    geometry_transform_to_pose(transform)

Convert a rox.Transform to a pose

Parameters:

transform (rox.Transform): The transform

Return (Pose): The pose
