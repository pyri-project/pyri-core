from pyri.device_manager_client import DeviceManagerClient
from RobotRaconteur.Client import *

import time

d = DeviceManagerClient("rr+tcp://localhost:59902?service=device_manager")

d.refresh_devices(1)


viewer = d.get_device_client("vision_camera_viewer", 1)
cam = viewer.get_camera_viewer("camera")

# The viewer has no image until the camera sends the first frame
for _ in range(50):
    try:
        img = cam.capture_frame_preview()
        break
    except RR.InvalidOperationException:
        time.sleep(0.1)
else:
    raise Exception("No image from the camera")

print(f"{img.image_info.width}x{img.image_info.height}, {len(img.data)} bytes")
