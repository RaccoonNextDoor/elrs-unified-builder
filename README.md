# ELRS Unified Firmware Builder

Build a **per-board** ExpressLRS 4.x firmware image from the official sources — including the
hardware config blob that upstream does not ship as a ready-made binary.

Every released ELRS image you can find online is either source code or a *generic* image.
If you have a specific receiver (or transmitter) and you want the firmware that actually
knows its pins, product name and power table, you have to build it. This repo automates
that, and ships a couple of ready-made binaries so the next person does not have to.

```text
$ python build_rx.py --target bayckrc.rx_900.nano --domain FCC_915
==> target : bayckrc.rx_900.nano
==> product: BAYCKRC 900MHz Nano RX  (lua: BK 900 Nano RX)
==> env    : Unified_ESP8285_900_RX_via_WIFI
==> domain : FCC_915
...
==> OK: out/ELRS-v4.1.0-bayckrc_rx_900_nano-FCC_915.bin
==> SHA256: 62bd29fb...
```

---

## Why a build step is unavoidable

ExpressLRS 4.x moved to **unified targets**. One compiled image serves every board that
shares a radio/platform; afterwards a small blob is appended to the end of the image:

| offset (relative) | size | contents |
|---|---|---|
| +0 | 128 B | `product_name`, NUL padded |
| +128 | 16 B | `lua_name`, NUL padded |
| +144 | 512 B | build options JSON (`flash-discriminator`, `wifi-on-interval`, …) |
| +656 | 2048 B | hardware layout JSON (pins, power tables) |
| +2704 | — | optional logo, optional `prior_target_name` marker |

So a 550 KB image becomes `552 KB + config`. A "bare" image will boot but will not know
what board it lives on — which is why you cannot simply download a generic `.bin` and
flash it. The config has to be appended by `src/python/UnifiedConfiguration.py`, driven by
the `board_config` entry in `platformio.ini`.

`flash-discriminator` is **randomly generated on every build**, so two builds of the same
target are functionally identical but never byte identical. Do not expect a hash match
against somebody else's build — compare `product_name` instead.

We measured this: two consecutive builds of `bayckrc.rx_900.nano` produced images of
identical length (549,760 bytes raw / 400,695 compressed) differing in **exactly 9 bytes**,
all of them inside the `flash-discriminator` value. Everything else — code, appended product
name, layout blob — was byte-identical. So a rebuild is a real reproduction, just not a
hash-identical one.

---

## Quick start

### 1. Install the toolchain

```bash
python -m pip install platformio
```

### 2. Find your target

```bash
python build_rx.py --list bayckrc
# bayckrc.rx_900.nano    BAYCKRC 900MHz Nano RX    esp8285
# bayckrc.rx_2400.nano   BAYCKRC 2.4GHz Nano RX    esp8285
# ...
```

