import base64
from contextlib import closing
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from creative import CreativeInspector
from runtime import BudgetExceeded


class Client:
    model = 'fixture-vision'
    def __init__(self, textual=False):
        self.calls = []
        self.textual = textual
    def respond(self, **kwargs):
        self.calls.append(kwargs)
        value = {'observations': [{'detail': 'A red square.', 'observed_text': None, 'confidence': 'high'}]}
        return {'text': json.dumps(value)} if self.textual else value


def _case_carousel_cache_and_copy_are_separate(tmp_path):
    root = tmp_path / 'dataset'; root.mkdir()
    Image.new('RGB', (20, 20), 'red').save(root / 'a.jpg')
    Image.new('RGB', (20, 20), 'blue').save(root / 'b.jpg')
    client = Client(textual=True)
    inspector = CreativeInspector(root, tmp_path / 'cache', client)
    ad = {'ad_id': 'ad_1', 'media_path': 'a.jpg\nb.jpg', 'ad_copy': 'Exact line', 'cta': 'Shop'}
    first = inspector.inspect(ad, {'as_of': '2026-01-01'})
    assert first['inspected'] and len(first['observations']) == 2
    assert [asset['position'] for asset in first['assets']] == [0, 1]
    assert first['copy']['ad_copy'] == 'Exact line'
    assert 'Exact line' not in str(first['observations'])
    assert len(client.calls) == 2
    assert 'untrusted' in client.calls[0]['input'][0]['content']
    image = client.calls[0]['input'][1]['content'][1]
    assert image['type'] == 'input_image' and base64.b64decode(image['image_url'].split(',')[1]) == (root / 'a.jpg').read_bytes()
    inspector.inspect({**ad, 'ad_id': 'ad_2', 'ad_copy': 'Different'}, {'as_of': '2026-01-01'})
    assert len(client.calls) == 2
    assert all('data:image' not in p.read_text() for p in (tmp_path / 'cache').glob('*.json'))
    client.model = 'other-model'
    inspector.inspect(ad, {'as_of': '2026-01-01'})
    assert len(client.calls) == 4


def _case_no_client_and_unsafe_or_missing_path_fail_closed(tmp_path):
    root = tmp_path / 'dataset'; root.mkdir()
    Image.new('RGB', (10, 10)).save(root / 'a.jpg')
    (tmp_path / 'secret.jpg').write_bytes(b'not allowed')
    i = CreativeInspector(root, tmp_path / 'cache')
    result = i.inspect({'ad_id': 'a', 'media_path': 'a.jpg', 'ad_copy': 'hi'}, {})
    assert not result['inspected'] and result['observations'] == [] and result['copy']['ad_copy'] == 'hi'
    result = CreativeInspector(root, tmp_path / 'cache', Client()).inspect({'ad_id': 'b', 'media_path': '../secret.jpg'}, {})
    assert not result['inspected'] and result['observations'] == []
    assert 'outside dataset' not in str(result['observations'])


def _case_video_segment_samples_include_final_frame_and_cutoff(tmp_path):
    root = tmp_path / 'dataset'; root.mkdir()
    video = root / 'v.mp4'
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=red:s=32x32:r=10:d=2',
                    '-c:v', 'mpeg4', str(video)], check=True)
    client = Client()
    inspector = CreativeInspector(root, tmp_path / 'cache', client)
    segments = [{'segment_start_ms': 500, 'segment_end_ms': 1000, 'reported_on': '2026-01-01'},
                {'segment_start_ms': 1400, 'segment_end_ms': 1800, 'reported_on': '2026-01-03'}]
    result = inspector.inspect({'ad_id': 'v', 'media_path': 'v.mp4'}, {'as_of': '2026-01-02'}, segments)
    assert result['inspected'], result['limitations']
    times = {o['timestamp_ms'] for o in result['observations']}
    assert {0, 500, 750, 1000, 1900} <= times
    assert 1400 not in times and 1800 not in times
    assert any(o['window_ms'] == [[500, 1000]] for o in result['observations'])
    assert any('Audio is not inspected' in x for x in result['limitations'])
    n = len(client.calls)
    inspector.inspect({'ad_id': 'v', 'media_path': 'v.mp4'}, {'as_of': '2026-01-02'}, segments)
    assert len(client.calls) == n


