#!/usr/bin/env bash
# Execute no terminal MSYS2 UCRT64. A árvore original permanece intacta.
set -euo pipefail
cd "$(dirname "$0")"
root=$PWD
rev=dc35db46d8a36929679067a36a90b3b125bf47c3
src="$root/.virtualagc"
if [[ ! -d "$src/.git" ]]; then
    git init -q "$src"
    git -C "$src" remote add origin https://github.com/virtualagc/virtualagc.git
fi
if ! git -C "$src" cat-file -e "$rev^{commit}" 2>/dev/null; then
    git -C "$src" fetch --depth=1 --filter=blob:none origin "$rev"
fi
git -C "$src" sparse-checkout set yaAGC yaYUL Luminary099 Tools
git -C "$src" checkout --detach "$rev"
mkdir -p yaAGC yaYUL Luminary099
flags=(-std=gnu11 -O2 -static -DALLOW_BSUB '-DNVER="2026-12-07"')
(
    cd "$src/yaYUL"
    gcc "${flags[@]}" -o "$root/yaYUL/yaYUL.exe" ./*.c -lm
)
(
    cd "$src/yaAGC"
    # Inserir a saída de empuxo apenas na cópia usada para a compilação.
    awk '/^ChannelOutput \(/ {found=1}
         {print}
         found && /extern int DebugMode;/ {print "#include \"dps.inc\""; n++; found=0}
         END {if(n!=1) exit 1}' SocketAPI.c > SocketAPI-sim.c
    gcc "${flags[@]}" -pthread -DGDBMI -DHAS_CLOCK_GETTIME -I"$root" \
        -o "$root/yaAGC/yaAGC.exe" main.c agc_cli.c agc_simulator.c agc_debugger.c \
        agc_gdbmi.c agc_disassembler.c agc_help.c nbfgets.c agc_symtab.c \
        NormalizeSourceName.c agc_engine_init.c agc_engine.c agc_utilities.c \
        rfopen.c Backtrace.c SocketAPI-sim.c DecodeDigitalDownlink.c \
        ../Tools/checkdec.c random.c -lregex -ltre -lintl -liconv -lm -lwsock32
)
(
    cd "$src/Luminary099"
    "$root/yaYUL/yaYUL.exe" --unpound-page MAIN.agc > MAIN.agc.lst
    test "$(wc -c < MAIN.agc.bin)" -eq 73728
    cp MAIN.agc.bin "$root/Luminary099/Luminary099.bin"
    cp MAIN.agc.symtab "$root/Luminary099/Luminary099.symtab"
)
echo "OK: yaYUL.exe, yaAGC.exe e Luminary099.bin"
