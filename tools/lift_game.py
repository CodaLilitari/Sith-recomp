"""Validate known catalog boundaries and translate a verified x86 Sith engine."""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import subprocess
import sys

BASE = 0x400000
FALSE_ENTRY = 0x4FA112
PIN = "e8c850b56270404d2c3132a802f335f8d2ff1125"
ARCHIVE_SHA = "ee59dd0210d803ef18eb8929dbcd070ee28f7f64afeafe826fcbf63f4b62c6e7"


def dump(path, data):
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def indy_switch(pe):
    """Prove the one false start before excluding it from drive32 input."""
    from capstone import Cs, CS_ARCH_X86, CS_MODE_32
    from capstone.x86 import X86_OP_MEM, X86_REG_ECX, X86_REG_EAX
    md = Cs(CS_ARCH_X86, CS_MODE_32)
    md.detail = True

    def at(va):
        return next(md.disasm(pe.get_data(va - BASE, 15), va, 1))

    # The branch scanner saw E9 in the middle of SUB ECX,4096. Its target
    # falls inside a compiler switch index, not a function. The switch
    # checks EAX <= 46, reads one byte per index and dispatches 5 arms.
    real, guess = at(0x4F910C), at(0x4F910D)
    cmp_, ja, mov, jump = map(at, [0x4F99D0, 0x4F99D3, 0x4F99DB, 0x4F99E1])
    lo = 0x4FA0FC
    data = pe.get_data(lo - BASE, 47)
    checks = (
        real.mnemonic == "sub" and real.size == 6
        and real.operands[0].reg == X86_REG_ECX and real.operands[1].imm == 4096,
        guess.mnemonic == "jmp" and guess.operands[0].imm == FALSE_ENTRY,
        cmp_.mnemonic == "cmp" and cmp_.operands[0].reg == X86_REG_EAX
        and cmp_.operands[1].imm == len(data) - 1,
        ja.mnemonic == "ja" and ja.operands[0].imm == 0x4FA05A,
        mov.mnemonic == "mov" and mov.operands[1].type == X86_OP_MEM
        and mov.operands[1].size == 1 and mov.operands[1].mem.base == X86_REG_EAX
        and mov.operands[1].mem.disp == lo,
        jump.mnemonic == "jmp" and jump.operands[0].type == X86_OP_MEM
        and jump.operands[0].mem.disp == lo - 20
        and jump.operands[0].mem.index == X86_REG_ECX and jump.operands[0].mem.scale == 4,
        lo <= FALSE_ENTRY < lo + len(data) and set(data) == set(range(5)),
    )
    if not all(checks):
        raise ValueError("Unexpected switch layout. Refusing to filter this catalog.")
    return {FALSE_ENTRY}


def mots_alignment(pe):
    """Reread the whole raster loop, without mistaking MSVC padding for pointers."""
    from capstone import Cs, CS_ARCH_X86, CS_MODE_32
    from capstone.x86 import X86_REG_ECX, X86_REG_EAX
    md = Cs(CS_ARCH_X86, CS_MODE_32)
    md.detail = True
    first, end = 0x498790, 0x498E65
    code = pe.get_data(first - BASE, end - first)
    ins = {i.address: i for i in md.disasm(code, first)}
    # Each apparent pointer ends with LEA ECX,[ECX] used as alignment filler.
    # Retain the first FLDCW instruction (D00) inside its real body, and the
    # valid branch targets DB0 and DD8. None of these five is a separate call.
    bad = {0x498D00, 0x498D03, 0x498D05, 0x498D91, 0x498DC3}
    sub = ins[0x498DC2]
    checks = (
        ins[end-1].mnemonic == "ret",
        ins[0x498D00].mnemonic == "fldcw" and ins[0x498D00].size == 6,
        ins[0x498D8C].mnemonic == "fldcw" and ins[0x498D8C].size == 6,
        sub.mnemonic == "sub" and sub.size == 2
        and sub.operands[0].reg == X86_REG_ECX and sub.operands[1].reg == X86_REG_EAX,
        bad.intersection(ins) == {0x498D00},
        ins[0x498E56].operands[0].imm == 0x498DD8,
        ins[0x498DD8].mnemonic == "mov" and ins[0x498DD8].size == 3,
        0x498DDA not in ins,
    )
    if not all(checks):
        raise ValueError("Unrecognized MotS raster loop.")
    return bad


