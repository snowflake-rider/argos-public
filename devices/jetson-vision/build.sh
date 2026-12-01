#!/bin/sh
set -eu
cd "$(dirname "$0")"
mkdir -p build
cc -std=c99 -O2 -Wall -Wextra -Werror -fPIC -shared \
  -Ivendor/nanopb -Iproto bridge.c proto/counts.pb.c \
  vendor/nanopb/pb_common.c vendor/nanopb/pb_encode.c vendor/nanopb/pb_decode.c \
  -o build/libcounts.so
