#!/usr/bin/env bash
# Install pre-compiled Google Coral M.2 (PCIe) drivers for Orange Pi RV2
# Target kernel: 6.6.63-ky (SMP preempt mod_unload riscv, PAGE_SIZE=4096)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
KVER="$(uname -r)"

if [[ "${KVER}" != "6.6.63-ky" ]]; then
  echo "WARNING: Running kernel is '${KVER}', expected '6.6.63-ky'." >&2
  echo "If modprobe fails with 'Exec format error', cross-compile gasket.ko/apex.ko for ${KVER}." >&2
fi

if [[ "${EUID}" -ne 0 ]]; then
  echo "Please run as root: sudo $0" >&2
  exit 1
fi

echo "Verifying SHA256 checksums..."
(cd "${SCRIPT_DIR}" && sha256sum -c SHA256SUMS)

echo "Installing gasket.ko and apex.ko into /lib/modules/${KVER}/extra/..."
mkdir -p "/lib/modules/${KVER}/extra"
install -m 0644 "${SCRIPT_DIR}/gasket.ko" "/lib/modules/${KVER}/extra/gasket.ko"
install -m 0644 "${SCRIPT_DIR}/apex.ko" "/lib/modules/${KVER}/extra/apex.ko"

echo "Configuring auto-load and udev permissions..."
install -m 0644 "${SCRIPT_DIR}/apex.conf" /etc/modules-load.d/apex.conf
install -m 0644 "${SCRIPT_DIR}/65-apex.rules" /etc/udev/rules.d/65-apex.rules

depmod -a
modprobe gasket
modprobe apex
udevadm control --reload-rules
udevadm trigger

echo "Done! Checking /dev/apex_*:"
ls -la /dev/apex_* 2>/dev/null || echo "No /dev/apex_* found yet (check 'lspci | grep Global' and 'dmesg | grep -i apex')."
