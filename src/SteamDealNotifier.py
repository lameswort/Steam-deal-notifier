import json
import re
import sys
import webbrowser
import secrets
import time
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlsplit, parse_qs
from datetime import datetime, timedelta, timezone
from urllib.request import Request
from urllib.error import HTTPError, URLError
from functools import lru_cache
from itertools import islice
from html.parser import HTMLParser
import os
from pathlib import Path
from io import BytesIO
from concurrent.futures import ThreadPoolExecutor
from PIL import Image
from tkinter import messagebox, TclError
from queue import Empty, Queue
from threading import Thread
from urllib.parse import urlencode
from urllib.request import urlopen

import customtkinter as ctk

def resource_path(relative_path):
    base_path = getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)
    return str(Path(base_path) / relative_path)

BG = "#101826"
PANEL = "#172437"
ROW = "#203149"
BLUE = "#2468c9"
MUTED = "#a8b9ce"
ROW_HEIGHT = 100
DATA_DIR = Path.home() / ".steam_deal_notifier"
DIRECT_GAMES_FILE = DATA_DIR / "direct_games.json"
WISHLIST_FILE = DATA_DIR / "wishlist.json"
COUNTRY = "ca"                                                


STEAM_OPENID = "https://steamcommunity.com/openid/login"
OPENID_NS = "http://specs.openid.net/auth/2.0"


def verify_steam_login(fields, return_to):
    required = {"openid.op_endpoint", "openid.return_to", "openid.response_nonce",
                "openid.assoc_handle", "openid.claimed_id", "openid.identity"}
    signed = {"openid." + name for name in fields.get("openid.signed", "").split(",")}
    if (fields.get("openid.mode") != "id_res" or
            fields.get("openid.ns") != OPENID_NS or
            fields.get("openid.op_endpoint") != STEAM_OPENID or
            fields.get("openid.return_to") != return_to or
            not required <= signed or not required <= fields.keys() or
            fields.get("openid.identity") != fields.get("openid.claimed_id")):
        raise ValueError("Invalid Steam assertion")
    match = re.fullmatch(r"https://steamcommunity\.com/openid/id/([0-9]{17})", fields["openid.claimed_id"])
    if not match:
        raise ValueError("Invalid Steam identity")
    payload = {k: v for k, v in fields.items() if k.startswith("openid.")}
    payload["openid.mode"] = "check_authentication"
    with urlopen(Request(STEAM_OPENID, data=urlencode(payload).encode()), timeout=15) as response:
        result = dict(line.split(":", 1) for line in response.read().decode().splitlines() if ":" in line)
    if result.get("is_valid") != "true":
        raise ValueError("Steam rejected authentication")
    return match.group(1)


