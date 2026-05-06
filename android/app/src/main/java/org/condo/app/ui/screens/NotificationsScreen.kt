package org.condo.app.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.DoneAll
import androidx.compose.material.icons.filled.Notifications
import androidx.compose.material.icons.filled.Star
import androidx.compose.material.icons.filled.TrendingUp
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.condo.app.data.model.Notification
import org.condo.app.data.repository.AppViewModel
import org.condo.app.ui.theme.*

@Composable
fun NotificationsScreen(vm: AppViewModel) {
    val notifications by vm.notifications
    val unreadCount by vm.unreadCount

    LaunchedEffect(Unit) {
        vm.loadNotifications()
    }

    Scaffold { padding ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(padding)
        ) {
            // Mark all read button
            if (notifications.isNotEmpty() && unreadCount > 0) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 16.dp, vertical = 8.dp),
                    horizontalArrangement = Arrangement.End
                ) {
                    TextButton(
                        onClick = { vm.markAllRead() },
                        colors = ButtonDefaults.textButtonColors(contentColor = Purple700)
                    ) {
                        Icon(
                            Icons.Default.DoneAll,
                            contentDescription = null,
                            modifier = Modifier.size(18.dp)
                        )
                        Spacer(modifier = Modifier.width(4.dp))
                        Text("Mark all read")
                    }
                }
            }

            if (notifications.isEmpty()) {
                Box(
                    modifier = Modifier.fillMaxSize(),
                    contentAlignment = Alignment.Center
                ) {
                    Column(horizontalAlignment = Alignment.CenterHorizontally) {
                        Icon(
                            Icons.Default.Notifications,
                            contentDescription = null,
                            modifier = Modifier.size(64.dp),
                            tint = OnSurfaceVariant.copy(alpha = 0.4f)
                        )
                        Spacer(modifier = Modifier.height(16.dp))
                        Text(
                            text = "No notifications",
                            color = OnSurfaceVariant,
                            fontSize = 18.sp
                        )
                        Spacer(modifier = Modifier.height(4.dp))
                        Text(
                            text = "You're all caught up",
                            color = OnSurfaceVariant.copy(alpha = 0.6f),
                            fontSize = 14.sp
                        )
                    }
                }
            } else {
                LazyColumn(
                    contentPadding = PaddingValues(horizontal = 16.dp, vertical = 8.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    items(notifications, key = { it.id }) { notification ->
                        NotificationItem(
                            notification = notification,
                            onTap = {
                                if (!notification.read) {
                                    vm.markRead(notification.id)
                                }
                            }
                        )
                    }
                    item { Spacer(modifier = Modifier.height(16.dp)) }
                }
            }
        }
    }
}

@Composable
private fun NotificationItem(
    notification: Notification,
    onTap: () -> Unit
) {
    Card(
        modifier = Modifier
            .fillMaxWidth()
            .clickable(onClick = onTap),
        colors = CardDefaults.cardColors(
            containerColor = if (notification.read) Surface else Purple50
        ),
        elevation = CardDefaults.cardElevation(defaultElevation = if (notification.read) 0.dp else 1.dp)
    ) {
        Row(modifier = Modifier.fillMaxWidth()) {
            // Unread accent border
            if (!notification.read) {
                Box(
                    modifier = Modifier
                        .width(4.dp)
                        .fillMaxHeight()
                        .background(Purple700)
                )
            }

            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(16.dp),
                verticalAlignment = Alignment.Top
            ) {
                // Type icon
                val icon = when (notification.type) {
                    "trend_change" -> Icons.Default.TrendingUp
                    "new_match" -> Icons.Default.Star
                    else -> Icons.Default.Notifications
                }
                val iconColor = when (notification.type) {
                    "trend_change" -> Purple600
                    "new_match" -> ScoreYellow
                    else -> OnSurfaceVariant
                }

                Icon(
                    imageVector = icon,
                    contentDescription = notification.type,
                    tint = iconColor,
                    modifier = Modifier.size(24.dp)
                )

                Spacer(modifier = Modifier.width(12.dp))

                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = notification.message,
                        fontSize = 14.sp,
                        fontWeight = if (notification.read) FontWeight.Normal else FontWeight.Medium,
                        color = OnSurface
                    )
                    Spacer(modifier = Modifier.height(4.dp))
                    Text(
                        text = formatTimestamp(notification.created_at),
                        fontSize = 12.sp,
                        color = OnSurfaceVariant
                    )
                }
            }
        }
    }
}

private fun formatTimestamp(timestamp: String): String {
    // Show date portion of ISO timestamp
    return if (timestamp.length >= 16) {
        timestamp.substring(0, 10) + " " + timestamp.substring(11, 16)
    } else {
        timestamp
    }
}
