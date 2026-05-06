package org.condo.app.ui.screens

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.*
import androidx.compose.animation.fadeIn
import androidx.compose.animation.scaleIn
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.rotate
import androidx.compose.ui.draw.scale
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.condo.app.data.model.DiscoveryStatus
import org.condo.app.data.repository.AppViewModel
import org.condo.app.ui.theme.*

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun AdminScreen(vm: AppViewModel) {
    var selectedTab by remember { mutableIntStateOf(0) }
    val tabs = listOf("Discovery", "Sites", "Users", "Settings")

    Column(modifier = Modifier.fillMaxSize()) {
        TabRow(
            selectedTabIndex = selectedTab,
            containerColor = Surface,
            contentColor = Purple700
        ) {
            tabs.forEachIndexed { index, title ->
                Tab(
                    selected = selectedTab == index,
                    onClick = { selectedTab = index },
                    text = {
                        Text(
                            text = title,
                            fontWeight = if (selectedTab == index) FontWeight.Bold else FontWeight.Normal,
                            fontSize = 13.sp
                        )
                    }
                )
            }
        }

        when (selectedTab) {
            0 -> DiscoveryTab(vm)
            1 -> SitesTab(vm)
            2 -> UsersTab(vm)
            3 -> SettingsTab(vm)
        }
    }
}

// ── Discovery Tab ────────────────────────────────────────────

@Composable
private fun DiscoveryTab(vm: AppViewModel) {
    val status by vm.discoveryStatus
    var seedUrl by remember { mutableStateOf("") }
    var seedDepth by remember { mutableStateOf("2") }
    var seedError by remember { mutableStateOf<String?>(null) }
    var statusMessage by remember { mutableStateOf<String?>(null) }
    var isRunning by remember { mutableStateOf(false) }

    LaunchedEffect(Unit) {
        vm.loadDiscoveryStatus()
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp)
    ) {
        // Status card
        status?.let { s ->
            DiscoveryStatusCard(s)
        } ?: run {
            Card(
                modifier = Modifier.fillMaxWidth(),
                colors = CardDefaults.cardColors(containerColor = Surface)
            ) {
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(24.dp),
                    contentAlignment = Alignment.Center
                ) {
                    CircularProgressIndicator(color = Purple700, modifier = Modifier.size(24.dp))
                }
            }
        }

        // Submit Seed form
        Card(
            modifier = Modifier.fillMaxWidth(),
            colors = CardDefaults.cardColors(containerColor = Surface),
            elevation = CardDefaults.cardElevation(defaultElevation = 1.dp)
        ) {
            Column(modifier = Modifier.padding(16.dp)) {
                Text(
                    text = "Submit Seed URL",
                    fontWeight = FontWeight.Bold,
                    fontSize = 16.sp,
                    color = OnSurface
                )
                Spacer(modifier = Modifier.height(12.dp))

                OutlinedTextField(
                    value = seedUrl,
                    onValueChange = { seedUrl = it; seedError = null },
                    label = { Text("URL") },
                    placeholder = { Text("https://example.com") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                    colors = adminFieldColors()
                )

                Spacer(modifier = Modifier.height(8.dp))

                OutlinedTextField(
                    value = seedDepth,
                    onValueChange = { seedDepth = it.filter { c -> c.isDigit() } },
                    label = { Text("Crawl depth") },
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                    modifier = Modifier.fillMaxWidth(),
                    colors = adminFieldColors()
                )

                seedError?.let {
                    Spacer(modifier = Modifier.height(4.dp))
                    Text(text = it, color = ErrorRed, fontSize = 13.sp)
                }

                Spacer(modifier = Modifier.height(12.dp))

                Button(
                    onClick = {
                        if (seedUrl.isNotBlank()) {
                            vm.submitSeed(seedUrl, seedDepth.toIntOrNull() ?: 2) { err ->
                                if (err != null) seedError = err
                                else {
                                    seedUrl = ""
                                    seedDepth = "2"
                                    statusMessage = "Seed submitted"
                                }
                            }
                        }
                    },
                    enabled = seedUrl.isNotBlank(),
                    modifier = Modifier.fillMaxWidth(),
                    colors = ButtonDefaults.buttonColors(containerColor = Purple700)
                ) {
                    Text("Submit Seed")
                }
            }
        }

        // Action buttons
        Card(
            modifier = Modifier.fillMaxWidth(),
            colors = CardDefaults.cardColors(containerColor = Surface),
            elevation = CardDefaults.cardElevation(defaultElevation = 1.dp)
        ) {
            Column(modifier = Modifier.padding(16.dp)) {
                Text(
                    text = "Actions",
                    fontWeight = FontWeight.Bold,
                    fontSize = 16.sp,
                    color = OnSurface
                )
                Spacer(modifier = Modifier.height(12.dp))

                Button(
                    onClick = {
                        isRunning = true
                        vm.triggerDiscovery { msg ->
                            statusMessage = msg
                            isRunning = false
                        }
                    },
                    enabled = !isRunning,
                    modifier = Modifier.fillMaxWidth(),
                    colors = ButtonDefaults.buttonColors(containerColor = Purple600)
                ) {
                    Icon(Icons.Default.Explore, contentDescription = null, modifier = Modifier.size(18.dp))
                    Spacer(modifier = Modifier.width(8.dp))
                    Text("Run Discovery")
                }

                Spacer(modifier = Modifier.height(8.dp))

                Button(
                    onClick = {
                        isRunning = true
                        vm.triggerBatch { msg ->
                            statusMessage = msg
                            isRunning = false
                        }
                    },
                    enabled = !isRunning,
                    modifier = Modifier.fillMaxWidth(),
                    colors = ButtonDefaults.buttonColors(containerColor = Purple500)
                ) {
                    Icon(Icons.Default.Category, contentDescription = null, modifier = Modifier.size(18.dp))
                    Spacer(modifier = Modifier.width(8.dp))
                    Text("Run Batch Categorization")
                }

                if (isRunning) {
                    Spacer(modifier = Modifier.height(8.dp))
                    LinearProgressIndicator(
                        modifier = Modifier.fillMaxWidth(),
                        color = Purple700
                    )
                }

                statusMessage?.let {
                    Spacer(modifier = Modifier.height(8.dp))
                    Text(text = it, fontSize = 13.sp, color = Purple600)
                }
            }
        }
    }
}