def droidworks_table(pe):
    """Verify a DirectInput object table crossed by an apparent x86 branch."""
    import struct
    from capstone import Cs, CS_ARCH_X86, CS_MODE_32
    from capstone.x86 import X86_REG_ECX
    md = Cs(CS_ARCH_X86, CS_MODE_32)
    md.detail = True
    start = 0x5185AC
    raw = pe.get_data(start - BASE, 16)
    sub = next(md.disasm(raw, start))
    guess = next(md.disasm(raw[1:], start + 1))
    false = 0x5195B2
    # The compiler's stack probe contains the apparent jump opcode as a
    # ModR/M byte. Its destination is two bytes into object 126 (of 256).
    table = pe.get_data(0x518DD0 - BASE, 16 * 256)
    if not (sub.mnemonic == "sub" and sub.size == 6 and sub.operands[0].reg == X86_REG_ECX
            and sub.operands[1].imm == 4096 and guess.mnemonic == "jmp"
            and guess.operands[0].imm == false and len(table) == 4096
            and all(row == (0x5214B0, i, 0x8000000C + (i << 8), 0)
                    for i, row in enumerate(struct.iter_unpack("<4I", table)))):
        raise ValueError("Unrecognized DroidWorks input table.")
    return {false}


def clean_catalog(pe, raw, game):
    if game == "indy":
        excluded = indy_switch(pe)
    elif game == "mots":
        excluded = mots_alignment(pe)
    elif game == "droidworks":
        excluded = droidworks_table(pe)
    elif game == "jkdf2":
        excluded = set()
    else:
        raise ValueError("Unknown game")
    funcs = raw["functions"]
    accepted = [f for f in funcs if f["address"] not in excluded]
    if ({f["address"] for f in funcs} & excluded != excluded
            or len(accepted) + len(excluded) != len(funcs)
            or any(excluded.intersection(f["calls_to"]) for f in funcs)):
        raise ValueError("The catalog does not match the exclusions for this disc.")
    return accepted, excluded


@contextmanager
def bounded_switches(game, pe):
    """Keep the generic walker's negative-index heuristic out of unsigned byte switches."""
    if game != "mots":
        yield
        return
    import generate
    from capstone import Cs, CS_ARCH_X86, CS_MODE_32
    from capstone.x86 import X86_REG_CL, X86_REG_DL, X86_REG_ECX, X86_REG_EDX, X86_OP_MEM
    md = Cs(CS_ARCH_X86, CS_MODE_32)
    md.detail = True
    original = generate._jump_table

    def read_arms(ins, code, code_start, lo, hi, *args, **kwargs):
        arms = original(ins, code, code_start, lo, hi, *args, **kwargs)
        if not {0x498D05, 0x498DC3}.intersection(arms):
            return arms
        # The table begins after LEA ECX,[ECX] padding. The word at index
        # -1 resembles a code pointer into the middle of a raster instruction.
        # Prove this jump can only use the seven forward entries.
        mem = ins.operands[0].mem
        table = mem.disp
        before = list(md.disasm(pe.get_data(ins.address - BASE - 8, 8), ins.address - 8))
        if len(before) != 2:
            return arms
        clear, load = before
        index = mem.index
        low = {X86_REG_ECX: X86_REG_CL, X86_REG_EDX: X86_REG_DL}.get(index)
        if not (low and mem.scale == 4 and not mem.base and clear.mnemonic == "xor"
                and clear.operands[0].reg == clear.operands[1].reg == index
                and load.mnemonic == "mov" and load.operands[0].reg == low
                and load.operands[1].type == X86_OP_MEM and load.operands[1].size == 1
                and load.operands[1].mem.disp == table + 7*4):
            return arms
        import struct
        previous, *targets = struct.unpack("<8I", pe.get_data(table - BASE - 4, 32))
        if (previous in (0x498D05, 0x498DC3) and arms == targets + [previous]
                and max(pe.get_data(table - BASE + 28, 249)) < 7):
            return targets
        return arms

    # drive32 is imported in a single-game process. No toolkit files change.
    generate._jump_table = read_arms
    try:
        yield
    finally:
        generate._jump_table = original


def digest(profile):
    return next(item["sha256"] for item in profile["volumes"][0]["files"]
                if item.get("target", item["path"]) == profile["engine"])


def roots(profile):
    return tuple(int(profile[k], 16) for k in ("entry", "winmain", "startup"))


