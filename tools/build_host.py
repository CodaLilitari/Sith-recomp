"""Build the Windows native32 host in an external tree using MSVC x86."""
import os
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ("native32/native32.c", "native32/modules32.c", "native32/mcicd32.c",
           "cdda/cdda.c", "recomp32/image_loader.c", "recomp32/recomp_trace.c",
           "gpu3d/gpu3d.c", "gpu3d/d3d6.c")
LIBRARIES = ("user32", "kernel32", "advapi32", "comctl32", "gdi32", "winmm",
             "ole32", "ws2_32", "bcrypt", "d3d11", "dxgi", "dxguid")


def mode_adapter(gen, rt):
    """Add a local mode to the pinned toolkit, leaving its sources intact."""
    source = (rt / "gpu3d/d3d6.c").read_text(encoding="utf-8")
    anchor = "    HRESULT hr = CALL(k, edm_t, dd, f, filt, NULL, edm_one);"
    def splice(old, new):
        nonlocal source
        if source.count(old) != 1:
            raise ValueError("Unexpected DirectDraw implementation in pinned toolkit: " + old)
        source = source.replace(old, new)
    splice(anchor, '#include "modes.inc"\n' + anchor)
    splice("static int present(IDirectDrawSurface4* src) {",
           '#include "indexed.inc"\nstatic int present(IDirectDrawSurface4* src) {')
    splice("if (!image_of(src, &img, NULL)) return 0;",
           """uint32_t palette[256];
    if (!image_of(src, &img, img_for_palette(src) ? palette : NULL)) return 0;
    if (img.bpp == 8 && !img.pal) read_front_palette(&img, palette);""")
    splice('if (g_mode_bpp && g_mode_bpp != 16) lg("a full-screen mode not 16-bit: its back buffer is 16-bit");',
           """if (g_mode_bpp == 8) {
            indexed_format(&b.ddpfPixelFormat);
            b.ddsCaps.dwCaps = DDSCAPS_OFFSCREENPLAIN | DDSCAPS_SYSTEMMEMORY;
        }""")
    splice("c.ddpfPixelFormat.dwBBitMask = 0x001F;",
           "c.ddpfPixelFormat.dwBBitMask = 0x001F;\n        if (g_mode_bpp == 8) indexed_format(&c.ddpfPixelFormat);")
    splice("d->ddpfPixelFormat.dwRGBAlphaBitMask = 0;\n    }\n    return hr;",
           """d->ddpfPixelFormat.dwRGBAlphaBitMask = 0;
        if (g_mode_bpp == 8) {
            d->lPitch = (LONG)g_mode_w;
            indexed_format(&d->ddpfPixelFormat);
        }
    }
    return hr;""")
    out = gen / "d3d6.c"
    out.write_text(source, encoding="utf-8")
    return out


def check_compiler():
    if os.name != "nt" or not shutil.which("cl") or not shutil.which("link"):
        raise RuntimeError("Use a Visual Studio x86 Native Tools command prompt.")
    if os.environ.get("VSCMD_ARG_TGT_ARCH", "x86").lower() != "x86":
        raise RuntimeError("This build requires the x86 compiler.")


def build(work, kit, player, *, relink=False, optimize=True):
    check_compiler()
    gen = work / "gen"
    build_dir = work / "build"
    build_dir.mkdir(exist_ok=relink)
    rt = kit / "runtime"
    units = sorted((gen / "chunks").glob("recomp_[0-9][0-9][0-9][0-9].c"))
    if not units:
        raise ValueError("Expected generated C sources.")
    units.append(gen / "recomp_dispatch.c")
    units.extend(rt / file for file in RUNTIME)
    if player != "InfernalMachine.exe":
        units[-1] = mode_adapter(gen, rt)
    host = sorted((ROOT / "src").glob("*.c"))
    if len({p.stem for p in units + host}) != len(units + host):
        raise ValueError("Clashing object file names.")
    flags = ["/nologo", "/c", "/bigobj", "/MT", "/W1", "/MP2", "/utf-8", "/fp:precise",
             "/O2" if optimize else "/Od", "/DRECOMP_FLAT_MEMORY", "/DRECOMP_LOCAL_REGS",
             "/DRECOMP_RETADDR=0u", "/DRECOMP_TRACE=1", "/D_CRT_SECURE_NO_WARNINGS"]
    flags += [f"/I{p}" for p in (gen, rt, rt / "native32", rt / "recomp32", rt / "gpu3d", ROOT / "src")]
    env = dict(os.environ, TMP=str(work / "tmp"), TEMP=str(work / "tmp"))
    (work / "tmp").mkdir(exist_ok=True)

    def run(command):
        subprocess.run(command, cwd=build_dir, env=env, check=True, timeout=1200)

    # No shell expansion of disc paths or response files from the source tree.
    if not relink:
        for i in range(0, len(units), 16):
            run(["cl.exe", *flags, *units[i:i+16]])
    elif player != "InfernalMachine.exe":
        run(["cl.exe", *flags, gen / "d3d6.c"])
    if not host or Path(player).name != player or not player.endswith(".exe"):
        raise ValueError("Missing native host or invalid output name.")
    run(["cl.exe", *flags, *host])
    run(["link.exe", "/nologo", f"/OUT:{player}", "/MACHINE:X86",
         "/STACK:1048576", "/BASE:0x60000000", "/FIXED:NO", "/DYNAMICBASE:NO",
         "/NXCOMPAT", "/LARGEADDRESSAWARE", "/INCREMENTAL:NO",
         *(s.stem + ".obj" for s in units + host), *(s + ".lib" for s in LIBRARIES)])
