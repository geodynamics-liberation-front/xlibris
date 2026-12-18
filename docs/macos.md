# xlibris on macOS: notes for later

Nothing here has been tried on a Mac yet.  These are notes for making
`xlibris mount` and `xlibris service` work there; on Linux,
`xlibris service install` already sets up the mount as a systemd user
service.

## FUSE

The mount uses mfusepy, which loads a libfuse library with ctypes.  macOS
has none built in; there are two choices:

- **macFUSE** (https://macfuse.github.io): a kernel extension.  On Apple
  Silicon it has to be allowed in recovery mode (reduced security), which
  many people will not want.
- **FUSE-T** (https://www.fuse-t.org): no kernel extension; it serves the
  filesystem over a local NFS mount.  It ships a libfuse-compatible
  library.

To check first:

- Which of them mfusepy finds by itself, and whether `FUSE_LIBRARY_PATH`
  has to point at the library.  mfusepy picks libfuse 2 or 3 at runtime;
  FUSE-T provides the libfuse 2 API.
- Whether the read-only views (`all/`, `author/`, `tag/`...) and `mkdir`
  and `rmdir` under `tag/` behave the same under FUSE-T's NFS layer, and
  how quickly new papers appear (NFS clients cache attributes).
- `xlibris unmount` uses `fusermount3` or `fusermount` on Linux and
  falls back to `umount` without them, as on macOS; check that this
  works there, or whether `diskutil unmount` is needed.
- The tests in `test/cases/test_fs.py` that mount for real are skipped
  when FUSE is missing; run them on a Mac with each library.

## The service: launchd instead of systemd

launchd's per-user agents do what the three systemd units do on Linux.

- `~/Library/LaunchAgents/org.xlibris.mount.plist` runs the mount:

  ```xml
  <key>Label</key><string>org.xlibris.mount</string>
  <key>ProgramArguments</key>
  <array><string>/Users/NAME/.local/bin/xlibris</string>
         <string>mount</string><string>--foreground</string></array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>
  ```

  KeepAlive with SuccessfulExit false restarts it after a crash, like
  systemd's Restart=on-failure.  The systemd unit also runs
  `xlibris unmount` first, to take over from a mount started by hand; a
  launchd agent has no ExecStartPre, so the program would be a small
  shell script, or `xlibris mount` could do the takeover itself.

- `~/Library/LaunchAgents/org.xlibris.update.plist` watches uv's receipt,
  `~/.local/share/uv/tools/xlibris/uv-receipt.toml`, with `WatchPaths`,
  and restarts the mount with

      launchctl kickstart -k gui/$(id -u)/org.xlibris.mount

  after waiting until the new `xlibris --version` runs, as the systemd
  update unit does.  A uv reinstall deletes and recreates the tool's
  folder, so the watch fires more than once; check how WatchPaths
  behaves when the watched file disappears and comes back.

- Loading and unloading: `launchctl bootstrap gui/$(id -u) PLIST` and
  `launchctl bootout gui/$(id -u)/LABEL`; status from
  `launchctl print gui/$(id -u)/org.xlibris.mount`.

`xlibris service` would choose the launchd agents when `sys.platform` is
`darwin`; `src/xlibris/service.py` already separates writing the files
from starting them, so a launchd version fits beside the systemd one.

## Other differences to check

- Library paths: `~/Documents/xlibris` exists on a Mac too, but Finder
  and Spotlight index mounted filesystems; Spotlight indexing of the
  mount may need turning off (`mdutil -i off MOUNTPOINT`).
- `xlibris import`'s browser step uses `~/Downloads`, which is the same.
- poppler's `pdftotext` and `pdfinfo` come from Homebrew
  (`brew install poppler`).
- OCRmyPDF, optional for `xlibris ocr`, comes from Homebrew too
  (`brew install ocrmypdf`, which brings Tesseract and Ghostscript).
