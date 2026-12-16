"""The tool commands: the plugins' tools (robot state, moves, jogs, camera captures) and the user modules' (@tool)"""

import json
from pathlib import Path

from . import live


def add_arguments(subparsers):
    g = subparsers.add_parser("tool", help="The plugins' and user modules' tools: list, show and run them")
    sub = g.add_subparsers(dest="tool_command", required=True)
    p = live.add_command(sub, "list", "List the tools, with their kind (read, write, run or stop)", list_)
    p.add_argument("query", nargs="*", help="Only the tools whose name or description has these words")
    p.add_argument("--plugin", default=None, help="Only this plugin's or user module's tools (such as robotics)")
    p = live.add_command(sub, "show", "Show a tool's description and arguments", show)
    p.add_argument("name")
    p = live.add_command(
        sub,
        "run",
        "Run a tool and print its result. Run tools can move hardware: they need --allow-motion. Ctrl-C and "
        "--timeout stop it",
        run,
        motion=True,
    )
    p.add_argument("name", help="The tool, such as robotics.get_robot_state")
    p.add_argument(
        "--arg",
        action="append",
        default=[],
        metavar="NAME=VALUE",
        help="An argument (repeatable). The value is read as JSON if it is valid JSON, else as a string",
    )
    p.add_argument("--args", dest="args_json", default=None, metavar="JSON", help="The arguments as a JSON object")
    p.add_argument(
        "--out",
        default=None,
        metavar="FILE",
        help="Save the result's image to FILE (.png or .jpg); more images go to FILE-2, FILE-3, ...",
    )
    p.add_argument("--timeout", dest="run_timeout", type=float, default=None, metavar="S",
                   help="Stop the tool if it takes longer than S seconds (exit 4)")  # fmt: skip
    p.add_argument(
        "--max-jog-speed",
        type=float,
        default=25.0,
        metavar="PERCENT",
        help="The fastest jog the tool may make, in percent of the robot's limits (default 25)",
    )


def list_(client, args, out):
    tools = client.tools.list(" ".join(args.query) or None, args.plugin)
    out.data(tools, lambda: out.table(tools, ["name", "kind", "summary"]))
    return live.EXIT_OK


def _arguments(schema):
    props = (schema or {}).get("properties") or {}
    required = set((schema or {}).get("required") or [])
    rows = []
    for name, p in props.items():
        t = p.get("type") or ("enum" if "enum" in p else "")
        if t == "array":
            t = f"array of {(p.get('items') or {}).get('type', 'any')}"
        rows.append(
            {
                "name": name,
                "type": t,
                "required": name in required,
                "default": json.dumps(p["default"]) if "default" in p else "",
                "description": p.get("description", ""),
            }
        )
    return rows


def show(client, args, out):
    t = client.tools.show(args.name)

    def human():
        out.fields(t, ["name", "kind", "runs_in", "user_module"])
        out.line()
        out.line(t.get("description") or "")
        rows = _arguments(t.get("input_schema"))
        if rows:
            out.line()
            out.table(rows, ["name", "type", "required", "default", "description"])

    out.data(t, human)
    return live.EXIT_OK


def parse_arguments(arg_list, args_json) -> dict:
    """--args JSON, then each --arg NAME=VALUE (VALUE as JSON if it parses, else a string)"""
    ret = {}
    if args_json:
        try:
            ret = json.loads(args_json)
        except ValueError as e:
            raise ValueError(f"--args is not valid JSON: {e}") from None
        if not isinstance(ret, dict):
            raise ValueError("--args must be a JSON object")
    for a in arg_list:
        name, sep, value = a.partition("=")
        if not sep or not name:
            raise ValueError(f"--arg {a!r}: expected NAME=VALUE")
        try:
            ret[name] = json.loads(value)
        except ValueError:
            ret[name] = value
    return ret


def _image_paths(out_file, count):
    p = Path(out_file)
    return [p] + [p.with_name(f"{p.stem}-{i}{p.suffix}") for i in range(2, count + 1)]


def _encoded(img, path: Path) -> bytes:
    """The image's bytes, converted to the file's type (.png, .jpg, .jpeg) if needed"""
    ext = path.suffix.lower()
    want = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}.get(ext)
    if want is None:
        raise ValueError(f"--out {path}: use a .png or .jpg file")
    if want == img.mime_type:
        return img.data
    try:
        import cv2
        import numpy as np
    except ImportError:
        raise ValueError(f"The image is {img.mime_type}: save it as {'.jpg' if 'jpeg' in img.mime_type else '.png'}")
    arr = cv2.imdecode(np.frombuffer(img.data, np.uint8), cv2.IMREAD_UNCHANGED)
    ok, buf = cv2.imencode(ext, arr)
    if not ok:
        raise ValueError(f"Could not convert the image to {ext}")
    return buf.tobytes()


def _replace_images(value, images):
    from pyri.plugins.tools import ToolImage

    if isinstance(value, ToolImage):
        images.append(value)
        return {"image": len(images), "mime_type": value.mime_type}
    if isinstance(value, dict):
        return {k: _replace_images(v, images) for k, v in value.items()}
    if isinstance(value, list):
        return [_replace_images(v, images) for v in value]
    return value


def run(client, args, out):
    try:
        arguments = parse_arguments(args.arg, args.args_json)
    except ValueError as e:
        out.message(f"Error: {e}")
        return live.EXIT_USAGE
    r = client.tools.run(args.name, arguments, timeout=args.run_timeout, allow_motion=args.allow_motion)
    images = []
    result = _replace_images(r.get("result"), images)
    r = dict(r, result=result)
    if images:
        if args.out:
            saved = []
            for img, path in zip(images, _image_paths(args.out, len(images))):
                try:
                    path.write_bytes(_encoded(img, path))
                except (OSError, ValueError) as e:
                    out.message(f"Error: {e}")
                    return live.EXIT_FAILED
                saved.append(str(path))
                out.message(f"Saved the image to {path}")
            r["images_saved"] = saved
        else:
            out.message(f"The result has {len(images)} image(s): add --out FILE to save them")
    for line in r.get("printed") or []:
        out.message(line)
    out.data(r, lambda: out.line(json.dumps(result, indent=2)))
    return live.EXIT_OK
