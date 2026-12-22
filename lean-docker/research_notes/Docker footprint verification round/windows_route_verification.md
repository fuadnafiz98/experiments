# Windows route verification: one diskless Linux VM with per-layer host files on NTFS (as of 22 Dec 2026)

Evidence tags: **[code]** = read in a clone of the repository at the commit given; **[doc]** = primary vendor documentation; **[issue]** = GitHub issue; **[snippet]** = search-result summary or secondary source, not read in full.

Commits read: microsoft/WSL `61f5ab0` (22 Dec 2026), microsoft/hcsshim `0004f18` (17 Dec 2026), microsoft/openvmm `6432d34` (21 Dec 2026), containers/libkrun `04d1f05` (21 Dec 2026), moby/moby `18a6432a0` (21 Dec 2026), containerd/containerd `8f7d548` (20 Dec 2026), microsoft/WSL2-Linux-Kernel branches `linux-msft-wsl-6.18.y` and `linux-msft-wsl-6.6.y`.

Nothing in this file was run on Windows. Every statement about runtime behaviour on a Windows PC is either quoted from code/docs or marked as inference.

---

## 1. HCS route: can a third-party app create a Linux utility VM, and can WSL / WSLC be used instead?

### Takeaway
Calling HCS directly needs an administrator token or membership of the Hyper-V Administrators group; WSL and WSLC avoid this only because a SYSTEM service (`wslservice.exe`) creates the VM on the user's behalf, so a third party must ship its own elevated service or borrow WSL's. The public WSLC SDK is container-level only (Session → Container → Process) and gives no VM, disk or root-namespace control, but WSLC itself already runs stock `containerd` + `dockerd` in its VM and the WSL 6.18 kernel already has everything a per-layer-file design needs (EROFS with file-backed mounts, loop, overlayfs, virtio-pmem, virtiofs).

### Cited Findings

