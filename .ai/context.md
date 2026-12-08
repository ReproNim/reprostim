# ReproStim Project AI Context/Memory File

## Project Overview

**ReproStim** is a comprehensive video capture and recording suite designed for neuroimaging and psychology experiments. It provides experimenters with a complete, high-fidelity audio-visual record of stimulus presentation during fMRI scanning sessions as part of the **ReproFlow** ecosystem for reproducible neuroimaging data collection.

### Core Mission
- Automatic capture of all audio/video stimuli presented to research subjects
- Integration with BIDS (Brain Imaging Data Structure) datasets
- Minimal effort required from end-users (runs silently in background)
- Enhanced experimental reproducibility and data loss prevention
- Recovery of experimental data in case of irregularities or scanner glitches

### Architecture Overview
```
Hardware Layer (Magewell USB Capture Device)
          ↓
Capture Services (C++ videocapture/screencapture)
          ↓
Python Analysis Tools (QR parsing, audio codes, video audit)
          ↓
BIDS Integration & Documentation
```

## Project Structure

### Main Directories

#### `src/reprostim/` - Python Package (Core)
Main Python package with CLI tools and analysis utilities.

**Key Modules:**
- **cli/** - Command-line interface (Click-based with DYMGroup for suggestions). All command
  callbacks must propagate their `do_main()`-style result via `ctx.exit(res)`, never a plain
  `return res` — Click's standalone-mode `main()` silently discards a callback's return value
  (see [cli/exit-codes-spec.md](cli/exit-codes-spec.md), [cli/exit-codes-tasks.md](cli/exit-codes-tasks.md))
  - `entrypoint.py` - Main CLI dispatcher; also the `-c / --config` YAML config support (loaded
    values become Click `default_map`, validated against the LinkML schema; snake_case names only)
    (see [cli/config-spec.md](cli/config-spec.md), [cli/config-tasks.md](cli/config-tasks.md))
  - `config_model.py` - Pydantic models of the YAML config, **auto-generated** from
    `schemas/config.linkml.yaml` by `make generate-config-model` (do not edit manually; not yet
    used for validation at runtime) (see [cli/config-spec.md](cli/config-spec.md))
  - `cmd_qr_parse.py` - Parse QR codes from `.mkv` videos (PARSE/INFO modes) (see [qr/parse-spec.md](qr/parse-spec.md))
  - `cmd_timesync_stimuli.py` - PsychoPy integration for QR/audio code generation (see [qr/timesync-stimuli-tasks.md](qr/timesync-stimuli-tasks.md))
  - `cmd_detect_noscreen.py` - Detect no-signal/rainbow frames with fixup capabilities
  - `cmd_list_displays.py` - List available GUI displays (cross-platform)
  - `cmd_monitor_displays.py` - Monitor display connection status with callbacks
  - `cmd_video_audit.py` - Comprehensive video analysis (incremental/full/force modes) (see [video/audit-spec.md](video/audit-spec.md), [video/audit-tasks.md](video/audit-tasks.md))
  - `cmd_split_video.py` - Split/slice videos to specific time ranges (see [video/split-spec.md](video/split-spec.md))
  - `cmd_bids_inject.py` - Inject sliced videos into a BIDS dataset aligned to scan timing (see [bids/inject-spec.md](bids/inject-spec.md))
  - `cmd_bids_sidecar_inject.py` - *(basic logic implemented)* Extract BIDS media-file metadata and write/update `.json` sidecars for audio/video files (see [bids/sidecar-inject-spec.md](bids/sidecar-inject-spec.md), [bids/sidecar-inject-tasks.md](bids/sidecar-inject-tasks.md))
  - `cmd_bids_qr_inject.py` - *(partially implemented: `qr_*` columns of `_scans.tsv`)* Inject QR-code data decoded from the injected ReproStim media into the BIDS dataset: extra `_scans.tsv` media-row columns, a `_events.tsv`-like file with one row per QR code, `events.json` (see [bids/qr-inject-spec.md](bids/qr-inject-spec.md), [bids/qr-inject-tasks.md](bids/qr-inject-tasks.md))
  - `cmd_echo.py` - Simple echo command for testing

- **schemas/** - LinkML schemas shipped in the wheel (`reprostim/schemas/*.yaml`):
  `config.linkml.yaml` describes the ReproStim YAML config (root class `ReprostimConfig`; `reprostim` and
  `bids_inject` sections fully described, other sub-commands are stubs); source of truth for runtime
  validation, the generated Pydantic model and the RTD configuration docs
  (see [cli/config-spec.md](cli/config-spec.md))

- **qr/** - QR code processing and time synchronization
  - `parse.py` - Parse `.mkv` files, extract QR codes, audio codes, metadata → JSONL (see [qr/parse-spec.md](qr/parse-spec.md))
  - `timesync_stimuli.py` - PsychoPy-based MRI/BIRCH/Magewell synchronization (see [qr/timesync-stimuli-tasks.md](qr/timesync-stimuli-tasks.md))
  - `psychopy.py` - PsychoPy framework integration utilities
  - `timing.py` - ReproNim timing-map (tmap) subsystem for multi-clock synchronisation, consumed by `qr-parse` (see [qr/timing-spec.md](qr/timing-spec.md), [qr/timing-tasks.md](qr/timing-tasks.md))

- **video/** - Recorded-video analysis and slicing (split out of `qr/` as part of the ongoing
  package reorganization)
  - `audit.py` - Comprehensive video analysis with multiple audit sources (see [video/audit-spec.md](video/audit-spec.md), [video/audit-tasks.md](video/audit-tasks.md))
  - `split.py` - Video slicing/splitting functionality (see [video/split-spec.md](video/split-spec.md))
  - `media_info.py` - `AudioInfo`/`VideoInfo` models and `get_audio_video_info_ffprobe`/
    `check_ffprobe`/`parse_audio_sr`/`audio_codec_to_rfc6381`/`video_codec_to_rfc6381` — deliberately
    named/organized so the extraction mechanism (currently `ffprobe`) can change later without
    forcing callers to update imports. Extracted out of `video/audit.py` (which imported from
    `qr/parse.py`) so `qr/parse.py` can also depend on it without a circular import; consumed by
    `video/audit.py`, `video/split.py`, and `bids/properties.py` (see
    [video/media-info-spec.md](video/media-info-spec.md), [video/media-info-tasks.md](video/media-info-tasks.md))
  - `nosignal.py` - Rainbow/no-signal frame detection (multi-algorithm: has_rainbow, has_rainbow2);
    `NsVideoInfo` (renamed from `VideoInfo` to avoid a name collision with `video/media_info.py`'s
    `VideoInfo`) holds scan results. Moved out of `capture/` since it analyzes already-recorded
    `.mkv` files, not the live capture process — no dedicated `.ai/video/nosignal-*.md` docs yet

- **bids/** - BIDS dataset injection and media-file metadata/sidecar helpers (split out of `qr/`
  as an ongoing package reorganization)
  - `inject.py` - BIDS dataset injection logic (see [bids/inject-spec.md](bids/inject-spec.md))
  - `scans.py` - `_scans.tsv` model shared by `bids-inject` and `bids-qr-inject`: `InjectMode`,
    `ScanRecord`/`ScansModel`/`ScanMetadata`/`ScanRecordKind`, column lists, parse/save,
    per-record helpers (duration, time window, media-row upsert) and annexed-file reading
    (`datalad-fuse`); does not import `inject.py`
  - `dt.py` - `dt_*` datetime/timezone helpers for the BIDS, DICOM and ReproStim time domains
  - `sidecar_inject.py` - Standalone BIDS media-file sidecar extraction/write engine; basic
    per-file logic implemented (`ffprobe`-only extraction, `--add` merge, `update`/`replace`
    modes, conflict resolution, `--dry-run`, summary) — `--videos`/`videos.tsv` cache lookup and
    `--add` declared-type casting still not implemented (see [bids/sidecar-inject-spec.md](bids/sidecar-inject-spec.md), [bids/sidecar-inject-tasks.md](bids/sidecar-inject-tasks.md))
  - `qr_inject.py` - *(partially implemented: locates `qrinfo.jsonl` and fills the `qr_*` columns, called by `inject.py` in `InjectMode.QR`)* Core logic of `bids-qr-inject` (issue #275): consumes `qr-parse` `QrRecord`s of the media rows injected by `bids-inject`; will reuse the `_scans.tsv` model of `scans.py` (see [bids/qr-inject-spec.md](bids/qr-inject-spec.md), [bids/qr-inject-tasks.md](bids/qr-inject-tasks.md))
  - `media.py` - *(stub)* Shared BIDS media-file enums (`BidsMediaType`, `AudioFormat`/`VideoFormat`/`ImageFormat`, `BidsMediaProperty`, `BidsMediaCodec`), data models (`BidsMediaInfo`), and path-parsing (`parse_bids_media_info`) per BEP044/media-files (see [bids/media-spec.md](bids/media-spec.md), [bids/media-tasks.md](bids/media-tasks.md))
  - `properties.py` - `AudioInfo`/`VideoInfo`/`SplitResult` → BIDS-dict mapping (`bids_properties_from_audio_video_info`, `bids_properties_from_ffprobe`, `bids_properties_from_split_result` — the latter moved here from `video/split.py::_to_bids_model`); wired into both `bids/inject.py` and `bids/sidecar_inject.py`. `VaRecord`-based/path-orchestrating entry points still TBD (see [bids/properties-spec.md](bids/properties-spec.md), [bids/properties-tasks.md](bids/properties-tasks.md))

- **audio/** - Audio codec generation
  - `audiocodes.py` - FSK/NFE codecs with Reed-Solomon error correction
  - Supports PsychoPy audio backends (sounddevice, PTB)
  - CRC8 checksum implementation for data validation

- **capture/** - Video capture utilities
  - `disp_mon.py` - Cross-platform display monitoring (Linux/macOS/Windows) (moved out of `qr/`
    as part of the ongoing package reorganization; no dedicated `.ai/capture/` spec/task docs yet)
  - `metadata.py` - Parse `REPROSTIM-METADATA-JSON` entries from reprostim-videocapture log files
    (`iter_metadata_json`, `find_metadata_json`); also defines `MetadataType` enum
    (`SESSION_BEGIN`/`CAPTURE_STOP`/`SESSION_END`) mirroring the `"type"` values `_METADATA_LOG`
    writes in `VideoCapture.cpp`, the matching
    `MetadataBase`/`MetadataSessionBegin`/`MetadataCaptureStop`/`MetadataSessionEnd` pydantic
    models (all-`str`, weakly typed for now), and `find_metadata_by_class(path, cls)` to look up +
    construct one by class — all three `video/audit.py`/`video/split.py`/`bids/properties.py` call
    sites now use `find_metadata_by_class(path, MetadataSessionBegin)` with typed attribute access
    instead of raw `dict`/`.get()`. Moved out of `video/audit.py` since it's capture-tool log
    parsing, not video-file analysis — used by
    `video/audit.py`, `video/split.py`, and `bids/properties.py` (see
    [capture/metadata-spec.md](capture/metadata-spec.md),
    [capture/metadata-tasks.md](capture/metadata-tasks.md))
  - VideoInfo Pydantic model for structured metadata
  - Video fixup capabilities using ffmpeg for truncated/invalid-timing videos

#### `src/reprostim-capture/` - C++ Video Capture Suite
CMake-based C++ project with 3 main executables.

**Structure:**
```
src/reprostim-capture/
├── CMakeLists.txt           # Main build configuration (C++20)
├── capturelib/              # Core capture library
│   ├── include/reprostim/   # Headers (CaptureLib, CaptureLog, CaptureApp)
│   ├── src/                 # Implementation files
│   └── test/                # Catch2-based C++ tests
├── screencapture/           # Screen capture utility
├── videocapture/            # Magewell USB video capture
├── rectrigger/              # Trigger server/client
└── 3rdparty/                # Magewell SDK (versions 3.3.1.0 and 3.3.1.1313)
```

**Key Components:**
- **CaptureLib**: Core library with threading, REST API, ReproMon integration, logging
- **ScreenCapture**: Desktop/screen recording utility
- **VideoCapture**: Magewell USB device capture with configuration support (see [reprostim-capture/videocapture-spec.md](reprostim-capture/videocapture-spec.md), [reprostim-capture/videocapture-tasks.md](reprostim-capture/videocapture-tasks.md) — currently covers only the `usb_scan_mode` (poll/hotplug) config option)
- **Dependencies**: libMWCapture (Magewell SDK), libusb, wxWidgets, portaudio

#### `tests/` - Test Suite
```
tests/
├── audio/
│   └── test_audiocodes.py   # Audio codec tests (CRC8)
└── data/
    ├── reprostim-videos/    # Test video samples
    └── nosignal/            # No-signal detection test data
```

**Testing Approach:**
- **Python**: pytest with pytest-cov (coverage), pytest-mock (mocking), pytest-xdist (parallel)
- **C++**: Catch2 framework (v2/v3 compatible)
- **CI/CD**: GitHub Actions workflows, container-based integration tests

#### `docs/` - Documentation
Sphinx + MyST (Markdown support) documentation.

**Structure:**
```
docs/source/
├── conf.py              # Sphinx configuration
├── index.rst            # Main documentation index
├── intro/               # Introduction docs
├── install/             # Installation guide (Markdown)
├── cli/                 # CLI command documentation (auto-generated)
├── api/                 # Auto-generated API reference
├── config/              # YAML config reference (hand-written page + JSON schema generated from LinkML)
├── dev/                 # Development guide
├── notes/               # Technical notes (disp_mon, psychopy, VAAPI, ffmpeg)
├── changes/             # Changelog/release notes
└── _static/             # Static assets
```

**Special Features:**
- Auto-documentation via sphinx-click
- Pydantic models rendered with `autodoc_pydantic`; config schema reference rendered from
  `config/reprostim.schema.json` with `sphinx-jsonschema` (regenerate with `make generate-config-docs`)
- Read the Docs builds with `fail_on_warning: true`, so docutils warnings in descriptions fail the build
- Mermaid diagram support
- Read the Docs integration (`.readthedocs.yaml`)
- SVG-based ReproFlow diagram
- Platform-specific notes (Linux, macOS, Windows)

#### `containers/` - Container Definitions
Docker and Singularity container support for deployment (see [containers/repronim-reprostim-tasks.md](containers/repronim-reprostim-tasks.md)).

**Structure:**
```
containers/repronim-reprostim/
├── Dockerfile.repronim-reprostim
├── Singularity.repronim-reprostim
├── generate_container.sh    # Template generation
├── build_docker.sh
├── build_singularity.sh
├── run_reprostim.sh
├── build_reprostim.sh       # Install script (PsychoPy + reprostim)
└── README.md
```

**Container Strategy:**
- **Base**: Neurodebian (bookworm)
- **PsychoPy**: Version 2025.2.0 via psychopy_linux_installer
- **Python**: 3.10 with all optional dependencies
- **Modes**: CI/CD mode (install from worktree) vs default mode (install from PyPI)
- **Features**: Development overlay support for debugging

#### `tools/` - CI/CD and Configuration Scripts
```
tools/
├── ci/                      # CI/CD scripts
│   ├── build_reprostim_container.sh
│   ├── run_reprostim_container.sh
│   ├── test_reprostim_container.sh
│   ├── test_reprostim_timesync-stimuli.sh
│   └── test_reprostim_events.sh
└── reproiner-config.sh      # ReproInner configuration
```

## Technology Stack

### Python Dependencies
- **Click 8.1.7+**: CLI framework with did-you-mean suggestions
- **PsychoPy**: Psychology experiment framework (optional)
- **OpenCV (cv2) 4.9.0+**: Video processing and QR code detection
- **Pyzbar 0.1.9+**: QR code scanning
- **Pydantic 2.7.1+**: Data validation and serialization
- **Numpy 1.26.4+**: Numerical operations
- **SciPy 1.14.1+**: Signal processing
- **sounddevice 0.5.1+**: Audio I/O
- **pygame 2.6.1+**: Display monitoring
- **PyAudio 0.2.14+**: Audio interface
- **reedsolo 1.7.0+**: Reed-Solomon error correction
- **psutil**: System monitoring

### C++ Stack
- **C++20**: Modern C++ standard
- **CMake 3.10+**: Build system
- **Magewell SDK 3.3.1**: USB capture device API
- **Catch2**: C++ testing framework (v2/v3)
- **libusb**: USB device interaction

### Documentation & Testing
- **Sphinx + MyST**: Documentation generation
- **pytest**: Python testing framework
- **pytest-cov**: Code coverage
- **pytest-mock**: Test mocking
- **pytest-xdist**: Parallel test execution

## Installation Options

```bash
# Core package
pip install reprostim

# With audio codec support
pip install reprostim[audio]

# With display monitoring (platform-specific)
pip install reprostim[disp_mon]

# With PsychoPy integration
pip install reprostim[psychopy]

# Everything
pip install reprostim[all,disp_mon]
```

## Build Systems

### Python Package
```bash
# Build system: hatchling with versioningit
# Version source: Git tags → src/reprostim/_version.py
# Distribution: PyPI (reprostim) and Conda-Forge

pip install -e .
```

### C++ Build
```bash
cd src/reprostim-capture
mkdir build && cd build
cmake .. -DCTEST_ENABLED=ON
make
make test
sudo make install  # Installs to CMAKE_INSTALL_PREFIX/bin
```

### Container Build
```bash
cd containers/repronim-reprostim
./generate_container.sh
./build_docker.sh
# or
./build_singularity.sh
```

## Workflow and Data Flow

```
Live Experiment Session
    ↓
Magewell USB Capture Device (Hardware)
    ↓
reprostim-videocapture (C++) → Records .mkv videos
    ↓
reprostim timesync-stimuli (Python/PsychoPy)
    ├─ Generates QR codes on screen (video)
    └─ Generates audio codes (FSK/NFE)
    ↓
Recorded Videos contain: Video + QR codes + Audio codes
    ↓
reprostim qr-parse → Extract QR/audio metadata (JSONL)
    ↓
reprostim video-audit → Analyze all videos, generate videos.tsv
    ↓
reprostim detect-noscreen → Check for no-signal frames
    ↓
Integrated with BIDS datasets for archival
```

## Important Files

| File | Purpose |
|------|---------|
| `pyproject.toml` | Python package configuration, dependencies, build metadata |
| `CMakeLists.txt` | C++ build configuration (reprostim-capture) |
| `README.md` | Project overview, quick start guide |
| `CHANGELOG.md` | Release notes and version history |
| `overview.md` | Detailed project scope and architecture |
| `src/reprostim/__init__.py` | Logger initialization, package entry point |
| `src/reprostim/cli/entrypoint.py` | Main CLI dispatcher, YAML config loading/validation |
| `src/reprostim/schemas/config.linkml.yaml` | LinkML schema of the YAML config |
| `src/reprostim/cli/config_model.py` | Generated Pydantic config model (`make generate-config-model`) |
| `src/reprostim/qr/parse.py` | Video QR code extraction (JSONL output) |
| `src/reprostim/audio/audiocodes.py` | FSK/NFE audio codec generation |
| `src/reprostim/video/nosignal.py` | No-signal frame detection algorithm |
| `.readthedocs.yaml` | Read the Docs build configuration |
| `.github/workflows/` | GitHub Actions CI/CD pipeline definitions |

## Configuration Files

| Config File | Role |
|-------------|------|
| `pyproject.toml` | Package metadata, dependencies, build backend (hatchling), tool configs |
| `CMakeLists.txt` | C++ build configuration, compiler flags, dependencies |
| `.readthedocs.yaml` | Read the Docs build environment, Python version |
| `.pre-commit-config.yaml` | Pre-commit hooks for code quality |
| `Makefile` | `generate-config-model`, `generate-config-docs`, `generate-config` (Pydantic model and RTD JSON schema from the LinkML config schema) |
| `.codespellrc` | Spell checking configuration |
| `REUSE.toml` | SPDX license compliance configuration |
| `containers/*/Dockerfile*` | Container image definitions |
| `src/reprostim-capture/version.txt` | Version string for C++ build |

## Git Information

- **Current Branch**: `enh-perms` (enhancement for permissions)
- **Main Branch**: `master` (use for PRs)
- **Recent Commits**: Focus on permissions fixes, container generation, QR/nosignal features
- **License**: MIT
- **Version**: 0.7.x (Alpha development status)

## Team and Community

- **Organization**: ReproNim (Reproducible Neuroimaging)
- **Core Contributors**:
  - Yaroslav Halchenko (lead)
  - Vadim Melnik (active development)
  - Horea Christian
  - Andy Connolly
- **Project Links**:
  - GitHub: https://github.com/ReproNim/reprostim
  - Documentation: Read the Docs (configured)
  - PyPI: reprostim package

## Development Guidelines

### Code Quality
- Pre-commit hooks configured (see `.pre-commit-config.yaml`)
- Spell checking via codespell
- SPDX license compliance (REUSE.toml)
- Shellcheck for bash scripts (disable SC2086, SC2034 in build_reprostim.sh)

### Testing
- Run Python tests: `pytest tests/`
- Run C++ tests: `cd build && make test`
- CI tests: `tools/ci/test_reprostim_container.sh`

#### Test file conventions
- **All imports must be at the top of the test file** — never inside test functions or helpers. Inline imports inside functions cause reviewer friction and inconsistency (see PR #244). When a symbol is only used in one test, still place its import at the top of the file alongside the other imports.
- Standard-library imports first (alphabetical), then third-party, then `reprostim` package imports — follow PEP 8 import order.
- Use `.venv/bin/python -m pytest` (not bare `python`) to ensure the project virtual environment is used.

### Documentation
- Build docs: `cd docs && make html`
- Auto-generated CLI docs via sphinx-click
- Technical notes in `docs/source/notes/`

### Version Management
- Version source: Git tags
- Auto-generated: `src/reprostim/_version.py` via versioningit
- C++ version: `src/reprostim-capture/version.txt`

## Common Tasks

### Running CLI Commands
```bash
# Parse QR codes from video
reprostim qr-parse video.mkv

