package org.condo.app.ui.screens

import android.content.Context
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material.icons.outlined.StarBorder
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.condo.app.data.model.ChartPoint
import org.condo.app.data.model.FinanceQuote
import org.condo.app.data.repository.AppViewModel

// Bloomberg-style dark theme colors
private val TermBg = Color(0xFF0A0A0A)
private val TermSurface = Color(0xFF141414)
private val TermBorder = Color(0xFF2A2A2A)
private val TermAccent = Color(0xFFFF8C00)
private val TermGreen = Color(0xFF00C853)
private val TermRed = Color(0xFFFF1744)
private val TermText = Color(0xFFE0E0E0)
private val TermDimText = Color(0xFF808080)
private val TermChartLine = Color(0xFFFF8C00)

private const val WATCHLIST_KEY = "terminal_watchlist"

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun TerminalScreen(vm: AppViewModel) {
    val context = LocalContext.current
    val prefs = remember {
        context.getSharedPreferences("condo_prefs", Context.MODE_PRIVATE)
    }
    val focusManager = LocalFocusManager.current

    var searchQuery by remember { mutableStateOf("") }
    var watchlist by remember {
        val saved = prefs.getStringSet(WATCHLIST_KEY, emptySet()) ?: emptySet()
        mutableStateOf(saved.toList().sorted())
    }

    val searchResults by vm.financeSearchResults
    val currentQuote by vm.currentQuote
    val chartData by vm.chartData
    var selectedSymbol by remember { mutableStateOf<String?>(null) }
    var showSearchResults by remember { mutableStateOf(false) }

    // Load watchlist quotes on mount
    LaunchedEffect(watchlist) {
        if (watchlist.isNotEmpty() && selectedSymbol == null) {
            selectedSymbol = watchlist.first()
        }
    }

    // Load quote + chart when symbol selected
    LaunchedEffect(selectedSymbol) {
        selectedSymbol?.let { sym ->
            vm.loadQuote(sym)
            vm.loadChart(sym)
        }
    }

    fun saveWatchlist(list: List<String>) {
        watchlist = list.sorted()
        prefs.edit().putStringSet(WATCHLIST_KEY, list.toSet()).apply()
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(TermBg)
    ) {
        // ── Header ──────────────────────────────────────────
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .background(TermSurface)
                .padding(horizontal = 16.dp, vertical = 12.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            Text(
                text = "TERMINAL",
                fontSize = 18.sp,
                fontWeight = FontWeight.Bold,
                fontFamily = FontFamily.Monospace,
                color = TermAccent
            )
            Spacer(modifier = Modifier.weight(1f))
            Text(
                text = ".condo",
                fontSize = 14.sp,
                fontFamily = FontFamily.Monospace,
                color = TermDimText
            )
        }

        // ── Search bar ──────────────────────────────────────
        Box(modifier = Modifier.fillMaxWidth()) {
            OutlinedTextField(
                value = searchQuery,
                onValueChange = {
                    searchQuery = it
                    if (it.length >= 1) {
                        vm.searchFinance(it)
                        showSearchResults = true
                    } else {
                        showSearchResults = false
                    }
                },
                placeholder = {
                    Text(
                        "Search ticker or company...",
                        fontFamily = FontFamily.Monospace,
                        color = TermDimText,
                        fontSize = 14.sp
                    )
                },
                singleLine = true,
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 12.dp, vertical = 8.dp),
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                keyboardActions = KeyboardActions(
                    onSearch = {
                        focusManager.clearFocus()
                        if (searchQuery.isNotBlank()) {
                            vm.searchFinance(searchQuery)
                            showSearchResults = true
                        }
                    }
                ),
                leadingIcon = {
                    Icon(
                        Icons.Filled.Search,
                        contentDescription = "Search",
                        tint = TermAccent
                    )
                },
                trailingIcon = {
                    if (searchQuery.isNotEmpty()) {
                        IconButton(onClick = {
                            searchQuery = ""
                            showSearchResults = false
                        }) {
                            Icon(
                                Icons.Filled.Clear,
                                contentDescription = "Clear",
                                tint = TermDimText
                            )
                        }
                    }
                },
                colors = OutlinedTextFieldDefaults.colors(
                    focusedTextColor = TermText,
                    unfocusedTextColor = TermText,
                    focusedBorderColor = TermAccent,
                    unfocusedBorderColor = TermBorder,
                    cursorColor = TermAccent,
                    focusedContainerColor = TermSurface,
                    unfocusedContainerColor = TermSurface
                ),
                textStyle = LocalTextStyle.current.copy(
                    fontFamily = FontFamily.Monospace,
                    fontSize = 14.sp
                )
            )
        }

        // ── Search dropdown results ─────────────────────────
        if (showSearchResults && searchResults.isNotEmpty()) {
            Card(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 12.dp)
                    .heightIn(max = 200.dp),
                colors = CardDefaults.cardColors(containerColor = TermSurface),
                shape = RoundedCornerShape(4.dp)
            ) {
                LazyColumn {
                    items(searchResults.take(8)) { quote ->
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .clickable {
                                    selectedSymbol = quote.symbol
                                    searchQuery = ""
                                    showSearchResults = false
                                    focusManager.clearFocus()
                                }
                                .padding(horizontal = 12.dp, vertical = 8.dp),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Column(modifier = Modifier.weight(1f)) {
                                Text(
                                    text = quote.symbol,
                                    fontFamily = FontFamily.Monospace,
                                    fontWeight = FontWeight.Bold,
                                    fontSize = 14.sp,
                                    color = TermAccent
                                )
                                Text(
                                    text = quote.name,
                                    fontFamily = FontFamily.Monospace,
                                    fontSize = 11.sp,
                                    color = TermDimText,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis
                                )
                            }
                            if (quote.price > 0) {
                                Text(
                                    text = "%.2f".format(quote.price),
                                    fontFamily = FontFamily.Monospace,
                                    fontSize = 13.sp,
                                    color = TermText
                                )
                            }
                        }
                        Divider(color = TermBorder, thickness = 0.5.dp)
                    }
                }
            }
        }

        // ── Main content ────────────────────────────────────
        LazyColumn(
            modifier = Modifier
                .fillMaxSize()
                .padding(horizontal = 12.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
            contentPadding = PaddingValues(vertical = 8.dp)
        ) {
            // ── Quote display ───────────────────────────────
            if (currentQuote != null) {
                item {
                    val q = currentQuote!!
                    QuoteCard(
                        quote = q,
                        isInWatchlist = q.symbol in watchlist,
                        onToggleWatchlist = {
                            val newList = if (q.symbol in watchlist)
                                watchlist - q.symbol
                            else
                                watchlist + q.symbol
                            saveWatchlist(newList)
                        }
                    )
                }
            }

            // ── Chart ───────────────────────────────────────
            if (chartData.isNotEmpty()) {
                item {
                    PriceChart(
                        data = chartData,
                        modifier = Modifier
                            .fillMaxWidth()
                            .height(180.dp)
                    )
                }
            }

            // ── Watchlist ───────────────────────────────────
            if (watchlist.isNotEmpty()) {
                item {
                    Spacer(modifier = Modifier.height(8.dp))
                    Text(
                        text = "WATCHLIST",
                        fontSize = 12.sp,
                        fontWeight = FontWeight.Bold,
                        fontFamily = FontFamily.Monospace,
                        color = TermAccent,
                        letterSpacing = 2.sp
                    )
                }

                items(watchlist) { sym ->
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .background(TermSurface, RoundedCornerShape(4.dp))
                            .clickable { selectedSymbol = sym }
                            .padding(horizontal = 12.dp, vertical = 10.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Text(
                            text = sym,
                            fontFamily = FontFamily.Monospace,
                            fontWeight = FontWeight.Bold,
                            fontSize = 14.sp,
                            color = if (selectedSymbol == sym) TermAccent else TermText
                        )
                        IconButton(
                            onClick = {
                                saveWatchlist(watchlist - sym)
                                if (selectedSymbol == sym) {
                                    selectedSymbol = null
                                    vm.currentQuote.value = null
                                    vm.chartData.value = emptyList()
                                }
                            },
                            modifier = Modifier.size(24.dp)
                        ) {
                            Icon(
                                Icons.Filled.Close,
                                contentDescription = "Remove",
                                tint = TermDimText,
                                modifier = Modifier.size(16.dp)
                            )
                        }
                    }
                }
            }

            // ── Rising from 52-week low ─────────────────────
            item {
                Spacer(modifier = Modifier.height(12.dp))
                Text(
                    text = "RISING FROM 52-WEEK LOW",
                    fontSize = 12.sp,
                    fontWeight = FontWeight.Bold,
                    fontFamily = FontFamily.Monospace,
                    color = TermAccent,
                    letterSpacing = 2.sp
                )
                Spacer(modifier = Modifier.height(4.dp))
                Text(
                    text = "Stocks recovering from their 52-week lows",
                    fontSize = 11.sp,
                    fontFamily = FontFamily.Monospace,
                    color = TermDimText
                )
            }

            // Show current quote in this section if it's near 52w low
            if (currentQuote != null) {
                val q = currentQuote!!
                if (q.low52 > 0 && q.price > 0) {
                    val pctAboveLow = ((q.price - q.low52) / q.low52) * 100
                    if (pctAboveLow in 0.0..20.0) {
                        item {
                            RisingFromLowCard(q, pctAboveLow)
                        }
                    }
                }
            }

            item {
                // Hint if no rising stocks found
                if (currentQuote == null || currentQuote!!.low52 <= 0) {
                    Text(
                        text = "Search for tickers to discover stocks rising from lows",
                        fontSize = 12.sp,
                        fontFamily = FontFamily.Monospace,
                        color = TermDimText,
                        modifier = Modifier.padding(vertical = 8.dp)
                    )
                }
            }

            // Bottom spacing
            item { Spacer(modifier = Modifier.height(16.dp)) }
        }
    }
}

