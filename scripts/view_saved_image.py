from pyri.device_manager_client import DeviceManagerClient
from RobotRaconteur.Client import *
import json
import time
import cv2
from RobotRaconteurCompanion.Util.ImageUtil import ImageUtil

# image_name="image_seq1"
image_name = "intrinsic_calib_dataset0"
# image_name = "test5"

d = DeviceManagerClient("rr+tcp://localhost:59902?service=device_manager", autoconnect=False)

d.refresh_devices(1)

d.connect_device("variable_storage")

var_storage = d.get_device_client("variable_storage", 1)


def sequence_image_names(sequence):
    """The images of the image sequence (a bundle with image_sequence:<sequence>), in order"""
    images = {
        v.name
        for v in var_storage.query_variables(
            json.dumps({"device": "globals", "tags": {"$all": [f"image_sequence:{sequence}", "kind:image"]}})
        )
    }
    return [m.name for m in var_storage.getf_bundle_variables("globals", sequence) if m.name in images]


image_names = sequence_image_names(image_name)
var = None if image_names else var_storage.getf_variable_value("globals", image_name)


def show_image(image):
    image_util = ImageUtil(client_obj=var_storage)
    cv_image = image_util.compressed_image_to_array(image)
    # cv_image=image.data.reshape([image.image_info.height, image.image_info.width, int(len(image.data)/(image.image_info.height*image.image_info.width))], order='C')

    cv2.imshow("image", cv_image)
    cv2.waitKey()


if var is not None and var.datatype == "com.robotraconteur.image.CompressedImage":
    show_image(var.data)
elif image_names:
    print(image_names)
    for image_name2 in image_names:
        var2 = var_storage.getf_variable_value("globals", image_name2)
        show_image(var2.data)
        print(var_storage.getf_variable_info("globals", image_name2).tags)
else:
    assert False, "Invalid variable type"

cv2.destroyAllWindows()
