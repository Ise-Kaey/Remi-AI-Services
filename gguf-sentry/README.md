# gguf-sentry

[Deutsch](README.de.md)

Scans GGUF, ONNX, safetensors and PyTorch models for malware **without loading
them**. Python 3.10 or newer, no dependencies, nothing leaves your computer.

```sh
pip install "git+https://github.com/Ise-Kaey/Remi-AI-Services#subdirectory=gguf-sentry"
gguf-sentry scan ~/models
```

If your system refuses to install (`externally-managed-environment`), use a
virtual environment, or `pipx install` for the command alone.

```python
from gguf_sentry import scan

result = scan("model.gguf")
if result.blocked:
    raise SystemExit(result.text())
```

**Want it to run by itself?** [docs/integration.md](docs/integration.md) has
ready-made examples: before loading, after a download, in GitHub Actions, on a
schedule, for Ollama.

## What it finds

| Code | Level | Meaning |
|---|---|---|
| `blocklisted_repo`, `blocklisted_file`, `blocklisted_template` | block | known malicious model |
| `data_after_tensors` | block for programs, scripts, archives and known malware, else warn | something is attached to the end of the file |
| `data_in_gap` | same | data hidden between the tensors |
| `broken_header`, `overlapping_tensors` | block | the file contradicts itself; also incomplete downloads and very old or unknown GGUF versions |
| `not_fully_checked` | warn | part of the file could not be checked: a large gap (the deep scan reads it), an unknown tensor type, or a very long header or text field |
| `template_python_internals` | block | the chat template tries to break out of its sandbox |
| `template_obfuscated` | block | the chat template hides commands: split up, Base64, escapes, invisible characters |
| `template_rule` | block | the chat template matches the pattern of a known attack |
| `template_commands` | warn | the chat template mentions commands or downloads; tool templates do that too |
| `template_invisible_characters` | warn | invisible characters in the chat template |
| `metadata_commands` | warn | another text field of the file mentions commands |
| `pickle_dangerous_code` | block | loading a PyTorch/pickle file runs system functions or known ways to execute code |
| `pickle_foreign_code` | warn | loading it runs code from another package, which is named |
| `pickle_not_fully_checked` | warn | part of the pickle data could not be read |
| `onnx_path_escape` | block | an ONNX model loads files outside its folder |
| `onnx_unreadable` | warn | the rest of the ONNX file could not be parsed; without another finding the file is an error |
| `changed` | block | the file does not have the checksum you expected |
| `hidden_in_weights` | block | a program, an archive or text in weights the model never uses; only in the deep scan |
| `data_in_zero_scale_blocks`, `reachable_unused_tokens` | warn | a lot of unknown data in such weights, or "unused" tokens that can appear after all; only in the deep scan |
| `trojan_…` | block or warn | traces on this computer, only from `check_computer()` |

**block** means known to be malicious or never legitimate: do not load the file.
**warn** means unusual, but clean files can look like this too: take a look.

The quick scan reads the header, the gaps and the end of the file, usually well
under a second; very large pickle files take a few seconds. The deep scan
(`--deep`, `deep=True`) reads everything, calculates the SHA-256 and goes through the quantised weights, on a fast SSD about
1 GB per second.

## PyTorch and pickle files

`.pt`, `.pth`, `.ckpt`, `.bin`, `.pkl` and `.joblib` files are small programs:
loading them runs code. gguf-sentry reads which functions a file would call and runs none of
them. There are three outcomes:

| The file calls | Result |
|---|---|
| only what PyTorch itself allows in its safe mode (`weights_only=True`), and a few harmless Python types | clean |
| anything else that comes with Python, or known ways to run code in pip, torch, numpy and others | block |
| code from another package, for example `ultralytics` | warn, with the package name |

A warning is common with older checkpoints and with complete models saved as one
object. A few of those are blocked although nobody meant harm, for example `torch.fx`
models: they really do run source text from the file. Do you know the package, and does the model come from its makers? If not,
do not load the file. `__torch__` means TorchScript: the program inside it is not
checked. `__main__` means the author's own script.

`guard()` is stricter here and stops at these warnings too. Allow the packages you
trust:

```python
from gguf_sentry import guard

path = guard("model.pt", trusted=["ultralytics", "numpy"])
```