@Composable
private fun DiscoveryStatusCard(status: DiscoveryStatus) {
    Card(
        modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(containerColor = Purple50),
        elevation = CardDefaults.cardElevation(defaultElevation = 0.dp)
    ) {
        Column(modifier = Modifier.padding(16.dp)) {
            Text(
                text = "Discovery Status",
                fontWeight = FontWeight.Bold,
                fontSize = 16.sp,
                color = Purple700
            )
            Spacer(modifier = Modifier.height(12.dp))

            StatusRow("Solr hosts", status.solr_hosts.toString())
            StatusRow("Known sites", "${status.known_sites} / ${status.site_cap}")
            StatusRow("New in Solr", status.new_in_solr.toString())
            StatusRow("Queue pending", status.queue_pending.toString())
        }
    }
}

@Composable
private fun StatusRow(label: String, value: String) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(vertical = 4.dp),
        horizontalArrangement = Arrangement.SpaceBetween
    ) {
        Text(text = label, fontSize = 14.sp, color = OnSurfaceVariant)
        Text(text = value, fontSize = 14.sp, fontWeight = FontWeight.Medium, color = OnSurface)
    }
}

// ── Sites Tab ────────────────────────────────────────────────

@Composable
private fun SitesTab(vm: AppViewModel) {
    val directory by vm.directory
    var showAddForm by remember { mutableStateOf(false) }
    var addUrl by remember { mutableStateOf("") }
    var addTitle by remember { mutableStateOf("") }
    var addKeywords by remember { mutableStateOf(listOf<String>()) }
    var addCategories by remember { mutableStateOf(listOf<String>()) }
    var addPriority by remember { mutableStateOf("5") }
    var addError by remember { mutableStateOf<String?>(null) }
    var deleteTarget by remember { mutableStateOf<String?>(null) }

    LaunchedEffect(Unit) {
        vm.loadDirectory()
    }

    Column(modifier = Modifier.fillMaxSize()) {
        // Add site toggle
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 16.dp, vertical = 8.dp),
            horizontalArrangement = Arrangement.End
        ) {
            TextButton(
                onClick = { showAddForm = !showAddForm },
                colors = ButtonDefaults.textButtonColors(contentColor = Purple700)
            ) {
                Icon(
                    if (showAddForm) Icons.Default.Close else Icons.Default.Add,
                    contentDescription = null,
                    modifier = Modifier.size(18.dp)
                )
                Spacer(modifier = Modifier.width(4.dp))
                Text(if (showAddForm) "Cancel" else "Add Site")
            }
        }

        // Add site form
        if (showAddForm) {
            Card(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 16.dp),
                colors = CardDefaults.cardColors(containerColor = Surface),
                elevation = CardDefaults.cardElevation(defaultElevation = 1.dp)
            ) {
                Column(modifier = Modifier.padding(16.dp)) {
                    OutlinedTextField(
                        value = addUrl,
                        onValueChange = { addUrl = it; addError = null },
                        label = { Text("URL") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth(),
                        colors = adminFieldColors()
                    )
                    Spacer(modifier = Modifier.height(8.dp))
                    OutlinedTextField(
                        value = addTitle,
                        onValueChange = { addTitle = it },
                        label = { Text("Title") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth(),
                        colors = adminFieldColors()
                    )
                    Spacer(modifier = Modifier.height(8.dp))
                    BubbleTagInput(
                        tags = addKeywords,
                        onTagsChange = { addKeywords = it },
                        label = "Keywords",
                        placeholder = "type keyword, press enter...",
                        bubblePalette = keywordBubbleColors
                    )
                    Spacer(modifier = Modifier.height(8.dp))
                    BubbleTagInput(
                        tags = addCategories,
                        onTagsChange = { addCategories = it },
                        label = "Categories",
                        placeholder = "type category, press enter...",
                        bubblePalette = categoryBubbleColors
                    )
                    Spacer(modifier = Modifier.height(8.dp))
                    OutlinedTextField(
                        value = addPriority,
                        onValueChange = { addPriority = it.filter { c -> c.isDigit() } },
                        label = { Text("Priority (1-10)") },
                        singleLine = true,
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                        modifier = Modifier.fillMaxWidth(),
                        colors = adminFieldColors()
                    )

                    addError?.let {
                        Spacer(modifier = Modifier.height(4.dp))
                        Text(text = it, color = ErrorRed, fontSize = 13.sp)
                    }

                    Spacer(modifier = Modifier.height(12.dp))

                    Button(
                        onClick = {
                            vm.addSite(
                                url = addUrl,
                                title = addTitle,
                                keywords = addKeywords,
                                categories = addCategories,
                                priority = addPriority.toIntOrNull() ?: 5
                            ) { err ->
                                if (err != null) addError = err
                                else {
                                    addUrl = ""
                                    addTitle = ""
                                    addKeywords = emptyList()
                                    addCategories = emptyList()
                                    addPriority = "5"
                                    showAddForm = false
                                }
                            }
                        },
                        enabled = addUrl.isNotBlank(),
                        modifier = Modifier.fillMaxWidth(),
                        colors = ButtonDefaults.buttonColors(containerColor = Purple700)
                    ) {
                        Text("Add Site")
                    }
                }
            }
            Spacer(modifier = Modifier.height(8.dp))
        }

        // Site list
        LazyColumn(
            contentPadding = PaddingValues(horizontal = 16.dp, vertical = 8.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            items(directory, key = { it.url }) { entry ->
                Card(
                    modifier = Modifier.fillMaxWidth(),
                    colors = CardDefaults.cardColors(containerColor = Surface),
                    elevation = CardDefaults.cardElevation(defaultElevation = 1.dp)
                ) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(12.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text(
                                text = entry.hostname,
                                fontWeight = FontWeight.Medium,
                                fontSize = 14.sp,
                                color = OnSurface
                            )
                            if (entry.title.isNotBlank()) {
                                Text(
                                    text = entry.title,
                                    fontSize = 12.sp,
                                    color = OnSurfaceVariant
                                )
                            }
                        }
                        IconButton(onClick = { deleteTarget = entry.url }) {
                            Icon(
                                Icons.Default.Delete,
                                contentDescription = "Delete",
                                tint = ErrorRed
                            )
                        }
                    }
                }
            }
            item { Spacer(modifier = Modifier.height(16.dp)) }
        }
    }

    // Delete confirmation
    deleteTarget?.let { url ->
        AlertDialog(
            onDismissRequest = { deleteTarget = null },
            title = { Text("Delete site?") },
            text = { Text("Remove \"$url\" from the directory? This cannot be undone.") },
            confirmButton = {
                TextButton(
                    onClick = {
                        vm.deleteSite(url)
                        deleteTarget = null
                    },
                    colors = ButtonDefaults.textButtonColors(contentColor = ErrorRed)
                ) {
                    Text("Delete")
                }
            },
            dismissButton = {
                TextButton(onClick = { deleteTarget = null }) {
                    Text("Cancel")
                }
            }
        )
    }
}

