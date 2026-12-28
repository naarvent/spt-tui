"""The ``SptPy`` Textual application, assembled from topical mixins."""

from __future__ import annotations

from textual import events
from textual.app import App
from textual.binding import Binding  # noqa: F401  (re-exported for tests and plugins)
from ..ui import keymap
from ..ui.theming import build_theme

from .core import CoreMixin
from .search import SearchMixin
from .navigation import NavigationMixin
from .tables import TablesMixin
from .library import LibraryMixin
from .lyrics_view import LyricsMixin
from .playback import PlaybackMixin
from .queue_devices import QueueDevicesMixin, QueueEditMixin, SpotifyQueueEditMixin
from .reorder import ReorderMixin
from .live_refresh import LiveRefreshMixin
from .settings_float import SettingsFloatMixin  # §4.15 (floating Settings; see that file to revert)
from .provider_switch import ProviderSwitchMixin
from .spotify_import_view import SpotifyImportMixin
from .match_review import MatchReviewMixin
from .consent_card import ConsentMixin
from .extras import ExtrasMixin
from .playlist_care import PlaylistCareMixin
from .radio import RadioMixin
from .offline import OfflineMixin
from .server_library import ServerLibraryMixin
from .upload import UploadMixin
from .job_progress import JobProgressMixin
from .visualizer_view import VisualizerMixin
from .cover_mini import CoverMiniMixin
from ..ui import cover_art  # noqa: F401  (imported early: it probes the terminal for image support)
from .session_view import SessionMixin
from .stats_view import StatsMixin
from .too_small import TooSmallMixin
from .playlist_io_view import PlaylistIOMixin
from .settings_view import SettingsMixin
from .mpris_view import MprisMixin
from .unified_search import UnifiedSearchMixin
from .multi_add import MultiAddMixin
from .updates_privacy import UpdatesPrivacyMixin

__all__ = ["SptPy", "SPT_THEME"]

# The app's own teal palette as a Textual theme, so widgets and the CSS below
# can use theme variables ($primary, $text-muted, $success, $warning...) and
# still match the hand-picked colours used everywhere else.
SPT_THEME = build_theme("spt-teal")

# "Transparent background" (Settings > Appearance): with `ansi_color` on, `ansi_default` is the
# terminal's own background (opacity / blur / wallpaper show through) and only the frames, the text
# and the selection stay painted. All the rules hang off the `-transparent` class of the App.
# Every widget that scrolls (type selectors match subclasses: WrapTable,
# SearchPanel, FormOptionList…).
_SCROLLERS = ("DataTable", "ListView", "OptionList", "ScrollableContainer", "RichLog", "Log",
              "TextArea", "Tree",
              "#section_lib")    # a plain container that scrolls on short terminals
SCROLLBAR_CSS = (
    ", ".join(_SCROLLERS) + " { scrollbar-size-vertical: 1; scrollbar-size-horizontal: 1; "
    "scrollbar-background: $spt-sel; scrollbar-background-hover: $spt-sel; "
    "scrollbar-background-active: $spt-sel; scrollbar-color: $spt-muted; "
    "scrollbar-color-hover: $secondary; scrollbar-color-active: $primary; "
    "scrollbar-corner-color: $spt-sel; }\n"
    + ", ".join(f"{w}:focus" for w in _SCROLLERS) + " { scrollbar-color: $primary 80%; }\n"
    # Footer is a ScrollableContainer too, so the rule above gave the key-hints bar a 1-row
    # horizontal scrollbar whenever the hints are wider than the window: a solid bar of
    # ~window/hints width (the thumb) right under Now Playing, covering the hints. Textual
    # hides it (`scrollbar-size: 0 0` in Footer's DEFAULT_CSS) but app CSS wins over that.
    "Footer, Footer:focus { scrollbar-size-horizontal: 0; scrollbar-size-vertical: 0; }\n"
    # An Input is a ScrollableContainer as well: with a long text that bar took its only line. It
    # scrolls with the cursor without one.
    "Input, Input:focus { scrollbar-size-horizontal: 0; scrollbar-size-vertical: 0; }\n"
)

_T = ".-transparent "
from .card_style import CARD_APP_CSS  # noqa: E402

