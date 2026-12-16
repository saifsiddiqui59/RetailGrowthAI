import tempfile
import unittest
from pathlib import Path
from PIL import Image, ImageDraw
from character_batch import process, cutout, png
from character_batch_upload import validate
import json

class BatchTests(unittest.TestCase):
    def test_partial_and_no_false_approval(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            p=root/"scripts/ops/story_video/assets/story_art/characters"
            p.mkdir(parents=True)
            im=Image.new("RGB",(1536,1024),"white")
            ImageDraw.Draw(im).rectangle((50,50,100,100),fill="black")
            im.save(p/"raju_sheet.png")
            report=process(root,root/"out","raju","human","a"*40)
            self.assertEqual(report["status"],"INCOMPLETE")
            self.assertEqual(len(report["missing"]),6)
            self.assertFalse(report["render_ready"])
            self.assertFalse((root/"out/candidate").exists())
    def test_complete_candidates_only(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            p=root/"scripts/ops/story_video/character_books/raju/v1/artwork"
            p.mkdir(parents=True)
            from character_batch import HUMAN
            for i,part in enumerate(HUMAN):
                im=Image.new("RGB",(1536,1024),"white")
                ImageDraw.Draw(im).rectangle((50+i,50,100+i,100),fill="black")
                im.save(p/(part+".png"))
            report=process(root,root/"out","raju","human","a"*40)
            self.assertEqual(report["status"],"TECHNICAL_CANDIDATE")
            self.assertFalse(report["render_ready"])
            package=root/"out/candidate"
            self.assertTrue((package/"manifest.json").exists())
            self.assertEqual(len(validate(package,"raju","human","a"*40)),8)
            with self.assertRaises(ValueError): validate(package,"raju","human","b"*40)
            (package/"poses.png").write_bytes(b"invalid")
            with self.assertRaises((ValueError,OSError)): validate(package,"raju","human","a"*40)
    def test_crop_candidate_not_rig_approval(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            book=root/"scripts/ops/story_video/character_books/raju/v1"
            p=book/"artwork"
            p.mkdir(parents=True)
            im=Image.new("RGB",(1536,1024),"white")
            ImageDraw.Draw(im).rectangle((50,50,100,100),fill="black")
            im.save(p/"sheet.png")
            layout={"version":1,"layers":[{"id":"head","sheet":"sheet","box":[30,30,120,120],"pivot":[0.5,0.5]}]}
            (book/"rig_layout.json").write_text(json.dumps(layout))
            report=process(root,root/"out","raju","human","a"*40)
            self.assertEqual(report["rig_status"],"CROPS_ONLY_NOT_VERIFIED")
            self.assertFalse(report["render_ready"])
            self.assertTrue((root/"out/rig_candidates/head.png").is_file())
    def test_wrong_size_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"wrong.png"
            Image.new("RGB",(100,100)).save(p)
            with self.assertRaises(ValueError): png(p)
    def test_white_interior_preserved(self):
        im=Image.new("RGB",(30,30),"white")
        ImageDraw.Draw(im).rectangle((5,5,24,24),outline="black",width=2)
        alpha=cutout(im).getchannel("A")
        self.assertEqual(alpha.getpixel((0,0)),0)
        self.assertEqual(alpha.getpixel((15,15)),255)
    def test_traversal_rejected(self):
        with self.assertRaises(ValueError): process(Path("."),Path("out"),"../raju","human","a"*40)

if __name__=="__main__": unittest.main()
