package app.homeflix.tv.ui.player

import app.homeflix.tv.ui.common.quietly
import android.app.Application
import android.graphics.Color as AColor
import android.view.ViewGroup
import androidx.activity.compose.BackHandler
import androidx.annotation.OptIn
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.focusable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onKeyEvent
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LifecycleEventEffect
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.media3.common.util.UnstableApi
import androidx.media3.ui.AspectRatioFrameLayout
import androidx.media3.ui.CaptionStyleCompat
import androidx.media3.ui.PlayerView
import androidx.tv.material3.Button
import androidx.tv.material3.ListItem
import androidx.tv.material3.MaterialTheme
import androidx.tv.material3.OutlinedButton
import androidx.tv.material3.Text
import app.homeflix.tv.container
import app.homeflix.tv.data.AudioTrack
import app.homeflix.tv.data.SubtitleSize
import app.homeflix.tv.data.SubtitleTrack
import app.homeflix.tv.ui.common.ErrorPane
import app.homeflix.tv.ui.common.formatTime
import app.homeflix.tv.ui.theme.Amber
import app.homeflix.tv.ui.theme.TextDim
import kotlinx.coroutines.delay
import java.util.Locale

private enum class Menu { NONE, AUDIO, SUBTITLES, SIZE }

private const val OVERLAY_TIMEOUT_MS = 5_000L

