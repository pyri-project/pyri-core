from RobotRaconteur.Client import *
from pyri.util.variable_storage import new_variable_definition

script_src = """

def hello_world():
    print("Hello world!")
"""

var_storage = RRN.ConnectService("rr+tcp://localhost:59901?service=variable_storage")
var_consts = RRN.GetConstants("tech.pyri.variable_storage", var_storage)
variable_persistence = var_consts["VariablePersistence"]

var_storage.add_variable3(
    new_variable_definition(
        RRN,
        var_storage,
        "procedure",
        "hello_world",
        "string",
        RR.VarValue(script_src, "string"),
        ["procedure:pyri"],
        persistence=variable_persistence["const"],
    ),
    False,
)
