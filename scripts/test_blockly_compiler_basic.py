from pyri.sandbox.blockly_compiler import BlocklyCompiler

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

c = BlocklyCompiler()

py_code = c.compile("hello_world_blockly", script_src)

print(py_code)
