def bundle_libraries(appdir, ident, exe, log=None, cancel=None, bwrap=None):
    """Run linuxdeploy on the AppDir so the libraries the program needs are copied into appdir/usr/lib. With bwrap it runs
    inside bubblewrap: no network, your home hidden, only the folder holding the AppDir writable."""
    tool = find_linuxdeploy()
    if not tool: raise BuildError(f"Bundling libraries needs linuxdeploy, which was not found. Download it from "
                                  f"{LINUXDEPLOY_URL}, make it executable and put it in your PATH.")
    prog_tool, share = prepare_tool(tool)       # an AppImage linuxdeploy is unpacked and run as a plain program (see prepare_tool)
    if log: log("Copying libraries in (linuxdeploy)…")
    prog = f"{appdir}/usr/lib/{ident}/{os.path.normpath(exe)}"
    # linuxdeploy parses every --executable as ELF and aborts on anything else, so a launcher script (Chrome's google-chrome-stable
    # is one) is left out; the ELF files inside the AppDir (chrome, its .so files) are still scanned by linuxdeploy on its own.
    is_elf = elf_dynamic(os.path.realpath(prog))[2] is not None
    cmd, env, work = [prog_tool, "--appdir", appdir] + (["--executable", prog] if is_elf else []), {**os.environ, "APPIMAGE_EXTRACT_AND_RUN": "1"}, os.path.dirname(appdir)
    if bwrap:
        base = bwrap_base(bwrap, (share or tool,), work, platform.machine(), os.path.realpath(os.path.expanduser("~")), False)
        cmd = base[:-3] + ["--setenv", "APPIMAGE_EXTRACT_AND_RUN", "1"] + base[-3:] + cmd
    code, text, _ = run_streaming(cmd, env, work, log, cancel, 600, own_group=not bwrap)
    if code != 0: raise BuildError("linuxdeploy failed:\n" + text.strip()[-900:])


def placeholder_icon(dst):
    """A plain 256x256 PNG square (appimagetool wants a PNG for .DirIcon)."""
    n, bg, fg = 256, bytes((0x3B, 0x42, 0x52, 255)), bytes((0xEC, 0xEF, 0xF4, 255))
    row = lambda y: b"\0" + b"".join(fg if 96 <= x < 160 and 96 <= y < 160 else bg for x in range(n))
    def chunk(t, d): return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", n, n, 8, 6, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(b"".join(row(y) for y in range(n)))) + chunk(b"IEND", b""))
    with open(dst, "wb") as f: f.write(png)


def check_inputs(src, name, exe, icon, category, version="", comment=""):
    """Check what the person gave. Returns (name, version, comment, clean name, program inside the folder, icon extension);
    raises BuildError with a plain message when something is wrong."""
    name, version, comment = name.strip(), version.strip(), comment.strip()
    if not name or any(ord(c) < 32 for c in name): raise BuildError("Give the app a name (one line, no control characters).")
    if any(ord(c) < 32 for c in version): raise BuildError("The version must be one line, no control characters.")
    if any(ord(c) < 32 for c in comment): raise BuildError("The description must be one line, no control characters.")
    if category not in CATEGORIES: raise BuildError(f"Unknown category '{category}'.")
    src = os.path.realpath(src)
    if os.path.isdir(src):
        exe = os.path.normpath(exe or "")
        if not exe or exe == "." or os.path.isabs(exe) or exe.split(os.sep)[0] == "..": raise BuildError("Choose which program in the folder to start.")
        if not os.path.isfile(os.path.join(src, exe)): raise BuildError(f"'{exe}' is not an executable file inside the folder.")
        real_exe = os.path.realpath(os.path.join(src, exe))
        if outside_link(os.path.join(src, exe), src) or not real_exe.startswith(src + os.sep):
            raise BuildError(f"'{exe}' is a symbolic link that leads outside the folder, so it would not be packed. Copy the real file into the folder.")
        if not is_program(os.path.join(src, exe)):
            raise BuildError(f"'{exe}' is not an executable file (it is not a binary or a script that starts with #!).")
    elif os.path.isfile(src):
        if not is_program(src): raise BuildError("That file is not an executable program (it is not a binary or a script that starts with #!).")
        exe = os.path.basename(src)
    else:
        raise BuildError("Choose the program file or folder to pack.")
    why = nested_problem(os.path.join(src, exe) if os.path.isdir(src) else src)
    if why: raise BuildError(why)
    if icon:
        ext = os.path.splitext(icon)[1].lower()
        if icon_problem(icon): raise BuildError(icon_problem(icon))
    else:
        ext = ".png"
    return name, version, comment, clean(name), exe, ext


