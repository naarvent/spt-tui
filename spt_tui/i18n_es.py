"""Spanish catalog for ``spt_tui.i18n``.

Keys are the English source strings exactly as written in the code (an
f-string becomes its template, every ``{...}`` turned into ``{}``). A
translation may reorder its placeholders with ``{0}``, ``{1}``…
"""

from typing import Dict

ES: Dict[str, str] = {
    # --- generic values (also translated when they fill a placeholder) ---
    "on": "activado", "off": "desactivado", "On": "Activado", "Off": "Desactivado",
    "transparent": "transparente", "opaque": "opaco",
    "mirrored": "en espejo", "bars": "barras",
    "not set": "sin definir", "not found": "no encontrada",
    "Hide it": "Ocultarla",

    # --- sidebar / Library menu ---
    "Library": "Biblioteca", "Playlists": "Playlists", "Search": "Buscar", "Help": "Ayuda",
    "Create Playlist": "Crear playlist",
    "Import Playlists": "Importar playlists",
    "Recently Played": "Escuchado recientemente",
    "Liked Songs": "Canciones que te gustan",
    "Saved Artists": "Artistas guardados",
    "Saved Albums": "Álbumes guardados",
    "Saved Podcasts": "Pódcasts guardados",
    "Saved Episodes": "Episodios guardados",
    "Downloaded": "Descargado",
    "Server Library": "Biblioteca del servidor",
    "Listening Stats": "Estadísticas de escucha",
    "Import from Spotify": "Importar desde Spotify",

    # --- frame titles ---
    "⚙ Settings  (↑↓ category · Enter/→ fields · ← categories · Esc back)":
        "⚙ Ajustes  (↑↓ categoría · Enter/→ campos · ← categorías · Esc atrás)",
    "Listening Stats  (←→ / 1-4 period · ↑↓ scroll · Esc close)":
        "Estadísticas de escucha  (←→ / 1-4 periodo · ↑↓ desplazar · Esc cerrar)",
    "Help & Keybindings  (/ filter · ↑↓ scroll · Esc close)":
        "Ayuda y teclas  (/ filtrar · ↑↓ desplazar · Esc cerrar)",
    "Add to playlist  (Enter: add · Esc: cancel)": "Añadir a playlist  (Enter: añadir · Esc: cancelar)",
    "⇄ Copy playlist to…": "⇄ Copiar playlist a…",
    "⌨ Keys": "⌨ Teclas",
    "♫ Music provider": "♫ Proveedor de música",
    "Cover": "Carátula",
    "Visualizer · cava": "Visualizador · cava",
    "Searching: {} …": "Buscando: {} …",
    "Searching: {} (taking longer) …": "Buscando: {} (está tardando) …",

    # --- Listening Stats ---
    "Last 7 days": "Últimos 7 días", "Last 30 days": "Últimos 30 días",
    "Last 365 days": "Últimos 365 días", "All time": "Todo el historial",
    "Reading your history…": "Leyendo tu historial…",
    "Nothing played in this period yet.": "Todavía no has escuchado nada en este periodo.",
    "A track counts once you have heard half of it (or four minutes), whichever provider plays it. "
    "The history stays on this computer (history.jsonl in the data folder); turn it off in "
    "Settings > Scrobbling & stats.":
        "Una canción cuenta cuando has oído la mitad (o cuatro minutos), la reproduzca el proveedor que sea. "
        "El historial se queda en este equipo (history.jsonl en la carpeta de datos); se desactiva en "
        "Ajustes > Scrobbling y estadísticas.",
    "plays": "reproducciones", "listened": "escuchado", "tracks": "canciones", "artists": "artistas",
    "days with music": "días con música",
    "Overview": "Resumen",
    "per active day": "por día con música",
    "current streak": "racha actual", "best streak": "mejor racha",
    "day": "día", "days": "días",
    "top track": "canción más escuchada", "top artist": "artista más escuchado",
    "of your plays": "de tus reproducciones",
    "Last 14 days": "Últimos 14 días",
    "best day": "mejor día",
    "Hours of the day": "Horas del día",
    "you listen most around": "cuando más escuchas es hacia las",
    "Days of the week": "Días de la semana",
    "Mon": "lun", "Tue": "mar", "Wed": "mié", "Thu": "jue", "Fri": "vie", "Sat": "sáb", "Sun": "dom",
    "Providers": "Proveedores",
    "Top tracks": "Canciones más escuchadas", "Top artists": "Artistas más escuchados",
    "Top albums": "Álbumes más escuchados",
    "Unknown artist": "Artista desconocido",

    # --- Settings: categories ---
    "Playback": "Reproducción", "Steps, resume session": "Pasos, reanudar sesión",
    "Audio": "Audio", "Gapless, equalizer, speed": "Sin pausas, ecualizador, velocidad",
    "Lyrics": "Letras", "Cache, word by word": "Caché, palabra a palabra",
    "Appearance": "Apariencia", "Theme, accent, visualizer": "Tema, color, visualizador",
    "Theme, accent, language": "Tema, color, idioma",
    "Source, accounts, folder": "Origen, cuentas, carpeta",
    "Downloads & files": "Descargas y archivos", "Offline, yt-dlp, exports": "Sin conexión, yt-dlp, exportar",
    "Scrobbling & stats": "Scrobbling y estadísticas",
    "Keys": "Teclas", "Change any key": "Cambia cualquier tecla",

    # --- Settings: section headers ---
    "Playback steps": "Pasos de reproducción",
    "Session": "Sesión",
    "Equalizer and speed": "Ecualizador y velocidad",
    "Word-by-word lyrics (Spicy Lyrics)": "Letras palabra a palabra (Spicy Lyrics)",
    "Visualizer": "Visualizador",
    "Language": "Idioma",
    "Music provider": "Proveedor de música",
    "Spotify account": "Cuenta de Spotify",
    "Local files": "Archivos locales",
    "Offline downloads": "Descargas sin conexión",
    "yt-dlp (YouTube Music playback and downloads)": "yt-dlp (reproducción y descargas de YouTube Music)",
    "Upload to Navidrome (WebDAV)": "Subir a Navidrome (WebDAV)",
    "Playlist files": "Archivos de playlists",
    "Scrobbling (ListenBrainz)": "Scrobbling (ListenBrainz)",
    "Listening history": "Historial de escucha",
    "Keybindings": "Atajos de teclado",

    # --- Settings: labels ---
    "Volume step down": "Paso al bajar volumen", "Volume step up": "Paso al subir volumen",
    "Track seek": "Salto en canciones", "Episode seek": "Salto en episodios",
    "ListenBrainz token": "Token de ListenBrainz",
    "Lyrics cache size": "Tamaño de la caché de letras",
    "API key": "Clave de API", "Shared secret": "Secreto compartido",
    "Visualizer FPS": "FPS del visualizador",
    "Offline space": "Espacio sin conexión",
    "WebDAV URL": "URL de WebDAV", "WebDAV user": "Usuario de WebDAV", "WebDAV password": "Contraseña de WebDAV",
    "Custom colour": "Color propio",
    "Server URL": "URL del servidor", "User": "Usuario", "Password": "Contraseña",
    "Speed": "Velocidad", "Music folder": "Carpeta de música", "Export folder": "Carpeta de exportación",

    # --- Settings: options ---
    "On (gapless playback)": "Activado (reproducción sin pausas)",
    "Track (per-track ReplayGain)": "Canción (ReplayGain por canción)",
    "Album (album ReplayGain)": "Álbum (ReplayGain por álbum)",
    "Dynamic (on-the-fly, for streams)": "Dinámica (al vuelo, para streaming)",
    "On (resume queue and position)": "Activado (reanuda la cola y la posición)",
    "On (scrobble to ListenBrainz)": "Activado (enviar a ListenBrainz)",
    "Open key editor": "Abrir el editor de teclas",
    "Use Spicy Lyrics (word-by-word) when a key is found": "Usar Spicy Lyrics (palabra a palabra) si hay clave",
    "Off · LRCLIB only": "Desactivado · solo LRCLIB",
    "Mirrored · bass in the middle (default)": "En espejo · graves en el centro (por defecto)",
    "Bars · plain bars": "Barras · barras simples",
    "Install or update yt-dlp and yt-dlp-ejs now": "Instalar o actualizar yt-dlp y yt-dlp-ejs ahora",
    "Check for a new version": "Buscar una versión nueva",
    "Opaque · spt-teal theme": "Opaco · tema spt-teal",
    "Transparent · terminal background, only the frames (default)": "Transparente · fondo del terminal, solo los marcos (predeterminado)",
    "Show the key hints bar": "Mostrar la barra de teclas",
    "Show the title bar": "Mostrar la barra de título",
    "Hide it (one more row for the content)": "Ocultarla (una fila más para el contenido)",
    "Show a small cover left of Now Playing": "Mostrar una carátula pequeña a la izquierda de Now Playing",
    "1 · Open Last.fm in the browser to allow access": "1 · Abrir Last.fm en el navegador para dar acceso",
    "2 · I allowed it: finish connecting": "2 · Ya di acceso: terminar la conexión",
    "On (keep a local history: Library > Listening Stats, key Y)":
        "Activado (guarda un historial local: Biblioteca > Estadísticas de escucha, tecla Y)",
    "Rescan the music folder now": "Volver a escanear la carpeta de música",
    "Change the Spotify credentials / sign in again": "Cambiar las credenciales de Spotify / iniciar sesión otra vez",

    # --- Settings: placeholders ---
    "paste ListenBrainz token (empty = keep)": "pega el token de ListenBrainz (vacío = no cambiar)",
    "paste your key and press Enter (empty = keep)": "pega tu clave y pulsa Enter (vacío = no cambiar)",
    "leave empty to keep": "déjalo vacío para no cambiar",
    "API key (empty = keep)": "Clave de API (vacío = no cambiar)",
    "Shared secret (empty = keep)": "Secreto compartido (vacío = no cambiar)",

    # --- Settings: help texts ---
    "Interface language. Pick one and press Enter; menus and Settings change now, "
    "the key hints at the bottom after a restart.":
        "Idioma de la interfaz. Elige uno y pulsa Enter; los menús y Ajustes cambian al momento, "
        "la barra de teclas de abajo al reiniciar.",
    'Percent per "-" press. Current: {}%': 'Porcentaje por cada pulsación de "-". Actual: {}%',
    'Percent per "+" press. Current: {}%': 'Porcentaje por cada pulsación de "+". Actual: {}%',
    "Seconds per Ctrl+←/→ on a song. Current: {}s": "Segundos por Ctrl+←/→ en una canción. Actual: {}s",
    "Seconds per Ctrl+←/→ on a podcast episode. Current: {}s":
        "Segundos por Ctrl+←/→ en un episodio de pódcast. Actual: {}s",
    "Gapless playback keeps the audio device open between tracks; normalization evens out volume.":
        "La reproducción sin pausas mantiene abierto el dispositivo de audio entre canciones; "
        "la normalización iguala el volumen.",
    "Normalization mode. Track/Album use ReplayGain tags; Dynamic works on streams without tags (YouTube).":
        "Modo de normalización. Canción/Álbum usan las etiquetas ReplayGain; Dinámica funciona "
        "en streaming sin etiquetas (YouTube).",
    "Resume the last queue, track and position on startup (providers using mpv).":
        "Reanuda la última cola, canción y posición al arrancar (proveedores que usan mpv).",
    "Send listens to ListenBrainz. Token is stored in the system keyring (never in config).":
        "Envía lo que escuchas a ListenBrainz. El token se guarda en el llavero del sistema (nunca en la configuración).",
    "Get your token at https://listenbrainz.org/profile/ → API token. "
    "Stored in the keyring (no keyring: export SPT_LISTENBRAINZ_TOKEN).":
        "Consigue tu token en https://listenbrainz.org/profile/ → API token. "
        "Se guarda en el llavero (sin llavero: exporta SPT_LISTENBRAINZ_TOKEN).",
    'With a unit: "200 MB", "1 GB" (1 MB – 8 GB). Current: {}.':
        'Con unidad: "200 MB", "1 GB" (1 MB – 8 GB). Actual: {}.',
    "Every key of the app can be changed: pick an action, press Enter, then the new key. "
    "Clashes are refused, Backspace restores the default. Help (?) always shows the keys in use.":
        "Se puede cambiar cualquier tecla de la app: elige una acción, pulsa Enter y luego la tecla nueva. "
        "Los conflictos se rechazan y Retroceso restaura la tecla por defecto. La ayuda (?) muestra siempre las teclas en uso.",
    "Token: checking…": "Token: comprobando…",
    "Token: found ({}).": "Token: encontrado ({}).",
    "Token: not found. Get yours at https://listenbrainz.org/profile/ → API token":
        "Token: no encontrado. Consigue el tuyo en https://listenbrainz.org/profile/ → API token",
    "Key: checking…": "Clave: comprobando…",
    "Key: found ({}).": "Clave: encontrada ({}).",
    "Word-by-word lyrics source (Spicy Lyrics API; needs your own free key). "
    "Order: your files > Spicy Lyrics > LRCLIB. Pick one and press Enter.":
        "Fuente de letras palabra a palabra (API de Spicy Lyrics; necesita tu propia clave gratuita). "
        "Orden: tus archivos > Spicy Lyrics > LRCLIB. Elige una y pulsa Enter.",
    "Stored in the system keyring, never in spt_config.json (no keyring: export SPT_SPICY_LYRICS_KEY). "
    "Free key: developers.spicylyrics.org":
        "Se guarda en el llavero del sistema, nunca en spt_config.json (sin llavero: exporta SPT_SPICY_LYRICS_KEY). "
        "Clave gratuita: developers.spicylyrics.org",
    "Default visualizer mode when you press v. Shift+M still switches it while it is open. "
    "Pick one and press Enter.":
        "Modo por defecto del visualizador al pulsar v. Shift+M lo sigue cambiando mientras está abierto. "
        "Elige uno y pulsa Enter.",
    "Frames per second of the bars, {}-{}, or 0 for no limit (default {}). Lower uses less CPU. Current: {}. "
    "Enter saves and applies it.":
        "Fotogramas por segundo de las barras, {}-{}, o 0 para sin límite (por defecto {}). Menos gasta menos CPU. "
        "Actual: {}. Enter lo guarda y lo aplica.",
    "no limit": "sin límite",
    "Spotify paused {} s": "Spotify en pausa {} s",
    "{} does not let apps reorder the queue (only add to it).":
        "{} no deja a las apps reordenar la cola (solo añadir).",
    "{} does not let apps remove songs from the queue (only add to it).":
        "{} no deja a las apps quitar canciones de la cola (solo añadir).",
    "[b]{}[/b] does not let apps reorder the queue (only add to it).":
        "[b]{}[/b] no deja a las apps reordenar la cola (solo añadir).",
    "[b]{}[/b] does not let apps remove songs from the queue (only add to it).":
        "[b]{}[/b] no deja a las apps quitar canciones de la cola (solo añadir).",
    "[b]Queue:[/b] {}": "[b]Cola:[/b] {}",
    "Removed from the queue.": "Quitada de la cola.",
    "Spotify does not let apps reorder its queue, so the app rebuilds it: the song "
    "playing goes on from the same second, followed by the queue in your new order "
    "(and the rest of the playlist or album, as listed here). After it:\n"
    "  • Spotify plays a list, not \"the playlist\" any more (shuffle is switched off "
    "so your order stays);\n"
    "  • with shuffle on Spotify only shows about 20 songs: what comes after those is "
    "dropped (the radio at the end of the queue carries on);\n"
    "  • there may be a very short cut when it is applied.":
        "Spotify no deja a las apps reordenar su cola, así que la app la rehace: la canción que suena "
        "sigue desde el mismo segundo, seguida de la cola en tu nuevo orden (y el resto de la playlist o "
        "del álbum, como se ve aquí). Después:\n"
        "  • Spotify reproduce una lista, ya no «la playlist» (el aleatorio se apaga para que se mantenga "
        "tu orden);\n"
        "  • con el aleatorio activado Spotify solo enseña unas 20 canciones: lo que venga después se "
        "pierde (la radio al acabar la cola sigue);\n"
        "  • puede haber un corte muy breve al aplicarlo.",
    "Rebuild the queue": "Rehacer la cola",
    "Rebuild it, and do not ask again": "Rehacerla y no volver a preguntar",
    "Edit Spotify's queue": "Editar la cola de Spotify",
    "[b]Queue:[/b] applying the previous change…": "[b]Cola:[/b] aplicando el cambio anterior…",
    "(edited: applying in a moment…)": "(editada: se aplica en un momento…)",
    "nothing is playing on Spotify": "no suena nada en Spotify",
    "[b]Queue not changed:[/b] the song changed while you were editing; edit it again.":
        "[b]Cola sin cambios:[/b] la canción ha cambiado mientras editabas; vuelve a editarla.",
    "Edited queue": "Cola editada",
    "[b]Queue updated[/b] on Spotify ({} songs).": "[b]Cola actualizada[/b] en Spotify ({} canciones).",
    "Shuffle is now off so your order stays.": "El aleatorio queda desactivado para mantener tu orden.",
    "{} local files were left out (Spotify cannot queue them from here).":
        "{} archivos locales se han quedado fuera (Spotify no deja ponerlos en cola desde aquí).",
    "[b]Could not change Spotify's queue:[/b] {}": "[b]No se ha podido cambiar la cola de Spotify:[/b] {}",
    "Only the active provider (default; start with * to search everywhere)":
        "Solo el proveedor activo (por defecto; empieza con * para buscar en todos)",
    "Every provider at once": "Todos los proveedores a la vez",
    "Start a search with * (e.g. * daft punk) to look for songs in every provider you have "
    "set up at once; each result says where it is, and playing one from another provider "
    "switches to it. Or make it the default here.":
        "Empieza una búsqueda con * (p. ej. * daft punk) para buscar canciones en todos los proveedores que "
        "tengas configurados a la vez; cada resultado dice dónde está, y al reproducir uno de otro proveedor "
        "se cambia a él. O hazlo el comportamiento por defecto aquí.",
    "[b]Search:[/b] every provider": "[b]Búsqueda:[/b] todos los proveedores",
    "[b]Search:[/b] active provider": "[b]Búsqueda:[/b] proveedor activo",
    "Everywhere: {} · {} songs": "En todas partes: {} · {} canciones",
    "(no answer: {})": "(sin respuesta: {})",
    "(Spicy Lyrics: kept for 30 days)": "(Spicy Lyrics: se guarda 30 días)",
    "[b]Nothing found anywhere for[/b] {}": "[b]No se ha encontrado nada en ningún sitio para[/b] {}",
    "[b]{}[/b] is on {}: switching provider to play it…": "[b]{}[/b] está en {}: cambiando de proveedor para reproducirla…",
    "[b]Could not play it:[/b] {}": "[b]No se ha podido reproducir:[/b] {}",
    "[b]{}[/b] is on {}: press Enter to switch to it and play it. Other actions need that provider active.":
        "[b]{}[/b] está en {}: pulsa Enter para cambiar a ese proveedor y reproducirla. Las demás acciones necesitan ese proveedor activo.",
    "Source": "Origen",
    "Crossfade": "Fundido",
    "Seconds the end of a song overlaps the next one, 0-12 (0 = off, the default). Recommended: 4-8. "
    "Providers that play through mpv (YouTube Music, Subsonic, Jellyfin, local files); Spotify has its own in the "
    "Spotify app. Current: {} s.":
        "Segundos que el final de una canción se solapa con la siguiente, 0-12 (0 = desactivado, por defecto). "
        "Recomendado: 4-8. Proveedores que suenan con mpv (YouTube Music, Subsonic, Jellyfin, archivos locales); Spotify "
        "tiene el suyo en la app de Spotify. Actual: {} s.",
    "[b]Invalid crossfade.[/b] Use whole seconds between {} and {} (0 = off).":
        "[b]Fundido no válido.[/b] Usa segundos enteros entre {} y {} (0 = desactivado).",
    "[b]Crossfade:[/b] off": "[b]Fundido:[/b] desactivado",
    "[b]Crossfade:[/b] {} s": "[b]Fundido:[/b] {} s",
    "Skip": "Saltar", "Create": "Crear", "doubtful": "dudosa",
    "same track as another song": "misma canción que otra", "chosen by you": "elegida por ti", "skipped": "saltada",
    "{} songs need a look before {} is created on {}.": "{} canciones necesitan un vistazo antes de crear {} en {}.",
    "Enter choose the right song · x skip / keep · C create the playlist · Esc cancel":
        "Enter elegir la canción correcta · x saltar / mantener · C crear la playlist · Esc cancelar",
    "Check the copy": "Revisa la copia",
    "Searching…": "Buscando…",
    "Enter use this song · Esc back": "Enter usar esta canción · Esc volver",
    "Nothing found.": "No se ha encontrado nada.",
    "Skip this song": "Saltar esta canción",
    "[b]Copy of {} cancelled.[/b]": "[b]Copia de {} cancelada.[/b]",
    "[b]Every song was skipped:[/b] nothing to create.": "[b]Se han saltado todas las canciones:[/b] no hay nada que crear.",
    "No active Spotify device: play something first.": "No hay ningún dispositivo de Spotify activo: pon algo primero.",
    "that device": "ese dispositivo",
    "{} does not let other apps change its volume (Spotify's rule for that device): use its own volume.":
        "{} no deja que otras apps cambien su volumen (norma de Spotify para ese dispositivo): usa su propio volumen.",
    "{} refused the volume change (it does not allow remote volume).":
        "{} ha rechazado el cambio de volumen (no permite volumen remoto).",
    "The volume could not be changed ({}).": "No se ha podido cambiar el volumen ({}).",
    "[b]Volume:[/b] {}": "[b]Volumen:[/b] {}",
    "The queue changed meanwhile: try again.": "La cola ha cambiado mientras tanto: inténtalo otra vez.",
    "[b]This provider cannot create playlists.[/b]": "[b]Este proveedor no puede crear playlists.[/b]",
    "[b]The queue is empty.[/b]": "[b]La cola está vacía.[/b]",
    "Queue {}": "Cola {}",
    "Saved from the queue in spt-tui": "Guardada desde la cola en spt-tui",
    "could not create it": "no se ha podido crear",
    "could not add the songs": "no se han podido añadir las canciones",
    "[b]Could not save the queue:[/b] {}": "[b]No se ha podido guardar la cola:[/b] {}",
    "[b]Queue saved[/b] as the playlist {} (1 song).": "[b]Cola guardada[/b] como la playlist {} (1 canción).",
    "[b]Queue saved[/b] as the playlist {} ({} songs).": "[b]Cola guardada[/b] como la playlist {} ({} canciones).",
    "Move up": "Subir", "Move down": "Bajar", "Remove": "Quitar", "Save queue": "Guardar cola",
    "Move the highlighted song (Queue, own playlist), playlist or Library entry up":
        "Subir lo marcado: canción (cola, playlist propia), playlist o entrada de Biblioteca",
    "Move the highlighted song (Queue, own playlist), playlist or Library entry down":
        "Bajar lo marcado: canción (cola, playlist propia), playlist o entrada de Biblioteca",
    "[b]{}[/b] does not let apps reorder this playlist.": "[b]{}[/b] no deja que las apps reordenen esta playlist.",
    "Songs can only be reordered in the playlist's own order (press [b]s[/b] to cycle back to it).":
        "Solo se reordena en el orden propio de la playlist (pulsa [b]s[/b] hasta volver a él).",
    "Clear the filter (/) to reorder the songs.": "Quita el filtro (/) para reordenar las canciones.",
    "This playlist is not yours: it cannot be reordered.": "Esta playlist no es tuya: no se puede reordenar.",
    "[b]Could not reorder:[/b] {}": "[b]No se pudo reordenar:[/b] {}",
    "the server refused it": "el servidor lo rechazó",
    "Reordering this playlist is not available here.": "Reordenar esta playlist no está disponible aquí.",
    "The playlist changed on the server: reload it (Ctrl+R).": "La playlist cambió en el servidor: recárgala (Ctrl+R).",
    "Queue view: remove the highlighted song": "Vista de cola: quitar la canción marcada",
    "Queue view: save the queue as a new playlist": "Vista de cola: guardar la cola como playlist nueva",
    "Steps, resume session, media keys": "Pasos, reanudar sesión, teclas multimedia",
    "Media keys (MPRIS)": "Teclas multimedia (MPRIS)",
    "Shows the app to the system as a media player. Linux: the keyboard's media keys, playerctl "
    "(player name spt_tui), waybar and other widgets see what plays and control it. Windows: the "
    "media keys, the media box next to the volume one and the lock screen. macOS: the media keys, Control "
    "Center's Now Playing and the lock screen (PyObjC, installed with the app). "
    "If the Spotify desktop app is open too, you may see both players.":
        "Presenta la app al sistema como reproductor. Linux: las teclas multimedia del teclado, playerctl "
        "(reproductor spt_tui), waybar y otros widgets ven lo que suena y lo controlan. Windows: las teclas "
        "multimedia, el recuadro multimedia junto al del volumen y la pantalla de bloqueo. macOS: las teclas "
        "multimedia, «Está sonando» del Centro de control y la pantalla de bloqueo (PyObjC, se instala con "
        "la app). Si también está "
        "abierta la app de escritorio de Spotify, puedes ver los dos reproductores.",
    "On (default)": "Activado (por defecto)",
    "[b]Media keys:[/b] on": "[b]Teclas multimedia:[/b] activadas",
    "[b]Media keys:[/b] off": "[b]Teclas multimedia:[/b] desactivadas",
    "[b]Media keys:[/b] could not start (see the log)":
        "[b]Teclas multimedia:[/b] no se han podido activar (mira el log)",
    "ListenBrainz, Last.fm, Discord": "ListenBrainz, Last.fm, Discord",
    "On (show what you listen to on your Discord profile)": "Activado (enseña lo que escuchas en tu perfil de Discord)",
    "Application ID (numbers)": "Application ID (números)",
    "Application ID": "Application ID",
    "Shows \"Listening to …\" with the song, the artist, the cover and the time on your "
    "Discord profile while the Discord app is open. Discord needs an application of yours "
    "(free, one minute): 1. open https://discord.com/developers/applications → New "
    "Application, name it as you want it shown (e.g. spt-tui); 2. copy its "
    "Application ID here; 3. turn it on below.":
        "Enseña «Escuchando …» con la canción, el artista, la carátula y el tiempo en tu perfil de Discord "
        "mientras la app de Discord está abierta. Discord necesita una aplicación tuya (gratis, un minuto): "
        "1. abre https://discord.com/developers/applications → New Application y ponle el nombre que quieras "
        "que salga (p. ej. spt-tui); 2. copia aquí su Application ID; 3. actívalo abajo.",
    "Current: {}. Not a secret; Enter saves it.": "Actual: {}. No es secreto; Enter lo guarda.",
    "[b]That is not an Application ID[/b]: it is a long number from the Discord developer portal.":
        "[b]Eso no es un Application ID[/b]: es un número largo del portal de desarrolladores de Discord.",
    "[b]Discord application saved.[/b]": "[b]Aplicación de Discord guardada.[/b]",
    "Turn it on below.": "Actívalo abajo.",
    "[b]Discord:[/b] paste your Application ID above first.": "[b]Discord:[/b] pega antes tu Application ID arriba.",
    "[b]Discord:[/b] on": "[b]Discord:[/b] activado",
    "[b]Discord:[/b] off": "[b]Discord:[/b] desactivado",
    "Keep playing: a radio from the last song (default)": "Seguir sonando: una radio de la última canción (por defecto)",
    "Stop": "Parar",
    "When the queue ends: keep playing songs like the last one (a radio, as Spotify does), "
    "or stop. Spotify's own Autoplay, if it is on in the Spotify app, takes over first.":
        "Cuando se acaba la cola: seguir con canciones parecidas a la última (una radio, como hace Spotify) "
        "o parar. Si la reproducción automática de la app de Spotify está activada, esa va primero.",
    "[b]When the queue ends:[/b] {}": "[b]Al acabar la cola:[/b] {}",
    "radio from the last song": "radio de la última canción",
    "stop": "parar",
    "the last song": "la última canción",
    "the radio came back empty": "la radio ha llegado vacía",
    "[b]Queue finished:[/b] playing a radio from {}.": "[b]Cola terminada:[/b] sonando una radio de {}.",
    "[b]Queue finished.[/b] The radio could not start ({}).": "[b]Cola terminada.[/b] No se ha podido empezar la radio ({}).",
    "Spotify requests": "Peticiones a Spotify",
    "While playing": "Sonando",
    "While paused": "En pausa",
    "Spotify limits how many requests an app may send; going over it pauses the app's "
    "updates for a while. The bar and the lyrics keep moving on their own between checks: "
    "these values only decide how soon you see changes made somewhere else (your phone, "
    "another app). After your own play / skip / seek, and when a song ends, the app "
    "checks right away whatever you set here.":
        "Spotify limita cuántas peticiones puede hacer una app; si se pasa, la app deja de actualizarse "
        "un rato. La barra y las letras siguen avanzando solas entre consultas: estos valores solo deciden "
        "cuánto tardas en ver los cambios hechos en otro sitio (el móvil, otra app). Después de tus propios "
        "play / salto / seek, y cuando acaba una canción, la app consulta enseguida pongas lo que pongas aquí.",
    "Seconds between checks while music plays, {}-{} (default {}). Recommended: 5-10. "
    "Below 3 you may hit the limit. Current: {} s.":
        "Segundos entre consultas mientras suena música, {}-{} (por defecto {}). Recomendado: 5-10. "
        "Por debajo de 3 puedes llegar al límite. Actual: {} s.",
    "Seconds between checks when paused or nothing plays, {}-{} (default {}). Recommended: 15-30; raise it "
    "if Spotify warns about too many requests. Current: {} s.":
        "Segundos entre consultas en pausa o sin nada sonando, {}-{} (por defecto {}). Recomendado: 15-30; "
        "súbelo si Spotify avisa de demasiadas peticiones. Actual: {} s.",
    "[b]Invalid interval.[/b] Use seconds between {} and {}.":
        "[b]Intervalo no válido.[/b] Usa segundos entre {} y {}.",
    "[b]Spotify is checked every {} s while playing.[/b]":
        "[b]Spotify se consulta cada {} s mientras suena.[/b]",
    "[b]Spotify is checked every {} s while paused.[/b]":
        "[b]Spotify se consulta cada {} s en pausa.[/b]",
    "Installed via: {}. Versions: checking…": "Instalado con: {}. Versiones: comprobando…",
    "yt-dlp is not installed.": "yt-dlp no está instalado.",
    "YouTube changes often and yt-dlp is fixed upstream within days. Update it here; "
    "it applies to the next track, no restart. Pick one and press Enter.":
        "YouTube cambia a menudo y yt-dlp se arregla en pocos días. Actualízalo aquí; "
        "se aplica a la siguiente canción, sin reiniciar. Elige una opción y pulsa Enter.",
    "Installed {}: up to date.": "Instalada la {}: al día.",
    "Installed {} (could not check the latest version, offline?).":
        "Instalada la {} (no se pudo comprobar la última versión, ¿sin conexión?).",
    'Installed {}; {} is available (pick "Install or update…").':
        'Instalada la {}; está disponible la {} (elige «Instalar o actualizar…»).',
    'With a unit: "500 MB", "1 GB" ({} – {}). Current: {}. Older copies are deleted first when it is full.{}':
        'Con unidad: "500 MB", "1 GB" ({} – {}). Actual: {}. Cuando se llena se borran primero las copias más antiguas.{}',
    "Navidrome has no upload of its own: the files go to a WebDAV server that exposes its music folder "
    "(e.g. rclone serve webdav), and the Subsonic server above makes it rescan. Library > Send to Navidrome (or u) uploads and imports.":
        "Navidrome no tiene subida propia: los archivos van a un servidor WebDAV que expone su carpeta de música "
        "(p. ej. rclone serve webdav), y el servidor Subsonic de arriba la vuelve a escanear. Biblioteca > Enviar a "
        "Navidrome (o u) sube e importa.",
    "Folder that is Navidrome's music folder. Current: {}": "Carpeta que es la carpeta de música de Navidrome. Actual: {}",
    "Empty if the server has no login. Current: {}": "Vacío si el servidor no pide usuario. Actual: {}",
    "Stored in the system keyring, never in spt_config.json (no keyring: export SPT_WEBDAV_PASSWORD).":
        "Se guarda en el llavero del sistema, nunca en spt_config.json (sin llavero: exporta SPT_WEBDAV_PASSWORD).",
    "Background: {}. Choose one and press Enter; it applies now. "
    "Transparent works best with a terminal that has opacity/blur.":
        "Fondo: {}. Elige uno y pulsa Enter; se aplica al momento. "
        "El transparente queda mejor en un terminal con opacidad/desenfoque.",
    "Colour of the frames, titles and selection. Pick one and press Enter, or type your own below.":
        "Color de los marcos, títulos y selección. Elige uno y pulsa Enter, o escribe el tuyo debajo.",
    "Hex like #ff7eb6 (or a name above). Current: {}. Enter applies it.":
        "Hexadecimal como #ff7eb6 (o un nombre de arriba). Actual: {}. Enter lo aplica.",
    "The bar at the bottom with the keys (q, esc, /, space…). Help (?) lists them all. "
    "Off by default: messages then show on the bottom border of Now Playing.":
        "La barra de abajo con las teclas (q, esc, /, espacio…). La ayuda (?) las lista todas. "
        "Apagada por defecto: los mensajes salen entonces en el borde inferior de Now Playing.",
    'The title bar at the top ("spt-tui — provider"). Pick one and press Enter; it applies now.':
        'La barra de título de arriba ("spt-tui — proveedor"). Elige una opción y pulsa Enter; se aplica al momento.',
    "Small cover of the playing track at the left of the Now Playing bar "
    "(3 rows tall; sharp in kitty/ghostty/wezterm, blocky elsewhere). `i` shows a bigger one with the name.":
        "Carátula pequeña de lo que suena a la izquierda de la barra Now Playing "
        "(3 filas de alto; nítida en kitty/ghostty/wezterm, a bloques en el resto). `i` muestra una más grande con el nombre.",
    "Active: {}. Choose one and press Enter to switch now (no restart). Also P from any view.":
        "Activo: {}. Elige uno y pulsa Enter para cambiar ya (sin reiniciar). También con P desde cualquier vista.",
    "Current: {}": "Actual: {}",
    "Stored in the system keyring, never in spt_config.json (no keyring: export SPT_SUBSONIC_PASSWORD). "
    "Then pick subsonic above to apply.":
        "Se guarda en el llavero del sistema, nunca en spt_config.json (sin llavero: exporta SPT_SUBSONIC_PASSWORD). "
        "Después elige subsonic arriba para aplicarlo.",
    "0.5 to 2 (1 = normal; the pitch is kept). Current: {}×. Keys , and . change it by 0.05, = resets it.":
        "De 0.5 a 2 (1 = normal; se conserva el tono). Actual: {}×. Las teclas , y . la cambian de 0.05 en 0.05, = la restablece.",
    "Last.fm: checking…": "Last.fm: comprobando…",
    "Last.fm: connected{}.": "Last.fm: conectado{}.",
    "Last.fm: API key saved, not connected yet (run steps 1 and 2).":
        "Last.fm: clave de API guardada, aún sin conectar (haz los pasos 1 y 2).",
    "Last.fm: not set up.": "Last.fm: sin configurar.",
    "Scrobbles go to Last.fm as well when it is connected. Create an API account at "
    "https://www.last.fm/api/account/create (any name, no callback URL) and copy its API key and shared "
    "secret here; then run the two steps below. Everything is kept in the system keyring.":
        "Los scrobbles van también a Last.fm cuando está conectado. Crea una cuenta de API en "
        "https://www.last.fm/api/account/create (cualquier nombre, sin URL de callback) y copia aquí su clave de API "
        "y su secreto compartido; después haz los dos pasos de abajo. Todo se guarda en el llavero del sistema.",
    "From your Last.fm API account.": "De tu cuenta de API de Last.fm.",
    "Same page, below the key.": "En la misma página, debajo de la clave.",
    "The history never leaves this computer (history.jsonl in the data folder) and counts every provider.":
        "El historial no sale de este equipo (history.jsonl en la carpeta de datos) y cuenta todos los proveedores.",
    "Which providers scrobble to ListenBrainz / Last.fm (Space toggles). Spotify is off by default: "
    "Spotify can scrobble by itself and you would get every play twice.":
        "Qué proveedores hacen scrobble a ListenBrainz / Last.fm (Espacio lo cambia). Spotify viene desactivado: "
        "Spotify puede hacer scrobble por su cuenta y tendrías cada reproducción dos veces.",
    "Client ID: {} · sign-in: {}. Leave the client secret empty there to sign in with PKCE.":
        "Client ID: {} · inicio de sesión: {}. Deja ahí vacío el client secret para entrar con PKCE.",
    "Current: {} ({}). Several folders: separate them with '{}'. Then choose the provider 'local' above.":
        "Actual: {} ({}). Varias carpetas: sepáralas con '{}'. Después elige el proveedor 'local' arriba.",
    "Where exported playlists go (key W: .m3u8 + .json; Shift+W copies a playlist to another provider). "
    "Current: {}. To import a file, type its path in Library > Import Playlists.":
        "Dónde se guardan las playlists exportadas (tecla W: .m3u8 + .json; Shift+W copia una playlist a otro proveedor). "
        "Actual: {}. Para importar un archivo, escribe su ruta en Biblioteca > Importar playlists.",

    # --- status line (Settings) ---
    "[b]Gapless playback:[/b] {}": "[b]Reproducción sin pausas:[/b] {}",
    "[b]Normalization:[/b] {}": "[b]Normalización:[/b] {}",
    "[b]Resume session:[/b] {}": "[b]Reanudar sesión:[/b] {}",
    "[b]Scrobbling:[/b] {}": "[b]Scrobbling:[/b] {}",
    "[b]Equalizer:[/b] {}": "[b]Ecualizador:[/b] {}",
    "[b]Speed:[/b] {}×": "[b]Velocidad:[/b] {}×",
    "[b]Listening history:[/b] {}": "[b]Historial de escucha:[/b] {}",
    "[b]Visualizer default:[/b] {}": "[b]Visualizador por defecto:[/b] {}",
    "[b]Language:[/b] {}": "[b]Idioma:[/b] {}",
    "[b]Scanning the music folder…[/b]": "[b]Escaneando la carpeta de música…[/b]",
    "[b]{} tracks[/b] in the music folder.": "[b]{} canciones[/b] en la carpeta de música.",
    "[b]Scan failed:[/b] {}": "[b]Falló el escaneo:[/b] {}",
    "[b]Not a folder:[/b] {}": "[b]No es una carpeta:[/b] {}",
    "[b]Cannot use that folder:[/b] {}": "[b]No se puede usar esa carpeta:[/b] {}",
    "[b]Music folder saved.[/b] Choose the provider 'local' (P) to use it.":
        "[b]Carpeta de música guardada.[/b] Elige el proveedor 'local' (P) para usarla.",
    "[b]Choose the provider 'local' first[/b] (P): the folder is scanned when it starts.":
        "[b]Elige primero el proveedor 'local'[/b] (P): la carpeta se escanea al arrancarlo.",
    "[b]Playlists will be exported to[/b] {}": "[b]Las playlists se exportarán a[/b] {}",
    "[b]Speed must be a number between 0.5 and 2.[/b]": "[b]La velocidad debe ser un número entre 0.5 y 2.[/b]",
    "[b]Could not save it:[/b] no keyring available.": "[b]No se pudo guardar:[/b] no hay llavero disponible.",
    "[b]Save the Last.fm API key and secret first.[/b]": "[b]Guarda primero la clave de API y el secreto de Last.fm.[/b]",
    "[b]Run step 1 first.[/b]": "[b]Haz primero el paso 1.[/b]",
    "[b]Could not save the Last.fm session.[/b]": "[b]No se pudo guardar la sesión de Last.fm.[/b]",
    "[b]Last.fm connected[/b]{}.": "[b]Last.fm conectado[/b]{}.",
    "[b]yt-dlp {} is available[/b] (you have {}). Settings > yt-dlp to update.":
        "[b]Hay yt-dlp {} disponible[/b] (tienes la {}). Ajustes > yt-dlp para actualizar.",

    # --- first run: Connect Spotify ---
    "♫ Connect Spotify": "♫ Conectar Spotify",
    "Step 1 of 2 · Your Spotify app": "Paso 1 de 2 · Tu app de Spotify",
    "Spotify asks every user for their own (free) developer app. It takes a minute:":
        "Spotify pide a cada usuario su propia app de desarrollador (gratis). Es un minuto:",
    "  [b]1.[/b] Open [$accent]{}[/]  [$text-muted](Ctrl+O opens it)[/]\n"
    "  [b]2.[/b] Create app → Redirect URI [$accent]{}[/] → tick [b]Web API[/b]\n"
    "  [b]3.[/b] In the app's Settings, copy the Client ID and the Client secret here":
        "  [b]1.[/b] Abre [$accent]{}[/]  [$text-muted](Ctrl+O la abre)[/]\n"
        "  [b]2.[/b] Create app → Redirect URI [$accent]{}[/] → marca [b]Web API[/b]\n"
        "  [b]3.[/b] En Settings de la app, copia aquí el Client ID y el Client secret",
    "32 letters and digits": "32 letras y números",
    "e.g. {}": "p. ej. {}",
    "Optional: leave empty to sign in with PKCE": "Opcional: déjalo vacío para entrar con PKCE",
    "Continue": "Continuar",
    "Use another provider": "Usar otro proveedor",
    "Enter continue · ↑↓ Tab move · ←→ buttons · Ctrl+O dashboard · Ctrl+L language · Esc close":
        "Enter continuar · ↑↓ Tab mover · ←→ botones · Ctrl+O panel de Spotify · Ctrl+L idioma · Esc cerrar",
    "Step 2 of 2 · Allow access": "Paso 2 de 2 · Dar acceso",
    "Your browser has opened Spotify's permission page.": "Tu navegador ha abierto la página de permisos de Spotify.",
    "Open this address in your browser (Ctrl+O tries again):":
        "Abre esta dirección en tu navegador (Ctrl+O lo vuelve a intentar):",
    "Accept it and this screen continues by itself.": "Acéptalo y esta pantalla sigue sola.",
    "Accept it; the browser then shows an address it cannot open — that is expected. "
    "Copy that address and paste it below.":
        "Acéptalo; el navegador mostrará entonces una dirección que no puede abrir: es lo esperado. "
        "Copia esa dirección y pégala abajo.",
    "…or paste the address the browser ended on, then Enter":
        "…o pega la dirección en la que acabó el navegador y pulsa Enter",
    "⏳ Waiting for Spotify…": "⏳ Esperando a Spotify…",
    "⏳ Signing in…": "⏳ Iniciando sesión…",
    "Change credentials": "Cambiar credenciales",
    "Ctrl+O open the page again · Enter confirm a pasted address · ↑↓ Tab move · Esc close":
        "Ctrl+O abrir la página otra vez · Enter confirmar la dirección pegada · ↑↓ Tab mover · Esc cerrar",
    "Those credentials did not work. Check them and try again.":
        "Esas credenciales no funcionaron. Revísalas e inténtalo de nuevo.",
    "Spotify did not grant access (you pressed Cancel?). Press Ctrl+O to try again.":
        "Spotify no dio acceso (¿pulsaste Cancelar?). Pulsa Ctrl+O para intentarlo de nuevo.",
    "Spotify rejected it. Check the Client secret and that the Redirect URI here "
    "is exactly the one in the dashboard, then try again.":
        "Spotify lo rechazó. Revisa el Client secret y que la Redirect URI de aquí "
        "sea exactamente la del panel, e inténtalo de nuevo.",
    "Nothing pasted yet.": "Aún no has pegado nada.",
    "Client ID is empty.": "El Client ID está vacío.",
    "{} must not contain spaces.": "{} no puede llevar espacios.",
    "{} looks too short: copy the whole value from the dashboard.":
        "{} parece demasiado corto: copia el valor entero del panel.",
    "Redirect URI is empty.": "La Redirect URI está vacía.",
    "Client ID and Client secret are the same value: copy each from its own field.":
        "El Client ID y el Client secret son el mismo valor: copia cada uno de su campo.",
    "Redirect URI must look like http://127.0.0.1:9999/callback":
        "La Redirect URI debe ser del estilo http://127.0.0.1:9999/callback",
    "Spotify no longer accepts 'localhost': use http://127.0.0.1:<port>/… instead.":
        "Spotify ya no acepta 'localhost': usa http://127.0.0.1:<puerto>/…",
    "A plain http:// redirect is only allowed for 127.0.0.1 (use https:// otherwise).":
        "Una redirección http:// sin cifrar solo se permite para 127.0.0.1 (si no, usa https://).",
    "Could not open the browser: copy the address shown above.":
        "No se pudo abrir el navegador: copia la dirección de arriba.",
    "Could not open the browser: go to {}": "No se pudo abrir el navegador: ve a {}",
    "[b]Signed in to Spotify.[/b]": "[b]Sesión iniciada en Spotify.[/b]",
    "[b]The {} was NOT saved:[/b] no keyring, or it is locked / did not answer. Unlock it and try again, or export {} instead.":
        "[b]No se ha guardado ({}):[/b] no hay llavero, o está bloqueado / no ha respondido. Desbloquéalo y prueba otra vez, o exporta {}.",
    "password": "contraseña",
    "key": "clave",
    "token": "token",
    "[b]Signed in to Spotify.[/b] Press [b]P[/b] to switch to it.": "[b]Sesión iniciada en Spotify.[/b] Pulsa [b]P[/b] para cambiar a Spotify.",
    "[b]Not signed in to Spotify.[/b] Press [b]<[/b] (Settings) to connect, or [b]P[/b] to pick another provider.":
        "[b]Sin sesión en Spotify.[/b] Pulsa [b]<[/b] (Ajustes) para conectar, o [b]P[/b] para elegir otro proveedor.",

    # --- Help: sections and key descriptions ---
    "Navigation": "Navegación", "Views": "Vistas", "Library & playlists": "Biblioteca y playlists", "App": "Aplicación",
    "Menu": "Menú", "Up": "Arriba", "Down": "Abajo", "Open/Play": "Abrir/Reproducir", "Sidebar": "Barra lateral",
    "Refresh": "Recargar", "Play/Pause": "Reproducir/Pausa", "Next": "Siguiente", "Prev/Restart": "Anterior/Reiniciar",
    "Mute": "Silenciar", "Repeat": "Repetir", "Shuffle": "Aleatorio", "Speed -": "Velocidad -", "Speed +": "Velocidad +",
    "Speed 1×": "Velocidad 1×", "Queue": "Cola", "Queue view": "Ver cola", "Lyrics -0.25s": "Letras -0.25s",
    "Lyrics +0.25s": "Letras +0.25s", "Lyrics -1s": "Letras -1s", "Lyrics +1s": "Letras +1s", "Mirror": "Espejo",
    "Stats": "Estadísticas", "Devices": "Dispositivos", "Server browse": "Explorar servidor", "Favorite": "Favorito",
    "Add to Playlist": "Añadir a playlist", "Sort": "Ordenar", "Sort ↑↓": "Orden ↑↓", "Delete": "Borrar",
    "Import Playlist": "Importar playlist", "Export": "Exportar", "Copy to…": "Copiar a…",
    "Offline": "Sin conexión", "Download all": "Descargar todo", "Upload to Navidrome": "Subir a Navidrome",
    "Provider": "Proveedor", "Settings": "Ajustes", "Quit": "Salir",
    "Back: cancel what is open, then return to the main menu":
        "Atrás: cancela lo que esté abierto y vuelve al menú principal",
    "Open / play the highlighted item": "Abrir / reproducir el elemento resaltado",
    "Search · on an open list, filter its rows": "Buscar · en una lista abierta, filtra sus filas",
    "Hide / show the left sidebar": "Ocultar / mostrar la barra lateral",
    "Reload the open view": "Recargar la vista abierta",
    "Play / pause": "Reproducir / pausar",
    "Next track": "Canción siguiente",
    "Previous track (restarts the current one first)": "Canción anterior (primero reinicia la actual)",
    "Seek back (seconds set in Settings)": "Retroceder (segundos definidos en Ajustes)",
    "Seek forward": "Avanzar",
    "Seek -": "Retroceder",
    "no soloist program in the archive": "el archivo no trae el programa soloist",
    "Soloist is running: stop the playback or close spt, then try again": "Soloist está en marcha: para la reproducción o cierra spt y vuelve a intentarlo",
    "the archive is damaged or unfinished": "el archivo está dañado o incompleto",
    "Spotify has no Soloist build for this computer": "Spotify no tiene Soloist para este equipo",
    "the download is far bigger than Soloist": "la descarga es mucho mayor que Soloist",
    "Seek +": "Avanzar",
    "Volume down": "Bajar volumen", "Volume up": "Subir volumen", "Mute / unmute": "Silenciar / quitar silencio",
    "Repeat: off → list → track": "Repetir: no → lista → canción",
    "Shuffle on / off": "Aleatorio sí / no",
    "Equalizer: next preset (mpv providers)": "Ecualizador: siguiente preajuste (proveedores con mpv)",
    "Playback speed down 0.05×": "Bajar la velocidad 0.05×", "Playback speed up 0.05×": "Subir la velocidad 0.05×",
    "Playback speed back to 1×": "Volver a velocidad 1×",
    "Add the highlighted track to the queue (plays next)": "Añadir la canción resaltada a la cola (suena después)",
    "Radio from the highlighted track, artist or playlist": "Radio a partir de la canción, artista o playlist resaltada",
    "Lyrics (synced when available)": "Letras (sincronizadas si las hay)",
    "Lyrics: line by line ⇄ karaoke (word by word)": "Letras: línea a línea ⇄ karaoke (palabra a palabra)",
    "Lyrics: shift 0.25 s earlier for this song": "Letras: adelantar 0.25 s en esta canción",
    "Lyrics: shift 0.25 s later": "Letras: retrasar 0.25 s",
    "Lyrics: shift 1 s earlier": "Letras: adelantar 1 s", "Lyrics: shift 1 s later": "Letras: retrasar 1 s",
    "Lyrics: save them with the offset applied as your own .lrc":
        "Letras: guardarlas con el desfase aplicado como tu propio .lrc",
    "Save lyrics": "Guardar letras",
    "[b]No lyrics to save.[/b] Open the lyrics (l) of a song that has them.":
        "[b]No hay letras que guardar.[/b] Abre las letras (l) de una canción que las tenga.",
    "[b]These lyrics have no timing[/b]: there is nothing to sync.":
        "[b]Estas letras no tienen tiempos[/b]: no hay nada que sincronizar.",
    "[b]Cannot save:[/b] the song has no id or title.": "[b]No se puede guardar:[/b] la canción no tiene id ni título.",
    "[b]Could not save the lyrics:[/b] {}": "[b]No se han podido guardar las letras:[/b] {}",
    "[b]Lyrics saved[/b] with the offset applied ({} s): {}":
        "[b]Letras guardadas[/b] con el desfase aplicado ({} s): {}",
    "Visualizer (cava, real system audio)": "Visualizador (cava, audio real del sistema)",
    "Visualizer: mirrored ⇄ plain bars": "Visualizador: espejo ⇄ barras simples",
    "Cover art of what is playing, full panel": "Carátula de lo que suena, a panel completo",
    "Listening stats: your local history, top tracks and artists":
        "Estadísticas de escucha: tu historial local, canciones y artistas más escuchados",
    "Devices (transfer playback)": "Dispositivos (transferir la reproducción)",
    "Server Library: next view": "Biblioteca del servidor: siguiente vista",
    "Like / unlike · save or follow an album, artist, playlist":
        "Me gusta / quitar · guardar o seguir un álbum, artista o playlist",
    "Add the track (or a whole album / playlist) to a playlist":
        "Añadir la canción (o un álbum / playlist entero) a una playlist",
    "Sort the open list (next column)": "Ordenar la lista abierta (siguiente columna)",
    "Reverse the sort": "Invertir el orden",
    "Delete the playlist / remove the item": "Borrar la playlist / quitar el elemento",
    "Import playlists": "Importar playlists",
    "Export the highlighted / open playlist to .m3u8 and .json": "Exportar la playlist resaltada / abierta a .m3u8 y .json",
    "Copy the playlist to another provider (songs matched by search)":
        "Copiar la playlist a otro proveedor (las canciones se buscan una a una)",
    "Download the highlighted song (again: delete the copy)": "Descargar la canción resaltada (otra vez: borra la copia)",
    "Download every song of the open list": "Descargar todas las canciones de la lista abierta",
    "[b]The Subsonic server does not answer at that address.[/b] Check the URL, the port (Navidrome is usually :4533) and that the server is on.":
        "[b]El servidor Subsonic no responde en esa dirección.[/b] Revisa la URL, el puerto (Navidrome suele ir en el :4533) y que el servidor esté encendido.",
    "[b]That address does not answer like Navidrome or Subsonic[/b] (is it the WebDAV one? Navidrome is usually on port 4533). Libraries, playlists and imports will fail until it is right.":
        "[b]Esa dirección no responde como Navidrome ni Subsonic[/b] (¿es la del WebDAV? Navidrome suele ir en el puerto 4533). Las bibliotecas, playlists e importaciones fallarán hasta que sea correcta.",
    "{} songs in a row failed (last: {}). Check the connection and try again: what already arrived stays.":
        "{} canciones seguidas han fallado (última: {}). Revisa la conexión y vuelve a probar: lo que ya llegó se queda.",
    "not started (the job stopped before it)": "sin empezar (el trabajo se paró antes)",
    "No import or upload is running.":
        "No hay ninguna importación ni subida en marcha.",
    "{} cancel":
        "{} cancela",
    "[b]An import is already running[/b] (Ctrl+X cancels it).":
        "[b]Ya hay una importación en marcha[/b] (Ctrl+X la cancela).",
    "[b]A Navidrome job is already running[/b] (Ctrl+X cancels it).":
        "[b]Ya hay un trabajo de Navidrome en marcha[/b] (Ctrl+X lo cancela).",
    "[b]Import from Spotify[/b]\n\nChoose what to import in the window (Esc closes it).":
        "[b]Importar desde Spotify[/b]\n\nElige qué importar en la ventana (Esc la cierra).",
    "[b]Importing from Spotify…[/b]\n\nProgress is on the bottom border of the player. Ctrl+X cancels; a later import resumes from where it stopped.":
        "[b]Importando desde Spotify…[/b]\n\nEl progreso está en el borde inferior del reproductor. Ctrl+X cancela; una importación posterior continúa donde se quedó.",
    "Stopping after this song… (what is on the server stays; run it again to resume)":
        "Parando tras esta canción… (lo que está en el servidor se queda; vuelve a lanzarlo para continuar)",
    "Uploading {} song(s) to Navidrome…":
        "Subiendo {} canción(es) a Navidrome…",
    "Reading your music folder…":
        "Leyendo tu carpeta de música…",
    "Uploading {}/{}: {}":
        "Subiendo {}/{}: {}",
    "Importing into Navidrome… (a later run resumes)":
        "Importando a Navidrome… (una pasada posterior continúa)",
    "Cancelling the import… (what is done so far is kept)":
        "Cancelando la importación… (lo hecho hasta ahora se conserva)",
    "Cancel the running import / upload to Navidrome (what is done stays)":
        "Cancelar la importación / subida a Navidrome en marcha (lo hecho se queda)",
    "Cancel job":
        "Cancelar trabajo",
    "Cancel the job?":
        "¿Cancelar el trabajo?",
    "Stop the running import / upload?":
        "¿Parar la importación / subida en marcha?",
    "What already arrived stays (on the server or in your library) and the playlists are made with it. A later run "
    "resumes where this one stopped.":
        "Lo que ya llegó se queda (en el servidor o en tu biblioteca) y con ello se crean las playlists. Una pasada "
        "posterior continúa donde se quedó esta.",
    "Keep going":
        "Seguir",
    "Enter or Space press · ←→ move · Esc keep it running":
        "Enter o Espacio pulsa · ←→ mover · Esc lo deja en marcha",
    "[b]The job is stopping[/b]: it is finishing the playlists with what already arrived. Try again in a few seconds.":
        "[b]El trabajo se está parando[/b]: termina de crear las playlists con lo que ya llegó. Prueba de nuevo en unos segundos.",
    "[b]A Navidrome / import job is already running[/b] (Ctrl+X cancels it).":
        "[b]Ya hay un trabajo de Navidrome / importación en marcha[/b] (Ctrl+X lo cancela).",
    "Stopping: {}":
        "Parando: {}",
    "Open Send to Navidrome: upload songs and import playlists (WebDAV)":
        "Abrir Enviar a Navidrome: subir canciones e importar playlists (WebDAV)",
    "Music provider: Spotify, YouTube Music, Subsonic, Jellyfin, local files":
        "Proveedor de música: Spotify, YouTube Music, Subsonic, Jellyfin, archivos locales",
    "Change the keys (key editor)": "Cambiar las teclas (editor de teclas)",
    "This help": "Esta ayuda",
    "Cycle focus: Search, Help, Library, Playlists, content": "Mover el foco: Buscar, Ayuda, Biblioteca, Playlists, contenido",
    "Move between the sidebar and the content": "Moverse entre la barra lateral y el contenido",
    "Down / up in the sidebar sections": "Bajar / subir por las secciones de la barra lateral",
    "Multi-Add: select / deselect every row": "Multi-Add: marcar / desmarcar todas las filas",
    "Start a search with a prefix for one full-size list: songs, artists, albums":
        "Empieza la búsqueda con un prefijo para una sola lista grande: canciones, artistas, álbumes",
    "…playlists, podcasts, episodes": "…playlists, pódcasts, episodios",
    "Without a prefix the results open in four panels: choose one, Enter goes into it, ← / → comes back out":
        "Sin prefijo los resultados se abren en cuatro paneles: elige uno, Enter entra en él y ← / → vuelve a salir",

    # --- __main__.py ---
    "Terminal music client (Spotify, YouTube Music, Subsonic, Jellyfin, local files).":
        "Cliente de música para terminal (Spotify, YouTube Music, Subsonic, Jellyfin, archivos locales).",

    # --- app: núcleo, ajustes guardados, crear/borrar playlists ---
    "in a private file (secrets.json, only you can read it: there is no system keyring here)":
        "en un archivo privado (secrets.json, solo tú puedes leerlo: aquí no hay llavero del sistema)",
    "in the keyring":
        "en el llavero",
    "Type to search songs, artists, albums…":
        "Escribe para buscar canciones, artistas, álbumes…",
    "Help [b]?[/b]":
        "Ayuda [b]?[/b]",
    "[dim]Now Playing: —[/dim]":
        "[dim]Sonando: —[/dim]",
    "[b]Not a colour.[/b] Use a hex like #ff7eb6 or a name from the list.":
        "[b]No es un color.[/b] Usa un hexadecimal como #ff7eb6 o un nombre de la lista.",
    "[b]Colour: {}[/b]":
        "[b]Color: {}[/b]",
    "{} is not available with this provider.":
        "{}: no disponible con este proveedor.",
    "[b]Playlist name cannot be empty. Enter a name and press Enter.[/b]":
        "[b]El nombre de la playlist no puede estar vacío. Escribe un nombre y pulsa Enter.[/b]",
    "[b]Create playlist:[/b] {}\n"
    "Public? (y/N)":
        "[b]Crear playlist:[/b] {}\n"
        "¿Pública? (y/N)",
    "y = public, N = private":
        "y = pública, N = privada",
    "[b]Create playlist:[/b] {}\n"
    "Collaborative? (y/N)":
        "[b]Crear playlist:[/b] {}\n"
        "¿Colaborativa? (y/N)",
    "y = collaborative, N = not collaborative":
        "y = colaborativa, N = no colaborativa",
    "volume down percent":
        "porcentaje al bajar volumen",
    "volume up percent":
        "porcentaje al subir volumen",
    "track jump seconds":
        "segundos de salto en canciones",
    "episode jump seconds":
        "segundos de salto en episodios",
    "[b]Saved:[/b] {} = {}":
        "[b]Guardado:[/b] {} = {}",
    "[b]Lyrics cache size saved.[/b]":
        "[b]Tamaño de la caché de letras guardado.[/b]",
    "[b]This WebDAV URL is plain http://[/b] on the internet: the password travels unencrypted. Use "
    "https://.":
        "[b]Esta URL de WebDAV es http:// sin cifrar[/b] por internet: la contraseña viaja en claro. Usa "
        "https://.",
    "[b]Subsonic settings saved.[/b] Pick the provider again (P) to apply them.":
        "[b]Ajustes de Subsonic guardados.[/b] Vuelve a elegir el proveedor (P) para aplicarlos.",
    "[b]No pending delete request.[/b]":
        "[b]No hay ningún borrado pendiente.[/b]",
    "[b]Delete playlist:[/b] {}\n"
    "Are you sure? (y/N)":
        "[b]Borrar playlist:[/b] {}\n"
        "¿Seguro? (y/N)",
    "[b]Name did not match; aborting delete.[/b]":
        "[b]El nombre no coincide; borrado cancelado.[/b]",
    "[b]Playlist deleted:[/b] {}":
        "[b]Playlist borrada:[/b] {}",
    "[b]Could not delete playlist.[/b]":
        "[b]No se pudo borrar la playlist.[/b]",
    "[b]Deletion cancelled.[/b]":
        "[b]Borrado cancelado.[/b]",
    "[b]Empty input. Enter a playlist URI or ID.[/b]":
        "[b]Campo vacío. Escribe la URI o el ID de una playlist.[/b]",
    "[b]Importing playlist…[/b]":
        "[b]Importando playlist…[/b]",
    "[b]Could not get playlist:[/b] {}":
        "[b]No se pudo obtener la playlist:[/b] {}",
    "[b]Playlist added to your library:[/b] {}":
        "[b]Playlist añadida a tu biblioteca:[/b] {}",
    "[b]Could not add playlist to your library.[/b]":
        "[b]No se pudo añadir la playlist a tu biblioteca.[/b]",
    "[b]Invalid number for {}.[/b]":
        "[b]Número no válido para {}.[/b]",
    "[b]Create playlist:[/b] {}\n"
    "Enter a description (or leave blank) and press Enter.":
        "[b]Crear playlist:[/b] {}\n"
        "Escribe una descripción (o déjala en blanco) y pulsa Enter.",
    "Description…":
        "Descripción…",
    "[b]Creating playlist:[/b] {} …":
        "[b]Creando playlist:[/b] {} …",
    "[b]Playlist created:[/b] {}":
        "[b]Playlist creada:[/b] {}",
    "[b]Failed to create playlist:[/b] {}":
        "[b]No se pudo crear la playlist:[/b] {}",
    "[b]Failed to create playlist.[/b]":
        "[b]No se pudo crear la playlist.[/b]",
    "[b]Error creating playlist.[/b]":
        "[b]Error al crear la playlist.[/b]",
    "[b]Invalid FPS.[/b] Use a whole number between {} and {}, or 0 for no limit.":
        "[b]FPS no válidos.[/b] Usa un número entero entre {} y {}, o 0 para sin límite.",
    "[b]Visualizer without an FPS limit.[/b]":
        "[b]Visualizador sin límite de FPS.[/b]",
    "Restart the app to go above {} FPS on screen.":
        "Reinicia la app para pasar de {} FPS en pantalla.",
    "[b]Visualizer set to {} FPS.[/b]":
        "[b]Visualizador a {} FPS.[/b]",
    "[b]Invalid offline space.[/b] Use a unit, between {} and {} (e.g. 1 GB).":
        "[b]Espacio sin conexión no válido.[/b] Usa una unidad, entre {} y {} (p. ej. 1 GB).",
    "[b]Offline space set to {}.[/b]":
        "[b]Espacio sin conexión: {}.[/b]",
    "[b]Invalid size for lyrics cache.[/b] Use a number with an explicit unit, e.g. 200 MB or 1 GB.":
        "[b]Tamaño no válido para la caché de letras.[/b] Usa un número con unidad, p. ej. 200 MB o 1 GB.",
    "[b]Lyrics cache size out of range.[/b] Enter a value between {} and {}.":
        "[b]Tamaño de la caché de letras fuera de rango.[/b] Escribe un valor entre {} y {}.",
    "[b]Set the WebDAV URL (and user) before the password.[/b]":
        "[b]Define la URL de WebDAV (y el usuario) antes de la contraseña.[/b]",
    "[b]No system keyring available: the password was NOT saved.[/b] Export SPT_WEBDAV_PASSWORD "
    "instead.":
        "[b]No hay llavero del sistema: la contraseña NO se guardó.[/b] Exporta SPT_WEBDAV_PASSWORD en "
        "su lugar.",
    "[b]WebDAV password saved {}.[/b]":
        "[b]Contraseña de WebDAV guardada {}.[/b]",
    "[b]Set the Subsonic URL and user before the password.[/b]":
        "[b]Define la URL y el usuario de Subsonic antes de la contraseña.[/b]",
    "[b]The password could NOT be saved[/b] (no keyring and the private file is not writable). "
    "Export SPT_SUBSONIC_PASSWORD instead.":
        "[b]La contraseña NO se pudo guardar[/b] (no hay llavero y no se puede escribir el archivo "
        "privado). Exporta SPT_SUBSONIC_PASSWORD en su lugar.",
    "[b]Subsonic password saved {}.[/b]":
        "[b]Contraseña de Subsonic guardada {}.[/b]",
    "[b]No system keyring available: the key was NOT saved.[/b] Export {} instead.":
        "[b]No hay llavero del sistema: la clave NO se guardó.[/b] Exporta {} en su lugar.",
    "Key: found (keyring).":
        "Clave: encontrada (llavero).",
    "[b]Spicy Lyrics key saved {}.[/b]":
        "[b]Clave de Spicy Lyrics guardada {}.[/b]",
    "[b]No system keyring available: the token was NOT saved.[/b] Export {} instead.":
        "[b]No hay llavero del sistema: el token NO se guardó.[/b] Exporta {} en su lugar.",
    "[b]ListenBrainz token saved {}.[/b]":
        "[b]Token de ListenBrainz guardado {}.[/b]",
    "[b]Settings saved![/b]":
        "[b]¡Ajustes guardados![/b]",
    "Search: {}":
        "Buscar: {}",
    " (+{} more)":
        " (+{} más)",
    "Filter the keys: type a key or a word…":
        "Filtra las teclas: escribe una tecla o una palabra…",
    "[b]Local player did not start.[/b] ":
        "[b]El reproductor local no arrancó.[/b] ",
    "[b]Authorize {} in your browser[/b] (link opened). Waiting…  [dim]{} — full link in the "
    "log[/dim]":
        "[b]Autoriza {} en tu navegador[/b] (enlace abierto). Esperando…  [dim]{} — enlace completo en "
        "el log[/dim]",
    "no browser could be started":
        "no se pudo abrir ningún navegador",
    "[b]Could not open the browser[/b] ({}). Open this link to authorize {}: {}  [dim](also in the "
    "log)[/dim]":
        "[b]No se pudo abrir el navegador[/b] ({}). Abre este enlace para autorizar {}: {}  "
        "[dim](también en el log)[/dim]",
    "[b]{} authorized.[/b] Starting the device…":
        "[b]{} autorizado.[/b] Arrancando el dispositivo…",
    "[b]{} was not authorized[/b] within {} s. Open Devices (d) and choose it again to retry.":
        "[b]{} no se autorizó[/b] en {} s. Abre Dispositivos (d) y elígelo otra vez para reintentar.",
    "[b]{} stopped before authorizing:[/b] {}":
        "[b]{} se paró antes de autorizar:[/b] {}",

    # --- editor de teclas ---
    "Pick an action and press Enter, then the key you want for it. [$warning]•[/] marks a key you "
    "changed.":
        "Elige una acción y pulsa Enter, y después la tecla que quieras para ella. [$warning]•[/] marca "
        "una tecla que has cambiado.",
    "Enter change · Backspace back to default · Delete no key · Ctrl+R reset all · Esc close":
        "Enter cambiar · Retroceso volver a la de fábrica · Supr sin tecla · Ctrl+R restablecer todas · "
        "Esc cerrar",
    "Press the new key for “{}”…  (Esc cancels)":
        "Pulsa la tecla nueva para «{}»…  (Esc cancela)",
    "Cancelled.":
        "Cancelado.",
    "“{}” is now {}.":
        "«{}» ahora es {}.",
    "“{}” is back to {}.":
        "«{}» vuelve a ser {}.",
    "“{}” has no key now.":
        "«{}» ya no tiene tecla.",
    "Every key is back to its default.":
        "Todas las teclas vuelven a su valor por defecto.",

    # --- biblioteca ---
    "Sign in to Spotify to create playlists.":
        "Inicia sesión en Spotify para crear playlists.",
    "in the local library":
        "en la biblioteca local",
    "[b]Create new playlist[/b] ({})\n"
    "Enter the playlist name and press Enter.":
        "[b]Crear playlist nueva[/b] ({})\n"
        "Escribe el nombre de la playlist y pulsa Enter.",
    "Playlist name…":
        "Nombre de la playlist…",
    "Installed via: {}. {}":
        "Instalado con: {}. {}",
    "[b]yt-dlp update failed:[/b] ":
        "[b]Falló la actualización de yt-dlp:[/b] ",
    " Now {}.":
        " Ahora la {}.",
    " Stored in {}.":
        " Guardado en {}.",
    "[b]Loading playlist:[/b] {} …":
        "[b]Cargando playlist:[/b] {} …",
    "  [dim](loading {}/{})[/dim]":
        "  [dim](cargando {}/{})[/dim]",
    "  [dim](checking likes…)[/dim]":
        "  [dim](comprobando me gusta…)[/dim]",
    "[b]Can't load this playlist's tracks[/b]\n"
    "[dim]Spotify only allows reading items of playlists you own or collaborate on.[/dim]":
        "[b]No se pueden cargar las canciones de esta playlist[/b]\n"
        "[dim]Spotify solo deja leer los elementos de las playlists que son tuyas o en las que "
        "colaboras.[/dim]",
    "[b]Couldn't load playlist[/b]\n"
    "[dim]{}[/dim]":
        "[b]No se pudo cargar la playlist[/b]\n"
        "[dim]{}[/dim]",
    "[b]Open a playlist (or Library > Downloaded / Server Library) to sort its tracks.[/b]":
        "[b]Abre una playlist (o Biblioteca > Descargado / Biblioteca del servidor) para ordenar sus "
        "canciones.[/b]",
    "the copies are unchanged":
        "las copias no cambian",
    "the server is unchanged":
        "el servidor no cambia",
    "[b]Sorted by {} {}[/b]  [dim](view only; {})[/dim]":
        "[b]Ordenado por {} {}[/b]  [dim](solo la vista; {})[/dim]",
    "[b]Saved Artists[/b]":
        "[b]Artistas guardados[/b]",
    "[b]Loading Saved Artists…[/b]":
        "[b]Cargando Artistas guardados…[/b]",
    "[b]No saved artists yet.[/b]":
        "[b]Aún no tienes artistas guardados.[/b]",
    "{}  [dim](refreshing…)[/dim]":
        "{}  [dim](actualizando…)[/dim]",
    "{}  [dim](loading {}…)[/dim]":
        "{}  [dim](cargando {}…)[/dim]",
    "{}  [dim](partial — Ctrl+R to retry)[/dim]":
        "{}  [dim](parcial — Ctrl+R para reintentar)[/dim]",
    "[b]Could not load. Press Ctrl+R to retry.[/b]":
        "[b]No se pudo cargar. Pulsa Ctrl+R para reintentar.[/b]",
    "[b]Saved Podcasts[/b]":
        "[b]Pódcasts guardados[/b]",
    "[b]Loading Saved Podcasts…[/b]":
        "[b]Cargando Pódcasts guardados…[/b]",
    "[b]No saved podcasts yet.[/b]":
        "[b]Aún no tienes pódcasts guardados.[/b]",
    "(unavailable episode)":
        "(episodio no disponible)",
    "[b]Saved Episodes[/b]":
        "[b]Episodios guardados[/b]",
    "[b]Loading Saved Episodes…[/b]":
        "[b]Cargando Episodios guardados…[/b]",
    "[b]No saved episodes yet.[/b]":
        "[b]Aún no tienes episodios guardados.[/b]",
    "[b]Liked Songs[/b]":
        "[b]Canciones que te gustan[/b]",
    "[b]Loading Liked Songs…[/b]":
        "[b]Cargando Canciones que te gustan…[/b]",
    "[b]No Liked Songs yet.[/b]":
        "[b]Aún no tienes canciones que te gustan.[/b]",
    "[b]Loading Recently Played…[/b]":
        "[b]Cargando Escuchado recientemente…[/b]",
    "[b]Recently Played[/b]":
        "[b]Escuchado recientemente[/b]",
    "[b]Saved Albums[/b]":
        "[b]Álbumes guardados[/b]",
    "[b]Loading Saved Albums…[/b]":
        "[b]Cargando Álbumes guardados…[/b]",
    "[b]No saved albums yet.[/b]":
        "[b]Aún no tienes álbumes guardados.[/b]",

    # --- letras ---
    "[b]Lyrics offset:[/b] {} s  [dim]([ ] ±0.25 s · {{ }} ±1 s · L save)[/dim]":
        "[b]Desfase de la letra:[/b] {} s  [dim]([ ] ±0.25 s · {{ }} ±1 s · L guardar)[/dim]",
    "≈ approximate word timing (from line times)":
        "≈ tiempos por palabra aproximados (a partir de los de línea)",
    " · offset {} s":
        " · desfase {} s",
    "[dim]karaoke · {}{} · k: line view · [ ]: offset[/dim]":
        "[dim]karaoke · {}{} · k: vista por líneas · [ ]: desfase[/dim]",
    "enhanced LRC":
        "LRC mejorado",
    "Local file":
        "Archivo local",
    "[b]Lyrics file ignored:[/b] {} ({})":
        "[b]Archivo de letra ignorado:[/b] {} ({})",
    "[i]Lyrics: install 'requests' to enable them (pip install requests)[/i]":
        "[i]Letras: instala 'requests' para activarlas (pip install requests)[/i]",

    # --- navegación, Multi-Add, borrar ---
    "⏎ search · esc leave":
        "⏎ buscar · esc salir",
    "{} searching…":
        "{} buscando…",
    "[b]Search cancelled.[/b]  [dim](Esc: menu)[/dim]":
        "[b]Búsqueda cancelada.[/b]  [dim](Esc: menú)[/dim]",
    "[b]Search cancelled.[/b]":
        "[b]Búsqueda cancelada.[/b]",
    "✓ results":
        "✓ resultados",
    "[b]No items to add.[/b]":
        "[b]No hay nada que añadir.[/b]",
    "[b]No items selected to add.[/b]":
        "[b]No has seleccionado nada que añadir.[/b]",
    "[b]No table selected for multi-add.[/b]":
        "[b]No hay ninguna tabla seleccionada para Multi-Add.[/b]",
    "[b]No selectable rows found in table.[/b]":
        "[b]La tabla no tiene filas seleccionables.[/b]",
    "[b]Multi-add:[/b] {} selected  [dim]{}[/dim]  Ctrl+Enter to choose playlist, Esc to cancel.":
        "[b]Multi-Add:[/b] {} seleccionadas  [dim]{}[/dim]  Ctrl+Enter para elegir playlist, Esc para "
        "cancelar.",
    "[b]No tracks selected to add.[/b]":
        "[b]No has seleccionado canciones que añadir.[/b]",
    "[b]No row selected. Move to a track and press Enter to select.[/b]":
        "[b]No hay ninguna fila seleccionada. Ve a una canción y pulsa Enter para marcarla.[/b]",
    "[b]Adding to playlist:[/b] {} …":
        "[b]Añadiendo a la playlist:[/b] {} …",
    "[b]Error adding to playlist:[/b] {}":
        "[b]Error al añadir a la playlist:[/b] {}",
    "[b]Added to playlist:[/b] {}":
        "[b]Añadido a la playlist:[/b] {}",
    "[b]Failed to add to playlist.[/b]":
        "[b]No se pudo añadir a la playlist.[/b]",
    "[b]Failed to add to playlist:[/b] {} of {} songs were added; trying again adds only the rest.":
        "[b]No se pudo añadir todo a la playlist:[/b] se añadieron {} de {} canciones; si lo intentas otra vez solo se añade el resto.",
    "[b]Sidebar hidden:[/b] press again to show it":
        "[b]Barra lateral oculta:[/b] pulsa otra vez para mostrarla",
    "[b]Sidebar shown[/b]":
        "[b]Barra lateral visible[/b]",
    "[b]Multi-Add cancelled.[/b]":
        "[b]Multi-Add cancelado.[/b]",
    "[b]Cancelled:[/b] nothing was added.  [dim](Esc: menu)[/dim]":
        "[b]Cancelado:[/b] no se añadió nada.  [dim](Esc: menú)[/dim]",
    "[b]Add cancelled.[/b]":
        "[b]Añadir cancelado.[/b]",
    "[b]Playlist deletion cancelled.[/b]  [dim](Esc: menu)[/dim]":
        "[b]Borrado de la playlist cancelado.[/b]  [dim](Esc: menú)[/dim]",
    "Search •":
        "Buscar •",
    "[b]Focus a track table (search/playlist/liked) and press Ctrl+L to open multi-review.[/b]":
        "[b]Pon el foco en una tabla de canciones (búsqueda/playlist/me gusta) y pulsa Ctrl+L para abrir "
        "la revisión múltiple.[/b]",
    "[b]Multi-Review:[/b] Toggle selection with Enter (does not play). Press Ctrl+A to confirm or "
    "Ctrl+O to select all.":
        "[b]Revisión múltiple:[/b] marca o desmarca con Enter (no reproduce). Pulsa Ctrl+A para "
        "confirmar o Ctrl+O para marcarlas todas.",
    "[b]Could not determine playlist id to delete.[/b]":
        "[b]No se pudo determinar el id de la playlist a borrar.[/b]",
    "[b]Delete playlist:[/b] {}\n"
    "Type the playlist name exactly to confirm deletion and press Enter.":
        "[b]Borrar playlist:[/b] {}\n"
        "Escribe el nombre exacto de la playlist para confirmar el borrado y pulsa Enter.",
    "Type: {}":
        "Escribe: {}",
    "[b]No track selected to delete.[/b]":
        "[b]No hay ninguna canción seleccionada para quitar.[/b]",
    "[b]Not viewing a playlist; cannot delete track here.[/b]":
        "[b]No estás viendo una playlist; aquí no se puede quitar la canción.[/b]",
    "[b]Could not determine track URI to remove.[/b]":
        "[b]No se pudo determinar la URI de la canción a quitar.[/b]",
    "this track":
        "esta canción",
    "[b]Delete action not applicable in current context.[/b]":
        "[b]Borrar no se aplica en este contexto.[/b]",
    "[b]Remove[/b] {} [b]from the playlist?[/b]  Ctrl+D again to confirm, Esc to cancel.":
        "[b]¿Quitar[/b] {} [b]de la playlist?[/b]  Ctrl+D otra vez para confirmar, Esc para cancelar.",
    "[b]Removal cancelled.[/b]":
        "[b]Cancelado: no se quitó nada.[/b]",
    "[b]Track removed from playlist.[/b]":
        "[b]Canción quitada de la playlist.[/b]",
    "[b]Could not remove track from playlist.[/b]":
        "[b]No se pudo quitar la canción de la playlist.[/b]",

    # --- descargas ---
    "[b]Highlight a song to download it[/b] (o), or open a list and press O for all.":
        "[b]Resalta una canción para descargarla[/b] (o), o abre una lista y pulsa O para todas.",
    "[b]Could not delete the offline copy:[/b] {}":
        "[b]No se pudo borrar la copia sin conexión:[/b] {}",
    "[b]Offline copy deleted:[/b] {}":
        "[b]Copia sin conexión borrada:[/b] {}",
    "[b]Open a list of songs to download them all.[/b]":
        "[b]Abre una lista de canciones para descargarlas todas.[/b]",
    "[b]All {} songs are already downloaded.[/b]":
        "[b]Las {} canciones ya están descargadas.[/b]",
    "[b]Downloading[/b] {} song(s)… (offline copies, see Library > {})":
        "[b]Descargando[/b] {} canción(es)… (copias sin conexión, mira Biblioteca > {})",
    "[b]Downloading {}/{}:[/b] {}…":
        "[b]Descargando {}/{}:[/b] {}…",
    "[b]Download failed:[/b] {} — {}":
        "[b]Falló la descarga:[/b] {} — {}",
    "[b]Downloads finished:[/b] {} ok":
        "[b]Descargas terminadas:[/b] {} bien",
    "[b]Downloaded:[/b] duration/tags filled in for {} song(s).":
        "[b]Descargado:[/b] duración/etiquetas completadas en {} canción(es).",
    "[b]No downloaded songs yet.[/b]\n"
    "\n"
    "Highlight a song and press [b]o[/b], or open a list and press [b]O[/b] to download it all.":
        "[b]Aún no hay canciones descargadas.[/b]\n"
        "\n"
        "Resalta una canción y pulsa [b]o[/b], o abre una lista y pulsa [b]O[/b] para descargarla entera.",
    "  [dim]({} of {})[/dim]":
        "  [dim]({} de {})[/dim]",
    "[b]{}[/b] · {} songs{}":
        "[b]{}[/b] · {} canciones{}",

    # --- reproducción y favoritos ---
    "Repeat: {}  Shuffle: {}":
        "Repetir: {}  Aleatorio: {}",
    "Now Playing: {}":
        "Sonando: {}",
    "Now Playing: {} — {}":
        "Sonando: {} — {}",
    "(Podcast episode)":
        "(Episodio de pódcast)",
    "Back online":
        "Conexión recuperada",
    "No connection: retrying in the background":
        "Sin conexión: reintentando en segundo plano",
    "[b]Volume restored to {}%[/b]":
        "[b]Volumen restaurado al {}%[/b]",
    "[b]Saved.[/b] The equalizer and the speed apply to YouTube Music, Subsonic, Jellyfin and local files "
    "(Spotify plays on its own device).":
        "[b]Guardado.[/b] El ecualizador y la velocidad se aplican a YouTube Music, Subsonic, Jellyfin y archivos "
        "locales (Spotify suena en su propio dispositivo).",
    "[b]Speed:[/b] 1×":
        "[b]Velocidad:[/b] 1×",
    "[b]Could not update Liked Songs[/b]":
        "[b]No se pudo actualizar Canciones que te gustan[/b]",
    "[b]{} Liked Songs[/b]":
        "[b]{} Canciones que te gustan[/b]",
    "[b]Could not update {}[/b]":
        "[b]No se pudo actualizar {}[/b]",
    "[b]Could not update Artist follow[/b]":
        "[b]No se pudo actualizar el seguimiento del artista[/b]",
    "[b]{} Artist[/b]":
        "[b]Artista {}[/b]",
    "[b]Could not update Playlists[/b]":
        "[b]No se pudo actualizar Playlists[/b]",
    "[b]{} Playlists[/b]":
        "[b]{} Playlists[/b]",
    "[b]No item selected or playing[/b]":
        "[b]No hay nada seleccionado ni sonando[/b]",
    "[b]Could not determine track id[/b]":
        "[b]No se pudo determinar el id de la canción[/b]",
    "[b]Could not determine album id[/b]":
        "[b]No se pudo determinar el id del álbum[/b]",
    "[b]Could not determine artist id[/b]":
        "[b]No se pudo determinar el id del artista[/b]",
    "[b]Could not determine playlist id[/b]":
        "[b]No se pudo determinar el id de la playlist[/b]",
    "[b]Could not determine show id[/b]":
        "[b]No se pudo determinar el id del pódcast[/b]",
    "[b]Could not determine episode id[/b]":
        "[b]No se pudo determinar el id del episodio[/b]",
    "[b]Favorite action not supported for this item type[/b]":
        "[b]Favorito no está disponible para este tipo de elemento[/b]",

    # --- exportar / importar / copiar playlists ---
    "Copy [b]{}[/b] ({} tracks) to another provider. Each song is looked up there by title and "
    "artist; the original is not touched.":
        "Copiar [b]{}[/b] ({} canciones) a otro proveedor. Cada canción se busca allí por título y "
        "artista; la original no se toca.",
    "↑↓ choose  ·  Enter copy  ·  Esc cancel":
        "↑↓ elegir  ·  Enter copiar  ·  Esc cancelar",
    "[b]A playlist export / import is already running.[/b]":
        "[b]Ya hay una exportación / importación de playlist en marcha.[/b]",
    "[b]Highlight a playlist in the sidebar (or open one, or Liked Songs) to export it.[/b]":
        "[b]Resalta una playlist en la barra lateral (o abre una, o Canciones que te gustan) para "
        "exportarla.[/b]",
    "[b]Exporting[/b] {}…":
        "[b]Exportando[/b] {}…",
    "[b]Exported {} tracks[/b] to {} (and .json)":
        "[b]{} canciones exportadas[/b] a {} (y .json)",
    "[b]Export failed:[/b] {}":
        "[b]Falló la exportación:[/b] {}",
    "[b]Reading the playlist file…[/b]":
        "[b]Leyendo el archivo de la playlist…[/b]",
    "[b]Import failed:[/b] {}":
        "[b]Falló la importación:[/b] {}",
    "[b]Matching[/b] {}: {}/{}":
        "[b]Buscando coincidencias[/b] {}: {}/{}",
    "[b]Nothing from {} was found on {}.[/b]":
        "[b]No se encontró nada de {} en {}.[/b]",
    "[b]The playlist could not be created.[/b]":
        "[b]No se pudo crear la playlist.[/b]",
    " · {} not found":
        " · {} no encontradas",
    " · {} doubtful":
        " · {} dudosas",
    "[b]{}:[/b] {}/{} tracks on {}{}":
        "[b]{}:[/b] {}/{} canciones en {}{}",
    "[b]Highlight a playlist in the sidebar (or open one, or Liked Songs) to copy it to another "
    "provider.[/b]":
        "[b]Resalta una playlist en la barra lateral (o abre una, o Canciones que te gustan) para "
        "copiarla a otro proveedor.[/b]",
    "[b]Reading[/b] {}…":
        "[b]Leyendo[/b] {}…",
    "[b]Could not read the playlist:[/b] {}":
        "[b]No se pudo leer la playlist:[/b] {}",
    "[b]That playlist is empty.[/b]":
        "[b]Esa playlist está vacía.[/b]",
    "[b]Connecting to {}…[/b]":
        "[b]Conectando con {}…[/b]",
    "[b]Copy to {} failed:[/b] {}":
        "[b]Falló la copia a {}:[/b] {}",

    # --- selector de proveedor ---
    "status unknown":
        "estado desconocido",
    "  [b $background on $primary] ACTIVE [/]":
        "  [b $background on $primary] ACTIVO [/]",
    "SPT_PROVIDER={} is set: it decides the provider at startup, so a change here applies to this "
    "session only and is not saved.":
        "SPT_PROVIDER={} está definida: decide el proveedor al arrancar, así que un cambio aquí vale "
        "solo para esta sesión y no se guarda.",
    "Cancel":
        "Cancelar",
    "[$accent]⇪[/] [b]Import from Spotify…[/b]  [$text-muted]copy your Spotify playlists, likes, "
    "albums and artists into this provider's local library (read-only on Spotify)[/]":
        "[$accent]⇪[/] [b]Importar desde Spotify…[/b]  [$text-muted]copia tus playlists, me gusta, "
        "álbumes y artistas de Spotify a la biblioteca local de este proveedor (Spotify solo se lee)[/]",
    "↑↓ choose  ·  Enter apply  ·  Esc close":
        "↑↓ elegir  ·  Enter aplicar  ·  Esc cerrar",
    "[b]Background: {}[/b]":
        "[b]Fondo: {}[/b]",
    "[b]yt-dlp:[/b] updating…":
        "[b]yt-dlp:[/b] actualizando…",
    "[b]Unknown provider:[/b] {}":
        "[b]Proveedor desconocido:[/b] {}",
    "[b]A provider switch is already in progress.[/b]":
        "[b]Ya hay un cambio de proveedor en marcha.[/b]",
    "[b]Switching to {}…[/b]":
        "[b]Cambiando a {}…[/b]",
    "[b]Could not switch to {}:[/b] it did not answer in 30 s (a locked keyring or an unreachable "
    "server). Staying on {}.":
        "[b]No se pudo cambiar a {}:[/b] no respondió en 30 s (un llavero bloqueado o un servidor "
        "inaccesible). Seguimos en {}.",
    "[b]Could not switch to {}:[/b] {} Staying on {}.":
        "[b]No se pudo cambiar a {}:[/b] {} Seguimos en {}.",
    "[b]Switch to {} failed:[/b] {} Restored {}.":
        "[b]Falló el cambio a {}:[/b] {} Restaurado {}.",
    "[b]Provider: {}[/b] (this session only: SPT_PROVIDER is set, so the choice is not saved)":
        "[b]Proveedor: {}[/b] (solo esta sesión: SPT_PROVIDER está definida, así que la elección no se "
        "guarda)",
    "[b]Provider: {}[/b] (saved)":
        "[b]Proveedor: {}[/b] (guardado)",
    "[b]could not pause {}[/b]: it may still be playing on its device":
        "[b]no se pudo pausar {}[/b]: puede que siga sonando en su dispositivo",

    # --- cola y dispositivos ---
    "Podcast":
        "Pódcast",
    "[b]Only songs can be added to the queue:[/b] highlight one.":
        "[b]A la cola solo se añaden canciones:[/b] resalta una.",
    "[b]Added to queue:[/b] {}":
        "[b]Añadido a la cola:[/b] {}",
    "[b]Could not add to queue:[/b] {}":
        "[b]No se pudo añadir a la cola:[/b] {}",
    "[b]Selected {} items.[/b]":
        "[b]{} elementos seleccionados.[/b]",
    "[b]Select a track or episode in the list first.[/b]":
        "[b]Selecciona antes una canción o un episodio de la lista.[/b]",
    "[b]No row selected. Move to a track and try again.[/b]":
        "[b]No hay ninguna fila seleccionada. Ve a una canción e inténtalo de nuevo.[/b]",
    "[b]Could not determine the URI for the selected item.[/b]":
        "[b]No se pudo determinar la URI del elemento seleccionado.[/b]",
    "[b]Could not identify the selected item.[/b]":
        "[b]No se pudo identificar el elemento seleccionado.[/b]",
    "[b]Gathering tracks from[/b] {} …":
        "[b]Reuniendo las canciones de[/b] {} …",
    "[b]{} tracks from[/b] {} [b]ready:[/b] press the same key on it to choose the playlist.":
        "[b]{} canciones de[/b] {} [b]listas:[/b] pulsa la misma tecla sobre él para elegir la playlist.",
    "[b]Playlists loaded:[/b] press the same key again to choose one.":
        "[b]Playlists cargadas:[/b] pulsa otra vez la misma tecla para elegir una.",
    "[b]Could not gather tracks from[/b] {}.":
        "[b]No se pudieron reunir las canciones de[/b] {}.",
    "[b]Nothing to add from[/b] {}.":
        "[b]No hay nada que añadir de[/b] {}.",
    "[b]Add {} tracks from[/b] {}[b]?[/b]\n"
    "\n"
    "Press [b]Enter[/b] to choose a playlist, or [b]Esc[/b] to cancel.":
        "[b]¿Añadir {} canciones de[/b] {}[b]?[/b]\n"
        "\n"
        "Pulsa [b]Enter[/b] para elegir una playlist, o [b]Esc[/b] para cancelar.",
    "Sign in to Spotify to list your playlists.":
        "Inicia sesión en Spotify para ver tus playlists.",
    "[dim]No playlists found.[/dim]":
        "[dim]No se encontraron playlists.[/dim]",
    "Name":
        "Nombre",
    "Type":
        "Tipo",
    "Devices  (Enter: transfer playback)":
        "Dispositivos  (Enter: transferir la reproducción)",
    "{} (start)":
        "{} (arrancar)",
    "Devices · {}  (Enter: transfer playback)":
        "Dispositivos · {}  (Enter: transferir la reproducción)",
    "[b]Playing from the queue is not supported by this provider.[/b]":
        "[b]Este proveedor no permite reproducir desde la cola.[/b]",
    "[b]Could not play that entry:[/b] {}":
        "[b]No se pudo reproducir esa entrada:[/b] {}",
    "Next in queue":
        "Siguiente en la cola",
    "Next from: {}":
        "Sigue de: {}",
    "Next up":
        "A continuación",
    "shuffle is on: only Spotify's own short queue is known":
        "el aleatorio está activado: solo se conoce la cola corta de Spotify",
    "Spotify's queue only (no playlist/album context to continue)":
        "Solo la cola de Spotify (no hay playlist/álbum de contexto con el que seguir)",
    "the playing track is not in its context any more":
        "la canción que suena ya no está en su contexto",
    "Spotify's queue reaches the end of the context":
        "La cola de Spotify llega al final del contexto",
    "Then from {} (deduced from its order, not from Spotify)":
        "Después, de {} (deducido de su orden, no de Spotify)",
    "Spotify lists a short queue; the rest is deduced from the playlist order":
        "Spotify da una cola corta; el resto se deduce del orden de la playlist",
    "the playlist":
        "la playlist",
    "the album":
        "el álbum",
    "Spotify queue (from Spotify)":
        "Cola de Spotify (de Spotify)",
    "Spotify queue":
        "Cola de Spotify",
    "Deduced":
        "Deducido",

    # --- radio ---
    "[b]{}[/b] Highlight one and press R.":
        "[b]{}[/b] Resalta uno y pulsa R.",
    "[b]Starting radio:[/b] {} …\n"
    "\n"
    "[dim]Finding the tracks here: {}/{}[/dim]":
        "[b]Iniciando radio:[/b] {} …\n"
        "\n"
        "[dim]Buscando aquí las canciones: {}/{}[/dim]",
    "[b]Starting radio:[/b] {} …":
        "[b]Iniciando radio:[/b] {} …",
    "The radio could not be loaded ({}).":
        "No se pudo cargar la radio ({}).",
    "No similar tracks found.":
        "No se encontraron canciones parecidas.",
    "[b]Radio:[/b] {}  [dim]({} radio · {} tracks)[/dim]":
        "[b]Radio:[/b] {}  [dim](radio de {} · {} canciones)[/dim]",
    "Radio: {}":
        "Radio: {}",
    "[b]Radio ready:[/b] {} tracks. Enter plays from a row.{}":
        "[b]Radio lista:[/b] {} canciones. Enter reproduce desde una fila.{}",

    # --- búsqueda ---
    "[b]Searching for:[/b] {}":
        "[b]Buscando:[/b] {}",
    "[b]Searching for:[/b] {}\n"
    "[dim]This is taking longer than expected…[/dim]":
        "[b]Buscando:[/b] {}\n"
        "[dim]Está tardando más de lo esperado…[/dim]",
    "[b]Search failed for:[/b] {}\n"
    "[dim]Press Enter to try again.[/dim]":
        "[b]Falló la búsqueda de:[/b] {}\n"
        "[dim]Pulsa Enter para reintentar.[/dim]",
    "[b]No results:[/b] {}":
        "[b]Sin resultados:[/b] {}",
    "[b]No results for:[/b] {}":
        "[b]Sin resultados para:[/b] {}",
    "[b]Results for:[/b] {}":
        "[b]Resultados de:[/b] {}",
    "[b]Could not display results for:[/b] {}\n"
    "[dim]Press Enter to try again.[/dim]":
        "[b]No se pudieron mostrar los resultados de:[/b] {}\n"
        "[dim]Pulsa Enter para reintentar.[/dim]",
    "Artist/Owner":
        "Artista/Dueño",
    "Album / Year":
        "Álbum / Año",
    "Owner":
        "Dueño",
    "Year / Songs":
        "Año / Canciones",
    "Songs / Albums":
        "Canciones / Álbumes",
    "Albums":
        "Álbumes",

    # --- biblioteca del servidor ---
    "Artists":
        "Artistas",
    "Albums A-Z":
        "Álbumes A-Z",
    "Albums by artist":
        "Álbumes por artista",
    "Newest albums":
        "Álbumes más recientes",
    "Genres":
        "Géneros",
    "Songs":
        "Canciones",
    "[b]{}[/b] · {}{}  [dim](b: change view)[/dim]":
        "[b]{}[/b] · {}{}  [dim](b: cambiar de vista)[/dim]",
    "{}\n"
    "\n"
    "[dim]Loading from the server…[/dim]":
        "{}\n"
        "\n"
        "[dim]Cargando desde el servidor…[/dim]",
    "{}\n"
    "\n"
    "The server has nothing here (or the library scan has not finished).":
        "{}\n"
        "\n"
        "El servidor no tiene nada aquí (o el escaneo de la biblioteca no ha terminado).",
    "{} songs · {} albums":
        "{} canciones · {} álbumes",
    "[b]{}[/b]\n"
    "\n"
    "[b]Could not load the server's library.[/b]\n"
    "{}":
        "[b]{}[/b]\n"
        "\n"
        "[b]No se pudo cargar la biblioteca del servidor.[/b]\n"
        "{}",
    "{}\n"
    "\n"
    "[dim]Loading songs from the server…[/dim]":
        "{}\n"
        "\n"
        "[dim]Cargando canciones desde el servidor…[/dim]",
    "{}\n"
    "\n"
    "[dim]Loading songs from the server… {}[/dim]":
        "{}\n"
        "\n"
        "[dim]Cargando canciones desde el servidor… {}[/dim]",
    "[b]{}[/b] · {}\n"
    "\n"
    "[dim]Loading songs…[/dim]":
        "[b]{}[/b] · {}\n"
        "\n"
        "[dim]Cargando canciones…[/dim]",
    "[b]{}[/b] · Genre: {} · {} songs  [dim](b: back to the list)[/dim]":
        "[b]{}[/b] · Género: {} · {} canciones  [dim](b: volver a la lista)[/dim]",
    "{}\n"
    "\n"
    "No songs here (or the library scan has not finished).":
        "{}\n"
        "\n"
        "No hay canciones aquí (o el escaneo de la biblioteca no ha terminado).",

    # --- sesión y scrobbling ---
    "[b]ListenBrainz refused the token:[/b] scrobbling is paused. Set it again in Settings > "
    "Scrobbling.":
        "[b]ListenBrainz rechazó el token:[/b] el scrobbling está en pausa. Ponlo otra vez en Ajustes > "
        "Scrobbling.",
    "[b]Last.fm refused the session:[/b] scrobbling to it is paused. Connect again in Settings > "
    "Scrobbling.":
        "[b]Last.fm rechazó la sesión:[/b] el scrobbling a Last.fm está en pausa. Conéctalo otra vez en "
        "Ajustes > Scrobbling.",

    # --- ajustes (resto) ---
    "Fields":
        "Campos",
    " The active provider plays on its own device: these apply to YouTube Music, Subsonic, Jellyfin and local "
    "files.":
        " El proveedor activo suena en su propio dispositivo: esto se aplica a YouTube Music, Subsonic, Jellyfin y "
        "archivos locales.",
    "Ten-band equalizer preset (bars: {} Hz). Enter applies it at once; the key E cycles presets "
    "from anywhere.{} Your own curve: \"eq_bands\" (ten dB values) in spt_config.json.":
        "Preajuste del ecualizador de diez bandas (barras: {} Hz). Enter lo aplica al momento; la tecla "
        "E recorre los preajustes desde cualquier sitio.{} Tu propia curva: \"eq_bands\" (diez valores en "
        "dB) en spt_config.json.",
    "client secret":
        "client secret",
    "PKCE (no secret stored)":
        "PKCE (sin secreto guardado)",
    "[b]Last.fm {} saved[/b] ({}).":
        "[b]Last.fm: {} guardado[/b] ({}).",
    "Allow access in the browser ({}), then run step 2.":
        "Da acceso en el navegador ({}) y después haz el paso 2.",
    "[b]Last.fm did not confirm it:[/b] {} (allow access in the browser first).":
        "[b]Last.fm no lo confirmó:[/b] {} (da acceso antes en el navegador).",

    # --- asistente de Spotify (resto) ---
    "You can close this tab and go back to the terminal.":
        "Puedes cerrar esta pestaña y volver al terminal.",
    "Authorization was not granted. Go back to the terminal.":
        "No se dio la autorización. Vuelve al terminal.",
    "Nothing to see here.":
        "Aquí no hay nada que ver.",
    "Close":
        "Cerrar",
    "Open in browser":
        "Abrir en el navegador",

    # --- importar desde Spotify ---
    "[b]That is a Spotify {} link.[/b] Import Playlists takes playlist links; for albums or artists "
    "use 'Import from Spotify' (needs your own Spotify developer app).":
        "[b]Eso es un enlace de Spotify de tipo {}.[/b] Importar playlists admite enlaces de playlists; "
        "para álbumes o artistas usa «Importar desde Spotify» (necesita tu propia app de desarrollador "
        "de Spotify).",
    "[b]That is a YouTube link.[/b] This provider adds Spotify playlists. Press P and choose ytmusic "
    "to import YouTube Music playlists.":
        "[b]Eso es un enlace de YouTube.[/b] Este proveedor añade playlists de Spotify. Pulsa P y elige "
        "ytmusic para importar playlists de YouTube Music.",
    "[b]An import is already running[/b] (Esc cancels it).":
        "[b]Ya hay una importación en marcha[/b] (Esc la cancela).",
    "[b]Reading the Spotify playlist…[/b]":
        "[b]Leyendo la playlist de Spotify…[/b]",
    "[b]Only {} of {} songs could be read.[/b] Import it again later to complete it.":
        "[b]Solo se pudieron leer {} de {} canciones.[/b] Impórtala otra vez más tarde para completarla.",
    "[b]{} songs read; {} items (podcast episodes or local files) are skipped.[/b]":
        "[b]{} canciones leídas; se omiten {} elementos (episodios de pódcast o archivos locales).[/b]",
    "[b]Import from Spotify works into YouTube Music's local library.[/b] Press P and choose ytmusic "
    "first.":
        "[b]Importar desde Spotify trabaja sobre la biblioteca local de YouTube Music.[/b] Pulsa P y "
        "elige ytmusic antes.",
    "[b]Import from Spotify[/b]\n"
    "\n"
    "{}":
        "[b]Importar desde Spotify[/b]\n"
        "\n"
        "{}",
    "[b]Spotify sign-in needed for the import[/b] (see the panel).":
        "[b]Hace falta iniciar sesión en Spotify para importar[/b] (mira el panel).",
    "[b]Import from Spotify[/b]\n"
    "\n"
    "Reading your Spotify library (read-only)…":
        "[b]Importar desde Spotify[/b]\n"
        "\n"
        "Leyendo tu biblioteca de Spotify (solo lectura)…",
    "[b]Import from Spotify[/b]\n"
    "\n"
    "Could not read your Spotify library: {}":
        "[b]Importar desde Spotify[/b]\n"
        "\n"
        "No se pudo leer tu biblioteca de Spotify: {}",
    "Liked Songs ({})":
        "Canciones que te gustan ({})",
    "Saved Albums ({})":
        "Álbumes guardados ({})",
    "Followed Artists ({})":
        "Artistas seguidos ({})",
    "Playlist: {} ({})":
        "Playlist: {} ({})",
    "[b]Could not switch to that device:[/b] {}":
        "[b]No se pudo cambiar a ese dispositivo:[/b] {}",
    "[dim]Loading playlists…[/dim]":
        "[dim]Cargando playlists…[/dim]",
    "Import selected":
        "Importar lo marcado",
    "⇪  Import from Spotify":
        "⇪  Importar desde Spotify",
    "Into {}'s local library. Spotify is only read, never changed. Each song is matched by search; "
    "doubtful matches are imported marked '(? check match)'.":
        "A la biblioteca local de {}. Spotify solo se lee, nunca se cambia. Cada canción se busca; las "
        "coincidencias dudosas se importan marcadas con '(? check match)'.",
    "Space / Enter mark · Tab to the button, Enter there starts · Esc back (or cancel a running import)":
        "Espacio / Enter marcar · Tab al botón, Enter ahí empieza · Esc atrás (o cancelar una importación en marcha)",
    "[b]Mark at least one item (Space) to import.[/b]":
        "[b]Marca al menos un elemento (Espacio) para importar.[/b]",
    "[b]Importing from Spotify…[/b]\n"
    "\n"
    "Progress is on the status line. Esc cancels; a later import resumes from where it stopped.":
        "[b]Importando desde Spotify…[/b]\n"
        "\n"
        "El progreso sale en la línea de estado. Esc cancela; una importación posterior sigue donde se "
        "quedó.",
    "[b]{}[/b]  (Esc to cancel)":
        "[b]{}[/b]  (Esc para cancelar)",
    "[b]Cancelling the import…[/b] (what is done so far is kept)":
        "[b]Cancelando la importación…[/b] (se conserva lo hecho hasta ahora)",
    "Import stopped: {}":
        "Importación detenida: {}",
    "Import cancelled (kept what was done; run it again to resume)":
        "Importación cancelada (se conserva lo hecho; lánzala otra vez para continuar)",
    "Import finished":
        "Importación terminada",
    "• {}: {} imported, {} doubtful, {} not found":
        "• {}: {} importadas, {} dudosas, {} no encontradas",

    # --- tablas ---
    "Added":
        "Añadido",
    "Played":
        "Escuchado",
    "In library":
        "En biblioteca",
    "Filter loaded rows (title, artist, album)  ·  Enter/↓ keep  ·  Esc clear":
        "Filtra las filas cargadas (título, artista, álbum)  ·  Enter/↓ mantener  ·  Esc quitar",
    "[b]Filter:[/b] type to narrow the loaded rows. Enter/↓ back to the list, Esc clears.":
        "[b]Filtro:[/b] escribe para reducir las filas cargadas. Enter/↓ vuelve a la lista, Esc lo quita.",
    "[b]Filter:[/b] no loaded row matches “{}”.":
        "[b]Filtro:[/b] ninguna fila cargada coincide con «{}».",
    "[b]Filter:[/b] {} of {} rows.":
        "[b]Filtro:[/b] {} de {} filas.",
    "   · filter “{}”: {} of {}":
        "   · filtro «{}»: {} de {}",
    "[b]Filter cleared.[/b]":
        "[b]Filtro quitado.[/b]",
    "[b]Loading album:[/b] {} …":
        "[b]Cargando álbum:[/b] {} …",
    "[b]Album:[/b] {}":
        "[b]Álbum:[/b] {}",
    "[b]Loading artist:[/b] {} …":
        "[b]Cargando artista:[/b] {} …",
    "{} · top tracks":
        "{} · canciones más populares",
    "[b]Nothing to show for[/b] {}.":
        "[b]No hay nada que mostrar de[/b] {}.",
    "The artist page could not be loaded ({}).":
        "No se pudo cargar la página del artista ({}).",
    "[b]Loading podcast:[/b] {} …":
        "[b]Cargando pódcast:[/b] {} …",
    "[b]Podcast:[/b] {}":
        "[b]Pódcast:[/b] {}",
    "   (hidden: {})":
        "   (ocultas: {})",
    "[b]Playing from playlist:[/b] {}":
        "[b]Reproduciendo de la playlist:[/b] {}",
    "[b]Playing list:[/b] {}":
        "[b]Reproduciendo la lista:[/b] {}",
    "[b]Playing:[/b] {}":
        "[b]Reproduciendo:[/b] {}",
    "[b]Could not play:[/b] {}":
        "[b]No se pudo reproducir:[/b] {}",
    "[b]Not found:[/b] {} is neither a playlist link nor a file on this computer.":
        "[b]No encontrado:[/b] {} no es un enlace de playlist ni un archivo de este equipo.",
    "nothing comes next": "no hay nada después",
    "it was not accepted": "no se aceptó",
    "the device does not allow it right now": "el dispositivo no lo permite ahora mismo",
    "no active Spotify device: choose one in Devices (D)":
        "no hay ningún dispositivo de Spotify activo: elige uno en Dispositivos (D)",
    "[b]Nothing is playing:[/b] choose a song and press Enter.":
        "[b]No suena nada:[/b] elige una canción y pulsa Enter.",
    "[b]No more songs in the queue.[/b]": "[b]No hay más canciones en la cola.[/b]",
    "[b]Nothing played yet.[/b]": "[b]Aún no has escuchado nada.[/b]",
    "All my music": "Toda mi música",
    "Add the {} songs of [b]{}[/b] to:": "Añadir las {} canciones de [b]{}[/b] a:",
    "The local player cannot play this song on its own.":
        "El reproductor local no puede reproducir esta canción suelta.",

    # --- subida a Navidrome ---
    "[b]You have no downloads yet.[/b] Download songs first (Library > Downloaded), or use another option of this window.":
        "[b]Aún no tienes descargas.[/b] Descarga canciones primero (Biblioteca > Descargado) o usa otra opción de esta ventana.",
    "[b]Nothing to upload:[/b] every download is already on Navidrome.":
        "[b]Nada que subir:[/b] todas las descargas están ya en Navidrome.",
    "Checking which songs Navidrome still has…":
        "Comprobando qué canciones sigue teniendo Navidrome…",
    "[b]Uploading[/b] {} song(s) to Navidrome… (Esc cancels)":
        "[b]Subiendo[/b] {} canción(es) a Navidrome… (Esc cancela)",
    "[b]Preparing {} song(s)[/b] (tags and cover) before uploading…":
        "[b]Preparando {} canción(es)[/b] (etiquetas y carátula) antes de subir…",
    "[b]Preparing {}/{}[/b] (tags and cover, looked up online; slow the first time)…":
        "[b]Preparando {}/{}[/b] (etiquetas y carátula, se buscan en internet; lento la primera vez)…",
    "[b]Uploading {}/{}:[/b] {}  (Esc to cancel)":
        "[b]Subiendo {}/{}:[/b] {}  (Esc para cancelar)",
    "[b]Upload failed:[/b] {}":
        "[b]Falló la subida:[/b] {}",
    "[b]Upload finished:[/b] {} sent":
        "[b]Subida terminada:[/b] {} enviadas",

    # --- visualizador y carátula ---
    "[b]The visualizer needs cava[/b] (not found on PATH). Install it, e.g. [b]{}[/b], and press v again.":
        "[b]El visualizador necesita cava[/b] (no está en el PATH). Instálalo, p. ej. [b]{}[/b], y pulsa v "
        "otra vez.",
    "[b]Visualizer on macOS:[/b] cava listens to the microphone, not to what plays. To see the music: {}":
        "[b]Visualizador en macOS:[/b] cava escucha el micrófono, no lo que suena. Para ver la música: {}",
    "[b]Visualizer:[/b] {}":
        "[b]Visualizador:[/b] {}",
    "[b]Nothing is playing.[/b]":
        "[b]No suena nada.[/b]",
    "Loading cover…":
        "Cargando carátula…",
    "could not download the cover":
        "no se pudo descargar la carátula",
    "[b]No cover:[/b] {}":
        "[b]Sin carátula:[/b] {}",
    "cava failed":
        "cava falló",
    "[b]Visualizer unavailable:[/b] {}":
        "[b]Visualizador no disponible:[/b] {}",
    "[b]Visualizer stopped:[/b] {}":
        "[b]Visualizador detenido:[/b] {}",
    "Nothing playing":
        "No suena nada",

    # --- constants.py ---
    "Your music in the terminal":
        "Tu música en la terminal",

    # --- cover_art.py ---
    "the cover is too big":
        "la carátula es demasiado grande",
    "no track":
        "no hay canción",
    "this track has no cover":
        "esta canción no tiene carátula",
    "no usable cover":
        "no hay una carátula utilizable",
    "Pillow is not installed (pip install Pillow)":
        "Pillow no está instalado (pip install Pillow)",
    "the cover is not a readable image":
        "la carátula no es una imagen legible",

    # --- karaoke.py ---
    "No Lyrics Found":
        "Letra no encontrada",

    # --- keymap.py ---
    "{} could not be read ({}): using the default keys.":
        "{} no se pudo leer ({}): se usan las teclas por defecto.",
    "{} must be an object of action: keys. Using the default keys.":
        "{} debe ser un objeto de acción: teclas. Se usan las teclas por defecto.",
    "Unknown action '{}' ignored.":
        "Acción desconocida '{}' ignorada.",
    "'{}' is part of the navigation and cannot be changed.":
        "'{}' forma parte de la navegación y no se puede cambiar.",
    "{} is reserved for navigation (ignored for '{}').":
        "{} está reservada para la navegación (ignorada para '{}').",
    "{} is already '{}' (ignored for '{}').":
        "{} ya es '{}' (ignorada para '{}').",
    "Unknown action '{}'.":
        "Acción desconocida '{}'.",
    "This key is part of the navigation and cannot be changed.":
        "Esta tecla forma parte de la navegación y no se puede cambiar.",
    "{} is reserved for navigation.":
        "{} está reservada para la navegación.",
    "{} is already used by “{}”.":
        "{} ya la usa «{}».",
    "Nothing matches “{}”.\n":
        "Nada coincide con «{}».\n",
    "[{}] YOUR KEYS [/]":
        "[{}] TUS TECLAS [/]",

    # --- lastfm.py ---
    "network: {}":
        "red: {}",
    "not connected yet":
        "aún sin conectar",
    "not connected to Last.fm":
        "sin conexión con Last.fm",

    # --- local_library.py ---
    "(no title)":
        "(sin título)",
    "New playlist":
        "Playlist nueva",

    # --- local_player.py ---
    "librespot exited ({})":
        "librespot terminó ({})",

    # --- offline.py ---
    "track without id":
        "canción sin id",
    "the download produced no file":
        "la descarga no produjo ningún archivo",
    "the download is empty":
        "la descarga está vacía",
    "the file ({}) is bigger than the offline limit ({})":
        "el archivo ({}) es mayor que el límite sin conexión ({})",

    # --- opener.py ---
    "'{}' failed ({})":
        "'{}' falló ({})",
    "'{}' not found (set open_command / SPT_OPEN_COMMAND)":
        "'{}' no encontrado (define open_command / SPT_OPEN_COMMAND)",
    "the yt-dlp program is managed by the system; update it with: {}":
        "el programa yt-dlp lo gestiona el sistema; actualízalo con: {}",
    "your system's package manager (e.g. sudo pacman -Syu yt-dlp / sudo apt upgrade yt-dlp)":
        "el gestor de paquetes del sistema (p. ej. sudo pacman -Syu yt-dlp / sudo apt upgrade yt-dlp)",
    "Option keys need the terminal to send Option as Meta ({}). Cmd keys never reach the app.":
        "Las teclas con Option necesitan que la terminal envíe Option como Meta ({}). Las teclas con Cmd "
        "nunca llegan a la app.",
    "no program to open links is set (open_command / SPT_OPEN_COMMAND)":
        "no hay ningún programa para abrir enlaces (define open_command / SPT_OPEN_COMMAND)",
    "Could not open the browser: {}, and no fallback browser worked.":
        "No se pudo abrir el navegador: {}, y no funcionó ningún navegador alternativo.",

    # --- players/mpv.py ---
    "mpv was not found on PATH (install mpv).":
        "mpv no está en el PATH (instala mpv).",
    "player is closed":
        "el reproductor está cerrado",
    "mpv exited during startup":
        "mpv terminó durante el arranque",
    "could not connect to mpv's IPC socket: {}":
        "no se pudo conectar con el socket IPC de mpv: {}",
    "mpv closed the IPC socket":
        "mpv cerró el socket IPC",
    "mpv did not answer {}":
        "mpv no respondió a {}",
    "IPC failure: {}":
        "fallo de IPC: {}",
    "nothing to play":
        "nada que reproducir",

    # --- playlist_io.py ---
    "This CSV has no track/artist columns (expected a header such as 'Track Name' and 'Artist "
    "Name(s)').":
        "Este CSV no tiene columnas de canción/artista (se esperaba una cabecera como 'Track Name' y "
        "'Artist Name(s)').",
    "Not a playlist file: use .json, .m3u, .m3u8, .csv or .txt.":
        "No es un archivo de playlist: usa .json, .m3u, .m3u8, .csv o .txt.",
    "Could not read the file ({}).":
        "No se pudo leer el archivo ({}).",
    "That .json file is not valid JSON.":
        "Ese archivo .json no es JSON válido.",
    "No tracks found in that file.":
        "No se encontraron canciones en ese archivo.",

    # --- playlist_sort.py ---
    "Default":
        "Por defecto",
    "Title":
        "Título",
    "Artist":
        "Artista",
    "Album":
        "Álbum",
    "Duration":
        "Duración",
    "Date added":
        "Fecha de adición",
    "Size":
        "Tamaño",
    "Year":
        "Año",
    "Genre":
        "Género",
    "sort: {} {}":
        "orden: {} {}",

    # --- providers/__init__.py ---
    "Provider '{}' is unavailable: {} Falling back to Spotify.":
        "El proveedor '{}' no está disponible: {} Se usa Spotify en su lugar.",
    "Unknown provider '{}'.":
        "Proveedor desconocido '{}'.",
    "could not start: {}":
        "no pudo arrancar: {}",
    "Spotify (Web API, Premium for playback)":
        "Spotify (Web API, Premium para reproducir)",
    "Subsonic / Navidrome server":
        "Servidor Subsonic / Navidrome",
    "YouTube Music (no account, local library)":
        "YouTube Music (sin cuenta, biblioteca local)",
    "Local files (a music folder on this computer)":
        "Archivos locales (una carpeta de música de este equipo)",
    "Spotify credentials not set (sign-in needed)":
        "credenciales de Spotify sin definir (hay que iniciar sesión)",
    "missing config (server URL / user)":
        "falta configuración (URL del servidor / usuario)",
    "missing password (Settings or SPT_SUBSONIC_PASSWORD)":
        "falta la contraseña (Ajustes o SPT_SUBSONIC_PASSWORD)",
    "missing mpv (no playback)":
        "falta mpv (sin reproducción)",
    "missing ytmusicapi":
        "falta ytmusicapi",
    "missing yt-dlp (no playback)":
        "falta yt-dlp (sin reproducción)",
    "music folder not found ({})":
        "carpeta de música no encontrada ({})",
    "missing mutagen (names come from the file paths)":
        "falta mutagen (los nombres salen de las rutas de los archivos)",

    # --- providers/base.py ---
    "Playback control":
        "Control de la reproducción",
    "Seeking":
        "Salto dentro de la canción",
    "Volume control":
        "Control del volumen",
    "Shuffle / repeat":
        "Aleatorio / repetir",
    "The queue":
        "Cola",
    "Likes":
        "Me gusta",
    "Editing playlists":
        "Edición de playlists",
    "This library view":
        "Esta vista de la biblioteca",
    "Podcasts and episodes":
        "Pódcasts y episodios",
    "Following artists":
        "Seguir artistas",
    "Artist top tracks":
        "Canciones más populares del artista",
    "Related artists":
        "Artistas relacionados",
    "Browsing the whole server":
        "Explorar el servidor entero",
    "this provider":
        "este proveedor",
    "{} not available with {}.":
        "{}: no disponible con {}.",
    "{} could not be loaded ({}).":
        "{}: no se pudo cargar ({}).",
    "The discography is not available with {}.":
        "La discografía no está disponible con {}.",
    "{} is not available with {}.":
        "{}: no disponible con {}.",
    "Renaming this playlist is not available here.":
        "Aquí no se puede renombrar esta playlist.",
    "could not save the {}":
        "no se pudo guardar ({})",
    "could not remove the {}":
        "no se pudo quitar ({})",
    "could not delete the playlist":
        "no se pudo borrar la playlist",
    "could not add the playlist":
        "no se pudo añadir la playlist",
    "could not remove the item from the playlist":
        "no se pudo quitar el elemento de la playlist",

    # --- providers/local_files.py ---
    "no music folder found ({}). Set one in Settings > Local files or SPT_MUSIC_DIR.":
        "no se encontró ninguna carpeta de música ({}). Define una en Ajustes > Archivos locales o en "
        "SPT_MUSIC_DIR.",
    "(no album)":
        "(sin álbum)",
    "That file is no longer in the music folder.":
        "Ese archivo ya no está en la carpeta de música.",
    "That local playlist no longer exists.":
        "Esa playlist local ya no existe.",
    "The file is gone: rescan the music folder.":
        "El archivo ya no existe: vuelve a escanear la carpeta de música.",

    # --- providers/local_store.py ---
    "local library":
        "biblioteca local",
    "Only local playlists can be renamed.":
        "Solo se pueden renombrar las playlists locales.",

    # --- providers/mpv_backed.py ---
    "{}: playback disabled — {} Browsing still works.":
        "{}: reproducción desactivada — {} Explorar sigue funcionando.",
    "Playback is disabled: {}":
        "La reproducción está desactivada: {}",
    "This item cannot be downloaded.":
        "Este elemento no se puede descargar.",
    "Download failed ({}).":
        "Falló la descarga ({}).",
    "Could not keep the download: {}.":
        "No se pudo conservar la descarga: {}.",
    "a track":
        "una canción",
    "{} tracks in a row failed to load, so they are not marked unavailable. Check your connection "
    "(or update yt-dlp) and try again.":
        "{} canciones seguidas no se pudieron cargar, así que no se marcan como no disponibles. Revisa "
        "tu conexión (o actualiza yt-dlp) e inténtalo de nuevo.",
    "Skipped unavailable track: {}":
        "Se saltó una canción no disponible: {}",
    "Nothing playable was found.":
        "No se encontró nada reproducible.",
    "Skipped {} unavailable track(s).":
        "Se saltaron {} canción(es) no disponible(s).",
    "Could not resolve that item.":
        "No se pudo resolver ese elemento.",
    "Nothing is playing.":
        "No suena nada.",
    "That queue entry is no longer there.":
        "Esa entrada de la cola ya no está.",
    "Computer":
        "Ordenador",

    # --- providers/spotify.py ---
    "Spotify Free account: playback control needs Premium, so play/pause/seek/volume are disabled. "
    "Search, library, likes and playlists still work.":
        "Cuenta Spotify Free: controlar la reproducción necesita Premium, así que "
        "reproducir/pausar/saltar/volumen están desactivados. La búsqueda, la biblioteca, los me gusta y "
        "las playlists siguen funcionando.",
    "Artist top tracks: Spotify removed this endpoint for development-mode apps (Feb 2026).":
        "Canciones más populares del artista: Spotify quitó este endpoint a las apps en modo desarrollo "
        "(feb. 2026).",
    "Related artists: Spotify no longer gives this to development-mode apps (since Nov 2024).":
        "Artistas relacionados: Spotify ya no da esto a las apps en modo desarrollo (desde nov. 2024).",
    "Spotify recommendations: removed for development-mode apps (since Nov 2024).":
        "Recomendaciones de Spotify: quitadas para las apps en modo desarrollo (desde nov. 2024).",
    "Offline downloads are not possible with Spotify: the Web API has no download endpoint and "
    "Premium downloads only work inside Spotify's own apps (DRM). Pending; use YouTube Music or "
    "Subsonic for offline copies.":
        "Las descargas sin conexión no son posibles con Spotify: la Web API no tiene endpoint de "
        "descarga y las descargas Premium solo funcionan dentro de las apps de Spotify (DRM). Pendiente; "
        "usa YouTube Music o Subsonic para tener copias sin conexión.",
    "Spotify Premium is required for playback control (Free account).":
        "Hace falta Spotify Premium para controlar la reproducción (cuenta Free).",
    "Spotify credentials missing ({}). Enter them in the app or set SPOTIPY_CLIENT_ID / "
    "SPOTIPY_REDIRECT_URI.":
        "Faltan las credenciales de Spotify ({}). Introdúcelas en la app o define SPOTIPY_CLIENT_ID / "
        "SPOTIPY_REDIRECT_URI.",
    "Playlist radio: seeded with its first {} tracks.":
        "Radio de playlist: sembrada con sus primeras {} canciones.",
    "This playlist is empty: nothing to start a radio from.":
        "Esta playlist está vacía: no hay nada con lo que empezar una radio.",
    "Playlist radio: based on its first song, {}.":
        "Radio de playlist: basada en su primera canción, {}.",
    "unknown error":
        "error desconocido",

    # --- providers/subsonic.py ---
    "the 'requests' package is missing.":
        "falta el paquete 'requests'.",
    "no server configured (set the Subsonic URL and user in Settings, or SPT_SUBSONIC_URL / "
    "SPT_SUBSONIC_USER).":
        "no hay servidor configurado (define la URL y el usuario de Subsonic en Ajustes, o "
        "SPT_SUBSONIC_URL / SPT_SUBSONIC_USER).",
    "no password (save it in Settings to store it in the system keyring, or export {}).":
        "no hay contraseña (guárdala en Ajustes para dejarla en el llavero del sistema, o exporta {}).",
    "Subsonic request '{}' failed: {}":
        "La petición '{}' a Subsonic falló: {}",
    "Subsonic error {}: {}":
        "Error {} de Subsonic: {}",
    "unknown server grouping {}":
        "agrupación del servidor desconocida: {}",
    "Playlist radio: songs similar to its first {} tracks.":
        "Radio de playlist: canciones parecidas a sus primeras {} canciones.",
    "Subsonic radio failed ({}).":
        "Falló la radio de Subsonic ({}).",
    "The server found no similar songs (Navidrome needs Last.fm for this).":
        "El servidor no encontró canciones parecidas (Navidrome necesita Last.fm para esto).",
    "The server has no top songs for this artist (Navidrome takes them from Last.fm).":
        "El servidor no tiene canciones populares de este artista (Navidrome las saca de Last.fm).",
    "Top songs not available from this server ({}).":
        "Este servidor no ofrece canciones populares ({}).",
    "The server lists no similar artists in your library.":
        "El servidor no encuentra artistas parecidos en tu biblioteca.",
    "Similar artists not available from this server ({}).":
        "Este servidor no ofrece artistas parecidos ({}).",
    "Subsonic '{}' failed: {}":
        "'{}' de Subsonic falló: {}",
    "Subsonic '{}' refused the download":
        "'{}' de Subsonic rechazó la descarga",

    # --- providers/ytmusic.py ---
    "not available":
        "no disponible",
    "YouTube Music search failed: {}":
        "Falló la búsqueda en YouTube Music: {}",
    "Could not load the YouTube Music {} (unavailable or no network): {}":
        "No se pudo cargar de YouTube Music ({}; no disponible o sin red): {}",
    "{} subscribers":
        "{} suscriptores",
    "YouTube Music lists no top songs for this artist.":
        "YouTube Music no tiene canciones populares de este artista.",
    "YouTube Music lists no related artists for this artist.":
        "YouTube Music no tiene artistas relacionados con este artista.",
    "YouTube Music radio failed: {}":
        "Falló la radio de YouTube Music: {}",
    "Local playlist: radio based on its first song.":
        "Playlist local: radio basada en su primera canción.",
    "No artist radio on YouTube Music: based on their top song.":
        "YouTube Music no tiene radio de artista: basada en su canción más popular.",
    "Not a YouTube Music playlist id or URL.":
        "No es un id ni una URL de playlist de YouTube Music.",
    "yt-dlp finished without writing a file.":
        "yt-dlp terminó sin escribir ningún archivo.",

    # --- radio_bridge.py ---
    "YouTube Music {} failed ({}). Check your connection and try again.":
        "Falló YouTube Music ({}: {}). Revisa tu conexión e inténtalo de nuevo.",
    "artist lookup":
        "búsqueda del artista",
    "The search for the radio's tracks failed ({}).":
        "Falló la búsqueda de las canciones de la radio ({}).",
    "YouTube Music does not know this song, so there is nothing to build a radio from.":
        "YouTube Music no conoce esta canción, así que no hay nada con lo que montar una radio.",
    "YouTube Music has no radio for this artist.":
        "YouTube Music no tiene radio para este artista.",
    "Radio starts from a track, an artist or a playlist.":
        "La radio empieza desde una canción, un artista o una playlist.",
    "YouTube Music returned an empty radio. Try again.":
        "YouTube Music devolvió una radio vacía. Inténtalo de nuevo.",

    # --- scrobble.py ---
    "could not reach ListenBrainz ({})":
        "no se pudo conectar con ListenBrainz ({})",

    # --- secret_store.py ---
    "the keyring did not answer":
        "el llavero no respondió",

    # --- spicy_lyrics.py ---
    "Uploaded by ":
        "Subida por ",
    "Made by ":
        "Hecha por ",
    "Lyrics: {}":
        "Letra: {}",
    "no key":
        "sin clave",
    "local rate limit":
        "límite local de peticiones",
    "response too large":
        "respuesta demasiado grande",
    "invalid JSON":
        "JSON no válido",
    "unexpected JSON":
        "JSON inesperado",
    "Spicy Lyrics: the key was rejected, using LRCLIB (check Settings).":
        "Spicy Lyrics: la clave fue rechazada, se usa LRCLIB (revisa Ajustes).",
    "Spicy Lyrics: request limit reached, using LRCLIB for now.":
        "Spicy Lyrics: límite de peticiones alcanzado, se usa LRCLIB por ahora.",

    # --- spotify_import.py ---
    "Spotify is not signed in on this computer yet. To import, sign in once: press P, choose "
    "'spotify', complete the browser sign-in, then press P again and come back to this provider. "
    "Your library here is not touched.":
        "Spotify aún no tiene sesión iniciada en este equipo. Para importar, inicia sesión una vez: "
        "pulsa P, elige 'spotify', completa el inicio de sesión en el navegador, y luego pulsa P otra "
        "vez y vuelve a este proveedor. Tu biblioteca de aquí no se toca.",
    "\n"
    "• A playlist [b]file[/b] on this computer (.m3u8, .m3u, .json exported with W, .csv from "
    "Exportify, .txt with one 'Artist - Title' per line): type its path.":
        "\n"
        "• Un [b]archivo[/b] de playlist de este equipo (.m3u8, .m3u, .json exportado con W, .csv de "
        "Exportify, .txt con un 'Artista - Título' por línea): escribe su ruta.",
    "Spotify playlist link, or the path to a playlist file…":
        "Enlace de una playlist de Spotify, o la ruta de un archivo de playlist…",
    "Spotify or YouTube Music playlist link, or a file path…":
        "Enlace de una playlist de Spotify o YouTube Music, o la ruta de un archivo…",
    "Spotify playlist link, URI or ID, or a file path…":
        "Enlace, URI o ID de una playlist de Spotify, o la ruta de un archivo…",
    "Playlist link or ID, or the path to a playlist file…":
        "Enlace o ID de una playlist, o la ruta de un archivo de playlist…",
    "That Spotify playlist does not exist or is not public. Only public playlists can be imported by "
    "link.":
        "Esa playlist de Spotify no existe o no es pública. Por enlace solo se pueden importar playlists "
        "públicas.",
    "Spotify is limiting requests right now. Try again in a minute.":
        "Spotify está limitando las peticiones ahora mismo. Inténtalo de nuevo en un minuto.",
    "Reading a Spotify link needs your own Spotify developer app (Client ID and Client secret), "
    "as Spotify's terms ask: press P, choose 'spotify' and follow the steps (Spotify only lets "
    "Premium accounts create that app). Without one, export the playlist to a CSV file (for "
    "example with Exportify) and type the file's path here instead.":
        "Leer un enlace de Spotify necesita tu propia app de desarrollador de Spotify (Client ID y Client "
        "secret), como piden las condiciones de Spotify: pulsa P, elige 'spotify' y sigue los pasos "
        "(Spotify solo deja crear esa app a las cuentas Premium). Sin ella, exporta la playlist a un CSV "
        "(por ejemplo con Exportify) y escribe aquí la ruta del fichero.",
    "Could not reach Spotify (network problem). Try again.":
        "No se pudo conectar con Spotify (problema de red). Inténtalo de nuevo.",
    "Could not read that playlist: {}":
        "No se pudo leer esa playlist: {}",
    "(no name)":
        "(sin nombre)",
    "search failed: {}":
        "falló la búsqueda: {}",
    "Importing '{}' {}/{}…":
        "Importando '{}' {}/{}…",
    "network problem ({}); run the import again to resume":
        "problema de red ({}); lanza la importación otra vez para continuar",
    "Spotify playlist":
        "Playlist de Spotify",
    "Reading '{}' from Spotify…":
        "Leyendo '{}' de Spotify…",
    "Reading Liked Songs from Spotify…":
        "Leyendo Canciones que te gustan de Spotify…",
    "Followed Artists":
        "Artistas seguidos",
    "Reading {} from Spotify…":
        "Leyendo {} de Spotify…",
    "network problem; run the import again to resume":
        "problema de red; lanza la importación otra vez para continuar",

    # --- uploader.py ---
    "Set the WebDAV URL in Settings > Upload to Navidrome first.":
        "Define antes la URL de WebDAV en Ajustes > Subir a Navidrome.",
    "No WebDAV password saved for {} at {}: enter it again in Settings (it is stored per URL + user, "
    "so changing either one forgets it) or export {}.":
        "No hay contraseña de WebDAV guardada para {} en {}: escríbela otra vez en Ajustes (se guarda "
        "por URL + usuario, así que al cambiar cualquiera de los dos se olvida) o exporta {}.",
    "The WebDAV URL must start with http:// or https://":
        "La URL de WebDAV debe empezar por http:// o https://",
    "The WebDAV server refused the user/password.":
        "El servidor WebDAV rechazó el usuario/contraseña.",
    "This address does not accept uploads (405). Check that the WebDAV URL is the one of your WebDAV server, not Navidrome's.":
        "Esta dirección no admite subidas (405). Comprueba que la URL WebDAV sea la de tu servidor WebDAV, no la de Navidrome.",
    "The WebDAV server answered {}.":
        "El servidor WebDAV respondió {}.",
    "Could not reach the WebDAV server ({}).":
        "No se pudo conectar con el servidor WebDAV ({}).",
    "Could not create the folder '{}' ({}).":
        "No se pudo crear la carpeta '{}' ({}).",
    "The WebDAV server refused the user/password (or no write permission).":
        "El servidor WebDAV rechazó el usuario/contraseña (o no hay permiso de escritura).",
    "The upload was refused ({}).":
        "La subida fue rechazada ({}).",

    # --- visualizer.py ---
    "cava is not installed":
        "cava no está instalado",
    "cava could not start ({})":
        "cava no pudo arrancar ({})",
    "cava exited ({})":
        "cava terminó ({})",

    # --- widgets.py ---
    "Page Up":
        "Re Pág",
    "Page Down":
        "Av Pág",
    "To table":
        "A la tabla",

    # --- ytdlp_update.py ---
    "Windows installer (updates go to the app data folder)":
        "instalador de Windows (las actualizaciones van a la carpeta de datos de la app)",
    "pip (virtual environment)":
        "pip (entorno virtual)",
    "yt-dlp program on PATH":
        "programa yt-dlp del PATH",
    "not installed":
        "no instalado",
    "This Python is managed by the system. Install the app with pipx or in a virtual environment to "
    "update yt-dlp from here.":
        "Este Python lo gestiona el sistema. Instala la app con pipx o en un entorno virtual para "
        "actualizar yt-dlp desde aquí.",
    "pip failed: {}":
        "pip falló: {}",
    "yt-dlp updated with pip.":
        "yt-dlp actualizado con pip.",
    "pipx upgrade yt-dlp failed: {}":
        "pipx upgrade yt-dlp falló: {}",
    "yt-dlp -U failed: {}":
        "yt-dlp -U falló: {}",
    "could not update the yt-dlp program: {}":
        "no se pudo actualizar el programa yt-dlp: {}",
    "Updating the bundled yt-dlp is only supported on Windows.":
        "Actualizar el yt-dlp incluido solo está disponible en Windows.",
    "Checksum mismatch for {}; nothing was replaced.":
        "La suma de comprobación de {} no coincide; no se reemplazó nada.",
    "yt-dlp is in use right now. Try again between two tracks.":
        "yt-dlp está en uso ahora mismo. Inténtalo entre dos canciones.",
    "({} could not be updated: {})":
        "({} no se pudo actualizar: {})",
    "yt-dlp is already being updated.":
        "yt-dlp ya se está actualizando.",
    "the browser's cookies could not be read (Chrome and Edge on Windows lock or encrypt them; close the browser, or use Firefox or a cookies.txt file)":
        "no se pudieron leer las cookies del navegador (Chrome y Edge en Windows las bloquean o cifran; cierra el navegador, o usa Firefox o un cookies.txt)",
    "{} (YouTube asked to sign in first: {})":
        "{} (YouTube pidió antes iniciar sesión: {})",
    "The WebDAV server could not answer ({}).":
        "El servidor WebDAV no pudo responder ({}).",
    "yt-dlp {} downloaded.":
        "yt-dlp {} descargado.",
    "yt-dlp program updated.":
        "Programa yt-dlp actualizado.",
    "yt-dlp was updated, but the yt-dlp program mpv uses ({}) does not run.":
        "yt-dlp se actualizó, pero el programa yt-dlp que usa mpv ({}) no arranca.",
    "The yt-dlp program mpv uses ({}) is still {} (expected {}): {}.":
        "El programa yt-dlp que usa mpv ({}) sigue en la {} (se esperaba la {}): {}.",
    "update it or remove it":
        "actualízalo o quítalo",
    "Update failed: {}":
        "Falló la actualización: {}",

    # --- app: núcleo, ajustes guardados, crear/borrar playlists ---
    " Deleted {} older copies to fit.":
        " Se borraron {} copias antiguas para hacer sitio.",
    "\n"
    "Pick the provider again (P) to apply the new server settings.":
        "\n"
        "Vuelve a elegir el proveedor (P) para aplicar los nuevos ajustes del servidor.",
    "See the log for librespot's output.":
        "Mira en el log la salida de librespot.",

    # --- biblioteca ---
    "on {}":
        "en {}",
    "keyring":
        "llavero",
    "environment ":
        "variable de entorno ",
    "[b]yt-dlp:[/b] ":
        "[b]yt-dlp:[/b] ",

    # --- letras ---
    "karaoke (word by word)":
        "karaoke (palabra a palabra)",
    "line by line":
        "línea a línea",

    # --- descargas ---
    ", {} failed":
        ", {} fallidas",
    ". Offline: {} songs, {} of {}":
        ". Sin conexión: {} canciones, {} de {}",

    # --- reproducción y favoritos ---
    "Saved":
        "Guardado en",
    "Followed":
        "seguido",
    "Unfollowed":
        "dejado de seguir",
    "Removed from":
        "Quitado de",
    "Added to":
        "Añadido a",

    # --- exportar / importar / copiar playlists ---
    " (list: {})":
        " (lista: {})",

    # --- selector de proveedor ---
    "on (used when a key is found)":
        "activado (se usa cuando hay clave)",
    "off, LRCLIB only":
        "desactivado, solo LRCLIB",

    # --- ajustes (resto) ---
    "not set up":
        "sin configurar",
    " as ":
        " como ",

    # --- importar desde Spotify ---
    ", {} errors":
        ", {} errores",
    "Report (doubtful / not found): {}":
        "Informe (dudosas / no encontradas): {}",

    # --- subida a Navidrome ---
    ", {} already there":
        ", {} ya estaban",
    ", {} not ready yet (could not tag them; press u again)":
        ", {} aún sin preparar (no se pudieron etiquetar; pulsa u otra vez)",
    ", {} failed ({})":
        ", {} fallidas ({})",
    ". Set the Subsonic server in Settings so Navidrome rescans by itself; otherwise rescan from its "
    "web":
        ". Configura el servidor Subsonic en Ajustes para que Navidrome reescanee solo; si no, reescanea "
        "desde su web",
    ", Navidrome is rescanning":
        ", Navidrome está reescaneando",
    ", but Navidrome did not accept the rescan":
        ", pero Navidrome no aceptó el reescaneo",

    # --- visualizador y carátula ---
    "  (paused)":
        "  (en pausa)",

    # --- keymap.py ---
    ", or edit {}":
        ", o edita {}",

    # --- radio_bridge.py ---
    " ({} not found here).":
        " ({} no encontradas aquí).",

    # --- varios (columnas, plurales, palabras sueltas) ---
    "Where spt-tui searches, keeps your library and plays. Switching is instant and keeps each "
    "provider's library.":
        "Dónde busca spt-tui, guarda tu biblioteca y reproduce. El cambio es instantáneo y conserva la "
        "biblioteca de cada proveedor.",
    "That .json file is not a playlist exported by SPT-TUI.":
        "Ese archivo .json no es una playlist exportada por SPT-TUI.",
    "spt-tui is connected":
        "spt-tui está conectado",
    "{} albums":
        "{} álbumes",
    "1 album":
        "1 álbum",
    " (≈ {} lines approximate)":
        " (≈ {} líneas aproximadas)",
    " (≈ 1 line approximate)":
        " (≈ 1 línea aproximada)",
    "available":
        "disponible",
    "unavailable: ":
        "no disponible: ",
    "the playlist is unchanged":
        "la playlist no cambia",
    "set":
        "definido",
    "song": "canción", "artist": "artista", "album": "álbum",
    "show": "podcast", "episode": "episodio", "search": "búsqueda", "radio": "radio",
    "[b]Saving the queue…[/b] wait for it to finish.": "[b]Guardando la cola…[/b] espera a que termine.",
    "[b]Already downloading[/b] these songs (see Library > {}).": "[b]Ya se están descargando[/b] estas canciones (mira Biblioteca > {}).",

    # --- textos que el código compone por trozos ---
    "[b]Import a playlist[/b]\n"
    "• Spotify link (public playlist): it is [b]copied[/b] into your local library and each song is "
    "matched against the files in your music folder. Reading the link needs your own Spotify app.":
        "[b]Importar una playlist[/b]\n"
        "• Enlace de Spotify (playlist pública): se [b]copia[/b] a tu biblioteca local y cada canción se "
        "busca entre los archivos de tu carpeta de música. Leer el enlace necesita tu propia app de Spotify.",
    "[b]Import a playlist[/b]\n"
    "• Spotify link (public playlist): it is [b]copied[/b] into your local library and each song is "
    "matched on YouTube Music. Reading the link needs your own Spotify app.\n"
    "• YouTube Music link or ID: it is added as it is, and stays on YouTube.":
        "[b]Importar una playlist[/b]\n"
        "• Enlace de Spotify (playlist pública): se [b]copia[/b] a tu biblioteca local y cada canción se "
        "busca en YouTube Music. Leer el enlace necesita tu propia app de Spotify.\n"
        "• Enlace o ID de YouTube Music: se añade tal cual y sigue en YouTube.",
    "[b]Add a playlist to your library[/b]\n"
    "• Spotify playlist link, spotify:playlist: URI or ID: it is followed on your Spotify account "
    "(nothing is copied).":
        "[b]Añadir una playlist a tu biblioteca[/b]\n"
        "• Enlace de una playlist de Spotify, URI spotify:playlist: o ID: se sigue en tu cuenta de "
        "Spotify (no se copia nada).",
    "[b]Import a playlist[/b]\n"
    "• A playlist link or ID.":
        "[b]Importar una playlist[/b]\n"
        "• El enlace o el ID de una playlist.",
    "\n"
    "Press Enter.":
        "\n"
        "Pulsa Enter.",
    "\n"
    "Paste it and press Enter.":
        "\n"
        "Pégalo y pulsa Enter.",
    " (could not be saved to disk)":
        " (no se pudo guardar en disco)",
    "Key: not found. ":
        "Clave: no encontrada. ",
    "[b]Lyrics loading…[/b]":
        "[b]Cargando la letra…[/b]",
    "[b]Lyrics:[/b] ":
        "[b]Letras:[/b] ",
    "[b]Lyrics unavailable.[/b] Press Ctrl+R to retry.":
        "[b]Letra no disponible.[/b] Pulsa Ctrl+R para reintentar.",
    "[b]Lyrics not found[/b]":
        "[b]Letra no encontrada[/b]",
    "Queue · 1 song": "Cola · 1 canción",
    "Queue · {} songs":
        "Cola · {} canciones",
    "{} matched, {} doubtful, {} not found":
        "{} encontradas, {} dudosas, {} no encontradas",
    "[b]Artist:[/b] {}":
        "[b]Artista:[/b] {}",
    "top tracks":
        "canciones populares",
    "albums":
        "álbumes",
    "singles":
        "sencillos",
    "related":
        "relacionados",
    "[b $warning]•[/] marks a key you changed. Change any key in Settings > Keys (or press {})":
        "[b $warning]•[/] marca una tecla que has cambiado. Cambia cualquier tecla en Ajustes > Teclas "
        "(o pulsa {})",
    "Suggestions by YouTube Music, played from this provider":
        "Sugerencias de YouTube Music, reproducidas desde este proveedor",
    "Add your key to the keyring: {}  (it asks for the key), or set {}. Free key: "
    "developers.spicylyrics.org. Without it lyrics come from LRCLIB.":
        "Añade tu clave al llavero: {}  (te pide la clave), o define {}. Clave gratuita: "
        "developers.spicylyrics.org. Sin ella las letras salen de LRCLIB.",
    "Set {} to your key. Free key: developers.spicylyrics.org. Without it lyrics come from LRCLIB.":
        "Define {} con tu clave. Clave gratuita: developers.spicylyrics.org. Sin ella las letras salen de LRCLIB.",
    "This radio needs YouTube Music's tools (ytmusicapi), which spt-tui does not include: pip install \"spt-tui[ytmusic]\" (or, in the Windows app, Settings › yt-dlp › Install).":
        "Esta radio necesita las herramientas de YouTube Music (ytmusicapi), que spt-tui no incluye: pip install \"spt-tui[ytmusic]\" (o, en la app de Windows, Ajustes › yt-dlp › Instalar).",
    "Singles": "Sencillos",
    "[b]spt_config.json could not be read[/b]: using default settings; "
    "changes will not be saved this session so the file is not overwritten.":
        "[b]No se pudo leer spt_config.json[/b]: se usan los ajustes por defecto; "
        "los cambios no se guardarán en esta sesión para no sobrescribir el fichero.",
    "[b]spt_config.json could not be read[/b]: using default settings. "
    "The old file was kept as spt_config.json.bad.":
        "[b]No se pudo leer spt_config.json[/b]: se usan los ajustes por defecto. "
        "El fichero anterior se ha guardado como spt_config.json.bad.",
    "[b]Couldn't check the current state[/b] — nothing changed, try again in a moment.":
        "[b]No se pudo comprobar el estado actual[/b]: no se ha cambiado nada, inténtalo dentro de un momento.",
    "The keyring did not accept the Client secret (locked?). It was saved in "
    "clear text in spt_config.json; unlock the keyring and save again to move it.":
        "El llavero no aceptó el Client secret (¿bloqueado?). Se ha guardado en claro "
        "en spt_config.json; desbloquea el llavero y vuelve a guardar para moverlo.",
    "No keyring here: the Client secret was saved in clear text in spt_config.json "
    "(leave it empty to use PKCE).":
        "No hay llavero en este equipo: el Client secret se ha guardado en claro en "
        "spt_config.json (déjalo vacío para usar PKCE).",
    # --- segunda pasada zona B (F3B-16), 2026-11-25 ---
    "spt_config.json could not be written: these credentials work for this "
    "session only. Check the folder's permissions and space.":
        "No se pudo escribir spt_config.json: estas credenciales solo valen en esta "
        "sesión. Revisa los permisos y el espacio de la carpeta.",
    # --- capa 3, bloque 3 ---
    "No devices found. Open Spotify and try again.":
        "No se encontró ningún dispositivo. Abre Spotify y vuelve a intentarlo.",
    "No active devices found. Open Spotify and try again.":
        "No hay ningún dispositivo activo. Abre Spotify y vuelve a intentarlo.",
    "[b]Spicy Lyrics:[/b] {}": "[b]Spicy Lyrics:[/b] {}",
    "No checksum for {}; nothing was replaced.":
        "No hay suma de comprobación para {}; no se ha reemplazado nada.",
    "yt-dlp is not installed (pip install \"spt-tui[ytmusic]\").":
        "yt-dlp no está instalado (pip install \"spt-tui[ytmusic]\").",
    "[b]Could not read your history:[/b] {}": "[b]No se pudo leer tu historial:[/b] {}",
    "playlist": "playlist",
    "[b]Muted[/b]": "[b]Silenciado[/b]",
    "{} songs": "{} canciones",
    "[b]Could not save the settings file[/b] (spt_config.json): the change only lasts until you quit. See the log.":
        "[b]No se pudo guardar el fichero de ajustes[/b] (spt_config.json): el cambio solo dura hasta que "
        "cierres la app. Mira el log.",
    "[b]Collaborative playlists are private:[/b] it is created as private.":
        "[b]Las playlists colaborativas son privadas:[/b] se crea como privada.",

    # --- final review fixes (2026-11-24) ---
    "Spotify sign-in needed: sign in again from the app.":
        "Hay que volver a iniciar sesión en Spotify: inicia sesión de nuevo desde la app.",
    "({} local files left out: Spotify cannot add them.)":
        "({} archivos locales no añadidos: Spotify no permite añadirlos.)",
    "Local playlists are not removed with f.": "Las playlists locales no se quitan con f.",
    "could not start mpv: {}": "no se pudo iniciar mpv: {}",
    "[b]Too long for {}:[/b] use 1 to {} seconds.": "[b]Demasiado largo para {}:[/b] usa de 1 a {} segundos.",
    "Could not save the settings file (spt_config.json): the change only lasts until you quit. See the log.":
        "No se pudo guardar el fichero de ajustes (spt_config.json): el cambio solo dura hasta que cierres la app. "
        "Mira el log.",

    # --- Opus 2 (2026-11-24) ---
    "'{}' has an invalid value: using its default keys.":
        "'{}' tiene un valor no válido: se usan sus teclas por defecto.",
    "'{}' has no valid key ({}): left without a key.":
        "'{}' no tiene ninguna tecla válida ({}): se queda sin tecla.",
    "yt-dlp updated with pipx.": "yt-dlp actualizado con pipx.",
    "pipx failed: {}": "pipx falló: {}",
    "pipx is not on PATH. Update yt-dlp from a terminal with: {}":
        "pipx no está en el PATH. Actualiza yt-dlp desde una terminal con: {}",
    "This Python has no pip. Install pip in it, or update yt-dlp the way the app was installed.":
        "Este Python no tiene pip. Instálale pip, o actualiza yt-dlp de la misma forma en que instalaste la app.",

    # --- Multi-Add rehecho y Guardar en playlist (F), 2026-11-24 ---
    "Save to…": "Guardar en…",
    "Save the song playing (or the highlighted one) to a playlist you choose":
        "Guarda la canción que suena (o la resaltada) en la playlist que elijas",
    "Multi-Add: mark songs of the list (Enter, Shift+↑↓, a, i, u) and add them to a playlist":
        "Multi-Add: marca canciones de la lista (Enter, Shift+↑↓, a, i, u) y añádelas a una playlist",
    "0 of {} marked · Enter marks the highlighted song": "0 de {} marcadas · Enter marca la canción resaltada",
    "Add the [b]{}[/b] marked songs to:": "Añadir las [b]{}[/b] canciones marcadas a:",
    "Add the marked song, [b]{}[/b], to:": "Añadir la canción marcada, [b]{}[/b], a:",
    "Add to playlist": "Añadir a playlist",
    "Enter / x  mark · Shift+↑↓  mark a range · a  all / none · i  invert · u  undo · {}  choose the playlist · Esc  cancel":
        "Enter / x  marcar · Shift+↑↓  marcar un tramo · a  todas / ninguna · i  invertir · u  deshacer · "
        "{}  elegir la playlist · Esc  cancelar",
    "Esc again to discard the {} marked songs (any other key keeps them).":
        "Pulsa Esc otra vez para descartar las {} canciones marcadas (cualquier otra tecla las conserva).",
    "Multi-Add: mark the songs to add": "Multi-Add: marca las canciones que quieres añadir",
    "Save the highlighted song, [b]{}[/b], to:": "Guardar la canción resaltada, [b]{}[/b], en:",
    "Save the current song, [b]{}[/b], to:": "Guardar la canción actual, [b]{}[/b], en:",
    "[b]Not added:[/b] {}": "[b]No se ha añadido:[/b] {}",
    "[b]Added {} songs to[/b] {}": "[b]Añadidas {} canciones a[/b] {}",
    "[b]Multi-Add cancelled:[/b] nothing was added.": "[b]Multi-Add cancelado:[/b] no se ha añadido nada.",
    "[b]Multi-Add:[/b] open a list of songs (a playlist, Liked Songs, an album, search results…) and press it there.":
        "[b]Multi-Add:[/b] abre una lista de canciones (una playlist, Canciones que te gustan, un álbum, resultados de "
        "búsqueda…) y púlsalo ahí.",
    "[b]Multi-Add:[/b] this list has no songs that a playlist can take.":
        "[b]Multi-Add:[/b] esta lista no tiene canciones que se puedan añadir a una playlist.",
    "[b]No playlist can take songs here.[/b] Create one first (Library > Playlists) and try again.":
        "[b]Aquí no hay ninguna playlist que admita canciones.[/b] Crea una primero (Biblioteca > Playlists) "
        "y vuelve a intentarlo.",
    "[b]No songs selected to add.[/b]": "[b]No hay canciones marcadas para añadir.[/b]",
    "[b]Not added:[/b] the service refused it. You can only add to your own playlists or to collaborative ones.":
        "[b]No se ha añadido:[/b] el servicio lo ha rechazado. Solo puedes añadir a tus playlists o a las "
        "colaborativas.",
    "[b]Nothing to save:[/b] play a song, or highlight one in a list.":
        "[b]Nada que guardar:[/b] pon una canción o resalta una en una lista.",
    "[b]Saved[/b] {} [b]to[/b] {}": "[b]Guardada[/b] {} [b]en[/b] {}",
    "[b]{}[/b] of {} marked · {}: choose the playlist": "[b]{}[/b] de {} marcadas · {}: elegir la playlist",
    "Esc again to discard the marked song (any other key keeps it).":
        "Pulsa Esc otra vez para descartar la canción marcada (cualquier otra tecla la conserva).",
    "unexpected answer from Last.fm": "respuesta inesperada de Last.fm",
    "unknown source": "fuente desconocida",
    "Type something after {}.": "Escribe algo después de {}.",
    "the optional 'ytmusicapi' package is not installed (pip install \"spt-tui[ytmusic]\").":
        "el paquete opcional 'ytmusicapi' no está instalado (pip install \"spt-tui[ytmusic]\").",
    "yt-dlp was not found on PATH (pip install \"spt-tui[ytmusic]\" or install yt-dlp).":
        "no se encontró yt-dlp en el PATH (pip install \"spt-tui[ytmusic]\" o instala yt-dlp).",
    "That is not a link to a Spotify playlist.": "Eso no es un enlace a una playlist de Spotify.",
    "Log: {}": "Registro: {}",
    "[b]Too much for {}:[/b] use 1 to {} percent.": "[b]Demasiado para {}:[/b] usa de 1 a {} por ciento.",
    "unexpected answer from ListenBrainz": "respuesta inesperada de ListenBrainz",
    "Save the last played song, [b]{}[/b], to:": "Guardar la última canción escuchada, [b]{}[/b], en:",
    "[b]Could not load your playlists.[/b] Check the connection and try again.":
        "[b]No se pudieron cargar tus playlists.[/b] Comprueba la conexión y vuelve a intentarlo.",
    "back to the marks": "volver a las marcas",
    "cancel": "cancelar",
    "collaborative": "colaborativa",
    "{} playlists are not listed: they belong to someone else (you can only add to yours or to collaborative ones).":
        "{} playlists no aparecen: son de otra persona (solo puedes añadir a las tuyas o a las colaborativas).",
    "↑↓ choose · Enter add · Esc {}": "↑↓ elegir · Enter añadir · Esc {}",
    "'{}': unknown key {} ignored.": "'{}': tecla desconocida {} ignorada.",
    "That .csv file could not be read: {}": "No se pudo leer ese .csv: {}",
    '[b]Not added:[/b] your Spotify sign-in is older than the permission to change playlists. Sign in again to grant it.':
        '[b]No se añadió:[/b] tu inicio de sesión de Spotify es anterior al permiso para cambiar playlists. Vuelve a iniciar sesión para concederlo.',
    'Spotify needs permission to change your playlists: authorize again.':
        'Spotify necesita permiso para cambiar tus playlists: vuelve a autorizar.',
    '[b]Not added:[/b] Spotify is limiting requests right now. Try again in a minute.':
        '[b]No se añadió:[/b] Spotify está limitando las peticiones ahora mismo. Prueba dentro de un minuto.',
    'This version needs new Spotify permissions ({}). Authorize again; nothing else changes.':
        'Esta versión necesita permisos nuevos de Spotify ({}). Vuelve a autorizar; no cambia nada más.',
    '  [dim](incomplete)[/dim]':
        '  [dim](incompleta)[/dim]',
    '[b]Playlist only partly loaded:[/b] {}':
        '[b]Playlist cargada solo en parte:[/b] {}',
    '[b]Playback:[/b] {}':
        '[b]Reproducción:[/b] {}',
    'Not a web link: {}':
        'No es un enlace web: {}',
    'Updating runs this command (then restart spt):':
        'Actualizar ejecuta este comando (después reinicia spt):',
    'Update to {}':
        'Actualizar a la {}',
    'This is a source checkout: update it yourself (your local changes stay yours):':
        'Es una copia del código fuente: actualízala tú (tus cambios locales siguen siendo tuyos):',
    'Show the command':
        'Mostrar el comando',
    'Download the new installer from the release page:':
        'Descarga el instalador nuevo desde la página de la versión:',
    'Version {} is available (you have {}).':
        'Ya está disponible la versión {} (tienes la {}).',
    'Keep this version':
        'Seguir en esta versión',
    "Don't ask again for this version":
        'No volver a preguntar por esta versión',
    'Enter or Space choose · ←→ Tab move · Esc keep this version · Settings > Updates turns the check off':
        'Enter o Espacio elegir · ←→ Tab moverse · Esc seguir en esta versión · Ajustes > Actualizaciones la desactiva',
    '⟳ New version':
        '⟳ Versión nueva',
    'Update from a terminal with: {}':
        'Actualiza desde una terminal con: {}',
    'The update could not start ({}). Run: {}':
        'La actualización no pudo empezar ({}). Ejecuta: {}',
    'Updated. Restart spt to use the new version.':
        'Actualizado. Reinicia spt para usar la versión nueva.',
    'The update failed: {}. Run: {}':
        'La actualización falló: {}. Ejecuta: {}',
    'Version {} will not be offered again. Settings > Updates checks by hand.':
        'No se volverá a ofrecer la versión {}. En Ajustes > Actualizaciones puedes comprobarlo a mano.',
    '[b]Updating to {}…[/b] (it can take a minute)':
        '[b]Actualizando a la {}…[/b] (puede tardar un minuto)',
    'Download it from {}':
        'Descárgala desde {}',
    'On: check for new versions at startup (default)':
        'Activado: buscar versiones nuevas al arrancar (por defecto)',
    'Check now':
        'Comprobar ahora',
    'Stable releases (default)':
        'Versiones estables (por defecto)',
    'Also pre-releases (betas)':
        'También versiones previas (betas)',
    'the installer from the release page':
        'el instalador de la página de la versión',
    'This version: {}. Installed with: {}. Update command: {}':
        'Esta versión: {}. Instalada con: {}. Comando para actualizar: {}',
    'Not offered again: version {}.':
        'No se vuelve a ofrecer: versión {}.',
    'Updates':
        'Actualizaciones',
    'Privacy':
        'Privacidad',
    'Updates & privacy':
        'Actualizaciones y privacidad',
    'New versions, local data':
        'Versiones nuevas, datos locales',
    'Once a day at most, the app asks GitHub for the newest release (nothing about you is sent). Without a connection it says nothing.':
        'Como mucho una vez al día, la app pregunta a GitHub por la última versión (no se envía nada tuyo). Sin conexión no dice nada.',
    "Delete caches (covers, lyrics, playlist caches, and Import from Spotify's matches and answers)":
        'Borrar cachés (carátulas, letras, cachés de playlists, y las coincidencias y respuestas de Import from Spotify)',
    'Delete listening history, recently played, saved sessions and unsent scrobbles':
        'Borrar historial de escucha, escuchado recientemente, sesiones guardadas y scrobbles sin enviar',
    'Delete the logs':
        'Borrar los registros (logs)',
    'Sign out: delete the Spotify token and saved logins':
        'Cerrar sesión: borrar el token de Spotify y los inicios de sesión guardados',
    'Disconnect Spotify: delete its token, saved logins, caches and listening history':
        'Desconectar Spotify: borrar su token, los inicios de sesión, las cachés y el historial',
    'Your Spotify sign-in has expired: sign in again from the app.':
        'La sesión de Spotify ha caducado: inicia sesión otra vez desde la app.',
    'Before you connect Spotify':
        'Antes de conectar Spotify',
    'Terms of use and privacy':
        'Condiciones de uso y privacidad',
    'spt-tui is not made or endorsed by Spotify. It uses your own Spotify developer app and keeps everything on your computer.':
        'spt-tui no está hecho ni respaldado por Spotify. Usa tu propia app de desarrollador de Spotify y lo guarda todo en tu equipo.',
    'Terms: no warranties from Spotify; do not reverse-engineer it or copy (rip) its audio.':
        'Condiciones: Spotify no da ninguna garantía; no hagas ingeniería inversa ni copies (ripees) su audio.',
    'Privacy: your sign-in, temporary caches and listening history stay here. Settings › Privacy › Disconnect Spotify deletes them.':
        'Privacidad: tu sesión, las cachés temporales y el historial se quedan aquí. Ajustes › Privacidad › Desconectar Spotify los borra.',
    'Read both before accepting: github.com/naarvent/spt-tui (TERMS.md and PRIVACY.md).':
        'Lee las dos antes de aceptar: github.com/naarvent/spt-tui (TERMS.md y PRIVACY.md).',
    'Spotify · terms of use':
        'Spotify · condiciones de uso',
    'Without accepting, spt-tui still works with your other sources.':
        'Si no aceptas, spt-tui sigue funcionando con tus otras fuentes.',
    'I accept':
        'Acepto',
    'Open in Spotify':
        'Abrir en Spotify',
    'Open the highlighted item (or the song playing) in Spotify':
        'Abrir en Spotify lo resaltado (o la canción que suena)',
    'Open in Spotify works with the Spotify source.':
        'Abrir en Spotify funciona con la fuente Spotify.',
    '[b]Nothing to open:[/b] play a song, or highlight a row.':
        '[b]Nada que abrir:[/b] pon una canción o resalta una fila.',
    'Turn on Spotify Soloist?':
        '¿Activar Spotify Soloist?',
    "Spotify Soloist (Spotify's own player)":
        'Spotify Soloist (el reproductor de Spotify)',
    "Soloist is Spotify's headless player. spt-tui does not include it: you get it from Spotify and use your own Soloist API key. The account that makes the key needs Premium, and each version stops working after 90 days.":
        'Soloist es el reproductor sin interfaz de Spotify. spt-tui no lo incluye: lo obtienes de Spotify y usas tu propia clave de Soloist. La cuenta que crea la clave necesita Premium, y cada versión deja de funcionar a los 90 días.',
    "Using it means accepting Spotify's Terms and Conditions of Use. Do not share your key or the program.":
        'Usarlo implica aceptar las Condiciones de uso de Spotify. No compartas tu clave ni el programa.',
    'Set up Spotify Soloist':
        'Configurar Spotify Soloist',
    'Download it for me':
        'Descargarlo por mí',
    'Open the download page':
        'Abrir la página de descarga',
    'Or the path of a soloist you installed yourself, then Enter':
        'O la ruta de un soloist que hayas instalado tú, y Enter',
    '[b]API key[/b]  Make one in the Spotify developer dashboard (Soloist API key), paste it and press Enter. Soloist keeps it; spt-tui does not.':
        '[b]Clave[/b]  Créala en el panel de desarrolladores de Spotify (Soloist API key), pégala y pulsa Enter. La guarda Soloist; spt-tui no.',
    'Start':
        'Iniciar',
    'Key page':
        'Página de la clave',
    '[b]Program[/b]  ● found: {}':
        '[b]Programa[/b]  ● encontrado: {}',
    'This version has expired: get the new one.':
        'Esta versión ha caducado: consigue la nueva.',
    'This version works for {} more days.':
        'Esta versión funciona {} días más.',
    '[b]Program[/b]  ○ not installed yet. Spotify does not let apps include it.':
        '[b]Programa[/b]  ○ sin instalar. Spotify no deja que las apps lo incluyan.',
    'Key saved (paste a new one to replace it)':
        'Clave guardada (pega otra para cambiarla)',
    'Installed.':
        'Instalado.',
    'Downloading from Spotify…':
        'Descargando de Spotify…',
    'Download failed: {}':
        'La descarga falló: {}',
    'There is no file there.':
        'Ahí no hay ningún fichero.',
    'Key saved.':
        'Clave guardada.',
    'The key could not be saved: install Soloist first and check the key.':
        'No se pudo guardar la clave: instala Soloist primero y revísala.',
    'Download the file for your computer: it is picked up from Downloads on its own.':
        'Descarga el fichero para tu equipo: se recoge solo de Descargas.',
    '[b]Once only:[/b] open Spotify on this computer or your phone (same network), open its devices and choose [b]{}[/b]. Waiting…':
        '[b]Solo una vez:[/b] abre Spotify en este equipo o en el móvil (misma red), abre sus dispositivos y elige [b]{}[/b]. Esperando…',
    'This Soloist version stops working in {} days: get the new one.':
        'Esta versión de Soloist deja de funcionar en {} días: consigue la nueva.',
    'This Soloist build has expired: install the new one (Devices › Soloist).':
        'Esta versión de Soloist ha caducado: instala la nueva (Dispositivos).',
    'Soloist stopped (code {}).':
        'Soloist se ha parado (código {}).',
    'Local Spotify player':
        'Reproductor local de Spotify',
    'Spotify Soloist (official, your own API key)':
        'Spotify Soloist (oficial, con tu clave)',
    'librespot (unofficial, open source)':
        'librespot (no oficial, código abierto)',
    'Copy / sync':
        'Copiar / sync',
    "Copy somebody else's playlist into a private one of yours, or bring a copy up to date":
        'Copiar una playlist ajena a una privada tuya, o poner al día una copia',
    'Copying playlists works with the Spotify source.':
        'Copiar playlists funciona con la fuente Spotify.',
    '[b]Highlight a playlist[/b] to copy it or bring its copy up to date.':
        '[b]Resalta una playlist[/b] para copiarla o poner al día su copia.',
    'Press the key again to copy this playlist (name, cover and songs) into a new private playlist of yours.':
        'Pulsa otra vez para copiar esta playlist (nombre, carátula y canciones) a una playlist privada tuya nueva.',
    '[b]Copying…[/b]':
        '[b]Copiando…[/b]',
    '[b]Syncing…[/b]':
        '[b]Sincronizando…[/b]',
    '[b]Synced:[/b] {} new songs.':
        '[b]Sincronizada:[/b] {} canciones nuevas.',
    'That playlist is already yours.':
        'Esa playlist ya es tuya.',
    '[b]Copied {} songs[/b] to your private playlist «{}».':
        '[b]Copiadas {} canciones[/b] a tu playlist privada «{}».',
    '[b]Copy failed:[/b] {}':
        '[b]La copia falló:[/b] {}',
    '[b]Playlist copies synced:[/b] {} new songs.':
        '[b]Copias sincronizadas:[/b] {} canciones nuevas.',
    "This playlist is somebody else's, so Spotify's rules do not allow exporting it. Press [b]C[/b] to copy it into a private playlist of yours.":
        'Esta playlist es de otra persona y las normas de Spotify no dejan exportarla. Pulsa [b]C[/b] para copiarla a una playlist privada tuya.',
    'Off (press C on a copy to sync it)':
        'No (pulsa C sobre la copia)',
    'On (at every start)':
        'Sí (en cada arranque)',
    'Playlist copies':
        'Copias de playlists',
    "Copies of other people's playlists (key C): add their new songs to your copy.":
        'Copias de playlists ajenas (tecla C): añade a tu copia sus canciones nuevas.',
    '[b]Playlist copies:[/b] synced at start':
        '[b]Copias de playlists:[/b] se sincronizan al arrancar',
    '[b]Playlist copies:[/b] synced by hand':
        '[b]Copias de playlists:[/b] se sincronizan a mano',
    'Without accepting the terms Spotify stays signed out.':
        'Sin aceptar las condiciones, Spotify se queda sin sesión.',
    'See the log for its output.':
        'Mira el registro para ver qué dijo.',
    'Sleep timer':
        'Temporizador',
    'Stop the music after 15, 30, 60 or 90 minutes':
        'Parar la música a los 15, 30, 60 o 90 minutos',
    'The music stops in {} min. Press the key again to change it.':
        'La música se para en {} min. Pulsa otra vez para cambiarlo.',
    'Sleep timer off.':
        'Temporizador apagado.',
    'The music will stop in {} min.':
        'La música se parará en {} min.',
    'Sleep timer: paused.':
        'Temporizador: en pausa.',
    '[b]Highlight one of your Spotify playlists[/b] to check it.':
        '[b]Resalta una de tus playlists de Spotify[/b] para revisarla.',
    '[b]Checking…[/b]':
        '[b]Revisando…[/b]',
    'Only your own playlists can be checked.':
        'Solo se pueden revisar tus playlists.',
    '[b]Removed {} repeats.[/b] Copy of how it was: {}':
        '[b]Quitadas {} repetidas.[/b] Copia de cómo estaba: {}',
    '{} repeated songs, {} unavailable.':
        '{} canciones repetidas, {} no disponibles.',
    'Press the key again to remove the repeats.':
        'Pulsa otra vez para quitar las repetidas.',
    '[b]Check failed:[/b] {}':
        '[b]La revisión falló:[/b] {}',
    'Nothing to put back.':
        'No hay nada que recuperar.',
    '[b]Put back[/b] into the playlist.':
        '[b]Devuelta[/b] a la playlist.',
    '[b]Could not put it back.[/b]':
        '[b]No se pudo devolver.[/b]',
    'Check playlist':
        'Revisar playlist',
    'Repeated and unavailable songs of your playlist (again: remove the repeats)':
        'Repetidas y no disponibles de tu playlist (otra vez: quitar las repetidas)',
    'Undo remove':
        'Deshacer quitar',
    'Put back the last song removed from a playlist':
        'Devolver la última canción quitada de una playlist',
    'Mini mode':
        'Modo mini',
    'Only the player bar':
        'Solo la barra de reproducción',
    'Quick tour':
        'Tutorial rápido',
    "Spotify does not let apps read this playlist's songs.":
        'Spotify no deja que las apps lean las canciones de esta playlist.',
    'That copy no longer exists; press the key again to make a new one.':
        'Esa copia ya no existe; pulsa otra vez para hacer una nueva.',
    'Delete all of the above':
        'Borrar todo lo anterior',
    "Kept on this computer, in the data folder: caches, the listening history, saved sessions, logs and sign-ins. Settings, keys, your local library and downloads are never deleted here. Keys in the system keyring stay there (remove them in each account's page).":
        'Se guarda en este equipo, en la carpeta de datos: cachés, historial de escucha, sesiones guardadas, registros e inicios de sesión. Los ajustes, las teclas, tu biblioteca local y las descargas nunca se borran aquí. Las claves del llavero del sistema se quedan allí (quítalas en la página de cada cuenta).',
    'Sent out only when the feature is on: scrobbles to ListenBrainz / Last.fm (song, artist, album, duration, time), Discord (song, artist, album, cover), lyrics look-ups to LRCLIB / Spicy Lyrics (song, artist, album), the version check to GitHub (nothing about you) and, the first start after an update, the notes of the installed version from GitHub (only the version number).':
        'Solo sale del equipo si la función está activada: scrobbles a ListenBrainz / Last.fm (canción, artista, álbum, duración, hora), Discord (canción, artista, álbum, carátula), búsquedas de letras en LRCLIB / Spicy Lyrics (canción, artista, álbum), la comprobación de versión a GitHub (nada tuyo) y, en el primer arranque tras actualizar, las novedades de la versión instalada desde GitHub (solo el número de versión).',
    'Press Enter twice to delete.':
        'Pulsa Enter dos veces para borrar.',
    'Checking for a new version…':
        'Buscando una versión nueva…',
    '[b]Update check:[/b] on':
        '[b]Comprobar actualizaciones:[/b] activado',
    '[b]Update check:[/b] off':
        '[b]Comprobar actualizaciones:[/b] desactivado',
    '[b]Updates:[/b] stable releases':
        '[b]Actualizaciones:[/b] versiones estables',
    '[b]Updates:[/b] pre-releases too':
        '[b]Actualizaciones:[/b] también versiones previas',
    'You have the newest version ({}).':
        'Tienes la última versión ({}).',
    'Could not reach GitHub to check for a new version.':
        'No se pudo contactar con GitHub para buscar una versión nueva.',
    'Press Enter again to delete. Anything else cancels.':
        'Pulsa Enter otra vez para borrar. Cualquier otra cosa cancela.',
    'Deleted {} items.':
        'Borrados {} elementos.',
    'Not deleted: {}':
        'No se borró: {}',
    'Sign in again on the next start.':
        'Vuelve a iniciar sesión en el próximo arranque.',
    'Open the release page':
        'Abrir la página de la versión',
    # --- Opus D (2026-11-25): Multi-Add durante la carga ---
    '  [dim](refreshing…)[/dim]':
        '  [dim](actualizando…)[/dim]',
    '  [dim]· the list is still loading: the rest of the songs appear here as they arrive[/dim]':
        '  [dim]· la lista aún se está cargando: el resto de canciones aparecerá aquí al llegar[/dim]',
    # --- Opus D: abrir enlaces y llavero con un entorno mínimo ---
    "Could not open the browser: this session has no graphical display (DISPLAY / WAYLAND_DISPLAY are not set, e.g. over SSH). Open the link by hand on a computer with a browser.":
        "No se pudo abrir el navegador: esta sesión no tiene pantalla gráfica (DISPLAY / WAYLAND_DISPLAY no están definidas, p. ej. por SSH). Abre el enlace a mano en un equipo con navegador.",
    "no program to open links is set and none was found (abrir, xdg-open, gio, your default browser's .desktop file); install xdg-utils or set open_command / SPT_OPEN_COMMAND, e.g. zen-browser":
        "no hay ningún programa para abrir enlaces configurado ni se encontró ninguno (abrir, xdg-open, gio, el .desktop de tu navegador predeterminado); instala xdg-utils o pon open_command / SPT_OPEN_COMMAND, p. ej. zen-browser",
    "[b]Spotify client secret moved to the system keyring[/b] ({}); spt_config.json no longer has it.":
        "[b]Client secret de Spotify movido al llavero del sistema[/b] ({}); spt_config.json ya no lo tiene.",
    # --- Opus D: tarjetas de crear / renombrar / eliminar playlist ---
    'This removes «{}» from your library {}.':
        'Esto quita «{}» de tu biblioteca {}.',
    'This removes «{}» from your library.':
        'Esto quita «{}» de tu biblioteca.',
    'New playlist {}':
        'Nueva playlist {}',
    '[b]Import from Spotify[/b]\n\nChoose what to import in the window (Esc cancels).':
        '[b]Importar desde Spotify[/b]\n\nElige qué importar en la ventana (Esc cancela).',
    '⇪ Import from Spotify':
        '⇪ Importar desde Spotify',
    "Into {}'s local library":
        'En la biblioteca local de {}',
    "Spotify is only read, never changed. Each song is matched by search; doubtful matches are imported marked '(? check match)'.":
        "Spotify solo se lee, nunca se cambia. Cada canción se busca; las dudosas se importan marcadas '(? check match)'.",
    'Space marks · ↑↓ move · Tab to the buttons · Enter on «Import selected» starts · Esc cancel':
        'Espacio marca · ↑↓ mover · Tab a los botones · Enter en «Importar selección» empieza · Esc cancela',
    '[b]Your Spotify library is read.[/b] Open Import from Spotify again to choose.':
        '[b]Tu biblioteca de Spotify está leída.[/b] Abre Importar desde Spotify otra vez para elegir.',
    'Mark at least one item (Space) to import.':
        'Marca al menos un elemento (Espacio) para importar.',
    '♫ Import playlists':
        '♫ Importar playlists',
    'Link or file':
        'Enlace o archivo',
    'Import':
        'Importar',
    'Type or paste a playlist link or a file path.':
        'Escribe o pega el enlace de una playlist o la ruta de un archivo.',
    'Enter import · ↑↓ Tab move · ←→ buttons · Esc cancel':
        'Enter importa · ↑↓ Tab mover · ←→ botones · Esc cancela',
    '[b]Import playlists[/b]\n[dim]Fill it in in the window (Esc cancels).[/dim]':
        '[b]Importar playlists[/b]\n[dim]Rellénalo en la ventana (Esc cancela).[/dim]',
    "[b]Import cancelled.[/b]":
        "[b]Importación cancelada.[/b]",
    '[b]Import cancelled.[/b]  [dim](Esc: menu)[/dim]':
        '[b]Importación cancelada.[/b]  [dim](Esc: menú)[/dim]',
    '♫ Create playlist':
        '♫ Crear playlist',
    'Private':
        'Privada',
    'Public':
        'Pública',
    'No':
        'No',
    'Yes':
        'Sí',
    'The playlist needs a name.':
        'La playlist necesita un nombre.',
    'Step 1 of 2 · Type its name':
        'Paso 1 de 2 · Escribe su nombre',
    "Type the playlist's name exactly to go on:":
        'Escribe el nombre exacto de la playlist para seguir:',
    'Step 2 of 2 · Are you sure?':
        'Paso 2 de 2 · ¿Seguro?',
    '✖ Delete playlist':
        '✖ Eliminar playlist',
    'The name does not match: type «{}» exactly.':
        'El nombre no coincide: escribe «{}» tal cual.',
    'Optional':
        'Opcional',
    'Description':
        'Descripción',
    'Visibility':
        'Visibilidad',
    'Collaborative':
        'Colaborativa',
    "Collaborative playlists are always private (Spotify's rule).":
        'Las playlists colaborativas siempre son privadas (norma de Spotify).',
    'No, keep it':
        'No, conservarla',
    'Yes, delete it':
        'Sí, eliminarla',
    '[b]Create new playlist[/b] ({})\n[dim]Fill it in in the window (Esc cancels).[/dim]':
        '[b]Crear playlist nueva[/b] ({})\n[dim]Rellénala en la ventana (Esc cancela).[/dim]',
    '[b]Delete playlist:[/b] {}\n[dim]Confirm in the window (Esc cancels).[/dim]':
        '[b]Eliminar playlist:[/b] {}\n[dim]Confírmalo en la ventana (Esc cancela).[/dim]',
    '[b]Deleting playlist:[/b] {} …':
        '[b]Eliminando playlist:[/b] {} …',
    '[b]Playlist creation cancelled.[/b]':
        '[b]Creación de playlist cancelada.[/b]',
    '[b]Playlist creation cancelled.[/b]  [dim](Esc: menu)[/dim]':
        '[b]Creación de playlist cancelada.[/b]  [dim](Esc: menú)[/dim]',
    '(Esc: menu)':
        '(Esc: menú)',
    'The browser did not open:':
        'El navegador no se abrió:',
    # --- Opus E (2026-11-25): navegación y contexto de las tarjetas ---
    "Enter in a text field: next / create · Enter or Space on an option: choose · ↑↓ rows · ←→ options · Tab move · Esc cancel":
        "Enter en un campo de texto: siguiente / crear · Enter o Espacio en una opción: elegir · ↑↓ filas · ←→ opciones · Tab mover · Esc cancelar",
    "Enter next field / create · ↑↓ Tab move · ←→ buttons · Esc cancel":
        "Enter campo siguiente / crear · ↑↓ Tab mover · ←→ botones · Esc cancelar",
    "↑↓ choose · Enter apply · Esc cancel":
        "↑↓ elegir · Enter aplicar · Esc cancelar",
    "Enter create · ↑↓ Tab move · ←→ buttons · Esc cancel":
        "Enter crear · ↑↓ Tab mover · ←→ botones · Esc cancelar",
    "Enter continue · ↑↓ Tab move · ←→ buttons · Esc cancel":
        "Enter continuar · ↑↓ Tab mover · ←→ botones · Esc cancelar",
    "Enter or Space press · ←→ move · y yes · n / Esc no":
        "Enter o Espacio pulsar · ←→ mover · s / y sí · n / Esc no",
    "Enter or Space press · ←→ move · y or {} yes · n / Esc no":
        "Enter o Espacio pulsar · ←→ mover · s / y o {} sí · n / Esc no",
    "«{}» · 1 track":
        "«{}» · 1 canción",
    "«{}» · {} tracks":
        "«{}» · {} canciones",
    "Do you really want to delete «{}»?":
        "¿Seguro que quieres eliminar «{}»?",
    "It is deleted from the local library. This cannot be undone.":
        "Se borra de la biblioteca local. No se puede deshacer.",
    "On Spotify, deleting a playlist unfollows it: it leaves your library. You can follow it again, and one of your own can be restored for a while from your account on the Spotify website.":
        "En Spotify, eliminar una playlist es dejar de seguirla: sale de tu biblioteca. Puedes volver a seguirla, y una tuya se puede recuperar durante un tiempo desde tu cuenta en la web de Spotify.",
    "Only this app forgets it: the playlist stays on YouTube Music and you can import it again.":
        "Solo la olvida esta app: la playlist sigue en YouTube Music y puedes volver a importarla.",
    "It is deleted on the server ({}). This cannot be undone from here.":
        "Se borra en el servidor ({}). No se puede deshacer desde aquí.",
    "Check with your music service whether it can be recovered.":
        "Consulta en tu servicio de música si se puede recuperar.",
    "Discard?":
        "¿Descartar?",
    "Are you sure you want to leave? Your changes will not be saved.":
        "¿Seguro que quieres salir? No se guardarán los cambios.",
    "Keep editing":
        "Seguir editando",
    "Discard":
        "Descartar",
    "Enter or Space press · ←→ move · Esc keep editing":
        "Enter o Espacio pulsar · ←→ mover · Esc seguir editando",
    # Terminal images (terminal_caps, 2026-11-25)
    "[b]This terminal cannot show images[/b] ({}), so the cover is off. "
    "Use kitty, ghostty, WezTerm, Konsole, foot or iTerm2, or turn it on anyway in "
    "Settings > Appearance > Images (blocky covers).":
        "[b]Esta terminal no puede mostrar imágenes[/b] ({}): la carátula está desactivada. "
        "Usa kitty, ghostty, WezTerm, Konsole, foot o iTerm2, o actívala igualmente en "
        "Ajustes > Apariencia > Imágenes (carátulas pixeladas).",
    "The cover key is hidden: this terminal cannot show images "
    "(Settings > Appearance > Images).":
        "La tecla de la carátula está oculta: esta terminal no puede mostrar imágenes "
        "(Ajustes > Apariencia > Imágenes).",
    "Auto · detect it (kitty graphics, Sixel, iTerm2)": "Auto · detectarlo (gráficos kitty, Sixel, iTerm2)",
    "Always · also blocky covers where the terminal has no images":
        "Siempre · también carátulas pixeladas si la terminal no tiene imágenes",
    "Never · no cover (the visualizer always works)": "Nunca · sin carátula (el visualizador funciona siempre)",
    "Images here: {} ({}).": "Imágenes aquí: {} ({}).",
    "SPT_IMAGES is set and wins over this choice.": "SPT_IMAGES está definida y manda sobre esta opción.",
    "Images: the cover (i) and the small cover need a terminal "
    "that draws images. Auto asks the terminal; Always forces them on; Never hides them.":
        "Imágenes: la carátula (i) y la carátula pequeña necesitan una terminal "
        "que dibuje imágenes. Auto se lo pregunta a la terminal; Siempre los fuerza; Nunca los oculta.",
    "[b]Images:[/b] {} · {}": "[b]Imágenes:[/b] {} · {}",
    "[b]Small cover:[/b] saved, but it stays hidden here.":
        "[b]Carátula pequeña:[/b] guardado, pero aquí sigue oculta.",
    "auto": "auto", "always": "siempre", "never": "nunca", "yes": "sí", "no": "no",
    "Images": "Imágenes",
    "Settings: always": "Ajustes: siempre", "Settings: never": "Ajustes: nunca",
    "TERM is not set": "TERM no está definida",
    "text-only terminal (TERM={})": "terminal solo de texto (TERM={})",
    "the terminal answered: kitty graphics": "la terminal respondió: gráficos kitty",
    "the terminal answered: Sixel": "la terminal respondió: Sixel",
    "known terminal: {}": "terminal conocida: {}",
    "known terminal (no answer to the query): {}": "terminal conocida (sin respuesta a la consulta): {}",
    "could not ask the terminal": "no se pudo preguntar a la terminal",
    "the terminal has no kitty graphics, Sixel or iTerm2 images":
        "la terminal no tiene gráficos kitty, Sixel ni imágenes de iTerm2",
    "detection failed": "la detección falló",
    # 2026-11-25: cards and Updates & privacy page redesign.
    "Update now": "Actualizar ahora",
    "Release page": "Página de la versión",
    "Not now": "Ahora no",
    "Skip this version": "Omitir esta versión",
    "Enter or Space choose · ←→ Tab move · Esc not now · Settings > Updates turns the check off":
        "Enter o Espacio elegir · ←→ Tab moverse · Esc ahora no · Ajustes > Actualizaciones la desactiva",
    "[b]1.[/b] Open [$accent]{}[/]  [dim](Ctrl+O)[/dim]\n"
    "[b]2.[/b] Create app (any name without «Spotify», e.g. spt-tui), Redirect URI [$accent]{}[/]\n"
    "[b]3.[/b] Tick [b]Web API[/b] and save\n"
    "[b]4.[/b] In the app's Settings, copy the Client ID and the Client secret":
        "[b]1.[/b] Abre [$accent]{}[/]  [dim](Ctrl+O)[/dim]\n"
        "[b]2.[/b] Crea la app (con cualquier nombre sin «Spotify», p. ej. spt-tui), Redirect URI [$accent]{}[/]\n"
        "[b]3.[/b] Marca [b]Web API[/b] y guarda\n"
        "[b]4.[/b] En Settings de la app, copia el Client ID y el Client secret",
    "Address": "Dirección",
    "Open the page again": "Abrir la página otra vez",
    "This version": "Esta versión",
    "Installed with": "Instalada con",
    "Update command": "Comando para actualizar",
    "Skipped": "Omitida",
    "Check for new versions": "Buscar versiones nuevas",
    "Release channel": "Canal de versiones",
    "Delete local data": "Borrar datos locales",
    "(Enter twice)": "(Enter dos veces)",
    "What stays on this computer": "Qué se queda en este equipo",
    "What leaves it": "Qué sale del equipo",
    # Terminal too small (too_small.py, 2026-11-25)
    "Terminal too small": "Terminal demasiado pequeña",
    "Now: {cols} x {rows}": "Ahora: {cols} x {rows}",
    "Needed: at least {cols} x {rows}": "Hace falta: al menos {cols} x {rows}",
    "Make the window bigger or the font smaller.": "Agranda la ventana o reduce la letra.",
    "Ctrl+Q quits.": "Ctrl+Q sale.",
    # --- Enviar a Navidrome (subir e importar, 2026-11-25) ---
    "Send to Navidrome": "Enviar a Navidrome",
    "Send songs and playlists to your Navidrome": "Envía canciones y playlists a tu Navidrome",
    "☁ Navidrome": "☁ Navidrome",
    "Paste a YouTube Music or Spotify playlist link in the Link field first.":
        "Pega antes un enlace de playlist de YouTube Music o de Spotify en el campo Enlace.",
    "YouTube Music or Spotify playlist link…": "Enlace de playlist de YouTube Music o de Spotify…",
    "Link": "Enlace",
    "Delete temporary": "Borrar temporales",
    "YouTube Music has {} downloaded song(s) (some may come from Send to Navidrome): press [b]P[/b] and choose "
    "YouTube Music to see them in its Downloaded.":
        "YouTube Music tiene {} canción(es) descargada(s) (algunas pueden venir de Enviar a Navidrome): pulsa "
        "[b]P[/b] y elige YouTube Music para verlas en su Descargado.",
    "Nothing starred on your Navidrome yet. To bring your Liked Songs from Spotify or YouTube Music: Library > Send "
    "to Navidrome (or [b]u[/b]) > Import from my Spotify account / my YouTube Music library > Liked Songs.":
        "Aún no hay nada con estrella en tu Navidrome. Para traer tus Me gusta de Spotify o de YouTube Music: "
        "Biblioteca > Enviar a Navidrome (o [b]u[/b]) > Importar desde mi cuenta de Spotify / mi biblioteca de "
        "YouTube Music > Canciones que te gustan.",
    "No artist starred on your Navidrome yet. To bring the artists you follow: Library > Send to Navidrome (or "
    "[b]u[/b]) > Import… > Followed Artists. An artist is starred only once some of their songs are on the server, "
    "so import songs or albums first (or in the same go).":
        "Aún no hay artistas con estrella en tu Navidrome. Para traer los artistas que sigues: Biblioteca > Enviar a "
        "Navidrome (o [b]u[/b]) > Importar… > Artistas seguidos. Un artista solo recibe estrella cuando alguna de sus "
        "canciones está ya en el servidor: importa antes canciones o álbumes (o en la misma tanda).",
    "Songs downloaded for the import stay in YouTube Music's Library > Downloaded (P → YouTube Music to see them), "
    "as long as they fit under the offline limit; your own downloads are never pushed out for them.":
        "Las canciones descargadas para importar se quedan en Biblioteca > Descargado de YouTube Music (P → YouTube "
        "Music para verlas), mientras quepan en el límite sin conexión; tus descargas nunca se borran para hacerles sitio.",
    ", {} kept in YouTube Music's Downloaded": ", {} guardadas en Descargado de YouTube Music",
    ", {} also in Navidrome's Downloaded (Subsonic, offline)": ", {} también en Descargado de Navidrome (Subsonic, sin red)",
    ", {} kept in the temporary folder (Downloaded is full: raise the limit in Settings)":
        ", {} guardadas en la carpeta temporal (Descargado está lleno: sube el límite en Ajustes)",
    "Songs downloaded only for the import are deleted from this computer once the server has them whole. "
    "Your own downloads and music files are never deleted.":
        "Las canciones descargadas solo para importar se borran de este equipo cuando el servidor las tiene "
        "enteras. Tus descargas y tus archivos de música nunca se borran.",
    "{} uploaded ({} from your downloads), {} already there, {} not matched, {} failed":
        "{} subidas ({} de tus descargas), {} ya estaban, {} sin emparejar, {} fallidas",
    "WebDAV: {} · rescan and playlists: {}": "WebDAV: {} · reescaneo y playlists: {}",
    "[b]Upload cancelled:[/b] {} sent": "[b]Subida cancelada:[/b] {} enviadas",
    "From YouTube Music": "Desde YouTube Music",
    "[b]Reading your Spotify library[/b] (read-only)…": "[b]Leyendo tu biblioteca de Spotify[/b] (solo lectura)…",
    "Navidrome import stopped: {}": "Importación a Navidrome detenida: {}",
    ", {} temporary copies deleted": ", {} copias temporales borradas",
    ", {} not found on the server yet (run it again after the scan)":
        ", {} aún no están en el servidor (repítelo tras el escaneo)",
    "Importing from a Spotify account needs Spotify credentials (switch to spotify with P once); public Spotify "
    "playlists work by link.":
        "Importar desde una cuenta de Spotify necesita credenciales de Spotify (cambia a spotify con P una vez); las "
        "playlists públicas de Spotify funcionan por enlace.",
    "[b]Upload cancelled.[/b]": "[b]Subida cancelada.[/b]",
    "[b]Nothing to upload:[/b] every file of your music folder is already on Navidrome.":
        "[b]Nada que subir:[/b] todos los archivos de tu carpeta de música están ya en Navidrome.",
    "Saved Artists ({}): starred if already on the server":
        "Artistas guardados ({}): con estrella si ya están en el servidor",
    "Followed Artists ({}): starred if already on the server":
        "Artistas seguidos ({}): con estrella si ya están en el servidor",
    "☁ Import into Navidrome": "☁ Importar a Navidrome",
    "Each song is downloaded from YouTube Music (unless you already downloaded it or the server has it), uploaded, "
    "and the playlist is created on Navidrome. Long imports can be stopped with Ctrl+X and resumed later.":
        "Cada canción se descarga de YouTube Music (salvo que ya la tengas descargada o la tenga el servidor), se "
        "sube y la playlist se crea en Navidrome. Una importación larga se puede parar con Ctrl+X y seguir después.",
    "Navidrome import cancelled (what is on the server stays; run it again to resume)":
        "Importación a Navidrome cancelada (lo que ya está en el servidor se queda; repítela para seguir)",
    "Navidrome import finished": "Importación a Navidrome terminada",
    "Upload my YouTube Music downloads ({} not sent yet)": "Subir mis descargas de YouTube Music ({} sin enviar)",
    "Upload my local music folder": "Subir mi carpeta de música local",
    "Import a playlist by link (YouTube Music or Spotify)": "Importar una playlist por enlace (YouTube Music o Spotify)",
    "Import from my YouTube Music library (playlists, likes, albums, artists)":
        "Importar desde mi biblioteca de YouTube Music (playlists, me gusta, álbumes, artistas)",
    "Import from my Spotify account (playlists, Liked, albums, artists)":
        "Importar desde mi cuenta de Spotify (playlists, Me gusta, álbumes, artistas)",
    "no (set the Subsonic server in Settings)": "no (configura el servidor Subsonic en Ajustes)",
    "[b]That YouTube link is not a playlist.[/b]": "[b]Ese enlace de YouTube no es una playlist.[/b]",
    "[b]Could not read the YouTube Music library:[/b] {}": "[b]No se pudo leer la biblioteca de YouTube Music:[/b] {}",
    "[b]Choose what to send[/b] in the window.": "[b]Elige qué enviar[/b] en la ventana.",
    "From Spotify (matched on YouTube Music)": "Desde Spotify (emparejado en YouTube Music)",
    "[b]That is a Spotify {} link.[/b] Only playlist links can be imported; for albums or artists use «Import from "
    "my Spotify account».":
        "[b]Es un enlace de Spotify de tipo {}.[/b] Solo se importan enlaces de playlist; para álbumes o artistas usa "
        "«Importar desde mi cuenta de Spotify».",
    "[b]That is not a YouTube Music or Spotify playlist link.[/b]":
        "[b]Eso no es un enlace de playlist de YouTube Music ni de Spotify.[/b]",
    "Playlist: {}": "Playlist: {}",
    "[b]Could not read your Spotify library:[/b] {}": "[b]No se pudo leer tu biblioteca de Spotify:[/b] {}",
    "[b]Your Spotify library is read.[/b] Open Send to Navidrome again to choose.":
        "[b]Tu biblioteca de Spotify está leída.[/b] Abre otra vez Enviar a Navidrome para elegir.",
    "Navidrome request '{}' failed: {}": "Falló la petición '{}' a Navidrome: {}",
    "Navidrome error {}: {}": "Error de Navidrome {}: {}",
    "Download failed ({}): {}": "Descarga fallida ({}): {}",
    "unavailable (removed or deleted)": "no disponible (retirado o borrado)",
    "private": "privado",
    "age-restricted": "restringido por edad",
    "blocked in your region": "bloqueado en tu región",
    "members-only or paid": "solo para miembros o de pago",
    "rate limited by YouTube": "límite de peticiones de YouTube",
    "YouTube asked to prove you are not a bot": "YouTube pide demostrar que no eres un robot",
    "no usable format (yt-dlp may be outdated)": "sin formato utilizable (yt-dlp puede estar desactualizado)",
    "network error": "error de red",
    "other error": "otro error",
    "upload failed": "fallo al subir",
    "tags could not be written": "no se pudieron escribir las etiquetas",
    "{} other reasons": "{} por otros motivos",
    "Retry only the {} songs that failed in the last import": "Reintentar solo las {} canciones que fallaron en la última importación",
    "[b]Nothing to retry:[/b] the last import has no failed songs.": "[b]Nada que reintentar:[/b] la última importación no tiene canciones fallidas.",
    "Retrying the failed songs… (Ctrl+X stops it)": "Reintentando las canciones fallidas… (Ctrl+X lo detiene)",
    " · {} songs can be retried: open Send to Navidrome (u) and choose Retry": " · se pueden reintentar {} canciones: abre Enviar a Navidrome (u) y elige Reintentar",
    "playlist updated: {} songs added": "playlist actualizada: {} canciones añadidas",
    "playlist already on the server, reused: {} songs added": "la playlist ya estaba en el servidor, reutilizada: {} canciones añadidas",
    "Nothing to import for '{}'.": "Nada que importar para '{}'.",
    "Matching '{}' on YouTube Music {}/{}…": "Emparejando '{}' en YouTube Music {}/{}…",
    "Reading album {}/{}…": "Leyendo álbum {}/{}…",
    "Reading '{}'…": "Leyendo '{}'…",
    "Spotify is not readable right now.": "Ahora mismo no se puede leer Spotify.",
    "{} {}/{}: {}": "{} {}/{}: {}",
    "uploaded; set the Subsonic server in Settings to create playlists and stars":
        "subido; configura el servidor Subsonic en Ajustes para crear playlists y estrellas",
    "Navidrome is scanning the new songs…": "Navidrome está escaneando las canciones nuevas…",
    "Navidrome: {}…": "Navidrome: {}…",
    "no song found on the server yet; run the import again after the scan":
        "aún no hay canciones en el servidor; repite la importación tras el escaneo",
    "playlist created with {} songs": "playlist creada con {} canciones",
    "playlist created as «{}» with {} songs": "playlist creada como «{}» con {} canciones",
    "Same name, like the source (default)": "Mismo nombre, como en el origen (por defecto)",
    "Add « (2)», « (3)»… to the second one": "Añadir « (2)», « (3)»… a la segunda",
    "When two playlists from different sources share a name, the import keeps them apart. "
    "By default both are called the same on the server; pick the second option to number the later ones.":
        "Cuando dos playlists de orígenes distintos se llaman igual, la importación las mantiene separadas. "
        "Por defecto las dos se llaman igual en el servidor; elige la segunda opción para numerar las siguientes.",
    "[b]Same-name playlists:[/b] {}": "[b]Playlists con el mismo nombre:[/b] {}",
    "numbered « (2)», « (3)»…": "numeradas « (2)», « (3)»…",
    "same name": "mismo nombre",
    "Manual · the accent and the roles below (default)": "Manual · el acento y los roles de abajo (por defecto)",
    "Matugen · follow the wallpaper (roles left on auto)": "Matugen · seguir al fondo de pantalla (roles en auto)",
    "auto (usual places)": "auto (sitios habituales)",
    "Colour source. Matugen: the roles left on \"auto\" take the colours Matugen made from "
    "the wallpaper, and change when it does.":
        "Origen de los colores. Matugen: los roles en \"auto\" toman los colores que Matugen sacó del "
        "fondo de pantalla, y cambian cuando cambia.",
    "Matugen file": "Fichero de Matugen",
    "Its JSON output (or pywal colors.json). Empty = look in the usual places.":
        "Su salida JSON (o el colors.json de pywal). Vacío = buscar en los sitios habituales.",
    "Found: {}": "Encontrado: {}",
    "None found yet.": "Aún no se encontró ninguno.",
    "Colour roles: a name from the list above, a hex, or \"auto\" (from the accent, or "
    "Matugen). Any colour is lightened if it would not read on the dark background.":
        "Roles de color: un nombre de la lista de arriba, un hex o \"auto\" (del acento, o de "
        "Matugen). Un color que no se leería sobre el fondo oscuro se aclara.",
    "Current: {}. Enter applies it.": "Actual: {}. Enter lo aplica.",
    "Primary (frames, titles, keys)": "Primario (marcos, títulos, teclas)",
    "Secondary (focused fields, second titles)": "Secundario (campos con foco, títulos secundarios)",
    "Highlight (search frame, status line, codes)": "Resaltado (marco de búsqueda, línea de estado, códigos)",
    "Lyrics current line and Now Playing big title": "Línea actual de las letras y título grande de Now Playing",
    "Song playing (its row in the lists)": "Canción que suena (su fila en las listas)",
    "Heart of liked songs": "Corazón de las canciones que te gustan",
    "[b]Not a colour.[/b] Use a hex like #ff7eb6, a name from the list, or auto.":
        "[b]No es un color.[/b] Usa un hex como #ff7eb6, un nombre de la lista o auto.",
    " (lightened to {} to stay readable)": " (aclarado a {} para que se lea)",
    "[b]Colours from Matugen:[/b] {}": "[b]Colores de Matugen:[/b] {}",
    "[b]Matugen:[/b] no colour file found; set its path below (the colours stay as they were).":
        "[b]Matugen:[/b] no se encontró ningún fichero de colores; pon su ruta abajo (los colores siguen igual).",
    "[b]Colours:[/b] manual": "[b]Colores:[/b] manuales",
    "[b]Matugen file:[/b] {}": "[b]Fichero de Matugen:[/b] {}",
    "[b]Matugen:[/b] no readable colour file there.": "[b]Matugen:[/b] ahí no hay un fichero de colores legible.",
    "Only at the end": "Solo al final",
    "Every 25 songs": "Cada 25 canciones",
    "Every 50 songs (default)": "Cada 50 canciones (por defecto)",
    "Every 100 songs": "Cada 100 canciones",
    "Every 30 s": "Cada 30 s",
    "Every 60 s (default)": "Cada 60 s (por defecto)",
    "Every 2 min": "Cada 2 min",
    "While importing, Navidrome rescans every N uploaded songs and those songs go into their "
    "playlist (and get their star) at once, instead of all at the end. Fewer scans are "
    "lighter for a small server; never two less than 3 minutes apart.":
        "Al importar, Navidrome reescanea cada N canciones subidas y esas canciones entran ya en su "
        "playlist (y reciben su estrella), en vez de todo al final. Menos escaneos cargan menos un "
        "servidor pequeño; nunca dos con menos de 3 minutos entre ellos.",
    "While an import or upload runs, with Navidrome active: the sidebar playlists and the open "
    "playlist / Liked Songs refresh on their own (the cursor stays where it is).":
        "Mientras corre una importación o subida, con Navidrome activo: las playlists de la barra y la "
        "playlist / Me gusta abiertas se refrescan solas (el cursor no se mueve).",
    "[b]Playlists while importing:[/b] {}": "[b]Playlists al importar:[/b] {}",
    "only at the end": "solo al final",
    "every {} songs": "cada {} canciones",
    "[b]Refresh during jobs:[/b] {}": "[b]Refresco durante trabajos:[/b] {}",
    "every {} s": "cada {} s",
    "Navidrome: adding the songs that arrived to «{}»…": "Navidrome: añadiendo a «{}» las canciones que ya llegaron…",
    "One at a time": "Una detrás de otra",
    "2 at once (default)": "2 a la vez (por defecto)",
    "3 at once": "3 a la vez",
    "4 at once": "4 a la vez",
    "Downloads at once while importing (YouTube Music / yt-dlp). More is faster but asks "
    "YouTube more; on a rate limit or a network error the import goes back to one at a time.":
        "Descargas a la vez al importar (YouTube Music / yt-dlp). Más es más rápido pero pide más a "
        "YouTube; ante un límite de peticiones o un fallo de red la importación vuelve a una cada vez.",
    "[b]Downloads at once (import):[/b] {}": "[b]Descargas a la vez (importación):[/b] {}",
    "the server did not create the playlist": "el servidor no creó la playlist",
    "The server does not have the whole file after the upload.":
        "El servidor no tiene el archivo entero después de subirlo.",
    "{} of {} artists starred": "{} de {} artistas con estrella",
    "Preparing your downloads (tags and cover) before uploading…":
        "Preparando tus descargas (etiquetas y carátula) antes de subir…",
    "{} songs starred": "{} canciones con estrella",
    "could not read it: {}": "no se pudo leer: {}",
    "{} albums starred": "{} álbumes con estrella",
    "{} albums starred ({} songs)": "{} álbumes con estrella ({} canciones)",
    "Enter or Space starts the highlighted action · ↑↓ rows · ←→ options · Esc close":
        "Enter o Espacio inicia la acción resaltada · ↑↓ filas · ←→ opciones · Esc cerrar",
    # Send to Navidrome with any active provider (2026-11-25)
    "Local music folder: {}": "Carpeta de música local: {}",
    "YouTube Music downloads and imports: {}": "Descargas e importaciones de YouTube Music: {}",
    "YouTube Music downloads and imports need yt-dlp (pip install \"spt-tui[ytmusic]\").":
        "Las descargas e importaciones de YouTube Music necesitan yt-dlp (pip install \"spt-tui[ytmusic]\").",
    "Nothing can be sent from this computer: see the notes below.":
        "Desde este equipo no se puede enviar nada: mira las notas de abajo.",
    "[b]YouTube Music downloads are not available:[/b] {}": "[b]Las descargas de YouTube Music no están disponibles:[/b] {}",
    "yt-dlp is not installed": "yt-dlp no está instalado",
    "[b]The local music folder is not available:[/b] {}": "[b]La carpeta de música local no está disponible:[/b] {}",
    "[b]Importing needs YouTube Music:[/b] {}": "[b]Importar necesita YouTube Music:[/b] {}",
    # Edit playlist (Shift+D, 2026-11-26)
    "Edit playlist": "Editar playlist",
    "Edit the highlighted sidebar playlist: name, description, public, collaborative (what the service allows)":
        "Editar la playlist resaltada de la barra lateral: nombre, descripción, pública, colaborativa (lo que permita el servicio)",
    "✎ Edit playlist": "✎ Editar playlist",
    "Edit «{}» {}": "Editar «{}» {}",
    "Save": "Guardar",
    "Nothing has changed: edit a field, or Esc to cancel.": "No has cambiado nada: edita un campo, o Esc para cancelar.",
    "Enter in a text field: next / save · Enter or Space on an option: choose · ↑↓ rows · ←→ options · Tab move · Esc cancel":
        "Enter en un campo de texto: siguiente / guardar · Enter o Espacio en una opción: elegir · ↑↓ filas · ←→ opciones · Tab mover · Esc cancelar",
    "Enter next field / save · ↑↓ Tab move · ←→ buttons · Esc cancel":
        "Enter campo siguiente / guardar · ↑↓ Tab mover · ←→ botones · Esc cancelar",
    "[b]Select a playlist in the sidebar to edit it.[/b]": "[b]Selecciona una playlist de la barra lateral para editarla.[/b]",
    "Reading the playlist…": "Leyendo la playlist…",
    "[b]This playlist cannot be edited.[/b] {}": "[b]Esta playlist no se puede editar.[/b] {}",
    "[b]Edit cancelled.[/b]": "[b]Edición cancelada.[/b]",
    "[b]Playlist saved:[/b] {}": "[b]Playlist guardada:[/b] {}",
    "[b]Could not save the playlist.[/b] {}": "[b]No se pudo guardar la playlist.[/b] {}",
    "This playlist cannot be edited here.": "Esta playlist no se puede editar aquí.",
    "Editing this playlist is not available here.": "Editar esta playlist no está disponible aquí.",
    "This playlist is not yours (it is followed from {}): only your local playlists can be edited.":
        "Esta playlist no es tuya (la sigues desde {}): solo se pueden editar tus playlists locales.",
    "Only local playlists can be edited.": "Solo se pueden editar las playlists locales.",
    "The playlist was not found in the local library.": "La playlist no está en la biblioteca local.",
    "The playlist is no longer on the server.": "La playlist ya no está en el servidor.",
    "This playlist is not yours (it belongs to {}): only its owner can edit it.":
        "Esta playlist no es tuya (es de {}): solo su propietario puede editarla.",
    "Could not read the playlist from Spotify ({}).": "No se pudo leer la playlist de Spotify ({}).",
    "sign in again: the app needs permission to change playlists":
        "vuelve a iniciar sesión: la app necesita permiso para cambiar playlists",
    "Spotify refused it: only the owner can edit this playlist":
        "Spotify lo rechazó: solo el propietario puede editar esta playlist",
    "too many requests, try again in a moment": "demasiadas peticiones, prueba dentro de un momento",
    "Spotify refused it ({}).": "Spotify lo rechazó ({}).",
    "✦ What's new in {}": "✦ Novedades de la {}",
    "↑↓ PgUp PgDn scroll · Esc close": "↑↓ RePág AvPág desplazan · Esc cierra",
    "[b]Equalizer:[/b] {}. It applies to YouTube Music, Subsonic, Jellyfin and local files; Spotify plays on its own device.":
        "[b]Ecualizador:[/b] {}. Se aplica en YouTube Music, Subsonic y archivos locales; Spotify suena en su propio dispositivo.",
    "[b]Import from Spotify:[/b] reading your Spotify library (read-only)…":
        "[b]Importar desde Spotify:[/b] leyendo tu biblioteca de Spotify (solo lectura)…",
    "[b]Import from Spotify:[/b] could not read your Spotify library: {}":
        "[b]Importar desde Spotify:[/b] no se pudo leer tu biblioteca de Spotify: {}",
    "[b]Importing from Spotify…[/b] Progress is on the bottom border of the player. Ctrl+X cancels; a later import resumes from where it stopped.":
        "[b]Importando desde Spotify…[/b] El progreso está en el borde inferior del reproductor. Ctrl+X cancela; otra importación sigue desde donde se quedó.",
    "[b]Add cancelled:[/b] nothing was added.": "[b]Añadir cancelado:[/b] no se ha añadido nada.",
    "Add {} tracks from {}?": "¿Añadir {} canciones de {}?",
    "Choose a playlist": "Elegir playlist",
    "Enter or Space press · ←→ move · Esc cancel": "Enter o Espacio pulsan · ←→ mover · Esc cancelar",
    # --- review of doubtful matches (app/match_review.py, 2026-11-26) ---
    "Review doubtful matches": "Revisar emparejados dudosos",
    "? Check doubtful match": "? Revisar emparejado dudoso",
    "Spotify: {}": "Spotify: {}",
    "(unknown Spotify song)": "(canción de Spotify desconocida)",
    "Which one is the same song?": "¿Cuál es la misma canción?",
    "(imported)": "(importada)",
    "no length": "sin duración",
    "same length": "misma duración",
    "{} s": "{} s",
    "official song": "canción oficial",
    "official video": "vídeo oficial",
    "upload": "subida",
    "Use it": "Usar",
    "No match": "Ninguna",
    "Later": "Luego",
    "Enter use the highlighted · n none of these · s skip · r search again · Esc later":
        "Enter usar la marcada · n ninguna · s saltar · r buscar otra vez · Esc luego",
    "Searching again needs YouTube Music.": "Buscar otra vez necesita YouTube Music.",
    "This song was imported by an older version: import it again to search.":
        "Esta canción la importó una versión anterior: impórtala otra vez para poder buscar.",
    "Searching again…": "Buscando otra vez…",
    "The search failed ({}); try again later.": "La búsqueda ha fallado ({}); prueba más tarde.",
    "[b]Not saved[/b] ({}): try again, or Esc to leave it for later.":
        "[b]No se ha guardado[/b] ({}): prueba otra vez, o Esc para dejarla para luego.",
    "Searched again: {} candidate(s).": "Buscado otra vez: {} candidata(s).",
    "Nothing new found.": "No se ha encontrado nada nuevo.",
    "[b]An import is running.[/b] Review the doubtful matches when it finishes.":
        "[b]Hay una importación en marcha.[/b] Revisa los emparejados dudosos cuando termine.",
    "[b]No doubtful matches to review.[/b]": "[b]No hay emparejados dudosos que revisar.[/b]",
    "{} doubtful match(es) cannot be reviewed (the Spotify song's data is missing): sign in to Spotify and open this again, or import again the list they are in.":
        "{} duda(s) no se pueden revisar (faltan los datos de la canción de Spotify): inicia sesión en Spotify y vuelve a abrir esto, o reimporta la lista en la que están.",
    "{} without data: import again": "{} sin datos: reimporta",
    "[b]Doubtful matches:[/b] {} chosen, {} none, {} skipped, {} left for later.":
        "[b]Emparejados dudosos:[/b] {} elegidos, {} sin ninguna, {} saltados, {} para luego.",
    "[b]{} doubtful match(es)[/b] to check: Library › Review doubtful matches.":
        "[b]{} emparejado(s) dudoso(s)[/b] por revisar: Biblioteca › Revisar emparejados dudosos.",
    "↻ Also re-check songs matched by an older version (slower)":
        "↻ Revisar también lo emparejado por una versión anterior (más lento)",
    "[b]Mark what to re-check too[/b] (Liked Songs, a playlist…): only those songs are searched again.":
        "[b]Marca también qué revisar[/b] (Canciones que te gustan, una playlist…): solo se buscan otra vez esas canciones.",
    # Review card, third round (2026-11-26): discarded offers, why, g, Navidrome.
    "discarded": "descartada",
    "[b]Discarded:[/b] {} from the Spotify song. Press Enter again to use it anyway.":
        "[b]Descartada:[/b] {} respecto a la de Spotify. Pulsa Enter otra vez para usarla igualmente.",
    "Not imported: only found with another length. Use one anyway?":
        "No se importó: solo se encontró con otra duración. ¿Usar alguna igualmente?",
    "Why: {}": "Duda: {}",
    "only found {} s apart": "solo se encontró a {} s",
    "re-checked: nothing better found": "revisada: no hay nada mejor",
    "another version": "otra versión",
    "live version": "versión en directo",
    "remix": "remix",
    "sped up": "acelerada",
    "slowed": "ralentizada",
    "reverb version": "versión con reverb",
    "instrumental": "instrumental",
    "acoustic version": "versión acústica",
    "cover": "versión de otro",
    "8D audio": "audio 8D",
    "demo": "maqueta",
    "video without a length": "vídeo sin duración",
    "{} s difference": "{} s de diferencia",
    "title in another script": "título en otro alfabeto",
    "different title": "título distinto",
    "another artist": "otro artista",
    "user upload": "subida de un usuario",
    "low score": "puntuación baja",
    "Check match": "Revisar emparejado",
    "Check how the highlighted song was matched when imported from Spotify (search again, choose another)":
        "Revisar cómo se emparejó la canción marcada al importarla de Spotify (buscar otra vez, elegir otra)",
    "[b]Check match:[/b] highlight a song of a list first.":
        "[b]Revisar emparejado:[/b] marca antes una canción de una lista.",
    "[b]Check match:[/b] this song was not imported from Spotify.":
        "[b]Revisar emparejado:[/b] esta canción no se importó de Spotify.",
    # T1: delete the replaced copies from Navidrome (2026-11-26).
    "Refused to delete '{}': not a single audio file.": "No se borra «{}»: no es un único fichero de audio.",
    "The server refused to delete it ({}).": "El servidor no ha dejado borrarlo ({}).",
    "{} deleted from the server, {} were already gone, {} failed. Log: {}":
        "{} borradas del servidor, {} ya no estaban, {} fallaron. Registro: {}",
    "… and {} more": "… y {} más",
    "✖ Delete from the Navidrome server": "✖ Borrar del servidor de Navidrome",
    "Deleting {} old copy(ies) from Navidrome…": "Borrando {} copia(s) vieja(s) de Navidrome…",
    "You replaced {} song(s) an import had uploaded. Delete the old copy from the server?":
        "Has cambiado {} canción(es) que un import había subido. ¿Borrar la copia vieja del servidor?",
    "Only these files. Navidrome drops them at its next scan. Logged in navidrome_deleted.json.":
        "Solo estos ficheros. Navidrome los quita en su próximo escaneo. Queda apuntado en navidrome_deleted.json.",
    "No, keep them": "No, déjalas",
    "Yes, delete": "Sí, borrar",
    "Enter press · ←→ move · y yes · n / Esc no": "Enter pulsar · ←→ mover · s sí · n / Esc no",
    "[b]Navidrome:[/b] the old copies stay on the server.": "[b]Navidrome:[/b] las copias viejas se quedan en el servidor.",
    "[b]Navidrome:[/b] a job is running; nothing was deleted.":
        "[b]Navidrome:[/b] hay un trabajo en marcha; no se ha borrado nada.",
    "Deleting failed ({}).": "El borrado ha fallado ({}).",
    # --- herramientas de terceros y aviso de responsabilidad (2026-12-02) ---
    'Turn on YouTube Music?':
        '¿Activar YouTube Music?',
    'YouTube Music (ytmusicapi, yt-dlp)':
        'YouTube Music (ytmusicapi, yt-dlp)',
    "Searching and playing YouTube Music uses two third-party tools that spt-tui does not include: ytmusicapi, an unofficial client of YouTube Music's private API, and yt-dlp, which fetches the audio stream. Neither is made, endorsed or allowed by Google or YouTube.":
        'Buscar y reproducir YouTube Music usa dos herramientas de terceros que spt-tui no incluye: ytmusicapi, un cliente no oficial de la API privada de YouTube Music, y yt-dlp, que obtiene el audio. Ninguna está hecha, respaldada ni permitida por Google o YouTube.',
    "YouTube's Terms of Service may not allow using YouTube this way.":
        'Las Condiciones de servicio de YouTube pueden no permitir usar YouTube de esta forma.',
    'Save audio from YouTube?':
        '¿Guardar audio de YouTube?',
    'Downloads from YouTube (yt-dlp)':
        'Descargas de YouTube (yt-dlp)',
    'Offline copies of YouTube Music songs and «Send to Navidrome» from YouTube save the audio to disk with yt-dlp, a third-party tool that spt-tui does not include.':
        'Las copias sin conexión de canciones de YouTube Music y «Enviar a Navidrome» desde YouTube guardan el audio en el disco con yt-dlp, una herramienta de terceros que spt-tui no incluye.',
    "YouTube's Terms of Service only allow downloading where YouTube offers it, and copyright applies to what you save: keep only what you have the right to keep.":
        'Las Condiciones de servicio de YouTube solo permiten descargar donde YouTube lo ofrece, y lo que guardes está sujeto a derechos de autor: conserva solo lo que tengas derecho a conservar.',
    'Turn on the local Spotify player?':
        '¿Activar el reproductor local de Spotify?',
    'librespot (local Spotify Connect device)':
        'librespot (dispositivo Spotify Connect local)',
    'Playing Spotify inside spt-tui uses librespot, an open-source, unofficial Spotify Connect client that spt-tui does not include. It is not made or endorsed by Spotify and it signs in with its own client, not your developer app.':
        'Reproducir Spotify dentro de spt-tui usa librespot, un cliente de Spotify Connect libre y no oficial que spt-tui no incluye. No está hecho ni respaldado por Spotify e inicia sesión con su propio cliente, no con tu app de desarrollador.',
    "Spotify's terms may not allow third-party players. Without it, spt-tui still controls Spotify's own apps (phone, computer, speakers) through the official Web API.":
        'Las condiciones de Spotify pueden no permitir reproductores de terceros. Sin él, spt-tui sigue controlando las apps oficiales de Spotify (móvil, ordenador, altavoces) con la Web API oficial.',
    "[b]You are responsible[/b] for using it and for following the service's terms and the law where you live. spt-tui's authors do not provide or endorse this tool and accept no responsibility for how it is used.":
        '[b]Tú eres responsable[/b] de usarla y de cumplir las condiciones del servicio y la ley de donde vives. Los autores de spt-tui no proporcionan ni respaldan esta herramienta y no aceptan ninguna responsabilidad por cómo se use.',
    '{} is off: turn it on and accept its notice first.':
        '{} está desactivado: actívalo y acepta antes su aviso.',
    'Turn on a third-party tool?':
        '¿Activar una herramienta de terceros?',
    'Third-party tool · {}':
        'Herramienta de terceros · {}',
    'spt-tui keeps working without it. You can turn it off again in Settings › Third-party tools.':
        'spt-tui sigue funcionando sin ella. Puedes volver a desactivarla en Ajustes › Herramientas de terceros.',
    'I accept and take responsibility':
        'Acepto y me hago responsable',
    'notice v{}':
        'aviso v{}',
    '[b]Could not save the acceptance[/b] (spt_config.json); it will be asked again.':
        '[b]No se pudo guardar la aceptación[/b] (spt_config.json); se volverá a preguntar.',
    '[b]Not turned on:[/b] {}':
        '[b]No se ha activado:[/b] {}',
    'Third-party tools':
        'Herramientas de terceros',
    'YouTube Music, librespot':
        'YouTube Music, librespot',
    'Enter turns it off':
        'Enter lo desactiva',
    'Enter turns it on (shows its notice first)':
        'Enter lo activa (antes muestra su aviso)',
    "spt-tui does not include these tools and uses them only after you turn them on and accept their notice; you are responsible for following each service's terms. Without them spt-tui still works: Spotify through its official Web API, Subsonic / Navidrome and your own files.":
        'spt-tui no incluye estas herramientas y solo las usa después de que las actives y aceptes su aviso; tú eres responsable de cumplir las condiciones de cada servicio. Sin ellas spt-tui sigue funcionando: Spotify con su Web API oficial, Subsonic / Navidrome y tus propios archivos.',
    '[b]{}[/b] is turned on by {} in the environment.':
        '[b]{}[/b] está activado por {} en el entorno.',
    '[b]Turned off:[/b] {}. It will not be used until you turn it on again.':
        '[b]Desactivado:[/b] {}. No se usará hasta que lo vuelvas a activar.',
    '[b]Turned on:[/b] {}':
        '[b]Activado:[/b] {}',
    'Spotify has no recommendations for this app. The radio can find songs with YouTube Music instead: turn it on (P › ytmusic) and accept its notice.':
        'Spotify no tiene recomendaciones para esta app. La radio puede buscar canciones con YouTube Music: actívalo (P › ytmusic) y acepta su aviso.',
    'Install or update yt-dlp and ytmusicapi now':
        'Instalar o actualizar yt-dlp y ytmusicapi ahora',
    'ytmusicapi is not installed: Settings › Downloads & files › yt-dlp › «Install or update yt-dlp and ytmusicapi now».':
        'ytmusicapi no está instalado: Ajustes › Descargas y archivos › yt-dlp › «Instalar o actualizar yt-dlp y ytmusicapi ahora».',
    'Windows installer (yt-dlp and ytmusicapi are downloaded into the app data folder, from their own sites, when you install them here)':
        'Instalador de Windows (yt-dlp y ytmusicapi se descargan en la carpeta de datos de la app, desde sus propios sitios, cuando los instalas aquí)',
    'No pure-Python wheel of {} {} on PyPI.':
        'No hay un wheel de Python puro de {} {} en PyPI.',
    '{} {} downloaded.':
        '{} {} descargado.',
    'Use Last.fm for the Spotify radio?':
        '¿Usar Last.fm para la radio de Spotify?',
    'Last.fm similar songs for the Spotify radio':
        'Canciones parecidas de Last.fm para la radio de Spotify',
    "When Spotify gives no recommendations, the Spotify radio can ask Last.fm for similar songs (names only, with your own Last.fm API key) and play each one from Spotify. Without it, the radio uses Spotify's own data only (same artists, their albums and genres).":
        'Cuando Spotify no da recomendaciones, la radio de Spotify puede pedir a Last.fm canciones parecidas (solo los nombres, con tu propia clave de la API de Last.fm) y reproducir cada una desde Spotify. Sin esto, la radio usa solo datos de Spotify (los mismos artistas, sus álbumes y géneros).',
    "Spotify's Developer Policy does not allow combining Spotify with content from another service (III.5); using Last.fm's suggestions may count as that. Last.fm's API terms apply too.":
        'La política de desarrolladores de Spotify no permite combinar Spotify con contenido de otro servicio (III.5); usar las sugerencias de Last.fm puede contar como eso. También se aplican las condiciones de la API de Last.fm.',
    'YouTube Music, librespot, Last.fm':
        'YouTube Music, librespot, Last.fm',
    'This song has no artist to build a radio from.':
        'Esta canción no tiene artista con el que hacer una radio.',
    'Spotify returned nothing to build a radio from this seed.':
        'Spotify no ha devuelto nada para hacer una radio con esto.',
    "From Spotify's own data: same artists, albums and genres.":
        'Con datos de Spotify: mismos artistas, álbumes y géneros.',
    'Last.fm: {}':
        'Last.fm: {}',
    'Last.fm has no similar songs for this seed.':
        'Last.fm no tiene canciones parecidas para esto.',
    'Similar songs suggested by Last.fm, played from Spotify':
        'Canciones parecidas sugeridas por Last.fm, reproducidas desde Spotify',
    'Last.fm radio is on but there is no Last.fm API key (Settings › Last.fm).':
        'La radio con Last.fm está activada pero no hay clave de la API de Last.fm (Ajustes › Last.fm).',
    '(Spotify is searched on its own: its terms keep it separate)':
        '(Spotify se busca aparte: sus condiciones lo mantienen separado)',
    '\n• Your [b]Spotify data export[/b] (the ZIP from Spotify › Account › Privacy › Download your data): playlists, Liked Songs, albums and artists, without a Spotify app.':
        '\n• Tu [b]exportación de datos de Spotify[/b] (el ZIP de Spotify › Cuenta › Privacidad › Descargar tus datos): playlists, canciones que te gustan, álbumes y artistas, sin app de Spotify.',
    "No Spotify credentials configured. Switch to 'spotify' with P once and enter your Spotify app's Client ID / Secret / Redirect URI. Spotify only lets Premium accounts create that developer app: with any account, ask Spotify for your data (Account › Privacy › Download your data) and type the path of that ZIP in Library › Import Playlists: playlists, Liked Songs, albums and artists, no app needed.":
        "No hay credenciales de Spotify configuradas. Cambia a 'spotify' con P una vez e introduce el Client ID / Secret / Redirect URI de tu app de Spotify. Spotify solo deja crear esa app de desarrollador a las cuentas Premium: con cualquier cuenta, pide tus datos a Spotify (Cuenta › Privacidad › Descargar tus datos) y escribe la ruta de ese ZIP en Biblioteca › Importar playlists: playlists, canciones que te gustan, álbumes y artistas, sin app.",
    'your own data only':
        'solo tus propios datos',
    '⇪ Import your Spotify data export':
        '⇪ Importar tu exportación de datos de Spotify',
    "A file on this computer: nothing is sent to Spotify. Each song is matched by search; doubtful matches are imported marked '(? check match)'.":
        'Un fichero de este ordenador: no se envía nada a Spotify. Cada canción se busca; las dudosas se importan marcadas «(? revisar)».',
    '[b]Reading your Spotify data export…[/b] (a file on this computer; nothing is sent to Spotify)':
        '[b]Leyendo tu exportación de datos de Spotify…[/b] (un fichero de este ordenador; no se envía nada a Spotify)',
    "{} is too big to be Spotify's export.":
        '{} es demasiado grande para ser la exportación de Spotify.',
    "Not a file of Spotify's data export: {}":
        'No es un fichero de la exportación de datos de Spotify: {}',
    'Not found: {}':
        'No encontrado: {}',
    "Spotify's data export has no songs, albums, artists or playlists here.":
        'La exportación de datos de Spotify no tiene aquí canciones, álbumes, artistas ni playlists.',
    "No {} or Playlist*.json there: is it Spotify's «Download your data» export?":
        'No hay {} ni Playlist*.json: ¿es la exportación «Descargar tus datos» de Spotify?',
    '{} is not readable JSON ({}).':
        '{} no es un JSON legible ({}).',
    '[$warning]⚠ third-party tools: you accept their notice before the first use[/]':
        '[$warning]⚠ herramientas de terceros: aceptas su aviso antes de usarlas la primera vez[/]',
    'librespot found: {}':
        'librespot encontrado: {}',
    'librespot path':
        'Ruta de librespot',
    'The librespot program for the local Spotify player. Enter with the box empty: find it on its own again (PATH, next to spt).':
        'El programa librespot del reproductor local de Spotify. Enter con la casilla vacía: volver a buscarlo solo (PATH, junto a spt).',
    'found on its own (PATH, next to spt)':
        'se busca solo (PATH, junto a spt)',
    '[b]No librespot there:[/b] {}':
        '[b]No hay librespot ahí:[/b] {}',
    '[b]That file cannot be run:[/b] {} (chmod +x)':
        '[b]Ese fichero no se puede ejecutar:[/b] {} (chmod +x)',
    '[b]Saved[/b], but SPT_LIBRESPOT_PATH in the environment still wins.':
        '[b]Guardado[/b], pero SPT_LIBRESPOT_PATH del entorno sigue mandando.',
    '[b]librespot:[/b] {}':
        '[b]librespot:[/b] {}',
    '[b]librespot:[/b] found on its own again.':
        '[b]librespot:[/b] se vuelve a buscar solo.',
    'Copy songs from YouTube to your server?':
        '¿Copiar canciones de YouTube a tu servidor?',
    'Send to Navidrome from YouTube (yt-dlp)':
        'Enviar a Navidrome desde YouTube (yt-dlp)',
    'Importing a playlist, your likes, albums or artists into Navidrome finds each song on YouTube Music, saves its audio with yt-dlp and uploads it to your server: it makes lasting copies of many songs at once. Uploading your own downloads or your own music folder does not need this.':
        'Importar una playlist, tus me gusta, álbumes o artistas a Navidrome busca cada canción en YouTube Music, guarda su audio con yt-dlp y lo sube a tu servidor: hace copias duraderas de muchas canciones a la vez. Subir tus propias descargas o tu propia carpeta de música no necesita esto.',
    "YouTube's Terms of Service do not allow it except where YouTube offers downloads, and copyright applies to every copy: copy only what you have the right to keep, and keep the server private.":
        'Las Condiciones de servicio de YouTube no lo permiten salvo donde YouTube ofrece descargas, y los derechos de autor se aplican a cada copia: copia solo lo que tengas derecho a conservar y mantén el servidor privado.',
    # --- yt-dlp: JavaScript runtime and browser cookies (2026-12-03, ytdlp_opts.py) ---
    'YouTube cookies from':
        'Cookies de YouTube desde',
    'none chosen':
        'ninguno elegido',
    'Browser cookies for YouTube: off.':
        'Cookies del navegador para YouTube: desactivado.',
    'Browser cookies for YouTube: on, but no browser or cookies.txt chosen yet (nothing is used).':
        'Cookies del navegador para YouTube: activado, pero aún no has elegido navegador ni cookies.txt (no se usa nada).',
    'Browser cookies for YouTube: on ({}); only to retry songs that ask to sign in.':
        'Cookies del navegador para YouTube: activado ({}); solo para reintentar canciones que piden iniciar sesión.',
    '[b]Could not save the settings[/b] (spt_config.json).':
        '[b]No se pudieron guardar los ajustes[/b] (spt_config.json).',
    '[b]YouTube cookies from:[/b] {}':
        '[b]Cookies de YouTube desde:[/b] {}',
    "Use your browser's cookies for YouTube?":
        '¿Usar las cookies de tu navegador para YouTube?',
    'Browser cookies for YouTube (yt-dlp)':
        'Cookies del navegador para YouTube (yt-dlp)',
    'When a song asks to sign in (age-restricted or sign-in only), yt-dlp tries once more with your real YouTube / Google session: it reads the cookies of the browser you choose (or of the cookies.txt file you give) at that moment. Cookies are used only on that retry, never on normal plays or downloads.':
        'Cuando una canción pide iniciar sesión (restringida por edad o solo con sesión), yt-dlp lo intenta una vez más con tu sesión real de YouTube / Google: lee en ese momento las cookies del navegador que elijas (o del fichero cookies.txt que indiques). Las cookies solo se usan en ese reintento, nunca en reproducciones ni descargas normales.',
    "Access: to get YouTube's cookies, yt-dlp opens your browser's cookie store, which also holds the sessions of every other site you are signed in to. Only YouTube's and Google's are used.":
        'Acceso: para coger las cookies de YouTube, yt-dlp abre el almacén de cookies de tu navegador, que también guarda las sesiones de todas las demás webs en las que has iniciado sesión. Solo se usan las de YouTube y Google.',
    'Your account: YouTube / Google may limit, ask to verify or block accounts that download with automated tools. Doing it is at your own risk; a secondary account is recommended.':
        'Tu cuenta: YouTube / Google puede limitar, pedir verificación o bloquear cuentas que descargan con herramientas automatizadas. Lo haces bajo tu responsabilidad; se recomienda una cuenta secundaria.',
    "Privacy: cookies give access to your account. spt-tui never saves, copies or logs them and never sends them to any spt-tui service; only the browser and profile you chose (its folder) or the path of your cookies.txt is kept in the settings (yt-dlp may refresh the cookies inside that cookies.txt).":
        'Privacidad: las cookies dan acceso a tu cuenta. spt-tui nunca las guarda, copia ni registra en el log y nunca las envía a ningún servicio de spt-tui; en los ajustes solo se guarda el navegador y el perfil que elegiste (su carpeta) o la ruta de tu cookies.txt (yt-dlp puede renovar las cookies dentro de ese cookies.txt).',
    'Some browsers encrypt their cookies (Chrome, Chromium, Edge, Brave, Opera, Vivaldi…): reading them may ask for your system keyring or password.':
        'Algunos navegadores cifran sus cookies (Chrome, Chromium, Edge, Brave, Opera, Vivaldi…): leerlas puede pedir el llavero del sistema o tu contraseña.',
    'It may stop working at any time, whenever YouTube changes.':
        'Puede dejar de funcionar en cualquier momento, cuando YouTube cambie.',
    'You can turn it off at any time in Settings › Third-party tools.':
        'Puedes desactivarlo cuando quieras en Ajustes › Herramientas de terceros.',
    "YouTube's Terms of Service do not allow downloading with automated tools; using your account for it can get that account limited or closed.":
        'Las Condiciones de servicio de YouTube no permiten descargar con herramientas automatizadas; usar tu cuenta para ello puede hacer que la limiten o la cierren.',
    'I understand the risks: use my cookies':
        'Entiendo los riesgos: usar mis cookies',
    'YouTube asks to sign in (browser cookies may help)':
        'YouTube pide iniciar sesión (las cookies del navegador pueden ayudar)',
    'no JavaScript runtime / yt-dlp-ejs for yt-dlp (install deno or node and yt-dlp-ejs)':
        'yt-dlp sin runtime de JavaScript / yt-dlp-ejs (instala deno o node y yt-dlp-ejs)',
    'refused by YouTube (HTTP 403; update yt-dlp)':
        'rechazado por YouTube (HTTP 403; actualiza yt-dlp)',
    'age-restricted (browser cookies may help)':
        'restringido por edad (las cookies del navegador pueden ayudar)',
    'yt-dlp has no JavaScript runtime and no yt-dlp-ejs: many YouTube songs will fail with «HTTP Error 403». Install deno or Node.js (node) and the yt-dlp-ejs package.':
        'yt-dlp no tiene runtime de JavaScript ni yt-dlp-ejs: muchas canciones de YouTube fallarán con «HTTP Error 403». Instala deno o Node.js (node) y el paquete yt-dlp-ejs.',
    'yt-dlp has no JavaScript runtime (deno, node, bun or qjs on the PATH): many YouTube songs will fail with «HTTP Error 403». Install deno or Node.js.':
        'yt-dlp no tiene runtime de JavaScript (deno, node, bun o qjs en el PATH): muchas canciones de YouTube fallarán con «HTTP Error 403». Instala deno o Node.js.',
    'yt-dlp-ejs is not installed: many YouTube songs will fail with «HTTP Error 403». Install it in Settings (<) › Downloads & files › yt-dlp › «Install or update…», or by hand next to yt-dlp (pip install yt-dlp-ejs).':
        'yt-dlp-ejs no está instalado: muchas canciones de YouTube fallarán con «HTTP Error 403». Instálalo en Ajustes (<) › Descargas y archivos › yt-dlp › «Instalar o actualizar…», o a mano junto a yt-dlp (pip install yt-dlp-ejs).',
    'JavaScript runtime: {} (with yt-dlp-ejs).':
        'Runtime de JavaScript: {} (con yt-dlp-ejs).',
    'pipx inject yt-dlp yt-dlp-ejs failed: {}':
        'falló pipx inject yt-dlp yt-dlp-ejs: {}',
    # --- browser profiles for «YouTube cookies from» (2026-12-03, browser_profiles.py) ---
    'the cookies.txt file «{}»':
        'el fichero cookies.txt «{}»',
    '{} (the profile yt-dlp picks)':
        '{} (el perfil que elija yt-dlp)',
    '{} (profile «{}»)':
        '{} (perfil «{}»)',
    'the cookies.txt file set in Settings no longer exists':
        'el fichero cookies.txt elegido en Ajustes ya no existe',
    'the browser profile {} no longer exists (or has no cookies)':
        'el perfil de navegador {} ya no existe (o no tiene cookies)',
    '[b]Cookies from:[/b] nothing chosen yet. Pick a browser profile in «YouTube cookies from» (nothing is used until then).':
        '[b]Cookies de:[/b] aún no has elegido nada. Elige un perfil de navegador en «Cookies de YouTube desde» (hasta entonces no se usa nada).',
    '[b]Cookies from:[/b] {}':
        '[b]Cookies de:[/b] {}',
    'cookies.txt file':
        'Fichero cookies.txt',
    'The path of a cookies.txt file (Netscape format) exported from your browser. Enter saves it.':
        'La ruta de un fichero cookies.txt (formato Netscape) exportado de tu navegador. Enter lo guarda.',
    'The browser profile whose YouTube session yt-dlp uses, only when «Browser cookies for YouTube» is on and only to retry a song that asks to sign in. The list shows the browsers found on this computer (their cookies are not opened to make it). If that profile is signed in to several Google accounts, YouTube uses the default one (usually the first you signed in with); for another account, use a browser profile with only that account, or a cookies.txt file.':
        'El perfil de navegador cuya sesión de YouTube usa yt-dlp, solo con «Cookies del navegador para YouTube» activado y solo para reintentar una canción que pide iniciar sesión. La lista muestra los navegadores encontrados en este equipo (para hacerla no se abren sus cookies). Si ese perfil tiene varias cuentas de Google, YouTube usa la cuenta por defecto (normalmente la primera con la que iniciaste sesión); para otra cuenta, usa un perfil del navegador solo con esa cuenta o un fichero cookies.txt.',
    '(default)':
        '(por defecto)',
    '(not found any more)':
        '(ya no se encuentra)',
    '(saved earlier)':
        '(guardado antes)',
    'No browser with cookies found on this computer (Firefox, Zen, LibreWolf, Chrome, Brave…).':
        'No se ha encontrado ningún navegador con cookies en este equipo (Firefox, Zen, LibreWolf, Chrome, Brave…).',
    'cookies.txt file…':
        'Fichero cookies.txt…',
    'None':
        'Ninguno',
    '/path/to/cookies.txt':
        '/ruta/a/cookies.txt',
    '[b]Not usable:[/b] {}. No cookies are used until you choose again.':
        '[b]No se puede usar:[/b] {}. No se usan cookies hasta que vuelvas a elegir.',
    'Write the path of the cookies.txt file and press Enter.':
        'Escribe la ruta del fichero cookies.txt y pulsa Enter.',
    '[b]No file there:[/b] write the path of a cookies.txt file.':
        '[b]Ahí no hay ningún fichero:[/b] escribe la ruta de un fichero cookies.txt.',
    '[b]Not changed:[/b] the cookies stay as they were.':
        '[b]Sin cambios:[/b] las cookies siguen como estaban.',
    '[b]Turned on:[/b] {}. Now choose a browser profile in «YouTube cookies from».':
        '[b]Activado:[/b] {}. Ahora elige un perfil de navegador en «Cookies de YouTube desde».',
    '[b]Turned on, but not usable:[/b] {}. Choose again in «YouTube cookies from».':
        '[b]Activado, pero no se puede usar:[/b] {}. Vuelve a elegir en «Cookies de YouTube desde».',

    # --- 1.2 ---
    "[b]Provider: {}[/b] (this session only: the settings file could not be written)":
        "[b]Proveedor: {}[/b] (solo en esta sesión: no se pudo escribir el fichero de ajustes)",
    "The report could not be written (is the disk full?).": "No se pudo escribir el informe (¿disco lleno?).",
    "the playlist has changed in Spotify; open it again": "la playlist ha cambiado en Spotify; vuelve a abrirla",
    "The Spotify sign-in could not be prepared ({}). Check the Client ID and the redirect URI.":
        "No se pudo preparar el inicio de sesión de Spotify ({}). Revisa el Client ID y la URI de redirección.",
    "Spotify does not know this artist.": "Spotify no conoce a este artista.",
    "Spotify did not give the songs of this playlist. Its rules only let you take your own playlists to another "
    "service: add the songs to a playlist of yours in Spotify and import that one, or import your Spotify data "
    "export (Account › Privacy › Download your data).":
        "Spotify no dio las canciones de esta playlist. Sus normas solo dejan llevar a otro servicio tus propias "
        "playlists: añade las canciones a una playlist tuya en Spotify e importa esa, o importa la exportación de tus "
        "datos de Spotify (Cuenta › Privacidad › Descargar tus datos).",
    "Your Spotify app has used up the requests Spotify allows it for now. This is Spotify's limit, not a fault of "
    "spt-tui: try again later.":
        "Tu app de Spotify ha gastado las peticiones que Spotify le permite por ahora. Es un límite de Spotify, no un "
        "fallo de spt-tui: prueba más tarde.",
    "Spotify did not accept the sign-in (it has expired or the Client secret is wrong). Press [b]P[/b] and sign in to "
    "Spotify again.":
        "Spotify no aceptó el inicio de sesión (ha caducado o el Client secret está mal). Pulsa [b]P[/b] y vuelve a "
        "iniciar sesión en Spotify.",
    "[b]No lyrics with Spotify.[/b]\n\nThis is Spotify's doing: its rules for developers forbid apps from "
    "showing\nlyrics next to its music, and it does not offer its own to them.\n\nThey still work with YouTube Music, "
    "Subsonic / Navidrome and your local files (press P to switch).":
        "[b]Con Spotify no hay letras.[/b]\n\nEs cosa de Spotify: sus normas para desarrolladores prohíben a las "
        "apps mostrar\nletras junto a su música, y tampoco les ofrece las suyas.\n\nSiguen funcionando con YouTube "
        "Music, Subsonic / Navidrome y tus archivos locales (pulsa P para cambiar).",
    "«{}» is gone from YouTube: another video of the same song plays next.":
        "«{}» ya no está en YouTube: a continuación suena otro vídeo de la misma canción.",
    "The signature of the yt-dlp download is not valid; nothing was replaced. If it keeps happening, update spt-tui: "
    "yt-dlp may have changed its signing key.":
        "La firma de la descarga de yt-dlp no es válida; no se ha cambiado nada. Si sigue pasando, actualiza spt-tui: "
        "puede que yt-dlp haya cambiado su clave de firma.",
    "[b]Imported Spotify playlists:[/b] refreshed at every start":
        "[b]Playlists importadas de Spotify:[/b] se ponen al día en cada arranque",
    "[b]Imported Spotify playlists:[/b] not refreshed":
        "[b]Playlists importadas de Spotify:[/b] no se ponen al día",
    "Imported Spotify playlists":
        "Playlists importadas de Spotify",
    "Off (import them again by hand)":
        "No (importarlas otra vez a mano)",
    "On (at every start, only the ones that changed)":
        "Sí (en cada arranque, solo las que cambiaron)",
    "Keep the playlists you imported into YouTube Music or Local files in step with Spotify. Only your own playlists, with your own Spotify app signed in. Songs you added to the copy stay.":
        "Mantiene al día con Spotify las playlists que importaste a YouTube Music o a Archivos locales. Solo tus propias playlists, con la sesión iniciada en tu app de Spotify. Las canciones que añadiste a la copia se quedan.",
    "[b]No Downloads folder found.[/b] Save Exportify's file and type its path in Library › Import Playlists.":
        "[b]No se encontró la carpeta de Descargas.[/b] Guarda el fichero de Exportify y escribe su ruta en Biblioteca › Importar playlists.",
    "[b]Exportify is open in your browser.[/b] Sign in and press «Export All» (or export just the playlists you want). Waiting for the file in {}…":
        "[b]Exportify está abierto en tu navegador.[/b] Inicia sesión y pulsa «Exportar todo» (o exporta solo las playlists que quieras). Esperando el fichero en {}…",
    "[b]Open this page:[/b] {} and press «Export All». Waiting for the file in {}…":
        "[b]Abre esta página:[/b] {} y pulsa «Exportar todo». Esperando el fichero en {}…",
    "[b]No file from Exportify.[/b] Open Import from Spotify again, or type its path in Library › Import Playlists.":
        "[b]No llegó ningún fichero de Exportify.[/b] Abre otra vez Importar de Spotify, o escribe su ruta en Biblioteca › Importar playlists.",
    "Spotify playlists brought up to date":
        "Playlists de Spotify puestas al día",
    "Quick, with the browser (Exportify)":
        "Rápido, con el navegador (Exportify)",
    "Any account, no Spotify app: sign in on a web page, press «Export All» and come back. spt-tui picks the file up by itself.":
        "Con cualquier cuenta y sin app de Spotify: inicia sesión en una página web, pulsa «Exportar todo» y vuelve. spt-tui recoge el fichero solo.",
    "With my Spotify app":
        "Con mi app de Spotify",
    "Reads your account directly; also liked songs, albums and artists.":
        "Lee tu cuenta directamente; también canciones que te gustan, álbumes y artistas.",
    "Needs your own Spotify developer app (Premium accounts only).":
        "Necesita tu propia app de desarrollador de Spotify (solo cuentas Premium).",
    "From Spotify's data export":
        "Desde la exportación de datos de Spotify",
    "The ZIP Spotify mails you (Account › Privacy › Download your data; takes some days).":
        "El ZIP que te manda Spotify (Cuenta › Privacidad › Descargar tus datos; tarda unos días).",
    "↑↓ choose  ·  Enter continue  ·  Esc cancel":
        "↑↓ elegir  ·  Enter continuar  ·  Esc cancelar",
    "Import with Exportify?":
        "¿Importar con Exportify?",
    "Exportify (exportify.app)":
        "Exportify (exportify.app)",
    "Exportify is a free web page made by someone else (open source, by watsonbox). spt-tui opens it in your browser; you sign in to Spotify there, it reads your playlists and saves them as a file. spt-tui then only reads that file from your Downloads folder: it sends nothing to either of them.":
        "Exportify es una página web gratuita hecha por otra persona (código abierto, de watsonbox). spt-tui la abre en tu navegador; allí inicias sesión en Spotify, lee tus playlists y las guarda en un fichero. Después spt-tui solo lee ese fichero de tu carpeta de Descargas: no envía nada a ninguno de los dos.",
    "You give Exportify, not spt-tui, permission to read your Spotify playlists; you can take it back at spotify.com › Account › Manage apps. Import only your own playlists.":
        "El permiso para leer tus playlists de Spotify se lo das a Exportify, no a spt-tui; puedes quitárselo en spotify.com › Cuenta › Administrar aplicaciones. Importa solo tus propias playlists.",
    "[b]That is not a YouTube Music or Spotify playlist link[/b], nor a file with your Spotify playlists (Spotify's data export or Exportify's ZIP).":
        "[b]Eso no es un enlace de playlist de YouTube Music ni de Spotify[/b], ni un fichero con tus playlists de Spotify (la exportación de datos de Spotify o el ZIP de Exportify).",
    "From a file with your Spotify playlists (matched on YouTube Music). A playlist you already sent from your account is created again.":
        "De un fichero con tus playlists de Spotify (buscadas en YouTube Music). Una playlist que ya enviaste desde tu cuenta se crea otra vez.",
    "Playlist link, or the path of a Spotify export (ZIP)…":
        "Enlace de playlist, o la ruta de una exportación de Spotify (ZIP)…",
    "Put a YouTube Music or Spotify playlist link, or the path of a Spotify export, in the Link field first.":
        "Pon antes en el campo Enlace una playlist de YouTube Music o Spotify, o la ruta de una exportación de Spotify.",
    "The update finished, but version {} is still installed. Run: {}":
        "La actualización terminó, pero sigue instalada la versión {}. Ejecuta: {}",
    "[b]{}[/b] was created, but {} of its {} songs could not be added.":
        "Se ha creado [b]{}[/b], pero {} de sus {} canciones no se han podido añadir.",
    "Wait for the playlist to finish loading to reorder it.":
        "Espera a que la playlist termine de cargar para reordenarla.",
    '[b]1. The program[/b]  ● found: {}':
        '[b]1. El programa[/b]  ● encontrado: {}',
    '[b]1. The program[/b]  ○ not installed yet. In another terminal:':
        '[b]1. El programa[/b]  ○ aún no está instalado. En otra terminal:',
    'It is built from source, so it needs Rust (rustup.rs) and takes a few minutes.':
        'Se compila desde el código, así que necesita Rust (rustup.rs) y tarda unos minutos.',
    'On Windows, also the Visual Studio C++ build tools.':
        'En Windows, también las herramientas de compilación de C++ de Visual Studio.',
    'This card notices when it is there. If you keep it somewhere else, write its path in Settings › Third-party tools.':
        'Esta tarjeta lo detecta sola cuando esté. Si lo tienes en otro sitio, escribe su ruta en Ajustes › Herramientas de terceros.',
    'Set up the local Spotify player':
        'Configurar el reproductor local de Spotify',
    'With librespot, spt-tui plays Spotify by itself, as the device «{}». It needs Spotify Premium.':
        'Con librespot, spt-tui reproduce Spotify por sí mismo, como el dispositivo «{}». Necesita Spotify Premium.',
    '[b]2. Sign in[/b]  Your browser opens once to let librespot into your Spotify account. After that it starts on its own.':
        '[b]2. Iniciar sesión[/b]  Se abre el navegador una vez para dar acceso a librespot a tu cuenta de Spotify. Después arranca solo.',
    'Later: Devices (d) › {}.':
        'Más tarde: Dispositivos (d) › {}.',
    'Sign in and start':
        'Iniciar sesión y arrancar',
    'Copy command':
        'Copiar orden',
    'Copied':
        'Copiada',
    'Turn off':
        'Desactivar',
    'Enter or Space press · ←→ move · Esc later':
        'Enter o Espacio pulsar · ←→ mover · Esc más tarde',
    '[b]{}:[/b] starting…':
        '[b]{}:[/b] arrancando…',
    '{} (starting…)':
        '{} (arrancando…)',
    '{} (set up)':
        '{} (configurar)',
    'Switching to [b]{}[/b]…':
        'Cambiando a [b]{}[/b]…',
    'Playing on [b]{}[/b]':
        'Sonando en [b]{}[/b]',
    '[b]{}[/b] is the active device. Nothing is playing: choose a song.':
        '[b]{}[/b] es el dispositivo activo. No suena nada: elige una canción.',
    'Spotify has not confirmed [b]{}[/b] yet.':
        'Spotify aún no ha confirmado [b]{}[/b].',
    'librespot not found. Install it yourself ({}) or write its path in the box above.':
        'librespot no encontrado. Instálalo tú ({}) o escribe su ruta en la casilla de arriba.',
    'Jellyfin server':
        'Servidor Jellyfin',
    'missing password (Settings or {})':
        'falta la contraseña (Ajustes o {})',
    'no server configured (set the Jellyfin URL and user in Settings, or SPT_JELLYFIN_URL / SPT_JELLYFIN_USER).':
        'no hay servidor configurado (define la URL y el usuario de Jellyfin en Ajustes, o SPT_JELLYFIN_URL / SPT_JELLYFIN_USER).',
    'Stored in the system keyring, never in spt_config.json (no keyring: export SPT_JELLYFIN_PASSWORD). Then pick jellyfin above to apply.':
        'Se guarda en el llavero del sistema, nunca en spt_config.json (sin llavero: exporta SPT_JELLYFIN_PASSWORD). Después elige jellyfin arriba para aplicarlo.',
    '[b]Set the Jellyfin URL and user before the password.[/b]':
        '[b]Define la URL y el usuario de Jellyfin antes de la contraseña.[/b]',
    '[b]Jellyfin settings saved.[/b] Pick the provider again (P) to apply them.':
        '[b]Ajustes de Jellyfin guardados.[/b] Vuelve a elegir el proveedor (P) para aplicarlos.',
    '[b]Jellyfin password saved {}.[/b]':
        '[b]Contraseña de Jellyfin guardada {}.[/b]',
    'Jellyfin refused the user or password.':
        'Jellyfin ha rechazado el usuario o la contraseña.',
    "Jellyfin request '{}' failed: {}":
        "Falló la petición '{}' a Jellyfin: {}",
    'Jellyfin radio failed ({}).':
        'Falló la radio de Jellyfin ({}).',
    'Jellyfin refused the download.':
        'Jellyfin ha rechazado la descarga.',
    "Search for an action…": "Busca una acción…",
    "Close spt-tui": "Cierra spt-tui",
    "Screenshot": "Captura",
    "Save a picture (SVG) of the screen": "Guarda una imagen (SVG) de la pantalla",
    "Done": "Listo",
    "word-synced": "sincronizado por palabras",
    "found": "encontrada",
    # The hands-on tour (app/tour.py)
    "Learn the keys on a practice player": "Aprende las teclas en un reproductor de prácticas",
    "Move with ↑ ↓ and press Enter to open the playlist «Evening walk».":
        "Muévete con ↑ ↓ y pulsa Enter para abrir la playlist «Evening walk».",
    "That is how every list opens.": "Así se abre cualquier lista.",
    "Choose a song with ↑ ↓ and press Enter to play it.": "Elige una canción con ↑ ↓ y pulsa Enter para que suene.",
    "It plays, and the rest of the list follows.": "Suena, y detrás va el resto de la lista.",
    "Pause the music with {}.": "Pausa la música con {}.",
    "Paused. The same key goes on.": "En pausa. La misma tecla la reanuda.",
    "Skip to the next song with {}.": "Pasa a la canción siguiente con {}.",
    "Next song.": "Canción siguiente.",
    "Like the highlighted song with {}.": "Marca con «me gusta» la canción resaltada con {}.",
    "It has a heart now: it goes to Liked Songs.": "Ya tiene corazón: va a Canciones que te gustan.",
    "Put the highlighted song in the queue with {}.": "Pon en la cola la canción resaltada con {}.",
    "It will play next.": "Sonará a continuación.",
    "Press {}, type «rain» and press Enter to search.": "Pulsa {}, escribe «rain» y pulsa Enter para buscar.",
    "Those are the results.": "Esos son los resultados.",
    "Go back with Esc.": "Vuelve atrás con Esc.",
    "Esc always takes you one step back.": "Esc siempre te lleva un paso atrás.",
    "Save the song playing to a playlist: press {}, choose one and press Enter.":
        "Guarda en una playlist la canción que suena: pulsa {}, elige una y pulsa Enter.",
    "Saved.": "Guardada.",
    "Practice (made-up songs)": "Prácticas (canciones inventadas)",
    "Results": "Resultados",
    "No results.": "Sin resultados.",
    "Nothing is playing yet.": "Aún no suena nada.",
    "(queue: {})": "(cola: {})",
    "Skip step": "Saltar paso",
    "Your real keys, on made-up songs: nothing here touches your music. Tab: buttons.":
        "Tus teclas de verdad, con canciones inventadas: aquí nada toca tu música. Tab: botones.",
    "change the music source": "cambiar la fuente de música",
    "devices": "dispositivos",
    "every key": "todas las teclas",
    "find any action": "buscar cualquier acción",
    "[b]That is all you need to start.[/b] Keep trying things here if you like, or press Done.":
        "[b]Con esto ya puedes empezar.[/b] Sigue probando aquí si quieres, o pulsa Listo.",
    "No song with that. Try «rain».": "Ninguna canción con eso. Prueba con «rain».",
    "That one is empty here: open «Evening walk».": "Esa aquí está vacía: abre «Evening walk».",
    "That key does something else in spt-tui. Here, follow the line above.":
        "Esa tecla hace otra cosa en spt-tui. Aquí sigue la línea de arriba.",
    "Reading your Spotify library (it is only read)…": "Leyendo tu biblioteca de Spotify (solo se lee)…",
    "Esc cancel": "Esc cancelar",
    "The server has no free space left (507).":
        "El servidor no tiene espacio libre (507).",
    "{} is not installed: without it the downloaded songs cannot be tagged for the server.":
        "{} no está instalado: sin él no se pueden etiquetar las canciones descargadas para el servidor.",
    "Spotify did not say which account this is, so your own playlists cannot be told from the ones you follow. "
    "Try again in a moment.":
        "Spotify no ha dicho qué cuenta es esta, así que no se pueden distinguir tus playlists de las que sigues. "
        "Prueba de nuevo dentro de un momento.",
}
