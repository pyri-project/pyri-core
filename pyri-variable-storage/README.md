<p align="center">
<img src="./doc/figures/pyri_logo_web.svg" height="200"/>
</p>

# PyRI Robotics Programming Environment Variable Storage

This package is part of the PyRI project. See https://github.com/pyri-project/pyri-core#documentation for documentation. This package is included in the `pyri-robotics-superpack` Conda package.

The `pyri-variable-storage` package contains an SQL database Robot Raconteur node that is used to store all data, procedures, parameters, and state information for the system. The rest of the system is designed to be "stateless", with all state data stored within the variable storage database. This allows for other components in the system to be restarted without affecting the operation of the teach pendant itself.

## Service

This service is started automatically by `pyri-core`, and does not normally need to be started manually.

Standalone service command line example:

```
pyri-variable-storage-service --db-file=my_program.db
```

This command uses the SQLite database provider, storing all user program data in a single file:

The variable storage node does not require any other services to be running to start.

Command line options:

| Option | Type | Required | Description |
| ---    | ---  | ---      | ---         |
| `--db-file=` | File | Either `--db-file` or `--db-url` | The file to store the user database in using SQLite format |
| `--db-url=`  | SQLAlchemy URL | Either `--db-file` or `--db-url` | The SQLAlchemy URL of the database to use |
| `--device-info-file=` | File | No | Robot Raconteur `DeviceInfo` YAML file. Defaults to contents of `pyri_variable_storage_default_info.yml` |
| `--max-transfer-mb=` | Number | No | The largest file of variables to import or export, in MiB (default 64) |

This service may use any standard `--robotraconteur-*` service node options.

This service adds the `--db-file=` and `--db-url=` options to `pyri-core`.

## Database version

The service creates a `pyri_database_info` table in a new database, with key/value rows:

| Key | Value |
| --- | --- |
| `magic` | `pyri-variable-storage-database`: identifies a PyRI variable database |
| `format_version` | `1`: joint angles and orientations in radians (PyRI 0.5) |
| `angular_units` | `radians` |
| `linear_units` | `meters` |
| `database_id` | A UUID, to tell databases (and copies) apart |
| `created_by` | The pyri-variable-storage version that created the database |
| `created_on` | When it was created (ISO 8601, UTC) |

SQLite databases are also marked with SQLite's `application_id` header field (`0x50795249`, "PyRI"). The service
refuses to open a database:

* from PyRI 0.4 or earlier, which has no `pyri_database_info` table: those versions stored joint angles in degrees,
  and PyRI now uses radians. Start a new database file.
* that is not a PyRI variable database (another magic, another `application_id`, or other tables), or has another
  format version.

### Storage

* A value (and a reset value) is a `varvalue` packed as a Robot Raconteur message element, message format version 2
  (`MessageElementToBytes`), unless the variable's `required_capabilities` names another encoding. A later version
  can add an encoding as a capability, with a nullable column on the value rows saying which encoding each uses.
* Every time (`created_on` and `updated_on` of variables and values, and `created_on` of configurations, tag
  categories, tag definitions and variable tags) is an integer: nanoseconds since the Unix epoch, UTC. The service
  returns them as `DateTimeUTC` with the default clock. The one exception is the `created_on` row of
  `pyri_database_info`, a text table read before anything else: ISO 8601.
* A value's source (`VariableInfo.source_info`, see Adding variables) is in the `source_name` (text) and
  `source_uuid` (the 16 bytes) columns of the value's row, NULL when it has none.
* `created_by_name`, `created_by_uuid` (on variables), `updated_by_name` and `updated_by_uuid` (on variables and
  values) are the nodes that added and last changed them: the NodeName (NULL when the node has none) and the NodeID's
  16 bytes, both NULL when unknown.

### Capabilities

