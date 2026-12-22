package app.homeflix.tv.ui.common

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.ui.focus.focusProperties
import androidx.compose.foundation.focusable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.runtime.setValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.CompositingStrategy
import androidx.compose.ui.draw.drawWithCache
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.tv.material3.Button
import androidx.tv.material3.Card
import androidx.tv.material3.CardDefaults
import androidx.tv.material3.MaterialTheme
import androidx.tv.material3.OutlinedButton
import androidx.tv.material3.Text
import app.homeflix.tv.container
import app.homeflix.tv.data.AppError
import app.homeflix.tv.data.MediaCard
import app.homeflix.tv.ui.theme.Amber
import app.homeflix.tv.ui.theme.Background
import app.homeflix.tv.ui.theme.SurfaceDark
import app.homeflix.tv.ui.theme.TextDim
import coil3.compose.AsyncImage

/** Generic screen state used by the ViewModels. */
sealed interface UiState<out T> {
    data object Loading : UiState<Nothing>
    data class Ready<T>(val data: T) : UiState<T>
    data class Failed(val error: Throwable) : UiState<Nothing>
}

/** Resolves a server-relative image path against the current server address. */
@Composable
fun rememberImageUrl(path: String?): String? {
    val repo = LocalContext.current.container.repository
    val base by repo.baseUrl.collectAsStateWithLifecycle()
    return remember(path, base) { repo.absolute(path) }
}

@Composable
fun ServerImage(path: String?, modifier: Modifier = Modifier, contentScale: ContentScale = ContentScale.Crop) {
    val url = rememberImageUrl(path)
    if (url == null) {
        Box(modifier.background(SurfaceDark))
    } else {
        AsyncImage(model = url, contentDescription = null, modifier = modifier, contentScale = contentScale)
    }
}

/**
 * Backdrop in the top-right with gradients so text on the left stays readable (no runtime blur).
 *
 * Drawn for speed on the onn's small GPU: the gradients cover only the image (not the whole
 * screen) and image + gradients are rendered once into a cached layer, so focus animations
 * elsewhere only composite one texture. The previous image stays up until the next has loaded.
 */
@Composable
fun BackdropLayer(path: String?, modifier: Modifier = Modifier) {
    val url = rememberImageUrl(path)
    var shownUrl by remember { mutableStateOf<String?>(null) }
    val context = LocalContext.current
    Box(modifier.fillMaxSize()) {
        if (url != null) {
            val request = remember(url) {
                coil3.request.ImageRequest.Builder(context)
                    .data(url)
                    .placeholderMemoryCacheKey(shownUrl)
                    .build()
            }
            AsyncImage(
                model = request,
                contentDescription = null,
                contentScale = ContentScale.Crop,
                onSuccess = { shownUrl = url },
                modifier = Modifier
                    .fillMaxWidth(0.75f)
                    .aspectRatio(16f / 9f)
                    .align(Alignment.TopEnd)
                    .graphicsLayer { compositingStrategy = CompositingStrategy.Offscreen }
                    .drawWithCache {
                        val fadeLeft = Brush.horizontalGradient(
                            0.0f to Background, 0.25f to Background.copy(alpha = 0.85f),
                            0.6f to Background.copy(alpha = 0.35f), 1f to Color.Transparent,
                        )
                        val fadeBottom = Brush.verticalGradient(
                            0.0f to Color.Transparent, 0.55f to Background.copy(alpha = 0.55f), 1f to Background,
                        )
                        onDrawWithContent {
                            drawContent()
                            drawRect(fadeLeft)
                            drawRect(fadeBottom)
                        }
                    },
            )
        }
    }
}

@Composable
fun LoadingPane(modifier: Modifier = Modifier) {
    Box(modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
        Text("Loading…", style = MaterialTheme.typography.titleMedium, color = TextDim)
    }
}

/**
 * Clear error screen with Retry and (for connection problems) a Settings link.
 */
