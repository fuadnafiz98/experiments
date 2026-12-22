# macOS layer-attach verification: presenting host layer files to one long-running Linux guest, and returning freed blocks

Research date: 2026-12-22. Platform scope: macOS on Apple silicon, one shared long-lived guest running stock dockerd/containerd.

Evidence tags: **[code]** = I read the source line at the pinned commit (link given). **[doc]** = primary documentation. **[issue]** = issue/PR text (where noted, read through a summarising fetch tool rather than raw). **[snippet]** = search-result snippet only, page not read.

Pinned commits read (shallow clones, HEAD on 2026-12-22):
nerdbox `3021eef`, libkrun `04d1f05`, apple/containerization `bf69456`, apple/container `85c7008`, Code-Hex/vz `95ccaa4`, vfkit `6bc44b3`, lima `42be58e`, tart `8d593cd`, UTM `3d4b8d8`, tmc/apple `308378b`. Linux kernel files were read from `torvalds/linux` `master` (Makefile says 7.4); line numbers below are for that day's `master` and will drift.

---

## 1. How do existing macOS projects actually attach layers and writable disks?

### Takeaway
Nobody ships hot-add of image layers into a running VM on macOS. Every project either fixes the device list before boot (nerdbox on macOS, apple/container, vfkit, Lima, Tart) or runs one VM per container. Both nerdbox and Apple state in source that their macOS backend has no runtime hot-plug, and both keep multi-container-per-VM hot-add for Linux hosts only.

### Cited Findings

