# TokenUsage

## Android app

The app is in [`app/`](app). It installs on Android 12 or later.

To build it, you need JDK 17 and the Android SDK. Set `JAVA_HOME` and `ANDROID_HOME` to their folders, then run:

```sh
./gradlew build
```

This command builds the app, runs Android lint and runs the unit tests. You need no key and no config file. The APK to install is `app/build/outputs/apk/debug/app-debug.apk`.

To open the project in Android Studio, use version 2026.2.2 or later.

The same command runs on every pull request, in [`android-ci.yml`](.github/workflows/android-ci.yml).

### Install the app on a phone

1. On the phone, open the [latest release](https://github.com/OlympusLaboratories/TokenUsage/releases/latest). You need no GitHub login.
2. Download `app-release.apk` and open it.
3. If Android asks, allow the browser to install apps.

A newer version installs over the old one. If the phone has a debug build, uninstall it first, because its signature is different.

### Release a version

Push a version tag:

```sh
git fetch origin
git tag v1.2.0 origin/main
git push origin v1.2.0
```

[`release-android.yml`](.github/workflows/release-android.yml) then builds a signed APK and publishes it in a GitHub release. The tag must be `v` and three numbers. The first must be below 10000, and the last two must be below 100. Make each version higher than the last one, because Android refuses to install a lower version over a higher one.

### Create the signing key

Do this one time. Every release must use the same key. If you lose the key, you must uninstall the app before you can install a newer version.

1. Create the key. Choose a password when the command asks for one.

   ```sh
   "$JAVA_HOME/bin/keytool" -genkeypair -keystore ~/tokenusage-upload.jks -alias tokenusage -keyalg RSA -keysize 4096 -validity 10000 -dname "CN=TokenUsage"
   ```

2. Back up `~/tokenusage-upload.jks` and its password. Never commit them.

3. Store the key in the GitHub secrets of this repository:

   ```sh
   base64 -i ~/tokenusage-upload.jks | gh secret set ANDROID_UPLOAD_KEYSTORE
   ```

4. Store the other three values. Each command asks for its value.

   ```sh
   gh secret set ANDROID_KEYSTORE_PASSWORD
   gh secret set ANDROID_KEY_PASSWORD
   gh secret set ANDROID_KEY_ALIAS
   ```

   Enter the same password for the first two, because this type of key file has only one password. The alias is `tokenusage`.

5. Run `gh secret list`. It must show all four names.
