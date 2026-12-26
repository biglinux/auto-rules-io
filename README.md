# auto-rules-io

**CPU, I/O, memory and boot tuning for [BigLinux](https://www.biglinux.com.br).**

Your laptop has one disk, and everybody wants it at the same time: the indexer, the package manager, the backup, the browser you just clicked on. Guess which one you are waiting for. This package makes sure it is the browser that gets through, picks a sane I/O scheduler for each disk, and stops the boot from redoing work pacman already did.

No GUI, no "AI-powered optimizer". Udev rules, systemd drop-ins, sysctl files and five short shell scripts.

## Contents

- [What's in the box](#whats-in-the-box)
- [Install](#install)
- [CPU scheduler](#cpu-scheduler)
- [CPU frequency](#cpu-frequency)
- [I/O scheduler](#io-scheduler)
- [Disk latency target for the session](#disk-latency-target-for-the-session)
- [Btrfs readahead](#btrfs-readahead)
- [Faster boot and login](#faster-boot-and-login)
- [Virtual machines and containers](#virtual-machines-and-containers)
- [Memory and swap](#memory-and-swap)
- [Btrfs housekeeping](#btrfs-housekeeping)
- [Odds and ends](#odds-and-ends)
- [Checks](#checks)
- [License](#license)

## What's in the box

| File | What it does |
|---|---|
| `usr/bin/auto-rules-io-pstate`, `usr/lib/systemd/system/auto-rules-io-pstate.service` | Picks the CPU pstate mode, passive or active, for the processor at boot |
| `usr/share/libalpm/scripts/auto-rules-io-iso-pstate-parameters` and its hook | Once, removes the pstate parameters older ISOs wrote into the kernel command line |
| `usr/lib/udev/rules.d/60-ioschedulers.rules` | Picks the I/O scheduler per disk type; shortens requests and lengthens the queue on SATA SSDs with ADIOS 4; sets APM level 127 on internal rotational disks |
| `usr/lib/udev/rules.d/60-btrfs-readahead.rules`, `usr/lib/udev/btrfs-readahead` | Btrfs readahead per disk type: 128 KB on rotational disks, 512 KB on the others |
| `usr/lib/systemd/system/user.slice.d/50-io-latency.conf` | 20 ms disk latency target for every login session |
| `usr/lib/systemd/system/user@.service.d/50-io-latency.conf` | Hands the `io` controller to the user manager |
| `usr/lib/systemd/user/{app,session}.slice.d/50-io-latency.conf` | The same target inside the session |
| `usr/lib/systemd/system/ldconfig.service.d/50-pacman.conf` | Rebuilds the linker cache at boot only when it is missing |
| `usr/lib/systemd/user/app-snap\x2duserd\x2dautostart@autostart.service.d/50-snapd.conf` | Runs snapd's login helper only where snapd is enabled |
| `usr/lib/systemd/system/machine.slice.d/50-cpu-weight.conf` | Gives VMs and containers a fifth of the session's CPU share when both are busy |
| `usr/lib/tmpfiles.d/auto-rules-io-thp.conf` | Transparent huge pages compact in the background, not in the program that asks |
| `usr/lib/sysctl.d/10-auto-rules-io-kernel-info.conf` | Keeps `dmesg` readable without root; shows the addresses in `/proc/kallsyms` only to root |
| `usr/lib/sysctl.d/90-auto-rules-io-memory.conf` | Cache, watermark, writeback and compaction settings tuned for zram |
| `usr/lib/sysctl.d/99-auto-rules-io-games.conf` | Raises `vm.max_map_count` for games |
| `usr/lib/modprobe.d/disable_snd_itco.conf` | Blacklists the Intel chipset watchdog and the PC speaker |
| `usr/bin/big-btrfs-fix-to-timeshift`, `usr/bin/big-btrfs-reclaim`, `usr/lib/systemd/system/big-btrfs-{fix-to-timeshift,reclaim}.service` | Resets the Btrfs default subvolume and turns on the kernel's reclaim of mostly empty data chunks |

## Install

It ships in the BigLinux repositories:

```bash
sudo pacman -S auto-rules-io
```

pacman reloads systemd on install, so the drop-ins are picked up right away; the ldconfig and snapd ones only matter at the next boot and login anyway. Its hooks also apply the sysctl files and the scheduler rules at once. Every file lives under `/usr/lib`: to change one, put a file of the same name in the matching directory under `/etc`, which replaces it.

The install script enables `big-btrfs-reclaim.service`, `big-btrfs-fix-to-timeshift.service` and `auto-rules-io-pstate.service` (on an upgrade, only on the one that brings them; an upgrade also disables the balance units older versions shipped). Where an administrator had disabled the pstate unit of biglinux-improve-compatibility or comm-improve-compatibility, `auto-rules-io-pstate.service` stays disabled too, and where `big-btrfs-balance.service`, which ran `big-btrfs-fix-to-timeshift` in older versions, was disabled, so does `big-btrfs-fix-to-timeshift.service`. It does not touch `/etc/fstab`.

## CPU scheduler

The package depends on [`scx-scheds-biglinux`](https://github.com/biglinux/scx-scheds-biglinux), which runs `scx_cosmos`, a [sched_ext](https://docs.kernel.org/scheduler/sched-ext.html) scheduler, through scx_loader from boot, and sets the kernel's own scheduler for the times none runs. Its README has the measurements and how to choose another scheduler.

`scx_cosmos` places tasks by their own behavior and ignores cgroup CPU weights, so while it runs, the weight `machine.slice` gets (see [Virtual machines and containers](#virtual-machines-and-containers)) and uresourced's boost of the active user and app do not apply. Memory and disk priorities are unaffected.

## CPU frequency

`auto-rules-io-pstate.service` puts Intel CPUs without HWP, and Ice Lake and Tiger Lake (family 6, models 125, 126, 140 and 141), in the `passive` pstate mode at boot, where the kernel's `schedutil` governor follows each core's load; every other Intel CPU and every AMD CPU gets the `active` mode, where the power profile's energy preference sets the speed. On those Intel CPUs schedutil answered bursts and audio sooner for the same power; elsewhere the active mode cost less power in video and at idle. A mode set on the kernel command line (`intel_pstate=` or `amd_pstate=`) is kept. After a switch it restarts power-profiles-daemon, which then drives the new mode. The install script runs it at once, so an upgrade applies without a reboot.

BigLinux ISOs from 2022 to 2024 and the BigCommunity minimal ISO from 2025 to 2026 wrote `intel_pstate=`, `amd_pstate=` and `cpuidle.governor=teo` into the installed system's `GRUB_CMDLINE_LINUX_DEFAULT`, so the service kept their mode. Once, `auto-rules-io-iso-pstate-parameters` removes them, only from a line that also holds those ISOs' fixed parameters (`nosoftlockup audit=0 nomce skew_tick=1 intremap=off`), keeps the previous file as `/etc/default/grub.before-pstate-cleanup` and runs `update-grub`. A marker in `/var/lib/auto-rules-io` keeps it from running again, so a parameter set later stays. The running kernel keeps the ISO's mode until the next boot, when the automatic mode takes over.

## I/O scheduler

| Disk | Scheduler |
|---|---|
| Rotational `sd*` (HDD, USB HDD included) | BFQ |
| Non-rotational `sd*` (SATA or USB SSD) | ADIOS, or Kyber on a kernel without it |
| `mmcblk*` (eMMC, SD card) | BFQ |
| `nvme*` | ADIOS, or Kyber on a kernel without it |

linux-big builds ADIOS in; other kernels, Manjaro's included, get Kyber.

With ADIOS 4 (linux-big 7.3 and later; `/sys/block/sdX/queue/iosched/adios_version` shows it), a SATA SSD also gets a queue of 256 requests (`nr_requests`), so programs wait less often for a free one. A disk that takes requests of 1000 KiB or more has them cut to 512 KiB (`max_sectors_kb`), so one large write does not hold up the small reads behind it.

Anything else (`vd*`, a 27th `sd` disk, an eMMC's boot areas) keeps the kernel's default, and so does a disk whose queue offers none of the schedulers named for it. Internal rotational disks also get `hdparm -B 127`, the highest APM level that still lets the disk spin down, provided `hdparm` is installed and the disk supports APM; USB disks are left alone, since USB sticks also report rotational and a USB bridge may not pass the command on.

## Disk latency target for the session

### What it does

The sessions get a 20 ms disk latency target on the disks holding `/` and `/home` (`IODeviceLatencyTargetSec=` on `user.slice`, and on `app.slice` and `session.slice` inside each user manager). `user.slice` holds every login together, so its target is one for all of them, not one per login: a copy in another user's session counts toward it like your own programs do. While the sessions miss it, the kernel's io.latency controller throttles everything around them:

- `system.slice` and `machine.slice`: system services, containers and VMs, including work done on your behalf such as package updates and Docker builds;
- the user's `background.slice`: indexers and other polite-in-theory background jobs.

When the session does no I/O, nothing is throttled and everyone runs at full speed. It works under any scheduler, which is the point: ionice classes only act inside one cgroup under BFQ and not at all under ADIOS or Kyber, and `IOWeight` shares throughput under BFQ but promises nothing about latency.

20 ms comes from measurement: on an HDD it halves a program start against a writer in `system.slice`, as 2 ms does within the spread between starts. A looser target is missed less often, so it throttles the other groups less often.

### Numbers

LibreOffice starting while a root service writes 2 GiB (HDD) or 3 GiB (NVMe) to the same disk, in seconds, 3 starts on the HDD and 1 on the NVMe:

| Disk | No target | 2 ms | 20 ms |
|---|---|---|---|
| HDD (i3-2375M, BFQ) | 26.9–28.2 | 9.4–13.4 | 11.7–14.8 |
| NVMe (Kyber) | 0.45 | 0.50 | 0.48 |

LibreOffice's own files are dropped from the page cache before each start; the libraries it shares with other programs stay cached. On the NVMe the target changes nothing measurable.

### The fine print

- **The bill.** Whatever the target throttles waits while the session misses it. At 2 ms a reader saturating an NVMe lost about a quarter of its rate while the session did any I/O; 20 ms is missed less often. Buffered writes and random reads lost nothing measurable, and nothing measurable was lost on the HDD.
- **Your background counts too.** All I/O from the session counts toward the `user.slice` target, `background.slice` included. While an indexer such as Baloo or localsearch misses the target, system services and VMs are throttled even if no program waits. The kernel adds each request's latency to every ancestor group with a target, and `background.slice` lives inside `user.slice`.
- **Storage it can reach.** The target was measured on plain partitions. systemd resolves a LUKS volume, or an LVM volume on a single disk, to the disk under it. On RAID, LVM over several disks, multi-device Btrfs or a network `/home`, the target cannot reach the disks and does nothing.

### Turning it off

`user.slice` holds every login, SSH and root included. On a server, that means an administrator's `pacman -Syu` would throttle the databases and VMs, which is rarely what anyone wants at 3 AM. Mask the three targets and reboot (the `Delegate=io` drop-in is harmless on its own):

```bash
sudo mkdir -p /etc/systemd/system/user.slice.d /etc/systemd/user/app.slice.d /etc/systemd/user/session.slice.d
sudo ln -s /dev/null /etc/systemd/system/user.slice.d/50-io-latency.conf
sudo ln -s /dev/null /etc/systemd/user/app.slice.d/50-io-latency.conf
sudo ln -s /dev/null /etc/systemd/user/session.slice.d/50-io-latency.conf
```

The reboot is not optional: systemd drops the setting but leaves the kernel's target in place. Clearing it by hand (`target=0` in `io.latency`) while it throttles leaves the throttled groups delayed until reboot anyway, because the kernel only clears the delay on the group that had the target.

## Btrfs readahead

Btrfs reads ahead at least 4096 KB per file, whatever the disk. A file copy then keeps the disk busy in 4096 KB runs while a program that is starting waits for its own pages, and the session's latency target cannot help, since the copy runs in the session too. `60-btrfs-readahead.rules` sets 128 KB, the kernel's default for a disk, on each Btrfs filesystem with a device on a rotational disk, and 512 KB on the others; a LUKS or LVM volume counts as the disks under it. Btrfs sets its own value while mounting, after the kernel announces the filesystem, so the rule's helper, `btrfs-readahead`, waits up to 30 seconds for the mount to finish; a mount that fails or takes longer keeps the Btrfs value. The disk type is the kernel's `rotational` flag, read at mount and again whenever udev rules are reloaded, so a Btrfs on a USB stick, which reports rotational, gets 128 KB. The disk's own `read_ahead_kb` does not reach Btrfs files and is left alone.

Cold starts next to a sequential read of a large file on the same disk, medians in seconds. Each run alternated its values, and 128 KB ran in each HDD run as the reference.

HDD (i3-2375M, 5400 rpm, BFQ), 2 to 6 starts per value:

| Run | Readahead | KWrite | LibreOffice | The copy meanwhile |
|---|---|---|---|---|
| 1 | 4096 KB | 64.2 | 63.1 | 68 MB/s |
| 1 | 128 KB | 25.5 | 27.9 | 31 MB/s |
| 2 | 512 KB | 32.9 | 32.6 | 46 MB/s |
| 2 | 256 KB | 27.9 | 28.4 | 39 MB/s |
| 2 | 128 KB | 22.0 | 26.4 | 32 MB/s |
| 3 | 128 KB | 25.9 | 27.7 | 35 MB/s |
| 3 | 64 KB | 21.8 | 23.8 | 26 MB/s |

Each step down shortens the start and slows the copy while the program starts: from 128 to 64 KB the start gains about 15% and the copy loses a quarter of its pace. A copy alone read as fast at every value measured (64, 128, 1024 and 4096 KB: 61 to 105 MB/s, within the spread between runs), and starts with nothing else running, or next to a writer, did not change measurably.

NVMe (Ryzen 7 5700U, Kyber), 10 starts per value:

| Readahead | KWrite next to the copy | LibreOffice next to the copy | LibreOffice alone | A copy alone |
|---|---|---|---|---|
| 4096 KB | 1.28 | 1.48 | 0.66 | 1638 MB/s |
| 512 KB | 0.58 | 0.85 | 0.66 | 1831 MB/s |
| 256 KB | 0.57 | 0.86 | 0.70 | 1847 MB/s |
| 128 KB | 0.47 | 0.91 | 0.78 | 1527 MB/s |

The first two rows come from one run, with 2048 and 1024 KB falling between them; the other two from a second run, in which 512 KB repeated its numbers. Below 512 KB LibreOffice starting alone slows down. SATA SSDs and eMMC get 512 KB as well, though only an NVMe was measured.

## Faster boot and login

### Linker cache

`ldconfig.service` rebuilds `/etc/ld.so.cache` at boot only when the cache is missing or empty, instead of at the first boot after every update. pacman already runs ldconfig after each transaction, so the boot was redoing it inside `sysinit.target`, where everything else waits: 8.8–9.9 s cold on an HDD, 0.5 s on an NVMe.

If you add libraries without pacman (a `systemd-sysext` image, a transaction killed halfway), run `sudo ldconfig` yourself. You were going to anyway, right?

### snapd

snapd's XDG autostart (`snap userd --autostart`) only starts where snapd is enabled, that is, where `/run/snapd.socket` exists. With snapd turned off it still ran at every login and achieved nothing in 3.3–4.2 s cold on an HDD.

## Virtual machines and containers

`machine.slice`, where libvirt VMs and systemd-nspawn containers run, gets `CPUWeight=20` against the default 100 of `user.slice`: while both want the processor, the sessions get five times its share. It is a share, not a limit: an idle desktop leaves the VMs every free CPU. The weight applies under the kernel's fair scheduler; `scx_cosmos` ignores it and keeps the desktop responsive by favoring tasks that run briefly (see [CPU scheduler](#cpu-scheduler)). Their disk I/O is already throttled by the session's latency target.

## Memory and swap

`90-auto-rules-io-memory.conf` assumes zram (or zswap) for swap; `vm.swappiness` keeps the kernel's default:

| Setting | Value | Effect |
|---|---|---|
| `vm.vfs_cache_pressure` | 75 | Keep directory and inode caches a little longer |
| `vm.watermark_scale_factor` | 150 | Wider gap between watermarks, so kswapd starts earlier |
| `vm.dirty_background_bytes` / `vm.dirty_bytes` | 256 MB / 512 MB | At most 512 MB waiting to be written. On Btrfs, gigabytes waiting behind a big copy keep the metadata space every file creation needs, and programs stall for seconds |
| `vm.extfrag_threshold` | 300 | Compact rather than reclaim a bit sooner (default 500) |

Transparent huge pages are set to `defer` (`/sys/kernel/mm/transparent_hugepage/defrag`, through `auto-rules-io-thp.conf`): a program that asks for them with `madvise` (the mold linker, QEMU, JIT runtimes) gets one when a free one exists and otherwise goes on with normal pages while kcompactd compacts in the background. Under the kernel default, `madvise`, that program compacts memory itself and stalls; a mold link was measured spending over 30 s of an hour stalled that way on a 32 GB desktop.

`vm.min_free_kbytes` is not here: the `pre-systemd-swap` service sets it to 3% of RAM, up to 512 MB.

## Btrfs housekeeping

Btrfs hands out disk space in chunks of about 1 GiB, one kind for file data and another for metadata. Deleting files leaves data chunks partly empty, and the space they hold stays allocated, so a filesystem can show plenty of free space yet have no unallocated space left for a new metadata chunk: writes then fail with "no space left", and a transaction that fails that way turns the filesystem read-only. Each mounted, read-write Btrfs filesystem is looked after once, whichever subvolumes are mounted; one on a removable disk (the disk's `removable` flag in sysfs) or on a USB disk is left alone, and so is one whose data and metadata share block groups (`mkfs.btrfs --mixed`).

- **At every boot**, `big-btrfs-reclaim.service` turns on `dynamic_reclaim` and `periodic_reclaim` in `/sys/fs/btrfs/<UUID>/allocation/data/`. The kernel then moves the data out of mostly empty data chunks and frees them on its own, harder the closer unallocated space gets to zero, aiming to keep ten data chunks' worth of space unallocated (10 GiB with the usual 1 GiB chunks). It leaves recently used chunks alone unless space is urgent. There is no scheduled balance: the kernel decides when and how much to reclaim. These switches came in Linux 6.11; on an older kernel the unit logs one line per filesystem and does nothing. Metadata is not touched.
- **At every boot**, `big-btrfs-fix-to-timeshift.service` resets the default subvolume to the top-level one (the parent of `@`), which Timeshift expects. It does so only when the kernel command line names the root subvolume (`rootflags=subvol=@`, as BigLinux's GRUB entries do): a system that boots whatever the default subvolume is would otherwise find the top level at the next boot.

Both boot units are ordered after `multi-user.target`, so boot does not wait for them. To see what they did:

```bash
journalctl -b -u big-btrfs-reclaim -u big-btrfs-fix-to-timeshift
```

## Odds and ends

- `99-auto-rules-io-games.conf` sets `vm.max_map_count` to 2147483642, the value SteamOS uses for games. The `99-` prefix puts it after Manjaro's `10-manjaro.conf`, which sets it too: sysctl files apply in name order, and the later name wins.
- `10-auto-rules-io-kernel-info.conf` lets a user without root read the kernel log (`kernel.dmesg_restrict = 0`), which the kernel's build would hide, so support can ask anyone for `dmesg`. It shows the addresses in `/proc/kallsyms` and other `%pK` output only to `CAP_SYSLOG` (`kernel.kptr_restrict = 1`), also when `kernel.perf_event_paranoid` is lowered to 1 or below for profiling, which alone would show every user the symbol table KASLR hides; `perf` run without root then resolves no kernel symbols, though its samples still carry raw kernel addresses: only `kernel.perf_event_paranoid` 2 or higher (the default is 2) keeps unprivileged profiling out of the kernel. A readable log can carry addresses as well: one printed with `%px`, or with `%pK` by a privileged task, reaches every user through `dmesg`. A file in `/etc/sysctl.d` with a later name, such as `99-local.conf`, sets them otherwise.
- `disable_snd_itco.conf` blacklists `iTCO_wdt`, the Intel chipset watchdog, which nothing on the desktop arms, and `pcspkr`, the PC speaker, so nothing beeps at you from the motherboard. It applies from the next boot.

## Checks

```bash
python3 -m unittest discover -s tests
```

`systemd-exposure.json` records the `systemd-analyze security` score of each system service, so a change that raises it stands out in review.

## License

GPL, as declared in [`pkgbuild/PKGBUILD`](pkgbuild/PKGBUILD).
