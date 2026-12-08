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