**Privileges for HCS**
- [doc] HCS error `HCS_E_ACCESS_DENIED`: "Insufficient privileges. Only administrators or users that are members of the Hyper-V Administrators user group are permitted to access virtual machines or containers." — [HCS HRESULT reference](https://learn.microsoft.com/en-us/virtualization/api/hcs/reference/hcshresult)
- [doc] The HCS overview and `HcsCreateComputeSystem` / `HcsGrantVmAccess` pages state no edition or feature requirement; `HcsGrantVmAccess` "adds an entry to a files ACL that grants access to the user account used to run the VM". The client must create VHDs, networking and hv sockets itself. — [HCS overview](https://learn.microsoft.com/en-us/virtualization/api/hcs/overview), [HcsGrantVmAccess](https://learn.microsoft.com/en-us/virtualization/api/hcs/reference/hcsgrantvmaccess)
- [doc] "WslService is a session 0 service, running as SYSTEM. Its job is to manage WSL sessions, communicate with the WSL2 virtual machine". Clients reach it over COM (`ILxssUserSession`). — [WSL doc/wslservice.exe.md](https://github.com/microsoft/WSL/blob/61f5ab0/doc/docs/technical-documentation/wslservice.exe.md)
- [doc] WSLC: clients "call into 'wslservice.exe', which is a privileged Windows service. That service has the capability to create virtual machines (via HCS)"; sessions run "in a less privileged process than wslservice.exe". — [WSLC architecture deep dive](https://devblogs.microsoft.com/commandline/wslc-architecture-deep-dive/)
- [code] hcsshim's functional tests refuse to run unless elevated ("tests must be run in an elevated context"). — [hcsshim test/functional/main_test.go](https://github.com/microsoft/hcsshim/blob/0004f18/test/functional/main_test.go)
- [code] WSLC session access check: an elevated token may open any session; a non-elevated token only sessions of the same SID and not elevated ones (`ERROR_ELEVATION_REQUIRED`). Creating a session needs no elevation. — [WSLCSessionManager.cpp L560-620](https://github.com/microsoft/WSL/blob/61f5ab0/src/windows/service/exe/WSLCSessionManager.cpp)

**How WSL / WSLC build the VM (HCS document)**
- [code] All HCS calls are in one place: `HcsCreateComputeSystem`, `HcsModifyComputeSystem`, `HcsGrantVmAccess`. — [src/windows/common/hcs.cpp](https://github.com/microsoft/WSL/blob/61f5ab0/src/windows/common/hcs.cpp)
- [code] WSLC boot: `request.Boot.Method = Arm64 ? Uefi : LinuxDirect`; on x64 the initrd is `tools\<initrd>` passed directly; on Arm64 the initrd is copied next to the boot files for UEFI boot. Kernel modules come from a read-only `tools\artifacts.vhd`; the root is a read-only `system.vhd`. — [WSLCVirtualMachineHost.cpp L120-200](https://github.com/microsoft/WSL/blob/61f5ab0/src/windows/service/exe/WSLCVirtualMachineHost.cpp)
- [code] Disks go on a single SCSI controller `"0"`; each attachment is `Type = VirtualDisk` with `ReadOnly`, `SupportCompressedVolumes = true`, `AlwaysAllowSparseFiles = true`, `SupportEncryptedFiles = true`; `GrantVmAccess` is called per file. Hot-add after boot uses `AddVhdWithAccess` (VHD/VHDX) or `AddPassThroughDiskWithRetry` (physical disk, taken offline first). — [HcsVirtualMachineBackend.cpp L321-401, L908-936](https://github.com/microsoft/WSL/blob/61f5ab0/src/windows/common/HcsVirtualMachineBackend.cpp)
- [code] WSL caps disks at `c_maximumDisks = 254` on controller 0 and returns `WSL_E_TOO_MANY_DISKS_ATTACHED` beyond that. — [IVirtualMachineBackend.h L41](https://github.com/microsoft/WSL/blob/61f5ab0/src/windows/common/IVirtualMachineBackend.h), [VirtualMachineBackend.cpp](https://github.com/microsoft/WSL/blob/61f5ab0/src/windows/common/VirtualMachineBackend.cpp)
- [code] Memory knobs passed to HCS: `AllowOvercommit`, `EnableDeferredCommit`, `EnableColdDiscardHint`. Guest channel is hv_socket. — [HcsVirtualMachineBackend.cpp L155-174, L441](https://github.com/microsoft/WSL/blob/61f5ab0/src/windows/common/HcsVirtualMachineBackend.cpp)
- [code] The classic WSL2 VM mounts its system distro from a **file as virtio-pmem** (`MountFileAsPersistentMemory(SystemDistroPath, readOnly=true)`), or over SCSI at VM creation. — [WslCoreVm.cpp L534-541, L1877-1887](https://github.com/microsoft/WSL/blob/61f5ab0/src/windows/service/exe/WslCoreVm.cpp)
- [code] virtio devices (virtiofs, virtio-net, virtio-pmem) are not HCS built-ins: WSL adds them as `VirtualMachine/Devices/FlexibleIov/` entries with `HostingModel = ExternalRestricted`, served by an out-of-process COM device host (`IWslDeviceHost`). The device host is `wsldevicehost.dll`, which the build takes prebuilt from the NuGet package `Microsoft.WSL.DeviceHost` 1.2.71; only a proxy stub is in the repository. — [DeviceHostProxy.cpp L28-31, L239-277, L424](https://github.com/microsoft/WSL/blob/61f5ab0/src/windows/common/DeviceHostProxy.cpp), [packages.config](https://github.com/microsoft/WSL/blob/61f5ab0/packages.config), [CMakeLists.txt L175-181, L276](https://github.com/microsoft/WSL/blob/61f5ab0/CMakeLists.txt)
- [code] "HCS does not support removing persistent memory devices … all persistent memory devices are added during VM creation, so any failure terminates the VM." — [HcsVirtualMachineBackend.cpp L1062-1066](https://github.com/microsoft/WSL/blob/61f5ab0/src/windows/common/HcsVirtualMachineBackend.cpp)
- [code] WSL has a backend abstraction with `enum class BackendKind { Hcs, OpenVmm }`; `CreateVirtualMachineBackend(BackendKind::OpenVmm)` currently throws `ERROR_NOT_SUPPORTED`. — [IVirtualMachineBackend.h L46-50](https://github.com/microsoft/WSL/blob/61f5ab0/src/windows/common/IVirtualMachineBackend.h), [VirtualMachineBackend.cpp L101-125](https://github.com/microsoft/WSL/blob/61f5ab0/src/windows/common/VirtualMachineBackend.cpp)

**WSLC storage and engine (this settles the open question from round 1)**
- [code] WSLC starts **stock `/usr/bin/containerd`** (`--root /var/lib/docker/containerd/daemon`) and then **`/usr/bin/dockerd --containerd /run/containerd/containerd.sock`** inside the session VM, waits for the log line "API listen on /var/run/docker.sock", and drives it through an internal Docker HTTP client (`DockerHTTPClient`, `DockerEventTracker`). The only daemon.json it writes is `{"features":{"cdi":true}}`. — [WSLCSession.cpp L842-870](https://github.com/microsoft/WSL/blob/61f5ab0/src/windows/wslcsession/WSLCSession.cpp), [WSLCSessionRuntime.cpp L27](https://github.com/microsoft/WSL/blob/61f5ab0/src/windows/wslcsession/WSLCSessionRuntime.cpp), [WSLCInit.cpp L134-146](https://github.com/microsoft/WSL/blob/61f5ab0/src/linux/init/WSLCInit.cpp)
- [code] `ConfigureStorage`: if no storage path is given, `/var/lib/docker` is a **tmpfs** ("use a tmpfs for convenience"); otherwise `storage.vhdx` is created with `CreateVhd(path, MaximumStorageSizeMb, sid, sparse=false, fixed=false)`, attached over SCSI, formatted with `mkfs.ext4`, and mounted `ext4` with option **`discard`**. Swap is a separate ephemeral `swap.vhdx`. — [WSLCSession.cpp L675-760](https://github.com/microsoft/WSL/blob/61f5ab0/src/windows/wslcsession/WSLCSession.cpp)
- [issue] Measured on WSL 3.0.5: after deleting everything, `storage.vhdx` stayed at about 4.33 GiB (round-1 finding, consistent with the non-sparse create above). — [WSL#42454](https://github.com/microsoft/WSL/issues/42454) (not re-read this round; GitHub issue pages for this repo were blocked except through one fetch tool)
- [doc] "Each WSLC session has its own storage VHD"; Windows-path volumes go over virtiofs; "Compared to plan9, virtiofs is about twice as fast"; VHD volumes are hot-added disks. — [WSLC architecture deep dive](https://devblogs.microsoft.com/commandline/wslc-architecture-deep-dive/)

**Public API for WSLC**
- [doc] The WSL container API is "layered as Session → Container → Process", shipped as NuGet `Microsoft.WSL.Containers` (C header `wslcsdk.h`, C#, C++/WinRT preview). — [WSL api-reference/index.md](https://github.com/microsoft/WSL/blob/61f5ab0/doc/docs/api-reference/index.md), [WSL container doc](https://learn.microsoft.com/en-us/windows/wsl/wsl-container)
- [code] `wslcsdk.h` exports session settings (name, storage path, CPU, memory, timeout, VHD requirements, GPU flag, host loopback), container create/start/stop/exec/inspect, image pull/import/load/push/tag/delete, networks, and `WslcCreateSessionVhdVolume`. It has no function to attach an arbitrary disk, mount a host folder into the VM root, run a process outside a container, or reach the Docker socket. — [src/windows/WslcSDK/wslcsdk.h](https://github.com/microsoft/WSL/blob/61f5ab0/src/windows/WslcSDK/wslcsdk.h)
- [code] The internal COM interface does have VM-level methods: `IWSLCSession::CreateRootNamespaceProcess`, `MountWindowsFolder`, `FormatVirtualDisk`, `MapVmPort`; `IWSLCVirtualMachine::AttachDisk(Path, ReadOnly) → Lun`, `DetachDisk`, `AddShare`. A comment says only the holder of the VM interface can operate on the VM. These are in `wslc.idl`, not in the SDK. — [src/windows/service/inc/wslc.idl L470-560, L739-862](https://github.com/microsoft/WSL/blob/61f5ab0/src/windows/service/inc/wslc.idl)
- [doc] Fixed VHDs are "not yet implemented" in the SDK (`WSLC_VHD_TYPE_FIXED` returns `E_NOTIMPL`); UDP port mappings likewise. — [not-yet-implemented-apis.md](https://github.com/microsoft/WSL/blob/61f5ab0/doc/docs/api-reference/c/not-yet-implemented-apis.md)

**Using classic WSL2 as the VM**
- [code] WSL kernel 6.18.64.1 config (x86): `CONFIG_EROFS_FS=m`, `CONFIG_EROFS_FS_BACKED_BY_FILE=y`, `CONFIG_EROFS_FS_ZIP=y`, `CONFIG_BLK_DEV_LOOP=y`, `CONFIG_OVERLAY_FS=y`, `CONFIG_VIRTIO_PMEM=y`, `CONFIG_FS_DAX=y`, `CONFIG_VIRTIO_FS=y`, `CONFIG_FUSE_DAX=y`, `CONFIG_FUSE_PASSTHROUGH=y`, `CONFIG_DM_VERITY=y`, `CONFIG_VIRTIO_BLK=y`, `CONFIG_BLK_DEV_NBD=m`, `CONFIG_SQUASHFS=y`, `CONFIG_XFS_FS=y`, `CONFIG_BTRFS_FS=m`, `CONFIG_PAGE_REPORTING=y`, `CONFIG_HYPERV_BALLOON=y`; `CONFIG_BLK_DEV_UBLK` and `CONFIG_VIRTIO_BALLOON` are not set. — [config-wsl, linux-msft-wsl-6.18.y](https://raw.githubusercontent.com/microsoft/WSL2-Linux-Kernel/linux-msft-wsl-6.18.y/arch/x86/configs/config-wsl)
- [code] WSL kernel 6.6.107.1 config has `CONFIG_EROFS_FS=m` but no `CONFIG_EROFS_FS_BACKED_BY_FILE` line (the option does not exist before Linux 6.12), so EROFS there needs a loop device. — [config-wsl, linux-msft-wsl-6.6.y](https://raw.githubusercontent.com/microsoft/WSL2-Linux-Kernel/linux-msft-wsl-6.6.y/arch/x86/configs/config-wsl)
- [code] WSL pins `Microsoft.WSL.Kernel` 6.18.64.2-1. — [packages.config](https://github.com/microsoft/WSL/blob/61f5ab0/packages.config)
- [doc] `wsl --mount --vhd <pathToVHD>` attaches a VHD directly; the page states "Administrator access is required to attach a disk to WSL 2"; only whole disks; only kernel-native filesystems; `--bare` attaches without mounting. — [Mount a Linux disk in WSL 2](https://learn.microsoft.com/en-us/windows/wsl/wsl2-mount-disk)
- [code] In the service, `AttachDisk` runs under the caller's impersonated token and selects `DiskType::VHD` or `PassThrough`; a comment elsewhere says "A pass-through (raw block device) attach is elevation-gated". I found no explicit elevation check for the VHD case in the service. — [LxssUserSession.cpp L734-754, L3563](https://github.com/microsoft/WSL/blob/61f5ab0/src/windows/service/exe/LxssUserSession.cpp)
- [code] `.wslconfig` keys `wsl2.virtiofs` and `wsl2.virtio9p` exist; defaults are `EnableVirtioFs = false`, `EnableVirtio9p = false`, `EnableSparseVhd = false`, default VHD size 1 TB. — [WslCoreConfig.h L270-281, L355-399](https://github.com/microsoft/WSL/blob/61f5ab0/src/windows/common/WslCoreConfig.h)
- [code] WSL launches a distro by mounting its ext4 VHD with options `discard,errors=remount-ro,data=ordered`. A comment in another file says the opposite ("WSL2 does not mount ext4 with 'discard'") while explaining why `--manage --compact` runs `e2fsck -f -y -E discard` offline before compaction. The two statements conflict inside the same repository. — [WslCoreVm.cpp L1182-1231](https://github.com/microsoft/WSL/blob/61f5ab0/src/windows/service/exe/WslCoreVm.cpp), [LxssUserSession.cpp L1960-1974](https://github.com/microsoft/WSL/blob/61f5ab0/src/windows/service/exe/LxssUserSession.cpp), [init/main.cpp L3034-3042](https://github.com/microsoft/WSL/blob/61f5ab0/src/linux/init/main.cpp)
- [doc] WSL's own security model: "It is not a security sandbox"; distributions of one Windows user "can share a utility virtual machine". — [WSL doc/security.md](https://github.com/microsoft/WSL/blob/61f5ab0/doc/docs/technical-documentation/security.md)

### Inferences
- A third-party runtime that owns HCS plumbing needs an installer-time admin step that installs a SYSTEM service (as WSL does) or adds the user to Hyper-V Administrators. Per-user, no-service operation directly on HCS is not possible according to the documented access rule.
- The cheapest way to get an HCS VM without admin rights at run time is to let WSL's service create it: either a custom WSL2 distro (classic WSL) or a WSLC session. Classic WSL gives root in the guest and therefore full control of mounts; the WSLC SDK does not.
- WSLC is not usable as the base for a per-layer-file design through its public API: storage layout is fixed (`/var/lib/docker` on one ext4 VHDX or tmpfs) and there is no public hook to add disks or run root-namespace commands. The internal COM interface could do it but is unversioned and undocumented.
- WSLC with a null storage path shows Microsoft already runs dockerd in a fully diskless VM (tmpfs data root); it is a test/convenience mode, not a product feature.
- The `BackendKind::OpenVmm` stub suggests Microsoft is preparing WSL to run on OpenVMM instead of HCS. There is no statement of intent or date; treat it as a signal only.
- Virtiofs on an own HCS VM would require either redistributing Microsoft's closed `wsldevicehost.dll` (licence not checked) or writing a FlexibleIov external device host against an interface that is only documented by WSL's code. hcsshim/LCOW offers Plan 9 instead.

### Gaps
- Whether `HcsCreateComputeSystem` for a Linux VM works at all for a non-Microsoft caller on Windows 11 **Home** with only Virtual Machine Platform enabled, and whether the Hyper-V Administrators group exists on Home. No document found; needs a Windows Home PC.
- Whether `wsl --mount --vhd` works from a non-elevated prompt on WSL 3.x (docs say admin, service code gates only pass-through explicitly). Needs a Windows PC.
- Whether the 254-disk limit in WSL's code is honoured by HCS (hcsshim says 64 LUNs per controller, see section 2). Needs a Windows PC.
- Licence terms of the `Microsoft.WSL.DeviceHost` NuGet package were not read (nuget.org not in the allowed host list).
- Whether WSLC exposes the in-VM Docker socket on a Windows named pipe: not found in the SDK header; the CLI and service code were not read end to end.

---

## 2. Layer attach on HCS: SCSI, VPMem / virtio-pmem, VHD wrapper cost, shares

### Takeaway
HCS attaches only VHD/VHDX files or physical disks to SCSI, but a fixed VHD is exactly raw data plus one 512-byte footer, and hcsshim's `tar2ext4 -vhd` does precisely that, so an EROFS layer blob becomes attachable for 512 extra bytes. SCSI hot-add at run time is proven by WSL/WSLC; limits are 64 LUNs × 4 controllers in hcsshim versus a 254-LUN single controller in WSL's code (conflict), and VPMem/virtio-pmem cannot be removed once added, which makes SCSI the only add-and-remove block path on HCS.

### Cited Findings
- [code] hcsshim `ConvertToVhd` "converts given io.WriteSeeker to VHD, by appending the VHD footer with a fixed size"; the footer struct is cookie `conectix`, `DiskType = 2` (fixed), `DataOffset = -1`, 427 reserved bytes, i.e. 512 bytes in total. `tar2ext4` options `AppendVhdFooter` and `OnlyAppendVhdFooter` ("not to convert but still to add a fixed VHD footer"). — [ext4/tar2ext4/tar2ext4.go L44-53, L347-366](https://github.com/microsoft/hcsshim/blob/0004f18/ext4/tar2ext4/tar2ext4.go), [ext4/tar2ext4/vhdfooter.go](https://github.com/microsoft/hcsshim/blob/0004f18/ext4/tar2ext4/vhdfooter.go)
- [code] hcsshim: "numLUNsPerController is the maximum number of LUNs per controller, fixed by Hyper-V" = 64; `MaxSCSIControllers = len(ScsiControllerGuids)`; without VPMem an LCOW UVM gets `scsiControllerCount = 4`. — [internal/controller/device/scsi/types.go](https://github.com/microsoft/hcsshim/blob/0004f18/internal/controller/device/scsi/types.go), [internal/uvm/constants.go](https://github.com/microsoft/hcsshim/blob/0004f18/internal/uvm/constants.go), [internal/uvm/create_lcow.go L947-948](https://github.com/microsoft/hcsshim/blob/0004f18/internal/uvm/create_lcow.go)
- [code] WSL: `c_maximumDisks = 254`, controller index must be 0. — [IVirtualMachineBackend.h](https://github.com/microsoft/WSL/blob/61f5ab0/src/windows/common/IVirtualMachineBackend.h); conflicts with hcsshim's 64 per controller above.
- [code] hcsshim VPMem: `MaxVPMEMCount = 128`, `DefaultVPMEMCount = 64`; `AddVPMem` issues run-time `RequestTypeAdd` / `RequestTypeRemove` modifications; a multi-mapped variant packs several layers into one device (`vpmem_mapped.go`). On arm64 `vPmemCount = 0` and KernelDirect is off ("KernelDirectBoot is currently not supported by Hyper-V on arm64"). — [internal/vm/vmutils/constants.go](https://github.com/microsoft/hcsshim/blob/0004f18/internal/vm/vmutils/constants.go), [internal/uvm/vpmem.go](https://github.com/microsoft/hcsshim/blob/0004f18/internal/uvm/vpmem.go), [internal/uvm/create_lcow.go L114-122](https://github.com/microsoft/hcsshim/blob/0004f18/internal/uvm/create_lcow.go), [internal/builder/vm/lcow/boot.go L90-95](https://github.com/microsoft/hcsshim/blob/0004f18/internal/builder/vm/lcow/boot.go)
- [code] WSL's virtio-pmem path (through the external device host) takes a plain file path plus read-only flag, and WSL states HCS cannot remove such devices (quoted in section 1). — [GuestDeviceManager.cpp L115-118](https://github.com/microsoft/WSL/blob/61f5ab0/src/windows/common/GuestDeviceManager.cpp)
- [code] LCOW host shares are Plan 9 (`Plan9: &hcsschema.Plan9{}`, port 564); the hcsshim tree has `plan9.go` and `vsmb.go` under `internal/uvm` and no virtiofs code (grep for "virtiofs" in non-test Go sources returned nothing). — [internal/uvm/create_lcow.go L398, L626](https://github.com/microsoft/hcsshim/blob/0004f18/internal/uvm/create_lcow.go), [internal/vm/vmutils/constants.go L68-69](https://github.com/microsoft/hcsshim/blob/0004f18/internal/vm/vmutils/constants.go)
- [code] WSL shares: Plan 9 over hv_socket by default, virtio-9p or virtiofs optional; virtiofs "aggregate" devices carry several Windows folders as children of one device, added and removed at run time (`AddVirtiofsChild` / `RemoveVirtiofsChild`); WSLC adds its shares with mount option `metadata`. — [HcsVirtualMachineBackend.cpp L1187-1200, L1504-1523, L1629-1636](https://github.com/microsoft/WSL/blob/61f5ab0/src/windows/common/HcsVirtualMachineBackend.cpp), [WSLCVirtualMachineHost.cpp L395-451](https://github.com/microsoft/WSL/blob/61f5ab0/src/windows/service/exe/WSLCVirtualMachineHost.cpp)
- [doc] containerd's EROFS snapshotter mounts layers with "a file-backed mount where the kernel supports one (Linux 6.12 and later) and otherwise attaches loop devices"; rw layers can be fixed-size block images via `default_size`; each snapshot directory holds one `layer.erofs` (plus `device-0.blob` in tar-index mode). — [containerd docs/snapshotters/erofs.md](https://github.com/containerd/containerd/blob/8f7d548/docs/snapshotters/erofs.md)
- [code] moby `main` handles containerd Mount-Manager activations for snapshotters such as EROFS ("a view of a single erofs layer", "the erofs layers … and left the rest (e.g. the overlay over them) to the caller"). — [moby daemon/snapshotter/mount.go L214-227](https://github.com/moby/moby/blob/18a6432a0/daemon/snapshotter/mount.go)

### Inferences
- "EROFS image + 512-byte footer = valid fixed VHD" follows from the hcsshim code for ext4; the same function works on any byte stream. The guest sees a block device 512 bytes shorter than the file, which EROFS ignores. Per-layer wrapper cost on HCS SCSI is therefore 512 bytes, not a VHDX header.
- For one long-lived guest, SCSI hot-add is the only HCS block path that allows both adding and removing layers. With 64–254 slots and typical images of 5–15 layers, one device per layer runs out after a few dozen images; a real design must merge several layers per device (as hcsshim's multi-mapped VPMem does) or avoid block devices altogether.
- The alternative that avoids all device-count limits is to expose a host directory of layer files over a share and mount each file in the guest (EROFS file-backed mount on Linux ≥ 6.12, or loop). Then a layer is an ordinary NTFS file with zero wrapper and no HCS modification per layer. Its correctness and speed over WSL's 9p/virtiofs are untested (see Gaps).
- The moby code path above indicates that dockerd with the containerd image store can run on the EROFS snapshotter; which released Engine version first contains it was not checked.

### Gaps
- Read-only sharing of one layer VHD by two VMs at once: no code or doc found either way.
- Whether EROFS file-backed mounts and loop devices work over WSL's 9p (`/mnt/c`) or virtiofs, including mmap, direct I/O and page-cache behaviour, and at what speed. Needs a Windows PC.
- Raw-file attach through HCS without a VHD footer: not present in WSL or hcsshim; cannot be excluded for undocumented schema fields.
- vSMB applies to Windows guests in hcsshim; I did not find it used for Linux guests.

---

## 3. Discard and reclaim: sparse VHDX, NTFS limits, and what per-layer files avoid

### Takeaway
Online reclaim from one big guest disk on Windows is still unreliable: WSL's sparse VHD remains "experimental", the 2023 corruption issue is open without a root cause, and a 20 Dec 2026 issue shows a sparse VHDX hitting NTFS's extent limit (1.07 million extents, write failures with 528 GB free), for which the only advice given was to turn sparse off on NTFS or use ReFS. Immutable layer files written once and deleted whole avoid discard, sparse files and VHDX metadata entirely; only the writable part needs a policy.

### Cited Findings
- [code] WSL creates VHDX files with 1 MB block size; sparse mode sets `CREATE_VIRTUAL_DISK_FLAG_SPARSE_FILE | CREATE_VIRTUAL_DISK_FLAG_SUPPORT_SPARSE_FILES_ANY_FS` and emits the warning "Sparse VHDs are currently experimental." — [WslCoreFilesystem.cpp L63-106](https://github.com/microsoft/WSL/blob/61f5ab0/src/windows/common/WslCoreFilesystem.cpp), [Resources.resw L1240](https://github.com/microsoft/WSL/blob/61f5ab0/localization/strings/en-US/Resources.resw)
- [issue] WSL#42581 (opened 20 Dec 2026, open, label Backlog): "Sparse VHDX fragments to 1.07M NTFS extents in five weeks, then writes fail with I/O errors (NTFS event 161) while the host disk has 528 GB free". The one non-author reply (Feng Wang, shown as "Contributor", 21 Dec 2026): "The original issue you are seeing is a NTFS limitation."; "If your workload can be this fragmented, it's best to disable sparse mode when backing with NTFS," "or put the distro vhdx on a physical ReFS."; "For the BAT issue, I'll forward it to internal teams for further investigation." — [WSL#42581](https://github.com/microsoft/WSL/issues/42581)
- [issue] WSL#10609 (opened Oct 2023, still open): no Microsoft maintainer has stated a root cause; maintainers only asked for logs (Oct 2023) and added a "file system" label (May 2026). User theories (TRIM, unclean shutdown, full host disk) are unconfirmed; one user could not reproduce on WSL 3.0.3 (Nov 2026). — [WSL#10609](https://github.com/microsoft/WSL/issues/10609)
- [doc] "Large and highly fragmented sparse files can exceed the NTFS limitation on disk extents before available space is used." — [Sparse File Operations](https://learn.microsoft.com/en-us/windows/win32/fileio/sparse-file-operations)
- [doc] NTFS attribute list "has a hard limit … the upper limitation of the attribute list is 256kb"; when it is full, "additional file fragments cannot be created" and the error is "The requested operation could not be completed due to a file system limitation"; sparse and compressed files are the typical victims and defragmentation does not help. — [The Four Stages of NTFS File Growth, Part 2](https://learn.microsoft.com/en-us/archive/blogs/askcore/the-four-stages-of-ntfs-file-growth-part-2)
- [snippet] `FSCTL_SET_ZERO_DATA` on sparse/compressed files deallocates in compression-unit-aligned chunks. — [MS-FSA FSCTL_SET_ZERO_DATA](https://learn.microsoft.com/en-us/openspecs/windows_protocols/ms-fsa/251cc142-a19b-4f17-898c-05f743f08442) (page not opened; search summary only)
- [code] WSLC mounts its storage VHDX with `discard`, yet the VHDX is created non-sparse (section 1), and the measured file stayed at 4.33 GiB after everything was deleted [issue WSL#42454].
- [code] `wsl --manage <distro> --compact` exists and first runs an offline `e2fsck -f -y -E discard` so that "the host can reclaim the freed blocks", then compacts the VHD. — [WslClient.cpp L872-901](https://github.com/microsoft/WSL/blob/61f5ab0/src/windows/common/WslClient.cpp), [LxssUserSession.cpp L1960-1974](https://github.com/microsoft/WSL/blob/61f5ab0/src/windows/service/exe/LxssUserSession.cpp)
- [doc] Docker Desktop 4.100: "Added sparse raw disk format (DockerDesktop.raw) for new Docker VMM installations, replacing VHDX to prevent meta.db corruption; existing installations are unaffected." An earlier note: "Improved VM disk creation speed and reduced host disk space usage by skipping unnecessary inode table zeroing on sparse and pre-zeroed storage." — [Docker Desktop release notes](https://docs.docker.com/desktop/release-notes/)
- [code] OpenVMM's raw-file disk backend reports `UnmapBehavior::Ignored` (guest discard is a no-op); fixed VHD1 likewise; its user-mode VHDX layer reports `Zeroes`/`Unspecified`. — [disk_file/src/lib.rs L285-307](https://github.com/microsoft/openvmm/blob/6432d34/vm/devices/storage/disk_file/src/lib.rs), [disk_vhd1/src/lib.rs L236](https://github.com/microsoft/openvmm/blob/6432d34/vm/devices/storage/disk_vhd1/src/lib.rs), [disklayer_vhdx/src/lib.rs L124-126](https://github.com/microsoft/openvmm/blob/6432d34/vm/devices/storage/disklayer_vhdx/src/lib.rs)
- [code] libkrun's virtio-blk advertises `VIRTIO_BLK_F_DISCARD` and calls `discard_to_any` on the backing file. — [block/device.rs L335-354](https://github.com/containers/libkrun/blob/04d1f05/src/devices/src/virtio/block/device.rs), [block/worker.rs L564-576](https://github.com/containers/libkrun/blob/04d1f05/src/devices/src/virtio/block/worker.rs)

### Inferences
- A non-sparse dynamic VHDX does not shrink on guest discard; space returns only through explicit compaction. This matches the WSLC measurement and the existence of `--compact`, but I did not find a Microsoft document that states the mechanism.
- The NTFS extent problem is structural for any hole-punched host file (sparse VHDX or sparse raw), because every punched range splits an extent. Docker's new `DockerDesktop.raw` is exposed to the same NTFS limit under heavy churn; no report found yet (the format is five weeks old).
- Per-layer immutable files avoid all of it: each file is written once, sequentially, non-sparse, never modified, and removed with `DeleteFile`. Host usage equals the sum of file sizes rounded up to the 4 KiB cluster, and reclaim on delete is exact and immediate.
- The writable part can avoid discard too: one image file per container rw layer and per named volume, deleted on `docker rm` / `docker volume rm`. Space freed inside a live container or volume is then not returned until the object is deleted. Options without any sparse file: tmpfs upper for short-lived containers (RAM cost), or a size-capped non-sparse file that grows by appending (ext4/xfs online grow) and never shrinks.
- If discard-based reclaim is still wanted for volumes, ReFS / Dev Drive is the only host filesystem a Microsoft-side contributor recommended; nothing about ReFS behaviour was verified here.

### Gaps
- Root cause of WSL sparse VHD corruption: unknown (issue open, no maintainer diagnosis).
- Exact NTFS extent ceiling: the docs give the 256 KB attribute-list limit, not an extent count; the 1.07 M figure comes from one user report.
- ReFS / Dev Drive sparse and block-clone behaviour for VM disks: not researched.
- How `DockerDesktop.raw` is discarded on NTFS (online `discard`, `fstrim`, `FSCTL_SET_ZERO_DATA`): no public technical detail found.
- Whether libkrun's `discard_to_any` punches holes on Windows: implementation is in an external crate that I did not read.

---

## 4. WHP route: custom VMM on Windows Hypervisor Platform

### Takeaway
A WHP-based VMM is the only route with vendor documentation saying it runs without administrator rights, without a helper service, per-user and on Windows Home (Docker VMM), after a one-time admin step to enable the Windows Hypervisor Platform feature and reboot. Of the open-source bases, OpenVMM is the most complete on Windows (WHP on x64 and Arm64, Linux direct boot, virtio-fs with a Windows NTFS backend, virtio-pmem, virtio-blk, SCSI hot-add, MIT licence), but its raw-file disk ignores discard and the project says its focus is the OpenHCL paravisor; libkrun's Windows backend is still "in development".

### Cited Findings
- [doc] WHP "is available starting in the Windows April 2018 Update"; `WinHvPlatform.dll` exports C APIs; Arm64 support is discoverable via `WHvGetCapability` (`Arm64Support` bit). The API reference does not state any privilege requirement. — [WHP API definitions](https://learn.microsoft.com/en-us/virtualization/api/hypervisor-platform/hypervisor-platform)
- [doc] Docker VMM on Windows: "x86_64 (Arm isn't supported), with the Windows Hypervisor Platform …"; "A per-user installation can't [turn on features], so an administrator needs to enable Windows Hypervisor Platform if it isn't on already" (`Enable-WindowsOptionalFeature -Online -FeatureName HypervisorPlatform -All`, then restart); "Docker VMM also doesn't need administrator privileges, the privileged helper service, or docker-users group membership to run, and it's available on Windows Home and in per-user installations."; Hyper-V backend "is only available in all-users installation mode and requires administrator privileges"; table row "Runs the Linux VM with: The WSL 2 utility VM / Hyper-V / Windows Hypervisor Platform". — [Docker VMM docs](https://docs.docker.com/desktop/features/vmm/)
- [doc] Docker VMM limits on Windows: cannot bind-mount `\\wsl.localhost\` paths; Unix socket creation in a bind mount fails with EINVAL if the Windows path exceeds 107 bytes; MongoDB and Cassandra "may fail when using virtiofs"; "Each VMM stores its data in a separate disk image" in `%LOCALAPPDATA%\Docker\vm-data`. — [Docker VMM docs](https://docs.docker.com/desktop/features/vmm/)
- [doc] Release notes: Docker VMM GA; "Fixed the Docker VMM backend option on Windows ARM64 to appear correctly disabled"; "Improved the error shown when Docker VMM cannot use the Windows hypervisor, for example on some virtual machines where WSL 2 works"; "Docker VMM can now use more than 28GiB of host memory"; a fixed regression that "reduced container inbound network throughput to roughly 0.3 GB per second". — [Docker Desktop release notes](https://docs.docker.com/desktop/release-notes/)
- [doc] OpenVMM hosts: "Windows | x64 / Aarch64 | WHP", Linux KVM/MSHV, macOS Hypervisor.framework; features: Linux Direct Boot, virtio-fs, virtio-9p, virtio-net, virtio-pmem, VMBus storvsp/netvsp/vpci, NVMe; storage backends "raw img, VHD/VHDx, Linux blockdev, HTTP"; management "CLI, Interactive console, gRPC, ttrpc" marked "(evolving)" and "may change between releases"; single `openvmm.exe`. — [OpenVMM Guide: user_guide/openvmm.md](https://github.com/microsoft/openvmm/blob/6432d34/Guide/src/user_guide/openvmm.md)
- [doc] "Although it can function as a traditional VMM, OpenVMM's development is currently focused on its role in the OpenHCL paravisor." MIT licence. Workspace version 0.7.0. — [openvmm README](https://github.com/microsoft/openvmm/blob/6432d34/README.md), [LICENSE](https://github.com/microsoft/openvmm/blob/6432d34/LICENSE), [Cargo.toml L78-83](https://github.com/microsoft/openvmm/blob/6432d34/Cargo.toml)
- [doc] OpenVMM CLI: `--virtio-blk file:<path>` (1–256 queues), `--virtio-pmem <file>`, `--virtio-fs <tag>,<path>`, `--virtio-fs-shmem`, `--disk file:…,on=<scsi controller>`; interactive console `add-disk [--ro] … <PATH>` / `rm-disk` "hot add a disk to the VTL0 guest". — [cli.md](https://github.com/microsoft/openvmm/blob/6432d34/Guide/src/reference/openvmm/management/cli.md), [interactive_console.md](https://github.com/microsoft/openvmm/blob/6432d34/Guide/src/reference/openvmm/management/interactive_console.md)
- [code] OpenVMM virtiofs builds for `any(windows, target_os = "linux")` and uses the `lxutil` crate, which has a full Windows implementation (`fs.rs`, `symlink.rs`, `xattr.rs`, `readdir.rs`). — [virtiofs/src/lib.rs L5](https://github.com/microsoft/openvmm/blob/6432d34/vm/devices/virtio/virtiofs/src/lib.rs), [lxutil/src/windows](https://github.com/microsoft/openvmm/tree/6432d34/vm/devices/support/fs/lxutil/src/windows)
- [code] OpenVMM's kernel-VHD backend (`disk_vhdmp`) notes that attaching through the Windows VHD driver "Requires administrator privileges"; the pure user-mode backends (raw file, VHD1, VHDX layer) do not carry that note. — [disk_vhdmp/src/lib.rs L632](https://github.com/microsoft/openvmm/blob/6432d34/vm/devices/storage/disk_vhdmp/src/lib.rs)
- [doc] libkrun platform table: "Windows (in development) | x86_64 | Windows Hypervisor Platform". — [libkrun README L56](https://github.com/containers/libkrun/blob/04d1f05/README.md)
- [code] libkrun has a `src/whp` crate (1,065 lines, x86-64 registers and exits only, "Copyright 2026 Red Hat") and a Windows virtiofs passthrough of about 5,900 lines. — [src/whp/src/lib.rs](https://github.com/containers/libkrun/blob/04d1f05/src/whp/src/lib.rs), [virtio/fs/windows/passthrough.rs](https://github.com/containers/libkrun/blob/04d1f05/src/devices/src/virtio/fs/windows/passthrough.rs)
- [doc] crosvm: "Windows: WHPX (Windows Hypervisor Platform), HAXM (Intel)"; WHPX is "Tested upstream: no". — [crosvm README](https://github.com/google/crosvm/blob/main/README.md), [crosvm hypervisor/README.md](https://github.com/google/crosvm/blob/main/hypervisor/README.md)
- [doc] Cloud Hypervisor "Runs on KVM or MSHV" (Linux hosts); Windows appears only as a guest. — [cloud-hypervisor README](https://github.com/cloud-hypervisor/cloud-hypervisor/blob/main/README.md)
- [snippet] QEMU's WHPX docs say it accelerates "both x86_64 and arm64 Windows machines"; arm64 needs Windows 11 24H2 with 2025 updates; a QEMU feature request notes virtiofsd exists only for Linux/KVM hosts. — [QEMU WHPX docs](https://www.qemu.org/docs/master/system/whpx.html), [QEMU issue 623](https://gitlab.com/qemu-project/qemu/-/issues/623) (hosts not in the allowed list; search summaries only)

### Inferences
- "WHP partitions can be created by a standard user once the feature is enabled" rests on Docker's product documentation, not on a Microsoft statement. It is strong evidence but should be confirmed with a 20-line `WHvCreatePartition` test from a non-admin account on Home.
- Coexistence with WSL2 / Hyper-V / VBS: Docker VMM requires both Virtual Machine Platform and Windows Hypervisor Platform and offers WSL integration alongside, so both run on the same Microsoft hypervisor. The release note about "virtual machines where WSL 2 works" but WHP does not shows nested-virtualisation environments are a known failure case.
- An OpenVMM-based runtime could attach per-layer files three ways without any VHD wrapper: virtio-blk raw files at boot, SCSI hot-add at run time, or a virtio-fs share plus in-guest EROFS file-backed mounts. Only the last two work for a long-lived VM that pulls images after boot. Because OpenVMM's raw-file backend ignores unmap, any writable sparse raw disk would need a patch (hole punching through `FSCTL_SET_ZERO_DATA`) or the per-object-file policy from section 3.
- OpenVMM is an application built from many workspace crates with an evolving gRPC/ttrpc management interface; using it "as a library" means vendoring the workspace or driving `openvmm.exe` as a child process. There is no stable embedding API documented.
- Performance of WHP versus HCS for this workload: no numbers found. Docker's published speed-ups (round 1) compare Docker VMM with Apple Virtualization on a Mac, not with WSL 2 on Windows.

### Gaps
- No Microsoft document on WHP privilege requirements; needs a non-admin test on Home and Pro.
- No public technical description of Docker VMM on Windows (devices, virtiofs server, memory reclaim, discard path).
- OpenVMM on WHP/Arm64 Linux direct boot and virtio-fs DAX on Windows: listed as supported hosts/devices but not verified by running.
- crosvm's virtio-fs on Windows hosts: not determined (source layout fetch failed).
- virtiofsd-rs Windows port / WinFsp-based servers: nothing found beyond the statement that virtiofsd is Linux-only.

---

## 5. Bind mounts and volumes on Windows; virtiofs fidelity over NTFS

### Takeaway
Three independent Windows virtiofs servers now exist (Microsoft's closed `wsldevicehost`, OpenVMM's, libkrun's) and the two open ones store Linux owner, mode, special files and symlinks in the same NTFS extended attributes and reparse points that WSL's DrvFs uses, so a new runtime does not need to invent a fidelity scheme. Bind mounts of Windows paths remain slower than guest-native storage and carry NTFS semantics (per-directory case sensitivity, 107-byte socket paths, database failures), which is why rw layers and named volumes should be Linux filesystem images, not NTFS directories.

### Cited Findings
- [code] OpenVMM `lxutil` on Windows: "Linux specific attributes (such as a file's mode and owner, and special file types like fifos and device files) are only supported if metadata is enabled … and the underlying file system supports the required functionality (extended attributes and reparse points)"; "Linux permissions are not enforced, even if metadata is enabled"; without metadata "chmod only changes the read-only attribute" and "chown silently succeeds without taking any action"; "NTFS symlinks will be translated to a Unix-style path. WSL-style symlinks are returned as" stored; xattr names "are not case sensitive. They are stored as upper case in NTFS". — [lxutil/src/lib.rs L62-80, L153-160, L247-250, L386, L499-510](https://github.com/microsoft/openvmm/blob/6432d34/vm/devices/support/fs/lxutil/src/lib.rs)
- [code] libkrun Windows passthrough uses "extended attributes for Linux metadata and xattr emulation": `FileStatLxInformation`, `LX_FILE_METADATA_HAS_UID/GID/MODE`, `IO_REPARSE_TAG_LX_SYMLINK`, a packed `$KRUNXATTR` EA for all xattrs except `security.capability`, and a check that refuses symlink targets resolving outside the shared directory. — [virtio/fs/windows/passthrough.rs L3, L34-35, L72-75, L412-419](https://github.com/containers/libkrun/blob/04d1f05/src/devices/src/virtio/fs/windows/passthrough.rs)
- [code] WSLC mounts Windows folders through virtiofs with mount option `metadata` when the virtiofs feature flag is on, else Plan 9. — [WSLCVirtualMachineHost.cpp L395-451](https://github.com/microsoft/WSL/blob/61f5ab0/src/windows/service/exe/WSLCVirtualMachineHost.cpp)
- [doc] WSLC: "Compared to plan9, virtiofs is about twice as fast." — [WSLC architecture deep dive](https://devblogs.microsoft.com/commandline/wslc-architecture-deep-dive/)
- [doc] WSL mounts Windows drives via a Plan 9 server started by `wslservice.exe`; `mount -t drvfs` maps to "`plan9`, `virtio-plan9` or `virtiofs`" depending on `.wslconfig`; elevated and non-elevated processes get separate mount namespaces. — [WSL doc/drvfs.md](https://github.com/microsoft/WSL/blob/61f5ab0/doc/docs/technical-documentation/drvfs.md)
- [doc] Docker on the WSL 2 backend: "Linux containers only receive file change events, 'inotify events', if the original files are stored in the Linux filesystem"; "Performance is much higher when files are bind-mounted from the Linux filesystem … avoid `docker run -v /mnt/c/users:/users`". — [Docker Desktop WSL 2 best practices](https://docs.docker.com/desktop/features/wsl/best-practices/)
- [doc] Microsoft: "For the fastest performance speed, store your files in the WSL file system if you are working in a Linux command line". — [Working across file systems](https://learn.microsoft.com/en-us/windows/wsl/filesystems)
- [doc] NTFS per-directory case sensitivity exists since Windows 10 build 17107 (`fsutil.exe file setCaseSensitiveInfo <path> enable`), is exposed in WSL as xattr `system.wsl_case_sensitive`, and new directories inherit the flag from the parent (not in WSL 1). — [Case sensitivity](https://learn.microsoft.com/en-us/windows/wsl/case-sensitivity)
- [doc] Docker VMM: Unix socket in a bind mount fails if the Windows path is longer than 107 bytes; MongoDB/Cassandra may fail on virtiofs; release notes list fixes for "stale directory cache in Docker VMM that prevented detecting moved or new files" and "WSL/MSYS2 native symlink (LX symlink) handling". — [Docker VMM docs](https://docs.docker.com/desktop/features/vmm/), [Docker Desktop release notes](https://docs.docker.com/desktop/release-notes/)

### Inferences
- POSIX fidelity over NTFS with the metadata scheme: owner/group/mode and special files are stored but not enforced by Windows; symlinks work as LX reparse points without the Windows symlink privilege (they are not native NTFS symlinks); case sensitivity depends on the per-directory flag; hard links, `mmap` shared-write and `fsync` semantics were not verified. This is adequate for source-tree bind mounts, not for database data directories.
- Image layers must not be stored as unpacked NTFS directories: fidelity would depend on EAs on every file and per-file cluster rounding. Storing each layer as one EROFS file and each rw layer/volume as one ext4/xfs image file keeps full Linux semantics and makes NTFS see only large opaque files.
- File-change notification from Windows to the guest over virtiofs is not a solved problem in the sources read (Docker's notes show cache-staleness bugs; WSL docs say inotify only works for Linux-side files).

### Gaps
- Docker's gRPC FUSE → virtiofs history on Windows and any published Windows-specific bind-mount benchmarks: not researched this round.
- Symlink-privilege behaviour when a guest creates a symlink on a share without `metadata`: not checked.
- Throughput of `wsldevicehost` virtiofs versus OpenVMM/libkrun servers: no numbers.

---

## 6. Windows on Arm64

### Takeaway
On Arm64 only the WSL-brokered routes are known to work today: WSL boots through UEFI instead of kernel-direct, hcsshim disables KernelDirect and VPMem, Docker VMM and libkrun's WHP backend are x86-64 only, and OpenVMM and QEMU list WHP/Arm64 support that I could not verify by running. x86-64 images need user-mode emulation inside the Linux guest (qemu-user via binfmt_misc); there is no Rosetta equivalent and no performance data was found.

### Cited Findings
- [code] WSLC: `Boot.Method = Arm64 ? Uefi : LinuxDirect`; early console `pl011` on Arm64. — [WSLCVirtualMachineHost.cpp L128-168](https://github.com/microsoft/WSL/blob/61f5ab0/src/windows/service/exe/WSLCVirtualMachineHost.cpp)
- [code] WSL defaults: `EnableVirtio = !Arm64 || IsWindows11OrAbove()`, `EnableNestedVirtualization = !Arm64 && Windows 11`, `EnableHardwarePerformanceCounters = !Arm64`. — [WslCoreConfig.h L354-392](https://github.com/microsoft/WSL/blob/61f5ab0/src/windows/common/WslCoreConfig.h)
- [code] hcsshim on arm64: `kernelDirectSupported = false`, `vPmemCount = 0`. — [internal/uvm/create_lcow.go L117-122](https://github.com/microsoft/hcsshim/blob/0004f18/internal/uvm/create_lcow.go)
- [doc] Docker VMM: "Arm isn't supported"; on Windows ARM64 Docker Desktop falls back to WSL 2. — [Docker VMM docs](https://docs.docker.com/desktop/features/vmm/), [release notes](https://docs.docker.com/desktop/release-notes/)
- [doc] libkrun Windows backend: x86_64 only. — [libkrun README](https://github.com/containers/libkrun/blob/04d1f05/README.md)
- [doc] OpenVMM lists Windows Aarch64 on WHP; WHP exposes an `Arm64Support` capability bit. — [OpenVMM Guide](https://github.com/microsoft/openvmm/blob/6432d34/Guide/src/user_guide/openvmm.md), [WHP API definitions](https://learn.microsoft.com/en-us/virtualization/api/hypervisor-platform/hypervisor-platform)
- [snippet] Ubuntu's WSL docs describe `qemu-user-static` + `binfmt-support` for running x86_64 binaries on Arm devices; InfoWorld says WSL container tooling is "currently only verified for use on x64" although the author built and ran it on an Arm64 PC. — [Ubuntu on WSL: binfmt](https://documentation.ubuntu.com/wsl/latest/explanation/binfmt/), [InfoWorld](https://www.infoworld.com/article/4200182/wsl-container-a-quiet-revolution-for-windows-development.html) (search summaries only)

### Inferences
- A design that puts layer files behind a share and mounts them in the guest (no VPMem, no kernel-direct dependency) is the only one whose storage path is identical on x64 and Arm64.
- The WSL 6.18 Arm64 kernel config was not read; EROFS/loop options are assumed, not verified, for Arm64.

### Gaps
- FEX versus qemu-user speed for amd64 images on Snapdragon: no published numbers found.
- Whether OpenVMM Linux direct boot works on WHP/Arm64 (hcsshim's comment says Hyper-V lacks kernel-direct on arm64; OpenVMM implements its own loader).

---

## 7. Verdict: route comparison, recommended route, prototype experiment, and the zero-new-VMM quick win

### Takeaway
The route most likely to deliver "disk used ≈ image size, exact reclaim on delete" with the least new code is a hybrid: keep WSL's service-created VM (works on Home and Arm64, no admin at run time), run stock dockerd with the containerd EROFS snapshotter, and place the snapshotter's files on NTFS so each layer and each rw layer is one host file. Its single unverified assumption — that EROFS file-backed (or loop) mounts work correctly and fast over WSL's virtiofs/9p share — can be settled in an afternoon on a real PC; if it fails, the fallback inside WSL is per-layer VHD attach, and the long-term independent product route is a WHP VMM built on OpenVMM.

### Cited Findings (evidence each table cell rests on)
- HCS needs admin or Hyper-V Administrators [doc]; WSL/WSLC use a SYSTEM service [doc]. — [HCS HRESULT reference](https://learn.microsoft.com/en-us/virtualization/api/hcs/reference/hcshresult), [wslservice.exe.md](https://github.com/microsoft/WSL/blob/61f5ab0/doc/docs/technical-documentation/wslservice.exe.md)
- Docker VMM on WHP: no admin, no service, Home, per-user; feature enablement needs admin once; x86-64 only [doc]. — [Docker VMM docs](https://docs.docker.com/desktop/features/vmm/)
- WSLC runs stock containerd + dockerd; public SDK has no VM-level control [code]. — [WSLCSession.cpp](https://github.com/microsoft/WSL/blob/61f5ab0/src/windows/wslcsession/WSLCSession.cpp), [wslcsdk.h](https://github.com/microsoft/WSL/blob/61f5ab0/src/windows/WslcSDK/wslcsdk.h)
- WSL 6.18 kernel: EROFS (module) with file-backed mounts, loop, overlayfs, virtiofs [code]. — [config-wsl 6.18](https://raw.githubusercontent.com/microsoft/WSL2-Linux-Kernel/linux-msft-wsl-6.18.y/arch/x86/configs/config-wsl)
- containerd EROFS snapshotter: one `layer.erofs` per layer, file-backed mount on ≥ 6.12, rw layers as block images with `default_size` [doc]; moby `main` consumes it via the Mount Manager [code]. — [erofs.md](https://github.com/containerd/containerd/blob/8f7d548/docs/snapshotters/erofs.md), [moby mount.go](https://github.com/moby/moby/blob/18a6432a0/daemon/snapshotter/mount.go)
- Fixed VHD = data + 512-byte footer [code]; SCSI limits 64×4 (hcsshim) vs 254 (WSL) [code]. — [vhdfooter.go](https://github.com/microsoft/hcsshim/blob/0004f18/ext4/tar2ext4/vhdfooter.go), [scsi/types.go](https://github.com/microsoft/hcsshim/blob/0004f18/internal/controller/device/scsi/types.go), [IVirtualMachineBackend.h](https://github.com/microsoft/WSL/blob/61f5ab0/src/windows/common/IVirtualMachineBackend.h)
- OpenVMM: WHP x64/Arm64, virtio-fs on Windows, SCSI hot-add, raw-file unmap ignored, MIT, focus on OpenHCL [doc][code]. — [OpenVMM Guide](https://github.com/microsoft/openvmm/blob/6432d34/Guide/src/user_guide/openvmm.md), [disk_file](https://github.com/microsoft/openvmm/blob/6432d34/vm/devices/storage/disk_file/src/lib.rs)
- Sparse VHDX on NTFS: experimental, open corruption issue, extent-limit failure in Dec 2026 [issue]. — [WSL#42581](https://github.com/microsoft/WSL/issues/42581), [WSL#10609](https://github.com/microsoft/WSL/issues/10609)

### Inferences

**Route table** (every cell is my synthesis of the cited findings; "?" = cannot be known without a Windows PC)

| Route | Works on Home | Admin at install | Admin at run time | Layer-per-file attach mechanism | Exact reclaim on delete | Arm64 | Engineering effort | Biggest risk |
|---|---|---|---|---|---|---|---|---|
| **R0. WSL2 + stock dockerd, configuration only** | Yes (WSL) | WSL install only | No | None: layers inside a VHDX (optionally a second, disposable VHDX) | No. Space returns only on compaction or by deleting the whole data VHDX | Yes | Hours | Not the goal: VHDX never shrinks by itself; sparse mode discouraged on NTFS |
| **R1. WSL2 as VM + containerd EROFS snapshotter root on an NTFS share** (layer = `layer.erofs` file, rw layer = image file) | Yes | WSL install only | No | In-guest EROFS file-backed mount (or loop) of files under `/mnt/c/...` via virtiofs or 9p | Yes for layers and for deleted containers/volumes (plain file delete) | Yes (kernel config for Arm64 unverified) | Weeks: a WSL distro, config, a named-pipe proxy for the Docker socket | Untested: EROFS/loop over WSL virtiofs/9p (correctness, mmap, speed); shared VM with user's other distros; WSL updates can change behaviour |
| **R1b. WSL2 as VM + one fixed VHD per layer via `wsl --mount --vhd --bare`** | Yes | WSL install only | ? (docs say admin; code unclear) | SCSI hot-add of EROFS+512-byte-footer files | Yes | Yes | Weeks–months: host agent that attaches/detaches, snapshotter glue | 254 (or 64) device ceiling → must merge layers; possible elevation prompt per attach |
| **R2. Own HCS utility VM (LCOW style, hcsshim)** | ? (undocumented for third parties) | Yes: install a SYSTEM service or add user to Hyper-V Administrators | No (via own service) | SCSI hot-add of EROFS+footer VHDs; Plan 9 share (virtiofs needs Microsoft's closed device host) | Yes | Weak: no kernel-direct, no VPMem in hcsshim | Months: service, guest agent, networking, shares | Admin service contradicts "per-user"; Home support and virtiofs availability unverified |
| **R3. WSLC public SDK** | Yes | WSL ≥ 2.9.3 | No | None available: fixed `storage.vhdx` or tmpfs | No (4.33 GiB residue measured) | "only verified on x64" [snippet] | Low, but does not meet the goal | No VM-level API; no Docker socket in the SDK |
| **R4. Own VMM on WHP, based on OpenVMM** (libkrun as second choice) | Yes per Docker's docs | Yes once: enable Windows Hypervisor Platform + reboot | No | virtio-fs share + in-guest EROFS file-backed mount; or SCSI/virtio-blk raw files (no VHD wrapper needed) | Yes for layers; rw objects by file delete (raw-file discard is ignored in OpenVMM today) | Claimed by OpenVMM; Docker VMM and libkrun are x86-64 only | 4–8+ months: VMM integration, networking, socket/port forwarding, updates | OpenVMM is not positioned as an end-user VMM and has no stable embedding API; WHP non-admin use rests on Docker's docs only |

**Recommended route.** R1 first, because it is the only route whose open question can be answered with stock software and whose storage path is the same on Home, Pro and Arm64. If R1's experiment succeeds, the same guest-side design (snapshotter root on a host share, file-backed EROFS mounts) transfers unchanged to R4 later, so no work is lost when moving off WSL for isolation or product-independence reasons. R2 is not recommended: it adds an admin-installed service and depends on closed or undocumented pieces for virtiofs, without any storage advantage over R1/R4.

**Prototype experiment that settles R1 (one Windows 11 PC, x64, Home or Pro, WSL 3.x with kernel 6.18):**
1. `.wslconfig`: `[wsl2] virtiofs=true` (repeat the whole test with it off, i.e. Plan 9, and with `virtio9p=true`).
2. In any distro: `modprobe erofs`; build a test image with `mkfs.erofs` from a ~1 GB unpacked rootfs into `/mnt/c/leandocker/l1.erofs`.
3. `mount -t erofs -o ro /mnt/c/leandocker/l1.erofs /mnt/l1` (file-backed, no loop). If it fails, retry with `losetup -r` + block mount. Record which works.
4. Correctness: `sha256sum` every file against the source tree; run a binary from the mount (mmap path); stack three such mounts under overlayfs with an ext4-image upper stored on `/mnt/c` (created with `truncate` + `mkfs.ext4`, loop-mounted).
5. Speed: `fio` random and sequential read on the EROFS mount versus the same image on the distro's ext4 VHDX; cold and warm cache; time `find` + `cat` over the whole tree.
6. Engine: containerd ≥ 2.2 with the EROFS snapshotter and differ, snapshotter root on `/mnt/c/leandocker/snapshots`, dockerd from current moby with the containerd image store pointed at that snapshotter; `docker pull` three images sharing a base, `docker run`, `docker build`, `docker rm`, `docker rmi`.
7. Measure after each step from Windows: total bytes under `C:\leandocker` versus `docker image ls` sizes; confirm that `docker rmi` removes the files and free space returns immediately; confirm `ext4.vhdx` of the distro stays flat.
8. Failure probes: kill the VM (`wsl --shutdown`) during a pull and check for a consistent store; put the PC to sleep and resume; run with Defender real-time scanning on and off.
Pass criteria: file-backed or loop mount works on at least one share type; read throughput within roughly 2× of the VHDX baseline; host bytes within a few percent of image size; exact reclaim on delete.

**Zero-new-VMM quick win (R0), achievable today by configuration only:**
- A minimal WSL2 distro (for example an Alpine rootfs imported with `wsl --import`) running stock dockerd/containerd; keep the distro VHDX small by putting Docker's data root on a **second VHDX** attached with `wsl --mount --vhd <file> --name dockerdata`. Deleting and recreating that one file is an exact, instant "reclaim everything".
- Inside that data VHDX, use the containerd image store with the EROFS snapshotter (or, on overlayfs, containerd's `discard_unpacked_layers` so compressed blobs are not kept next to unpacked layers) to cut duplicate storage.
- Leave `sparseVhd` off on NTFS (per the advice in WSL#42581); reclaim periodically with `wsl --manage <distro> --compact`, which trims offline and then compacts.
- Expected overhead: disk used = high-water mark of the data VHDX between compactions, plus ext4 metadata (inode tables, journal) and VHDX block rounding at 1 MB. WSLC's empty store measured 4.33 GiB with default `mkfs.ext4` on its default size, which shows the fixed cost depends strongly on VHD size and mkfs options; no measurement exists for a small, tuned data VHDX. Reclaim is not exact and not automatic.

### Gaps

**Unverifiable without a real Windows machine**
- EROFS file-backed and loop mounts over WSL virtiofs and 9p: do they work, how fast, do they survive VM suspend and `wsl --shutdown`.
- `wsl --mount --vhd` without elevation on WSL 3.x; real SCSI device ceiling (64 vs 254).
- Third-party `HcsCreateComputeSystem` on Windows 11 Home; existence of Hyper-V Administrators group on Home.
- `WHvCreatePartition` from a standard user on Home and Pro with only Windows Hypervisor Platform enabled; behaviour with VBS/Memory Integrity on.
- OpenVMM on WHP: Linux direct boot, virtio-fs throughput on NTFS, SCSI hot-add under a Linux guest, Arm64.
- Actual on-disk size of a tuned small docker-data VHDX, and of a `storage.vhdx`-free WSLC session.
- Whether dockerd from a released Engine version (not `main`) runs on the EROFS snapshotter end to end, including BuildKit.

**Not researched / thin**
- ReFS and Dev Drive behaviour for sparse files and VM disks.
- Docker's Windows file-sharing history (gRPC FUSE → virtiofs) and Windows bind-mount benchmarks.
- crosvm device support on Windows hosts.

### Blocked hosts
- `api.github.com` for `microsoft/WSL` (REST and GraphQL refused for repositories not attached to the session); `github.com/microsoft/WSL/issues/*` and `github.com/containers/libkrun/releases` returned 403 through `curl`. Issues #42581 and #10609 were read through the fetch tool instead; #42454 was not re-read.
- `devblogs.microsoft.com` failed DNS in the fetch tool but worked through `curl`.
- Not attempted because outside the allowed list: `www.qemu.org`, `gitlab.com`, `nuget.org`, `chromium.googlesource.com`, `www.infoworld.com`, `documentation.ubuntu.com` (their content appears above only as [snippet]).
