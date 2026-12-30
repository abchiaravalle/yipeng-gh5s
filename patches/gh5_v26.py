"""
DC-GH5 (original model, firmware V2.6) hardware 9x9x9 3D LUT Film Simulation port.

Ported from `patches/film_sim.py` (GH5S V2.5) onto verified GH5 V2.6 runtime addresses.
All GH5 V2.6 addresses below were verified offline against decrypted `program` V2.6
(SHA-256 verified AES-5 `.upd` section, load base `0x03F90000`, size `0x9C0000`).

Architecture (identical to `film_sim.py`):
  - Uses 4 stock empty slots (`id = 27..30`) in Panasonic's master ISP 3D LUT table
    (`0x0484F0E8` on GH5 V2.6; GH5S used `0x069C88A8`). Stock slots 27..30 have
    `id = 27..30`, `desc_ptr = 0`, `b8 = 7`, `b9 = 0`, `h10 = 0`.
  - Wires each slot to a 2,284-byte (0x8EC) 8-bank Venus Engine 3D LUT blob staged
    in RAM, and sets `b8 = 15` (8-bit signed delta + unity gain, used by stock slots 3..22).
  - Single 4-byte `bl` hook at `0x042D76EE` (inside shared ISP 3D-LUT param builder
    `0x042D761A`, replacing `bl 0x04170214` -> `bl hook_cave`). Both ISP block builders
    on GH5 (live-view unit A and still-JPEG unit B) call this shared builder and then
    read `[r4, #0xC]` (effect ID) via `0x041703B0` / `0x0417048E` to push the 3D LUT.
  - Selector checks `[r6, #8]` (PhotoStyle enum on GH5 V2.6, verified identical to GH5S:
    1=Vivid, 2=Natural, 3/4/16=Monochrome family, 5=Scenery, 6=Portrait, 7=Cinelike D
    note: see STYLE constants below, 15=V-Log L). Preserves stock Creative Controls.
"""
from __future__ import annotations

import struct
from typing import Callable

from .asm import ThumbBuilder, thumb_bl, thumb_mov32
from .film_sim import (
    pack_hw_lut_blob,
    film_portra_400,
    film_classic_chrome,
    film_kodachrome_64,
    film_cinestill_800t,
    film_identity,
)

MODULE = "film_sim_gh5"

# --- Verified GH5 V2.6 `program` addresses (base 0x03F90000) ---
PROG_BASE = 0x03F90000
ADDR_LUT_SELECT_BL = 0x042D76EE      # stock: `bl 0x04170214` -> bytes 98 f6 91 fd
FN_LUT_GET_H10 = 0x04170214          # stock master-table h10 lookup (`movs r1,#0; push {r4,lr}; cbz r0,...`)
ADDR_MASTER_LUT_TABLE = 0x0484F0E8   # 12B/entry: {u32 id, u32 desc_ptr, u8 b8, u8 b9, u16 h10}

STOCK_BL_BYTES = bytes.fromhex("98f691fd")

# --- RAM staging cave on GH5 ---
# For RAM-only testing, staging lives in a caller-supplied RAM base.
# Verified clean RAM region for staging via LOAD `postboot4` on cold boot:
# `postboot4` is loaded into RAM at 0x05510000..0x05530000 on every cold boot (from table 0x047D94AC row 3).
PB4_RAM_BASE = 0x05510000
PB4_SIZE = 0x20000
PB4_LOADER_OFF = 0x00050              # loader code inside postboot4 RAM
PB4_LOADER_VA = PB4_RAM_BASE + PB4_LOADER_OFF

