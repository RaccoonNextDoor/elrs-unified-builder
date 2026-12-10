# Network notes: what actually slowed the build down

Measured on a Windows 11 machine in mainland China, no proxy, December 2026. Recorded
because every item below cost real time and none of it is documented upstream.

## 1. Cloud-synced working directory (the big one)

The Python interpreter and the ELRS checkout originally lived under
`C:\Users\<user>\OneDrive\Documents\...`.

| operation | in OneDrive | on a plain local path |
|---|---|---|
| `pip install --no-deps platformio` | never finished — 10 min, 126 s CPU, 0 output, 96 MB of cache | **5.2 s** |
| copying the source tree | — | 0.4 s |
| `pio platform install espressif8266` | — | 25 s + ~1 min for the 298 MB toolchain |

Symptom to recognise: pip burns CPU indefinitely with no output, and the pip cache grows
while nothing is installed. OneDrive's per-file sync blocks the thousands of small writes
that a wheel unpack performs.

**Rule: never build inside a synced folder.**

## 2. `raw.githubusercontent.com` vs `codeload.github.com`

| endpoint | result |
|---|---|
| `codeload.github.com` (tag / commit zips) | 1.9 MB in 1.3 s (~1.4 MB/s) |
| `raw.githubusercontent.com` (single files) | repeated 30 s timeouts |
| `github.com/<repo>/releases/download/...` (release assets) | download stalled at ~4 KB/s |
| `pypi.tuna.tsinghua.edu.cn` | index 0.1 s, wheels ~235 KB/s |

So: **use codeload** for source and library archives, and **avoid release assets** when the
link is bad. That is exactly why `build_rx.py` replaces the mavlink `git+https` dependency
with a codeload zip of the same commit instead of installing a git client and cloning.

## 3. Proxies can make it worse

A global proxy routes *domestic* mirrors through the tunnel too, so an already-working
Tsinghua or Aliyun mirror gets slower. Measure before assuming the proxy helps:

```powershell
$sw=[Diagnostics.Stopwatch]::StartNew()
Invoke-WebRequest -Uri 'https://codeload.github.com/ExpressLRS/ExpressLRS/zip/refs/tags/4.1.0' -OutFile x.zip -UseBasicParsing
"{0:N0} KB in {1:N1}s" -f ((Get-Item x.zip).Length/1KB), $sw.Elapsed.TotalSeconds
```

## 4. `git` is not required — but PlatformIO thinks it is

`lib_deps` contains `https://github.com/mavlink/c_library_v2.git#<sha>`. Without a git
binary the build dies with:

```
UserSideException: Please install Git client from https://git-scm.com/downloads
```

Two ways out:

* install git (a 50 MB download that may itself be slow — the MinGit release asset stalled
  at ~4 KB/s for us), or
* swap the dependency for the equivalent archive URL. PlatformIO accepts it and the
  resulting firmware is identical, because the library is only *present*, not compiled,
  for targets that do not enable MAVLink.

`build_rx.py` takes the second route.

## 5. `board_config` and non-interactive shells

`src/python/UnifiedConfiguration.py` runs as a post-build action. Without a
`board_config` project option it calls `interactiveProductSelect()`, and when stdin is not
a TTY that raises:

```
EOFError: EOF when reading a line
```

The build itself has already succeeded at that point — only the config append failed, so the
`.pio/build/<env>/firmware.bin` on disk is a *bare* image. Do not flash it. Pin
`board_config = <vendor>.<family>.<variant>` and rerun (incremental, ~26 s).
