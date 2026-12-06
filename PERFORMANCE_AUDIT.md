# F-Clipper architecture and performance audit

**Audit date:** 2026-11-14  
**Scope:** Source inspection only; no editor implementation or project format changes.

## Executive summary

F-Clipper is a single-module PySide6 application. Python owns the UI, project model, timeline editing, playback coordination, preview effects, and FFmpeg command construction. Qt Multimedia supplies preview decoding/playback; FFmpeg is launched separately for media inspection, derived audio, stills, compound clips, and final exports. There is no Rust code, test suite, or benchmark harness in the workspace.

The most important source-level performance risks are:

1. Playback calls `sync()` every 30 ms. `sync()` visits every clip, creates its view on first visit, and calls `apply_color()` for every visual clip. `apply_color()` searches the full clip list for active effect layers, which makes update work grow approximately quadratically with clip count. The per-clip view creates a `QMediaPlayer` for each video/audio clip.
2. Import and still-frame rendering run synchronous FFmpeg calls from the UI thread. Video probing, thumbnail extraction, and audio waveform generation all happen inside `add_media()`.
3. The live effect path converts/copies QImages and allocates NumPy arrays every time the graphics effect paints a new frame. Multiple effects process and copy intermediate regions separately.
4. Timeline painting and geometry helpers repeatedly scan the full clip list, even when only a small time range is visible.
5. Undo records full JSON snapshots and keeps up to 200. Keyframe drag paths also deep-copy keyframe dictionaries through JSON.

These findings identify optimization targets, not measured speedups. The available Python command in this environment resolves to an inaccessible Windows Store alias, and the workspace has no fixed benchmark media. Runtime FPS, latency, CPU, and memory figures therefore remain unmeasured.

## 1. Code inventory and application architecture

### Files and dependencies

- `video_editor.py`: the only Python source file (519,686 bytes; 10,809 lines at inspection). UI, models, effects, import, persistence, and export are all in this module.
- `build_exe.bat`: installs PySide6, PyInstaller, imageio-ffmpeg, and NumPy, then builds a PyInstaller one-file Windows executable.
- `assets/`: logos, preview images, pet GIFs, and notification sound.
- No Rust crate, `pyproject.toml`, Python package structure, tests, or benchmark files were present.

The source imports PySide6 modules for Qt Widgets, Graphics View, Qt Multimedia, and image processing. NumPy is optional at import time, but several live preview filters/effects fall back or display a warning when it is absent. `find_ffmpeg()` searches beside the application, then imageio-ffmpeg, then PATH.

### Entry point and UI

The entry point creates `QApplication`, installs the cursor and notification controller, then constructs `Launcher`. The launcher opens a `ProjectManager` or an `Editor` for a selected project.

The editor is a Qt Widgets window with:

- A navigation rail and media/tool panel.
- A center preview using `QGraphicsScene` and `QGraphicsView`.
- An inspector using tab bars and stacked/scrollable pages.
- A custom-painted `Timeline` widget in a `QScrollArea`, plus a separate ruler.
- A `Project` model containing `Media` and `Clip` dataclasses. Clips share a flat list and are assigned a layer index and start/duration; audio and video are not separate model collections.

`ClipView` creates a graphics container per clip. Image/text/brush content uses pixmaps; video uses `QGraphicsVideoItem`; video and audio clips use `QMediaPlayer` and `QAudioOutput`. Filter/effect/custom-edit clips are layer objects whose settings are applied to lower visual clips. Transition relationships are stored on clips and rendered as clip metadata and overlay motion.

Useful source locations: entry/launcher `video_editor.py:10682` and `video_editor.py:10800`; model `video_editor.py:2346`, `video_editor.py:2361`, `video_editor.py:2431`; timeline `video_editor.py:2790`; preview effect `video_editor.py:4770`; clip preview/player setup `video_editor.py:4977`.

### Playback and preview pipeline

