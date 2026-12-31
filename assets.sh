#!/bin/bash
set -euo pipefail
umask 077
mkdir -p "${MYCEL_CACHE:-$HOME/.cache/mycel-06}"
cd "${MYCEL_CACHE:-$HOME/.cache/mycel-06}"
function fetch_asset() {
    local target="$1" digest="$2" uri="$3"
    if ! test -f "$target"; then
        curl -q --proto '=https' --max-time 240 -fsSL --retry 1 "$uri" -o "$target.part"
        echo "$digest  $target.part" | sha256sum --check -
        mv "$target.part" "$target"
    fi
    echo "$digest  $target" | sha256sum --check -
}
fetch_asset llama.tar.gz 5a4e12854444fdb50b095c83c4a7030526df5c60830e7c16e92a1289637bdf29 https://github.com/ggml-org/llama.cpp/releases/download/b13855/llama-b13855-bin-ubuntu-x64.tar.gz
mkdir -p runtime
tar -xzf llama.tar.gz --strip-components=1 -C runtime
runtime/llama-server --version
fetch_asset smollm2.gguf decd2598bc2c8ed08c19adc3c8fdd461ee19ed5708679d1c54ef54a5a30d4f33 https://huggingface.co/HuggingFaceTB/SmolLM2-1.7B-Instruct-GGUF/resolve/2d4a76a30b4af41ecd395c35725ac11688d4cfe4/smollm2-1.7b-instruct-q4_k_m.gguf
fetch_asset qwen25.gguf 626b4a6678b86442240e33df819e00132d3ba7dddfe1cdc4fbb18e0a9615c62d https://huggingface.co/Qwen/Qwen2.5-3B-Instruct-GGUF/resolve/7dabda4d13d513e3e842b20f0d435c732f172cbe/qwen2.5-3b-instruct-q4_k_m.gguf
fetch_asset llama32.gguf 6f85a640a97cf2bf5b8e764087b1e83da0fdb51d7c9fab7d0fece9385611df83 https://huggingface.co/bartowski/Llama-3.2-1B-Instruct-GGUF/resolve/067b946cf014b7c697f3654f621d577a3e3afd1c/Llama-3.2-1B-Instruct-Q4_K_M.gguf
echo Ready
