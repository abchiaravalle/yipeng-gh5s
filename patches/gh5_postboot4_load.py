"""
Cold-boot persistent `postboot4` 'LOAD' image for original DC-GH5 firmware V2.6.

Model-specific: GH5 V2.6 only. Does not touch GH5S files or code paths.
Only `postboot4` (flash 0x40B60000, size 0x20000 -> RAM 0x05510000) is modified.

Boot chain (zero persistent task hooks after first normal-mode UI task runs):
  1. Panasonic `LOAD` loader (program VA 0x04122354) loads 128 KiB from flash
     0x40B60000 into RAM 0x05510000, checks magic `'LOAD'`, zero-fills
     [hdr+4, hdr+8) if non-empty (ours: start == end -> skipped), and copies
     [hdr+0x14, hdr+0x18) words to destination hdr+0x0C (adding +0x80000000 to dst
     if dst < 0x40000000; verified 0x8407B508 is a hardware alias of 0x0407B508).
     `LOAD` then runs cache-flush helpers (0x4360130(9) + 0x42BA2B2).
     We point hdr+0x0C at 0x8407B508 and hdr+0x14..+0x18 at our 8-byte trampoline
     `BOOT_TRAMP_8B` inside postboot4 RAM (0x05510040..0x05510048).
  2. When normal shooting mode's UI task calls `BOOT_HOOK_VA` (0x0407B508 — not
     called in Service Mode), our one-shot loader in postboot4 RAM:
       - restores stock 8 bytes at 0x0407B508 (`f0b50025c76889b0`) FIRST
       - writes master LUT table entries 27..30, the 12-byte trampoline at
         `PROG_TRAMP_VA` (0x04027200), and DCCMVACs all LUT/hook/table lines
       - writes `bl PROG_TRAMP_VA` at `0x042D76EE` LAST, flushes cache + ICIALLU
       - pops saved regs, replays original prologue `push {r4-r7,lr}; movs r5,#0`,
         and branches to `0x0407B50D` so the handler runs stock code from +4.
"""
from __future__ import annotations

import struct

from .asm import ThumbBuilder, thumb_bl
from .gh5_v26 import (
    ADDR_LUT_SELECT_BL,
    BOOT_HOOK_STOCK_8B,
    BOOT_HOOK_VA,
    GH5_FILM_CODE_BASE,
    GH5_FILM_LUT_BASE,
    PROG_TRAMP_VA,
    build_gh5_film_sim_writes,
    build_prog_trampoline,
)

PB4_FLASH_ADDR = 0x40B60000
PB4_RAM_BASE = 0x05510000
PB4_SIZE = 0x20000
LOAD_MAGIC = b"LOAD"

HDR_COPY_OFF = 0x40
LOADER_OFF = 0x80
LOADER_VA = PB4_RAM_BASE + LOADER_OFF
CONST_BLOCK_OFF = 0x400
CONST_BLOCK_VA = PB4_RAM_BASE + CONST_BLOCK_OFF
MAGIC_DONE_VA = PB4_RAM_BASE + 0x30
MAGIC_DONE_VAL = 0xB0071EA5

BOOT_TRAMP_8B = struct.pack("<HHI", 0x4A00, 0x4710, LOADER_VA | 1)


def _mcr_dccmvac_r5() -> bytes:
    return bytes.fromhex("07ee3a5f")


def _emit_clean_range(tb: ThumbBuilder, addr: int, size: int) -> None:
    a0 = addr & ~31
    a1 = (addr + size + 31) & ~31
    tb.mov32(5, a0)
    tb.mov32(6, a1)
    lbl = f"cl_{len(tb.buf)}"
    tb.label(lbl)
    lbl_off = tb.labels[lbl]
    tb.raw(_mcr_dccmvac_r5())          # mcr p15, 0, r5, c7, c10, #1 (DCCMVAC r5)
    tb.adds_imm8(5, 32)                # adds r5, #32
    tb.hw(0x42B5)                      # cmp r5, r6
    blo_pc = tb.pc
    off16 = lbl_off - (blo_pc + 4)
    assert -256 <= off16 <= 254 and off16 % 2 == 0
    tb.hw(0xD300 | ((off16 >> 1) & 0xFF))  # blo lbl


def _emit_icache_inval(tb: ThumbBuilder) -> None:
    tb.raw(bytes.fromhex("bff34f8f"))   # dsb sy
    tb.movs(5, 0)
    tb.raw(bytes.fromhex("07ee155f"))   # mcr p15, 0, r5, c7, c5, #0 (ICIALLU)
    tb.raw(bytes.fromhex("07eed55f"))   # mcr p15, 0, r5, c7, c5, #6 (BPIALL)
    tb.raw(bytes.fromhex("bff34f8f"))   # dsb sy
    tb.raw(bytes.fromhex("bff36f8f"))   # isb sy


def _emit_copy_words(tb: ThumbBuilder) -> None:
    """r4=src, r5=dst, r6=byte count (multiple of 4). Clobbers r3."""
    lbl = f"cp_{len(tb.buf)}"
    tb.label(lbl)
    lbl_off = tb.labels[lbl]
    tb.ldr(3, 4, 0)                    # ldr r3, [r4]
    tb.str_(3, 5, 0)                   # str r3, [r5]
    tb.adds_imm8(4, 4)                 # adds r4, #4
    tb.adds_imm8(5, 4)                 # adds r5, #4
    tb.raw(bytes.fromhex("043e"))      # subs r6, #4
    tb.hw(0x2E00)                      # cmp r6, #0
    bne_pc = tb.pc
    off16 = lbl_off - (bne_pc + 4)
    assert -256 <= off16 <= 254 and off16 % 2 == 0
    tb.hw(0xD100 | ((off16 >> 1) & 0xFF))  # bne lbl


