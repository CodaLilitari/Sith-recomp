/* Optical and graphics checks run in a disposable game tree. Only the
 * translated game's own private window receives messages. We never sample
 * the desktop or use the system keyboard or mouse. */
static DWORD start_ms, first_frame, last_action;
static volatile LONG last_activity;
static int step;
static char capture[MAX_PATH];

static int private_desktop(void) {
    char expected[80], actual[80];
    DWORD size = 0;
    DWORD n = GetEnvironmentVariableA("NATIVE32_HEADLESS", expected, sizeof expected);
    return n > 0 && n < sizeof expected && !strncmp(expected, "native32-headless-", 18)
        && GetUserObjectInformationA(GetThreadDesktop(GetCurrentThreadId()),
                                     UOI_NAME, actual, sizeof actual, &size)
        && !strcmp(actual, expected);
}

static void tap(HWND wnd, int vk, int scancode) {
    LPARAM packed = 1 | (scancode << 16);
    PostMessageA(wnd, WM_KEYDOWN, vk, packed);
    PostMessageA(wnd, WM_KEYUP, vk, packed | 0xc0000000u);
}

#if GAME_JKDF2 || GAME_MOTS
/* Only sample the indexed memory bitmap already supplied by the guest
 * to BitBlt. A sparse hash of the stationary border excludes menu choices,
 * text cursors and the center highlight. It distinguishes the two menus
 * without bundling artwork or guessing how fast a drive loads the movie. */
static DWORD last_blit, screen;
static unsigned blits;
static BOOL WINAPI observe_blt(HDC dst, int x, int y, int width, int height,
                              HDC src, int sx, int sy, DWORD op) {
    BOOL ok = BitBlt(dst, x, y, width, height, src, sx, sy, op);
    if (!ok || width < 300 || height < 180 || GetObjectType(src) != OBJ_MEMDC) return ok;
    DIBSECTION dib;
    if (GetObjectA(GetCurrentObject(src, OBJ_BITMAP), sizeof dib, &dib) != sizeof dib ||
        !dib.dsBm.bmBits || dib.dsBm.bmWidth != 640 || dib.dsBm.bmHeight != 480 ||
        dib.dsBm.bmBitsPixel != 8) return ok;
    const unsigned char *data = (const unsigned char *)dib.dsBm.bmBits;
    uint32_t hash = 2166136261u;
    for (int j = 0; j < 480; j += 15) {
        for (int i = 10; i < 640; i += 13) {
            if (i > 100 && i < 540 && j > 35 && j < 440) continue;
            hash = (hash ^ data[j * dib.dsBm.bmWidthBytes + i]) * 16777619u;
        }
    }
    last_blit = GetTickCount() - start_ms;
    screen = hash;
    ++blits;
    return ok;
}

static void select_menu(HWND wnd, int x, int y) {
    POINT point = {x, y};
    LPARAM xy = MAKELPARAM(x, y);
    ClientToScreen(wnd, &point);
    native32_input_cursor(point.x, point.y);
    PostMessageA(wnd, WM_MOUSEMOVE, 0, xy);
    PostMessageA(wnd, WM_LBUTTONDOWN, MK_LBUTTON, xy);
    PostMessageA(wnd, WM_LBUTTONUP, 0, xy);
}
#endif

static BOOL CALLBACK drive_smoke(HWND wnd, LPARAM age_ms) {
    char cls[64];
    DWORD pid;
    GetWindowThreadProcessId(wnd, &pid);
    if (pid != GetCurrentProcessId() || !IsWindowVisible(wnd) || !GetClassNameA(wnd, cls, sizeof cls))
        return TRUE;
    unsigned age = (unsigned)age_ms;
#if GAME_INDY
    if (strcmp(cls, "wKernelJones3D")) return TRUE;
    if (step || age < 1300 || !g_d3d6_counts.frames || g_d3d6_counts.draws) return FALSE;
    tap(wnd, VK_ESCAPE, 1);
#elif GAME_DROIDWORKS
    if (strcmp(cls, "wKernel")) return TRUE;
    /* Load time varies considerably on a cold disc. Wait for the first
     * picture before skipping the intro. */
    if (step >= 6 || !first_frame || age - first_frame < 1000 || age - last_action < 4500) return FALSE;
    native32_input_key(1, 1);
    tap(wnd, VK_ESCAPE, 1);
#else
    if (strcmp(cls, "wKernel")) return TRUE;
    if (age - last_action < 1200 || g_d3d6_counts.frames) return FALSE;
    static unsigned last_count, attempts;
#if GAME_JKDF2
    const uint32_t main_menu = 0x310bf281, single_player = 0xbe2cf558;
    const uint32_t profile = 0x8838ed01;
    const int menu_y = 185;
#else
    const uint32_t main_menu = 0x26fde5bf, single_player = 0x9bcd9392;
    const uint32_t profile = 0x376200a3;
    const int menu_y = 217;
#endif
    if (step == 0 && blits > 180 && age > 3800) {
        tap(wnd, VK_ESCAPE, 1);
    } else if (step == 1 && screen == main_menu) {
        step = 2;
        select_menu(wnd, 320, menu_y);
    } else if (step == 1 && screen == profile && age - last_blit > 600 && attempts < 4) {
        ++attempts;
        for (const char *s = "Probe"; *s; ++s) PostMessageA(wnd, WM_CHAR, *s, 1);
        tap(wnd, VK_RETURN, 0x1c);
        --step;
    } else if (step == 3 && screen == single_player) {
        select_menu(wnd, 291, 110);
    } else if (step == 4 && age - last_action > 2500) {
        tap(wnd, VK_RETURN, 0x1c);
    } else if (step >= 5 && age - last_action >= 3300 && blits - last_count > 100) {
        tap(wnd, VK_ESCAPE, 1);
    } else return FALSE;
    last_count = blits;
    fprintf(stderr, "Menu %08lx, %u blits. ", screen, blits);
#endif
    last_action = age;
    ++step;
    fprintf(stderr, "Test input %d at %u ms\n", step, age);
    return FALSE;
}

