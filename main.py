import os, json, math, time, random, threading, datetime, re, traceback

from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.core.text import Label as CoreLabel
from kivy.metrics import dp, sp
from kivy.graphics import Color, Rectangle, RoundedRectangle, Quad, Ellipse, Triangle, Line
from kivy.properties import NumericProperty, BooleanProperty
from kivy.uix.behaviors import ButtonBehavior
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.gridlayout import GridLayout
from kivy.uix.image import Image
from kivy.uix.label import Label
from kivy.uix.screenmanager import ScreenManager, Screen, SlideTransition
from kivy.uix.scrollview import ScrollView
from kivy.uix.spinner import Spinner
from kivy.uix.textinput import TextInput
from kivy.uix.widget import Widget

requests = None
config = None
_STARTUP_ERR = None
try:
    import requests
    import config
except Exception:
    _STARTUP_ERR = traceback.format_exc()

from kivy.base import ExceptionHandler, ExceptionManager
from kivy.uix.popup import Popup

HERE = os.path.dirname(os.path.abspath(__file__))
NAME_RE = re.compile(r"^[A-Za-z0-9_]{3,20}$")


def asset(name):
    return os.path.join(HERE, name)


# ---------------------------------------------------------------- Firebase
class FB:
    token = None
    refresh = None
    uid = None
    username = ""
    color = 0
    stats = (0, 0, 0)  # αιτήματα, αδιάβαστα, φίλοι

    @classmethod
    def clear(cls):
        cls.token = cls.refresh = cls.uid = None
        cls.username = ""
        cls.color = 0
        cls.stats = (0, 0, 0)

    @staticmethod
    def email_for(username):
        return username.lower() + "@fatblox.app"

    @classmethod
    def _auth(cls, endpoint, payload):
        url = "https://identitytoolkit.googleapis.com/v1/accounts:%s?key=%s" % (endpoint, config.API_KEY)
        r = requests.post(url, json=payload, timeout=15)
        d = r.json()
        if r.status_code != 200:
            raise Exception(d.get("error", {}).get("message", "ERROR"))
        return d

    @classmethod
    def _set(cls, d):
        cls.token = d["idToken"]
        cls.refresh = d["refreshToken"]
        cls.uid = d["localId"]

    @classmethod
    def refresh_token(cls):
        r = requests.post(
            "https://securetoken.googleapis.com/v1/token?key=" + config.API_KEY,
            data={"grant_type": "refresh_token", "refresh_token": cls.refresh},
            timeout=15,
        )
        d = r.json()
        if r.status_code != 200:
            raise Exception("SESSION_EXPIRED")
        cls.token = d["id_token"]
        cls.refresh = d["refresh_token"]
        cls.uid = d["user_id"]

    # ---- βάση δεδομένων (REST)
    db_idx = 0

    @classmethod
    def _req(cls, method, path, data=None, retry=True):
        bases = getattr(config, "DB_URLS", None) or [config.DB_URL]
        r = None
        for i in range(cls.db_idx, len(bases)):
            url = bases[i].rstrip("/") + "/" + path + ".json"
            r = requests.request(method, url, params={"auth": cls.token}, json=data, timeout=15)
            if r.status_code == 404 and i < len(bases) - 1:
                continue
            cls.db_idx = i
            break
        if r.status_code == 401 and retry:
            cls.refresh_token()
            return cls._req(method, path, data, False)
        if r.status_code != 200:
            raise Exception("DB_%s" % r.status_code)
        return r.json()

    @classmethod
    def get(cls, path):
        return cls._req("GET", path)

    @classmethod
    def put(cls, path, data):
        return cls._req("PUT", path, data)

    @classmethod
    def post(cls, path, data):
        return cls._req("POST", path, data)

    @classmethod
    def delete(cls, path):
        return cls._req("DELETE", path)

    # ---- λογαριασμοί
    @classmethod
    def load_profile(cls, fallback_name=""):
        info = cls.get("users/%s" % cls.uid) or {}
        cls.username = info.get("username", fallback_name)
        cls.color = int(info.get("color", 0))

    @classmethod
    def sign_in(cls, username, password):
        d = cls._auth("signInWithPassword", {"email": cls.email_for(username), "password": password, "returnSecureToken": True})
        cls._set(d)
        cls.load_profile(username)

    @classmethod
    def sign_up(cls, username, password, birthday):
        try:
            d = cls._auth("signUp", {"email": cls.email_for(username), "password": password, "returnSecureToken": True})
            cls._set(d)
        except Exception as e:
            if "EMAIL_EXISTS" not in str(e):
                raise
            try:
                d = cls._auth("signInWithPassword", {"email": cls.email_for(username), "password": password, "returnSecureToken": True})
            except Exception:
                raise Exception("EMAIL_EXISTS")
            cls._set(d)
            if cls.get("users/%s" % cls.uid):
                raise Exception("EMAIL_EXISTS")
        cls.username = username
        cls.color = random.randint(0, len(PALETTE) - 1)
        cls.put("users/%s" % cls.uid, {"username": username, "color": cls.color})
        cls.put("private/%s" % cls.uid, {"birthday": birthday})
        cls.put("usernames/%s" % username.lower(), cls.uid)

    @classmethod
    def resume(cls, path):
        with open(path) as f:
            cls.refresh = json.load(f)["refresh"]
        cls.refresh_token()
        cls.load_profile()
        if not cls.username:
            raise Exception("NO_USER")

    @classmethod
    def save_session(cls, path):
        try:
            with open(path, "w") as f:
                json.dump({"refresh": cls.refresh}, f)
        except Exception:
            pass

    # ---- φίλοι
    @classmethod
    def send_request(cls, name):
        target = cls.get("usernames/%s" % name.lower())
        if not target:
            raise Exception("NO_SUCH_USER")
        if target == cls.uid:
            raise Exception("SELF")
        if cls.get("friends/%s/%s" % (cls.uid, target)):
            raise Exception("ALREADY_FRIENDS")
        cls.put("requests/%s/%s" % (target, cls.uid), cls.username)

    @classmethod
    def accept(cls, other_uid, other_name):
        cls.put("friends/%s/%s" % (cls.uid, other_uid), other_name)
        cls.put("friends/%s/%s" % (other_uid, cls.uid), cls.username)
        cls.delete("requests/%s/%s" % (cls.uid, other_uid))

    @classmethod
    def decline(cls, other_uid):
        cls.delete("requests/%s/%s" % (cls.uid, other_uid))

    # ---- μηνύματα
    @staticmethod
    def chat_id(a, b):
        return "_".join(sorted([a, b]))

    @classmethod
    def send_msg(cls, to_uid, text):
        cid = cls.chat_id(cls.uid, to_uid)
        cls.post("chats/%s" % cid, {"from": cls.uid, "text": text, "ts": time.time()})
        cls.put("unread/%s/%s" % (to_uid, cls.uid), True)

    @classmethod
    def get_msgs(cls, peer_uid):
        cid = cls.chat_id(cls.uid, peer_uid)
        data = cls.get("chats/%s" % cid) or {}
        msgs = sorted(data.items(), key=lambda kv: kv[1].get("ts", 0))
        return msgs[-150:]


