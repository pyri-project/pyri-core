# The variable database in git (database trees)

A PyRI project lives in the variable database: procedures, user modules, globals, images, configurations and tags.
A *database tree* is that database written out as a folder of small text files, so it can be kept in git, pushed to
GitHub or GitLab, reviewed, and restored, completely or in part.

There are three ways to use it:

- **`pyri-cli db`**: export to a folder, or import from one (or from a zip file). It can also commit, push and import
  through a git server directly (`--repo`).
- **The WebUI Git button** on the Globals page, or **`pyri-cli db git`**: snapshots (commit and push), the history,
  and import from a commit. The variable storage service does the git work, with its own settings and token.
- **Your own git tools**, on a folder that `pyri-cli db export` keeps up to date.

## Layout

```
pyri_database.json                         the database: id, units, capabilities, current configuration, plugins
.gitattributes                             written by PyRI: payload files are stored exactly
variables/<device>/<name>.meta.json        a variable: datatype, doc, tags, metadata, configuration values
variables/<device>/<name>.<ext>            its value, such as pick.py, msg.txt, x.json or camera_image.png
variables/<device>/<name>.<part>.<ext>     extra files of a value, such as camera_image.image_info.json
variables/<device>/<name>.reset.<ext>      the reset value, when it differs from the value
variables/<device>/<name>.config.<config>.<ext>        a per-configuration variable's value in one configuration
configurations/<name>.meta.json            a configuration
tag_categories/<category>.meta.json        a tag category, with its tag definitions
```

- There is one folder for each top-level table (variables, configurations, tag categories), and one subfolder of
  `variables` for each device (`globals`, `procedure`, `user_module`, ...).
- The rest of the database is nested in its parent's meta file: a variable's tags, its per-configuration values and
  its permissions are in the variable's meta file, and tag definitions are in their category's meta file. So
  `git log variables/globals/speed.*` is the whole history of the variable `speed`.
- Temporary variables are left out, unless `--include-temporary` is given.
- Every file is JSON written one value per line (no indentation), so a change to one number is a one-line diff.
- Nothing in the tree changes when nothing in the database changed: there is no export time or counter in it.
- File names: characters other than `A-Z a-z 0-9 _ . -`, and a leading `.`, are written as `%XX` (UTF-8). When two
  names in a folder differ only in case, the second one gets a `~<id>` suffix. The name in the meta file is the real
  one: import never reads names from file names.

### The value files

Each value is written by a *format*. Plugins add formats; the one with the highest priority for the value's type
and tags is used.

| Format | Plugin | Used for | Files |
|---|---|---|---|
| `python` | pyri-variable-storage | strings tagged `procedure:pyri` or `user_module:python` | `<name>.py` |
| `blockly-json` | pyri-variable-storage | strings tagged `procedure:blockly` | `<name>.blockly.json` |
| `text` | pyri-variable-storage | other strings | `<name>.txt` |
| `image` | pyri-vision | `CompressedImage` (PNG or JPEG), and `Image` in mono8, mono16, bgr888 or bgra8888 (as PNG) | `<name>.png` or `.jpg`, and `<name>.image_info.json` |
| `rr-json` | pyri-variable-storage | everything else | `<name>.json` |
| `rr-binary` | pyri-variable-storage | values that can't be written another way | `<name>.rrbin` |

- `python`, `blockly-json` and `text` files hold the string's exact bytes.
- `rr-json` is Robot Raconteur JSON. Numeric arrays longer than 128 elements are written as one base64 line
  (`$b64value`), since a big array one number per line is a large file that doesn't diff usefully. Shorter arrays,
  such as joint vectors and poses, are one number per line. Change the threshold with `--b64-threshold N` (-1: never
  base64). The value used is recorded in `pyri_database.json`. Import reads both forms.
- After a format writes a value, the export reads the files back and compares the value. If it differs (a format
  that would lose data), the value is written as `rr-json`, with a warning.

### Meta files

A variable's meta file (an example, `variables/globals/x.meta.json`):

