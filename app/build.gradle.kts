plugins {
    id("com.android.application") version "9.5.3"
    id("com.google.gms.google-services") version "4.6.0" apply false
}

if (file("google-services.json").exists()) {
    apply(plugin = "com.google.gms.google-services")
}

val appVersion = providers.gradleProperty("appVersion").getOrElse("0.1.0")
val (major, minor, patch) = requireNotNull(Regex("""(\d{1,4})\.(\d{1,2})\.(\d{1,2})""").matchEntire(appVersion)) {
    "appVersion must look like 1.2.0, with major below 10000 and minor and patch below 100, but it is $appVersion"
}.destructured
val keystorePath: String? = System.getenv("ANDROID_UPLOAD_KEYSTORE_PATH")

android {
    namespace = "dev.olympuslabs.tokenusage"
    compileSdk = 37

    defaultConfig {
        applicationId = "dev.olympuslabs.tokenusage"
        minSdk = 31
        targetSdk = 37
        versionCode = major.toInt() * 10000 + minor.toInt() * 100 + patch.toInt()
        versionName = appVersion
    }

    if (keystorePath != null) {
        val releaseSigning = signingConfigs.create("release") {
            storeFile = file(keystorePath)
            storePassword = System.getenv("ANDROID_KEYSTORE_PASSWORD")
            keyAlias = System.getenv("ANDROID_KEY_ALIAS")
            keyPassword = System.getenv("ANDROID_KEY_PASSWORD")
        }
        buildTypes.getByName("release").signingConfig = releaseSigning
    }

    buildFeatures {
        buildConfig = true
    }
}

dependencies {
    implementation("com.google.firebase:firebase-messaging:26.0.3")
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20261213")
}

tasks.withType<Test>().configureEach {
    inputs.file(rootProject.file("docs/push-message.md"))
}
