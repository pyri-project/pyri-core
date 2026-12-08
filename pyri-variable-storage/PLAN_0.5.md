# Plan: variable storage and related changes for PyRI 0.5

Status: steps 1 to 6 of "Order" are implemented on the `variables-0.5` branches (pyri-core, pyri-robotics,
pyri-vision, pyri-vscode, pyri-integration-tests), with tests. Not tagged, pushed or opened as PRs. The 0.5.x items
and their open questions remain. See "Implementation notes" at the end for where the code differs from or adds to
this plan.

Everything except sections 5 and 6 (functions) lands before the 0.5 release. Snapshots (section 5) and the
field-access functions (section 6) come in 0.5.x: neither changes the database schema. The schema parts of section 6
(`subpath`, capabilities) do land before 0.5. Database format version 1 has not been released, so these schema changes
stay format version 1. Every older database is already refused (see README, "Database version"). The robdef and
Python APIs can break, because 0.5 already does.

General rules for everything below:

- Units: everything stored or passed as a parameter is in radians and meters (ROS REP 103). Only UI inputs and
  displays use degrees.
- Future-proofing: every new or changed robdef struct gets `field varvalue{string} extended`, so later versions can
  pass more data without changing the struct. `extended` is in the robdef only: the database has no `extended`
  columns, and this version returns it empty and ignores what clients send. A later feature that stores more data
  adds nullable columns (see "Adding columns" below).
- Each item is its own set of commits, with tests, so that it can be reviewed and reverted on its own.
- Format version 1 is frozen once 0.5 ships. A unit test creates a fresh database and compares its schema (tables,
  columns, types, indexes, `application_id`) with a committed copy. Any later schema change fails that test until
  the format version is bumped and the copy is updated on purpose.
- Adding columns: an older version reads and writes only the columns it knows (SQLAlchemy names them), so a new
  column must be nullable or have a server default. The version that adds it also adds it to an older database it
  opens (`ALTER TABLE ... ADD COLUMN`), and records a capability if older versions must not ignore it.

## 1. Rename "local device name" to "nickname"

Every `local_device_name` in code becomes `nickname`. Today that is 216 occurrences in 37 files.

- Robdefs: `tech.pyri.device_manager`, `tech.pyri.devices_states`, `tech.pyri.robotics.motion`,
  `tech.pyri.vision.calibration`, `tech.pyri.vision.robot_calibration`, `tech.pyri.vision.aruco_detection` and
  `tech.pyri.vision.template_matching`: field and parameter names.
- Python: parameters, attributes and local variables in the services, `device_manager_client`, `sandbox_context`,
  sandbox functions, the WebUI (`util.py`, the components and dialogs), the VS Code bridge, scripts and tests.
- Variants: `local_name`, `localDeviceName`, and the UI labels "Local Device Name" / "local name" become
  "Nickname".
- Docs: `pyri_software_architecture.md`, `time_blocks_functions.md` and the READMEs.
- Check: after the rename, a grep for `local_device_name|local_name|local device name` in all repos finds nothing.

This is mostly a mechanical rename across repos. It is independent of the schema work and can be done first, as one
commit per repository.

## 2. Structured, defined tags

### Format

A tag is `category:name` or `category:name=param`.

- `category` and `name` follow the variable name rules: they start with a letter, then letters, digits and
  `_`. No hyphens, so a bundle name can match the variable names in it. `name` is unique within its category.
- `param`: optional, after the first `=`. Its type comes from the tag's definition (or, for open-name categories
  such as `bundle`, from the category):
  - `none`: no param allowed.
  - `string`: free text.
  - `number`: one number, such as `3` or `-0.5`.
  - `numbers`: comma-separated numbers, such as `3`, `2,7` or `0.1,0.2,0.3`. No spaces; the service normalizes
    the text and refuses anything else.
  - `bool`.
- Number params are stored as text and also parsed, so that queries and sorting use the numbers: `2,10` sorts
  after `2,9`. Lists compare element by element, and a shorter list sorts first when it is a prefix.
- The string form is what the API and change notifications use. The database stores the parts in separate
  columns.

### Categories by purpose

A category says what the tag is for. Each category has a color, so the UI can tell tag purposes apart.

Colors come from a fixed palette of 8 to 12 colors, chosen to be readable in both light and dark themes. Each
category gets one when it is defined (plugins pick theirs, user categories get the next unused one). A user can
override a category's color, with any color.

