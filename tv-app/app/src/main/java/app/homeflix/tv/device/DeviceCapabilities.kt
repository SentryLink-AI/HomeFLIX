package app.homeflix.tv.device

import android.content.Context
import android.hardware.display.DisplayManager
import android.media.MediaCodecInfo
import android.media.MediaCodecInfo.CodecProfileLevel as PL
import android.media.MediaCodecList
import android.os.Build
import android.view.Display
import androidx.annotation.OptIn
import androidx.media3.common.AudioAttributes
import androidx.media3.common.C
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.audio.AudioCapabilities
import app.homeflix.tv.data.ClientProfile
import app.homeflix.tv.data.VideoCodecCaps
import kotlin.math.max

/**
 * Builds the [ClientProfile] the server uses for its direct/remux/transcode decision, from what
 * this device actually reports (MediaCodecList, the display's HDR modes, HDMI audio passthrough).
 * Nothing about the onn is hardcoded.
 */
object DeviceCapabilities {

    private val VIDEO_MIMES = mapOf(
        "video/avc" to "h264",
        "video/hevc" to "hevc",
        "video/x-vnd.on2.vp9" to "vp9",
        "video/av01" to "av1",
        "video/x-vnd.on2.vp8" to "vp8",
        "video/mpeg2" to "mpeg2video",
        "video/mp4v-es" to "mpeg4",
    )

    private val AUDIO_MIMES = mapOf(
        "audio/mp4a-latm" to listOf("aac"),
        "audio/mpeg" to listOf("mp3"),
        "audio/mpeg-L2" to listOf("mp2"),
        "audio/flac" to listOf("flac"),
        "audio/opus" to listOf("opus"),
        "audio/vorbis" to listOf("vorbis"),
        "audio/ac3" to listOf("ac3"),
        "audio/eac3" to listOf("eac3"),
        "audio/vnd.dts" to listOf("dts"),
        "audio/true-hd" to listOf("truehd"),
        "audio/raw" to listOf("pcm_s16le", "pcm_s24le"),
    )

    /** ffprobe names of embedded subtitle formats Media3 renders from MKV/MP4 itself. */
    private val EMBEDDED_SUBTITLES = listOf(
        "subrip", "ass", "ssa", "webvtt", "mov_text", "hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle",
    )

    private val AVC_LEVELS = linkedMapOf(
        PL.AVCLevel1 to 1.0, PL.AVCLevel1b to 1.0, PL.AVCLevel11 to 1.1, PL.AVCLevel12 to 1.2, PL.AVCLevel13 to 1.3,
        PL.AVCLevel2 to 2.0, PL.AVCLevel21 to 2.1, PL.AVCLevel22 to 2.2, PL.AVCLevel3 to 3.0, PL.AVCLevel31 to 3.1,
        PL.AVCLevel32 to 3.2, PL.AVCLevel4 to 4.0, PL.AVCLevel41 to 4.1, PL.AVCLevel42 to 4.2, PL.AVCLevel5 to 5.0,
        PL.AVCLevel51 to 5.1, PL.AVCLevel52 to 5.2, PL.AVCLevel6 to 6.0, PL.AVCLevel61 to 6.1, PL.AVCLevel62 to 6.2,
    )

    // HEVC level constants come in (main tier, high tier) pairs, in this order.
    private val HEVC_LEVELS = listOf(1.0, 2.0, 2.1, 3.0, 3.1, 4.0, 4.1, 5.0, 5.1, 5.2, 6.0, 6.1, 6.2)

    fun build(context: Context): ClientProfile {
        val (maxW, maxH) = displayMaxSize(context)
        val video = videoCaps(maxW, maxH)
        return ClientProfile(
            device = "${Build.MANUFACTURER} ${Build.MODEL}".trim(),
            video = video,
            audioDecode = audioDecoders(),
            audioPassthrough = passthrough(context),
            containers = listOf("mkv", "mp4", "m4v", "webm", "ts", "mov"),
            hdr = hdrTypes(context),
            dolbyVisionProfiles = dolbyVisionProfiles(),
            subtitleEmbedded = EMBEDDED_SUBTITLES,
            maxWidth = maxW,
            maxHeight = maxH,
        )
    }

    private fun decoders(): List<MediaCodecInfo> =
        MediaCodecList(MediaCodecList.REGULAR_CODECS).codecInfos.filter { !it.isEncoder }

    private fun isHardware(info: MediaCodecInfo): Boolean =
        if (Build.VERSION.SDK_INT >= 29) info.isHardwareAccelerated && !info.isAlias
        else !info.name.startsWith("OMX.google.") && !info.name.startsWith("c2.android.")

    private fun videoCaps(displayW: Int, displayH: Int): List<VideoCodecCaps> {
        val result = mutableListOf<VideoCodecCaps>()
        for ((mime, codec) in VIDEO_MIMES) {
            val infos = decoders().filter { isHardware(it) && it.supportedTypes.any { t -> t.equals(mime, true) } }
            if (infos.isEmpty()) continue
            val profiles = linkedSetOf<String>()
            val depths = sortedSetOf<Int>()
            var level: Double? = null
            var maxW = 0
            var maxH = 0
            var fps = 0.0
            for (info in infos) {
                val caps = info.getCapabilitiesForType(mime)
                for (pl in caps.profileLevels) {
                    profileName(codec, pl.profile)?.let { (name, depth) -> profiles += name; depths += depth }
                    levelValue(codec, pl.level)?.let { level = max(level ?: 0.0, it) }
                }
                val vc = caps.videoCapabilities ?: continue
                // Prefer the largest standard size the decoder really accepts (block-count limits
                // make the advertised width/height ranges misleading).
                val size = listOf(3840 to 2160, 2560 to 1440, 1920 to 1088, 1920 to 1080, 1280 to 720)
                    .firstOrNull { (w, h) -> vc.isSizeSupported(w, h) } ?: (vc.supportedWidths.upper to vc.supportedHeights.upper)
                if (size.first * size.second > maxW * maxH) { maxW = size.first; maxH = size.second }
                val rate = runCatching { vc.getSupportedFrameRatesFor(size.first, size.second).upper }.getOrNull()
                    ?: vc.supportedFrameRates.upper.toDouble()
                fps = max(fps, rate)
            }
            if (depths.isEmpty()) depths += 8
            result += VideoCodecCaps(
                codec = codec,
                profiles = profiles.toList(),
                bitDepths = depths.toList(),
                maxLevel = level,
                maxWidth = maxW,
                maxHeight = maxH,
                maxFps = fps,
                hardware = true,
            )
        }
        return result
    }

