import csv
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'server'))
from app import read_samples


class SampleSourceTests(unittest.TestCase):
    def write_csv(self, path, count=48, lat=37.55):
        with path.open('w',newline='') as file:
            writer=csv.writer(file)
            writer.writerow(['id','zone','latitude','longitude','status','synthetic'])
            for index in range(count): writer.writerow([index+1,'Hongdae',lat,126.93,'Active','true'])

    def test_preserves_lvgl_coordinates(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'samples.csv'
            self.write_csv(path,lat=37.55512345)
            points=read_samples(path)
            self.assertEqual(len(points),48)
            self.assertEqual(points[0]['lat'],37.55512345)
            self.assertEqual(points[-1]['id'],48)

    def test_rejects_incomplete_or_out_of_area_input(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'samples.csv'
            for count,lat in [(47,37.55),(48,90),(48,float('nan'))]:
                self.write_csv(path,count,lat)
                with self.assertRaises(ValueError): read_samples(path)


if __name__ == '__main__': unittest.main()
