# -*- coding: utf-8 -*-
import hashlib
import json
import os
import re
import sys
import time
from urllib.parse import parse_qsl, quote, urlencode

import xbmc
import xbmcaddon
import xbmcgui
import xbmcplugin
import xbmcvfs

sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'resources', 'lib'))
from tb7 import TB7, TB7Error  # noqa: E402
from meta import Meta, img, trailer_key, cast_list, crew  # noqa: E402
import match  # noqa: E402
import vault  # noqa: E402
import buffer  # noqa: E402
import evlog  # noqa: E402

YOUTUBE = 'plugin.video.youtube'
PREBUFFER = [0, 30, 60, 120]

ADDON = xbmcaddon.Addon()
NAME = ADDON.getAddonInfo('name')
URL = sys.argv[0]
HANDLE = int(sys.argv[1])
ARGS = dict(parse_qsl(sys.argv[2][1:]))
PROFILE = xbmcvfs.translatePath(ADDON.getAddonInfo('profile'))
evlog.init(PROFILE)
SECRETS = os.path.join(os.path.dirname(__file__), 'resources', 'data', 'secrets.json')


def setting(k):
    return ADDON.getSetting(k)


def u(**kw):
    return URL + '?' + urlencode(kw)


def notify(msg, icon=xbmcgui.NOTIFICATION_INFO):
    xbmcgui.Dialog().notification(NAME, msg, icon, 5000)


def unlock_keys(ask_always=True):
    """Odszyfrowuje klucze API z sejfu hasłem i zapisuje je w ustawieniach."""
    blob = vault.load(SECRETS)
    if not blob:
        if ask_always:
            xbmcgui.Dialog().ok(NAME, 'Brak zapisanych kluczy w tej wersji addonu.')
        return False
    for attempt in range(3):
        pw = xbmcgui.Dialog().input('Hasło do kluczy API', type=xbmcgui.INPUT_ALPHANUM,
                                    option=xbmcgui.ALPHANUM_HIDE_INPUT)
        if not pw:
            return False
        try:
            keys = vault.decrypt(blob, pw)
        except ValueError:
            notify('Nieprawidłowe hasło (%d/3)' % (attempt + 1), xbmcgui.NOTIFICATION_ERROR)
            continue
        for k, v in keys.items():
            ADDON.setSetting(k, v)
        notify('Klucze API uzupełnione')
        return True
    return False


def meta():
    if not setting('tmdb_key'):
        unlock_keys(ask_always=False)
    return Meta(setting('tmdb_key'), setting('omdb_key'), setting('language'))


def show_events():
    lines = evlog.read(80)
    info = 'Wersja %s. Najnowsze wpisy na górze.\n\n' % ADDON.getAddonInfo('version')
    text = info + (''.join(reversed(lines)) if lines else 'Dziennik jest pusty - obejrzyj film, a potem tu wróć.')
    text = text.replace('!!!', '[COLOR red]!!![/COLOR]')
    if xbmcgui.Dialog().yesno(NAME, 'Pokazać dziennik odtwarzania?', nolabel='Wyczyść', yeslabel='Pokaż'):
        xbmcgui.Dialog().textviewer('Dziennik odtwarzania - TB7 Kino', text)
    else:
        evlog.clear()
        notify('Dziennik wyczyszczony')


def check_updates():
    xbmc.executebuiltin('UpdateAddonRepos')
    xbmc.executebuiltin('UpdateLocalAddons')
    notify('Sprawdzam aktualizacje - wersja %s' % ADDON.getAddonInfo('version'))


def tb7():
    c = TB7(setting('tb7_user'), setting('tb7_pass'), PROFILE)
    c.login()
    return c


# ---- budowanie elementów listy ------------------------------------------------
def set_info(li, info, kind='video'):
    try:
        tag = li.getVideoInfoTag()
        tag.setMediaType(info.get('mediatype', 'video'))
        tag.setTitle(info.get('title', ''))
        tag.setPlot(info.get('plot', ''))
        if info.get('year'):
            tag.setYear(int(info['year']))
        if info.get('rating'):
            tag.setRating(float(info['rating']), int(info.get('votes', 0)), 'tmdb', True)
        if info.get('genre'):
            tag.setGenres(info['genre'])
        if info.get('originaltitle'):
            tag.setOriginalTitle(info['originaltitle'])
        if info.get('season') is not None:
            tag.setSeason(int(info['season']))
        if info.get('episode') is not None:
            tag.setEpisode(int(info['episode']))
        if info.get('imdb'):
            tag.setUniqueIDs({'imdb': info['imdb'], 'tmdb': str(info.get('tmdb', ''))}, 'tmdb')
        if info.get('director'):
            tag.setDirectors(info['director'])
        if info.get('writer'):
            tag.setWriters(info['writer'])
        if info.get('trailer'):
            tag.setTrailer(info['trailer'])
        if info.get('cast'):
            tag.setCast([xbmc.Actor(c['name'], c.get('role', ''), i, c.get('thumb', ''))
                         for i, c in enumerate(info['cast'])])
    except AttributeError:  # Kodi 19
        li.setInfo('video', {k: v for k, v in info.items() if k not in ('imdb', 'tmdb', 'votes', 'cast')})
        if info.get('cast'):
            li.setCast([{'name': c['name'], 'role': c.get('role', ''), 'thumbnail': c.get('thumb', '')}
                        for c in info['cast']])