    /** Media profile constant → (server profile name, bit depth). */
    private fun profileName(codec: String, profile: Int): Pair<String, Int>? = when (codec) {
        "h264" -> when (profile) {
            PL.AVCProfileBaseline, PL.AVCProfileConstrainedBaseline -> "baseline" to 8
            PL.AVCProfileMain -> "main" to 8
            PL.AVCProfileHigh, PL.AVCProfileConstrainedHigh -> "high" to 8
            PL.AVCProfileHigh10 -> "high10" to 10
            PL.AVCProfileHigh422 -> "high422" to 10
            PL.AVCProfileHigh444 -> "high444" to 10
            else -> null
        }
        "hevc" -> when (profile) {
            PL.HEVCProfileMain -> "main" to 8
            PL.HEVCProfileMain10, PL.HEVCProfileMain10HDR10, PL.HEVCProfileMain10HDR10Plus -> "main10" to 10
            else -> null
        }
        "vp9" -> when (profile) {
            PL.VP9Profile0 -> "0" to 8
            PL.VP9Profile1 -> "1" to 8
            PL.VP9Profile2, PL.VP9Profile2HDR, PL.VP9Profile2HDR10Plus -> "2" to 10
            PL.VP9Profile3, PL.VP9Profile3HDR, PL.VP9Profile3HDR10Plus -> "3" to 10
            else -> null
        }
        "av1" -> when (profile) {
            PL.AV1ProfileMain8 -> "main" to 8
            PL.AV1ProfileMain10, PL.AV1ProfileMain10HDR10, PL.AV1ProfileMain10HDR10Plus -> "main" to 10
            else -> null
        }
        else -> null
    }

    private fun levelValue(codec: String, level: Int): Double? = when (codec) {
        "h264" -> AVC_LEVELS[level]
        "hevc" -> if (level > 0) HEVC_LEVELS.getOrNull(Integer.numberOfTrailingZeros(level) / 2) else null
        else -> null
    }

    private fun audioDecoders(): List<String> {
        val all = decoders().flatMap { it.supportedTypes.toList() }.map { it.lowercase() }.toSet()
        return AUDIO_MIMES.filterKeys { it.lowercase() in all }.values.flatten().distinct()
    }

    @OptIn(UnstableApi::class)
    private fun passthrough(context: Context): List<String> {
        val caps = AudioCapabilities.getCapabilities(context, AudioAttributes.DEFAULT, null, emptyList())
        return buildList {
            if (caps.supportsEncoding(C.ENCODING_AC3)) add("ac3")
            if (caps.supportsEncoding(C.ENCODING_E_AC3) || caps.supportsEncoding(C.ENCODING_E_AC3_JOC)) add("eac3")
            if (caps.supportsEncoding(C.ENCODING_DTS) || caps.supportsEncoding(C.ENCODING_DTS_HD)) add("dts")
            if (caps.supportsEncoding(C.ENCODING_DOLBY_TRUEHD)) add("truehd")
        }
    }

    private fun display(context: Context): Display? =
        (context.getSystemService(Context.DISPLAY_SERVICE) as DisplayManager).getDisplay(Display.DEFAULT_DISPLAY)

    /** Largest output mode of the display (the onn outputs at most 1080p). */
    private fun displayMaxSize(context: Context): Pair<Int, Int> {
        val modes = display(context)?.supportedModes.orEmpty()
        val best = modes.maxByOrNull { it.physicalWidth * it.physicalHeight } ?: return 1920 to 1080
        return max(best.physicalWidth, best.physicalHeight) to minOf(best.physicalWidth, best.physicalHeight)
    }

    @Suppress("DEPRECATION")
    private fun hdrTypes(context: Context): List<String> {
        val d = display(context) ?: return emptyList()
        val types = if (Build.VERSION.SDK_INT >= 34) d.mode.supportedHdrTypes.toList()
        else d.hdrCapabilities?.supportedHdrTypes?.toList().orEmpty()
        return types.mapNotNull {
            when (it) {
                Display.HdrCapabilities.HDR_TYPE_HDR10 -> "hdr10"
                Display.HdrCapabilities.HDR_TYPE_HLG -> "hlg"
                Display.HdrCapabilities.HDR_TYPE_HDR10_PLUS -> "hdr10plus"
                else -> null
            }
        }.distinct()
    }

    /** Dolby Vision profile numbers with a hardware decoder (constant = 1 shl profile). */
    private fun dolbyVisionProfiles(): List<Int> = decoders()
        .filter { isHardware(it) && it.supportedTypes.any { t -> t.equals("video/dolby-vision", true) } }
        .flatMap { it.getCapabilitiesForType("video/dolby-vision").profileLevels.map { pl -> Integer.numberOfTrailingZeros(pl.profile) } }
        .distinct().sorted()
}