def callback_roots(pe, game):
    """Keep callbacks whose addresses are passed as arguments rather than called."""
    if game not in ("jkdf2", "mots"):
        return ()
    from capstone import Cs, CS_ARCH_X86, CS_MODE_32
    from capstone.x86 import X86_OP_IMM
    md = Cs(CS_ARCH_X86, CS_MODE_32)
    md.detail = True
    # JK: the fourth parameter of the five game-save callbacks (first
    # auto-save). Both JK titles also pass a five-argument enumerator.
    sites = {
        "jkdf2": ((0x40C108, 0x40C3A0, 0), (0x4305BF, 0x4308C0, 20)),
        "mots": ((0x43416F, 0x434470, 20),),
    }
    entries = []
    for site, callback, cleanup in sites[game]:
        push = next(md.disasm(pe.get_data(site - BASE, 5), site))
        ret = next(i for i in md.disasm(pe.get_data(callback - BASE, 64), callback)
                   if i.mnemonic == "ret")
        if (push.mnemonic != "push" or push.operands[0].type != X86_OP_IMM
                or push.operands[0].imm != callback
                or (ret.operands[0].imm if ret.operands else 0) != cleanup):
            raise ValueError("Unexpected callback registration.")
        entries.append(callback)
    return tuple(entries)


def write_dispatch(gen, entries, profile):
    decl = ["#pragma once", "#include <stdint.h>"]
    table = ['#include "recomp_types.h"', '#include "recomp_funcs.h"',
             "const recomp_dispatch_entry_t recomp_dispatch_table[] = {"]
    for va in entries:
        decl.append(f"void sub_{va:08X}(void);")
        table.append(f"    {{0x{va:08X}u, sub_{va:08X}}},")
    table.extend(["};", f"const uint32_t recomp_dispatch_count = {len(entries)}u;"])
    entry, main, start = roots(profile)
    exe = Path(profile["engine"])
    header = ["#pragma once", f'#define IMAGE_SHA "{digest(profile)}"',
              f"#define GAME_{profile['id'].upper()} 1",
              f'#define ENGINE "{exe.as_posix()}"', f'#define MODULE_NAME "{exe.name}"',
              f'#define MODULE_DIR "{exe.parent.as_posix()}"',
              f"#define GUEST_BASE 0x{BASE:08X}u", f"#define GUEST_ENTRY 0x{entry:08X}u",
              f"#define WIN_MAIN 0x{main:08X}u", f"#define ENGINE_INIT 0x{start:08X}u",
              f"#define N_DISPATCH {len(entries)}u"]
    for name, lines in [("recomp_funcs.h", decl), ("recomp_dispatch.c", table),
                        ("game_profile.h", header)]:
        (gen / name).write_text("\n".join(lines) + "\n", encoding="ascii")


def translate(work, kit, exe, profile):
    import pefile
    if hashlib.sha256(exe.read_bytes()).hexdigest() != digest(profile):
        raise ValueError(f"Unsupported {exe.name}. Expected {profile['edition']}.")
    pe = pefile.PE(str(exe))
    opt = pe.OPTIONAL_HEADER
    if (pe.FILE_HEADER.Machine, opt.ImageBase, opt.AddressOfEntryPoint) != (0x14C, BASE, roots(profile)[0] - BASE):
        raise ValueError("Unexpected x86 image or startup address")
    catalog = work / "catalog.json"
    subprocess.run([sys.executable, "-B", kit / "tools/disasm/disasm32.py", exe, "-o", catalog],
                   check=True, cwd=work, timeout=600)
    raw = json.loads(catalog.read_text(encoding="utf-8"))
    lift_from_catalog(work, kit, exe, pe, raw, profile)


def lift_from_catalog(work, kit, exe, pe, raw, profile):
    import capstone
    import pefile
    # Only import code from the verified toolkit, never the game directory.
    sys.path[:0] = [str(kit / "tools" / rel) for rel in ("lift", "pe", "disasm")]
    from drive32 import lift_image
    filtered = work / "dispatch-input.json"
    funcs, excluded = clean_catalog(pe, raw, profile["id"])
    dump(filtered, {"functions": funcs})
    gen = work / "gen"
    gen.mkdir()
    callbacks = callback_roots(pe, profile["id"])
    seeds = roots(profile) + callbacks
    with bounded_switches(profile["id"], pe):
        stats, entries = lift_image(str(exe), str(filtered), str(gen / "chunks"),
                                    seeds=seeds, split=180)
    result = dict(game=profile["id"], sha256=digest(profile), toolkit=PIN,
                  capstone=capstone.__version__, pefile=pefile.__version__,
                  original_catalog=raw["stats"], excluded=[f"0x{va:08X}" for va in sorted(excluded)],
                  callbacks=[f"0x{va:08X}" for va in callbacks],
                  imports=raw["iat_count"], dispatch=len(entries), translation=stats)
    dump(work / "lift.json", result)
    if (stats["errors"] or stats["no_terminator"] or any(stats["unimplemented"].values())
            or entries != sorted(set(entries)) or excluded.intersection(entries)
            or not set(seeds).issubset(entries)
            or not {f["address"] for f in funcs}.issubset(entries)):
        raise ValueError("Incomplete translation. See lift.json and catalog.json.")
    write_dispatch(gen, entries, profile)
