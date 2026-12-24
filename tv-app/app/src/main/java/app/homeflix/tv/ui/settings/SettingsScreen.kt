package app.homeflix.tv.ui.settings

import app.homeflix.tv.ui.common.quietly
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.text.input.TextFieldState
import androidx.compose.foundation.text.input.clearText
import androidx.compose.foundation.text.input.rememberTextFieldState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.ViewModel
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.tv.material3.Button
import androidx.tv.material3.FilterChip
import androidx.tv.material3.MaterialTheme
import androidx.tv.material3.OutlinedButton
import androidx.tv.material3.Text
import app.homeflix.tv.AppContainer
import app.homeflix.tv.BuildConfig
import app.homeflix.tv.container
import app.homeflix.tv.data.About
import app.homeflix.tv.data.MediaFolder
import app.homeflix.tv.data.SubtitleSize
import app.homeflix.tv.data.TmdbSettings
import app.homeflix.tv.data.TmdbSettingsUpdate
import app.homeflix.tv.ui.common.TvTextField
import app.homeflix.tv.ui.theme.Amber
import app.homeflix.tv.ui.theme.TextDim
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.launch

private val FOLDER_TYPES = listOf("auto" to "Auto", "movies" to "Movies", "shows" to "TV shows")

/**
 * Settings: server address, the server's media folders and TMDB credentials (both stored on
 * the server), subtitle size, and About/TMDB attribution. Credentials are write-only: the
 * server only says whether each is set.
 */
class SettingsViewModel(private val c: AppContainer) : ViewModel() {
    val serverUrl = c.settings.serverUrl.stateIn(viewModelScope, SharingStarted.Eagerly, null)
    val subtitleSize = c.settings.subtitleSize.stateIn(viewModelScope, SharingStarted.Eagerly, SubtitleSize.MEDIUM)
    private val _status = MutableStateFlow<String?>(null)
    val status = _status.asStateFlow()
    private val _about = MutableStateFlow<About?>(null)
    val about = _about.asStateFlow()
    private val _folders = MutableStateFlow<List<MediaFolder>?>(null)
    val folders = _folders.asStateFlow()
    private val _folderStatus = MutableStateFlow<String?>(null)
    val folderStatus = _folderStatus.asStateFlow()
    private val _tmdb = MutableStateFlow<TmdbSettings?>(null)
    val tmdb = _tmdb.asStateFlow()
    private val _tmdbStatus = MutableStateFlow<String?>(null)
    val tmdbStatus = _tmdbStatus.asStateFlow()

    init { refreshServerInfo() }

    private fun refreshServerInfo() = viewModelScope.launch {
        _about.value = runCatching { c.repository.about() }.getOrNull()
        _folders.value = runCatching { c.repository.mediaSettings().roots }.getOrNull()
        _tmdb.value = runCatching { c.repository.tmdbSettings() }.getOrNull()
    }

    fun save(input: String) = viewModelScope.launch {
        if (input.isBlank()) return@launch
        _status.value = "Checking…"
        _status.value = try {
            val h = c.repository.testAndSave(input)
            refreshServerInfo()
            "Connected to ${h.name} ${h.version}."
        } catch (e: Exception) {
            e.message
        }
    }

    fun discover() = viewModelScope.launch {
        _status.value = "Searching the network…"
        val url = c.repository.rediscover()
        _status.value = if (url != null) "Found a server at $url." else "No server found. Enter its address below."
        if (url != null) refreshServerInfo()
    }

    fun rescan() = viewModelScope.launch {
        _status.value = "Scanning library…"
        _status.value = runScan()
    }

    /** Starts a scan (unless [alreadyStarted]) and waits for it; returns a status line. */
    private suspend fun runScan(alreadyStarted: Boolean = false): String? = try {
        val started = alreadyStarted || c.repository.startScan().started
        if (!started) "A scan is already running." else {
            var state = "running"
            while (state == "running") {
                delay(2000)
                state = c.repository.scanStatus().state
            }
            "Library scan finished."
        }
    } catch (e: Exception) {
        e.message
    }

    /** Sends the whole folder list; the server checks each folder and starts a rescan. */
    private fun updateFolders(roots: List<MediaFolder>, doing: String, onSaved: () -> Unit = {}) = viewModelScope.launch {
        _folderStatus.value = doing
        try {
            val r = c.repository.updateMediaFolders(roots)
            _folders.value = r.roots
            onSaved()
            _folderStatus.value = "Saved. Scanning library…"
            _folderStatus.value = runScan(alreadyStarted = r.scanStarted)
        } catch (e: Exception) {
            _folderStatus.value = e.message
        }
    }

    fun addFolder(path: String, type: String, onSaved: () -> Unit) {
        val p = path.trim()
        if (p.isEmpty()) return
        updateFolders(folders.value.orEmpty() + MediaFolder(p, type), "Checking $p on the server…", onSaved)
    }