// ── Users Tab ────────────────────────────────────────────────

@Composable
private fun UsersTab(vm: AppViewModel) {
    val users by vm.users
    var showAddForm by remember { mutableStateOf(false) }
    var newUsername by remember { mutableStateOf("") }
    var newPassword by remember { mutableStateOf("") }
    var newRole by remember { mutableStateOf("viewer") }
    var roleExpanded by remember { mutableStateOf(false) }
    var addError by remember { mutableStateOf<String?>(null) }
    var deleteTarget by remember { mutableStateOf<Int?>(null) }

    val roles = listOf("viewer", "editor", "admin")

    LaunchedEffect(Unit) {
        vm.loadUsers()
    }

    Column(modifier = Modifier.fillMaxSize()) {
        // Add user toggle
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 16.dp, vertical = 8.dp),
            horizontalArrangement = Arrangement.End
        ) {
            TextButton(
                onClick = { showAddForm = !showAddForm },
                colors = ButtonDefaults.textButtonColors(contentColor = Purple700)
            ) {
                Icon(
                    if (showAddForm) Icons.Default.Close else Icons.Default.PersonAdd,
                    contentDescription = null,
                    modifier = Modifier.size(18.dp)
                )
                Spacer(modifier = Modifier.width(4.dp))
                Text(if (showAddForm) "Cancel" else "Add User")
            }
        }

        // Add user form
        if (showAddForm) {
            Card(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 16.dp),
                colors = CardDefaults.cardColors(containerColor = Surface),
                elevation = CardDefaults.cardElevation(defaultElevation = 1.dp)
            ) {
                Column(modifier = Modifier.padding(16.dp)) {
                    OutlinedTextField(
                        value = newUsername,
                        onValueChange = { newUsername = it; addError = null },
                        label = { Text("Username") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth(),
                        colors = adminFieldColors()
                    )
                    Spacer(modifier = Modifier.height(8.dp))
                    OutlinedTextField(
                        value = newPassword,
                        onValueChange = { newPassword = it },
                        label = { Text("Password") },
                        singleLine = true,
                        visualTransformation = PasswordVisualTransformation(),
                        modifier = Modifier.fillMaxWidth(),
                        colors = adminFieldColors()
                    )
                    Spacer(modifier = Modifier.height(8.dp))

                    ExposedDropdownMenuBox(
                        expanded = roleExpanded,
                        onExpandedChange = { roleExpanded = it }
                    ) {
                        OutlinedTextField(
                            value = newRole.replaceFirstChar { it.uppercase() },
                            onValueChange = {},
                            readOnly = true,
                            label = { Text("Role") },
                            modifier = Modifier
                                .fillMaxWidth()
                                .menuAnchor(),
                            trailingIcon = {
                                ExposedDropdownMenuDefaults.TrailingIcon(expanded = roleExpanded)
                            },
                            colors = adminFieldColors()
                        )
                        ExposedDropdownMenu(
                            expanded = roleExpanded,
                            onDismissRequest = { roleExpanded = false }
                        ) {
                            roles.forEach { role ->
                                DropdownMenuItem(
                                    text = { Text(role.replaceFirstChar { it.uppercase() }) },
                                    onClick = {
                                        newRole = role
                                        roleExpanded = false
                                    }
                                )
                            }
                        }
                    }

                    addError?.let {
                        Spacer(modifier = Modifier.height(4.dp))
                        Text(text = it, color = ErrorRed, fontSize = 13.sp)
                    }

                    Spacer(modifier = Modifier.height(12.dp))

                    Button(
                        onClick = {
                            vm.addUser(newUsername, newPassword, newRole) { err ->
                                if (err != null) addError = err
                                else {
                                    newUsername = ""
                                    newPassword = ""
                                    newRole = "viewer"
                                    showAddForm = false
                                }
                            }
                        },
                        enabled = newUsername.isNotBlank() && newPassword.isNotBlank(),
                        modifier = Modifier.fillMaxWidth(),
                        colors = ButtonDefaults.buttonColors(containerColor = Purple700)
                    ) {
                        Text("Add User")
                    }
                }
            }
            Spacer(modifier = Modifier.height(8.dp))
        }

        // User list
        LazyColumn(
            contentPadding = PaddingValues(horizontal = 16.dp, vertical = 8.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            items(users, key = { it.id }) { user ->
                Card(
                    modifier = Modifier.fillMaxWidth(),
                    colors = CardDefaults.cardColors(containerColor = Surface),
                    elevation = CardDefaults.cardElevation(defaultElevation = 1.dp)
                ) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(12.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Icon(
                                imageVector = when (user.role) {
                                    "admin" -> Icons.Default.AdminPanelSettings
                                    "editor" -> Icons.Default.Edit
                                    else -> Icons.Default.Person
                                },
                                contentDescription = null,
                                tint = when (user.role) {
                                    "admin" -> Purple700
                                    "editor" -> Purple500
                                    else -> OnSurfaceVariant
                                },
                                modifier = Modifier.size(24.dp)
                            )
                            Spacer(modifier = Modifier.width(12.dp))
                            Column {
                                Text(
                                    text = user.username,
                                    fontWeight = FontWeight.Medium,
                                    fontSize = 14.sp,
                                    color = OnSurface
                                )
                                Text(
                                    text = user.role,
                                    fontSize = 12.sp,
                                    color = OnSurfaceVariant
                                )
                            }
                        }
                        IconButton(onClick = { deleteTarget = user.id }) {
                            Icon(
                                Icons.Default.Delete,
                                contentDescription = "Delete user",
                                tint = ErrorRed
                            )
                        }
                    }
                }
            }
            item { Spacer(modifier = Modifier.height(16.dp)) }
        }
    }

    // Delete confirmation
    deleteTarget?.let { id ->
        val user = users.find { it.id == id }
        AlertDialog(
            onDismissRequest = { deleteTarget = null },
            title = { Text("Delete user?") },
            text = { Text("Remove user \"${user?.username}\"? This cannot be undone.") },
            confirmButton = {
                TextButton(
                    onClick = {
                        vm.deleteUser(id)
                        deleteTarget = null
                    },
                    colors = ButtonDefaults.textButtonColors(contentColor = ErrorRed)
                ) {
                    Text("Delete")
                }
            },
            dismissButton = {
                TextButton(onClick = { deleteTarget = null }) {
                    Text("Cancel")
                }
            }
        )
    }
}

