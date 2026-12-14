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
