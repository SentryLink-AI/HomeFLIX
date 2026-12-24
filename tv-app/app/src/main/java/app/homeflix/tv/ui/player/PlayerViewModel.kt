package app.homeflix.tv.ui.player

import app.homeflix.tv.ui.common.quietly
import android.app.Application
import androidx.annotation.OptIn
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.MimeTypes
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.common.TrackSelectionOverride
import androidx.media3.common.Tracks
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.DefaultLoadControl
import androidx.media3.exoplayer.ExoPlayer
import app.homeflix.tv.AppContainer
import app.homeflix.tv.data.AppError
import app.homeflix.tv.data.ItemDetails
import app.homeflix.tv.data.MediaVersion
import app.homeflix.tv.data.PlaybackDecision
import app.homeflix.tv.data.PlaybackRequest
import app.homeflix.tv.data.ProgressReport
import app.homeflix.tv.data.SubtitleSize
import app.homeflix.tv.data.SubtitleTrack
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

/** What the player screen shows besides the video. */
sealed interface PlayerPhase {
    data object Loading : PlayerPhase
    data object Playing : PlayerPhase
    /** Server said this file can't be played as-is yet (e.g. needs transcoding). */
    data class Unavailable(val reason: String) : PlayerPhase
    data class Failed(val error: Throwable) : PlayerPhase
    /** Episode ended with a next one: [autoplay] starts it now, otherwise the screen offers it. */
    data class NextUp(val nextId: Int, val autoplay: Boolean) : PlayerPhase
    data object Finished : PlayerPhase
}

data class PlayerUi(
    val phase: PlayerPhase = PlayerPhase.Loading,
    val details: ItemDetails? = null,
    val decision: PlaybackDecision? = null,
    val isPlaying: Boolean = false,
    val buffering: Boolean = true,
    val positionS: Double = 0.0,
    val durationS: Double = 0.0,
    /** Transient message, e.g. "Subtitles need transcoding, not available yet". */
    val toast: String? = null,
    /** Neighbouring episodes (null for movies, or at the start/end of a show). */
    val previousEpisodeId: Int? = null,
    val nextEpisodeId: Int? = null,
)

/**
 * Owns the ExoPlayer instance for one title. Asks the server how to play (with this device's
 * capability profile), starts at the server's resume point, reports progress every 10 s and on
 * pause/stop, and re-requests playback when an audio/subtitle change needs it.
 */
