# llamacpp: llama-cpp-python with PrismML's llama.cpp

*Deutsch: [README.de.md](README.de.md)*

A wheel of [llama-cpp-python](https://github.com/abetlen/llama-cpp-python) whose
libraries come from [PrismML's llama.cpp](https://github.com/PrismML-Eng/llama.cpp)
(release `prism-b12397-30256a2`). Only PrismML's fork computes the quantisation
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
| 3 | Build 2: three patches from upstream llama.cpp on top of `quelle/`, more wheel parameters | `llamacpp-ba8becb-b2-windows`, `-linux`, `-macos` |
| 4 | New PrismML state of 2026-12-24, same patches; several instances share one model (`modell_von`) | `llamacpp-30256a2-b1-windows`, `-linux`, `-macos` |
| 5 | Build 2 of the same state: safer library lookup in the binding, stricter structure check, provenance | `llamacpp-30256a2-b2-windows`, `-linux`, `-macos` |

## Patches on top of quelle/

`quelle/` is PrismML's state, unchanged. Before the CMake run, `bau.py --packen`
copies it and applies the patches in [`patches/`](patches) with `git apply`.
Each patch names its upstream commit in its header, and what had to be adapted
to PrismML's code.

| Patch | Upstream llama.cpp | What |
|---|---|---|
| `01-qwen4-vokabel.patch` | `74e7f44` | knows the `qwen4` pre-tokenizer (`ignore_merges`): Qwen4 loads without `--override-kv tokenizer.ggml.pre=str:qwen35`; `reasoning_effort: "off"` turns thinking off like `"none"` |
| `02-ple-shards.patch` | `5f490d7` | `--ple <file>` (alias `--shard`): further GGUF files from any place, loaded after the model, for example a per-layer embedding table instead of the numbered second split |
| `03-mtp-hnorm.patch` | `0a06981` | normalises the hidden input of Qwen4's MTP head over the full `hc*n_embd` width (better acceptance from the second draft token on) |

Example: DASLab's Qwen4 with the n-gram table as a file of its own. The
numbered second split may be missing:

```
llama-server -m Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-00001-of-00002.gguf --ple ngram/Qwen4-35B-A3B-ngram-Q8_0.gguf
```

The wheel gets the matching parameters (see Changes to the binding).
[`pruefen/tokenizer.py`](pruefen/tokenizer.py) checks the tokenizer against
the model's `tokenizer.json`: every vocabulary entry that is one
pre-tokenizer piece on its own must become its own ID. Build 1 with the
override differed for 201 entries.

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

Wheel name: `llama_cpp_python-0.3.38+prism.b12397.30256a2.<kind>.b<build>-py3-none-<platform>.whl`,
`<kind>` is `cu128` (step 1 on Windows: `cu124`), `cpu`, `vulkan` or `metal`. The Python tag is
`py3-none` because the binding loads the libraries via ctypes.

## Installing the wheel on its own

```
pip install llama_cpp_python-0.3.38+prism.b12397.30256a2.cpu.b2-py3-none-win_amd64.whl
```

pip installs the dependencies as usual: `typing-extensions`, `numpy`,
`diskcache`, `jinja2`. The CUDA wheels need the CUDA 12 runtime (cudart,
cuBLAS), which is **not** in the wheel. Simplest: install the CUDA toolkit;
its `bin` folder is on the `PATH` and ggml finds the runtime there.

The `cuda` extra installs the runtime from pip
(`nvidia-cuda-runtime-cu12`, `nvidia-cublas-cu12`):

```
pip install "llama_cpp_python-0.3.38+prism.b12397.30256a2.cu128.b2-py3-none-win_amd64.whl[cuda]"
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
   `llama.h` prints `sizeof`, `offsetof` and field types of every bound struct,
   the value of every constant and the prototype of every bound function; the
   build compares them with what the ctypes binding assumes. A single shifted field would load fine and then read every
   parameter behind it wrong.
2. **Integrity**: every entry is read in full (CRC-32), compared with
   `RECORD`, no symlinks, name and metadata agree. Background: the upstream
   Metal wheels 0.3.29 and 0.3.31 to 0.3.35 were published with broken
   checksums, and pip aborts with `BadZipFile: Bad CRC-32`.
3. **venv probe**: fresh venv, `pip install` with the dependencies from PyPI,
   a self-test that reads the library's default parameters back through the
   binding, and (where the runner can compute) a fixed question to
   Ternary-Bonsai-2-4B (PQ2_0) that must be answered correctly. "Loading is
   not computing." Since `ba8becb-b2` the model is loaded with `n_cpu_moe` and
   `tensor_overrides`, and `special_ausgeben` must put the end token into the
   text. Since `30256a2-b1` a second instance with `modell_von` must use the
   same weights and give the same answer.
4. **Start probe** (own build): the server archive is unpacked,
   `llama-server --version` must start and report PrismML's state
   (`build 12397, commit 30256a2`). On Linux no library may require more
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

**`30256a2-b1` against `ba8becb-b2`**, so far only `win-cuda` on the
RTX 5070 Ti, answers in t/s:

| Path | Model | `ba8becb-b2` | `30256a2-b1` |
|---|---|---|---|
| Wheel | Ternary-Bonsai-2-4B | 230 | 262 |
| Wheel | Ternary-Bonsai-2-9B | 162 | 182 |
| Wheel | Qwen3.5-9B Q3_K_M | 115 | 126 |
| Wheel | Ternary-Bonsai-2.5-27B | 72 | 75 |
| Server with MTP | Ternary-Bonsai-2.5-27B | 100 | 101 |
| Server with MTP | Qwen4-35B-A3B IQ2_S | 134 | 131 |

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
- The wheel does not load an MTP head: speculative decoding with Qwen4's MTP
  is `llama-server`'s job.

## Differences from llama-cpp-python

For everyone who uses the wheel instead of the regular llama-cpp-python 0.3.38.
It has the same name and replaces an installed one; both in one environment do
not work.

**Missing**, because PrismML's `llama.h` does not have it:

- In `llama_cpp.mtmd_cpp`, 20 functions, mostly for speech output, voices and
  media metadata (`mtmd_gen_audio_g2p`, `mtmd_helper_get_media_meta`,
  `mtmd_helper_resampler_*` ...), with their fields and constants. Images work
  since `30256a2-b2`, through the vision chat handlers (`MTMDChatHandler` ...)
  as well; before, the whole module was missing.
- `llama_cpp.llama_cpp_ext`.
- The functions for NextN (`llama_*_nextn*`, `llama_set_ctx_state_src`,
  `llama_get_ctx_other`), DFlash (`llama_model_dflash_*`,
  `llama_model_target_layer_ids*`, `LLAMA_DFLASH_VARIANT_*`), per-layer inputs
  (`llama_*_embeddings_layer_inp*`), `llama_*embd*_row` and
  `llama_model_meta_arr_*`.
- The context parameter field `moe_cache_cpu_share`.

**Different:**

- The C++ part is PrismML's fork with [three patches](#patches-on-top-of-quelle).
  One of them changes `llama_model_load_from_splits`: additional files after
  the numbered splits are allowed. `ple_path` relies on it.
- The numeric values of some `GGML_TYPE_*` and `LLAMA_FTYPE_*` and the layout
  of two structs follow PrismML. Your own ctypes code against upstream's
  `llama.h` does not fit.
- On Windows, since `30256a2-b2` the binding looks for its DLLs only in the
  wheel, in the folders given to `os.add_dll_directory` and in the system, and
  it no longer changes `PATH`. Before, a `ggml.dll` in the working directory
  won. ggml itself still looks for the CUDA runtime in `PATH`; in the wheel's
  folder `llama_cpp/lib` it is found as well.
- A second, foreign copy of ggml in the same process (another package with its
  own `ggml.dll` or `libggml.so.0`) remains a risk: the system hands out
  libraries of the same name only once. If you cannot rule that out, run
  `llama-server` as a separate process.

## Changes to the binding

The Python part of llama-cpp-python 0.3.38 (commit `12b4de4`) is copied
unchanged into [`bindung/`](bindung); [`bindung.patch`](bindung.patch) adapts
it to PrismML's `llama.h`:

- PrismML's quantisation types (`LLAMA_FTYPE_MOSTLY_PQ2_0` and others,
  `GGML_TYPE_COUNT = 146`); `F8_E4M3` and the DFlash enum do not exist there.
- The changed structs `llama_model_params` (`dspark_head_source` first) and
  `llama_context_params` (`defrag_thold`, `path_kv_mean_center`,
  `n_kv_vram_cells`).
- Functions PrismML's `llama.h` lacks are not bound (otherwise `import
  llama_cpp` already fails).
- Fixes that are older than PrismML: `LLAMA_SESSION_VERSION` 11,
  `LLAMA_STATE_SEQ_VERSION` 4, `llama_opt_params.optimizer_type`.
- Backends are loaded on import: the libraries are built with
  `GGML_BACKEND_DL`, so CPU variants, CUDA, Metal and Vulkan are separate
  libraries that ggml loads only when asked. Without this every model fails
  with "no backends are loaded". Since `30256a2-b2` the binding asks the copy of
  ggml that `libllama` has already loaded; before, a set `LD_LIBRARY_PATH`
  could lead to two copies.
- Since `30256a2-b2` the multimodal binding (`mtmd_cpp.py`) is included,
  following PrismML's `mtmd.h`: without the 20 functions it lacks, and with its
  structs. Tested with images on Ternary-Bonsai-2.5-27B with its mmproj
  (Windows, CUDA); audio and video are untested.
- Since `30256a2-b2` all libraries in the wheel keep the name from the build on
  Linux and macOS (`libllama.so.0`, `libllama.0.dylib`), and the binding looks
  for that name too: `libmtmd` asks for `libllama` under exactly this name.
- Since `ba8becb-b2`, `Llama(...)` takes:
  - `n_cpu_moe=N`: the MoE experts of the first N layers stay in host memory
    (like `--n-cpu-moe`); below 0 is an error, as at the server;
  - `tensor_overrides=[(regex, "CPU")]`: like `-ot regex=CPU`, host memory
    is the only target;
  - `lazy_mode` 0/1/2 (`llama_lazy_mode`), `None` keeps the library default;
  - `moe_cache_mib`: device cache for the experts kept in host memory
    (`--moe-cache-mib`), not below 0;
  - `ple_path`: like `--ple`, loaded via `llama_model_load_from_splits`;
  - `special_ausgeben=True`: completions detokenize special tokens. Qwen4's
    `<think>` and `</think>` are control tokens; without this, `</think>`
    silently disappears from the text and the reasoning can no longer be
    told apart from the answer. An explicit `detokenize(..., special=...)`
    still wins.
- Since `30256a2-b1`, `Llama(...)` also takes `modell_von=<instance>`: the new
  instance uses the weights of the given one (same file, otherwise
  `ValueError`) and only creates its own context. The model parameters
  (`n_gpu_layers` etc.) are taken over, passed ones are ignored (since
  `30256a2-b2` with a warning if they are neither the default nor the value of the
  shared model); context,
  chat and output parameters are up to the caller. Several instances may compute at the
  same time; the model is freed with the last one. An
  instance copied with `pickle` loads its own weights. With a context of 8192
  tokens, one more instance of Ternary-Bonsai-2-9B costs 888 instead of
  2992 MiB, of Ternary-Bonsai-2-4B 918 instead of 1954 MiB.
- Pieces longer than 32 bytes: `llama_token_to_piece` reports the size it
  needs; the binding now calls it again with a buffer that large. Before,
  such a token (a long special token of some model) vanished from the text
  without a word, and `token_to_piece` returned the whole 32-byte buffer.

## Building it yourself

```
python llamacpp/bau.py --strukturen --bau build/pruef
python llamacpp/bau.py --rad --herkunft prism --variante win-cpu --lib <folder with llama.dll> --aus dist
python llamacpp/bau.py --venv-probe dist/llama_cpp_python-...whl --modell Ternary-Bonsai-2-4B-PQ2_0.gguf
python llamacpp/bau.py --packen --variante win-cpu --bau build/win-cpu --aus dist
python llamacpp/bau.py --startprobe build/probe --variante win-cpu --aus dist
```

`--packen` is the own build: structure check, patched copy of `quelle/` (keeping the time stamps; if the patches differ from the last build in the same `--bau`, that folder is emptied first, so nothing stale survives), CMake run with Ninja, server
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