@Composable
private fun QuoteCard(
    quote: FinanceQuote,
    isInWatchlist: Boolean,
    onToggleWatchlist: () -> Unit
) {
    val changeColor = if (quote.change >= 0) TermGreen else TermRed
    val changeSign = if (quote.change >= 0) "+" else ""

    Card(
        modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(containerColor = TermSurface),
        shape = RoundedCornerShape(4.dp)
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(16.dp)
        ) {
            // Symbol row
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Column {
                    Text(
                        text = quote.symbol,
                        fontSize = 22.sp,
                        fontWeight = FontWeight.Bold,
                        fontFamily = FontFamily.Monospace,
                        color = TermAccent
                    )
                    Text(
                        text = quote.name,
                        fontSize = 12.sp,
                        fontFamily = FontFamily.Monospace,
                        color = TermDimText,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis
                    )
                }
                IconButton(onClick = onToggleWatchlist) {
                    Icon(
                        imageVector = if (isInWatchlist)
                            Icons.Filled.Star
                        else
                            Icons.Outlined.StarBorder,
                        contentDescription = "Watchlist",
                        tint = if (isInWatchlist) TermAccent else TermDimText
                    )
                }
            }

            Spacer(modifier = Modifier.height(12.dp))

            // Price
            Text(
                text = "%.2f".format(quote.price),
                fontSize = 32.sp,
                fontWeight = FontWeight.Bold,
                fontFamily = FontFamily.Monospace,
                color = TermText
            )

            // Change
            Row(
                horizontalArrangement = Arrangement.spacedBy(12.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text(
                    text = "$changeSign%.2f".format(quote.change),
                    fontSize = 16.sp,
                    fontFamily = FontFamily.Monospace,
                    color = changeColor
                )
                Text(
                    text = "($changeSign%.2f%%)".format(quote.changePct),
                    fontSize = 16.sp,
                    fontFamily = FontFamily.Monospace,
                    color = changeColor
                )
                Text(
                    text = quote.currency,
                    fontSize = 12.sp,
                    fontFamily = FontFamily.Monospace,
                    color = TermDimText
                )
            }

            Spacer(modifier = Modifier.height(12.dp))
            Divider(color = TermBorder, thickness = 0.5.dp)
            Spacer(modifier = Modifier.height(12.dp))

            // Details grid
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                DetailItem("Volume", formatVolume(quote.volume))
                DetailItem("52w High", "%.2f".format(quote.high52))
                DetailItem("52w Low", "%.2f".format(quote.low52))
                DetailItem("Exchange", quote.exchange)
            }
        }
    }
}

