# Read by the build scripts of this folder. Sets here, work and jobs, reads versions.env, and offers fetch.
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
work=${NANO_WORK:-$here/../../build/jetson-nano} # downloads, sources and results; about 8 GB
jobs=${JOBS:-$(nproc)}
mkdir -p "$work/downloads" "$work/packages"
work=$(cd "$work" && pwd)
. "$here/versions.env"

fetch() { # address, checksum [, name]: downloads once, checks every time, and prints where the file is
  local file=$work/downloads/${3:-${1##*/}}
  if [ ! -e "$file" ]; then
    curl -fsSL --retry 5 --retry-all-errors -o "$file.part" "$1"
    mv "$file.part" "$file"
  fi
  echo "$2  $file" | sha256sum -c --quiet >&2 || { echo "Wrong checksum: $file. Delete it and try again." >&2; return 1; }
  echo "$file"
}

package() { # folder, name, version, description, depends: makes a Debian package of a file tree
  local size
  size=$(du -sk --apparent-size --exclude=DEBIAN "$1" | cut -f1)
  mkdir -p "$1/DEBIAN"
  cat > "$1/DEBIAN/control" <<END
Package: $2
Version: $3
Architecture: arm64
Maintainer: rospider-os project <https://github.com/apowers313/rospider-os>
Installed-Size: $size
Section: kernel
Priority: optional
${5:+Depends: $5
}Description: $4
END
  find "$1" -exec touch -h -d "$KERNEL_DATE 00:00:00 UTC" {} +
  chmod -R go-w "$1"
  SOURCE_DATE_EPOCH=$(date -u -d "$KERNEL_DATE" +%s) dpkg-deb --root-owner-group -Zxz -b "$1" "$work/packages/$2_$3_arm64.deb" >&2
}

compiler() { # for the kernel and its modules
  export ARCH=arm64
  [ "$(uname -m)" = aarch64 ] && return
  local archive
  archive=$(fetch "$GCC_URL" "$GCC_SHA256")
  [ -d "$work/gcc" ] || { mkdir "$work/gcc.new" && tar -xJf "$archive" -C "$work/gcc.new" --strip-components=1 && mv "$work/gcc.new" "$work/gcc"; }
  export CROSS_COMPILE=$work/gcc/aarch64-linux/bin/aarch64-linux-
}