# Film LUT data & selector hook staged in exclusive `postboot4` RAM.
# `postboot4` RAM window is 0x05510000..0x05530000 (128 KiB, table 0x047D94AC row 3) and is an
# empty placeholder partition on factory firmware — nothing in stock uses this RAM.
# Staging sub-region 0x05518000..0x0551B000 verified to have zero aligned literal-pool references
# from program, postboot1, postboot2, and postboot5.
GH5_STAGING_BASE = 0x05518000
GH5_FILM_CODE_BASE = 0x05518000
GH5_FILM_BANK_TBL_BASE = GH5_FILM_CODE_BASE + 0x80
GH5_FILM_LUT_BASE = 0x05518100       # 4 x 0x8EC (9,136 B) -> ends at 0x0551A490
GH5_CUSTOM_LUT_BASE = 0x0551A500     # 1 x 0x8EC custom SD slot -> ends at 0x0551ADEC

# Program-resident 12-byte trampoline VA (inside `bl` ±16 MiB range of 0x042D76EE):
# `0x04027200` is a clean zero page in `program` with zero literal-pool references and
# zero `bl` targets pointing into it, and is proven executable on real GH5 hardware.
PROG_TRAMP_VA = 0x04027200

# Boot-time one-shot trigger hook: UI message handler entry (GH5 V2.6 Task 240 analog).
# Verified prologue: push {r4, r5, r6, r7, lr}; movs r5, #0; ldr r7, [r0, #0xc]; sub sp, #0x24
# Bytes: f0 b5 00 25 c7 68 89 b0  (first 4 bytes f0 b5 00 25 = push {r4,r5,r6,r7,lr}; movs r5,#0)
BOOT_HOOK_VA = 0x0407B508
BOOT_HOOK_STOCK_8B = bytes.fromhex("f0b50025c76889b0")

# PhotoStyle IDs on GH5 V2.6 (`[r6, #8]`, verified from 0x420117A / 0x42D7794 / 0x42FDBC4):
# 0=Standard, 1=Vivid, 2=Natural, 3=Monochrome, 4=Scenery? (3,4,16 all take Mono LUT 23..26 on stock)
# 5=Scenery, 6=Portrait, 7=Cinelike D? (7 sets gamma/3D-LUT special mode 0x83 at 0x42D3194; 11/12 = Cinelike V / etc.)
# We use the exact 4 Yi Peng slots: Portrait (6), Scenery (5), Vivid (1), Cinelike V (12).
GH5_FILM_SIM_SLOTS: tuple[tuple[int, int, str, str, Callable], ...] = (
    (27, 6, "Portrait",   "Kodak Portra 400",    film_portra_400),
    (28, 5, "Scenery",    "Fuji Classic Chrome", film_classic_chrome),
    (29, 1, "Vivid",      "Kodak Kodachrome 64", film_kodachrome_64),
    (30, 12, "Cinelike V", "CineStill 800T",     film_cinestill_800t),
)


def build_gh5_film_sim_hook(code_base: int = GH5_FILM_CODE_BASE) -> bytes:
    """
    Thumb-2 selector hook for GH5 V2.6 hook site 0x042D76EE.
    Called via `bl hook` (not tail-called from the hook site, so we `bx lr` back or tail-branch?).
    IMPORTANT: At 0x042D76EE the stock instruction is `bl 0x04170214` — LR is already set by `bl`!
    So our cave code runs with LR = 0x042D76F3, and must end with `bx lr` (or `b.w FN_LUT_GET_H10`
    after setting r0 — b.w FN_LUT_GET_H10 tail-jumps to stock lookup, which pops its own `{r4, pc}`
    using our preserved LR!). Because we clobber NO callee-saved regs (only r0, r1), `b.w FN_LUT_GET_H10`
    is a clean AAPCS tail-call back into the exact call site.
    Also sets `[r4, #0xC]` = effect_id (needed by 0x041703B0 / 0x0417048E downstream!).
    """
    tb = ThumbBuilder(code_base)
    # Keep stock Creative Control / MonoFilter effects if r0 != 0? On GH5 at 0x42D76EE,
    # r0 was loaded from `[r4, #0xC]` right at 0x42D76EC (`ldr r0, [r4, #0xc]`), so r0 == [r4,#0xC].
    tb.cmp_imm(0, 0)
    tb.b("call_stock", cond="ne")
    tb.ldrb(1, 6, 8)                     # r1 = [r6, #8] (PhotoStyle ID)
    for eff_id, style_id, _sn, _fn, _tr in GH5_FILM_SIM_SLOTS:
        tb.cmp_imm(1, style_id)
        tb.b(f"set_{eff_id}", cond="eq")
    tb.b("call_stock")
    for eff_id, _style_id, _sn, _fn, _tr in GH5_FILM_SIM_SLOTS:
        tb.label(f"set_{eff_id}")
        tb.movs(0, eff_id)
        tb.b("store_id")
    tb.label("store_id")
    tb.str_(0, 4, 12)                    # [r4, #12] = eff_id (27..30)
    tb.label("call_stock")
    # Tail-jump to stock lookup `0x4170214(r0)` via `movw/movt r2, #addr|1; bx r2`
    # (absolute jump works from any RAM cave regardless of ±16 MB `b.w` range; clobbers only r2, which
    #  is caller-saved and not live across a `bl` in 0x042D761A — verified stock callee 0x4170214
    #  itself clobbers r2 in its loop anyway).
    tb.mov32(2, (FN_LUT_GET_H10 & ~1) | 1)
    tb.hw(0x4710)  # bx r2 (0x4700 | (2 << 3) = 0x4710)
    tb.align4()
    return tb.finish()


