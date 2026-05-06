package org.condo.app.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material.icons.outlined.Logout
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.condo.app.data.model.DirectoryEntry
import org.condo.app.data.repository.AppViewModel
import org.condo.app.ui.theme.*

private val profilePillColors = listOf(
    Color(0xFF7C3AED), Color(0xFF2563EB), Color(0xFF059669),
    Color(0xFFD97706), Color(0xFFDC2626), Color(0xFF7C3AED),
    Color(0xFF0891B2), Color(0xFFE11D48), Color(0xFF4F46E5),
    Color(0xFF15803D), Color(0xFFB45309), Color(0xFF9333EA)
)

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ProfileScreen(vm: AppViewModel, onLogout: () -> Unit = {}) {
    val profile by vm.userProfile
    val categories by vm.categoryList
    val currentUser by vm.currentUser
    val focusManager = LocalFocusManager.current

    var categorySearchQuery by remember { mutableStateOf("") }
    var showCategoryDropdown by remember { mutableStateOf(false) }
    var selectedInterests by remember { mutableStateOf<Set<String>>(emptySet()) }
    var emailFreq by remember { mutableStateOf("weekly") }
    var isSaving by remember { mutableStateOf(false) }
    var saveMessage by remember { mutableStateOf<String?>(null) }
    val freqOptions = listOf("daily", "weekly", "monthly")

    // Load profile and categories on mount
    LaunchedEffect(Unit) {
        vm.loadProfile()
        vm.loadCategories()
    }

    // Sync from loaded profile
    LaunchedEffect(profile) {
        profile?.let {
            selectedInterests = it.interests.toSet()
            emailFreq = it.email_freq
        }
    }

    val allCategorySlugs = categories.keys.toList()
    val filteredCategories = if (categorySearchQuery.isBlank()) {
        allCategorySlugs.filter { it !in selectedInterests }
    } else {
        allCategorySlugs.filter {
            it.contains(categorySearchQuery, ignoreCase = true) && it !in selectedInterests
        }
    }

    LazyColumn(
        modifier = Modifier
            .fillMaxSize()
            .padding(horizontal = 16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
        contentPadding = PaddingValues(vertical = 16.dp)
    ) {
        // ── User header ─────────────────────────────────────
        item {
            Card(
                modifier = Modifier.fillMaxWidth(),
                colors = CardDefaults.cardColors(
                    containerColor = MaterialTheme.colorScheme.surface
                ),
                elevation = CardDefaults.cardElevation(defaultElevation = 2.dp)
            ) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(20.dp),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    // Avatar circle
                    Box(
                        modifier = Modifier
                            .size(56.dp)
                            .clip(CircleShape)
                            .background(Purple700),
                        contentAlignment = Alignment.Center
                    ) {
                        Text(
                            text = (profile?.username ?: currentUser?.username ?: "?")
                                .take(1).uppercase(),
                            fontSize = 24.sp,
                            fontWeight = FontWeight.Bold,
                            color = Color.White
                        )
                    }

                    Spacer(modifier = Modifier.width(16.dp))

                    Column(modifier = Modifier.weight(1f)) {
                        Text(
                            text = profile?.username ?: currentUser?.username ?: "User",
                            style = MaterialTheme.typography.titleLarge,
                            fontWeight = FontWeight.Bold,
                            color = MaterialTheme.colorScheme.onSurface
                        )
                        Text(
                            text = profile?.role ?: currentUser?.role ?: "",
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                        if (profile?.email?.isNotEmpty() == true) {
                            Text(
                                text = profile!!.email,
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant
                            )
                        }
                    }

                    IconButton(onClick = {
                        vm.logout()
                        onLogout()
                    }) {
                        Icon(
                            Icons.Outlined.Logout,
                            contentDescription = "Logout",
                            tint = MaterialTheme.colorScheme.error
                        )
                    }
                }
            }
        }

        // ── Interests section ───────────────────────────────
        item {
            Card(
                modifier = Modifier.fillMaxWidth(),
                colors = CardDefaults.cardColors(
                    containerColor = MaterialTheme.colorScheme.surface
                ),
                elevation = CardDefaults.cardElevation(defaultElevation = 1.dp)
            ) {
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(20.dp)
                ) {
                    Text(
                        text = "Your Interests",
                        style = MaterialTheme.typography.titleMedium,
                        fontWeight = FontWeight.SemiBold,
                        color = MaterialTheme.colorScheme.onSurface
                    )

                    Spacer(modifier = Modifier.height(12.dp))

                    // Selected interests as colored pills
                    if (selectedInterests.isNotEmpty()) {
                        LazyRow(
                            horizontalArrangement = Arrangement.spacedBy(8.dp)
                        ) {
                            items(selectedInterests.toList()) { slug ->
                                val colorIdx = allCategorySlugs.indexOf(slug)
                                    .coerceAtLeast(0) % profilePillColors.size
                                val pillColor = profilePillColors[colorIdx]

                                Box(
                                    modifier = Modifier
                                        .clip(RoundedCornerShape(16.dp))
                                        .background(pillColor)
                                        .clickable {
                                            selectedInterests = selectedInterests - slug
                                            autoSave(vm, profile?.email ?: "", selectedInterests.toList() - slug, emailFreq) {
                                                saveMessage = it
                                            }
                                        }
                                        .padding(horizontal = 14.dp, vertical = 6.dp)
                                ) {
                                    Row(verticalAlignment = Alignment.CenterVertically) {
                                        Text(
                                            text = slug.replace("-", " ")
                                                .replaceFirstChar { it.uppercase() },
                                            fontSize = 13.sp,
                                            fontWeight = FontWeight.Medium,
                                            color = Color.White
                                        )
                                        Spacer(modifier = Modifier.width(6.dp))
                                        Icon(
                                            Icons.Filled.Close,
                                            contentDescription = "Remove",
                                            tint = Color.White.copy(alpha = 0.7f),
                                            modifier = Modifier.size(14.dp)
                                        )
                                    }
                                }
                            }
                        }
                    } else {
                        Text(
                            text = "No interests selected yet",
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    }

                    Spacer(modifier = Modifier.height(16.dp))

                    // Category search/autocomplete
                    Box(modifier = Modifier.fillMaxWidth()) {
                        OutlinedTextField(
                            value = categorySearchQuery,
                            onValueChange = {
                                categorySearchQuery = it
                                showCategoryDropdown = it.isNotBlank()
                            },
                            placeholder = { Text("Add interest...") },
                            singleLine = true,
                            modifier = Modifier.fillMaxWidth(),
                            leadingIcon = {
                                Icon(
                                    Icons.Filled.Add,
                                    contentDescription = "Add",
                                    tint = Purple700
                                )
                            },
                            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Done),
                            keyboardActions = KeyboardActions(
                                onDone = {
                                    focusManager.clearFocus()
                                    showCategoryDropdown = false
                                }
                            ),
                            colors = OutlinedTextFieldDefaults.colors(
                                focusedBorderColor = Purple700,
                                focusedLabelColor = Purple700,
                                cursorColor = Purple700
                            )
                        )
                    }

                    // Autocomplete dropdown
                    if (showCategoryDropdown && filteredCategories.isNotEmpty()) {
                        Card(
                            modifier = Modifier
                                .fillMaxWidth()
                                .heightIn(max = 160.dp),
                            colors = CardDefaults.cardColors(
                                containerColor = MaterialTheme.colorScheme.surfaceVariant
                            ),
                            shape = RoundedCornerShape(4.dp)
                        ) {
                            LazyColumn {
                                items(filteredCategories.take(6)) { slug ->
                                    Text(
                                        text = slug.replace("-", " ")
                                            .replaceFirstChar { it.uppercase() },
                                        modifier = Modifier
                                            .fillMaxWidth()
                                            .clickable {
                                                val newInterests = selectedInterests + slug
                                                selectedInterests = newInterests
                                                categorySearchQuery = ""
                                                showCategoryDropdown = false
                                                autoSave(vm, profile?.email ?: "", newInterests.toList(), emailFreq) {
                                                    saveMessage = it
                                                }
                                            }
                                            .padding(horizontal = 12.dp, vertical = 10.dp),
                                        style = MaterialTheme.typography.bodyMedium,
                                        color = MaterialTheme.colorScheme.onSurface
                                    )
                                    Divider(
                                        color = MaterialTheme.colorScheme.outline.copy(alpha = 0.3f)
                                    )
                                }
                            }
                        }
                    }
                }
            }
        }

        // ── Email frequency toggle ──────────────────────────
        item {
            Card(
                modifier = Modifier.fillMaxWidth(),
                colors = CardDefaults.cardColors(
                    containerColor = MaterialTheme.colorScheme.surface
                ),
                elevation = CardDefaults.cardElevation(defaultElevation = 1.dp)
            ) {
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(20.dp)
                ) {
                    Text(
                        text = "Email Digest Frequency",
                        style = MaterialTheme.typography.titleMedium,
                        fontWeight = FontWeight.SemiBold,
                        color = MaterialTheme.colorScheme.onSurface
                    )

                    Spacer(modifier = Modifier.height(12.dp))

                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        freqOptions.forEach { freq ->
                            val isSelected = emailFreq == freq
                            FilterChip(
                                selected = isSelected,
                                onClick = {
                                    emailFreq = freq
                                    autoSave(vm, profile?.email ?: "", selectedInterests.toList(), freq) {
                                        saveMessage = it
                                    }
                                },
                                label = {
                                    Text(
                                        text = freq.replaceFirstChar { it.uppercase() },
                                        fontWeight = if (isSelected) FontWeight.SemiBold else FontWeight.Normal
                                    )
                                },
                                colors = FilterChipDefaults.filterChipColors(
                                    selectedContainerColor = Purple700,
                                    selectedLabelColor = Color.White
                                )
                            )
                        }
                    }

                    if (saveMessage != null) {
                        Spacer(modifier = Modifier.height(8.dp))
                        Text(
                            text = saveMessage ?: "",
                            style = MaterialTheme.typography.bodySmall,
                            color = if (saveMessage?.startsWith("Error") == true)
                                MaterialTheme.colorScheme.error
                            else
                                ScoreGreen
                        )
                    }
                }
            }
        }

        // ── Recommendations ─────────────────────────────────
        if (profile?.recommendations?.isNotEmpty() == true) {
            item {
                Text(
                    text = "Recommendations",
                    style = MaterialTheme.typography.titleLarge,
                    fontWeight = FontWeight.Bold,
                    color = MaterialTheme.colorScheme.onSurface,
                    modifier = Modifier.padding(top = 8.dp)
                )
            }

            profile!!.recommendations.forEach { (category, entries) ->
                if (entries.isNotEmpty()) {
                    item {
                        RecommendationCategory(
                            category = category,
                            entries = entries.take(5),
                            allCategories = allCategorySlugs
                        )
                    }
                }
            }
        }

        // Bottom spacing
        item { Spacer(modifier = Modifier.height(16.dp)) }
    }
}