// ── Settings Tab ─────────────────────────────────────────────

@Composable
private fun SettingsTab(vm: AppViewModel) {
    val instanceUrl by vm.instanceUrl
    val currentUser by vm.currentUser

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp)
    ) {
        // Current user info
        Card(
            modifier = Modifier.fillMaxWidth(),
            colors = CardDefaults.cardColors(containerColor = Surface),
            elevation = CardDefaults.cardElevation(defaultElevation = 1.dp)
        ) {
            Column(modifier = Modifier.padding(16.dp)) {
                Text(
                    text = "Current User",
                    fontWeight = FontWeight.Bold,
                    fontSize = 16.sp,
                    color = OnSurface
                )
                Spacer(modifier = Modifier.height(12.dp))

                currentUser?.let { user ->
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(
                            Icons.Default.AccountCircle,
                            contentDescription = null,
                            modifier = Modifier.size(40.dp),
                            tint = Purple700
                        )
                        Spacer(modifier = Modifier.width(12.dp))
                        Column {
                            Text(
                                text = user.username,
                                fontWeight = FontWeight.Medium,
                                fontSize = 16.sp,
                                color = OnSurface
                            )
                            Text(
                                text = user.role.replaceFirstChar { it.uppercase() },
                                fontSize = 14.sp,
                                color = OnSurfaceVariant
                            )
                        }
                    }
                } ?: Text(
                    text = "Not logged in",
                    color = OnSurfaceVariant,
                    fontSize = 14.sp
                )
            }
        }

        // Instance info
        Card(
            modifier = Modifier.fillMaxWidth(),
            colors = CardDefaults.cardColors(containerColor = Surface),
            elevation = CardDefaults.cardElevation(defaultElevation = 1.dp)
        ) {
            Column(modifier = Modifier.padding(16.dp)) {
                Text(
                    text = "Instance",
                    fontWeight = FontWeight.Bold,
                    fontSize = 16.sp,
                    color = OnSurface
                )
                Spacer(modifier = Modifier.height(8.dp))
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Icon(
                        Icons.Default.Cloud,
                        contentDescription = null,
                        tint = Purple600,
                        modifier = Modifier.size(20.dp)
                    )
                    Spacer(modifier = Modifier.width(8.dp))
                    Text(
                        text = instanceUrl.ifBlank { "Not configured" },
                        fontSize = 14.sp,
                        color = if (instanceUrl.isNotBlank()) OnSurface else OnSurfaceVariant
                    )
                }
            }
        }

        // Logout button
        Button(
            onClick = { vm.logout() },
            modifier = Modifier.fillMaxWidth(),
            colors = ButtonDefaults.buttonColors(
                containerColor = ErrorRed
            )
        ) {
            Icon(Icons.Default.Logout, contentDescription = null, modifier = Modifier.size(18.dp))
            Spacer(modifier = Modifier.width(8.dp))
            Text("Log Out")
        }

        Spacer(modifier = Modifier.height(32.dp))
    }
}

