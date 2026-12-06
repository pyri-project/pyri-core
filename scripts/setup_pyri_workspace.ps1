<#
.SYNOPSIS
Clone the PyRI repositories at their current development branches into a workspace folder, and set up a Python
venv with all the packages installed for development.

.DESCRIPTION
Run it in an empty folder (or give -Workspace). It:

  1. Clones each repository at its development branch. A repository that is already there is updated with a
     fast-forward pull, unless it has local changes.
  2. Creates the venv in the workspace folder (venv), with Python 3.11 to 3.14.
  3. Installs the PyRI packages as editable installs (pyri-cli dev --dev-install-runtime), and sets up the WebUI with
     the workspace's browser packages (pyri-cli dev --dev-install-webui, which runs pyri-webui-install).
  4. Installs the training simulator (robotraconteur-mini-training-sim), as an editable install.

It needs git, Python (on Windows, the py launcher from python.org), and internet access.

Download and run it on Windows:

  mkdir C:\pyri
  cd C:\pyri
  Invoke-WebRequest https://raw.githubusercontent.com/johnwason/pyri-scripts/modernize/setup_pyri_workspace.ps1 -OutFile setup_pyri_workspace.ps1
  powershell -ExecutionPolicy Bypass -File .\setup_pyri_workspace.ps1

.PARAMETER Workspace
The workspace folder. Default: the current folder.

.PARAMETER PythonVersion
The Python version for the venv, used with the py launcher on Windows (py -3.14). Default: 3.14.

.PARAMETER Python
The Python to create the venv with, instead of the py launcher: a command or a path to python.exe.

.PARAMETER NoSimulator
Don't clone and install the training simulator.

.PARAMETER CloneOnly
Only clone or update the repositories: don't create the venv or install anything.
#>
[CmdletBinding()]
param(
    [string]$Workspace = (Get-Location).Path,
    [string]$PythonVersion = "3.14",
    [string]$Python = "",
    [switch]$NoSimulator,
    [switch]$CloneOnly
)

$ErrorActionPreference = "Stop"

# The repositories and their development branches
$Repos = @(
    @{ Name = "pyri-common";            Url = "https://github.com/pyri-project/pyri-common.git";            Branch = "master" },
    @{ Name = "pyri-variable-storage";  Url = "https://github.com/pyri-project/pyri-variable-storage.git";  Branch = "master" },
    @{ Name = "pyri-device-manager";    Url = "https://github.com/pyri-project/pyri-device-manager.git";    Branch = "master" },
    @{ Name = "pyri-devices-states";    Url = "https://github.com/pyri-project/pyri-devices-states.git";    Branch = "master" },
    @{ Name = "pyri-sandbox";           Url = "https://github.com/pyri-project/pyri-sandbox.git";           Branch = "master" },
    @{ Name = "pyri-program-master";    Url = "https://github.com/pyri-project/pyri-program-master.git";    Branch = "master" },
    @{ Name = "pyri-core";              Url = "https://github.com/pyri-project/pyri-core.git";              Branch = "master" },
    @{ Name = "pyri-cli";               Url = "https://github.com/pyri-project/pyri-cli.git";               Branch = "master" },
    @{ Name = "pyri-webui-resources";   Url = "https://github.com/pyri-project/pyri-webui-resources.git";   Branch = "master" },
    @{ Name = "pyri-webui-server";      Url = "https://github.com/pyri-project/pyri-webui-server.git";      Branch = "master" },
    @{ Name = "pyri-webui-browser";     Url = "https://github.com/pyri-project/pyri-webui-browser.git";     Branch = "master" },
    @{ Name = "pyri-robotics";          Url = "https://github.com/pyri-project/pyri-robotics.git";          Branch = "master" },
    @{ Name = "pyri-robotics-browser";  Url = "https://github.com/pyri-project/pyri-robotics-browser.git";  Branch = "master" },
    @{ Name = "pyri-vision";            Url = "https://github.com/pyri-project/pyri-vision.git";            Branch = "master" },
    @{ Name = "pyri-vision-browser";    Url = "https://github.com/pyri-project/pyri-vision-browser.git";    Branch = "master" },
    @{ Name = "pyri-example-plugin";    Url = "https://github.com/pyri-project/pyri-example-plugin.git";    Branch = "master" },
    @{ Name = "pyri-integration-tests"; Url = "https://github.com/pyri-project/pyri-integration-tests.git"; Branch = "main"    },
    @{ Name = "pyri-scripts";           Url = "https://github.com/johnwason/pyri-scripts.git";           Branch = "modernize" }
)
$SimulatorRepo = @{ Name = "robotraconteur-mini-training-sim"
                    Url = "https://github.com/johnwason/robotraconteur-mini-training-sim.git"; Branch = "headless-mode" }

$IsWindowsOS = [System.Environment]::OSVersion.Platform -eq [System.PlatformID]::Win32NT

function Invoke-Native {
    # Run a program and stop if it fails. Its stderr goes to the console as it is (git writes its progress there), not
    # as PowerShell errors.
    param([string]$Exe, [string[]]$Arguments)
    $saved = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & $Exe @Arguments
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $saved
    }
    if ($code -ne 0) {
        throw "Failed (exit code $code): $Exe $($Arguments -join ' ')"
    }
}

function Test-Command([string]$Name) {
    return [bool](Get-Command $Name -ErrorAction SilentlyContinue)
}

