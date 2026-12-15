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

    parser = argparse.ArgumentParser(description="PyRI Robotics Programming Environment Command Line Interface")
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
    from . import database_tree, transfer, variables_transfer

    transfer.add_arguments(subparsers)
    variables_transfer.add_arguments(subparsers)
    database_tree.add_arguments(subparsers)
    args, argv2 = parser.parse_known_args(argv)

    if args.command_name in ("procedure", "proc"):
        if argv2:
            parser.error(f"unrecognized arguments: {' '.join(argv2)}")
        sys.exit(transfer.main(args))

    if args.command_name == "globals":
        if argv2:
            parser.error(f"unrecognized arguments: {' '.join(argv2)}")
        sys.exit(variables_transfer.main(args))

    if args.command_name == "db":
        if argv2:
            parser.error(f"unrecognized arguments: {' '.join(argv2)}")
        sys.exit(database_tree.main(args))

    if args.command_name == "dev":
        from . import dev

        dev.main(args, argv2)


if __name__ == "__main__":
    main()