MIME_TYPE = re.compile(r"[a-z0-9][a-z0-9.+-]*/[a-z0-9*][a-z0-9.+*-]*", re.I)


def mime_for(token):
    """A MIME type as given, or the type for a file extension such as pdf or .png; anything unknown comes back unchanged."""
    if "/" in token: return token
    return mimetypes.guess_type("x." + token.lstrip(".*").lower())[0] or token


def desktop_file(ident, name, category, terminal, version="", comment="", mime=(), meta=None):
    """The text of the .desktop file. With mime types the app is offered for those files and gets them as arguments."""
    mime = [mime_for(m.strip()) for m in mime if m.strip()]
    for m in mime:
        if not MIME_TYPE.fullmatch(m): raise BuildError(f'The file type "{m}" is not known. Use an extension such as pdf or png, or a MIME type such as text/plain.')
    return (f"[Desktop Entry]\nType=Application\nName={desktop_text(name)}\n"
            + (f"Comment={desktop_text(comment)}\n" if comment else "")
            + f"Exec={ident}{' %F' if mime else ''}\nIcon={ident}\nCategories={category};\nTerminal={'true' if terminal else 'false'}\n"
            + (f"MimeType={';'.join(mime)};\n" if mime else "")
            + "".join(f"{k}={desktop_text(meta[k])}\n" for k in META_KEYS if meta and meta.get(k))
            + (f"X-AppImage-Version={desktop_text(version)}\n" if version else ""))


def copy_metainfo(path, appdir, ident):
    """Put the program's own store description where appimagetool looks for it (named after the .desktop file), pointing at the
    .desktop file Satchel makes. A file that is not a readable AppStream description is left out. True when it was copied."""
    try:
        with open(path, "rb") as f: raw = f.read(MAX_METAINFO + 1)
        if len(raw) > MAX_METAINFO or ET.fromstring(raw).tag != "component": return False
    except (OSError, ET.ParseError): return False
    raw = re.sub(rb'(<launchable[^>]*type="desktop-id"[^>]*>)[^<]*(</launchable>)', lambda m: m.group(1) + f"{ident}.desktop".encode() + m.group(2), raw)
    os.makedirs(f"{appdir}/usr/share/metainfo", exist_ok=True)
    with open(f"{appdir}/usr/share/metainfo/{ident}.appdata.xml", "wb") as f: f.write(raw)
    return True


def usr_layout(src, exe):
    """True when src is an unpacked package: a usr/ tree with share/ in it and a program under usr/ or opt/."""
    return (os.path.isdir(os.path.join(src, "usr", "share"))
            and os.path.normpath(exe or "").replace(os.sep, "/").startswith(("usr/", "opt/")))


DATA_COPY_MAX = 64 * 1024       # a settings-like file this small, anywhere in the program folder, is copied, not linked
DATA_COPY_EXT = (".json", ".ini", ".cfg", ".conf", ".toml", ".yaml", ".yml", ".xml", ".properties")


def data_copies(src, exe, extra=()):
    """The extra names (paths inside the packed folder, any depth) that a writable-data AppRun copies once instead of
    linking, for programs that change a big file in place. Nothing is needed for a program that only adds new files:
    every folder is a real folder in the data folder. Settings-like small files are found by AppRun itself."""
    out = set()
    for n in extra:
        n = os.path.normpath(n.strip()) if n.strip() else ""
        if n and n != "." and not os.path.isabs(n) and n.split(os.sep)[0] != "..": out.add(n)
    return sorted(out)


def split_args(text):
    """The start options typed as one line, as a list (quotes work like in a shell)."""
    try: return shlex.split(text)
    except ValueError: raise BuildError("The start options have a quote that is never closed.")