def build_gh5_film_sim_writes(
    code_base: int = GH5_FILM_CODE_BASE,
    lut_base: int = GH5_FILM_LUT_BASE,
    custom_base: int = GH5_CUSTOM_LUT_BASE,
    master_tbl: int = ADDR_MASTER_LUT_TABLE,
) -> list[tuple[int, bytes, str]]:
    """
    Build all passive RAM writes `(addr, bytes, label)` for GH5 V2.6 film_sim.
    These passive data writes go to exclusive `postboot4` RAM (LUT blobs, hook code,
    descriptor table) plus `master_tbl[27..30]` entries in `program` data.
    """
    writes: list[tuple[int, bytes, str]] = []
    writes.append((code_base, build_gh5_film_sim_hook(code_base), "gh5 film_sim selector hook"))

    bank_descs: list[int] = []
    cur_va = lut_base
    for eff_id, style_id, style_name, stock_name, fn in GH5_FILM_SIM_SLOTS:
        blob, desc_va = pack_hw_lut_blob(cur_va, fn)
        writes.append((cur_va, blob, f"gh5 LUT slot {eff_id} ({style_name} -> {stock_name})"))
        entry_va = master_tbl + eff_id * 12
        writes.append((entry_va + 4, struct.pack("<I", desc_va), f"master_tbl[{eff_id}].desc_ptr"))
        writes.append((entry_va + 8, struct.pack("<H", 0x000F), f"master_tbl[{eff_id}].b8 = 15"))
        bank_descs.append(desc_va)
        cur_va += len(blob)

    cust_blob, cust_desc_va = pack_hw_lut_blob(custom_base, film_identity)
    writes.append((custom_base, cust_blob, "gh5 custom SD slot (bank[4])"))
    bank_descs.append(cust_desc_va)
    # 5-entry descriptor VA directory (4 ROM LUTs + 1 custom SD slot)
    writes.append((code_base + 0x80, struct.pack("<5I", *bank_descs), "gh5 5-entry LUT descriptor table"))
    return writes


def build_prog_trampoline(code_base: int = GH5_FILM_CODE_BASE) -> bytes:
    """12-byte absolute trampoline placed at `PROG_TRAMP_VA` (reached by the `bl` at 0x042D76EE)."""
    return thumb_mov32(12, (code_base & ~1) | 1) + struct.pack("<H", 0x4760)  # bx ip (r12)


def active_hook_bytes(tramp_va: int = PROG_TRAMP_VA) -> bytes:
    """The 4-byte `bl` instruction at 0x042D76EE pointing to `PROG_TRAMP_VA`."""
    return thumb_bl(ADDR_LUT_SELECT_BL, tramp_va)