# Run PsychoPy time synchronization
reprostim timesync-stimuli

# Detect no-signal frames
reprostim detect-noscreen video.mkv

# Audit all videos
reprostim video-audit /path/to/videos

# Split/slice video to specific time range
reprostim split-video --start 2024-02-02T17:30:00 --duration P3M \
  --buffer-before 10 --buffer-after 10 \
  --input video.mkv --output sliced.mkv

# List displays
reprostim list-displays

# Monitor displays
reprostim monitor-displays
```

### Building Containers
```bash
cd containers/repronim-reprostim

# Generate templates
./generate_container.sh

# Build Docker (default mode - PyPI install)
./build_docker.sh

# Build for CI (install from worktree)
./build_docker.sh ci

# Build Singularity
./build_singularity.sh
```

### C++ Capture Tools
```bash
# After building and installing:
reprostim-videocapture -V          # Check version
reprostim-screencapture --help     # Screen capture help
```

## Notes and Caveats

1. **PsychoPy Version**: Container uses 2025.2.0 (latest) with Python 3.10
2. **Display Monitoring**: Platform-specific dependencies (pygame, pyglet, pyudev for Linux; quartz for macOS)
3. **Magewell SDK**: 3rdparty directory contains SDK versions 3.3.1.0 and 3.3.1.1313
4. **BIDS Integration**: Project designed to work within BIDS dataset structure
5. **Permissions**: Recent work on `/opt` permissions (enh-perms branch)
6. **Container Modes**: CI mode installs from worktree, default mode from PyPI

## Recent Development Focus (from CHANGELOG)

- Video audit tool creation
- PsychoPy integration improvements
- Container support (Docker/Singularity)
- Display monitoring capabilities
- Audio codec improvements (FSK/NFE)
- Permissions fixes in container builds
- QR code and nosignal detection enhancements
