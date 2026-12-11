from RobotRaconteur.Client import *

c = RRN.ConnectService("rr+tcp://localhost:59903?service=sandbox")

gen = c.execute_procedure("hello_world", [])

res = gen.Next()  # action_status running (2), with the run number
print("run", res.procedure_run_number)
res = gen.Next()  # the result

print(res.result_code)
print(res.printed)