def apprun_script(ident, exe, libs, usr=False, bundled=False, data=None, args=()):
    """The text of AppRun: it starts the program, with LD_LIBRARY_PATH pointing at the .so folders packed next to it.
    usr (an unpacked package) also puts the package's usr/bin and usr/share on PATH and XDG_DATA_DIRS; bundled adds
    the folder linuxdeploy copied libraries into. args are start options put before the ones the AppImage is given. data (a list of names, possibly empty; None means off) makes AppRun work from a
    writable folder, ~/.local/share/<ident>, because an AppImage is read-only: on each start (the AppImage is mounted somewhere
    new each time) the packed folder's tree is rebuilt there as real folders holding links to the packed files, so the program can
    create files anywhere. Small settings-like files, and the names in data, are copied once and then left alone so the program can change them."""
    out = '#!/bin/sh\nHERE="$(dirname "$(readlink -f "$0")")"\n'
    if libs or usr or bundled or data is not None: out += f'APP="$HERE"/{shlex.quote(f"usr/lib/{ident}")}\n'
    parts = [('"$APP"' if r == "." else '"$APP"/' + shlex.quote(r)) for r in libs] + (['"$HERE"/usr/lib'] if bundled else [])
    if parts:                                       # let the program find the .so files packed next to it
        out += f'LD_LIBRARY_PATH={":".join(parts)}"${{LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}}"; export LD_LIBRARY_PATH\n'
    if usr:
        out += ('PATH="$APP"/usr/bin:"$APP"/usr/games"${PATH:+:$PATH}"; export PATH\n'
                'XDG_DATA_DIRS="$APP"/usr/share:"${XDG_DATA_DIRS:-/usr/local/share:/usr/share}"; export XDG_DATA_DIRS\n')
    if data is not None:
        copy = ""
        if data:
            copy = ("for n in " + " ".join(shlex.quote(n) for n in data) + "; do\n"
                    '  [ -e "$APP/$n" ] || continue\n  [ -e "$DATA/$n" ] || [ -L "$DATA/$n" ] && continue\n'
                    '  mkdir -p "$(dirname "$DATA/$n")" && cp -a "$APP/$n" "$DATA/$n" && chmod -R u+w "$DATA/$n"\ndone\n')
        ext = " -o ".join(f"-iname '*{e}'" for e in DATA_COPY_EXT)
        out += (f'DATA="${{XDG_DATA_HOME:-$HOME/.local/share}}"/{shlex.quote(ident)}\n'
                'mkdir -p "$DATA" && [ -w "$DATA" ] || { echo "Cannot write to $DATA" >&2; exit 1; }\n'
                '# 1. drop the links an earlier start made: they point into an AppImage mount that is gone (this also turns a\n'
                '#    folder link from an older AppRun into a real folder)\n'
                f"find \"$DATA\" -type l -lname '*/usr/lib/{ident}/*' -delete\n"
                '# 2. things the person asked to copy (copied once, then left alone)\n' + copy +
                '# 3. every folder becomes a real folder, every file a link to the packed file; anything already there is kept\n'
                'for f in "$APP"/* "$APP"/.[!.]*; do\n  [ -e "$f" ] || [ -L "$f" ] || continue\n  cp -rs "$f" "$DATA"/ 2>/dev/null\ndone\n'
                '#    (the packed folders may be read-only: the real folders made here must let the program add files)\n'
                'find "$DATA" -type d ! -perm -u+w -exec chmod u+w {} + 2>/dev/null\n'
                f'# 4. small settings-like files are copied (once), so the program can change them in place\n'
                f'find "$APP" -type f \\( {ext} \\) -size -{DATA_COPY_MAX + 1}c -exec sh -c \'A=$1; D=$2; shift 2\n'
                '  for f; do r=${f#"$A"/}\n    if [ -L "$D/$r" ]; then rm -f "$D/$r" && cp "$f" "$D/$r" && chmod u+w "$D/$r"; fi\n  done\' sh "$APP" "$DATA" {} +\n'
                'cd "$DATA" || exit 1\n')
    return out + f'exec "$HERE"/{shlex.quote(f"usr/lib/{ident}/{exe}")} {"".join(shlex.quote(a) + " " for a in args)}"$@"\n'


