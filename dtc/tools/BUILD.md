# Rebuild the GGP/GAG extraction tools

Cross-compile for arm64 Android with the NDK, push to the phone, and run
alongside the app's `libSTD.so` (pulled from
`.../VEHICLES/VW/V10.50/libSTD.so`).

    CC=$NDK/toolchains/llvm/prebuilt/<host>/bin/aarch64-linux-android33-clang
    $CC -O1 -o harness harness.c
    $CC -O1 -o dumper  dumper.c
    adb push harness dumper libSTD.so /data/local/tmp/ediag/

- `harness libSTD.so <GGP> [GAGNAME]` : list the GGP directory; with GAGNAME,
  extract that GAG's raw bytes to `<GGP>.raw`.
- `dumper libSTD.so <standalone_GAG> [maxrecords]` : enumerate+decrypt every
  record of a "LAH" GAG (e.g. an extracted TCODE_EN.GAG) to stdout as
  `field<TAB>field...` lines.