def nice_err(e):
    m = str(e)
    table = {
        "EMAIL_NOT_FOUND": "Λάθος όνομα ή κωδικός",
        "INVALID_PASSWORD": "Λάθος όνομα ή κωδικός",
        "INVALID_LOGIN_CREDENTIALS": "Λάθος όνομα ή κωδικός",
        "EMAIL_EXISTS": "Αυτό το όνομα χρήστη υπάρχει ήδη",
        "NO_SUCH_USER": "Δεν βρέθηκε χρήστης με αυτό το όνομα",
        "SELF": "Δεν μπορείς να προσθέσεις τον εαυτό σου",
        "ALREADY_FRIENDS": "Είστε ήδη φίλοι",
        "TOO_MANY_ATTEMPTS_TRY_LATER": "Πολλές προσπάθειες, δοκίμασε αργότερα",
    }
    for k, v in table.items():
        if k in m:
            return v
    if "WEAK_PASSWORD" in m:
        return "Ο κωδικός θέλει τουλάχιστον 6 χαρακτήρες"
    if "DB_401" in m or "DB_403" in m:
        return "Δεν επιτρέπεται (έλεγξε τους κανόνες της βάσης)"
    return "Πρόβλημα σύνδεσης, δοκίμασε ξανά"


def bg(fn, ok=None, err=None):
    """Τρέχει δουλειά στο παρασκήνιο και γυρίζει το αποτέλεσμα στο UI."""
    def run():
        try:
            res = fn()
        except Exception as e:
            if err:
                Clock.schedule_once(lambda dt, ex=e: err(ex))
            return
        if ok:
            Clock.schedule_once(lambda dt, r=res: ok(r))
    threading.Thread(target=run, daemon=True).start()


# ---------------------------------------------------------------- Γραφικά
PALETTE = [
    ((1.00, 0.85, 0.30), (1.00, 0.62, 0.11), (0.89, 0.39, 0.08)),
    ((0.55, 0.88, 0.45), (0.25, 0.65, 0.30), (0.15, 0.45, 0.22)),
    ((0.55, 0.75, 1.00), (0.30, 0.50, 0.90), (0.20, 0.35, 0.70)),
    ((1.00, 0.65, 0.78), (0.90, 0.30, 0.50), (0.70, 0.20, 0.40)),
    ((0.82, 0.65, 1.00), (0.60, 0.40, 0.90), (0.45, 0.28, 0.70)),
]


