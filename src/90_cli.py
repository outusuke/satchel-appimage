def cli(argv):
    """Build from the command line, no window. Prints the path of the AppImage; returns the exit code."""
    import argparse
    p = argparse.ArgumentParser(prog="satchel", description="Build an AppImage from a program file or folder (no window).")
    p.add_argument("source", nargs="?", help="the program file, the folder that holds the program, or a .deb or .rpm package, .tar.* archive or .zip file")
    p.add_argument("--name", help="app name (default: the file or folder name)")
    p.add_argument("--exe", default="", help="for a folder: the program to start, relative to the folder")
    p.add_argument("--icon", help="a .png or .svg file (default: the best one found inside the folder)")
    p.add_argument("--category", choices=CATEGORIES, help="default: from the package, else Utility")
    p.add_argument("--version", default="", help="goes into the file name and the desktop file")
    p.add_argument("--comment", default="", help="a short description for the desktop file")
    p.add_argument("--terminal", action="store_true", help="the app runs in a terminal")
    p.add_argument("--bundle-libs", action="store_true", help="copy the libraries the program needs into the AppImage (needs linuxdeploy)")
    p.add_argument("--writable-data", action="store_true",
                   help="for programs that read and write files next to themselves: AppRun works from ~/.local/share/<name>, "
                        "which has the same folders as the program folder (real, so the program can add files anywhere) holding links "
                        "to the packed files; small files such as settings.json are copied, so they can change")
    p.add_argument("--writable", action="append", default=[], metavar="NAME",
                   help="with --writable-data, only if needed: copy this file or folder (a path inside the program folder) instead of linking it, "
                        "for a program that changes a big file in place; repeatable")
    p.add_argument("--mime", action="append", default=[], metavar="TYPE",
                   help="offer the app for files of this kind, given as an extension (pdf) or a MIME type (application/pdf), and pass them to the program; repeatable (default: the ones the program's own .desktop file lists)")
    p.add_argument("--run-args", default=None, metavar="OPTIONS",
                   help="options the program is always started with, as one string (write --run-args=--no-sandbox); "
                        "default: --no-sandbox for an Electron or Chromium app, nothing for others; --run-args= turns that off")
    p.add_argument("--out", default=".", help="folder for the result (default: here)")
    box = p.add_mutually_exclusive_group()
    box.add_argument("--sandbox", action="store_true", default=None, help="require bubblewrap for appimagetool and the test run (the default whenever it is installed)")
    box.add_argument("--no-sandbox", dest="sandbox", action="store_false", help="do not use bubblewrap even when it is installed")
    p.add_argument("--try", dest="try_first", action="store_true",
                   help="only start the program for a few seconds to see that it works; builds nothing")
    p.add_argument("--seconds", type=float, default=5, help="with --try: how long to watch the program (default 5)")
    p.add_argument("--dry-run", action="store_true", help="only print the .desktop file and AppRun that would be made; builds nothing")
    p.add_argument("--install", action="store_true", help="copy Satchel to ~/.local/bin and add it to the app menu; builds nothing")
    p.add_argument("--uninstall", action="store_true", help="remove what --install made")
    p.add_argument("-v", "--verbose", action="store_true", help="show the output while it runs")
    a = p.parse_args(argv)
    a.meta, a.metainfo = {}, ""
    if a.sandbox is None: a.sandbox = sandbox_default()
    if a.install or a.uninstall:
        try:
            if a.install:
                dest, entry, note = install_self()
                print(f"Installed {dest}\nMenu entry {entry}" + (f"\n{note}" if note else ""))
            else:
                gone = uninstall_self()
                print("\n".join(f"Removed {g}" for g in gone) or "Nothing was installed.")
        except BuildError as e:
            print(e, file=sys.stderr)
            return 1
        return 0
    if not a.source: p.error("the following arguments are required: source")
    if not is_package(a.source):
        a.category = a.category or "Utility"
        entry = folder_desktop(a.source) if os.path.isdir(a.source) else {}
        a.meta, a.metainfo = desktop_meta(entry), find_metainfo(a.source) if os.path.isdir(a.source) else ""
        if not a.mime:
            a.mime = mime_list(entry.get("MimeType", ""))
            if a.mime: print(f"File types found in the folder: {', '.join(a.mime)}", file=sys.stderr)
        return cli_run(a)
    with tempfile.TemporaryDirectory(prefix="satchel-pkg-") as t:
        root = f"{t}/root"
        try: root = unpack_package(a.source, root)
        except BuildError as e:
            print(e, file=sys.stderr)
            return 1
        hint = package_hint(a.source)
        info = package_info(root, hint)
        if not (a.exe or info["exe"]):
            print("No program was found inside that file.", file=sys.stderr)
            return 1
        a.name, a.exe = a.name or info["name"] or hint, a.exe or info["exe"]
        a.icon, a.comment, a.mime = a.icon or info["icon"], a.comment or info["comment"], a.mime or info["mime"]
        a.meta, a.metainfo = info["meta"], info["metainfo"]
        a.category, a.terminal = a.category or info["category"] or "Utility", a.terminal or info["terminal"]
        print(f"From the package or archive: program {a.exe}, name {a.name}" + (f", icon {os.path.relpath(a.icon, root)}" if a.icon else ""),
              file=sys.stderr)
        if (a.try_first or a.bundle_libs) and not a.dry_run and not a.sandbox:
            print("Heads up: --try and --bundle-libs run programs from this package on your computer without the sandbox. "
                  "Install bubblewrap (or drop --no-sandbox) unless you trust it.", file=sys.stderr)
        a.source = root
        return cli_run(a)


