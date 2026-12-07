from pyri.device_manager_client import DeviceManagerClient
from RobotRaconteur.Client import *

import time
import numpy as np

d = DeviceManagerClient("rr+tcp://localhost:59902?service=device_manager", autoconnect=False)

d.refresh_devices(1)

d.connect_device("robotics_jog")

jog_service = d.get_device_client("robotics_jog", 1)

print(jog_service.device_info.device.name)

jog = jog_service.get_jog("robot")

jog.setf_jog_mode()

# SpatialVelocity is (angular x,y,z, linear x,y,z)
spatial_velocity_dtype = RRN.GetNamedArrayDType("com.robotraconteur.geometry.SpatialVelocity", jog_service)


def vel(angular, linear):
    return RRN.ArrayToNamedArray(np.concatenate((angular, linear)).astype(np.float64), spatial_velocity_dtype)


for _ in range(5):
    for i in range(20):
        jog.jog_cartesian(vel([0, 0, 0], [0, 0, 1]), 50, "robot")
        time.sleep(0.01)

    jog.stop_joints()

    for i in range(20):
        jog.jog_cartesian(vel([0, 0, 0], [0, 0, -1]), 50, "robot")
        time.sleep(0.01)

    jog.stop_joints()