`Editor.toggle_play()` starts a 30 ms `QTimer`. `tick()` advances timeline time from a monotonic clock, updates the ruler/timeline/time label, then calls `sync()`.

`sync()` currently:

1. Iterates every project clip and calls `view_for()`. That creates a `ClipView` lazily, but because every clip is visited each tick, video/audio players are eventually created for every clip in the timeline.
2. Updates player playback rates, volume, play/pause state, and seek position. `drive()` corrects paused drift above 30 ms and playing drift above 400 ms, with a 400 ms throttle for playback corrections.
3. Updates transforms and transitions.
4. Iterates all visual clips again and calls `apply_color()`.
5. Synchronizes all selected-clip inspector widgets and repaints the viewport.

Playback references: timer/tick `video_editor.py:10179`; player drift correction `video_editor.py:10200`; full synchronization `video_editor.py:10222`; lazy view creation `video_editor.py:8370`; layer-effect discovery and preview setup `video_editor.py:9049`.

The preview video decoder is Qt Multimedia; the source does not select or configure its backend or hardware-decoding mode. `ColorEffect.draw()` obtains a device-coordinate source pixmap, converts it to RGBA, copies a region for each effect step, applies NumPy or QImage processing, composites the result, then draws it. This is a CPU-side image-processing path; source inspection does not establish which operations the Qt video backend accelerates.

### Timeline, tracks, clips, effects, and transitions

The timeline is a custom `QWidget` painter rather than one graphics item per clip. It supports clip movement/trimming, box selection, keyframe diamonds, snapping, transitions, and selected audio waveforms. `Timeline.paintEvent()` loops through all clips and then scans clips to determine each layer’s displayed kind. Helpers such as `row_height()`, `clip_at()`, and snapping also scan the model list.

Filters, effects, brush overlays, and custom edits are represented as clip kinds and stored in the same clip list. `apply_color()` builds the active lower-layer effect list for each visual clip. Export has a separate FFmpeg implementation in `Project.export_args()`; preview and export therefore contain parallel implementations of many image treatments.

### Import, FFmpeg, and export

`probe()` parses FFmpeg’s `-i` diagnostic text with regular expressions. `add_media()` probes each file; for video it synchronously extracts a thumbnail, and for audio it synchronously decodes an envelope waveform. `import_files()` and project loading call this serially.

Import/export references: probe `video_editor.py:772`; waveform `video_editor.py:7477`; media import `video_editor.py:7506`; FFmpeg graph construction `video_editor.py:2535`; still-frame path `video_editor.py:10285`; final export `video_editor.py:10462`.

FFmpeg calls for audio preview processing, compound clip rendering, MP3 extraction, noise reduction, and final video export use `QProcess` and do not block the UI while the child process runs. Final export builds a `filter_complex` graph in Python, adds an input for each clip, trims video in the graph, applies FPS/scale/effects, and composites visual layers in sequence. Default H.264 output uses `libx264`, `veryfast`, CRF 20, and `yuv420p`; WebM uses libvpx-vp9. No explicit hardware encoder selection is present.

Still-frame rendering calls the synchronous `run_hidden()` helper before displaying the preview dialog. Synthetic text and brush clips are rasterized to temporary PNG files synchronously before final export starts.

### Project persistence

Projects are JSON with `version: 1`. `read_project()` accepts the known app identifiers and rejects a version other than 1. `save_project()` serializes the model to a sibling `.tmp` file and atomically replaces the project file. Loading restores media paths and clips; missing source paths can be relocated by basename in the project directory. No editor autosave or rotating backup is present. The notification preference timer is not project autosave.

Persistence references: project reader `video_editor.py:938`; save `video_editor.py:6995`; load `video_editor.py:7032`; undo snapshot creation `video_editor.py:7659`.

### Asynchronous operations and threads

No explicit `QThread`, `QRunnable`, `QThreadPool`, Python `threading`, or `asyncio` worker appears in the source.

