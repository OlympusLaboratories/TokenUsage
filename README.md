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

Do this one time, on a Mac with `mise` and `gh`. Every release must use the same key. If you lose the key, you must uninstall the app before you can install a newer version.

1. In your password manager, make a new item with the title `TokenUsage Android signing key`. Generate a password of 20 or more letters and numbers, and save the item.

2. Create the key. Paste the password when the command asks for it, then paste it again.

   ```sh
   mise exec java@temurin-17.0.19+10 -- keytool -genkeypair -keystore ~/tokenusage-upload.jks -alias tokenusage -keyalg RSA -keysize 4096 -validity 10000 -dname "CN=TokenUsage"
   ```

3. Store the key in the GitHub secrets.

   ```sh
   base64 -i ~/tokenusage-upload.jks | gh secret set ANDROID_UPLOAD_KEYSTORE -R OlympusLaboratories/TokenUsage
   ```

4. Store the name of the key.

   ```sh
   gh secret set ANDROID_KEY_ALIAS -R OlympusLaboratories/TokenUsage --body tokenusage
   ```

5. Store the password. Paste it when the command asks for it.

   ```sh
   gh secret set ANDROID_KEYSTORE_PASSWORD -R OlympusLaboratories/TokenUsage
   ```

6. Store the same password again under the second name. This type of key file has only one password.

   ```sh
   gh secret set ANDROID_KEY_PASSWORD -R OlympusLaboratories/TokenUsage
   ```

7. Show the key file in Finder.

   ```sh
   open -R ~/tokenusage-upload.jks
   ```

8. Attach the file to the password manager item from step 1. This is your backup.

9. Open the [secrets page](https://github.com/OlympusLaboratories/TokenUsage/settings/secrets/actions). It must show these four names:
   - `ANDROID_KEYSTORE_PASSWORD`
   - `ANDROID_KEY_ALIAS`
   - `ANDROID_KEY_PASSWORD`
   - `ANDROID_UPLOAD_KEYSTORE`
