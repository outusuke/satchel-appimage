# ---- packages (.deb, .rpm): unpacked into a folder, then handled like any program folder ----
ARCHIVE_EXT = (".tar.gz", ".tgz", ".tar.xz", ".txz", ".tar.bz2", ".tbz2", ".tar.zst", ".tzst", ".zip")


PKG_EXT = (".deb", ".rpm") + ARCHIVE_EXT                  # a .pkg.tar.zst (Arch) is an archive that also holds a usr/ tree


MAX_UNPACKED = 8 << 30
MAX_ENTRIES = 500000                               # most files, folders and links an unpacked package or archive may hold
MAX_LINK = 4096                                    # longest symbolic link target read from a .zip


CATEGORY_MAP = {"Utility": "Utility", "TextEditor": "Utility", "Development": "Development", "IDE": "Development",
                "Graphics": "Graphics", "Network": "Network", "WebBrowser": "Network", "Email": "Network",
                "AudioVideo": "AudioVideo", "Audio": "AudioVideo", "Video": "AudioVideo", "Player": "AudioVideo",
                "Office": "Office", "Game": "Game", "Education": "Education", "Science": "Science",
                "System": "System", "Settings": "Settings"}


def is_package(path):
    """A .deb, an .rpm, an Arch package, a .tar.* archive or a .zip: something Satchel unpacks to find the program inside."""
    return os.path.isfile(path) and path.lower().endswith(PKG_EXT)


def package_hint(path):
    """The program name from a file name like firefox_159.0.1_amd64.deb, firefox-159.0.1.tar.xz or foo-1.2-1-x86_64.pkg.tar.zst."""
    n = os.path.basename(path)
    for ext in sorted(PKG_EXT, key=len, reverse=True):
        if n.lower().endswith(ext): n = n[:-len(ext)]; break
    n = re.sub(r"\.pkg$", "", n)
    n = n.split("_")[0]
    return re.sub(r"[-.]v?\d[\w.+~:-]*$", "", n) or n


def ar_members(f):
    """(name, data offset, size) of each member of an ar archive (a .deb is one)."""
    if f.read(8) != b"!<arch>\n": raise BuildError("That file is not a .deb package (it is not an ar archive).")
    while True:
        head = f.read(60)
        if len(head) < 60: return
        try: size = int(head[48:58])
        except ValueError: size = -1
        if head[58:60] != b"`\n" or size < 0: raise BuildError("The .deb package is damaged (bad archive header).")
        start = f.tell()
        yield head[:16].decode("ascii", "replace").strip().rstrip("/"), start, size
        f.seek(start + size + (size & 1))


def zstd_unpack(raw, out):
    """Decompress the zstd file raw into out (Python 3.14's own module, else the zstd program)."""
    try:
        from compression import zstd                                    # Python 3.14 and later
        with zstd.open(raw, "rb") as s_, open(out, "wb") as o: shutil.copyfileobj(s_, o)
        return out
    except ImportError: pass
    z = shutil.which("zstd")
    if not z: raise BuildError(f"zstd is needed to unpack this package: {install_hint('zstd')}")
    r = subprocess.run([z, "-d", "-q", "-f", "-o", out, raw], capture_output=True, text=True, errors="replace",
                       stdin=subprocess.DEVNULL, timeout=600)
    if r.returncode != 0: raise BuildError("Could not unpack the package:\n" + (r.stderr or r.stdout).strip()[-400:])
    return out


def _tar_ready(raw, name, work):
    """A tar file tarfile can open: gz, bz2 and xz are read directly, zstd is unpacked first."""
    kind = name[len("data.tar"):]
    if kind in ("", ".gz", ".bz2", ".xz"): return raw
    if kind != ".zst": raise BuildError(f"This package uses a compression Satchel does not know ({name}).")
    return zstd_unpack(raw, f"{work}/data.tar")


def drop_escaping_links(base):
    """Remove every symbolic link under base that does not lead to a place inside base. A link is checked when it is made,
    but a later link can change where an earlier one leads (a -> b/.. is fine until b becomes a link to the folder itself),
    so the whole tree is checked again once everything is unpacked, until nothing more is removed."""
    base = os.path.realpath(base)
    for _ in range(64):
        gone = 0
        for root, dirs, files in os.walk(base):
            for n in dirs + files:
                p = os.path.join(root, n)
                if outside_link(p, base): os.remove(p); gone += 1
            dirs[:] = [d for d in dirs if os.path.isdir(os.path.join(root, d)) and not os.path.islink(os.path.join(root, d))]
        if not gone: return
    raise BuildError("The package has too many symbolic links that lead into each other, so it was not unpacked.")