The target path is `vendor.family.variant`, exactly as it appears in
[`ExpressLRS/targets`](https://github.com/ExpressLRS/targets) → `targets.json`.

### 3. Build

```bash
python build_rx.py --target bayckrc.rx_900.nano --domain FCC_915
```

| flag | meaning |
|---|---|
| `--target` | dotted target path (required) |
| `--domain` | `FCC_915`, `AU_915`, `EU_868`, `IN_866`, `ISM_2400`, `EU_CE_2400` |
| `--version` | ELRS release tag, default `4.1.0` |
| `--env` | override the PlatformIO env (defaults to `<firmware>_via_WIFI`) |
| `--out` | output directory, default `out/` |
| `--list VENDOR` | print every target for a vendor |

The domain **must match your transmitter**. `4.x` transmitters will not connect to `3.x`
receivers at all (ELRS major versions are not OTA compatible), so build both sides with
the same major version.

### 4. Verify before you flash

The build refuses to finish if the config blob is missing. To inspect a binary later:

```bash
python tools/verify_firmware.py out/ELRS-v4.1.0-bayckrc_rx_900_nano-FCC_915.bin
```

It prints the embedded product name, Lua name, build options and whether the image is
gzip-compressed (the ESP-based web updater detects gzip by a leading `0x1F` byte, so both
the compressed and the raw image are accepted).

### 5. Flash

* **WiFi** — power the board into WiFi mode (hold `BOOT` while powering up on most ESP
  targets), join `ExpressLRS RX` / `ExpressLRS TX` (`expresslrs`), open `http://10.0.0.1`,
  *Update* tab, drop the `.bin` in.
* **UART** — `pio run -e <env> -t upload` with the board on a serial adapter.
* **Betaflight passthrough** — build the `_via_BetaflightPassthrough` env instead.

Flashing clears the binding on receivers; press **Bind** in the ExpressLRS Lua afterwards.

---

## Prebuilt binaries

| file | target | version | domain | compressed | size | SHA256 |
|---|---|---|---|---|---|---|
| [`firmware/BAYCKRC-900Nano-RX-4.1.0-FCC.bin`](firmware/BAYCKRC-900Nano-RX-4.1.0-FCC.bin) | `bayckrc.rx_900.nano` | 4.1.0 | FCC_915 | yes (gzip) | 400,695 B | `62bd29fb2957656ed197d57da85e9923c11ac4e005d42f3244b1a6d98aad181e` |

Build metadata for each artifact lives next to it in a `.json` file. All prebuilts were
produced by `build_rx.py` on the pinned upstream tags — reproduce with:

```bash
python build_rx.py --target bayckrc.rx_900.nano --domain FCC_915 --version 4.1.0
```

Verified on hardware: `BAYCKRC 900MHz Nano RX` went from stock 3.3.1 to 4.1.0, bound to a
`RadioMaster TX16S MK3` internal module, `100 Hz`, `Telem Std 1:32`, `Antenna Switch`.

---

## Two patches you should know about

Both are applied automatically; listed here so you can reproduce the build by hand.

**1. `src/targets/common.ini` — mavlink dependency**

Upstream pulls the MAVLink C library over `git+https`, which makes PlatformIO demand a git
client, which many Windows machines and slim CI images do not have:

```ini
; before
mavlink_lib_dep = https://github.com/mavlink/c_library_v2.git#e54a8d2e...
; after  (same commit, plain archive)
mavlink_lib_dep = https://codeload.github.com/mavlink/c_library_v2/zip/e54a8d2e...
```

**2. `src/targets/<platform>-rx.ini` — pin the product config**

`UnifiedConfiguration.py` reads a `board_config` project option. Without it the post-build
hook tries to be interactive and dies with `EOFError` in a non-TTY shell:

```ini
[env:Unified_ESP8285_900_RX_via_WIFI]
extends = env:Unified_ESP8285_900_RX_via_UART
board_config = bayckrc.rx_900.nano
```

`src/hardware/` also has to exist — it is a verbatim copy of the
[`ExpressLRS/targets`](https://github.com/ExpressLRS/targets) repo (`targets.json`, `RX/`,
`TX/`, `logo/`). The build script clones nothing; it stages that directory from a zip.

---

## Network notes (important on slow or filtered links)

* **Do the build somewhere that is not cloud-synced.** A OneDrive / Dropbox / iCloud folder
  turned `pip install platformio` into a 10-minute no-op (100 % CPU, zero progress) because
  every written file blocks on sync. Moving the toolchain to a plain local path took the
  same install from minutes to **5 seconds**. This is the single biggest time sink we hit.
* Prefer `codeload.github.com` over `raw.githubusercontent.com` — in our tests codeload
  delivered ~1.4 MB/s where raw endpoints timed out repeatedly.
* `pip` mirrors help only if the destination is local; a mirror does not fix the sync
  problem above.

Full write-up: [`docs/network-notes.md`](docs/network-notes.md).

---

## How the build was validated

| check | method |
|---|---|
| config blob appended | search the decompressed image for `product_name` and `lua_name` |
| pins present | search for layout keys such as `serial_rx`, `radio_miso` |
| image accepted by updater | leading bytes `1F 8B 08 08` (gzip), which is what `devWIFI.cpp` sniffs |
| boots and binds | flashed to hardware, bound to a TX16S MK3 internal module, telemetry `C` flag |

`build_rx.py` performs the first two automatically and aborts if they fail.

---

## License and provenance

The generated firmware is a derivative of [ExpressLRS](https://github.com/ExpressLRS/ExpressLRS),
licensed **GPL-3.0**. The build scripts in this repository are released under the same
license. Binaries here are provided with their corresponding source pointer
(`docs/provenance.md`) so the GPL source-availability requirement is satisfied: fetch the
pinned tag, run `build_rx.py`, get an equivalent image.

No warranty. Flashing firmware can brick hardware; you do it at your own risk.

---

## 中文说明

* **为什么没有现成 bin**：ELRS 4.x 是 unified target 架构，官方只发源码，每个板子的固件要现场编，
  编完再往镜像尾部追加 128B 产品名 + 16B Lua 名 + 512B 编译选项 + 2048B 引脚表。
* **用法**：`python build_rx.py --list bayckrc` 查目标 → `--target ... --domain ...` 编译。
* **两个必打的补丁**：mavlink 依赖改 zip（否则强制要求 git）、`board_config` 钉死目标（否则交互提示报 EOFError）。
* **最大的坑**：不要把编译环境放在 OneDrive/坚果云同步目录里，`pip` 会卡到怀疑人生；放本地盘 5 秒装完。
* **域必须和发射端一致**；4.x 发射机连不上 3.x 接收机（大版本 OTA 不兼容）。
