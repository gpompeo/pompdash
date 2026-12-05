"""A task is not due after its optional `end` day, which is the last day it is due."""

from datetime import date, datetime, timedelta

import pytest

from dinkydash import activity, config as config_module, context, streaks
from dinkydash.recurrence import occurrence_index, occurs_on
from dinkydash.store import FileStore
from tests.conftest import client_for
from web import create_app, parent

TODAY = date(2026, 3, 18)


def day(n):
    return TODAY - timedelta(days=n)


def task(rec=None, **extra):
    return {"id": "t1", "title": "Homework", "emoji": "", "recurrence": rec or {"kind": "daily"},
            "assignment": {"mode": "fixed", "people": ["p1"], "offset": 0}, **extra}


def config(*tasks):
    return {"people": [{"id": "p1", "name": "Mia", "date_of_birth": "2015-05-05"},
                       {"id": "p2", "name": "Sam", "date_of_birth": "2013-05-05"}],
            "tasks": list(tasks)}


def done(n):
    return {"task_id": "t1", "date": day(n).isoformat(), "person_id": "p1", "completed_at": "x"}


RECURRENCES = {
    "daily": {"kind": "daily"},
    "weekdays": {"kind": "weekdays", "days": [0, 1, 2, 3, 4, 5, 6]},
    "interval": {"kind": "interval", "every": 3, "start": "2026-01-01"},
    "monthly_day": {"kind": "monthly_day", "day": 10},
    "monthly_nth": {"kind": "monthly_nth", "nth": 1, "weekday": 0},
}


class TestEndDay:
    def test_a_task_is_due_on_its_end_day_and_not_the_day_after(self):
        t = task(end=day(1).isoformat())
        assert occurs_on(t, day(1))
        assert not occurs_on(t, TODAY)

    @pytest.mark.parametrize("name", RECURRENCES)
    def test_every_repeating_kind_stops_after_the_end(self, name):
        free = task(RECURRENCES[name])
        bounded = task(RECURRENCES[name], end=day(20).isoformat())
        for n in range(60):
            assert occurs_on(bounded, day(n)) == (occurs_on(free, day(n)) and n >= 20)

    def test_a_once_task_ignores_an_end(self):
        t = task({"kind": "once", "date": TODAY.isoformat()}, end=day(5).isoformat())
        assert occurs_on(t, TODAY)

    def test_a_yaml_date_works_as_well_as_a_string(self):
        assert not occurs_on(task(end=day(1)), TODAY)

    @pytest.mark.parametrize("value", ["soon", "", None, 5])
    def test_an_unreadable_end_counts_as_unset(self, value):
        assert occurs_on(task(end=value), TODAY)

    def test_a_yaml_timestamp_counts_as_its_day(self):
        t = task(end=datetime(2026, 3, 17, 12, 0), start=datetime(2026, 3, 1, 12, 0))
        assert occurs_on(t, day(1)) and not occurs_on(t, TODAY)

    def test_a_recurrence_that_is_not_a_mapping_never_occurs(self):
        assert not occurs_on({**task(), "recurrence": "daily", "end": "2026-12-01"}, TODAY)

    def test_rotation_up_to_the_end_is_the_same_with_or_without_it(self):
        rot = {"mode": "rotate", "people": ["p1", "p2"], "offset": 1}
        free = {**task(), "assignment": rot}
        bounded = {**free, "end": day(3).isoformat()}
        for n in range(3, 20):
            assert occurrence_index(bounded, day(n)) == occurrence_index(free, day(n))
            assert (context.tasks_for(config(bounded), day(n))
                    == context.tasks_for(config(free), day(n)))


class TestSurfaces:
    def test_streaks_up_to_the_end_are_unchanged_and_later_days_are_skipped(self):
        completions = [done(5), done(4), done(3)]
        free, bounded = config(task()), config(task(end=day(3).isoformat()))
        for fn, who in ((streaks.person_streak, "p1"), (streaks.best_person_streak, "p1"),
                        (streaks.task_streak, "t1")):
            assert fn(free, who, completions, day(3)) == fn(bounded, who, completions, day(3)) == 3
            assert fn(bounded, who, completions, TODAY) == 3

    def test_ticks_after_the_end_stop_counting(self):
        completions = [done(3), done(2), done(1)]
        cfg = config(task(end=day(3).isoformat()))
        assert streaks.person_streak(cfg, "p1", completions, TODAY) == 1

    def test_activity_keeps_misses_up_to_the_end_only(self):
        cfg = config(task(end=day(2).isoformat()))
        cells = activity.grid(cfg, "p1", [], TODAY)
        assert [c["state"] for c in cells[-4:]] == ["missed", "missed", "none", "none"]
        assert max(r["date"] for r in activity.unticked(cfg, [], TODAY)) == day(2).isoformat()


