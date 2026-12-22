package app.homeflix.tv.data

import kotlinx.serialization.ExperimentalSerializationApi
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonNamingStrategy
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory
import retrofit2.http.Body
import retrofit2.http.GET
import retrofit2.http.POST
import retrofit2.http.PUT
import retrofit2.http.Path
import retrofit2.http.Query

/** Retrofit description of the HomeFlix server API (see docs/api.md). */
interface HomeFlixApi {
    @GET("api/health") suspend fun health(): Health
    @GET("api/about") suspend fun about(): About
    @GET("api/home") suspend fun home(): HomeResponse
    @GET("api/items/{id}") suspend fun item(@Path("id") id: Int): ItemDetails
    @GET("api/shows/{id}/seasons/{n}") suspend fun season(@Path("id") showId: Int, @Path("n") season: Int): SeasonEpisodes
    @GET("api/search") suspend fun search(@Query("q") query: String): SearchResponse

    @POST("api/playback/item/{id}")
    suspend fun playItem(@Path("id") itemId: Int, @Body request: PlaybackRequest): PlaybackDecision

    @POST("api/playback/{fileId}")
    suspend fun playFile(@Path("fileId") fileId: Int, @Body request: PlaybackRequest): PlaybackDecision

    @POST("api/progress") suspend fun reportProgress(@Body report: ProgressReport)
    @POST("api/scan") suspend fun startScan(): ScanStarted
    @GET("api/scan/status") suspend fun scanStatus(): ScanStatus

    @GET("api/settings/tmdb") suspend fun tmdbSettings(): TmdbSettings
    @PUT("api/settings/tmdb") suspend fun updateTmdbSettings(@Body body: TmdbSettingsUpdate): TmdbSettings
    @GET("api/settings/media") suspend fun mediaSettings(): MediaSettings
    @PUT("api/settings/media") suspend fun updateMediaSettings(@Body body: MediaSettingsUpdate): MediaSettings
}

object ApiFactory {
    @OptIn(ExperimentalSerializationApi::class)
    val json = Json {
        ignoreUnknownKeys = true
        explicitNulls = false
        coerceInputValues = true
        namingStrategy = JsonNamingStrategy.SnakeCase
    }

    fun create(baseUrl: String, client: OkHttpClient): HomeFlixApi = Retrofit.Builder()
        .baseUrl(baseUrl.trimEnd('/') + "/")
        .client(client)
        .addConverterFactory(json.asConverterFactory("application/json".toMediaType()))
        .build()
        .create(HomeFlixApi::class.java)
}
