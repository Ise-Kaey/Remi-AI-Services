# Remi AI Services

Prebuilt binaries of open-source services that Remi AI runs locally, built
from a pinned copy of each project's source code. Where this repo changes
something in it, the change is kept next to it as a patch.

*Deutsch: [README.de.md](README.de.md)*

The binaries are not tied to Remi AI: you can download a release and run it on
its own. **qwentts** and **postgresql** are the upstream programs as their
authors wrote them. **llamacpp** is changed in two places:

- Three patches from newer upstream llama.cpp in the C++ part
  ([`llamacpp/patches/`](llamacpp/patches)): Qwen4's tokenizer, `--ple` and
  Qwen4's MTP head.
- One patch to the Python binding ([`llamacpp/bindung.patch`](llamacpp/bindung.patch))
  so that it fits PrismML's `llama.h`, with a few parameters of its own.

If you build the wheel into another project, see
["Differences from llama-cpp-python"](llamacpp/README.md#differences-from-llama-cpp-python).

## Services

| Service | What it is | Upstream | Source here | Releases |
|---|---|---|---|---|
| [qwentts](qwentts/README.md) | `tts-server` and `qwen-tts`: local Qwen3-TTS text-to-speech with an OpenAI-compatible HTTP API, voice cloning and voice design | [ServeurpersoCom/qwentts.cpp](https://github.com/ServeurpersoCom/qwentts.cpp) | [`qwentts/quelle/`](qwentts/quelle) | `qwentts-2edb35f-windows`, `-linux`, `-macos` |
| [llamacpp](llamacpp/README.md) | llama-cpp-python wheel with PrismML's llama.cpp (Bonsai types PQ2_0 and others) and `llama-server` from the same build | [PrismML-Eng/llama.cpp](https://github.com/PrismML-Eng/llama.cpp), [abetlen/llama-cpp-python](https://github.com/abetlen/llama-cpp-python) | [`llamacpp/quelle/`](llamacpp/quelle), [`llamacpp/bindung/`](llamacpp/bindung) | `llamacpp-30256a2-b2-windows`, `-linux`, `-macos` |
| [postgresql](postgresql/README.md) | PostgreSQL, core only: unpack and start, no installer and no system service | [postgresql.org](https://www.postgresql.org) | [`postgresql/quelle/`](postgresql/quelle) | `postgresql-18.7-b1-windows`, `-linux`, `-macos` |

### What the binaries can do

**qwentts** (qwentts.cpp `2edb35f`, ggml `ef4555b`):

- Runs the Qwen3-TTS 12 Hz models as GGUF: Base 0.6B and 1.7B for voice
  cloning, CustomVoice for named speakers, VoiceDesign (1.7B) for voices made
  from a text description. Q8_0 and Q4_K_M talker quantisation.
- `tts-server`: OpenAI-style `POST /v1/audio/speech`. Raw PCM (s16le, 24 kHz,
  mono) streams while it is being generated; WAV comes as a single file.
  Includes a voice registry (`/v1/audio/voices`), `/v1/models` and `/health`.
- `qwen-tts`: command-line text to WAV, including `--instruct` (voice design)
  and `--speaker` (named speakers).
- 11 languages, plus Mandarin dialects.
- Packages: Windows x64 with CUDA 12.8 or CPU, Linux x64 with CUDA 12.8 or CPU,
  macOS Apple Silicon with Metal. The CUDA builds cover Pascal (GTX 10xx)
  through Blackwell (RTX 50xx). On x86 every package carries all CPU variants
  of ggml, and the matching one is picked at start.

Details, measurements and known limits are in [qwentts/README.md](qwentts/README.md).

**llamacpp** (PrismML's llama.cpp `30256a2`, build 12397; llama-cpp-python 0.3.38):

- Computes the quantisation types of the Bonsai models (PQ2_0, PTQ1_0, PQ1_0)
  correctly, as well as the usual GGUF types. Upstream llama.cpp either does
  not know them or produces word salad without a warning.
- `llama-server`: OpenAI-style HTTP API (`/v1/chat/completions`, `/health`),
  speculative decoding with an MTP head, DFlash or DSpark.
- The wheel: llama-cpp-python with one documented patch for PrismML's
  `llama.h`. Server and wheel come from ONE CMake run and carry the same
  libraries; in the release they are separate assets.
- Packages: Windows x64 with CUDA 12.8 or CPU plus Vulkan, Linux x64 (glibc
  2.28) with CUDA 12.8 or CPU plus Vulkan, macOS Apple Silicon with Metal. The
  CUDA builds cover Pascal (GTX 10xx) through Blackwell (RTX 50xx); on x86 all
  CPU variants of ggml are included.
- Measured on real hardware before publishing (RTX 5070 Ti on Windows and
  WSL2, Mac mini M4 Pro, a Linux VM): every variant computes correctly, wheel
  and server alike.

Details, measurements and known limits are in [llamacpp/README.md](llamacpp/README.md).

**postgresql** (PostgreSQL 18.7):

- The database server with `initdb`, `pg_ctl`, `psql`, `pg_dump` and
  `pg_restore`. Runs as a regular user from any folder.
- Without ICU, OpenSSL, LLVM and the `contrib` extensions, so it is small and
  needs no third-party libraries. Meant for your own computer; connections are
  not encrypted.
- Packages: Windows x64, Linux x64 (glibc 2.28), macOS 14 or newer on Apple
  Silicon.

Details and known limits are in [postgresql/README.md](postgresql/README.md).

## Tools

**[gguf-sentry](gguf-sentry/README.md)** scans GGUF, ONNX, safetensors and
PyTorch models for malware without loading them: hidden programs at the end of the
file, code that runs while loading, chat templates that break out of their sandbox,
known malicious models. Pure Python, no
dependencies, MIT. How to make it scan automatically in your own project:
[gguf-sentry/docs/integration.md](gguf-sentry/docs/integration.md).

## Data

| Data | What it is | Source | Licence | Release |
|---|---|---|---|---|
| [laender](laender/README.md) | IP ranges to country code (IPv4 and IPv6), for the country bans of Remi AI | [sapics/ip-location-db](https://github.com/sapics/ip-location-db), `user-country` | PDDL 1.0 (public domain) | `laender`, renewed weekly |
| [gguf-sentry: block list](gguf-sentry/blocklist/README.md) | Known malicious models, for gguf-sentry and Remi AI | [gguf-check](https://github.com/nicremo/gguf-check), [gguf-radar](https://github.com/Root0ne/gguf-radar) | MIT, CC BY 4.0 (rules) | `gguf-sentry-blocklist` |
| [sprechermodell](sprechermodell/README.md) | Model of the voice recognition, a fixed copy | [k2-fsa/sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx), 3D-Speaker CAM++ | Apache 2.0 | `sprechermodell-1` |

Unlike the services, `laender` and `sprechermodell` are mirrors: the files are
checked and passed on, never changed. The block list is maintained here.

## How releases work

- **One tag per service, source version and operating system**:
  `<service>-<commit7>-b<build>-<windows|linux|macos>`. For postgresql the
  version takes the place of the commit. Each tag holds all variants for
  that system as assets, a `<tag>.sha256` file (an overall checksum on the first
  line, then one line per archive and wheel), and a `.json` description next to
  each file. Wheels sit next to the archives, not inside them. llamacpp also
  puts a separate `.sha256` next to every archive and wheel.
- **A published tag is never replaced.** The builds are not bit-identical, and
  anyone who pins a checksum would break. A new source version gets a new tag,
  and old tags stay. A better build of the same source version gets the next
  build number (`-b2`, `-b3`); the first qwentts builds carry none, llamacpp
  starts at `-b1`.
- Every archive is flat, except that postgresql keeps its `bin/`, `lib/` and
  `share/` folders. It contains the programs, their libraries, the
  upstream licenses (`LICENSE-*`), a `HINWEIS.txt` naming source and commit,
  and `.manifest.json` (size and SHA-256 of every file).
- Releases are marked as pre-releases and never as "latest".
- **Provenance**: at build time, programs and wheels get an attestation signed
  by GitHub that says which workflow and commit they come from. It is kept
  apart from the release, so a swapped file is noticed even if its `.sha256`
  was swapped with it. Check it with the [GitHub CLI](https://cli.github.com):

  ```
  gh attestation verify <file> --repo Ise-Kaey/Remi-AI-Services
  ```

  Available from `llamacpp-30256a2-b2` and `gguf-sentry-v0.2.1` on, for
  qwentts and postgresql from the next build on.

## Building it yourself

Every service folder has a `bau.py` that the CI uses as well. For example:

```
python qwentts/bau.py --variante linux-cpu-x64 --bau build --packen
```

The workflows under [.github/workflows](.github/workflows) only run these
scripts. `python -m unittest discover -s tests -t .` runs the test suite without
a compiler or network access (requires PyYAML and typing-extensions).

## Credits and licenses

The services belong to their authors. This repository only adds build scripts,
workflows and documentation (MIT, see [LICENSE](LICENSE)). The copied source
trees keep their own licenses:

- **qwentts.cpp**: ServeurpersoCom and the omnivoice.cpp authors, MIT
- **ggml** (fork [ServeurpersoCom/ggml](https://github.com/ServeurpersoCom/ggml)): the ggml authors, MIT
- **cpp-httplib**: yhirose, MIT · **yyjson**: YaoYuan, MIT
- **llama.cpp** (fork [PrismML-Eng/llama.cpp](https://github.com/PrismML-Eng/llama.cpp)): the ggml authors, MIT
- **llama-cpp-python**: Andrei Betlen and contributors, MIT
- **PostgreSQL**: PostgreSQL Global Development Group, PostgreSQL License
- **user-country** (country data): sapics/ip-location-db, PDDL 1.0
- **Qwen3-TTS** models and the 12 Hz tokenizer: Alibaba Qwen team, Apache 2.0.
  GGUF conversions: [Serveurperso/Qwen3-TTS-GGUF](https://huggingface.co/Serveurperso/Qwen3-TTS-GGUF).
  The models are **not** part of the packages.
- We found qwentts.cpp through
  [andimarafioti/faster-qwen3-tts](https://github.com/andimarafioti/faster-qwen3-tts)
  (MIT), which offers it as an experimental GGML backend via
  `qwentts-cpp-python`. The two are independent projects. qwentts.cpp is not
  derived from faster-qwen3-tts.

Problems with a service itself belong upstream. Problems with a package from
this repository belong here.