// ── Bubble Tag Input ─────────────────────────────────────────

// Playful colors matching the landing page animated bg-shapes
private val keywordBubbleColors = listOf(
    Color(0xFFFFE0E0) to Color(0xFFEF4444),  // red
    Color(0xFFDBEAFE) to Color(0xFF3B82F6),  // blue
    Color(0xFFDCFCE7) to Color(0xFF22C55E),  // green
    Color(0xFFFEF3C7) to Color(0xFFF59E0B),  // amber
    Color(0xFFEDE9FE) to Color(0xFF8B5CF6),  // purple
    Color(0xFFFCE7F3) to Color(0xFFEC4899),  // pink
    Color(0xFFCCFBF1) to Color(0xFF14B8A6),  // teal
    Color(0xFFFFF7ED) to Color(0xFFF97316),  // orange
)

private val categoryBubbleColors = listOf(
    Color(0xFFEDE9FE) to Color(0xFF7C3AED),  // violet
    Color(0xFFDCFCE7) to Color(0xFF059669),  // emerald
    Color(0xFFFEF3C7) to Color(0xFFD97706),  // amber dark
    Color(0xFFDBEAFE) to Color(0xFF2563EB),  // blue dark
    Color(0xFFFCE7F3) to Color(0xFFDB2777),  // pink dark
)