| Category | Purpose | Names | Per variable |
| --- | --- | --- | --- |
| `kind` | What the data is: `kind:joint_pose`, `kind:image`, ... | defined | many |
| `procedure` | Procedure language: `procedure:pyri`, `procedure:blockly` | defined | one |
| `bundle` | Groups related variables (section 3) | open: any name | many |
| `display` | How the UI shows the variable: `display:quiet`, `display:quiet_bundle` | defined | many |
| `system` | Used by PyRI itself: `system:active_device`, `system:program`, `system:program_state` | defined | many |
| `image_sequence` | Bundle attribute: the bundle is a captured image sequence (pyri-vision) | open | many |
| `image_capture` | Bundle attribute: the bundle is one image and its state (pyri-vision) | open | many |

Notes:

- "open" means that names are created as they are used, for example a new bundle.
- "defined" means that each name must be defined before it is used.
- "Per variable" is the category's cardinality: whether a variable can have one tag of the category or several.

### Bundle attribute categories

A category's definition can mark it as a bundle attribute (`bundle_attribute`). A tag in such a category names a
bundle and says what kind of bundle it is: `image_sequence:seq1` means "bundle `seq1` is an image sequence".

- Every member of the bundle carries both tags: `bundle:seq1` for the grouping, and `image_sequence:seq1` for the
  purpose. The `bundle` tag stays the one generic mechanism that the UI and the bundle functions use. The
  attribute tag is what services and dialogs query: "list all image sequences" is a query on the
  `image_sequence` category.
- The service checks that the two agree, and refuses rather than fixing things silently. Adding
  `image_sequence:seq1` to a variable that isn't in `seq1` raises an error, and so does removing `bundle:seq1` while
  the variable still has a `seq1` attribute tag. Clients add or remove both tags in one call.
- Plugins declare their bundle attribute categories, like any other category. pyri-vision declares
  `image_sequence` and `image_capture`. Users can add their own, for example `test_run`.
- The UI colors a bundle's row with its members' bundle attribute category color, so the kind of a bundle shows
  at a glance. The color comes from the category definition, not from the bundle.

### Definitions: plugins and users

- A new plugin factory type, `pyri.plugins.variable_tags` (`PyriVariableTagsPluginFactory`), lets plugins declare
  categories and tags:
  - `get_tag_categories()` returns, for each category, its name, doc, color, cardinality, whether its names
    are open, whether it is a bundle attribute, and the param type for open names.
  - `get_tag_definitions()` returns, for each tag, its category, name, doc, and the type of its param (none,
    string, number, numbers or bool).
- pyri-common declares the categories above, plus the `kind` tags that core uses. pyri-robotics declares
  `kind:joint_pose`. pyri-vision declares `kind:image`, `kind:image_roi`, `kind:image_template`,
  `kind:camera_calibration_intrinsic`, `kind:camera_calibration_extrinsic` and `kind:robot_origin_calibration`.
- When the variable storage service starts, it writes the plugins' definitions into the database (insert or
  update). It never deletes definitions that users added.
- Users can edit the doc and color of a plugin's category or tag, but can't delete it. When the service starts,
  a user's edits are kept, not overwritten by the plugin's values. Users can delete their own definitions when no
  variable uses them.
- Users add categories and tags through the API (`add_tag_category`, `add_tag_definition`).
- The service refuses a tag whose category or name is not defined, unless the category's names are open. It raises
  the new `VariableTagNotDefined` exception.
- The WebUI then asks the user whether to create the new tag type, with an in-page dialog: category, color and
  description.

### Schema

- `pyri_tag_categories`:
  - category (primary key), doc, color, cardinality (`one` or `many`), open_names, bundle_attribute,
    param_type (for open names).
  - source: the plugin name, or `user`.
  - created_on.
- `pyri_tag_definitions`:
  - category and name (primary key), doc, param_type.
  - color: optional, overrides the category's color.
  - source, created_on.
