"""
gguf_sentry/cli.py -- the command ``gguf-sentry``.

Exit codes: 0 nothing blocked, 1 at least one file blocked, 2 error (a file
could not be read or is no model, or there was nothing to scan). 1 wins over 2: a finding needs action.
"""
import argparse
import io
import os
import sys

from . import __version__, api


def _print(results, args) -> int:
    blocked = failed = False
    kept, seen = [], 0
    for r in results:
        seen += 1
        blocked, failed = blocked or r.blocked, failed or bool(r.error)
        if args.json:
            kept.append(r)
            continue
        word = "BLOCKED" if r.blocked else "ERROR" if r.error else "warning" if r.findings else "ok"
        if word != "ok" or not args.quiet:
            print("%-8s %s" % (word, api._printable(r.target)))
        if r.error:
            print("         " + api._printable(r.error))
        for f in r.findings:
            print("         [%s] %s" % (f.code, f.text(args.lang)))
    if args.json:
        print(api.as_json(kept))
    if not seen:
        print("nothing scanned: no model files found", file=sys.stderr)
    return 1 if blocked else 2 if failed or not seen else 0


def _scan(paths, deep):
    for path in paths:
        if os.path.isdir(path):
            yield from api.scan_folder(path, deep)
            continue
        try:
            yield api.scan(path, deep)
        except Exception as e:  # noqa: BLE001 -- the other paths still count
            yield api.failed(path, e)


def _update(**options) -> tuple:
    try:
        return True, api.update_blocklist(**options)
    except (OSError, ValueError) as e:
        print("block list not updated, the previous one stays in use: %s" % api._printable(e), file=sys.stderr)
        return False, None


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):    # a file name the console cannot show
            stream.reconfigure(errors="backslashreplace")
    p = argparse.ArgumentParser(prog="gguf-sentry", description="Scan GGUF, ONNX, safetensors and PyTorch models for malware without loading them.")
    p.add_argument("--version", action="version",
                   version="gguf-sentry %s, block list %s" % (__version__, api.blocklist_date()))
    out = argparse.ArgumentParser(add_help=False)
    out.add_argument("--json", action="store_true", help="print the results as JSON")
    out.add_argument("--quiet", action="store_true", help="only print files with findings or errors")
    out.add_argument("--lang", choices=("en", "de"), default="en", help="language of the messages")
    sub = p.add_subparsers(dest="command", required=True)
    s = sub.add_parser("scan", parents=[out], help="scan files and folders")
    s.add_argument("paths", nargs="+", metavar="PATH")
    s.add_argument("--deep", action="store_true", help="read whole files: checksum and weights")
    s.add_argument("--update", action="store_true",
                   help="first download the current block list, at most once a day")
    s = sub.add_parser("check-url", parents=[out], help="look up a Hugging Face URL before downloading")
    s.add_argument("url")
    s.add_argument("--sha256", default="")
    sub.add_parser("computer", parents=[out], help="look for traces of the ollie trojan on this computer")
    sub.add_parser("update", help="download the current block list")
    args = p.parse_args(argv)
    if args.command == "scan":
        if args.update:
            _update(max_age=24 * 3600)
        return _print(_scan(args.paths, args.deep), args)
    if args.command == "check-url":
        try:
            result = api.check_source(args.url, args.sha256)
        except ValueError as e:
            result = api.failed(args.url, e)
        return _print([result], args)
    if args.command == "computer":
        return _print([api.check_computer()], args)
    ok, new = _update()
    if not ok:
        return 2
    print("block list %s (%s)" % (api.blocklist_date(), "new" if new else "unchanged"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