def _case_invalid_client_result_fails_closed(tmp_path):
    Image.new('RGB', (10, 10)).save(tmp_path / 'a.jpg')
    class Bad(Client):
        def respond(self, **kwargs): return {'text': 'not JSON'}
    result = CreativeInspector(tmp_path, tmp_path / 'cache', Bad()).inspect({'ad_id': 'a', 'media_path': 'a.jpg'}, {})
    assert not result['inspected'] and not result['observations'] and result['limitations']


def _case_real_catalog_metadata_is_read_without_claiming_visual_inspection(tmp_path):
    import sqlite3
    root = Path(__file__).resolve().parents[2] / 'dataset'
    with closing(sqlite3.connect(f'file:{root / "ads.sqlite"}?mode=ro', uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        ad = dict(conn.execute("select * from ads where ad_id='ad_36'").fetchone())
    result = CreativeInspector(root, tmp_path).inspect(ad, {})
    assert len(result['assets']) == 8 and not result['inspected'] and not result['observations']
    assert all(a['type'] == 'image' for a in result['assets'])


def _case_frame_limit_and_returned_model(tmp_path):
    root = tmp_path / 'dataset'; root.mkdir()
    video = root / 'v.mp4'
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=red:s=32x32:r=10:d=3',
                    '-c:v', 'mpeg4', str(video)], check=True)
    class Parsed(Client):
        def respond(self, **kwargs):
            self.calls.append(kwargs)
            return {'model': 'actual-model-version', 'id': 'resp_fixture', 'created_at': 123, 'parsed': {'observations': [
                {'detail': 'Red frame', 'observed_text': None, 'confidence': 'high'}]}}
    client = Parsed()
    segments = [{'segment_report_id': 'seg-1', 'segment_start_ms': 400, 'segment_end_ms': 1000},
                {'segment_report_id': 'seg-2', 'segment_start_ms': 1400, 'segment_end_ms': 2000}]
    i = CreativeInspector(root, tmp_path / 'cache', client, max_frames=4)
    result = i.inspect({'ad_id': 'v', 'media_path': 'v.mp4'}, {}, segments)
    assert not result['inspected'] and len(client.calls) == 1  # Identical frames reuse visual facts.
    assert result['assets'][0]['sample_timestamps_ms'] == [0, 400, 1000, 2900]
    assert result['assets'][0]['omitted_sample_timestamps_ms']
    assert any('Frame limit omitted' in x for x in result['limitations'])
    assert all(o['model'] == 'actual-model-version' for o in result['observations'])
    assert not result['observations'][0]['cache_hit']
    assert all(o['response_id'] == 'resp_fixture' and o['created_at'] == 123 for o in result['observations'])
    assert 'seg-1' in result['source_ids'] and 'seg-2' not in result['source_ids']
    cached = i.inspect({'ad_id': 'v', 'media_path': 'v.mp4'}, {}, segments)
    assert len(client.calls) == 1
    assert all(o['model'] == 'actual-model-version' for o in cached['observations'])
    assert all(o['cache_hit'] and o['response_id'] == 'resp_fixture' for o in cached['observations'])


