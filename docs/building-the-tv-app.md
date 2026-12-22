# Building the TV app yourself

You only need this if you want to change the app. The release already contains a ready APK.

## Requirements

- **Android Studio** (latest stable). It brings the JDK (`jbr`) and the Android SDK.
- In Android Studio's SDK Manager: the SDK platform the project's `compileSdk` names (see `tv-app/app/build.gradle.kts`)
  and **Android SDK Platform-Tools** (for `adb`).

## Build

Open `tv-app/` in Android Studio, or from PowerShell:

```powershell
cd tv-app
$env:JAVA_HOME = "C:\Program Files\Android\Android Studio\jbr"
.\gradlew.bat assembleRelease
```

(macOS/Linux: `./gradlew assembleRelease`, with `JAVA_HOME` pointing at Android Studio's `jbr`.)

The APK is `tv-app/app/build/outputs/apk/release/app-release.apk`. Install it as in
[install-tv-app.md](install-tv-app.md) (Method B): `adb install -r app\build\outputs\apk\release\app-release.apk`.

Use the **release** build on the TV. It's optimized with R8 and much smoother than the debug build.

## Signing

Android only installs an update over an existing app if both are signed with the **same key**.

- **Without setup**, release builds are signed with your machine's Android **debug key**. Fine for yourself. But it
  can't update a HomeFlix installed from the official release (uninstall that first), and vice versa.
- **To sign with your own release key**, create one once:

  ```powershell
  cd tv-app
  & "$env:JAVA_HOME\bin\keytool.exe" -genkeypair -v -keystore homeflix-release.keystore -storetype PKCS12 `
      -alias homeflix -keyalg RSA -keysize 4096 -validity 10000
  ```

  keytool asks for a password (typed in the terminal) and your name. Then create `tv-app/keystore.properties`:

  ```properties
  storeFile=homeflix-release.keystore
  storePassword=YOUR-PASSWORD
  keyAlias=homeflix
  keyPassword=YOUR-PASSWORD
  ```

  `build.gradle.kts` picks it up automatically. Both files are in `.gitignore`. **Never commit or share them, and back
  them up.** If you lose the keystore, you can't publish updates that install over your existing app.

## Project layout

```
tv-app/app/src/main/java/app/homeflix/tv/
  data/      API client (OkHttp), models, settings, mDNS discovery, repository
  device/    what this device can decode (MediaCodecList), reported to the server
  ui/        Compose for TV screens: home, details, search, settings, player (Media3)
```

The app reports what the device can decode (`MediaCodecList`) to the server, which picks a direct-play version of
each title. API reference: [api.md](api.md).