Asynchronous work is provided by `QProcess`:

- Audio-effect preview renders, debounced by a 450 ms `QTimer`.
- Compound-clip rendering.
- MP3 extraction.
- Background-noise processing, including a compatibility retry.
- Final video export.

The following work remains synchronous in the UI thread: FFmpeg probe, thumbnail extraction, audio waveform decode/aggregation, still-frame rendering, project JSON save/load, and preview image processing. Qt Multimedia may use its own internal threads, but those are not app-managed worker threads in this source.

## 2. Existing caches and data copying

### Caches already present

- `self.views`: one `ClipView` per current clip; removed clips are cleaned in `after_edit()`.
- `self.thumbs`, `self.media_reg`, and `Project.media`: keep thumbnails/media objects for the current session and undo restoration. `media_reg` is deliberately described in the code as retaining every media item imported for undo.
- `ClipView.color_key`: avoids rebuilding a graphics effect when the evaluated settings have not changed. It does not cache the processed pixels for a new video frame.
- A persistent denoised-audio cache keyed by source path, size, modification time, and processing version.
- A 450 ms pending-ID set for grouping audio preview work.
- `QMovie.CacheAll` for both pet GIFs and a small style/theme cursor cache.

There is no video proxy cache, decoded-frame cache, effect-output frame cache, waveform disk cache, or shared source decoder cache in the inspected source.

### Copy/allocation hotspots

- `ColorEffect.draw()` performs `toImage().convertToFormat()`, `img.copy(region)` for each step, and a separate QPainter composite for each processed piece.
- NumPy image functions convert RGB channels to float arrays, create intermediate masks/index arrays, allocate an output RGBA array, then call `QImage(...).copy()` to detach the result from temporary NumPy memory. This final detach protects lifetime correctness but adds a full-image copy.
- Several filter/effect steps return a new QImage, so a multi-step preview can allocate and copy the same frame repeatedly.
- Audio import captures the complete FFmpeg PCM output in `subprocess.run(stdout=PIPE)`, then copies it into an `array('f')`; the aggregation loop slices each 20-sample block.
- `record()` JSON-serializes the whole project per recorded change and compares the serialized string. It retains up to 200 snapshots.
- Keyframe dragging makes JSON-based deep copies of all keyframe groups at drag start and on movement.
- Preview of a project with many clips creates a separate Qt media player for each video/audio clip once `sync()` has visited it.

For scale reference only: an RGBA image at 3840×2160 is about 31.6 MiB; an RGB float32 array at that size is about 94.9 MiB before intermediate arrays. The actual `ColorEffect` source image is requested in device coordinates, so its dimensions depend on the preview surface and display scale; this is an allocation estimate, not a measured per-frame memory figure.

## 3. Identified bottlenecks, ordered by likely impact