def build_one_shot_loader(va: int = LOADER_VA) -> bytes:
    tb = ThumbBuilder(va)
    tb.push([4, 5, 6], lr=True)         # 16B push -> SP 8-byte aligned (pushed 4 regs incl LR)

    # 1. Restore stock 8 bytes at BOOT_HOOK_VA first
    stock_w0, stock_w1 = struct.unpack("<II", BOOT_HOOK_STOCK_8B)
    tb.mov32(4, BOOT_HOOK_VA)
    tb.mov32(5, stock_w0)
    tb.str_(5, 4, 0)
    tb.mov32(5, stock_w1)
    tb.str_(5, 4, 4)
    _emit_clean_range(tb, BOOT_HOOK_VA, 32)
    _emit_icache_inval(tb)

    # 2. Copy master table slice (48B) + trampoline (16B slot) from CONST_BLOCK
    tb.mov32(4, CONST_BLOCK_VA)
    tb.mov32(5, 0x0484F0E8 + 27 * 12)
    tb.mov32(6, 48)
    _emit_copy_words(tb)

    tb.mov32(4, CONST_BLOCK_VA + 0x40)
    tb.mov32(5, PROG_TRAMP_VA)
    tb.mov32(6, 16)
    _emit_copy_words(tb)

    _emit_clean_range(tb, GH5_FILM_CODE_BASE, 0x100)
    _emit_clean_range(tb, GH5_FILM_LUT_BASE, 0x2600)
    _emit_clean_range(tb, 0x0484F0E8 + 27 * 12, 64)
    _emit_clean_range(tb, PROG_TRAMP_VA, 32)
    _emit_icache_inval(tb)

    # 3. Arm selector `bl` at 0x042D76EE last (two 16-bit stores)
    bl_bytes = thumb_bl(ADDR_LUT_SELECT_BL, PROG_TRAMP_VA)
    hw0, hw1 = struct.unpack("<HH", bl_bytes)
    tb.mov32(4, ADDR_LUT_SELECT_BL)
    tb.mov32(5, hw0)
    tb.strh(5, 4, 0)
    tb.mov32(5, hw1)
    tb.strh(5, 4, 2)
    _emit_clean_range(tb, ADDR_LUT_SELECT_BL, 32)
    _emit_icache_inval(tb)

    # 4. Completion magic
    tb.mov32(4, MAGIC_DONE_VA)
    tb.mov32(5, MAGIC_DONE_VAL)
    tb.str_(5, 4, 0)
    _emit_clean_range(tb, MAGIC_DONE_VA, 32)

    # 5. Return cleanly to stock handler +4 (0x0407B50C)
    tb.pop([4, 5, 6], lr=True)
    tb.raw(bytes.fromhex("f0b50025"))   # original first 4B: push {r4-r7,lr}; movs r5,#0
    tb.mov32(4, 0x0407B50D)
    tb.hw(0x4720)                       # bx r4
    tb.align4()
    return tb.finish()


def build_postboot4_image(factory: bytes) -> bytes:
    assert len(factory) == PB4_SIZE
    img = bytearray(b"\xff" * PB4_SIZE)
    # 64-byte header: magic (4B) + 15 u32 words = 64B (0x00..0x40)
    hdr_words = [0xFFFFFFFF] * 15
    hdr_words[0] = 0x08872000     # +0x04 zero-fill start
    hdr_words[1] = 0x08872000     # +0x08 zero-fill end (equal -> skipped)
    hdr_words[2] = 0x8407B508     # +0x0C copy destination
    hdr_words[3] = 0x08872000     # +0x10 (unused by LOAD)
    hdr_words[4] = PB4_RAM_BASE + HDR_COPY_OFF       # +0x14 copy source start
    hdr_words[5] = PB4_RAM_BASE + HDR_COPY_OFF + 8   # +0x18 copy source end
    struct.pack_into("<4s15I", img, 0, LOAD_MAGIC, *hdr_words)

    img[HDR_COPY_OFF:HDR_COPY_OFF + 8] = BOOT_TRAMP_8B

    writes = build_gh5_film_sim_writes()
    mt_base = 0x0484F0E8 + 27 * 12
    mt_slice = bytearray(b"".join(struct.pack("<IIBBH", s, 0, 7, 0, 0) for s in (27, 28, 29, 30)))
    for addr, data, _label in writes:
        if mt_base <= addr < mt_base + 48:
            rel = addr - mt_base
            mt_slice[rel:rel + len(data)] = data
    img[CONST_BLOCK_OFF:CONST_BLOCK_OFF + 48] = bytes(mt_slice)

    tramp = build_prog_trampoline()
    assert len(tramp) <= 16
    img[CONST_BLOCK_OFF + 0x40:CONST_BLOCK_OFF + 0x40 + 16] = tramp.ljust(16, b"\x00")

    loader = build_one_shot_loader()
    assert LOADER_OFF + len(loader) < CONST_BLOCK_OFF, f"loader too big: {len(loader)}"
    img[LOADER_OFF:LOADER_OFF + len(loader)] = loader

    for addr, data, _label in writes:
        if not (PB4_RAM_BASE <= addr and addr + len(data) <= PB4_RAM_BASE + PB4_SIZE):
            continue
        ro = addr - PB4_RAM_BASE
        assert all(b == 0xFF for b in img[ro:ro + len(data)]), f"overlap at {addr:#x}"
        img[ro:ro + len(data)] = data
    return bytes(img)
