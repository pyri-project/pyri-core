"""The variable tag categories and tags of PyRI's core (pyri.plugins.variable_tags plugin)"""

from pyri.plugins.variable_tags import PyriVariableTagsPluginFactory, TagCategoryInfo, TagDefinitionInfo


class PyriCommonVariableTagsPluginFactory(PyriVariableTagsPluginFactory):
    def get_plugin_name(self):
        return "pyri-common"

    def get_tag_categories(self):
        return [
            TagCategoryInfo("kind", "What the variable's data is, such as a joint pose or an image", "#4e79a7"),
            TagCategoryInfo("procedure", "The language of a procedure", "#59a14f", cardinality="one"),
            TagCategoryInfo("user_module", "The language of a user module", "#59a14f", cardinality="one"),
            TagCategoryInfo(
                "bundle",
                "Groups related variables. The param is an optional key that orders the members, such as a sample "
                "index, or several comma-separated numbers (bundle:grid=2,7)",
                "#f28e2b",
                open_names=True,
                param_type="numbers",
            ),
            TagCategoryInfo("display", "How the user interface shows the variable", "#79706e"),
            TagCategoryInfo("system", "Used by PyRI itself", "#e15759"),
        ]

    def get_tag_definitions(self):
        return [
            TagDefinitionInfo("procedure", "pyri", "A PyRI (Python) procedure"),
            TagDefinitionInfo("procedure", "blockly", "A Blockly procedure"),
            TagDefinitionInfo(
                "user_module", "python", "A user module: a Python file of sandbox functions and procedures"
            ),
            TagDefinitionInfo(
                "display",
                "quiet",
                "Hidden in the flat lists: the variable shows under its bundles. Use Show quiet to see it. A device with "
                "the tag is hidden in the devices list while it is ready",
            ),
            TagDefinitionInfo(
                "display",
                "quiet_bundle",
                "The bundle named by the param (or, without a param, every bundle of the variable) gets no row of "
                "its own, if every member says so",
                param_type="string",
            ),
            TagDefinitionInfo("system", "active_device", "A device the device manager uses"),
            TagDefinitionInfo("system", "program", "The program the program master runs"),
            TagDefinitionInfo("system", "program_state", "The program master's state, such as the current step"),
            TagDefinitionInfo(
                "system",
                "program_running",
                "Exists while the program master runs a program: the configuration can't change then",
            ),
            TagDefinitionInfo("kind", "system_state", "The state of the devices, captured with other data"),
        ]


def get_variable_tags_factory():
    return PyriCommonVariableTagsPluginFactory()
