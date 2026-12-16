import tempfile
import unittest
from pathlib import Path
from PIL import Image, ImageDraw
from character_batch import process, cutout, png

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
            self.assertTrue((root/"out/candidate/manifest.json").exists())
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
