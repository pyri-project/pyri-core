@echo off

rem Install the PyRI packages of the workspace in the venv as editable installs, and set up the WebUI with the
rem workspace's browser packages (pyri-webui-install, run by pyri-cli dev --dev-install-webui). Run it again after
rem changing a pyproject.toml file or a browser package.

setlocal

cd %~dp0\..

venv\Scripts\python -m pip install -e pyri-common -e pyri-webui-resources -e pyri-cli
if %errorlevel% neq 0 exit /b %errorlevel%

rem pyri-cli dev finds the packages in the subfolders of the current directory, by their pyproject.toml keywords
venv\Scripts\pyri-cli dev --dev-install-runtime --dev-install-webui
if %errorlevel% neq 0 exit /b %errorlevel%