def draw_cube(cx, cy, a, idx, face=True):
    """Ο χοντρούλης κύβος του FatBlox. Καλείται μέσα σε 'with canvas'."""
    top, left, right = PALETTE[idx % len(PALETTE)]
    k = 0.87
    T = (cx, cy + a)
    UR = (cx + k * a, cy + 0.5 * a)
    LR = (cx + k * a, cy - 0.5 * a)
    B = (cx, cy - a)
    LL = (cx - k * a, cy - 0.5 * a)
    UL = (cx - k * a, cy + 0.5 * a)
    C = (cx, cy)
    Color(*top, 1)
    Quad(points=[*T, *UR, *C, *UL])
    Color(*left, 1)
    Quad(points=[*UL, *C, *B, *LL])
    Color(*right, 1)
    Quad(points=[*C, *UR, *LR, *B])
    if face:
        Color(0.11, 0.23, 0.42, 1)
        er = a * 0.09
        for ex, ey in ((cx - 0.609 * a, cy - 0.03 * a), (cx - 0.261 * a, cy - 0.23 * a)):
            Ellipse(pos=(ex - er, ey - er), size=(2 * er, 2 * er))
        Line(points=[cx - 0.565 * a, cy - 0.345 * a, cx - 0.435 * a, cy - 0.47 * a, cx - 0.305 * a, cy - 0.495 * a],
             width=dp(1.8), joint="round", cap="round")


class CubeAvatar(Widget):
    color_idx = NumericProperty(0)

    def __init__(self, on_tap=None, **kw):
        super().__init__(**kw)
        self.on_tap = on_tap
        self.bind(pos=self.redraw, size=self.redraw, color_idx=self.redraw)

    def redraw(self, *a):
        self.canvas.clear()
        with self.canvas:
            a_ = min(self.width, self.height) / 2.0
            draw_cube(self.center_x, self.center_y, a_, self.color_idx)

    def on_touch_down(self, touch):
        if self.on_tap and self.collide_point(*touch.pos):
            self.on_tap()
            return True
        return super().on_touch_down(touch)


class Btn(Button):
    def __init__(self, **kw):
        kw.setdefault("background_normal", "")
        kw.setdefault("background_down", "")
        kw.setdefault("background_color", (0.12, 0.45, 0.85, 1))
        kw.setdefault("bold", True)
        kw.setdefault("color", (1, 1, 1, 1))
        super().__init__(**kw)


class Field(TextInput):
    def __init__(self, **kw):
        kw.setdefault("multiline", False)
        kw.setdefault("write_tab", False)
        kw.setdefault("size_hint_y", None)
        kw.setdefault("height", dp(44))
        kw.setdefault("padding", [dp(10), dp(12), dp(10), dp(8)])
        kw.setdefault("background_normal", "")
        kw.setdefault("background_active", "")
        kw.setdefault("background_color", (1, 1, 1, 1))
        kw.setdefault("foreground_color", (0, 0, 0, 1))
        kw.setdefault("hint_text_color", (0.5, 0.5, 0.5, 1))
        kw.setdefault("cursor_color", (0, 0, 0, 1))
        super().__init__(**kw)


class LLabel(Label):
    def __init__(self, **kw):
        kw.setdefault("halign", "left")
        kw.setdefault("valign", "middle")
        super().__init__(**kw)
        self.bind(size=lambda i, v: setattr(i, "text_size", v))


class Bar(BoxLayout):
    def __init__(self, title="", left=None, right=None, logo=False, **kw):
        super().__init__(size_hint_y=None, height=dp(54), padding=dp(6), spacing=dp(6), **kw)
        with self.canvas.before:
            Color(0.16, 0.55, 0.92, 1)
            self._r = Rectangle(pos=self.pos, size=self.size)
        self.bind(pos=lambda i, v: setattr(self._r, "pos", v), size=lambda i, v: setattr(self._r, "size", v))
        if left:
            left.size_hint = (None, 1)
            left.width = dp(96)
            self.add_widget(left)
        else:
            self.add_widget(Widget(size_hint=(None, 1), width=dp(96)))
        if logo:
            self.add_widget(Image(source=asset("logo.png"), fit_mode="contain"))
        else:
            self.title = Label(text=title, bold=True, font_size=sp(18), color=(1, 1, 1, 1))
            self.add_widget(self.title)
        if right:
            right.size_hint = (None, 1)
            right.width = dp(96)
            self.add_widget(right)
        else:
            self.add_widget(Widget(size_hint=(None, 1), width=dp(96)))


class SkyScreen(Screen):
    """Γαλάζιο φόντο με ακτίνες."""
    def __init__(self, grass=False, **kw):
        super().__init__(**kw)
        self.grass = grass
        self.bind(size=self._bg, pos=self._bg)

    def _bg(self, *a):
        c = self.canvas.before
        c.clear()
        w, h = self.size
        x, y = self.pos
        with c:
            Color(0.22, 0.62, 0.92, 1)
            Rectangle(pos=self.pos, size=self.size)
            Color(1, 1, 1, 0.10)
            cx, cy = x + w / 2, y + h * 0.78
            n, R = 14, h * 1.6
            for i in range(0, n, 2):
                a1, a2 = 2 * math.pi * i / n, 2 * math.pi * (i + 1) / n
                Triangle(points=[cx, cy, cx + R * math.cos(a1), cy + R * math.sin(a1),
                                 cx + R * math.cos(a2), cy + R * math.sin(a2)])
            if self.grass:
                Color(0.22, 0.50, 0.14, 1)
                Ellipse(pos=(x - w * 0.5, y - h * 0.38), size=(w * 2, h * 0.62))
                Color(0.33, 0.68, 0.20, 1)
                Ellipse(pos=(x - w * 0.4, y - h * 0.36), size=(w * 1.8, h * 0.56))