def steam_sign_in():
    state = secrets.token_urlsafe(32)
    outcome = []
    class Callback(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass
        def do_GET(self):
            parsed = urlsplit(self.path)
            params = parse_qs(parsed.query, keep_blank_values=True)
            if parsed.path != "/steam-login" or params.get("state") != [state]:
                self.send_error(404)
                return
            try:
                if any(len(v) != 1 for v in params.values()):
                    raise ValueError("Duplicate callback parameters")
                identity = verify_steam_login({k: v[0] for k, v in params.items()}, return_to)
                outcome.append(identity)
                message = "Steam sign-in verified. Return to Steam Deal Notifier."
            except Exception:
                outcome.append(None)
                message = "Steam sign-in failed or was cancelled. Return to the application."
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(message.encode())
    with HTTPServer(("127.0.0.1", 0), Callback) as server:
        realm = f"http://127.0.0.1:{server.server_port}/"
        return_to = realm + "steam-login?state=" + state
        server.timeout = 0.5
        query = {"openid.ns": OPENID_NS, "openid.mode": "checkid_setup",
                 "openid.return_to": return_to, "openid.realm": realm,
                 "openid.identity": OPENID_NS + "/identifier_select",
                 "openid.claimed_id": OPENID_NS + "/identifier_select"}
        if not webbrowser.open(STEAM_OPENID + "?" + urlencode(query)):
            raise RuntimeError("Could not open browser")
        deadline = time.monotonic() + 180
        while not outcome and time.monotonic() < deadline:
            server.handle_request()
    if not outcome or not outcome[0]:
        raise ValueError("Steam sign-in failed, cancelled or timed out")
    return outcome[0]


def fetch_details(app_id):
    title = None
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
            title = data.get("name")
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
    return price, art, overview if "overview" in locals() else None, title


PAGE_SIZE = 25

class SearchRows(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows = []
        self.app = None
        self.title = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a":
            self.app = attrs.get("data-ds-appid")
        if tag == "span" and self.app and "title" in attrs.get("class", "").split():
            self.title = []

    def handle_data(self, data):
        if self.title is not None:
            self.title.append(data)

    def handle_endtag(self, tag):
        if tag == "span" and self.title is not None:
            if self.app and self.app.isdigit():
                self.rows.append((int(self.app), "".join(self.title).strip()))
            self.title = None
        if tag == "a":
            self.app = None


def search_steam_page(query, page):
    params = {"term": query, "start": page * PAGE_SIZE, "count": PAGE_SIZE,
              "infinite": 1, "category1": 998, "cc": COUNTRY, "l": "english"}
    url = "https://store.steampowered.com/search/results/?" + urlencode(params)
    with urlopen(Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=20) as response:
        result = json.load(response)
    if not result.get("success"):
        raise ValueError("Steam search failed")
    parser = SearchRows()
    parser.feed(result["results_html"])
    total = int(result["total_count"])
    if total > page * PAGE_SIZE and not parser.rows:
        raise ValueError("Steam search returned no readable game rows")
    return parser.rows[:PAGE_SIZE], total


def read_json(name):
    try:
        value = json.loads((DATA_DIR / name).read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def write_json(name, value):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    path = DATA_DIR / name
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, indent=2), encoding="utf-8")
    os.replace(temp, path)


def api_json(url, params=None, key=None, body=None):
    if params:
        url += "?" + urlencode(params)
    headers = {"User-Agent": "SteamDealNotifier/2.0"}
    if key:
        headers["ITAD-API-Key"] = key
    if body is not None:
        headers["Content-Type"] = "application/json"
    with urlopen(Request(url, headers=headers, data=None if body is None else json.dumps(body).encode()), timeout=15) as response:
        return json.load(response)


def history_request(path, params, key, body=None):
    try:
        return api_json("https://api.isthereanydeal.com" + path, params, key, body)
    except HTTPError as exc:
        hints = {400: "Invalid request", 401: "Invalid or missing ITAD API key",
                 403: "API access denied", 404: "Endpoint or game not found",
                 429: "Rate limit reached; try again later"}
        raise ValueError(f"{path}: HTTP {exc.code} — {hints.get(exc.code, 'Server error')}") from None
    except (URLError, TimeoutError, OSError):
        raise ValueError(f"{path}: Connection failed or timed out") from None
    except ValueError:
        raise ValueError(f"{path}: Invalid JSON response") from None


def fetch_history(app_id, key):
    lookup = history_request("/games/lookup/v1", {"appid": app_id}, key)
    if not lookup.get("found"):
        raise ValueError("Game not found in IsThereAnyDeal")
    gid = lookup["game"]["id"]
    since = (datetime.now(timezone.utc) - timedelta(days=365)).strftime("%Y-%m-%dT%H:%M:%SZ")
    events = history_request("/games/history/v2", {"id": gid, "country": "CA", "shops": "61", "since": since}, key)
    points = []
    for event in events:
        if event["shop"]["id"] != 61:
            continue
        deal = event.get("deal")
        price = deal.get("price") if deal else None
        if price and price["currency"] != "CAD":
            continue
        points.append((datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00")), price["amount"] if price else None))
    points.sort(key=lambda x: x[0])
    low, warning = None, None
    try:
        lows = history_request("/games/historylow/v1", {"country": "CA"}, key, [gid])
        low = next((x.get("low") for x in lows if x["id"] == gid), None)
    except (ValueError, KeyError, TypeError) as exc:
        warning = str(exc)
    return {"points": points, "low": low, "warning": warning, "url": "https://isthereanydeal.com/"}


def deal_rating(overview, history):
    prices = [v for _, v in history["points"] if v is not None]
    if not prices or overview.get("currency") != "CAD":
        return "History unavailable"
    current = overview["final"] / 100
    if current <= min(prices) + 0.005:
        return "At or below 1-year Steam low"
    if current <= min(prices) * 1.10:
        return "Near 1-year Steam low"
    return "Above 1-year Steam low"


def play_sound():
    import pygame
    if not pygame.mixer.get_init():
        pygame.mixer.init()
    path = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / "notisound.mp3"
    pygame.mixer.music.load(str(path))
    pygame.mixer.music.play()


class SteamDealNotifier(ctk.CTk):
    def __init__(self):
        super().__init__()
        try:
            icon_path = Path(resource_path("sdn.ico"))
            if icon_path.is_file():
                self.iconbitmap(str(icon_path))
        except (OSError, TclError):
            pass  # Use the default window icon if the custom icon is unavailable.
        self.title("Steam Deal Notifier")
        self.geometry("1000x800")
        self.minsize(1000, 700)
        self.configure(fg_color=BG)
        self.save_blocked = False
        self.wishlist_blocked = False
        self.direct = {}
        self.wishlist = {}
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            for attr, path in (("direct", DIRECT_GAMES_FILE), ("wishlist", WISHLIST_FILE)):
                if not path.exists():
                    path.write_text("{}", encoding="utf-8")
                data = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(data, dict) or not all(isinstance(v, str) for v in data.values()):
                    raise ValueError(f"Invalid {path.name}")
                setattr(self, attr, {int(k): v for k, v in data.items()})
        except (OSError, ValueError, TypeError):
            self.save_blocked = self.wishlist_blocked = True
            messagebox.showerror("Save file", "Could not read saved lists; saving disabled.")
        self.tracked = self.direct
        self.tab = "wishlist"
        self.page = self.search_page = 0
        self.matches = []
        self.search_total = 0
        self.search_generation = 0
        self.search_term = ""
        self.search_busy = False
        self.jobs = {}
        self.details = {}
        self.pending = set()
        self.detail_updates = Queue()
        self.detail_pool = ThreadPoolExecutor(max_workers=2)
        self.protocol("WM_DELETE_WINDOW", self.close_app)
        self.results_window = None
        self.api_key = os.getenv("STEAM_API_KEY", "").strip()
        self.itad_key = os.getenv("ITAD_API_KEY", "").strip()
        self.targets = read_json("targets.json")
        self.alerted = read_json("alerts.json")
        self.sound_enabled = ctk.BooleanVar(value=True)
        self.extra_updates = Queue()
        self.steam_id = None
        self.login_generation = 0
        self.login_pending = False
        self.wishlist_pending = False
        self.history_cache = {}
        self.history_pending = set()
        self.catalog_updates = Queue()

        main = ctk.CTkFrame(self, fg_color="transparent")
        main.pack(fill="both", expand=True, padx=34, pady=24)
        self.label(main, "Steam Deal Notifier", 34, bold=True).pack(anchor="w")
        self.label(main, "Steam catalog • Saved tracking • Canadian storefront (CAD)", 14,
                   color=MUTED).pack(anchor="w", pady=(3, 20))

        nav = ctk.CTkFrame(main, fg_color="transparent")
        nav.pack(fill="x", pady=(0, 8))
        self.tabs = {}
        for key, label in (("wishlist", "Wishlist"), ("direct", "Directly Added Games")):
            btn = self.button(nav, label, lambda k=key: self.switch_tab(k))
            btn.pack(side="left", fill="x", expand=True, padx=4)
            self.tabs[key] = btn
        controls = ctk.CTkFrame(main, fg_color="transparent")
        controls.pack(fill="x")
        self.button(controls, "ENTER API KEYS", self.open_keys).pack(side="left", padx=4)
        self.account = ctk.CTkFrame(controls, fg_color="transparent")
        self.button(self.account, "Login to Steam", self.sign_in).pack(side="left", padx=4)
        self.button(self.account, "Sign out", self.sign_out).pack(side="left", padx=4)
        self.wishlist_button = self.button(self.account, "Refresh Wishlist", self.import_wishlist)
        self.wishlist_button.pack(side="left", padx=4)
        self.account_status = self.label(self.account, "Not signed in", 13, color=MUTED)
        self.account_status.pack(side="left", padx=4)
        self.search_button = self.button(controls, "Search For Games", self.open_search)
        self.button(controls, "Refresh prices", self.refresh_prices).pack(side="right", padx=4)
        self.search_message = self.label(main, "", 13, color=MUTED)
        self.search_message.pack(anchor="w", pady=(3, 8))
        self.keys_window = None

        section = ctk.CTkFrame(main, fg_color=PANEL, corner_radius=16)
        section.pack(fill="both", expand=True)
        heading = ctk.CTkFrame(section, fg_color="transparent")
        heading.pack(fill="x", padx=18, pady=(14, 7))
        self.list_title = self.label(heading, "Wishlist", 23, bold=True)
        self.list_title.pack(side="left")
        self.count = self.label(heading, "", 14, color=MUTED)
        self.count.pack(side="right")
        self.tracked_list = ctk.CTkScrollableFrame(
            section, height=5 * (ROW_HEIGHT + 6), fg_color=PANEL,
            scrollbar_button_color="#526b89", scrollbar_button_hover_color="#7997b9",
        )
        self.pager = ctk.CTkFrame(section, fg_color="transparent")
        self.pager.pack(side="bottom", pady=(4, 12))
        self.tracked_list.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self.switch_tab("wishlist")
        self.after(150, self.check_details)
        self.after(250, self.check_extra)
        self.after(300000, self.auto_refresh)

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
        if action in ("Remove", "Wishlist"):
            for label, callback in [("Store", lambda: webbrowser.open(f"https://store.steampowered.com/app/{app_id}/")), ("Target", lambda: self.set_target(app_id)), ("History", lambda: self.show_history(app_id, title))]:
                ctk.CTkButton(row, text=label, width=58, command=callback).pack(side="right", padx=3)
        price, art, overview, fetched_title = self.details.get(app_id, ("Loading price…", None, None, None))
        title = fetched_title or title
        if art is not None:
            picture = ctk.CTkImage(light_image=art, dark_image=art, size=(120, 56))
            art_label = ctk.CTkLabel(row, text="", image=picture)
            art_label.pack(side="left", padx=8)
        else:
            art_label = self.label(row, "No art", 12, color=MUTED)
            art_label.pack(side="left", padx=8)
        info = ctk.CTkFrame(row, fg_color="transparent")
        info.pack(side="left", fill="both", expand=True, padx=8, pady=8)
        title_label = self.label(info, title, 15, bold=True)
        title_label.pack(anchor="w")
        price_label = self.label(info, price, 13, color=MUTED)
        price_label.pack(anchor="w")
        row.detail_widgets = (app_id, art_label, title_label, price_label)
        if action in ("Remove", "Wishlist"):
            target = self.targets.get(str(app_id))
            history = self.history_cache.get(app_id)
            summary = (f"Target: ${target:.2f} CAD" if isinstance(target, (int, float)) else "No target")
            if history and overview:
                summary += " • " + deal_rating(overview, history)
            self.label(info, summary, 11, color=MUTED).pack(anchor="w")
        if app_id in self.visible_ids() and app_id not in self.details and app_id not in self.pending:
            self.pending.add(app_id)
            self.jobs[app_id] = self.detail_pool.submit(self.fetch_game, app_id)

    def fetch_game(self, app_id):
        self.detail_updates.put((app_id, fetch_details(app_id)))

    def check_details(self):
        while True:
            try:
                app_id, details = self.detail_updates.get_nowait()
            except Empty:
                break
            self.pending.discard(app_id)
            self.jobs.pop(app_id, None)
            if app_id not in self.visible_ids():
                continue
            self.details[app_id] = details
            if app_id in self.direct or app_id in self.wishlist:
                self.check_sale(app_id, details[2])
            self.update_detail_rows(app_id, details)
        
        self.after(350, self.check_details)

    def update_detail_rows(self, app_id, details):
        price, art, _, title = details
        frames = [self.tracked_list]
        if self.results_window is not None and self.results_window.winfo_exists():
            frames.append(self.results_list)
        for frame in frames:
            for row in frame.winfo_children():
                widgets = getattr(row, "detail_widgets", None)
                if not widgets or widgets[0] != app_id:
                    continue
                _, image_label, title_label, price_label = widgets
                if title:
                    title_label.configure(text=title)
                price_label.configure(text=price)
                if art is not None:
                    image_label.configure(text="", image=ctk.CTkImage(light_image=art, dark_image=art, size=(120, 56)))

    def refresh_prices(self):
        self.details.clear()
        self.refresh_tracked()
        self.refresh_results()

    def apply_key(self):
        key = self.key_entry.get().strip()
        self.api_key = key
        self.search_message.configure(text="API key applied for this session." if key else "API key cleared.")
        self.update_key_status()

    def persist(self):
        if self.save_blocked:
            messagebox.showerror("Save file", "Saving is disabled until the unreadable file is repaired or moved.")
            return False
        try:
            write_json(DIRECT_GAMES_FILE.name, self.direct)
            return True
        except OSError:
            messagebox.showerror("Save file", "Could not save tracked games. Check file permissions.")
            return False

    def apply_itad(self):
        self.itad_key = self.itad_entry.get().strip()
        self.history_cache.clear()
        self.search_message.configure(text="History key applied for this session." if self.itad_key else "History key cleared.")
        self.update_key_status()

    def auto_refresh(self):
        self.refresh_prices()
        self.after(300000, self.auto_refresh)

    def set_target(self, app_id):
        value = ctk.CTkInputDialog(text="Target price in CAD (blank to clear):", title="Target price").get_input()
        if value is None:
            return
        try:
            import math
            if value.strip():
                amount = float(value)
                if not math.isfinite(amount) or amount < 0:
                    raise ValueError()
                self.targets[str(app_id)] = amount
            else:
                self.targets.pop(str(app_id), None)
            write_json("targets.json", self.targets)
        except (ValueError, OSError):
            messagebox.showerror("Target", "Enter a valid non-negative price and check file permissions.")
            return
        if app_id in self.details:
            self.check_sale(app_id, self.details[app_id][2])
        self.refresh_tracked()

    def check_sale(self, app_id, overview):
        if not overview or overview.get("currency") != "CAD":
            return
        key = str(app_id)
        cut = overview.get("discount_percent", 0)
        amount = overview["final"] / 100
        target = self.targets.get(key)
        qualifies = cut > 0 and (target is None or amount <= target)
        signature = [overview["final"], cut]
        if not qualifies:
            if key in self.alerted:
                self.alerted.pop(key)
                self.save_alerts()
            return
        if self.alerted.get(key) == signature:
            return
        self.alerted[key] = signature
        self.save_alerts()
        if self.itad_key:
            self.request_history(app_id, "alert", (amount, cut))
        else:
            self.notify_sale(app_id, amount, cut)

    def save_alerts(self):
        try:
            write_json("alerts.json", self.alerted)
        except OSError:
            self.search_message.configure(text="Could not save notification history.")

    def notify_sale(self, app_id, amount, cut):
        if app_id not in self.direct and app_id not in self.wishlist:
            return
        title = self.direct.get(app_id, self.wishlist.get(app_id))
        if app_id in self.details:
            title = self.details[app_id][3] or title
        history = self.history_cache.get(app_id)
        rating = deal_rating({"final": round(amount * 100), "currency": "CAD"}, history) if history else "History unavailable"
        text = f"{title}: ${amount:.2f} CAD ({cut}% off). {rating}"
        self.search_message.configure(text=text)
        if self.sound_enabled.get():
            try:
                play_sound()
            except Exception:
                self.search_message.configure(text=text + " • Sound unavailable")
        def desktop():
            try:
                from plyer import notification
                notification.notify(title="Steam Deal Notifier", message=text, app_name="Steam Deal Notifier", timeout=10)
            except Exception:
                self.extra_updates.put(("notice_error", text))
        Thread(target=desktop, daemon=True).start()

    def request_history(self, app_id, purpose, payload):
        key = self.itad_key
        def worker():
            try:
                result = fetch_history(app_id, key)
                self.extra_updates.put(("history", app_id, purpose, payload, key, result, None))
            except Exception as exc:
                self.extra_updates.put(("history", app_id, purpose, payload, key, None, str(exc) if isinstance(exc, ValueError) else type(exc).__name__))
        self.detail_pool.submit(worker)

    def show_history(self, app_id, title):
        if not self.itad_key:
            messagebox.showinfo("History", "Enter and apply an IsThereAnyDeal API key first.")
            return
        if app_id in self.history_pending:
            return
        self.history_pending.add(app_id)
        self.search_message.configure(text="Loading price history…")
        self.request_history(app_id, "window", title)

    def history_window(self, title, data):
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
        window = ctk.CTkToplevel(self)
        window.title(title + " – Price history")
        window.geometry("800x550")
        window.transient(self)
        points = data["points"]
        prices = [v for _, v in points if v is not None]
        low = data.get("low")
        summary = f"Steam low (last year): ${min(prices):.2f} CAD" if prices else "No Steam price records returned"
        if low:
            price = low["price"]
            summary += f"\nAll-store historical low: {price['amount']:.2f} {price['currency']} ({low['shop']['name']})"
        if data.get("warning"):
            summary += "\nHistorical low unavailable: " + data["warning"]
        self.label(window, summary, 15).pack(pady=12)
        fig = Figure(figsize=(7, 3.5), dpi=100)
        ax = fig.add_subplot(111)
        if points:
            ax.step([d for d, _ in points], [v if v is not None else float("nan") for _, v in points], where="post", marker=".")
        if not prices:
            ax.text(.5, .5, "No CAD Steam price records returned for this period", transform=ax.transAxes, ha="center", wrap=True)
        ax.set_title("Steam price changes – last 12 months")
        ax.set_ylabel("CAD")
        ax.grid(alpha=.25)
        fig.autofmt_xdate()
        fig.tight_layout()
        canvas = FigureCanvasTkAgg(fig, master=window)
        canvas.draw()
        canvas.get_tk_widget().pack(fill="both", expand=True, padx=12)
        self.button(window, "Data: IsThereAnyDeal", lambda: webbrowser.open(data["url"])).pack(pady=10)

    def sign_in(self):
        if self.login_pending or self.steam_id:
            return
        self.login_pending = True
        self.login_generation += 1
        generation = self.login_generation
        self.account_status.configure(text="Complete sign-in in your browser…")
        def worker():
            try:
                identity = steam_sign_in()
            except Exception:
                identity = None
            self.extra_updates.put(("login", generation, identity))
        Thread(target=worker, daemon=True).start()

    def sign_out(self):
        self.login_generation += 1
        self.steam_id = None
        self.wishlist_pending = False
        self.wishlist_button.configure(state="normal")
        self.account_status.configure(text="Not signed in")

    def import_wishlist(self):
        if not self.steam_id:
            self.search_message.configure(text="Please sign in to Steam before refreshing your wishlist.")
            return
        if self.wishlist_pending:
            return
        if not self.api_key:
            messagebox.showerror("Wishlist", "Apply your Steam API key first.")
            return
        key, steam_id = self.api_key, self.steam_id
        generation = self.login_generation
        self.wishlist_pending = True
        self.wishlist_button.configure(state="disabled")
        def worker():
            try:
                result = api_json("https://api.steampowered.com/IWishlistService/GetWishlist/v1/", {"key": key, "steamid": steam_id})
                items = result["response"]["items"]
                games = {int(x["appid"]): f"Steam app {x['appid']}" for x in items}
                self.extra_updates.put(("wishlist", generation, games, None))
            except Exception as exc:
                self.extra_updates.put(("wishlist", generation, {}, type(exc).__name__))
        self.search_message.configure(text="Importing wishlist…")
        Thread(target=worker, daemon=True).start()

    def check_extra(self):
        while True:
            try:
                item = self.extra_updates.get_nowait()
            except Empty:
                break
            if item[0] == "history":
                _, app_id, purpose, payload, key, result, error = item
                if purpose == "window":
                    self.history_pending.discard(app_id)
                if key == self.itad_key and result:
                    self.history_cache[app_id] = result
                if purpose == "alert":
                    self.notify_sale(app_id, *payload)
                elif error or key != self.itad_key:
                    self.search_message.configure(text="Price history request failed.")
                    messagebox.showerror("History", error or "API key changed; please retry.")
                else:
                    self.search_message.configure(text="Price history loaded.")
                    self.history_window(payload, result)
                self.refresh_tracked()
            elif item[0] == "login":
                _, generation, identity = item
                self.login_pending = False
                if generation != self.login_generation:
                    continue
                self.steam_id = identity
                self.account_status.configure(text=f"Signed in: {identity}" if identity else "Sign-in failed or cancelled")
                self.wishlist_button.configure(state="normal")
            elif item[0] == "wishlist":
                _, generation, games, error = item
                if generation != self.login_generation or not self.steam_id:
                    continue
                self.wishlist_pending = False
                self.wishlist_button.configure(state="normal")
                if error:
                    messagebox.showerror("Wishlist", "Could not import wishlist. Check account privacy, API key and connection.")
                else:
                    if self.wishlist_blocked:
                        messagebox.showerror("Wishlist", "Saved wishlist is unreadable; repair it first.")
                        continue
                    if not games and self.wishlist and not messagebox.askyesno("Wishlist", "No games returned. Replace saved wishlist with an empty list?"):
                        continue
                    try:
                        write_json(WISHLIST_FILE.name, games)
                    except OSError:
                        messagebox.showerror("Wishlist", "Could not save wishlist.")
                        continue
                    self.wishlist = games
                    self.page = 0
                    self.refresh_tracked()
                    self.search_message.configure(text=f"Wishlist returned {len(games)} games.")
            elif item[0] == "notice_error":
                messagebox.showinfo("Sale notification", item[1])
        self.after(250, self.check_extra)

    def close_app(self):
        self.detail_pool.shutdown(wait=False, cancel_futures=True)
        self.destroy()

    def open_keys(self):
        if self.keys_window is not None and self.keys_window.winfo_exists():
            self.keys_window.lift()
            return
        w = self.keys_window = ctk.CTkToplevel(self)
        w.title("API Keys")
        w.geometry("520x255")
        w.transient(self)
        for label, attr, value, callback in (("Steam API key", "key_entry", self.api_key, self.apply_key), ("IsThereAnyDeal API key", "itad_entry", self.itad_key, self.apply_itad)):
            self.label(w, label, 15).pack(anchor="w", padx=20, pady=(12, 3))
            row = ctk.CTkFrame(w, fg_color="transparent")
            row.pack(fill="x", padx=20)
            entry = ctk.CTkEntry(row, show="*")
            entry.pack(side="left", fill="x", expand=True)
            entry.insert(0, value)
            setattr(self, attr, entry)
            self.button(row, "Apply", callback).pack(side="right", padx=(8, 0))
        ctk.CTkCheckBox(w, text="Sound", variable=self.sound_enabled).pack(pady=8)
        self.key_status = self.label(w, "", 12, color=MUTED)
        self.key_status.pack(side="bottom", pady=10)
        self.update_key_status()

    def update_key_status(self):
        if self.keys_window is not None and self.keys_window.winfo_exists():
            steam = "Applied" if self.api_key else "Not applied"
            itad = "Applied" if self.itad_key else "Not applied"
            self.key_status.configure(text=f"Steam: {steam}  •  IsThereAnyDeal: {itad} (not validated)")

    def switch_tab(self, tab):
        self.tab = tab
        self.page = 0
        for key, button in self.tabs.items():
            button.configure(fg_color="#142e50" if key == tab else BLUE)
        self.account.pack_forget()
        self.search_button.pack_forget()
        if tab == "wishlist":
            self.account.pack(side="left")
        else:
            self.search_button.pack(side="left", padx=4)
        self.refresh_tracked()

    def visible_ids(self):
        games = self.wishlist if self.tab == "wishlist" else self.direct
        if self.results_window is not None and self.results_window.winfo_exists():
            return {x[0] for x in self.matches}
        return set(islice(games, self.page*PAGE_SIZE, (self.page+1)*PAGE_SIZE))

    def prune_jobs(self):
        visible = self.visible_ids()
        for app_id, job in list(self.jobs.items()):
            if app_id not in visible and job.cancel():
                self.jobs.pop(app_id)
                self.pending.discard(app_id)
        for app_id in list(self.details):
            if app_id not in visible:
                self.details.pop(app_id)

    def pagination(self, frame, total, page, callback):
        for child in frame.winfo_children():
            child.destroy()
        pages = max(1, (total+PAGE_SIZE-1)//PAGE_SIZE)
        choices = [("«", 0), ("‹", page-1)]
        start = max(0, min(page-2, pages-5))
        choices += [(str(i+1), i) for i in range(start, min(start+5, pages))]
        choices += [("›", page+1), ("»", pages-1)]
        for label, dest in choices:
            button = ctk.CTkButton(frame, text=label, width=36, height=30,
                fg_color="#142e50" if dest == page else BLUE,
                command=lambda d=dest: callback(d))
            button.pack(side="left", padx=2)
            if dest == page or not 0 <= dest < pages:
                button.configure(state="disabled")
        first = page*PAGE_SIZE+1 if total else 0
        last = min((page+1)*PAGE_SIZE, total)
        self.label(frame, f"Page {page+1}/{pages} • {first}–{last} of {total}", 13).pack(side="left", padx=8)

    def change_page(self, page):
        self.page = page
        self.refresh_tracked()

    def refresh_tracked(self):
        games = self.wishlist if self.tab == "wishlist" else self.direct
        self.page = min(self.page, max(0, (len(games)-1)//25))
        self.prune_jobs()
        self.list_title.configure(text="Your Wishlist" if self.tab == "wishlist" else "Directly Added Games")
        self.count.configure(text=f"{len(games)} games")
        for child in self.tracked_list.winfo_children():
            child.destroy()
        for app_id, title in islice(games.items(), self.page*PAGE_SIZE, (self.page+1)*PAGE_SIZE):
            self.game_row(self.tracked_list, app_id, title, "Wishlist" if self.tab == "wishlist" else "Remove", lambda a=app_id: self.remove_game(a), "#3b4c66", enabled=self.tab != "wishlist")
        self.pagination(self.pager, len(games), self.page, self.change_page)

    def open_results(self, event=None):
        query = self.query.get().strip()
        if not query:
            self.search_status.configure(text="Enter a game title to search.")
            return
        if self.search_busy:
            return
        self.search_term = query
        self.search_total = 0
        self.search_page = 0
        self.request_search_page(0)

    def request_search_page(self, page):
        if self.search_busy:
            return
        self.search_generation += 1
        generation = self.search_generation
        query = self.search_term
        self.search_busy = True
        self.matches = []
        self.search_status.configure(text="Loading search page…")
        self.refresh_results()
        def worker():
            try:
                rows, total = search_steam_page(query, page)
                self.catalog_updates.put((generation, page, rows, total, None))
            except Exception as exc:
                self.catalog_updates.put((generation, page, [], 0, type(exc).__name__))
        Thread(target=worker, daemon=True).start()
        self.after(100, lambda: self.check_search(generation))

    def check_search(self, generation):
        if generation != self.search_generation:
            return
        try:
            token, page, rows, total, error = self.catalog_updates.get_nowait()
        except Empty:
            self.after(100, lambda: self.check_search(generation))
            return
        if token != generation:
            self.after(100, lambda: self.check_search(generation))
            return
        self.search_busy = False
        self.search_page = page if not error else 0
        self.matches, self.search_total = rows, total
        self.search_status.configure(text=f"Search failed ({error}). Try again." if error else "")
        self.refresh_results()

    def open_search(self):
        if self.results_window is not None and self.results_window.winfo_exists():
            self.results_window.lift()
            return
        w = self.results_window = ctk.CTkToplevel(self)
        w.title("Search For Games")
        w.geometry("850x540")
        w.transient(self)
        w.after(100, lambda: w.grab_set() if w.winfo_exists() else None)
        bar = ctk.CTkFrame(w)
        bar.pack(fill="x", padx=16, pady=12)
        self.query = ctk.CTkEntry(bar, placeholder_text="Search by game title")
        self.query.pack(side="left", fill="x", expand=True)
        self.query.bind("<Return>", self.open_results)
        self.button(bar, "Search", self.open_results).pack(side="right")
        self.search_status = self.label(w, "", 13, color=MUTED)
        self.search_status.pack(anchor="w", padx=16)
        self.results_list = ctk.CTkScrollableFrame(w, fg_color=PANEL)
        self.search_pager = ctk.CTkFrame(w, fg_color="transparent")
        self.search_pager.pack(side="bottom", pady=(4, 12))
        self.results_list.pack(fill="both", expand=True, padx=16)
        self.matches = []
        self.search_page = 0
        self.search_total = 0
        self.search_busy = False
        self.refresh_results()
        def close():
            self.search_generation += 1
            self.search_busy = False
            w.destroy()
            self.results_window = None
            self.refresh_tracked()
        w.protocol("WM_DELETE_WINDOW", close)

    def change_search_page(self, page):
        self.request_search_page(page)

    def refresh_results(self):
        if self.results_window is None or not self.results_window.winfo_exists():
            return
        self.prune_jobs()
        for child in self.results_list.winfo_children():
            child.destroy()
        for app_id, title in self.matches:
            tracked = app_id in self.direct
            self.game_row(self.results_list, app_id, title, "Tracked" if tracked else "Track", lambda a=app_id,t=title: self.add_game(a,t), enabled=not tracked)
        self.pagination(self.search_pager, self.search_total, self.search_page, self.change_search_page)
        if self.search_busy:
            for child in self.search_pager.winfo_children():
                if isinstance(child, ctk.CTkButton):
                    child.configure(state="disabled")

    def add_game(self, app_id, title):
        if app_id in self.tracked:
            return
        self.tracked[app_id] = title
        if not self.persist():
            self.tracked.pop(app_id, None)
        if app_id in self.tracked and app_id in self.details:
            self.check_sale(app_id, self.details[app_id][2])
        self.refresh_tracked()
        self.refresh_results()

    def remove_game(self, app_id):
        previous = self.tracked.copy()
        self.tracked.pop(app_id, None)
        if not self.persist():
            self.direct.clear()
            self.direct.update(previous)
        self.refresh_tracked()
        self.refresh_results()


if __name__ == "__main__":
    ctk.set_appearance_mode("dark")
    SteamDealNotifier().mainloop()