@Composable
private fun DetailItem(label: String, value: String) {
    Column(horizontalAlignment = Alignment.CenterHorizontally) {
        Text(
            text = label,
            fontSize = 10.sp,
            fontFamily = FontFamily.Monospace,
            color = TermDimText,
            letterSpacing = 1.sp
        )
        Text(
            text = value,
            fontSize = 13.sp,
            fontWeight = FontWeight.Medium,
            fontFamily = FontFamily.Monospace,
            color = TermText
        )
    }
}

@Composable
private fun PriceChart(
    data: List<ChartPoint>,
    modifier: Modifier = Modifier
) {
    Card(
        modifier = modifier,
        colors = CardDefaults.cardColors(containerColor = TermSurface),
        shape = RoundedCornerShape(4.dp)
    ) {
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(12.dp)
        ) {
            Text(
                text = "6M CHART",
                fontSize = 10.sp,
                fontWeight = FontWeight.Bold,
                fontFamily = FontFamily.Monospace,
                color = TermDimText,
                letterSpacing = 2.sp
            )
            Spacer(modifier = Modifier.height(8.dp))
            Canvas(
                modifier = Modifier
                    .fillMaxWidth()
                    .weight(1f)
            ) {
                if (data.isEmpty()) return@Canvas

                val prices = data.map { it.c }
                val minPrice = prices.min()
                val maxPrice = prices.max()
                val range = (maxPrice - minPrice).coerceAtLeast(0.01)

                val stepX = size.width / (data.size - 1).coerceAtLeast(1)
                val padding = 4f

                // Draw price line
                val path = Path()
                data.forEachIndexed { i, point ->
                    val x = i * stepX
                    val y = padding + (size.height - 2 * padding) * (1 - ((point.c - minPrice) / range)).toFloat()
                    if (i == 0) path.moveTo(x, y) else path.lineTo(x, y)
                }

                drawPath(
                    path = path,
                    color = TermChartLine,
                    style = Stroke(width = 2f)
                )

                // Draw horizontal guide lines
                for (i in 0..3) {
                    val y = padding + (size.height - 2 * padding) * i / 3f
                    drawLine(
                        color = TermBorder,
                        start = Offset(0f, y),
                        end = Offset(size.width, y),
                        strokeWidth = 0.5f
                    )
                }
            }

            // Min/Max labels
            if (data.isNotEmpty()) {
                val prices = data.map { it.c }
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween
                ) {
                    Text(
                        text = "L: %.2f".format(prices.min()),
                        fontSize = 10.sp,
                        fontFamily = FontFamily.Monospace,
                        color = TermDimText
                    )
                    Text(
                        text = "H: %.2f".format(prices.max()),
                        fontSize = 10.sp,
                        fontFamily = FontFamily.Monospace,
                        color = TermDimText
                    )
                }
            }
        }
    }
}

