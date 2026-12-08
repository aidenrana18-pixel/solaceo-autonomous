#!/bin/sh
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
AUTONOMY="$ROOT/research/autonomy"
WORK=$(mktemp -d "${TMPDIR:-/tmp}/solaceo-image-build.XXXXXX")
RUNTIME_TAG="solaceo-secure-candidate:runtime-export"
FINAL_TAG="solaceo-secure-candidate:flattened-local"
cleanup() {
  if [ -n "${CID:-}" ]; then docker rm -f "$CID" >/dev/null 2>&1 || true; fi
  rm -rf "$WORK"
}
trap cleanup EXIT INT TERM

# First build the pinned runtime, applying Debian security updates and verified wheels.
docker build --platform linux/arm64 -f "$AUTONOMY/Dockerfile.secure-candidate" -t "$RUNTIME_TAG" "$ROOT"
CID=$(docker create "$RUNTIME_TAG")
docker export "$CID" -o "$WORK/rootfs.tar"
docker rm "$CID" >/dev/null
CID=
cp "$AUTONOMY/Dockerfile.secure-candidate-final" "$WORK/Dockerfile"
shasum -a 256 "$WORK/rootfs.tar"
# Keep minimal BuildKit provenance, but disable an intermediate-stage SBOM being
# confused with the final flattened filesystem. Generate the final SBOM separately.
docker buildx build --platform linux/arm64 --load --provenance=mode=min --sbom=false \
  -f "$WORK/Dockerfile" -t "$FINAL_TAG" "$WORK"
docker image inspect "$FINAL_TAG" --format 'RepoDigests={{json .RepoDigests}} ImageID={{.Id}}'
