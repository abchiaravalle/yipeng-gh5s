# Yi Peng — Open-Source Cinema Firmware for Lumix DC-GH5S (V2.5)

<p align="center">
  <img src="assets/yipeng_hero.jpg" alt="Yi Peng sky lantern shot on Panasonic Lumix DC-GH5S" width="100%">
</p>

**Yi Peng** unlocks the full multi-aspect sensor of the **Panasonic Lumix DC-GH5S (firmware V2.5)** for video and RAW stills. It installs in one click from Chrome or Edge, either **temporarily in RAM** or **permanently ("Always On")**, with no firmware file, no `.UPD` update, and no encryption key.

**[Open the 1-Click WebUSB Installer](https://d3n3m4.github.io/yipeng-gh5s/)** *(Chrome, Chromium, Brave, or Edge on macOS, Windows, Linux, or Android USB-OTG)*

100% free and open-source (MIT). If it helps you, you can support the R&D on **[Ko-fi](https://ko-fi.com/denema)** or **[Patreon](https://www.patreon.com/cw/d3n3m4)**.

[Install](#install) · [Sensor modes](#sensor-modes) · [Technical reference](TECHNICAL.md) · [Roadmap](#roadmap--support-independent-rd)

![Yi Peng Cinema OS v6.3](assets/yipeng_menu_v63.jpg)

## What You Get

* **Open Gate video:** the full sensor in 10-bit 4:2:2, plus `3:2`, `4:3` anamorphic, and `1:1`, at `23.98p / 24.00p / 25.00p`.
* **FHD 12-bit RAW video:** continuous `1920×1080` or `1920×800` `.YPR` to an exFAT SD card, straight from the REC button once enabled in the menu. Convert to CinemaDNG with `tools/ypr2dng.py`.
* **Bigger RAW stills:** up to `4128×2752` (`11.36 MP`) in 14-bit `.RW2`, and handheld bursts that merge into `25.6` or `45.4 MP` TIFFs.
* **A cinema menu on camera (`Fn4`):** 39 live controls with touch, in 5 languages: False Color, Luma Waveform, 18 framing guides, white balance, focus, peaking, and audio meters.
* **A softer, more organic image:** turn off the digital sharpening forced in V-Log L, and use 8+1 hardware 3D film LUTs or your own.
* **Wi-Fi remote:** live view, scopes, and controls on your computer with `tools/yipeng_wifi_studio.py`.
* **24-bit / 48 kHz audio** on the internal and 3.5 mm mics, without a DMW-XLR1.
* **SD bitrate profiles:** from `200 Mbps` ALL-Intra on V30 cards to `400 Mbps` on V60 (`500 Mbps` on V90, experimental).
* **Easy to undo:** pull the battery for 5 s to clear a RAM install, or click **Remove Always On** to return to factory stock.

## Install

Open **[https://d3n3m4.github.io/yipeng-gh5s/](https://d3n3m4.github.io/yipeng-gh5s/)** in **Chrome, Chromium, Brave, or Edge**:

1. Ensure your GH5S is on official Panasonic firmware **V2.5** with a charged battery (`> 50%` for Always On). Enter **USB Service Mode** (`04da:2370`): turn the camera **OFF**, then hold **`AF/AE LOCK` + `PLAY ▶`** while switching it **ON**, then connect via USB-C. If the camera offers a firmware update instead, decline it, delete the firmware `.bin` file from the SD card, and try again.
2. Click **Connect GH5S** → **Check Compatibility (Read-Only)**.
3. Pick your features & SD bitrate profile, then choose your installation mode:
   * **Temporary (RAM):** writes exclusively to volatile DRAM in ~2 seconds. Pull the battery for 5 s to return to stock.
   * **Always On (Permanent):** writes a self-verifying boot loader (`PB4_LOADER`) and `osd_cinema.bin` exclusively into the two unused 128 KiB `postboot3` (`0x40BC0000`) and `postboot4` (`0x40BE0000`) partitions with 100% readback verification and transactional sector-0 commit. Survives power-off and battery swaps.
   * **Remove Always On (Factory Stock):** restores factory `postboot3` / `postboot4` headers in one click, returning all 47 flash partitions to 100% stock V2.5 behavior.

#### Camera Settings for Open Gate

1. Unplug USB and turn the **Mode Dial** to **Creative Video (`🎥M`)**. Pressing Record from `P/A/S/M` starts stock 16:9 video instead.
2. In **Motion Picture → Rec Quality**, select a **`4K/A` 10-bit 4:2:2** mode at **`23.98p`, `24.00p`, or `25.00p`** (`MOV` or `MP4 LPCM`). Other modes, including `4K/A` `29.97p`, stay stock.
3. Press **`Fn4`** → **`1. SENSOR → Sensor Format`** and pick your format.

Prefer the command line? See the [Python CLI](TECHNICAL.md#python-cli-offline-verify-volatile-ram--permanent-always-on).

## Sensor Modes

Unlike standard 4:3 Micro Four Thirds sensors (`17.3 × 13.0 mm` = `225 mm²`), the GH5S uses Sony's oversized multi-aspect **IMX294CJK** (`18.96 × 12.86 mm` active silicon, `4176` clocked horizontal columns in 4K/A & Still RAW modes, Dual Native ISO `400 / 2500`). Factory firmware crops top/bottom in `16:9` and left/right in `4:3`; Yi Peng unlocks the entire chip simultaneously.

![What Yi Peng Unlocks on the GH5S Multi-Aspect Sensor](assets/yipeng_sensor_open_gate.svg)

### 10-bit 4:2:2 Video Modes (`23.98p / 24.00p / 25.00p` in 4K/A)

| Aspect Slot | Encoded Video | Sensor Readout | Ratio | FF Crop (Diag.) | Active Area & Optical Notes |
|---|---|---|---|---|---|
| **Open Gate** (`16:9` slot, default) | **`3680 × 2496`** | **`4080 × 2768`** | `1.474:1` | **`1.90×`** *(stock `2.03×`)* | **`242 mm²` (99.3% of 4096 env)** — `+24.7%` vs Stock 16:9, `+11.2%` vs Stock 4:3 |
| **Wide `3:2` Open Gate** (`16:9` slot + `--wide-open-gate`) | **`3744 × 2496`** | **`4080 × 2720`** | **`1.500:1`** | **`1.91×`** *(12 mm = 22.9 mm FF)* | **`238 mm²` (LDC-safe full width)** — exact `3:2` homothetic scaling (`99.0%` of H.264 L5.1) |
| **`3:2` MFT** (`3:2` slot) | **`3744 × 2496`** | `3840 × 2560` | `1.500:1` | `2.02×` | `211 mm²` — widest `3:2` strictly inside the `Ø 21.63 mm` MFT circle (0% corner vignette) |
| **`4:3` Anamorphic** (`4:3` slot) | **`3328 × 2496`** *(stock)* | `3680 × 2760` | `1.333:1` | `2.03×` | `218 mm²` — native 4:3 anamorphic capture |
| **`1:1` Square** (`1:1` slot) | **`2496 × 2496`** | `2752 × 2752` | `1.000:1` | `2.40×` | `162 mm²` — native 1:1 square capture |

Still photo modes and super-resolution are in the [technical reference](TECHNICAL.md#still-photo-modes--super-resolution).

## Tested on Real Hardware

Yi Peng is developed and tested on a GH5S running V2.5. The [qualification table](TECHNICAL.md#hardware-qualification-status-gh5s-v25) lists what was checked. The V90 bitrate profile is experimental, and continuous 4K RAW is still in research.

Something not working? [Open an issue](https://github.com/d3n3m4/yipeng-gh5s/issues/new/choose).

## Roadmap & Support Independent R&D

All stable releases of Yi Peng are — and will always remain — **100% free and open-source (MIT)**. Building this took hundreds of hours of clean-room ARM / Venus Engine 10 reverse engineering, live hardware qualification, and offline verification — shared openly with **zero paywalls, zero license keys, and zero subscriptions**.

* **GH5S Internal 4K / Open Gate RAW Video (Active R&D):** Continuous FHD 12-bit RAW (`1080p` / `800p`) already ships in v6.3; the next step is higher resolutions. Phase-1 tooling is already live in this repository (`tools/raw_video_probe.py` for hardware-validated VFE DMA `4080×2720` 12-bit RAW bursts & Dual-UHS-II `bench-sd`, and `tools/ypr2dng.py` for offline `.YPR`/`.RW2` → 16-bit Bayer **CinemaDNG 1.4** conversion in `NOCMP` 12/14-bit and lossless Panasonic `CMP` v4/v5 for DaVinci Resolve). Phase-2 research is actively exploring continuous internal RAW recording beyond FHD (12-bit / lossless `CMP` v4/v5) to **Dual UHS-II SD** or the camera's free **`1.74 GiB` `Pool #1` DRAM** burst buffer — targeting **`3:2` Open Gate (`4080×2720` / `4128×2752 @ 23.976p`)**, **`16:9` UHD**, and **`2.39:1` scope** crops depending on sustained UHS-II throughput.
* **Next Planned Body — Panasonic Lumix S5IIX (`Yi Peng OS`):** Bringing Yi Peng OS to the **Lumix S5IIX** is the next personal hardware target once GH5S v6.x / 4K RAW R&D settles.
* **Supporting Other Lumix Bodies (GH5, GH5 II, G9, BGH1, S5, S1H…):** Every firmware port is tested and qualified on real hardware — nothing is shipped blind without a physical body on the bench. Because I don't own other Lumix models, there are two ways to help expand support:
  * **Community contributors & testers:** If you own another Lumix body and want to collaborate on firmware analysis, testing, or lending a spare body, feel free to open a GitHub Issue.
  * **Fund R&D & test bodies:** If Yi Peng unlocked your GH5S or saved you from buying a newer camera, a one-time coffee on **[Ko-fi](https://ko-fi.com/denema)** or a monthly pledge on **[Patreon](https://www.patreon.com/cw/d3n3m4)** goes directly toward R&D time and used Lumix bodies to port Yi Peng to.

## Disclaimer & License

Yi Peng is an independent open-source project unaffiliated with Panasonic. LUMIX and GH5S are trademarks of Panasonic Holdings Corporation. This repository contains **zero** Panasonic firmware binaries, decrypted partitions, or cryptographic keys.

Always test new configurations in **Temporary (RAM)** mode first and use a **charged battery (`> 50%`)** before running **Always On** flash operations. Provided AS-IS under the [MIT License](LICENSE); use at your own risk. Anti-aliased menu glyphs (`osd_c/fonts_noto.h`) are derived from Google **Noto Sans** under the **[SIL Open Font License 1.1 (OFL-1.1)](docs/OFL-NotoSans.txt)**.
