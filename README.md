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
