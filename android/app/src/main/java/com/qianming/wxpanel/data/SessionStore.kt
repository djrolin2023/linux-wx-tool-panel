package com.qianming.wxpanel.data

import android.content.Context
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.stringPreferencesKey
import androidx.datastore.preferences.preferencesDataStore
import kotlinx.coroutines.flow.first

private val Context.panelDataStore by preferencesDataStore(name = "wxpanel")

/** 服务器地址与登录 Cookie 的本地持久化（DataStore） */
class SessionStore(private val context: Context) {

    private val keyServer = stringPreferencesKey("server_url")
    private val keyCookie = stringPreferencesKey("cookies")

    suspend fun serverUrl(): String = context.panelDataStore.data.first()[keyServer].orEmpty()

    suspend fun saveServer(url: String) {
        context.panelDataStore.edit { it[keyServer] = url }
    }

    suspend fun cookie(): String = context.panelDataStore.data.first()[keyCookie].orEmpty()

    suspend fun saveCookie(raw: String) {
        context.panelDataStore.edit { it[keyCookie] = raw }
    }

    suspend fun clearSession() {
        context.panelDataStore.edit { it.remove(keyCookie) }
    }
}
