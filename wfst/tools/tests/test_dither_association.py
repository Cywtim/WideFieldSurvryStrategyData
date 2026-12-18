import csv
import json
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import rebuild_logs as logs
from wfst_strategy.dither_policy import shifted_radians

class DitherAssociationTests(unittest.TestCase):
    def test_old_current_and_historical_positions(self):
        with TemporaryDirectory() as folder:
            root=Path(folder)
            def table(name,header,rows):
                path=root/name;path.parent.mkdir(parents=True,exist_ok=True)
                with path.open('w',newline='') as f:
                    writer=csv.writer(f);writer.writerow(header);writer.writerows(rows)
            table('fields.csv',['field_id','ra_deg','dec_deg'],[['1',359,20]])
            table('targets.csv',['program','target_id','field_id','log_name'],[['WF','1','1','']])
            table('catalogs/extra-notebook-v1/catalog.csv',['program','target_id'],[])
            (root/'raw/grid').mkdir(parents=True)
            np.save(root/'raw/grid/w_fov_changed.npy',{1:.06})
            current=dict(ra_fraction=.2,dec_fraction=.1)
            previous=dict(ra_fraction=-.2,dec_fraction=-.1)
            profile=dict(grids={'wide':dict(version='v1',catalog='fields.csv')},
                         programs={'WF':dict(grid='wide',bands=['u'])},targets='targets.csv',
                         wf_dither=current,wf_dither_history=[previous])
            aliases=logs.target_positions(profile,root)
            self.assertEqual(len(aliases['WF1sci-2']),1)
            for policy in [None,current,previous]:
                a,b=shifted_radians(math.radians(359),math.radians(20),.06,policy)
                row=dict(Object='WF1sci-2',RA=str(math.degrees(a)%360),Dec=str(math.degrees(b)),
                         Filter='u',ExposureTime='30',Ellipticity='.1',FWHM='1',Background='100',N_Sources='1000')
                status,record=logs.classify(row,aliases,profile['programs'])
                self.assertEqual(status,'accepted')
                self.assertEqual(record['target_id'],'1')
                row['Object']='WF1sci-1'
                self.assertEqual(logs.classify(row,aliases,profile['programs'])[0],'outside_geometry')
            row.update(Object='WF1sci-1',RA='359',Dec='20')
            self.assertEqual(logs.classify(row,aliases,profile['programs'])[0],'accepted')
            row.update(Object='WF1sci-2',RA='100',Dec='-30')
            self.assertEqual(logs.classify(row,aliases,profile['programs'])[0],'outside_geometry')
