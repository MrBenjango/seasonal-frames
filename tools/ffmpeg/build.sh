#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only
set -euo pipefail
export LC_ALL=C
mkdir -p /build/x264 /build/ffmpeg /prefix /result
cd /sources
echo '8c3850283eb25fa026482078a04051e0be17347b09ef81a0849bec15a96e002e  ffmpeg-9.0.2.tar.xz' | sha256sum -c -
echo 'cd71a7515b0e9a012e1ac9b1f8415bebcaf6fc97d4db32286642ac4c0fbe24f9  x264-b35605ace3ddf7c1a5d67a2eb553f034aef41d55.tar.gz' | sha256sum -c -
tar -xf ffmpeg-9.0.2.tar.xz -C /build/ffmpeg --strip-components=1
tar -xf x264-b35605ace3ddf7c1a5d67a2eb553f034aef41d55.tar.gz -C /build/x264 --strip-components=1
cd /build/x264
./configure --prefix=/prefix --host=x86_64-w64-mingw32 --cross-prefix=x86_64-w64-mingw32- \
    --enable-static --disable-cli --disable-opencl --disable-lavf --disable-swscale \
    --disable-avs --bit-depth=8 > /result/x264-configure.txt
make -j4 > /result/x264-build.log 2>&1
make install >> /result/x264-build.log 2>&1
cp config.mak /result/x264-config.mak
cp COPYING /result/x264-COPYING.txt
export PKG_CONFIG_LIBDIR=/prefix/lib/pkgconfig
cd /build/ffmpeg
./configure --prefix=/prefix --arch=x86_64 --target-os=mingw32 \
    --cross-prefix=x86_64-w64-mingw32- --enable-cross-compile --pkg-config=pkg-config \
    --disable-autodetect --disable-shared --enable-static --enable-gpl --enable-version3 \
    --enable-libx264 --enable-w32threads --disable-debug --disable-doc \
    --disable-ffplay --disable-ffprobe --disable-network --disable-everything \
    --enable-protocol=file,pipe --enable-demuxer=rawvideo,mov \
    --enable-decoder=h264,rawvideo,mjpeg,png --enable-encoder=libx264,rawvideo,wrapped_avframe \
    --enable-muxer=mp4,null,rawvideo --enable-parser=h264 \
    --enable-filter=scale,format,null,fps,nullsrc --enable-indev=lavfi \
    --extra-cflags=-I/prefix/include --extra-ldflags=-L/prefix/lib \
    --extra-libs=-static-libgcc > /result/ffmpeg-configure.txt
make -j4 > /result/ffmpeg-build.log 2>&1
cp ffmpeg.exe /result/ffmpeg.exe
cp ffbuild/config.mak /result/ffmpeg-config.mak
cp ffbuild/config.log /result/ffmpeg-config.log
cp config.h /result/ffmpeg-config.h
cp COPYING.GPLv3 /result/ffmpeg-COPYING.GPLv3.txt
x86_64-w64-mingw32-objdump -p /result/ffmpeg.exe > /result/ffmpeg-pe-imports.txt
dpkg-query -W > /result/build-packages.txt
mkdir -p /result/toolchain-notices
cp /usr/share/doc/mingw-w64-common/copyright /result/toolchain-notices/mingw-w64-copyright.txt
cp /usr/share/doc/gcc-mingw-w64-x86-64/copyright /result/toolchain-notices/gcc-mingw-copyright.txt
sha256sum /result/ffmpeg.exe > /result/ffmpeg.sha256
