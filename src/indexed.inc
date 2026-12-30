/* Included by the out-of-tree d3d6 adapter, after its image_of helper. */
static void indexed_format(DDPIXELFORMAT *format) {
    memset(format, 0, sizeof(*format));
    format->dwSize = sizeof(*format);
    format->dwFlags = DDPF_RGB | DDPF_PALETTEINDEXED8;
    format->dwRGBBitCount = 8;
}

static int img_for_palette(IDirectDrawSurface4 *src) {
    return g_mode_bpp == 8 && (src == g_primary || src == g_back);
}

/* Some DirectDraw games set the palette only on the primary. The host's
 * offscreen pair has no driver-managed palette propagation on Flip. */
static void read_front_palette(gpu3d_image *img, uint32_t *colors) {
    IDirectDrawPalette *p = NULL;
    if (!g_primary || g_primary->lpVtbl->GetPalette(g_primary, &p) < 0 || !p) return;
    PALETTEENTRY entries[256];
    if (p->lpVtbl->GetEntries(p, 0, 0, 256, entries) >= 0) {
        for (int i = 0; i < 256; ++i)
            colors[i] = ((uint32_t)entries[i].peRed << 16) |
                        ((uint32_t)entries[i].peGreen << 8) | entries[i].peBlue;
        img->pal = colors;
    }
    p->lpVtbl->Release(p);
}
