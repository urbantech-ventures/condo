package org.condo.app.ui.screens

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.condo.app.data.repository.AppViewModel
import org.condo.app.ui.theme.*

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SearchScreen(vm: AppViewModel) {
    val directory by vm.directory
    val categories by vm.categoryList
    val isLoading by vm.isLoadingDirectory
    val searchQuery by vm.searchQuery
    val selectedCategory by vm.selectedCategory
    val pinnedHosts by vm.pinnedHosts
    val focusManager = LocalFocusManager.current

    var hasSearched by remember { mutableStateOf(false) }
    var categoryExpanded by remember { mutableStateOf(false) }

    LaunchedEffect(Unit) {
        vm.loadCategories()
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .padding(16.dp)
    ) {
        // Search field
        OutlinedTextField(
            value = searchQuery,
            onValueChange = { vm.searchQuery.value = it },
            modifier = Modifier.fillMaxWidth(),
            placeholder = { Text("Search sites...") },
            leadingIcon = { Icon(Icons.Default.Search, contentDescription = "Search") },
            singleLine = true,
            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
            keyboardActions = KeyboardActions(
                onSearch = {
                    focusManager.clearFocus()
                    hasSearched = true
                    vm.loadDirectory()
                }
            ),
            colors = OutlinedTextFieldDefaults.colors(
                focusedBorderColor = Purple700,
                cursorColor = Purple700,
                focusedLeadingIconColor = Purple700
            )
        )

        Spacer(modifier = Modifier.height(12.dp))

        // Category filter dropdown
        ExposedDropdownMenuBox(
            expanded = categoryExpanded,
            onExpandedChange = { categoryExpanded = it }
        ) {
            OutlinedTextField(
                value = selectedCategory?.replaceFirstChar { it.uppercase() } ?: "All categories",
                onValueChange = {},
                readOnly = true,
                modifier = Modifier
                    .fillMaxWidth()
                    .menuAnchor(),
                trailingIcon = { ExposedDropdownMenuDefaults.TrailingIcon(expanded = categoryExpanded) },
                colors = OutlinedTextFieldDefaults.colors(
                    focusedBorderColor = Purple700
                )
            )
            ExposedDropdownMenu(
                expanded = categoryExpanded,
                onDismissRequest = { categoryExpanded = false }
            ) {
                DropdownMenuItem(
                    text = { Text("All categories") },
                    onClick = {
                        vm.selectedCategory.value = null
                        categoryExpanded = false
                        if (hasSearched) vm.loadDirectory()
                    }
                )
                categories.keys.sorted().forEach { cat ->
                    DropdownMenuItem(
                        text = { Text(cat.replaceFirstChar { it.uppercase() }) },
                        onClick = {
                            vm.selectedCategory.value = cat
                            categoryExpanded = false
                            if (hasSearched) vm.loadDirectory()
                        }
                    )
                }
            }
        }

        Spacer(modifier = Modifier.height(16.dp))

        // Results / empty state
        if (!hasSearched && directory.isEmpty()) {
            Box(
                modifier = Modifier.fillMaxSize(),
                contentAlignment = Alignment.Center
            ) {
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    Icon(
                        Icons.Default.Search,
                        contentDescription = null,
                        modifier = Modifier.size(64.dp),
                        tint = OnSurfaceVariant.copy(alpha = 0.4f)
                    )
                    Spacer(modifier = Modifier.height(16.dp))
                    Text(
                        text = "Search the directory",
                        color = OnSurfaceVariant,
                        fontSize = 18.sp
                    )
                    Spacer(modifier = Modifier.height(4.dp))
                    Text(
                        text = "Enter a query and press search",
                        color = OnSurfaceVariant.copy(alpha = 0.6f),
                        fontSize = 14.sp
                    )
                }
            }
        } else if (isLoading) {
            Box(
                modifier = Modifier.fillMaxSize(),
                contentAlignment = Alignment.Center
            ) {
                CircularProgressIndicator(color = Purple700)
            }
        } else if (hasSearched && directory.isEmpty()) {
            Box(
                modifier = Modifier.fillMaxSize(),
                contentAlignment = Alignment.Center
            ) {
                Text(
                    text = "No results found",
                    color = OnSurfaceVariant,
                    fontSize = 16.sp
                )
            }
        } else {
            LazyColumn(
                verticalArrangement = Arrangement.spacedBy(12.dp)
            ) {
                items(directory, key = { it.hostname }) { entry ->
                    SiteCard(
                        entry = entry,
                        isPinned = entry.hostname in pinnedHosts,
                        onTogglePin = { vm.togglePin(entry.hostname) }
                    )
                }
            }
        }
    }
}