TRANSPARENT_CSS = (
    _T + "Screen, " + _T + "#grid, " + _T + "#top_bar, " + _T + "#left_col, " + _T + ".section, "
    + _T + "#right, " + _T + "#search_wrap, " + _T + "#help_wrap, " + _T + "#now_wrap, "
    + _T + "#search_grid, " + _T + ".search-panel, " + _T + "Static, " + _T + "Input, "
    + _T + "ListView, " + _T + "ListItem, " + _T + "VerticalScroll, " + _T + "Horizontal, "
    + _T + "DataTable, " + _T + "OptionList, " + _T + ".settings-section, " + _T + ".settings-keys, "
    + _T + "Header, " + _T + "Footer, " + _T + "HeaderIcon, " + _T + "HeaderTitle, " + _T + "HeaderClock, "
    + _T + "#provider_picker, " + _T + "#provider_options, " + _T + "#provider_picker_hint, "
    + _T + "ProviderPickerScreen { background: ansi_default; }\n"
    + _T + "#provider_options > .option-list--option-highlighted { background: $spt-sel2; }\n"
    + _T + "Input:focus { background: ansi_default; background-tint: transparent; }\n"
    # The scrollbar track lets the terminal show through too; the thumb stays.
    + ", ".join(_T + w for w in _SCROLLERS) + " { scrollbar-background: ansi_default; "
    "scrollbar-background-hover: ansi_default; scrollbar-background-active: ansi_default; "
    "scrollbar-corner-color: ansi_default; }\n"
    + _T + "Input > .input--placeholder { color: $spt-muted; }\n"
    # Selection stays visible, but as a thin tint instead of a block of colour.
    + _T + "ListItem.-highlight { background: $spt-sel; }\n"
    + _T + "DataTable > .datatable--header, " + _T + "DataTable > .datatable--header-hover, "
    + _T + "DataTable > .datatable--odd-row, " + _T + "DataTable > .datatable--even-row, "
    + _T + "DataTable > .datatable--fixed { background: ansi_default; }\n"
    + _T + "DataTable > .datatable--header { color: $secondary; text-style: bold; }\n"
    + _T + "DataTable > .datatable--cursor { background: $spt-sel2; color: $spt-text-hi; }\n"
    + _T + "DataTable:focus > .datatable--cursor { background: $spt-sel3; color: #ffffff; }\n"
    + _T + "OptionList > .option-list--option-highlighted { background: $spt-sel2; }\n"
    + _T + ".settings-nav > .option-list--option-highlighted { background: ansi_default; }\n"
    + _T + ".settings-nav:focus > .option-list--option-highlighted { background: $spt-sel2; }\n"
    # Settings fields: their own fill even here, so the value (often the current
    # value shown as a placeholder: "5") never sits on whatever the terminal's
    # background is; dark text on a light fill with the focus. Same as opaque.
    + _T + ".settings-row > Input { background: $spt-sel; color: $spt-text-hi; text-style: none; }\n"
    + _T + ".settings-row > Input:focus { background: $secondary; color: #000000; "
    "background-tint: transparent; text-style: none; }\n"
    + _T + ".settings-row > Input > .input--placeholder { color: $foreground; text-style: italic; }\n"
    + _T + ".settings-row > Input:focus > .input--placeholder { color: #1e1e1e; text-style: italic; }\n"
    + _T + ".settings-row > Input:focus > .input--selection { background: #000000; color: #ffffff; }\n"
    # Modal screens (key editor, Spotify sign-in): the same see-through look, no
    # opaque card or grey bands over the terminal's background.
    + _T + "KeysScreen, " + _T + "#keys_card, " + _T + "#keys_list, " + _T + "#keys_sub, "
    + _T + "#keys_status, " + _T + "#keys_hint, " + _T + "SpotifySetupScreen, " + _T + "#setup_card, "
    + _T + "#setup_body, " + _T + "#setup_keys, "
    # Multi-Add and its playlist picker: see-through like the other modals.
    + _T + "MultiAddScreen, " + _T + "#ma_card, " + _T + "#ma_count, " + _T + "#ma_table, "
    + _T + "#ma_hint, " + _T + "PlaylistPickScreen, " + _T + "#pp_card, " + _T + "#pp_options, "
    # Create / rename / delete playlist cards (playlist_dialogs.py).
    + _T + "CardScreen, " + _T + "CardScreen .card, " + _T + "CardScreen .card-body, " + _T + "CardScreen .card-keys, "
    # New-version card, playlist transfer (target / review) and Spotify-queue confirm (Opus E).
    + _T + "UpdateScreen, " + _T + "#upd_card, " + _T + "#upd_body, " + _T + "#upd_keys, "
    + _T + "TransferTargetScreen, " + _T + "#transfer_card, " + _T + "#transfer_options, " + _T + "#transfer_hint, "
    + _T + "TransferReviewScreen, " + _T + "#review_card, " + _T + "#review_list, " + _T + "#review_pick, "
    + _T + "#review_hint, " + _T + "SpotifyQueueConfirm, " + _T + "#spq_card, " + _T + "#spq_options, " + _T + "#spq_hint"
    + " { background: ansi_default; }\n"
    + _T + "CardScreen .card-keys { border-top: solid $spt-dim; padding: 0 1; }\n"
    # "What's new" is the exception: long text, unreadable over a wallpaper.
    + _T + "#wn_card, " + _T + "#wn_body, " + _T + "#wn_notes, " + _T + "#wn_notes * { background: $surface; }\n"
    + _T + "#keys_list > .option-list--option-highlighted { background: $spt-sel; }\n"
    + _T + "#keys_list:focus > .option-list--option-highlighted { background: $spt-sel2; }\n"
    + _T + "#keys_hint, " + _T + "#setup_keys, " + _T + "#upd_keys, " + _T + "#transfer_hint, " + _T + "#review_hint, "
    + _T + "#spq_hint { border-top: solid $spt-dim; padding: 0 1; }\n"
    # The transient status line: coloured text instead of a coloured bar.
    + _T + "#status_line { background: ansi_default; color: $accent; text-style: bold; }\n"
    + _T + "#status_line.-warn { background: ansi_default; color: #ffb454; }\n"
)