class PlainScreen(Screen):
    def __init__(self, **kw):
        super().__init__(**kw)
        with self.canvas.before:
            Color(0.93, 0.96, 1, 1)
            self._r = Rectangle(pos=self.pos, size=self.size)
        self.bind(pos=lambda i, v: setattr(self._r, "pos", v), size=lambda i, v: setattr(self._r, "size", v))


def card_row(text, *btns, dot=False):
    r = BoxLayout(size_hint_y=None, height=dp(54), spacing=dp(6), padding=[dp(10), dp(5)])
    with r.canvas.before:
        Color(1, 1, 1, 1)
        rr = RoundedRectangle(pos=r.pos, size=r.size, radius=[dp(10)])
    r.bind(pos=lambda i, v: setattr(rr, "pos", v), size=lambda i, v: setattr(rr, "size", v))
    if dot:
        d = Label(text="\u25CF", color=(0.9, 0.15, 0.15, 1), size_hint=(None, 1), width=dp(22))
        r.add_widget(d)
    r.add_widget(LLabel(text=text, color=(0.1, 0.1, 0.1, 1), font_size=sp(16)))
    for b in btns:
        b.size_hint = (None, 1)
        b.width = dp(92)
        r.add_widget(b)
    return r


def section(text):
    return LLabel(text=text, bold=True, color=(0.15, 0.4, 0.7, 1), size_hint_y=None, height=dp(34))


def scroll_list():
    sv = ScrollView()
    grid = GridLayout(cols=1, size_hint_y=None, spacing=dp(6), padding=dp(8))
    grid.bind(minimum_height=grid.setter("height"))
    sv.add_widget(grid)
    return sv, grid


class Tile(ButtonBehavior, FloatLayout):
    def __init__(self, kind, **kw):
        super().__init__(**kw)
        self.kind = kind
        self.badge = Label(text="0", size_hint=(None, None), size=(dp(32), dp(24)),
                           pos_hint={"right": 1.12, "top": 1.12}, bold=True, color=(1, 1, 1, 1), opacity=0)
        with self.badge.canvas.before:
            Color(0.9, 0.15, 0.15, 1)
            self._bb = RoundedRectangle(pos=self.badge.pos, size=self.badge.size, radius=[dp(12)])
        self.badge.bind(pos=lambda i, v: setattr(self._bb, "pos", v), size=lambda i, v: setattr(self._bb, "size", v))
        self.add_widget(self.badge)
        self.bind(pos=self._draw, size=self._draw)

    def set_badge(self, n):
        self.badge.text = str(n) if n < 100 else "99+"
        self.badge.opacity = 1 if n > 0 else 0

    def _draw(self, *a):
        c = self.canvas.before
        c.clear()
        x, y = self.pos
        w, h = self.size
        cx, cy = x + w / 2, y + h / 2
        with c:
            Color(1, 0.62, 0.11, 1)
            RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(16)])
            Color(1, 1, 1, 1)
            RoundedRectangle(pos=(x + dp(5), y + dp(5)), size=(w - dp(10), h - dp(10)), radius=[dp(12)])
            if self.kind == "profile":
                draw_cube(cx, cy, w * 0.32, FB.color)
            elif self.kind == "friends":
                r = w * 0.32
                Color(1, 0.85, 0.3, 1)
                Ellipse(pos=(cx - r, cy - r), size=(2 * r, 2 * r))
                Color(0.11, 0.23, 0.42, 1)
                Ellipse(pos=(cx - r * 0.5, cy + r * 0.1), size=(r * 0.25, r * 0.32))
                Ellipse(pos=(cx + r * 0.25, cy + r * 0.1), size=(r * 0.25, r * 0.32))
                Line(circle=(cx, cy + r * 0.05, r * 0.55, 110, 250), width=dp(2))
            else:
                Color(0.2, 0.62, 0.92, 1)
                RoundedRectangle(pos=(cx - w * 0.3, cy - h * 0.12), size=(w * 0.6, h * 0.4), radius=[dp(8)])
                Triangle(points=[cx - w * 0.15, cy - h * 0.12, cx - w * 0.02, cy - h * 0.12, cx - w * 0.2, cy - h * 0.28])
                Color(1, 1, 1, 1)
                Line(points=[cx - w * 0.2, cy + h * 0.17, cx + w * 0.2, cy + h * 0.17], width=dp(2))
                Line(points=[cx - w * 0.2, cy + h * 0.07, cx + w * 0.1, cy + h * 0.07], width=dp(2))


def tile_col(tile, caption):
    col = BoxLayout(orientation="vertical", spacing=dp(6))
    tile.size_hint = (None, None)
    tile.size = (dp(92), dp(92))
    tile.pos_hint = {"center_x": 0.5}
    col.add_widget(tile)
    col.add_widget(Label(text=caption, bold=True, color=(1, 1, 1, 1), size_hint_y=None, height=dp(26)))
    return col


