"""Native desktop interface for the Broken Arrow Match Intel tool."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict
import json
import logging
import os
from pathlib import Path
import queue
import sys
import threading
import search_control
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import webbrowser
from uuid import uuid4

from PIL import Image, ImageTk

import broken_arrow_elo as core
from player_identity import identities
from clipboard_capture import ClipboardCapture, read_clipboard_image, save_capture, capture_image
from multilingual_ocr import language_choices
from roster_watch import LogRosterWatcher
from freshness import event_timestamp, is_recent, screenshot_is_recent, STALE_NOTICE

APP_NAME = 'Broken Arrow Match Intel'
DATA_DIR = Path(os.environ.get('LOCALAPPDATA', str(core.ROOT))) / 'BrokenArrowElo'


def resolve_image(path: Path, output: Path, language: str = 'auto') -> dict:
    binary = core.tesseract_binary()
    enhancement_dir = output / 'enhanced' / path.stem
    diagnostics = []
    flexible_own = None
    regions = []
    try:
        raw, crops = core.extract_names(path, binary, enhancement_dir, language, diagnostics, regions)
        alternatives = [[reading['text'] for reading in row] for row in diagnostics]
        levels = core.extract_levels(path, binary, enhancement_dir, regions)
    except core.ToolError:
        from player_regions import extract
        regions.clear()
        raw, crops, levels, alternatives, flexible_own = extract(path, binary, enhancement_dir, language, regions)
    names, players, log = core.correlate_roster(raw, path, core.game_log_dirs(core.steam_roots()), alternatives)
    from screenshot_team_elo import extract_own_elos
    try:
        own_elos = flexible_own if flexible_own is not None else extract_own_elos(path, binary, enhancement_dir, regions)
    except (core.ToolError, RuntimeError, OSError):
        own_elos = [None] * 5
    from PIL import ImageDraw
    with Image.open(path) as original:
        preview = core.prepare_screenshot(original) if flexible_own is None else original.convert('RGB')
    colors = {'Name': '#57eaff', 'Level': '#ffd45d', 'Own Elo': '#72f3a0'}
    draw = ImageDraw.Draw(preview)
    for kind, box in regions:
        draw.rectangle(box, outline=colors[kind], width=max(2, preview.width // 600))
    preview_path = enhancement_dir / ('analysis-' + uuid4().hex + '.png')
    enhancement_dir.mkdir(parents=True, exist_ok=True)
    preview.save(preview_path)
    return {'analysis_preview': str(preview_path), 'path': path, 'raw': raw, 'names': names, 'levels': levels, 'alternatives': alternatives,
            'players': players, 'log': log, 'crops': crops, 'ocr_candidates': diagnostics,
            'own_screenshot_elos': own_elos}


def query_players(names: list[str], players: dict, log: str, progress,
                  levels: list[int | None] | None = None,
                  alternatives: list[list[str]] | None = None,
                  exact_players: list[dict | None] | None = None,
                  on_results=None, *, lobby=False, map_name='', history_before=None, exclude_fight='') -> list[core.Result]:
    levels = levels if levels is not None else [None] * len(names)
    if len(levels) != len(names):
        raise core.ToolError('Each player name must have its corresponding screenshot level.')
    alternatives = alternatives if alternatives is not None else [[] for _ in names]
    if len(alternatives) != len(names):
        raise core.ToolError('Each player name must have its corresponding OCR alternatives.')
    exact_players = exact_players if exact_players is not None else [None] * len(names)
    if len(exact_players) != len(names):
        raise core.ToolError('Each player must have its corresponding identity entry.')
    queries = list(dict.fromkeys((name, level, tuple(aliases), str(player['id']) if player else '')
                   for name, level, aliases, player in zip(names, levels, alternatives, exact_players)))
    if not queries:
        return []
    local = threading.local()

    control = search_control.current()

    def load_one(index, query):
        with search_control.bind(control):
            search_control.checkpoint()
            return load_one_body(index, query)

    def enrich(rows):
        with search_control.bind(control):
            search_control.checkpoint()
            if not hasattr(local, 'lookup'):
                local.lookup = core.Lookup()
            if hasattr(local.lookup, 'ranked_winrate'):
                for row in rows:
                    if row.player_id and (row.match_type == 'local roster ID' or row.match_confidence == 99 or
                            (lobby and (row.ai_suggested or row.match_type == 'exact') and row.level_match != 'mismatch')):
                        try:
                            if not hasattr(local.lookup, 'personal_stats') or not local.lookup.personal_stats(row):
                                local.lookup.ranked_winrate(row)
                        except search_control.SearchCancelled:
                            raise
                        except Exception as exc:
                            row.winrate_note = f'Optional statistics unavailable ({type(exc).__name__}).'
                            if row.ranked_leaves is None:
                                row.deserter_note = row.winrate_note
            return rows

    def load_one_body(index, query):
        name, level, aliases, exact_id = query
        if not hasattr(local, 'lookup'):
            local.lookup = core.Lookup()  # Separate session, headers and cache per worker.
            local.lookup.identities = identities
        lookup = local.lookup
        progress(f'Looking up {name} ({index}/{len(queries)})…')
        player = players.get(core.normalized(name))
        if exact_id or player:
            return lookup.lookup_id(name, exact_id or str(player['id']), log, level)
        rows = lookup.lookup(name, level, list(aliases)) if aliases else lookup.lookup(name, level)
        if lobby:
            if len(rows) == 1 and rows[0].status in ('lookup_failed','no_matches','no_recorded_history'):
                return rows
            matches = [r for r in rows if r.match_type == 'exact' and r.level_match != 'mismatch']
            if not matches and rows and rows[0].ai_suggested:
                rows = rows[:1]
            elif len(matches) == 1 and 'candidate limit' not in matches[0].note.lower():
                rows = matches
            else:
                return [core.Result(name, status='ambiguous' if matches else 'no_matches',
                    screenshot_level=level, note='Multiple profiles. Enter the level to narrow results.' if matches
                    else 'No exact name and compatible level. Check the spelling or level.')]
        for row in rows:
            row.note = 'Name supplied by OCR/review; identity not confirmed by a local roster. ' + row.note
        return rows

    grouped = {}
    results = []
    with ThreadPoolExecutor(max_workers=min(3, len(queries)), thread_name_prefix='elo-player') as pool:
        futures = {pool.submit(load_one, index + 1, query): index for index, query in enumerate(queries)}
        for future in as_completed(futures):
            search_control.checkpoint()
            index = futures[future]
            try:
                grouped[index] = future.result()
            except search_control.SearchCancelled:
                for pending in futures:
                    pending.cancel()
                raise
            except Exception as exc:
                name, level, _, exact_id = queries[index]
                grouped[index] = [core.Result(name, player_id=exact_id, screenshot_level=level,
                    status='lookup_failed', note=str(exc), retrieved_at=core.utc_now())]
            results = [row for key in sorted(grouped) for row in grouped[key]]
            if on_results:
                on_results(results[:], len(grouped), len(queries))
            progress(f'Loaded {len(grouped)}/{len(queries)} players…')
        search_control.checkpoint()
        progress('Ratings loaded. Checking optional statistics…')
        # Every thread in this pool has run load_one before enrichment unless
        # a new thread was started to handle the second phase.
        list(pool.map(enrich, grouped.values()))
    return results


def save_source_results(rows, data, output):
    if data.get('source_kind') == 'log':
        return core.save_results(rows, None, output, source={'type': 'game_log', 'path': str(data['path']),
            'timestamp': data['timestamp'], 'fight_id': data['fight_id'],
            'map_name': data.get('map_name', ''),
            'local_player_id': data['own_id'], 'local_team': data['own_team'],
            'enemy_player_ids': [p['id'] for p in data['row_players']]})
    return core.save_results(rows, data['path'], output)


class DesktopApp:
    def __init__(self, root: tk.Tk, data_dir: Path = DATA_DIR, startup: bool = True):
        self.root, self.data_dir = root, data_dir
        self.output_dir = data_dir / 'results'
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.settings_path = data_dir / 'settings.json'
        try:
            settings = json.loads(self.settings_path.read_text(encoding='utf-8'))
            if not isinstance(settings, dict):
                settings = {}
        except (OSError, ValueError):
            settings = {}
        self.busy = False
        self.closed = False
        self.current = None
        self.results = []
        self.photos = []
        self.last_seen = None
        self.watch_pending = None
        self.roster_reading = False
        self.roster_checked_at = 0.0
        self.roster_retry_started = 0.0
        self.log_watcher = LogRosterWatcher()
        self.log_reading = False
        self.pending_log_roster = None
        self.last_log_key = None
        self.clipboard_reading = False
        self.clipboard_initialized = False
        self.pending_clipboard = None
        self.clipboard_preview = None
        self.preview_capture = None
        self.preview_photo = None
        self.preview_selection = None
        self.preview_transform = (1.0, 0, 0)
        self.last_clipboard_digest = str(settings.get('last_clipboard_digest') or '')
        self.events = queue.Queue()
        self.watch = tk.BooleanVar(value=settings.get('watch_new', True) is not False)
        self.clipboard_watch = tk.BooleanVar(value=settings.get('watch_clipboard', True) is not False)
        self.log_watch = tk.BooleanVar(value=settings.get('watch_logs', True) is not False)
        self.auto = tk.BooleanVar(value=settings.get('auto_after_ocr', True) is not False)
        try:
            self.ocr_choices = language_choices(core.tesseract_binary())
        except core.ToolError:
            self.ocr_choices = {'Automatic (all scripts)': 'auto'}
        preferred = settings.get('ocr_language', 'auto')
        self.ocr_language = preferred if preferred in self.ocr_choices.values() else 'auto'
        self.ocr_display = tk.StringVar(value=next(label for label, code in self.ocr_choices.items() if code == self.ocr_language))
        self.status = tk.StringVar(value='Choose a screenshot or load the latest Steam screenshot.')
        self.source = tk.StringVar(value='No source loaded')
        self.evidence = tk.StringVar(value='White-text enhancement runs before every OCR pass.')
        self.average = tk.StringVar(value='Waiting for player ratings')
        self.name_values = [tk.StringVar() for _ in range(5)]
        self.level_values = [tk.StringVar() for _ in range(5)]
        self.name_enabled = [tk.BooleanVar(value=True) for _ in range(5)]
        self.build_ui()
        self.root.protocol('WM_DELETE_WINDOW', self.close)
        self.root.report_callback_exception = self.callback_error
        self.root.after(100, self.poll)
        self.root.after(3000, self.watch_tick)
        if startup:
            self.root.after(600, self.clipboard_tick)
        if startup:
            self.root.after(200, self.start_sources)
            self.root.after(3000, self.log_tick)

    def build_ui(self):
        root = self.root
        root.title(APP_NAME)
        root.geometry('1040x850')
        root.minsize(880, 650)
        root.configure(background='#0e1622')
        style = ttk.Style(root)
        style.theme_use('clam')
        bg, panel, ink, muted, accent = '#0e1622', '#182536', '#e8f0f8', '#9bafc6', '#57dec0'
        style.configure('.', background=bg, foreground=ink, font=('Segoe UI', 10))
        style.configure('TFrame', background=bg)
        style.configure('Panel.TFrame', background=panel)
        style.configure('TLabel', background=bg, foreground=ink)
        style.configure('Title.TLabel', font=('Segoe UI', 25, 'bold'))
        style.configure('Sub.TLabel', foreground=muted, font=('Segoe UI', 10))
        style.configure('Eyebrow.TLabel', foreground=accent, font=('Segoe UI', 9, 'bold'))
        style.configure('Panel.TLabel', background=panel, foreground=ink)
        style.configure('PanelSub.TLabel', background=panel, foreground=muted)
        style.configure('Average.TLabel', background=panel, foreground=accent, font=('Segoe UI', 18, 'bold'))
        style.configure('TButton', background=panel, foreground=ink, borderwidth=0, padding=(14, 9))
        style.map('TButton', background=[('active', '#263e55'), ('disabled', '#16212e')],
                  foreground=[('disabled', '#65778a')])
        style.configure('Accent.TButton', background=accent, foreground='#092b27', font=('Segoe UI', 10, 'bold'))
        style.map('Accent.TButton', background=[('active', '#83eed6')], foreground=[('active', '#092b27')])
        style.configure('TCheckbutton', background=bg, foreground=ink, padding=(0, 5))
        style.map('TCheckbutton', background=[('active', bg)])
        style.configure('TEntry', fieldbackground='#0c1826', foreground=ink, insertcolor=ink, padding=7)
        style.configure('TCombobox', fieldbackground=panel, background=panel, foreground=ink, padding=5)
        style.map('TCombobox', fieldbackground=[('readonly', panel)], foreground=[('readonly', ink)])
        root.option_add('*TCombobox*Listbox.background', panel)
        root.option_add('*TCombobox*Listbox.foreground', ink)
        style.configure('TNotebook', background=bg, borderwidth=0, tabmargins=(0, 8, 0, 0))
        style.configure('TNotebook.Tab', background=bg, foreground=muted, padding=(18, 10), borderwidth=0)
        style.map('TNotebook.Tab', background=[('selected', panel)], foreground=[('selected', accent)])
        style.configure('Treeview', background=panel, fieldbackground=panel, foreground=ink,
                        borderwidth=0, rowheight=42, font=('Segoe UI', 11))
        style.configure('Treeview.Heading', background='#203247', foreground=muted,
                        font=('Segoe UI', 9, 'bold'), padding=(10, 12), relief='flat')
        style.map('Treeview', background=[('selected', '#244859')], foreground=[('selected', '#ffffff')])
        style.configure('Horizontal.TProgressbar', background=accent, troughcolor=bg, borderwidth=0, thickness=3)
        shell = ttk.Frame(root, padding=24)
        shell.pack(fill='both', expand=True)
        header = ttk.Frame(shell)
        header.pack(fill='x', pady=(0, 18))
        title = ttk.Frame(header)
        title.pack(side='left')
        ttk.Label(title, text='BROKEN ARROW', style='Eyebrow.TLabel').pack(anchor='w')
        ttk.Label(title, text='Enemy ratings', style='Title.TLabel').pack(anchor='w')
        ttk.Button(header, text='Settings', command=lambda: self.tabs.select(self.settings_tab)).pack(side='right')
        actions = ttk.Frame(shell)
        actions.pack(fill='x', pady=(0, 12))
        self.clipboard_button = ttk.Button(actions, text='Use clipboard image', style='Accent.TButton', command=self.preview_current_clipboard)
        self.clipboard_button.pack(side='left')
        self.choose_button = ttk.Button(actions, text='Open image', command=self.choose_image)
        self.choose_button.pack(side='left', padx=8)
        self.latest_button = ttk.Button(actions, text='Latest Steam image', command=lambda: self.load_latest(manual=True))
        self.latest_button.pack(side='left')
        self.lookup_button = ttk.Button(actions, text='Refresh ratings', command=self.lookup_reviewed, state='disabled')
        self.lookup_button.pack(side='right')
        root.bind('<Control-v>', self.clipboard_shortcut)
        root.bind('<Control-V>', self.clipboard_shortcut)
        self.context = tk.StringVar(value='Watching for your next match. Clipboard images open a preview first.')
        ttk.Label(shell, textvariable=self.context, style='Sub.TLabel', wraplength=830).pack(anchor='w', pady=(0, 8))
        self.tabs = ttk.Notebook(shell)
        self.tabs.pack(fill='both', expand=True)
        self.result_tab = ttk.Frame(self.tabs, padding=(0, 12))
        self.review_tab = ttk.Frame(self.tabs, padding=12)
        self.settings_tab = ttk.Frame(self.tabs, padding=18)
        self.tabs.add(self.result_tab, text='Players')
        self.tabs.add(self.review_tab, text='Edit names')
        self.tabs.add(self.settings_tab, text='Settings')
        self.build_results()
        self.previews, self.name_entries, self.level_entries, self.row_notes = [], [], [], []
        for index in range(5):
            row = ttk.Frame(self.review_tab, padding=(10, 6), style='Panel.TFrame')
            row.pack(fill='x', pady=(0, 6))
            ttk.Checkbutton(row, text=str(index + 1), variable=self.name_enabled[index]).pack(side='left')
            preview = ttk.Label(row, text='Enemy card', width=30, anchor='center', style='Panel.TLabel')
            preview.pack(side='left', padx=(8, 14))
            self.previews.append(preview)
            entry_area = ttk.Frame(row, style='Panel.TFrame')
            entry_area.pack(side='left', fill='x', expand=True)
            name_line = ttk.Frame(entry_area, style='Panel.TFrame')
            name_line.pack(fill='x')
            entry = ttk.Entry(name_line, textvariable=self.name_values[index], font=('Segoe UI', 11), width=20)
            entry.pack(side='left', fill='x', expand=True)
            self.name_entries.append(entry)
            ttk.Label(name_line, text='Level', style='Panel.TLabel').pack(side='left', padx=(10, 6))
            level_entry = ttk.Entry(name_line, textvariable=self.level_values[index], width=4)
            level_entry.pack(side='left')
            self.level_entries.append(level_entry)
            note = ttk.Label(entry_area, text='Waiting for players', style='PanelSub.TLabel', wraplength=370)
            note.pack(anchor='w', pady=(4, 0))
            self.row_notes.append(note)
        foot = ttk.Frame(self.review_tab)
        foot.pack(fill='x', pady=(6, 0))
        self.image_button = ttk.Button(foot, text='View screenshot', command=self.open_image)
        self.image_button.pack(side='left')
        self.enhanced_button = ttk.Button(foot, text='View enhanced strips', command=self.open_enhanced)
        self.enhanced_button.pack(side='left', padx=8)
        settings = self.settings_tab
        ttk.Label(settings, text='Automatic updates', font=('Segoe UI', 13, 'bold')).pack(anchor='w', pady=(0, 8))
        for text, variable in [('Game log rosters', self.log_watch), ('Steam screenshots', self.watch),
                               ('Clipboard images — preview first', self.clipboard_watch), ('Look up new players automatically', self.auto)]:
            ttk.Checkbutton(settings, text=text, variable=variable, command=self.save_settings).pack(anchor='w')
        ttk.Label(settings, text='Recognition language', font=('Segoe UI', 13, 'bold')).pack(anchor='w', pady=(18, 8))
        self.language_combo = ttk.Combobox(settings, textvariable=self.ocr_display, values=list(self.ocr_choices), state='readonly', width=36)
        self.language_combo.pack(anchor='w')
        self.language_combo.bind('<<ComboboxSelected>>', self.change_language)
        ttk.Label(settings, text='Automatic works across scripts. Use a specific language for difficult names.',
                  style='Sub.TLabel', wraplength=760).pack(anchor='w', pady=(6, 14))
        ttk.Button(settings, text='Open saved results', command=self.open_results).pack(anchor='w')
        ttk.Label(settings, text='Current source', font=('Segoe UI', 13, 'bold')).pack(anchor='w', pady=(20, 6))
        ttk.Label(settings, textvariable=self.source, style='Sub.TLabel', wraplength=760).pack(anchor='w')
        ttk.Label(settings, textvariable=self.evidence, style='Sub.TLabel', wraplength=760).pack(anchor='w', pady=6)
        self.progress = ttk.Progressbar(shell, mode='indeterminate')
        self.progress.pack(fill='x', pady=(10, 6))
        ttk.Label(shell, textvariable=self.status, style='Sub.TLabel', wraplength=830).pack(anchor='w')

    def build_results(self):
        summary = ttk.Frame(self.result_tab, padding=18, style='Panel.TFrame')
        summary.pack(fill='x', pady=(0, 14))
        ttk.Label(summary, text='TEAM AVERAGE', style='PanelSub.TLabel', font=('Segoe UI', 9, 'bold')).pack(anchor='w')
        ttk.Label(summary, textvariable=self.average, style='Average.TLabel', wraplength=850).pack(anchor='w', pady=(4, 0))
        holder = ttk.Frame(self.result_tab)
        holder.pack(fill='both', expand=True)
        columns = ('query', 'name', 'elo', 'shot_level', 'tracker_level', 'level_match', 'match', 'history', 'source', 'status')
        self.tree = ttk.Treeview(holder, columns=columns,
            displaycolumns=('name', 'elo', 'tracker_level', 'level_match', 'match', 'status'),
            show='headings', selectmode='browse', height=6)
        for column, title, width in zip(columns,
                ('Source name', 'PLAYER', 'ELO', 'Screen level', 'LEVEL', 'LEVEL CHECK', 'IDENTITY', 'History', 'Provider', 'STATUS'),
                (150, 250, 95, 95, 75, 115, 135, 180, 95, 135)):
            self.tree.heading(column, text=title, anchor='w')
            self.tree.column(column, width=width, minwidth=55, anchor='w' if column in ('name', 'match', 'status') else 'center')
        self.tree.tag_configure('alternate', background='#1c2c40')
        vertical = ttk.Scrollbar(holder, orient='vertical', command=self.tree.yview)
        horizontal = ttk.Scrollbar(holder, orient='horizontal', command=self.tree.xview)
        self.tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        self.tree.grid(row=0, column=0, sticky='nsew')
        vertical.grid(row=0, column=1, sticky='ns')
        horizontal.grid(row=1, column=0, sticky='ew')
        holder.columnconfigure(0, weight=1)
        holder.rowconfigure(0, weight=1)
        actions = ttk.Frame(self.result_tab)
        actions.pack(fill='x', pady=(12, 0))
        ttk.Button(actions, text='Open player profile', command=self.open_profile).pack(side='left')
        self.show_details = tk.BooleanVar(value=False)
        ttk.Checkbutton(actions, text='Show details', variable=self.show_details, command=self.toggle_details).pack(side='right')
        self.details_panel = ttk.Frame(self.result_tab)
        self.details = tk.Text(self.details_panel, width=60, height=4, wrap='word', font=('Segoe UI', 9),
                               background='#101e2e', foreground='#afc2d7', relief='flat', padx=12, pady=8, state='disabled')
        self.details.pack(fill='x')
        self.tree.bind('<<TreeviewSelect>>', self.select_result)
        self.tree.bind('<Double-1>', self.open_profile)

    def toggle_details(self):
        if self.show_details.get():
            self.details_panel.pack(fill='x', pady=(8, 0))
        else:
            self.details_panel.pack_forget()

    def set_busy(self, busy):
        self.busy = busy
        for button in (self.latest_button, self.choose_button):
            button.configure(state='disabled' if busy else 'normal')
        self.lookup_button.configure(state='disabled' if busy or not self.current else 'normal')
        self.language_combo.configure(state='disabled' if busy else 'readonly')
        for entry in self.name_entries + self.level_entries:
            entry.configure(state='disabled' if busy else 'normal')
        if busy:
            self.progress.start(12)
        else:
            self.progress.stop()

    def start_sources(self):
        self.log_reading = True
        watch_logs = self.log_watch.get()

        def worker():
            roster, shot, notice = None, None, 'Waiting for a game roster or screenshot.'
            try:
                roots = core.steam_roots()
                if watch_logs:
                    roster = self.log_watcher.poll(core.game_log_dirs(roots))
                    notice = self.log_watcher.notice
                    if roster and not is_recent(event_timestamp(roster.timestamp)):
                        roster = None
                        notice = STALE_NOTICE
                try:
                    shot = core.latest_screenshot(roots)
                    if not screenshot_is_recent(shot):
                        shot = None
                        notice = STALE_NOTICE
                except core.ToolError:
                    pass
            except Exception:
                logging.exception('Startup source discovery failed')
            self.events.put(('startup_sources', (roster, shot, notice)))
        threading.Thread(target=worker, daemon=True).start()

    def log_tick(self):
        if self.closed:
            return
        if self.log_watch.get() and not self.log_reading:
            self.log_reading = True

            def worker():
                try:
                    roster = self.log_watcher.poll(core.game_log_dirs(core.steam_roots()))
                    self.events.put(('log_roster', (roster, self.log_watcher.notice)))
                except Exception:
                    logging.exception('Game log watcher failed')
                    self.events.put(('log_roster', (None, 'Could not read game log; retrying.')))
            threading.Thread(target=worker, daemon=True).start()
        self.root.after(3000, self.log_tick)

    def accept_log_roster(self, roster):
        if not is_recent(event_timestamp(roster.timestamp)):
            if not self.busy and not self.current:
                self.status.set(STALE_NOTICE)
            return
        if roster.key == self.last_log_key:
            return
        if self.busy:
            self.pending_log_roster = roster
        else:
            self.process_log_roster(roster)

    def process_log_roster(self, roster):
        if not is_recent(event_timestamp(roster.timestamp)):
            if not self.current:
                self.status.set(STALE_NOTICE)
            return
        if roster.key == self.last_log_key:
            return
        self.last_log_key = roster.key
        data = roster.data()
        self.display_image(data)
        self.set_busy(True)
        self.status.set('Reading exact enemy IDs from game log…')
        allow_auto = self.auto.get()

        def worker():
            try:
                if allow_auto:
                    rows = query_players(data['names'], {}, data['log'],
                        lambda text: self.events.put(('status', text)), exact_players=data['row_players'],
                        on_results=lambda rows, done, total: self.events.put(('partial', (rows, done, total))))
                    paths = save_source_results(rows, data, self.output_dir)
                    self.events.put(('results', (rows, paths)))
                else:
                    self.events.put(('ready', None))
            except Exception as exc:
                logging.exception('Log roster lookup failed')
                self.events.put(('error', str(exc)))
        threading.Thread(target=worker, daemon=True).start()

    def load_latest(self, automatic=True, manual=False):
        if self.busy:
            return
        try:
            path = core.latest_screenshot(core.steam_roots())
            self.last_seen = (str(path), path.stat().st_mtime_ns)
            if automatic and not manual and not screenshot_is_recent(path):
                self.status.set(STALE_NOTICE)
                return
            self.load_image(path, automatic)
        except (core.ToolError, OSError) as exc:
            self.status.set(str(exc))

    def choose_image(self):
        path = filedialog.askopenfilename(parent=self.root, title='Choose a Broken Arrow player-card screenshot',
                                          filetypes=[('Screenshots', '*.jpg *.jpeg *.png'), ('All files', '*.*')])
        if path:
            self.load_image(Path(path), automatic=False)

    def load_image(self, path: Path, automatic=False):
        if self.busy:
            return
        self.set_busy(True)
        self.status.set('Enhancing white text and reading player names…')
        allow_auto = automatic and self.auto.get()
        language = self.ocr_language

        def worker():
            try:
                data = resolve_image(path, self.output_dir, language)
                self.events.put(('loaded', data))
                if allow_auto:
                    names = data['names']
                    levels = data.get('levels', [None] * len(names))
                    alternatives = data.get('alternatives', [[] for _ in names])
                    selected = [(name, level, aliases) for name, level, aliases in zip(names, levels, alternatives) if name]
                    rows = query_players([name for name, _, _ in selected], data['players'], data['log'],
                                         lambda text: self.events.put(('status', text)),
                                         [level for _, level, _ in selected], [aliases for _, _, aliases in selected],
                                         on_results=lambda rows, done, total: self.events.put(('partial', (rows, done, total))))
                    rows.extend(core.Result('', status='name_unreadable', note='OCR could not read this enemy card.')
                                for name in names if not name)
                    paths = core.save_results(rows, path, self.output_dir)
                    self.events.put(('results', (rows, paths)))
                else:
                    self.events.put(('ready', None))
            except Exception as exc:
                logging.exception('Screenshot processing failed')
                self.events.put(('error', str(exc)))
        threading.Thread(target=worker, daemon=True).start()

    def lookup_reviewed(self):
        if self.busy or not self.current:
            return
        if any(enabled.get() and level.get().strip() and core.parse_level(level.get()) is None
               for level, enabled in zip(self.level_values, self.name_enabled)):
            messagebox.showerror(APP_NAME, 'Levels must be whole numbers from 1 to 100, or blank if unreadable.', parent=self.root)
            return
        selected = [(value.get().strip(), core.parse_level(level.get()), aliases if value.get().strip() == original else [])
                    for value, level, enabled, original, aliases in zip(self.name_values, self.level_values, self.name_enabled,
                        self.current['names'], self.current.get('alternatives', [[] for _ in self.name_values])) if enabled.get()]
        names = [name for name, _, _ in selected]
        if not names or any(not name for name in names):
            messagebox.showerror(APP_NAME, 'Enter a name for every selected player, or uncheck that row.', parent=self.root)
            return
        current = self.current
        exact_players = None
        if current.get('source_kind') == 'log':
            exact_players = [player if value.get().strip() == original else None
                for value, enabled, original, player in zip(self.name_values, self.name_enabled,
                    current['names'], current['row_players']) if enabled.get()]
        self.set_busy(True)
        self.status.set('Looking up players…')

        def worker():
            try:
                rows = query_players(names, current['players'], current['log'],
                                     lambda text: self.events.put(('status', text)),
                                     [level for _, level, _ in selected], [aliases for _, _, aliases in selected],
                                     on_results=lambda rows, done, total: self.events.put(('partial', (rows, done, total))),
                                     **({'exact_players': exact_players} if exact_players is not None else {}))
                paths = save_source_results(rows, current, self.output_dir)
                self.events.put(('results', (rows, paths)))
            except Exception as exc:
                logging.exception('Player lookup failed')
                self.events.put(('error', str(exc)))
        threading.Thread(target=worker, daemon=True).start()

    def display_image(self, data):
        self.current = data
        self.results = []
        for item in self.tree.get_children():
            self.tree.delete(item)
        self.average.set('Average current Elo: waiting for confirmed players.')
        self.roster_retry_started = time.monotonic()
        self.roster_checked_at = time.monotonic()
        self.source.set(str(data['path']))
        self.context.set(f"Match {data.get('fight_id') or '—'} · Your team: {data.get('own_team')} · Log: {data.get('timestamp')}"
                         if data.get('source_kind') == 'log' else 'Screenshot · ' + data['path'].name)
        is_log = data.get('source_kind') == 'log'
        count = len(data.get('row_players', data['players']))
        self.image_button.configure(text='View source log' if is_log else 'View screenshot')
        self.enhanced_button.configure(state='disabled' if is_log else 'normal')
        self.evidence.set(f"Latest logged match {data['fight_id'] or '(no match ID)'} · log time {data['timestamp']} · "
                          f"your team: {data['own_team']} · 5 exact enemy IDs. No OCR required." if is_log else
                          f'{count}/5 player IDs verified using the time-matched local roster.' if count
                          else 'OCR-only names: review spelling and symbols. No matching local roster found.')
        self.photos.clear()
        for index in range(5):
            if is_log:
                self.previews[index].configure(image='', text='Verified from game log', width=30)
            else:
                preview = data['crops'][index].copy()
                preview.thumbnail((300, 64))
                photo = ImageTk.PhotoImage(preview)
                self.photos.append(photo)
                self.previews[index].configure(image=photo, text='', width=0)
            self.name_values[index].set(data['names'][index])
            level = data.get('levels', [None] * 5)[index]
            self.level_values[index].set(str(level) if level is not None else '')
            self.name_enabled[index].set(True)
            player = data['row_players'][index] if is_log else data['players'].get(core.normalized(data['names'][index]))
            note = f"Verified game ID: {player['id']}" if player else 'OCR name — verify before lookup'
            if data['raw'][index] != data['names'][index]:
                note += '  ·  corrected from OCR: ' + (data['raw'][index] or '(unreadable)')
            self.row_notes[index].configure(text=note)
        self.tabs.select(self.review_tab)

    def display_results(self, rows, paths, progress=None):
        self.results = rows
        for item in self.tree.get_children():
            self.tree.delete(item)
        for index, row in enumerate(rows):
            self.tree.insert('', 'end', iid=str(index), tags=('alternate',) if index % 2 else (), values=(row.queried_name, row.matched_name,
                f'{row.elo:.2f}' if row.elo is not None else '—',
                row.screenshot_level if row.screenshot_level is not None else '—',
                row.tracker_level if row.tracker_level is not None else '—', row.level_match, row.match_type, row.history_evidence,
                row.provider, {'current_elo': 'Current', 'historical_fallback': 'Historical',
                    'lookup_failed': 'Lookup failed', 'no_recorded_history': 'No history',
                    'name_unreadable': 'Unreadable'}.get(row.status, row.status.replace('_', ' '))))
        self.tabs.select(self.result_tab)
        if rows:
            self.tree.selection_set('0')
            self.select_result()
        successful = sum(row.elo is not None for row in rows)
        failures = sum(row.status == 'lookup_failed' for row in rows)
        confirmed = {row.player_id: row.elo for row in rows if row.player_id and row.elo is not None
                     and row.status == 'current_elo' and row.match_type == 'local roster ID'}
        self.average.set(f'Average current Elo: {sum(confirmed.values()) / len(confirmed):.2f} '
                         f'({len(confirmed)}/5 confirmed players)' if confirmed else
                         'Average current Elo: unavailable — no current ratings for confirmed IDs.')
        self.status.set(f'Loading players: {progress[0]}/{progress[1]} complete…' if progress else
                        f'{successful} rating result(s) · {failures} failed lookup(s) · Results saved')

    def select_result(self, _event=None):
        selection = self.tree.selection()
        if not selection:
            return
        row = self.results[int(selection[0])]
        self.details.configure(state='normal')
        self.details.delete('1.0', 'end')
        self.details.insert('1.0', f'Name: {row.queried_name} → {row.matched_name}\n'
                            f'Game ID: {row.player_id}    SteamID64: {row.steam_id}\n'
                            f'History: {row.history_evidence}    Provider: {row.provider}\n'
                            f'Level check: {row.screenshot_level} → {row.tracker_level} ({row.level_match})\n'
                            f'Data timestamp: {row.data_timestamp or "unavailable"}    Retrieved: {row.retrieved_at}\n'
                            f'{row.profile_url}\n{row.note}')
        self.details.configure(state='disabled')

    def open_profile(self, _event=None):
        selection = self.tree.selection()
        if selection:
            url = self.results[int(selection[0])].profile_url
            if url:
                webbrowser.open(url)

    def open_results(self):
        self.output_dir.mkdir(parents=True, exist_ok=True)
        os.startfile(str(self.output_dir))

    def open_image(self):
        if self.current:
            os.startfile(str(self.current['path']))

    def open_enhanced(self):
        if self.current:
            folder = self.output_dir / 'enhanced' / self.current['path'].stem
            if folder.exists():
                os.startfile(str(folder))

    def poll(self):
        if self.closed:
            return
        try:
            while True:
                kind, data = self.events.get_nowait()
                if kind == 'loaded':
                    self.display_image(data)
                elif kind == 'status':
                    self.status.set(data)
                elif kind == 'ready':
                    self.set_busy(False)
                    self.status.set('Names ready. Review Edit names, then choose Refresh ratings.')
                elif kind == 'results':
                    self.set_busy(False)
                    self.display_results(*data)
                elif kind == 'partial':
                    rows, done, total = data
                    self.display_results(rows, None, progress=(done, total))
                elif kind == 'error':
                    self.set_busy(False)
                    self.status.set('Could not process: ' + data)
                elif kind == 'clipboard':
                    self.clipboard_reading = False
                    if data is not None and self.clipboard_watch.get():
                        self.accept_clipboard(data)
                elif kind == 'clipboard_baseline':
                    self.clipboard_reading = False
                    capture, success = data
                    self.clipboard_initialized = success
                    if capture is not None:
                        self.last_clipboard_digest = capture.digest
                        self.save_settings()
                elif kind == 'clipboard_preview':
                    self.clipboard_reading = False
                    if data is not None:
                        self.accept_clipboard(data, force=True)
                    elif not self.busy:
                        self.status.set('Clipboard has no image between 64 × 64 and 40 megapixels. Copy an image, then use Use clipboard image.')
                elif kind == 'roster':
                    self.roster_reading = False
                    if data and self.current and data['path'] == self.current['path'] and not self.busy:
                        self.display_image(data)
                        if self.auto.get():
                            self.lookup_reviewed()
                elif kind == 'startup_sources':
                    self.log_reading = False
                    roster, shot, notice = data
                    if roster and not is_recent(event_timestamp(roster.timestamp)):
                        roster = None
                        notice = STALE_NOTICE
                    if shot and not screenshot_is_recent(shot):
                        shot = None
                        notice = STALE_NOTICE
                    if shot:
                        try:
                            self.last_seen = (str(shot), shot.stat().st_mtime_ns)
                        except OSError:
                            shot = None
                    if roster and self.log_watch.get():
                        self.accept_log_roster(roster)
                    elif not self.busy and self.current is None:
                        if shot:
                            self.load_image(shot, automatic=True)
                        else:
                            self.status.set(notice)
                elif kind == 'log_roster':
                    self.log_reading = False
                    roster, notice = data
                    if self.log_watch.get():
                        if roster:
                            self.accept_log_roster(roster)
                        elif notice and not self.current and not self.busy:
                            self.status.set(notice)
                        elif notice and self.current and self.current.get('source_kind') == 'log' and not self.busy:
                            self.status.set(notice + ' Previous logged match remains displayed with its timestamp.')
        except queue.Empty:
            pass
        if not self.busy and self.pending_log_roster is not None and self.log_watch.get():
            roster = self.pending_log_roster
            self.pending_log_roster = None
            self.process_log_roster(roster)
        if not self.busy and self.pending_clipboard is not None:
            capture = self.pending_clipboard
            self.pending_clipboard = None
            self.process_clipboard(capture)
        self.root.after(100, self.poll)

    def clipboard_tick(self):
        if self.closed:
            return
        if self.clipboard_watch.get() and not self.clipboard_reading:
            self.clipboard_reading = True
            previous = self.last_clipboard_digest
            baseline = not self.clipboard_initialized

            def worker():
                success = True
                try:
                    capture = read_clipboard_image(previous)
                except (OSError, RuntimeError):
                    # Windows may temporarily lock the clipboard during a copy.
                    capture = None
                    success = False
                except Exception:
                    logging.exception('Clipboard image read failed')
                    capture = None
                    success = False
                self.events.put(('clipboard_baseline', (capture, success)) if baseline else ('clipboard', capture))
            threading.Thread(target=worker, daemon=True).start()
        self.root.after(1500, self.clipboard_tick)

    def preview_current_clipboard(self):
        if self.clipboard_reading:
            return
        self.clipboard_reading = True

        def worker():
            try:
                capture = read_clipboard_image()
            except Exception:
                logging.exception('Could not preview clipboard image')
                capture = None
            self.events.put(('clipboard_preview', capture))
        threading.Thread(target=worker, daemon=True).start()

    def clipboard_shortcut(self, event):
        # Keep ordinary paste available in editable name/level fields.
        if isinstance(event.widget, (tk.Entry, ttk.Entry, tk.Text)):
            return
        self.preview_current_clipboard()
        return 'break'

    def accept_clipboard(self, capture, force=False):
        if not force and capture.digest == self.last_clipboard_digest:
            return
        self.last_clipboard_digest = capture.digest
        self.save_settings()
        self.show_clipboard_preview(capture)

    def show_clipboard_preview(self, capture):
        if self.clipboard_preview is None:
            window = tk.Toplevel(self.root)
            self.clipboard_preview = window
            window.title('Preview clipboard screenshot')
            window.geometry(f'{min(1050, self.root.winfo_screenwidth() - 80)}x{min(800, self.root.winfo_screenheight() - 100)}')
            window.minsize(400, 300)
            window.transient(self.root)
            window.protocol('WM_DELETE_WINDOW', self.discard_clipboard_preview)
            window.bind('<Escape>', lambda _event: self.discard_clipboard_preview())
            frame = ttk.Frame(window, padding=14)
            frame.pack(fill='both', expand=True)
            self.preview_caption = ttk.Label(frame, font=('Segoe UI', 11, 'bold'), wraplength=700)
            self.preview_caption.pack(anchor='w', pady=(0, 8))
            self.preview_image = tk.Canvas(frame, background='#20242b', highlightthickness=0, cursor='crosshair')
            self.preview_image.pack(fill='both', expand=True)
            self.preview_image.bind('<Configure>', lambda _event: self.render_clipboard_preview())
            self.preview_image.bind('<ButtonPress-1>', self.begin_preview_selection)
            self.preview_image.bind('<B1-Motion>', self.drag_preview_selection)
            self.preview_image.bind('<ButtonRelease-1>', self.end_preview_selection)
            ttk.Label(frame, text='Drag to select the complete game view, or process the whole image.', wraplength=650).pack(anchor='w', pady=10)
            actions = ttk.Frame(frame)
            actions.pack(fill='x')
            ttk.Button(actions, text='Process image', style='Accent.TButton', command=self.approve_clipboard_preview).pack(side='left')
            ttk.Button(actions, text='Discard', command=self.discard_clipboard_preview).pack(side='left', padx=8)
            ttk.Button(actions, text='Use whole image', command=self.reset_preview_selection).pack(side='left')
        self.preview_capture = capture
        if hasattr(self, 'preview_drag_start'):
            del self.preview_drag_start
        self.preview_selection = None
        self.render_clipboard_preview()
        self.clipboard_preview.lift()

    def render_clipboard_preview(self):
        if self.preview_capture is None:
            return
        image = self.preview_capture.image
        width, height = max(1, self.preview_image.winfo_width()), max(1, self.preview_image.winfo_height())
        scale = min(width / image.width, height / image.height)
        size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
        x, y = (width - size[0]) / 2, (height - size[1]) / 2
        self.preview_transform = (scale, x, y)
        self.preview_photo = ImageTk.PhotoImage(image.resize(size, Image.Resampling.LANCZOS))
        self.preview_image.delete('all')
        self.preview_image.create_image(x, y, image=self.preview_photo, anchor='nw')
        self.draw_preview_selection()

    def preview_point(self, event):
        scale, x, y = self.preview_transform
        image = self.preview_capture.image
        return (max(0, min(image.width, round((event.x - x) / scale))),
                max(0, min(image.height, round((event.y - y) / scale))))

    def begin_preview_selection(self, event):
        if self.preview_capture is not None:
            self.preview_drag_start = self.preview_point(event)
            self.preview_selection = None

    def drag_preview_selection(self, event):
        if self.preview_capture is None or not hasattr(self, 'preview_drag_start'):
            return
        x0, y0 = self.preview_drag_start
        x1, y1 = self.preview_point(event)
        self.preview_selection = (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
        self.draw_preview_selection()

    def end_preview_selection(self, event):
        self.drag_preview_selection(event)
        if hasattr(self, 'preview_drag_start'):
            del self.preview_drag_start
        if self.preview_selection:
            left, top, right, bottom = self.preview_selection
            if right - left < 2 or bottom - top < 2:
                self.preview_selection = None
        self.draw_preview_selection()

    def draw_preview_selection(self):
        if self.preview_capture is None:
            return
        image = self.preview_capture.image
        self.preview_image.delete('selection')
        caption = f'Clipboard image · {image.width} × {image.height}'
        if self.preview_selection:
            left, top, right, bottom = self.preview_selection
            scale, x, y = self.preview_transform
            self.preview_image.create_rectangle(x + left * scale, y + top * scale,
                x + right * scale, y + bottom * scale, outline='#52d5ff', width=2, tags='selection')
            caption += f' · Selected: {right - left} × {bottom - top}'
        self.preview_caption.configure(text=caption)

    def reset_preview_selection(self):
        self.preview_selection = None
        if hasattr(self, 'preview_drag_start'):
            del self.preview_drag_start
        self.draw_preview_selection()

    def discard_clipboard_preview(self):
        if self.clipboard_preview is not None:
            self.clipboard_preview.destroy()
        self.clipboard_preview = None
        self.preview_capture = None
        self.preview_photo = None
        self.preview_selection = None

    def approve_clipboard_preview(self):
        capture = self.preview_capture
        if capture is None:
            return
        if self.preview_selection:
            capture = capture_image(capture.image.crop(self.preview_selection), capture.captured_at)
        self.discard_clipboard_preview()
        if self.busy:
            # Only explicitly approved images can enter the processing queue.
            self.pending_clipboard = capture
            self.status.set('Approved clipboard screenshot queued until the current operation finishes.')
        else:
            self.process_clipboard(capture)

    def process_clipboard(self, capture):
        try:
            path = save_capture(capture, self.data_dir / 'captures')
            self.load_image(path, automatic=True)
        except OSError as exc:
            logging.exception('Could not save clipboard screenshot')
            self.status.set('Could not save clipboard screenshot: ' + str(exc))

    def watch_tick(self):
        if self.closed:
            return
        if self.watch.get() and not self.busy:
            try:
                path = core.latest_screenshot(core.steam_roots())
                signature = (str(path), path.stat().st_mtime_ns)
                if signature != self.last_seen and screenshot_is_recent(path):
                    if signature == self.watch_pending:
                        self.watch_pending = None
                        self.last_seen = signature
                        self.load_image(path, automatic=True)
                    else:
                        self.watch_pending = signature
            except (core.ToolError, OSError):
                pass
        self.retry_roster()
        self.root.after(3000, self.watch_tick)

    def retry_roster(self):
        now = time.monotonic()
        if (not self.current or self.current.get('source_kind') == 'log' or self.busy or self.roster_reading or len(self.current['players']) == 5
                or now - self.roster_checked_at < 10 or now - self.roster_retry_started > 180):
            return
        snapshot = self.current
        self.roster_checked_at = now
        self.roster_reading = True

        def worker():
            try:
                names, players, log = core.correlate_roster(snapshot['raw'], snapshot['path'],
                    core.game_log_dirs(core.steam_roots()), snapshot.get('alternatives'))
                updated = {**snapshot, 'names': names, 'players': players, 'log': log} if len(players) > len(snapshot['players']) else None
                self.events.put(('roster', updated))
            except Exception:
                logging.exception('Delayed roster check failed')
                self.events.put(('roster', None))
        threading.Thread(target=worker, daemon=True).start()

    def save_settings(self):
        if not self.log_watch.get():
            self.pending_log_roster = None
        try:
            self.settings_path.write_text(json.dumps({'watch_new': self.watch.get(), 'watch_clipboard': self.clipboard_watch.get(),
                                                      'watch_logs': self.log_watch.get(),
                                                      'last_clipboard_digest': self.last_clipboard_digest,
                                                      'ocr_language': self.ocr_language,
                                                      'auto_after_ocr': self.auto.get()}, indent=2), encoding='utf-8')
        except OSError:
            logging.exception('Could not save preferences')

    def change_language(self, _event=None):
        self.ocr_language = self.ocr_choices.get(self.ocr_display.get(), 'auto')
        self.save_settings()
        if self.current and self.current.get('source_kind') != 'log' and not self.busy:
            self.load_image(self.current['path'], automatic=True)

    def callback_error(self, exception, value, tb):
        logging.error('Window callback failed', exc_info=(exception, value, tb))
        self.set_busy(False)
        self.status.set('Unexpected error. Details are in ' + str(self.data_dir / 'app.log'))

    def close(self):
        self.save_settings()
        self.closed = True
        self.discard_clipboard_preview()
        for timer in self.root.tk.call('after', 'info'):
            self.root.after_cancel(timer)
        self.root.destroy()


def self_test(report_path: Path, live: bool = False):
    report = {'app': APP_NAME, 'packaged': bool(getattr(sys, 'frozen', False)), 'started': core.utc_now()}
    try:
        shot = core.latest_screenshot(core.steam_roots())
        data = resolve_image(shot, report_path.parent / 'self-test-results')
        report.update({'screenshot': str(shot), 'raw_ocr': data['raw'], 'names': data['names'],
                       'screenshot_levels': data['levels'],
                       'roster_confirmed': len(data['players']), 'ocr_binary': str(core.tesseract_binary())})
        root = tk.Tk()
        root.withdraw()
        ui = DesktopApp(root, report_path.parent / 'self-test-ui', startup=False)
        ui.display_image(data)
        rows = query_players(data['names'], data['players'], data['log'], lambda _text: None, data['levels'], data.get('alternatives')) if live else [
            core.Result(name, matched_name=name, elo=2000, status='test_fixture') for name in data['names']]
        report['live'] = live
        report['results'] = [asdict(row) for row in rows]
        paths = core.save_results(rows, shot, report_path.parent / 'self-test-results')
        ui.display_results(rows, paths)
        root.update_idletasks()
        report['window'] = {'name_fields': len(ui.name_values), 'result_rows': len(ui.tree.get_children()),
                            'requested_width': root.winfo_reqwidth(), 'requested_height': root.winfo_reqheight()}
        # Exercise the same image-receive path as the clipboard watcher without
        # replacing or clearing the user's actual Windows clipboard contents.
        from datetime import datetime
        shot_time = datetime.strptime(shot.stem[:14], '%Y%m%d%H%M%S')
        with Image.open(shot) as image:
            capture = ClipboardCapture(image.convert('RGB'), uuid4().hex, shot_time)
        ui.auto.set(False)
        ui.accept_clipboard(capture)
        if ui.preview_capture is not capture or ui.clipboard_preview is None:
            raise RuntimeError('Clipboard preview did not appear.')
        report['clipboard_preview'] = {'width': capture.image.width, 'height': capture.image.height}
        ui.approve_clipboard_preview()
        deadline = time.monotonic() + 60
        while ui.busy and time.monotonic() < deadline:
            root.update()
            time.sleep(0.01)
        if ui.busy or not ui.current or '_clipboard_' not in ui.current['path'].stem:
            raise RuntimeError('Clipboard image receive pipeline did not finish.')
        report['clipboard_capture'] = str(ui.current['path'])
        report['clipboard_resolved_names'] = ui.current['names']
        ui.close()
        if live and any(row.status == 'lookup_failed' for row in rows):
            raise RuntimeError('One or more live lookups failed')
        report['status'] = 'passed'
    except Exception as exc:
        report['status'] = 'failed'
        report['error'] = str(exc)
        logging.exception('Self test failed')
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    return 0 if report['status'] == 'passed' else 1


def log_self_test(report_path: Path, live: bool = False):
    report = {'app': APP_NAME, 'packaged': bool(getattr(sys, 'frozen', False)),
              'mode': 'game_log_only', 'started': core.utc_now(), 'live': live}
    ui = None
    try:
        watcher = LogRosterWatcher()
        roster = watcher.poll(core.game_log_dirs(core.steam_roots()))
        if roster is None:
            raise RuntimeError(watcher.notice)
        data = roster.data()
        root = tk.Tk()
        root.withdraw()
        ui = DesktopApp(root, report_path.parent / 'log-self-test-ui', startup=False)
        ui.display_image(data)
        rows = query_players(data['names'], {}, data['log'], lambda _: None,
                             exact_players=data['row_players']) if live else [
            core.Result(p['name'], player_id=str(p['id']), matched_name=p['name'],
                        elo=2000, status='current_elo', match_type='local roster ID') for p in roster.enemies]
        paths = save_source_results(rows, data, report_path.parent / 'log-self-test-results')
        ui.display_results(rows, paths)
        root.update_idletasks()
        report.update({'log': str(roster.path), 'timestamp': roster.timestamp, 'fight_id': roster.fight_id,
                       'local_player_id': roster.own_id, 'local_team': roster.own_team,
                       'names': data['names'], 'enemy_player_ids': [p['id'] for p in roster.enemies],
                       'result_rows': len(ui.tree.get_children()), 'average': ui.average.get(),
                       'window': {'requested_width': root.winfo_reqwidth(), 'requested_height': root.winfo_reqheight()},
                       'results': [asdict(row) for row in rows], 'export': str(paths[0])})
        if len(rows) != 5 or any(row.status == 'lookup_failed' for row in rows):
            raise RuntimeError('Game log lookup did not return five completed player results.')
        report['status'] = 'passed'
    except Exception as exc:
        report.update(status='failed', error=str(exc))
        logging.exception('Game log self test failed')
    finally:
        if ui:
            ui.close()
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    return 0 if report['status'] == 'passed' else 1


def main():
    parser = argparse.ArgumentParser(description=APP_NAME)
    parser.add_argument('--self-test', type=Path, metavar='REPORT_JSON')
    parser.add_argument('--self-test-logs', type=Path, metavar='REPORT_JSON', help='Test log-only enemy lookup without a screenshot')
    parser.add_argument('--live', action='store_true', help='Include public API calls in the self test')
    args = parser.parse_args()
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=DATA_DIR / 'app.log', encoding='utf-8', level=logging.INFO,
                        format='%(asctime)s %(levelname)s %(message)s')
    if args.self_test:
        return self_test(args.self_test.resolve(), args.live)
    if args.self_test_logs:
        return log_self_test(args.self_test_logs.resolve(), args.live)
    root = tk.Tk()
    DesktopApp(root)
    root.mainloop()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
