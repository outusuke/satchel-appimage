# satchel

A small GTK4 + libadwaita front end for `appimagetool`. Pick a program (a file, a folder, a `.deb` or `.rpm` package, or an archive), name it, pick an icon, build an `.AppImage`.

It packs exactly what you give it. It does not copy in shared libraries unless you switch on **Bundle libraries**, so the result runs only where those libraries exist.

![satchel window](docs/screenshot.png)

## Example

    satchel ./myapp --name "My App" --exe bin/myapp --out ~/Apps

## Install

Needs Python 3. The window also needs PyGObject, GTK 4 and libadwaita.

- `appimagetool`: put it in your `PATH`, or let the window download it (https, from the AppImage project's GitHub releases).
- Optional: `linuxdeploy` (**Bundle libraries**), `zstd` (`.zst` packages and archives, unless Python is 3.14 or newer), `unsquashfs` (to unpack an AppImage-form appimagetool), `bubblewrap` (sandbox, see below).

Run `satchel`, or use the `Satchel-VERSION-x86_64.AppImage` from a GitHub release. The AppImage holds only the script, so the system still needs the packages above.

`satchel --install` copies Satchel to `~/.local/bin` and adds it to the app menu. `satchel --uninstall` removes both.

## Usage

Run `satchel` to open the window. Drop a program, folder or icon on it. **Preview files** shows the desktop file and `AppRun` that would be made. **Try it first** starts the program for a few seconds. **Ctrl+B** builds.

On the command line:

    satchel PROGRAM [--name N] [--exe E] [--icon I] [--category C] [--version V] [--comment T]
                    [--terminal] [--bundle-libs] [--writable-data] [--mime TYPE]
                    [--run-args=OPTIONS] [--out DIR] [--no-sandbox] [--try] [--dry-run] [-v]

`satchel --help` explains every option. `--dry-run` prints what would be made and builds nothing.

A `.deb`, `.rpm`, Arch package, archive or `.zip` is unpacked to a temporary folder first. Name, icon and categories are read from its `.desktop` file.

An AppImage is read-only. For a program that writes next to itself, use `--writable-data`.

## Limits and safety

- **Sandbox.** If `bwrap` is installed, builds, **Bundle libraries** and test runs use it automatically. `--no-sandbox` turns it off. It hides your home folder and, once a runtime file is set, the network.
- **It is not a security boundary.** The rest of the system stays readable, there is no system-call filter, and a test run shares your screen (on X11 a program can see your keystrokes). Do not run programs you do not trust.
- Without the sandbox, **Try it first** and **Bundle libraries** run the program on your computer.
- An Electron or Chromium app is started with `--no-sandbox`, because it cannot start its own sandbox inside an AppImage. `--run-args=` turns this off.
- Unpacking refuses an archive with more than 500,000 entries. It removes symbolic links that lead out of the unpacked folder.

## Development

`satchel` is built from the fragments in `src/`, joined in name order. A fragment may only use names from its own or a lower-numbered one.

    python3 build.py           # rewrite satchel from src/
    python3 build.py --check   # fail if satchel is out of date

Edit `src/`, never `satchel` itself.

## Tests

    python3 test_satchel.py

The tests need neither GTK nor a real appimagetool.

## License

GPL-3.0-or-later. See [LICENSE](LICENSE).
