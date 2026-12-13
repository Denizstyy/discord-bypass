plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "io.github.denizstyy.discorderisim"
    compileSdk = 35

    defaultConfig {
        applicationId = "io.github.denizstyy.discorderisim"
        minSdk = 29 // Android 10+
        targetSdk = 35
        versionCode = 10
        versionName = "2.7"

        ndk {
            abiFilters += listOf("arm64-v8a", "armeabi-v7a", "x86_64")
        }
        externalNativeBuild {
            ndkBuild {
                // Yerel kütüphane JNI'yi bu sınıfa bağlar: TProxyService.kt
                arguments += listOf(
                    "APP_CFLAGS+=-DPKGNAME=io/github/denizstyy/discorderisim -DCLSNAME=TProxyService -ffile-prefix-map=${rootDir}=.",
                    "APP_LDFLAGS+=-Wl,--build-id=none",
                )
            }
        }
    }

    externalNativeBuild {
        ndkBuild {
            path = file("src/main/jni/Android.mk")
        }
    }

    // Sabit imza anahtarı: her sürüm aynı anahtarla imzalanmalı, yoksa Android güncellemeyi
    // eskisinin üstüne kurmaz. Anahtar GitHub'da ANDROID_KEYSTORE gizli değişkeninde durur;
    // iş akışı onu ANDROID_KEYSTORE_FILE'a yazar. Yoksa (yerel derleme) debug anahtarı kullanılır.
    val keystore = System.getenv("ANDROID_KEYSTORE_FILE")?.let { file(it) }?.takeIf { it.exists() }
    signingConfigs {
        if (keystore != null) {
            create("sabit") {
                storeFile = keystore
                storeType = "pkcs12"
                storePassword = "discorderisim"
                keyAlias = "discorderisim"
                keyPassword = "discorderisim"
            }
        }
    }

    buildTypes {
        debug {
            if (keystore != null) signingConfig = signingConfigs.getByName("sabit")
        }
        release {
            isMinifyEnabled = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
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

// Ek Java/Kotlin kütüphanesi yok. Yerel kütüphane: hev-socks5-tunnel (src/main/jni, git alt modülü).