@Composable
fun BubbleTagInput(
    tags: List<String>,
    onTagsChange: (List<String>) -> Unit,
    label: String,
    placeholder: String,
    bubblePalette: List<Pair<Color, Color>>
) {
    var inputText by remember { mutableStateOf("") }
    val infiniteTransition = rememberInfiniteTransition(label = "bubbleBreath")

    Column {
        Text(
            text = label,
            fontSize = 13.sp,
            fontWeight = FontWeight.Medium,
            color = Purple700,
            modifier = Modifier.padding(bottom = 6.dp)
        )

        // Bubble field container
        Surface(
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(16.dp),
            color = Color(0xFFFAFAFA),
            border = ButtonDefaults.outlinedButtonBorder,
            tonalElevation = 0.dp
        ) {
            Column(modifier = Modifier.padding(12.dp)) {
                // Tags as bubbles
                if (tags.isNotEmpty()) {
                    BubbleFlowLayout(modifier = Modifier.fillMaxWidth()) {
                        tags.forEachIndexed { index, tag ->
                            val colorPair = bubblePalette[index % bubblePalette.size]
                            val breathScale by infiniteTransition.animateFloat(
                                initialValue = 1f,
                                targetValue = 1.03f,
                                animationSpec = infiniteRepeatable(
                                    animation = tween(
                                        durationMillis = 2000 + (index * 300) % 1500,
                                        easing = FastOutSlowInEasing
                                    ),
                                    repeatMode = RepeatMode.Reverse
                                ),
                                label = "breath_$index"
                            )

                            key(tag) {
                                Box(
                                    modifier = Modifier
                                        .padding(3.dp)
                                        .scale(breathScale)
                                ) {
                                    Surface(
                                        shape = RoundedCornerShape(20.dp),
                                        color = colorPair.first,
                                        modifier = Modifier.clickable {
                                            onTagsChange(tags.toMutableList().also { it.removeAt(index) })
                                        }
                                    ) {
                                        Row(
                                            verticalAlignment = Alignment.CenterVertically,
                                            modifier = Modifier.padding(
                                                start = 14.dp, end = 8.dp,
                                                top = 7.dp, bottom = 7.dp
                                            )
                                        ) {
                                            Text(
                                                text = tag,
                                                color = colorPair.second,
                                                fontSize = 13.sp,
                                                fontWeight = FontWeight.SemiBold
                                            )
                                            Spacer(modifier = Modifier.width(6.dp))
                                            Surface(
                                                shape = CircleShape,
                                                color = colorPair.second.copy(alpha = 0.15f),
                                                modifier = Modifier.size(18.dp)
                                            ) {
                                                Icon(
                                                    Icons.Default.Close,
                                                    contentDescription = "Remove",
                                                    tint = colorPair.second,
                                                    modifier = Modifier
                                                        .padding(3.dp)
                                                        .size(12.dp)
                                                )
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                    Spacer(modifier = Modifier.height(8.dp))
                }

                // Input field
                OutlinedTextField(
                    value = inputText,
                    onValueChange = { text ->
                        // If user types comma or semicolon, commit the tag
                        if (text.endsWith(",") || text.endsWith(";")) {
                            val newTag = text.dropLast(1).trim()
                            if (newTag.isNotBlank() && newTag !in tags) {
                                onTagsChange(tags + newTag)
                            }
                            inputText = ""
                        } else {
                            inputText = text
                        }
                    },
                    placeholder = {
                        Text(
                            text = if (tags.isEmpty()) placeholder else "add more...",
                            color = Color(0xFFAAAAAA),
                            fontSize = 13.sp
                        )
                    },
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Done),
                    keyboardActions = KeyboardActions(
                        onDone = {
                            val newTag = inputText.trim()
                            if (newTag.isNotBlank() && newTag !in tags) {
                                onTagsChange(tags + newTag)
                            }
                            inputText = ""
                        }
                    ),
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(12.dp),
                    colors = OutlinedTextFieldDefaults.colors(
                        focusedBorderColor = Purple500,
                        unfocusedBorderColor = Color(0xFFE0E0E0),
                        focusedLabelColor = Purple700,
                        cursorColor = Purple700,
                        focusedContainerColor = Color.White,
                        unfocusedContainerColor = Color.White
                    ),
                    textStyle = LocalTextStyle.current.copy(fontSize = 13.sp)
                )
            }
        }
    }
}

/**
 * Simple flow layout that wraps children. Uses SubcomposeLayout-free approach
 * with Layout composable for wrapping behavior.
 */
@Composable
fun BubbleFlowLayout(
    modifier: Modifier = Modifier,
    horizontalSpacing: Int = 0,
    verticalSpacing: Int = 4,
    content: @Composable () -> Unit
) {
    androidx.compose.ui.layout.Layout(
        content = content,
        modifier = modifier
    ) { measurables, constraints ->
        val placeables = measurables.map { it.measure(constraints.copy(minWidth = 0)) }
        var x = 0
        var y = 0
        var rowHeight = 0

        // Measure rows
        val positions = placeables.map { placeable ->
            if (x + placeable.width > constraints.maxWidth && x > 0) {
                x = 0
                y += rowHeight + verticalSpacing
                rowHeight = 0
            }
            val pos = Pair(x, y)
            x += placeable.width + horizontalSpacing
            rowHeight = maxOf(rowHeight, placeable.height)
            pos
        }

        val totalHeight = if (placeables.isNotEmpty()) y + rowHeight else 0

        layout(constraints.maxWidth, totalHeight) {
            placeables.forEachIndexed { i, placeable ->
                placeable.place(positions[i].first, positions[i].second)
            }
        }
    }
}

// ── Shared helpers ───────────────────────────────────────────

@Composable
private fun adminFieldColors() = OutlinedTextFieldDefaults.colors(
    focusedBorderColor = Purple700,
    focusedLabelColor = Purple700,
    cursorColor = Purple700
)
