# Sith-recomp

Build four Windows reference players locally from your own Sith engine game CDs.
Each profile verifies the game files, translates the x86 executable into C with
[PCRecomp](https://github.com/sp00nznet/pcrecomp), and links a 32-bit Windows
player. The reference runs help check behavior in
[OpenJedaii](https://github.com/CodaLilitari/OpenJedaii). Each project runs independently.

**Status** · In progress. All four builds have rendered an opening scene or
workshop. Each smoke check stops after capturing one frame. Full campaigns, saved
games, multiplayer, audio fidelity and different graphics drivers need further
testing. Treat saves as experimental.

| Profile | Tested US Windows edition | Inputs in order | Reference scene |
| --- | --- | --- | --- |
| [indy](profiles/indy.json) | Indiana Jones and the Infernal Machine 1.0 | J3D_VER1_1, J3D_VER1_2 | Canyonlands |
| [jkdf2](profiles/jkdf2.json) | Jedi Knight: Dark Forces II (1997) | JEDI_1, JEDI_2 | First mission |
| [mots](profiles/mots.json) | Jedi Knight: Mysteries of the Sith (1998, alternate data track) | SITH, JEDI_2 | Altyr 5 opening |
| [droidworks](profiles/droidworks.json) | Star Wars: DroidWorks (1998) | DroidWorks | Workshop |

The manifests list the required filenames, sizes, SHA-256 digests and staging
destinations. MotS needs your Jedi Knight disc 2 as well as the expansion.
Use complete disc directories, ISO images, or separate MODE1/2352 data tracks
(`.bin`). For mixed-mode dumps supply only the first data track. Keep the
originals. A partial dump can contain the executable and still miss late movie
extents. Other editions, patches, storefront releases and translated discs
may have different hashes.

## Build on Windows

Use a 64-bit Python 3.10+ installation, the **x86 Native Tools Command Prompt**
from Visual Studio 2022 with C++ desktop tools and the Windows SDK, and a
Direct3D 11 driver. Tested with Python 3.12 and MSVC 19.44. The compiler targets
x86 even on a 64-bit computer.

From this source folder, put your environment and each build **outside every
Git checkout**. Choose a new, short ASCII path for each build (up to 90
characters). Allow several GB per game for copied data, translation, compilation
and the optional smoke copy. Substitute your own paths below.

```bat
py -3.12 -m venv D:\SithLab\env
call D:\SithLab\env\Scripts\activate.bat
python -m pip install -r requirements.txt
python setup_port.py indy D:\CDs\Indy1.iso D:\CDs\Indy2.iso --work D:\SithLab\indy --smoke
python setup_port.py jkdf2 D:\CDs\JK1.iso D:\CDs\JK2.iso --work D:\SithLab\jk --smoke
python setup_port.py mots D:\CDs\MotS.iso D:\CDs\JK2.iso --work D:\SithLab\mots --smoke
python setup_port.py droidworks D:\CDs\DroidWorks.iso --work D:\SithLab\dw --smoke
```

Each command builds one title. To play, run `Play.cmd` from that title's work
directory. Keep the generated player beside its staged game tree. Run only
trusted retail files. A player loads legacy code and native DLLs from the supplied
media. A separate desktop during testing isolates input and display, without
providing a security sandbox.

## What the checks establish

- A normal build verifies each staged file, generates `lift.json`, checks the
  dispatch map and imports, and runs the translated entry point up to WinMain.
  Inspect `proof/verify.log` and `proof/startup.log`.
- `--smoke` runs the engine in a fresh copy with synthetic input and a muted
  test session. It saves one 640×480 guest frame in `proof/frame.bmp`. Inspect
  that file and `proof/smoke.log` together. Indy can still be at the title
  when the draw threshold is reached. JK and MotS look for their own profile
  and single-player menus before waiting for 3D rendering. DroidWorks checks
  the center of the workshop tutorial question to exclude the opening movie.
  These screen checks target the English editions above. The watchdog allows
  100 seconds without a new frame or menu blit and six minutes overall. If the optional
  check times out, the build and `Play.cmd` remain in place.
- `--stage-only` checks and copies the game files. `--lift-only` accepts a
  single first disc or matching engine EXE for translation. Both modes skip
  MSVC and can run outside Windows. Use a new directory for each invocation.
- `python -B -m unittest discover -s tests -v` runs the asset-free setup tests
  after installing the pinned Python packages.

The setup downloads a [pinned PCRecomp fork archive](https://codeload.github.com/CodaLilitari/pcrecomp/zip/e8c850b56270404d2c3132a802f335f8d2ff1125).
For an offline build, add `--toolkit-zip D:\Tools\pcrecomp.zip` with that same
archive. Its expected SHA-256 is
`ee59dd0210d803ef18eb8929dbcd070ee28f7f64afeafe826fcbf63f4b62c6e7`.
A different archive stops setup before extraction.

## Implementation notes

- The host uses the toolkit's native32 and GPU runtimes. The indexed display
  adapter for the older titles operates on a copy in the external build tree.
  The MotS CD interface presents the supplied disc folders inside the game
  process. It never mounts an image or changes a system drive letter.
- The translation step checks instruction boundaries, switch tables and
  callback registrations for the exact supported executables. An unexpected
  layout fails the build. The per-title reports distinguish lifted functions,
  dispatch aliases, inputs excluded as false starts, and imports.
- Report problems with the profile, setup stage, tool versions, and a short
  log excerpt stripped of paths. Keep media, binaries, generated C, save
  files and captures private. They do not belong in this repository.

## Credits and licensing

[MIT](LICENSE) covers the original build tools and host in this repository.
PCRecomp by sp00nz and contributors retains its
[license](https://github.com/CodaLilitari/pcrecomp/blob/e8c850b56270404d2c3132a802f335f8d2ff1125/LICENSE)
and [third-party notices](https://github.com/CodaLilitari/pcrecomp/blob/e8c850b56270404d2c3132a802f335f8d2ff1125/NOTICE).
The games belong to their respective owners. No game files, generated translations
or playable binaries are distributed here. The per-title project records follow
the [recomp.board specification](https://recomp.fyi/spec).
