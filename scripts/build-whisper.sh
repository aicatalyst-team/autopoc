#!/usr/bin/env bash
set -euo pipefail
curl -fsSL "https://codeload.github.com/ggml-org/whisper.cpp/tar.gz/${WHISPER_COMMIT}" | tar xz --strip-components=1
cmake -S . -B build -DGGML_NATIVE=OFF -DGGML_OPENMP=OFF -DBUILD_SHARED_LIBS=OFF -DWHISPER_BUILD_TESTS=OFF
cmake --build build --target whisper-cli -j 2
curl -fsSL https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base.en.bin -o ggml-base.en.bin
echo 'a03779c86df3323075f5e796cb2ce5029f00ec8869eee3fdfb897afe36c6d002  ggml-base.en.bin' | sha256sum -c -
