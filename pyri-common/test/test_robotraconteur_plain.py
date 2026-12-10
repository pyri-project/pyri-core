"""robotraconteur_data_to_plain: Robot Raconteur data as plain Python data that json.dumps takes"""

import json

import numpy as np
import RobotRaconteur as RR
import RobotRaconteurCompanion as RRC
from RobotRaconteurCompanion.Util.IdentifierUtil import IdentifierUtil

from pyri.util.robotraconteur import robotraconteur_data_to_plain

# A node of its own: other tests may register the standard types on the default node
RRN = RR.RobotRaconteurNode()
RRN.Init()
RRC.RegisterStdRobDefServiceTypes(RRN)

_UUID = "6f1c2a7e-3b4d-4c5e-8f90-a1b2c3d4e5f6"


def test_simple():
    assert robotraconteur_data_to_plain("a") == "a"
    assert robotraconteur_data_to_plain(3) == 3
    assert robotraconteur_data_to_plain(True) is True
    assert robotraconteur_data_to_plain(None) is None
    assert robotraconteur_data_to_plain(np.array([1.5, 2.0])) == [1.5, 2.0]
    assert robotraconteur_data_to_plain(np.zeros((2, 2), dtype=np.int16)) == [[0, 0], [0, 0]]
    assert robotraconteur_data_to_plain({"a": np.array([1], dtype=np.uint8)}) == {"a": [1]}
    assert robotraconteur_data_to_plain(RR.VarValue("x", "string")) == "x"


def test_numpy_scalars_tuples_bytes():
    v = robotraconteur_data_to_plain([np.int32(4), np.float32(0.5), np.bool_(True), (1, np.uint8(2)), b"\x01\x02"])
    assert v == [4, 0.5, True, [1, 2], [1, 2]]
    assert type(v[0]) is int and type(v[2]) is bool
    json.dumps(v)


def test_structured_array():
    dt = np.dtype([("uuid_bytes", np.uint8, (16,))])
    a = np.zeros((1,), dtype=dt)
    a[0]["uuid_bytes"] = np.arange(16)
    assert robotraconteur_data_to_plain(a) == [{"uuid_bytes": list(range(16))}]
    assert robotraconteur_data_to_plain(a[0]) == {"uuid_bytes": list(range(16))}
    nested = np.zeros((2,), dtype=np.dtype([("p", [("x", np.float64), ("y", np.float64)]), ("n", np.int32)]))
    nested[1]["p"]["y"] = 2.5
    assert robotraconteur_data_to_plain(nested) == [
        {"p": {"x": 0.0, "y": 0.0}, "n": 0},
        {"p": {"x": 0.0, "y": 2.5}, "n": 0},
    ]


def test_image_with_data_header():
    """A camera image's data_header has its source's uuid (a namedarray): the plain data must go to json.dumps"""
    img = RRN.NewStructure("com.robotraconteur.image.CompressedImage")
    info = RRN.NewStructure("com.robotraconteur.image.ImageInfo")
    info.width, info.height, info.step, info.encoding = 4, 3, 0, 0x6000
    header = RRN.NewStructure("com.robotraconteur.sensordata.SensorDataHeader")
    header.seqno = 7
    source_info = RRN.NewStructure("com.robotraconteur.sensordata.SensorDataSourceInfo")
    source_info.source = IdentifierUtil(RRN).CreateIdentifier("camera", _UUID)
    source_info.source_params = {}
    source_info.extended = {}
    header.source_info = source_info
    info.data_header = header
    img.image_info = info
    img.data = np.array([0x89, 0x50, 0x4E, 0x47], dtype=np.uint8)

    plain = robotraconteur_data_to_plain(RR.VarValue(img, "com.robotraconteur.image.CompressedImage"))
    json.dumps(plain)
    assert plain["data"] == [0x89, 0x50, 0x4E, 0x47]
    assert plain["image_info"]["width"] == 4 and plain["image_info"]["data_header"]["seqno"] == 7
    source = plain["image_info"]["data_header"]["source_info"]["source"]
    assert source["name"] == "camera"
    assert source["uuid"] == [{"uuid_bytes": list(bytes.fromhex(_UUID.replace("-", "")))}]
