# The model beside the request reader

It only puts a request into a fixed form (`src/solaceo_autonomous/request_rephraser.py`). It has no tools and no network, runs on 4 processor
cores with 13 GB of memory, and costs nothing. It is off unless a caller passes `rephrase=rephraser(ask)` to `carry_out_text`.

A model folder holds the files of this folder and:

| File | From |
|---|---|
| `model.gguf` | Gemma 4 26B A4B, Apache-2.0: `gemma-4-26B-A4B-it-UD-Q2_K_XL.gguf` of huggingface.co/unsloth/gemma-4-26B-A4B-it-GGUF at `c099eb48e663fd284577b04978a94ffccb261841`, sha256 `2a1d26dfe6ea00a467940a5728316af6edb366bbdba950d65b85d232392fb658` |
| `llama-server` and its `lib*.so*` | llama.cpp as shipped in the source of llama-cpp-python 0.3.38 on PyPI, built as below; with libgomp, libstdc++ and libgcc_s of the build machine |
| `warm.json` | `PYTHONPATH=src python scripts/request_model/warm.py > warm.json`: read once at the start, so that the fixed part of the prompts is not paid for in a request |

    cmake -S vendor/llama.cpp -B build -DCMAKE_BUILD_TYPE=Release -DGGML_NATIVE=OFF -DGGML_BACKEND_DL=ON -DGGML_CPU_ALL_VARIANTS=ON \
      -DBUILD_SHARED_LIBS=ON -DLLAMA_CURL=OFF -DLLAMA_OPENSSL=OFF -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF
    cmake --build build -j4 --target llama-server

Build for all processors as shown: a program built for one machine stops with "illegal instruction" on another. `-cram 0` matters too: without it
the server fills the memory with old prompts and slows down.

`serve.py` speaks the line protocol of `evaluation/request_pairs/model_link.py` (branch of the pairs work).