Later versions may store values in new ways (compressed, kept outside the row, encrypted) without a new format
version, as long as older versions refuse what they can't read. Each variable row has `required_capabilities`, the
comma-separated capabilities a reader must support to read its value (empty for a plain packed value), and the
`pyri_database_capabilities` table lists the capabilities used in the database. The service refuses a database that
requires (`database_required`) a capability it doesn't support, and raises `VariableCapabilityNotSupported` when
reading a variable whose value needs one. This version supports none: every value is a plain packed `varvalue`.

### Schema freeze

Format version 1 is frozen once PyRI 0.5 ships. `test/test_database_schema.py` creates a new database and compares
its schema with `test/database_schema_v1.json`. A schema change fails it until the format version is bumped and the
copy is written again with `tools/update_database_schema.py`.

## Adding variables

`add_variable3(VariableDefinition definition, bool overwrite)` adds one variable, and
`add_variables(VariableDefinition{list} definitions, bool overwrite)` adds several in one transaction: all or none,
with their changes sent together. A `VariableDefinition` has the uid, device, name, datatype, value, reset value,
tags, persistence, default protection, doc, `per_configuration`, `source_info` and `extended`. Clients build one
with `pyri.util.variable_storage.new_variable_definition` (pyri-common).

Each variable has a `uid`, a globally unique identifier: 16 lowercase Crockford base32 characters (80 random bits,
such as `3k7q0z9mxv2a8hfd`), assigned when it is added. Changing its value, tags or doc, or overwriting it with
`overwrite`, or renaming it, keeps it; deleting the variable and adding it again gives a new one. `VariableInfo.uid` and
`VariableChange.uid` return it. `getf_variable_info_by_uid(uid)` finds the variable (from the in-memory index,
without a query; written as for `VariableDefinition.uid`), and queries can use `{"uid": "..."}` (the stored form:
queries compare exactly). The uid identifies the variable, not the database row: copying a variable into another
database as the same variable (a snapshot or restore) should keep it, and a duplicate gets a new one.