| Priority | Source-backed finding | Likely impact | First response |
|---|---|---|---|
| P0 | `sync()` runs every 30 ms, loops all clips, then applies color to visual clips. `apply_color()` scans all clips to find active lower-layer effects for each visual clip. | High CPU and UI work as clip count grows; approximate O(N²) clip/effect discovery per tick in effect-heavy projects. | Build an active-clip set and per-layer effect index once per time update; skip unchanged transport/inspector writes. Measure before/after. |
| P0 | `view_for()` is called for every clip each tick; each video/audio `ClipView` creates its own `QMediaPlayer` and source. | Decoder/demuxer count and resident resources grow with timeline history, not just active overlaps. | Create player resources only for active/nearby clips; retain a bounded look-ahead pool. Preserve simultaneous layer playback. |
| P0 | `add_media()` synchronously probes, extracts thumbnails, and computes audio waveforms. Project load uses the same media path. | Long UI freezes during import/open, especially long audio waveform decode. | Move probe, thumbnail, and waveform jobs to workers/QProcess; add media rows as results complete and cancel safely on close. |
| P1 | `ColorEffect.draw()` and the NumPy effect functions allocate/copy several full image buffers per paint and per effect step. | Preview latency, allocations, garbage collection, and memory spikes increase with output size and stacked effects. | Instrument frame time and peak allocations; process at preview resolution; fuse steps and reduce intermediate QImage copies. |
| P1 | Timeline paint and helpers repeatedly scan the full clip list and do not first cull clips outside the visible time interval. | Scrolling/dragging/repainting gets slower with long, dense projects, even when only a small region is visible. | Compute the visible time range from the paint event; draw only intersecting clips and cache row kinds and waveform paths. |
| P1 | Undo compares and stores full JSON snapshots; the history limit is 200 snapshots rather than a byte budget. | Editing large projects can create serialization pauses and high memory use. | Replace full snapshots with model commands/deltas or bounded checkpoints; coalesce drag/slider edits transactionally. |
| P1 | Final export creates an FFmpeg input per clip and uses filter-graph `trim=start=...` for video source in-points. | Repeated excerpts from the same long source can duplicate inputs and decode from the beginning to reach later in-points. | Benchmark source reuse and accurate input seeking; keep frame-accurate trim tests. |
| P2 | Still-frame composition is run synchronously; export preparation rasterizes synthetic layers on the UI thread. | Short but potentially visible editor stalls for complex/high-resolution projects. | Use QProcess or a worker and show a cancellable busy state. |
| P2 | Media probing parses FFmpeg human-readable diagnostics with regex. | Import reliability and metadata accuracy can vary with FFmpeg output/stream edge cases. | Prefer machine-readable ffprobe output when available; retain a tested fallback for the bundled runtime. |
| P2 | Project save/load and complete project snapshots are synchronous. | Large projects can briefly block UI and there is no periodic recovery copy. | Measure first; later write snapshots asynchronously from immutable serialized data and add crash-recovery checkpoints without changing the project format. |

## 4. Python versus Rust migration plan

### Keep in Python / Qt

- Application startup, menus, dialogs, widgets, signals, accessibility, and all UI state.
- Project orchestration, clip editing commands, selection, save/load, and migration compatibility.
- FFmpeg process configuration, progress, cancellation, and error display.
- Qt Multimedia and Graphics View integration. Rust should not own or manipulate `QObject`, `QWidget`, `QPixmap`, `QMediaPlayer`, or the project file format.
- Scheduling, player lifetime, active clip selection, and frame display. These are structural Python/Qt issues and are not solved by rewriting kernels in Rust.

### Candidate Rust kernels, only after profiling

1. **Fused RGBA preview processing** used by `ColorEffect`: accept one contiguous frame buffer, dimensions/stride, and a batch of operations; return one output buffer. This may reduce Python dispatch and intermediate copies. Start with one deterministic effect and compare against the existing NumPy result. Keep Qt effect integration in Python.
2. **Audio RMS/envelope aggregation** currently performed by a Python loop after FFmpeg emits 1 kHz mono float samples. This is small, isolated, and easy to benchmark, but moving decoding off the UI thread is the larger fix.
3. **Timeline interval queries** only if real projects with hundreds/thousands of clips show query cost remains material after adding Python-side active/visible indexes. Batch interval queries across the FFI; do not make one Rust call per clip.

Do not port FFmpeg decoding/encoding, Qt object management, or the entire editor model to Rust. FFmpeg already performs the media codecs, and the current risks also include synchronous orchestration and repeated model scans.

### Proposed native package structure

```text
fclipper_native/                 # Python import/fallback facade
  __init__.py
rust/
  Cargo.toml                     # PyO3 extension crate
  src/
    lib.rs                       # Python module and batched APIs
    image.rs                     # contiguous RGBA kernels
    audio.rs                     # RMS/envelope reducer
    timeline.rs                  # optional interval queries
    buffers.rs                   # stride, format, and ownership validation
pyproject.toml                   # maturin build configuration
benchmarks/
  README.md                      # fixtures, scenarios, measurement protocol
  python_vs_rust.py              # later, after Python runtime is available
```