- `pyri_variables_tags` gets new columns:
  - category, name and param, replacing the single tag column.
  - Hidden metadata: created_on, and source (the user, the service or the plugin that added the tag).
  - It is unique on (variable_id, category, name). The service enforces the `one` cardinality.
  - Indexed on (category, name, variable_id). Queries use the in-memory cache, but the index keeps SQL lookups
    (start-up, deletes, the freeze test's schema) cheap, and costs nothing.

### Attributes are removed

The attributes table and its functions are removed:

- functions: `getf_variable_attributes`, `add_variable_attribute`, `remove_variable_attribute`,
  `clear_variable_attributes`;
- the `attributes` field of `VariableInfo`;
- the attributes parameter of `add_variable2`.

The only use of attributes today is linking a captured image to its system state (`system_state`), and bundles
replace that (section 3). Tag params and `extended` cover any other need.

### Mapping of today's tags

| Today | 0.5 |
| --- | --- |
| `pyri`, `blockly` | `procedure:pyri`, `procedure:blockly` |
| `program` | `system:program` |
| `program_current_step` | `system:program_state` |
| `active_device` | `system:active_device` (its value becomes per-configuration, section 4) |
| `joint_pose` | `kind:joint_pose` |
| `image`, `image_roi`, `image_template` | `kind:image`, `kind:image_roi`, `kind:image_template` |
| `camera_calibration_intrinsic` / `_extrinsic` | `kind:camera_calibration_intrinsic` / `_extrinsic` |
| `robot_origin_pose_calibration` | `kind:robot_origin_calibration` |
| `image_sequence`, `system_state` | replaced by bundles plus `kind:system_state` (section 3) |

### Queries

The service keeps every variable's metadata in memory: device, name, datatype, persistence, doc, created_on,
updated_on, per_configuration, and the tags. Values stay in the database. The cache loads at start-up and is
updated in the same code path that sends change notifications, so it can't drift from the database. All queries
run over the cache with mingo, the same filter language as the change notifications, so a query and a
notification filter that look the same select the same variables.

The document for each variable:

```json
{
  "device": "globals", "name": "seq1_capture_01_image", "datatype": "...", "persistence": "normal",
  "doc": "...", "created_on": "...", "updated_on": "...", "per_configuration": false,
  "tags": ["kind:image", "bundle:seq1=1", "image_sequence:seq1", "bundle:seq1_capture_01", "display:quiet"],
  "tag": [{"category": "kind", "name": "image", "param": null}, {"category": "bundle", "name": "seq1", "param": [1]}]
}
```

A number param is a number and a numbers param is a list, so filters such as
`{"tag": {"$elemMatch": {"category": "bundle", "name": "seq1", "param.0": {"$gte": 2}}}}` work.

Service functions:

- `query_variables(string filter)`: the matching variables, as a list of `VariableName` structs (device, name),
  sorted by device and name.
- `query_variables_info(string filter)`: the matching `VariableInfo`s, without values. For lists and trees, which
  need the tags and datatypes anyway, in one call.
- `query_variables_count(string filter)`: how many match, for badges and checks.
- `query_tag_values(string filter, string category)`: the distinct tag names of one category among the matching
  variables, with how many variables have each. `query_tag_values('{}', 'bundle')` lists all bundles;
  `query_tag_values('{}', 'image_sequence')` lists all image sequences. The bundle functions in section 3 are
  built on this.
- `filter_variables(device, name_regex, tags)` stays, as a shorthand implemented on the cache. A tag without a param
  matches any param: `bundle:seq1` matches `bundle:seq1=3`.

Filters are refused if they use `$where` or `$function` (no code in filters), or if they are too large. A filter that
doesn't parse raises an error that says where.

In change notifications, `VariableChange.tags` are strings in the new form, and the filter document is the same
document as above, so notification filters and queries are interchangeable.

## 3. Bundles, `display:quiet` and `display:quiet_bundle`

A bundle is a tag, not a variable: `bundle:<name>`, optionally `bundle:<name>=<key>`. The key orders the members
or pairs them, for example the sample index. The `bundle` category's param type is `numbers`, so a key can be one
index (`bundle:seq1=4`) or several (`bundle:grid=2,7` for row and column, `bundle:scan=1,3,0`). Members sort by
key, element by element.

- A variable can be in any number of bundles, for example a calibration image that is in both its capture
  bundle and a "used for calibration X" bundle. It is in each bundle at most once: tags stay unique on
  (variable, category, name).
- Bundle membership never changes a variable's identity. A variable keeps its unique name (unique within its
  device, as today), and every function still finds it by that name. A bundle is only a grouping, not a namespace.
