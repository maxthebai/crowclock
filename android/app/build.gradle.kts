plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

val buildNumber = (System.getenv("GITHUB_RUN_NUMBER") ?: "1").toInt()

android {
    namespace = "de.maxthebai.crowclock"
    compileSdk = 35

    defaultConfig {
        applicationId = "de.maxthebai.crowclock"
        minSdk = 26
        targetSdk = 34
        versionCode = buildNumber
        versionName = "1.0.$buildNumber"
    }

    // Fester Schlüssel im Repo, damit sich jede neue APK über die alte installieren lässt.
    // Für eine private Bastel-App reicht das; der Schlüssel ist öffentlich und schützt nichts.
    signingConfigs {
        create("shared") {
            storeFile = file("crowclock.keystore")
            storePassword = "crowclock"
            keyAlias = "crowclock"
            keyPassword = "crowclock"
        }
    }
    buildTypes {
        release {
            isMinifyEnabled = false
            signingConfig = signingConfigs.getByName("shared")
        }
        debug {
            signingConfig = signingConfigs.getByName("shared")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
}