class SptPy(
    MultiAddMixin,
    SearchMixin,
    NavigationMixin,
    TablesMixin,
    LibraryMixin,
    LyricsMixin,
    PlaybackMixin,
    QueueDevicesMixin,
    QueueEditMixin,
    ReorderMixin,
    SpotifyQueueEditMixin,
    ProviderSwitchMixin,
    SpotifyImportMixin,
    MatchReviewMixin,
    ConsentMixin,
    ExtrasMixin,
    PlaylistCareMixin,
    RadioMixin,
    OfflineMixin,
    ServerLibraryMixin,
    UploadMixin,
    LiveRefreshMixin,
    JobProgressMixin,
    VisualizerMixin,
    CoverMiniMixin,
    SessionMixin,
    StatsMixin,
    TooSmallMixin,
    PlaylistIOMixin,
    SettingsFloatMixin,
    SettingsMixin,
    UpdatesPrivacyMixin,
    MprisMixin,
    UnifiedSearchMixin,
    CoreMixin,
    App,
):
    TITLE = "spt-tui"

    async def on_event(self, event) -> None:
        # Every key press and click, whoever ends up handling it: a change that
        # finishes late must know whether the user has moved on since
        # (NavigationMixin._menu_after_change).
        if isinstance(event, (events.Key, events.MouseDown)):
            self._user_input_count = getattr(self, "_user_input_count", 0) + 1
        await super().on_event(event)
    CSS = (
        "Screen { layout: vertical; background: $background; color: $foreground; "
        "layers: base overlay; }\n"
        # Scrollbars: one cell wide and in the theme's colours (they were two-cell
        # blocks of strong blue over a near-black track). The thumb is quiet at
        # rest, lights up on hover / drag and in the focused list.
        + SCROLLBAR_CSS +
        "#grid { layout: grid; grid-size: 2 3; grid-gutter: 0 0; "
        "grid-columns: 38 1fr; grid-rows: auto 1fr auto; height: 1fr; margin: 0; padding: 0; }\n"
        "#top_bar { column-span: 2; layout: horizontal; margin: 0; padding: 0; align-vertical: middle; }\n"
        "#search_wrap { layout: vertical; padding: 0 1; width: 1fr; margin: 0; height: 3; }\n"
        "#search_wrap.-search-pulse { border: round $accent; }\n"
        # Typing in Search: a heavy accent frame, a bright title and a hint underneath, so it is
        # obvious where the keys go. While a search runs the hint spins (see _start_search_spinner).
        "#search_wrap:focus-within { border: heavy $primary; border-subtitle-color: $secondary; }\n"
        "#search_wrap:focus-within #search_title { color: $accent; text-style: bold; }\n"
        "#search_wrap:focus-within.-search-pulse { border: heavy $accent; }\n"
        "#search_wrap.-searching { border: heavy $accent; }\n"
        "#search_wrap.-done { border: heavy $success; }\n"
        "#search_input > .input--placeholder { color: $spt-muted; }\n"
        # Title bar: no icon (it only toggled a taller header), accent title.
        "HeaderIcon { display: none; }\n"
        "HeaderTitle { color: $primary; text-style: bold; }\n"
        "#search_title { margin: 0; padding: 0; }\n"
        "#search_input { height: 1; }\n"
        "#help_wrap { padding: 0 1; min-width: 12; max-width: 12; height: 3; align-horizontal: center; align-vertical: middle; margin-left: 1; }\n"
        "#help_box { margin: 0; }\n"
        "#left_col { layout: vertical; height: 1fr; margin: 0; padding: 0; }\n"
        # Library never takes the whole column: at 80x24 it left the Playlists frame with no
        # rows at all. Capped, it scrolls (the highlighted item is kept in view).
        "#section_lib { height: auto; margin: 0 0 0 0; max-height: 60%; overflow-y: auto; }\n"
        "#section_pl { height: 1fr; margin: 0; padding-bottom: 0; }\n"
        ".section { border: round $spt-dim; padding: 0 0 0 0; }\n"
        ".section.-active { border: round $primary; }\n"
        # Where the focus is: the content frame (#right) or the left column / search / help.
        ".-in-content .section.-active { border: round $spt-dim; }\n"
        ".-in-content #help_wrap.-active { border: round $spt-dim; }\n"
        ".-in-content #right { border: round $primary; }\n"
        ".section > .title { padding: 0 1; color: $secondary; text-style: bold; }\n"
        "#right { border: round $spt-dim; padding: 1 2; overflow: auto; background: $surface; min-width: 60; margin: 0; height: 1fr; content-align: center middle; text-align: center; }\n"
        # A single full-width content table brings its own bordered+titled frame,
        # so #right drops its border and padding: the table fills edge to edge and
        # there is no #0d252c gap between the two frames. (The 2x2 grid keeps
        # #right's border — it does not set this class.)
        # A single content table borrows #right's frame: #right keeps its border
        # and shows the title, but drops its padding, and the table inside is
        # borderless + transparent. So there is one clean frame (no nested double
        # border, no #0d252c gap) and #right's border clips the DataTable's grey
        # header/zebra layer — exactly how the grid panels do it.
        "#right.table-view { padding: 0; }\n"
        "#right.table-view > DataTable, #right.table-view > DataTable:focus { border: none; }\n"
        "#right.table-view > ListView { height: 1fr; border: none; padding: 0 1; }\n"
        "#right.table-view > .view-note { padding: 1 2; text-align: left; }\n"
        "#right.table-view > #help_scroll { padding: 0 1; }\n"
        # The "/" filter box sits on top of the table it filters (tables.py).
        "#right.table-view > .view-filter { height: 1; border: none; padding: 0 1; "
        "background: $surface; }\n"
        "#right.table-view > .view-filter:focus { background: $spt-sel; }\n"
        "#right.lyrics-mode { content-align: center middle; }\n"
        ".cover_img { width: 100%; height: 100%; }\n"
        ".cover_row { width: auto; height: auto; align-vertical: middle; }\n"
        ".cover_info { width: auto; height: auto; margin: 0 0 0 2; padding: 0 0 0 2; border-left: solid $spt-dim; content-align: left middle; }\n"
        ".-playing .cover_info { border-left: solid $primary; }\n"
        "#np_mini_cover { dock: left; width: auto; height: 3; margin: 0 1 0 0; padding: 0 1 0 0; border-right: solid $spt-dim; }\n"
        ".-playing #np_mini_cover { border-right: solid $primary; }\n"
        ".cover_box { width: 1fr; height: 1fr; padding: 1 1 0 1; overflow: hidden; align: center middle; }\n"
        ".visualizer_box { width: 1fr; height: 1fr; padding: 1 1 0 1; overflow: hidden; }\n"
        ".lyrics_box { width: 1fr; height: 1fr; text-align: center; padding: 1 2; overflow: hidden; }\n"
        "#help_scroll { width: 1fr; height: 1fr; }\n"
        "#help_text { width: 1fr; text-align: left; }\n"
        "ListView { height: auto; }\n"
        # An OptionList laid out 0 columns wide crashes Textual (rich chop_cells, range step 0):
        # Settings at 60x20 died on it. Never let one shrink to nothing.
        "OptionList { min-width: 10; }\n"
        "#pl_list { height: 1fr; overflow: auto; }\n"
        "#lib_list { height: auto; }\n"
        "ListItem { padding: 0 1; }\n"
        "ListItem.-highlight { text-style: bold; color: $primary; background: $spt-sel; }\n"
        # Sidebar (Library / Playlists): only the list that HAS focus marks its
        # item, as a thin bar + accent text (no block of colour). With the focus
        # in the content or in the other list, nothing stays marked here.
        "#lib_list > ListItem.-highlight, #pl_list > ListItem.-highlight "
        "{ background: transparent; color: $foreground; text-style: none; }\n"
        "#lib_list:focus > ListItem.-highlight, #pl_list:focus > ListItem.-highlight "
        "{ background: transparent; color: $primary; text-style: bold; border-left: outer $primary; padding: 0 1 0 0; }\n"
        "DataTable { height: 1fr; border: round $spt-dim; overflow: auto; "
        "border-title-color: $secondary; border-title-align: left; }\n"
        "DataTable:focus { border: round $primary; }\n"
        # Multi-Add: one clean frame (the card's); no nested border around its list. Here and
        # not in MultiAddScreen.DEFAULT_CSS: app CSS beats any DEFAULT_CSS, so the DataTable
        # rules above would win over an #ma_table rule there.
        "#ma_table, #ma_table:focus { border: none; scrollbar-size-horizontal: 0; }\n"
        # Combined-search 2x2 dashboard (Songs/Artists over Albums/Playlists).
        "#search_grid { layout: grid; grid-size: 2 2; grid-gutter: 0 1; width: 1fr; height: 1fr; }\n"
        "#search_grid.-stacked { grid-size: 1 4; grid-gutter: 0 0; }\n"
        ".search-panel { border: round $spt-dim; height: 1fr; padding: 0; "
        "border-title-color: $secondary; border-title-align: left; }\n"
        ".search-panel:focus-within { border: round $primary; }\n"
        ".search-panel > DataTable, .search-panel > DataTable:focus { height: 1fr; border: none; background: transparent; overflow-x: hidden; }\n"
        # Feedback (messages, warnings, errors), only while there is one (reported 2026-11-26:
        # no row kept when idle). Never over the player's frame or the job progress on its
        # bottom border (as an overlay docked to the bottom, without the key-hints bar it
        # painted over the Now Playing frame). Placement (core._place_status_line):
        # - "-over": the key-hints bar is shown and the message fits in one row -> it covers
        #   the key-hints row for a moment, nothing moves;
        # - otherwise a row (up to 3 for a long message) under the player while it is shown.
        # Written into #right a message would sit behind a mounted table: never there.
        "#status_line { width: 100%; height: auto; max-height: 3; padding: 0 1; "
        "background: #123; color: $spt-text-hi; display: none; }\n"
        "#status_line.-shown { display: block; }\n"
        "#status_line.-over { layer: overlay; dock: bottom; height: 1; }\n"
        "#status_line.-warn { background: #4a2a12; color: #ffd9a8; }\n"
        "#now_wrap { column-span: 2; layout: vertical; border: round $spt-dim; margin: 0; padding: 0 1; height: 5; }\n"
        "#now_wrap.-playing { border: round $primary; }\n"
        "#now_wrap.-job { border: round $accent; border-subtitle-color: $accent; border-subtitle-style: bold; }\n"
        # Status messages on that border when the key-hints bar is hidden (job_progress._now_border_paint).
        "#now_wrap.-msg { border-subtitle-color: $accent; border-subtitle-style: bold; }\n"
        "#now_wrap.-msgwarn { border-subtitle-color: #ffb454; border-subtitle-style: bold; }\n"
        "#np_title { height: 1; padding: 0; margin: 0; text-align: left; }\n"
        "#now_row_bar { layout: grid; grid-columns: 1fr; height: 1; margin: 0; padding: 0; }\n"
        "#np_bar_full { width: 1fr; text-align: left; padding: 0; margin: 0; overflow: hidden; text-wrap: nowrap; }\n"
        "#np_times { height: 1; margin: 0; padding: 0; }\n"
        # Under 100 columns the sidebar gives 8 columns to the content (too_small.py).
        "#grid.-narrow { grid-columns: 30 1fr; }\n"
        "#grid.left-collapsed { grid-columns: 0fr 1fr; }\n"
        "#left_col.left-collapsed { display: none; }\n"
        "#grid.left-collapsed #right { column-span: 2; }\n"
        # Listening Stats: a block of at most STATS_MAX_W columns, centred in the panel.
        "#stats_scroll { align-horizontal: center; }\n"
        "#stats_text { width: auto; }\n"
        # NO_COLOR (App class -no-color, too_small.py): where the focus is was told by the frame
        # colour only. Without colours it is told by shape: heavy frames and a reversed cursor.
        ".-no-color.-in-content #right, .-no-color .section.-active, .-no-color DataTable:focus, "
        ".-no-color .search-panel:focus-within, .-no-color .settings-nav:focus { border: heavy $primary; }\n"
        ".-no-color .settings-nav:focus { border: none; border-right: heavy $primary; }\n"
        ".-no-color.-in-content .section.-active { border: round $spt-dim; }\n"
        ".-no-color DataTable:focus > .datatable--cursor, .-no-color OptionList:focus > .option-list--option-highlighted, "
        ".-no-color Button:focus, .-no-color ListView:focus > ListItem.-highlight { text-style: reverse bold; }\n"
        # Settings form (theme variables; see SPT_THEME).
        "#right .settings-form { width: 1fr; max-width: 118; height: 1fr; text-align: left; "
        "content-align: left top; padding: 0 1; scrollbar-gutter: stable; }\n"
        # Two panes: categories (settings-nav) and the page of the highlighted one.
        "#right .settings-shell { width: 1fr; height: 1fr; }\n"
        ".settings-nav { width: 28; height: 1fr; border: none; border-right: solid $spt-dim; "
        "background: transparent; padding: 1 1 0 0; margin: 0 2 0 0; }\n"
        ".settings-nav:focus { border-right: solid $primary; }\n"
        ".settings-nav > .option-list--option { padding: 0 1; }\n"
        ".settings-nav > .option-list--option-highlighted { background: transparent; color: $primary; text-style: bold; }\n"
        ".settings-nav:focus > .option-list--option-highlighted { background: $primary 20%; color: $text; text-style: bold; }\n"
        ".settings-pages { width: 1fr; height: 1fr; }\n"
        ".settings-shell.-narrow .settings-nav { width: 22; }\n"
        # Tight panel: one pane at a time (the list with the focus, else the page).
        ".settings-shell.-tight .settings-nav { display: none; }\n"
        ".settings-shell.-tight.-nav-focus .settings-nav { display: block; width: 1fr; margin: 0; }\n"
        ".settings-shell.-tight.-nav-focus .settings-pages { display: none; }\n"
        ".settings-page-title { width: 1fr; text-style: bold; color: $primary; padding: 1 1 0 1; }\n"
        ".settings-page-desc { width: 1fr; color: $text-muted; padding: 0 1; margin-bottom: 1; }\n"
        ".settings-title { text-style: bold; color: $primary; width: 1fr; }\n"
        ".settings-subtitle { color: $text-muted; width: 1fr; margin-bottom: 1; }\n"
        # Section: accent title over a thin rule (no block of colour).
        ".settings-section { width: 1fr; max-width: 96; margin: 1 0 1 0; padding: 0 1; text-style: bold; "
        "color: $secondary; background: transparent; border-bottom: solid $spt-dim; }\n"
        ".settings-row { height: auto; width: 1fr; margin-top: 0; }\n"
        ".settings-label { width: 26; padding: 0 1; color: $foreground; }\n"
        # Fields: one line. High contrast in every state and accent (the value
        # "5" of Volume step was almost invisible on the blue focus tint): light
        # text on a dark tint at rest, black on a light fill with the focus. The
        # placeholder (it shows the current value) as readable, only in italics.
        ".settings-row > Input { width: 1fr; max-width: 56; height: 1; border: none; padding: 0 1; "
        "background: $spt-sel; color: $spt-text-hi; }\n"
        ".settings-row > Input:focus { background: $secondary; color: #000000; border: none; "
        "background-tint: transparent; }\n"
        ".settings-row > Input > .input--placeholder { color: $foreground; text-style: italic; }\n"
        ".settings-row > Input:focus > .input--placeholder { color: #1e1e1e; text-style: italic; }\n"
        ".settings-row > Input:focus > .input--cursor { background: #000000; color: $secondary; }\n"
        # Focusing a field selects its value: the default selection tint (accent
        # over accent) was what made "5" nearly invisible. White on black instead.
        ".settings-row > Input:focus > .input--selection { background: #000000; color: #ffffff; }\n"
        ".settings-help { width: 1fr; max-width: 96; color: $text-muted; padding-left: 27; margin-bottom: 1; }\n"
        ".settings-form.-narrow .settings-row { layout: vertical; }\n"
        ".settings-form.-narrow .settings-label { width: 1fr; padding: 0 1; }\n"
        ".settings-form.-narrow .settings-help { padding-left: 1; }\n"
        ".settings-help.settings-help-wide { padding-left: 1; }\n"
        ".settings-warn { width: 1fr; color: $warning; padding-left: 1; }\n"
        ".settings-keys { dock: bottom; width: 1fr; color: $text-muted; background: $panel; padding: 0 1; }\n"
        ".settings-provider-select { height: auto; max-height: 14; max-width: 96; margin: 0 0 1 1; border: round $spt-dim; }\n"
        ".settings-provider-select:focus { border: round $primary; }\n"
        ".import-selection { width: 1fr; height: auto; max-height: 16; margin: 1 0 0 0; border: round $spt-dim; }\n"
        ".import-selection:focus { border: round $primary; }\n"
        # Highlighted provider: a soft panel instead of the solid primary bar,
        # so the ● mark, the ACTIVE badge and the amber status stay readable.
        ".settings-provider-select > .option-list--option-highlighted { background: $primary 22%; }\n"
        # Updates & privacy page: a small bold title over each list.
        ".settings-field-title { width: 1fr; max-width: 96; padding: 0 1; color: $foreground; text-style: bold; }\n"
        ".settings-facts { width: 1fr; max-width: 96; height: auto; padding: 0 1; margin-bottom: 1; }\n"
        ".settings-fact { width: 1fr; height: auto; }\n"
        ".privacy-status { margin-bottom: 1; }\n"
        ".settings-code { width: 1fr; max-width: 96; margin: 0 0 1 1; padding: 0 1; color: $accent; background: $spt-sel; }\n"
        ".settings-fact-label { color: $text-muted; }\n"
        ".settings-fact-value { width: 1fr; color: $foreground; }\n"
        + TRANSPARENT_CSS
        # The centred cards (card_style.py): after the see-through rules, which they refine.
        + CARD_APP_CSS
        + ".-transparent .settings-code { background: $spt-sel; }\n"
    )

    LVL_SECTIONS = 0
    LVL_SECTION_CONTENT = 1
    LVL_VIEW = 2
    # One table for the bindings, the Help view and the user's overrides: spt_tui/ui/keymap.py.
    BINDINGS = keymap.bindings()