def add(label, url, folder=True, info=None, art=None, playable=False, ctx=None):
    li = xbmcgui.ListItem(label)
    if info:
        set_info(li, info)
    if art:
        li.setArt(art)
    if playable:
        li.setProperty('IsPlayable', 'true')
    if ctx:
        li.addContextMenuItems(ctx)
    xbmcplugin.addDirectoryItem(HANDLE, url, li, folder)


def end(content='videos'):
    xbmcplugin.setContent(HANDLE, content)
    xbmcplugin.endOfDirectory(HANDLE)


def art_for(d):
    poster = img(d.get('poster_path'))
    return {'poster': poster, 'thumb': poster, 'icon': poster,
            'fanart': img(d.get('backdrop_path'), 'w1280')}


# ---- menu ----------------------------------------------------------------------
def root():
    if not setting('tmdb_key') and os.path.exists(SECRETS):
        unlock_keys(ask_always=False)
    add('[B]Szukaj filmu[/B]', u(action='search', kind='movie'))
    add('[B]Szukaj serialu[/B]', u(action='search', kind='tv'))
    add('Filmy - na topie (tydzień)', u(action='list', kind='movie', name='trending'))
    add('Filmy - popularne', u(action='list', kind='movie', name='popular'))
    add('Filmy - teraz w kinach', u(action='list', kind='movie', name='now_playing'))
    add('Filmy - najwyżej oceniane', u(action='list', kind='movie', name='top_rated'))
    add('[B]Filmy - kategorie[/B]  [COLOR gray](western, horror, komedia...)[/COLOR]', u(action='genres', kind='movie'))
    add('Seriale - na topie (tydzień)', u(action='list', kind='tv', name='trending'))
    add('Seriale - popularne', u(action='list', kind='tv', name='popular'))
    add('Seriale - najwyżej oceniane', u(action='list', kind='tv', name='top_rated'))
    add('[B]Seriale - kategorie[/B]', u(action='genres', kind='tv'))
    add('Szukaj bezpośrednio w TB7', u(action='raw_search'))
    add('Moje pliki na koncie TB7', u(action='library'))
    add('Stan konta TB7', u(action='account'), folder=False)
    add('Dziennik odtwarzania [COLOR gray](diagnostyka - co się działo z filmem)[/COLOR]',
        u(action='events'), folder=False)
    add('Ustaw buforowanie (płynne odtwarzanie)', u(action='cache_setup'), folder=False)
    add('Odblokuj klucze API hasłem', u(action='unlock'), folder=False)
    add('Sprawdź aktualizacje  [COLOR gray](wersja %s)[/COLOR]' % ADDON.getAddonInfo('version'),
        u(action='update'), folder=False)
    add('Ustawienia', u(action='settings'), folder=False)
    end('files')


def list_results(kind, data, nxt=None):
    for d in data.get('results', []):
        k = d.get('media_type', kind)
        if k not in ('movie', 'tv'):
            continue
        title = d.get('title') or d.get('name') or ''
        date = d.get('release_date') or d.get('first_air_date') or ''
        year = date[:4]
        rating = d.get('vote_average') or 0
        label = '%s (%s)  [COLOR gold]★ %.1f[/COLOR]' % (title, year or '?', rating)
        info = {'title': title, 'year': year, 'plot': d.get('overview', ''), 'rating': rating,
                'votes': d.get('vote_count', 0), 'mediatype': 'movie' if k == 'movie' else 'tvshow',
                'originaltitle': d.get('original_title') or d.get('original_name')}
        target = u(action='sources', tmdb=d['id']) if k == 'movie' else u(action='seasons', tmdb=d['id'])
        add(label, target, info=info, art=art_for(d), ctx=details_menu(k, d['id']))
    if nxt and data.get('page', 1) < data.get('total_pages', 1):
        add('[I]Następna strona >>[/I]', nxt)
    end('movies' if kind == 'movie' else 'tvshows')


# ---- szczegóły: obsada, filmografia, zwiastun -------------------------------------
def details_menu(kind, tmdb_id):
    return [('Zwiastun', 'RunPlugin(%s)' % u(action='trailer', kind=kind, tmdb=tmdb_id)),
            ('Obsada i ekipa', 'Container.Update(%s)' % u(action='cast', kind=kind, tmdb=tmdb_id))]


def youtube_url(key):
    return 'plugin://%s/play/?video_id=%s' % (YOUTUBE, key) if key else ''


def describe(d, ratings=None):
    """Opis do panelu bocznego: oceny, gatunki, reżyseria, obsada, fabuła."""
    directors, writers = crew(d)
    lines = []
    if ratings:
        lines.append('[B]%s[/B]' % ' | '.join(ratings))
    meta_line = [g['name'] for g in d.get('genres', [])]
    runtime = d.get('runtime') or (d.get('episode_run_time') or [None])[0]
    if runtime:
        meta_line.append('%d min' % runtime)
    if meta_line:
        lines.append(', '.join(meta_line))
    if directors:
        lines.append('[COLOR gray]Reżyseria:[/COLOR] ' + ', '.join(directors[:3]))
    if writers:
        lines.append('[COLOR gray]Scenariusz:[/COLOR] ' + ', '.join(writers))
    actors = [c['name'] for c in cast_list(d, 6)]
    if actors:
        lines.append('[COLOR gray]Obsada:[/COLOR] ' + ', '.join(actors))
    return '\n'.join(lines) + '\n\n' + (d.get('overview') or '')