@OptIn(UnstableApi::class)
@Composable
fun PlayerScreen(
    itemId: Int,
    fileId: Int?,
    startS: Double?,
    onExit: () -> Unit,
    onPlayNext: (Int) -> Unit,
    onSettings: () -> Unit,
) {
    val context = LocalContext.current
    val app = context.applicationContext as Application
    val vm: PlayerViewModel = viewModel(key = "player-$itemId-$fileId-$startS") {
        PlayerViewModel(app, context.container, itemId, fileId, startS)
    }
    val ui by vm.ui.collectAsStateWithLifecycle()
    val subSize by vm.subtitleSize.collectAsStateWithLifecycle()

    var overlay by remember { mutableStateOf(false) }
    var menu by remember { mutableStateOf(Menu.NONE) }
    var lastInput by remember { mutableLongStateOf(System.currentTimeMillis()) }
    var seekHint by remember { mutableStateOf<Pair<String, Long>?>(null) }
    var lastMenu by remember { mutableStateOf(Menu.NONE) }
    val menuButtons = remember { Menu.entries.associateWith { FocusRequester() } }
    val rootFocus = remember { FocusRequester() }
    val barFocus = remember { FocusRequester() }

    fun poke() { lastInput = System.currentTimeMillis() }
    fun exit() { vm.reportProgress(); onExit() }

    // Pause and save progress when the app goes to the background (Home button, screensaver).
    LifecycleEventEffect(Lifecycle.Event.ON_STOP) { vm.player.pause(); vm.reportProgress() }

    fun onBack() {
        when {
            menu != Menu.NONE -> { menu = Menu.NONE; poke() }
            overlay -> overlay = false
            ui.phase is PlayerPhase.NextUp -> vm.cancelNextUp()
            else -> exit()
        }
    }
    // Back is handled in the key handler below (Compose would otherwise spend a Back press on
    // clearing focus); BackHandler stays as a fallback for other back sources.
    BackHandler { onBack() }

    // Auto-hide the overlay while playing.
    LaunchedEffect(overlay, menu, lastInput, ui.isPlaying) {
        if (overlay && menu == Menu.NONE && ui.isPlaying) {
            delay(OVERLAY_TIMEOUT_MS)
            overlay = false
        }
    }
    LaunchedEffect(overlay, menu) {
        if (overlay && menu == Menu.NONE) quietly {
            // Back from a track menu: return to the button that opened it.
            if (lastMenu != Menu.NONE) menuButtons.getValue(lastMenu).requestFocus() else barFocus.requestFocus()
            lastMenu = Menu.NONE
        }
        if (!overlay && menu == Menu.NONE) quietly { rootFocus.requestFocus() }
    }
    LaunchedEffect(seekHint) {
        if (seekHint != null) {
            delay(1500)
            seekHint = null
        }
    }
    LaunchedEffect(ui.toast) { if (ui.toast != null) { delay(4000); vm.showToast(null) } }
    LaunchedEffect(ui.phase) {
        when (val p = ui.phase) {
            is PlayerPhase.NextUp -> if (p.secondsLeft == 0) onPlayNext(p.nextId)
            PlayerPhase.Finished -> exit()
            else -> {}
        }
    }

    Box(
        Modifier
            .fillMaxSize()
            .background(Color.Black)
            .onPreviewKeyEvent { ev ->
                if (ev.key == Key.Back) {
                    if (ev.type == KeyEventType.KeyUp) onBack()
                    return@onPreviewKeyEvent true
                }
                if (ev.type != KeyEventType.KeyDown) return@onPreviewKeyEvent false
                poke()
                when (ev.key) {
                    Key.MediaPlayPause -> { vm.togglePlay(); overlay = true; true }
                    Key.MediaPlay -> { vm.player.play(); true }
                    Key.MediaPause -> { vm.player.pause(); overlay = true; true }
                    Key.MediaFastForward -> { vm.seekBy(10_000); seekHint = "+10 s" to System.nanoTime(); true }
                    Key.MediaRewind -> { vm.seekBy(-10_000); seekHint = "−10 s" to System.nanoTime(); true }
                    else -> false
                }
            }
            .focusRequester(rootFocus)
            .onKeyEvent { ev ->
                // Reached when the focused element didn't use the key: the overlay is hidden, or the
                // progress bar has focus (it only handles left/right). Buttons consume OK themselves.
                if (ev.type != KeyEventType.KeyDown || ui.phase != PlayerPhase.Playing) return@onKeyEvent false
                if (menu != Menu.NONE) return@onKeyEvent false
                when (ev.key) {
                    // OK always toggles play/pause, also while the controls are showing.
                    Key.DirectionCenter, Key.Enter, Key.NumPadEnter -> { vm.togglePlay(); overlay = true; true }
                    else -> if (overlay) false else when (ev.key) {
                        Key.DirectionLeft -> { vm.seekBy(-10_000); seekHint = "−10 s" to System.nanoTime(); true }
                        Key.DirectionRight -> { vm.seekBy(10_000); seekHint = "+10 s" to System.nanoTime(); true }
                        Key.DirectionUp, Key.DirectionDown, Key.Menu, Key.Info -> { overlay = true; true }
                        else -> false
                    }
                }
            }
            .focusable(),
    ) {
        AndroidView(
            factory = { ctx ->
                PlayerView(ctx).apply {
                    layoutParams = ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
                    useController = false
                    isFocusable = false
                    descendantFocusability = ViewGroup.FOCUS_BLOCK_DESCENDANTS
                    keepScreenOn = true
                    resizeMode = AspectRatioFrameLayout.RESIZE_MODE_FIT
                    setShutterBackgroundColor(AColor.BLACK)
                    subtitleView?.setStyle(
                        CaptionStyleCompat(
                            AColor.WHITE, AColor.TRANSPARENT, AColor.TRANSPARENT,
                            CaptionStyleCompat.EDGE_TYPE_OUTLINE, AColor.BLACK, null,
                        ),
                    )
                    player = vm.player
                }
            },
            update = { view -> view.subtitleView?.setFractionalTextSize(subSize.fraction) },
            onRelease = { view -> view.player = null },
            modifier = Modifier.fillMaxSize(),
        )

        when (val p = ui.phase) {
            PlayerPhase.Loading -> CenterText("Loading…")
            is PlayerPhase.Unavailable -> MessagePane(
                title = "Can't play this yet",
                body = p.reason + "\n\nFiles that need the server to convert them (for example 4K, or picture-based subtitles that have to be burned in) will play once transcoding is added.",
                onBack = { exit() },
            )
            is PlayerPhase.Failed -> Box(Modifier.fillMaxSize().background(Color.Black.copy(alpha = 0.85f))) {
                ErrorPane(p.error, onRetry = { vm.start() }, onSettings = onSettings, onBack = { exit() })
            }
            is PlayerPhase.NextUp -> NextUpCard(
                title = ui.details?.let { "Next episode" } ?: "Next",
                seconds = p.secondsLeft,
                onPlayNow = { onPlayNext(p.nextId) },
                onCancel = { vm.cancelNextUp() },
            )
            else -> if (ui.buffering && ui.phase == PlayerPhase.Playing) CenterText("Loading…")
        }

        seekHint?.let {
            Text(
                "${it.first}   ${formatTime(ui.positionS)} / ${formatTime(ui.durationS)}",
                modifier = Modifier.align(Alignment.TopCenter).padding(top = 32.dp)
                    .clip(RoundedCornerShape(8.dp)).background(Color.Black.copy(alpha = 0.7f))
                    .padding(horizontal = 16.dp, vertical = 8.dp),
                style = MaterialTheme.typography.titleMedium,
            )
        }

        if (overlay && ui.phase == PlayerPhase.Playing) {
            ControlsOverlay(
                ui = ui,
                barFocus = barFocus,
                onSeek = { delta -> vm.seekBy(delta); poke() },
                onTogglePlay = { vm.togglePlay(); poke() },
                onMenu = { menu = it; lastMenu = it; poke() },
                menuButtons = menuButtons,
                modifier = Modifier.align(Alignment.BottomCenter),
            )
        }

        if (menu != Menu.NONE) {
            val version = vm.currentVersion()
            TrackMenu(
                menu = menu,
                audio = version?.audio.orEmpty(),
                subtitles = version?.subtitles.orEmpty(),
                currentAudio = ui.decision?.audio?.order,
                currentSub = ui.decision?.subtitle?.id,
                currentSize = subSize,
                onAudio = { vm.changeTracks(it, ui.decision?.subtitle?.id); menu = Menu.NONE },
                onSub = { vm.changeTracks(null, it); menu = Menu.NONE },
                onSize = { vm.setSubtitleSize(it); menu = Menu.NONE },
                modifier = Modifier.align(Alignment.CenterEnd),
            )
        }

        ui.toast?.let {
            Text(
                it,
                modifier = Modifier.align(Alignment.TopCenter).padding(top = 80.dp).width(720.dp)
                    .clip(RoundedCornerShape(8.dp)).background(Color(0xE0202533))
                    .padding(horizontal = 20.dp, vertical = 12.dp),
                style = MaterialTheme.typography.bodyMedium,
            )
        }
    }

    LaunchedEffect(Unit) { quietly { rootFocus.requestFocus() } }
}

