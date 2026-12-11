package com.qianming.wxpanel

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.qianming.wxpanel.data.ApiException
import com.qianming.wxpanel.data.Metrics
import com.qianming.wxpanel.data.PanelApi
import com.qianming.wxpanel.data.PanelRepository
import com.qianming.wxpanel.data.RdpInfo
import com.qianming.wxpanel.data.RuntimeService
import com.qianming.wxpanel.data.ServerAddress
import com.qianming.wxpanel.data.ServiceState
import com.qianming.wxpanel.data.SessionStore
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

data class UiState(
    val booting: Boolean = true,
    val hasServer: Boolean = false,
    val serverUrl: String = "",
    val loggedIn: Boolean = false,
    val setupBusy: Boolean = false,
    val setupError: String? = null,
    val setupInfo: String? = null,
    val loginBusy: Boolean = false,
    val loginError: String? = null,
    val mfaToken: String? = null,
    val mfaNeedSms: Boolean = false,
    val metrics: Metrics? = null,
    val statuses: Map<String, ServiceState> = emptyMap(),
    val services: List<RuntimeService> = emptyList(),
    val rdp: RdpInfo? = null,
    val busyService: String? = null,
    val refreshing: Boolean = false,
    val message: String? = null
)

class PanelViewModel(app: Application) : AndroidViewModel(app) {

    private val store = SessionStore(app)
    private val api = PanelApi(store)
    private val repo = PanelRepository(api, store)

    private val _state = MutableStateFlow(UiState())
    val state: StateFlow<UiState> = _state.asStateFlow()

    init {
        viewModelScope.launch {
            val url = repo.savedServer()
            if (url.isBlank()) {
                _state.update { it.copy(booting = false) }
                return@launch
            }
            repo.bindServer(url)
            val loggedIn = repo.hasSession()
            _state.update {
                it.copy(booting = false, hasServer = true, serverUrl = url, loggedIn = loggedIn)
            }
            if (loggedIn) refreshAll(silent = true)
        }
    }

    /** 首次配置 / 修改服务器地址：先探测连通性，成功后再保存 */
    fun saveServer(rawInput: String, useHttps: Boolean) {
        viewModelScope.launch {
            val url = ServerAddress.build(rawInput, useHttps)
            if (url == null) {
                _state.update { it.copy(setupError = "地址格式不正确，示例：wx.wl.gd.cn 或 192.168.1.10:8090") }
                return@launch
            }
            _state.update { it.copy(setupBusy = true, setupError = null, setupInfo = null) }
            try {
                val info = repo.testConnection(url)
                repo.saveServer(url)
                _state.update {
                    it.copy(
                        setupBusy = false,
                        setupInfo = info,
                        serverUrl = url,
                        hasServer = true,
                        loggedIn = false,
                        loginError = null
                    )
                }
            } catch (e: ApiException) {
                _state.update { it.copy(setupBusy = false, setupError = e.message) }
            } catch (e: Exception) {
                _state.update { it.copy(setupBusy = false, setupError = e.message ?: "连接失败") }
            }
        }
    }

    fun login(password: String, remember: Boolean) {
        viewModelScope.launch {
            _state.update { it.copy(loginBusy = true, loginError = null) }
            try {
                val result = repo.login(password, remember)
                when {
                    result.mfaTriggered && result.phase1Token != null -> _state.update {
                        it.copy(
                            loginBusy = false,
                            mfaToken = result.phase1Token,
                            mfaNeedSms = result.needSmsSend,
                            loginError = if (result.needTotp || result.needSmsSend) null
                            else "需要在 Web 面板绑定二次验证后再登录"
                        )
                    }

                    result.success -> {
                        _state.update { it.copy(loginBusy = false, loggedIn = true, mfaToken = null) }
                        refreshAll()
                    }

                    else -> _state.update {
                        it.copy(loginBusy = false, loginError = result.error ?: "登录失败")
                    }
                }
            } catch (e: ApiException) {
                _state.update { it.copy(loginBusy = false, loginError = e.message) }
            } catch (e: Exception) {
                _state.update { it.copy(loginBusy = false, loginError = e.message ?: "登录失败") }
            }
        }
    }

    fun verifyTotp(code: String, remember: Boolean) {
        val token = _state.value.mfaToken ?: return
        viewModelScope.launch {
            _state.update { it.copy(loginBusy = true, loginError = null) }
            try {
                val result = repo.verifyTotp(token, code, remember)
                if (result.success) {
                    _state.update { it.copy(loginBusy = false, loggedIn = true, mfaToken = null) }
                    refreshAll()
                } else {
                    _state.update { it.copy(loginBusy = false, loginError = result.error ?: "验证码错误") }
                }
            } catch (e: ApiException) {
                _state.update { it.copy(loginBusy = false, loginError = e.message) }
            } catch (e: Exception) {
                _state.update { it.copy(loginBusy = false, loginError = e.message ?: "验证失败") }
            }
        }
    }

    fun refreshAll(silent: Boolean = false) {
        viewModelScope.launch {
            if (!silent) _state.update { it.copy(refreshing = true) }
            try {
                val metrics = repo.monitor()
                val statuses = repo.status()
                val services = repo.runtime()
                val rdp = runCatching { repo.rdpInfo() }.getOrNull()
                _state.update {
                    it.copy(
                        refreshing = false,
                        metrics = metrics,
                        statuses = statuses,
                        services = services,
                        rdp = rdp
                    )
                }
            } catch (e: ApiException) {
                if (e.code == "need_login") {
                    _state.update {
                        it.copy(
                            refreshing = false,
                            loggedIn = false,
                            loginError = "登录状态已过期，请重新登录"
                        )
                    }
                } else {
                    _state.update { it.copy(refreshing = false, message = e.message) }
                }
            } catch (e: Exception) {
                _state.update { it.copy(refreshing = false, message = e.message ?: "刷新失败") }
            }
        }
    }

    fun serviceAction(service: RuntimeService, action: String, label: String) {
        viewModelScope.launch {
            _state.update { it.copy(busyService = service.id) }
            try {
                val result = repo.runtimeAction(service.id, action)
                val text = if (result.success) "$label：${service.name} 成功"
                else "$label 失败：${result.error ?: result.msg ?: "未知原因"}"
                _state.update { it.copy(busyService = null, message = text) }
                delay(900)
                val services = repo.runtime()
                _state.update { it.copy(services = services) }
            } catch (e: ApiException) {
                _state.update { it.copy(busyService = null, message = e.message) }
                if (e.code == "need_login") _state.update { it.copy(loggedIn = false) }
            } catch (e: Exception) {
                _state.update { it.copy(busyService = null, message = e.message ?: "操作失败") }
            }
        }
    }

    fun logout() {
        viewModelScope.launch {
            repo.logout()
            _state.update {
                UiState(booting = false, hasServer = true, serverUrl = it.serverUrl)
            }
        }
    }

    /** 改用另一台服务器：清空会话回到配置页（保留已填地址方便修改） */
    fun changeServer() {
        viewModelScope.launch {
            store.clearSession()
            api.clearSession()
            _state.update {
                it.copy(
                    loggedIn = false,
                    hasServer = false,
                    mfaToken = null,
                    setupError = null,
                    setupInfo = null,
                    loginError = null
                )
            }
        }
    }

    fun consumeMessage() {
        _state.update { it.copy(message = null) }
    }

    fun consumeSetupInfo() {
        _state.update { it.copy(setupInfo = null) }
    }
}