This trusts everything in those packages. Files that are blocked stay blocked.
**Prefer safetensors if you can choose**: that format cannot contain code.

## What it cannot do

- It finds known malware and known methods. **A clean result is not a guarantee.**
- No static scan finds backdoors in the weights themselves. Data spread over the
  low bits of ordinary weights is not noticed either.
- The search inside the weights covers the usual quantised types. Unquantised
  tensors (F32, F16, BF16) and a few rare types are only part of the checksum.
- Obfuscation in chat templates is unravelled only for common methods.
- With tensor types it does not know yet (very new quantisations) it cannot tell
  where the data ends. Data attached to such a file is not noticed; the result
  then says `not_fully_checked`.
- Keras (`.h5`, `.keras`), NumPy (`.npy`, `.npz`) and archives such as `.nemo` or
  `.tar.gz` are not covered. Named directly they are an error, never "clean". **In a
  folder they are skipped without a message**, and so are `.bin` files that are not in
  one of the supported formats. Compressed joblib files (`.joblib`, `.pkl`) cannot be
  read either; they are an error in a folder too.
- It scans the file as it is at that moment. Scan where only you can write.

## Command

```sh
gguf-sentry scan PATH...            # files and folders
gguf-sentry scan --deep PATH...     # whole files
gguf-sentry scan --update PATH...   # get the current block list first, at most once a day
gguf-sentry check-url URL           # before downloading from Hugging Face
gguf-sentry computer                # traces of the ollie trojan on this computer
gguf-sentry update                  # download the current block list
```

`--json` prints JSON, `--quiet` only files with findings or errors, `--lang de`
German messages. Exit code: **0** nothing blocked, **1** something blocked,
**2** a file could not be read or is no model, or there was nothing to scan.
Warnings alone do not change the exit code.

## Python

| Function | Purpose |
|---|---|
| `scan(path, deep=False, sha256="", progress=None)` | one file, returns a `Result` |
| `guard(path, deep=False, sha256="", trusted=())` | returns the path or raises `BlockedModel`; includes all parts of a split GGUF model, ignores warnings except for PyTorch/pickle files |
| `scan_folder(folder, deep=False)` | one `Result` per model file, also for files without an extension |
| `check_source(url, sha256="")` | is the Hugging Face repo or the checksum on the block list? `ValueError` if the address names no Hugging Face model |
| `check_template(text)` | a chat template, for example from `tokenizer_config.json` |
| `check_computer()` | traces of the ollie trojan, read only |
| `update_blocklist(max_age=0)` | download the current block list; with `max_age` in seconds only if the last look is older |
| `blocklist_date()` | date of the list in use |

`Result` has `blocked`, `clean`, `findings`, `error`, `sha256` (after a deep
scan), `text(lang="en")` and `as_dict()`. Each finding has `code`, `level`
(`"block"` or `"warn"`), `values` and `text()`. The codes stay stable; new ones
can be added. `scan()` raises `OSError` if the file cannot be read and
`UnsupportedFormat` if it is in none of the supported formats. Everything else in
the package is internal.

## Block list

**You do not need to update the package to get a new list.** The package ships
with one, and the current one is a separate small file in the releases here. Get
it with one line before scanning, which goes online at most once a day:

```python
from gguf_sentry import update_blocklist

try:
    update_blocklist(max_age=24 * 3600)
except (OSError, ValueError):
    pass  # no network: the previous list stays in use
```

On the command line: `gguf-sentry scan --update`. A downloaded list is checked
before it is used, and it **only adds entries**: it can never remove one that came
with the package. How entries get in: [blocklist/README.md](blocklist/README.md).
Update the package itself now and then, that is how new checks arrive.

The download is the only connection the package ever makes, and only when you
ask for it. It goes to GitHub and contains nothing about your models.

Found a malicious model or a false alarm?
[Open an issue](https://github.com/Ise-Kaey/Remi-AI-Services/issues). Please link
the model, do not upload it.

## License

MIT, see [LICENSE](LICENSE). The block list contains rules under CC BY 4.0; the
sources of the list and the checks are in [NOTICE.md](NOTICE.md). gguf-sentry comes from
[Remi AI](https://github.com/Ise-Kaey/Remi-AI-Stream-Companion), which uses the
same code.