`rename_variable(device, name, new_name)` renames a variable within its device, in one transaction. It stays the same
variable: its uid, values (every configuration's), tags, doc and `created_on` are kept, and `updated_on` changes. It
sends one `renamed` change (see Change notifications). A name in use is refused, and renaming to the same name does
nothing.

A value says where it came from: `VariableInfo.source_info` (for a per-configuration variable, the current
configuration's value's) has the source (an `Identifier`) of the `source_info` in the value's own
`com.robotraconteur.sensordata.SensorDataHeader`, such as the camera that captured an image. The service finds the
header in the value's `data_header` or `sensor_data` field, or, if it has neither, in those of its first field whose
name contains `_info`: `image_info` (images), `scan_info` (laser scans), `octree_info`, and the `*SensorData` types
(robot, tool, servo, joystick states, fiducials, recognized objects, generic sensors, point clouds). A freeform
image's header is one level further, in `image_info.image_info`. `ImuState` has no header. A list of values is not
searched. A value
without a header can be given a source when it is added, with `VariableDefinition.source_info` (such as the file it
was loaded from). The source follows the value: setting a value takes the new value's header's source, or none;
setting the reset value leaves it. Only the source is kept: the rest of the source info (pose, nonce, params) is in
the value's header, and `VariableInfo.source_info` returns those empty: its `source_world_pose` is all zero, which
is not a valid pose, so read the pose from the value's header. Those fields of `VariableDefinition.source_info` are
ignored. Queries can use `source.name` and `source.uuid`.

`VariableInfo.created_by` and `updated_by` are the Robot Raconteur nodes (an `Identifier`: NodeName and NodeID)
that added the variable and that last changed it, and `VariableChange.updated_by` is the node that made each change,
so that a client can tell its own changes from others'. A change the service makes itself, or a call in the
service's process, is its own node's. The service finds the calling node with `ServerEndpoint.GetCurrentRemoteNodeID`
and `GetCurrentRemoteNodeName`, which are newer than Robot Raconteur 1.3.2: with 1.3.2, a client's changes have an
empty (unknown) `updated_by`. Both are reported by the client node, not verified, so they say which node made a
change, not which user. Queries can use `created_by.name`, `created_by.uuid`, `updated_by.name` and
`updated_by.uuid`. A tag's hidden `source` is the node's name (or NodeID) too.

`VariableDefinition.uid` is `""` for a new random uid, or the uid to give the variable: one kept from a snapshot, or
derived from an external data source, so that loading the same item again finds the same variable. The service
refuses a uid another variable has, or one that differs from the uid of the variable being overwritten (a variable's
uid never changes). Uppercase is accepted, and so are Crockford's aliases (`i` and `l` for `1`, `o` for `0`): the
uid is stored lowercase with the aliases replaced.

The `extended` fields of the robdef structs are for later versions: this version returns them empty and ignores
what clients send. They are not stored.

## Tags

A tag is `category:name` or `category:name=param`. `category` and `name` start with a letter, followed by letters,
digits and `_`. A variable has a tag of a category and name at most once.

Each category says what its tags are for, and has a color for the user interface:

| Category | Purpose | Names | Per variable |
| --- | --- | --- | --- |
| `kind` | What the data is: `kind:joint_pose`, `kind:image`, ... | defined | many |
| `procedure` | Procedure language: `procedure:pyri`, `procedure:blockly` | defined | one |
| `bundle` | Groups related variables: `bundle:seq1`, `bundle:seq1=3` | any | many |
| `display` | How the UI shows the variable: `display:quiet`, `display:quiet_bundle=<bundle>` | defined | many |
| `system` | Used by PyRI itself: `system:active_device`, `system:program`, `system:program_state` | defined | many |

Plugins declare categories and tags (`pyri.plugins.variable_tags`, see pyri-common), and the service writes them
into the `pyri_tag_categories` and `pyri_tag_definitions` tables when it starts. Users add their own with
`add_tag_category` and `add_tag_definition`, can change the doc and color of any (a plugin update keeps the user's
changes), and can delete their own when no variable uses them. A tag whose category, or whose name in a category
that is not open, is not defined is refused with `VariableTagNotDefined`.

A param's type comes from the tag's definition, or the category for open names: `none`, `string`, `number`,
`numbers` (comma-separated, such as `2,7`) or `bool`. The service normalizes params (`bundle:seq1=02` is stored as
`bundle:seq1=2`) and refuses invalid ones. A category marked `bundle_attribute` names a bundle and says what kind of
bundle it is (`image_sequence:seq1`): every variable with it must also have the bundle tag (`bundle:seq1`), and the
service refuses changes that break this. Removing a tag ignores its param.

## Bundles

A bundle is the set of variables of a device with the tag `bundle:<name>`; there is no bundle table. The tag's
param is the member's key (`bundle:seq1=3`), and `getf_bundle_variables` returns the members sorted by key, then by
name. `getf_bundle_names`, `add_to_bundle`, `remove_from_bundle` (which also removes the member's bundle attribute
tags for that bundle) and `delete_bundle` work on these tags. `delete_bundle(device, bundle, delete_variables)`
removes the bundle's tags in one transaction; with `delete_variables`, it also deletes the members that are in no
other bundle, not counting bundles where the member is quiet.

`display:quiet` hides a variable from the lists: it shows only as a member of an expanded bundle.
`display:quiet_bundle=<bundle>` (or with no param, every bundle of the variable) hides the bundle row when all its
members have it. The WebUI's and VS Code's "Show quiet" shows everything. A camera capture with its system state is
a bundle of the image and the state (`image_capture:<name>`, the state quiet), and an image sequence is a bundle of
the captures (`image_sequence:<name>`), each capture's own pair bundle marked `display:quiet_bundle`.

## Configurations

A variable can hold one value for each configuration, such as `real` and `sim`: it is still one variable, with one
name, datatype, set of tags and doc. A new database has one configuration, `default`. The current configuration is
service-wide and stored in the database; `getf_variable_value`, `setf_variable_value`, `getf_variable` and the reset
value functions use the current configuration's value of a per-configuration variable, and reading raises
`VariableConfigurationValueNotFound` when it has none there. `VariableInfo.per_configuration` and
`VariableInfo.configuration` say which value a client sees.

`VariableDefinition.per_configuration` adds a per-configuration variable (its value is the current
configuration's), and `setf_variable_per_configuration` converts a variable either way (back to plain, it keeps the
current configuration's value). `getf_variable_configurations`, `getf_variable_value_for_configuration`,
`setf_variable_value_for_configuration` and `delete_variable_value_for_configuration` work on other configurations;
a plain variable has the same value in every configuration.

`setf_current_configuration` sends a `configuration` change, then a `value` change for each per-configuration
variable (`VariableChange.configuration` says whose value changed). Adding and deleting configurations also send a
`configuration` change. Configuration changes pass every change filter. The change is refused while a program runs:
the program master keeps the variable `program/program_master_running` (tag `system:program_running`) while it runs
one.

The device manager stores the active devices as per-configuration variables, so a cell can have real and sim devices
with the same nicknames; PyRI's own services (root object type `tech.pyri.*`) stay plain, active in every
configuration.

## Queries

The service keeps every variable's metadata (everything but the values) in memory, updated in the same code path
that sends the change notifications. Queries are MongoDB filters, evaluated with mingo like the change filters, on
a document for each variable:

```json
{
  "uid": "3k7q0z9mxv2a8hfd", "device": "globals", "name": "seq1_capture_01_image",
  "datatype": "com.robotraconteur.image.CompressedImage",
  "persistence": "normal", "doc": "...", "created_on": {"seconds": 0, "nanoseconds": 0},
  "updated_on": {"seconds": 0, "nanoseconds": 0}, "per_configuration": false,
  "source": {"name": "camera1", "uuid": "6f1c2a7e-3b4d-4c5e-8f90-a1b2c3d4e5f6"},
  "created_by": {"name": "pyri-webui", "uuid": "..."}, "updated_by": {"name": "pyri-webui", "uuid": "..."},
  "tags": ["kind:image", "bundle:seq1=1", "image_sequence:seq1"],
  "tag": [{"category": "kind", "name": "image", "param": null}, {"category": "bundle", "name": "seq1", "param": [1]}]
}
```

A `number` param is a number and a `numbers` param a list, so that
`{"tag": {"$elemMatch": {"category": "bundle", "name": "seq1", "param.0": {"$gte": 2}}}}` works.

* `query_variables(filter)`: the matching variables (device and name), sorted by device and name.
* `query_variables_info(filter)`: their `VariableInfo` (with tags and doc), for lists and trees.
* `query_variables_count(filter)`.
* `query_tag_values(filter, category)`: the distinct tag names of a category among the matching variables, with
  how many variables have each.
* `filter_variables(device, name_regex, tags)`: the names of a device's variables whose name matches and that have
  any of the tags. A tag without a param matches any param.

Filters must be JSON objects of at most 64 KiB. A filter that does not parse is refused with the line and column.

## Change notifications

`getf_variable_changes(filter)` returns a generator of the changes to variables, as they happen, so a client can
keep its copy up to date without polling. Each `Next()` returns a `VariableChangeList` of the changes since the
previous `Next()`, waiting up to 10 seconds for one, and otherwise returns an empty list. A change names the
variable (`device`, `name`, `datatype`, `tags`), what changed (`change_type`: `added`, `value`, `info`, `deleted`,
`renamed`, `reset` or `configuration`), and the variable's `updated_on` after the change, the same as `getf_variable_info` returns. It does
not carry the value.

`filter` is a MongoDB query, in JSON, on the change: the variable's query document (see Queries), with the change's
`change_number`, `change_type` (by name), `updated_on`, `time`, `subpath`, `old_name` and `updated_by` (the node that
made the change). An empty string matches every change. For example, the changes to Python and Blockly procedures:

```json
{"device": "procedure", "tags": {"$in": ["procedure:pyri", "procedure:blockly"]}}
```

Filters are evaluated by [mingo](https://github.com/kofrasa/mingo), run in QuickJS, with the same allowed operators
as [robotraconteur_mcp](https://github.com/johnwason/robotraconteur_mcp): query operators, and in `$expr`
arithmetic, comparison, logical, conditional, type, string, and simple array operators. Operators that run code, use
regular expressions, or loop over or build arrays are refused when the generator is created. To match a name in any
case, use `$expr` with `$toLower`, such as `{"$expr": {"$eq": [{"$toLower": "$name"}, "pick"]}}`. To update mingo,
change its version in `tools/update_filter_js.py`, and run it.

To keep a copy of variables up to date:

1. Start the generator, then read the variables with `getf_variable`, which returns a variable's value, info, and
   doc together, so `info.updated_on` is the value's.
2. Call `Next()` in a loop. For each change, read the variable again if the change's `updated_on` is newer than the
   one read, or remove it if it was deleted. A `renamed` change has the new name in `name` and the old one in
   `old_name` (`""` for other changes): move the variable, then treat it as a change to it. A change seen twice is
   harmless.
3. Reload every variable of `device` (every variable, if `device` is empty) on a `reset` change, which
   `delete_device` sends whatever the filter, and reload everything if `complete` is false: the client fell more
   than 10000 changes behind and missed some.
4. If the generator fails, such as when the service restarts, start again from step 1.

Every change to a variable, including its tags and doc, sets its `updated_on`, which increases with
every change.

## Importing and exporting files

`export_variables` writes variables to a file, and `import_variables` reads them from one. The service does the
conversion, so every client (the WebUI's Globals panel, `pyri-cli globals`, the VS Code extension) has the same
formats. `getf_variable_formats(datatypes)` lists them (with `datatypes`, only the ones that can export variables of
all those types).

| Format | Extension | Holds | Import |
| --- | --- | --- | --- |
| `rr-json` | `.json` | Any type, several variables | The file gives the types |
| `rr-json-b64` | `.json` | The same, with numeric data as base64 (`$b64value`): every bit kept, and smaller | The same |
| `txt` | `.txt` | One variable of a simple type: string, bool, a number, an array or a matrix | Needs the datatype |
| `csv` | `.csv` | One number, array (a row, or on import a column) or matrix (a row per line); no strings | Needs the datatype |

Plugins add formats (see below), such as images.

### Robot Raconteur JSON files

The JSON formats are the draft Robot Raconteur JSON encoding (the `robotraconteur-json` package). A file of one
variable is a value document; PyRI adds the variable's metadata in `$pyri-variable`, which other readers ignore:

```json
{
  "$schema": "https://robotraconteur.com/schemas/json/1.0/robotraconteur.schema.json",
  "$type": "double[]",
  "$pyri-variable": {"name": "x", "datatype": "double[]", "tags": [], "doc": "", "persistence": "normal",
                     "default_protection": "read_write"},
  "$value": [1.5, 2.0]
}
```

A file of several variables is a `varvalue{string}` document, with `$pyri-export` (format version, device, time and
exporter) at the root, and each variable's envelope in the map under its name:

```json
{
  "$schema": "https://robotraconteur.com/schemas/json/1.0/robotraconteur.schema.json",
  "$type": "varvalue{string}",
  "$pyri-export": {"format": 1, "device": "globals", "exported_on": "...", "exported_by": "..."},
  "$value": {
    "x": {"$type": "double[]", "$pyri-variable": {"datatype": "double[]", ...}, "$value": [1.5, 2.0]},
    "home": {"$type": "com.robotraconteur.robotics.joints.JointPosition", "$pyri-variable": {...}, "$value": {...}}
  }
}
```

Each envelope's `$type` is the variable's datatype (a `double` variable is `"double"`, not the `"double[]"` a
varvalue would report). Only the portable metadata is written: no uid, reset value or per-configuration values.
Service definitions
embedded in a file (`$robotraconteur-robdef`, written by `export_variables` with the option `robdefs`) are never
registered on import: the types must already be known to the service, from its plugins.

Files from other Robot Raconteur programs import too:

* Any value document (a `varvalue` is the same envelope): one variable, named from the file name.
* A `varvalue{string}` map without `$pyri-export`: one variable per entry, named by its key; with the import option
  `split` false, one `varvalue{string}` variable.
* Plain JSON without `$type`, such as `2.5` or `[1, 2, 3]`, with the `datatype` argument. Nested lists are a
  multidimensional array, a list per row.

### Import rules

* All or none: if a variable has an error, nothing is stored. A dry run (`dry_run`) checks the file and reports what
  would happen (`VariableImportResult.items`, with `action` add, overwrite, skip or error).
* Names: the `name` argument for a file of one variable, else the name in the file, else the file name.
  `select` imports only some variables of a file.
* An existing variable is skipped unless `overwrite`. Overwriting keeps its uid. A variable with a value per
  configuration, or that is protected (`const`, or not `read_write`), isn't overwritten: that is an error.
* Datatype: the `datatype` argument (needed for txt and csv), else on overwrite the existing variable's (when the
  value converts), else the file's. Simple types convert: numbers to other numbers (in range, and integers only from
  whole numbers), a scalar to and from a 1-element array, an array to and from a 1-dimensional `T[*]`. A named type
  the service doesn't know is an error.
* Tags that aren't defined are left out, with a note in the item's message.
* The import options `doc`, `tags` (`string{list}`), `persistence` and `default_protection` (their names, such as
  `"read_only"`) replace what the file says, or the defaults, for every imported variable
  (`pyri.util.variable_files.import_options` makes the options).
* The result's `extended` says what the service found in the file, so clients can ask the user (string values
  `"true"`/`"false"`; `variable_files.result_flags` reads them): `map` (a map without `$pyri-export`),
  `needs_datatype` (the file doesn't give the datatype, and none was given) and `metadata` (the file has PyRI's
  variable metadata). The WebUI and VS Code ask for the datatype, how to import a map, and the doc, tags,
  persistence and protection of a file without metadata.

### Sending files in parts

Files travel through generators in parts (`VariableFilePart`, up to 1 MiB, 256 KiB from PyRI's clients), as
`com.robotraconteur.resource` does, so no message is large. The first part has the file's info
(`VariableFileInfo`: filename, format, MIME type, total size); `data_offset` is the number of bytes before the part.
`export_variables` returns the parts; `import_variables` takes them, each `Next` returning the progress, and the
`Next` of the last part the result. `pyri.util.variable_files` has the helpers (`receive_file`, `send_file`,
`split_parts`, `make_part`, `PartAssembler`). The service holds at most 8 uploads at once, and drops one idle for
5 minutes when it needs the room.

### Format plugins

A package adds formats with a `pyri.plugins.variable_format` entry point: a factory
(`pyri.plugins.variable_format.PyriVariableFormatPluginFactory`) that declares its formats (`VariableFormatInfo`:
id, name, extensions, MIME type, whether it holds several variables or needs the datatype), says which datatypes it
can export, and converts whole files to and from variables. See the module's docstring for an example. The plugins
run in the variable storage service, which must have the package installed.

## Acknowledgment

This work was supported in part by Subaward No. ARM-TEC-19-01-F-24 from the Advanced Robotics for Manufacturing ("ARM") Institute under Agreement Number W911NF-17-3-0004 sponsored by the Office of the Secretary of Defense. ARM Project Management was provided by Christopher Adams. The views and conclusions contained in this document are those of the authors and should not be interpreted as representing the official policies, either expressed or implied, of either ARM or the Office of the Secretary of Defense of the U.S. Government. The U.S. Government is authorized to reproduce and distribute reprints for Government purposes, notwithstanding any copyright notation herein.

This work was supported in part by the New York State Empire State Development Division of Science, Technology and Innovation (NYSTAR) under contract C160142.

![](doc/figures/arm_logo.jpg) ![](doc/figures/nys_logo.jpg)

PyRI is developed by Rensselaer Polytechnic Institute, Wason Technology, LLC, and contributors.
