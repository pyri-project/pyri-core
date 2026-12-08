from pyri.device_manager_client import DeviceManagerClient
from RobotRaconteur.Client import *
import time
import cv2
from RobotRaconteurCompanion.Util.ImageUtil import ImageUtil
from pathlib import Path

import argparse
from pyri.util.variable_storage import new_variable_definition

parser = argparse.ArgumentParser(description="Import a sequence of images from a directory into PyRI globals")
parser.add_argument("source_dir", help="Directory containing the images")
parser.add_argument("--seq-name", default="imported_img_seq0", help="Name of the image sequence global")
parser.add_argument("--prefix", default="images", help="Image file name prefix")
parser.add_argument("--ext", default=".png", help="Image file name extension")
parser.add_argument("--count", type=int, default=50, help="Number of images (<prefix>0<ext> to <prefix><count-1><ext>)")
args = parser.parse_args()

seq_name = args.seq_name
source_dir = Path(args.source_dir)

imgs = []

for i in range(args.count):
    p = source_dir.joinpath(f"{args.prefix}{i}{args.ext}")
    img = cv2.imread(str(p))
    if img is None:
        raise Exception(f"Could not read image {p}")
    imgs.append(img)

# for img in imgs:
#     cv2.imshow("",img)
#     cv2.waitKey(250)


d = DeviceManagerClient("rr+tcp://localhost:59902?service=device_manager", autoconnect=False)

d.refresh_devices(1)

d.connect_device("variable_storage")

var_storage = d.get_device_client("variable_storage", 1)

image_util = ImageUtil(client_obj=var_storage)

var_consts = var_storage.RRGetNode().GetConstants("tech.pyri.variable_storage", var_storage)
variable_persistence = var_consts["VariablePersistence"]


def save_image(img, i):
    global_name = f"{seq_name}_{i}"

    if len(var_storage.filter_variables("globals", global_name, [])) > 0:
        raise RR.InvalidOperationException(f"Global {global_name} already exists")

    img = image_util.array_to_compressed_image_png(img)

    var_storage.add_variable3(
        new_variable_definition(
            RR.RobotRaconteurNode.s,
            var_storage,
            "globals",
            global_name,
            "com.robotraconteur.image.CompressedImage",
            RR.VarValue(img, "com.robotraconteur.image.CompressedImage"),
            ["image"],
            persistence=variable_persistence["const"],
            doc="Imported image",
        ),
        False,
    )


for i in range(len(imgs)):
    img = imgs[i]
    save_image(img, i)

seq_text = "\n".join([f"{seq_name}_{i}" for i in range(len(imgs))])

var_storage.add_variable3(
    new_variable_definition(
        RR.RobotRaconteurNode.s,
        var_storage,
        "globals",
        seq_name,
        "string",
        RR.VarValue(seq_text, "string"),
        ["image_sequence"],
        persistence=variable_persistence["const"],
        doc="Imported image sequence",
    ),
    False,
)