function Update-Repo($Repo) {
    $dir = Join-Path $Workspace $Repo.Name
    if (-not (Test-Path $dir)) {
        Write-Host "== Cloning $($Repo.Name) ($($Repo.Branch))" -ForegroundColor Cyan
        Invoke-Native git @("clone", "--branch", $Repo.Branch, $Repo.Url, $dir)
        return
    }
    if (-not (Test-Path (Join-Path $dir ".git"))) {
        throw "$dir exists and is not a git repository"
    }
    Write-Host "== Updating $($Repo.Name) ($($Repo.Branch))" -ForegroundColor Cyan
    $saved = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    $changes = & git -C $dir status --porcelain
    $ErrorActionPreference = $saved
    if ($changes) {
        Write-Warning "$($Repo.Name) has local changes: not updated"
        return
    }
    # Fetch from the URL, so it works whatever the clone's remotes are
    Invoke-Native git @("-C", $dir, "fetch", $Repo.Url, $Repo.Branch)
    $saved = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    & git -C $dir rev-parse --verify --quiet "refs/heads/$($Repo.Branch)" | Out-Null
    $hasBranch = ($LASTEXITCODE -eq 0)
    $ErrorActionPreference = $saved
    if ($hasBranch) {
        Invoke-Native git @("-C", $dir, "checkout", $Repo.Branch)
        $saved = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        & git -C $dir merge --ff-only FETCH_HEAD
        $merged = ($LASTEXITCODE -eq 0)
        $ErrorActionPreference = $saved
        if (-not $merged) {
            Write-Warning "$($Repo.Name): the local $($Repo.Branch) branch has diverged from $($Repo.Url): not updated"
        }
    } else {
        Invoke-Native git @("-C", $dir, "checkout", "-b", $Repo.Branch, "FETCH_HEAD")
    }
}

# -------- Check the tools

if (-not (Test-Command "git")) {
    throw "git is not installed. Install it from https://git-scm.com/download/win"
}

if ($Python) {
    $PyExe = $Python
    $PyArgs = @()
} elseif ($IsWindowsOS) {
    if (-not (Test-Command "py")) {
        throw "The py launcher is not installed. Install Python $PythonVersion from https://www.python.org/downloads/"
    }
    $PyExe = "py"
    $PyArgs = @("-$PythonVersion")
} else {
    $PyExe = "python$PythonVersion"
    $PyArgs = @()
}

if (-not $CloneOnly) {
    $check = "import sys; v = sys.version_info[:2]; print('Python %d.%d' % v); " +
             "sys.exit(0 if (3, 11) <= v <= (3, 14) else 'PyRI requires Python 3.11 to 3.14')"
    Invoke-Native $PyExe ($PyArgs + @("-c", $check))
}

New-Item -ItemType Directory -Force -Path $Workspace | Out-Null
$Workspace = (Resolve-Path $Workspace).Path
Write-Host "Workspace: $Workspace"

# -------- Clone

foreach ($repo in $Repos) {
    Update-Repo $repo
}
if (-not $NoSimulator) {
    Update-Repo $SimulatorRepo
}

if ($CloneOnly) {
    Write-Host "Done: the repositories are cloned" -ForegroundColor Green
    return
}

# -------- venv

$VenvDir = Join-Path $Workspace "venv"
if ($IsWindowsOS) {
    $VenvBin = Join-Path $VenvDir "Scripts"
    $VenvPython = Join-Path $VenvBin "python.exe"
    $PyriCli = Join-Path $VenvBin "pyri-cli.exe"
} else {
    $VenvBin = Join-Path $VenvDir "bin"
    $VenvPython = Join-Path $VenvBin "python"
    $PyriCli = Join-Path $VenvBin "pyri-cli"
}

if (Test-Path $VenvPython) {
    Write-Host "== Using the venv $VenvDir" -ForegroundColor Cyan
} else {
    Write-Host "== Creating the venv $VenvDir" -ForegroundColor Cyan
    Invoke-Native $PyExe ($PyArgs + @("-m", "venv", $VenvDir))
}
Invoke-Native $VenvPython @("-m", "pip", "install", "--upgrade", "pip")

# -------- Install

Push-Location $Workspace
try {
    Write-Host "== Installing pyri-common, pyri-webui-resources and pyri-cli" -ForegroundColor Cyan
    Invoke-Native $VenvPython @("-m", "pip", "install", "-e", "pyri-common", "-e", "pyri-webui-resources",
                                "-e", "pyri-cli")
    # pyri-cli dev finds the packages in the subfolders of the current folder, by their pyproject.toml keywords
    Write-Host "== Installing the PyRI packages and setting up the WebUI" -ForegroundColor Cyan
    Invoke-Native $PyriCli @("dev", "--dev-install-runtime", "--dev-install-webui")
    if (-not $NoSimulator) {
        Write-Host "== Installing the training simulator" -ForegroundColor Cyan
        Invoke-Native $VenvPython @("-m", "pip", "install", "-e", $SimulatorRepo.Name)
    }
} finally {
    Pop-Location
}

$activate = if ($IsWindowsOS) { "venv\Scripts\Activate.ps1" } else { "source venv/bin/activate" }
Write-Host ""
Write-Host "Done. To run PyRI, in the workspace folder:" -ForegroundColor Green
Write-Host "  $activate"
if (-not $NoSimulator) {
    Write-Host "  robotraconteur-mini-training-sim          (in another terminal, also with the venv activated)"
}
Write-Host "  pyri-core --db-file=my_project.db"
Write-Host "Then open http://localhost:8000 in Chrome or Firefox."
Write-Host "Run this script again to update the repositories and the installs."
