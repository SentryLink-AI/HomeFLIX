package app.homeflix.tv.ui.details

import app.homeflix.tv.ui.common.quietly
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.ViewModel
import androidx.lifecycle.compose.LifecycleResumeEffect
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.tv.material3.Button
import androidx.tv.material3.FilterChip
import androidx.tv.material3.MaterialTheme
import androidx.tv.material3.OutlinedButton
import androidx.tv.material3.Text
import app.homeflix.tv.container
import app.homeflix.tv.data.HomeFlixRepository
import app.homeflix.tv.data.ItemDetails
import app.homeflix.tv.data.MediaCard
import app.homeflix.tv.data.SeasonEpisodes
import app.homeflix.tv.ui.common.BackdropLayer
import app.homeflix.tv.ui.common.ErrorPane
import app.homeflix.tv.ui.common.LoadingPane
import app.homeflix.tv.ui.common.MediaCardView
import app.homeflix.tv.ui.common.UiState
import app.homeflix.tv.ui.common.formatRuntime
import app.homeflix.tv.ui.common.formatTime
import app.homeflix.tv.ui.theme.TextDim
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

class DetailsViewModel(private val repo: HomeFlixRepository, private val itemId: Int) : ViewModel() {
    private val _state = MutableStateFlow<UiState<ItemDetails>>(UiState.Loading)
    val state = _state.asStateFlow()
    private val _episodes = MutableStateFlow<UiState<SeasonEpisodes>?>(null)
    val episodes = _episodes.asStateFlow()
    private val _season = MutableStateFlow<Int?>(null)
    val season = _season.asStateFlow()

    init { load() }

    private var resumedOnce = false

    /** Called on every screen resume; reloads quietly after the first (e.g. back from the player). */
    fun onResume() {
        if (resumedOnce) load(quiet = true) else resumedOnce = true
    }

    fun load(quiet: Boolean = false) {
        if (!quiet) _state.value = UiState.Loading
        viewModelScope.launch {
            try {
                val d = repo.item(itemId)
                _state.value = UiState.Ready(d)
                if (d.kind == "show") {
                    val s = _season.value ?: d.nextUp?.season ?: d.seasons.firstOrNull()?.season
                    if (s != null) selectSeason(s, quiet)
                }
            } catch (e: Exception) {
                if (!quiet || _state.value !is UiState.Ready) _state.value = UiState.Failed(e)
            }
        }
    }

    fun selectSeason(season: Int, quiet: Boolean = false) {
        _season.value = season
        if (!quiet) _episodes.value = UiState.Loading
        viewModelScope.launch {
            _episodes.value = try {
                UiState.Ready(repo.season(itemId, season))
            } catch (e: Exception) {
                UiState.Failed(e)
            }
        }
    }
}

@Composable
fun DetailsScreen(
    itemId: Int,
    onOpen: (Int) -> Unit,
    onPlay: (itemId: Int, fileId: Int?, startS: Double?) -> Unit,
    onSettings: () -> Unit,
) {
    val repo = LocalContext.current.container.repository
    val vm: DetailsViewModel = viewModel(key = "details-$itemId") { DetailsViewModel(repo, itemId) }
    val state by vm.state.collectAsStateWithLifecycle()

    LifecycleResumeEffect(Unit) {
        vm.onResume() // progress may have changed after watching
        onPauseOrDispose {}
    }

    when (val s = state) {
        UiState.Loading -> LoadingPane()
        is UiState.Failed -> ErrorPane(s.error, onRetry = { vm.load() }, onSettings = onSettings)
        is UiState.Ready -> DetailsContent(s.data, vm, onOpen, onPlay)
    }
}

@Composable
private fun DetailsContent(
    d: ItemDetails,
    vm: DetailsViewModel,
    onOpen: (Int) -> Unit,
    onPlay: (itemId: Int, fileId: Int?, startS: Double?) -> Unit,
) {
    val primary = remember { FocusRequester() }
    Box(Modifier.fillMaxSize()) {
        BackdropLayer(d.backdrop ?: d.still ?: d.show?.backdrop)
        LazyColumn(
            Modifier.fillMaxSize(),
            contentPadding = PaddingValues(start = 48.dp, end = 48.dp, top = 40.dp, bottom = 48.dp),
            verticalArrangement = Arrangement.spacedBy(18.dp),
        ) {
            item { Header(d) }
            item { ActionButtons(d, primary, onOpen, onPlay) }
            if (d.kind == "show") {
                item { SeasonSection(d, vm, onPlay) }
            }
            if (d.cast.isNotEmpty()) {
                item {
                    Text(
                        "Cast: " + d.cast.take(8).joinToString(", ") { it.name },
                        style = MaterialTheme.typography.bodySmall,
                        color = TextDim,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.width(720.dp),
                    )
                }
            }
        }
    }
    LaunchedEffect(d.id) { quietly { primary.requestFocus() } }
}

