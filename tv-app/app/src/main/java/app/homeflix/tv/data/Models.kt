package app.homeflix.tv.data

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

// DTOs for the HomeFlix server API (docs/api.md). JSON uses snake_case; the Json instance in
// [ApiFactory] maps it to these camelCase names. Unknown fields are ignored.

@Serializable
data class Progress(
    val positionS: Double = 0.0,
    val durationS: Double? = null,
    val watched: Boolean = false,
    val percent: Double = 0.0,
)

/** A poster card: movie, show or episode. */
@Serializable
data class MediaCard(
    val id: Int,
    val kind: String,
    val title: String,
    val year: Int? = null,
    val poster: String? = null,
    val backdrop: String? = null,
    val still: String? = null,
    val rating: Double? = null,
    val genres: List<String> = emptyList(),
    val overview: String? = null,
    val progress: Progress? = null,
    val season: Int? = null,
    val episode: Int? = null,
    val showId: Int? = null,
    val showTitle: String? = null,
    val upNext: Boolean = false,
    val runtimeMin: Int? = null,
) {
    val isEpisode get() = kind == "episode"
    val isShow get() = kind == "show"

    /** "S1 · E4" for episodes. */
    val episodeCode: String?
        get() = if (season != null && episode != null) "S$season · E$episode" else null
}

@Serializable
data class HomeRow(val id: String, val title: String, val items: List<MediaCard>)

@Serializable
data class HomeResponse(val hero: MediaCard? = null, val rows: List<HomeRow> = emptyList())

@Serializable
data class CastMember(val name: String, val character: String? = null, val photo: String? = null)

@Serializable
data class VideoInfo(
    val codec: String? = null,
    val profile: String? = null,
    val width: Int? = null,
    val height: Int? = null,
    val fps: Double? = null,
    val bitDepth: Int? = null,
    val hdr: String? = null,
)

@Serializable
data class AudioTrack(
    val order: Int,
    val codec: String? = null,
    val profile: String? = null,
    val channels: Int? = null,
    val layout: String? = null,
    val language: String? = null,
    val title: String? = null,
    @SerialName("default") val isDefault: Boolean = false,
)

@Serializable
data class SubtitleTrack(
    val id: Int,
    val source: String,
    val codec: String? = null,
    val language: String? = null,
    val title: String? = null,
    val forced: Boolean = false,
    @SerialName("default") val isDefault: Boolean = false,
    val isImage: Boolean = false,
)

@Serializable
data class MediaVersion(
    val fileId: Int,
    val label: String,
    val container: String? = null,
    val size: Long? = null,
    val durationS: Double? = null,
    val bitrate: Long? = null,
    val video: VideoInfo? = null,
    val audio: List<AudioTrack> = emptyList(),
    val subtitles: List<SubtitleTrack> = emptyList(),
)

@Serializable
data class SeasonSummary(
    val season: Int,
    val title: String? = null,
    val episodeCount: Int = 0,
    val watchedCount: Int = 0,
)

@Serializable
data class ItemDetails(
    val id: Int,
    val kind: String,
    val title: String,
    val year: Int? = null,
    val poster: String? = null,
    val backdrop: String? = null,
    val still: String? = null,
    val rating: Double? = null,
    val genres: List<String> = emptyList(),
    val overview: String? = null,
    val progress: Progress? = null,
    val tagline: String? = null,
    val runtimeMin: Int? = null,
    val releaseDate: String? = null,
    val cast: List<CastMember> = emptyList(),
    val versions: List<MediaVersion> = emptyList(),
    val season: Int? = null,
    val episode: Int? = null,
    val showId: Int? = null,
    val show: MediaCard? = null,
    val nextEpisodeId: Int? = null,
    val seasons: List<SeasonSummary> = emptyList(),
    val nextUp: MediaCard? = null,
)

@Serializable
data class SeasonEpisodes(val showId: Int, val season: Int, val episodes: List<MediaCard> = emptyList())

@Serializable
data class SearchResponse(val query: String = "", val results: List<MediaCard> = emptyList())

// ---------------------------------------------------------------- playback

@Serializable
data class VideoCodecCaps(
    val codec: String,
    val profiles: List<String>,
    val bitDepths: List<Int>,
    val maxLevel: Double?,
    val maxWidth: Int,
    val maxHeight: Int,
    val maxFps: Double,
    val hardware: Boolean = true,
)

/** What this device can play, sent with every playback request (built from MediaCodecList). */
@Serializable
data class ClientProfile(
    val device: String,
    val video: List<VideoCodecCaps>,
    val audioDecode: List<String>,
    val audioPassthrough: List<String>,
    val containers: List<String>,
    val hdr: List<String>,
    val dolbyVisionProfiles: List<Int>,
    val subtitleEmbedded: List<String>,
    val maxWidth: Int,
    val maxHeight: Int,
    val maxBitrate: Long? = null,
    val strictLevels: Boolean = false,
)

@Serializable
data class PlaybackRequest(
    val profile: ClientProfile,
    val audioOrder: Int? = null,
    val audioLanguage: String? = null,
    val subtitleId: Int? = null,
    val startPositionS: Double? = null,
)

@Serializable
data class AudioPlan(
    val order: Int? = null,
    val codec: String? = null,
    val channels: Int? = null,
    val language: String? = null,
    val action: String = "copy",
    val targetCodec: String? = null,
    val targetChannels: Int? = null,
)

@Serializable
data class SubtitlePlan(
    val id: Int? = null,
    val delivery: String = "none",
    val codec: String? = null,
    val streamOrder: Int? = null,
    val url: String? = null,
)

@Serializable
data class PlaybackDecision(
    val mode: String,
    val available: Boolean,
    val url: String? = null,
    val fileId: Int? = null,
    val itemId: Int? = null,
    val reason: String = "",
    val notes: List<String> = emptyList(),
    val audio: AudioPlan = AudioPlan(),
    val subtitle: SubtitlePlan = SubtitlePlan(),
    val startPositionS: Double = 0.0,
    val durationS: Double? = null,
    val container: String? = null,
)

@Serializable
data class ProgressReport(
    val itemId: Int,
    val positionS: Double,
    val durationS: Double,
    val fileId: Int? = null,
    val watched: Boolean? = null,
)

// ---------------------------------------------------------------- admin

@Serializable
data class Health(val name: String = "", val version: String = "", val status: String = "")

@Serializable
data class About(
    val name: String = "",
    val version: String = "",
    val tmdbAttribution: String = "",
    val tmdbUrl: String = "",
)

@Serializable
data class ScanStatus(val state: String = "", val phase: String? = null)

@Serializable
data class ScanStarted(val started: Boolean = false)

/** Which TMDB credentials the server has. The values themselves are never sent to clients. */
@Serializable
data class TmdbSettings(
    val accessTokenSet: Boolean = false,
    val apiKeySet: Boolean = false,
    /** "file", "env" (set on the server, not editable here) or "none". */
    val source: String = "none",
    val editable: Boolean = false,
)

/** New TMDB credentials; a null field keeps the server's current value. */
@Serializable
data class TmdbSettingsUpdate(val apiKey: String? = null, val accessToken: String? = null)

/** A folder the server scans (read-only). [type] is "auto", "movies" or "shows". */
@Serializable
data class MediaFolder(val path: String, val type: String = "auto", val reachable: Boolean = true)

@Serializable
data class MediaSettings(val roots: List<MediaFolder> = emptyList(), val scanStarted: Boolean = false)

@Serializable
data class MediaSettingsUpdate(val roots: List<MediaFolder>)
