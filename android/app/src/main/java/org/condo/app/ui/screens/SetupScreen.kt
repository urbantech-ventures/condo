package org.condo.app.ui.screens

import androidx.compose.animation.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.Dns
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.condo.app.data.repository.AppViewModel
import org.condo.app.ui.theme.*

@Composable
fun SetupScreen(
    vm: AppViewModel,
    onConnected: () -> Unit
) {
    var serverUrl by remember { mutableStateOf("") }
    var isScanning by remember { mutableStateOf(true) }

    // Auto-discover server on local network via UDP broadcast
    LaunchedEffect(Unit) {
        kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
            try {
                val socket = java.net.DatagramSocket()
                socket.broadcast = true
                socket.soTimeout = 3000
                val msg = "CONDO_DISCOVER".toByteArray()
                val broadcast = java.net.InetAddress.getByName("255.255.255.255")
                socket.send(java.net.DatagramPacket(msg, msg.size, broadcast, 8788))
                val buf = ByteArray(256)
                val resp = java.net.DatagramPacket(buf, buf.size)
                socket.receive(resp)
                val data = String(resp.data, 0, resp.length)
                if (data.startsWith("CONDO_SERVER:")) {
                    serverUrl = data.removePrefix("CONDO_SERVER:")
                }
                socket.close()
            } catch (_: Exception) {}
            isScanning = false
        }
    }
    var isTesting by remember { mutableStateOf(false) }
    var connectionResult by remember { mutableStateOf<Boolean?>(null) }
    var errorMessage by remember { mutableStateOf<String?>(null) }
    val scope = rememberCoroutineScope()
    val focusManager = LocalFocusManager.current

    Box(
        modifier = Modifier
            .fillMaxSize()
            .padding(24.dp),
        contentAlignment = Alignment.Center
    ) {
        Card(
            modifier = Modifier
                .fillMaxWidth()
                .wrapContentHeight(),
            colors = CardDefaults.cardColors(
                containerColor = MaterialTheme.colorScheme.surface
            ),
            elevation = CardDefaults.cardElevation(defaultElevation = 4.dp)
        ) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(32.dp),
                horizontalAlignment = Alignment.CenterHorizontally
            ) {
                // Brand title
                Text(
                    text = ".condo",
                    fontSize = 40.sp,
                    fontWeight = FontWeight.Bold,
                    fontFamily = FontFamily.Monospace,
                    color = Purple700
                )

                Spacer(modifier = Modifier.height(8.dp))

                Text(
                    text = "Local Web Directory",
                    style = MaterialTheme.typography.titleMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )

                Spacer(modifier = Modifier.height(32.dp))

                // Server icon
                Icon(
                    imageVector = Icons.Filled.Dns,
                    contentDescription = null,
                    modifier = Modifier.size(48.dp),
                    tint = Purple500
                )

                Spacer(modifier = Modifier.height(16.dp))

                Text(
                    text = "Connect to your .condo instance",
                    style = MaterialTheme.typography.bodyLarge,
                    textAlign = TextAlign.Center,
                    color = MaterialTheme.colorScheme.onSurface
                )

                Spacer(modifier = Modifier.height(24.dp))

                // URL input
                OutlinedTextField(
                    value = serverUrl,
                    onValueChange = {
                        serverUrl = it
                        connectionResult = null
                        errorMessage = null
                    },
                    label = { Text("Server URL") },
                    placeholder = { Text("http://192.168.x.x:8787") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                    keyboardOptions = KeyboardOptions(
                        keyboardType = KeyboardType.Uri,
                        imeAction = ImeAction.Go
                    ),
                    keyboardActions = KeyboardActions(
                        onGo = { focusManager.clearFocus() }
                    ),
                    colors = OutlinedTextFieldDefaults.colors(
                        focusedBorderColor = Purple700,
                        focusedLabelColor = Purple700,
                        cursorColor = Purple700
                    )
                )

                Spacer(modifier = Modifier.height(24.dp))

                // Connect button
                Button(
                    onClick = {
                        focusManager.clearFocus()
                        if (serverUrl.isBlank()) {
                            errorMessage = "Please enter a server URL"
                            return@Button
                        }
                        isTesting = true
                        connectionResult = null
                        errorMessage = null

                        val cleanUrl = serverUrl.trimEnd('/')
                        vm.setInstance(cleanUrl)

                        scope.launch {
                            try {
                                val connected = withContext(Dispatchers.IO) {
                                    vm.api.testConnection()
                                }
                                isTesting = false
                                if (connected) {
                                    connectionResult = true
                                    vm.isConnected.value = true
                                    onConnected()
                                } else {
                                    connectionResult = false
                                    errorMessage = "Could not connect to server"
                                }
                            } catch (e: Exception) {
                                isTesting = false
                                connectionResult = false
                                errorMessage = e.message ?: "Connection failed"
                            }
                        }
                    },
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(50.dp),
                    enabled = !isTesting && serverUrl.isNotBlank(),
                    colors = ButtonDefaults.buttonColors(
                        containerColor = Purple700
                    )
                ) {
                    if (isTesting) {
                        CircularProgressIndicator(
                            modifier = Modifier.size(22.dp),
                            color = MaterialTheme.colorScheme.onPrimary,
                            strokeWidth = 2.dp
                        )
                        Spacer(modifier = Modifier.width(12.dp))
                        Text("Connecting...")
                    } else {
                        Text(
                            text = "Connect",
                            fontSize = 16.sp,
                            fontWeight = FontWeight.SemiBold
                        )
                    }
                }

                // Result messages
                AnimatedVisibility(visible = connectionResult == true) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(top = 16.dp),
                        horizontalArrangement = Arrangement.Center,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Icon(
                            imageVector = Icons.Filled.CheckCircle,
                            contentDescription = null,
                            tint = ScoreGreen,
                            modifier = Modifier.size(20.dp)
                        )
                        Spacer(modifier = Modifier.width(8.dp))
                        Text(
                            text = "Connected successfully",
                            color = ScoreGreen,
                            style = MaterialTheme.typography.bodyMedium
                        )
                    }
                }

                AnimatedVisibility(visible = errorMessage != null) {
                    Text(
                        text = errorMessage ?: "",
                        color = MaterialTheme.colorScheme.error,
                        style = MaterialTheme.typography.bodyMedium,
                        textAlign = TextAlign.Center,
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(top = 16.dp)
                    )
                }
            }
        }
    }
}
