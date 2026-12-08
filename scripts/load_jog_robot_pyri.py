from RobotRaconteur.Client import *
from pyri.util.variable_storage import new_variable_definition

script_src = """

def jog_robot():
    robot_set_active_robot("robot")
    q = robot_get_joint_position()
    q2 = [q[0] + geometry_degrees_to_radians(10)] + q[1:]
    robot_movej(q2, 50, True)
    robot_movej(q, 50, True)
"""

var_storage = RRN.ConnectService("rr+tcp://localhost:59901?service=variable_storage")
var_consts = RRN.GetConstants("tech.pyri.variable_storage", var_storage)
variable_persistence = var_consts["VariablePersistence"]

try:
    var_storage.delete_variable("procedure", "jog_robot")
except RR.RobotRaconteurException:
    pass

var_storage.add_variable3(
    new_variable_definition(
        RRN,
        var_storage,
        "procedure",
        "jog_robot",
        "string",
        RR.VarValue(script_src, "string"),
        ["procedure:pyri"],
        persistence=variable_persistence["const"],
    ),
    True,
)
