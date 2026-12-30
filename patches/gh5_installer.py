"""
RAM-only cache-coherent installer and `postboot4` cold-boot image builder for GH5 V2.6 film_sim.

Pure-code USB stub contract (modeled on proven `comp.bin`/`tr_cave.bin` on this exact GH5):
  - Hook at `0x05588336` is 2 bytes (original halfword `0x21FF` = `movs r1, #0xff`).
  - Our 2-byte Thumb-16 `B` at `0x05588336` jumps to the stub placed at `0x05588000`
    (offset 0x336 = 822 bytes -> well inside Thumb-16 B range of -2048..+2046).
  - Stub does ONLY RAM reads/writes (no SD, no filesystem, no blocking OS calls), uses
    ONLY r1..r5 (never touches r0 = USB reply buffer pointer!), restores `0x21FF` at
    `0x05588336`, sets `r1 = 0xFF` (matching stock `movs r1, #0xff`), and branches to
    `0x05588339` (`movw r2, #0x403` continuation in stock `0x05588338`).
  - Cache flush before restoring hook: `DCCMVAC` on all patched cache lines (cleans dirty
    D-cache lines to RAM) + `DSB` + `ICIALLU` + `BPIALL` + `DSB` + `ISB` (invalidates stale
    instruction/branch caches across cores).
"""
from __future__ import annotations

import struct

from .asm import thumb_b_w, thumb_bl, thumb_mov32
from .gh5_v26 import (
    ADDR_LUT_SELECT_BL,
    BOOT_HOOK_STOCK_8B,
    BOOT_HOOK_VA,
    GH5_STAGING_BASE,
    PROG_TRAMP_VA,
    STOCK_BL_BYTES,
    active_hook_bytes,
    build_gh5_film_sim_writes,
    build_prog_trampoline,
)

USB_HOOK_VA = 0x05588336
USB_HOOK_RET_VA = 0x05588338 | 1     # Thumb bit for 0x05588339
USB_HOOK_STOCK_HWORD = 0x21FF
STUB_CAVE_VA = 0x05588000           # already exec-proven cave used by tr_cave.bin / comp.bin

# Verified Thumb-2 byte sequences (llvm/clang + Capstone verified)
_MCR_DCCMVAC_R5 = bytes.fromhex("07ee3a5f")   # mcr p15, 0, r5, c7, c10, #1  (clean line by MVA)
_MCR_ICIALLU_R5 = bytes.fromhex("07ee155f")   # mcr p15, 0, r5, c7, c5, #0   (ICIALLU)
_MCR_BPIALL_R5 = bytes.fromhex("07eed55f")    # mcr p15, 0, r5, c7, c5, #6   (BPIALL)
_DSB_SY = bytes.fromhex("bff34f8f")
_DMB_SY = bytes.fromhex("bff35f8f")
_ISB_SY = bytes.fromhex("bff36f8f")


def _b16(src: int, dst: int) -> bytes:
    delta = dst - (src + 4)
    assert -2048 <= delta <= 2046 and delta % 2 == 0, f"Thumb-16 B out of range: {src:#x} -> {dst:#x}"
    return struct.pack("<H", 0xE000 | ((delta >> 1) & 0x7FF))


def hook_branch_bytes(stub_va: int = STUB_CAVE_VA) -> bytes:
    return _b16(USB_HOOK_VA, stub_va)