@Composable
fun ErrorPane(error: Throwable, onRetry: () -> Unit, onSettings: (() -> Unit)?, modifier: Modifier = Modifier, onBack: (() -> Unit)? = null) {
    val focus = remember { FocusRequester() }
    val (title, body) = when (error) {
        is AppError.NoServer -> "No server found" to "Make sure the HomeFlix server is running, and that this TV is on the same network. You can also enter its address in Settings."
        is AppError.Unreachable -> "Server unreachable" to (error.message + " Check that the server is running and on the same network.")
        is AppError.Busy -> "Server busy" to (error.message ?: "")
        is AppError -> "Something went wrong" to (error.message ?: "")
        else -> "Something went wrong" to (error.message ?: error.javaClass.simpleName)
    }
    val connection = error is AppError.NoServer || error is AppError.Unreachable
    Column(
        modifier.fillMaxSize().padding(48.dp),
        verticalArrangement = Arrangement.Center,
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Text(title, style = MaterialTheme.typography.headlineMedium)
        Spacer(Modifier.height(12.dp))
        Text(body, style = MaterialTheme.typography.bodyLarge, color = TextDim, textAlign = TextAlign.Center, modifier = Modifier.width(560.dp))
        Spacer(Modifier.height(28.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
            Button(onClick = onRetry, modifier = Modifier.focusRequester(focus)) { Text("Retry") }
            if (connection && onSettings != null) OutlinedButton(onClick = onSettings) { Text("Settings") }
            if (onBack != null) OutlinedButton(onClick = onBack) { Text("Back") }
        }
    }
    LaunchedEffect(Unit) { quietly { focus.requestFocus() } }
}

/** Thin progress bar for partially watched titles. */
@Composable
fun ProgressStripe(percent: Double, modifier: Modifier = Modifier) {
    Box(modifier.fillMaxWidth().height(4.dp).background(Color.White.copy(alpha = 0.25f))) {
        Box(Modifier.fillMaxWidth((percent / 100.0).toFloat().coerceIn(0f, 1f)).height(4.dp).background(Amber))
    }
}

val PosterWidth: Dp = 100.dp
val WideCardWidth: Dp = 196.dp

/** Poster card (2:3) for movies and shows; 16:9 still for episodes. */
@Composable
fun MediaCardView(
    card: MediaCard,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    onFocused: (MediaCard) -> Unit = {},
) {
    val wide = card.isEpisode
    val width = if (wide) WideCardWidth else PosterWidth
    Column(modifier.width(width)) {
        Card(
            onClick = onClick,
            modifier = Modifier
                .width(width)
                .aspectRatio(if (wide) 16f / 9f else 2f / 3f)
                .onFocusChanged { if (it.isFocused) onFocused(card) },
            shape = CardDefaults.shape(RoundedCornerShape(8.dp)),
            scale = CardDefaults.scale(focusedScale = 1.08f),
        ) {
            Box(Modifier.fillMaxSize()) {
                ServerImage(if (wide) card.still ?: card.backdrop else card.poster, Modifier.fillMaxSize())
                if (card.poster == null && !wide) {
                    Text(
                        card.title,
                        modifier = Modifier.align(Alignment.Center).padding(8.dp),
                        textAlign = TextAlign.Center,
                        style = MaterialTheme.typography.labelLarge,
                    )
                }
                val p = card.progress
                if (p != null && p.percent > 0 && !p.watched) {
                    ProgressStripe(p.percent, Modifier.align(Alignment.BottomCenter))
                }
                if (p?.watched == true) WatchedBadge(Modifier.align(Alignment.TopEnd).padding(6.dp))
            }
        }
        if (wide) {
            Spacer(Modifier.height(6.dp))
            Text(
                listOfNotNull(card.showTitle, card.episodeCode).joinToString(" · ").ifEmpty { card.title },
                style = MaterialTheme.typography.labelMedium,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            Text(
                if (card.upNext) "Up next: ${card.title}" else card.title,
                style = MaterialTheme.typography.bodySmall,
                color = TextDim,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
    }
}

@Composable
fun WatchedBadge(modifier: Modifier = Modifier) {
    Box(
        modifier.size(22.dp).clip(RoundedCornerShape(11.dp)).background(Amber),
        contentAlignment = Alignment.Center,
    ) {
        Text("✓", color = Color.Black, fontSize = 13.sp, fontWeight = FontWeight.Bold)
    }
}

fun formatTime(seconds: Double): String {
    val s = seconds.toLong().coerceAtLeast(0)
    val h = s / 3600
    val m = (s % 3600) / 60
    val sec = s % 60
    return if (h > 0) "%d:%02d:%02d".format(h, m, sec) else "%d:%02d".format(m, sec)
}

fun formatRuntime(minutes: Int?): String? = minutes?.takeIf { it > 0 }?.let {
    if (it >= 60) "${it / 60}h ${it % 60}m" else "${it}m"
}

/**
 * Single-line text field styled for TV: dark box, amber border when focused. The D-pad moves
 * past it freely; OK starts editing (opens the on-screen keyboard), and Done or Back returns
 * to navigation. [secure] masks the text (for keys and tokens).
 */
@Composable
fun TvTextField(
    state: androidx.compose.foundation.text.input.TextFieldState,
    placeholder: String,
    modifier: Modifier = Modifier,
    secure: Boolean = false,
    large: Boolean = false,
    keyboardOptions: androidx.compose.foundation.text.KeyboardOptions = androidx.compose.foundation.text.KeyboardOptions.Default,
    onSubmit: (() -> Unit)? = null,
) {
    val editingState = androidx.compose.runtime.remember { androidx.compose.runtime.mutableStateOf(false) }
    val focusedState = androidx.compose.runtime.remember { androidx.compose.runtime.mutableStateOf(false) }
    val outer = androidx.compose.runtime.remember { FocusRequester() }
    val inner = androidx.compose.runtime.remember { FocusRequester() }
    val keyboard = androidx.compose.ui.platform.LocalSoftwareKeyboardController.current
    val style = (if (large) MaterialTheme.typography.titleLarge else MaterialTheme.typography.titleMedium).copy(color = Color.White)

    fun stopEditing() {
        keyboard?.hide()
        editingState.value = false
        quietly { outer.requestFocus() }
    }
    androidx.compose.runtime.LaunchedEffect(editingState.value) {
        if (editingState.value) quietly { inner.requestFocus() }
    }

    val decorator = androidx.compose.foundation.text.input.TextFieldDecorator { field ->
        Box(
            Modifier
                .background(SurfaceDark, RoundedCornerShape(8.dp))
                .border(2.dp, if (focusedState.value || editingState.value) Amber else Color.Transparent, RoundedCornerShape(8.dp))
                .padding(horizontal = 14.dp, vertical = if (large) 12.dp else 10.dp),
        ) {
            if (state.text.isEmpty()) Text(placeholder, style = style, color = TextDim, maxLines = 1)
            field()
        }
    }
    val action = androidx.compose.foundation.text.input.KeyboardActionHandler { stopEditing(); onSubmit?.invoke() }
    val fieldMod = Modifier.fillMaxWidth()
        .focusRequester(inner)
        .focusProperties { canFocus = editingState.value }
        .onFocusChanged { if (!it.hasFocus && editingState.value) editingState.value = false }
        .onPreviewKeyEvent { e ->
            // Back while editing: close the keyboard and return to D-pad navigation.
            if (e.key == androidx.compose.ui.input.key.Key.Back) {
                if (e.type == androidx.compose.ui.input.key.KeyEventType.KeyUp) stopEditing()
                true
            } else false
        }

    Box(
        modifier
            .focusRequester(outer)
            .onFocusChanged { focusedState.value = it.isFocused }
            .onPreviewKeyEvent { e ->
                val ok = !editingState.value && (e.key == androidx.compose.ui.input.key.Key.DirectionCenter ||
                    e.key == androidx.compose.ui.input.key.Key.Enter || e.key == androidx.compose.ui.input.key.Key.NumPadEnter)
                if (ok && e.type == androidx.compose.ui.input.key.KeyEventType.KeyUp) editingState.value = true
                ok
            }
            .focusable(),
    ) {
        if (secure) {
            androidx.compose.foundation.text.BasicSecureTextField(
                state = state, modifier = fieldMod, textStyle = style, cursorBrush = androidx.compose.ui.graphics.SolidColor(Amber),
                keyboardOptions = androidx.compose.foundation.text.KeyboardOptions(
                    autoCorrectEnabled = false, keyboardType = androidx.compose.ui.text.input.KeyboardType.Password,
                    imeAction = androidx.compose.ui.text.input.ImeAction.Done,
                ),
                onKeyboardAction = action, decorator = decorator,
            )
        } else {
            androidx.compose.foundation.text.BasicTextField(
                state = state, modifier = fieldMod, textStyle = style, cursorBrush = androidx.compose.ui.graphics.SolidColor(Amber),
                keyboardOptions = keyboardOptions, onKeyboardAction = action,
                lineLimits = androidx.compose.foundation.text.input.TextFieldLineLimits.SingleLine, decorator = decorator,
            )
        }
    }
}

/** Runs [block] and ignores failures: for best-effort calls such as focus requests and cleanup. */
inline fun quietly(block: () -> Unit) {
    try {
        block()
    } catch (e: Exception) {
        if (e is kotlinx.coroutines.CancellationException) throw e
    }
}
