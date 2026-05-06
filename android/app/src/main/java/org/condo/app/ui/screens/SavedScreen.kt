package org.condo.app.ui.screens

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Bookmark
import androidx.compose.material.icons.filled.CameraAlt
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.Download
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.condo.app.data.model.SavedComparison
import org.condo.app.data.repository.AppViewModel
import org.condo.app.ui.theme.*

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SavedScreen(
    vm: AppViewModel,
    onShowSaveDialog: Boolean = false,
    onDismissSaveDialog: () -> Unit = {}
) {
    val comparisons by vm.savedComparisons
    var showSaveDialog by remember { mutableStateOf(onShowSaveDialog) }
    var deleteTarget by remember { mutableStateOf<SavedComparison?>(null) }

    LaunchedEffect(Unit) {
        vm.loadComparisons()
    }

    LaunchedEffect(onShowSaveDialog) {
        if (onShowSaveDialog) showSaveDialog = true
    }

    Scaffold { padding ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(padding)
        ) {
            if (comparisons.isEmpty()) {
                Box(
                    modifier = Modifier.fillMaxSize(),
                    contentAlignment = Alignment.Center
                ) {
                    Column(horizontalAlignment = Alignment.CenterHorizontally) {
                        Icon(
                            Icons.Default.Bookmark,
                            contentDescription = null,
                            modifier = Modifier.size(64.dp),
                            tint = OnSurfaceVariant.copy(alpha = 0.4f)
                        )
                        Spacer(modifier = Modifier.height(16.dp))
                        Text(
                            text = "No saved comparisons yet",
                            color = OnSurfaceVariant,
                            fontSize = 18.sp
                        )
                        Spacer(modifier = Modifier.height(4.dp))
                        Text(
                            text = "Pin sites and save a comparison to track changes",
                            color = OnSurfaceVariant.copy(alpha = 0.6f),
                            fontSize = 14.sp
                        )
                    }
                }
            } else {
                LazyColumn(
                    contentPadding = PaddingValues(16.dp),
                    verticalArrangement = Arrangement.spacedBy(12.dp)
                ) {
                    items(comparisons, key = { it.id }) { comparison ->
                        ComparisonCard(
                            comparison = comparison,
                            onLoad = {
                                vm.clearPins()
                                comparison.pinned_hosts.forEach { vm.togglePin(it) }
                            },
                            onSnapshot = { vm.takeSnapshot(comparison.id) },
                            onDelete = { deleteTarget = comparison }
                        )
                    }
                    item { Spacer(modifier = Modifier.height(16.dp)) }
                }
            }
        }
    }

    // Save comparison dialog
    if (showSaveDialog) {
        SaveComparisonDialog(
            onDismiss = {
                showSaveDialog = false
                onDismissSaveDialog()
            },
            onSave = { name, interval ->
                vm.saveComparison(name, interval) {
                    showSaveDialog = false
                    onDismissSaveDialog()
                }
            }
        )
    }

    // Delete confirmation dialog
    deleteTarget?.let { target ->
        AlertDialog(
            onDismissRequest = { deleteTarget = null },
            title = { Text("Delete comparison?") },
            text = { Text("Remove \"${target.name}\"? This action cannot be undone.") },
            confirmButton = {
                TextButton(
                    onClick = {
                        vm.deleteComparison(target.id)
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

@Composable
private fun ComparisonCard(
    comparison: SavedComparison,
    onLoad: () -> Unit,
    onSnapshot: () -> Unit,
    onDelete: () -> Unit
) {
    Card(
        modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(containerColor = Surface),
        elevation = CardDefaults.cardElevation(defaultElevation = 1.dp)
    ) {
        Column(modifier = Modifier.padding(16.dp)) {
            // Name and date
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text(
                    text = comparison.name,
                    fontWeight = FontWeight.Bold,
                    fontSize = 16.sp,
                    color = OnSurface,
                    modifier = Modifier.weight(1f)
                )
                Text(
                    text = comparison.created_at.take(10),
                    fontSize = 12.sp,
                    color = OnSurfaceVariant
                )
            }

            Spacer(modifier = Modifier.height(4.dp))

            Text(
                text = "Interval: ${comparison.interval_days} days",
                fontSize = 13.sp,
                color = OnSurfaceVariant
            )

            Spacer(modifier = Modifier.height(8.dp))

            // Pinned hosts as chips
            if (comparison.pinned_hosts.isNotEmpty()) {
                LazyRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    items(comparison.pinned_hosts) { host ->
                        SuggestionChip(
                            onClick = {},
                            label = { Text(host, fontSize = 11.sp) },
                            colors = SuggestionChipDefaults.suggestionChipColors(
                                containerColor = Purple50,
                                labelColor = Purple700
                            ),
                            modifier = Modifier.height(28.dp)
                        )
                    }
                }
            }

            Spacer(modifier = Modifier.height(12.dp))

            // Action buttons
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                OutlinedButton(
                    onClick = onLoad,
                    modifier = Modifier.weight(1f),
                    colors = ButtonDefaults.outlinedButtonColors(contentColor = Purple700)
                ) {
                    Icon(Icons.Default.Download, contentDescription = null, modifier = Modifier.size(16.dp))
                    Spacer(modifier = Modifier.width(4.dp))
                    Text("Load", fontSize = 13.sp)
                }
                OutlinedButton(
                    onClick = onSnapshot,
                    modifier = Modifier.weight(1f),
                    colors = ButtonDefaults.outlinedButtonColors(contentColor = Purple700)
                ) {
                    Icon(Icons.Default.CameraAlt, contentDescription = null, modifier = Modifier.size(16.dp))
                    Spacer(modifier = Modifier.width(4.dp))
                    Text("Snapshot", fontSize = 13.sp)
                }
                IconButton(onClick = onDelete) {
                    Icon(
                        Icons.Default.Delete,
                        contentDescription = "Delete",
                        tint = ErrorRed
                    )
                }
            }
        }
    }
}

@Composable
fun SaveComparisonDialog(
    onDismiss: () -> Unit,
    onSave: (name: String, interval: Int) -> Unit
) {
    var name by remember { mutableStateOf("") }
    var intervalText by remember { mutableStateOf("49") }
    var intervalExpanded by remember { mutableStateOf(false) }
    val intervalOptions = listOf(7, 14, 30, 49, 90)

    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Save Comparison") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                OutlinedTextField(
                    value = name,
                    onValueChange = { name = it },
                    label = { Text("Name") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                    colors = OutlinedTextFieldDefaults.colors(
                        focusedBorderColor = Purple700,
                        focusedLabelColor = Purple700,
                        cursorColor = Purple700
                    )
                )

                ExposedDropdownMenuBox(
                    expanded = intervalExpanded,
                    onExpandedChange = { intervalExpanded = it }
                ) {
                    OutlinedTextField(
                        value = "$intervalText days",
                        onValueChange = {},
                        readOnly = true,
                        label = { Text("Check interval") },
                        modifier = Modifier
                            .fillMaxWidth()
                            .menuAnchor(),
                        trailingIcon = {
                            ExposedDropdownMenuDefaults.TrailingIcon(expanded = intervalExpanded)
                        },
                        colors = OutlinedTextFieldDefaults.colors(
                            focusedBorderColor = Purple700,
                            focusedLabelColor = Purple700
                        )
                    )
                    ExposedDropdownMenu(
                        expanded = intervalExpanded,
                        onDismissRequest = { intervalExpanded = false }
                    ) {
                        intervalOptions.forEach { days ->
                            DropdownMenuItem(
                                text = { Text("$days days") },
                                onClick = {
                                    intervalText = days.toString()
                                    intervalExpanded = false
                                }
                            )
                        }
                    }
                }
            }
        },
        confirmButton = {
            Button(
                onClick = {
                    if (name.isNotBlank()) {
                        onSave(name, intervalText.toIntOrNull() ?: 49)
                    }
                },
                enabled = name.isNotBlank(),
                colors = ButtonDefaults.buttonColors(containerColor = Purple700)
            ) {
                Text("Save")
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) {
                Text("Cancel")
            }
        }
    )
}
