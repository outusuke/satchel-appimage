# satchel

A small GTK4 + libadwaita front end for `appimagetool`: pick a program (a file, a folder, a `.deb` or `.rpm` package, or an archive), name it, pick an icon,
build an `.AppImage`. It packs exactly what you give it. It does **not** copy in shared libraries unless you switch on **Bundle libraries**, so the result
runs only where those libraries exist (the program warns you about libraries it can see are missing).

![satchel window](docs/screenshot.png)

## Needs

- Python 3, PyGObject, GTK 4, libadwaita (for the window only; the command line needs just Python 3)
- `appimagetool` (the window can download it, or use a file you downloaded)
- optional: `linuxdeploy` (the **Bundle libraries** switch / `--bundle-libs`)
- optional: `zstd` (only for `.zst` packages and archives, unless Python is 3.14 or newer)
- optional: `bubblewrap` (used automatically for builds and test runs when found), `unsquashfs` from squashfs-tools (to unpack an AppImage-form appimagetool)

## Download

Every GitHub release has `Satchel-VERSION-x86_64.AppImage`, built by Satchel itself. It holds only the script, so the system still needs
Python 3, PyGObject, GTK 4 and libadwaita (see above).

## Window

Run `satchel`. Drop a program, folder or icon on the window, or use the buttons.
**Preview files** shows the desktop file and `AppRun` that would be made. **Try it first** starts the program for a few
seconds. **Ctrl+B** builds.

## Put Satchel in the app menu

The **Satchel** section at the top of the window copies Satchel to `~/.local/bin/satchel` and adds a `satchel.desktop` entry in
`~/.local/share/applications` that starts that copy (**Add**; **Update** after a new version; **Remove** undoes both).
On the command line: `satchel --install` and `satchel --uninstall`.
The menu entry also lists Satchel under **Open With** for `.deb` and `.rpm` files, on any distribution:
right-click a package in your file manager, choose Satchel, and the window opens with the package loaded, ready to build an AppImage
(`satchel --open FILE` does the same from a terminal). Run **Update** once to add this to an entry made by an older Satchel. If `~/.local/bin` is not in your `PATH` you are told; the menu
entry works either way.

## Packages and archives

Drop a `.deb`, an `.rpm`, an Arch package (`.pkg.tar.zst`), a `.tar.gz` / `.tar.xz` / `.tar.bz2` / `.tar.zst` archive or a `.zip` on the window
(or pass it on the command line). It is unpacked to a temporary folder. For a package, the program, name, description,
category and icon are read from its own `.desktop` file, and `AppRun` points `PATH`, `XDG_DATA_DIRS` and `LD_LIBRARY_PATH`
into the package. For a plain archive the program and icon are found inside it like in any folder. Most recent `.rpm` files are
compressed with zstd, so they need `zstd` like a `.zst` archive does (unless Python is 3.14 or newer).

## Command line

    satchel PROGRAM [--name N] [--exe E] [--icon I] [--category C] [--version V] [--comment T]
                         [--terminal] [--bundle-libs]
                         [--writable-data [--writable NAME]...] [--mime TYPE]... [--run-args=OPTIONS] [--out DIR] [--no-sandbox] [--try [--seconds S]] [--dry-run] [-v]

If you give a folder and no icon, the most likely one inside it is used (it follows the `Icon=` line of a `.desktop` file there, then the file and folder names, then the size). In the window, when a folder holds several programs, the one named like the folder is chosen to start first.

A program, or a folder it sits in, that is a symbolic link leading outside the packed folder is refused, since the link would not be packed.

`--mime` (repeatable, for example `--mime pdf` or `--mime application/pdf`; the window has a **Files it can open** box that takes extensions separated by commas) adds a `MimeType=` line and `%F` to the desktop file (by default the types are read from the package's or folder's own `.desktop` file, and the window fills the box in the same way; that file's `StartupWMClass` and `Keywords` lines are copied too), so the file manager offers the app for those files and hands them to the program.

`--run-args=--no-sandbox` starts the program with those options every time (the window has a **Start options** box). An Electron or Chromium app (VS Code, Discord, Slack and similar) cannot start its own sandbox inside an AppImage, so Satchel finds the `chrome-sandbox` file it carries and fills in `--no-sandbox` by itself; `--run-args=` with nothing after it turns that off.

A package or folder that carries its own store description (an AppStream `.metainfo.xml` or `.appdata.xml` file) has it copied into the AppImage, so software stores and AppImage catalogs can show it. Its link to the desktop file is pointed at the one Satchel makes, and `appimagetool`'s own AppStream check is skipped for it.

`--dry-run` prints the files that would be made and builds nothing. `--try` only starts the program to see that it works.

## Programs that write next to themselves

An AppImage is read-only, so a program that reads `translations/` and saves `settings.json` or downloads files into its own folder fails.
Switch on **Writable data folder** (`--writable-data`) and `AppRun` starts the program in `~/.local/share/<name>` (or `$XDG_DATA_HOME/<name>`).
Nothing has to be set up for the program. Each time it starts, `AppRun` rebuilds the packed folder's tree there: every folder is a real
folder and every file is a link to the packed file. The program sees all its files (they follow app updates) and can create files and
folders anywhere, such as downloads, caches or saves. Small settings-like files (`.json`, `.ini`, `.conf`, `.toml`, `.yaml`, `.xml`, under 64 KB)
are copied once, at any depth, and then left alone so the program can change them. Files the program made are never touched. Links left by an
earlier start, including whole-folder links from an older Satchel, are replaced. If the data folder cannot be written (for example a sandbox
that keeps `~/.local/share` read-only), `AppRun` says so and stops.

Only one copy of such an app should run at a time: starting a second one relinks the files to its own mount.
A program that changes a big existing file in place cannot do it through a link. For that rare case list the file or folder with
`--writable PATH` (the window has a box for it); it is copied once instead of linked. `--dry-run` shows the exact `AppRun`.
`AppRun` uses `cp -rs` and `find` from coreutils and findutils.

## The sandbox

When `bwrap` is installed, builds, **Bundle libraries** and test runs go through bubblewrap on their own; there is no switch in the window.
On the command line `--no-sandbox` turns it off, and `--sandbox` makes a missing `bwrap` an error instead of a silent skip.
It hides your home folder and, once a runtime file is set, the network. It is a convenience, not a security
boundary: the rest of the system stays readable, there is no system-call filter, and a test run shares your screen (on X11 a program can see
your keystrokes). Do not run programs you do not trust. Unpacking limits: an archive with more than 500,000 entries is refused, and symbolic
links that lead out of the unpacked folder are removed.

## Development

`satchel` is built from the fragments in `src/` (named `NN_name.py`, joined in name order; a fragment may only use names from its own or a lower-numbered one).
Edit `src/`, then run `python3 build.py` to rewrite `satchel`; `python3 build.py --check` fails if `satchel` is not exactly what `src/` builds.
The build refuses to run when the layer rule is broken. The installable program is still the single file `satchel`.

## Releases

Pushing a tag such as `v1.2` runs the tests, builds the AppImage with `satchel` and attaches it to the release for that tag (created if missing).
On GitHub you can also start it from Actions, release, Run workflow, and type the tag; the release and tag are created for you.
Set `APP_VERSION` in `src/10_core.py` to match before releasing.

## Tests

    python3 test_satchel.py

The tests need neither GTK nor a real appimagetool.

## License

GPL-3.0-or-later. See [LICENSE](LICENSE).
