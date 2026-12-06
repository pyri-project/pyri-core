@echo off

setlocal

cd %~dp0\..\..

venv\Scripts\python -m pip uninstall -y pyri-common pyri-variable-storage pyri-device-manager pyri-devices-states pyri-sandbox pyri-program-master pyri-webui-resources pyri-webui-server pyri-core pyri-robotics pyri-vision pyri-cli pyri-example-plugin
