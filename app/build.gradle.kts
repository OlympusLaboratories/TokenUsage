plugins {
    id("com.android.application") version "9.5.3"
}

android {
    namespace = "dev.olympuslabs.tokenusage"
    compileSdk = 37

    defaultConfig {
        applicationId = "dev.olympuslabs.tokenusage"
        minSdk = 31
        targetSdk = 37
        versionCode = 1
        versionName = "0.1.0"
    }

    buildFeatures {
        buildConfig = true
    }
}

dependencies {
    testImplementation("junit:junit:4.13.2")
}