@Composable
private fun RisingFromLowCard(quote: FinanceQuote, pctAboveLow: Double) {
    Card(
        modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(containerColor = TermSurface),
        shape = RoundedCornerShape(4.dp)
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(12.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Column {
                Text(
                    text = quote.symbol,
                    fontFamily = FontFamily.Monospace,
                    fontWeight = FontWeight.Bold,
                    fontSize = 14.sp,
                    color = TermAccent
                )
                Text(
                    text = quote.name,
                    fontFamily = FontFamily.Monospace,
                    fontSize = 11.sp,
                    color = TermDimText,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis
                )
            }
            Column(horizontalAlignment = Alignment.End) {
                Text(
                    text = "%.2f".format(quote.price),
                    fontFamily = FontFamily.Monospace,
                    fontWeight = FontWeight.Bold,
                    fontSize = 14.sp,
                    color = TermText
                )
                Text(
                    text = "+%.1f%% from low".format(pctAboveLow),
                    fontFamily = FontFamily.Monospace,
                    fontSize = 11.sp,
                    color = TermGreen
                )
            }
        }
    }
}

private fun formatVolume(volume: Long): String {
    return when {
        volume >= 1_000_000_000 -> "%.1fB".format(volume / 1_000_000_000.0)
        volume >= 1_000_000 -> "%.1fM".format(volume / 1_000_000.0)
        volume >= 1_000 -> "%.1fK".format(volume / 1_000.0)
        else -> "$volume"
    }
}
