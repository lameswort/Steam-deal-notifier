"""Install Customtkinter and pillow before running"""

import json
import os
from pathlib import Path
from io import BytesIO
from concurrent.futures import ThreadPoolExecutor
from PIL import Image
from tkinter import messagebox
from queue import Empty, Queue
from threading import Thread
from urllib.parse import urlencode
from urllib.request import urlopen

import customtkinter as ctk

BG = "#101826"
PANEL = "#172437"
ROW = "#203149"
BLUE = "#2468c9"
MUTED = "#a8b9ce"
ROW_HEIGHT = 82
DATA_DIR = Path.home() / ".steam_deal_notifier"
TRACK_FILE = DATA_DIR / "tracked_games.json"
COUNTRY = "ca"  # Canadian Steam storefront; change if needed.


def save_tracked(games):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    temp = TRACK_FILE.with_suffix(".tmp")
    temp.write_text(json.dumps(games, indent=4, ensure_ascii=False), encoding="utf-8")
    os.replace(temp, TRACK_FILE)


def load_tracked():
    if not TRACK_FILE.exists():
        return {}
    data = json.loads(TRACK_FILE.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not all(isinstance(v, str) for v in data.values()):
        raise ValueError("Invalid tracked games file")
    return {int(k): v for k, v in data.items()}


def fetch_details(app_id):
    price = "Price unavailable"
    art = None
    header = f"https://cdn.akamai.steamstatic.com/steam/apps/{app_id}/header.jpg"
    try:
        url = "https://store.steampowered.com/api/appdetails?" + urlencode(
            {"appids": app_id, "cc": COUNTRY, "l": "english"})
        with urlopen(url, timeout=12) as response:
            entry = json.load(response)[str(app_id)]
        if entry.get("success"):
            data = entry["data"]
            header = data.get("header_image") or header
            overview = data.get("price_overview")
            if overview:
                price = overview.get("final_formatted") or f'{overview["final"]/100:.2f}'
                price += " " + overview.get("currency", "")
                if overview.get("discount_percent", 0):
                    original = overview.get("initial_formatted") or f'{overview["initial"]/100:.2f}'
                    price += f' (-{overview["discount_percent"]}%, was {original})'
            elif data.get("is_free"):
                price = "Free to play"
    except (OSError, ValueError, KeyError, TypeError):
        pass
    try:
        with urlopen(header, timeout=12) as response:
            with Image.open(BytesIO(response.read())) as image:
                art = image.convert("RGB").resize((240, 112))
    except (OSError, ValueError):
        pass
    return price, art


def load_steam_catalog(api_key):
    endpoint = "https://api.steampowered.com/IStoreService/GetAppList/v1/"
    games = {}
    cursor = 0
    while True:
        params = {"include_games": True, "max_results": 50000, "last_appid": cursor}
        query = urlencode({"key": api_key, "input_json": json.dumps(params)})
        with urlopen(endpoint + "?" + query, timeout=20) as response:
            page = json.load(response)["response"]
        for app in page["apps"]:
            if app["name"].strip():
                games[app["appid"]] = app["name"]
        if not page.get("have_more_results"):
            return tuple(games.items())
        next_cursor = page["last_appid"]
        if next_cursor <= cursor:
            raise ValueError("Steam returned an error, sorry!")
        cursor = next_cursor


def find_games(query, catalog):
    query = query.strip().casefold()
    if not query:
        return []
    return [game for game in catalog if query in game[1].casefold()]


class SteamDealNotifier(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("Steam Deal Notifier")
        self.geometry("1000x800")
        self.minsize(760, 700)
        self.configure(fg_color=BG)
        self.tracked = {}
        self.save_blocked = False
        try:
            self.tracked = load_tracked()
        except (OSError, ValueError, TypeError):
            self.save_blocked = True
            messagebox.showerror("Save file", "Could not read tracked games. The original file will not be overwritten.")
        self.details = {}
        self.pending = set()
        self.detail_updates = Queue()
        self.detail_pool = ThreadPoolExecutor(max_workers=2)
        self.protocol("WM_DELETE_WINDOW", self.close_app)
        self.results_window = None
        self.api_key = os.getenv("STEAM_API_KEY", "").strip()
        self.catalog = None
        self.catalog_updates = Queue()
        self.catalog_loading = False

        main = ctk.CTkFrame(self, fg_color="transparent")
        main.pack(fill="both", expand=True, padx=34, pady=24)
        self.label(main, "Steam Deal Notifier", 34, bold=True).pack(anchor="w")
        self.label(main, "Steam catalog • Saved tracking • Canadian storefront (CAD)", 14,
                   color=MUTED).pack(anchor="w", pady=(3, 20))

        settings = ctk.CTkFrame(main, fg_color="transparent")
        settings.pack(fill="x", pady=(0, 10))
        self.key_entry = ctk.CTkEntry(settings, show="*", placeholder_text="Enter Steam API key")
        self.key_entry.pack(side="left", fill="x", expand=True, padx=(0, 10))
        if self.api_key:
            self.key_entry.insert(0, self.api_key)
        self.button(settings, "Apply API key", self.apply_key).pack(side="right")
        self.button(settings, "Refresh prices", self.refresh_prices).pack(side="right", padx=8)
        search = ctk.CTkFrame(main, fg_color="transparent")
        search.pack(fill="x")
        self.query = ctk.CTkEntry(search, height=44, corner_radius=12,
                                  placeholder_text="Search by game title")
        self.query.pack(side="left", fill="x", expand=True, padx=(0, 10))
        self.query.bind("<Return>", self.open_results)
        self.button(search, "Search", self.open_results).pack(side="right")
        self.search_message = self.label(main, "", 13, color=MUTED)
        self.search_message.pack(anchor="w", pady=(3, 8))

        section = ctk.CTkFrame(main, fg_color=PANEL, corner_radius=16)
        section.pack(fill="both", expand=True)
        heading = ctk.CTkFrame(section, fg_color="transparent")
        heading.pack(fill="x", padx=18, pady=(14, 7))
        self.label(heading, "Tracked Games", 23, bold=True).pack(side="left")
        self.count = self.label(heading, "", 14, color=MUTED)
        self.count.pack(side="right")
        self.tracked_list = ctk.CTkScrollableFrame(
            section, height=5 * (ROW_HEIGHT + 6), fg_color=PANEL,
            scrollbar_button_color="#526b89", scrollbar_button_hover_color="#7997b9",
        )
        self.tracked_list.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self.refresh_tracked()
        self.after(150, self.check_details)

    @staticmethod
    def label(parent, text, size, bold=False, color="#edf4ff"):
        return ctk.CTkLabel(parent, text=text, text_color=color,
                            font=ctk.CTkFont(size=size, weight="bold" if bold else "normal"))

    @staticmethod
    def button(parent, text, command, color=BLUE):
        return ctk.CTkButton(parent, text=text, command=command, fg_color=color,
                             corner_radius=12, height=36, width=96)

    def game_row(self, parent, app_id, title, action, command, color=BLUE, enabled=True):
        row = ctk.CTkFrame(parent, fg_color=ROW, corner_radius=10, height=ROW_HEIGHT)
        row.pack(fill="x", pady=(0, 6), padx=(2, 6))
        row.pack_propagate(False)
        button = self.button(row, action, command, color)
        button.pack(side="right", padx=12)
        if not enabled:
            button.configure(state="disabled")
        price, art = self.details.get(app_id, ("Loading price…", None))
        if art is not None:
            picture = ctk.CTkImage(light_image=art, dark_image=art, size=(120, 56))
            ctk.CTkLabel(row, text="", image=picture).pack(side="left", padx=8)
        else:
            self.label(row, "No art", 12, color=MUTED).pack(side="left", padx=8)
        info = ctk.CTkFrame(row, fg_color="transparent")
        info.pack(side="left", fill="both", expand=True, padx=8, pady=8)
        self.label(info, title, 15, bold=True).pack(anchor="w")
        self.label(info, price, 13, color=MUTED).pack(anchor="w")
        if app_id not in self.details and app_id not in self.pending:
            self.pending.add(app_id)
            self.detail_pool.submit(self.fetch_game, app_id)

    def fetch_game(self, app_id):
        self.detail_updates.put((app_id, fetch_details(app_id)))

    def check_details(self):
        changed = False
        while True:
            try:
                app_id, details = self.detail_updates.get_nowait()
            except Empty:
                break
            self.pending.discard(app_id)
            self.details[app_id] = details
            changed = True
        if changed:
            self.refresh_tracked()
            self.refresh_results()
        self.after(350, self.check_details)

    def refresh_prices(self):
        self.details.clear()
        self.refresh_tracked()
        self.refresh_results()

    def apply_key(self):
        if self.catalog_loading:
            self.search_message.configure(text="Wait for the current catalog request to finish.")
            return
        key = self.key_entry.get().strip()
        if key != self.api_key:
            self.catalog = None
        self.api_key = key
        self.search_message.configure(text="API key applied for this session." if key else "API key cleared.")

    def persist(self):
        if self.save_blocked:
            messagebox.showerror("Save file", "Saving is disabled until the unreadable file is repaired or moved.")
            return False
        try:
            save_tracked(self.tracked)
            return True
        except OSError:
            messagebox.showerror("Save file", "Could not save tracked games. Check file permissions.")
            return False

    def close_app(self):
        self.detail_pool.shutdown(wait=False, cancel_futures=True)
        self.destroy()

    def refresh_tracked(self):
        self.count.configure(text=f"{len(self.tracked)} tracked")
        for child in self.tracked_list.winfo_children():
            child.destroy()
        for app_id, title in self.tracked.items():
            self.game_row(self.tracked_list, app_id, title, "Remove",
                          lambda app_id=app_id: self.remove_game(app_id), "#3b4c66")
        if not self.tracked:
            self.label(self.tracked_list, "Search for a game to begin.",
                       15, color=MUTED).pack(pady=22)

    def fetch_catalog(self):
        try:
            self.catalog_updates.put(load_steam_catalog(self.api_key))
        except (OSError, ValueError, KeyError, TypeError):
            self.catalog_updates.put(None)

    def check_catalog(self):
        try:
            self.catalog = self.catalog_updates.get_nowait()
        except Empty:
            self.after(100, self.check_catalog)
            return

        self.catalog_loading = False
        if self.catalog is None:
            self.search_message.configure(
                text="Could not load Steam catalog. Check API key or connection."
            )
        else:
            self.search_message.configure(text="")
            self.open_results()

    def open_results(self, event=None):
        query = self.query.get().strip()
        if not query:
            self.search_message.configure(text="Enter a game title to search.")
            return
        if not self.api_key:
            self.search_message.configure(text="Enter your Steam API key and click Apply API key.")
            return
        if self.catalog is None:
            if not self.catalog_loading:
                self.catalog_loading = True
                self.search_message.configure(text="Loading the Steam game catalog…")
                Thread(target=self.fetch_catalog, daemon=True).start()
                self.after(100, self.check_catalog)
            return
        self.search_message.configure(text="")
        self.matches = find_games(query, self.catalog)[:100]
        if self.results_window is None or not self.results_window.winfo_exists():
            self.results_window = ctk.CTkToplevel(self)
            self.results_window.title("Search Results")
            self.results_window.geometry("850x540")
            self.results_window.minsize(680, 300)
            self.results_window.configure(fg_color=BG)
            self.results_window.transient(self)
            self.results_heading = self.label(self.results_window, "", 21, bold=True)
            self.results_heading.pack(anchor="w", padx=20, pady=(14, 8))
            self.results_list = ctk.CTkScrollableFrame(self.results_window, fg_color=PANEL)
            self.results_list.pack(fill="both", expand=True, padx=16, pady=(0, 16))
        count = "first 100" if len(self.matches) == 100 else str(len(self.matches))
        self.results_heading.configure(text=f"Search results ({count})")
        self.refresh_results()
        self.results_window.lift()
        self.results_window.focus_set()

    def refresh_results(self):
        if self.results_window is None or not self.results_window.winfo_exists():
            return
        for child in self.results_list.winfo_children():
            child.destroy()
        for app_id, title in self.matches:
            tracked = app_id in self.tracked
            self.game_row(self.results_list, app_id, title, "Tracked" if tracked else "Track",
                          lambda app_id=app_id, title=title: self.add_game(app_id, title),
                          enabled=not tracked)
        if not self.matches:
            self.label(self.results_list, "No matching games in the catalog.",
                       15, color=MUTED).pack(pady=22)

    def add_game(self, app_id, title):
        if app_id in self.tracked:
            return
        self.tracked[app_id] = title
        if not self.persist():
            self.tracked.pop(app_id, None)
        self.refresh_tracked()
        self.refresh_results()

    def remove_game(self, app_id):
        previous = self.tracked.copy()
        self.tracked.pop(app_id, None)
        if not self.persist():
            self.tracked = previous
        self.refresh_tracked()
        self.refresh_results()


if __name__ == "__main__":
    ctk.set_appearance_mode("dark")
    SteamDealNotifier().mainloop()
