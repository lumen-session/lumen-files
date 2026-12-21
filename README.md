# lumen-files

lumen-files: Lumen's file manager, with its thumbnailer.

Part of [Lumen](https://github.com/lumen-session/lumen-session). Split out of `madkoding/lumen-wm`, with its history.

## Build

```sh
meson setup build --prefix=$PREFIX && meson install -C build
```

## Test

At run time and in its tests it uses: [lumen-common](https://github.com/lumen-session/lumen-common), [lumen-wm](https://github.com/lumen-session/lumen-wm), [lumen-themes](https://github.com/lumen-session/lumen-themes), [lumen-setup](https://github.com/lumen-session/lumen-setup). From a checkout of
[lumen-session](https://github.com/lumen-session/lumen-session), with this repository in `components/lumen-files`:

```sh
./fetch.sh && ./build.sh $PREFIX lumen-files && ./test.sh $PREFIX lumen-files
```
