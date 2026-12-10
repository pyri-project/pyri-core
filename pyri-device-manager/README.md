<p align="center">
<img src="./doc/figures/pyri_logo_web.svg" height="200"/>
</p>

## PyRI Open Source Teach Pendant Device Manager

This package is part of the PyRI project. See https://github.com/pyri-project/pyri-core#documentation for documentation. This package is included in the `pyri-robotics-superpack` Conda package.

The `pyri-device-manager` package contains the device manager service which detects and manages devices within the overall system.

## Service

This service is started automatically by `pyri-core`, and does not normally need to be started manually.

Standalone service command line example:

```
pyri-device-manager-service
```

The `pyri-variable-storage` service must be running before use. See https://github.com/pyri-project/pyri-core/tree/master/pyri-variable-storage

Command line options:

| Option | Type | Required | Description |
| ---    | ---  | ---      | ---         |
| `--variable-storage-url=` | Robot Raconteur URL | No | Robot Raconteur URL of variable storage service |
| `--variable-storage-identifier=` | Identifier | No | Robot Raconteur device identifier in string format for variable storage service |
| `--device-info-file=` | File | No | Robot Raconteur `DeviceInfo` YAML file. Defaults to contents of `pyri_device_manager_default_info.yml` |

This service may use any standard `--robotraconteur-*` service node options.

The device manager needs to connect to the variable storage service. This can be done using discovery based on a Robot Raconteur device identifier, or using a specified Robot Raconteur URL. If neither is specified, the device manager will search for the identifier named `pyri_variable_storage` on the local machine.

This service adds the `-variable-storage-url=` and `-variable-storage-identifier=` options to `pyri-core`.

## Devices and raw services

The device manager detects every Robot Raconteur service it can discover. A service whose root object implements
`com.robotraconteur.device.Device` is a *device*; any other service is a *raw service*.

- `getf_detected_devices()` lists the devices; `add_device(device, nickname, ...)` adds one by its device identifier.
- `getf_detected_services()` lists all the services, the devices included; `add_service(node, service_name,
  nickname, ...)` adds one by its node identifier and service name.
- `check_service_url(url)` connects to the service at a URL and describes it (its type, node, device fields and
  warnings) without adding it; `add_service_url(url, nickname, ...)` adds it. Use it for a service that is not
  discovered, such as one on another network. The URL must be a network URL (`rr+tcp`, `rr+ws`, ... with
  `?service=`); `rr+local` URLs are refused.

A device is always added as a device: `add_service` and `add_service_url` on a device do what `add_device` does,
with the URLs of discovery. A device added by URL that discovery does not see is stored with its URL. A raw service
is stored with no device identifier, with the URLs of discovery, or the URL given to `add_service_url`.

A raw service on a node with no name gets a new NodeID each time it starts, so discovery URLs (which have the NodeID)
stop working after a restart. Add such a service by URL, without `nodeid` in the URL, to connect by host and port.

The WebUI's Add Device dialog switches between the Devices and Services lists, and has an Add by URL button.

## Device tags and quiet devices

The device manager reports the device tags of each detected service in `PyriDeviceInfo.tags`. A service lists its
tags in its `DeviceInfo` YAML file, as a top-level `tags` list:

```yaml
tags:
  - pyri.quiet
```

Robot Raconteur Companion advertises them in the `tags` service attribute (see `DeviceConnector` in
`RobotRaconteurCompanion.Util`).

A device tagged `pyri.quiet` is a quiet device. PyRI's own services (variable storage, device manager, devices
states, sandbox, program master, and the robotics and vision services) are quiet. The Add Device list hides quiet
devices unless its "Show quiet" button is on. When a quiet device is added, its device manager variable gets the
variable tag `display:quiet`. The devices list hides a device with `display:quiet` while it is ready, unless its "Show
quiet" button is on. A quiet device that is connecting or has an error is always shown. The devices list's "Edit Tags"
action changes the tags of a device's variable, such as adding or removing `display:quiet`.

## Acknowledgment

This work was supported in part by Subaward No. ARM-TEC-19-01-F-24 from the Advanced Robotics for Manufacturing ("ARM") Institute under Agreement Number W911NF-17-3-0004 sponsored by the Office of the Secretary of Defense. ARM Project Management was provided by Christopher Adams. The views and conclusions contained in this document are those of the authors and should not be interpreted as representing the official policies, either expressed or implied, of either ARM or the Office of the Secretary of Defense of the U.S. Government. The U.S. Government is authorized to reproduce and distribute reprints for Government purposes, notwithstanding any copyright notation herein.

This work was supported in part by the New York State Empire State Development Division of Science, Technology and Innovation (NYSTAR) under contract C160142.

![](doc/figures/arm_logo.jpg) ![](doc/figures/nys_logo.jpg)

PyRI is developed by Rensselaer Polytechnic Institute, Wason Technology, LLC, and contributors.
