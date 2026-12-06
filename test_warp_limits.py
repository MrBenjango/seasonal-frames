# SPDX-License-Identifier: GPL-3.0-only
"""Storage compatibility and geometry safety for the expanded local-pin limit."""
from pathlib import Path
import tempfile
import unittest

from PIL import Image

from alignment import photo_geometry
from project import Alignment, Photo, Project, Scene, Warp, load, save
from warping import MAX_PINS


class WarpLimitTests(unittest.TestCase):
    def test_old_and_expanded_layouts_round_trip(self):
        with tempfile.TemporaryDirectory() as scratch:
            folder=Path(scratch)
            image=folder/'input.jpg'
            Image.new('RGB',(900,507),'#558866').save(image)
            import hashlib
            key=hashlib.sha256(image.read_bytes()).hexdigest()
            for count in (8,10,MAX_PINS):
                p=Project(reference=key)
                p.photos[key]=Photo(key,str(image),image.name,'2026-01-01T12:00:00','capture',900,507)
                p.alignments[key]=Alignment([[1.,0.,0.],[0.,1.,0.]],0,True)
                p.sequences={'Monthly':{'2026-01':Scene(key)}}
                points=[(100+x*140,80+y*140) for y in range(3) for x in range(4)]
                p.warps[key]=Warp([],[[float(x),float(y),float(x),float(y)] for x,y in points[:count]])
                path=save(p,folder/f'project-{count}')
                reopened=load(path)
                self.assertEqual(len(reopened.warps[key].pins),count)
                self.assertEqual(photo_geometry(reopened,key).forward([[200.,150.]]).tolist(),[[200.,150.]])

    def test_excessive_layout_is_rejected(self):
        with tempfile.TemporaryDirectory() as scratch:
            folder=Path(scratch)
            image=folder/'input.jpg'
            Image.new('RGB',(900,507)).save(image)
            p=Project(reference='photo')
            p.photos['photo']=Photo('photo',str(image),image.name,'2026-01-01T12:00:00','capture',900,507)
            p.alignments['photo']=Alignment([[1.,0.,0.],[0.,1.,0.]],0,True)
            p.warps['photo']=Warp([],[[100.,100.,100.,100.]]*(MAX_PINS+1))
            path=save(p,folder/'project')
            with self.assertRaisesRegex(ValueError,'invalid photo warp'):
                load(path)


if __name__=='__main__':
    unittest.main()
