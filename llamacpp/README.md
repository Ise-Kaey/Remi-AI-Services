# llamacpp: llama-cpp-python with PrismML's llama.cpp

*Deutsch: [README.de.md](README.de.md)*

A wheel of [llama-cpp-python](https://github.com/abetlen/llama-cpp-python) whose
libraries come from [PrismML's llama.cpp](https://github.com/PrismML-Eng/llama.cpp)
(release `prism-b12303-ba8becb`). Only PrismML's fork computes the quantisation
types of the Bonsai models (PQ2_0, PTQ1_0, PQ1_0) correctly. Upstream llama.cpp
either does not know them or loads them and produces word salad without a
warning.

The own build (step 2) delivers `llama-server` and the wheel for each variant
from ONE CMake run: both carry byte-identical libraries.

## Status

| Step | What | Releases |
|---|---|---|
| 1 | Wheels from PrismML's finished release packages plus the patched binding: measurement wheels (build 0) | none, only artifacts of the workflow run |
| 2 | Own CMake build from [`quelle/`](quelle), server archive and wheel from one build | `llamacpp-ba8becb-b1-windows`, `-linux`, `-macos` |

## Variants

| Variant | Computes on | Wheel platform |
|---|---|---|
| `win-cuda` | NVIDIA (CUDA 12.8; step 1: 12.4), CPU | `win_amd64` |
| `win-cpu` | CPU (all x86 variants, the matching one is picked at start), Vulkan | `win_amd64` |
| `linux-cuda` | NVIDIA (CUDA 12.8), CPU | `manylinux_2_28_x86_64` (step 1: `manylinux_2_34`) |
| `linux-cpu` | CPU, Vulkan | `manylinux_2_28_x86_64` (step 1: `manylinux_2_34`) |
| `macos-arm64` | Metal, CPU | `macosx_14_0_arm64` |
| `win-vulkan`, `linux-vulkan` | Vulkan, step 1 only: measurement wheels that put Vulkan into the CPU variants | as above |

The CUDA variants are compiled for Pascal (GTX 10xx) through Blackwell (RTX
50xx): native code for `sm_61`, `sm_75`, `sm_86`, `sm_89` and `sm_120a`, plus
PTX for `compute_75` and `compute_80`.

Vulkan in the CPU variants: ggml loads the backend only when a Vulkan driver
is present; otherwise the CPU computes. Measurements below.

Server archive: `llamacpp-<commit7>-b<bau>-<variant>.zip` (Windows) or
`.tar.gz`, flat: `llama-server`, the libraries (the same as in the wheel, plus
`llama-common` and `llama-server-impl`), the MSVC runtime on Windows,
`libgomp` on Linux, `LICENSE-*`, `HINWEIS.txt` and `.manifest.json` with the
checksum of every file. No symbolic links.

Wheel name: `llama_cpp_python-0.3.38+prism.b12303.ba8becb.<kind>.b<build>-py3-none-<platform>.whl`,
`<kind>` is `cu128` (step 1 on Windows: `cu124`), `cpu`, `vulkan` or `metal`. The Python tag is
`py3-none` because the binding loads the libraries via ctypes.

## Installing the wheel on its own

```
pip install llama_cpp_python-0.3.38+prism.b12303.ba8becb.cpu.b1-py3-none-win_amd64.whl
```

pip installs the dependencies as usual: `typing-extensions`, `numpy`,
`diskcache`, `jinja2`. The CUDA wheels need the CUDA 12 runtime (cudart,
cuBLAS), which is **not** in the wheel. Simplest: install the CUDA toolkit;
its `bin` folder is on the `PATH` and ggml finds the runtime there.

The `cuda` extra installs the runtime from pip
(`nvidia-cuda-runtime-cu12`, `nvidia-cublas-cu12`):

```
pip install "llama_cpp_python-0.3.38+prism.b12303.ba8becb.cu128.b1-py3-none-win_amd64.whl[cuda]"
```

These packages put the libraries under `site-packages/nvidia/*/bin` (Windows)
or `.../lib` (Linux), where nobody searches for them. Add those folders to
`PATH` (Windows) or `LD_LIBRARY_PATH` (Linux) before starting Python.
Otherwise the CUDA backend does not load, and **ggml stays silent about it**:
the model then runs on the CPU. `llama_cpp.llama_supports_gpu_offload()`
tells whether a GPU is in use.

Minimum systems: Windows 10 x64 with the Microsoft Visual C++ 2015-2022
runtime; Linux x64 with glibc 2.28 (Debian 11, RHEL 8; the build runs in the
`manylinux_2_28` container, step 1 needed 2.34); macOS 14 on Apple Silicon. CUDA needs an NVIDIA driver for
CUDA 12.

## What the build checks

No wheel leaves the build unchecked:

1. **Structure check**: a small C++ program compiled against PrismML's
   `llama.h` prints `sizeof`/`offsetof` of every bound struct and the value of
   every constant; the build compares them with what the ctypes binding
   assumes. A single shifted field would load fine and then read every
   parameter behind it wrong.
2. **Integrity**: every entry is read in full (CRC-32), compared with
   `RECORD`, no symlinks, name and metadata agree. Background: the upstream
   Metal wheels 0.3.29 and 0.3.31 to 0.3.35 were published with broken
   checksums, and pip aborts with `BadZipFile: Bad CRC-32`.
3. **venv probe**: fresh venv, `pip install` with the dependencies from PyPI,
   a self-test that reads the library's default parameters back through the
   binding, and (where the runner can compute) a fixed question to
   Ternary-Bonsai-2-4B (PQ2_0) that must be answered correctly. "Loading is
   not computing."
4. **Start probe** (own build): the server archive is unpacked,
   `llama-server --version` must start and report PrismML's state
   (`build 12303, commit ba8becb`). On Linux no library may require more
   than glibc 2.28 or take anything from the system except glibc, the C++
   runtime, CUDA (cuda) and libvulkan (cpu).

## Measured

Before publishing `b1`, on real hardware, for each variant the wheel
([`pruefen/messung.py`](pruefen/messung.py): four fixed questions, five times
each) and the `llama-server` from the archive (one fixed question and a
counting prompt over 111 tokens, after a warm-up request). Models:
Ternary-Bonsai-8B (Bonsai 1), Ternary-Bonsai-2-4B, Ternary-Bonsai-2.5-27B (all
PQ2_0) and Qwen2.5-7B-Instruct Q3_K_M.

| Variant | Machine | Devices | Wheel | Server | Server speed in t/s (8B / 2-4B / 27B / Qwen2.5) |
|---|---|---|---|---|---|
| `win-cuda` | RTX 5070 Ti | CUDA0, all layers | 4 × 20/20 | 4/4 | 202 / 283 / 73 / 150 |
| `win-cpu` | RTX 5070 Ti | Vulkan0, all layers | 4 × 20/20 | 4/4 | 175 / 202 / –¹ / 128 |
| `linux-cuda` | RTX 5070 Ti, WSL2 | CUDA0, all layers | 4 × 20/20 | 4/4 | 223 / 238 / –¹ / 152 |
| `macos-arm64` | Mac mini M4 Pro | MTL0, all layers | 4 × 20/20 | 4/4 | 66 / 86 / 20 / 32 |
| `linux-cpu` | VirtualBox VM | CPU | correct | correct (2-4B) | not rated in the VM |

¹ Measured with the full training context close to the VRAM limit, not
meaningful (see Known limits); `win-cuda` with `-c 8192`: 73 t/s.

**Against PrismML's own server** (the same `ba8becb`, PrismML's win-cuda
package with CUDA 12.4), same card, 15 fixed extraction tasks from Remi AI:
identical results for all six candidates (one of 90 raw answers differs in
wording, not in its rating). Speed equal or 2–5 % faster, with one exception
(below).

## Known limits

- **Qwen3.5-9B (Q3_K_M) with an MTP draft and 4 slots** is about 11 % slower
  on an RTX 5070 Ti than PrismML's CUDA 12.4 package (136 vs. 153 t/s, the
  same in two series); without a draft it is just as fast. The cause is open,
  for example a different kernel path with native `sm_120a` compared with
  PrismML's PTX for `compute_90`.