def extract_tar(tar_path, dest):
    """Unpack a tar into dest safely: nothing is written outside dest (no .., no writing through links), absolute
    links are rewritten to point inside dest and every link is checked again after unpacking, device files and the like
    are skipped, and the total size and the number of entries are limited."""
    base, total, count = os.path.realpath(dest), 0, 0
    inside = lambda p: p == base or p.startswith(base + os.sep)
    os.makedirs(base, exist_ok=True)
    try:
        with tarfile.open(tar_path, "r:*") as tar:
            for m in tar:
                count += 1
                if count > MAX_ENTRIES: raise BuildError(f"The package holds more than {MAX_ENTRIES:,} entries, so it was not unpacked.")
                parts = [x for x in m.name.split("/") if x not in ("", ".")]
                if not parts or ".." in parts: continue
                target = os.path.join(base, *parts)
                parent = os.path.dirname(target)
                if not inside(os.path.realpath(parent)): continue
                if m.isdir():
                    if os.path.islink(target): continue
                    os.makedirs(target, exist_ok=True); os.chmod(target, (m.mode & 0o777) | 0o700)
                    continue
                os.makedirs(parent, exist_ok=True)
                if m.isreg():
                    total += m.size
                    if total > MAX_UNPACKED: raise BuildError("The package is unpacked larger than 8 GB, so it was not unpacked.")
                    if os.path.lexists(target): os.remove(target)
                    with tar.extractfile(m) as src_, open(target, "wb") as out: shutil.copyfileobj(src_, out)
                    os.chmod(target, (m.mode & 0o777) | 0o600)
                elif m.issym():
                    link = m.linkname
                    if os.path.isabs(link): link = os.path.relpath(os.path.join(base, link.lstrip("/")), parent)
                    if not inside(os.path.realpath(os.path.join(parent, link))): continue
                    if os.path.lexists(target): os.remove(target)
                    os.symlink(link, target)
                elif m.islnk():
                    srcp = os.path.join(base, *[x for x in m.linkname.split("/") if x not in ("", ".")])
                    if inside(os.path.realpath(srcp)) and os.path.isfile(srcp):
                        if os.path.lexists(target): os.remove(target)
                        shutil.copy2(srcp, target)
        drop_escaping_links(base)
    except BuildError: raise
    except Exception as e: raise BuildError(f"Could not unpack the package: {e}")


def unpack_deb(path, dest):
    """Unpack a .deb (its data.tar.*) into dest, with Python's own tools (a .zst package also needs zstd)."""
    parent = os.path.dirname(os.path.abspath(dest))
    try:
        with open(path, "rb") as f:
            for name, off, size in ar_members(f):
                if name.startswith("data.tar"): break
            else: raise BuildError("There is no data.tar inside that file, so it is not a usable .deb package.")
            with tempfile.TemporaryDirectory(prefix="satchel-deb-", dir=parent) as work:
                raw = f"{work}/data"
                f.seek(off)
                with open(raw, "wb") as o:
                    left = size
                    while left > 0:
                        chunk = f.read(min(left, 1 << 20))
                        if not chunk: raise BuildError("The .deb package is cut short (damaged download?).")
                        o.write(chunk); left -= len(chunk)
                extract_tar(_tar_ready(raw, name, work), dest)
    except OSError as e: raise BuildError(f"Could not read the package: {e}")


RPM_LEAD = 96


def rpm_payload_offset(f):
    """Where the compressed payload starts in an .rpm: after the 96-byte lead, the signature header and the main header."""
    if f.read(4) != b"\xed\xab\xee\xdb": raise BuildError("That file is not an .rpm package.")
    f.seek(RPM_LEAD)
    for align in (8, 1):                            # the signature header is padded to 8 bytes, the main header is not
        head = f.read(16)
        if head[:4] != b"\x8e\xad\xe8\x01": raise BuildError("The .rpm package is damaged (bad header).")
        count, size = struct.unpack(">II", head[8:16])
        if count > 65535 or size > 256 << 20: raise BuildError("The .rpm package is damaged (bad header).")
        f.seek(count * 16 + size, 1)
        f.seek(-f.tell() % align, 1)
    return f.tell()