```json
{
"name": "x",
"device": "globals",
"uid": "ad1f2pc6sw70w734",
"datatype": "double",
"doc": "",
"persistence": "normal",
"default_protection": "read_write",
"tags": [
"station:cell1"
],
"per_configuration": false,
"required_capabilities": "",
"created_on": 1797272362338932991,
"payload": {
"plugin": "pyri-variable-storage",
"format": "rr-json",
"files": {
"main": "x.json"
}
}
}
```

- `created_on` is in nanoseconds since 1970 (UTC).
- `payload` says which plugin and format read the value back, and lists its files (`main`, and any other parts the
  format writes). When the reset value differs, `payload.reset` lists its files.
- A per-configuration variable has `configurations` instead of `payload`: each configuration's `payload`.
- `source` is there when the value names the sensor or device it came from (`{name, uuid}`).
- `user_permissions` and `group_permissions` are there when the variable has any.

#### Timestamps

By default, the tree has no record of when a variable was last changed or by whom (`updated_on`, `updated_by`,
`created_by`): git's history is that record. So changing a value changes only its payload file, and restoring an old
commit and exporting again gives that commit's files back.

- **Import from git** (the WebUI's History, `pyri-cli db import --repo`): the missing fields come from the history
  of the imported commit. `updated_on` and `updated_by` are the time and author of the latest commit that changed
  the variable's files (a configuration value: its own files), and `created_by` is the author of the commit that
  added it. The times are the snapshots' commit times, so they are a little after the changes.
- **Import from a folder in a git working copy:** the same, from the history of `HEAD`. A variable with a change
  that isn't committed yet (a modified or untracked file) gets the import time instead.
- **Import from another folder, or a zip file:** an added variable was updated at the time of the import, by the
  importing client.
- **`--include-timestamps`** (export), or **Include timestamps** in the WebUI's Git settings, writes the fields into
  the meta files, in nanoseconds and as `{name, uuid}` of the client node, for an exact backup. A value change then
  changes its meta file too.

`pyri_database.json` holds the database's `database_info` (id, units, format version), its capabilities, the current
configuration, the export options and, in `plugins`, each plugin the tree's values need, with its package and
version. Import says which package to install when a plugin is missing.

## pyri-cli

```
pyri-cli db formats
pyri-cli db export FOLDER [--include-temporary] [--include-timestamps] [--b64-threshold N] [--lfs] [--no-verify] [--commit [-m MSG] [--push]]
pyri-cli db import FOLDER|ZIP [-s SELECT]... [--overwrite] [--prune] [--dry-run] [--set-current-configuration] [-v]
pyri-cli db check FOLDER|ZIP [-v]
```

Both commands connect to the variable storage service like the other `pyri-cli` commands, or work on a database
file with `--database FILE` and no service. Stop the service before importing into its file.

**Export** writes the tree into the folder. It writes only the files that changed and deletes the tree files that
are gone (a deleted variable), and leaves other files alone (`.git`, a README, ...). With `--commit`, the folder must
be a git work tree: the tree files are committed (`-m` gives the message), and `--push` pushes the commit.

- `--lfs` stores images and other binary files with git LFS (`.gitattributes` rules). The server must support LFS,
  and committing (`--commit`, `--repo`) needs git-lfs installed: PyRI sets it up in the working copy. Importing a
  tree stored with LFS needs git-lfs too; without it, the import stops and says so.
- `--no-verify` skips reading each value back (faster, for a large database).

**Import** compares the tree with the database, prints what would change, and applies it in one transaction: if any
entry has an error, nothing is imported.

- `added`: in the tree, not in the database. Variables keep their uid and `created_on` (and the other times, see
  [Timestamps](#timestamps)), so restoring a tree into an empty database gives the same database.
- `changed`: in both, but different. The message says what differs (value, reset, tags, doc, metadata,
  `config:<name>`). Changed entries are only replaced with `--overwrite`; without it, the import stops and lists them.
- `unchanged`: hidden unless `-v`.
- `deleted`: with `--prune`, the selected variables that the tree doesn't have are deleted.
- `--dry-run` shows the changes and changes nothing.
- `-s/--select` imports only some entries (repeat it for more). A selection is a tree path or folder
  (`variables/procedure/`), `device/name` (`globals/speed`), `device/` (every variable of a device), or a glob
  (`variables/globals/cam*`). Configurations and tag categories that the selected variables need are added too.
- Configurations missing from the database are added, but the current configuration stays the same, unless
  `--set-current-configuration`.
- `--database FILE` with a file that doesn't exist makes a new database from the tree, in the tree's current
  configuration. When the import fails, or with `--dry-run`, no file is left behind.

**Check** reads a tree and imports it into an empty database in memory, without a service or a database file. It
lists the errors (`-v`: every entry) and exits with 1 if there are any, so it fits in a CI job or a pre-commit hook
of a repository that other tools write to. The payload formats are the ones installed where it runs.

### Talking to a git server directly

With `--repo URL [--branch B]` instead of a folder, `pyri-cli` keeps a working copy of the repository in its cache
folder and uses your own git credentials:

```
pyri-cli db export --repo https://github.com/my-org/cell1-project.git -m "Tuned the pick offsets"
pyri-cli db import --repo https://github.com/my-org/cell1-project.git --ref v1.2 --dry-run
```

Export commits and pushes (`--no-push`: commit only). Import reads the tree at `--ref` (a commit, tag or branch;
default: the branch).

## The WebUI Git button

The **Git** button on the Globals page opens a dialog with three tabs:

- **Snapshot**: write the database to the repository, commit it with a message, and push it.
- **History**: the branch's commits. **Import...** compares a commit with the database and lists the entries that
  differ. Check the ones to import, choose whether to replace the entries that differ and whether to delete variables
  that the snapshot doesn't have, then **Import**.
- **Settings**: the remote URL, branch, commit author, and access token. The token is kept on the PyRI computer
  only: the WebUI can replace or remove it, but never read it back. Two options say how snapshots write the tree:
  - **Store images with git LFS** (needs git-lfs on the PyRI computer, and LFS on the server). Turning it on or off
    the next snapshot stores the existing images the new way too.
  - **Include timestamps** (off by default; see [Timestamps](#timestamps)).

  They are settings rather than snapshot choices, because switching one changes many files at once.

The dialog opens on Settings until a remote is set. Without a remote, snapshots are commits on the PyRI computer
only.

The variable storage service keeps the git state in a folder next to the database file, `<database file>.pyri-git`
(`config.json` with the settings and token, readable only by the service's user, and `repo/`, the working copy).
Change the folder with the service's `--git-dir DIR` option (`--db-git-dir` for `pyri-core`), or turn git off with
`--no-git` (`--db-no-git`). The button is disabled when git is off or the `git` command isn't installed.

### From the command line: pyri-cli db git

`pyri-cli db git` does what the dialog does, through the service, so a laptop or a CI job can take the cell's
snapshot or restore from it without git access of its own:

```
pyri-cli db git status
pyri-cli db git settings --remote-url https://github.com/my-org/cell1-project.git --author-name "Cell 1"
pyri-cli db git set-token < token.txt
pyri-cli db git snapshot -m "Tuned the pick offsets"
pyri-cli db git history
pyri-cli db git import 3f2a9c1 --dry-run
pyri-cli db git import 3f2a9c1 -s globals/pick_offset --overwrite
```

* `settings` prints the settings; its options (`--remote-url`, `--branch`, `--author-name`, `--author-email`,
  `--token-username`, `--lfs`/`--no-lfs`, `--timestamps`/`--no-timestamps`) change those, and keep the others.
* `set-token` reads the token from standard input, never from the command line, so it stays out of the shell history;
  `clear-token` removes it.
* `snapshot -m MSG` commits, and pushes when a remote is set (`--no-push` not to). `--lfs` and `--timestamps` change
  the settings for this snapshot only.
* `history [-n N]` lists the latest commits, newest first.
* `import COMMIT` imports from a commit, as the dialog's Import does: `-s ENTRY` (repeatable) for only some entries,
  `--overwrite` to replace the entries that differ, `--prune` to delete what the commit doesn't have, `--dry-run` to
  see what would happen. If an entry has an error, or differs without `--overwrite`, nothing is stored and the exit
  code is 1.

All take `--json` and the connection options. `db git` is not `db export --repo`: there, git runs where pyri-cli runs,
with that computer's credentials, and the service's history doesn't see it. In Python, the same functions are
`client.database_git` of [pyri.client](python_client.md).

### For Robot Raconteur programs

Programs use the same functions through the variable storage's objref `git`, a `tech.pyri.git.DatabaseGit`
(`getf_status`, `getf_settings`, `setf_settings`, `setf_token`, `clear_token`, `snapshot`, `getf_history`,
`import_commit`; see `tech.pyri.git.robdef` in pyri-variable-storage):

```python
git = variable_storage.get_git()
result = git.snapshot("Tuned the pick offsets", True, {})
```

### A folder instead of a server

The remote can also be a folder on the PyRI computer, such as a USB drive or a mounted network share:
`/media/usb/cell1.git`, `C:\backups\cell1.git`, or a `file://` URL. The path is on the computer that runs PyRI's
services, not the one with the browser. If the folder doesn't exist, or is empty, the first snapshot makes it a bare
git repository. It can then be cloned like any other repository, or pushed on to a server later.

### Setting up a git server

Create an empty repository (or one with a README) on the server, then give PyRI an access token that can push to it:

- **GitHub**: a fine-grained personal access token for that one repository, with *Contents: Read and write*. The
  remote URL is `https://github.com/<owner>/<repo>.git`.
- **GitLab**: a project access token with the `write_repository` scope and the *Developer* role (or a personal
  token with `write_repository`). The remote URL is `https://gitlab.example.com/<group>/<project>.git`.

The token goes in Settings, not in the URL: URLs with a user name or password are refused. The token user name is
ignored by GitHub and GitLab; other servers may need the account name. `ssh://` remotes work when the service's user
has an SSH key that the server accepts.

When someone else pushed to the branch since the last snapshot, the snapshot is made on top of their commit. If the
history was rewritten (a force push), the working copy follows the server, with a warning.

## Writing trees with other tools

A tree is plain files, so a script, a code generator or a CAD exporter can write one, or change one that PyRI
exported, and PyRI imports it. A tree that another tool writes needs only a few fields; import fills in the rest:

| File | Required | Filled in when missing |
|---|---|---|
| `pyri_database.json` | `format`, `format_version` | `database`: when given, its format version and units must match the database |
| variable meta | `name`, `device`, `datatype`, and `payload` (or `configurations` when `per_configuration` is true) | `uid` (an existing variable keeps its own, a new one gets a new one), `created_on` and `updated_on` (see [Timestamps](#timestamps)), `doc` `""`, `persistence` `normal`, `default_protection` `read_write`, `tags` `[]`, `per_configuration` false, `required_capabilities` `""` |
| `payload` | `format`, `files.main` | `plugin` (the format picks the plugin) |
| configuration meta | `name` | `doc` `""`, `created_on` (the import time) |
| tag category meta | `category` | `source` `user`, `cardinality` `many`, `param_type` `none`, `open_names` and `bundle_attribute` false; a definition's `source` `user` |

Import never guesses a format from a file name: the meta file names the format and lists the files. So a meta file is
needed for each variable, and its payload files are written in that format (`pyri-cli db formats` lists them).

A minimal tree with a procedure, a global and a configuration:

```
my_cell/
  pyri_database.json
  configurations/sim.meta.json
  variables/procedure/pick.meta.json
  variables/procedure/pick.py
  variables/globals/speed.meta.json
  variables/globals/speed.json
```

```json
pyri_database.json:
{"format": "pyri-database-tree", "format_version": 1, "current_configuration": "sim"}

configurations/sim.meta.json:
{"name": "sim", "doc": "The simulator"}

variables/procedure/pick.meta.json:
{"name": "pick", "device": "procedure", "datatype": "string", "tags": ["procedure:pyri"],
 "payload": {"format": "python", "files": {"main": "pick.py"}}}

variables/globals/speed.meta.json:
{"name": "speed", "device": "globals", "datatype": "double",
 "payload": {"format": "rr-json", "files": {"main": "speed.json"}}}

variables/globals/speed.json:
{"$type": "double", "$value": 0.25}
```

`pick.py` is the procedure's source. An `rr-json` file is a Robot Raconteur JSON document: `$type` and `$value`
(plus `$schema`, which PyRI writes and import doesn't need). A structure such as a pose is written the same way; the
easiest way to see the form of a type is to export a database that has one.

Then check the tree, and build a new database from it, or import it into a running PyRI:

```
pyri-cli db check my_cell
pyri-cli db import my_cell --database my_cell.db
pyri-cli db import my_cell --dry-run
```

Importing the same tree again reports every entry as `unchanged`: the defaults match what import stored. A tool can
keep writing only the fields it cares about, and `pyri-cli db export` writes the complete files back.

### JSON Schemas

The JSON files have JSON Schemas (draft 2020-12), installed with pyri-common in `pyri/util/database_tree_schemas/`:
`root.schema.json`, `variable.schema.json`, `configuration.schema.json` and `tag_category.schema.json`. Python code
loads them with `pyri.util.database_tree.schema(kind)`, and `schema_kind(path)` says which one a tree path uses:

```python
import json, pathlib, jsonschema
from pyri.util import database_tree as dt

tree = pathlib.Path("my_cell")
for f in tree.rglob("*.json"):
    kind = dt.schema_kind(f.relative_to(tree).as_posix())
    if kind:
        jsonschema.validate(json.loads(f.read_text()), dt.schema(kind))
```

To get completion and checks in an editor, map the file patterns to the schema files; in VS Code, with
`json.schemas` in the settings (`variables/**/*.meta.json` to `variable.schema.json`, and so on). The schemas check
the shape of each file. `pyri-cli db check` also checks what needs the database or the plugins: types, tags,
formats and the payload files.

## Payload format plugins

A plugin package adds formats with the `pyri.plugins.database_value_format` entry point. See
[pyri/plugins/database_value_format.py](https://github.com/pyri-project/pyri-core/blob/master/pyri-common/src/pyri/plugins/database_value_format.py)
for the API, and the image format of pyri-vision
([database_formats.py](https://github.com/pyri-project/pyri-vision/blob/master/pyri-vision/src/pyri/vision/database_formats.py))
for an example that writes two files per value.

```python
from pyri.plugins.database_value_format import (
    PyriDatabaseValueFormatPluginFactory,
    DatabaseValueFormatInfo,
    DatabaseValuePart,
)


class MyFormats(PyriDatabaseValueFormatPluginFactory):
    def get_plugin_name(self):
        return "my-plugin"

    def get_formats(self):
        return [DatabaseValueFormatInfo("my-format", "My format", [".my"], binary=True)]

    def select_format(self, datatype, tags):
        # (format, priority): the highest priority wins, rr-json is 0
        return ("my-format", 10) if datatype == "experimental.my.MyType" else None

    def export_value(self, format, ctx, datatype, tags, value):
        # {part: DatabaseValuePart}: "main" is <name>.<ext>, other parts are <name>.<part>.<ext>.
        # Return None to leave the value to the next format.
        return {"main": DatabaseValuePart(encode(value), ".my", binary=True)}

    def import_value(self, format, ctx, parts, datatype):
        # parts: {part: bytes}, every part export wrote
        return decode(ctx, parts["main"])


def get_database_value_format_factory():
    return MyFormats()
```

```toml
[project.entry-points."pyri.plugins.database_value_format"]
my-plugin-database-formats = "my_plugin.database_formats:get_database_value_format_factory"
```

- `ctx` is a `VariableFormatContext` (the node, to make structures, and `options`, with `b64_threshold`).
- Part names are lowercase letters, digits and `_`; `reset`, `config` and `meta` are reserved.
- Raise `DatabaseValueFormatError` when a value can't be written: the next format is used, with a warning. A value
  that doesn't read back exactly is also written by the next format, so a format can never lose data.
- A tree records the plugin and package of each value's format: importing it needs that plugin installed.