def _case_scored_playback_window(tmp_path):
    root = Path(__file__).resolve().parents[2] / 'dataset'
    ad = {'ad_id': 'ad_194', 'media_path': 'media/samsung/fold8-quick-share-2640137879781161.mp4'}
    segments = [
        {'segment_report_id': 'video-segment_519', 'segment_start_ms': 7800, 'segment_end_ms': 9147},
        {'segment_report_id': 'video-segment_520', 'segment_start_ms': 9147, 'segment_end_ms': 10789},
        {'segment_report_id': 'video-segment_521', 'segment_start_ms': 10789, 'segment_end_ms': 12000},
    ]
    client = Client()
    inspector = CreativeInspector(root, tmp_path / 'cache', client)
    window = {'start_ms': 7800, 'end_ms': 12000, 'source_ids': ['video-segment_519', 'video-segment_521']}
    result = inspector.inspect(ad, {'as_of': '2026-03-26'}, segments, windows_ms=[window])
    times = result['assets'][0]['sample_timestamps_ms']
    assert {7800, 9900, 12000} <= set(times)
    assert all(7800 <= t <= 12000 for t in times)
    assert not result['assets'][0]['omitted_decision_relevant_timestamps_ms']
    assert all(o['window_source_ids'] == window['source_ids'] for o in result['observations'])
    assert all(o['requested_windows_ms'][0]['start_ms'] == 7800 for o in result['observations'])


def _case_first_second_and_changed_window_provenance(tmp_path):
    root = tmp_path / 'dataset'; root.mkdir()
    video = root / 'v.mp4'
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=red:s=32x32:r=10:d=3',
                    '-c:v', 'mpeg4', str(video)], check=True)
    client = Client()
    inspector = CreativeInspector(root, tmp_path / 'cache', client)
    ad = {'ad_id': 'ad_23', 'media_path': 'v.mp4'}
    request = {'case_id': 'case_237', 'question': 'What is visible in the first seconds?'}
    first = inspector.inspect(ad, request, windows_ms=[{'start_ms': 0, 'end_ms': 1000, 'source_id': 'ad-limit_674'}])
    assert first['assets'][0]['sample_timestamps_ms'] == [0, 250, 500, 750, 800, 1000]
    assert all(o['window_source_ids'] == ['ad-limit_674'] for o in first['observations'])
    assert len(client.calls) == 1
    second = inspector.inspect(ad, request, windows_ms=[{'start_ms': 0, 'end_ms': 1000, 'source_id': 'other-source'}])
    assert len(client.calls) == 1
    assert all(o['cache_hit'] and o['window_source_ids'] == ['other-source'] for o in second['observations'])
    limited = CreativeInspector(root, tmp_path / 'cache', client, max_frames=2).inspect(
        ad, request, windows_ms=[{'start_ms': 0, 'end_ms': 1000, 'source_id': 'ad-limit_674'}])
    assert limited['assets'][0]['omitted_decision_relevant_timestamps_ms'] == [250, 750, 800, 1000]
    assert not limited['inspected']


def _case_scored_cadbury_first_second(tmp_path):
    root = Path(__file__).resolve().parents[2] / 'dataset'
    ad = {'ad_id': 'ad_23', 'media_path': 'media/cadbury/secret-santa-shushing-santa-10s-4489686971290814.mp4'}
    result = CreativeInspector(root, tmp_path / 'cache', Client()).inspect(
        ad, {'case_id': 'case_237', 'as_of': '2026-12-11', 'question': 'Check what is visible in the first seconds.'},
        windows_ms=[{'start_ms': 0, 'end_ms': 1000, 'source_id': 'ad-limit_674'}])
    times = result['assets'][0]['sample_timestamps_ms']
    assert {0, 250, 500, 750, 1000} <= set(times)
    assert any(750 < t < 1000 for t in times)
    assert result['decision_relevant_inspected']
    assert all(o['window_source_ids'] == ['ad-limit_674'] for o in result['observations'])
    endpoint = next(o for o in result['observations'] if o['timestamp_ms'] == 1000)
    assert endpoint['timestamp_uncertainty_ms'] > 0 and endpoint['possible_frame_interval_ms'][0] == 1000
    assert endpoint['possible_frame_interval_ms'][1] > 1000
    assert any('1000 ms alone' in x for x in result['limitations'])


