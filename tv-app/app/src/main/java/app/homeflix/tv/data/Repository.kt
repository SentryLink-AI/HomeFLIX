package app.homeflix.tv.data

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.OkHttpClient
import retrofit2.HttpException
import java.io.IOException

/** Errors the UI shows as distinct, plain-language states. */
sealed class AppError(message: String) : Exception(message) {
    /** No server address saved and discovery found nothing. */
    class NoServer : AppError("No HomeFlix server was found on your network.")
    /** The server address is known but didn't answer. */
    class Unreachable(val url: String) : AppError("Can't reach the HomeFlix server at $url.")
    /** The server is too busy (e.g. transcode limit reached). */
    class Busy(detail: String) : AppError(detail.ifBlank { "The server is busy right now. Try again in a minute." })
    class NotFound(detail: String) : AppError(detail.ifBlank { "That title is no longer in the library." })
    class Server(val code: Int, detail: String) : AppError(detail.ifBlank { "The server returned an error ($code)." })
}

/**
 * Single entry point to the HomeFlix server. Resolves the server address (saved setting, else
 * NSD discovery), keeps one Retrofit instance per address, and turns failures into [AppError]s.
 */
class HomeFlixRepository(
    private val settings: SettingsStore,
    private val discovery: ServerDiscovery,
    private val client: OkHttpClient,
) {
    private val mutex = Mutex()
    private var cached: Pair<String, HomeFlixApi>? = null
    private val _baseUrl = MutableStateFlow<String?>(null)

    /** Current server base URL ("http://ip:port"), used to build image and stream URLs. */
    val baseUrl: StateFlow<String?> = _baseUrl.asStateFlow()

    private suspend fun api(): Pair<String, HomeFlixApi> = mutex.withLock {
        var url = settings.currentServerUrl()
        if (url == null) {
            url = discovery.discover() ?: throw AppError.NoServer()
            settings.setServerUrl(url)
            url = settings.currentServerUrl()!!
        }
        cached?.takeIf { it.first == url }?.let { return it }
        return (url to ApiFactory.create(url, client)).also { cached = it; _baseUrl.value = url }
    }

    private var lastRediscovery = 0L

    /**
     * Runs [block] against the API, translating network/HTTP failures. If the saved address
     * stops answering (e.g. the server got a new IP from the router), looks for the server on
     * the LAN once and retries there.
     */
    private suspend fun <T> call(block: suspend HomeFlixApi.() -> T): T {
        val (url, api) = api()
        return try {
            attempt(url, api, block)
        } catch (e: AppError.Unreachable) {
            if (findMovedServer(url) == null) throw e
            val (newUrl, newApi) = api()
            attempt(newUrl, newApi, block)
        }
    }

    /** Discovery after a connection failure, at most every 30 s. Returns the new address, if any. */
    private suspend fun findMovedServer(oldUrl: String): String? {
        val now = System.currentTimeMillis()
        if (now - lastRediscovery < 30_000) return null
        lastRediscovery = now
        val found = discovery.discover() ?: return null
        if (found.trimEnd('/') == oldUrl.trimEnd('/')) return null
        settings.setServerUrl(found)
        return found
    }

    private suspend fun <T> attempt(url: String, api: HomeFlixApi, block: suspend HomeFlixApi.() -> T): T {
        try {
            return api.block()
        } catch (e: HttpException) {
            val detail = e.response()?.errorBody()?.string()?.let(::parseDetail).orEmpty()
            throw when (e.code()) {
                404 -> AppError.NotFound(detail)
                429, 503 -> AppError.Busy(detail)
                else -> AppError.Server(e.code(), detail)
            }
        } catch (e: IOException) {
            throw AppError.Unreachable(url)
        }
    }

    private fun parseDetail(body: String): String = runCatching {
        ApiFactory.json.parseToJsonElement(body).jsonObject["detail"]?.jsonPrimitive?.content
    }.getOrNull() ?: ""

    /** Absolute URL for a server-relative path such as `/api/images/poster-x.webp`. */
    fun absolute(path: String?): String? {
        if (path == null) return null
        if (path.startsWith("http")) return path
        val base = _baseUrl.value ?: return null
        return base.trimEnd('/') + path
    }

    suspend fun ensureConnected(): String = api().first

    suspend fun home() = call { home() }
    suspend fun item(id: Int) = call { item(id) }
    suspend fun season(showId: Int, season: Int) = call { season(showId, season) }
    suspend fun search(q: String) = call { search(q) }
    suspend fun about() = call { about() }
    suspend fun startScan() = call { startScan() }
    suspend fun scanStatus() = call { scanStatus() }
    suspend fun tmdbSettings() = call { tmdbSettings() }
    suspend fun updateTmdbSettings(body: TmdbSettingsUpdate) = call { updateTmdbSettings(body) }
    suspend fun mediaSettings() = call { mediaSettings() }
    suspend fun updateMediaFolders(roots: List<MediaFolder>) = call { updateMediaSettings(MediaSettingsUpdate(roots)) }
    suspend fun playItem(itemId: Int, req: PlaybackRequest) = call { playItem(itemId, req) }
    suspend fun playFile(fileId: Int, req: PlaybackRequest) = call { playFile(fileId, req) }
    suspend fun reportProgress(report: ProgressReport) = call { reportProgress(report) }

    /** Saves a new server address after checking that a HomeFlix server answers there. */
    suspend fun testAndSave(input: String): Health {
        val url = SettingsStore.normalizeServerUrl(input)
        val health = try {
            ApiFactory.create(url, client).health()
        } catch (e: Exception) {
            throw AppError.Unreachable(url)
        }
        settings.setServerUrl(url)
        return health
    }

    /** Runs NSD discovery and saves the result. */
    suspend fun rediscover(): String? = discovery.discover()?.also { settings.setServerUrl(it) }
}