@Composable
private fun Header(d: ItemDetails) {
    Column(Modifier.width(640.dp)) {
        if (d.kind == "episode" && d.show != null) {
            Text(d.show.title, style = MaterialTheme.typography.titleLarge, color = MaterialTheme.colorScheme.primary)
            Text("Season ${d.season} · Episode ${d.episode}", style = MaterialTheme.typography.bodyMedium, color = TextDim)
            Spacer(Modifier.height(4.dp))
        }
        Text(d.title, style = MaterialTheme.typography.displaySmall, maxLines = 2, overflow = TextOverflow.Ellipsis)
        Spacer(Modifier.height(8.dp))
        val version = d.versions.firstOrNull()
        val meta = listOfNotNull(
            d.year?.toString(),
            formatRuntime(d.runtimeMin),
            d.rating?.takeIf { it > 0 }?.let { "★ %.1f".format(it) },
            d.genres.take(3).joinToString(", ").ifEmpty { null },
            version?.label,
        )
        Text(meta.joinToString("   ·   "), style = MaterialTheme.typography.bodyMedium, color = TextDim)
        d.tagline?.takeIf { it.isNotBlank() }?.let {
            Spacer(Modifier.height(8.dp))
            Text(it, style = MaterialTheme.typography.titleSmall)
        }
        Spacer(Modifier.height(8.dp))
        Text(d.overview.orEmpty(), style = MaterialTheme.typography.bodyMedium, maxLines = 5, overflow = TextOverflow.Ellipsis)
        if (d.versions.size > 1) {
            Spacer(Modifier.height(6.dp))
            Text("${d.versions.size} versions: " + d.versions.joinToString(" | ") { it.label }, style = MaterialTheme.typography.bodySmall, color = TextDim)
        }
    }
}

@Composable
private fun ActionButtons(
    d: ItemDetails,
    primary: FocusRequester,
    onOpen: (Int) -> Unit,
    onPlay: (itemId: Int, fileId: Int?, startS: Double?) -> Unit,
) {
    Row(horizontalArrangement = Arrangement.spacedBy(14.dp)) {
        when (d.kind) {
            "show" -> {
                val next = d.nextUp
                if (next != null) {
                    val p = next.progress
                    val resuming = p != null && p.positionS > 30 && !p.watched
                    Button(onClick = { onPlay(next.id, null, null) }, modifier = Modifier.focusRequester(primary)) {
                        Text((if (resuming) "Resume " else "Play ") + (next.episodeCode ?: ""))
                    }
                    if (resuming) OutlinedButton(onClick = { onPlay(next.id, null, 0.0) }) { Text("Restart episode") }
                } else {
                    Text("No episodes available.", color = TextDim)
                }
            }
            else -> {
                if (d.versions.isEmpty()) {
                    Text("No playable file for this title.", color = TextDim)
                } else {
                    val p = d.progress
                    val resuming = p != null && p.positionS > 30 && !p.watched
                    if (resuming) {
                        Button(onClick = { onPlay(d.id, null, null) }, modifier = Modifier.focusRequester(primary)) {
                            Text("Resume from ${formatTime(p.positionS)}")
                        }
                        OutlinedButton(onClick = { onPlay(d.id, null, 0.0) }) { Text("Restart") }
                    } else {
                        Button(onClick = { onPlay(d.id, null, 0.0) }, modifier = Modifier.focusRequester(primary)) {
                            Text(if (p?.watched == true) "Play again" else "Play")
                        }
                    }
                    if (d.kind == "episode" && d.show != null) {
                        OutlinedButton(onClick = { onOpen(d.show.id) }) { Text("All episodes") }
                    }
                }
            }
        }
    }
}

@Composable
private fun SeasonSection(d: ItemDetails, vm: DetailsViewModel, onPlay: (itemId: Int, fileId: Int?, startS: Double?) -> Unit) {
    val selected by vm.season.collectAsStateWithLifecycle()
    val episodes by vm.episodes.collectAsStateWithLifecycle()
    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        if (d.seasons.size > 1) {
            LazyRow(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                items(d.seasons, key = { it.season }) { s ->
                    FilterChip(selected = s.season == selected, onClick = { vm.selectSeason(s.season) }) {
                        Text("${s.title ?: "Season ${s.season}"}  (${s.watchedCount}/${s.episodeCount})")
                    }
                }
            }
        } else if (d.seasons.size == 1) {
            val s = d.seasons.first()
            Text("${s.title ?: "Season ${s.season}"} · ${s.episodeCount} episodes", style = MaterialTheme.typography.titleMedium)
        }
        when (val e = episodes) {
            null, UiState.Loading -> Text("Loading episodes…", color = TextDim)
            is UiState.Failed -> Text("Couldn't load episodes: ${e.error.message}", color = TextDim)
            is UiState.Ready -> LazyRow(
                horizontalArrangement = Arrangement.spacedBy(16.dp),
                contentPadding = PaddingValues(vertical = 8.dp),
            ) {
                items(e.data.episodes, key = { it.id }) { ep ->
                    EpisodeTile(ep, onClick = { onPlay(ep.id, null, null) })
                }
            }
        }
    }
}

@Composable
private fun EpisodeTile(ep: MediaCard, onClick: () -> Unit) {
    Column(Modifier.width(240.dp)) {
        MediaCardView(ep.copy(showTitle = null), onClick = onClick)
        val meta = listOfNotNull(formatRuntime(ep.runtimeMin), if (ep.progress?.watched == true) "Watched" else null)
        if (meta.isNotEmpty()) Text(meta.joinToString(" · "), style = MaterialTheme.typography.bodySmall, color = TextDim)
    }
}
