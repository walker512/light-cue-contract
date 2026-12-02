from copy import deepcopy
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest

import cue


class Cues(unittest.TestCase):
    def setUp(self):
        self.path = Path(__file__).with_name("demo.json")
        self.doc = json.loads(self.path.read_text())

    def conflicts(self, code):
        return [f for f in cue.check(self.doc)["findings"] if f["code"]==code]

    def test_pass_with_shared_start_within_budget(self):
        a=cue.check(self.doc)
        self.assertEqual((a["status"],a["finding_count"]),("pass",0))

    def test_same_layer_and_budget(self):
        self.doc["cues"][-1].update(start_ms=2500,end_ms=4000)
        for code in ("layer_collision","screen_budget_exceeded","show_budget_exceeded"):
            result=self.conflicts(code)
            self.assertEqual([(f["start_ms"],f["end_ms"]) for f in result],[(2500,4000)])

    def test_cross_layer_still_counts_for_budget(self):
        self.doc["cues"][-1].update(layer="overlay",start_ms=2500,end_ms=4000)
        self.assertEqual(len(self.conflicts("screen_budget_exceeded")),1)
        self.assertEqual(self.conflicts("layer_collision"),[])

    def test_back_to_back_is_not_overlapping(self):
        self.doc["cues"][-1].update(start_ms=4000,end_ms=4750)
        self.assertEqual(cue.check(self.doc)["status"],"pass")

    def test_unavailable_and_asset_overrun(self):
        self.doc["cues"][-1].update(start_ms=4800,end_ms=7000)
        self.assertEqual({f["code"] for f in cue.check(self.doc)["findings"]},{"screen_unavailable","asset_overrun"})

    def test_adjacent_availability_unbroken(self):
        self.doc["screens"][0]["available"]=[[0,2500],[2500,10000]]
        self.assertEqual(cue.check(self.doc)["status"],"pass")

    def test_duplicate_id_bool_number_and_unknown_assets(self):
        for field,value in (("id","welcome"),("cost",True),("asset","not-listed")):
            bad=deepcopy(self.doc)
            bad["cues"][-1][field]=value
            with self.assertRaises(cue.Invalid):
                cue.check(bad)

    def test_against_independent_millisecond_budget_oracle(self):
        rng=random.Random(63811)
        for _ in range(60):
            doc=deepcopy(self.doc)
            doc["cues"]=[]
            for i in range(10):
                start=rng.randrange(24)
                doc["cues"].append(dict(id=f"t{i}",screen=rng.choice(["west-wall","east-wall"]),layer=f"l{i}",
                                        asset="open-card",in_ms=0,start_ms=start,end_ms=rng.randrange(start+1,25),cost=rng.randrange(1,5)))
            result=cue.check(doc)
            from_sweep={ms for f in result["findings"] if f["code"]=="show_budget_exceeded"
                        for ms in range(f["start_ms"],f["end_ms"])}
            from_grid={ms for ms in range(25) if sum(c["cost"] for c in doc["cues"] if c["start_ms"]<=ms<c["end_ms"])>9}
            self.assertEqual(from_sweep,from_grid)

    def test_actual_cli_and_output_fingerprint(self):
        proc=subprocess.run([sys.executable,cue.__file__,str(self.path)],capture_output=True)
        self.assertEqual(proc.returncode,0)
        self.assertEqual(len(json.loads(proc.stdout)["input_sha256"]),64)
        with tempfile.TemporaryDirectory() as t:
            bad=Path(t)/"bad.json"
            bad.write_text('{"schema":1,"schema":2}')
            proc=subprocess.run([sys.executable,cue.__file__,str(bad)],capture_output=True)
            self.assertEqual((proc.returncode,proc.stdout),(2,b""))
