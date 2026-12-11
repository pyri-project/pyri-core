from RobotRaconteur.Client import *

c = RRN.ConnectService("rr+tcp://localhost:59903?service=sandbox")

while True:
    gen = c.execute_procedure("hello_world_blockly", [])

    res = gen.Next()  # action_status running (2), with the run number
    print("run", res.procedure_run_number)
    res = gen.Next()  # the result
    gen.Close()

    print(res.result_code)
    print(res.printed)
