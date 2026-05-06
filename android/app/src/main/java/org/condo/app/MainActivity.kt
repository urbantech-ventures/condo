package org.condo.app

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.*
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.navigation.NavGraph.Companion.findStartDestination
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.currentBackStackEntryAsState
import androidx.navigation.compose.rememberNavController
import org.condo.app.data.repository.AppViewModel
import org.condo.app.ui.screens.*
import org.condo.app.ui.theme.CondoTheme

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            CondoTheme {
                CondoApp()
            }
        }
    }
}

private data class BottomNavItem(
    val route: String,
    val label: String,
    val selectedIcon: ImageVector,
    val unselectedIcon: ImageVector,
    val badge: Int = 0,
    val adminOnly: Boolean = false
)

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun CondoApp(vm: AppViewModel = viewModel()) {
    val context = LocalContext.current
    val navController = rememberNavController()

    LaunchedEffect(Unit) {
        vm.init(context)
    }

    val instanceUrl by vm.instanceUrl
    @Suppress("UNUSED_VARIABLE")
    val isConnected by vm.isConnected
    val isLoggedIn by vm.isLoggedIn

    val startDestination = remember(instanceUrl, isConnected, isLoggedIn) {
        when {
            instanceUrl.isEmpty() -> "setup"
            !isLoggedIn -> "login"
            else -> "main"
        }
    }

    // React to logout
    LaunchedEffect(isLoggedIn) {
        if (!isLoggedIn && instanceUrl.isNotEmpty()) {
            navController.navigate("login") {
                popUpTo(0) { inclusive = true }
            }
        }
    }

    NavHost(
        navController = navController,
        startDestination = startDestination
    ) {
        composable("setup") {
            SetupScreen(
                vm = vm,
                onConnected = {
                    navController.navigate("login") {
                        popUpTo("setup") { inclusive = true }
                    }
                }
            )
        }

        composable("login") {
            LoginScreen(
                vm = vm,
                onLoginSuccess = {
                    navController.navigate("main") {
                        popUpTo("login") { inclusive = true }
                    }
                },
                onNavigateToRegister = {
                    navController.navigate("register")
                }
            )
        }

        composable("register") {
            RegisterScreen(
                vm = vm,
                onRegisterSuccess = {
                    navController.navigate("main") {
                        popUpTo("register") { inclusive = true }
                    }
                },
                onNavigateToLogin = {
                    navController.popBackStack()
                }
            )
        }

        composable("main") {
            MainScreen(vm = vm)
        }
    }
}

@Composable
fun MainScreen(vm: AppViewModel) {
    val isAdmin = vm.isAdmin
    val unreadCount by vm.unreadCount
    val mainNavController = rememberNavController()

    LaunchedEffect(Unit) {
        vm.refreshUnreadCount()
    }

    val navItems = buildList {
        add(
            BottomNavItem(
                route = "directory",
                label = "Directory",
                selectedIcon = Icons.Filled.List,
                unselectedIcon = Icons.Outlined.List
            )
        )
        add(
            BottomNavItem(
                route = "search",
                label = "Search",
                selectedIcon = Icons.Filled.Search,
                unselectedIcon = Icons.Outlined.Search
            )
        )
        add(
            BottomNavItem(
                route = "saved",
                label = "Saved",
                selectedIcon = Icons.Filled.Bookmark,
                unselectedIcon = Icons.Outlined.BookmarkBorder
            )
        )
        add(
            BottomNavItem(
                route = "terminal",
                label = "Terminal",
                selectedIcon = Icons.Filled.BarChart,
                unselectedIcon = Icons.Outlined.BarChart
            )
        )
        add(
            BottomNavItem(
                route = "notifications",
                label = "Alerts",
                selectedIcon = Icons.Filled.Notifications,
                unselectedIcon = Icons.Outlined.Notifications,
                badge = unreadCount
            )
        )
        add(
            BottomNavItem(
                route = "profile",
                label = "Profile",
                selectedIcon = Icons.Filled.Person,
                unselectedIcon = Icons.Outlined.Person
            )
        )
        if (isAdmin) {
            add(
                BottomNavItem(
                    route = "admin",
                    label = "Admin",
                    selectedIcon = Icons.Filled.AdminPanelSettings,
                    unselectedIcon = Icons.Outlined.AdminPanelSettings,
                    adminOnly = true
                )
            )
        }
    }

    val navBackStackEntry by mainNavController.currentBackStackEntryAsState()
    val currentRoute = navBackStackEntry?.destination?.route

    Scaffold(
        bottomBar = {
            NavigationBar {
                navItems.forEach { item ->
                    NavigationBarItem(
                        selected = currentRoute == item.route,
                        onClick = {
                            mainNavController.navigate(item.route) {
                                popUpTo(mainNavController.graph.findStartDestination().id) {
                                    saveState = true
                                }
                                launchSingleTop = true
                                restoreState = true
                            }
                        },
                        icon = {
                            if (item.badge > 0) {
                                BadgedBox(
                                    badge = {
                                        Badge { Text("${item.badge}") }
                                    }
                                ) {
                                    Icon(
                                        imageVector = if (currentRoute == item.route) item.selectedIcon else item.unselectedIcon,
                                        contentDescription = item.label
                                    )
                                }
                            } else {
                                Icon(
                                    imageVector = if (currentRoute == item.route) item.selectedIcon else item.unselectedIcon,
                                    contentDescription = item.label
                                )
                            }
                        },
                        label = { Text(item.label) }
                    )
                }
            }
        }
    ) { innerPadding ->
        NavHost(
            navController = mainNavController,
            startDestination = "directory",
            modifier = Modifier.padding(innerPadding)
        ) {
            composable("directory") {
                DirectoryScreen(
                    vm = vm,
                    onCompare = {
                        vm.showSaveDialog.value = true
                        mainNavController.navigate("saved") {
                            popUpTo(mainNavController.graph.findStartDestination().id) {
                                saveState = true
                            }
                            launchSingleTop = true
                        }
                    }
                )
            }
            composable("search") {
                SearchScreen(vm = vm)
            }
            composable("saved") {
                val showDialog = vm.showSaveDialog.value
                SavedScreen(
                    vm = vm,
                    onShowSaveDialog = showDialog,
                    onDismissSaveDialog = { vm.showSaveDialog.value = false }
                )
            }
            composable("terminal") {
                TerminalScreen(vm = vm)
            }
            composable("notifications") {
                NotificationsScreen(vm = vm)
            }
            composable("profile") {
                ProfileScreen(vm = vm)
            }
            if (isAdmin) {
                composable("admin") {
                    AdminScreen(vm = vm)
                }
            }
        }
    }
}