- Bundles don't nest. This is deliberately flat, because technicians struggle with hierarchy.
- A bundle stores nothing of its own: no row, no doc, no color. It exists while at least one variable has its
  `bundle:` tag, and services interpret it from the tags. Anything more to say about a bundle is another tag on
  each member (a bundle attribute such as `image_sequence:seq1`, or a `kind:` tag), which keeps everything flat.
  Open-name tags, such as bundle names, have no row in `pyri_tag_definitions`.
- Display tags:
  - `display:quiet` on a variable hides it in the flat lists. The UI shows each of its bundles as one row, and the
    variable appears under every bundle it is in when the row is expanded.
  - `display:quiet_bundle=<bundle>` on a variable says that this bundle should not get a row of its own. If every
    member of a bundle has it, the bundle isn't shown separately: its members are still reachable through their
    other bundles. If only some members have it, the bundle is shown as usual. The param names the bundle, because
    a variable can be in several bundles and only some of them are quiet. Without a param it applies to all the
    variable's bundles.
  - A variable that is quiet and has no visible bundle would be unreachable. Every display table (WebUI Globals
    and Procedures, the VS Code trees, the selection lists in dialogs) gets a "Show quiet" option, off by default,
    that shows all variables and all bundles.
- Functions:
  - `getf_bundle_names(device)`: `query_tag_values` on the `bundle` category.
  - `getf_bundle_variables(device, bundle)`: the members, with their keys, sorted by key. A query over the cache.
  - `add_to_bundle(device, bundle, name, key)` and `remove_from_bundle(device, bundle, name)`: shorthands for
    adding or removing the `bundle:` tag.
  - `delete_bundle(device, bundle, bool delete_variables)`: removes the bundle tag from all members in one
    transaction. With `delete_variables`, it also deletes the members that are in no other bundle, and leaves the
    others in place. Each change sends its notification.
- Vision captures move to bundles, with two levels of grouping that stay flat (no bundle contains a bundle):
  - The sequence bundle holds the whole capture: every image and every system state. Each member has
    `bundle:seq1=<i>`, whose key orders the members, and `image_sequence:seq1`, which marks the bundle as an image
    sequence.
  - Each image and its metadata (system state) also get a pair bundle named after the capture,
    `seq1_capture_01`, `seq1_capture_02`, .... Both members have `bundle:seq1_capture_01` and
    `image_capture:seq1_capture_01`. The pair bundle is how a calibration finds the state that belongs to an image.
  - Members are tagged `display:quiet` and `display:quiet_bundle=<pair bundle>`. In the lists, the user sees one
    row, `seq1`. Expanding it shows the images and states, and the pair bundles stay out of the way.
  - Variable names stay unique, as for every variable: `seq1_capture_01_image` and `seq1_capture_01_state` .
  - Tags: `kind:image` and `kind:system_state`.
  - The newline-separated string variable and the `system_state` attribute go away.
  - The calibration services and dialogs take the sequence bundle's name instead of an image sequence global. The
    dialogs list sequences by the `image_sequence` tags. For each `kind:image` member, in key order, the services
    find its state through its `image_capture` bundle.
- UI: in the Globals panel and the VS Code Globals tree, bundles are rows or folders that expand
  to their members. A variable in several bundles appears in each. Each tag shows in its category's color.

## 4. Per-configuration values (aliases)

A variable can hold one value for each configuration, for example `real` and `sim`. It is still one variable: one
row, one name, one datatype, one set of tags and one doc. Only its value depends on the configuration. This
replaces the earlier idea of an `alias` datatype whose values are separate variables tagged `alias:` and `config:`,
which would have doubled the number of variables and needed naming rules for the hidden value variables.

### Schema

- `pyri_configurations`: name (primary key), doc, created_on, is_current. Exactly one row is current.
  A new database has one configuration, `default`, which is current.
- `pyri_variables` gets `per_configuration` (bool). For a per-configuration variable, the row's own value and
  reset_value columns are unused.
- `pyri_variable_values`: variable_id, configuration, value, reset_value, updated_on. Unique on
  (variable_id, configuration). Deleting a variable or a configuration deletes its values.

### Behavior

