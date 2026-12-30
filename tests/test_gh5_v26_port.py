"""Offline Unicorn tests for GH5 V2.6 film_sim port (`patches/gh5_v26.py`, `patches/gh5_installer.py`)."""
from __future__ import annotations

import struct
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

uc_mod = pytest.importorskip("unicorn")
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE  # noqa: E402
from unicorn.arm_const import (  # noqa: E402
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R4,
    UC_ARM_REG_R6,
    UC_ARM_REG_SP,
)

from patches.gh5_installer import (  # noqa: E402
    STUB_CAVE_VA,
    USB_HOOK_STOCK_HWORD,
    USB_HOOK_VA,
    build_cache_install_stub,
    hook_branch_bytes,
)
from patches.gh5_v26 import (  # noqa: E402
    ADDR_LUT_SELECT_BL,
    FN_LUT_GET_H10,
    PROG_TRAMP_VA,
    active_hook_bytes,
    build_gh5_film_sim_writes,
    build_prog_trampoline,
)


def test_ram_only_film_sim_selector_unicorn():
    """Verify selector hook behavior on all PhotoStyle IDs and LUT descriptors."""
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(0x03F90000, 0xA00000)
    uc.mem_map(0x05518000, 0x10000)
    uc.mem_map(0x05000000, 0x10000)

    for addr, data, _label in build_gh5_film_sim_writes():
        uc.mem_write(addr, data)
    uc.mem_write(PROG_TRAMP_VA, build_prog_trampoline())
    uc.mem_write(ADDR_LUT_SELECT_BL, active_hook_bytes())

    seen_r0 = []

    def on_lookup(u, addr, size, user):
        seen_r0.append(u.reg_read(UC_ARM_REG_R0))
        u.reg_write(UC_ARM_REG_R0, 0x55AA)
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR) | 1)

    uc.hook_add(UC_HOOK_CODE, on_lookup, begin=FN_LUT_GET_H10, end=FN_LUT_GET_H10)

    expected_map = {1: 29, 5: 28, 6: 27, 12: 30}
    for style in (0, 1, 2, 5, 6, 7, 11, 12, 15):
        uc.mem_write(0x05008000, b"\x00" * 256)
        uc.mem_write(0x05008008, bytes([style]))
        uc.mem_write(0x05009000, b"\x00" * 256)
        uc.reg_write(UC_ARM_REG_SP, 0x05008000 + 0x4000)
        uc.reg_write(UC_ARM_REG_R4, 0x05009000)
        uc.reg_write(UC_ARM_REG_R6, 0x05008000)
        uc.reg_write(UC_ARM_REG_R0, 0)
        uc.reg_write(UC_ARM_REG_LR, 0x042D76F2 | 1)
        uc.emu_start(ADDR_LUT_SELECT_BL | 1, 0x042D76F2, timeout=1_000_000)
        eff = struct.unpack("<I", uc.mem_read(0x05009000 + 12, 4))[0]
        assert eff == expected_map.get(style, 0), f"PhotoStyle {style}: got eff {eff}"


def test_usb_cache_flush_stub_unicorn():
    """Verify pure-code USB hook stub restores itself and preserves r0 without FS calls."""
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(0x05530000, 0xC0000)
    uc.mem_write(0x05588330, bytes.fromhex("01210170"))  # movs r1,#1; strb r1,[r0]
    uc.mem_write(0x05588334, bytes.fromhex("4370"))       # strb r3, [r0, #1]
    uc.mem_write(USB_HOOK_VA, b"\xff\x21")               # stock hook halfword at 0x5588336
    uc.mem_write(0x05588338, bytes.fromhex("4ff20342"))   # movw r2, #0x403 at 0x5588338 (4B)
    uc.mem_write(0x0558833C, bytes.fromhex("81700521c1707047"))  # strb..; bx lr -> ends at 0x5588344

    uc.mem_write(STUB_CAVE_VA, build_cache_install_stub([(0x05590000, 64)]))
    uc.mem_write(USB_HOOK_VA, hook_branch_bytes())

    buf = 0x05591000
    uc.reg_write(UC_ARM_REG_R0, buf)
    uc.reg_write(UC_ARM_REG_SP, 0x055F0000)
    uc.reg_write(UC_ARM_REG_LR, 0x05588344 | 1)
    uc.emu_start(0x05588330 | 1, 0x05588344, timeout=2_000_000)

    assert uc.reg_read(UC_ARM_REG_R0) == buf
    assert struct.unpack("<H", uc.mem_read(USB_HOOK_VA, 2))[0] == USB_HOOK_STOCK_HWORD
    assert bytes(uc.mem_read(buf, 4)) == bytes([1, 0, 0xFF, 5])
