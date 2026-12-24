package app.homeflix.tv.ui.player

import app.homeflix.tv.data.SubtitleTrack
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class PickSubtitleTest {
    private fun sub(id: Int, lang: String?, source: String = "embedded", default: Boolean = false, forced: Boolean = false, image: Boolean = false) =
        SubtitleTrack(id = id, source = source, language = lang, isDefault = default, forced = forced, isImage = image)

    @Test fun noTracks() = assertNull(pickSubtitle(emptyList(), null))

    @Test fun onlyPictureSubtitles() = assertNull(pickSubtitle(listOf(sub(1, "eng", image = true)), null))

    @Test fun prefersRememberedLanguage() =
        assertEquals(3, pickSubtitle(listOf(sub(1, "eng", default = true), sub(3, "spa")), "Spanish")?.id)

    @Test fun rememberedLanguageMissingFallsBackToDefault() =
        assertEquals(2, pickSubtitle(listOf(sub(1, "eng"), sub(2, "fre", default = true)), "German")?.id)

    @Test fun externalFileBeforeEnglish() =
        assertEquals(5, pickSubtitle(listOf(sub(1, "eng"), sub(5, null, source = "sidecar")), null)?.id)

    @Test fun englishWhenNothingFlagged() =
        assertEquals(2, pickSubtitle(listOf(sub(1, "ger"), sub(2, "en")), null)?.id)

    @Test fun skipsForcedWhenFullExists() =
        assertEquals(2, pickSubtitle(listOf(sub(1, "eng", forced = true, default = true), sub(2, "eng")), null)?.id)

    @Test fun skipsPictureTrackEvenIfDefault() =
        assertEquals(2, pickSubtitle(listOf(sub(1, "eng", default = true, image = true), sub(2, "eng")), null)?.id)
}
