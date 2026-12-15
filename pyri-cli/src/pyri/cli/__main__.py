import argparse
import sys


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]

    # webui-install is pyri-webui-install: all its arguments, including "--" and the pip options after it, go to it
    if argv[:1] == ["webui-install"]:
        from pyri.webui_resources import install

        install.main(argv[1:])
        return

    # run-local is pyri-run (in pyri-sandbox): all its arguments go to it
    if argv[:1] == ["run-local"]:
        try:
            from pyri.sandbox import local_run
        except ImportError:
            print("pyri-cli run-local needs the pyri-sandbox package", file=sys.stderr)
            sys.exit(1)
        sys.exit(local_run.main(argv[1:]))

    parser = argparse.ArgumentParser(
        prog="pyri-cli",
        description="PyRI Robotics Programming Environment Command Line Interface",
        epilog="Exit codes of the commands that connect to PyRI: 0 done, 1 failed, 2 usage error or --allow-motion "
        "missing, 3 PyRI not reachable, 4 timeout, 130 interrupted. The connection options can come from the "
        "environment: PYRI_DEVICE_MANAGER_URL or PYRI_DEVICE_MANAGER_IDENTIFIER.",
    )
    subparsers = parser.add_subparsers(dest="command_name", required=True)
    subparsers.add_parser(
        "webui-install", add_help=False, help="Install the WebUI's browser files (the same as pyri-webui-install)"
    )
    subparsers.add_parser(
        "run-local",
        add_help=False,
        help="Run procedures and user modules from folders as plain Python in this process, not in the sandbox "
        "(the same as pyri-run)",
    )
    dev_parser = subparsers.add_parser("dev", help="Development utility commands")
    dev_parser.add_argument(
        "--dev-install-runtime", action="store_true", default=False, help="Editable install runtime packages"
    )
    dev_parser.add_argument(
        "--dev-install-webui",
        action="store_true",
        default=False,
        help="Install the WebUI with the browser packages of the workspace",
    )
    from . import (
        database_tree,
        git_commands,
        global_commands,
        live,
        procedure_commands,
        program_commands,
        system_commands,
        tool_commands,
        transfer,
        variables_transfer,
    )

    system_commands.add_arguments(subparsers)
    procedure_commands.add_arguments(subparsers, transfer.add_arguments(subparsers))
    program_commands.add_arguments(subparsers)
    global_commands.add_arguments(variables_transfer.add_arguments(subparsers))
    tool_commands.add_arguments(subparsers)
    git_commands.add_arguments(database_tree.add_arguments(subparsers))
    args, argv2 = parser.parse_known_args(argv)

    if args.command_name != "dev" and argv2:
        parser.error(f"unrecognized arguments: {' '.join(argv2)}")

    if getattr(args, "live_func", None) is not None:
        sys.exit(live.run(args, args.live_func))

    if args.command_name in ("procedure", "proc"):
        sys.exit(transfer.main(args))

    if args.command_name in ("global", "globals"):
        sys.exit(variables_transfer.main(args))

    if args.command_name == "db":
        sys.exit(database_tree.main(args))

    if args.command_name == "dev":
        from . import dev

        dev.main(args, argv2)


if __name__ == "__main__":
    main()
