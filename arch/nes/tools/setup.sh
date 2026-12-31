#!/bin/bash
#
# Prepares the NES build and test environment. Run from WSL:
#
#   arch/nes/tools/setup.sh
#
# Everything is placed in .tools/ at the top of the repository; root is not
# needed. It is safe to run again, tools already in place are kept.

set -euo pipefail

# Pinned versions. Update each version together with its checksum.
XA_VERSION=2.4.1
XA_SHA256=63c12a6a32a8e364f34f049d8b2477f4656021418f08b8d6b462be0ed3be3ac3

MCP_REPO=Azarem/mesen2-mcp
MCP_VERSION=v0.6.0
MCP_ASSET=mesen2-mcp-win-x64.zip
MCP_SHA256=ad0c14df069335278a1e9a632164348a5d27f364c95ebacadf15ef19872246ab

ROOT=$(cd "$(dirname "$0")/../../.." && pwd)
TOOLS=$ROOT/.tools
DOTNET=${DOTNET:-/mnt/c/Program Files/dotnet/dotnet.exe}

die() {
	echo "setup: $*" >&2
	exit 1
}

for c in make gcc python3 curl sha256sum; do
	command -v "$c" >/dev/null || die "'$c' is missing (sudo apt-get install build-essential python3 curl)"
done

mkdir -p "$TOOLS"
TMP=$(mktemp -d "$TOOLS/tmp.XXXXXX")
trap 'rm -rf "$TMP"' EXIT

# --- xa65: xa, file65, reloc65, ldo65
#
# Built from source because GeckOS needs xa -k, which is new in 2.4.1, and
# Ubuntu 24.04 packages 2.4.0.

if [ "$(cat "$TOOLS/xa65/.release" 2>/dev/null || true)" != "$XA_SHA256" ]; then
	echo "xa: building $XA_VERSION"
	curl -fL --retry 3 -sS -o "$TMP/xa.tar.gz" \
		"https://www.floodgap.com/retrotech/xa/dists/xa-$XA_VERSION.tar.gz"
	echo "$XA_SHA256  $TMP/xa.tar.gz" | sha256sum -c --quiet - \
		|| die "checksum mismatch for xa $XA_VERSION"
	tar xzf "$TMP/xa.tar.gz" -C "$TMP"
	make -C "$TMP/xa-$XA_VERSION" >"$TMP/xa.log" 2>&1 \
		|| { cat "$TMP/xa.log" >&2; die "building xa failed"; }
	rm -rf "$TOOLS/xa65"
	mkdir -p "$TOOLS/xa65/bin"
	(cd "$TMP/xa-$XA_VERSION" && cp xa file65 reloc65 ldo65 "$TOOLS/xa65/bin/")
	echo "$XA_SHA256" > "$TOOLS/xa65/.release"
fi
echo "xa: $("$TOOLS/xa65/bin/xa" --version | head -n 1)"

# --- mesen2-mcp

if [ "$(cat "$TOOLS/mesen2-mcp/.release" 2>/dev/null || true)" != "$MCP_REPO $MCP_VERSION $MCP_SHA256" ]; then
	echo "mesen2-mcp: downloading $MCP_REPO $MCP_VERSION"
	curl -fL --retry 3 -sS -o "$TMP/$MCP_ASSET" \
		"https://github.com/$MCP_REPO/releases/download/$MCP_VERSION/$MCP_ASSET"
	echo "$MCP_SHA256  $TMP/$MCP_ASSET" | sha256sum -c --quiet - \
		|| die "checksum mismatch for $MCP_ASSET"
	python3 -m zipfile -e "$TMP/$MCP_ASSET" "$TMP/unpacked"
	# A settings.json next to the program selects Mesen's portable mode, which
	# keeps it out of the settings and saves of a regular Mesen installation.
	echo '{}' > "$TMP/unpacked/mesen2-mcp/settings.json"
	# the files on drive b: of GeckOS
	[ ! -d "$TOOLS/mesen2-mcp/Saves" ] || cp -r "$TOOLS/mesen2-mcp/Saves" "$TMP/unpacked/mesen2-mcp/"
	[ ! -e "$TOOLS/mesen2-mcp" ] || mv "$TOOLS/mesen2-mcp" "$TMP/old" 2>/dev/null \
		|| die "could not replace .tools/mesen2-mcp; stop the MCP server in Cursor and retry"
	mv "$TMP/unpacked/mesen2-mcp" "$TOOLS/mesen2-mcp"
	echo "$MCP_REPO $MCP_VERSION $MCP_SHA256" > "$TOOLS/mesen2-mcp/.release"
fi
echo "mesen2-mcp: $(cut -d' ' -f1,2 "$TOOLS/mesen2-mcp/.release")"

# --- .NET 8 runtime (Windows)

[ -x "$DOTNET" ] || die ".NET not found at '$DOTNET'; install the .NET 8 runtime for Windows or set DOTNET"
"$DOTNET" --list-runtimes | grep -q '^Microsoft.NETCore.App 8\.' \
	|| die "the .NET 8 runtime for Windows is missing: https://dotnet.microsoft.com/download/dotnet/8.0"
echo "dotnet: $DOTNET"

echo "setup: ready"