# ---------------------------------------------------------------- Οθόνες
class LoginScreen(SkyScreen):
    def __init__(self, **kw):
        super().__init__(name="login", grass=True, **kw)
        root = FloatLayout()
        root.add_widget(Image(source=asset("logo.png"), fit_mode="contain", size_hint=(0.9, None),
                              height=dp(140), pos_hint={"center_x": 0.5, "top": 0.96}))
        form = BoxLayout(orientation="vertical", spacing=dp(10), size_hint=(0.86, None), height=dp(250),
                         pos_hint={"center_x": 0.5, "top": 0.70})
        self.user = Field(hint_text="Όνομα χρήστη")
        self.pw = Field(hint_text="Κωδικός", password=True)
        self.status = Label(text="", color=(1, 1, 1, 1), size_hint_y=None, height=dp(24))
        form.add_widget(self.user)
        form.add_widget(self.pw)
        form.add_widget(self.status)
        form.add_widget(Btn(text="Σύνδεση", size_hint_y=None, height=dp(46), on_release=self.do_login))
        form.add_widget(Btn(text="Εγγραφή νέου λογαριασμού", size_hint_y=None, height=dp(40),
                            background_color=(1, 1, 1, 0), color=(0.05, 0.2, 0.5, 1),
                            on_release=lambda *a: App.get_running_app().goto("register")))
        root.add_widget(form)
        self.add_widget(root)

    def msg(self, t):
        self.status.text = t

    def do_login(self, *a):
        u, p = self.user.text.strip(), self.pw.text
        if not u or not p:
            return self.msg("Συμπλήρωσε όνομα και κωδικό")
        self.msg("Σύνδεση...")
        app = App.get_running_app()

        def ok(_):
            FB.save_session(app.session_path)
            self.pw.text = ""
            self.msg("")
            app.goto("home")
        bg(lambda: FB.sign_in(u, p), ok, lambda e: self.msg(nice_err(e)))


class RegisterScreen(SkyScreen):
    MONTHS = ["Ιανουάριος", "Φεβρουάριος", "Μάρτιος", "Απρίλιος", "Μάιος", "Ιούνιος",
              "Ιούλιος", "Αύγουστος", "Σεπτέμβριος", "Οκτώβριος", "Νοέμβριος", "Δεκέμβριος"]

    def __init__(self, **kw):
        super().__init__(name="register", **kw)
        root = BoxLayout(orientation="vertical")
        root.add_widget(Bar("Εγγραφή",
                            left=Btn(text="Πίσω", on_release=lambda *a: App.get_running_app().goto("login", "right")),
                            right=Btn(text="Συνέχεια", on_release=self.do_register)))
        body = BoxLayout(orientation="vertical", padding=dp(14), spacing=dp(10))
        self.user = Field(hint_text="Όνομα χρήστη (γράμματα/αριθμοί)")
        self.pw = Field(hint_text="Κωδικός (6+ χαρακτήρες)", password=True)
        self.pw2 = Field(hint_text="Επιβεβαίωση κωδικού", password=True)
        for w in (self.user, self.pw, self.pw2):
            body.add_widget(w)
        body.add_widget(Label(text="Διάλεξε την ημερομηνία γέννησής σου:", color=(1, 1, 1, 1), bold=True,
                              size_hint_y=None, height=dp(30)))
        row = BoxLayout(size_hint_y=None, height=dp(46), spacing=dp(8))
        year = datetime.date.today().year
        self.sp_m = Spinner(text="Μήνας", values=self.MONTHS, size_hint_x=0.45)
        self.sp_d = Spinner(text="Μέρα", values=[str(i) for i in range(1, 32)], size_hint_x=0.25)
        self.sp_y = Spinner(text="Έτος", values=[str(y) for y in range(year, year - 100, -1)], size_hint_x=0.3)
        for s in (self.sp_m, self.sp_d, self.sp_y):
            s.background_normal = ""
            s.background_color = (1, 1, 1, 1)
            s.color = (0, 0, 0, 1)
            row.add_widget(s)
        body.add_widget(row)
        self.status = Label(text="", color=(1, 1, 1, 1), size_hint_y=None, height=dp(40))
        body.add_widget(self.status)
        body.add_widget(Widget())
        root.add_widget(body)
        self.add_widget(root)

    def msg(self, t):
        self.status.text = t

    def do_register(self, *a):
        u, p, p2 = self.user.text.strip(), self.pw.text, self.pw2.text
        if not NAME_RE.match(u):
            return self.msg("Όνομα: 3-20 χαρακτήρες, μόνο λατινικά γράμματα, αριθμοί και _")
        if len(p) < 6:
            return self.msg("Ο κωδικός θέλει τουλάχιστον 6 χαρακτήρες")
        if p != p2:
            return self.msg("Οι κωδικοί δεν ταιριάζουν")
        if self.sp_m.text not in self.MONTHS or not self.sp_d.text.isdigit() or not self.sp_y.text.isdigit():
            return self.msg("Διάλεξε ημερομηνία γέννησης")
        try:
            bd = datetime.date(int(self.sp_y.text), self.MONTHS.index(self.sp_m.text) + 1, int(self.sp_d.text))
        except ValueError:
            return self.msg("Μη έγκυρη ημερομηνία")
        today = datetime.date.today()
        age = today.year - bd.year - ((today.month, today.day) < (bd.month, bd.day))
        if age < 13:
            return self.msg("Πρέπει να είσαι τουλάχιστον 13 ετών")
        self.msg("Δημιουργία λογαριασμού...")
        app = App.get_running_app()

        def ok(_):
            FB.save_session(app.session_path)
            self.msg("")
            app.goto("home")
        bg(lambda: FB.sign_up(u, p, bd.isoformat()), ok, lambda e: self.msg(nice_err(e)))


