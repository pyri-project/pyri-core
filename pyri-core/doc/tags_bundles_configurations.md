# Tags, Bundles and Configurations

PyRI keeps procedures, global variables and devices in its variable storage. Three features help to keep them
organized as a cell grows: **tags** say what a variable is, **bundles** group variables that belong together, and
**configurations** let a variable (such as a device) be different on the real cell and in the simulator.

They only help if everyone follows the same conventions, so this page writes them down.

## Tags

A tag is `category:name`, or `category:name=param`. The category says what the tag is for, and the name what the
variable is. For example:

| Tag | Meaning |
| --- | --- |
| `kind:joint_pose` | A robot's joint positions, in radians |
| `kind:image` | An image |
| `procedure:blockly` | A Blockly procedure |
| `bundle:grid=3` | Member 3 of the bundle `grid` |
| `display:quiet` | Hidden in the lists, unless "Show quiet" is on |

Names and categories start with a letter, followed by letters, digits and `_`.

The Procedures and Globals lists show tags as chips in their category's color. To change a variable's tags, use
the **Edit Tags** action (the tag icon) in its row.

### Categories

| Category | For | Names |
| --- | --- | --- |
| `kind` | What the data is: `joint_pose`, `image`, `image_roi`, `image_template`, `system_state`, `camera_calibration_intrinsic`, `camera_calibration_extrinsic`, `robot_origin_calibration` | Defined |
| `procedure` | A procedure's language: `pyri` or `blockly`. A procedure has one | Defined |
| `bundle` | The bundles the variable is in (see below) | Any |
| `display` | How the lists show the variable: `quiet`, `quiet_bundle` | Defined |
| `system` | Used by PyRI itself (active devices, the program). Don't add or remove these by hand | Defined |
| `image_sequence` | The bundle is a captured image sequence | Any (the bundle's name) |
| `image_capture` | The bundle is one captured image with the system state captured with it | Any (the bundle's name) |

Plugins add categories and names. A tag whose category or name isn't defined yet is refused, so that a typo
(`kind:jiont_pose`) doesn't quietly create a new kind. When you type one in Edit Tags, PyRI asks whether to define
it, with a description and a color. Plugins' categories and names can't be deleted; yours can, when no variable
uses them (with the variable storage's `delete_tag_category` and `delete_tag_definition`: the WebUI has no editor
for tag types yet).

## Bundles

A bundle is a group of variables that belong together: the images of a calibration sequence, the poses of a grid, an
image and the robot state captured with it. A variable is in the bundle `grid` when it has the tag `bundle:grid`.
The optional param is the variable's key in the bundle, which orders the members: `bundle:grid=1`, `bundle:grid=2`,
..., `bundle:grid=10` sort as numbers. A key can have several numbers, such as `bundle:grid=2,7` for row 2,
column 7.

The Globals list shows a bundle as one row. Its toggle (the layers icon) shows the members under it, and its trash
icon deletes the bundle: the members lose the bundle tag, and, if you choose, the members that are in no other
bundle are deleted.

A bundle attribute category says what kind of bundle it is: `image_sequence:seq1` on the members of the bundle
`seq1` makes it an image sequence. A variable with `image_sequence:seq1` must also have `bundle:seq1`, and PyRI
refuses changes that break this.

### Quiet variables and "Show quiet"

Some variables are only useful through their bundle, such as the system state saved with each image. The tag
`display:quiet` hides a variable from the lists: it shows only under its bundle when the bundle is open.
`display:quiet_bundle=pair` hides the bundle `pair` itself when all its members say so (without a param, it hides
every bundle of the variable). The **Show quiet** button in the Procedures and Globals lists (and the eye button in
VS Code's Globals view) shows everything. Quiet only changes what the lists show: procedures still see every
variable.

### Camera captures

The camera viewer saves captures as bundles:

- **Save to globals** with the system state saves the image as `<name>` (`kind:image`) and the state as
  `<name>_state` (`kind:system_state`, quiet), both in the bundle `<name>` with `image_capture:<name>`.
- **Save sequence** saves the captures together when the sequence is closed, so a canceled sequence leaves nothing
  behind. Capture 1 is `<seq>_capture_01_image` and `<seq>_capture_01_state`, in the bundle `<seq>` with keys
  1, 2, ..., and `image_sequence:<seq>`. Each capture's pair is also a quiet bundle (`<seq>_capture_01`), so the
  Globals list shows one row for the sequence.

The calibrations take the sequence's bundle name.

## Configurations

A configuration is a set of values for the per-configuration variables. A typical cell has two: `real` and `sim`.
A new PyRI database has one, `default`. One configuration is current at a time, and it stays current when PyRI
restarts.

A per-configuration variable is still one variable, with one name, type, tags and description; only its value
depends on the configuration. Reading it gives the current configuration's value, and writing it writes that value.
If it has no value in the current configuration, reading it is an error that names the configurations that have
one.

- **Devices** are per-configuration: in `real`, `robot` can be the real robot, and in `sim` the simulated one. A
  device added in one configuration is not active in another. PyRI's own services are active in every
  configuration.
- **Globals** are the same in every configuration until you make one per-configuration with the sliders action in
  its row (the Configuration column then says so). Making it plain again keeps the current configuration's value and
  deletes the others, after asking.

The **Configuration** menu in the Devices and Globals panels changes the current configuration, and adds and deletes
configurations. In VS Code, the configuration is in the status bar; click it to change it. PyRI refuses to change
the configuration while the program runs: stop the program first.

## In procedures

These functions (and the matching blocks in the Globals section of the Blockly toolbox) work on tags, bundles and
configurations. See [globals_blocks_functions.md](globals_blocks_functions.md) for the details.

| Function | Does |
| --- | --- |
| `global_variables_with_tag("kind:joint_pose")` | The globals with a tag |
| `global_variable_tags(name)`, `global_variable_tag_add(name, tag)`, `global_variable_tag_remove(name, tag)` | Read and change a global's tags |
| `global_bundle_names()`, `global_bundle_names("image_sequence")` | Every bundle, or the image sequences |
| `global_bundle_variables("grid")` | A bundle's members, in key order |
| `global_bundle_add("grid", name, 3)`, `global_bundle_remove("grid", name)` | Add a global to a bundle, or remove it |
| `config_current()` | The current configuration |
| `global_variable_get_for_config(name, "sim")` | A per-configuration global's value in another configuration |
| `global_variable_query({"tags": {"$all": ["image_sequence:seq1", "kind:image"]}})` | The globals that match a query |
| `global_variable_query_count(filter)` | How many globals match |
| `global_variable_add(name, "number", 1.0, "normal", None, ["bundle:grid=1"])` | Add a global with tags |

A query is a [MongoDB query](https://www.mongodb.com/docs/manual/tutorial/query-documents/) on each global's
`name`, `datatype`, `doc`, `tags` (the tag strings, with their params: `bundle:grid=3`, so `{"tags": "bundle:grid"}`
finds only members without a key), `tag` (each tag's `category`, `name` and `param`, with number params as numbers)
and `per_configuration`. For example,
`{"tag": {"$elemMatch": {"category": "bundle", "name": "grid", "param.0": {"$gte": 5}}}}` finds the members of
`grid` with a key of 5 or more, and `{"$expr": {"$eq": [{"$indexOfBytes": ["$name", "grid_"]}, 0]}}` the globals
whose names start with `grid_`. Regular expressions (`$regex`) and operators that run code are not allowed.

## Conventions

- Tag what a global is with a `kind:` tag. Tools such as the jog panel's joint poses and the vision dialogs list
  variables by kind.
- Group related variables with a bundle rather than a naming scheme or a list of names in a string variable.
- Name capture bundles as the camera viewer does: `<name>` for a single capture, `<seq>_capture_01` for the captures
  of a sequence.
- Mark helper variables (states saved with images, intermediate results) `display:quiet`, so the lists stay short.
- Use `real` and `sim` for the configurations of a cell with a simulator, and add per-configuration values only for
  what differs between them (devices, calibrations, speeds).
- Units are meters and radians.
