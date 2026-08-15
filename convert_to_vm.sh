#!/bin/bash
# ============================================================
# 将 ISO 转换为 VM 磁盘镜像 (VMware / VirtualBox / Hyper-V)
# ============================================================

set -e

ISO_FILE="/wechat/wechat-system.iso"
VM_DIR="/wechat/vm-images"
DISK_SIZE="8G"
IMAGENAME="WeChat-Debian"

echo "========================================="
echo "  ISO → VM 磁盘镜像转换工具"
echo "========================================="

# ---- 安装依赖 ----
echo "[0/6] 检查依赖 ..."
which qemu-img >/dev/null 2>&1 || apt-get install -y -qq qemu-utils
which unsquashfs >/dev/null 2>&1 || apt-get install -y -qq squashfs-tools
which partprobe >/dev/null 2>&1 || apt-get install -y -qq parted
which grub-install >/dev/null 2>&1 || apt-get install -y -qq grub-pc-bin

# ---- 创建镜像 ----
echo "[1/6] 创建 ${DISK_SIZE} 稀疏磁盘镜像 ..."
rm -rf "${VM_DIR}"
mkdir -p "${VM_DIR}"

qemu-img create -f raw "${VM_DIR}/disk.raw" "${DISK_SIZE}" >/dev/null

# ---- 分区 ----
echo "[2/6] 分区 (单分区 + MS-DOS 分区表) ..."
parted -s "${VM_DIR}/disk.raw" mklabel msdos
parted -s "${VM_DIR}/disk.raw" mkpart primary ext4 1MiB 100%
parted -s "${VM_DIR}/disk.raw" set 1 boot on

# ---- 映射到 loop 设备 ----
LOOPDEV=$(losetup --show -f -P "${VM_DIR}/disk.raw")
echo "    -> 映射到 ${LOOPDEV}"

# ---- 格式化 ----
echo "[3/6] 格式化 ext4 ..."
mkfs.ext4 -q -F "${LOOPDEV}p1" >/dev/null 2>&1

# ---- 挂载 + 解压 squashfs ----
echo "[4/6] 解压系统文件到磁盘 (可能需要几分钟) ..."
mkdir -p "${VM_DIR}/rootfs"
mount "${LOOPDEV}p1" "${VM_DIR}/rootfs"

# 从 ISO 提取 initrd 和内核
mkdir -p /tmp/iso-extract
mount -o loop "${ISO_FILE}" /tmp/iso-extract 2>/dev/null

unsquashfs -f -d "${VM_DIR}/rootfs" /tmp/iso-extract/live/filesystem.squashfs >/dev/null 2>&1

# 内核和 initrd 已经在 unsquashfs 里了（因为它们原本在 /boot 里）
# 确保 /boot 存在
ls "${VM_DIR}/rootfs/boot/" >/dev/null 2>&1 || echo "WARN: /boot missing"

umount /tmp/iso-extract

# ---- 准备 fstab ----
echo "[5/6] 配置 fstab + 安装 GRUB ..."
UUID=$(blkid -s UUID -o value "${LOOPDEV}p1")
# 确保 fstab 正确
cat > "${VM_DIR}/rootfs/etc/fstab" << EOF
# /etc/fstab
UUID=${UUID}    /    ext4    defaults,noatime    0    1
EOF

# ---- 挂载虚拟文件系统 + GRUB 安装 ----
mount --bind /dev "${VM_DIR}/rootfs/dev"
mount --bind /dev/pts "${VM_DIR}/rootfs/dev/pts"
mount --bind /proc "${VM_DIR}/rootfs/proc"
mount --bind /sys "${VM_DIR}/rootfs/sys"

chroot "${VM_DIR}/rootfs" /bin/bash -c "
    # 重建 initramfs
    update-initramfs -u -k all 2>/dev/null || true
    # 安装 GRUB 到 MBR
    grub-install --target=i386-pc --boot-directory=/boot --recheck ${LOOPDEV} 2>/dev/null || true
    # 更新 GRUB 配置
    update-grub 2>/dev/null || true
"

# 清理
umount "${VM_DIR}/rootfs/dev/pts" 2>/dev/null || true
umount "${VM_DIR}/rootfs/dev" 2>/dev/null || true
umount "${VM_DIR}/rootfs/proc" 2>/dev/null || true
umount "${VM_DIR}/rootfs/sys" 2>/dev/null || true
umount "${VM_DIR}/rootfs" 2>/dev/null || true
losetup -d "${LOOPDEV}"
rmdir "${VM_DIR}/rootfs"

# ---- 转换为各格式 ----
echo "[6/6] 转换为 VM 格式 ..."

# VMware Workstation / ESXi (vmdk)
echo "    -> VMware: ${IMAGENAME}.vmdk"
qemu-img convert -f raw -O vmdk -o subformat=streamOptimized \
    "${VM_DIR}/disk.raw" "${VM_DIR}/${IMAGENAME}.vmdk" 2>/dev/null

# VirtualBox (vdi)
echo "    -> VirtualBox: ${IMAGENAME}.vdi"
qemu-img convert -f raw -O vdi \
    "${VM_DIR}/disk.raw" "${VM_DIR}/${IMAGENAME}.vdi" 2>/dev/null

# Hyper-V (vhdx)
echo "    -> Hyper-V: ${IMAGENAME}.vhdx"
qemu-img convert -f raw -O vhdx \
    "${VM_DIR}/disk.raw" "${VM_DIR}/${IMAGENAME}.vhdx" 2>/dev/null

# 清理 raw
rm -f "${VM_DIR}/disk.raw"

# ---- 结果 ----
echo ""
echo "========================================="
echo "  完成！生成文件："
echo "========================================="
ls -lh "${VM_DIR}/" | grep -v '^total'
echo ""
echo "使用说明："
echo "  VMware:    新建 VM → 使用已有虚拟磁盘 → 选择 .vmdk"
echo "  VirtualBox: 新建 VM → 使用已有的虚拟硬盘文件 → 选择 .vdi"
echo "  Hyper-V:   新建 VM → 连接虚拟硬盘 → 使用现有虚拟磁盘 → 选择 .vhdx"
echo ""
echo "  内存: 建议 ≥ 2GB  |  CPU: ≥ 2 核"
echo "  首次启动将在控制台引导设置 root/VNC/管理面板 密码"
echo "  作者：乾明 | 乾明工作室 | https://wanglin.gd.cn"
echo "========================================="
