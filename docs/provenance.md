# Provenance of the bundled binary

Everything needed to audit or rebuild `firmware/BAYCKRC-900Nano-RX-4.1.0-FCC.bin`.

## Inputs

| item | value |
|---|---|
| application source | `ExpressLRS/ExpressLRS` tag **4.1.0** (commit `a9d4a9cb5b`, from `src/VERSION`) |
| hardware definitions | `ExpressLRS/targets` `master`, files `targets.json` + `RX/Generic 900.json` + `logo/` |
| mavlink library | `mavlink/c_library_v2` commit `e54a8d2e8cf7985e689ad1c8c8f37dc0800ea87b` (zip form) |
| license | GPL-3.0 |

## Build configuration

| item | value |
|---|---|
| target | `bayckrc.rx_900.nano` |
| product name | `BAYCKRC 900MHz Nano RX` |
| lua name | `BK 900 Nano RX` |
| platform | `esp8285` (SX1276) |
| PlatformIO env | `Unified_ESP8285_900_RX_via_WIFI` |
| platform package | `espressif8266@4.2.1` |
| framework | `framework-arduinoespressif8266 @ ~3.30102.0` |
| toolchain | `platformio/toolchain-xtensa @ ~2.100300.220621` |
| scons | `tool-scons@4.41101.0` |
| user defines | `-DRegulatory_Domain_FCC_915 -DAUTO_WIFI_ON_INTERVAL=60 -DLOCK_ON_FIRST_CONNECTION` |
| patches | mavlink dep → zip; `board_config = bayckrc.rx_900.nano` |

## Result

| item | value |
|---|---|
| compressed image | `400,695` bytes, gzip (`1F 8B 08 08`) |
| raw image | `549,760` bytes |
| flash usage | 542,896 / 991,216 bytes (**54.8 %**) |
| RAM usage | 50,012 / 81,920 bytes (**61.0 %**) |
| SHA256 (shipped file) | `62bd29fb2957656ed197d57da85e9923c11ac4e005d42f3244b1a6d98aad181e` |
| `flash-discriminator` | `3675481176` (random per build — see note) |

Note: `flash-discriminator` is generated with `randint(1, 2**32-1)` during the build
(`src/python/build_flags.py`). A rebuild produces a different value and therefore different
bytes. Compare `product_name`/`lua_name` and behaviour, not hashes, when validating someone
else's build.

## Embedded config, as verified

```
product name : "BAYCKRC 900MHz Nano RX"
lua name     : "BK 900 Nano RX"
options      : {"flash-discriminator": 3675481176, "wifi-on-interval": 60,
                "lock-on-first-connection": true, ...}
layout       : 2048-byte block containing serial_rx / serial_tx / radio_miso / ...
```

Verify a copy with:

```bash
python tools/verify_firmware.py firmware/BAYCKRC-900Nano-RX-4.1.0-FCC.bin
```

## Hardware validation

Flashed over the receiver's WiFi updater (`http://10.0.0.1`, Update tab) onto a stock
`BAYCKRC 900MHz Nano RX` running firmware **3.3.1 (e051b8) FCC915**. Afterwards the receiver
bound to a `RadioMaster TX16S MK3` internal module running 4.1.0 with:

* `RF Band` 915 MHz, `Packet Rate` 100 Hz, `Telem Ratio` Std 1:32
* `Antenna Mode` Switch, `Link Mode` Normal
* Lua header shows the `C` (connected) flag and telemetry is received

Flashing clears the binding; press **Bind** in the ExpressLRS Lua to re-pair.