- The current configuration is service-wide, and stored in the database so that it survives restarts.
- Resolution happens in the service, so that every client agrees:
  - `getf_variable_value`, `getf_variable` and `setf_variable_value` on a per-configuration variable use the
    value for the current configuration. Writing writes that value.
  - If the variable has no value for the current configuration, the service raises the new
    `VariableConfigurationValueNotFound` exception. Its message names the configurations that do have a value.
  - `VariableInfo` gets `per_configuration` and `configuration`: the configuration whose value was returned, or
    `""` for a plain variable.
  - Field access (section 6, in 0.5.x) will work on the resolved value.
- Changing the current configuration sends a new change type, `configuration`, then a `value` change for each
  per-configuration variable. `VariableChange` gets a `configuration` field, which says which configuration's value
  changed. A write to a configuration that isn't current sends a change too, so editors showing it stay current.
- The service refuses to change the configuration while a program is running. The program master tells it, or the
  check reads `system:program_state`.
- Converting: `setf_variable_per_configuration(device, name, true)` moves the variable's value into the current
  configuration. Setting it back to `false` keeps the current configuration's value and deletes the others, after
  the UI confirms.

### Functions

- Configurations: `getf_configurations()`, `add_configuration(name, doc)`, `delete_configuration(name)`,
  `getf_current_configuration()`, `setf_current_configuration(name)`.
- Advanced queries, for a configuration that isn't current:
  - `getf_variable_configurations(device, name)`: the configurations that have a value.
  - `getf_variable_value_for_configuration(device, name, config)`.
  - `setf_variable_value_for_configuration(device, name, config, value)`.
  - `delete_variable_value_for_configuration(device, name, config)`.
- `VariableDefinition` (see "Adding variables") has `per_configuration`.

### Device manager

The active devices are per-configuration variables, so a cell can have a `real` and a `sim` configuration.

- When the configuration changes, the device manager switches devices.
- A device without a value in the current configuration is not active. The device manager lists devices with the
  advanced queries, so `VariableConfigurationValueNotFound` doesn't stop it.

### Later

Only one configuration is current at a time. Layered configurations (cell, then tool) could come later, with new columns and `extended`
robdef fields.

## 5. Version capturing (snapshots in git): 0.5.x

Snapshots of the variables go to a parallel git repository, which can be pushed to GitHub.

- Export layout: one file per variable, under `<device>/`.
  - Procedures: `<name>.py`, or `<name>.blockly.yaml` (the hierarchical Blockly form from the MCP server design).
  - Plain values: JSON or YAML.
  - Images: PNG.
  - Other Robot Raconteur types: JSON with type info. If a type can't be shown that way, a packed binary file
    with a `.rrbin` extension.
  - Metadata: `<name>.meta.yaml` holds the datatype, tags, doc and persistence.
  - Per-configuration variables: one value file per configuration, `<name>.<config>.json`.
- Each snapshot is a commit. `snapshot.yaml` records the PyRI and plugin versions, the `database_id`, the current
  configuration and the change number.
- Operations:
  - snapshot: a commit, with a message.
  - list snapshots.
  - diff two snapshots.
  - restore: a whole snapshot, a bundle or a variable, imported in one transaction. It shows the changes first.
- Implementation:
  - A separate package, `pyri-variable-snapshots`, with a CLI and a service, using the `git` command line or
    dulwich.
  - The variable storage keeps no git logic. Its change numbers tell the snapshot service what changed.
- Large binaries: images grow a repository fast. Use git LFS, or exclude them by tag (for example
  `kind:image`, `display:quiet`) from automatic snapshots.
- This also gives Claude Code and the MCP server a file view and a history of the project.

## 6. Robot Raconteur values with field access (option A)

Values stay as packed Robot Raconteur message elements. The service reads and writes fields inside a value.

Before 0.5: `VariableChange.subpath` and the capabilities below, because they are schema and robdef. In 0.5.x: the
field-access functions.

- Functions:
  - `getf_variable_field(device, name, string subpath)`.
  - `setf_variable_field(device, name, string subpath, varvalue value)`.
- Subpath syntax:
  - `.field` for a struct, namedarray or pod field;
  - `[i]` for a list or array element;
  - `["key"]` for a map entry.
  - Examples: `pose.position.x`, `waypoints[3].joint_position[2]`.
- How writes work:
  - A write unpacks the value with the registered types, sets the field, checks its type, and packs the value
    again.
  - All of this happens under the storage lock, as one transaction, and moves `updated_on` forward.