    fun setFolderType(index: Int, type: String) {
        val list = folders.value ?: return
        updateFolders(list.mapIndexed { i, f -> if (i == index) f.copy(type = type) else f }, "Saving…")
    }

    fun removeFolder(index: Int) {
        val list = folders.value ?: return
        updateFolders(list.filterIndexed { i, _ -> i != index }, "Removing…")
    }

    /** Blank fields keep the server's current value; [onSaved] runs only on success. */
    fun saveTmdb(apiKey: String, token: String, onSaved: () -> Unit) = viewModelScope.launch {
        if (apiKey.isBlank() && token.isBlank()) {
            _tmdbStatus.value = "Type a new API key or access token first."
            return@launch
        }
        _tmdbStatus.value = "Checking with TMDB…"
        try {
            _tmdb.value = c.repository.updateTmdbSettings(
                TmdbSettingsUpdate(apiKey = apiKey.trim().ifBlank { null }, accessToken = token.trim().ifBlank { null }),
            )
            onSaved()
            _tmdbStatus.value = "Saved. It is used from the next scan; \"Rescan library\" runs one now."
        } catch (e: Exception) {
            _tmdbStatus.value = e.message
        }
    }

    fun setSubtitleSize(size: SubtitleSize) = viewModelScope.launch { c.settings.setSubtitleSize(size) }
    val autoplayNext = c.settings.autoplayNext.stateIn(viewModelScope, SharingStarted.Eagerly, true)
    val autoSubtitles = c.settings.autoSubtitles.stateIn(viewModelScope, SharingStarted.Eagerly, true)
    fun setAutoplayNext(on: Boolean) = viewModelScope.launch { c.settings.setAutoplayNext(on) }
    fun setAutoSubtitles(on: Boolean) = viewModelScope.launch { c.settings.setAutoSubtitles(on) }
}

@Composable
fun SettingsScreen(onBack: () -> Unit) {
    val container = LocalContext.current.container
    val vm: SettingsViewModel = viewModel { SettingsViewModel(container) }
    val url by vm.serverUrl.collectAsStateWithLifecycle()
    val status by vm.status.collectAsStateWithLifecycle()
    val about by vm.about.collectAsStateWithLifecycle()
    val size by vm.subtitleSize.collectAsStateWithLifecycle()
    val autoplay by vm.autoplayNext.collectAsStateWithLifecycle()
    val autoSubs by vm.autoSubtitles.collectAsStateWithLifecycle()
    val folders by vm.folders.collectAsStateWithLifecycle()
    val folderStatus by vm.folderStatus.collectAsStateWithLifecycle()
    val tmdb by vm.tmdb.collectAsStateWithLifecycle()
    val tmdbStatus by vm.tmdbStatus.collectAsStateWithLifecycle()
    val address = rememberTextFieldState()
    val newFolder = rememberTextFieldState()
    var newFolderType by remember { mutableStateOf("auto") }
    val apiKey = rememberTextFieldState()
    val token = rememberTextFieldState()
    val first = remember { FocusRequester() }

    LazyColumn(
        Modifier.fillMaxSize(),
        contentPadding = PaddingValues(48.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        item { Text("Settings", style = MaterialTheme.typography.headlineMedium) }

        // ---------------------------------------------------------------- server address
        item { Section("Server") }
        item { Text("Current: ${url ?: "not set (searching automatically)"}", color = TextDim) }
        item {
            Row(horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically) {
                Button(onClick = { vm.discover() }, modifier = Modifier.focusRequester(first)) { Text("Find server automatically") }
                OutlinedButton(onClick = { vm.rescan() }) { Text("Rescan library") }
            }
        }
        item {
            Row(horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically) {
                TvTextField(
                    state = address,
                    placeholder = "e.g. 192.168.1.50:8765",
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
                    onSubmit = { vm.save(address.text.toString()) },
                    modifier = Modifier.width(360.dp),
                )
                OutlinedButton(onClick = { vm.save(address.text.toString()) }) { Text("Save address") }
            }
        }
        status?.let { item { Text(it, color = Amber) } }

        // ---------------------------------------------------------------- media folders
        item { Section("Media folders") }
        item {
            Text(
                "Folders on the server that HomeFlix reads (it never changes your files). " +
                    "Use a full path such as D:/Movies, /mnt/media/Movies or \\\\192.168.1.20\\share.",
                color = TextDim,
            )
        }
        val list = folders
        if (list == null) {
            item { Text("Connect to a server to see its folders.", color = TextDim) }
        } else {
            if (list.isEmpty()) item { Text("No folders yet.", color = TextDim) }
            folderRows(list, vm)
        }
        item {
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.CenterVertically) {
                TvTextField(
                    state = newFolder,
                    placeholder = "Folder path on the server",
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
                    modifier = Modifier.width(360.dp),
                )
                FOLDER_TYPES.forEach { (value, label) ->
                    FilterChip(selected = newFolderType == value, onClick = { newFolderType = value }) { Text(label) }
                }
                OutlinedButton(onClick = {
                    vm.addFolder(newFolder.text.toString(), newFolderType) { newFolder.clearText() }
                }) { Text("Add folder") }
            }
        }
        folderStatus?.let { item { Text(it, color = Amber) } }

        // ---------------------------------------------------------------- TMDB credentials
        item { Section("TMDB credentials") }
        item {
            val t = tmdb
            Text(
                if (t == null) "Connect to a server to see its TMDB settings."
                else "API key: ${if (t.apiKeySet) "set" else "not set"} · Access token: ${if (t.accessTokenSet) "set" else "not set"}" +
                    if (t.source == "env") " (set by environment variables on the server; change them there)" else "",
                color = TextDim,
            )
        }
        if (tmdb?.editable == true) {
            item { Text("Leave a field empty to keep the current value. New values are checked with TMDB before saving.", color = TextDim) }
            item { SecretRow("API key (v3)", apiKey) }
            item { SecretRow("API read access token", token) }
            item {
                OutlinedButton(onClick = {
                    vm.saveTmdb(apiKey.text.toString(), token.text.toString()) {
                        apiKey.clearText()
                        token.clearText()
                    }
                }) { Text("Save TMDB credentials") }
            }
        }
        tmdbStatus?.let { item { Text(it, color = Amber) } }

        // ---------------------------------------------------------------- playback
        item { Section("Playback") }
        item {
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.CenterVertically) {
                Text("Subtitle size", modifier = Modifier.width(140.dp))
                SubtitleSize.entries.forEach { s ->
                    FilterChip(selected = s == size, onClick = { vm.setSubtitleSize(s) }) { Text(s.label) }
                }
            }
        }
        item { OnOffRow("Autoplay next episode", autoplay, vm::setAutoplayNext) }
        item { OnOffRow("Subtitles on automatically", autoSubs, vm::setAutoSubtitles) }

        // ---------------------------------------------------------------- about
        item { Section("About") }
        item {
            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Text("HomeFlix for Android TV ${BuildConfig.VERSION_NAME}")
                about?.let { Text("Server: ${it.name} ${it.version}", color = TextDim) }
                Spacer(Modifier.height(8.dp))
                Text("Movie and TV information and images are provided by TMDB.", style = MaterialTheme.typography.titleSmall)
                Text(
                    about?.tmdbAttribution?.ifBlank { null }
                        ?: "This product uses the TMDB API but is not endorsed or certified by TMDB.",
                    color = TextDim,
                )
                Text(about?.tmdbUrl?.ifBlank { null } ?: "https://www.themoviedb.org", color = TextDim)
            }
        }
    }
    LaunchedEffect(Unit) { quietly { first.requestFocus() } }
}