def cli_run(a):
    name = a.name or default_name(os.path.realpath(a.source))
    data = (a.writable or []) if a.writable_data else None
    if a.writable and not a.writable_data: print("--writable only works together with --writable-data.", file=sys.stderr); return 1
    log = (lambda line: print(line, file=sys.stderr)) if a.verbose else None
    note = packing_notes(a.source, a.exe, a.bundle_libs)
    if a.metainfo: print(f"Store description found: {os.path.basename(a.metainfo)} (it is copied into the AppImage).", file=sys.stderr)
    args = a.run_args
    if args is None:
        args = electron_args(a.source) if os.path.isdir(a.source) else ""
        if args: print(f"Electron or Chromium app found: it will start with {args} (--run-args= turns this off).", file=sys.stderr)
    if not a.icon and os.path.isdir(a.source):
        a.icon = find_icon(a.source, (os.path.basename(os.path.realpath(a.source)), os.path.basename(a.exe)))
        if a.icon: print(f"Icon found in the folder: {a.icon}", file=sys.stderr)
    try:
        if a.dry_run:
            ident, desktop, apprun = preview(a.source, name, a.exe, a.icon, a.category, a.terminal, a.version, a.comment, a.bundle_libs, data, a.mime, a.meta, args)
            print(f"--- {ident}.desktop ---\n{desktop}\n--- AppRun ---\n{apprun}", end="")
            if note: print(note, file=sys.stderr)
            return 0
        if a.try_first:
            ok, text = try_run(a.source, name, a.exe, a.icon, a.category, a.terminal, a.sandbox, a.seconds, log, None, a.bundle_libs, data, args)
            print(text)
            if note: print(note, file=sys.stderr)
            return 0 if ok else 1
        print(build(a.source, name, a.exe, a.icon, a.category, a.terminal, os.path.abspath(a.out), None, a.sandbox, a.version, log, None, a.comment, a.bundle_libs, data, a.mime, a.meta, args, a.metainfo))
    except BuildError as e:
        print(e, file=sys.stderr)
        return 1
    if note: print(note, file=sys.stderr)
    return 0
