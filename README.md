# auto-rules-io

**CPU, I/O, memory and boot tuning for [BigLinux](https://www.biglinux.com.br).**

Your laptop has one disk, and everybody wants it at the same time: the indexer, the package manager, the backup, the browser you just clicked on. Guess which one you are waiting for. This package makes sure it is the browser that gets through, picks a sane I/O scheduler for each disk, and stops the boot from redoing work pacman already did.

No GUI, no "AI-powered optimizer". Udev rules, systemd drop-ins, sysctl files and two short shell scripts.

## Contents

- [What's in the box](#whats-in-the-box)
- [Install](#install)
- [CPU scheduler](#cpu-scheduler)
- [I/O scheduler](#io-scheduler)
- [Disk latency target for the session](#disk-latency-target-for-the-session)
- [Faster boot and login](#faster-boot-and-login)
- [Virtual machines and containers](#virtual-machines-and-containers)
- [Memory and swap](#memory-and-swap)
- [Btrfs housekeeping](#btrfs-housekeeping)
- [Odds and ends](#odds-and-ends)
- [License](#license)

## What's in the box

| File | What it does |
|---|---|
| `usr/lib/sysctl.d/90-auto-rules-io-scheduler.conf` | Turns linux-big's BORE patch off, for the times no sched_ext scheduler runs |
| `usr/lib/udev/rules.d/60-ioschedulers.rules` | Picks the I/O scheduler per disk type; sets APM level 127 on internal rotational disks |
| `usr/lib/systemd/system/user.slice.d/50-io-latency.conf` | 20 ms disk latency target for every login session |
| `usr/lib/systemd/system/user@.service.d/50-io-latency.conf` | Hands the `io` controller to the user manager |
| `usr/lib/systemd/user/{app,session}.slice.d/50-io-latency.conf` | The same target inside the session |
| `usr/lib/systemd/system/ldconfig.service.d/50-pacman.conf` | Rebuilds the linker cache at boot only when it is missing |
| `usr/lib/systemd/user/app-snap\x2duserd\x2dautostart@autostart.service.d/50-snapd.conf` | Runs snapd's login helper only where snapd is enabled |
| `usr/lib/systemd/system/machine.slice.d/50-cpu-weight.conf` | Gives VMs and containers a fifth of the session's CPU share when both are busy |
| `usr/lib/tmpfiles.d/auto-rules-io-thp.conf` | Transparent huge pages compact in the background, not in the program that asks |
| `usr/lib/sysctl.d/90-auto-rules-io-memory.conf` | Swap, cache and writeback settings tuned for zram |
| `usr/lib/sysctl.d/99-auto-rules-io-games.conf` | Raises `vm.max_map_count` for games |
| `usr/lib/modprobe.d/disable_snd_itco.conf` | Blacklists the Intel chipset watchdog and the PC speaker |
| `usr/bin/big-btrfs-fix-to-timeshift`, `usr/bin/big-btrfs-reclaim`, `usr/lib/systemd/system/big-btrfs-{fix-to-timeshift,reclaim}.service` | Resets the Btrfs default subvolume and turns on the kernel's reclaim of mostly empty data chunks |

## Install

It ships in the BigLinux repositories:

```bash
sudo pacman -S auto-rules-io
```

pacman reloads systemd on install, so the drop-ins are picked up right away; the ldconfig and snapd ones only matter at the next boot and login anyway. Its hooks also apply the sysctl files and the scheduler rules at once. Every file lives under `/usr/lib`: to change one, put a file of the same name in the matching directory under `/etc`, which replaces it.

The install script enables `big-btrfs-reclaim.service` and `big-btrfs-fix-to-timeshift.service` (on an upgrade, only on the one that brings them; an upgrade also disables the balance units older versions shipped), and `scx_loader.service` from `scx-tools` (see [CPU scheduler](#cpu-scheduler)). It does not touch `/etc/fstab`.

## CPU scheduler

The package depends on `scx-scheds-biglinux`, BigLinux's build of `scx-scheds` with patches to `scx_cosmos`, and on `scx-tools`. It writes `/etc/scx_loader.toml` with `default_sched = "scx_cosmos"` and enables `scx_loader.service`, which loads `scx_cosmos`, a [sched_ext](https://docs.kernel.org/scheduler/sched-ext.html) scheduler, into the kernel at boot. It hands the processor first to the tasks that run briefly and sleep, the way a video player, the compositor and a terminal you type in do, so a build in the background takes the rest without making them wait.

On an 8-core Ryzen laptop, with `cargo build -j16` of a 616-crate workspace running beside a fullscreen 1080p60 video decoded in software (as Chrome does on NVIDIA), the video dropped 7-12 frames in a minute under `scx_cosmos`, 77-93 under the kernel's own EEVDF and 227-310 under EEVDF with BORE. A thread waking every 16 ms was at most 2-4 ms late, against 5-9 ms. The build used the same CPU time in every case, and idle power did not change. On a 2-core Sandy Bridge laptop with six compiler loops and swap on its hard disk, the video waited 3-5 s per minute for the CPU, against 8-9 s under EEVDF.

When no sched_ext scheduler runs (another kernel, the unit disabled or a scheduler the kernel unloaded), the kernel's fair scheduler takes over. On linux-big that is EEVDF with the BORE patch, which `90-auto-rules-io-scheduler.conf` turns off: BORE cost the same video three times EEVDF's dropped frames, and none of its settings closed the gap.

`scx_cosmos` places tasks by their own behavior and ignores cgroup CPU weights, so while it runs, the weight `machine.slice` gets (see [Virtual machines and containers](#virtual-machines-and-containers)) and uresourced's boost of the active user and app do not apply. Memory and disk priorities are unaffected.

scx_loader also answers on the system bus (`org.scx.Loader`), so a desktop can switch schedulers and modes; polkit asks for the administrator password and keeps the authorization for a few minutes. A switch lasts until the next boot, which starts `default_sched` again. To change the scheduler for good, edit `default_sched` in `/etc/scx_loader.toml` and restart `scx_loader.service`; to keep the kernel's own scheduler, remove that line (an empty file stops scx_loader from starting) and restart the service. Disabling the service is not enough: the desktop starts it again through D-Bus, and it then loads `default_sched`.

The install script writes `/etc/scx_loader.toml` only where neither it nor `/etc/scx_loader/config.toml` exists, so an administrator's configuration is kept. Upgrading from a version that ran `scx_cosmos` through `scx.service` disables that unit and moves to scx_loader, since only one scheduler can be loaded; `/etc/default/scx`, which that unit read, is no longer used. Removing auto-rules-io leaves scx_loader as it is.

## I/O scheduler

| Disk | Scheduler |
|---|---|
| Rotational `sd*` (HDD, USB HDD included) | BFQ |
| Non-rotational `sd*` (SATA or USB SSD) | Kyber |
| `mmcblk*` (eMMC, SD card) | BFQ |
| `nvme*` | Kyber |

Anything else (`vd*`, a 27th `sd` disk, an eMMC's boot areas) keeps the kernel's default, and so does a disk whose queue does not offer that scheduler. Internal rotational disks also get `hdparm -B 127`, the highest APM level that still lets the disk spin down, provided `hdparm` is installed and the disk supports APM; USB disks are left alone, since USB sticks also report rotational and a USB bridge may not pass the command on.

## Disk latency target for the session

### What it does

The sessions get a 20 ms disk latency target on the disks holding `/` and `/home` (`IODeviceLatencyTargetSec=` on `user.slice`, and on `app.slice` and `session.slice` inside each user manager). `user.slice` holds every login together, so its target is one for all of them, not one per login: a copy in another user's session counts toward it like your own programs do. While the sessions miss it, the kernel's io.latency controller throttles everything around them:

- `system.slice` and `machine.slice`: system services, containers and VMs, including work done on your behalf such as package updates and Docker builds;
- the user's `background.slice`: indexers and other polite-in-theory background jobs.

When the session does no I/O, nothing is throttled and everyone runs at full speed. It works under any scheduler, which is the point: ionice classes only act inside one cgroup under BFQ and not at all under Kyber, and `IOWeight` shares throughput under BFQ but promises nothing about latency.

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
- `disable_snd_itco.conf` blacklists `iTCO_wdt`, the Intel chipset watchdog, which nothing on the desktop arms, and `pcspkr`, the PC speaker, so nothing beeps at you from the motherboard. It applies from the next boot.

## License

GPL, as declared in [`pkgbuild/PKGBUILD`](pkgbuild/PKGBUILD).
