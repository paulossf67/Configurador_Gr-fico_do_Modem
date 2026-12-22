from modem import Modem
from profiles import Profile


def make_fake_modem(fake):
    prof = Profile(id="fake", name="Falso", host="127.0.0.1", login_kind="auto",
                   start_page="index.html", pages={"Wi-Fi": "wifi.html"})
    m = Modem("127.0.0.1", prof, timeout=5)
    m.base = f"http://127.0.0.1:{fake.port}/"
    return m