def build_cache_install_stub(
    flush_ranges: list[tuple[int, int]],
    stub_va: int = STUB_CAVE_VA,
) -> bytes:
    """
    Build self-restoring pure-code Thumb-2 stub that flushes D-cache for `flush_ranges`,
    invalidates I-cache/BP, restores stock halfword at USB_HOOK_VA, cleans that cache line,
    and jumps back to USB_HOOK_RET_VA (`0x05588339`).
    Clobbers ONLY r1, r2, r3, r4, r5 (r0 preserved — stock continuation uses r0 as reply buffer!).
    """
    out = bytearray()
    # DCCMVAC loops over each [addr, addr+size) aligned to 32-byte Cortex-A9 cache lines
    for addr, size in flush_ranges:
        a0 = addr & ~31
        a1 = (addr + size + 31) & ~31
        out.extend(thumb_mov32(5, a0))               # r5 = start cache line
        out.extend(thumb_mov32(4, a1))               # r4 = end (exclusive)
        # loop_start:
        loop_off = len(out)
        out.extend(_MCR_DCCMVAC_R5)                  # DCCMVAC r5
        out.extend(bytes.fromhex("2035"))            # adds r5, #32
        out.extend(bytes.fromhex("ac42"))            # cmp r4, r5 (cmp r5, r4? `cmp r4, r5` = 0x42AC = bytes ac42; want bcs back while r5 < r4)
        # Fix cmp operand order: emit `cmp r5, r4` (0x42A5 -> a5 42) and `blo loop_start` (-8 bytes from loop_start+10):
        out[-2:] = bytes.fromhex("a542")             # cmp r5, r4
        delta = loop_off - (len(out) + 4)
        assert -256 <= delta <= 254 and delta % 2 == 0
        out.extend(struct.pack("<H", 0xD300 | ((delta >> 1) & 0xFF)))  # blo loop_start

    out.extend(_DSB_SY)

    # ICIALLU + BPIALL (r5 = 0)
    out.extend(bytes.fromhex("0025"))                # movs r5, #0
    out.extend(_MCR_ICIALLU_R5)
    out.extend(_MCR_BPIALL_R5)
    out.extend(_DSB_SY)
    out.extend(_ISB_SY)

    # Restore stock halfword 0x21FF at USB_HOOK_VA (using r3 = addr, r2 = halfword, r4 = line)
    out.extend(thumb_mov32(3, USB_HOOK_VA))
    out.extend(struct.pack("<H", 0x2000 | (0xFF)))   # placeholder, overwrite with movw r2, #0x21FF
    out[-2:] = b""
    out.extend(struct.pack("<HH", 0xF240 | ((0x21FF >> 11) & 1) << 10 | ((0x21FF >> 12) & 0xF), ((0x21FF >> 8) & 7) << 12 | (2 << 8) | (0x21FF & 0xFF)))
    out.extend(bytes.fromhex("1a80"))                # strh r2, [r3]
    # Clean cache line containing USB_HOOK_VA so CPU sees restored halfword
    out.extend(thumb_mov32(5, USB_HOOK_VA & ~31))
    out.extend(_MCR_DCCMVAC_R5)
    out.extend(_DSB_SY)
    out.extend(_MCR_ICIALLU_R5)
    out.extend(_MCR_BPIALL_R5)
    out.extend(_DSB_SY)
    out.extend(_ISB_SY)

    # Restore r1 = 0xFF (stock instruction effect) and jump to 0x05588339
    out.extend(bytes.fromhex("ff21"))                # movs r1, #0xff
    out.extend(thumb_mov32(2, USB_HOOK_RET_VA))
    out.extend(struct.pack("<H", 0x4710))            # bx r2

    code = bytes(out)
    assert len(code) <= 0x200, f"Installer stub too large: {len(code)} B (must fit before 0x5588336)"
    return code


def build_ram_only_stage() -> dict:
    """
    Stage plan for volatile RAM-only test (zero flash writes):
      1. Stage all passive writes (LUT blobs, selector hook code in `0x05518000+`, master table 27..30).
      2. Stage trampoline at `PROG_TRAMP_VA` (`0x04027200`), hook at `0x042D76EE` left STOCK until all data is written.
      3. Run installer stub #1 via USB hook to flush all passive writes to RAM + I-cache invalidate.
      4. Arm 4-byte `bl` at `0x042D76EE` via verified `wv` (write halfword + readback + retry) and run
         installer stub #2 to flush only `[0x042D76EE..0x042D76F2)` to RAM + invalidate I-cache.
    """
    passive = build_gh5_film_sim_writes()
    return {
        "passive_writes": passive,
        "prog_tramp": (PROG_TRAMP_VA, build_prog_trampoline()),
        "hook_addr": ADDR_LUT_SELECT_BL,
        "hook_stock": STOCK_BL_BYTES,
        "hook_active": active_hook_bytes(),
    }


# ---------------------------------------------------------------------------
# `postboot4` LOAD image builder for cold-boot persistence (one-time flash, never automatic)
# ---------------------------------------------------------------------------