def rpm_payload(f, work):
    """The decompressed cpio payload of an .rpm, open for reading (f is at the start of the payload)."""
    import bz2, gzip, lzma
    head = f.read(6); f.seek(-len(head), 1)
    if head[:4] == b"\x28\xb5\x2f\xfd":
        raw = f"{work}/payload.zst"
        with open(raw, "wb") as o: shutil.copyfileobj(f, o)
        return open(zstd_unpack(raw, f"{work}/payload.cpio"), "rb")
    if head[:2] == b"\x1f\x8b": return gzip.GzipFile(fileobj=f)
    if head[:3] == b"BZh": return bz2.BZ2File(f)
    if head[:6] == b"\xfd7zXZ\x00" or head[:3] == b"\x5d\x00\x00": return lzma.LZMAFile(f)
    if head[:5] == b"07070": return f
    raise BuildError("This .rpm uses a payload compression Satchel does not know.")


def cpio_to_tar(src, tar_path):
    """Rewrite a cpio (newc) payload as an uncompressed tar, so that extract_tar's safety rules cover .rpm files too."""
    def take(n):
        data = src.read(n)
        while len(data) < n:
            more = src.read(n - len(data))
            if not more: raise BuildError("The .rpm package is cut short (damaged download?).")
            data += more
        return data

    def skip(n):
        while n > 0: n -= len(take(min(n, 1 << 20)))

    def head(name, size, mode, kind, link=""):
        ti = tarfile.TarInfo(name)
        ti.size, ti.mode, ti.type, ti.linkname = size, mode & 0o7777, kind, link
        return ti.tobuf(tarfile.PAX_FORMAT, "utf-8", "surrogateescape")
    pending, count, total = {}, 0, 0
    with open(tar_path, "wb") as out:
        while True:
            h = take(110)
            if h[:6] not in (b"070701", b"070702"):
                raise BuildError("This .rpm uses a payload format Satchel does not support (a file over 4 GB, perhaps)." if h[:6] == b"07070X"
                                 else "The .rpm package is damaged (its payload is not a cpio archive).")
            ino, mode, nlink, size, dev, namesize = (lambda f: (f[0], f[1], f[4], f[6], (f[7], f[8]), f[11]))(
                [int(h[i:i + 8], 16) for i in range(6, 110, 8)])
            name = take(namesize)[:-1].decode("utf-8", "surrogateescape")
            skip(-(110 + namesize) % 4)
            if name == "TRAILER!!!": break
            count, total = count + 1, total + size
            if count > MAX_ENTRIES: raise BuildError(f"The package holds more than {MAX_ENTRIES:,} entries, so it was not unpacked.")
            if total > MAX_UNPACKED: raise BuildError("The package is unpacked larger than 8 GB, so it was not unpacked.")
            kind = stat.S_IFMT(mode)
            if kind == stat.S_IFREG and nlink > 1 and size == 0:
                pending.setdefault((dev, ino), []).append((name, mode))        # cpio stores the data with the last of the hard links
            elif kind == stat.S_IFREG:
                out.write(head(name, size, mode, tarfile.REGTYPE))
                left = size
                while left:
                    chunk = take(min(left, 1 << 20)); out.write(chunk); left -= len(chunk)
                out.write(b"\0" * (-size % 512))
                for other, m in pending.pop((dev, ino), []): out.write(head(other, 0, m, tarfile.LNKTYPE, name))
            elif kind == stat.S_IFDIR: out.write(head(name, 0, mode, tarfile.DIRTYPE)); skip(size)
            elif kind == stat.S_IFLNK and size <= MAX_LINK: out.write(head(name, 0, mode, tarfile.SYMTYPE, take(size).decode("utf-8", "surrogateescape")))
            else: skip(size)
            skip(-size % 4)
        for names in pending.values():
            for name, mode in names: out.write(head(name, 0, mode, tarfile.REGTYPE))
        out.write(b"\0" * 1024)


def unpack_rpm(path, dest):
    """Unpack an .rpm (its compressed cpio payload) into dest, with Python's own tools (a zstd payload also needs zstd)."""
    parent = os.path.dirname(os.path.abspath(dest))
    try:
        with open(path, "rb") as f, tempfile.TemporaryDirectory(prefix="satchel-rpm-", dir=parent) as work:
            f.seek(rpm_payload_offset(f))
            with rpm_payload(f, work) as payload: cpio_to_tar(payload, f"{work}/payload.tar")
            extract_tar(f"{work}/payload.tar", dest)
    except BuildError: raise
    except Exception as e: raise BuildError(f"Could not unpack the package: {e}")


