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
          "NAME": "hello_world_blockly"
        },
        "inputs": {
          "STACK": {
            "block": {
              "type": "text_print",
              "id": "print",
              "inputs": {
                "TEXT": {
                  "shadow": {
                    "type": "text",
                    "id": "text",
                    "fields": {
                      "TEXT": "Hello World from Blockly!"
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

var_storage.add_variable2(
    "procedure",
    "hello_world_blockly",
    "string",
    RR.VarValue(script_src, "string"),
    ["blockly"],
    {},
    variable_persistence["const"],
    None,
    variable_protection_level["read_write"],
    [],
    "",
    False,
)
