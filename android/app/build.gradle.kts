plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// 功能裁剪：面板「APP 打包」页通过 -PappFeatures=dashboard,services,... 传入，
// 生成 BuildConfig.FEATURE_XXX 供界面按开关渲染；未传参时构建完整功能。
val featureIds = listOf(
    "dashboard", "services", "novnc", "rdp", "webpanel",
    "memotrace", "openclaw", "backup", "legal", "memos"
)
val enabledFeatures: Set<String> = providers.gradleProperty("appFeatures").orNull
    ?.split(',')
    ?.map { it.trim().lowercase() }
    ?.filter { it.isNotEmpty() }
    ?.toSet()
    ?.takeIf { it.isNotEmpty() }
    ?: featureIds.toSet()

android {
    namespace = "com.qianming.wxpanel"
    compileSdk = 34

    defaultConfig {
        applicationId = "com.qianming.wxpanel"
        minSdk = 24
        targetSdk = 34
        versionCode = 1
        versionName = "1.0.0"

        featureIds.forEach { id ->
            buildConfigField(
                "boolean",
                "FEATURE_" + id.uppercase().replace('-', '_'),
                enabledFeatures.contains(id).toString()
            )
        }
    }

    buildTypes {
        debug {
            isMinifyEnabled = false
        }
        release {
            isMinifyEnabled = false
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = "17"
    }

    buildFeatures {
        compose = true
        buildConfig = true
    }

    composeOptions {
        kotlinCompilerExtensionVersion = "1.5.14"
    }

    packaging {
        resources {
            excludes += "/META-INF/{AL2.0,LGPL2.1}"
        }
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.lifecycle:lifecycle-runtime-ktx:2.8.4")
    implementation("androidx.lifecycle:lifecycle-viewmodel-compose:2.8.4")
    implementation("androidx.activity:activity-compose:1.9.1")

    implementation(platform("androidx.compose:compose-bom:2024.06.00"))
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.ui:ui-graphics")
    implementation("androidx.compose.ui:ui-tooling-preview")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-extended")

    implementation("androidx.datastore:datastore-preferences:1.1.1")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    implementation("com.google.code.gson:gson:2.11.0")

    debugImplementation("androidx.compose.ui:ui-tooling")
}