def extract_zip(zip_path, dest):
    """Unpack a .zip into dest with the same safety rules as extract_tar (nothing outside dest, links kept only when
    they stay inside and are checked again after unpacking, size and number of entries limited). The program's
    executable bit is kept."""
    base, total = os.path.realpath(dest), 0
    inside = lambda p: p == base or p.startswith(base + os.sep)
    os.makedirs(base, exist_ok=True)
    try:
        with zipfile.ZipFile(zip_path) as zf:
            infos = zf.infolist()
            if len(infos) > MAX_ENTRIES: raise BuildError(f"The archive holds more than {MAX_ENTRIES:,} entries, so it was not unpacked.")
            for zi in infos:
                parts = [x for x in zi.filename.replace("\\", "/").split("/") if x not in ("", ".")]
                if not parts or ".." in parts: continue
                target = os.path.join(base, *parts); parent = os.path.dirname(target)
                if not inside(os.path.realpath(parent)): continue
                mode = (zi.external_attr >> 16) & 0o7777
                if zi.is_dir():
                    if not os.path.islink(target): os.makedirs(target, exist_ok=True); os.chmod(target, (mode & 0o777) | 0o700)
                    continue
                os.makedirs(parent, exist_ok=True)
                if stat.S_ISLNK(zi.external_attr >> 16):               # the file type bits are in mode's upper part, which & 0o7777 cut off
                    if zi.file_size > MAX_LINK: continue
                    link = zf.read(zi).decode("utf-8", "replace")
                    if os.path.isabs(link): link = os.path.relpath(os.path.join(base, link.lstrip("/")), parent)
                    if not inside(os.path.realpath(os.path.join(parent, link))): continue
                    if os.path.lexists(target): os.remove(target)
                    os.symlink(link, target)
                    continue
                if os.path.lexists(target): os.remove(target)
                with zf.open(zi) as src_, open(target, "wb") as out:
                    while True:
                        chunk = src_.read(1 << 20)
                        if not chunk: break
                        total += len(chunk)
                        if total > MAX_UNPACKED: raise BuildError("The archive is unpacked larger than 8 GB, so it was not unpacked.")
                        out.write(chunk)
                os.chmod(target, ((mode & 0o777) or 0o644) | 0o600)
        drop_escaping_links(base)
    except BuildError: raise
    except Exception as e: raise BuildError(f"Could not unpack the archive: {e}")


def single_folder(dest):
    """dest, or the one folder inside it when that is all it holds (firefox.tar.xz holds just firefox/)."""
    try: names = os.listdir(dest)
    except OSError: return dest
    if len(names) == 1:
        inner = os.path.join(dest, names[0])
        if os.path.isdir(inner) and not os.path.islink(inner): return inner
    return dest


def unpack_archive(path, dest):
    """Unpack a .zip or .tar.* into dest."""
    if path.lower().endswith(".zip"): return extract_zip(path, dest)
    with tempfile.TemporaryDirectory(prefix="satchel-tar-", dir=os.path.dirname(os.path.abspath(dest))) as work:
        raw = path
        if path.lower().endswith((".zst", ".tzst")): raw = zstd_unpack(path, f"{work}/archive.tar")
        extract_tar(raw, dest)


def unpack_package(path, dest):
    """Unpack a .deb, an .rpm, an Arch package, a .tar.* archive or a .zip into dest. Returns the folder to use as the program
    folder: dest itself, except that an ordinary archive holding a single folder gives that folder."""
    low = path.lower()
    if low.endswith(".deb"):
        unpack_deb(path, dest); return dest
    if low.endswith(".rpm"):
        unpack_rpm(path, dest); return dest
    if not low.endswith(ARCHIVE_EXT): raise BuildError("Only .deb and .rpm packages, .tar.* archives and .zip files can be opened.")
    try: unpack_archive(path, dest)
    except OSError as e: raise BuildError(f"Could not read the archive: {e}")
    return dest if ".pkg." in os.path.basename(low) else single_folder(dest)


def parse_desktop(path):
    """The keys of the [Desktop Entry] group of a .desktop file (first value of each, translations left out)."""
    out, inside = {}, False
    try:
        with open(path, encoding="utf-8", errors="replace") as f: text = f.read(50000)
    except OSError: return out
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("["): inside = line == "[Desktop Entry]"
        elif inside and "=" in line and not line.startswith("#"):
            k, _, v = line.partition("=")
            if "[" not in k: out.setdefault(k.strip(), v.strip())
    return out


def mime_list(value):
    """The file types in a MimeType= value. Web-link handlers (x-scheme-handler/...) do not take files, so they are left out."""
    return [m for m in value.split(";") if "/" in m and not m.startswith("x-scheme-handler/")]


