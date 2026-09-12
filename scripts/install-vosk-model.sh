#!/usr/bin/env bash
set -Eeuo pipefail

variant="${1:-small}"
target="${2:-/opt/molitva/models/vosk-model-ru}"

case "$variant" in
  small)
    model_name="vosk-model-small-ru-0.22"
    ;;
  large)
    model_name="vosk-model-ru-0.42"
    ;;
  *)
    echo "Usage: $0 [small|large] [absolute-target-directory]" >&2
    exit 2
    ;;
esac

[[ "$target" == /* && "$target" != "/" && "$target" != *..* ]] || {
  echo "Target must be a safe absolute directory" >&2
  exit 2
}

for command in curl unzip; do
  command -v "$command" >/dev/null 2>&1 || {
    echo "Required command is not installed: $command" >&2
    exit 1
  }
done

if [[ -f "$target/.vosk-model-name" ]] && [[ "$(<"$target/.vosk-model-name")" == "$model_name" ]]; then
  echo "$model_name is already installed at $target"
  exit 0
fi
if [[ -e "$target" ]]; then
  echo "Target already exists and is not the requested complete model: $target" >&2
  echo "Move it aside explicitly, then run this script again." >&2
  exit 1
fi

parent="$(dirname "$target")"
install -d -m 750 "$parent"
work="$(mktemp -d "$parent/.vosk-install.XXXXXX")"
trap 'rm -rf -- "$work"' EXIT

archive="$work/$model_name.zip"
url="https://alphacephei.com/vosk/models/$model_name.zip"
echo "Downloading $model_name"
curl --fail --location --retry 5 --retry-all-errors --output "$archive" "$url"
unzip -q "$archive" -d "$work"
source_dir="$work/$model_name"

for required in am/final.mdl conf/mfcc.conf; do
  [[ -s "$source_dir/$required" ]] || {
    echo "Downloaded archive is missing $required" >&2
    exit 1
  }
done
if [[ ! -s "$source_dir/graph/HCLG.fst" ]] &&
   { [[ ! -s "$source_dir/graph/HCLr.fst" ]] || [[ ! -s "$source_dir/graph/Gr.fst" ]]; }; then
  echo "Downloaded archive is missing a supported decoding graph" >&2
  exit 1
fi

printf '%s\n' "$model_name" > "$source_dir/.vosk-model-name"
mv -- "$source_dir" "$target"
chmod -R a-w "$target"
echo "$model_name installed at $target"