**containerd/nerdbox (libkrun)**
- [code] All devices are boot-time only: "Configuration methods (SetCPUAndMemory, AddFS, AddDisk, AddNIC) must be called before Instance.Start". — [pkg/vm/vm.go L163-L185](https://github.com/containerd/nerdbox/blob/3021eefc7751219e115e3bb7af20c8741a5ccbff/pkg/vm/vm.go#L163-L185)
- [code] EROFS layers become virtio-blk devices at VM start. Up to 8 plain EROFS mounts get one raw virtio-blk each; above `gptLayerThreshold = 8` the shim packs them into a single GPT-partitioned VMDK ("vda–vdz = 26 devices total, some of which are reserved"). Multi-device EROFS (`device=` options) uses a flat-extent VMDK descriptor. — [internal/shim/task/mount.go L39-L49](https://github.com/containerd/nerdbox/blob/3021eefc7751219e115e3bb7af20c8741a5ccbff/internal/shim/task/mount.go#L39-L49), [internal/erofs/vmdk.go](https://github.com/containerd/nerdbox/blob/3021eefc7751219e115e3bb7af20c8741a5ccbff/internal/erofs/vmdk.go)
- [code] The 26-device figure is nerdbox's own letter allocator (`/dev/vd%c`), not a libkrun or kernel limit. — [mount.go L51-L71](https://github.com/containerd/nerdbox/blob/3021eefc7751219e115e3bb7af20c8741a5ccbff/internal/shim/task/mount.go#L51-L71)
- [code] Overlay upper on virtiofs is refused: "Having the upper as virtiofs may return invalid argument ... cannot use virtiofs for upper dir in overlay". — [mount.go L205-L214](https://github.com/containerd/nerdbox/blob/3021eefc7751219e115e3bb7af20c8741a5ccbff/internal/shim/task/mount.go#L205-L214)
- [code] Adding a container to an already-running VM: "block devices cannot be hotplugged. ext4 volumes are still supported via the legacy path only", and "hotplug is not supported so ext4 volumes are not usable in sandboxed mode". — [internal/shim/task/service.go L392-L395, L463-L465](https://github.com/containerd/nerdbox/blob/3021eefc7751219e115e3bb7af20c8741a5ccbff/internal/shim/task/service.go#L392-L395)
- [doc] "virtio-fs shares cannot be hot-added after boot", and "The NIC is configured before VM boot and cannot be changed while the VM runs (libkrun does not support device hotplug)." — [docs/sandbox-architecture.md L146-L147, L476-L477](https://github.com/containerd/nerdbox/blob/3021eefc7751219e115e3bb7af20c8741a5ccbff/docs/sandbox-architecture.md)
- [doc] The multi-container sandbox works by assembling each rootfs **on the host** (overlay/erofs/FUSE mounted in the shim's mount namespace) and exposing it through one persistent virtiofs share (tag `containers`). — [docs/sandbox-architecture.md "Container filesystem"](https://github.com/containerd/nerdbox/blob/3021eefc7751219e115e3bb7af20c8741a5ccbff/docs/sandbox-architecture.md)
- [code] That shared-VM path is Linux-host only: on other OSes every SharedFS call returns "sandbox shared filesystem not supported on %s"; "The sandbox (multi-container-per-VM) shim API is Linux-only for now". — [internal/shim/sandbox/sharedfs_other.go L29-L34](https://github.com/containerd/nerdbox/blob/3021eefc7751219e115e3bb7af20c8741a5ccbff/internal/shim/sandbox/sharedfs_other.go#L29-L34)
- [doc] On macOS "the erofs snapshotter is required"; mkfs.erofs on macOS must be forced to a 4k block size or the guest kernel rejects the image. — [README.md](https://github.com/containerd/nerdbox/blob/3021eefc7751219e115e3bb7af20c8741a5ccbff/README.md)

**containers/libkrun (2.0 API at this commit)**
- [code] Devices are added to a `MmioDeviceManager` and handed to a `VmmBuilder` before `krun_vmm_builder_build`; the only post-start handle operations are pause, resume and shutdown. No block/fs add-after-start function exists in the header, and "hotplug" does not occur anywhere in the Rust sources, header or docs. `krun_add_disk` no longer exists; it is replaced by `krun_block_device_new`. — [include/libkrun.h](https://github.com/containers/libkrun/blob/04d1f05277f7f14d3f2f1a9bcc8c85df5458e374/include/libkrun.h), [docs/vm-lifecycle.md](https://github.com/containers/libkrun/blob/04d1f05277f7f14d3f2f1a9bcc8c85df5458e374/docs/vm-lifecycle.md)
- [code] virtio-blk advertises `VIRTIO_BLK_F_DISCARD` and `VIRTIO_BLK_F_WRITE_ZEROES` unconditionally and supports raw, qcow2 and VMDK backends (imago crate). Discard requests call `discard_to_any`; write-zeroes with UNMAP calls `discard_to_zero`. — [src/devices/src/virtio/block/device.rs L300-L354](https://github.com/containers/libkrun/blob/04d1f05277f7f14d3f2f1a9bcc8c85df5458e374/src/devices/src/virtio/block/device.rs#L300-L354), [block/worker.rs L564-L597](https://github.com/containers/libkrun/blob/04d1f05277f7f14d3f2f1a9bcc8c85df5458e374/src/devices/src/virtio/block/worker.rs#L564-L597)
- [code] virtiofs on macOS implements DAX (`setupmapping`/`removemapping` map file ranges into the guest through HVF) and maps guest `fallocate(PUNCH_HOLE|KEEP_SIZE)` to `fcntl(F_PUNCHHOLE)`. The DAX window is opt-in through `krun_fs_device_set_dax_window_size`. — [fs/macos/passthrough.rs L2901-L2914, L2965-L3049](https://github.com/containers/libkrun/blob/04d1f05277f7f14d3f2f1a9bcc8c85df5458e374/src/devices/src/virtio/fs/macos/passthrough.rs#L2901-L2914), [libkrun.h L495-L504](https://github.com/containers/libkrun/blob/04d1f05277f7f14d3f2f1a9bcc8c85df5458e374/include/libkrun.h#L495-L504)
- [code] Free page reporting: on macOS plain `madvise()` "doesn't release guest memory that the guest has written to"; `FreePageReportingMode::Replace` remaps reported pages in 2 MiB blocks and does release them. — [libkrun.h L982-L999](https://github.com/containers/libkrun/blob/04d1f05277f7f14d3f2f1a9bcc8c85df5458e374/include/libkrun.h#L982-L999)

**apple/containerization and apple/container (Virtualization.framework)**
- [code] Every block mount becomes a `VZVirtioBlockDeviceConfiguration` appended to `config.storageDevices` at configuration time; the attachment is `VZDiskImageStorageDeviceAttachment` (defaults `.cached` + `.fsync`) or, for `nbd://`-style sources, `VZNetworkBlockDeviceStorageDeviceAttachment` (defaults timeout 5 s, sync `.full`). — [Sources/Containerization/Mount.swift L302-L439](https://github.com/apple/containerization/blob/bf6945657914a13c69ae249b1c7a35038e650b49/Sources/Containerization/Mount.swift#L302-L439)
- [code] Apple's own statement: "Hotplug into a running pod VM is CH-only (VZ has no runtime hotplug)"; the hot-plug tests are compiled only for the non-macOS (cloud-hypervisor) backend. "adding a container after create() hotplugs its rootfs, which VZ cannot do." — [Sources/Integration/Suite.swift L746-L751](https://github.com/apple/containerization/blob/bf6945657914a13c69ae249b1c7a35038e650b49/Sources/Integration/Suite.swift#L746-L751), [Sources/Integration/PodTests.swift L2307-L2310](https://github.com/apple/containerization/blob/bf6945657914a13c69ae249b1c7a35038e650b49/Sources/Integration/PodTests.swift#L2307-L2310)
- [code] Apple does not use USB mass storage, `VZUSBController.attach`, or a runtime virtiofs share swap anywhere in `Sources/` (grep for `VZUSB`, `usbController`, `attach(device` returns nothing; the share is assigned once on the configuration). — [VZVirtualMachineInstance.swift L494-L513](https://github.com/apple/containerization/blob/bf6945657914a13c69ae249b1c7a35038e650b49/Sources/Containerization/VZVirtualMachineInstance.swift#L494-L513)
- [code] `nodiscard`: the string does not occur in `Sources/` or `vminitd/` of either repo at these commits. The first-round claim of a `nodiscard` mount option could not be confirmed in current source.
- [code] Trim: vminitd issues `ioctl(FITRIM)` over the whole filesystem; apple/container runs it for `/` and every read-write block mount, with a default periodic interval of `.seconds(3600)`. — [vminitd Server+GRPC.swift L923-L934](https://github.com/apple/containerization/blob/bf6945657914a13c69ae249b1c7a35038e650b49/vminitd/Sources/VminitdCore/Server+GRPC.swift#L923-L934), [RuntimeService.swift L105, L907-L933](https://github.com/apple/container/blob/85c7008695b47ae1e984022eecff8ce4cbb522ba/Sources/Services/RuntimeLinux/Server/RuntimeService.swift#L907-L933)

**vfkit, Lima, Tart, UTM, Code-Hex/vz**
- [code] vfkit exposes `nbd` and `usb-mass-storage` devices on the command line only; there is no runtime attach call in `pkg/` or `cmd/`. — [pkg/config/virtio.go L204-L212, L816-L827](https://github.com/crc-org/vfkit/blob/6bc44b317b2cacb47658115fe23e7f2e75efe6a8/pkg/config/virtio.go#L816-L827)
- [code] Lima's vz driver attaches all disks at boot with `DiskImageCachingModeCached` + `DiskImageSynchronizationModeFsync`, "so as to avoid disk corruption on ARM" (links UTM #4840); it uses USB mass storage only for the boot ISO, and defaults to ASIF only for macOS guests on macOS 26+. — [pkg/driver/vz/vm_darwin.go L42-L47, L660](https://github.com/lima-vm/lima/blob/42be58e6cdecbd78b04cd243ae46a39b4a26fa4c/pkg/driver/vz/vm_darwin.go#L42-L47), [vz_driver_darwin.go L205-L209](https://github.com/lima-vm/lima/blob/42be58e6cdecbd78b04cd243ae46a39b4a26fa4c/pkg/driver/vz/vz_driver_darwin.go#L205-L209)
- [code] Tart defaults Linux guests to `.cached`, and accepts `--disk nbd://...` at start only. — [Sources/tart/VM.swift L407](https://github.com/cirruslabs/tart/blob/8d593cdecdc9c3c77b3183acd072ff4caee45b4d/Sources/tart/VM.swift#L407), [Commands/Run.swift L123](https://github.com/cirruslabs/tart/blob/8d593cdecdc9c3c77b3183acd072ff4caee45b4d/Sources/tart/Commands/Run.swift#L123)
- [code] UTM is the one shipping project that hot-plugs storage on VZ: it builds `VZUSBMassStorageDevice(configuration:)` and calls `usbController.attach(device:)` / `detach(device:)` on a running VM (removable drives). UTM also opens DiskImageKit stacks. — [Services/UTMAppleVirtualMachine.swift L1086-L1123](https://github.com/utmapp/UTM/blob/3d4b8d8cb1ce93a8b1a9610695c12487685f0c15/Services/UTMAppleVirtualMachine.swift#L1086-L1123), [Services/UTMAppleDiskImage.swift L251-L270](https://github.com/utmapp/UTM/blob/3d4b8d8cb1ce93a8b1a9610695c12487685f0c15/Services/UTMAppleDiskImage.swift#L251-L270)
- [code] Code-Hex/vz exposes every relevant API to Go: `USBController.Attach/Detach` (macOS 15), `NewNetworkBlockDeviceStorageDeviceAttachment(url, timeout, forcedReadOnly, syncMode)`, caching/sync modes, runtime `VirtioFileSystemDevice.SetDirectoryShare` ("including while the VM is running", macOS 12), the macOS 27 custom Virtio device API, and an in-process NBD server for DiskImageKit images. — [usb.go L179-L215](https://github.com/Code-Hex/vz/blob/95ccaa43e2ae2faf1bfe334ac6317c15467e8bad/usb.go#L179-L215), [directory_sharing_device.go L72-L88](https://github.com/Code-Hex/vz/blob/95ccaa43e2ae2faf1bfe334ac6317c15467e8bad/directory_sharing_device.go#L72-L88), [storage.go L396](https://github.com/Code-Hex/vz/blob/95ccaa43e2ae2faf1bfe334ac6317c15467e8bad/storage.go#L396), [diskimage_server.go](https://github.com/Code-Hex/vz/blob/95ccaa43e2ae2faf1bfe334ac6317c15467e8bad/diskimage_server.go)

**OrbStack and Docker VMM (closed source)**
- [doc] OrbStack: file sharing "builds on top of a modern base (VirtioFS) with custom dynamic caching"; the data store is one 8 TB sparse `data.img` that "automatically shrinks when you delete data". Nothing public on guest filesystem or hole-punch path. — [OrbStack architecture](https://docs.orbstack.dev/architecture), [OrbStack FAQ](https://docs.orbstack.dev/faq)
- [doc] Docker VMM: Docker's own VMM since Desktop 4.86 (libkrun in 4.35–4.85); "Certain databases, such as MongoDB and Cassandra, may fail when using virtiofs with Docker VMM"; images still live in a per-VMM disk image. No public statement on layer transport. — [Docker VMM docs](https://docs.docker.com/desktop/features/vmm/)
- [code] `fs/erofs/fileio.c` (the EROFS file-backed I/O path) carries "Copyright 2026 Docker, Inc." alongside Alibaba Cloud. — [fs/erofs/fileio.c L1-L5](https://github.com/torvalds/linux/blob/master/fs/erofs/fileio.c#L1-L5)

### Inferences
- The first-round hope that nerdbox or Apple had already solved "attach a new layer to a running VM on macOS" is refuted. Both chose per-container VMs on macOS precisely because the device list is frozen at boot.
- nerdbox's Linux-host shared-VM design (assemble rootfs on the host, one virtiofs share) cannot be copied to macOS because the host cannot mount EROFS/overlay. The portable part of the idea is "one persistent virtiofs share carries everything, so nothing needs hot-plug"; on macOS the mounting would have to move into the guest.
- Docker's copyright on the EROFS file-backed I/O path shows Docker has engineers working on exactly the kernel code this design would rely on. What Docker uses it for is not public; do not read it as proof of Docker VMM's layout.

### Gaps
- OrbStack's and Docker VMM's actual layer/disk transport is not public.
- libkrun's hole-punch implementation for virtio-blk on macOS lives in the imago crate (hosted on GitLab, not reachable); I verified the call site but not that imago issues `F_PUNCHHOLE` on macOS.
- I could not read the fs/erofs/fileio.c commit history (GitHub API and lore search were refused), so what Docker's 2026 contribution changed is unknown.

---

## 2. Virtualization.framework specifics

### Takeaway
Public VZ API has no way to add a virtio-blk device after start: the runtime object exposes consoles, balloon, network, sockets, directory shares and USB controllers, but not storage. Three public runtime levers do exist: USB mass-storage attach/detach (macOS 15+), replacing a virtiofs device's `share` (macOS 12+), and, new in macOS 27, user-implemented Virtio devices with runtime config updates and runtime shared-memory mapping. Guest discard does punch holes in RAW images on APFS according to Apple's own integration test.

### Cited Findings

**No virtio-blk hot-add**
- [doc] `VZVirtualMachine` "Configuring VM attributes at runtime" lists exactly: `consoleDevices`, `memoryBalloonDevices`, `networkDevices`, `socketDevices`, `directorySharingDevices`, `usbControllers`. There is no runtime `storageDevices`. — [VZVirtualMachine](https://developer.apple.com/documentation/virtualization/vzvirtualmachine)
- [doc] `VZStorageDevice` (macOS 15) is the runtime storage class, and the only subclass named is `VZUSBMassStorageDevice`. — [VZStorageDevice](https://developer.apple.com/documentation/virtualization/vzstoragedevice)
- [code] Private SPI exists but is unsupported: third-party bindings call `-[VZVirtualMachine _storageDevices]`, `-[VZStorageDevice _setAttachment:completionHandler:]` (swap the backing of an existing device) and `_updateDiskSize` on disk-image attachments, each marked "SPI: undocumented; may change or disappear between OS releases". This swaps or resizes an existing device; it does not add one. — [tmc/apple storagehotplug.go L41-L60, L217-L279](https://github.com/tmc/apple/blob/308378b14062c482ca92d30f474eb7882bd1e045/x/vzkit/storagehotplug/storagehotplug.go), [vz_storage_device.gen.go L143-L157](https://github.com/tmc/apple/blob/308378b14062c482ca92d30f474eb7882bd1e045/private/virtualization/vz_storage_device.gen.go#L143-L157)

**USB mass storage hot-plug (macOS 15+)**
- [doc] `VZUSBController.attach(device:completionHandler:)` and `detach` are macOS 15.0+, must be called on the VM's queue, and fail with `deviceAlreadyAttached` / `deviceInitializationFailure` / `deviceNotFound`. `VZUSBMassStorageDevice` is "a hot-pluggable USB mass storage device" created from a `VZUSBMassStorageDeviceConfiguration(attachment:)`. A `VZXHCIControllerConfiguration` must be in the boot configuration. — [attach](https://developer.apple.com/documentation/virtualization/vzusbcontroller/attach(device:completionhandler:)), [VZUSBMassStorageDevice](https://developer.apple.com/documentation/virtualization/vzusbmassstoragedevice), [VZXHCIControllerConfiguration](https://developer.apple.com/documentation/virtualization/vzxhcicontrollerconfiguration)
- [doc] No documented limit on the number of USB devices per controller or controllers per VM, and no performance statement. — same pages

**NBD attachment (macOS 14+)**
- [doc] The framework is the NBD client; the server "runs outside of and isn't controlled by the Virtualization framework". Connection happens at VM start, not at attachment init. "Reconnection attempts take place throughout the life cycle of the VM when the NBD client encounters a recoverable error such as connection timeout and unexpected connection errors." Requires the `com.apple.security.network.client` entitlement. Works with any `VZStorageDeviceConfiguration` subclass (virtio-blk, NVMe, USB mass storage). — [VZNetworkBlockDeviceStorageDeviceAttachment](https://developer.apple.com/documentation/virtualization/vznetworkblockdevicestoragedeviceattachment)
- [doc] `init(url:timeout:isForcedReadOnly:synchronizationMode:)`: timeout in seconds, after which "an attempt to reconnect with the server takes place"; `forcedReadOnly` overrides the server's advertised read-only flag; sync mode is `VZDiskSynchronizationMode` (`full` or `none`). A delegate reports `attachmentWasConnected` and `didEncounterError`. — [init](https://developer.apple.com/documentation/virtualization/vznetworkblockdevicestoragedeviceattachment/init(url:timeout:isforcedreadonly:synchronizationmode:)), [delegate](https://developer.apple.com/documentation/virtualization/vznetworkblockdevicestoragedeviceattachmentdelegate)
- [doc] One attachment takes one NBD URI (one export). Nothing is documented about export resize, TRIM, WRITE_ZEROES or block-status support in Apple's client. — same pages
- [code] The one open-source NBD server written for VZ fixes "size and block size ... for the lifetime of the export" and does not advertise TRIM, write-zeroes or structured replies. — [Code-Hex/vz internal/nbd/server.go L53-L60](https://github.com/Code-Hex/vz/blob/95ccaa43e2ae2faf1bfe334ac6317c15467e8bad/internal/nbd/server.go#L53-L60)

**Disk image attachment: caching, sync, corruption**
- [doc] Caching modes `automatic`, `cached`, `uncached`; sync modes `full` (reaches permanent storage), `fsync` (best effort, "same guarantees as the fsync system call"), `none` (no integrity guarantee, intended for throwaway VMs). All macOS 12+. — [VZDiskImageCachingMode](https://developer.apple.com/documentation/virtualization/vzdiskimagecachingmode), [VZDiskImageSynchronizationMode.full](https://developer.apple.com/documentation/virtualization/vzdiskimagesynchronizationmode/full), [.fsync](https://developer.apple.com/documentation/virtualization/vzdiskimagesynchronizationmode/fsync), [.none](https://developer.apple.com/documentation/virtualization/vzdiskimagesynchronizationmode/none)
- [issue, read via summarising fetch] UTM #4840 is still open. Comments dated Nov 28 and Dec 11, 2026 report that with `automatic` caching a 4 KiB read "can zero the other 12 KiB of the 16 KiB host page it lands in" under host memory pressure, still reproducible on macOS 27.2.1, filed with Apple as FB25657122; `cached` mode is the workaround. One commenter states "virtiofs reads weren't affected". — [UTM #4840](https://github.com/utmapp/UTM/issues/4840)
- [code] Lima, Tart (Linux guests) and apple/containerization all default to `.cached` (see section 1).

**Discard / hole punching**
- [code] Apple's macOS-only integration test `testPodVolumeTrim` attaches a 256 MiB ext4 RAW image through VZ, writes and deletes 64 MiB in the guest, runs FITRIM, and fails unless the host file's allocated bytes dropped ("expected trim to free the deleted 64 MiB"). That is Apple asserting in test code that virtio-blk discard on a RAW image returns blocks to APFS. — [Sources/Integration/PodVolumeTests.swift L975-L1008](https://github.com/apple/containerization/blob/bf6945657914a13c69ae249b1c7a35038e650b49/Sources/Integration/PodVolumeTests.swift#L975-L1008)
- [doc] No Apple documentation page states that VZ virtio-blk advertises DISCARD or WRITE_ZEROES; the storage docs are silent. — [VZVirtioBlockDeviceConfiguration](https://developer.apple.com/documentation/virtualization/vzvirtioblockdeviceconfiguration)

**ASIF (macOS 26) and DiskImageKit (macOS 27)**
- [doc] VZ accepts RAW and ASIF. ASIF "size ... on the file system is proportional to the actual data stored". Created with `diskutil image create blank --fs none --format ASIF`. — [VZDiskImageStorageDeviceAttachment](https://developer.apple.com/documentation/virtualization/vzdiskimagestoragedeviceattachment)
- [doc] DiskImageKit is macOS 27.0+. It opens RAW and ASIF, builds stacks (one base of any format, at most one cache layer, ASIF overlay layers), shares read-only layers between concurrent stacks, and can `truncate(blockCount:)`. A stack goes to VZ through `VZDiskImageStorageDeviceAttachment(diskImage:cachingMode:synchronizationMode:)` (macOS 27, defaults `.automatic` + `.full`). — [DiskImageKit](https://developer.apple.com/documentation/diskimagekit), [init(diskImage:...)](https://developer.apple.com/documentation/virtualization/vzdiskimagestoragedeviceattachment/init(diskimage:cachingmode:synchronizationmode:))
- [doc] WWDC26 session 224: "shallow stacks perform better. There is a performance cost to increasing the depth of a disk image stack." Stacks are block-level and are assembled before the VM is created. — [WWDC26 "Expand the capabilities of your Virtualization app"](https://developer.apple.com/videos/play/wwdc2026/224/)

**virtiofs device at runtime (macOS 12+)**
- [doc] `VZVirtioFileSystemDevice.share` is `{ get set }` on the runtime device reachable through `VZVirtualMachine.directorySharingDevices`. — [share](https://developer.apple.com/documentation/virtualization/vzvirtiofilesystemdevice/share)
- [doc] Policy: files are read and written as the effective host user; "The framework ignores requests from guest operating systems to change the UID or group ID (GID) of files on the host." — [VZVirtioFileSystemDevice](https://developer.apple.com/documentation/virtualization/vzvirtiofilesystemdevice)
- [doc] Nothing documented on DAX, cache policy, direct I/O, fallocate/punch-hole, or performance for VZ virtiofs. — same page

**Custom Virtio devices (macOS 27+)**
- [doc] `VZCustomVirtioDeviceConfiguration` takes a Virtio `deviceID`, PCI class/subclass, queue count, mandatory/optional feature sets, a device-specific config blob and shared-memory regions; the delegate runs in the VM's process and receives virtqueue notifications. Devices go in `VZVirtualMachineConfiguration.customVirtioDevices` (boot-time list). — [VZCustomVirtioDeviceConfiguration](https://developer.apple.com/documentation/virtualization/vzcustomvirtiodeviceconfiguration), [VZCustomVirtioDevice](https://developer.apple.com/documentation/virtualization/vzcustomvirtiodevice)
- [doc] Runtime: `update(_:completionHandler:)` "Updates the device's device-specific configuration" (same byte length required); `VZVirtioSharedMemoryRegion.mapMemory(_:atOffset:size:)` and `unmapMemory(atOffset:size:)` map and unmap host memory into a guest-visible region "during virtual machine runtime". — [update](https://developer.apple.com/documentation/virtualization/vzcustomvirtiodevice/update(_:completionhandler:)), [mapMemory](https://developer.apple.com/documentation/virtualization/vzvirtiosharedmemoryregion/mapmemory(_:atoffset:size:completionhandler:))
- [doc] Apple positions it for "custom communication between your host app and your Linux virtual machines" and says "custom devices require custom drivers". — [WWDC26 session 224](https://developer.apple.com/videos/play/wwdc2026/224/)
- [code] A standard device ID is accepted and bound by the stock Linux driver: Code-Hex/vz's guest test removes the built-in entropy device, registers a custom device with `deviceID 4` (virtio-rng), and reads the delegate's bytes back from `/dev/hwrng` in the guest. — [custom_virtio_guest_test.go L78-L122](https://github.com/Code-Hex/vz/blob/95ccaa43e2ae2faf1bfe334ac6317c15467e8bad/custom_virtio_guest_test.go#L78-L122)
- [code] Mapping constraints in the Go wrapper: memory pointer, offset and size must be host-page aligned (16 KiB on Apple silicon) and the memory must stay allocated until unmapped. — [custom_virtio_memory.go L64-L83](https://github.com/Code-Hex/vz/blob/95ccaa43e2ae2faf1bfe334ac6317c15467e8bad/custom_virtio_memory.go#L64-L83)

### Inferences
- "Can virtio-blk devices be added after start on VZ?" is refuted for public API, by Apple's docs and by Apple's own code comments.
- The macOS 27 custom Virtio API is the first public route to a VZ block device whose backend the application owns. Linux's stock `virtio_blk` handles a config-change interrupt by re-reading capacity ([virtio_blk.c L923-L961](https://github.com/torvalds/linux/blob/master/drivers/block/virtio_blk.c#L923-L961)), and stock `virtio_pmem` can take its range from shared-memory region 0 ([virtio_pmem.c L52-L53, L99-L100](https://github.com/torvalds/linux/blob/master/drivers/nvdimm/virtio_pmem.c#L52-L100)). So a custom device with ID 2 (block) that grows through `update()`, or ID 27 (pmem) whose window is filled by `mapMemory()` of mmap'd layer files, is plausible. Neither is demonstrated anywhere; only ID 4 is.
- Because of UTM #4840, any design that puts layer files behind `VZDiskImageStorageDeviceAttachment` should use `.cached`, which means layer data sits in the host page cache as well as the guest's.

### Gaps
- No documented or reported maximum number of virtio-blk, NBD or USB storage devices per VZ VM. Search found nothing; the "26" in nerdbox is its own allocator.
- Whether VZ's NBD client forwards guest discard as `NBD_CMD_TRIM`, honours a server-side size change, or how it behaves during a reconnect (guest I/O stall versus error) is undocumented.
- Whether discard on ASIF or on a DiskImageKit overlay shrinks the file is undocumented.
- Whether `update()` on a custom device raises the Virtio config-change interrupt, whether device ID 2/26/27 are accepted, whether `mapMemory` accepts a file-backed read-only mmap, and the throughput of delegate-driven virtqueues are all unverified.
- Apple developer forum threads (757096 USB support, 828366 virtiofs limitations, 779176 virtiofs rootfs permissions) sit behind a browser check and could not be read. [snippet] only: a DTS reply in 741572 says VZ recycles file handles for unopened virtiofs entries and that some cases improved in macOS 14.

---

## 3. EROFS file-backed mounts and loop devices on virtiofs files; overlay limits

### Takeaway
The kernel's own checks allow an EROFS file-backed mount whose image is a regular file on virtiofs, and the loop driver accepts the same file; I found no code path that rejects FUSE/virtiofs. I also found nobody who has published a test of EROFS-on-virtiofs, on any hypervisor. Loop-on-virtiofs is reported working and fast on libkrun (Linux host) and, by snippet only, in use on Apple's virtiofs. A share of a whole directory needs no hot-plug at all, because new host files simply appear.

### Cited Findings

**EROFS file-backed mount (Linux 6.12+, `CONFIG_EROFS_FS_BACKED_BY_FILE`, default y)**
- [doc] "EROFS file-backed images can be mounted directly without a loopback block device. The backing file can be given either as a path, or as an already-opened file descriptor ... Only regular files are accepted as backing files". Options: `directio` "(For file-backed mounts) Use direct I/O to access backing files, and asynchronous I/O will be enabled if supported"; `fsoffset=%llu` "block-aligned filesystem offset for the primary device"; `superblock_share`; `device=%s`. — [Documentation/filesystems/erofs.rst](https://github.com/torvalds/linux/blob/master/Documentation/filesystems/erofs.rst), [fs/erofs/Kconfig L98-L110](https://github.com/torvalds/linux/blob/master/fs/erofs/Kconfig#L98-L110)
- [code] Mount path: if the source is not a block device, `filp_open(fc->source, O_RDONLY|O_LARGEFILE)`; accepted when `S_ISREG`. — [fs/erofs/super.c L877-L900](https://github.com/torvalds/linux/blob/master/fs/erofs/super.c#L877-L900)
- [code] Gate 1, `file_check_backing(file, FMODE_READ, 0)`: requires a regular file, not on a pseudo filesystem (`SB_I_PSEUDO`), opened for read, with `->read_iter`. — [fs/read_write.c L871-L904](https://github.com/torvalds/linux/blob/master/fs/read_write.c#L871-L904)
- [code] Gate 2, `erofs_is_stacked_file()`: rejects with "file-backed mounts cannot be applied to stacked fses" when the backing file's superblock is itself a file-backed EROFS, has `s_stack_depth != 0`, or is an inode-share file. — [fs/erofs/super.c L126-L133, L711-L732](https://github.com/torvalds/linux/blob/master/fs/erofs/super.c#L126-L133)
- [code] FUSE passes both gates in the normal case: FUSE files implement `.read_iter = fuse_file_read_iter`; FUSE sets `s_stack_depth` only when the server negotiates `FUSE_PASSTHROUGH` with a `max_stack_depth`; `fs/fuse/virtio_fs.c` never touches `s_stack_depth`. — [fs/fuse/file.c L3195](https://github.com/torvalds/linux/blob/master/fs/fuse/file.c#L3195), [fs/fuse/inode.c L1483-L1503](https://github.com/torvalds/linux/blob/master/fs/fuse/inode.c#L1483-L1503)
- [code] I/O path: reads are submitted with `vfs_iocb_iter_read()` into EROFS's own folios. With `directio` the request is `IOCB_DIRECT` if the backing file has `FMODE_CAN_ODIRECT`; without it the read goes through the backing file's page cache (double caching). — [fs/erofs/fileio.c L56-L62](https://github.com/torvalds/linux/blob/master/fs/erofs/fileio.c#L56-L62)
- [code] FUSE files get `FMODE_CAN_ODIRECT` because the FUSE address-space ops define `.direct_IO = fuse_direct_IO`. — [fs/open.c L1023-L1024](https://github.com/torvalds/linux/blob/master/fs/open.c#L1023-L1024), [fs/fuse/file.c L3227](https://github.com/torvalds/linux/blob/master/fs/fuse/file.c#L3227)
- [doc] containerd's EROFS snapshotter already "uses a file-backed mount where the kernel supports one (Linux 6.12 and later) and otherwise attaches loop devices". — [containerd erofs.md](https://github.com/containerd/containerd/blob/main/docs/snapshotters/erofs.md)

**Loop over a virtiofs file**
- [code] Loop accepts any file passing `file_check_backing(..., S_IFBLK)`; direct I/O needs `FMODE_CAN_ODIRECT`, a logical block size at least the backing minimum, and an aligned offset, and "will be silently disabled when the device block size is too small or the offset is unaligned". — [drivers/block/loop.c L182-L209, L528](https://github.com/torvalds/linux/blob/master/drivers/block/loop.c#L182-L209)
- [issue, read via summarising fetch] libkrun #924 (Oct 14, 2026; guest kernel 6.12.91; host was a Linux/KVM AMD EPYC machine, not a Mac): ext4 on a loop device whose image file sits on libkrun virtiofs versus the virtiofs root itself: 27,687 vs 1,621 file creates/s; 352,878 vs 13,078 stat/s; sequential read 7,169 vs 824 MiB/s; sequential write with final fsync 133 vs 178 MiB/s; cold random 4k read through the loop device 10,169 IOPS versus 51,946 IOPS buffered directly on virtiofs. Loop flags (direct-io or not) are not stated. Maintainer reply: virtiofs for results, "transient data goes on tmpfs or a virtio-blk filesystem". — [libkrun #924](https://github.com/libkrun/libkrun/issues/924)
- [snippet] Capsem (an AI-sandbox product on VZ) documents a gotcha where the guest logs "an avalanche of I/O errors against /dev/loop0" for an ext4 overlay image held on VZ VirtioFS, attributed to concurrent suspend/resume of sibling VMs and fixed by serialising them. The page host is not reachable from this session, so this is unread. — [capsem docs (unread)](https://capsem-docs.pages.dev/gotchas/concurrent-suspend-resume/)

**Apple virtiofs behaviour**
- [issue, via summarising fetch] In UTM #4840 one 2023 commenter reports "the same problems with VirtIO FS corruption in everything using the Apple Virtualization Framework"; a Nov 2026 commenter analysing the disk-image bug says "virtiofs reads weren't affected". These conflict and neither is a controlled test. — [UTM #4840](https://github.com/utmapp/UTM/issues/4840)
- [doc] Docker's own virtiofs (Docker VMM, not VZ) still has database failures listed as a known issue, which shows custom virtiofs servers are hard to get fully right. — [Docker VMM docs](https://docs.docker.com/desktop/features/vmm/)

**overlayfs limits and layer-merging options**
- [code] `#define OVL_MAX_STACK 500`. — [fs/overlayfs/params.h L20](https://github.com/torvalds/linux/blob/master/fs/overlayfs/params.h#L20)
- [doc] Data-only lower layers use `::` separators (`lowerdir=/l1:/l2:/l3::/do1::/do2`); since v6.8 layers can be appended one at a time with `fsconfig(..., "lowerdir+", ...)` and `"datadir+"`, which avoids the mount-option length limit. — [Documentation/filesystems/overlayfs.rst](https://github.com/torvalds/linux/blob/master/Documentation/filesystems/overlayfs.rst)
- [doc] Kata's EROFS flow uses fsmerge (`max_unmerged_layers = 0`, erofs-utils ≥ 1.8.2): one small merged metadata image plus the layer blobs as extra `device=` data devices, so the guest does one EROFS mount instead of N overlay lowers. — [Kata EROFS how-to](https://github.com/kata-containers/kata-containers/blob/main/docs/how-to/how-to-use-erofs-snapshotter-with-kata.md)

### Inferences
- EROFS file-backed on virtiofs is allowed by the kernel as written. That is a code-reading conclusion, not a tested fact; no project, issue or mailing-list post was found that does it. The search hits that combine EROFS and VMs (nerdbox, Kata, pyro, timmy) all pass the image as virtio-blk and keep virtiofs for directories.
- With a directory share the hot-add problem disappears for read-only layers: dockerd in the guest pulls a layer, the file lands in the shared directory, and the guest mounts it by path. No VMM call is involved, and it works on every macOS that has VZ virtiofs (12+) or with libkrun.
- Expected costs: without `directio`, each layer page is cached twice in the guest (virtiofs file cache plus EROFS cache) and once more in the host page cache. With `directio`, every cold read is a FUSE round trip to the host. libkrun's numbers suggest cold random reads through a virtiofs-backed loop are several times slower than warm ones, while metadata-heavy work on the mounted filesystem is far faster than native virtiofs.
- Under libkrun (not VZ) a DAX window is available on macOS, which could remove the guest-side copy; under VZ there is no documented DAX.

### Gaps
- No test, benchmark or bug report of `mount -t erofs <file on virtiofs>` exists publicly, on VZ, libkrun or QEMU/virtiofsd.
- VZ virtiofs: large random-read throughput, readahead behaviour, whether O_DIRECT opens succeed, whether `fallocate(PUNCH_HOLE)` is implemented, and behaviour when the host unlinks a file the guest has mounted are all undocumented.
- lore.kernel.org search returned HTTP 403, so the linux-erofs list could not be searched for FUSE/virtiofs backing-file discussion.

---

## 4. A single growing "layer pool" device instead of hot-plug

### Takeaway
The pool idea is proven on QEMU (Kata) and on libkrun at boot time (nerdbox), both through VMDK flat-extent descriptors, but in both cases the extent list is fixed when the device is created. No project grows such a device online, and nothing public shows a VZ virtio-blk or NBD device changing size while running. The idea can be restated so that no resize is needed: a fixed, very large sparse address space, with EROFS's `fsoffset=` selecting each layer.

### Cited Findings
- [doc] Kata runtime-rs: multiple EROFS layers "are merged into a single virtual block device using a VMDK flat-extent descriptor (`twoGbMaxExtentFlat`)", read by QEMU's VMDK driver; "currently only supports QEMU"; Cloud Hypervisor lacks VMDK support (WIP). The rw layer is a separate ext4 virtio-blk device. — [Kata EROFS how-to](https://github.com/kata-containers/kata-containers/blob/main/docs/how-to/how-to-use-erofs-snapshotter-with-kata.md)
- [code] nerdbox generates the same descriptor (`RW <sectors> FLAT "<file>" <offset>`, plus `ZERO` extents and a GPT header blob so each layer is a partition) and hands it to libkrun's VMDK backend, once, before VM start. — [internal/erofs/vmdk.go](https://github.com/containerd/nerdbox/blob/3021eefc7751219e115e3bb7af20c8741a5ccbff/internal/erofs/vmdk.go), [libkrun block/device.rs L319-L326](https://github.com/containers/libkrun/blob/04d1f05277f7f14d3f2f1a9bcc8c85df5458e374/src/devices/src/virtio/block/device.rs#L319-L326)
- [doc] VZ accepts only RAW and ASIF image files (no VMDK), so the stitching must be done by an NBD server or, on macOS 27, a custom Virtio device. — [VZDiskImageStorageDeviceAttachment](https://developer.apple.com/documentation/virtualization/vzdiskimagestoragedeviceattachment)
- [code] Linux `virtio_blk` supports online capacity change through the config-change interrupt. — [drivers/block/virtio_blk.c L923-L961](https://github.com/torvalds/linux/blob/master/drivers/block/virtio_blk.c#L923-L961)
- [code] VZ online resize exists only as private SPI (`_updateDiskSize`), see section 2.
- [doc] EROFS `fsoffset=` mounts a filesystem that starts at a block-aligned offset inside the primary device, and `device=` adds extra blob devices. — [Documentation/filesystems/erofs.rst](https://github.com/torvalds/linux/blob/master/Documentation/filesystems/erofs.rst)
- [doc] containerd's dm-verity support is per layer file (`layer.erofs.dmverity` sidecar, device created with go-dmverity); it is an integrity feature, not a stitching mechanism. — [containerd erofs.md](https://github.com/containerd/containerd/blob/main/docs/snapshotters/erofs.md)

### Inferences
- A no-resize pool is plausible: the host NBD server exports one fixed, huge, sparse address space (for example 1 TiB) at boot and maps `[offset, offset+len)` ranges to layer files as they are pulled; the guest mounts each layer with `mount -t erofs -o ro,fsoffset=<offset> /dev/vdb`, or builds `dm-linear` targets. No capacity change, partition rescan or hot-plug is involved. Unmapped ranges read as zeros.
- This costs a control channel (guest tells host "I wrote layer X", host replies with an offset), which means a custom containerd snapshotter or mount helper in the guest. Stock dockerd stays; stock erofs snapshotter does not.
- On macOS 27 the same pool could be a custom virtio-blk device with an in-process backend, removing the NBD socket hop. Unproven.

### Gaps
- OverlayBD and ublk were not examined; neither has a macOS host story that I found.
- No measurement of VZ NBD throughput or latency exists publicly. The NBD path adds a socket round trip per request and Apple documents reconnect-on-timeout without saying what the guest sees meanwhile.
- Whether the Linux page cache or readahead misbehaves on a 1 TiB mostly-unmapped virtio-blk device is untested (expected to be fine, since only mounted ranges are read).

---

## 5. The writable side: is hot-add needed there too?

### Takeaway
Yes, if each container's writable layer is its own block device, and that is exactly what Kata, nerdbox and Apple do. In a shared VM with no hot-plug, the choices are a loop-mounted sparse ext4 file per container on the virtiofs share, or one pre-attached sparse pool device carved up in the guest. Apple's test shows the discard chain works for a RAW file on a virtio-blk device; whether it works through a loop device on VZ virtiofs is unknown.

### Cited Findings
- [doc] Kata: "Mount[0]: ext4 rw layer --> virtio-blk device (writable upper layer)", hot-plugged by QEMU. — [Kata EROFS how-to](https://github.com/kata-containers/kata-containers/blob/main/docs/how-to/how-to-use-erofs-snapshotter-with-kata.md)
- [code] nerdbox: rw ext4 and ext4 volumes are virtio-blk disks on the per-container-VM path only; in the shared VM "ext4 volumes are not usable"; bind mounts and volumes go through the single virtiofs share; virtiofs as overlay upper is refused. — [service.go L392-L395, L463-L465](https://github.com/containerd/nerdbox/blob/3021eefc7751219e115e3bb7af20c8741a5ccbff/internal/shim/task/service.go#L392-L395), [mount.go L205-L214](https://github.com/containerd/nerdbox/blob/3021eefc7751219e115e3bb7af20c8741a5ccbff/internal/shim/task/mount.go#L205-L214)
- [doc] containerd EROFS snapshotter block mode creates a fixed-size ext4 file per active snapshot (`default_size`), mounted in whatever kernel runs containerd. — [containerd erofs.md](https://github.com/containerd/containerd/blob/main/docs/snapshotters/erofs.md)
- [code] Discard through RAW virtio-blk on VZ returns space (Apple test, section 2). — [PodVolumeTests.swift L975-L1008](https://github.com/apple/containerization/blob/bf6945657914a13c69ae249b1c7a35038e650b49/Sources/Integration/PodVolumeTests.swift#L975-L1008)
- [code] libkrun's macOS virtiofs server implements punch-hole on shared files with `F_PUNCHHOLE`, so a loop device with discard over a libkrun-shared sparse file has a complete chain in code. — [fs/macos/passthrough.rs L2901-L2914](https://github.com/containers/libkrun/blob/04d1f05277f7f14d3f2f1a9bcc8c85df5458e374/src/devices/src/virtio/fs/macos/passthrough.rs#L2901-L2914)
- [doc] VZ virtiofs ignores guest chown, so a directory on the share cannot be an overlay upper directly; this was established in round one and is unchanged. — [VZVirtioFileSystemDevice](https://developer.apple.com/documentation/virtualization/vzvirtiofilesystemdevice)
- [issue] libkrun #924: sequential write with fsync on loop-over-virtiofs was slower than plain virtiofs (133 vs 178 MiB/s); buffered writes were much faster (855 vs 189 MiB/s). — [libkrun #924](https://github.com/libkrun/libkrun/issues/924)

### Inferences
- Three workable writable-side layouts for one shared VM, none needing hot-plug:
  1. **Per-container sparse ext4 file on the virtiofs share, loop-mounted with discard.** Container delete is a host unlink, the cleanest accounting. Depends on VZ virtiofs honouring punch-hole for in-use reclaim; unlink-based reclaim works regardless.
  2. **One pre-attached sparse RAW pool device (virtio-blk, `.cached`), thin-provisioned in the guest** (dm-thin, or one xfs/ext4 with project quotas and periodic FITRIM). Reclaim is by discard only, proven by Apple's test, but it reintroduces a shared sparse file whose size depends on the trim chain. It is still far smaller than today's monolith because image layers are not in it.
  3. **tmpfs/zram upper** for containers flagged ephemeral: zero disk, but data is guest RAM.
- Named volumes need the same answer as writable layers; option 2 is the least surprising for databases given the fsync numbers above and the virtiofs database problems Docker lists.

### Gaps
- No evidence on whether VZ virtiofs implements `FUSE_FALLOCATE` with punch-hole.
- No durability analysis of ext4-on-loop-on-virtiofs across host crash (which layer's fsync reaches APFS) exists for VZ.

---

## 6. Verdict table, most promising mechanism, and the settling experiment

### Takeaway
Hot-adding virtio-blk on VZ is refuted. The mechanism with the least machinery and the widest macOS range is "no hot-plug at all": one boot-time virtiofs share of the layer directory, with EROFS file-backed mounts (loop as fallback) done in the guest. It is permitted by kernel code and untested by anyone, so a one-afternoon experiment on a Mac decides it. The fixed-address-space NBD pool is the block-device fallback, and the macOS 27 custom Virtio device is the long-term upgrade.

### Cited Findings

| Mechanism | Status | Evidence | Min macOS | Expected caveats |
|---|---|---|---|---|
| Add virtio-blk to a running VZ VM (public API) | **Refuted** | [doc] runtime property list has no storage ([VZVirtualMachine](https://developer.apple.com/documentation/virtualization/vzvirtualmachine)); [code] "VZ has no runtime hotplug" ([Suite.swift L746](https://github.com/apple/containerization/blob/bf6945657914a13c69ae249b1c7a35038e650b49/Sources/Integration/Suite.swift#L746-L751)) | n/a | n/a |
| Swap/resize an existing VZ disk via private SPI | Exists in third-party bindings; unsupported | [code] [tmc/apple storagehotplug](https://github.com/tmc/apple/blob/308378b14062c482ca92d30f474eb7882bd1e045/x/vzkit/storagehotplug/storagehotplug.go) | unknown | Private selectors; may vanish; not App Store-safe; behaviour unverified |
| Add block/fs device to a running libkrun VM | **Refuted** | [code] no API ([libkrun.h](https://github.com/containers/libkrun/blob/04d1f05277f7f14d3f2f1a9bcc8c85df5458e374/include/libkrun.h)); [doc] "libkrun does not support device hotplug" ([nerdbox docs](https://github.com/containerd/nerdbox/blob/3021eefc7751219e115e3bb7af20c8741a5ccbff/docs/sandbox-architecture.md)) | n/a | n/a |
| USB mass-storage hot-plug on VZ | API **proven in shipping code**; use for many layers **plausible-untested** | [code] UTM attaches at runtime ([UTMAppleVirtualMachine.swift L1116-L1123](https://github.com/utmapp/UTM/blob/3d4b8d8cb1ce93a8b1a9610695c12487685f0c15/Services/UTMAppleVirtualMachine.swift#L1086-L1123)); [doc] [attach](https://developer.apple.com/documentation/virtualization/vzusbcontroller/attach(device:completionhandler:)) | 15.0 | No documented device-count limit or throughput; emulated xHCI + USB storage is single-queue; Apple's own container stack chose not to use it; attach latency unknown |
| NBD attachment at boot | **Proven in shipping code** | [code] [Mount.swift L383-L439](https://github.com/apple/containerization/blob/bf6945657914a13c69ae249b1c7a35038e650b49/Sources/Containerization/Mount.swift#L383-L439), vfkit, Tart, Code-Hex/vz | 14.0 | Needs network-client entitlement; socket hop per request |
| NBD "layer pool" with fixed huge address space + EROFS `fsoffset=` | **Plausible-untested** | [doc] `fsoffset` ([erofs.rst](https://github.com/torvalds/linux/blob/master/Documentation/filesystems/erofs.rst)); [code] stitching proven at boot on libkrun/QEMU via VMDK ([nerdbox vmdk.go](https://github.com/containerd/nerdbox/blob/3021eefc7751219e115e3bb7af20c8741a5ccbff/internal/erofs/vmdk.go)) | 14.0 | Custom host NBD server and guest snapshotter/mount helper; VZ NBD performance and reconnect semantics unknown |
| Online growth of a VZ virtio-blk/NBD device | **No evidence** (public API) | [doc] nothing documented; [code] only private `_updateDiskSize` | n/a | Avoid depending on it |
| Custom Virtio device as own block/pmem backend | API **proven in doc and one test** (device ID 4); block/pmem use **plausible-untested** | [doc] [VZCustomVirtioDevice](https://developer.apple.com/documentation/virtualization/vzcustomvirtiodevice); [code] [vz guest test](https://github.com/Code-Hex/vz/blob/95ccaa43e2ae2faf1bfe334ac6317c15467e8bad/custom_virtio_guest_test.go#L78-L122) | 27.0 | In-process delegate on a serial queue; throughput unknown; Apple says custom drivers are expected; device list still boot-time |
| EROFS file-backed mount on a virtiofs file (directory shared at boot) | **Plausible-untested** (kernel checks pass by code reading) | [code] [super.c gates](https://github.com/torvalds/linux/blob/master/fs/erofs/super.c#L126-L133), [fuse read_iter](https://github.com/torvalds/linux/blob/master/fs/fuse/file.c#L3195), [fileio.c](https://github.com/torvalds/linux/blob/master/fs/erofs/fileio.c#L56-L62) | 12.0 (VZ virtiofs); guest kernel ≥ 6.12 | Double caching unless `directio`; cold reads are FUSE round trips; VZ virtiofs large-file behaviour undocumented |
| Loop device on a virtiofs file | **Proven in an issue** on libkrun/Linux host; on VZ **snippet only** | [issue] [libkrun #924](https://github.com/libkrun/libkrun/issues/924); [snippet] Capsem | 12.0 | Cold random read about 10k IOPS in the libkrun report; fsync-heavy writes slower than plain virtiofs; one reported corruption scenario around concurrent suspend/resume (unread) |
| Runtime replacement of the virtiofs share | **Proven in doc**, wrapped in code | [doc] [share get/set](https://developer.apple.com/documentation/virtualization/vzvirtiofilesystemdevice/share); [code] [vz SetDirectoryShare](https://github.com/Code-Hex/vz/blob/95ccaa43e2ae2faf1bfe334ac6317c15467e8bad/directory_sharing_device.go#L72-L88) | 12.0 | Not needed if one parent directory is shared; effect on already-open files unknown |
| DiskImageKit stacked images | **Proven in doc**; not a hot-add mechanism | [doc] [DiskImageKit](https://developer.apple.com/documentation/diskimagekit) | 27.0 | Block-level, assembled before VM creation, deeper stacks slower |
| One VM per container | **Proven in shipping code** | apple/container, nerdbox on macOS (section 1) | 15/26 | Fails the hard requirement (stock dockerd in one shared guest, shared kernel features, Compose networking) |
| Guest discard → holes in RAW file on APFS (virtio-blk) | **Proven in a test** in Apple's repo | [code] [testPodVolumeTrim](https://github.com/apple/containerization/blob/bf6945657914a13c69ae249b1c7a35038e650b49/Sources/Integration/PodVolumeTests.swift#L975-L1008) | test is macOS-only; minimum not stated | Requires FITRIM or `discard` mount; use `.cached` because of [UTM #4840](https://github.com/utmapp/UTM/issues/4840) |

### Inferences

**Single most promising mechanism: one virtiofs share of the layer store, EROFS file-backed mounts in the guest (loop fallback), overlayfs on top, per-container sparse ext4 file as upper.**
Reasons: (1) it removes the hot-attach problem instead of solving it; (2) it uses only public API available since macOS 12/13, and equally works on libkrun; (3) stock containerd's EROFS snapshotter already prefers file-backed mounts on 6.12+ and falls back to loop, so the guest side may need configuration rather than new code; (4) image delete is a host unlink. Its risk is concentrated in one question a Mac can answer in an afternoon: is VZ virtiofs correct and fast enough as a backing store for large random reads?

If it fails on correctness, the fallback is the fixed-address-space NBD pool (macOS 14+). If it passes but is slow, the upgrade path on macOS 27 is a custom Virtio block or pmem device.

**Prototype experiment (real Mac, Apple silicon, macOS 15 or later; any VZ front end, vfkit shown)**

Host preparation:
```sh
brew install vfkit erofs-utils e2fsprogs crane
mkdir -p ~/lp/layers ~/lp/rw
# one real layer, 4k blocks (nerdbox README: larger block sizes are rejected by the guest)
crane export ubuntu:24.04 - | mkfs.erofs -b 4096 --tar=f ~/lp/layers/l1.erofs /dev/stdin
shasum -a 256 ~/lp/layers/l1.erofs
# boot a guest with kernel >= 6.12, CONFIG_EROFS_FS_BACKED_BY_FILE=y, CONFIG_VIRTIO_FS=y
vfkit --cpus 4 --memory 4096 \
  --bootloader linux,kernel=vmlinux,initrd=initrd,cmdline="console=hvc0" \
  --device virtio-serial,stdio \
  --device virtio-fs,sharedDir=$HOME/lp,mountTag=lp \
  --device virtio-blk,path=$HOME/lp/root.img
```
Guest, test A (file-backed EROFS on virtiofs):
```sh
mount -t virtiofs lp /lp
mkdir -p /m/l1 /m/l1d
mount -t erofs -o ro /lp/layers/l1.erofs /m/l1             # expect success; -ENOTBLK or EINVAL = refuted
mount -t erofs -o ro,directio /lp/layers/l1.erofs /m/l1d   # check /proc/mounts shows ",directio"
sha256sum /lp/layers/l1.erofs                               # must equal host digest
find /m/l1 -type f -print0 | xargs -0 sha256sum > /tmp/a    # full read; repeat after: echo 3 > /proc/sys/vm/drop_caches
fio --name=rr --directory=/m/l1/usr/lib --rw=randread --bs=4k --size=256m --readonly --time_based --runtime=30
grep -E 'Cached|Mapped' /proc/meminfo                       # compare ro vs ro,directio for double caching
```
Test B (the actual open question: a layer that did not exist at boot):
```sh
# host, while the VM is running:
crane export node:22 - | mkfs.erofs -b 4096 --tar=f ~/lp/layers/l2.erofs /dev/stdin
# guest:
mount -t erofs -o ro /lp/layers/l2.erofs /m/l2
mount -t overlay overlay -o lowerdir=/m/l2:/m/l1 /m/merged && chroot /m/merged node -v
```
Test C (loop fallback): `losetup -r --direct-io=on -f --show /lp/layers/l1.erofs` then `mount -t erofs`; `losetup -l` must still show DIO=1; repeat the fio run.
Test D (writable layer and reclaim through virtiofs):
```sh
truncate -s 20G /lp/rw/c1.img && mkfs.ext4 -q /lp/rw/c1.img
mount -o loop,discard /lp/rw/c1.img /m/up
dd if=/dev/urandom of=/m/up/blob bs=1M count=2048 conv=fsync && rm /m/up/blob && fstrim -v /m/up
# host: du -k ~/lp/rw/c1.img before and after; then umount in guest, rm on host, confirm df returns the space
```
Test E (stock engine): run containerd 2.x in the guest with the erofs snapshotter root on `/lp/snap`, `default_size = "20GiB"`, and pull/run/delete an image through dockerd; compare `du -sk ~/lp` with the image's uncompressed size.
Test F (fault behaviour): host `rm` of a mounted layer file; `kill -STOP` of the VM process for 60 s; VM pause/resume; host sleep/wake. Check `dmesg` for FUSE or EROFS errors and re-run the checksum pass.
Pass criteria: A and B mount without error; checksums identical cold and warm across 10 cache-drop cycles and under `stress-ng --vm` memory pressure on the host; cold 4k random read within about 3× of the same file on virtio-blk `.cached`; D shows host `du` dropping after `fstrim` (or, failing that, after unlink).

Fallback experiment (NBD pool): `brew install nbdkit`; export a 1 TiB sparse address space whose ranges map to layer files (nbdkit `ondemand`/`split`-style or a small custom plugin) over a Unix socket; boot with `--device nbd,uri=nbd+unix:///?socket=/tmp/pool.sock`; in the guest `mount -t erofs -o ro,fsoffset=<bytes> /dev/vdb /m/l1`; add a mapping on the host while the VM runs and mount it at the new offset.

Programmatic equivalents: `VZVirtioFileSystemDeviceConfiguration(tag:)` + `VZSingleDirectoryShare`; `VZNetworkBlockDeviceStorageDeviceAttachment(url:timeout:isForcedReadOnly:synchronizationMode:)`; for the USB comparison `VZXHCIControllerConfiguration()` at boot then `vm.usbControllers.first!.attach(device: VZUSBMassStorageDevice(configuration: .init(attachment: try VZDiskImageStorageDeviceAttachment(url:readOnly:true, cachingMode:.cached, synchronizationMode:.fsync))))` on the VM queue, repeated 50 times to find a device-count ceiling and per-attach latency.

### Gaps (what cannot be verified without a real Mac)
- Whether `mount -t erofs` of a virtiofs-hosted file succeeds on VZ's virtiofs and returns correct data under host memory pressure.
- VZ virtiofs throughput for large random reads, O_DIRECT support, punch-hole support, and behaviour across pause/resume and host sleep.
- Whether stock containerd's erofs snapshotter accepts a virtiofs root directory (it may probe filesystem features).
- USB mass-storage: device-count ceiling, attach latency, Linux guest throughput, and stability with tens of devices.
- VZ NBD client: TRIM forwarding, reconnect semantics, throughput.
- Custom Virtio device: acceptance of device IDs 2/27, config-change interrupt on `update()`, file-backed `mapMemory`, throughput.
- Apple's `testPodVolumeTrim` was read, not run; the minimum macOS on which discard punches holes is not stated anywhere.
- The UTM #4840 comments from Nov–Dec 2026 were read through a summarising tool; the exact wording and the claim that it reproduces without a VM should be re-read before being quoted in a report.

---

## Blocked hosts

- `api.github.com` and `github.com` issue/commit HTML through curl: refused for repositories not attached to this session ("GitHub access to this repository is not enabled"). `git clone` and `raw.githubusercontent.com` worked; individual GitHub issues were readable only through the WebFetch tool (summarised, not raw).
- `lore.kernel.org` search endpoints: HTTP 403 from the site.
- `developer.apple.com/forums/*`: browser-verification page through curl, HTTP 429 through WebFetch. Documentation JSON and the WWDC video page worked.
- `capsem-docs.pages.dev`: not resolvable (outside the allowed domains).
- `pkg.go.dev`, GitLab (imago crate source): not attempted or not reachable; tmc/apple was read from a GitHub clone instead.
- WebFetch could not resolve `docs.docker.com` or `docs.orbstack.dev`; both were read with curl.