class TestEditor:
    @pytest.fixture
    def client(self, tmp_path, monkeypatch):
        monkeypatch.delenv(parent.PASSWORD_VARIABLE, raising=False)
        path = tmp_path / "config.yaml"
        path.write_text(
            'family_name: "W"\ntimezone: "Pacific/Kiritimati"\npeople:\n'
            '  - {id: mia00001, name: "Mia", date_of_birth: "2017-03-15"}\n'
            "tasks:\n"
            "  - id: old0001\n    title: Old\n    recurrence: {kind: daily}\n"
            "    assignment: {mode: anyone, people: [], offset: 0}\n")
        self.path = path
        return client_for(create_app(FileStore(path)))

    def tasks(self):
        return {t["id"]: t for t in config_module.load_config(self.path)["tasks"]}

    def today(self):
        return config_module.today_for(config_module.load_config(self.path))

    def post(self, client, where, **data):
        form = {"title": "Walk", "rec_kind": "daily", "mode": "anyone", **data}
        return client.post(f"/settings/tasks/{where}", data=form)

    def new_id(self):
        return next(i for i in self.tasks() if i != "old0001")

    def test_the_end_day_is_saved_redisplayed_and_cleared(self, client):
        assert self.post(client, "new", task_end="2099-12-18").status_code == 302
        tid = self.new_id()
        assert str(self.tasks()[tid]["end"]) == "2099-12-18"
        assert "end" not in self.tasks()[tid]["recurrence"]
        page = client.get(f"/settings/tasks/{tid}").get_data(as_text=True)
        assert 'name="task_end" value="2099-12-18"' in page
        self.post(client, tid, task_end="")
        assert "end" not in self.tasks()[tid]

    def test_a_post_without_the_end_field_keeps_the_stored_end(self, client):
        self.post(client, "new", task_end="2099-12-18")
        tid = self.new_id()
        self.post(client, tid, title="Renamed")
        assert str(self.tasks()[tid]["end"]) == "2099-12-18"

    def test_an_end_before_the_start_is_refused(self, client):
        response = self.post(client, "new", task_start="2099-02-01", task_end="2099-01-31")
        page = response.get_data(as_text=True)
        assert response.status_code == 200
        assert 'id="error-task_end"' in page and 'href="#f-task-end"' in page
        assert 'name="task_end" value="2099-01-31"' in page
        assert len(self.tasks()) == 1

    def test_an_end_on_the_start_day_is_allowed(self, client):
        assert self.post(client, "new", task_start="2099-02-01",
                         task_end="2099-02-01").status_code == 302

    def test_with_no_start_the_end_may_not_precede_the_creation_day(self, client):
        yesterday = (self.today() - timedelta(days=1)).isoformat()
        assert self.post(client, "new", task_end=yesterday).status_code == 200
        assert self.post(client, "new", task_end=self.today().isoformat()).status_code == 302

    def test_a_task_with_no_start_or_creation_day_may_end_any_day(self, client):
        assert self.post(client, "old0001", task_end="2020-01-01").status_code == 302

    def test_moving_the_start_past_a_kept_end_is_refused(self, client):
        self.post(client, "new", task_end="2099-01-01")
        tid = self.new_id()
        assert self.post(client, tid, task_start="2099-02-01").status_code == 200

    def test_an_unreadable_end_is_a_field_error(self, client):
        response = self.post(client, "new", task_end="friday")
        assert response.status_code == 200 and b'id="error-task_end"' in response.data

    def test_a_once_task_stores_no_end(self, client):
        response = self.post(client, "new", rec_kind="once", rec_date="2099-03-01",
                             task_end="2020-01-01")
        assert response.status_code == 302
        assert "end" not in self.tasks()[self.new_id()]

    def test_changing_a_task_to_once_drops_its_end(self, client):
        self.post(client, "new", task_end="2099-01-01")
        tid = self.new_id()
        self.post(client, tid, rec_kind="once", rec_date="2099-03-01")
        assert "end" not in self.tasks()[tid]

    def test_the_list_marks_a_task_whose_end_has_passed(self, client):
        self.post(client, "old0001", title="Homework", rec_kind="weekdays",
                  task_end="2020-12-18")
        page = client.get("/settings/tasks").get_data(as_text=True)
        assert "Weekdays &middot; Ended 18 December" in page
        assert '<span class="pill muted">Ended</span>' in page

    def test_a_task_ending_today_is_not_yet_marked(self, client):
        self.post(client, "new", task_end=self.today().isoformat())
        assert "Ended" not in client.get("/settings/tasks").get_data(as_text=True)

    def test_the_editor_can_repair_a_recurrence_that_is_not_a_mapping(self, client):
        self.path.write_text(self.path.read_text().replace("{kind: daily}", "daily"))
        assert client.get("/settings/tasks/old0001").status_code == 200
        assert self.post(client, "old0001").status_code == 302

    def test_a_refused_once_form_keeps_the_end_in_the_box(self, client):
        response = self.post(client, "new", rec_kind="once", rec_date="",
                             task_end="2099-12-18")
        assert 'name="task_end" value="2099-12-18"' in response.get_data(as_text=True)

    def test_the_refusal_names_the_day_in_words_and_marks_the_box(self, client):
        page = self.post(client, "new", task_start="2099-02-01",
                         task_end="2099-01-31").get_data(as_text=True)
        assert "before the task starts on 1 February 2099" in page
        assert 'aria-describedby="hint-end error-task_end" aria-invalid="true"' in page

    def test_an_ended_task_with_nobody_is_not_counted_as_unassigned(self, client):
        self.path.write_text(self.path.read_text().replace("mode: anyone", "mode: rotate"))
        assert "1 with nobody assigned" in client.get("/settings/").get_data(as_text=True)
        self.path.write_text(self.path.read_text() + '    end: "2020-01-01"\n')
        assert "with nobody assigned" not in client.get("/settings/").get_data(as_text=True)
