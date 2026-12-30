/* Read-only Win32 CD directories, scoped to one translated process. No
 * redirection of other applications, registry flags or engine checks. */
/* The expansion scans CD drives in order. Put the original game's second
 * disc first. Once the expansion disc has been opened, leave it inserted so
 * another media scan starts with that disc. The game reads and checks both
 * originals itself. These letters exist only in the guest view. */
static int expansion_inserted;

static int disc_slot(const char *path) {
    if (!path || !path[0] || path[1] != ':' || (path[2] != '\\' && path[2] != '/')) return 0;
    if (path[0] == 'Y' || path[0] == 'y') return 2;
    if (path[0] == 'Z' || path[0] == 'z') return 1;
    return 0;
}

static UINT WINAPI cd_drive(LPCSTR root) {
    int disc = disc_slot(root);
    if (disc == 2 && expansion_inserted) return DRIVE_NO_ROOT_DIR;
    if (disc) {
        const char *p = disc == 1 ? "Disc1\\GameData" : "Disc2\\GameData";
        DWORD attr = GetFileAttributesA(p);
        if (attr != INVALID_FILE_ATTRIBUTES && (attr & FILE_ATTRIBUTE_DIRECTORY))
            return DRIVE_CDROM;
        return DRIVE_NO_ROOT_DIR;
    }
    return DRIVE_NO_ROOT_DIR;
}

static HANDLE WINAPI cd_open(LPCSTR name, DWORD access, DWORD share, LPSECURITY_ATTRIBUTES sa,
                             DWORD disposition, DWORD flags, HANDLE tmpl) {
    char local[MAX_PATH];
    int disc = disc_slot(name);
    if (disc) {
        LPCSTR file = name + 3;
        if (strstr(file, "..") || strchr(file, ':') || disposition != OPEN_EXISTING ||
            (access & (GENERIC_WRITE | GENERIC_ALL | DELETE | FILE_WRITE_DATA | FILE_APPEND_DATA)) ||
            (flags & FILE_FLAG_DELETE_ON_CLOSE) ||
            _snprintf_s(local, sizeof local, _TRUNCATE, "Disc%d\\%s", disc, file) < 0) {
            SetLastError(ERROR_ACCESS_DENIED);
            return INVALID_HANDLE_VALUE;
        }
        name = local;
    }
    HANDLE result = CreateFileA(name, access, share, sa, disposition, flags, tmpl);
    DWORD error = GetLastError();
    if (disc == 1 && result != INVALID_HANDLE_VALUE) expansion_inserted = 1;
    if (disc && result != INVALID_HANDLE_VALUE)
        fprintf(stderr, "Guest opened disc %d\n", disc);
    SetLastError(error);
    return result;
}

static void present_discs(void) {
    native32_redirect("GetDriveTypeA", cd_drive);
    native32_redirect("CreateFileA", cd_open);
}
