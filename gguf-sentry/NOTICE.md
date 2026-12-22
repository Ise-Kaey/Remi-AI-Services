# Third-party material

**gguf-check** (https://github.com/nicremo/gguf-check), MIT License,
Copyright (c) 2026 Fabian (ichbinfabian). The checks here were rebuilt after its
example, and the block list started with its lists of repos, file hashes, chat
templates and signatures.

> Permission is hereby granted, free of charge, to any person obtaining a copy
> of this software and associated documentation files (the "Software"), to deal
> in the Software without restriction, including without limitation the rights
> to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
> copies of the Software, and to permit persons to whom the Software is
> furnished to do so, subject to the following conditions:
>
> The above copyright notice and this permission notice shall be included in all
> copies or substantial portions of the Software.
>
> THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
> IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
> FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
> AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
> LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
> OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
> SOFTWARE.

**gguf-radar** (https://github.com/Root0ne/gguf-radar): the YARA rules in
`rules/gguf_supply_chain_threats.yar` by @Root0ne (Malspark) are licensed under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Changes: the strings
were converted to the format of `sperrliste.json`; some were left out, see
`blocklist/ausnahmen.json`.

**picklescan** (https://github.com/mmaitre314/picklescan), MIT License,
Copyright (c) 2022 Matthieu Maitre. Its list of dangerous functions was the
starting point for the known ways to run code through packages (`pickles.py`).
The permission notice above applies in the same words.

**PyTorch** (https://github.com/pytorch/pytorch), BSD-3-Clause. The names that
count as harmless in `pickles.py` follow the list of its safe loading mode
(`torch/_weights_only_unpickler.py`); no code was copied.