class HomeScreen(SkyScreen):
    def __init__(self, **kw):
        super().__init__(name="home", grass=True, **kw)
        app_ = lambda: App.get_running_app()
        root = FloatLayout()
        bar = Bar(left=Btn(text="Έξοδος", on_release=lambda *a: app_().logout()), logo=True,
                  pos_hint={"top": 1})
        root.add_widget(bar)
        self.t_profile = Tile("profile", on_release=lambda *a: app_().goto("profile"))
        self.t_friends = Tile("friends", on_release=lambda *a: app_().goto("friends"))
        self.t_msgs = Tile("messages", on_release=lambda *a: app_().goto("messages"))
        row = BoxLayout(size_hint=(0.94, None), height=dp(130), pos_hint={"center_x": 0.5, "top": 0.82})
        row.add_widget(tile_col(self.t_profile, "Προφίλ"))
        row.add_widget(tile_col(self.t_friends, "Φίλοι"))
        row.add_widget(tile_col(self.t_msgs, "Μηνύματα"))
        root.add_widget(row)
        self.hello = Label(text="", bold=True, font_size=sp(18), color=(1, 1, 1, 1), size_hint=(1, None),
                           height=dp(30), pos_hint={"center_x": 0.5, "y": 0.30})
        root.add_widget(self.hello)
        self.avatar = CubeAvatar(size_hint=(None, None), size=(dp(170), dp(170)),
                                 pos_hint={"center_x": 0.5, "y": 0.06})
        root.add_widget(self.avatar)
        self.add_widget(root)
        self._ev = None

    def on_enter(self, *a):
        self.hello.text = "Γεια σου, %s!" % FB.username
        self.avatar.color_idx = FB.color
        self.t_profile._draw()
        self.poll()
        self._ev = Clock.schedule_interval(self.poll, 6)

    def on_leave(self, *a):
        if self._ev:
            self._ev.cancel()

    def poll(self, *a):
        def work():
            reqs = FB.get("requests/%s" % FB.uid) or {}
            unread = FB.get("unread/%s" % FB.uid) or {}
            fr = FB.get("friends/%s" % FB.uid) or {}
            return len(reqs), len(unread), len(fr)

        def ok(r):
            FB.stats = r
            self.t_friends.set_badge(r[0])
            self.t_msgs.set_badge(r[1])
        bg(work, ok)


class ProfileScreen(PlainScreen):
    def __init__(self, **kw):
        super().__init__(name="profile", **kw)
        root = BoxLayout(orientation="vertical")
        self.bar = Bar("", left=Btn(text="Αρχική", on_release=lambda *a: App.get_running_app().goto("home", "right")))
        root.add_widget(self.bar)
        self.avatar = CubeAvatar(on_tap=self.cycle, size_hint=(1, 0.6))
        root.add_widget(self.avatar)
        root.add_widget(Label(text="Πάτα τον κύβο για να αλλάξεις χρώμα", color=(0.3, 0.4, 0.55, 1),
                              size_hint_y=None, height=dp(30)))
        self.stats = Label(text="", bold=True, font_size=sp(17), color=(0.1, 0.2, 0.4, 1), size_hint_y=None, height=dp(80))
        root.add_widget(self.stats)
        root.add_widget(Widget(size_hint_y=None, height=dp(20)))
        self.add_widget(root)

    def on_enter(self, *a):
        self.bar.title.text = FB.username
        self.avatar.color_idx = FB.color
        s = FB.stats
        self.stats.text = "Αδιάβαστα μηνύματα: %d     Αιτήματα φιλίας: %d     Φίλοι: %d" % (s[1], s[0], s[2])

    def cycle(self):
        FB.color = (FB.color + 1) % len(PALETTE)
        self.avatar.color_idx = FB.color
        c = FB.color
        bg(lambda: FB.put("users/%s/color" % FB.uid, c))