def full_info(d, extra=None):
    directors, writers = crew(d)
    info = {'title': d.get('title') or d.get('name'), 'plot': describe(d),
            'year': (d.get('release_date') or d.get('first_air_date') or '')[:4],
            'rating': d.get('vote_average'), 'votes': d.get('vote_count', 0),
            'genre': [g['name'] for g in d.get('genres', [])], 'director': directors, 'writer': writers,
            'cast': cast_list(d), 'trailer': youtube_url(trailer_key(d)),
            'originaltitle': d.get('original_title') or d.get('original_name'),
            'imdb': d.get('imdb_id') or d.get('external_ids', {}).get('imdb_id'), 'tmdb': d.get('id')}
    info.update(extra or {})
    return info


def add_detail_items(kind, d):
    """Pozycje 'Zwiastun' i 'Obsada i ekipa' na górze listy."""
    info = full_info(d)
    if info['trailer']:
        add('[COLOR orange]▶ Zwiastun[/COLOR]', u(action='trailer', kind=kind, tmdb=d['id']),
            folder=False, info=info, art=art_for(d))
    add('[COLOR orange]Obsada i ekipa  (%d)[/COLOR]' % len(info['cast']), u(action='cast', kind=kind, tmdb=d['id']),
        info=info, art=art_for(d))


def show_cast(kind, tmdb_id):
    d = meta().details(kind, tmdb_id)
    directors, writers = crew(d)
    for name in directors:
        add('%s  [COLOR gray]reżyseria[/COLOR]' % name, u(action='noop'), folder=False,
            info={'title': name}, art={'fanart': img(d.get('backdrop_path'), 'w1280')})
    for c in cast_list(d, 60):
        label = c['name'] + ('  [COLOR gray]jako %s[/COLOR]' % c['role'] if c['role'] else '')
        add(label, u(action='person', pid=c['id']),
            info={'title': c['name'], 'plot': 'Rola: %s' % (c['role'] or '-')},
            art={'thumb': c['thumb'], 'poster': c['thumb'], 'icon': c['thumb'],
                 'fanart': img(d.get('backdrop_path'), 'w1280')})
    end('artists')


def show_person(pid):
    p = meta().person(pid)
    photo = img(p.get('profile_path'), 'h632')
    bio = p.get('biography') or 'Brak biografii.'
    born = p.get('birthday') or ''
    head = '%s%s' % (p.get('name', ''), ('  (ur. %s)' % born) if born else '')
    add('[COLOR gold]ⓘ %s[/COLOR]' % head, u(action='plot', title=head, text=bio), folder=False,
        info={'title': head, 'plot': bio}, art={'thumb': photo, 'poster': photo})
    seen, items = set(), []
    credits = p.get('combined_credits', {})
    for c in credits.get('cast', []) + [x for x in credits.get('crew', []) if x.get('job') == 'Director']:
        k = c.get('media_type')
        if k not in ('movie', 'tv') or (k, c['id']) in seen:
            continue
        seen.add((k, c['id']))
        items.append(c)
    items.sort(key=lambda c: c.get('popularity') or 0, reverse=True)
    for c in items[:80]:
        k = c['media_type']
        title = c.get('title') or c.get('name') or ''
        year = (c.get('release_date') or c.get('first_air_date') or '')[:4]
        role = c.get('character') or c.get('job') or ''
        label = '%s (%s)  [COLOR gold]★ %.1f[/COLOR]%s%s' % (
            title, year or '?', c.get('vote_average') or 0, '  [COLOR gray]serial[/COLOR]' if k == 'tv' else '',
            ('  [COLOR gray]- %s[/COLOR]' % role) if role else '')
        target = u(action='sources', tmdb=c['id']) if k == 'movie' else u(action='seasons', tmdb=c['id'])
        add(label, target, info={'title': title, 'year': year, 'plot': c.get('overview', ''),
                                 'rating': c.get('vote_average'), 'mediatype': 'movie' if k == 'movie' else 'tvshow'},
            art=art_for(c), ctx=details_menu(k, c['id']))
    end('movies')


def play_trailer(kind, tmdb_id):
    d = meta().details(kind, tmdb_id)
    key = trailer_key(d)
    if not key:
        return notify('Brak zwiastuna dla tego tytułu')
    if not xbmc.getCondVisibility('System.HasAddon(%s)' % YOUTUBE):
        if xbmcgui.Dialog().yesno(NAME, 'Zwiastuny odtwarza dodatek YouTube.\nZainstalować go teraz?'):
            xbmc.executebuiltin('InstallAddon(%s)' % YOUTUBE, True)
        if not xbmc.getCondVisibility('System.HasAddon(%s)' % YOUTUBE):
            return
    xbmc.Player().play(youtube_url(key))


# ---- historia wyszukiwania ------------------------------------------------------------
HISTORY = os.path.join(PROFILE, 'history.json')
HISTORY_MAX = 30
HISTORY_KINDS = {'movie': 'filmu', 'tv': 'serialu', 'raw': 'w TB7'}


def history_load():
    try:
        with open(HISTORY, encoding='utf-8') as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def history_save(data):
    try:
        os.makedirs(PROFILE, exist_ok=True)
        with open(HISTORY, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False)
    except Exception as e:
        log('nie zapisano historii: %r' % e, xbmc.LOGWARNING)


