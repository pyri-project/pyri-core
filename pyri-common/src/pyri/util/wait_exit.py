"""Wait for a shutdown signal (Ctrl-C, SIGTERM, or a close request from pyri-core or drekar-launch on Windows).

Deprecated: use drekar_launch_process (the drekar-launch-process package) directly. This module re-exports it for
plugins that import pyri.util.wait_exit.
"""

from drekar_launch_process import wait_exit, wait_exit_callback, wait_exit_stop_loop

__all__ = ["wait_exit", "wait_exit_callback", "wait_exit_stop_loop"]