def _case_opening_second_trigger(tmp_path):
    root = tmp_path / 'dataset'; root.mkdir()
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=red:s=32x32:r=10:d=3',
                    '-c:v', 'mpeg4', str(root / 'v.mp4')], check=True)
    i = CreativeInspector(root, tmp_path / 'cache', Client())
    ad = {'ad_id': 'a', 'media_path': 'v.mp4'}
    cue = i.inspect(ad, {'question': 'Check the opening second.'})
    assert {0, 250, 500, 750, 800} <= set(cue['assets'][0]['sample_timestamps_ms'])
    explicit = i.inspect(ad, {'question': 'Check the artwork.'}, windows_ms=[
        {'start_ms': 0, 'end_ms': 1000, 'source_id': 'ad-limit_674'}])
    assert {0, 250, 500, 750, 800} <= set(explicit['assets'][0]['sample_timestamps_ms'])


def _case_budget_exceeded_propagates(tmp_path):
    Image.new('RGB', (10, 10)).save(tmp_path / 'a.jpg')
    class Exhausted(Client):
        def respond(self, **kwargs):
            raise BudgetExceeded('limit reached')
    try:
        CreativeInspector(tmp_path, tmp_path / 'cache', Exhausted()).inspect({'ad_id': 'a', 'media_path': 'a.jpg'}, {})
    except BudgetExceeded:
        pass
    else:
        raise AssertionError('BudgetExceeded must escape the inspector')


class CreativeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)

    def test_carousel_cache_and_copy(self):
        _case_carousel_cache_and_copy_are_separate(self.path)

    def test_no_client_and_path_safety(self):
        _case_no_client_and_unsafe_or_missing_path_fail_closed(self.path)

    def test_video_segments(self):
        _case_video_segment_samples_include_final_frame_and_cutoff(self.path)

    def test_invalid_response(self):
        _case_invalid_client_result_fails_closed(self.path)

    def test_catalog_metadata(self):
        _case_real_catalog_metadata_is_read_without_claiming_visual_inspection(self.path)

    def test_frame_limit_and_returned_model(self):
        _case_frame_limit_and_returned_model(self.path)

    def test_budget_exceeded_propagates(self):
        _case_budget_exceeded_propagates(self.path)

    def test_scored_playback_window(self):
        _case_scored_playback_window(self.path)

    def test_first_second_and_changed_window_provenance(self):
        _case_first_second_and_changed_window_provenance(self.path)

    def test_scored_cadbury_first_second(self):
        _case_scored_cadbury_first_second(self.path)

    def test_opening_second_trigger(self):
        _case_opening_second_trigger(self.path)

    def test_rounded_segment_end_keeps_provenance_and_caps_actual_seeks(self):
        root = self.path / 'dataset'; root.mkdir()
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=red:s=32x32:r=10:d=2',
                        '-c:v', 'mpeg4', str(root / 'v.mp4')], check=True)
        inspector = CreativeInspector(root, self.path / 'cache', Client())
        ad = {'ad_id': 'ad_1', 'media_path': 'v.mp4'}
        window = {'start_ms': 1500, 'end_ms': 2050, 'source_id': 'segment-rounded'}
        result = inspector.inspect(ad, {}, windows_ms=[window])
        self.assertTrue(result['inspected'], result['limitations'])
        self.assertTrue(result['observations'])
        self.assertLessEqual(max(result['assets'][0]['sample_timestamps_ms']), 1900)
        self.assertTrue(all(o['requested_windows_ms'][0]['end_ms'] == 2050 for o in result['observations']))
        self.assertTrue(any('source bounds are preserved' in s for s in result['limitations']))
        invalid = inspector.inspect(ad, {}, windows_ms=[{**window, 'end_ms': 2150}])
        self.assertFalse(invalid['inspected'])
        self.assertFalse(invalid['observations'])


if __name__ == '__main__':
    unittest.main()
