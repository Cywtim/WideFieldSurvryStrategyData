import csv
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from grid_inputs import build_grids


class GridInputsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.raw = self.work / "raw"
        self.raw.mkdir()

    def build(self, name, spec):
        root = self.work/name
        root.mkdir()
        refs, fields = build_grids({"sky": spec}, root, lambda p: self.raw/p)
        return root, refs["sky"], fields["sky"]

    @staticmethod
    def rows(path):
        with path.open(encoding="utf-8", newline="") as f:
            return list(csv.DictReader(f))

    def test_wrapped_fractional_grid_and_pole(self):
        region = dict(ra_start_deg=359.8, ra_span_deg=0.4, ra_step_deg=0.1,
                      dec_min_deg=89.9, dec_max_deg=90, dec_step_deg=0.1)
        root, ref, ids = self.build("wrap", dict(version="v1", region=region))
        self.assertEqual(ref, {"version":"v1", "catalog":"catalogs/sky/v1/catalog.csv"})
        rows = self.rows(root/ref["catalog"])
        self.assertEqual(ids, [f"F{i:06d}" for i in range(1, 6)])
        self.assertEqual([(float(r["ra_deg"]),float(r["dec_deg"])) for r in rows],
                         [(359.8,89.9),(359.9,89.9),(0,89.9),(0.1,89.9),(359.8,90)])
        region.update(ra_start_deg=10,ra_span_deg=360,ra_step_deg=90,dec_min_deg=-90,dec_max_deg=90,dec_step_deg=90)
        root, ref, ids = self.build("whole", dict(version="v1",region=region))
        rows = self.rows(root/ref["catalog"])
        self.assertEqual(len(ids),6)
        self.assertEqual(len({(r["ra_deg"],r["dec_deg"]) for r in rows}),6)

    def test_spatial_groups_are_balanced_and_independent_of_source_order(self):
        rows = ["007,358,0","abc,1,-1","e,359,1","s,180,0","z,179,-1","x,181,1","p,90,50"]
        spec = dict(catalog="input.csv", catalog_columns=dict(field_id="name",ra_deg="RA",dec_deg="DEC"),
                    version="v1",group_count=3,group_version="split3")
        partitions=[]
        for attempt, items in enumerate((rows, rows[::-1])):
            (self.raw/"input.csv").write_text("name,RA,DEC\n"+"\n".join(items)+"\n")
            root, ref, ids = self.build(f"trial{attempt}",spec)
            self.assertCountEqual(ids,[line.split(",")[0] for line in rows])
            self.assertIn("007",ids)
            group={r["field_id"]:r["group"] for r in self.rows(root/ref["groups"])}
            self.assertEqual(sorted(Counter(group.values()).values()),[2,2,3])
            partitions.append(group)
        self.assertEqual(*partitions)

    def test_provided_memberships_and_invalid_input(self):
        (self.raw/"input.csv").write_text("field_id,ra_deg,dec_deg\n001,5,-25\n002,10,20\n")
        spec=dict(catalog="input.csv",version="v1",groups="groups.csv",group_version="A")
        (self.raw/"groups.csv").write_text("field_id,group\n001,A\n002,B\n")
        root,ref,_=self.build("ok",spec)
        self.assertEqual([r["group"] for r in self.rows(root/ref["groups"])],["A","B"])
        for n, rows in enumerate(("001,A\n","001,A\n001,B\n","001,A\n002,B,x\n","001,A\n003,B\n")):
            (self.raw/"groups.csv").write_text("field_id,group\n"+rows)
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                self.build(f"broken{n}",spec)

    def test_bad_fields_group_counts_and_paths(self):
        (self.raw/"input.csv").write_text("field_id,ra_deg,dec_deg\nA,0,5\n")
        with self.assertRaises(ValueError):
            self.build("escaping",dict(catalog="input.csv",version="../outside"))
        with self.assertRaises(ValueError):
            self.build("too_many",dict(catalog="input.csv",version="v1",group_version="v1",group_count=2))
        for i, bad in enumerate(("A,360,0","A,-1,0","A,0,nan","A,inf,0","A,0,91","A,1,2\nA,2,3")):
            (self.raw/"input.csv").write_text("field_id,ra_deg,dec_deg\n"+bad+"\n")
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.build(f"bad{i}",dict(catalog="input.csv",version="v1"))