- Change notifications: `VariableChange` gets `string subpath`. It is `""` for a change to the whole value, and the
  subpath for a field change. This goes in now, before 0.5.

### Capabilities, for future features

Later features can change how values are stored, without a new format version, as long as older code refuses what it
can't read. Examples: compressed values, large values kept outside the row, encrypted values.

- A `required_capabilities` column on each variable row lists what a reader must support to read the value. Today
  that is empty: a plain packed value.
- A `pyri_database_capabilities` table lists the capabilities used in the database: name, version, doc,
  required_since, and whether the whole database requires it. It is part of the database metadata, next to
  `pyri_database_info`.
- On open, the service refuses the database if it requires a capability this version doesn't support. On read, it
  raises an error for a variable whose required capabilities it doesn't support, instead of misreading the value.

## Adding variables

`add_variable2` is replaced by a struct, so that later options don't change the signature again:

- `VariableDefinition`: device, name, datatype, value, reset_value, tags, persistence, default_protection, doc,
  per_configuration, and `extended`.
- `add_variable3(VariableDefinition definition, bool overwrite)` adds one variable.
- `add_variables(VariableDefinition{list} definitions, bool overwrite)` adds several in one transaction: all or
  none. The change notifications for the batch come together, so that the UI redraws once. A vision capture
  creates its whole sequence (images, states and all their tags) with one call, so that a failed capture leaves no
  partial bundle.
- `add_variable` and `add_variable2` are removed.

## Sandbox functions and blocks

Procedures are how technicians use all this, so each feature gets sandbox functions and Blockly blocks, following
the existing `global_variable_*` names:

- Tags: `global_variable_tags(name)`, `global_variable_tag_add(name, tag)`, `global_variable_tag_remove(name, tag)`.
- Bundles: `global_bundle_names(category="bundle")` lists bundles, or the bundles of a bundle attribute category
  (`global_bundle_names("image_sequence")`). `global_bundle_variables(bundle)` returns the members, sorted by key.
  `global_bundle_add(bundle, name, key)` and `global_bundle_remove(bundle, name)`.
- Configurations: `config_current()`, and `global_variable_get_for_config(name, config)` for the advanced case.
- Queries: `global_variable_query(filter)` returns names, and `global_variable_query_count(filter)`. The filter is a
  dict in Python, so procedures don't build JSON strings. A Blockly block covers the common case, "globals with
  tag ...", without writing a filter.
- `global_variable_add` takes tags.
- List functions don't hide `display:quiet` variables: that tag only affects displays.

## Robdef changes, summarized

- New exceptions: `VariableTagNotDefined` and `VariableConfigurationValueNotFound`.
- New structs: `TagCategory`, `TagDefinition`, `Configuration` and `VariableDefinition`. All have `extended`.
- `VariableInfo`:
  - attributes removed;
  - `per_configuration` and `configuration` added;
  - tags in the new form.
- `VariableChange`: `subpath`, `configuration` and `extended` added.
- `VariableChangeList` and `VariableValueAndInfo`: `extended` added.
- New `VariableChangeType`: `configuration`.
- New struct: `VariableName` (device, name).
- New functions for tags, bundles, configurations, per-configuration values, `add_variable3`, `add_variables`, and
  the queries (`query_variables`, `query_variables_info`, `query_variables_count`, `query_tag_values`), as above. The field-access functions follow in 0.5.x.
- Removed: the attribute functions, `add_variable` and `add_variable2`.
- Removed: functions the robdef declares but storage.py never implemented: `reset_variables`,
  `reset_variables_to_defaults`, and the permission functions (whose names also differed, singular in the robdef
  and plural in the code). They can come back when there is a real need. The permission tables stay, unused, so
  that adding the functions back needs no schema change.

## Client changes

- **WebUI:**
  - Procedures and Globals lists: tags in their category's colors, bundles collapsed (`display:quiet`,
    `display:quiet_bundle`), a "Show quiet" option, and a current-configuration selector.
  - A dialog for creating a new tag type.
  - The Devices panel says "Nickname".
- **pyri-robotics:** the jog panel's joint poses use `kind:joint_pose`.
- **pyri-vision:** captures and calibrations use bundles (section 3). The ROI and template dialogs use the `kind`
  tags.
