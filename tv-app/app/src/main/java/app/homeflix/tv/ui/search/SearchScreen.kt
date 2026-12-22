package app.homeflix.tv.ui.search

import app.homeflix.tv.ui.common.quietly
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.input.TextFieldState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import androidx.lifecycle.ViewModel
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.tv.material3.MaterialTheme
import androidx.tv.material3.Text
import app.homeflix.tv.container
import app.homeflix.tv.data.HomeFlixRepository
import app.homeflix.tv.data.MediaCard
import app.homeflix.tv.ui.common.MediaCardView
import app.homeflix.tv.ui.common.TvTextField
import androidx.compose.runtime.snapshotFlow
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.flow.distinctUntilChanged
import app.homeflix.tv.ui.common.UiState
import app.homeflix.tv.ui.theme.Amber
import app.homeflix.tv.ui.theme.SurfaceDark
import app.homeflix.tv.ui.theme.TextDim
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

/** Holds the query field (so it survives opening a result) and debounced results. */
class SearchViewModel(private val repo: HomeFlixRepository) : ViewModel() {
    val query = TextFieldState()
    private val _results = MutableStateFlow<UiState<List<MediaCard>>?>(null)
    val results = _results.asStateFlow()

    init {
        viewModelScope.launch {
            snapshotFlow { query.text.toString() }.distinctUntilChanged().collectLatest { q ->
                if (q.isBlank()) { _results.value = null; return@collectLatest }
                delay(350) // debounce typing; collectLatest cancels the stale search
                _results.value = UiState.Loading
                _results.value = try {
                    UiState.Ready(repo.search(q.trim().take(100)).results)
                } catch (e: Exception) {
                    if (e is kotlinx.coroutines.CancellationException) throw e
                    UiState.Failed(e)
                }
            }
        }
    }
}

@Composable
fun SearchScreen(onOpen: (Int) -> Unit) {
    val repo = LocalContext.current.container.repository
    val vm: SearchViewModel = viewModel { SearchViewModel(repo) }
    val query = vm.query.text.toString()
    val results by vm.results.collectAsStateWithLifecycle()
    val fieldFocus = remember { FocusRequester() }
    val keyboard = LocalSoftwareKeyboardController.current

    Column(Modifier.fillMaxSize().padding(start = 48.dp, end = 48.dp, top = 32.dp)) {
        Text("Search", style = MaterialTheme.typography.headlineMedium)
        Spacer(Modifier.height(12.dp))
        // Focusing the field and pressing OK opens the TV's on-screen keyboard.
        TvTextField(
            state = vm.query,
            placeholder = "Titles or actors…",
            large = true,
            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
            onSubmit = { keyboard?.hide() },
            modifier = Modifier.width(640.dp).focusRequester(fieldFocus),
        )
        Spacer(Modifier.height(20.dp))
        when (val r = results) {
            null -> Text("Press OK to type. Results appear as you type.", color = TextDim)
            UiState.Loading -> Text("Searching…", color = TextDim)
            is UiState.Failed -> Text(r.error.message ?: "Search failed", color = TextDim)
            is UiState.Ready -> if (r.data.isEmpty()) {
                Text("No matches for \"$query\".", color = TextDim)
            } else {
                LazyVerticalGrid(
                    columns = GridCells.Adaptive(128.dp),
                    contentPadding = PaddingValues(vertical = 12.dp),
                    verticalArrangement = Arrangement.spacedBy(20.dp),
                    horizontalArrangement = Arrangement.spacedBy(16.dp),
                ) {
                    items(r.data, key = { it.id }) { card -> MediaCardView(card, onClick = { onOpen(card.id) }) }
                }
            }
        }
    }
    LaunchedEffect(Unit) { quietly { fieldFocus.requestFocus() } }
}