class FriendsScreen(PlainScreen):
    def __init__(self, **kw):
        super().__init__(name="friends", **kw)
        root = BoxLayout(orientation="vertical")
        root.add_widget(Bar("Φίλοι", left=Btn(text="Πίσω", on_release=lambda *a: App.get_running_app().goto("home", "right"))))
        add = BoxLayout(size_hint_y=None, height=dp(54), padding=dp(8), spacing=dp(8))
        self.name = Field(hint_text="Όνομα χρήστη φίλου")
        add.add_widget(self.name)
        add.add_widget(Btn(text="Πρόσθεσε", size_hint_x=None, width=dp(100), on_release=self.add_friend))
        root.add_widget(add)
        self.status = Label(text="", color=(0.2, 0.3, 0.5, 1), size_hint_y=None, height=dp(26))
        root.add_widget(self.status)
        sv, self.list = scroll_list()
        root.add_widget(sv)
        self.add_widget(root)

    def on_enter(self, *a):
        self.status.text = ""
        self.load()

    def add_friend(self, *a):
        n = self.name.text.strip()
        if not n:
            return
        self.status.text = "Αποστολή αιτήματος..."

        def ok(_):
            self.name.text = ""
            self.status.text = "Το αίτημα στάλθηκε!"
        bg(lambda: FB.send_request(n), ok, lambda e: setattr(self.status, "text", nice_err(e)))

    def load(self):
        bg(lambda: (FB.get("requests/%s" % FB.uid) or {}, FB.get("friends/%s" % FB.uid) or {}), self.fill)

    def fill(self, data):
        reqs, fr = data
        self.list.clear_widgets()
        if reqs:
            self.list.add_widget(section("Αιτήματα φιλίας"))
            for uid, name in reqs.items():
                self.list.add_widget(card_row(
                    name,
                    Btn(text="Δέξου", background_color=(0.2, 0.65, 0.3, 1), on_release=lambda b, u=uid, n=name: self.accept(u, n)),
                    Btn(text="Όχι", background_color=(0.85, 0.3, 0.3, 1), on_release=lambda b, u=uid: self.decline(u)),
                ))
        self.list.add_widget(section("Φίλοι (%d)" % len(fr)))
        for uid, name in sorted(fr.items(), key=lambda kv: kv[1].lower()):
            self.list.add_widget(card_row(name))

    def accept(self, uid, name):
        bg(lambda: FB.accept(uid, name), lambda r: self.load())

    def decline(self, uid):
        bg(lambda: FB.decline(uid), lambda r: self.load())


class MessagesScreen(PlainScreen):
    def __init__(self, **kw):
        super().__init__(name="messages", **kw)
        root = BoxLayout(orientation="vertical")
        root.add_widget(Bar("Μηνύματα", left=Btn(text="Πίσω", on_release=lambda *a: App.get_running_app().goto("home", "right"))))
        sv, self.list = scroll_list()
        root.add_widget(sv)
        self.add_widget(root)
        self._ev = None

    def on_enter(self, *a):
        self.load()
        self._ev = Clock.schedule_interval(lambda dt: self.load(), 5)

    def on_leave(self, *a):
        if self._ev:
            self._ev.cancel()

    def load(self):
        bg(lambda: (FB.get("friends/%s" % FB.uid) or {}, FB.get("unread/%s" % FB.uid) or {}), self.fill)

    def fill(self, data):
        fr, unread = data
        self.list.clear_widgets()
        if not fr:
            self.list.add_widget(section("Δεν έχεις φίλους ακόμα. Πρόσθεσε από την οθόνη Φίλοι."))
        for uid, name in sorted(fr.items(), key=lambda kv: (kv[0] not in unread, kv[1].lower())):
            self.list.add_widget(card_row(
                name,
                Btn(text="Συνομιλία", on_release=lambda b, u=uid, n=name: App.get_running_app().open_chat(u, n)),
                dot=uid in unread,
            ))


class Bubble(Label):
    def __init__(self, text, mine, **kw):
        super().__init__(text=text, size_hint=(None, None), halign="left", valign="middle",
                         color=(1, 1, 1, 1) if mine else (0.1, 0.1, 0.1, 1), font_size=sp(15), **kw)
        self.mine = mine
        maxw = Window.width * 0.7
        cl = CoreLabel(text=text, font_size=sp(15))
        cl.refresh()
        self.wrapped = cl.texture.size[0] > maxw
        self.maxw = maxw
        self.text_size = (maxw if self.wrapped else None, None)
        self.bind(texture_size=self._fit, pos=self._draw, size=self._draw)

    def _fit(self, *a):
        w = (self.maxw if self.wrapped else self.texture_size[0]) + dp(22)
        self.size = (w, self.texture_size[1] + dp(16))

    def _draw(self, *a):
        self.canvas.before.clear()
        with self.canvas.before:
            Color(0.15, 0.5, 0.9, 1) if self.mine else Color(1, 1, 1, 1)
            RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(12)])


