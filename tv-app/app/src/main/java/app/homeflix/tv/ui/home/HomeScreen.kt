package app.homeflix.tv.ui.home

import app.homeflix.tv.ui.common.quietly
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.collectLatest
import androidx.compose.runtime.snapshotFlow
import androidx.compose.runtime.saveable.rememberSaveable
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
import androidx.tv.material3.MaterialTheme
import androidx.tv.material3.OutlinedButton
import androidx.tv.material3.Text
import app.homeflix.tv.container
import app.homeflix.tv.data.HomeFlixRepository
import app.homeflix.tv.data.HomeResponse
import app.homeflix.tv.data.MediaCard
import app.homeflix.tv.ui.common.BackdropLayer
import app.homeflix.tv.ui.common.ErrorPane
import app.homeflix.tv.ui.common.LoadingPane
import app.homeflix.tv.ui.common.MediaCardView
import app.homeflix.tv.ui.common.UiState
import app.homeflix.tv.ui.common.formatRuntime
import app.homeflix.tv.ui.theme.TextDim
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

class HomeViewModel(private val repo: HomeFlixRepository) : ViewModel() {
    private val _state = MutableStateFlow<UiState<HomeResponse>>(UiState.Loading)
    val state = _state.asStateFlow()

    init { load() }

    private var resumedOnce = false

    /** Called on every screen resume; reloads quietly after the first (e.g. back from the player). */
    fun onResume() {
        if (resumedOnce) load(quiet = true) else resumedOnce = true
    }

    /** [quiet]: refresh in the background (e.g. returning from the player) without a loading screen. */
    fun load(quiet: Boolean = false) {
        if (!quiet) _state.value = UiState.Loading
        viewModelScope.launch {
            try {
                _state.value = UiState.Ready(repo.home())
            } catch (e: Exception) {
                if (!quiet || _state.value !is UiState.Ready) _state.value = UiState.Failed(e)
            }
        }
    }
}

@Composable
fun HomeScreen(onOpen: (Int) -> Unit, onSearch: () -> Unit, onSettings: () -> Unit) {
    val repo = LocalContext.current.container.repository
    val vm: HomeViewModel = viewModel { HomeViewModel(repo) }
    val state by vm.state.collectAsStateWithLifecycle()

    // Refresh Continue Watching etc. whenever Home comes back to the foreground.
    LifecycleResumeEffect(Unit) {
        vm.onResume()
        onPauseOrDispose {}
    }

    when (val s = state) {
        UiState.Loading -> LoadingPane()
        is UiState.Failed -> ErrorPane(s.error, onRetry = { vm.load() }, onSettings = onSettings)
        is UiState.Ready -> HomeContent(s.data, onOpen, onSearch, onSettings)
    }
}

@Composable
private fun HomeContent(data: HomeResponse, onOpen: (Int) -> Unit, onSearch: () -> Unit, onSettings: () -> Unit) {
    // `focused` changes on every D-pad step but is never read during composition; the hero
    // (backdrop + text) follows it only after focus rests for 300 ms, so scrolling stays cheap.
    val initial = data.hero ?: data.rows.firstOrNull()?.items?.firstOrNull()
    val focused = remember { mutableStateOf(initial) }
    var hero by remember { mutableStateOf(initial) }
    LaunchedEffect(Unit) {
        snapshotFlow { focused.value }.collectLatest { card ->
            delay(300)
            hero = card
        }
    }
    val firstCard = remember { FocusRequester() }
    var initialFocusDone by rememberSaveable { mutableStateOf(false) }

    Box(Modifier.fillMaxSize()) {
        BackdropLayer(hero?.backdrop ?: hero?.still)
        Column(Modifier.fillMaxSize()) {
            Row(
                Modifier.fillMaxWidth().padding(start = 48.dp, end = 48.dp, top = 20.dp),
                horizontalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                Text("HomeFlix", style = MaterialTheme.typography.headlineSmall, color = MaterialTheme.colorScheme.primary)
                Spacer(Modifier.weight(1f))
                OutlinedButton(onClick = onSearch) { Text("Search") }
                OutlinedButton(onClick = onSettings) { Text("Settings") }
            }
            HeroInfo(hero, Modifier.padding(start = 48.dp, top = 12.dp).height(170.dp).width(560.dp))
            if (data.rows.isEmpty()) {
                Text(
                    "Your library is empty. Add movies to the server's media folder, then rescan from Settings.",
                    modifier = Modifier.padding(48.dp),
                    color = TextDim,
                )
            }
            LazyColumn(
                Modifier.fillMaxSize(),
                contentPadding = PaddingValues(bottom = 48.dp),
                verticalArrangement = Arrangement.spacedBy(20.dp),
            ) {
                itemsIndexed(data.rows, key = { _, row -> row.id }) { rowIndex, row ->
                    Column {
                        Text(
                            row.title,
                            style = MaterialTheme.typography.titleMedium,
                            modifier = Modifier.padding(start = 48.dp, bottom = 10.dp),
                        )
                        LazyRow(
                            contentPadding = PaddingValues(horizontal = 48.dp),
                            horizontalArrangement = Arrangement.spacedBy(16.dp),
                        ) {
                            itemsIndexed(row.items, key = { _, c -> "${row.id}-${c.id}" }) { index, card ->
                                MediaCardView(
                                    card,
                                    onClick = { onOpen(card.id) },
                                    onFocused = { focused.value = it },
                                    modifier = if (rowIndex == 0 && index == 0) Modifier.focusRequester(firstCard) else Modifier,
                                )
                            }
                        }
                    }
                }
            }
        }
    }
    LaunchedEffect(data) {
        if (!initialFocusDone && data.rows.isNotEmpty()) {
            quietly { firstCard.requestFocus() }
            initialFocusDone = true
        }
    }
}

@Composable
private fun HeroInfo(card: MediaCard?, modifier: Modifier = Modifier) {
    if (card == null) return
    Column(modifier) {
        Text(
            card.showTitle ?: card.title,
            style = MaterialTheme.typography.displaySmall,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
        Spacer(Modifier.height(6.dp))
        val meta = listOfNotNull(
            card.episodeCode?.let { "$it  ${card.title}" },
            card.year?.toString(),
            formatRuntime(card.runtimeMin),
            card.rating?.takeIf { it > 0 }?.let { "★ %.1f".format(it) },
            card.genres.take(3).joinToString(", ").ifEmpty { null },
        )
        Text(meta.joinToString("   ·   "), style = MaterialTheme.typography.bodyMedium, color = TextDim, maxLines = 1)
        Spacer(Modifier.height(10.dp))
        Text(
            card.overview.orEmpty(),
            style = MaterialTheme.typography.bodyMedium,
            maxLines = 4,
            overflow = TextOverflow.Ellipsis,
        )
    }
}
