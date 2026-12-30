    /* DirectDraw 1/2 on Win9x included the 8-bit mode for the Sith GUI.
     * Use the toolkit's normal deduplication, stop and callback path. */
    if (!filt || !(filt->dwFlags & DDSD_PIXELFORMAT) || filt->ddpfPixelFormat.dwRGBBitCount == 8) {
        edm_desc indexed;
        mode16(&indexed, 640, 480);
        indexed.d.lPitch = 640;
        memset(&indexed.d.ddpfPixelFormat, 0, sizeof(DDPIXELFORMAT));
        indexed.d.ddpfPixelFormat.dwSize = sizeof(DDPIXELFORMAT);
        indexed.d.ddpfPixelFormat.dwFlags = DDPF_RGB | DDPF_PALETTEINDEXED8;
        indexed.d.ddpfPixelFormat.dwRGBBitCount = 8;
        if (edm_give(&indexed.d) == DDENUMRET_CANCEL) return DD_OK;
    }
