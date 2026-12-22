# Optional: tidy up an onn. Google TV stick

**Nothing here is needed for HomeFlix.** These are reversible tweaks that were tested on an onn. Full HD Streaming
Device (`onn_2k_gtv`, Android 14). They remove some preinstalled apps, give you a cleaner home screen without
sponsored rows, and block ads with a DNS setting. Other Google TV devices are similar, but package names can differ.
Check every package on your own device first.

**Rules this guide sticks to:** no root, no bootloader unlocking, no flashing. Only per-user removals and settings,
undone by [`restore.ps1`](restore.ps1) or by a factory reset. A system or Play Store update may bring removed apps
back. Re-run the commands if that happens.

You need `adb` connected to the stick ([install-tv-app.md](install-tv-app.md), Method B). Below, `adb shell …` means
`adb -s TV-IP:PORT shell …`.

## 0. Back up first

```powershell
mkdir onn-backup
adb shell pm list packages -f   > onn-backup\packages-all.txt
adb shell pm list packages -d   > onn-backup\packages-disabled.txt
adb shell settings list global  > onn-backup\settings-global.txt
adb shell settings list secure  > onn-backup\settings-secure.txt
adb shell cmd package resolve-activity --brief -c android.intent.category.HOME -a android.intent.action.MAIN > onn-backup\default-home.txt
```

## 1. Remove apps you don't use (low risk)

These system apps aren't running in the background, so removing them frees little RAM. It mainly declutters.

```powershell
foreach ($p in 'com.google.android.youtube.tvmusic','com.google.android.play.games','com.google.android.marvin.talkback',
               'com.android.printspooler','com.google.android.feedback','com.android.tv.feedbackconsent',
               'com.google.android.syncadapters.calendar') {
  adb shell pm uninstall -k --user 0 $p
}
```

| Package | What it is |
|---|---|
| `com.google.android.youtube.tvmusic` | YouTube Music |
| `com.google.android.play.games` | Google Play Games |
| `com.google.android.marvin.talkback` | TalkBack screen reader: **keep it if anyone in the house uses it** |
| `com.android.printspooler` | Printing |
| `com.google.android.feedback`, `com.android.tv.feedbackconsent` | "Send feedback" to Google |
| `com.google.android.syncadapters.calendar` | Calendar sync (no calendar app on a TV) |

Undo one: `adb shell cmd package install-existing --user 0 <package>`. The APKs stay in the system image; nothing is
deleted.

Why `uninstall -k --user 0` and not `disable-user`: on this firmware the Play Store re-enabled disabled packages
about a minute after a reboot. Uninstall-for-user held.

**Optional, with tradeoffs:**

| Package | What you lose | Undo |
|---|---|---|
| `com.google.android.videos` (`pm disable-user --user 0`) | The "Live TV" inputs (Freeplay channels) and the Google TV store/library content | `pm enable --user 0 com.google.android.videos` |
| `com.google.android.apps.tv.dreamx` | Ambient mode screensaver and the Google Home panel (~60 MB RAM) | `pm enable …` |
| `com.google.android.apps.mediashell` | Chromecast built-in: casting from phones (~20 MB RAM) | `pm enable …` |

**Never remove:** the stock launcher (`com.google.android.apps.tv.launcherx`), Play services and the Play Store,
voice search (`katniss`), the keyboard (`inputmethod.latin`), text-to-speech, anything with `remote`, `bluetooth`,
`GlobalKey` or `droidlogic`/`amlogic` in the name, the setup wizard, system update packages, DRM/WebView, and the
TV settings. Removing these can break the remote, voice search, updates or streaming apps.

## 2. A cleaner home screen: Projectivy Launcher

1. Install **Projectivy Launcher** from the Play Store and open it. In its settings → General, turn on
   **Override current launcher**. It asks for an Accessibility permission, which is how it catches the Home button.
   Optional: turn off *Enable channels* and the usage/crash reports.
2. The stock launcher stays installed, and still shows for a few seconds after a reboot, until Projectivy's
   service starts. Making Projectivy the "default home" doesn't help, because the stock launcher's priority
   outranks it.
3. **The remote's app buttons** (YouTube/Netflix…) stop working with Projectivy in front on Android 14. This restores
   them:
   ```powershell
   adb shell appops set com.google.android.apps.tv.launcherx SYSTEM_ALERT_WINDOW allow
   ```
4. Add HomeFlix to Projectivy's app row.

Undo: turn off the override in Projectivy and uninstall it. Also run
`adb shell appops set com.google.android.apps.tv.launcherx SYSTEM_ALERT_WINDOW default`.

The no-install alternative is Google's **Apps only mode** (Settings → Accounts & Sign In → your profile). It removes
recommendations, but also turns off the Assistant, voice search for content and installing apps from the TV.

## 3. Block ads with Private DNS

```powershell
adb shell settings put global private_dns_mode hostname
adb shell settings put global private_dns_specifier dns.adguard-dns.com
```

AdGuard's public DNS blocks ad and tracker domains for every app on the stick. Limits: **YouTube ads aren't
blocked** (they come from the same servers as the videos), and an app may occasionally refuse to load. Undo:

```powershell
adb shell settings delete global private_dns_mode
adb shell settings delete global private_dns_specifier
```

HomeFlix doesn't use DNS for your server (it connects by IP), so this doesn't affect it.

## 4. A browser that plays video

**TV Bro** (Play Store, open source) is built for the remote and plays normal web video. It can also play a HomeFlix
file directly: `http://SERVER-IP:8765/api/stream/<file id>`. DRM services (Netflix, Prime Video, Disney+) need their
own apps.

## Undo everything

```powershell
.\docs\restore.ps1 -Device TV-IP:PORT -DryRun     # show what would run
.\docs\restore.ps1 -Device TV-IP:PORT             # restore
.\docs\restore.ps1 -Device TV-IP:PORT -RemoveApps # also uninstall Projectivy and TV Bro
adb reboot
```

A factory reset (Settings → System → About → Reset) also restores everything.
