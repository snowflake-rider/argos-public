import csv
import json
from http.server import ThreadingHTTPServer
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import urlopen

sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'server'))
import app
from app import read_samples


class SampleSourceTests(unittest.TestCase):
    def write_csv(self, path, count=48, lat=37.55):
        with path.open('w',newline='') as file:
            writer=csv.writer(file)
            writer.writerow(['id','zone','latitude','longitude','status','synthetic'])
            for index in range(count): writer.writerow([index+1,'Hongdae',lat,126.93,'Active','true'])

    def test_preserves_csv_coordinates(self):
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

    def test_default_csv_belongs_to_this_dashboard(self):
        self.assertEqual(app.SAMPLE_CSV, app.ROOT / 'data/sample-points.csv')

    def test_sample_endpoint_supports_browser_fallback_and_local_csv(self):
        server = ThreadingHTTPServer(('127.0.0.1', 0), app.Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / 'samples.csv'
                with patch.object(app, 'SAMPLE_CSV', path):
                    url = f'http://127.0.0.1:{server.server_port}/api/samples'
                    with self.assertRaises(HTTPError) as error:
                        urlopen(url, timeout=3)
                    self.assertEqual(error.exception.code, 503)
                    error.exception.close()
                    self.write_csv(path)
                    with urlopen(url, timeout=3) as response:
                        self.assertEqual(response.headers['Cache-Control'], 'no-store')
                        data = json.load(response)
                    self.assertEqual(data['source'], 'Sample CSV')
                    self.assertEqual(len(data['points']), 48)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)


if __name__ == '__main__': unittest.main()