def app_libs(src, exe):
    """The .so folders to put on LD_LIBRARY_PATH (a package is searched deeper)."""
    return library_dirs(src, 5 if usr_layout(src, exe) else 3) if os.path.isdir(src) else []


def preview(src, name, exe, icon, category, terminal, version="", comment="", bundle=False, data=None, mime=(), meta=None, args=""):
    """(clean name, .desktop text, AppRun text) exactly as a build would write them, with the same checks and without
    copying anything."""
    name, version, comment, ident, exe, _ext = check_inputs(src, name, exe, icon, category, version, comment)
    real, args = os.path.realpath(src), split_args(args)
    return (ident, desktop_file(ident, name, category, terminal, version, comment, mime, meta),
            apprun_script(ident, exe, app_libs(real, exe), usr_layout(real, exe), bundle, None if data is None else data_copies(real, exe, data), args))


def make_appdir(src, name, exe, icon, category, terminal, appdir, version="", comment="", bundle=False, log=None, cancel=None, bwrap=None, data=None, mime=(), meta=None, args="", metainfo=""):
    """Lay out an AppDir in appdir (must not exist). src is a file or a folder; exe is the program to start,
    relative to the folder (ignored for a single file). With bundle, linuxdeploy copies the libraries the program needs into
    the AppDir. data (None = off, else a list of extra names to copy) makes AppRun use a writable data folder (see apprun_script). Returns the clean name used for files."""
    name, version, comment, ident, exe, ext = check_inputs(src, name, exe, icon, category, version, comment)
    src, args = os.path.realpath(src), split_args(args)
    lib = f"{appdir}/usr/lib/{ident}"
    os.makedirs(lib)
    if os.path.isdir(src):
        shutil.copytree(src, lib, symlinks=True, dirs_exist_ok=True,
                        ignore=lambda d, names: [n for n in names if outside_link(os.path.join(d, n), src)])
    else: shutil.copy2(src, f"{lib}/{exe}")
    prog = os.path.join(lib, exe)                   # the packed copy must be startable even if the original lost its bit
    os.chmod(prog, (os.stat(prog).st_mode & 0o7777) | 0o111)
    if icon: shutil.copy2(icon, f"{appdir}/{ident}{ext}")
    else: placeholder_icon(f"{appdir}/{ident}{ext}")
    shutil.copy2(f"{appdir}/{ident}{ext}", f"{appdir}/.DirIcon")
    # Menu integrators (AppImageLauncher, Gear Lever, appimaged...) look for the icon in the icon theme folder and the .desktop
    # file under usr/share, not only at the top of the AppDir, so the icon and the desktop file are put there as well.
    size = png_size(f"{appdir}/{ident}{ext}") if ext == ".png" else None
    side = size[0] if size and size[0] == size[1] and 16 <= size[0] <= 1024 else 256
    theme = f"{appdir}/usr/share/icons/hicolor/{'scalable' if ext == '.svg' else f'{side}x{side}'}/apps"
    os.makedirs(theme, exist_ok=True); shutil.copy2(f"{appdir}/{ident}{ext}", f"{theme}/{ident}{ext}")
    os.makedirs(f"{appdir}/usr/share/applications", exist_ok=True)
    with open(f"{appdir}/{ident}.desktop", "w") as f: f.write(desktop_file(ident, name, category, terminal, version, comment, mime, meta))
    shutil.copy2(f"{appdir}/{ident}.desktop", f"{appdir}/usr/share/applications/{ident}.desktop")
    if metainfo: copy_metainfo(metainfo, appdir, ident)
    if bundle: bundle_libraries(appdir, ident, exe, log, cancel, bwrap)
    with open(f"{appdir}/AppRun", "w") as f: f.write(apprun_script(ident, exe, app_libs(src, exe), usr_layout(src, exe), bundle, None if data is None else data_copies(src, exe, data), args))
    os.chmod(f"{appdir}/AppRun", 0o755)
    return ident