@OptIn(UnstableApi::class)
class PlayerViewModel(
    app: Application,
    private val container: AppContainer,
    private val itemId: Int,
    private val requestedFileId: Int?,
    private val requestedStartS: Double?,
) : AndroidViewModel(app) {

    private val repo = container.repository
    private val _ui = MutableStateFlow(PlayerUi())
    val ui = _ui.asStateFlow()
    val subtitleSize = container.settings.subtitleSize.stateIn(viewModelScope, SharingStarted.Eagerly, SubtitleSize.MEDIUM)
    val autoplayNext = container.settings.autoplayNext.stateIn(viewModelScope, SharingStarted.Eagerly, true)
    /** Cancel was pressed on the "Next episode" buttons: don't start the next one by itself. */
    private var autoplayCancelled = false

    val player: ExoPlayer = ExoPlayer.Builder(app)
        .setLoadControl(
            // Heap limit is 128 MB on the onn: cap the buffer by size, not only by time.
            DefaultLoadControl.Builder()
                .setBufferDurationsMs(15_000, 40_000, 1_500, 3_000)
                .setTargetBufferBytes(48 * 1024 * 1024)
                .setPrioritizeTimeOverSizeThresholds(false)
                .build(),
        )
        .setSeekBackIncrementMs(10_000)
        .setSeekForwardIncrementMs(10_000)
        .build()

    private var tracksApplied = false
    private var progressJob: Job? = null
    private var lastReportedS = -1.0

    private val listener = object : Player.Listener {
        override fun onIsPlayingChanged(isPlaying: Boolean) {
            _ui.update { it.copy(isPlaying = isPlaying) }
            if (!isPlaying) reportProgress()
        }

        override fun onPlaybackStateChanged(state: Int) {
            _ui.update { it.copy(buffering = state == Player.STATE_BUFFERING) }
            if (state == Player.STATE_ENDED) onEnded()
        }

        override fun onTracksChanged(tracks: Tracks) {
            if (!tracksApplied && !tracks.isEmpty) {
                tracksApplied = true
                _ui.value.decision?.let { applyTrackSelection(it, tracks) }
            }
        }

        override fun onPlayerError(error: PlaybackException) {
            reportProgress()
            _ui.update { it.copy(phase = PlayerPhase.Failed(PlaybackFailure(error))) }
        }
    }

    init {
        player.addListener(listener)
        start()
    }

    /** Loads details and the playback decision, then starts playing. */
    fun start() {
        _ui.update { it.copy(phase = PlayerPhase.Loading, toast = null) }
        viewModelScope.launch {
            try {
                val details = repo.item(itemId)
                _ui.update { it.copy(details = details, nextEpisodeId = details.nextEpisodeId) }
                launch { findNeighbours(details) }
                val req = PlaybackRequest(profile = container.clientProfile, startPositionS = requestedStartS)
                var decision = if (requestedFileId != null) repo.playFile(requestedFileId, req) else repo.playItem(itemId, req)
                if (decision.available && decision.subtitle.delivery == "none") decision = withAutoSubtitle(details, decision, req)
                if (!decision.available || decision.url == null) {
                    _ui.update { it.copy(phase = PlayerPhase.Unavailable(decision.reason), decision = decision) }
                    return@launch
                }
                load(decision, (decision.startPositionS * 1000).toLong())
            } catch (e: Exception) {
                _ui.update { it.copy(phase = PlayerPhase.Failed(e)) }
            }
        }
    }

    /**
     * Subtitles on by default: asks the server again with the best text track for this file.
     * Keeps the plain decision if no track fits or the subtitle would force a transcode.
     */
    private suspend fun withAutoSubtitle(details: ItemDetails, decision: PlaybackDecision, req: PlaybackRequest): PlaybackDecision {
        if (!container.settings.autoSubtitles.first()) return decision
        val fileId = decision.fileId ?: return decision
        val version = details.versions.firstOrNull { it.fileId == fileId } ?: return decision
        val pick = pickSubtitle(version.subtitles, container.settings.subtitleLanguage.first()) ?: return decision
        return try {
            val withSub = repo.playFile(fileId, req.copy(subtitleId = pick.id, audioOrder = decision.audio.order))
            val ok = withSub.available && withSub.url != null && (withSub.mode != "transcode" || decision.mode == "transcode")
            if (ok) withSub else decision
        } catch (e: Exception) {
            decision
        }
    }

    /** Previous episode from the season list (or the end of the season before); next from the server. */
    private suspend fun findNeighbours(d: ItemDetails) {
        val showId = d.showId ?: d.show?.id ?: return
        val season = d.season ?: return
        if (d.kind != "episode") return
        quietly {
            val eps = repo.season(showId, season).episodes.sortedBy { it.episode ?: 0 }
            val i = eps.indexOfFirst { it.id == d.id }
            var prev = if (i > 0) eps[i - 1].id else null
            val next = d.nextEpisodeId ?: eps.getOrNull(i + 1)?.takeIf { i >= 0 }?.id
            if (prev == null && i == 0) {
                val earlier = repo.item(showId).seasons.map { it.season }.filter { it in 1 until season }.maxOrNull()
                if (earlier != null) prev = repo.season(showId, earlier).episodes.maxByOrNull { it.episode ?: 0 }?.id
            }
            _ui.update { it.copy(previousEpisodeId = prev, nextEpisodeId = next) }
        }
    }

    private fun load(decision: PlaybackDecision, startMs: Long) {
        val uri = repo.absolute(decision.url) ?: return
        val builder = MediaItem.Builder().setUri(uri).setMediaId("${decision.fileId}")
        val sub = decision.subtitle
        if (sub.delivery == "sidecar" && sub.url != null) {
            builder.setSubtitleConfigurations(
                listOf(
                    MediaItem.SubtitleConfiguration.Builder(android.net.Uri.parse(repo.absolute(sub.url)))
                        .setMimeType(MimeTypes.TEXT_VTT)
                        .setId("sidecar-${sub.id}")
                        .setSelectionFlags(C.SELECTION_FLAG_DEFAULT)
                        .build(),
                ),
            )
        }
        tracksApplied = false
        _ui.update { it.copy(decision = decision, phase = PlayerPhase.Playing, durationS = decision.durationS ?: 0.0) }
        player.setMediaItem(builder.build(), startMs)
        player.prepare()
        player.playWhenReady = true
        startProgressLoop()
    }

    /** Selects the server-chosen audio stream and the requested subtitle inside ExoPlayer. */
    private fun applyTrackSelection(decision: PlaybackDecision, tracks: Tracks) {
        val params = player.trackSelectionParameters.buildUpon()
        val audioGroups = tracks.groups.filter { it.type == C.TRACK_TYPE_AUDIO }
        decision.audio.order?.let { order -> audioGroups.getOrNull(order) }?.let {
            params.setOverrideForType(TrackSelectionOverride(it.mediaTrackGroup, 0))
        }
        val textGroups = tracks.groups.filter { it.type == C.TRACK_TYPE_TEXT }
        val sub = decision.subtitle
        when (sub.delivery) {
            "embedded" -> {
                // Sideloaded tracks are appended after the file's own, so stream_order indexes the file's text tracks.
                val group = sub.streamOrder?.let { textGroups.filterNot { g -> g.getTrackFormat(0).id?.startsWith("sidecar") == true }.getOrNull(it) }
                if (group != null) {
                    params.setTrackTypeDisabled(C.TRACK_TYPE_TEXT, false)
                    params.setOverrideForType(TrackSelectionOverride(group.mediaTrackGroup, 0))
                } else {
                    params.setTrackTypeDisabled(C.TRACK_TYPE_TEXT, true)
                }
            }
            "sidecar" -> {
                val group = textGroups.firstOrNull { g -> (0 until g.length).any { i -> g.getTrackFormat(i).id?.contains("sidecar") == true } }
                params.setTrackTypeDisabled(C.TRACK_TYPE_TEXT, false)
                if (group != null) params.setOverrideForType(TrackSelectionOverride(group.mediaTrackGroup, 0))
            }
            else -> params.setTrackTypeDisabled(C.TRACK_TYPE_TEXT, true)
        }
        player.trackSelectionParameters = params.build()
    }

    /** The version (file) currently playing, for the audio/subtitle menus. */
    fun currentVersion(): MediaVersion? {
        val d = _ui.value.details ?: return null
        val fileId = _ui.value.decision?.fileId
        return d.versions.firstOrNull { it.fileId == fileId } ?: d.versions.firstOrNull()
    }

    /** Audio or subtitle change: ask the server again at the current position. */
    fun changeTracks(audioOrder: Int?, subtitleId: Int?) {
        val current = _ui.value.decision ?: return
        val fileId = current.fileId ?: return
        val positionS = player.currentPosition / 1000.0
        viewModelScope.launch {
            try {
                val req = PlaybackRequest(
                    profile = container.clientProfile,
                    audioOrder = audioOrder ?: current.audio.order,
                    subtitleId = subtitleId,
                    startPositionS = positionS,
                )
                val next = repo.playFile(fileId, req)
                if (!next.available || next.url == null) {
                    showToast("Not available yet: ${next.reason}")
                    return@launch
                }
                val sameStream = next.url == current.url && next.mode == current.mode &&
                    next.subtitle.delivery != "sidecar" && current.subtitle.delivery != "sidecar"
                if (sameStream) {
                    // Same file and play mode: switch tracks in place, no reload.
                    _ui.update { it.copy(decision = next) }
                    applyTrackSelection(next, player.currentTracks)
                } else {
                    load(next, player.currentPosition)
                }
            } catch (e: Exception) {
                showToast(e.message ?: "Couldn't change tracks")
            }
        }
    }

    /** Remembers the language of a subtitle picked by hand, so later titles start with it. */
    fun rememberSubtitle(subtitleId: Int?) {
        val sub = currentVersion()?.subtitles?.firstOrNull { it.id == subtitleId } ?: return
        val lang = languageName(sub.language) ?: return
        viewModelScope.launch { container.settings.setSubtitleLanguage(lang) }
    }

    fun setSubtitleSize(size: SubtitleSize) {
        viewModelScope.launch { container.settings.setSubtitleSize(size) }
    }

    fun togglePlay() {
        if (player.playbackState == Player.STATE_ENDED) player.seekTo(0)
        player.playWhenReady = !player.playWhenReady
    }

    fun seekBy(deltaMs: Long) {
        val dur = player.duration.takeIf { it != C.TIME_UNSET } ?: Long.MAX_VALUE
        player.seekTo((player.currentPosition + deltaMs).coerceIn(0, dur))
        tick()
    }

    fun showToast(msg: String?) = _ui.update { it.copy(toast = msg) }

    fun tick() {
        val dur = player.duration.takeIf { it != C.TIME_UNSET }?.div(1000.0) ?: _ui.value.durationS
        _ui.update { it.copy(positionS = player.currentPosition / 1000.0, durationS = dur) }
    }

    private fun startProgressLoop() {
        progressJob?.cancel()
        progressJob = viewModelScope.launch {
            var n = 0
            while (isActive) {
                delay(500)
                tick()
                if (++n % 20 == 0 && player.isPlaying) reportProgress()
            }
        }
    }

    /** Sends the position to the server (fire-and-forget, survives leaving the screen). */
    fun reportProgress(ended: Boolean = false) {
        val decision = _ui.value.decision ?: return
        if (!decision.available) return
        val durMs = player.duration
        if (durMs == C.TIME_UNSET || durMs <= 0) return
        val pos = if (ended) durMs / 1000.0 else player.currentPosition / 1000.0
        if (!ended && kotlin.math.abs(pos - lastReportedS) < 1.0) return
        lastReportedS = pos
        val report = ProgressReport(itemId = itemId, positionS = pos, durationS = durMs / 1000.0, fileId = decision.fileId)
        container.appScope.launch { quietly { repo.reportProgress(report) } }
    }

    private fun onEnded() {
        reportProgress(ended = true)
        val next = _ui.value.nextEpisodeId
        if (next == null) {
            _ui.update { it.copy(phase = PlayerPhase.Finished) }
            return
        }
        if (autoplayCancelled) {
            _ui.update { it.copy(phase = PlayerPhase.Finished) }
            return
        }
        // The countdown ran on the "Next episode" button during the last seconds.
        _ui.update { it.copy(phase = PlayerPhase.NextUp(next, autoplay = autoplayNext.value)) }
    }

    /** Cancel on the "Next episode" buttons. After the end, leaves the player. */
    fun cancelAutoplay() {
        autoplayCancelled = true
        if (_ui.value.phase is PlayerPhase.NextUp) _ui.update { it.copy(phase = PlayerPhase.Finished) }
    }

    override fun onCleared() {
        reportProgress()
        player.removeListener(listener)
        player.release()
    }
}

