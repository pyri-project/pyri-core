"""The device_info of a service whose info file has tags packs. RobotRaconteurCompanion before 0.4.2 left
extended["tags"] a plain list, which failed to pack and crashed Python 3.14."""

import RobotRaconteur as RR
import RobotRaconteurCompanion as RRC
from RobotRaconteur.RobotRaconteurPythonUtil import PackMessageElement
from RobotRaconteurCompanion.Util.AttributesUtil import AttributesUtil
from RobotRaconteurCompanion.Util.InfoFileLoader import InfoFileLoader

INFO = """device:
  name: test_device
user_description: A test device
tags:
  - pyri.quiet
  - name: other_tag
"""


def test_device_info_with_tags_packs():
    node = RR.RobotRaconteurNode()
    node.Init()
    RRC.RegisterStdRobDefServiceTypes(node)
    info, _ = InfoFileLoader(node).LoadInfoFileFromString(INFO, "com.robotraconteur.device.DeviceInfo", "device")
    attributes = AttributesUtil(node).GetDefaultServiceAttributesFromDeviceInfo(info)
    assert attributes["tags"].data == "pyri.quiet,other_tag"

    assert info.extended["tags"].datatype == "varvalue{list}"
    assert [t.data.name for t in info.extended["tags"].data] == ["pyri.quiet", "other_tag"]
    PackMessageElement(info, "com.robotraconteur.device.DeviceInfo", node=node)
