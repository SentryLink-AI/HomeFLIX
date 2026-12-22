package app.homeflix.tv

import android.app.Application
import android.content.Context
import app.homeflix.tv.data.HomeFlixRepository
import app.homeflix.tv.data.ServerDiscovery
import app.homeflix.tv.data.SettingsStore
import app.homeflix.tv.device.DeviceCapabilities
import coil3.ImageLoader
import coil3.PlatformContext
import coil3.SingletonImageLoader
import coil3.disk.DiskCache
import coil3.memory.MemoryCache
import coil3.network.okhttp.OkHttpNetworkFetcherFactory
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.Dispatchers
import okhttp3.OkHttpClient
import okio.Path.Companion.toOkioPath
import java.util.concurrent.TimeUnit

/** Manual dependency container: one instance per process. */
class AppContainer(context: Context) {
    val appScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    val httpClient: OkHttpClient = OkHttpClient.Builder()
        .connectTimeout(4, TimeUnit.SECONDS)
        .readTimeout(30, TimeUnit.SECONDS)
        .build()

    val settings = SettingsStore(context)
    val repository = HomeFlixRepository(settings, ServerDiscovery(context), httpClient)

    /** Built once: MediaCodecList queries are slow-ish and the answer doesn't change. */
    val clientProfile by lazy { DeviceCapabilities.build(context) }
}

class HomeFlixApp : Application(), SingletonImageLoader.Factory {
    lateinit var container: AppContainer
        private set

    override fun onCreate() {
        super.onCreate()
        container = AppContainer(this)
    }

    /**
     * Images are small server-resized WebPs; keep the memory cache modest because the onn has
     * 1.5 GB of RAM shared with the Google TV launcher (app heap limit 128 MB).
     */
    override fun newImageLoader(context: PlatformContext): ImageLoader = ImageLoader.Builder(context)
        .memoryCache { MemoryCache.Builder().maxSizePercent(context, 0.15).build() }
        .diskCache {
            DiskCache.Builder()
                .directory(context.cacheDir.resolve("images").toOkioPath())
                .maxSizeBytes(64L * 1024 * 1024)
                .build()
        }
        .components { add(OkHttpNetworkFetcherFactory(callFactory = { container.httpClient })) }
        .build()
}

val Context.container: AppContainer get() = (applicationContext as HomeFlixApp).container
