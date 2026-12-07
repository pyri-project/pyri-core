from RobotRaconteur.Client import *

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
variable_protection_level = var_consts["VariableProtectionLevel"]

try:
    var_storage.delete_variable("procedure", "print2_blockly")
except:
    pass

var_storage.add_variable2(
    "procedure",
    "print2_blockly",
    "string",
    RR.VarValue(script_src, "string"),
    ["blockly"],
    {},
    variable_persistence["const"],
    None,
    variable_protection_level["read_write"],
    [],
    "text_print2 example diagram",
    False,
)