/** One row per configured folder: path, reachability, type chips, and a two-press Remove. */
private fun LazyListScope.folderRows(list: List<MediaFolder>, vm: SettingsViewModel) {
    list.forEachIndexed { index, f ->
        item(key = "folder-$index-${f.path}") {
            var confirm by remember { mutableStateOf(false) }
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.width(360.dp)) {
                    Text(f.path, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Text(
                        if (f.reachable) "Reachable" else "Not reachable right now",
                        color = if (f.reachable) TextDim else Amber,
                        style = MaterialTheme.typography.bodySmall,
                    )
                }
                FOLDER_TYPES.forEach { (value, label) ->
                    FilterChip(selected = f.type == value, onClick = { if (f.type != value) vm.setFolderType(index, value) }) { Text(label) }
                }
                OutlinedButton(
                    onClick = { if (confirm) vm.removeFolder(index) else confirm = true },
                    modifier = Modifier.onFocusChanged { if (!it.isFocused) confirm = false },
                ) { Text(if (confirm) "Press again to remove" else "Remove") }
            }
        }
    }
}

@Composable
private fun SecretRow(label: String, state: TextFieldState) {
    Row(horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(label, modifier = Modifier.width(220.dp))
        TvTextField(state = state, placeholder = "Enter new value", secure = true, modifier = Modifier.width(480.dp))
    }
}

@Composable
private fun Section(title: String) {
    Text(title, style = MaterialTheme.typography.titleLarge, color = MaterialTheme.colorScheme.primary, modifier = Modifier.padding(top = 12.dp))
}

@Composable
private fun OnOffRow(label: String, on: Boolean, onChange: (Boolean) -> Unit) {
    Row(horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(label, modifier = Modifier.width(260.dp))
        FilterChip(selected = on, onClick = { onChange(true) }) { Text("On") }
        FilterChip(selected = !on, onClick = { onChange(false) }) { Text("Off") }
    }
}
