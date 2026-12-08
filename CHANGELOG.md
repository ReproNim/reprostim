# 0.7.39 (Tue Dec 08 2026)

#### 🐛 Bug Fix

- Fix auto-release action failed in v0.7.39 [#292](https://github.com/ReproNim/reprostim/pull/292) ([@vmdocua](https://github.com/vmdocua))
- Implement `bids-qr-inject` command [#288](https://github.com/ReproNim/reprostim/pull/288) ([@vmdocua](https://github.com/vmdocua))

#### Authors: 1

- Vadim Melnik ([@vmdocua](https://github.com/vmdocua))

---

# 0.7.38 (Thu Oct 29 2026)

#### 🐛 Bug Fix

- Add support for custom ReproStim YAML config to override command defaults [#285](https://github.com/ReproNim/reprostim/pull/285) ([@vmdocua](https://github.com/vmdocua))
- Add support for `duration` column in `_scans.tsv` metadata [#282](https://github.com/ReproNim/reprostim/pull/282) ([@vmdocua](https://github.com/vmdocua))

#### 📝 Documentation

- Fix RTD error, bids-specification broken link [#284](https://github.com/ReproNim/reprostim/pull/284) ([@vmdocua](https://github.com/vmdocua))

#### Authors: 1

- Vadim Melnik ([@vmdocua](https://github.com/vmdocua))

---

# 0.7.37 (Wed Sep 16 2026)

#### 🐛 Bug Fix

- Enhance `bids-inject` to add media file records to `_scans.tsv` [#279](https://github.com/ReproNim/reprostim/pull/279) ([@vmdocua](https://github.com/vmdocua))
- Support `qr-parse` for video files not in the `reprostim-videocapture` format [#278](https://github.com/ReproNim/reprostim/pull/278) ([@vmdocua](https://github.com/vmdocua))

#### Authors: 1

- Vadim Melnik ([@vmdocua](https://github.com/vmdocua))

---

# 0.7.36 (Tue Aug 25 2026)

#### 🐛 Bug Fix

- Force auto-release `v0.7.36` [#274](https://github.com/ReproNim/reprostim/pull/274) ([@vmdocua](https://github.com/vmdocua))

#### Authors: 1

- Vadim Melnik ([@vmdocua](https://github.com/vmdocua))

---

# 0.7.35 (Tue Aug 25 2026)

#### 🐛 Bug Fix

- Add `bids-validator` to `repronim-reprostim` container [#273](https://github.com/ReproNim/reprostim/pull/273) ([@vmdocua](https://github.com/vmdocua))
- Inject ReproStim-specific `bids-inject` fields into the BIDS `scans.json` data dictionary [#272](https://github.com/ReproNim/reprostim/pull/272) ([@vmdocua](https://github.com/vmdocua))
- Migrate to MWCapture SDK Linux `v3.3.1.1515` [#271](https://github.com/ReproNim/reprostim/pull/271) ([@vmdocua](https://github.com/vmdocua))
- Fix CLI commands silently exiting 0 on failure [#270](https://github.com/ReproNim/reprostim/pull/270) ([@vmdocua](https://github.com/vmdocua))
- Add `usb_scan_mode` option to `reprostim-videocapture` config to avoid USB HID log flood [#268](https://github.com/ReproNim/reprostim/pull/268) ([@vmdocua](https://github.com/vmdocua))
- Update copyright information to reflect ReproNim ReproStim Team info [#267](https://github.com/ReproNim/reprostim/pull/267) ([@vmdocua](https://github.com/vmdocua))
- Complete `.ai` directory reorganization [#264](https://github.com/ReproNim/reprostim/pull/264) ([@vmdocua](https://github.com/vmdocua))

#### Authors: 1

- Vadim Melnik ([@vmdocua](https://github.com/vmdocua))

---

# 0.7.34 (Mon Jul 20 2026)

#### 🐛 Bug Fix

- Refactor `reprostim.qr` package [#262](https://github.com/ReproNim/reprostim/pull/262) ([@vmdocua](https://github.com/vmdocua))
- Implement `bids-inject-sidecar` command [#260](https://github.com/ReproNim/reprostim/pull/260) ([@vmdocua](https://github.com/vmdocua))
- Add `timing` module and `TMapService` to support multi-clock synchronization in ReproNim ReproFlow [#258](https://github.com/ReproNim/reprostim/pull/258) ([@vmdocua](https://github.com/vmdocua))
- Access annexed dataset files remotely with `datalad-fuse` `FsspecAdapter` in `bids-inject` [#257](https://github.com/ReproNim/reprostim/pull/257) ([@vmdocua](https://github.com/vmdocua))
- Update `video-audit` to handle non-existent paths gracefully [#256](https://github.com/ReproNim/reprostim/pull/256) ([@vmdocua](https://github.com/vmdocua))

#### Authors: 1

- Vadim Melnik ([@vmdocua](https://github.com/vmdocua))

---

# 0.7.33 (Mon Jun 08 2026)

#### 🐛 Bug Fix

- Fix CI-CD timesync-stimuli test [#255](https://github.com/ReproNim/reprostim/pull/255) ([@vmdocua](https://github.com/vmdocua))
- Add `RFC 6381` codec info `BitDepth` and `PixelFormat` to `video-audit`, `bids-inject`, and `split-video` [#254](https://github.com/ReproNim/reprostim/pull/254) ([@vmdocua](https://github.com/vmdocua))
- Add `reprostim_` columns in _scans.tsv for `bids-inject` command [#252](https://github.com/ReproNim/reprostim/pull/252) ([@vmdocua](https://github.com/vmdocua))
- Keep `bids-inject` sidecar JSON format in sync with BIDS BEP044/BEP047 WiP spec [#251](https://github.com/ReproNim/reprostim/pull/251) ([@vmdocua](https://github.com/vmdocua))
- Correct Zenodo metadata (grant ID and CITATION.cff) [#250](https://github.com/ReproNim/reprostim/pull/250) ([@vmdocua](https://github.com/vmdocua))

#### Authors: 1

- Vadim Melnik ([@vmdocua](https://github.com/vmdocua))

---

# 0.7.32 (Fri May 15 2026)

#### 🐛 Bug Fix

- Release Add Zenodo integration [#249](https://github.com/ReproNim/reprostim/pull/249) ([@vmdocua](https://github.com/vmdocua))
- Add Zenodo integration [#248](https://github.com/ReproNim/reprostim/pull/248) ([@vmdocua](https://github.com/vmdocua))
- Merge pull request #246 from ReproNim/enh-capture-ext-proc-logs [#246](https://github.com/ReproNim/reprostim/pull/246) ([@vmdocua](https://github.com/vmdocua))
- Re-style test files to have all imports at the beginning [#245](https://github.com/ReproNim/reprostim/pull/245) ([@vmdocua](https://github.com/vmdocua))

#### Authors: 1

- Vadim Melnik ([@vmdocua](https://github.com/vmdocua))

---

# 0.7.31 (Sun Apr 26 2026)

#### 🐛 Bug Fix

- Ensure saved `videos.tsv` uses LF-only line endings [#244](https://github.com/ReproNim/reprostim/pull/244) ([@vmdocua](https://github.com/vmdocua))

#### Authors: 1

- Vadim Melnik ([@vmdocua](https://github.com/vmdocua))

---

# 0.7.30 (Fri Apr 24 2026)

#### 🐛 Bug Fix

- Release 0.7.30 [#243](https://github.com/ReproNim/reprostim/pull/243) ([@vmdocua](https://github.com/vmdocua))
- Extend `video-audit` with custom opts for external tools and apply them to `typhon` [#242](https://github.com/ReproNim/reprostim/pull/242) ([@vmdocua](https://github.com/vmdocua))

#### Authors: 1

- Vadim Melnik ([@vmdocua](https://github.com/vmdocua))

---

# 0.7.29 (Mon Apr 13 2026)

#### 🐛 Bug Fix

- Optimize `qr_parse` processing [#239](https://github.com/ReproNim/reprostim/pull/239) ([@vmdocua](https://github.com/vmdocua))
- Add virtual audio support to CI/CD `timesync-stimuli` test [#238](https://github.com/ReproNim/reprostim/pull/238) ([@vmdocua](https://github.com/vmdocua))

#### Authors: 1

- Vadim Melnik ([@vmdocua](https://github.com/vmdocua))

---

# 0.7.28 (Wed Mar 25 2026)

#### 🐛 Bug Fix

- Improved error reporting for `bids-inject` + `split-video` and added `--overwrite` policy for existing outputs [#236](https://github.com/ReproNim/reprostim/pull/236) ([@vmdocua](https://github.com/vmdocua))
- Restore `psychopy-sounddevice` support in PsychoPy 2025+ [#235](https://github.com/ReproNim/reprostim/pull/235) ([@vmdocua](https://github.com/vmdocua))

#### Authors: 1

- Vadim Melnik ([@vmdocua](https://github.com/vmdocua))

---

# 0.7.27 (Wed Mar 11 2026)

#### 🐛 Bug Fix

- Make `reprostim` the default `repronim-reprostim` container entrypoint [#232](https://github.com/ReproNim/reprostim/pull/232) ([@vmdocua](https://github.com/vmdocua))

#### 🏠 Internal

- Update copyright year to 2026 in source files [#227](https://github.com/ReproNim/reprostim/pull/227) ([@vmdocua](https://github.com/vmdocua))

#### 📝 Documentation

- Provide more tests for `split-video` command [#228](https://github.com/ReproNim/reprostim/pull/228) ([@vmdocua](https://github.com/vmdocua))

#### Authors: 1

- Vadim Melnik ([@vmdocua](https://github.com/vmdocua))

---

# 0.7.26 (Wed Mar 04 2026)

#### 🐛 Bug Fix

- Design and implement basic `bids-inject` command [#225](https://github.com/ReproNim/reprostim/pull/225) ([@vmdocua](https://github.com/vmdocua))

#### Authors: 1

- Vadim Melnik ([@vmdocua](https://github.com/vmdocua))

---

# 0.7.25 (Thu Feb 19 2026)

#### 🐛 Bug Fix

- Fix broken docs pygame link [#224](https://github.com/ReproNim/reprostim/pull/224) ([@vmdocua](https://github.com/vmdocua))

#### Authors: 1

- Vadim Melnik ([@vmdocua](https://github.com/vmdocua))

---

# 0.7.24 (Thu Feb 19 2026)

#### 🐛 Bug Fix

- Make split-video sidecar JSON to be BIDS compliant [#223](https://github.com/ReproNim/reprostim/pull/223) ([@vmdocua](https://github.com/vmdocua))
- Extend `split-video` with functionality to produce multiple video files [#222](https://github.com/ReproNim/reprostim/pull/222) ([@vmdocua](https://github.com/vmdocua))
- Implement `split-video` command [#215](https://github.com/ReproNim/reprostim/pull/215) ([@vmdocua](https://github.com/vmdocua))

#### Authors: 1

- Vadim Melnik ([@vmdocua](https://github.com/vmdocua))

---

# 0.7.23 (Fri Dec 26 2025)

#### 🐛 Bug Fix

- Fix `video-audit` `qr` processing issues [#214](https://github.com/ReproNim/reprostim/pull/214) ([@vmdocua](https://github.com/vmdocua))

#### Authors: 1

- Vadim Melnik ([@vmdocua](https://github.com/vmdocua))

---

# 0.7.22 (Mon Dec 22 2025)

#### 🐛 Bug Fix

- Protect external jobs with lock file [#213](https://github.com/ReproNim/reprostim/pull/213) ([@vmdocua](https://github.com/vmdocua))
- Fix rerun-for-na and reset-to-na modes to respect CLI path arguments [#211](https://github.com/ReproNim/reprostim/pull/211) ([@yarikoptic](https://github.com/yarikoptic) [@vmdocua](https://github.com/vmdocua))
- Capture from multiple Magewell USB devices on the same host [#209](https://github.com/ReproNim/reprostim/pull/209) ([@vmdocua](https://github.com/vmdocua))

#### 🔩 Dependency Updates

- Enhance reprostim container with parallel, con-duct and co [#212](https://github.com/ReproNim/reprostim/pull/212) ([@vmdocua](https://github.com/vmdocua))

#### Authors: 2

- Vadim Melnik ([@vmdocua](https://github.com/vmdocua))
- Yaroslav Halchenko ([@yarikoptic](https://github.com/yarikoptic))

---

# 0.7.21 (Mon Dec 01 2025)

#### 🐛 Bug Fix

- Concurrency execution support and tunnings in `video-audit` command [#208](https://github.com/ReproNim/reprostim/pull/208) ([@vmdocua](https://github.com/vmdocua))
- RF: do not ascend in the script(s), do not pass local $REPROSTIM_GIT_HOME path [#205](https://github.com/ReproNim/reprostim/pull/205) ([@yarikoptic](https://github.com/yarikoptic) [@vmdocua](https://github.com/vmdocua))

#### 🏠 Internal

- Install visidata tool into the reprostim container [#207](https://github.com/ReproNim/reprostim/pull/207) ([@vmdocua](https://github.com/vmdocua))

#### Authors: 2

- Vadim Melnik ([@vmdocua](https://github.com/vmdocua))
- Yaroslav Halchenko ([@yarikoptic](https://github.com/yarikoptic))

---

# 0.7.20 (Fri Nov 07 2025)

#### 🐛 Bug Fix

- Extend PsychoPy API with optional audio code support [#203](https://github.com/ReproNim/reprostim/pull/203) ([@vmdocua](https://github.com/vmdocua))
- Fix automatic audio input detection in `reprostim-videocapture` for `USB Capture HDMI` device [#204](https://github.com/ReproNim/reprostim/pull/204) ([@vmdocua](https://github.com/vmdocua))

#### 🏠 Internal

- Add docker container badge to README.md and RTD [#200](https://github.com/ReproNim/reprostim/pull/200) ([@vmdocua](https://github.com/vmdocua))

#### Authors: 1

- Vadim Melnik ([@vmdocua](https://github.com/vmdocua))

---

# 0.7.19 (Mon Nov 03 2025)

#### 🐛 Bug Fix

- Update docker hub overview tab for `repronim/reprostim` container [#199](https://github.com/ReproNim/reprostim/pull/199) ([@vmdocua](https://github.com/vmdocua))

#### Authors: 1

- Vadim Melnik ([@vmdocua](https://github.com/vmdocua))

---

# 0.7.18 (Fri Oct 31 2025)

#### 🐛 Bug Fix

- Fixes for make docker build/upload part of the auto release process #196 [#198](https://github.com/ReproNim/reprostim/pull/198) ([@vmdocua](https://github.com/vmdocua))
- Make docker build/upload part of the auto release process #196 [#197](https://github.com/ReproNim/reprostim/pull/197) ([@vmdocua](https://github.com/vmdocua))

#### Authors: 1

- Vadim Melnik ([@vmdocua](https://github.com/vmdocua))

---

# 0.7.17 (Wed Oct 29 2025)

#### 📝 Documentation

- Provide basic CLAUDE.md to read context from generic .ai/context.md [#195](https://github.com/ReproNim/reprostim/pull/195) ([@yarikoptic](https://github.com/yarikoptic))

#### Authors: 1

- Yaroslav Halchenko ([@yarikoptic](https://github.com/yarikoptic))

---

# 0.7.16 (Tue Oct 28 2025)

#### 🐛 Bug Fix

- Harmonize/refactor `reprostim` container build and `PsychoPy` [#193](https://github.com/ReproNim/reprostim/pull/193) ([@yarikoptic](https://github.com/yarikoptic) [@vmdocua](https://github.com/vmdocua))
- Extend `video-audit` command with external tools like `qr` and `nosignal` [#192](https://github.com/ReproNim/reprostim/pull/192) ([@vmdocua](https://github.com/vmdocua))
- Add shellcheck testing [#187](https://github.com/ReproNim/reprostim/pull/187) ([@yarikoptic](https://github.com/yarikoptic) [@vmdocua](https://github.com/vmdocua))
- Fix and improve `videos.tsv` video durations statistics [#186](https://github.com/ReproNim/reprostim/pull/186) ([@vmdocua](https://github.com/vmdocua))

#### 🏠 Internal

- Add linkchecker in RTD docs [#191](https://github.com/ReproNim/reprostim/pull/191) ([@vmdocua](https://github.com/vmdocua))
- Replace `cd` with `working-directory` pattern and upgrade GO up to v1.20 [#190](https://github.com/ReproNim/reprostim/pull/190) ([@vmdocua](https://github.com/vmdocua))

#### 🧪 Tests

- Upgrade `PsychoPy` to version 2025.2.0 and fix docker container libs [#185](https://github.com/ReproNim/reprostim/pull/185) ([@vmdocua](https://github.com/vmdocua))

#### Authors: 2

- Vadim Melnik ([@vmdocua](https://github.com/vmdocua))
- Yaroslav Halchenko ([@yarikoptic](https://github.com/yarikoptic))

---

# 0.7.15 (Mon Sep 15 2025)

#### 🐛 Bug Fix

- Create `video-audit` tool to analyze all recorded videos #1 [#179](https://github.com/ReproNim/reprostim/pull/179) ([@vmdocua](https://github.com/vmdocua))
- Integrate reprostim package with PsychoPy experiment scripts and examples #1 [#174](https://github.com/ReproNim/reprostim/pull/174) ([@vmdocua](https://github.com/vmdocua))
- Fixes for `reprostim-videocapture` config issues [#170](https://github.com/ReproNim/reprostim/pull/170) ([@vmdocua](https://github.com/vmdocua))

#### 🏠 Internal

- Notes from today session to configure reprostim on reproinner [#164](https://github.com/ReproNim/reprostim/pull/164) ([@yarikoptic](https://github.com/yarikoptic) [@vmdocua](https://github.com/vmdocua))

#### Authors: 2

- Vadim Melnik ([@vmdocua](https://github.com/vmdocua))
- Yaroslav Halchenko ([@yarikoptic](https://github.com/yarikoptic))

---

# 0.7.14 (Wed Jul 30 2025)

#### 🐛 Bug Fix

- Add testing of synchronization script with virtual screen buffer [#167](https://github.com/ReproNim/reprostim/pull/167) ([@vmdocua](https://github.com/vmdocua))
- Streamline container recipes generation: do not bother with version in the recipe name, place in the folder of the script [#156](https://github.com/ReproNim/reprostim/pull/156) ([@yarikoptic](https://github.com/yarikoptic))

#### 🏠 Internal

- Move "Skip Restart Recording" logs to verbose level [#166](https://github.com/ReproNim/reprostim/pull/166) ([@vmdocua](https://github.com/vmdocua))
- Provide custom filter function for Psychopy logs [#165](https://github.com/ReproNim/reprostim/pull/165) ([@vmdocua](https://github.com/vmdocua))
- Setup CI/CD container workflow action [#158](https://github.com/ReproNim/reprostim/pull/158) ([@vmdocua](https://github.com/vmdocua))

#### Authors: 2

- Vadim Melnik ([@vmdocua](https://github.com/vmdocua))
- Yaroslav Halchenko ([@yarikoptic](https://github.com/yarikoptic))

---

# 0.7.13 (Wed May 14 2025)

#### 🐛 Bug Fix

- Fixes timesync-stimuly issues found during container setup on reproiner for automatic calibration [#155](https://github.com/ReproNim/reprostim/pull/155) ([@vmdocua](https://github.com/vmdocua))

#### Authors: 1

- Vadim Melnik ([@vmdocua](https://github.com/vmdocua))

---

# 0.7.12 (Fri May 09 2025)

#### 🐛 Bug Fix

- Extend `timesync-stimuli` script to support short TRs (500ms and smaller) [#150](https://github.com/ReproNim/reprostim/pull/150) ([@vmdocua](https://github.com/vmdocua))

#### Authors: 1

- Vadim Melnik ([@vmdocua](https://github.com/vmdocua))

---

# 0.7.11 (Fri May 02 2025)

#### 🐛 Bug Fix

- Re-release and point SVG diagram link to RTD site, #125. [#149](https://github.com/ReproNim/reprostim/pull/149) ([@vmdocua](https://github.com/vmdocua))

#### ⚠️ Pushed to `master`

- Re-release and point SVG diagram link to RTD site, #125. ([@vmdocua](https://github.com/vmdocua))

#### Authors: 1

- Vadim Melnik ([@vmdocua](https://github.com/vmdocua))

---

# 0.7.10 (Fri May 02 2025)

#### 🐛 Bug Fix

- User-oriented documentation website (sphinx and RTD) [#145](https://github.com/ReproNim/reprostim/pull/145) ([@vmdocua](https://github.com/vmdocua) [@yarikoptic](https://github.com/yarikoptic))

#### 🏠 Internal

- Generate  `repronim-reprostim-0.7.9` container metadata [#144](https://github.com/ReproNim/reprostim/pull/144) ([@vmdocua](https://github.com/vmdocua))

#### Authors: 2

- Vadim Melnik ([@vmdocua](https://github.com/vmdocua))
- Yaroslav Halchenko ([@yarikoptic](https://github.com/yarikoptic))

---

# 0.7.9 (Wed Mar 12 2025)

#### 🐛 Bug Fix

- Establish turnkey system for calibration/timing, automate timesync-stimuli [#139](https://github.com/ReproNim/reprostim/pull/139) ([@vmdocua](https://github.com/vmdocua))

#### ⚠️ Pushed to `master`

- Clarify the purpose of scripts under tools/ ([@yarikoptic](https://github.com/yarikoptic))

#### Authors: 2

- Vadim Melnik ([@vmdocua](https://github.com/vmdocua))
- Yaroslav Halchenko ([@yarikoptic](https://github.com/yarikoptic))

---

# 0.7.8 (Fri Feb 07 2025)

#### 🐛 Bug Fix

- Fixes basic tests execution under conda-forge #2 [#138](https://github.com/ReproNim/reprostim/pull/138) ([@vmdocua](https://github.com/vmdocua))

#### ⚠️ Pushed to `master`

- Make psychopy optional in audiocodes. ([@vmdocua](https://github.com/vmdocua))

#### Authors: 1

- Vadim Melnik ([@vmdocua](https://github.com/vmdocua))

---

# 0.7.7 (Fri Feb 07 2025)

#### 🐛 Bug Fix

- Fixes basic tests execution under conda-forge. [#137](https://github.com/ReproNim/reprostim/pull/137) ([@vmdocua](https://github.com/vmdocua))

#### Authors: 1

- Vadim Melnik ([@vmdocua](https://github.com/vmdocua))

---

# 0.7.6 (Fri Feb 07 2025)

#### 🐛 Bug Fix

- Update container recipe and make sure it builds on typhon using singularity [#136](https://github.com/ReproNim/reprostim/pull/136) ([@vmdocua](https://github.com/vmdocua))

#### 🏠 Internal

- Fixed hatch test errors and configured hatch-test environment [#135](https://github.com/ReproNim/reprostim/pull/135) ([@vmdocua](https://github.com/vmdocua))

#### Authors: 1

- Vadim Melnik ([@vmdocua](https://github.com/vmdocua))

---

# 0.7.5 (Wed Jan 29 2025)

#### 🐛 Bug Fix

- Fixed 'SoundDeviceSound' object has no attribute 'duration' error [#134](https://github.com/ReproNim/reprostim/pull/134) ([@vmdocua](https://github.com/vmdocua))

#### Authors: 1

- Vadim Melnik ([@vmdocua](https://github.com/vmdocua))

---

# 0.7.4 (Tue Jan 28 2025)

#### 🐛 Bug Fix

- Provided additional documentation for reprostim CLI environment setup and hatch-based build [#133](https://github.com/ReproNim/reprostim/pull/133) ([@vmdocua](https://github.com/vmdocua))

#### Authors: 1

- Vadim Melnik ([@vmdocua](https://github.com/vmdocua))

---

# 0.7.3 (Tue Jan 28 2025)

#### 🐛 Bug Fix

- Fixed hatch versioningit configuration [#131](https://github.com/ReproNim/reprostim/pull/131) ([@vmdocua](https://github.com/vmdocua))

#### Authors: 1

- Vadim Melnik ([@vmdocua](https://github.com/vmdocua))

---

# 0.7.2 (Wed Jan 22 2025)

#### 🐛 Bug Fix

- Fix a typo by codespell [#127](https://github.com/ReproNim/reprostim/pull/127) ([@yarikoptic](https://github.com/yarikoptic))

#### ⚠️ Pushed to `master`

- Fixup changelog after a little screwed up auto run ([@yarikoptic](https://github.com/yarikoptic))

#### Authors: 1

- Yaroslav Halchenko ([@yarikoptic](https://github.com/yarikoptic))

---

# 0.7.1 (Wed Jan 22 2025)

#### 🏠 Internal

- Use versioningit with hatch to get version based on git [#126](https://github.com/ReproNim/reprostim/pull/126) ([@yarikoptic](https://github.com/yarikoptic))

#### Authors: 1

- Yaroslav Halchenko ([@yarikoptic](https://github.com/yarikoptic))

---

# 0.7.0 (Wed Jan 22 2024)

First annotated release for auto. There were no automated releases before.
Library went through restructuring and now we are ready with uploads to PyPI.