def history_add(kind, q):
    q = ' '.join((q or '').split())
    if not q:
        return
    data = history_load()
    items = [x for x in data.get(kind, []) if x.lower() != q.lower()]
    data[kind] = ([q] + items)[:HISTORY_MAX]
    history_save(data)


def history_remove(kind, q=None):
    data = history_load()
    data[kind] = [] if q is None else [x for x in data.get(kind, []) if x != q]
    history_save(data)


def search_action(kind):
    return 'raw_search' if kind == 'raw' else 'search'


def search_menu(kind):
    """Folder wyszukiwania: 'Nowe wyszukiwanie' + ostatnio szukane frazy."""
    add('[B]+ Nowe wyszukiwanie %s[/B]' % HISTORY_KINDS[kind], u(action='search_new', kind=kind))
    items = history_load().get(kind, [])
    for q in items:
        ctx = [('Usuń z historii', 'RunPlugin(%s)' % u(action='history_del', kind=kind, q=q)),
               ('Wyczyść całą historię', 'RunPlugin(%s)' % u(action='history_del', kind=kind))]
        add('[COLOR gray]ostatnio:[/COLOR] %s' % q, u(action=search_action(kind), kind=kind, q=q), ctx=ctx)
    if items:
        add('[COLOR gray]Wyczyść historię[/COLOR]', u(action='history_del', kind=kind), folder=False)
    xbmcplugin.endOfDirectory(HANDLE, cacheToDisc=False)


def search_new(kind):
    q = xbmcgui.Dialog().input('Szukaj ' + HISTORY_KINDS[kind])
    xbmcplugin.endOfDirectory(HANDLE, succeeded=False, cacheToDisc=False)
    if q and q.strip():
        history_add(kind, q)
        xbmc.executebuiltin('Container.Update(%s)' % u(action=search_action(kind), kind=kind, q=q.strip()))


def history_del(kind, q=None):
    if q is None and not xbmcgui.Dialog().yesno(NAME, 'Wyczyścić całą historię wyszukiwania %s?'
                                                % HISTORY_KINDS.get(kind, '')):
        return
    history_remove(kind, q)
    xbmc.executebuiltin('Container.Refresh')


def do_search(kind):
    q = ARGS.get('q')
    if not q:
        return search_menu(kind)
    history_add(kind, q)
    page = int(ARGS.get('page', 1))
    list_results(kind, meta().search(kind, q, page),
                 u(action='search', kind=kind, q=q, page=page + 1))


def show_genres(kind):
    for g in sorted(meta().genres(kind), key=lambda g: g['name']):
        add(g['name'].capitalize(), u(action='genre', kind=kind, genre=g['id'], gname=g['name']))
    end('files')


def show_genre(kind, genre, gname, sort='popular'):
    page = int(ARGS.get('page', 1))
    if page == 1:
        labels = {'popular': 'popularne', 'top_rated': 'najwyżej oceniane', 'newest': 'najnowsze'}
        for s, lbl in labels.items():
            if s != sort:
                add('[COLOR gray]%s: pokaż %s[/COLOR]' % (gname.capitalize(), lbl),
                    u(action='genre', kind=kind, genre=genre, gname=gname, sort=s))
    list_results(kind, meta().discover(kind, genre, sort, page),
                 u(action='genre', kind=kind, genre=genre, gname=gname, sort=sort, page=page + 1))


def do_list(kind, name):
    page = int(ARGS.get('page', 1))
    list_results(kind, meta().listing(kind, name, page),
                 u(action='list', kind=kind, name=name, page=page + 1))


def seasons(tv_id):
    d = meta().details('tv', tv_id)
    add_detail_items('tv', d)
    for s in d.get('seasons', []):
        if s.get('season_number', 0) == 0:
            continue
        a = art_for(d)
        if s.get('poster_path'):
            a.update(poster=img(s['poster_path']), thumb=img(s['poster_path']))
        add('%s  (%s odc.)' % (s.get('name'), s.get('episode_count', '?')),
            u(action='episodes', tmdb=tv_id, season=s['season_number']),
            info={'title': s.get('name'), 'plot': s.get('overview') or d.get('overview', ''),
                  'mediatype': 'season', 'season': s['season_number']}, art=a)
    end('seasons')


def episodes(tv_id, season):
    m = meta()
    d = m.details('tv', tv_id)
    sd = m.season(tv_id, season)
    for e in sd.get('episodes', []):
        a = art_for(d)
        if e.get('still_path'):
            a['thumb'] = img(e['still_path'], 'w300')
        label = '%dx%02d  %s' % (int(season), e['episode_number'], e.get('name', ''))
        add(label, u(action='sources', tmdb=tv_id, season=season, episode=e['episode_number']),
            info={'title': e.get('name'), 'plot': e.get('overview', ''), 'rating': e.get('vote_average'),
                  'season': int(season), 'episode': e['episode_number'], 'mediatype': 'episode'}, art=a)
    end('episodes')


