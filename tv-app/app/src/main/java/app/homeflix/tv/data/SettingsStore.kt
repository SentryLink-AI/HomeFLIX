package app.homeflix.tv.data

import android.content.Context
import androidx.datastore.preferences.core.booleanPreferencesKey
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.floatPreferencesKey
import androidx.datastore.preferences.core.stringPreferencesKey
import androidx.datastore.preferences.preferencesDataStore
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.map

private val Context.dataStore by preferencesDataStore(name = "settings")

/** Subtitle text size as a fraction of the video height (SubtitleView.setFractionalTextSize). */
enum class SubtitleSize(val label: String, val fraction: Float) {
    SMALL("Small", 0.045f),
    MEDIUM("Medium", 0.0533f),
    LARGE("Large", 0.065f),
    EXTRA_LARGE("Extra large", 0.08f);

    companion object {
        fun fromFraction(f: Float?) = entries.minByOrNull { kotlin.math.abs(it.fraction - (f ?: MEDIUM.fraction)) } ?: MEDIUM
    }
}

/** Persistent app settings: the server address and playback preferences. */
class SettingsStore(private val context: Context) {
    private val serverKey = stringPreferencesKey("server_url")
    private val subtitleKey = floatPreferencesKey("subtitle_fraction")
    private val autoplayKey = booleanPreferencesKey("autoplay_next")
    private val autoSubsKey = booleanPreferencesKey("auto_subtitles")
    private val subLangKey = stringPreferencesKey("subtitle_language")

    val serverUrl: Flow<String?> = context.dataStore.data.map { it[serverKey] }
    val subtitleSize: Flow<SubtitleSize> = context.dataStore.data.map { SubtitleSize.fromFraction(it[subtitleKey]) }

    /** Play the next episode automatically when one ends. */
    val autoplayNext: Flow<Boolean> = context.dataStore.data.map { it[autoplayKey] ?: true }
    /** Turn on a subtitle track by itself when playback starts. */
    val autoSubtitles: Flow<Boolean> = context.dataStore.data.map { it[autoSubsKey] ?: true }
    /** Language (English display name, e.g. "Spanish") of the subtitle last picked by hand. */
    val subtitleLanguage: Flow<String?> = context.dataStore.data.map { it[subLangKey] }

    suspend fun setAutoplayNext(on: Boolean) { context.dataStore.edit { it[autoplayKey] = on } }
    suspend fun setAutoSubtitles(on: Boolean) { context.dataStore.edit { it[autoSubsKey] = on } }
    suspend fun setSubtitleLanguage(lang: String) { context.dataStore.edit { it[subLangKey] = lang } }

    suspend fun currentServerUrl(): String? = serverUrl.first()

    suspend fun setServerUrl(url: String) {
        context.dataStore.edit { it[serverKey] = normalizeServerUrl(url) }
    }

    suspend fun setSubtitleSize(size: SubtitleSize) {
        context.dataStore.edit { it[subtitleKey] = size.fraction }
    }

    companion object {
        const val DEFAULT_PORT = 8765

        /** "192.168.1.50" → "http://192.168.1.50:8765"; keeps an explicit scheme/port. */
        fun normalizeServerUrl(input: String): String {
            var s = input.trim().trimEnd('/')
            if (!s.startsWith("http://") && !s.startsWith("https://")) s = "http://$s"
            val hostPart = s.substringAfter("://")
            if (!hostPart.contains(':')) s = "$s:$DEFAULT_PORT"
            return s
        }
    }
}