META_KEYS = ("StartupWMClass", "Keywords")


def desktop_meta(entry):
    """The window class and search keywords of a .desktop entry (as read by parse_desktop), for those it has."""
    return {k: entry[k] for k in META_KEYS if entry.get(k)}


def folder_desktop(folder, depth=4):
    """The first .desktop entry inside folder that lists file types, a window class or keywords ({} when none does)."""
    base = os.path.realpath(folder)
    for root, dirs, files in os.walk(base):
        if root[len(base):].count(os.sep) >= depth: dirs[:] = []
        for fn in sorted(files):
            if not fn.endswith(".desktop"): continue
            entry = parse_desktop(os.path.join(root, fn))
            if mime_list(entry.get("MimeType", "")) or desktop_meta(entry): return entry
    return {}


METAINFO_DIRS = ("usr/share/metainfo", "usr/share/appdata", "share/metainfo", "share/appdata", "")
MAX_METAINFO = 1024 * 1024


def metainfo_names(path):
    """The ids a store description gives for its app: the <id> and the desktop-id <launchable>, without a .desktop ending."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f: text = f.read(MAX_METAINFO)
    except OSError: return set()
    found = re.findall(r"<id>\s*([^<\s]+)\s*</id>|<launchable[^>]*>\s*([^<\s]+)\s*</launchable>", text)
    return {(a or b).removesuffix(".desktop") for a, b in found}


def find_metainfo(root, stem=""):
    """The store description (AppStream .metainfo.xml or .appdata.xml file) the program carries, as a path, or ''. When there
    are several, the one for the .desktop file called stem.desktop; if none fits, none is used."""
    base, found = os.path.realpath(root), []
    for sub in METAINFO_DIRS:
        d = os.path.join(base, sub)
        if not os.path.isdir(d): continue
        for fn in sorted(os.listdir(d)):
            p = os.path.realpath(os.path.join(d, fn))
            if fn.endswith((".metainfo.xml", ".appdata.xml")) and os.path.isfile(p) and p.startswith(base + os.sep): found.append(p)
    if len(found) > 1: found = [p for p in found if stem and stem in metainfo_names(p)]
    return found[0] if len(found) == 1 else ""


def package_info(root, hint=""):
    """What an unpacked package says about itself: its programs (usr/bin, usr/games, opt), the one to start, and the
    name, description, category, terminal flag, file types, window class, keywords and icon from its .desktop file, the start options it needs and its store description. Missing things are '' or None."""
    root = os.path.realpath(root)
    every = find_executables(root)
    exes = [e for e in every if e.startswith(("usr/bin/", "usr/games/", "opt/"))] or every
    by_name = {os.path.basename(e): e for e in exes}
    entries, apps = [], os.path.join(root, "usr/share/applications")
    if os.path.isdir(apps):
        for fn in sorted(os.listdir(apps)):
            d = parse_desktop(os.path.join(apps, fn)) if fn.endswith(".desktop") else {}
            if d.get("Type", "Application") == "Application" and d.get("NoDisplay", "").lower() != "true": entries.append({**d, "_file": fn})
    def exec_name(d):
        words = [w for w in d.get("Exec", "").split() if w != "env" and "=" not in w]
        return os.path.basename(words[0]) if words else ""
    entry = next((d for d in entries if exec_name(d) in by_name), entries[0] if entries else {})
    exe = by_name.get(exec_name(entry)) or by_name.get(hint) or (exes[0] if exes else "")
    icon_name = entry.get("Icon", "")
    names = [icon_name] if icon_name else []
    hints = [os.path.basename(exe), hint, *names]
    icon = None
    for sub in ("usr/share/icons", "usr/share/pixmaps", "opt", ""):
        d = os.path.join(root, sub)
        if os.path.isdir(d): icon = find_icon(d, hints, depth=7, limit=20000, extra_names=names)
        if icon: break
    category = next((CATEGORY_MAP[c] for c in entry.get("Categories", "").split(";") if c in CATEGORY_MAP), "")
    return {"exes": exes, "exe": exe, "name": entry.get("Name", ""), "comment": entry.get("Comment", ""),
            "category": category, "terminal": entry.get("Terminal", "").lower() == "true", "icon": icon,
            "mime": mime_list(entry.get("MimeType", "")), "meta": desktop_meta(entry),
            "args": electron_args(root), "metainfo": find_metainfo(root, entry.get("_file", "").removesuffix(".desktop"))}