@Composable
private fun RecommendationCategory(
    category: String,
    entries: List<DirectoryEntry>,
    allCategories: List<String>
) {
    val colorIdx = allCategories.indexOf(category).coerceAtLeast(0) % profilePillColors.size
    val catColor = profilePillColors[colorIdx]

    Card(
        modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(
            containerColor = MaterialTheme.colorScheme.surface
        ),
        elevation = CardDefaults.cardElevation(defaultElevation = 1.dp)
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(16.dp)
        ) {
            // Category header pill
            Box(
                modifier = Modifier
                    .clip(RoundedCornerShape(12.dp))
                    .background(catColor.copy(alpha = 0.12f))
                    .padding(horizontal = 12.dp, vertical = 4.dp)
            ) {
                Text(
                    text = category.replace("-", " ")
                        .replaceFirstChar { it.uppercase() },
                    fontSize = 13.sp,
                    fontWeight = FontWeight.SemiBold,
                    color = catColor
                )
            }

            Spacer(modifier = Modifier.height(12.dp))

            entries.forEachIndexed { index, entry ->
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(vertical = 6.dp),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    // Rank number
                    Text(
                        text = "${index + 1}",
                        fontSize = 12.sp,
                        fontWeight = FontWeight.Bold,
                        fontFamily = FontFamily.Monospace,
                        color = catColor,
                        modifier = Modifier.width(24.dp)
                    )

                    Column(modifier = Modifier.weight(1f)) {
                        Text(
                            text = entry.title.ifEmpty { entry.hostname },
                            style = MaterialTheme.typography.bodyMedium,
                            fontWeight = FontWeight.Medium,
                            color = MaterialTheme.colorScheme.onSurface,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis
                        )
                        Text(
                            text = entry.hostname,
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis
                        )
                    }

                    if (entry.rating > 0) {
                        Text(
                            text = "%.1f".format(entry.rating),
                            fontSize = 12.sp,
                            fontWeight = FontWeight.Bold,
                            fontFamily = FontFamily.Monospace,
                            color = when {
                                entry.rating >= 7.0 -> ScoreGreen
                                entry.rating >= 4.0 -> ScoreYellow
                                else -> ErrorRed
                            }
                        )
                    }
                }

                if (index < entries.lastIndex) {
                    Divider(
                        color = MaterialTheme.colorScheme.outline.copy(alpha = 0.2f)
                    )
                }
            }
        }
    }
}

private fun autoSave(
    vm: AppViewModel,
    email: String,
    interests: List<String>,
    emailFreq: String,
    onMessage: (String?) -> Unit
) {
    vm.saveProfile(email, interests, emailFreq) { error ->
        if (error == null) {
            onMessage("Saved")
        } else {
            onMessage("Error: $error")
        }
    }
}
