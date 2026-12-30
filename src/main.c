/* SPDX-License-Identifier: MIT
 * Win32 host for the selected disc profile. Start in the staged game directory.
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <bcrypt.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "native32.h"
#include "recomp_trace.h"
#include "gpu3d/d3d6.h"
#include "gpu3d/gpu3d.h"
#include "game_profile.h"

#if !defined(_M_IX86)
#error Build with MSVC for x86.
#endif

#define REGISTRY (smoke ? "smoke-private.ini" : "settings.ini")
static int smoke, startup_only, reached_entry, reached_main, reached_engine;
static native32_module_t image = {MODULE_NAME, GUEST_BASE, 0};

static void finish(UINT code) {
    fprintf(stderr, "Exit %u. Entry=%d WinMain=%d startup=%d frames=%ld draws=%ld\n",
            code, reached_entry, reached_main, reached_engine, g_d3d6_counts.frames, g_d3d6_counts.draws);
    recomp_trace_flush();
    fflush(NULL);
    ExitProcess(code);
}

/* Keep the checked image open, without write/delete sharing, until mapped. */
static HANDLE check_image(const char *path, const char *expected) {
    BCRYPT_ALG_HANDLE alg = NULL;
    BCRYPT_HASH_HANDLE hash = NULL;
    HANDLE file = CreateFileA(path, GENERIC_READ, FILE_SHARE_READ, NULL,
                               OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    unsigned char block[32768], digest[32];
    DWORD got;
    char hex[65];
    int ok = 0;
    if (file == INVALID_HANDLE_VALUE) return NULL;
    if (BCryptOpenAlgorithmProvider(&alg, BCRYPT_SHA256_ALGORITHM, NULL, 0) ||
        BCryptCreateHash(alg, &hash, NULL, 0, NULL, 0, 0)) goto done;
    for (;;) {
        if (!ReadFile(file, block, sizeof block, &got, NULL)) goto done;
        if (!got) break;
        if (BCryptHashData(hash, block, got, 0)) goto done;
    }
    if (BCryptFinishHash(hash, digest, sizeof digest, 0)) goto done;
    for (int i = 0; i < 32; ++i) sprintf_s(hex + 2*i, 65 - 2*i, "%02x", digest[i]);
    ok = !strcmp(hex, expected);
done:
    if (hash) BCryptDestroyHash(hash);
    if (alg) BCryptCloseAlgorithmProvider(alg, 0);
    if (!ok) { CloseHandle(file); return NULL; }
    return file;
}

static int check_dispatch(void) {
    uint32_t prev = 0;
    if (recomp_dispatch_count != N_DISPATCH) return 0;
    for (uint32_t i = 0; i < recomp_dispatch_count; ++i) {
        const recomp_dispatch_entry_t *e = &recomp_dispatch_table[i];
        if (e->address <= prev || !e->func || recomp_lookup(e->address) != e->func) return 0;
        prev = e->address;
    }
    return recomp_lookup(GUEST_ENTRY) && recomp_lookup(WIN_MAIN) && recomp_lookup(ENGINE_INIT);
}

recomp_func_t recomp_lookup_manual(uint32_t va) {
    (void)va;
    return NULL;
}

#include "smoke.inc"

static void on_entry(uint32_t va) {
    static unsigned calls;
    if (va == GUEST_ENTRY && !reached_entry) {
        reached_entry = 1;
        fprintf(stderr, "Translated PE entry %08x\n", va);
    }
    if (va == WIN_MAIN && !reached_main) {
        reached_main = 1;
        fprintf(stderr, "Translated WinMain %08x\n", va);
        if (startup_only) finish(reached_entry ? 0 : 10);
    }
    if (va == ENGINE_INIT && !reached_engine) {
        reached_engine = 1;
        fprintf(stderr, "Engine startup %08x\n", va);
    }
    if (smoke && (++calls & 2047) == 0) progress();
    if (!smoke && reached_engine) recomp_trace_extra = NULL;
}

static void create_draw(void) {
    DWORD *out = (DWORD *)(uintptr_t)MEM32(g_esp + 8);
    native32_shim("DirectDrawCreate")();
    if (!g_eax && out && *out) {
        d3d6_attach((void *)(uintptr_t)*out);
        fprintf(stderr, "DirectDraw ready (windowed Direct3D 11)\n");
    }
}

#if GAME_JKDF2
static int prepare_smack(void) {
    const char *name = "SMACKW32.DLL";
    HANDLE f = check_image(name,"a838b34f6e4a97f043bad25a26aee017197bbf82382ede6c9ed9d0f3f10abeae");
    if (!f) { fprintf(stderr,"Missing or unexpected game video library\n"); return 0; }
    char path[MAX_PATH];
    DWORD n=GetFullPathNameA(name,MAX_PATH,path,NULL);
    HMODULE mod=n && n<MAX_PATH ? LoadLibraryExA(path,NULL,LOAD_LIBRARY_SEARCH_SYSTEM32) : NULL;
    if (!mod) fprintf(stderr,"Unable to open checked Smacker library: %lu\n",GetLastError());
    CloseHandle(f);
    return mod!=NULL;
}
#endif

#if GAME_MOTS
#include "cdrom.inc"
#endif
static int open_registry(void) {
    char root[MAX_PATH], game[MAX_PATH*2];
    DWORD n = GetCurrentDirectoryA(MAX_PATH, root);
    if (!n || n > 112) return 0;
    int out=0;
    for (DWORD i=0;i<n;i++) {
        if (root[i]=='\\') game[out++]='\\';
        game[out++]=root[i];
    }
    game[out]=0;
    if (smoke || GetFileAttributesA(REGISTRY) == INVALID_FILE_ATTRIBUTES) {
        FILE *f;
        if (fopen_s(&f, REGISTRY, smoke ? "w" : "wx")) return 0;
        fputs("REGEDIT4\n\n",f);
#if GAME_INDY
        fprintf(f,"[HKEY_LOCAL_MACHINE\\Software\\LucasArts Entertainment Company LLC\\Indiana Jones and the Infernal Machine\\v1.0]\n"
                  "\"Install Path\"=\"..\"\n"
                  "\"User Path\"=\"..\"\n"
                  "\"Source Dir\"=\"..\"\n"
                  "\"Start Mode\"=dword:00000000\n");
#elif GAME_DROIDWORKS
        fprintf(f,"[HKEY_LOCAL_MACHINE\\Software\\Lucas Learning Ltd\\Star Wars DroidWorks\\1.0]\n"
                  "\"InstallPath\"=\"%s\\\\\"\n"
                  "\"SourcePath\"=\"%s\\\\\"\n",game,game);
#else
#if GAME_JKDF2
#define GAME_KEY "Software\\LucasArts Entertainment Company\\JediKnight\\v1.0"
#else
#define GAME_KEY "Software\\LucasArts Entertainment Company LLC\\Mysteries of the Sith\\v1.0"
#endif
        fprintf(f,"[HKEY_LOCAL_MACHINE\\" GAME_KEY "]\n"
                  "\"InstallType\"=dword:00000009\n"
                  "\"CD Path\"=\"%s\\\\Disc1\"\n"
                  "[HKEY_CURRENT_USER\\" GAME_KEY "]\n"
                  "\"InstallType\"=dword:00000009\n"
                  "\"CD Path\"=\"%s\\\\Disc1\"\n",game,game);
#endif
        if (fclose(f)) return 0;
    }
    return native32_registry(REGISTRY) != 0;
}

int main(int argc, char **argv) {
    if (argc != 2 || (strcmp(argv[1], "--startup") && strcmp(argv[1], "--verify")
            && strcmp(argv[1], "--smoke") && strcmp(argv[1], "--play"))) {
        fprintf(stderr, "From the staged game directory: %s --verify | --startup | --smoke | --play\n", argv[0]);
        return 2;
    }
    SetErrorMode(SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX);
    startup_only = !strcmp(argv[1], "--startup");
    smoke = !strcmp(argv[1], "--smoke");
    int verify = !strcmp(argv[1], "--verify");
    if (smoke) {
        int status = native32_headless();
        if (status >= 0) return status;
        if (!private_desktop()) return 11;
        // The smoke driver has its own blank game tree and process name.
        DWORD n = GetFullPathNameA("..\\frame.bmp", MAX_PATH, capture, NULL);
        if (!n || n >= MAX_PATH || GetFileAttributesA("..\\smoke.allow") == INVALID_FILE_ATTRIBUTES ||
            GetFileAttributesA("player") != INVALID_FILE_ATTRIBUTES) {
            fputs("Run the smoke driver through setup_port.py --smoke in a fresh workspace.\n", stderr);
            return 17;
        }
    }
    if (!SetDefaultDllDirectories(LOAD_LIBRARY_SEARCH_SYSTEM32)) return 3;
    HANDLE file = check_image(ENGINE, IMAGE_SHA);
    if (!file) { fputs("Missing or incorrect " ENGINE "\n", stderr); return 4; }
    if (!native32_hold_image(ENGINE, GUEST_BASE)) return 5;
    native32_init();
    if (!check_dispatch()) return 6;
    char path[MAX_PATH];
    DWORD len = GetFullPathNameA(MODULE_DIR, MAX_PATH, path, NULL);
    if (!len || len >= MAX_PATH || !native32_modules_map(path, path, &image, 1)) return 7;
    CloseHandle(file);
#if GAME_JKDF2
    if (!prepare_smack()) return 16;
#endif
#if GAME_JKDF2 || GAME_MOTS
    native32_set_command_line(MODULE_NAME " -windowGUI");
#else
    native32_set_command_line(MODULE_NAME);
#endif
    if (!verify && !startup_only && !open_registry()) {
        fputs("Cannot open a private configuration\n", stderr);
        return 8;
    }
    if (!SetCurrentDirectoryA(path)) return 9;
#if GAME_JKDF2 || GAME_MOTS || GAME_DROIDWORKS
    native32_palette_device();
#endif
    g_d3d6.windowed = g_d3d6.force16 = g_d3d6.gpu = 1;
    g_d3d6.mode_w = 640;
    g_d3d6.mode_h = 480;
    g_d3d6.vidmem_max = 67108864;
    if (smoke) {
        start_ms = GetTickCount();
        g_d3d6.offscreen_w = 640;
        g_d3d6.offscreen_h = 480;
        native32_input_synthetic(1);
        if (!native32_session_mute(1)) {
            fputs("Unable to mute private test session\n", stderr);
            return 13;
        }
        HANDLE h = CreateThread(NULL, 0, watchdog, NULL, 0, NULL);
        if (!h) return 12;
        CloseHandle(h);
    }
    native32_shim_t shims[] = {
        {"DirectDrawCreate", create_draw}, {"MessageBoxA", message_a}
    };
    if (smoke) {
        native32_redirect("MessageBoxW", message_w);
#if GAME_JKDF2 || GAME_MOTS
        native32_redirect("BitBlt", observe_blt);
#endif
    }
#if GAME_MOTS
    present_discs();
#endif
    if (native32_modules_bind(shims, smoke ? 2 : 1)) return 14;
    fprintf(stderr, "Verified SHA-256, %u dispatch entries and game imports\n", N_DISPATCH);
    if (verify) return 0;
    recomp_trace_extra = on_entry;
    native32_call_guest(GUEST_ENTRY, 0, NULL);
    finish(startup_only || smoke ? 15 : 0);
    return 0;
}