Keep the import facade able to fall back to the existing NumPy/Python implementation. A native function should accept a whole frame or batch of clips per call, release the GIL while doing CPU work where safe, validate buffer dimensions/stride, and avoid repeated Python↔Rust conversions. Maturin supports configuring mixed Python/Rust package layouts; PyO3 documents building Python extension modules. See the [PyO3 build and distribution guide](https://pyo3.rs/main/building-and-distribution.html) and [Maturin configuration guide](https://www.maturin.rs/config.html).

### GPU assessment

The source does not configure an FFmpeg hardware decoder/encoder, and preview uses Qt Multimedia without explicit backend selection. First record the Qt Multimedia backend, FFmpeg build capabilities, and device in the baseline. If effects remain the bottleneck, a GPU shader pass could be integrated behind the existing preview widget; Qt for Python exposes `QOpenGLWidget`, but Qt graphics effects are not supported on OpenGL-based widgets, so the rendering path would need a deliberate design rather than simply changing the current widget type. See [QOpenGLWidget](https://doc.qt.io/qtforpython-6/PySide6/QtOpenGLWidgets/QOpenGLWidget.html) and [QWidget graphics-effect limitations](https://doc.qt.io/qtforpython-6/PySide6/QtWidgets/QWidget.html).

GPU export can be evaluated separately through FFmpeg hardware encoders when the shipped FFmpeg build and user hardware support them. Keep software encoding as the compatibility fallback. Do not make GPU the first migration: hardware support varies and current Python-side update work is measurable and fixable first.

## 5. Dependencies

### Present in the build configuration

- `PySide6` — UI, Graphics View, and Qt Multimedia.
- `imageio-ffmpeg` — bundled FFmpeg executable fallback.
- `numpy` — live pixel-processing path; currently optional in source imports.
- `PyInstaller` — one-file Windows executable packaging.
- External `ffmpeg` can also be found beside the application or on PATH.

### Proposed for a Rust pilot

- Stable Rust toolchain (`rustc`, `cargo`) for development/builds.
- `maturin` as the Python/Rust build frontend.
- `pyo3` as the Rust/Python binding.
- No additional runtime crate is required for the first byte-buffer kernel. Add `rayon` only if benchmarks show useful parallel speedup without increasing frame latency or memory pressure. Use a Rust microbenchmark dependency such as Criterion only if a separate Rust benchmark target is needed.
- Python benchmark/test tooling can be added in the development environment later; none is present now.

The PyInstaller build must include the compiled Windows extension module and its runtime dependencies. Build the wheel/extension for the same Python architecture used by PyInstaller, then verify the packaged EXE. No package or build-system changes were made during this audit.

## 6. Prioritized implementation roadmap

### Phase 0 — establish a reproducible baseline

Record hardware/OS, Python/PySide6/Qt, FFmpeg version/build, codec/backend, project dimensions, and source media. Add lightweight timing counters around `tick/sync`, `apply_color`, `ColorEffect.draw`, timeline paint, import stages, seek-to-visible-frame, and export wall time. Track p50/p95/max latency, dropped/stale preview frames, CPU, peak working set, and export real-time factor.

Use fixed scenarios: a 1080p30 source with one video/audio pair; projects with 10/100/500 sequential clips; 1/4 active filter/effect overlays; a long audio file for waveform import; 1080p and 4K exports. A small video/audio fixture can be generated with a recorded FFmpeg build using:

```text
ffmpeg -f lavfi -i testsrc2=size=1920x1080:rate=30 -f lavfi -i sine=frequency=440:sample_rate=48000 -t 30 -c:v libx264 -preset ultrafast -crf 28 -c:a aac -shortest audit_1080p30.mp4
```

Record the FFmpeg version and hash the generated fixture so runs use identical input. Run cold-cache and warm-cache cases three times and report medians. The benchmark runner should write CSV/JSON and leave source projects untouched.

### Phase 1 — Python structural improvements

1. Make import pipeline asynchronous and report per-stage progress.
2. Limit Qt media players to active clips plus a small warm look-ahead set.
3. Build active clip and per-layer effect indexes once per tick; synchronize inspector widgets only when selected values change.
4. Cull timeline painting and cache row-kind/waveform geometry.
5. Replace snapshot-heavy undo with coalesced edits or a byte-bounded history.
6. Render still frames asynchronously and add cancellation.

These changes address identified orchestration bottlenecks before adding native dependencies.

### Phase 2 — Rust performance pilot

Implement one fused RGBA effect kernel behind the existing Python preview interface. Keep the current path as a fallback. Benchmark identical inputs at actual preview dimensions and 1080p/4K buffers. Adopt it only if it improves p95 processing time or peak allocations materially and passes image-parity checks. Then decide whether other effects or waveform reduction merit porting.

### Phase 3 — packaging and optional acceleration

Add maturin build steps and package the `.pyd` with PyInstaller. Test clean machines, supported Python architectures, missing-native-extension fallback, and repeated builds. Separately test supported FFmpeg hardware encoders and an optional GPU preview path. Keep GPU support optional until it is proven across the target Windows systems.

### Quality gates

- Project v1 round-trip and legacy project fixtures continue to load/save unchanged.
- Preview versus export image comparisons cover representative filters, effects, masks, color adjustments, and keyframes.
- Playback and seeking are checked with overlapping video/audio and transitions.
- Every performance change is compared against the same fixture and runtime build.
- No Rust migration is accepted based only on microbenchmarks if end-to-end playback/import/export does not improve.

## 7. Baseline performance report

### Static baseline measured from source

| Item | Source baseline |
|---|---:|
| Python source | 1 module; 519,686 bytes; 10,809 lines |
| Playback timer interval | 30 ms nominal (~33.3 timer callbacks/s; not a measured frame rate) |
| Audio preview debounce | 450 ms |
| Waveform envelope resolution | 50 values/s after 1 kHz mono decode and 20-sample RMS bins |
| Media thumbnail target | 120 px wide in FFmpeg video thumbnail path |
| Undo history | Up to 200 full serialized project snapshots |
| Maximum layer count | 32 |
| App-managed worker threads | 0 found in source |
| Async child-process tasks | QProcess-based audio preview, compound render, MP3, noise reduction, final export |

### Runtime measurements

| Metric | Baseline result |
|---|---|
| Playback FPS / dropped frames | Not measured |
| Preview effect p50/p95 latency | Not measured |
| Seek-to-first-correct-frame | Not measured |
| Video/audio import time by stage | Not measured |
| Project open/save time | Not measured |
| CPU while paused/playing | Not measured |
| Peak working set / memory per active player | Not measured |
| Export wall time / real-time factor | Not measured |
| UI stall duration | Not measured |

The command environment exposes only WindowsApps Python aliases, which fail to start, and the workspace contains no benchmark project or fixed media fixture. I therefore did not claim dynamic performance numbers or run the editor as part of this audit. The Phase 0 protocol above is the reproducible baseline to execute on the actual build machine.

## Recommended first migration

After Phase 0 and the Python scheduling fixes, use the **fused preview RGBA processing path behind `ColorEffect.draw()`** as the first Rust pilot. It is the clearest CPU-heavy pixel path and can take one frame buffer plus a batch of operations per FFI call. Keep the current NumPy implementation as fallback and compare visual parity and end-to-end p95 preview latency. Do not port all effects until that pilot demonstrates a measurable gain.

If early benchmark results show import freezes dominate instead, fix import scheduling in Python first; porting waveform math alone will not remove the synchronous FFmpeg decode from the UI thread.
