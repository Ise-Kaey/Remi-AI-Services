# Scanning automatically

[Deutsch](integration.de.md) · [Back to the overview](../README.md)

Two moments matter: **after the download** and **before loading**. If you can
only do one, scan before loading; it also catches files that were already there
or were changed later.

## Before loading

`guard()` returns the path if nothing blocks the file, otherwise it raises
`BlockedModel`. That fits into the line that loads the model:

```python
from gguf_sentry import guard
from llama_cpp import Llama

llm = Llama(model_path=guard("model.gguf"))
```

If the model is a split GGUF (`-00001-of-00003.gguf`), `guard()` checks every part.
For a model folder (transformers, diffusers), use `scan_folder()`. It only reports:
for `.pt`, `.ckpt` or `.bin` files in it, also stop at `pickle_foreign_code` and
`pickle_not_fully_checked`, as `guard()` does.
**Other files need their own check:** vision parts (`mmproj`), LoRA adapters,
draft models. If they are in one folder, scan the folder.

For a PyTorch checkpoint, `guard()` also stops at code from packages you have not
allowed; see [PyTorch and pickle files](../README.md#pytorch-and-pickle-files):

```python
from gguf_sentry import guard

checkpoint = guard("model.pt", trusted=["ultralytics"])
# then: torch.load(checkpoint, ...)
```

Apart from that, `guard()` ignores warnings. To see them, or to show a message instead of stopping:

```python
from gguf_sentry import scan

result = scan("model.gguf")
for finding in result.findings:
    print(finding.level, finding.code, finding.text())
if result.blocked:
    print("not loading", result.target)
```

If your program starts a server (llama.cpp, vLLM, …), scan before you start the
process.

## After a download

Ask about the repo first, then scan the file. With `huggingface_hub`:

```python
from gguf_sentry import BlockedModel, check_source, guard
from huggingface_hub import hf_hub_download, hf_hub_url


def download(repo: str, filename: str) -> str:
    known = check_source(hf_hub_url(repo, filename))
    if known.blocked:
        raise BlockedModel(known)
    return guard(hf_hub_download(repo, filename), deep=True)
```

`deep=True` reads the whole file once and compares its checksum with the block
list. If you know the checksum the file should have, pass it as `sha256=`; a
different file is then blocked as `changed`.

A blocked file is still on your disk. Delete it or move it away, so that no other
program loads it.

## In your own app

Put the block list update into the function that scans. With `max_age` it goes
online at most once a day, so you need neither a schedule nor `pip` updates.
Without a network the previous list stays in use, and the next attempt follows
after an hour:

```python
from gguf_sentry import guard, update_blocklist


def check(path: str) -> str:
    try:
        update_blocklist(max_age=24 * 3600)
    except (OSError, ValueError) as error:
        print("block list not updated:", error)
    return guard(path)


check("model.gguf")
```

- The first call of the day may take a moment. If that bothers you, call
  `update_blocklist()` in the background when your program starts.
- Do not hide from your users that the program asks GitHub for the list.
- The list is stored in the user's cache folder. Set the environment variable
  `GGUF_SENTRY_HOME` to choose another folder.
- A quick scan is fast enough for the moment before loading. Run a deep scan in
  the background and show its progress with `progress=`.
- To avoid repeated deep scans, remember path, size, modification time,
  `blocklist_date()` and `gguf_sentry.__version__`. If one of them changes, scan
  again.

## GitHub Actions

Fails the run if a model in the repo is blocked, if one cannot be read, or if
there is no model file at all. Warnings do not fail it,
not even pickle files with code from other packages:

```yaml
name: model-scan
on: [push, pull_request]
permissions:
  contents: read
jobs:
  scan:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
        with:
          lfs: true
      - run: pip install "git+https://github.com/Ise-Kaey/Remi-AI-Services#subdirectory=gguf-sentry"
      - run: gguf-sentry scan --update --deep .
```

Without `lfs: true` the repo only contains small text files in place of the
models; they are reported as errors.

For a fixed version, put a commit into the address:
`…/Remi-AI-Services@<commit>#subdirectory=gguf-sentry`.

## A folder on a schedule

Linux and macOS, every day at 4 a.m. (`crontab -e`):

```cron
0 4 * * * gguf-sentry scan --update --quiet "$HOME/models"
```

cron mails the output if mail is set up. Like this there is only output if
something was found or did not work. If cron does not find the command, use the
full path from `command -v gguf-sentry`.

Windows, in PowerShell, every day at 4 a.m. for the folder `models` in your user
folder:

```powershell
schtasks /Create /SC DAILY /ST 04:00 /TN "gguf-sentry" /TR "cmd /c cd /d %USERPROFILE% & gguf-sentry scan --update --quiet models > gguf-sentry.txt 2>&1"
```

Windows does not notify you: findings are in `gguf-sentry.txt` in your user
folder, and an empty file means nothing was found. Start the task once by hand
and check that the file appears. If the command is not found, use the full path
from `(Get-Command gguf-sentry).Source`.

## Ollama

Ollama stores models as files without an extension. gguf-sentry recognises them
by their content, so scan the models folder:

```sh
gguf-sentry scan "$HOME/.ollama/models"                 # macOS, Windows (PowerShell)
sudo gguf-sentry scan /usr/share/ollama/.ollama/models   # Linux service
```

With `sudo` the block list of the root user counts, so put `--update` there too.

If you set `OLLAMA_MODELS`, use that folder. Ollama also stores chat templates
separately; they are not GGUF files and are not covered by this scan.

## Other languages

Call the command and read the JSON:

```sh
gguf-sentry scan --json model.gguf
```

```json
[
  {
    "target": "model.gguf",
    "blocked": true,
    "findings": [
      {
        "code": "data_after_tensors",
        "level": "block",
        "text": "2048 bytes after the last tensor (kind: PE)",
        "values": {"bytes": 2048, "kind": "PE"}
      }
    ]
  }
]
```

Use the exit code for the decision: 0 load it, 1 do not load it, 2 the check did
not work or there was nothing to scan. **Do not treat 2 as "clean".**