- **Device manager:** per-configuration active devices, for `real` and `sim`.
- **Program master:** `system:program` and `system:program_state`.
- **VS Code extension:** the bridge uses the new tags. Bundles are folders in the Globals tree, with a
  "Show quiet" toggle, and the configuration shows in the status bar.
- **MCP server design:** tools for field access, bundles and configurations.
- **Integration tests:** a test for each feature. The existing tests move to the new tags and to nicknames.
- **User documentation:** a short page for technicians on tags and their colors, bundles, "Show quiet" and
  configurations, with the conventions (names, bundle attributes) written down. The design depends on people
  following the conventions, so they need to be where people look.

## Order

1. Nickname rename, one commit per repository. It is independent of the rest.
2. Capabilities, `extended` fields, `subpath`, the schema freeze test, and the robdef clean-up (removed functions,
   `VariableDefinition`, `add_variable3`, `add_variables`). They are small, and the robdef should have them first.
3. Tags: schema, plugin factory, definitions, colors, queries, mapping, removal of attributes, the clients.
4. Bundles, `display:quiet`, `display:quiet_bundle`, "Show quiet", and vision captures moving to bundles.
5. Configurations and per-configuration values, and the device manager's `real`/`sim`.
6. Sandbox functions and blocks, and the user documentation (each can also land with its feature).
7. Tag 0.5.

After 0.5 (0.5.x):

8. Field access (section 6, functions).
9. Version capturing, as its own package, after its open questions are settled.

## Decided

- Snapshots and field access: deferred to 0.5.x.
- Tag colors: fixed palette, per category, with a user override.
- Plugin tag definitions: users can edit doc and color, not delete them.
- Unimplemented robdef functions: removed.
- Configuration change while a program runs: refused.
- `add_variable2`: replaced by `VariableDefinition`, `add_variable3` and `add_variables`.
- Bundle attribute consistency: the service refuses, rather than fixing.
- Queries: an in-memory metadata cache queried with mingo, with the query functions in section 2.
- Tag categories: `kind`, `procedure`, `bundle`, `display` and `system`, as in section 2.
- Vision capture names: `seq1_capture_01` for the pair bundles, `seq1_capture_01_image` and
  `seq1_capture_01_state` for the variables.

## Open questions (for 0.5.x)

- Snapshots (0.5.x): when are they taken (by hand, when a program runs, on a schedule)? Do they include images?
  Should the git repository live next to the database file or somewhere configured? `git` CLI or dulwich?

## Implementation notes

Decisions made while implementing, where the plan was silent or the code differs:

- Robdef enums can't be named `string`, `bool` or `none`, so `TagCategory.cardinality` and `param_type` are
  strings.
- `VariableInfo` gained `doc`. `update_variable_tags(device, name, remove_tags, add_tags)` changes tags in one change.
  Removing a tag ignores its param. Tags added by clients have source `client`.
- The tag tables keep a user's edits of a plugin's doc and color in `user_doc` and `user_color`, so plugin updates
  keep them. The WebUI has a dialog to define a new tag type, but no editor for existing ones yet.
- `delete_bundle(..., delete_variables)` keeps members that are in another bundle, not counting bundles where the
  member is quiet (`display:quiet_bundle`).
- A single camera capture keeps the image name (`<name>`), and the state is `<name>_state`. The vision dialogs list
  quiet variables in a "Quiet" option group rather than with a toggle.
- Queries refuse `$regex` (and operators that run code), as the mingo wrapper does for change filters.
- Configurations: adding and deleting a configuration also send a `configuration` change, and configuration changes
  pass every change filter (as reset changes do). For a plain variable, `getf_variable_value_for_configuration`
  returns its value (the same in every configuration) and `getf_variable_configurations` returns `[]`.
- The program master keeps the temporary variable `program/program_master_running` (tag `system:program_running`)
  while a program runs; the variable storage refuses `setf_current_configuration` while one exists.
- The device manager makes active devices per-configuration, except PyRI's own services (root object type
  `tech.pyri.*`), which stay plain so they are active in every configuration. It fires its device events when the
  configuration changes, so clients refresh.
- The configuration selector is in the Devices and Globals panels (the WebUI has no shared toolbar); the Globals list
  has a Configuration column and a per-configuration action.
- Sandbox functions add `global_variables_with_tag(tag)` (the block for the common case). Query filters are AND-ed
  with `{"device": "globals"}`.
