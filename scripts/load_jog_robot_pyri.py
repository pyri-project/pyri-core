from RobotRaconteur.Client import *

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
variable_protection_level = var_consts["VariableProtectionLevel"]

try:
    var_storage.delete_variable("procedure", "jog_robot")
except RR.RobotRaconteurException:
    pass

var_storage.add_variable2(
    "procedure",
    "jog_robot",
    "string",
    RR.VarValue(script_src, "string"),
    ["pyri"],
    {},
    variable_persistence["const"],
    None,
    variable_protection_level["read_write"],
    [],
    "",
    True,
)