class ChatScreen(PlainScreen):
    def __init__(self, **kw):
        super().__init__(name="chat", **kw)
        self.peer_uid = None
        self.peer_name = ""
        self._last = None
        self._ev = None
        root = BoxLayout(orientation="vertical")
        self.bar = Bar("", left=Btn(text="Πίσω", on_release=lambda *a: App.get_running_app().goto("messages", "right")))
        root.add_widget(self.bar)
        self.sv, self.list = scroll_list()
        root.add_widget(self.sv)
        send = BoxLayout(size_hint_y=None, height=dp(54), padding=dp(6), spacing=dp(6))
        self.input = Field(hint_text="Γράψε μήνυμα...")
        self.input.bind(on_text_validate=self.send)
        send.add_widget(self.input)
        send.add_widget(Btn(text="Στείλε", size_hint_x=None, width=dp(90), on_release=self.send))
        root.add_widget(send)
        self.add_widget(root)

    def open(self, uid, name):
        self.peer_uid, self.peer_name, self._last = uid, name, None
        self.bar.title.text = name
        self.list.clear_widgets()

    def on_enter(self, *a):
        self.load()
        self._ev = Clock.schedule_interval(lambda dt: self.load(), 3)

    def on_leave(self, *a):
        if self._ev:
            self._ev.cancel()

    def load(self):
        peer = self.peer_uid

        def work():
            msgs = FB.get_msgs(peer)
            try:
                FB.delete("unread/%s/%s" % (FB.uid, peer))
            except Exception:
                pass
            return msgs

        def ok(msgs):
            if peer != self.peer_uid:
                return
            sig = (len(msgs), msgs[-1][0] if msgs else None)
            if sig == self._last:
                return
            self._last = sig
            self.list.clear_widgets()
            for _, m in msgs:
                mine = m.get("from") == FB.uid
                bub = Bubble(str(m.get("text", "")), mine)
                row = BoxLayout(size_hint_y=None, height=dp(44))
                bub.bind(height=lambda i, h, r=row: setattr(r, "height", h + dp(4)))
                if mine:
                    row.add_widget(Widget())
                    row.add_widget(bub)
                else:
                    row.add_widget(bub)
                    row.add_widget(Widget())
                self.list.add_widget(row)
            Clock.schedule_once(lambda dt: setattr(self.sv, "scroll_y", 0), 0.2)
        bg(work, ok)

    def send(self, *a):
        t = self.input.text.strip()
        if not t or not self.peer_uid:
            return
        self.input.text = ""
        peer = self.peer_uid
        bg(lambda: FB.send_msg(peer, t), lambda r: self.load(), lambda e: None)


# ---------------------------------------------------------------- Εμφάνιση σφαλμάτων
def error_label(text):
    lb = Label(text=text, color=(1, 1, 1, 1), size_hint_y=None, halign="left", valign="top", font_size=sp(12))
    lb.bind(width=lambda i, w: setattr(i, "text_size", (w, None)))
    lb.bind(texture_size=lambda i, sz: setattr(i, "height", sz[1] + dp(20)))
    sv = ScrollView()
    sv.add_widget(lb)
    return sv


def error_view(text):
    Window.clearcolor = (0.45, 0.05, 0.05, 1)
    return error_label("FatBlox: σφάλμα εκκίνησης\nΣτείλε screenshot αυτής της οθόνης.\n\n" + text)


_crash_count = [0]


class _CrashHandler(ExceptionHandler):
    def handle_exception(self, inst):
        _crash_count[0] += 1
        if _crash_count[0] > 3:
            return ExceptionManager.RAISE
        tb = traceback.format_exc()
        try:
            Clock.schedule_once(lambda dt: Popup(title="Σφάλμα", content=error_label(tb), size_hint=(0.95, 0.8)).open(), 0)
        except Exception:
            return ExceptionManager.RAISE
        return ExceptionManager.PASS


ExceptionManager.add_handler(_CrashHandler())


# ---------------------------------------------------------------- Εφαρμογή
class FatBloxApp(App):
    title = "FatBlox"

    def build(self):
        if _STARTUP_ERR:
            return error_view(_STARTUP_ERR)
        try:
            return self._build()
        except Exception:
            return error_view(traceback.format_exc())

    def _build(self):
        self.icon = asset("icon.png")
        Window.clearcolor = (0.22, 0.62, 0.92, 1)
        Window.softinput_mode = "below_target"
        self.session_path = os.path.join(self.user_data_dir, "session.json")
        self.sm = ScreenManager(transition=SlideTransition(duration=0.2))
        self.chat = ChatScreen()
        for s in (LoginScreen(), RegisterScreen(), HomeScreen(), ProfileScreen(),
                  FriendsScreen(), MessagesScreen(), self.chat):
            self.sm.add_widget(s)
        return self.sm

    def on_start(self):
        if os.path.exists(self.session_path):
            bg(lambda: FB.resume(self.session_path), lambda r: self.goto("home"), lambda e: None)

    def goto(self, name, direction="left"):
        self.sm.transition.direction = direction
        self.sm.current = name

    def open_chat(self, uid, name):
        self.chat.open(uid, name)
        self.goto("chat")

    def logout(self):
        try:
            os.remove(self.session_path)
        except OSError:
            pass
        FB.clear()
        self.goto("login", "right")


if __name__ == "__main__":
    FatBloxApp().run()