# ---- źródła TB7 -----------------------------------------------------------------
def titles_for(d, kind):
    t = [d.get('title') or d.get('name'), d.get('original_title') or d.get('original_name')]
    alt = d.get('alternative_titles', {})
    for a in alt.get('titles', []) + alt.get('results', []):
        if a.get('iso_3166_1') in ('PL', 'US', 'GB'):
            t.append(a.get('title'))
    seen, out = set(), []
    for x in t:
        if x and match.norm(x) not in seen:
            seen.add(match.norm(x))
            out.append(x)
    return out


# ---- pamięć list wyników ---------------------------------------------------------------
# Po Stop Kodi ponownie wywołuje addon, żeby odświeżyć listę, z której uruchomiono film.
# Bez pamięci addon szukałby od nowa w TB7 (kilkanaście-kilkadziesiąt sekund czarnego ekranu).
SRC_CACHE = os.path.join(PROFILE, 'lists_cache.json')
SRC_TTL = 6 * 3600     # lista plików ważna 6 h (film może trwać dłużej niż godzinę)
SRC_MAX = 40
AFTER_STOP = 15         # przez tyle sekund po zakończeniu filmu addon nie łączy się z siecią


def just_stopped():
    """Czy Kodi właśnie wraca z odtwarzania (wtedy ponownie wywołuje addon, by odświeżyć listę)."""
    win = xbmcgui.Window(10000)
    if win.getProperty('tb7kino.playing'):
        if xbmc.getCondVisibility('Player.HasMedia'):
            return True
        # film się skończył, a usługa jeszcze tego nie zapisała - zapisujemy sami
        win.clearProperty('tb7kino.playing')
        win.setProperty('tb7kino.stopped_at', str(time.time()))
        return True
    try:
        return time.time() - float(win.getProperty('tb7kino.stopped_at') or 0) < AFTER_STOP
    except ValueError:
        return False


def cache_load():
    try:
        with open(SRC_CACHE, encoding='utf-8') as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def cache_get(key):
    if ARGS.get('refresh') == '1':
        return None
    entry = cache_load().get(key)
    if entry and (time.time() - entry.get('time', 0) < SRC_TTL or just_stopped()):
        return entry  # po Stop także starszy wpis: powrót ma być natychmiastowy
    return None


def offline_placeholder(key_url, what):
    """Po Stop nie ma listy w pamięci: zamiast łączyć się z TB7 (czarny ekran), pokaż przycisk."""
    log('po Stop brak %s w pamięci - pokazuję przycisk zamiast szukać' % what)
    add('[B]↻ Pokaż %s[/B]  [COLOR gray](szuka w TB7)[/COLOR]' % what, key_url)
    end('videos')


def cache_put(key, value):
    data = {k: v for k, v in cache_load().items() if time.time() - v.get('time', 0) < SRC_TTL}
    value['time'] = time.time()
    data[key] = value
    if len(data) > SRC_MAX:
        for k in sorted(data, key=lambda k: data[k]['time'])[:len(data) - SRC_MAX]:
            data.pop(k, None)
    try:
        os.makedirs(PROFILE, exist_ok=True)
        with open(SRC_CACHE, 'w', encoding='utf-8') as f:
            json.dump(data, f)
    except Exception as e:
        log('nie zapisano pamięci list: %r' % e, xbmc.LOGWARNING)


def cache_drop(key):
    data = cache_load()
    if data.pop(key, None) is not None:
        try:
            with open(SRC_CACHE, 'w', encoding='utf-8') as f:
                json.dump(data, f)
        except Exception:
            pass


def refresh_item(key):
    add('[COLOR gray]↻ Odśwież listę z TB7[/COLOR]', u(action='list_refresh', key=key), folder=False)


