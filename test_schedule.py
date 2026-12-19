"""Local schedule simulations. No CLI imports, live runs or Instagram requests."""
import datetime as dt
from unittest.mock import patch
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

import instagram_schedule as schedule


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        self.clock = dt.datetime(2026, 12, 19, 11, 0, 30, tzinfo=schedule.IST)
        self.model = json.loads(schedule.EXPORT.read_text("utf8"))
        self.base = schedule.configure(self.model, self.clock.replace(hour=9, minute=0), False)

    def test_time_and_receipt(self):
        for text in ("10:55", "11:02", "25:00", "hello"):
            with self.assertRaises(ValueError):
                schedule.target(text, True, self.clock, {})
        self.assertEqual(schedule.target("09:00", False, self.clock, {}).day, 20)
        self.assertEqual(schedule.target("14:30", True, self.clock, {}).day, 19)
        receipt = {"date": "2026-12-19"}
        with self.assertRaises(ValueError):
            schedule.target("15:30", True, self.clock, receipt)
        self.assertEqual(schedule.target("15:30", False, self.clock, receipt).day, 20)

    def test_reload_env_daily_and_today(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / ".env"
            for mode, value, once in (("daily", "09:00", False), ("today", "14:30", True)):
                path.write_text(f'INSTAGRAM_POST_TIME="{value}"\nINSTAGRAM_SCHEDULE_MODE={mode}\n',
                                encoding="utf-8-sig")
                self.assertEqual(schedule.schedule_defaults(path), (value, once))
                when = schedule.target(value, once, self.clock, {})
                model = schedule.configure(self.base, when, once)
                self.assertEqual(schedule.daily_time(model), dt.time(9))
                self.assertEqual(len(schedule.trigger(model)["parameters"]["rule"]["interval"]),
                                 2 if once else 1)
            for value, mode in (("24:00", "daily"), ("14:60", "today"), ("14:00", "weekly"),
                                ("", "today"), ("02:00 PM", "daily")):
                path.write_text(f"INSTAGRAM_POST_TIME={value}\nINSTAGRAM_SCHEDULE_MODE={mode}\n")
                with self.assertRaises(ValueError):
                    schedule.schedule_defaults(path)

    def test_one_day_override_and_next_year(self):
        when = self.clock.replace(hour=14, minute=30)
        override = schedule.configure(self.base, when, True)
        self.assertEqual(schedule.daily_time(override), dt.time(9))
        self.assertEqual(schedule.trigger(override)["parameters"]["rule"]["interval"][1]["expression"],
                         "0 30 14 19 12 *")
        code = next(n for n in override["nodes"] if n["name"] == "Choose one product")["parameters"]["jsCode"]
        runner = """
        const run = new Function('$','$execution','$now','$getWorkflowStaticData','$input',process.argv[1]);
        for (const [date,time,expected] of [['2026-12-19','09:00',false],['2026-12-19','14:30',true],
            ['2026-12-20','09:00',true],['2027-12-19','14:30',false],['2027-12-19','09:00',true]]) {
          const $ = name => ({isExecuted:name==='Instagram schedule (IST)',
            first:()=>({json:{timestamp:date+'T'+time+':00+05:30'}})});
          const rows = [{json:{enabled:true,id:'p',name:'n',appearance:'a',description:'d'}}];
          const result=run($,{mode:'production'},{setZone:()=>({toISODate:()=>date})},()=>({}),{all:()=>rows});
          if(Boolean(result.length)!==expected) throw Error(date+time);
        }"""
        subprocess.run(["node", "-e", runner, code], check=True)
        daily = schedule.configure(override, when, False)
        self.assertEqual(schedule.daily_time(daily), dt.time(14,30))
        self.assertNotIn(schedule.MARKER, str(next(n for n in daily["nodes"]
                                                   if n["name"] == "Choose one product")))
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder / "test-workflow.cjs").write_bytes((schedule.ROOT / "test-workflow.cjs").read_bytes())
            for variant in (override, daily):
                (folder / schedule.EXPORT.name).write_text(json.dumps(variant), "utf8")
                subprocess.run(["node", "--test", "test-workflow.cjs"], cwd=temp, check=True,
                               stdout=subprocess.DEVNULL)

    def test_sync_saved_values_and_do_not_rearm_today(self):
        row = dict(active=1, versionId="a", activeVersionId="a", ready=1, busy=0,
                   staticData="{}", name=self.base["name"])
        with tempfile.TemporaryDirectory() as folder, patch.object(schedule, "EXPORT", Path(folder) / "test.json"):
            def set_live(model):
                schedule.EXPORT.write_text(json.dumps(model), encoding="utf8")
                row.update({k:json.dumps(model[k]) for k in ("nodes","settings","connections")})
            set_live(self.base)
            plan = schedule.schedule_plan
            self.assertIsNone(plan(("09:00",False),row,self.clock)[0])
            row["busy"] = 1
            with self.assertRaises(RuntimeError):
                plan(("14:30", False),row,self.clock)
            row["busy"] = 0
            when, _ = plan(("14:30", True),row,self.clock)
            self.assertEqual(when.time(),dt.time(14,30))
            set_live(schedule.configure(self.base,when,True))
            self.assertIsNone(plan(("14:30",True),row,self.clock)[0])
            self.assertIsNone(plan(("14:30",True),row,self.clock+dt.timedelta(days=1))[0])
            row["staticData"] = json.dumps({"global":{"lastPost":{"date":"2026-12-19"}}})
            self.assertEqual(plan(("14:40",False),row,self.clock)[0].day,20)


if __name__ == "__main__":
    unittest.main()
