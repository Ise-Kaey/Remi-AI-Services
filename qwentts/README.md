# qwentts: tts-server and qwen-tts

Local Qwen3-TTS text-to-speech from
[ServeurpersoCom/qwentts.cpp](https://github.com/ServeurpersoCom/qwentts.cpp),
a C++17/GGML port of Qwen3-TTS 12 Hz. It needs no PyTorch and no Python.
Upstream does not publish binaries (qwentts.cpp issue #46), so this repository
builds them.

*Deutsch: [README.de.md](README.de.md)*

## Pinned source

| | |
|---|---|
| qwentts.cpp | `2edb35f87b709a070b2d5379f77e5c52a1daa585` |
| ggml (submodule, fork [ServeurpersoCom/ggml](https://github.com/ServeurpersoCom/ggml)) | `ef4555b7aede4467a5de803b103615e0a5f30dd8` |
| copy in this repository | [`quelle/`](quelle), byte-identical to both commits, without `.git` |

Changes to the copy would be listed here. There are none so far.

## Packages

| Release tag | Asset | Backend |
|---|---|---|
| `qwentts-2edb35f-b3-windows` | `qwentts-2edb35f-b3-win-cuda12-x64.zip` | CUDA 12.8 |
| | `qwentts-2edb35f-b3-win-cpu-x64.zip` | CPU + Vulkan |
| `qwentts-2edb35f-b3-linux` | `qwentts-2edb35f-b3-linux-cuda12-x64.tar.gz` | CUDA 12.8 |
| | `qwentts-2edb35f-b3-linux-cpu-x64.tar.gz` | CPU + Vulkan |
| `qwentts-2edb35f-b3-macos` | `qwentts-2edb35f-b3-macos-arm64.tar.gz` | Metal (Apple Silicon) |

**Use b3 (b2 without Vulkan), not the first build**
(`qwentts-2edb35f-windows|linux|macos`, without a build number). That one was tuned to the CPU of the build machine: on Linux it
stops with "Illegal instruction" on any CPU without AVX-512, which includes
Intel desktop chips from the 12th generation on. It also lacked `libgomp` on
Linux. It stays published, because published tags are never replaced.

The tags show up under Releases once the `qwentts` workflow has published them.

- **CPU (x86)**: built with `GGML_BACKEND_DL` and `GGML_CPU_ALL_VARIANTS`.
  Every Windows and Linux package carries the CPU part of ggml in several
  variants (`ggml-cpu-x64` up to AVX-512 and, on Linux, AMX), and ggml loads
  the one that fits at start. Nothing is tuned to the build machine
  (`GGML_NATIVE=OFF`).
- **CUDA**: architectures `61-real;75-virtual;80-virtual;86-real;89-real;120a-real`,
  which covers Pascal through Blackwell. The packages do **not** contain cudart
  or cuBLAS: you need a CUDA 12 runtime (`cudart64_12`, `cublas64_12`,
  `cublasLt64_12` on Windows) on the library path. One way is the pip packages
  `nvidia-cuda-runtime-cu12` and `nvidia-cublas-cu12`. CUDA is a loadable
  backend: without the runtime, `tts-server` still starts but computes on the
  CPU. The log tells which (`found 1 CUDA devices`).
- **Windows** packages include the MSVC runtime (`msvcp140`, `vcomp140`,
  `vcruntime140`, `vcruntime140_1`).
- **Linux** is built on Ubuntu 22.04 (glibc 2.35), with libraries found next to
  the binaries (`RPATH $ORIGIN`). The packages include `libgomp.so.1` (GCC's
  OpenMP runtime, GPLv3 with the GCC Runtime Library Exception, license as
  `LICENSE-libgomp`), which a minimal Ubuntu Server lacks. From the system they
  need only glibc and the C++ runtime; the build checks that with `readelf`.
- **macOS** is built on macOS 26 for arm64 and targets macOS 14 or newer
  (`CMAKE_OSX_DEPLOYMENT_TARGET=14.0`, `RPATH @loader_path`), for the M1 and
  up (`GGML_NATIVE=OFF`). Intel Macs are not built.
- **Vulkan** (since b3) is in the CPU packages for Windows and Linux: with a
  Vulkan driver an AMD or Intel GPU computes, otherwise the CPU. The loader
  (`libvulkan.so.1`) comes from the system. No ROCm builds.

## What it can do

From the source at this commit (`tools/tts-server.cpp`, `src/tts-server.h`,
`tools/qwen-tts.cpp`):

**tts-server** (OpenAI-compatible HTTP):

- `POST /v1/audio/speech`: `input`, `voice`, `response_format` `pcm` (s16le,
  24 kHz, mono, streamed while it is generated) or `wav` (one file),
  `language` per request, and optional `seed`, `max_new_tokens`, `temperature`,
  `top_k`, `top_p`, `repetition_penalty`.
- `GET` / `POST /v1/audio/voices` and `DELETE /v1/audio/voices/{name}`: voice
  registry. Clone from a WAV (base64), either x-vector only or in-context with
  its transcript (`ref_text`), or from `.spk` / `.rvq` latents. Registering the
  same name again replaces the voice. Voices live in memory only.
- `GET /v1/models`, `GET /health`.
- Options: `--model --codec --host --port --alias --lang --device --max-batch
  --codec-chunk-dur --no-fa`.

**qwen-tts** (command line, text to WAV): voice cloning (`--ref-wav`,
`--ref-text`, `--ref-spk`, `--ref-rvq`), named speakers (`--speaker`), voice
design (`--instruct`), sampling options and `--seed`.

**Models** (GGUF, not included, for example from
[Serveurperso/Qwen3-TTS-GGUF](https://huggingface.co/Serveurperso/Qwen3-TTS-GGUF)):
Base 0.6B and 1.7B (cloning), CustomVoice (named speakers), VoiceDesign (1.7B
only), plus the 12 Hz tokenizer as `--codec`. 11 languages with Mandarin dialects.

## Running it on its own

```
tts-server --model qwen-talker-1.7b-base-Q8_0.gguf \
    --codec qwen-tokenizer-12hz-Q8_0.gguf \
    --host 127.0.0.1 --port 8082 --no-fa
```

Then register a voice and speak:

```
curl -X POST localhost:8082/v1/audio/voices -H "Content-Type: application/json" \
    -d "{\"name\":\"mine\",\"wav_b64\":\"$(base64 -w0 ref.wav)\",\"ref_text\":\"...\"}"
curl -X POST localhost:8082/v1/audio/speech -H "Content-Type: application/json" \
    -d '{"input":"Hello.","voice":"mine","response_format":"wav"}' -o out.wav
```

## Known limits

- **Always pass `--no-fa` with CUDA.** With flash attention and CUDA graphs
  together, the model does not find the end of a sentence at this commit: it
  runs to the maximum length or stops far too early. `GGML_CUDA_DISABLE_GRAPHS=1`
  fixes it as well, but `--no-fa` is faster.
- `speed` is accepted and ignored (noted in the source, confirmed by measurement).
- Registered voices are lost when the server restarts.

## Measured

RTX 5070 Ti, Windows, local CUDA build of this commit, Q8_0, cloned voice, `--no-fa`:

| Model | First audio over HTTP | Real-time factor | VRAM |
|---|---|---|---|
| 1.7B Base | 20–26 ms | 7–9× | about 3.7 GB |
| 0.6B Base | 18–30 ms | n/a | about 2.8 GB |

The next sentence after an aborted request starts after 70–80 ms. A 9 s
reference clip is enough. A 51 s clip raised first audio from 24 to 55 ms and
VRAM by 1.1 GB.

## Building

```
python qwentts/bau.py --variante win-cuda12-x64 --bau build --packen     # inside vcvars64
python qwentts/bau.py --variante linux-cpu-x64 --bau build --packen
python qwentts/bau.py --variante linux-cpu-x64 --installieren probe      # unpack the archive
```

Needs CMake, Ninja, a C++17 compiler and, for CUDA, the CUDA 12.8 toolkit. To
move to a new upstream state, change `QUELLE_COMMIT` and `GGML_COMMIT` in
`bau.py` and run `python qwentts/bau.py --erneuern` (needs git). A new state
gets a new tag. A new build of the same state raises `BAU` in `bau.py`.

## Licenses

qwentts.cpp (MIT), ggml (MIT), cpp-httplib (MIT) and yyjson (MIT). Every
package carries them as `LICENSE-*`. The Qwen3-TTS models are Apache 2.0.

## See also

[andimarafioti/faster-qwen3-tts](https://github.com/andimarafioti/faster-qwen3-tts)
(MIT) is a Python package for Qwen3-TTS. It uses qwentts.cpp as an
experimental GGML backend via `qwentts-cpp-python`, and that is how we found
qwentts.cpp. It is a separate project, and nothing from it is in these packages.