def sources(tmdb_id, season=None, episode=None):
    kind = 'tv' if season else 'movie'
    key = 'src:%s:%s:%s' % (tmdb_id, season or '', episode or '')
    cached = cache_get(key)
    if not cached and just_stopped():
        return offline_placeholder(u(action='sources', tmdb=tmdb_id, season=season or '',
                                     episode=episode or '', refresh=1), 'listę plików')
    m = meta()
    d = cached['d'] if cached else m.details(kind, tmdb_id)
    titles = titles_for(d, kind)
    year = (d.get('release_date') or d.get('first_air_date') or '')[:4]
    imdb = d.get('imdb_id') or d.get('external_ids', {}).get('imdb_id')

    if season:
        tag = 'S%02dE%02d' % (int(season), int(episode))
        queries = ['%s %s' % (t, tag) for t in titles[:2]]
    else:
        queries = ['%s %s' % (t, year) for t in titles[:2]] + titles[:1]

    mine = bought_load()
    if cached:
        found, lib, left, ratings = cached['found'], cached['lib'], cached['left'], cached['ratings']
    else:
        try:
            c = tb7()
            found, seen = [], set()
            dlg = xbmcgui.DialogProgress()
            dlg.create(NAME, 'Szukam w TB7...')
            for i, q in enumerate(queries):
                if dlg.iscanceled():
                    break
                dlg.update(int(100 * i / len(queries)), 'Szukam: ' + q)
                for r in c.search(q):
                    if r['url'] not in seen:
                        seen.add(r['url'])
                        found.append(r)
            dlg.close()
            lib = [{'filename': x['filename'], 'url_name': x['url_name']}
                   for x in c.library() if not x['expired']]
            left = c.account_info()
        except TB7Error as e:
            return error(str(e))
        ratings = ['TMDB %.1f' % (d.get('vote_average') or 0)]
        for k, v in m.omdb_ratings(imdb).items():
            ratings.append('%s %s' % (k, v))
        cache_put(key, {'d': d, 'found': found, 'lib': lib, 'left': left, 'ratings': ratings})

    min_mb = int(setting('min_size_mb') or 0)
    found = [r for r in found if r['size_mb'] >= min_mb]
    if setting('strict_filter') == 'true':
        found = [r for r in found if match.matches(r['filename'], titles, year, season, episode)]
    found.sort(key=lambda r: (match.quality(r['filename'])[1], r['size_mb']), reverse=True)

    # nagłówek z opisem i ocenami
    plot = describe(d, ratings)
    head_title = titles[0] + (' %s' % ('S%02dE%02d' % (int(season), int(episode))) if season else ' (%s)' % year)
    base_info = full_info(d, {'title': titles[0], 'plot': plot, 'imdb': imdb, 'tmdb': tmdb_id,
                              'mediatype': 'episode' if season else 'movie'})
    if season:
        base_info.update(season=int(season), episode=int(episode))
    add('[COLOR gold]ⓘ %s  •  %s[/COLOR]' % (head_title, ' | '.join(ratings)),
        u(action='plot', title=head_title, text=plot), folder=False,
        info=dict(base_info, title=head_title), art=art_for(d))
    add_detail_items(kind, d)
    add('[COLOR gray]Transfer na koncie: %s  •  znaleziono: %d[/COLOR]' % (left or '?', len(found)),
        u(action='noop'), folder=False)
    for r in found:
        q, _ = match.quality(r['filename'])
        lang = match.language(r['filename'])
        on_acc = r['url'] in mine or any(match.same_file(x['filename'], r['filename']) or
                                         match.same_file(x['url_name'], r['filename']) for x in lib)
        label = '[B]%s[/B] %s | %s | %s%s\n%s' % (
            q, ('[COLOR lime]%s[/COLOR]' % lang) if lang else '', r['size'], r['host'],
            '  [COLOR cyan]NA KONCIE[/COLOR]' if on_acc else '', r['filename'])
        add(label.replace('\n', '  •  '), u(action='play', link=r['url'], size=r['size'], name=r['filename']),
            folder=False, playable=True, info=base_info, art=art_for(d))
    if not found:
        add('[I]Brak pasujących plików - spróbuj „Szukaj bezpośrednio w TB7”[/I]',
            u(action='raw_search', q=titles[0]), folder=True)
    refresh_item(key)
    end('videos')


def raw_search():
    q = ARGS.get('q')
    if not q:
        return search_menu('raw')
    history_add('raw', q)
    key = 'raw:%s' % q.lower()
    cached = cache_get(key)
    if not cached and just_stopped():
        return offline_placeholder(u(action='raw_search', q=q, refresh=1), 'wyniki z TB7')
    if cached:
        rows = cached['rows']
    else:
        try:
            rows = tb7().search(q, max_pages=8)
        except TB7Error as e:
            return error(str(e))
        cache_put(key, {'rows': rows})
    rows.sort(key=lambda r: r['size_mb'], reverse=True)
    for r in rows:
        add('%s  [COLOR gray]%s | %s[/COLOR]' % (r['filename'], r['size'], r['host']),
            u(action='play', link=r['url'], size=r['size'], name=r['filename']),
            folder=False, playable=True, info={'title': r['filename']})
    refresh_item(key)
    end('videos')


def library():
    cached = cache_get('lib') if (just_stopped() and ARGS.get('refresh') != '1') else None
    if cached:
        files = cached['files']
    elif just_stopped() and ARGS.get('refresh') != '1':
        return offline_placeholder(u(action='library', refresh=1), 'pliki na koncie')
    else:
        try:
            files = tb7().library()
        except TB7Error as e:
            return error(str(e))
        files = [dict(f, expires_at=f['expires_at'].timestamp() if f['expires_at'] else 0) for f in files]
        cache_put('lib', {'files': files})
    files.sort(key=lambda f: (f['expired'], -(f['expires_at'] or 0)))
    for f in files:
        if f['expired']:
            label = '[COLOR gray]%s[/COLOR]  [COLOR red]wygasł %s - kliknij, by pobrać ponownie[/COLOR]' % (
                f['filename'], f['expires'])
        else:
            label = '%s  [COLOR lime]ważny do %s[/COLOR]' % (f['filename'], f['expires'] or '?')
        add(label, u(action='play_lib', link=f['url'], name=f['filename'], expired=int(f['expired'])),
            folder=False, playable=True, info={'title': f['filename']})
    end('videos')


def redownload(name, why):
    """Wygasły plik z konta: znajduje go ponownie w TB7 i pobiera (zużywa transfer)."""
    if not name:
        return play_failed('Ten plik na koncie już nie działa: [B]%s[/B]\n'
                           'Wyszukaj film jeszcze raz, żeby pobrać go ponownie.' % why)
    stem = re.sub(r'\.(mkv|mp4|avi|mov|mpg|ts|m2ts|mts)$', '', name, flags=re.I)
    try:
        rows = tb7().search(re.sub(r'[._]+', ' ', stem), max_pages=3)
    except TB7Error as e:
        return play_failed(str(e))
    same = [r for r in rows if match.norm(r['filename']) == match.norm(name)]
    if not same:
        return play_failed('Plik wygasł (%s), a TB7 nie znajduje go już pod tą samą nazwą.\n'
                           'Wyszukaj film w wyszukiwarce i wybierz inny plik.' % why)
    r = same[0]
    log('ponowne pobranie wygasłego pliku: %s (%s)' % (name, r['url']))
    play(r['url'], r['size'], r['filename'], skip_owned=True,
         note='[COLOR orange]Plik na koncie wygasł - trzeba pobrać ponownie.[/COLOR]\n')


