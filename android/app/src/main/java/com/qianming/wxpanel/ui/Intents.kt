package com.qianming.wxpanel.ui

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.widget.Toast

fun Context.toast(message: String) {
    Toast.makeText(this, message, Toast.LENGTH_SHORT).show()
}

fun Context.openExternal(url: String) {
    runCatching {
        startActivity(
            Intent(Intent.ACTION_VIEW, Uri.parse(url)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        )
    }.onFailure { toast("无法打开链接：$url") }
}

/** 拉起微软远程桌面 APP（未安装则跳到应用商店） */
fun Context.openRdpClient() {
    val pkg = "com.microsoft.rdc.androidx"
    val launch = packageManager.getLaunchIntentForPackage(pkg)
    if (launch != null) {
        runCatching { startActivity(launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }
            .onFailure { toast("无法启动远程桌面") }
    } else {
        openExternal("https://play.google.com/store/apps/details?id=$pkg")
    }
}