static int save_frame(const uint32_t *pixels, int w, int h) {
    BITMAPFILEHEADER file = {0};
    BITMAPINFOHEADER info = {0};
    info.biSize = sizeof info;
    info.biWidth = w;
    info.biHeight = -h;
    info.biPlanes = 1;
    info.biBitCount = 32;
    info.biSizeImage = w * h * 4;
    file.bfType = 0x4d42;
    file.bfOffBits = sizeof file + sizeof info;
    file.bfSize = file.bfOffBits + info.biSizeImage;
    FILE *f;
    if (fopen_s(&f, capture, "wbx")) return 0;
    int ok = fwrite(&file, sizeof file, 1, f) && fwrite(&info, sizeof info, 1, f)
          && fwrite(pixels, info.biSizeImage, 1, f);
    return fclose(f) == 0 && ok;
}

static void progress(void) {
    static DWORD last_poll;
    static unsigned previous;
    unsigned age = GetTickCount() - start_ms;
    if (age - last_poll < 100) return;
    last_poll = age;
    if (!reached_engine) return;
    unsigned rendered = (unsigned)g_d3d6_counts.frames;
#if GAME_JKDF2 || GAME_MOTS
    rendered += blits;
#endif
    if (rendered != previous) {
        previous = rendered;
        InterlockedExchange(&last_activity, (LONG)GetTickCount());
    }
    if (g_d3d6_counts.frames && !first_frame) first_frame = age;
#if GAME_DROIDWORKS
    if (step && age - last_action >= 150) native32_input_key(1, 0);
#elif GAME_MOTS || GAME_JKDF2
    static unsigned t;
    if (age > t) {
        fprintf(stderr,"Test step %d at %u ms, latest image %08lx, blits %u at %lu ms.\n",
                step,age,screen,blits,last_blit);
        t = age + 5000;
    }
#endif
    EnumThreadWindows(GetCurrentThreadId(), drive_smoke, (LPARAM)age);
#if GAME_INDY
    if (age < 26000 || g_d3d6_counts.draws < 40000) return;
#elif GAME_DROIDWORKS
    if (!g_d3d6_counts.frames) return;
#else
    if (step < 4 || !first_frame || age - first_frame < 3600 || g_d3d6_counts.frames < 30) return;
#endif
    int w, h, different = 0;
    const uint32_t *px = gpu3d_pixels(&w, &h);
    if (!px || w != 640 || h != 480) return;
#if GAME_DROIDWORKS
    /* The title crawl already exceeds the generic nonblank threshold.
     * Match only the center of the workshop tutorial question. The game
     * cursor and the animated workshop background are outside this area. */
    uint32_t dialog = 2166136261u;
    for (int y = 143; y < 342; y += 9) {
        for (int x = 188; x < 452; x += 7)
            dialog = (dialog ^ (px[y * w + x] & 0x00ffffffu)) * 16777619u;
    }
    if (dialog != 0x6b6a0629u) return;
    fprintf(stderr, "Workshop question %08lx at %u ms\n", (unsigned long)dialog, age);
#endif
    for (int i = 0; i < w*h; i += 31)
        if ((px[i] & 0xffffffu) != (px[0] & 0xffffffu)) ++different;
    if (different < 500) return;
    if (!save_frame(px, w, h)) finish(22);
    fprintf(stderr, "Smoke rendered %dx%d, %d differing samples in %u ms\n", w, h, different, age);
    finish(0);
}

static DWORD WINAPI watchdog(void *unused) {
    (void)unused;
    /* A cold CD folder on a slow disk can take several minutes to reach
     * the mission. Bound both a stalled run and a still-changing one. */
    DWORD began = GetTickCount();
    for (;;) {
        Sleep(1000);
        DWORD last = (DWORD)InterlockedCompareExchange(&last_activity, 0, 0);
        DWORD now = GetTickCount();
        if (now - (last ? last : began) >= 100000 || now - began >= 360000) break;
    }
    fputs("Smoke test timed out before the required frame.\n", stderr);
    fflush(stderr);
    TerminateProcess(GetCurrentProcess(), 21);
    return 0;
}

static int WINAPI message_w(HWND w, LPCWSTR msg, LPCWSTR title, UINT flags) {
    (void)w; (void)title; (void)flags;
    fprintf(stderr, "Game message: %.512ls\n", msg ? msg : L"(empty)");
    finish(20);
    return IDCANCEL;
}

static void message_a(void) {
    const char *msg = (const char *)(uintptr_t)MEM32(g_esp + 8);
    fprintf(stderr, "Game message: %.512s\n", msg ? msg : "(empty)");
    finish(20);
}