def log(msg, level=xbmc.LOGINFO):
    xbmc.log('[%s] %s' % (NAME, msg), level)
    evlog.write(msg)


def play_failed(msg):
    log('odtwarzanie: ' + msg, xbmc.LOGERROR)
    xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
    xbmcgui.Dialog().ok(NAME, msg)


# ---- pliki kupione przez addon (ochrona przed ponownym zużyciem transferu) ------------
BOUGHT = os.path.join(PROFILE, 'bought.json')
VALID_SECONDS = 24 * 3600


def bought_load():
    try:
        with open(BOUGHT, encoding='utf-8') as f:
            data = json.load(f)
    except Exception:
        return {}
    now = time.time()
    return {k: v for k, v in data.items() if now - v.get('time', 0) < VALID_SECONDS}


def bought_save(link, name, href):
    data = bought_load()
    data[link] = {'filename': name, 'href': href, 'time': time.time()}
    try:
        os.makedirs(PROFILE, exist_ok=True)
        with open(BOUGHT, 'w', encoding='utf-8') as f:
            json.dump(data, f)
    except Exception as e:
        log('nie zapisano bought.json: %r' % e, xbmc.LOGWARNING)


def owned_candidates(c, link, name):
    """Linki do pliku, który już jest na koncie i jest ważny: [(url, ważny_do)]."""
    out = []
    mine = bought_load().get(link)
    if mine and mine.get('href'):
        until = time.strftime('%H:%M %d.%m', time.localtime(mine['time'] + VALID_SECONDS))
        out.append((mine['href'], until))
    for x in c.library():
        if x['expired']:
            continue
        if match.same_file(x['filename'], name) or match.same_file(x['url_name'], name):
            if x['url'] not in [u_ for u_, _ in out]:
                out.append((x['url'], x['expires']))
    return out


def try_owned(c, candidates):
    """Zwraca (stream, state) dla pierwszego działającego linku z konta albo (None, przyczyna)."""
    why = ''
    for url, _until in candidates:
        stream = c.playable(url)
        for attempt in range(2):
            state, why = c.check(stream)
            log('plik na koncie: %s -> %s' % (url, why))
            if state != 'dead':
                return stream, state
            time.sleep(1.5)
    return None, why


def ask_owned_dead(name, until, why, size):
    """Plik jest na koncie i ważny, a serwer odpowiada błędem: domyślnie NIE kupujemy ponownie."""
    return xbmcgui.Dialog().yesno(
        NAME, '[B]%s[/B]\nPlik jest na Twoim koncie (ważny do %s), ale serwer odpowiada: %s.\n\n'
              'Odtworzyć mimo to (bez transferu) czy pobrać ponownie (zużyje [B]%s[/B])?'
              % (name, until or '?', why, size or '?'),
        nolabel='Odtwórz mimo to', yeslabel='Pobierz ponownie')


def play(link, size, name, skip_owned=False, note=''):
    try:
        c = tb7()
        stream, state = None, 'ok'
        candidates = [] if skip_owned else owned_candidates(c, link, name)
        if candidates:
            stream, state = try_owned(c, candidates)
            if stream is None:
                if not ask_owned_dead(name, candidates[0][1], state, size):
                    return start_playback(c.playable(candidates[0][0]), name, 'html')  # Kodi spróbuje sam
                note = ''
        if stream is None:
            if setting('confirm_buy') == 'true':
                left = c.account_info()
                if not xbmcgui.Dialog().yesno(
                        NAME, '%s%s\n\nPobranie zużyje [B]%s[/B] transferu.\nPozostało: [B]%s[/B]\n\nKontynuować?'
                        % (note, name, size, left or '?')):
                    return xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
            stream = c.get_stream(link)
            bought_save(link, name, getattr(c, 'last_href', None))
            state, why = c.check(stream)
            log('nowy link: %s -> %s' % (stream.split('|')[0], why))
            if state == 'dead':
                return play_failed('TB7 wygenerował link, ale serwer pliku odpowiada: [B]%s[/B]\n'
                                   'Spróbuj inny plik z listy.' % why)
    except TB7Error as e:
        return play_failed(str(e))
    return start_playback(stream, name, state)


def start_playback(stream, name, state='ok'):
    """Linki, które dają Pythonowi stronę HTML, idą do Kodi bezpośrednio (bez proxy)."""
    host = re.sub(r'^https?://([^/]+)/.*$', r'\1', stream.split('|')[0])
    if state == 'html':
        log('link daje stronę HTML zapytaniu z Pythona - odtwarzam bez proxy', xbmc.LOGWARNING)
        path = stream
    else:
        path = via_proxy(stream, name)
    log('ODTWARZAM: %s | serwer: %s | %s' % (name, host, 'przez proxy' if path.startswith('http://127.0.0.1') else 'BEZ proxy'))
    xbmcgui.Window(10000).setProperty('tb7kino.playing', name or '1')
    li = xbmcgui.ListItem(path=path)
    try:
        li.setContentLookup(False)  # jak FanFilm: bez dodatkowego zapytania HEAD przed startem
    except Exception:
        pass
    xbmcplugin.setResolvedUrl(HANDLE, True, li)
    buffer.prebuffer(prebuffer_seconds(), NAME)