/**
 * The subtitle to turn on by itself: text tracks only (picture subtitles need a transcode).
 * Order: the language picked last time, the file's default track, an external .srt next to the
 * file, English, then any full (non-forced) track.
 */
internal fun pickSubtitle(subs: List<SubtitleTrack>, preferredLanguage: String?): SubtitleTrack? {
    val text = subs.filter { !it.isImage }
    val full = text.filter { !it.forced }.ifEmpty { text }
    fun lang(s: SubtitleTrack) = languageName(s.language)
    return full.firstOrNull { preferredLanguage != null && lang(it) == preferredLanguage && it.isDefault }
        ?: full.firstOrNull { preferredLanguage != null && lang(it) == preferredLanguage }
        ?: full.firstOrNull { it.isDefault }
        ?: full.firstOrNull { it.source == "sidecar" }
        ?: full.firstOrNull { lang(it) == "English" }
        ?: full.firstOrNull()
}

/** Wraps a player error with a plain-language message. */
class PlaybackFailure(val error: PlaybackException) : Exception(
    when (error.errorCode) {
        PlaybackException.ERROR_CODE_IO_NETWORK_CONNECTION_FAILED,
        PlaybackException.ERROR_CODE_IO_NETWORK_CONNECTION_TIMEOUT -> "Lost the connection to the server while playing."
        PlaybackException.ERROR_CODE_IO_BAD_HTTP_STATUS -> "The server couldn't stream this file (is the media drive connected?)."
        PlaybackException.ERROR_CODE_DECODER_INIT_FAILED,
        PlaybackException.ERROR_CODE_DECODER_QUERY_FAILED,
        PlaybackException.ERROR_CODE_DECODING_FORMAT_UNSUPPORTED,
        PlaybackException.ERROR_CODE_DECODING_FORMAT_EXCEEDS_CAPABILITIES -> "This TV can't decode this file's video or audio."
        PlaybackException.ERROR_CODE_PARSING_CONTAINER_MALFORMED,
        PlaybackException.ERROR_CODE_PARSING_CONTAINER_UNSUPPORTED -> "The file seems damaged or uses an unsupported format."
        PlaybackException.ERROR_CODE_AUDIO_TRACK_INIT_FAILED -> "The audio output couldn't start (HDMI/soundbar)."
        else -> "Playback failed."
    } + " (${error.errorCodeName})",
)

internal fun AppError.isConnection() = this is AppError.Unreachable || this is AppError.NoServer
