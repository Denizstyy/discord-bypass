plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "io.github.denizstyy.discorderisim"
    compileSdk = 35

    defaultConfig {
        applicationId = "io.github.denizstyy.discorderisim"
        minSdk = 29 // VpnService.Builder.setHttpProxy Android 10 gerektirir
        targetSdk = 35
        versionCode = 1
        versionName = "1.0"
    }

    buildTypes {
        release {
            isMinifyEnabled = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"))
            // İmzalama anahtarı yoksa hata vermesin diye release de debug anahtarıyla imzalanır.
            // Play Store'a koymak isterseniz kendi anahtarınızı tanımlayın.
            signingConfig = signingConfigs.getByName("debug")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
}

// Ek kütüphane yok: yalnızca Android platformu ve Kotlin standart kütüphanesi.
