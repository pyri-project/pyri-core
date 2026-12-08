from RobotRaconteur.Client import *
from pyri.util.variable_storage import new_variable_definition

# Blockly procedures are stored in the Blockly JSON format (Blockly.serialization.workspaces.save)
script_src = """
{
  "blocks": {
    "languageVersion": 0,
    "blocks": [
      {
        "type": "procedures_defnoreturn",
        "id": "proc",
        "x": 138,
        "y": 88,
        "fields": {
          "NAME": "print2_blockly"
        },
        "inputs": {
          "STACK": {
            "block": {
              "type": "text_print2",
              "id": "print",
              "inputs": {
                "TEXT": {
                  "shadow": {
                    "type": "text",
                    "id": "text",
                    "fields": {
                      "TEXT": "Hello World from Blockly text_print2 plugin block!"
                    }
                  }
                }
              }
            }
          }
        }
      }
    ]
  }
}
"""

var_storage = RRN.ConnectService("rr+tcp://localhost:59901?service=variable_storage")
var_consts = RRN.GetConstants("tech.pyri.variable_storage", var_storage)
variable_persistence = var_consts["VariablePersistence"]

try:
    var_storage.delete_variable("procedure", "print2_blockly")
except:
    pass

var_storage.add_variable3(
    new_variable_definition(
        RRN,
        var_storage,
        "procedure",
        "print2_blockly",
        "string",
        RR.VarValue(script_src, "string"),
        ["procedure:blockly"],
        persistence=variable_persistence["const"],
        doc="text_print2 example diagram",
    ),
    False,
)
