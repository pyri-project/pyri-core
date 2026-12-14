from ast import arg
from pyri.plugins.blockly import (
    PyriBlocklyPluginFactory,
    PyriBlocklyBlock,
    PyriBlocklyCategory,
    add_blockly_block,
    PyriBlocklyBlockArgument,
    PyriBlocklyBlockFunctionSelector,
    add_blockly_category,
    pick_field,
    number_shadow,
)
from pyri.plugins.blockly import PyriBlocklyBlockArgumentInterpretation as argtype
from typing import List, Dict, NamedTuple, TYPE_CHECKING
from ..sandbox_functions import sandbox_functions


def _get_blocks() -> Dict[str, PyriBlocklyBlock]:
    blocks = {}

    add_blockly_block(
        blocks,
        category="Time",
        blockly_json={
            "type": "time_wait",
            "message0": "Wait %1 seconds",
            "args0": [{"type": "field_number", "name": "WAIT_TIME", "value": 1, "min": 0}],
            "previousStatement": None,
            "nextStatement": None,
            "colour": 65,
            "tooltip": "Wait a specified number of seconds",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.time_wait, "WAIT_TIME"),
    )

    add_blockly_block(
        blocks,
        category="Time",
        blockly_json={
            "type": "time_wait_for_completion",
            "message0": "wait for device %1 action to complete with %2 second timeout",
            "args0": [
                pick_field("DEVICE_NAME", "robot", "device"),
                {"type": "field_number", "name": "TIMEOUT", "value": 15, "min": 0, "max": 3600},
            ],
            "previousStatement": None,
            "nextStatement": None,
            "colour": 65,
            "tooltip": "Wait for device action to complete with timeout specified in seconds",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.time_wait_for_completion, "DEVICE_NAME", "TIMEOUT"),
    )

    add_blockly_block(
        blocks,
        category="Time",
        blockly_json={
            "type": "time_wait_for_completion_all",
            "message0": "wait for device actions to complete with %1 second timeout",
            "args0": [{"type": "field_number", "name": "TIMEOUT", "value": 15, "min": 0, "max": 3600}],
            "previousStatement": None,
            "nextStatement": None,
            "colour": 65,
            "tooltip": "Wait for all device actions to complete with timeout specified in seconds",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.time_wait_for_completion_all, "TIMEOUT"),
    )

    add_blockly_block(
        blocks,
        category="Linalg",
        blockly_json={
            "type": "linalg_vector",
            "message0": "new vector [ %1 ]",
            "args0": [{"type": "field_input", "name": "VECTOR", "text": ""}],
            "output": None,
            "colour": 230,
            "tooltip": "Create a new vector",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.linalg_vector, "VECTOR"),
        sandbox_function_arguments=[
            PyriBlocklyBlockArgument(
                blockly_arg_name="VECTOR", sandbox_function_arg_name="vector", arg_interpretation=argtype.QUOTE
            )
        ],
    )
    add_blockly_block(
        blocks,
        category="Linalg",
        blockly_json={
            "type": "linalg_matrix",
            "message0": "new matrix %1 ",
            "args0": [{"type": "field_input", "name": "MATRIX", "text": ""}],
            "output": None,
            "colour": 230,
            "tooltip": "Create a new matrix",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.linalg_matrix, "MATRIX"),
        sandbox_function_arguments=[
            PyriBlocklyBlockArgument(
                blockly_arg_name="MATRIX", sandbox_function_arg_name="string_matrix", arg_interpretation=argtype.QUOTE
            )
        ],
    )
    add_blockly_block(
        blocks,
        category="Linalg",
        blockly_json={
            "type": "linalg_fill_vector",
            "message0": "fill vector length %1 with value %2 %3",
            "args0": [
                {"type": "input_value", "name": "M", "check": "Number"},
                {"type": "input_value", "name": "VALUE", "check": "Number"},
                {"type": "input_dummy", "align": "CENTRE"},
            ],
            "output": None,
            "colour": 230,
            "tooltip": "Create vector with length m and fill with value",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.linalg_fill_vector, "M", "VALUE"),
    )
    add_blockly_block(
        blocks,
        category="Linalg",
        blockly_json={
            "type": "linalg_fill_matrix",
            "message0": "fill matrix size %1 , %2 with value %3 %4",
            "args0": [
                {"type": "input_value", "name": "M", "check": "Number"},
                {"type": "input_value", "name": "N", "check": "Number"},
                {"type": "input_value", "name": "VALUE", "check": "Number"},
                {"type": "input_dummy", "align": "CENTRE"},
            ],
            "output": None,
            "colour": 230,
            "tooltip": "Create matrix with size m,n and fill with value",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.linalg_fill_matrix, "M", "N", "VALUE"),
    )
    add_blockly_block(
        blocks,
        category="Linalg",
        blockly_json={
            "type": "linalg_unary_op",
            "message0": "%1 %2",
            "args0": [
                {
                    "type": "field_dropdown",
                    "name": "OP",
                    "options": [
                        ["transpose", "TRANSPOSE"],
                        ["inverse", "INVERSE"],
                        ["negative", "NEGATIVE"],
                        ["determinant", "DETERMINANT"],
                        ["conjugate", "CONJUGATE"],
                        ["eigenvalues", "EIGENVALUES"],
                        ["eigenvectors", "EIGENVECTORS"],
                        ["min", "MIN"],
                        ["max", "MAX"],
                        ["argmin", "ARGMIN"],
                        ["argmax", "ARGMAX"],
                        ["pinv", "PINV"],
                        ["trace", "TRACE"],
                        ["diag", "DIAG"],
                        ["hat", "HAT"],
                        ["sum", "SUM"],
                        ["multiply", "MULTIPLY"],
                        ["norm", "NORM"],
                        ["normalize", "NORMALIZE"],
                        ["abs", "ABS"],
                        ["sqrt", "SQRT"],
                        ["rank", "RANK"],
                        ["condition number", "COND"],
                        ["inverse condition number", "INVCOND"],
                        ["svd [U, S, Vh]", "SVD"],
                        ["mean", "MEAN"],
                        ["standard deviation", "STD"],
                    ],
                },
                {"type": "input_value", "name": "INPUT"},
            ],
            "output": None,
            "colour": 230,
            "tooltip": "Linear algebra unary op",
            "helpUrl": "",
        },
        sandbox_function_name_selector=PyriBlocklyBlockFunctionSelector(
            selector_field="OP",
            sandbox_function_names={
                "TRANSPOSE": "linalg_matrix_transpose",
                "INVERSE": "linalg_matrix_inv",
                "NEGATIVE": "linalg_negative",
                "DETERMINANT": "linalg_matrix_det",
                "CONJUGATE": "linalg_matrix_conj",
                "EIGENVALUES": "linalg_matrix_eigenvalues",
                "EIGENVECTORS": "linalg_matrix_eigenvectors",
                "MIN": "linalg_min",
                "MAX": "linalg_max",
                "ARGMIN": "linalg_argmin",
                "ARGMAX": "linalg_argmax",
                "PINV": "linalg_matrix_pinv",
                "TRACE": "linalg_matrix_trace",
                "DIAG": "linalg_matrix_diag",
                "HAT": "linalg_hat",
                "SUM": "linalg_sum",
                "MULTIPLY": "linalg_multiply",
                "NORM": "linalg_norm",
                "NORMALIZE": "linalg_normalize",
                "ABS": "linalg_abs",
                "SQRT": "linalg_sqrt",
                "RANK": "linalg_matrix_rank",
                "COND": "linalg_matrix_cond",
                "INVCOND": "linalg_matrix_inv_cond",
                "SVD": "linalg_matrix_svd",
                "MEAN": "linalg_mean",
                "STD": "linalg_std",
            },
        ),
        sandbox_function_arguments=[
            PyriBlocklyBlockArgument(
                blockly_arg_name="INPUT", sandbox_function_arg_name="input", arg_interpretation=argtype.CODE
            )
        ],
    )

    add_blockly_block(
        blocks,
        category="Linalg",
        blockly_json={
            "type": "linalg_binary_op",
            "message0": "%1 %2 %3 %4",
            "args0": [
                {"type": "input_value", "name": "A"},
                {
                    "type": "field_dropdown",
                    "name": "OP",
                    "options": [
                        ["matrix add", "MATRIXADD"],
                        ["matrix subtract", "MATRIXSUB"],
                        ["matrix multiply", "MATRIXMULT"],
                        ["element add", "ELEMENTADD"],
                        ["element subtract", "ELEMENTSUB"],
                        ["element multiply", "ELEMENTMULT"],
                        ["element divide", "ELEMENTDIV"],
                        ["dot", "DOT"],
                        ["cross", "CROSS"],
                        ["matrix solve", "MATRIXSOLVE"],
                        ["distance to", "DISTANCE"],
                        ["angle between", "ANGLE"],
                        ["least squares solve", "LSTSQ"],
                    ],
                },
                {"type": "input_value", "name": "B"},
                {"type": "input_dummy"},
            ],
            "output": None,
            "colour": 230,
            "tooltip": "Linear algebra binary op",
            "helpUrl": "",
        },
        sandbox_function_name_selector=PyriBlocklyBlockFunctionSelector(
            selector_field="OP",
            sandbox_function_names={
                "MATRIXADD": "linalg_matrix_add",
                "MATRIXSUB": "linalg_matrix_subtract",
                "MATRIXMULT": "linalg_matrix_multiply",
                "ELEMENTADD": "linalg_elem_add",
                "ELEMENTSUB": "linalg_elem_subtract",
                "ELEMENTMULT": "linalg_elem_multiply",
                "ELEMENTDIV": "linalg_elem_divide",
                "DOT": "linalg_dot",
                "CROSS": "linalg_cross",
                "MATRIXSOLVE": "linalg_matrix_solve",
                "DISTANCE": "linalg_distance",
                "ANGLE": "linalg_angle_between",
                "LSTSQ": "linalg_matrix_lstsq",
            },
        ),
        sandbox_function_arguments=[
            PyriBlocklyBlockArgument(
                blockly_arg_name="A", sandbox_function_arg_name="a", arg_interpretation=argtype.CODE
            ),
            PyriBlocklyBlockArgument(
                blockly_arg_name="B", sandbox_function_arg_name="b", arg_interpretation=argtype.CODE
            ),
        ],
    )

    add_blockly_block(
        blocks,
        category="Linalg",
        blockly_json={
            "type": "linalg_vector_get",
            "message0": "in vector %1 get element %2 %3",
            "args0": [
                {"type": "input_value", "name": "VECTOR"},
                {"type": "input_value", "name": "M", "check": "Number"},
                {"type": "input_dummy"},
            ],
            "output": None,
            "colour": 230,
            "tooltip": "Get vector element m",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.linalg_vector_get_elem, "VECTOR", "M"),
    )

    add_blockly_block(
        blocks,
        category="Linalg",
        blockly_json={
            "type": "linalg_vector_set",
            "message0": "in vector %1 set element %2 as %3 %4",
            "args0": [
                {"type": "input_value", "name": "VECTOR"},
                {"type": "input_value", "name": "M", "check": "Number"},
                {"type": "input_value", "name": "VALUE", "check": "Number"},
                {"type": "input_dummy"},
            ],
            "output": None,
            "colour": 230,
            "tooltip": "Set vector element m",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.linalg_vector_set_elem, "VECTOR", "M", "VALUE"),
    )

    add_blockly_block(
        blocks,
        category="Linalg",
        blockly_json={
            "type": "linalg_vector_length",
            "message0": "length of vector %1",
            "args0": [{"type": "input_value", "name": "VECTOR"}],
            "output": None,
            "colour": 230,
            "tooltip": "Get length of vector",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.linalg_vector_len, "VECTOR"),
    )

    add_blockly_block(
        blocks,
        category="Linalg",
        blockly_json={
            "type": "linalg_matrix_get",
            "message0": "in matrix %1 get element %2 , %3 %4",
            "args0": [
                {"type": "input_value", "name": "MATRIX"},
                {"type": "input_value", "name": "M", "check": "Number"},
                {"type": "input_value", "name": "N", "check": "Number"},
                {"type": "input_dummy"},
            ],
            "output": None,
            "colour": 230,
            "tooltip": "Get matrix element m x n",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.linalg_matrix_get_elem, "MATRIX", "M", "N"),
    )

    add_blockly_block(
        blocks,
        category="Linalg",
        blockly_json={
            "type": "linalg_matrix_set",
            "message0": "in matrix %1 set element %2 , %3 as %4 %5",
            "args0": [
                {"type": "input_value", "name": "MATRIX"},
                {"type": "input_value", "name": "M", "check": "Number"},
                {"type": "input_value", "name": "N", "check": "Number"},
                {"type": "input_value", "name": "VALUE", "check": "Number"},
                {"type": "input_dummy"},
            ],
            "output": None,
            "colour": 230,
            "tooltip": "Set matrix element m x n",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.linalg_matrix_set_elem, "MATRIX", "M", "N", "VALUE"),
    )

    add_blockly_block(
        blocks,
        category="Linalg",
        blockly_json={
            "type": "linalg_matrix_size",
            "message0": "size of matrix %1",
            "args0": [{"type": "input_value", "name": "MATRIX"}],
            "output": None,
            "colour": 230,
            "tooltip": "Size of matrix",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.linalg_matrix_size, "MATRIX"),
    )

    add_blockly_block(
        blocks,
        category="Linalg",
        blockly_json={
            "type": "linalg_identity",
            "message0": "identity matrix size %1",
            "args0": [{"type": "input_value", "name": "N", "check": "Number"}],
            "output": None,
            "colour": 230,
            "tooltip": "Create an n x n identity matrix",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.linalg_identity, "N"),
        toolbox_inputs={"N": number_shadow(3)},
    )

    add_blockly_block(
        blocks,
        category="Linalg",
        blockly_json={
            "type": "linalg_vector_slice",
            "message0": "in vector %1 get elements from %2 up to %3 %4",
            "args0": [
                {"type": "input_value", "name": "VECTOR"},
                {"type": "input_value", "name": "START", "check": "Number"},
                {"type": "input_value", "name": "END", "check": "Number"},
                {"type": "input_dummy"},
            ],
            "output": None,
            "colour": 230,
            "tooltip": "Get the elements from index start up to, but not including, index end. Indexes start at 0.",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.linalg_vector_slice, "VECTOR", "START", "END"),
        toolbox_inputs={"START": number_shadow(0), "END": number_shadow(3)},
    )

    add_blockly_block(
        blocks,
        category="Linalg",
        blockly_json={
            "type": "linalg_concatenate",
            "message0": "join vectors %1 and %2 %3",
            "args0": [
                {"type": "input_value", "name": "A"},
                {"type": "input_value", "name": "B"},
                {"type": "input_dummy"},
            ],
            "output": None,
            "colour": 230,
            "tooltip": "Join two vectors end to end",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.linalg_concatenate, "A", "B"),
    )

    add_blockly_block(
        blocks,
        category="Linalg",
        blockly_json={
            "type": "linalg_matrix_get_vector",
            "message0": "in matrix %1 get %2 %3 %4",
            "args0": [
                {"type": "input_value", "name": "MATRIX"},
                {"type": "field_dropdown", "name": "OP", "options": [["row", "ROW"], ["column", "COLUMN"]]},
                {"type": "input_value", "name": "I", "check": "Number"},
                {"type": "input_dummy"},
            ],
            "output": None,
            "colour": 230,
            "tooltip": "Get a row or column of a matrix. Indexes start at 0.",
            "helpUrl": "",
        },
        sandbox_function_name_selector=PyriBlocklyBlockFunctionSelector(
            selector_field="OP",
            sandbox_function_names={"ROW": "linalg_matrix_get_row", "COLUMN": "linalg_matrix_get_column"},
        ),
        sandbox_function_arguments=[
            PyriBlocklyBlockArgument(blockly_arg_name="MATRIX", sandbox_function_arg_name="a"),
            PyriBlocklyBlockArgument(blockly_arg_name="I", sandbox_function_arg_name="i"),
        ],
        toolbox_inputs={"I": number_shadow(0)},
    )

    add_blockly_block(
        blocks,
        category="Linalg",
        blockly_json={
            "type": "linalg_matrix_set_vector",
            "message0": "in matrix %1 set %2 %3 as %4 %5",
            "args0": [
                {"type": "input_value", "name": "MATRIX"},
                {"type": "field_dropdown", "name": "OP", "options": [["row", "ROW"], ["column", "COLUMN"]]},
                {"type": "input_value", "name": "I", "check": "Number"},
                {"type": "input_value", "name": "VALUE"},
                {"type": "input_dummy"},
            ],
            "output": None,
            "colour": 230,
            "tooltip": "Set a row or column of a matrix. Returns a copy of the matrix with the change.",
            "helpUrl": "",
        },
        sandbox_function_name_selector=PyriBlocklyBlockFunctionSelector(
            selector_field="OP",
            sandbox_function_names={"ROW": "linalg_matrix_set_row", "COLUMN": "linalg_matrix_set_column"},
        ),
        sandbox_function_arguments=[
            PyriBlocklyBlockArgument(blockly_arg_name="MATRIX", sandbox_function_arg_name="a"),
            PyriBlocklyBlockArgument(blockly_arg_name="I", sandbox_function_arg_name="i"),
            PyriBlocklyBlockArgument(blockly_arg_name="VALUE", sandbox_function_arg_name="v"),
        ],
        toolbox_inputs={"I": number_shadow(0)},
    )

    add_blockly_block(
        blocks,
        category="Linalg",
        blockly_json={
            "type": "linalg_is_close",
            "message0": "%1 is close to %2 within %3 %4",
            "args0": [
                {"type": "input_value", "name": "A"},
                {"type": "input_value", "name": "B"},
                {"type": "input_value", "name": "TOLERANCE", "check": "Number"},
                {"type": "input_dummy"},
            ],
            "output": "Boolean",
            "colour": 230,
            "tooltip": "True if every element of the first input is within the tolerance of the second",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.linalg_is_close, "A", "B", "TOLERANCE"),
        toolbox_inputs={"TOLERANCE": number_shadow(0.001)},
    )

    add_blockly_block(
        blocks,
        category="Linalg",
        blockly_json={
            "type": "linalg_clip",
            "message0": "limit %1 between %2 and %3 %4",
            "args0": [
                {"type": "input_value", "name": "A"},
                {"type": "input_value", "name": "LOWER"},
                {"type": "input_value", "name": "UPPER"},
                {"type": "input_dummy"},
            ],
            "output": None,
            "colour": 230,
            "tooltip": "Limit each element to the range lower to upper",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.linalg_clip, "A", "LOWER", "UPPER"),
        toolbox_inputs={"LOWER": number_shadow(0), "UPPER": number_shadow(1)},
    )

    add_blockly_block(
        blocks,
        category="Linalg",
        blockly_json={
            "type": "linalg_interpolate",
            "message0": "interpolate from %1 to %2 at fraction %3 %4",
            "args0": [
                {"type": "input_value", "name": "A"},
                {"type": "input_value", "name": "B"},
                {"type": "input_value", "name": "T", "check": "Number"},
                {"type": "input_dummy"},
            ],
            "output": None,
            "colour": 230,
            "tooltip": "Linear interpolation: the start value at fraction 0, the end value at fraction 1",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.linalg_interpolate, "A", "B", "T"),
        toolbox_inputs={"T": number_shadow(0.5)},
    )

    add_blockly_block(
        blocks,
        category="Globals",
        blockly_json={
            "type": "global_variable_get",
            "message0": "global %1",
            "args0": [pick_field("NAME", "global_name", "global")],
            "output": None,
            "colour": 330,
            "tooltip": "Get a global variable",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.global_variable_get, "NAME"),
    )

    add_blockly_block(
        blocks,
        category="Globals",
        blockly_json={
            "type": "global_variable_set",
            "message0": "global %1 %2",
            "args0": [
                pick_field("NAME", "global_name", "global"),
                {"type": "input_value", "name": "VALUE"},
            ],
            "previousStatement": None,
            "nextStatement": None,
            "colour": 330,
            "tooltip": "Set a global variable value",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.global_variable_set, "NAME", "VALUE"),
    )

    add_blockly_block(
        blocks,
        category="Globals",
        blockly_json={
            "type": "global_variable_add",
            "message0": "add global named %1 with type %2 with value %3 with persistence %4 with reset value %5",
            "args0": [
                {"type": "input_value", "name": "NAME", "check": "String"},
                {
                    "type": "field_dropdown",
                    "name": "TYPE",
                    "options": [["number", "NUMBER"], ["array", "ARRAY"], ["matrix", "MATRIX"], ["string", "STRING"]],
                },
                {"type": "input_value", "name": "VALUE"},
                {
                    "type": "field_dropdown",
                    "name": "PERS",
                    "options": [
                        ["normal", "NORMAL"],
                        ["temporary", "TEMPORARY"],
                        ["persistent", "PERSISTENT"],
                        ["constant", "CONSTANT"],
                    ],
                },
                {"type": "input_value", "name": "RESET_VALUE"},
            ],
            "previousStatement": None,
            "nextStatement": None,
            "colour": 330,
            "tooltip": "Add a global variable",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.global_variable_add, "NAME", "TYPE", "VALUE", "PERS", "RESET_VALUE"),
    )

    add_blockly_block(
        blocks,
        category="Globals",
        blockly_json={
            "type": "global_variable_delete",
            "message0": "delete global %1",
            "args0": [pick_field("NAME", "global_name", "global")],
            "previousStatement": None,
            "nextStatement": None,
            "colour": 330,
            "tooltip": "Delete a global variable",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.global_variable_delete, "NAME"),
    )

    def globals_block(block_type, message, args, tooltip, sandbox_function, output):
        blockly_json = {
            "type": block_type,
            "message0": message,
            "args0": args,
            "colour": 330,
            "tooltip": tooltip,
            "helpUrl": "",
        }
        if output:
            blockly_json["output"] = None
        else:
            blockly_json["previousStatement"] = None
            blockly_json["nextStatement"] = None
        add_blockly_block(blocks, category="Globals", blockly_json=blockly_json, sandbox_function=sandbox_function)

    # The source of the name picker of each field name; other fields (CATEGORY) are plain text
    name_sources = {"NAME": "global", "TAG": "tag", "BUNDLE": "bundle", "CONFIG": "config"}

    def name_field(name="NAME", text="global_name"):
        if name in name_sources:
            return pick_field(name, text, name_sources[name])
        return {"type": "field_input", "name": name, "text": text}

    # Tags, bundles, configurations and queries (PLAN_0.5.md)
    globals_block(
        "global_variables_with_tag",
        "globals with tag %1",
        [name_field("TAG", "kind:joint_pose")],
        "The names of the global variables with a tag. A tag without a param matches any param",
        (sandbox_functions.global_variables_with_tag, "TAG"),
        True,
    )
    globals_block(
        "global_variable_tags",
        "tags of global %1",
        [name_field()],
        "The tags of a global variable",
        (sandbox_functions.global_variable_tags, "NAME"),
        True,
    )
    globals_block(
        "global_variable_tag_add",
        "add tag %1 to global %2",
        [name_field("TAG", "kind:joint_pose"), name_field()],
        "Add a tag to a global variable",
        (sandbox_functions.global_variable_tag_add, "NAME", "TAG"),
        False,
    )
    globals_block(
        "global_variable_tag_remove",
        "remove tag %1 from global %2",
        [name_field("TAG", "kind:joint_pose"), name_field()],
        "Remove a tag from a global variable",
        (sandbox_functions.global_variable_tag_remove, "NAME", "TAG"),
        False,
    )
    globals_block(
        "global_bundle_names",
        "bundles of category %1",
        [name_field("CATEGORY", "bundle")],
        "The bundle names: every bundle (category bundle), or the bundles of a category such as image_sequence",
        (sandbox_functions.global_bundle_names, "CATEGORY"),
        True,
    )
    globals_block(
        "global_bundle_variables",
        "globals in bundle %1",
        [name_field("BUNDLE", "bundle_name")],
        "The global variables of a bundle, sorted by their keys",
        (sandbox_functions.global_bundle_variables, "BUNDLE"),
        True,
    )
    globals_block(
        "global_bundle_add",
        "add global %1 to bundle %2 with key %3",
        [name_field(), name_field("BUNDLE", "bundle_name"), name_field("KEY", "")],
        "Add a global variable to a bundle. The key (such as 3) orders the members, and may be empty",
        (sandbox_functions.global_bundle_add, "BUNDLE", "NAME", "KEY"),
        False,
    )
    globals_block(
        "global_bundle_remove",
        "remove global %1 from bundle %2",
        [name_field(), name_field("BUNDLE", "bundle_name")],
        "Remove a global variable from a bundle. The variable is not deleted",
        (sandbox_functions.global_bundle_remove, "BUNDLE", "NAME"),
        False,
    )
    globals_block(
        "config_current",
        "current configuration",
        [],
        "The current configuration, such as real or sim",
        (sandbox_functions.config_current,),
        True,
    )
    globals_block(
        "global_variable_get_for_config",
        "global %1 in configuration %2",
        [name_field(), name_field("CONFIG", "sim")],
        "The value of a per-configuration global variable in a configuration that may not be the current one",
        (sandbox_functions.global_variable_get_for_config, "NAME", "CONFIG"),
        True,
    )

    add_blockly_block(
        blocks,
        category="Geometry",
        blockly_json={
            "type": "geometry_pose_new",
            "message0": "new pose x %1 y %2 z %3 R %4 P %5 Y %6",
            "args0": [
                {"type": "input_value", "name": "X", "check": "Number"},
                {"type": "input_value", "name": "Y", "check": "Number"},
                {"type": "input_value", "name": "Z", "check": "Number"},
                {"type": "input_value", "name": "R_X", "check": "Number"},
                {"type": "input_value", "name": "R_P", "check": "Number"},
                {"type": "input_value", "name": "R_Y", "check": "Number"},
            ],
            "inputsInline": True,
            "output": None,
            "colour": 230,
            "tooltip": "Create a new pose. x, y and z in meters; R, P and Y (roll, pitch and yaw) in radians",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.geometry_pose_new, "X", "Y", "Z", "R_X", "R_P", "R_Y"),
        toolbox_inputs={n: number_shadow(0) for n in ("X", "Y", "Z", "R_X", "R_P", "R_Y")},
    )

    add_blockly_block(
        blocks,
        category="Geometry",
        blockly_json={
            "type": "geometry_pose_new_with_units",
            "message0": "new pose x %1 y %2 z %3 %4 R %5 P %6 Y %7 %8 %9",
            "args0": [
                {"type": "input_value", "name": "X", "check": "Number"},
                {"type": "input_value", "name": "Y", "check": "Number"},
                {"type": "input_value", "name": "Z", "check": "Number"},
                {
                    "type": "field_dropdown",
                    "name": "TRANSLATION_UNITS",
                    "options": [["meters", "meters"], ["millimeters", "millimeters"]],
                },
                {"type": "input_value", "name": "R_R", "check": "Number"},
                {"type": "input_value", "name": "R_P", "check": "Number"},
                {"type": "input_value", "name": "R_Y", "check": "Number"},
                {
                    "type": "field_dropdown",
                    "name": "ROTATION_UNITS",
                    "options": [["degrees", "degrees"], ["radians", "radians"]],
                },
                {"type": "input_dummy"},
            ],
            "inputsInline": True,
            "output": None,
            "colour": 230,
            "tooltip": "Create a new pose. x, y and z in meters or millimeters; R, P and Y (roll, pitch and yaw) in"
            " degrees or radians. The pose is stored in meters and radians",
            "helpUrl": "",
        },
        sandbox_function=(
            sandbox_functions.geometry_pose_new_with_units,
            "X",
            "Y",
            "Z",
            "R_R",
            "R_P",
            "R_Y",
            "TRANSLATION_UNITS",
            "ROTATION_UNITS",
        ),
        toolbox_inputs={n: number_shadow(0) for n in ("X", "Y", "Z", "R_R", "R_P", "R_Y")},
    )

    add_blockly_block(
        blocks,
        category="Geometry",
        blockly_json={
            "type": "geometry_joint_pose_new",
            "message0": "new joint pose [ %1 ] in %2",
            "args0": [
                {"type": "field_input", "name": "JOINT_POSITION", "text": "0, 0, 0, 0, 0, 0"},
                {
                    "type": "field_dropdown",
                    "name": "UNITS",
                    "options": [["degrees", "degrees"], ["radians", "radians"]],
                },
            ],
            "output": None,
            "colour": 230,
            "tooltip": "Create a new joint pose from joint angles separated by commas, in radians or degrees. The"
            " joint pose is stored in radians",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.geometry_joint_pose_new, "JOINT_POSITION", "UNITS"),
    )

    add_blockly_block(
        blocks,
        category="Geometry",
        blockly_json={
            "type": "geometry_joint_pose_get",
            "message0": "joint pose angles in %1 %2",
            "args0": [
                {
                    "type": "field_dropdown",
                    "name": "UNITS",
                    "options": [["degrees", "degrees"], ["radians", "radians"]],
                },
                {"type": "input_value", "name": "JOINT_POSITION"},
            ],
            "output": None,
            "colour": 230,
            "tooltip": "Get the angles of a joint pose in degrees or radians. Joint poses are stored in radians",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.geometry_joint_pose_get, "JOINT_POSITION", "UNITS"),
    )

    add_blockly_block(
        blocks,
        category="Geometry",
        blockly_json={
            "type": "geometry_pose_component_get_with_units",
            "message0": "get pose component %1 translation %2 rotation %3 %4",
            "args0": [
                {
                    "type": "field_dropdown",
                    "name": "COMPONENT",
                    "options": [["x", "X"], ["y", "Y"], ["z", "Z"], ["R", "R_R"], ["P", "R_P"], ["Y", "R_Y"]],
                },
                {
                    "type": "field_dropdown",
                    "name": "TRANSLATION_UNITS",
                    "options": [["meters", "meters"], ["millimeters", "millimeters"]],
                },
                {
                    "type": "field_dropdown",
                    "name": "ROTATION_UNITS",
                    "options": [["degrees", "degrees"], ["radians", "radians"]],
                },
                {"type": "input_value", "name": "POSE"},
            ],
            "output": None,
            "colour": 230,
            "tooltip": "Get component of a pose, x, y and z in meters or millimeters and R, P and Y (roll, pitch and"
            " yaw) in degrees or radians",
            "helpUrl": "",
        },
        sandbox_function=(
            sandbox_functions.geometry_pose_component_get_with_units,
            "POSE",
            "COMPONENT",
            "TRANSLATION_UNITS",
            "ROTATION_UNITS",
        ),
    )

    add_blockly_block(
        blocks,
        category="Geometry",
        blockly_json={
            "type": "geometry_pose_component_get",
            "message0": "get pose component %1 %2",
            "args0": [
                {
                    "type": "field_dropdown",
                    "name": "COMPONENT",
                    "options": [["x", "X"], ["y", "Y"], ["z", "Z"], ["R", "R_R"], ["P", "R_P"], ["Y", "R_Y"]],
                },
                {"type": "input_value", "name": "POSE"},
            ],
            "output": None,
            "colour": 230,
            "tooltip": "Get component of a pose, in meters (x, y, z) or radians (R, P, Y)",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.geometry_pose_component_get, "POSE", "COMPONENT"),
    )

    add_blockly_block(
        blocks,
        category="Geometry",
        blockly_json={
            "type": "geometry_pose_component_set",
            "message0": "set pose %1 component %2 %3",
            "args0": [
                {"type": "input_value", "name": "POSE"},
                {
                    "type": "field_dropdown",
                    "name": "COMPONENT",
                    "options": [["x", "X"], ["y", "Y"], ["z", "Z"], ["R", "R_R"], ["P", "R_P"], ["Y", "R_Y"]],
                },
                {"type": "input_value", "name": "VALUE"},
            ],
            "output": None,
            "colour": 230,
            "tooltip": "Set component of a pose, in meters (x, y, z) or radians (R, P, Y)",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.geometry_pose_component_set, "POSE", "COMPONENT", "VALUE"),
    )

    add_blockly_block(
        blocks,
        category="Geometry",
        blockly_json={
            "type": "geometry_pose_multiply",
            "message0": "pose multiply %1 times %2 %3",
            "args0": [
                {"type": "input_value", "name": "A"},
                {"type": "input_value", "name": "B"},
                {"type": "input_dummy"},
            ],
            "output": None,
            "colour": 230,
            "tooltip": "Set component of a pose",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.geometry_pose_multiply, "A", "B"),
    )

    add_blockly_block(
        blocks,
        category="Geometry",
        blockly_json={
            "type": "geometry_pose_inv",
            "message0": "pose inv %1",
            "args0": [{"type": "input_value", "name": "A"}],
            "output": None,
            "colour": 230,
            "tooltip": "Get inverse of pose",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.geometry_pose_inv, "A"),
    )

    add_blockly_block(
        blocks,
        category="Geometry",
        blockly_json={
            "type": "geometry_rotation_matrix",
            "message0": "rotation matrix about axis %1 by angle %2 radians %3",
            "args0": [
                {"type": "input_value", "name": "AXIS"},
                {"type": "input_value", "name": "ANGLE", "check": "Number"},
                {"type": "input_dummy"},
            ],
            "output": None,
            "colour": 230,
            "tooltip": "Rotation matrix for a rotation about an axis, angle in radians",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.geometry_rotation_matrix, "AXIS", "ANGLE"),
        toolbox_inputs={"ANGLE": number_shadow(0)},
    )

    add_blockly_block(
        blocks,
        category="Geometry",
        blockly_json={
            "type": "geometry_rotation_convert",
            "message0": "convert rotation matrix %1 to %2",
            "args0": [
                {"type": "input_value", "name": "R"},
                {
                    "type": "field_dropdown",
                    "name": "OP",
                    "options": [["RPY", "RPY"], ["quaternion", "QUATERNION"], ["rotation vector", "ROTATION_VECTOR"]],
                },
            ],
            "output": None,
            "colour": 230,
            "tooltip": "Convert a rotation matrix to RPY radians, a quaternion [w, x, y, z] or a rotation vector",
            "helpUrl": "",
        },
        sandbox_function_name_selector=PyriBlocklyBlockFunctionSelector(
            selector_field="OP",
            sandbox_function_names={
                "RPY": "geometry_rotation_to_rpy",
                "QUATERNION": "geometry_rotation_to_quaternion",
                "ROTATION_VECTOR": "geometry_rotation_to_rotation_vector",
            },
        ),
        sandbox_function_arguments=[
            PyriBlocklyBlockArgument(blockly_arg_name="R", sandbox_function_arg_name="R"),
        ],
    )

    add_blockly_block(
        blocks,
        category="Geometry",
        blockly_json={
            "type": "geometry_rotation_from",
            "message0": "rotation matrix from %1 %2",
            "args0": [
                {
                    "type": "field_dropdown",
                    "name": "OP",
                    "options": [["RPY", "RPY"], ["quaternion", "QUATERNION"], ["rotation vector", "ROTATION_VECTOR"]],
                },
                {"type": "input_value", "name": "A"},
            ],
            "output": None,
            "colour": 230,
            "tooltip": "Rotation matrix from RPY radians, a quaternion [w, x, y, z] or a rotation vector",
            "helpUrl": "",
        },
        sandbox_function_name_selector=PyriBlocklyBlockFunctionSelector(
            selector_field="OP",
            sandbox_function_names={
                "RPY": "geometry_rpy_to_rotation",
                "QUATERNION": "geometry_quaternion_to_rotation",
                "ROTATION_VECTOR": "geometry_rotation_vector_to_rotation",
            },
        ),
        sandbox_function_arguments=[
            PyriBlocklyBlockArgument(blockly_arg_name="A", sandbox_function_arg_name="a"),
        ],
    )

    add_blockly_block(
        blocks,
        category="Geometry",
        blockly_json={
            "type": "geometry_pose_get_rotation_position",
            "message0": "get pose %1 %2",
            "args0": [
                {
                    "type": "field_dropdown",
                    "name": "OP",
                    "options": [["rotation matrix", "ROTATION"], ["position", "POSITION"]],
                },
                {"type": "input_value", "name": "POSE"},
            ],
            "output": None,
            "colour": 230,
            "tooltip": "Get the rotation matrix or the position vector (meters) of a pose",
            "helpUrl": "",
        },
        sandbox_function_name_selector=PyriBlocklyBlockFunctionSelector(
            selector_field="OP",
            sandbox_function_names={"ROTATION": "geometry_pose_get_rotation", "POSITION": "geometry_pose_get_position"},
        ),
        sandbox_function_arguments=[
            PyriBlocklyBlockArgument(blockly_arg_name="POSE", sandbox_function_arg_name="pose"),
        ],
    )

    add_blockly_block(
        blocks,
        category="Geometry",
        blockly_json={
            "type": "geometry_pose_from_rotation_position",
            "message0": "pose from rotation matrix %1 position %2 %3",
            "args0": [
                {"type": "input_value", "name": "R"},
                {"type": "input_value", "name": "P"},
                {"type": "input_dummy"},
            ],
            "output": None,
            "colour": 230,
            "tooltip": "Create a pose from a rotation matrix and a position vector in meters",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.geometry_pose_from_rotation_position, "R", "P"),
    )

    add_blockly_block(
        blocks,
        category="Geometry",
        blockly_json={
            "type": "geometry_pose_matrix",
            "message0": "%1 %2",
            "args0": [
                {
                    "type": "field_dropdown",
                    "name": "OP",
                    "options": [["pose to 4x4 matrix", "TO_MATRIX"], ["4x4 matrix to pose", "TO_POSE"]],
                },
                {"type": "input_value", "name": "A"},
            ],
            "output": None,
            "colour": 230,
            "tooltip": "Convert between a pose and a 4 x 4 homogeneous transform matrix",
            "helpUrl": "",
        },
        sandbox_function_name_selector=PyriBlocklyBlockFunctionSelector(
            selector_field="OP",
            sandbox_function_names={"TO_MATRIX": "geometry_pose_to_matrix", "TO_POSE": "geometry_matrix_to_pose"},
        ),
        sandbox_function_arguments=[
            PyriBlocklyBlockArgument(blockly_arg_name="A", sandbox_function_arg_name="a"),
        ],
    )

    add_blockly_block(
        blocks,
        category="Geometry",
        blockly_json={
            "type": "geometry_pose_transform_point",
            "message0": "transform point %1 by pose %2 %3",
            "args0": [
                {"type": "input_value", "name": "POINT"},
                {"type": "input_value", "name": "POSE"},
                {"type": "input_dummy"},
            ],
            "output": None,
            "colour": 230,
            "tooltip": "Rotate a point by the pose orientation, then add the pose position. Meters.",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.geometry_pose_transform_point, "POSE", "POINT"),
    )

    add_blockly_block(
        blocks,
        category="Geometry",
        blockly_json={
            "type": "geometry_pose_difference",
            "message0": "%1 between poses %2 and %3 %4",
            "args0": [
                {
                    "type": "field_dropdown",
                    "name": "OP",
                    "options": [["distance", "DISTANCE"], ["rotation angle", "ANGLE"]],
                },
                {"type": "input_value", "name": "A"},
                {"type": "input_value", "name": "B"},
                {"type": "input_dummy"},
            ],
            "output": None,
            "colour": 230,
            "tooltip": "Distance between pose positions in meters, or the rotation angle between orientations in radians",
            "helpUrl": "",
        },
        sandbox_function_name_selector=PyriBlocklyBlockFunctionSelector(
            selector_field="OP",
            sandbox_function_names={"DISTANCE": "geometry_pose_distance", "ANGLE": "geometry_pose_rotation_angle"},
        ),
        sandbox_function_arguments=[
            PyriBlocklyBlockArgument(blockly_arg_name="A", sandbox_function_arg_name="pose_a"),
            PyriBlocklyBlockArgument(blockly_arg_name="B", sandbox_function_arg_name="pose_b"),
        ],
    )

    add_blockly_block(
        blocks,
        category="Geometry",
        blockly_json={
            "type": "geometry_pose_interpolate",
            "message0": "interpolate pose from %1 to %2 at fraction %3 %4",
            "args0": [
                {"type": "input_value", "name": "A"},
                {"type": "input_value", "name": "B"},
                {"type": "input_value", "name": "T", "check": "Number"},
                {"type": "input_dummy"},
            ],
            "output": None,
            "colour": 230,
            "tooltip": "Interpolate between two poses: the start pose at fraction 0, the end pose at fraction 1",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.geometry_pose_interpolate, "A", "B", "T"),
        toolbox_inputs={"T": number_shadow(0.5)},
    )

    add_blockly_block(
        blocks,
        category="Geometry",
        blockly_json={
            "type": "geometry_fit_transform",
            "message0": "pose that maps points %1 onto points %2 %3",
            "args0": [
                {"type": "input_value", "name": "A"},
                {"type": "input_value", "name": "B"},
                {"type": "input_dummy"},
            ],
            "output": None,
            "colour": 230,
            "tooltip": "Best fit pose between two sets of matching points (N x 3 matrices, one point per row). "
            "Use for calibration.",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.geometry_fit_transform, "A", "B"),
    )

    add_blockly_block(
        blocks,
        category="Geometry",
        blockly_json={
            "type": "geometry_fit_plane",
            "message0": "plane that fits points %1",
            "args0": [{"type": "input_value", "name": "POINTS"}],
            "output": None,
            "colour": 230,
            "tooltip": "Best fit plane [nx, ny, nz, d] with dot(n, x) = d, for an N x 3 matrix of points",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.geometry_fit_plane, "POINTS"),
    )

    add_blockly_block(
        blocks,
        category="Geometry",
        blockly_json={
            "type": "geometry_degrees_to_radians",
            "message0": "degrees to radians %1",
            "args0": [{"type": "input_value", "name": "VALUE"}],
            "output": None,
            "colour": 230,
            "tooltip": "Convert an angle, or a list of angles such as a joint position, from degrees to radians",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.geometry_degrees_to_radians, "VALUE"),
    )

    add_blockly_block(
        blocks,
        category="Geometry",
        blockly_json={
            "type": "geometry_radians_to_degrees",
            "message0": "radians to degrees %1",
            "args0": [{"type": "input_value", "name": "VALUE"}],
            "output": None,
            "colour": 230,
            "tooltip": "Convert an angle, or a list of angles such as a joint position, from radians to degrees",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.geometry_radians_to_degrees, "VALUE"),
    )

    add_blockly_block(
        blocks,
        category="Util",
        blockly_json={
            "type": "util_copy",
            "message0": "copy value %1",
            "args0": [{"type": "input_value", "name": "VALUE"}],
            "output": None,
            "colour": 330,
            "tooltip": "Copy a value",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.util_copy, "VALUE"),
    )

    add_blockly_block(
        blocks,
        category="Util",
        blockly_json={
            "type": "proc_result_get",
            "message0": "procedure result",
            "output": None,
            "colour": 330,
            "tooltip": "Get the current procedure result",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.proc_result_get,),
    )

    add_blockly_block(
        blocks,
        category="Util",
        blockly_json={
            "type": "proc_result_set",
            "message0": "procedure result %1",
            "args0": [{"type": "input_value", "name": "VALUE"}],
            "previousStatement": None,
            "nextStatement": None,
            "colour": 330,
            "tooltip": "Set a global variable value",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.proc_result_set, "VALUE"),
    )

    add_blockly_block(
        blocks,
        category="Util",
        blockly_json={
            "type": "proc_last_result_get",
            "message0": "last procedure result",
            "output": None,
            "colour": 330,
            "tooltip": "Get the result code of the last procedure this procedure called",
            "helpUrl": "",
        },
        sandbox_function=(sandbox_functions.proc_last_result_get,),
    )

    return blocks


def _get_categories() -> Dict[str, PyriBlocklyCategory]:
    categories = {}

    add_blockly_category(categories, "Util", 330)
    add_blockly_category(categories, "Globals", 330)
    add_blockly_category(categories, "Time", 65)
    add_blockly_category(categories, "Linalg", 230)
    add_blockly_category(categories, "Geometry", 230)

    return categories


class PyriCommonBlocklyPluginFactory(PyriBlocklyPluginFactory):
    def get_plugin_name(self):
        return "pyri-common"

    def get_category_names(self) -> List[str]:
        return list(_get_categories().keys())

    def get_categories(self) -> List[PyriBlocklyCategory]:
        return _get_categories()

    def get_block_names(self) -> List[str]:
        return list(_get_blocks().keys())

    def get_block(self, name) -> PyriBlocklyBlock:
        return _get_blocks()[name]

    def get_all_blocks(self) -> Dict[str, PyriBlocklyBlock]:
        return _get_blocks()


def get_blockly_factory():
    return PyriCommonBlocklyPluginFactory()
