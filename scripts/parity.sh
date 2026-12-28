#!/bin/sh
# Compares this build with the Rust build of doclint, the reference:
#   1. the command-line tests of the Rust build, run on the Blood binary;
#   2. both binaries on the same random input (scripts/compare.py).
#
# usage: scripts/parity.sh [CASES] [SEED]
#
# Needs Rust, Python 3, curl, and a built ./doclint. The Rust source is kept in .parity/.
set -eu

# The commit of dylanfetch/doclint that this port matches. Raise it when newer changes are ported.
REV=ee76b14cd6a7f7eb5b3b58a132fb0cf824d71357

cd "$(dirname "$0")/.."
root=$PWD
test -x doclint || { echo "build first: blood build -o ./doclint" >&2; exit 1; }

src=$root/.parity/doclint-$REV
if [ ! -d "$src" ]; then
    mkdir -p .parity
    curl -fsSL "https://codeload.github.com/dylanfetch/doclint/tar.gz/$REV" -o .parity/source.tar.gz
    tar -xzf .parity/source.tar.gz -C .parity
    rm .parity/source.tar.gz
fi

cd "$src"
export CARGO_TARGET_DIR="$src/target"
cargo build --locked --bin doclint
cp target/debug/doclint "$root/.parity/doclint-rust"
log=$(cargo test --locked --no-run --test cli 2>&1) || { echo "$log" >&2; exit 1; }
tests=$(echo "$log" | sed -n 's/.*Executable tests\/cli.rs (\(.*\))/\1/p')

# The tests start target/debug/doclint, so put the Blood binary there while they run.
trap 'cp "$root/.parity/doclint-rust" "$src/target/debug/doclint"' EXIT
cp "$root/doclint" target/debug/doclint
"$tests"

python3 "$root/scripts/compare.py" "$root/.parity/doclint-rust" "$root/doclint" "$@"