def via_proxy(stream, name):
    """Kieruje odtwarzanie przez lokalne proxy, które wznawia zerwane połączenia."""
    if setting('use_proxy2') != 'true':
        return stream
    win = xbmcgui.Window(10000)
    port = win.getProperty('tb7kino.port')
    if not port:
        xbmc.log('[%s] proxy nie działa - odtwarzam bezpośrednio' % NAME, xbmc.LOGWARNING)
        return stream
    token = hashlib.sha1(stream.encode('utf-8')).hexdigest()[:16]
    win.setProperty('tb7kino.s.' + token, json.dumps({'stream': stream, 'name': name}))
    fname = quote(re.sub(r'[^\w.\-]+', '_', name or '') or 'video.mkv')
    return 'http://127.0.0.1:%s/play/%s/%s' % (port, token, fname)


def prebuffer_seconds():
    try:
        return PREBUFFER[int(setting('prebuffer') or 0)]
    except (ValueError, IndexError):
        return 0


def play_lib(link, name='', expired=False):
    if expired:
        return redownload(name, 'termin minął')
    try:
        c = tb7()
        stream, state = try_owned(c, [(link, '')])
        if stream is None:
            if not ask_owned_dead(name, '', state, ''):
                return start_playback(c.playable(link), name, 'html')
            return redownload(name, state)
    except TB7Error as e:
        return play_failed(str(e))
    return start_playback(stream, name, state)


def account():
    try:
        left = tb7().account_info()
        xbmcgui.Dialog().ok(NAME, 'Zalogowano jako: [B]%s[/B]\nPozostały transfer: [B]%s[/B]'
                            % (setting('tb7_user'), left or 'nie udało się odczytać'))
    except TB7Error as e:
        xbmcgui.Dialog().ok(NAME, str(e))


def error(msg):
    xbmcgui.Dialog().ok(NAME, msg)
    xbmcplugin.endOfDirectory(HANDLE, succeeded=False)


LISTINGS = ('search', 'list', 'seasons', 'episodes', 'sources', 'cast', 'person', 'genres', 'genre',
            'raw_search', 'library')


def router():
    a = ARGS.get('action')
    t0 = time.time()
    if a in ('sources', 'raw_search', 'library'):
        log('LISTA %s: start%s' % (a, ' (powrót po Stop)' if just_stopped() else ''))
    try:
        if not a:
            root()
        elif a == 'search':
            do_search(ARGS['kind'])
        elif a == 'list':
            do_list(ARGS['kind'], ARGS['name'])
        elif a == 'list_refresh':
            cache_drop(ARGS.get('key', ''))
            xbmc.executebuiltin('Container.Refresh')
        elif a == 'search_new':
            search_new(ARGS.get('kind', 'movie'))
        elif a == 'history_del':
            history_del(ARGS.get('kind', 'movie'), ARGS.get('q'))
        elif a == 'genres':
            show_genres(ARGS['kind'])
        elif a == 'genre':
            show_genre(ARGS['kind'], ARGS['genre'], ARGS.get('gname', ''), ARGS.get('sort', 'popular'))
        elif a == 'seasons':
            seasons(ARGS['tmdb'])
        elif a == 'episodes':
            episodes(ARGS['tmdb'], ARGS['season'])
        elif a == 'sources':
            sources(ARGS['tmdb'], ARGS.get('season'), ARGS.get('episode'))
        elif a == 'raw_search':
            raw_search()
        elif a == 'library':
            library()
        elif a == 'play':
            play(ARGS['link'], ARGS.get('size', '?'), ARGS.get('name', ''))
        elif a == 'play_lib':
            play_lib(ARGS['link'], ARGS.get('name', ''), ARGS.get('expired') == '1')
        elif a == 'account':
            account()
        elif a == 'plot':
            xbmcgui.Dialog().textviewer(ARGS.get('title', ''), ARGS.get('text', ''))
        elif a == 'cast':
            show_cast(ARGS['kind'], ARGS['tmdb'])
        elif a == 'person':
            show_person(ARGS['pid'])
        elif a == 'trailer':
            play_trailer(ARGS['kind'], ARGS['tmdb'])
        elif a == 'events':
            show_events()
        elif a == 'cache_setup':
            buffer.setup_cache(NAME)
        elif a == 'unlock':
            unlock_keys()
        elif a == 'update':
            check_updates()
        elif a == 'settings':
            ADDON.openSettings()
    except ValueError as e:  # brak klucza TMDB itp.
        xbmcgui.Dialog().ok(NAME, str(e))
        if a in LISTINGS:
            xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
    except Exception as e:
        log('BŁĄD w %s po %.1fs: %r' % (a, time.time() - t0, e), xbmc.LOGERROR)
        if a in LISTINGS:
            xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
        notify('Błąd: %s' % e, xbmcgui.NOTIFICATION_ERROR)
    if a in ('sources', 'raw_search', 'library'):
        log('LISTA %s: gotowa po %.1fs' % (a, time.time() - t0))


if __name__ == '__main__':
    router()