@Composable
private fun CenterText(text: String) {
    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
        Text(
            text,
            modifier = Modifier.clip(RoundedCornerShape(8.dp)).background(Color.Black.copy(alpha = 0.6f)).padding(16.dp),
            style = MaterialTheme.typography.titleMedium,
        )
    }
}

@Composable
private fun MessagePane(title: String, body: String, onBack: () -> Unit) {
    val focus = remember { FocusRequester() }
    Column(
        Modifier.fillMaxSize().background(Color.Black.copy(alpha = 0.9f)).padding(64.dp),
        verticalArrangement = Arrangement.Center,
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Text(title, style = MaterialTheme.typography.headlineMedium)
        Spacer(Modifier.height(12.dp))
        Text(body, style = MaterialTheme.typography.bodyLarge, color = TextDim, modifier = Modifier.width(640.dp))
        Spacer(Modifier.height(24.dp))
        Button(onClick = onBack, modifier = Modifier.focusRequester(focus)) { Text("Back") }
    }
    LaunchedEffect(Unit) { quietly { focus.requestFocus() } }
}

@Composable
private fun ControlsOverlay(
    ui: PlayerUi,
    barFocus: FocusRequester,
    onSeek: (Long) -> Unit,
    onTogglePlay: () -> Unit,
    onMenu: (Menu) -> Unit,
    menuButtons: Map<Menu, FocusRequester>,
    modifier: Modifier = Modifier,
) {
    val d = ui.details
    Column(
        modifier.fillMaxWidth()
            .background(Brush.verticalGradient(listOf(Color.Transparent, Color.Black.copy(alpha = 0.92f))))
            .padding(start = 48.dp, end = 48.dp, top = 64.dp, bottom = 28.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                if (d?.kind == "episode" && d.show != null) {
                    Text("${d.show.title} · S${d.season} · E${d.episode}", style = MaterialTheme.typography.bodyMedium, color = TextDim)
                }
                Text(d?.title.orEmpty(), style = MaterialTheme.typography.headlineSmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            val mode = ui.decision?.mode
            if (mode != null && mode != "direct") {
                Text(
                    if (mode == "transcode") "Transcoding" else "Remuxing",
                    modifier = Modifier.clip(RoundedCornerShape(6.dp)).background(Amber).padding(horizontal = 10.dp, vertical = 4.dp),
                    color = Color.Black,
                    style = MaterialTheme.typography.labelMedium,
                )
            }
        }
        Spacer(Modifier.height(14.dp))
        SeekBar(ui.positionS, ui.durationS, barFocus, onSeek)
        Spacer(Modifier.height(6.dp))
        Row {
            Text(formatTime(ui.positionS), style = MaterialTheme.typography.bodySmall)
            Spacer(Modifier.weight(1f))
            Text("−" + formatTime((ui.durationS - ui.positionS).coerceAtLeast(0.0)), style = MaterialTheme.typography.bodySmall)
        }
        Spacer(Modifier.height(12.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            Button(onClick = onTogglePlay) { Text(if (ui.isPlaying) "Pause" else "Play") }
            OutlinedButton(onClick = { onSeek(-10_000) }) { Text("−10 s") }
            OutlinedButton(onClick = { onSeek(10_000) }) { Text("+10 s") }
            OutlinedButton(onClick = { onMenu(Menu.AUDIO) }, modifier = Modifier.focusRequester(menuButtons.getValue(Menu.AUDIO))) { Text("Audio") }
            OutlinedButton(onClick = { onMenu(Menu.SUBTITLES) }, modifier = Modifier.focusRequester(menuButtons.getValue(Menu.SUBTITLES))) { Text("Subtitles") }
            OutlinedButton(onClick = { onMenu(Menu.SIZE) }, modifier = Modifier.focusRequester(menuButtons.getValue(Menu.SIZE))) { Text("Subtitle size") }
        }
    }
}

/** Focusable progress bar: D-pad left/right seeks 10 s. */
@Composable
private fun SeekBar(position: Double, duration: Double, focus: FocusRequester, onSeek: (Long) -> Unit) {
    var focused by remember { mutableStateOf(false) }
    val fraction = if (duration > 0) (position / duration).toFloat().coerceIn(0f, 1f) else 0f
    Box(
        Modifier
            .fillMaxWidth()
            .height(if (focused) 10.dp else 6.dp)
            .clip(RoundedCornerShape(5.dp))
            .background(Color.White.copy(alpha = 0.25f))
            .then(if (focused) Modifier.border(1.dp, Amber, RoundedCornerShape(5.dp)) else Modifier)
            .focusRequester(focus)
            .onFocusChanged { focused = it.isFocused }
            .onKeyEvent { ev ->
                if (ev.type != KeyEventType.KeyDown) return@onKeyEvent false
                when (ev.key) {
                    Key.DirectionLeft -> { onSeek(-10_000); true }
                    Key.DirectionRight -> { onSeek(10_000); true }
                    else -> false
                }
            }
            .focusable(),
    ) {
        Box(Modifier.fillMaxWidth(fraction).fillMaxHeight().background(Amber))
    }
}

@Composable
private fun TrackMenu(
    menu: Menu,
    audio: List<AudioTrack>,
    subtitles: List<SubtitleTrack>,
    currentAudio: Int?,
    currentSub: Int?,
    currentSize: SubtitleSize,
    onAudio: (Int) -> Unit,
    onSub: (Int?) -> Unit,
    onSize: (SubtitleSize) -> Unit,
    modifier: Modifier = Modifier,
) {
    val first = remember { FocusRequester() }
    val audioLabels = remember(audio) { numberDuplicates(audio.map { it.order to (audioLabel(it) to it.isDefault) }) }
    val subLabels = remember(subtitles) { numberDuplicates(subtitles.map { it.id to (subtitleLabel(it) to it.isDefault) }) }
    Column(
        modifier.fillMaxHeight().width(420.dp).background(Color(0xF0121622)).padding(24.dp),
    ) {
        Text(
            when (menu) { Menu.AUDIO -> "Audio"; Menu.SUBTITLES -> "Subtitles"; else -> "Subtitle size" },
            style = MaterialTheme.typography.titleLarge,
        )
        Spacer(Modifier.height(12.dp))
        LazyColumn(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            when (menu) {
                Menu.AUDIO -> items(audio, key = { it.order }) { a ->
                    MenuRow(audioLabels.getValue(a.order), a.order == currentAudio, { onAudio(a.order) },
                        if (a.order == (currentAudio ?: audio.firstOrNull()?.order)) Modifier.focusRequester(first) else Modifier)
                }
                Menu.SUBTITLES -> {
                    item(key = "off") { MenuRow("Off", currentSub == null, { onSub(null) }, if (currentSub == null) Modifier.focusRequester(first) else Modifier) }
                    items(subtitles, key = { it.id }) { s ->
                        MenuRow(subLabels.getValue(s.id), s.id == currentSub, { onSub(s.id) }, if (s.id == currentSub) Modifier.focusRequester(first) else Modifier)
                    }
                }
                Menu.SIZE -> items(SubtitleSize.entries.toList(), key = { it.name }) { size ->
                    MenuRow(size.label, size == currentSize, { onSize(size) }, if (size == currentSize) Modifier.focusRequester(first) else Modifier)
                }
                Menu.NONE -> {}
            }
        }
    }
    LaunchedEffect(menu) { delay(50); quietly { first.requestFocus() } }
}

@Composable
private fun MenuRow(label: String, selected: Boolean, onClick: () -> Unit, modifier: Modifier) {
    ListItem(
        selected = selected,
        onClick = onClick,
        headlineContent = { Text(label, maxLines = 2, overflow = TextOverflow.Ellipsis) },
        trailingContent = { if (selected) Text("✓", color = Amber) },
        modifier = modifier,
    )
}

/**
 * Files often carry two tracks with the same language and codec and no title (e.g. full and
 * SDH English). Number such duplicates and mark the file's default so they can be told apart.
 */
private fun <K> numberDuplicates(tracks: List<Pair<K, Pair<String, Boolean>>>): Map<K, String> {
    val counts = tracks.groupingBy { it.second.first }.eachCount()
    val seen = mutableMapOf<String, Int>()
    return tracks.associate { (key, v) ->
        val (label, isDefault) = v
        val n = if ((counts[label] ?: 0) > 1) " (${seen.merge(label, 1, Int::plus)})" else ""
        key to label + n + if (isDefault) " · Default" else ""
    }
}

private fun languageName(code: String?): String? {
    if (code.isNullOrBlank() || code == "und") return null
    val name = Locale.forLanguageTag(code).getDisplayLanguage(Locale.ENGLISH)
    return name.ifBlank { code }.takeIf { it != code || code.length > 3 } ?: code
}

private fun audioLabel(a: AudioTrack): String {
    val channels = when (a.channels) { 1 -> "Mono"; 2 -> "Stereo"; 6 -> "5.1"; 8 -> "7.1"; null -> null; else -> "${a.channels} ch" }
    return listOfNotNull(
        languageName(a.language) ?: "Track ${a.order + 1}",
        a.codec?.uppercase(),
        channels,
        a.title?.takeIf { it.isNotBlank() },
    ).joinToString(" · ")
}

private fun subtitleLabel(s: SubtitleTrack): String {
    val codec = when (s.codec) {
        "subrip", "srt" -> "SRT"; "ass", "ssa" -> "ASS"; "hdmv_pgs_subtitle" -> "PGS"; "dvd_subtitle" -> "VobSub"
        "webvtt" -> "VTT"; "mov_text" -> "Text"; else -> s.codec?.uppercase()
    }
    return listOfNotNull(
        languageName(s.language) ?: "Unknown",
        codec,
        if (s.forced) "Forced" else null,
        if (s.source == "sidecar") "External" else null,
        s.title?.takeIf { it.isNotBlank() },
    ).joinToString(" · ")
}

@Composable
private fun NextUpCard(title: String, seconds: Int, onPlayNow: () -> Unit, onCancel: () -> Unit) {
    val focus = remember { FocusRequester() }
    Box(Modifier.fillMaxSize().padding(48.dp), contentAlignment = Alignment.BottomEnd) {
        Column(
            Modifier.clip(RoundedCornerShape(12.dp)).background(Color(0xF0121622)).padding(24.dp).width(380.dp),
        ) {
            Text(title, style = MaterialTheme.typography.titleLarge)
            Text("Starts in $seconds s", style = MaterialTheme.typography.bodyMedium, color = TextDim)
            Spacer(Modifier.height(16.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                Button(onClick = onPlayNow, modifier = Modifier.focusRequester(focus)) { Text("Play now") }
                OutlinedButton(onClick = onCancel) { Text("Cancel") }
            }
        }
    }
    LaunchedEffect(Unit) { quietly { focus.requestFocus() } }
}