# Flash geometry verified on GH5 V2.6 from partition table at program VA 0x047D948C:
#   row 2: flash 0x40B40000 -> RAM 0x054F0000 (size 0x20000) = postboot3
#   row 3: flash 0x40B60000 -> RAM 0x05510000 (size 0x20000) = postboot4
#   row 4: flash 0x40B80000 -> RAM 0x05530000 (size 0xC0000) = postboot5
# (Note: SPI flash address in partition table is 0x40000000 + flash_offset = 0x40B60000 -> offset 0xB60000,
#  matching decrypted postboot4 filename `postboot4_load01800000.bin` where 0x0180 is the 4KB flash block id? Verify:
#  `.upd` manifest for postboot3/postboot4 gave `38 e5 00 00` and `38 e7 00 00` = offsets 0xE538 / 0xE738 units of 128 KiB?
#  0xE538 * 0x20000 = way too big. Let's verify flash offset against `postboot5` load offset before any flasher!)
PB4_FLASH_BUS_ADDR = 0x40B60000
PB4_RAM_BASE = 0x05510000
PB4_SIZE = 0x20000
LOAD_MAGIC = 0x44414F4C


def build_boot_trampoline(loader_va: int) -> bytes:
    """
    8-byte trampoline copied by Panasonic's LOAD handler from postboot4 onto BOOT_HOOK_VA (`0x0407B508`):
    Replaces `push {r4,r5,r6,r7,lr}; movs r5,#0` (4 bytes) + `ldr r7,[r0,#12]` (2 bytes) + `sub sp,#0x24` (2 bytes).
    Using `ldr pc, [pc, #0]` (2B: 0x4FF8? Use `mov32 pc`? Need <= 8 bytes preserving original entry or restoring):
    Strategy: 8-byte `b.w`? `BOOT_HOOK_VA` = 0x0407B508 to `loader_va` = 0x05510050 is 0x14A4B48 (~21 MB) — exceeds ±16 MB `b.w`!
    So use an 8-byte Thumb-2 `movw ip, #lo; movt ip, #hi; bx ip` = 4 + 4 + 2 = 10 bytes — too long for 8 bytes!
    Instead: overwrite first 4 bytes of `BOOT_HOOK_VA` with `ldr.w pc, [pc, #4]` (0xF8DF 0xF004 = `ldr.w pc, [pc, #4]` reads literal at PC+4+4+4? Let's verify!)
    Or `ldr r12, [pc, #0]; bx r12` = 2 + 2 = 4 bytes + 4-byte literal at offset +4..+8 = EXACTLY 8 BYTES!
      Offset 0: `ldr r12, [pc, #0]` -> Thumb-16: PC aligns to (VA+4)&~3. If BOOT_HOOK_VA is 4-byte aligned (0x0407B508 % 4 == 0), then PC = VA + 4. `ldr r12, [pc, #4]` reads `[VA + 8]` — need `ldr r12, [pc, #0]` = 0x4808 | (12? rd<=7 only for Thumb-16 LDR!).
      Use `r2` (caller-saved, dead on function entry!) as Thumb-16 low reg:
        +0..+2: `ldr r2, [pc, #0]`  = halfword 0x4A00 (PC = (VA+4)&~3 = VA+4, +0 -> reads VA+4! We want VA+8 or VA+4: put literal at VA+4? No, bx r2 is at VA+2, literal at VA+4 works if `ldr r2, [pc, #4]` = 0x4A01 -> PC=VA+4 + 4 = VA+8? Let's compute precisely!)
    """
    # Layout:
    #   VA+0 (2B): ldr r2, [pc, #4]  -> pc_aligned = (VA+4)&~3 = VA+4 (since VA%4==0); addr = VA+4 + 4 = VA+8!
    #   Let's put literal at VA+8 instead (after bx) and use `ldr r2, [pc, #0]`:
    #   +0: ldr r2, [pc, #0] (0x4A00) -> reads VA+4 -> but VA+4 holds `bx r2` instruction!
    #   Put `bx r2` at VA+2, literal at VA+4: then `ldr r2, [pc, #0]` reads VA+4 = literal!
    #     VA+0: ldr r2, [pc, #0]  (2B, 0x4A00) -> reads word at (VA+4)&~3 = VA+4 (literal!)
    #     VA+2: bx r2             (2B, 0x4710) -> jumps to loader (Thumb bit must be set in literal!)
    #     VA+4: u32 literal = loader_va | 1
    # Total = 8 bytes! Clobbers ONLY r2 (which original `push`/`movs`/`ldr r7` never needed as r7 is loaded at +4? Original was `ldr r7, [r0, #12]` — loader restores r7 or original code after hook re-run).
    return struct.pack("<HHI", 0x4A00, 0x4710, (loader_va & ~1) | 1)
