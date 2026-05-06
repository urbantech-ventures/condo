package org.condo.app.ui.screens

import androidx.compose.animation.animateColorAsState
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.PushPin
import androidx.compose.material.icons.outlined.PushPin
import androidx.compose.material.icons.filled.CompareArrows
import androidx.compose.material3.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.condo.app.data.model.DirectoryEntry
import org.condo.app.data.repository.AppViewModel
import org.condo.app.ui.theme.*

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun DirectoryScreen(
    vm: AppViewModel,
    onCompare: () -> Unit = {}
) {
    val directory by vm.directory
    val categories by vm.categoryList
    val isLoading by vm.isLoadingDirectory
    val selectedCategory by vm.selectedCategory
    val pinnedHosts by vm.pinnedHosts

    LaunchedEffect(Unit) {
        vm.loadCategories()
        vm.loadDirectory()
    }

    Scaffold(
        floatingActionButton = {
            if (pinnedHosts.isNotEmpty()) {
                ExtendedFloatingActionButton(
                    onClick = onCompare,
                    containerColor = Purple700,
                    contentColor = Color.White,
                    icon = { Icon(Icons.Default.CompareArrows, contentDescription = "Compare") },
                    text = { Text("Compare (${pinnedHosts.size})") }
                )
            }
        }
    ) { padding ->
        Box(
            modifier = Modifier
                .fillMaxSize()
                .padding(padding)
        ) {
            Column(modifier = Modifier.fillMaxSize()) {
                // Category filter chips
                if (categories.isNotEmpty()) {
                    LazyRow(
                        contentPadding = PaddingValues(horizontal = 16.dp, vertical = 8.dp),
                        horizontalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        item {
                            FilterChip(
                                selected = selectedCategory == null,
                                onClick = {
                                    vm.selectedCategory.value = null
                                    vm.loadDirectory()
                                },
                                label = { Text("All") },
                                colors = FilterChipDefaults.filterChipColors(
                                    selectedContainerColor = Purple100,
                                    selectedLabelColor = Purple700
                                )
                            )
                        }
                        items(categories.keys.sorted()) { cat ->
                            FilterChip(
                                selected = selectedCategory == cat,
                                onClick = {
                                    vm.selectedCategory.value = if (selectedCategory == cat) null else cat
                                    vm.loadDirectory()
                                },
                                label = { Text(cat.replaceFirstChar { it.uppercase() }) },
                                colors = FilterChipDefaults.filterChipColors(
                                    selectedContainerColor = Purple100,
                                    selectedLabelColor = Purple700
                                )
                            )
                        }
                    }
                }

                if (directory.isEmpty() && !isLoading) {
                    Box(
                        modifier = Modifier.fillMaxSize(),
                        contentAlignment = Alignment.Center
                    ) {
                        Text(
                            text = "No sites found",
                            color = OnSurfaceVariant,
                            fontSize = 16.sp
                        )
                    }
                } else {
                    LazyColumn(
                        contentPadding = PaddingValues(horizontal = 16.dp, vertical = 8.dp),
                        verticalArrangement = Arrangement.spacedBy(12.dp),
                        modifier = Modifier.fillMaxSize()
                    ) {
                        items(directory, key = { it.hostname }) { entry ->
                            SiteCard(
                                entry = entry,
                                isPinned = entry.hostname in pinnedHosts,
                                onTogglePin = { vm.togglePin(entry.hostname) }
                            )
                        }
                        // Bottom spacer for FAB clearance
                        item { Spacer(modifier = Modifier.height(80.dp)) }
                    }
                }
            }
        }
    }
}

@Composable
fun SiteCard(
    entry: DirectoryEntry,
    isPinned: Boolean,
    onTogglePin: () -> Unit
) {
    Card(
        modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(containerColor = Surface),
        elevation = CardDefaults.cardElevation(defaultElevation = 1.dp)
    ) {
        Column(modifier = Modifier.padding(16.dp)) {
            // Header row: hostname + rating + pin
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = entry.hostname,
                        fontWeight = FontWeight.Bold,
                        fontSize = 16.sp,
                        color = OnSurface,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis
                    )
                    if (entry.title.isNotBlank() && entry.title != entry.hostname) {
                        Text(
                            text = entry.title,
                            fontSize = 13.sp,
                            color = OnSurfaceVariant,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis
                        )
                    }
                }

                Spacer(modifier = Modifier.width(8.dp))

                // Rating badge
                RatingBadge(rating = entry.rating)

                Spacer(modifier = Modifier.width(4.dp))

                // Pin toggle
                val pinTint by animateColorAsState(
                    if (isPinned) Purple700 else OnSurfaceVariant,
                    label = "pinColor"
                )
                IconButton(onClick = onTogglePin, modifier = Modifier.size(36.dp)) {
                    Icon(
                        imageVector = if (isPinned) Icons.Filled.PushPin else Icons.Outlined.PushPin,
                        contentDescription = if (isPinned) "Unpin" else "Pin",
                        tint = pinTint,
                        modifier = Modifier.size(20.dp)
                    )
                }
            }

            Spacer(modifier = Modifier.height(8.dp))

            // Categories as colored chips
            if (entry.categories.isNotEmpty()) {
                LazyRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    items(entry.categories) { cat ->
                        SuggestionChip(
                            onClick = {},
                            label = {
                                Text(
                                    text = cat,
                                    fontSize = 11.sp
                                )
                            },
                            colors = SuggestionChipDefaults.suggestionChipColors(
                                containerColor = Purple100,
                                labelColor = Purple700
                            ),
                            modifier = Modifier.height(28.dp)
                        )
                    }
                }
                Spacer(modifier = Modifier.height(6.dp))
            }

            // Keywords as small chips (top 5)
            if (entry.keywords.isNotEmpty()) {
                LazyRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    items(entry.keywords.take(5)) { kw ->
                        SuggestionChip(
                            onClick = {},
                            label = {
                                Text(
                                    text = kw,
                                    fontSize = 11.sp
                                )
                            },
                            colors = SuggestionChipDefaults.suggestionChipColors(
                                containerColor = Color(0xFFF3F4F6),
                                labelColor = OnSurfaceVariant
                            ),
                            modifier = Modifier.height(28.dp)
                        )
                    }
                }
            }

            // Match percentage if present
            entry.match_pct?.let { pct ->
                Spacer(modifier = Modifier.height(4.dp))
                Text(
                    text = "${pct}% match",
                    fontSize = 12.sp,
                    color = Purple600,
                    fontWeight = FontWeight.Medium
                )
            }
        }
    }
}

@Composable
fun RatingBadge(rating: Double) {
    val bgColor = when {
        rating >= 7.0 -> ScoreGreen
        rating >= 4.0 -> ScoreYellow
        else -> ErrorRed
    }
    Box(
        modifier = Modifier
            .clip(MaterialTheme.shapes.small)
            .background(bgColor)
            .padding(horizontal = 8.dp, vertical = 4.dp),
        contentAlignment = Alignment.Center
    ) {
        Text(
            text = String.format("%.1f", rating),
            color = Color.White,
            fontWeight = FontWeight.Bold,
            fontSize = 13.sp
        )
    }
}
