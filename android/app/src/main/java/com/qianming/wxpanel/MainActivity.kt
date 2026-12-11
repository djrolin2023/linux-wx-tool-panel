package com.qianming.wxpanel

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.viewModels
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Build
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.runtime.collectAsState
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import com.qianming.wxpanel.ui.BootScreen
import com.qianming.wxpanel.ui.DashboardScreen
import com.qianming.wxpanel.ui.LoginScreen
import com.qianming.wxpanel.ui.ServicesScreen
import com.qianming.wxpanel.ui.SettingsScreen
import com.qianming.wxpanel.ui.SetupScreen
import com.qianming.wxpanel.ui.WxPanelTheme

class MainActivity : ComponentActivity() {

    private val viewModel: PanelViewModel by viewModels()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            WxPanelTheme {
                val state by viewModel.state.collectAsState()
                Surface(
                    modifier = Modifier.fillMaxSize(),
                    color = MaterialTheme.colorScheme.background
                ) {
                    when {
                        state.booting -> BootScreen()
                        !state.hasServer -> SetupScreen(state, viewModel::saveServer)
                        !state.loggedIn -> LoginScreen(
                            state = state,
                            onLogin = viewModel::login,
                            onTotp = viewModel::verifyTotp,
                            onChangeServer = viewModel::changeServer
                        )

                        else -> HomeScaffold(state, viewModel)
                    }
                }
            }
        }
    }
}

private data class NavItem(val label: String, val icon: ImageVector)

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun HomeScaffold(state: UiState, viewModel: PanelViewModel) {
    val navItems = listOf(
        NavItem("仪表盘", Icons.Filled.Home),
        NavItem("服务", Icons.Filled.Build),
        NavItem("设置", Icons.Filled.Settings)
    )
    var tab by rememberSaveable { mutableIntStateOf(0) }
    val snackbar = remember { SnackbarHostState() }

    LaunchedEffect(state.message) {
        val message = state.message ?: return@LaunchedEffect
        snackbar.showSnackbar(message)
        viewModel.consumeMessage()
    }

    Scaffold(
        containerColor = MaterialTheme.colorScheme.background,
        topBar = {
            TopAppBar(
                title = { Text(navItems[tab.coerceIn(0, navItems.lastIndex)].label) },
                actions = {
                    IconButton(onClick = { viewModel.refreshAll() }) {
                        Icon(Icons.Filled.Refresh, contentDescription = "刷新")
                    }
                }
            )
        },
        bottomBar = {
            NavigationBar {
                navItems.forEachIndexed { index, item ->
                    NavigationBarItem(
                        selected = tab == index,
                        onClick = { tab = index },
                        icon = { Icon(item.icon, contentDescription = item.label) },
                        label = { Text(item.label) }
                    )
                }
            }
        },
        snackbarHost = { SnackbarHost(snackbar) }
    ) { padding ->
        Box(Modifier.padding(padding)) {
            if (state.refreshing) {
                LinearProgressIndicator(Modifier.fillMaxWidth())
            }
            when (tab) {
                0 -> DashboardScreen(state)
                1 -> ServicesScreen(state, viewModel::serviceAction)
                else -> SettingsScreen(
                    state = state,
                    onChangeServer = viewModel::changeServer,
                    onLogout = viewModel::logout
                )
            }
        }
    }
}
