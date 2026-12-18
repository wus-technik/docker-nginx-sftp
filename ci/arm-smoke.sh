#!/bin/bash
# OpenSSH requires seccomp, which QEMU user-mode cannot emulate. Use an
# isolated Linux VM with a real ARM kernel (including AArch32 support).
set -euo pipefail
image=$1
tmp=$(mktemp -d)
cleanup() {
    if [[ -n ${pid:-} ]]; then kill "$pid" || true; fi
    if [[ -n ${rootfs:-} ]]; then docker rm "$rootfs" >/dev/null; fi
    sudo rm -rf "$tmp"
}
trap cleanup EXIT
sudo apt-get update -qq
sudo apt-get install -y --no-install-recommends qemu-system-arm ipxe-qemu
base=$(awk '$1 == "FROM" {print $2; exit}' Dockerfile)
docker build --platform linux/arm64 -t smoke-vm - <<EOF
FROM $base
RUN apk add --no-cache linux-virt docker-engine iproute2 mkinitfs
RUN mkinitfs -F "base virtio ext4" -o /boot/initramfs-virt "\$(ls /lib/modules)"
COPY <<'INIT' /test-init
#!/bin/sh
set -ex
mount -t proc proc /proc
mount -t sysfs sys /sys
mount -t devtmpfs dev /dev
mkdir -p /dev/pts /sys/fs/cgroup /run
mount -t devpts devpts /dev/pts
mount -t cgroup2 none /sys/fs/cgroup
mount -t tmpfs tmpfs /run
modprobe virtio_net
ip link set lo up
ip link set eth0 up
ip addr add 10.0.2.15/24 dev eth0
exec dockerd --tls=false --host=tcp://10.0.2.15:2375 --log-level=error
INIT
RUN chmod +x /test-init
EOF
rootfs=$(docker create --platform linux/arm64 smoke-vm)
mkdir "$tmp/root"
docker export "$rootfs" | sudo tar -xf - -C "$tmp/root"
truncate -s 4G "$tmp/disk"
sudo mkfs.ext4 -q -F -d "$tmp/root" "$tmp/disk"
# Only the disposable runner can reach the VM. No guest internet access.
qemu-system-aarch64 -machine virt -cpu max -smp 2 -m 2048 -nographic -no-reboot \
    -kernel "$tmp/root/boot/vmlinuz-virt" -initrd "$tmp/root/boot/initramfs-virt" \
    -append 'console=ttyAMA0 root=/dev/vda rw modules=virtio_pci,virtio_blk,ext4 init=/test-init quiet' \
    -drive "file=$tmp/disk,if=virtio,format=raw" \
    -nic user,model=virtio-net-pci,restrict=on,hostfwd=tcp:127.0.0.1:12375-:2375 &
pid=$!
export SMOKE_CLIENT=nginx-sftp-smoke-client:latest
docker build --platform linux/arm64 -t "$SMOKE_CLIENT" - <<EOF
FROM $base
RUN apk add --no-cache openssh-client sshpass
EOF
host=tcp://127.0.0.1:12375
for i in {1..24}; do
    kill -0 "$pid"
    if timeout 4 docker -H "$host" info >/dev/null 2>&1; then break; fi
    sleep 2
done
timeout 10 docker -H "$host" version
docker save "$image" "$SMOKE_CLIENT" | docker -H "$host" load
DOCKER_HOST=$host ./ci/smoke-test.sh "$image"