- **`llama-server` without `-c`** allocates the full training context (Bonsai
  2: 262144 tokens) and shrinks it only to fit into VRAM. Without a GPU it all
  ends up in RAM. Set `-c` for real use.
- `llama-server` prints the line `offloaded N/N layers to GPU` only from `-lv 4`
  on; `--list-devices` lists the devices.

## Changes to the binding

The Python part of llama-cpp-python 0.3.38 (commit `12b4de4`) is copied
unchanged into [`bindung/`](bindung); [`bindung.patch`](bindung.patch) adapts
it to PrismML's `llama.h`:

- PrismML's quantisation types (`LLAMA_FTYPE_MOSTLY_PQ2_0` and others,
  `GGML_TYPE_COUNT = 146`); `F8_E4M3` and the DFlash enum do not exist there.
- The changed structs `llama_model_params` (`dspark_head_source` first) and
  `llama_context_params` (`defrag_thold`, `path_kv_mean_center`).
- Functions PrismML's `llama.h` lacks are not bound (otherwise `import
  llama_cpp` already fails).
- Fixes that are older than PrismML: `LLAMA_SESSION_VERSION` 11,
  `LLAMA_STATE_SEQ_VERSION` 4, `llama_opt_params.optimizer_type`.
- Backends are loaded on import: the libraries are built with
  `GGML_BACKEND_DL`, so CPU variants, CUDA, Metal and Vulkan are separate
  libraries that ggml loads only when asked. Without this every model fails
  with "no backends are loaded".
- The multimodal binding (`mtmd_cpp.py`) is left out; PrismML's `mtmd.h` lacks
  20 of its functions. `libmtmd` itself is still in the wheel.

## Building it yourself

```
python llamacpp/bau.py --strukturen --bau build/pruef
python llamacpp/bau.py --rad --herkunft prism --variante win-cpu --lib <folder with llama.dll> --aus dist
python llamacpp/bau.py --venv-probe dist/llama_cpp_python-...whl --modell Ternary-Bonsai-2-4B-PQ2_0.gguf
python llamacpp/bau.py --packen --variante win-cpu --bau build/win-cpu --aus dist
python llamacpp/bau.py --startprobe build/probe --variante win-cpu --aus dist
```

`--packen` is the own build: structure check, CMake run with Ninja, server
archive and wheel. Needs CMake, Ninja and the compiler, the CUDA Toolkit 12.8
for `cuda`, and `glslc` plus the SPIRV headers (Vulkan SDK) for Vulkan in
`win-cpu`/`linux-cpu`. The `manylinux_2_28` container has no `glslc`
package; the workflow builds it there from shaderc, pinned by commit, together
with the Vulkan and SPIRV headers of SDK 1.4.313.

The `llamacpp` workflow takes `system`, `herkunft` (`prism` for the step-1
measurement wheels, `eigen` for the own build), `veroeffentlichen` and
`variante`. With `variante` it builds a single variant, for example to repeat a
red job on a new commit; only the full selection is published, because a
release per system is never replaced.

The structure check needs a C++ compiler (on Windows inside `vcvars64`).
`--erneuern` fetches the source copies again (needs git).
[`pruefen/messung.py`](pruefen/messung.py) measures correctness and speed on
real hardware (`--gpu-schichten 99`).

## Licenses

- **llama-cpp-python**: Andrei Betlen and contributors, MIT
  (`llama_cpp/lib/LICENSE-llama-cpp-python` in the wheel)
- **llama.cpp** and **ggml**: the ggml authors, MIT; fork by PrismML
  (`llama_cpp/lib/LICENSE-llama.cpp`)
- **Ternary-Bonsai-2** models: PrismML. They are **not** part of the wheel.

`llama_cpp/lib/HINWEIS.txt` in every wheel names source, commits and variant.
