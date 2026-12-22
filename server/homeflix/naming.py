"""Filename/folder parsing: messy release names -> (kind, title, year, season, episode)."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from guessit import guessit

from .config import RootType

VIDEO_EXTS = {".mkv", ".mp4", ".m4v", ".avi", ".mov", ".webm", ".ts"}
SUB_EXTS = {".srt", ".vtt", ".ass", ".ssa"}
PARTIAL_EXTS = {".partial", ".part", ".crdownload", ".!qb", ".tmp"}

_COPY_PREFIX = re.compile(r"^(copy of\s+|copy\s*\(\d+\)\s*of\s+)+", re.I)
# [Bolly4u.org], [FreeDriveMovie.org], www.site.com - , {site.net}
_SITE_TAG = re.compile(r"[\[\({]\s*(?:www\.)?[\w-]+\.(?:org|com|net|in|to|me|cc|io|tv|xyz|lol|info|co)\s*[\]\)}]", re.I)
_SITE_PREFIX = re.compile(r"^(?:www\.)?[\w-]+\.(?:org|com|net|in|to|me|cc|io|tv|xyz|lol|info|co)\s*[-_ ]+\s*", re.I)
_SAMPLE = re.compile(r"(^|[\W_])sample([\W_]|$)", re.I)
_SEASON_DIR = re.compile(r"^(?:season|series|staffel|saison)[\s._-]*(\d{1,3})$|^s(\d{1,3})$", re.I)
_ARTICLES = re.compile(r"^(the|a|an)\s+", re.I)


@dataclass(frozen=True)
class ParsedName:
    kind: str  # "movie" | "episode"
    title: str  # movie title, or show title for episodes
    year: int | None = None
    season: int | None = None
    episode: int | None = None
    episode_title: str | None = None

    @property
    def match_key(self) -> str:
        """Key used to group files into items before TMDB matching."""
        if self.kind == "movie":
            return f"{normalize(self.title)}|{self.year or ''}"
        return show_key(self.title)

    @property
    def episode_key(self) -> str:
        return f"{show_key(self.title)}|s{self.season or 0:02d}e{self.episode or 0:03d}"


def show_key(title: str) -> str:
    return normalize(title)


def normalize(text: str) -> str:
    """Casefold, strip accents and punctuation: 'Amélie!' -> 'amelie'."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c)).casefold()
    text = text.replace("&", " and ")
    text = re.sub(r"[^\w]+|_", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def sort_title(title: str) -> str:
    return normalize(_ARTICLES.sub("", title.strip()))


def clean_name(name: str) -> str:
    """Remove copy prefixes and site tags that confuse guessit."""
    name = _COPY_PREFIX.sub("", name.strip())
    name = _SITE_TAG.sub(" ", name)
    name = _SITE_PREFIX.sub("", name)
    return re.sub(r"\s{2,}", " ", name).strip()


def is_ignored(path: Path) -> bool:
    """Hidden files, samples, partial downloads, and anything in a hidden folder."""
    if any(part.startswith(".") for part in path.parts[-3:]):
        return True
    if path.suffix.lower() in PARTIAL_EXTS or path.name.lower().endswith(tuple(PARTIAL_EXTS)):
        return True
    return bool(_SAMPLE.search(path.stem))


def is_video(path: Path) -> bool:
    return path.suffix.lower() in VIDEO_EXTS and not is_ignored(path)


def _first_int(value) -> int | None:
    if isinstance(value, list):
        value = value[0] if value else None
    return int(value) if isinstance(value, int) else None


def _guess(name: str, kind: str | None = None) -> dict:
    opts = {"type": kind} if kind else {}
    try:
        return dict(guessit(clean_name(name), opts))
    except Exception:  # guessit can raise on pathological names
        return {}


def _movie_title(g: dict, raw_name: str) -> str | None:
    title = g.get("title")
    if not title:
        return None
    alt = g.get("alternative_title")
    # "Die Hard - With a Vengeance" -> guessit splits on " - "; rejoin as a subtitle.
    if isinstance(alt, str) and re.search(re.escape(title) + r"\s+-\s+" + re.escape(alt.split()[0]), raw_name, re.I):
        return f"{title}: {alt}"
    return title


def _season_from_dirs(path: Path) -> tuple[int | None, Path | None]:
    """If the parent folder is 'Season 01' / 'S01', return (season, show folder)."""
    m = _SEASON_DIR.match(path.parent.name.strip())
    if m:
        return int(m.group(1) or m.group(2)), path.parent.parent
    return None, None


def parse_media_path(path: Path, root: Path | None = None, root_type: RootType = RootType.auto) -> ParsedName | None:
    """Parse a video file path. Returns None when no usable title can be found."""
    forced = {RootType.movies: "movie", RootType.shows: "episode"}.get(root_type)
    g = _guess(path.name, forced)
    kind = forced or ("episode" if g.get("type") == "episode" and g.get("episode") is not None else "movie")

    if kind == "episode":
        season = _first_int(g.get("season"))
        episode = _first_int(g.get("episode"))
        dir_season, show_dir = _season_from_dirs(path)
        season = season if season is not None else dir_season
        title = g.get("title")
        if not title or (show_dir is not None and root_type == RootType.shows):
            # Prefer the show folder when the layout is Shows/<Show>/Season NN/.
            folder = show_dir if show_dir is not None else path.parent
            if root is None or folder != root:
                fg = _guess(folder.name, "episode")
                title = fg.get("title") or title
        if episode is None or not title:
            if forced:
                return None
            kind = "movie"  # fall through to movie parsing
        else:
            ep_title = g.get("episode_title")
            return ParsedName(
                kind="episode",
                title=str(title),
                year=g.get("year") if isinstance(g.get("year"), int) else None,
                season=season if season is not None else 1,
                episode=episode,
                episode_title=str(ep_title) if ep_title else None,
            )

    g = g if g.get("type") == "movie" or forced == "movie" else _guess(path.name, "movie")
    title = _movie_title(g, clean_name(path.stem))
    year = g.get("year") if isinstance(g.get("year"), int) else None
    # Movies/Inception (2010)/whatever.mkv: the folder is usually cleaner.
    parent = path.parent
    if parent != root and (root is None or root in parent.parents):
        fg = _guess(parent.name, "movie")
        if isinstance(fg.get("year"), int) and fg.get("title") and (year is None or not title):
            title, year = _movie_title(fg, clean_name(parent.name)) or title, fg["year"]
    if not title:
        return None
    return ParsedName(kind="movie", title=str(title), year=year)


_LANG_ALIASES = {"english": "en", "eng": "en", "hindi": "hi", "hin": "hi", "bengali": "bn", "ben": "bn",
                 "spanish": "es", "spa": "es", "french": "fr", "fre": "fr", "fra": "fr", "korean": "ko", "kor": "ko"}


def sidecar_subtitles(video: Path, siblings: list[Path]) -> list[tuple[Path, str | None, bool]]:
    """Find sidecar subs for ``video`` among ``siblings``: [(path, language, forced)].

    Matches ``<stem>.srt``, ``<stem>.en.srt``, ``<stem>.eng.forced.srt``; and, when
    the folder holds a single video, any subtitle in it or in a Subs/ subfolder.
    """
    stem = video.stem.casefold()
    single = sum(1 for s in siblings if s.suffix.lower() in VIDEO_EXTS) <= 1
    out = []
    for s in siblings:
        if s.suffix.lower() not in SUB_EXTS or is_ignored(s):
            continue
        name = s.stem.casefold()
        if name == stem or name.startswith(stem + "."):
            tags = name[len(stem):].strip(".").split(".") if name != stem else []
        elif single:
            tags = name.split(".")[1:] if "." in name else []
        else:
            continue
        lang, forced = None, False
        for t in tags:
            t = t.strip()
            if t in ("forced", "foreign"):
                forced = True
            elif t in ("sdh", "cc"):  # "hi" is treated as Hindi, not hearing-impaired
                continue
            elif len(t) in (2, 3) and t.isalpha():
                lang = _LANG_ALIASES.get(t, t)
            elif t in _LANG_ALIASES:
                lang = _LANG_ALIASES[t]
        out.append((s, lang, forced))
    return out
