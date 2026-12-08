# Globals Blocks and Sandbox Functions

"Globals" section in the Blockly toolbox. Provides blocks and functions to read, write, create, and delete variables in the global variable table, and to work with their tags, bundles and configurations (see [tags_bundles_configurations.md](tags_bundles_configurations.md)). These functions and blocks are provided by the `pyri-common` package.

## global_variable_add

![](figures/blocks/global_variable_add.png)

    global_variable_add(global_name, datatype, value, persistence, reset_value, tags=None)

Adds a new variable to the global variable table. The variable must not
already exist.

Parameters:

* global_name (str): The name of the new global variable. Must match regex `^[a-zA-Z](?:\w*[a-zA-Z0-9])?$`.
* datatype (str): The type of the new variable. May be `number`, `array`, `matrix`, `string`, or
  a valid Robot Raconteur data type.
* value (Any): The new variable value
* persistence (str): The persistence of the new variable. May be `normal`, `temporary`,
  `persistent`, or `constant`.
* reset_value (Any): The reset value of the variable. May be `None` for no value.
* tags (list): Tags for the variable, such as `["kind:joint_pose", "bundle:poses=1"]`. May be `None`.

## global_variable_delete

![](figures/blocks/global_variable_delete.png)

    global_variable_delete(global_name)

Deletes a global variable

Parameters:

* global_name (str): The name of the global variable to delete

## global_variable_get

![](figures/blocks/global_variable_get.png)

    global_variable_get(global_name)

Get the value of a global variable from the global variable table.

Parameters:

* global_name (str): The name of the global variable

Return (Any): The value of the variable.

## global_variable_set

![](figures/blocks/global_variable_set.png)

    global_variable_set(global_name, value)

Set the value of a global variable in the global variable table. Global
variable must already exist, and the specified value must be compatible
with the global variable type.

Parameters:

* global_name (str): The name of the global variable
* value (Any): The new value of the global variable

## global_variable_tags

    global_variable_tags(global_name)

Get the tags of a global variable, such as `["kind:joint_pose", "bundle:poses=2"]`.

Parameters:

* global_name (str): The name of the global variable

Return (list): The tags

## global_variable_tag_add

    global_variable_tag_add(global_name, tag)

Add a tag to a global variable. The tag's category and name must be defined (see the Globals panel's Edit Tags).

Parameters:

* global_name (str): The name of the global variable
* tag (str): The tag, `category:name` or `category:name=param`

## global_variable_tag_remove

    global_variable_tag_remove(global_name, tag)

Remove a tag from a global variable. A tag's param is ignored: removing `bundle:poses` removes `bundle:poses=2`.

Parameters:

* global_name (str): The name of the global variable
* tag (str): The tag

## global_variables_with_tag

    global_variables_with_tag(tag)

The global variables with a tag. A tag without a param matches any param: `bundle:poses` matches
`bundle:poses=2`.

Parameters:

* tag (str): The tag, such as `kind:joint_pose`

Return (list): The names of the variables, sorted

## global_variable_query

    global_variable_query(filter)

Find global variables with a MongoDB query on each variable's name, datatype, doc, tags and more. For example
`global_variable_query({"tags": "kind:joint_pose"})`, or
`global_variable_query({"tags": {"$all": ["image_sequence:seq1", "kind:image"]}})`.

Parameters:

* filter (dict): The query

Return (list): The names of the matching variables, sorted

## global_variable_query_count

    global_variable_query_count(filter)

Count the global variables that match a MongoDB query (see `global_variable_query`).

Parameters:

* filter (dict): The query

Return (int): The number of matching variables

## global_bundle_names

    global_bundle_names(category='bundle')

List the bundles of global variables, or the bundles of a bundle attribute category, such as
`global_bundle_names("image_sequence")` for the image sequences.

Parameters:

* category (str): `bundle` (default) for every bundle, or a bundle attribute category

Return (list): The bundle names, sorted

## global_bundle_variables

    global_bundle_variables(bundle)

The global variables of a bundle, sorted by their keys (the param of `bundle:<name>=<key>`).

Parameters:

* bundle (str): The bundle name

Return (list): The variable names

## global_bundle_add

    global_bundle_add(bundle, global_name, key='')

Add a global variable to a bundle.

Parameters:

* bundle (str): The bundle name
* global_name (str): The name of the global variable
* key (str): The variable's key in the bundle, such as `3` (sorted as a number), or `""` for none

## global_bundle_remove

    global_bundle_remove(bundle, global_name)

Remove a global variable from a bundle. The variable is not deleted.

Parameters:

* bundle (str): The bundle name
* global_name (str): The name of the global variable

## config_current

    config_current()

The current configuration, such as `real` or `sim`. A per-configuration global variable has a value for each
configuration, and `global_variable_get` returns the current configuration's.

Return (str): The name of the current configuration

## global_variable_get_for_config

    global_variable_get_for_config(global_name, config)

Get the value of a per-configuration global variable in a configuration that may not be the current one.

Parameters:

* global_name (str): The name of the global variable
* config (str): The configuration

Return (Any): The value of the variable in the configuration
