"""How the dashboard route turns a screen's link into page markup.

Two screens are two requests with different queries over the same household:
each is set up by its own link and nothing is stored on the server.
"""

import re

import pytest

from dinkydash import pages
from dinkydash.pages import Page
from dinkydash.store import FileStore
from tests.conftest import client_for
from web import create_app

CONFIG = 'family_name: "The Wilsons"\ntimezone: "Europe/Berlin"\n'


@pytest.fixture
def store(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(CONFIG)
    return FileStore(path)


@pytest.fixture
def client(store):
    return client_for(create_app(store))


@pytest.fixture
def two_pages(monkeypatch):
    monkeypatch.setattr(pages, "REGISTRY", (
        Page("main", "Dashboard"),
        Page("week", "Week", feature="tasks"),
        Page("hidden", "Hidden", when=lambda config: False),
    ))


def body_tag(html):
    return re.search(r"<body[^>]*>", html).group(0)


def sections(html):
    return re.findall(r'<section class="page"[^>]*data-page="([^"]+)"', html)


class TestSinglePage:
    def test_no_navigation_and_no_extra_sections(self, client):
        html = client.get("/?mode=touch&rotate=1").get_data(as_text=True)
        assert "<nav" not in html
        assert sections(html) == []
        assert 'data-screen-pages="1"' in body_tag(html)

    def test_the_existing_dashboard_is_still_there_by_default(self, client):
        html = client.get("/").get_data(as_text=True)
        assert 'class="board"' in html and "data-reload" in html


class TestSetupInTheMarkup:
    def test_defaults(self, client, two_pages):
        tag = body_tag(client.get("/").get_data(as_text=True))
        assert 'data-screen-mode="static"' in tag
        assert 'data-screen-page="main"' in tag
        assert 'data-screen-rotate="0"' in tag
        assert 'data-screen-every="30"' in tag

    def test_a_link_sets_this_screen_only(self, client, two_pages):
        a = body_tag(client.get("/?mode=touch&page=week&rotate=1&every=12")
                     .get_data(as_text=True))
        b = body_tag(client.get("/").get_data(as_text=True))
        assert 'data-screen-mode="touch"' in a and 'data-screen-page="week"' in a
        assert 'data-screen-rotate="1"' in a and 'data-screen-every="12"' in a
        assert 'data-screen-mode="static"' in b and 'data-screen-page="main"' in b

    def test_an_unavailable_page_falls_back_to_main(self, client, two_pages):
        for wanted in ("hidden", "nope"):
            tag = body_tag(client.get(f"/?page={wanted}").get_data(as_text=True))
            assert 'data-screen-page="main"' in tag

    def test_a_feature_switched_off_removes_its_page(self, store, two_pages):
        store.save_config({**store.load_config(), "features": {"tasks": False}})
        html = client_for(create_app(store)).get("/?mode=touch&page=week").get_data(as_text=True)
        assert sections(html) == []
        assert 'data-screen-pages="1"' in body_tag(html)
        assert 'data-screen-page="main"' in body_tag(html)

    def test_a_bad_interval_is_thirty(self, client, two_pages):
        tag = body_tag(client.get("/?rotate=1&every=banana").get_data(as_text=True))
        assert 'data-screen-every="30"' in tag

    def test_other_pages_are_in_the_markup_but_hidden(self, client, two_pages):
        html = client.get("/").get_data(as_text=True)
        assert sections(html) == ["week"]
        assert re.search(r'<section class="page"[^>]*data-page="week"[^>]*hidden', html)
        assert "hidden" not in sections(html)


class TestNavigationMarkup:
    def test_a_touch_screen_with_pages_gets_labelled_controls(self, client, two_pages):
        html = client.get("/?mode=touch").get_data(as_text=True)
        nav = re.search(r'<nav class="pager".*?</nav>', html, re.S).group(0)
        assert 'aria-label="Dashboard pages"' in nav
        for name in ("Previous page", "Next page", "Rotate pages automatically"):
            assert f'aria-label="{name}"' in nav
        assert "<svg" in nav and "aria-pressed" in nav

    def test_a_non_touch_screen_has_no_controls(self, client, two_pages):
        assert "<nav" not in client.get("/").get_data(as_text=True)

    def test_the_manifest_keeps_the_setup(self, client, two_pages):
        response = client.get("/manifest.webmanifest?mode=touch&rotate=1")
        assert "mode=touch" in response.get_data(as_text=True)
        assert "rotate=1" in response.get_data(as_text=True)
        assert "mode" not in client.get("/manifest.webmanifest").get_data(as_text=True)

    def test_the_page_points_at_a_manifest_with_the_same_setup(self, client, two_pages):
        html = client.get("/?mode=touch").get_data(as_text=True)
        assert re.search(r'rel="manifest" href="[^"]*manifest\.webmanifest\?mode=touch', html)


class TestWallToken:
    def test_a_token_screen_has_its_own_setup(self, store, monkeypatch, two_pages):
        monkeypatch.setenv("DINKYDASH_PARENT_PASSWORD", "correct horse battery")
        monkeypatch.setenv("DINKYDASH_SECRET_KEY", "test-key-not-the-public-one")
        from web.routes.wall import screen_token
        token = screen_token(store)
        client = client_for(create_app(store))
        html = client.get(f"/s/{token}?mode=touch&rotate=1").get_data(as_text=True)
        assert 'data-screen-mode="touch"' in html and 'data-screen-rotate="1"' in html
        manifest = client.get(f"/s/{token}/manifest.webmanifest?mode=touch").get_data(as_text=True)
        assert "mode=touch" in manifest
        plain = client.get(f"/s/{token}").get_data(as_text=True)
        assert 'data-screen-mode="static"' in plain


class TestSetupPage:
    def test_it_makes_a_link_without_writing_anything(self, client, store):
        before = store.load_config()
        html = client.get("/settings/screen/setup?mode=touch&rotate=1&every=45").get_data(as_text=True)
        assert "mode=touch" in html and "rotate=1" in html and "every=45" in html
        assert store.load_config() == before

    def test_the_default_link_has_no_query(self, client):
        html = client.get("/settings/screen/setup").get_data(as_text=True)
        assert re.search(r"user-select:all;\">http://localhost/<", html)

    def test_a_bad_interval_is_said_and_the_link_stays_usable(self, client):
        html = client.get("/settings/screen/setup?rotate=1&every=2").get_data(as_text=True)
        assert 'aria-invalid="true"' in html and "from 5 to 3600" in html
        assert "every=" not in html.split("Link for this screen", 1)[1]

    def test_the_first_page_choice_lists_only_available_pages(self, client, two_pages):
        html = client.get("/settings/screen/setup").get_data(as_text=True)
        assert 'value="week"' in html and 'value="hidden"' not in html

    def test_it_is_linked_from_the_settings_home(self, client):
        assert "/settings/screen/setup" in client.get("/settings/").get_data(as_text=True)

    def test_with_sign_in_the_link_is_the_wall_address(self, store, monkeypatch):
        monkeypatch.setenv("DINKYDASH_PARENT_PASSWORD", "correct horse battery")
        monkeypatch.setenv("DINKYDASH_SECRET_KEY", "test-key-not-the-public-one")
        client = client_for(create_app(store))
        client.get("/signin")
        client.post("/signin", data={"password": "correct horse battery"})
        html = client.get("/settings/screen/setup?mode=touch").get_data(as_text=True)
        assert "/s/" in html and "mode=touch" in html


def with_defaults_block(store, block):
    store.config_path.write_text(CONFIG + block)


TOUCH_DEFAULT = "screen_defaults:\n  mode: touch\n"


class TestHouseholdDefaultsOnTheScreen:
    def test_touch_default_makes_plain_slash_touch(self, store, two_pages):
        with_defaults_block(store, TOUCH_DEFAULT)
        client = client_for(create_app(store))
        html = client.get("/").get_data(as_text=True)
        assert 'data-screen-mode="touch"' in html and "<nav" in html

    def test_no_default_behaves_as_before(self, client, two_pages):
        html = client.get("/").get_data(as_text=True)
        assert 'data-screen-mode="static"' in html and "<nav" not in html

    def test_a_link_overrides_the_default(self, store, two_pages):
        with_defaults_block(store, TOUCH_DEFAULT)
        client = client_for(create_app(store))
        assert 'data-screen-mode="static"' in client.get("/?mode=static").get_data(as_text=True)
        assert 'data-screen-mode="touch"' in client.get("/?mode=touch").get_data(as_text=True)

    def test_rotation_page_and_seconds_follow_the_default_and_the_link(self, store, two_pages):
        with_defaults_block(store, "screen_defaults:\n  page: week\n  rotate: true\n  every: 45\n")
        client = client_for(create_app(store))
        html = client.get("/").get_data(as_text=True)
        assert 'data-screen-rotate="1"' in html and 'data-screen-page="week"' in html
        assert "45" in body_tag(html)
        html = client.get("/?rotate=0&page=main&every=10").get_data(as_text=True)
        assert 'data-screen-rotate="0"' in html and 'data-screen-page="main"' in html

    def test_a_hand_edited_bad_default_is_the_built_in_one(self, store, two_pages):
        with_defaults_block(store, "screen_defaults:\n  mode: sideways\n  every: 1\n")
        client = client_for(create_app(store))
        html = client.get("/").get_data(as_text=True)
        assert 'data-screen-mode="static"' in html

    def test_the_wall_address_follows_the_default(self, store, monkeypatch, two_pages):
        monkeypatch.setenv("DINKYDASH_PARENT_PASSWORD", "correct horse battery")
        monkeypatch.setenv("DINKYDASH_SECRET_KEY", "test-key-not-the-public-one")
        with_defaults_block(store, TOUCH_DEFAULT)
        from web.routes.wall import screen_token
        token = screen_token(store)
        client = client_for(create_app(store))
        assert 'data-screen-mode="touch"' in client.get(f"/s/{token}").get_data(as_text=True)
        assert 'data-screen-mode="static"' in client.get(
            f"/s/{token}?mode=static").get_data(as_text=True)
        bare = client.get(f"/s/{token}/manifest.webmanifest").get_json(force=True)
        assert bare["start_url"] == f"/s/{token}"
        over = client.get(f"/s/{token}/manifest.webmanifest?mode=static").get_json(force=True)
        assert over["start_url"] == f"/s/{token}?mode=static"

    def test_the_manifest_start_url_under_each_default(self, store, two_pages):
        for block, query, expected in (
                ("", "", "/"),
                ("", "?mode=touch", "/?mode=touch"),
                (TOUCH_DEFAULT, "", "/"),
                (TOUCH_DEFAULT, "?mode=touch", "/"),
                (TOUCH_DEFAULT, "?mode=static", "/?mode=static"),
                ("screen_defaults:\n  rotate: true\n", "?rotate=0", "/?rotate=0"),
                ("screen_defaults:\n  rotate: true\n  every: 45\n", "?every=20", "/?every=20")):
            with_defaults_block(store, block)
            client = client_for(create_app(store))
            manifest = client.get("/manifest.webmanifest" + query).get_json(force=True)
            assert manifest["start_url"] == expected, (block, query)

    def test_the_page_points_at_a_manifest_that_keeps_the_override(self, store, two_pages):
        with_defaults_block(store, TOUCH_DEFAULT)
        client = client_for(create_app(store))
        html = client.get("/?mode=static").get_data(as_text=True)
        assert re.search(r'rel="manifest" href="[^"]*manifest\.webmanifest\?mode=static', html)
        html = client.get("/").get_data(as_text=True)
        assert re.search(r'rel="manifest" href="[^"]*manifest\.webmanifest"', html)


class TestHouseholdDefaultForm:
    def post(self, client, **fields):
        return client.post("/settings/screen/setup/defaults", data=fields)

    def test_saving_stores_the_four_values(self, client, store, two_pages):
        response = self.post(client, mode="touch", page="week", rotate="1", every="45")
        assert response.status_code == 302
        assert store.load_config()["screen_defaults"] == {
            "mode": "touch", "page": "week", "rotate": True, "every": 45}

    def test_the_form_is_drawn_with_a_csrf_field_and_the_saved_values(self, store, two_pages):
        with_defaults_block(store, TOUCH_DEFAULT)
        html = client_for(create_app(store)).get("/settings/screen/setup").get_data(as_text=True)
        assert "Default for this household" in html
        assert 'action="/settings/screen/setup/defaults"' in html
        assert 'name="csrf_token"' in html

    def test_an_invalid_value_saves_nothing_and_shows_the_same_errors(self, client, store, two_pages):
        before = store.load_config()["screen_defaults"]
        response = self.post(client, mode="touch", page="week", rotate="1", every="2")
        html = response.get_data(as_text=True)
        assert response.status_code == 400
        assert "from 5 to 3600" in html and 'aria-invalid="true"' in html
        assert store.load_config()["screen_defaults"] == before
        response = self.post(client, mode="weird")
        assert "Choose touch or no touch." in response.get_data(as_text=True)
        assert store.load_config()["screen_defaults"] == before
        assert "Choose one of the pages" in self.post(client, page="nope").get_data(as_text=True)

    def test_with_only_the_main_page_the_hidden_values_are_kept(self, client, store):
        with_defaults_block(store, "screen_defaults:\n  rotate: true\n  every: 45\n")
        self.post(client, mode="touch")
        assert store.load_config()["screen_defaults"] == {
            "mode": "touch", "page": "main", "rotate": True, "every": 45}

    def test_getting_the_setup_page_never_writes(self, client, store):
        before = store.config_path.read_text()
        client.get("/settings/screen/setup?mode=touch&rotate=1&every=45")
        assert store.config_path.read_text() == before

    def test_the_builder_starts_from_the_default_and_omits_what_equals_it(self, store, two_pages):
        with_defaults_block(store, TOUCH_DEFAULT)
        client = client_for(create_app(store))
        html = client.get("/settings/screen/setup").get_data(as_text=True)
        assert re.search(r'value="touch" checked', html)
        assert re.search(r"user-select:all;\">http://localhost/<", html)
        html = client.get("/settings/screen/setup?mode=static").get_data(as_text=True)
        assert "http://localhost/?mode=static" in html

    def test_it_needs_a_csrf_token_and_a_sign_in(self, store, monkeypatch):
        monkeypatch.setenv("DINKYDASH_PARENT_PASSWORD", "correct horse battery")
        monkeypatch.setenv("DINKYDASH_SECRET_KEY", "test-key-not-the-public-one")
        app = create_app(store)
        before = store.config_path.read_text()
        no_token = app.test_client().post("/settings/screen/setup/defaults", data={"mode": "touch"})
        assert no_token.status_code == 400
        signed_out = client_for(app).post("/settings/screen/setup/defaults", data={"mode": "touch"})
        assert signed_out.status_code == 302 and "/signin" in signed_out.headers["Location"]
        assert store.config_path.read_text() == before
        client = client_for(app)
        client.get("/signin")
        client.post("/signin", data={"password": "correct horse battery"})
        assert client.post("/settings/screen/setup/defaults",
                           data={"mode": "touch"}).status_code == 302
        assert store.load_config()["screen_defaults"]["mode"] == "touch"
