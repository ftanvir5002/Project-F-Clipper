# Optional Rust engine bridge

F-Clipper keeps its current Python/PySide6 interface and media pipeline. This
crate adds a small optional PyO3 extension for interop experiments; it does not
replace or process video, audio, effects, or timeline data. If `_native` is not
installed, the Python `Engine` facade remains usable and runs its diagnostic
benchmark in Python. End users do not need Rust installed.

## Development setup (Windows)

1. Install the stable Rust toolchain with [rustup](https://rust-lang.org/tools/install/).
2. Install the Visual Studio C++ Build Tools workload (MSVC and Windows SDK),
   which Rust needs for native Windows builds.
3. Install Python 3.10 or newer and create/activate a virtual environment.
4. From the project root, install the build helper:

   ```powershell
   python -m pip install -r requirements-dev.txt
   ```

5. Build and install the extension into the active environment:

   ```powershell
   maturin develop --release
   ```

Run this in the Visual Studio **x64 Native Tools Command Prompt** (or a shell
where `VsDevCmd.bat` has initialized the MSVC and Windows SDK environment).

`maturin develop` reads the root `pyproject.toml`. The PyO3 `abi3-py310`
configuration produces an extension compatible with Python 3.10 and newer.

## Build and verify

```powershell
cargo test --manifest-path rust/Cargo.toml
python -m unittest discover -s tests -v
python -c "from fclipper_engine import Engine; e=Engine(); print(e.is_available(), e.get_version(), e.run_benchmark())"
```

To create a wheel instead of installing it into the active environment:

```powershell
maturin build --release --manifest-path rust/Cargo.toml --out target/wheels
```

The tests exercise native calls whenever the extension is built, and always
exercise the pure-Python fallback and native-error fallback. Invalid benchmark
arguments are rejected before dispatch. Rust operations are wrapped in
`catch_unwind`; a caught panic is returned to Python as a `RuntimeError`.

## Application build

Run `build_exe.bat` as usual. If `cargo` is available, the script initializes
the latest installed MSVC developer environment, builds the wheel, stages it
in the temporary build directory, and asks PyInstaller to bundle it. If Rust or the
native build prerequisites are missing, it builds the normal Python-only
application. The existing EXE is not modified by source edits; run the build
script when you want a new executable.

The facade API is intentionally small:

```python
from fclipper_engine import Engine

engine = Engine()
engine.is_available()
engine.get_version()
engine.run_benchmark()
```

`run_benchmark()` is a bridge smoke benchmark only. No video-processing code
has been migrated.
